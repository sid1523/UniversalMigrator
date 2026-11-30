"""Exact, closed Java integer entry-program subset lowered to standalone Python.

No source execution, no fallback to the legacy integer model. The same explicit
arithmetic contract used by the systems IR checks every operation. Only normal
termination is supported; exceptions, calls, inputs and control flow are rejected.
"""
from dataclasses import dataclass
import re

from frontend import Unsupported
import semantic_core as core

_TOKEN = re.compile(r'[ \t\f\r\n]+|//[^\r\n]*|/\*[\s\S]*?\*/|'
                    r'(?:0|[1-9][0-9]*)[lL]?|[A-Za-z_][A-Za-z_0-9]*|'
                    r'\+\+|--|[+*/%\-]=|[{}()\[\].;=+*/%\-]')
_OPS = {'+': (1, 'add'), '-': (1, 'sub'), '*': (2, 'mul'),
        '/': (2, 'div'), '%': (2, 'rem')}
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


class Parser:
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
        self.env = {}
        self.names = {}
        self.lines = []

    @staticmethod
    def fail(detail):
        raise Unsupported('STRICT_JAVA_SUBSET_UNSUPPORTED: ' + detail)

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
        if not re.fullmatch(r'(?:0|[1-9][0-9]*)[lL]?', token):
            self.fail('expected decimal integer literal')
        width = 64 if token[-1] in 'lL' else 32
        digits = token[:-1] if width == 64 else token
        if len(digits) > 19:
            self.fail('literal outside Java integer range')
        value = int(digits) * (-1 if negative else 1)
        typ = core.java_integer_semantics(width).type
        if not typ.lo <= value <= typ.hi:
            self.fail('literal outside Java integer range')
        return Value(width, value, str(value))

    def operation(self, op, a, b):
        width = max(a.width, b.width)
        sem = core.java_integer_semantics(width)
        try:
            value = core.integer_result(sem, _OPS[op][1], a.value, b.value)
        except core.SemanticError as exc:
            self.fail('exceptional execution is not modeled: ' + str(exc))
        if op in ('/', '%'):
            helper = '_java_div' if op == '/' else '_java_rem'
            expression = f'{helper}({a.code}, {b.code})'
        else:
            expression = f'({a.code} {op} {b.code})'
        # Keep each operation shallow enough for the target parser even when
        # the source groups hundreds of operations in one expression.
        temporary = f'_t{len(self.lines)}'
        self.lines.append(f'{temporary} = _java_wrap({expression}, {width})')
        return Value(width, value, temporary)

    def expression(self, minimum=1):
        if self.accept('-'):
            if re.fullmatch(r'[0-9]+[lL]?', self.peek()):
                left = self.literal(negative=True)
            else:
                operand = self.expression(3)
                left = self.operation('-', Value(operand.width, 0, '0'), operand)
        elif self.accept('+'):
            left = self.expression(3)
        elif self.accept('('):
            left = self.expression()
            self.take(')')
        elif self.peek()[0].isdigit():
            left = self.literal()
        else:
            name = self.name()
            if name not in self.env:
                self.fail('uninitialized or unsupported name: ' + name)
            left = self.env[name]
        while self.peek() in _OPS and _OPS[self.peek()][0] >= minimum:
            op = self.take()
            right = self.expression(_OPS[op][0] + 1)
            left = self.operation(op, left, right)
        return left

    def assign(self, name, value, width, *, narrow=False):
        if value.width > width and not narrow:
            self.fail('implicit narrowing assignment')
        typ = core.java_integer_semantics(width).type
        if value.width > width:
            value = Value(width, core._wrap(typ, value.value),
                          f'_java_wrap({value.code}, {width})')
        physical = self.names.setdefault(name, f'_j{len(self.names)}')
        self.lines.append(f'{physical} = {value.code}')
        self.env[name] = Value(width, value.value, physical)

    def statement(self):
        if self.peek() in ('int', 'long'):
            width = 32 if self.take() == 'int' else 64
            name = self.name()
            if name in self.env or name == self.argument:
                self.fail('duplicate local or parameter')
            self.take('=')
            self.assign(name, self.expression(), width)
        elif self.accept('System'):
            self.take('.')
            self.take('out')
            self.take('.')
            self.take('println')
            self.take('(')
            value = self.expression()
            self.take(')')
            self.lines.append(f'print({value.code})')
        else:
            prefix = self.take() if self.peek() in ('++', '--') else None
            name = self.name()
            if name not in self.env:
                self.fail('assignment to unknown local: ' + name)
            previous = self.env[name]
            op = prefix or self.take()
            if op == '=':
                self.assign(name, self.expression(), previous.width)
            elif op in ('++', '--', '+=', '-=', '*=', '/=', '%='):
                value = Value(32, 1, '1') if op in ('++', '--') else self.expression()
                result = self.operation(op[0], previous, value)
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
        return _RUNTIME + '\n'.join(self.lines) + '\n'


def translate(source):
    try:
        return Parser(source).program()
    except RecursionError as exc:
        raise Unsupported('STRICT_JAVA_SUBSET_UNSUPPORTED: nesting limit') from exc
