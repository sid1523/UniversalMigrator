"""Closed Java scalar evaluator and compatibility parser.

The default dispatcher feeds the evaluator from javac's attributed tree. The
original parser remains available to direct callers during the frontend rollout.
"""
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import NoReturn

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.native.java_integer_ops import (
    BOX_ARITIES,
    BOX_INT_RESULTS,
    MATH_ARITIES,
    _java_bits,
    _java_integer_api,
    runtime_source,
)
from universal_migrator.errors import Unsupported

_TOKEN = re.compile(r'[ \t\f\r\n]+|//[^\r\n]*|/\*[\s\S]*?\*/|'
                    r'[0-9][A-Za-z_0-9]*|[A-Za-z_][A-Za-z_0-9]*|'
                    r'>>>=|>>=|<<=|>>>|>>|<<|\+\+|--|&&|\|\||==|!=|<=|>=|[+*/%&|^\-]=|[{}()\[\].;,?:=+*/%&|^~!<>\-]')
_OPS = {'||': (1, None), '&&': (2, None), '|': (3, None), '^': (4, None), '&': (5, None),
        '==': (6, None), '!=': (6, None), '<': (7, None), '>': (7, None), '<=': (7, None), '>=': (7, None),
        '<<': (8, None), '>>': (8, None), '>>>': (8, None),
        '+': (9, 'add'), '-': (9, 'sub'), '*': (10, 'mul'),
        '/': (10, 'div'), '%': (10, 'rem')}
_RESERVED = {'String', 'System', 'Math', 'Integer', 'Long', 'var', 'record',
             'sealed', 'permits', 'non-sealed', 'assert', 'enum', 'strictfp',
             'byte', 'boolean', 'transient', 'native', 'synchronized', 'instanceof', 'throws',
             'package', 'import', 'implements', 'extends', '_'}
_RESERVED.update('abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while true false null _'.split())

_RUNTIME = '''# Java fixed-width integer semantics (signed two's complement).
def _java_wrap(value, width):
    half = 1 << (width - 1)
    return (value + half) % (half * 2) - half

def _java_div(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q

def _java_rem(a, b):
    return a - _java_div(a, b) * b

'''


@dataclass(frozen=True)
class Value:
    width: int
    value: int
    code: str
    constant: bool = False


class ClosedProgram:
    def __init__(self):
        self.env = {}
        self.names = {}
        self.lines = []
        self.integer_helpers = False
        self.loop_iterations = 0
        self.statements = 0
        self.active = True

    @contextmanager
    def evaluating(self, active):
        previous = self.active
        start = len(self.lines)
        self.active = previous and active
        try:
            yield
        finally:
            if not self.active:
                del self.lines[start:]
            self.active = previous

    @staticmethod
    def fail(detail) -> NoReturn:
        raise Unsupported('STRICT_JAVA_SUBSET_UNSUPPORTED: ' + detail)

    def operation(self, op, a, b):
        import operator
        constant = a.constant and b.constant
        if op in ('==','!=','<','>','<=','>='):
            if (a.width == 0) != (b.width == 0) or (a.width == 0 and op not in ('==','!=')):
                self.fail('invalid comparison operand types')
            value = {'==':operator.eq,'!=':operator.ne,'<':operator.lt,'>':operator.gt,'<=':operator.le,'>=':operator.ge}[op](a.value,b.value)
            return self.temporary(0,value,f'({a.code} {op} {b.code})',constant=constant)
        if a.width == 0 or b.width == 0 or op in ('&&','||'):
            if a.width != 0 or b.width != 0 or op not in ('&&','||','&','|','^'):
                self.fail('invalid boolean operator operands')
            fn = {'&&':operator.and_,'||':operator.or_,'&':operator.and_,'|':operator.or_,'^':operator.xor}[op]
            symbol = {'&&':'and','||':'or'}.get(op,op)
            return self.temporary(0,fn(a.value,b.value),f'({a.code} {symbol} {b.code})',constant=constant)
        width = a.width if op in ('<<', '>>', '>>>') else max(a.width, b.width)
        if _OPS[op][1] is None:
            self.integer_helpers = True
            value = _java_bits(op, a.value, b.value, width)
            return self.temporary(width, value, f'_java_bits({op!r}, {a.code}, {b.code}, {width})',constant=constant)
        sem = core.java_integer_semantics(width)
        try:
            value = core.integer_result(sem, _OPS[op][1], a.value, b.value)
        except core.SemanticError as exc:
            if self.active:
                self.fail('exceptional execution is not modeled: ' + str(exc))
            value = 0
            constant = False
        if op in ('/', '%'):
            helper = '_java_div' if op == '/' else '_java_rem'
            expression = f'{helper}({a.code}, {b.code})'
        else:
            expression = f'({a.code} {op} {b.code})'
        # Keep each operation shallow enough for the target parser even when
        # the source groups hundreds of operations in one expression.
        return self.temporary(width, value, f'_java_wrap({expression}, {width})',constant=constant)

    def temporary(self, width, value, expression, *, constant=False):
        if not self.active:
            return Value(width,value,repr(value),constant)
        if len(self.lines) >= 20000: self.fail('generated statement budget exceeded')
        temporary = f'_t{len(self.lines)}'
        self.lines.append(f'{temporary} = {expression}')
        return Value(width, value, temporary, constant)

    def assign(self, name, value, width, *, narrow=False, final=False):
        if (value.width == 0) != (width == 0): self.fail('incompatible assignment type')
        if value.width > width and not narrow:
            self.fail('implicit narrowing assignment')
        if value.width > width:
            typ = core.java_integer_semantics(width).type
            value = Value(width, core._wrap(typ, value.value),
                          f'_java_wrap({value.code}, {width})')
        physical = self.names.setdefault(name, f'_j{len(self.names)}')
        self.lines.append(f'{physical} = {value.code}')
        self.env[name] = Value(width, value.value, physical, final and value.constant)

    def render(self):
        return _RUNTIME + (runtime_source() if self.integer_helpers else '') + '\n'.join(self.lines) + '\n'


class Parser(ClosedProgram):
    def __init__(self, source):
        # Java expands Unicode escapes before lexing, including in comments.
        # Reject rather than attempting an incomplete preprocessing model.
        if '\\u' in source or len(source) > 100_000:
            self.fail('Unicode escapes or source size outside strict subset')
        self.tokens = []
        pos = 0
        while pos < len(source):
            match = _TOKEN.match(source, pos)
            if not match:
                self.fail(f'unsupported token at character {pos}')
            token = match.group()
            pos = match.end()
            if not token.isspace() and not token.startswith(('//', '/*')):
                self.tokens.append(token)
        if len(self.tokens) > 4000:
            self.fail('token limit')
        self.tokens.append('<eof>')
        self.i = 0
        super().__init__()
        self.final_names = set()

    def peek(self):
        return self.tokens[self.i]

    def take(self, expected=None):
        token = self.peek()
        if token == '<eof>' or (expected is not None and token != expected):
            self.fail(f'expected {expected}, found {token}')
        self.i += 1
        return token

    def accept(self, token):
        if self.peek() == token:
            self.take()
            return True
        return False

    def name(self):
        token = self.take()
        if token in _RESERVED:
            self.fail('reserved or shadowing identifier: ' + token)
        try:
            return core.ident(token)
        except core.SemanticError as exc:
            self.fail(str(exc))

    def literal(self, negative=False):
        token = self.take()
        width = 64 if token[-1] in 'lL' else 32
        digits = token[:-1] if width == 64 else token
        base, pattern = 10, r'(?:0|[1-9](?:[0-9_]*[0-9])?)'
        if digits.startswith(('0x', '0X')):
            base, pattern = 16, r'[0-9a-fA-F](?:[0-9a-fA-F_]*[0-9a-fA-F])?'
            digits = digits[2:]
        elif digits.startswith(('0b', '0B')):
            base, pattern = 2, r'[01](?:[01_]*[01])?'
            digits = digits[2:]
        elif len(digits) > 1 and digits.startswith('0'):
            base, pattern = 8, r'0[0-7_]*[0-7]'
        if not re.fullmatch(pattern, digits):
            self.fail('invalid Java integer literal')
        clean = digits.replace('_', '').lstrip('0') or '0'
        if len(clean) > 64: self.fail('literal outside Java integer range')
        value = int(clean, base)
        typ = core.java_integer_semantics(width).type
        if base == 10:
            value = -value if negative else value
            if not typ.lo <= value <= typ.hi:
                self.fail('literal outside Java integer range')
        else:
            if value >= 1 << width: self.fail('literal outside Java integer range')
            value = core._wrap(typ, -value if negative else value)
        return Value(width, value, str(value), True)

    def expression(self, minimum=1):
        if self.accept('-'):
            if self.peek()[0].isdigit():
                left = self.literal(negative=True)
            else:
                operand = self.expression(11)
                left = self.operation('-', Value(operand.width, 0, '0', True), operand)
        elif self.accept('+'):
            left = self.expression(11)
            if left.width == 0: self.fail('unary plus requires integer')
        elif self.accept('!'):
            operand = self.expression(11)
            if operand.width != 0: self.fail('logical negation requires boolean')
            left = self.temporary(0, not operand.value, f'(not {operand.code})',constant=operand.constant)
        elif self.accept('~'):
            operand = self.expression(11)
            if operand.width == 0: self.fail('bitwise complement requires integer')
            left = self.operation('^', operand, Value(operand.width, -1, '-1', True))
        elif self.peek() in ('Math', 'Integer', 'Long'):
            left = self.integer_member()
        elif self.accept('('):
            if self.peek() in ('int','long'):
                width = 32 if self.take() == 'int' else 64
                self.take(')')
                operand = self.expression(11)
                if operand.width == 0: self.fail('integer cast requires integer operand')
                value = core._wrap(core.java_integer_semantics(width).type,operand.value)
                left = self.temporary(width,value,f'_java_wrap({operand.code}, {width})',constant=operand.constant)
            else:
                left = self.expression()
                self.take(')')
        elif self.peek() in ('true','false'):
            value = self.take() == 'true'
            left = Value(0,value,repr(value),True)
        elif self.peek()[0].isdigit():
            left = self.literal()
        else:
            name = self.name()
            if name not in self.env:
                self.fail('uninitialized or unsupported name: ' + name)
            left = self.env[name]
        while self.peek() in _OPS and _OPS[self.peek()][0] >= minimum:
            op = self.take()
            skip = left.width == 0 and ((op == '&&' and not left.value) or (op == '||' and left.value))
            with self.evaluating(not skip):
                right = self.expression(_OPS[op][0] + 1)
            left = self.operation(op, left, right)
        if minimum == 1 and self.accept('?'):
            if left.width != 0: self.fail('conditional requires boolean')
            with self.evaluating(bool(left.value)):
                yes = self.expression()
            self.take(':')
            with self.evaluating(not left.value):
                no = self.expression()
            if (yes.width == 0) != (no.width == 0): self.fail('incompatible conditional branches')
            left = self.temporary(max(yes.width,no.width), yes.value if left.value else no.value,
                                  f'({yes.code} if {left.code} else {no.code})',
                                  constant=left.constant and yes.constant and no.constant)
        return left

    def integer_member(self):
        owner = self.take()
        self.take('.')
        name = self.take()
        width = 32 if owner == 'Integer' else 64
        if owner != 'Math' and name in ('MIN_VALUE', 'MAX_VALUE', 'SIZE', 'BYTES'):
            value = {'MIN_VALUE': -(1 << (width - 1)), 'MAX_VALUE': (1 << (width - 1)) - 1,
                     'SIZE': width, 'BYTES': width // 8}[name]
            return Value(32 if name in ('SIZE', 'BYTES') else width, value, str(value),True)
        arities = MATH_ARITIES if owner == 'Math' else BOX_ARITIES
        if name not in arities:
            self.fail('unsupported integer API ' + owner + '.' + name)
        self.take('(')
        args = [self.expression()]
        if arities[name] == 2:
            self.take(',')
            args.append(self.expression())
        self.take(')')
        if any(a.width == 0 for a in args): self.fail('integer API requires integer operands')
        if owner == 'Math':
            width = 32 if name == 'toIntExact' else max(a.width for a in args)
            # Math.floorMod(long,int) returns int, unlike floorDiv(long,int).
            result_width = 32 if name == 'floorMod' and args[-1].width == 32 else width
        else:
            for i, a in enumerate(args):
                required = 32 if i == 1 and name in ('rotateLeft', 'rotateRight') else width
                if a.width > required:
                    self.fail('implicit narrowing in integer API')
            result_width = 32 if name in BOX_INT_RESULTS else width
        try:
            value = _java_integer_api(name, width, *(a.value for a in args))
        except (OverflowError, ZeroDivisionError) as exc:
            if self.active:
                self.fail('exceptional execution is not modeled: ' + str(exc))
            value = 0
        self.integer_helpers = True
        arguments = ', '.join(a.code for a in args)
        return self.temporary(result_width, value, f'_java_integer_api({name!r}, {width}, {arguments})')

    def scoped_block(self):
        outer, names, finals = set(self.env), self.names.copy(), self.final_names.copy()
        self.take('{')
        while self.peek() != '}':
            self.statement()
        self.take('}')
        self.env = {name: self.env[name] for name in self.env if name in outer}
        self.names, self.final_names = names, finals

    def branch(self):
        self.take('('); cond = self.expression(); self.take(')')
        if cond.width != 0: self.fail('if condition requires boolean')
        before = self.env.copy()
        self.lines.append(f'if {cond.code}:')
        start = len(self.lines)
        with self.evaluating(bool(cond.value)):
            self.scoped_block()
        yes = self.env.copy()
        self.lines[start:] = ['    '+line for line in self.lines[start:]] or ['    pass']
        self.env = before.copy()
        if self.accept('else'):
            self.lines.append('else:')
            start = len(self.lines)
            with self.evaluating(not cond.value):
                if self.accept('if'):
                    self.branch()
                else:
                    self.scoped_block()
            self.lines[start:] = ['    '+line for line in self.lines[start:]] or ['    pass']
        no = self.env.copy()
        self.env = yes if cond.value else no

    def closed_while(self):
        # Closed, input-free programs have concrete primitive state. Expand a
        # bounded loop using the same checked evaluation, never execute host Java.
        start = self.i
        body_end = None
        while True:
            self.i = start
            self.take('('); cond = self.expression(); self.take(')')
            if cond.width != 0: self.fail('while condition requires boolean')
            before = self.env.copy()
            if not self.active or not cond.value:
                if body_end is None:
                    if cond.constant and not cond.value:
                        self.fail('constant-false while condition is unreachable in Java')
                    with self.evaluating(False):
                        self.scoped_block()
                    self.env = before
                    return
                # The body was parsed and checked during a previous iteration.
                self.i = body_end
                return
            self.loop_iterations += 1
            if self.loop_iterations > 1024: self.fail('closed-loop iteration budget exceeded')
            self.scoped_block()
            body_end = self.i
            if all(self.env[n].value == v.value for n,v in before.items()):
                self.fail('closed loop has no state progress')

    def statement(self):
        self.statements += 1
        if self.statements > 10000 or len(self.lines) >= 20000:
            self.fail('closed-program statement budget exceeded')
        if self.accept('if'):
            self.branch(); return
        if self.accept('while'):
            self.closed_while(); return
        if self.peek() in ('final','int','long','boolean'):
            final = self.accept('final')
            kind = self.take()
            if kind not in ('int','long','boolean'): self.fail('unsupported local type')
            width = {'int':32,'long':64,'boolean':0}[kind]
            while True:
                name = self.name()
                if name in self.env or name == self.argument:
                    self.fail('duplicate local or parameter')
                self.take('=')
                self.assign(name, self.expression(), width,final=final)
                if final: self.final_names.add(name)
                if not self.accept(','): break
        elif self.accept('System'):
            self.take('.')
            self.take('out')
            self.take('.')
            method = self.take()
            if method not in ('print','println'): self.fail('unsupported output method')
            self.take('(')
            if self.peek() == ')':
                if method != 'println': self.fail('print requires an argument')
                self.lines.append('print()')
            else:
                value = self.expression()
                code = f'("true" if {value.code} else "false")' if value.width == 0 else value.code
                self.lines.append(f'print({code}'+ (', end="")' if method == 'print' else ')'))
            self.take(')')
        else:
            prefix = self.take() if self.peek() in ('++', '--') else None
            name = self.name()
            if name not in self.env or name in self.final_names:
                self.fail('assignment to unknown or final local: ' + name)
            previous = self.env[name]
            op = prefix or self.take()
            if op == '=':
                self.assign(name, self.expression(), previous.width)
            elif op in ('++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '<<=', '>>=', '>>>='):
                value = Value(32, 1, '1') if op in ('++', '--') else self.expression()
                result = self.operation(op[0] if op in ('++', '--') else op[:-1], previous, value)
                self.assign(name, result, previous.width, narrow=True)
            else:
                self.fail('unsupported statement operator ' + op)
        self.take(';')

    def program(self):
        for token in ('public', 'class'):
            self.take(token)
        self.name()
        for token in ('{', 'public', 'static', 'void', 'main', '(', 'String', '[', ']'):
            self.take(token)
        self.argument = self.name()
        self.take(')')
        self.take('{')
        while self.peek() != '}':
            self.statement()
        self.take('}')
        self.take('}')
        if self.peek() != '<eof>':
            self.fail('trailing source')
        return self.render()


def translate(source):
    try:
        return Parser(source).program()
    except RecursionError as exc:
        raise Unsupported('STRICT_JAVA_SUBSET_UNSUPPORTED: nesting limit') from exc
