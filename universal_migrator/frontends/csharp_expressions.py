"""Expressions in the portable C# grammar."""
import math
import re

from universal_migrator.legacy.frontend import Unsupported

from .csharp_grammar import _KEYWORDS, _OPS
from .csharp_lexer import (
    _DOUBLE,
    _INTEGER,
    _STRING_START,
    _decode_string_segment,
    _scan_string,
    lex_csharp,
)

_CSHARP_IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')


def args(self):
    out = []
    if self.take(')'):
        return out
    while True:
        out.append(self.expr())
        if not self.take(','):
            break
    self.need(')')
    return out


def string_expression(self, origin):
    token = origin.text
    prefix = _STRING_START.match(token)
    _, parts = _scan_string(token, prefix)
    verbatim = '@' in prefix[0]
    interpolated = '$' in prefix[0]
    values = []
    try:
        for is_expression, value in parts:
            if not is_expression:
                literal = _decode_string_segment(value, verbatim=verbatim, interpolated=interpolated)
                if literal:
                    values.append(('literal', 'str', literal))
                continue
            saved = self.tokens, self.i
            self.tokens, self.i = lex_csharp(value), 0
            try:
                expression = self.expr()
                if self.peek() in (',', ':'):
                    self.error('C# interpolation alignment and format clauses are unsupported')
                self.need('<eof>')
            finally:
                self.tokens, self.i = saved
            values.append(('text', expression))
    except Unsupported as err:
        raise Unsupported(f'line {origin.line}:{origin.col}: {err}') from err
    if not values:
        return ('literal', 'str', '')
    result = values[0]
    for value in values[1:]:
        result = ('binary', '+', result, value)
    return result


def _unary(self, op, operand):
    if op == '-' and self.in_checked:
        return ('checked_unary', op, operand)
    return ('unary', op, operand)


def _binary(self, op, left, right):
    if op in ('+', '-', '*', '/', '%') and (self.in_checked or op in ('/', '%')):
        return ('checked_binary', op, left, right)
    return ('binary', op, left, right)


def expr(self, minimum=0):
    origin = self.tokens[self.i]
    token = self.pop()
    if token in ('-', '!'):
        raw_next = self.peek()
        is_int_literal = bool(re.fullmatch(_INTEGER, raw_next))
        following = raw_next.replace('_', '').rstrip('lL').lstrip('0') if is_int_literal else ''
        if token == '-' and following == '9223372036854775808':
            self.pop()
            left = ('literal', 'int', -(1 << 63))
        elif token == '-' and following == '2147483648' and not raw_next.endswith(('l', 'L')):
            self.pop()
            left = ('literal', 'int32', -(1 << 31))
        else:
            left = self._unary('not' if token == '!' else '-', self.expr(80))
    elif token == '(':
        left = self.expr()
        self.need(')')
    elif token in ('true', 'false'):
        left = ('literal', 'bool', token == 'true')
    elif _STRING_START.match(token):
        left = self.string_expression(origin)
    elif token.startswith("'"):
        raise Unsupported(f'line {origin.line}:{origin.col}: C# char literals require a character type')
    elif re.fullmatch(_INTEGER, token):
        digits = token.replace('_', '').rstrip('lL').lstrip('0') or '0'
        if len(digits) > 19 or int(digits) >= (1 << 63):
            self.error('integer literal outside supported signed 64-bit syntax/domain')
        value = int(digits)
        if token[-1] in 'lL' or value >= (1 << 32):
            left = ('literal', 'int', value)
        elif value >= (1 << 31):
            self.error('unsigned 32-bit integer literals require an L suffix')
        else:
            left = ('literal', 'int32', value)
    elif re.fullmatch(_DOUBLE, token):
        value = float(token.replace('_', '').rstrip('dD'))
        if not math.isfinite(value):
            self.error('non-finite double literal')
        left = ('literal', 'float', value)
    elif token == 'int' and self.take('.'):
        if self.peek() in ('MinValue', 'MaxValue'):
            boundary = -(1 << 31) if self.pop() == 'MinValue' else (1 << 31) - 1
            left = ('literal', 'int32', boundary)
        else:
            self.error('unsupported int member')
    elif token == 'long' and self.take('.'):
        if self.peek() in ('MinValue', 'MaxValue'):
            boundary = -(1 << 63) if self.pop() == 'MinValue' else (1 << 63) - 1
            left = ('literal', 'int', boundary)
        else:
            self.need('Parse')
            self.need('(')
            value = self.expr()
            self.need(',')
            self.globalization_member('NumberStyles')
            self.need('.')
            self.need('AllowLeadingSign')
            self.need(',')
            self.globalization_member('CultureInfo')
            self.need('.')
            self.need('InvariantCulture')
            self.need(')')
            left = ('parse_i64', value)
    elif token in ('checked', 'unchecked'):
        previous = self.in_checked
        self.in_checked = token == 'checked'
        self.need('(')
        try:
            left = self.expr()
            self.need(')')
        finally:
            self.in_checked = previous
    elif token == 'new':
        element = self.pop()
        if element != 'long':
            self.error('only long[] arrays are supported')
        self.need('[')
        if self.take(']'):
            self.need('{')
            values = []
            if not self.take('}'):
                values.append(self.expr())
                while self.take(','):
                    if self.peek() == '}':
                        break
                    values.append(self.expr())
                self.need('}')
            left = ('list', tuple(values))
        else:
            size = self.expr()
            self.need(']')
            left = ('array_zeros', size)
    elif token == 'Array' and self.take('.'):
        if self.class_name == 'Array' or 'System' not in self.using_namespaces:
            self.error('System.Array binding required')
        self.use_member_name(token)
        member = self.pop()
        helper = {'IndexOf':'list_find', 'LastIndexOf':'list_rfind'}.get(member)
        if helper is None: self.error('unsupported System.Array value method')
        self.need('(')
        left = ('portable_array', helper, tuple(self.args()))
    elif token == 'Math' and self.take('.'):
        member = self.pop()
        if member not in ('Min', 'Max', 'Abs', 'Sign', 'Clamp'):
            self.error('unsupported System.Math method')
        self.need('(')
        intrinsic = {'Min': 'min', 'Max': 'max', 'Abs': 'abs', 'Sign': 'sign', 'Clamp': 'clamp'}[member]
        left = ('call', '__math_' + intrinsic, tuple(self.args()))
    elif token == 'string' and self.take('.'):
        member = self.pop()
        if member != 'IsNullOrEmpty':
            self.error('only string.IsNullOrEmpty is supported')
        self.need('(')
        value = self.expr()
        self.need(')')
        left = ('string_empty', value)
    else:
        if _CSHARP_IDENT_RE.fullmatch(token) and token not in _KEYWORDS:
            if self.take('('):
                self.use_member_name(token)
                left = ('call', token, tuple(self.args()))
            elif (self.workspace and not self.local_is_active(token) and self.peek() == '.'
                  and self.i + 2 < len(self.tokens)
                  and self.tokens[self.i + 2].text == '('):
                self.need('.')
                member = self.name()
                self.need('(')
                name = member
                if token != self.class_name:
                    name = f'{token}.{member}'
                    self.static_calls[name] = token, member
                left = ('call', name, tuple(self.args()))
            else:
                left = ('var', self.variable_name(token))
        else:
            self.error('expected expression')
    compared = False
    while True:
        if self.take('.'):
            member = self.pop()
            if member == 'Length':
                left = ('member_length', left)
            elif member == 'Equals':
                self.need('(')
                right = self.expr()
                self.need(')')
                left = ('string_equals', left, right)
            elif member == 'Replace':
                self.need('(')
                old = self.expr()
                self.need(',')
                new = self.expr()
                if self.take(','):
                    self.need('StringComparison')
                    self.need('.')
                    self.need('Ordinal')
                self.need(')')
                left = ('string_replace', left, old, new)
            elif member in ('Contains', 'StartsWith', 'EndsWith', 'IndexOf', 'LastIndexOf'):
                self.need('(')
                right = self.expr()
                if self.take(','):
                    self.need('StringComparison')
                    self.need('.')
                    self.need('Ordinal')
                elif member not in ('Contains',):
                    self.error(member + ' requires StringComparison.Ordinal for portable matching')
                self.need(')')
                kind = {'Contains': 'string_contains', 'StartsWith': 'string_starts_with',
                        'EndsWith': 'string_ends_with', 'IndexOf': 'string_index_of',
                        'LastIndexOf': 'string_last_index_of'}[member]
                left = (kind, left, right)
            else:
                self.error('unsupported string method')
            continue
        if self.take('['):
            index = self.expr()
            self.need(']')
            left = ('native_index', left, index)
            continue
        if self.peek() not in _OPS:
            break
        precedence, operator = _OPS[self.peek()]
        if precedence < minimum:
            break
        if precedence in (30, 40) and compared:
            self.error('chained comparisons are unsupported')
        compared |= precedence in (30, 40)
        self.pop()
        left = self._binary(operator, left, self.expr(precedence + 1))
    if minimum <= 5 and self.take('?'):
        yes = self.expr()
        self.need(':')
        no = self.expr(5)
        left = ('conditional', left, yes, no)
    return left
