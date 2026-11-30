"""A deterministic C# scalar frontend.

Accepts a console class with static methods and Main, or top-level statements.
Translation uses the shared typed IR and emitter.
"""
import math
import re
from bisect import bisect_right
from dataclasses import dataclass, field

from frontend import Token, Unsupported
from rich import RichEmit, TypedIR, falls_through, native_array_update


_DIGITS = r'[0-9](?:_*[0-9])*'
_EXPONENT = rf'[eE][+-]?{_DIGITS}'
_INTEGER = rf'{_DIGITS}[lL]?'
_DOUBLE = rf'(?:(?:{_DIGITS})?\.{_DIGITS}(?:{_EXPONENT})?[dD]?|{_DIGITS}{_EXPONENT}[dD]?|{_DIGITS}[dD])'
_TOKEN = re.compile(
    rf'''[A-Za-z_][A-Za-z_0-9]*|{_DOUBLE}|{_INTEGER}|'''
    r'''\+\+|--|\+=|-=|==|!=|<=|>=|&&|\|\||=>|\?\?|\?\.|::|[+*/%<>=!.,:;(){}\[\]?&|^-]'''
)
_NEWLINE = re.compile(r'\r\n|[\r\n\x85\u2028\u2029]')
_STRING_START = re.compile(r'(?:\$@|@\$|\$|@)?"')
_CHARACTER = re.compile(r"'(?:[^'\\\r\n\x85\u2028\u2029]|\\[^\r\n\x85\u2028\u2029])*'")
_STRING_ESCAPE = re.compile(r'\\(?:x[0-9a-fA-F]{1,4}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)')
_SIMPLE_ESCAPES = {
    "'": "'", '"': '"', '\\': '\\', '0': '\0', 'a': '\a', 'b': '\b',
    'e': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v',
}
_TYPES = {'int': 'int', 'long': 'int', 'double': 'float', 'bool': 'bool', 'string': 'str'}
_STANDARD_NAMESPACES = {'System', 'System.Globalization', 'System.IO', 'System.Text', 'System.Threading', 'System.Threading.Tasks'}
_CLASS_MODIFIERS = {'partial', 'sealed', 'static'}
_OPS = {
    '||': (10, 'or'), '&&': (20, 'and'),
    '==': (30, '=='), '!=': (30, '!='),
    '<': (40, '<'), '>': (40, '>'), '<=': (40, '<='), '>=': (40, '>='),
    '+': (60, '+'), '-': (60, '-'), '*': (70, '*'), '/': (70, '/'), '%': (70, '%'),
}
_KEYWORDS = {
    'abstract', 'as', 'base', 'bool', 'break', 'byte', 'case', 'catch', 'char',
    'checked', 'class', 'const', 'continue', 'decimal', 'default', 'delegate',
    'do', 'double', 'else', 'enum', 'event', 'explicit', 'extern', 'false',
    'finally', 'fixed', 'float', 'for', 'foreach', 'goto', 'if', 'implicit',
    'in', 'int', 'interface', 'internal', 'is', 'lock', 'long', 'namespace',
    'new', 'null', 'object', 'operator', 'out', 'override', 'params', 'private',
    'protected', 'public', 'readonly', 'ref', 'return', 'sbyte', 'sealed',
    'short', 'sizeof', 'stackalloc', 'static', 'string', 'struct', 'switch',
    'this', 'throw', 'true', 'try', 'typeof', 'uint', 'ulong', 'unchecked',
    'unsafe', 'ushort', 'using', 'var', 'virtual', 'void', 'volatile', 'while',
}


def _comment_end(text, pos):
    if text.startswith('//', pos):
        newline = _NEWLINE.search(text, pos + 2)
        return newline.end() if newline else len(text)
    if text.startswith('/*', pos):
        end = text.find('*/', pos + 2)
        if end == -1:
            raise Unsupported('unterminated C# block comment')
        return end + 2
    return None


def _interpolation_end(text, pos):
    """Find the closing brace while respecting quotes and comments in an expression."""
    depth = 0
    while pos < len(text):
        comment = _comment_end(text, pos)
        if comment is not None:
            pos = comment
            continue
        prefix = _STRING_START.match(text, pos)
        if prefix:
            pos, _ = _scan_string(text, prefix)
            continue
        character = _CHARACTER.match(text, pos)
        if character:
            pos = character.end()
            continue
        if text[pos] == '{':
            depth += 1
        if text[pos] == '}':
            if not depth:
                return pos
            depth -= 1
        pos += 1
    raise Unsupported('unterminated C# interpolation')


def _scan_string(text, prefix):
    """Return the end of a quoted token and its text and expression spans."""
    verbatim = '@' in prefix[0]
    interpolated = '$' in prefix[0]
    pos = chunk_start = prefix.end()
    if not verbatim and text.startswith('""', pos):
        raise Unsupported('C# raw string literals are unsupported')
    parts = []
    while pos < len(text):
        char = text[pos]
        if char == '"':
            if verbatim and text.startswith('""', pos):
                pos += 2
                continue
            parts.append((False, text[chunk_start:pos]))
            return pos + 1, parts
        if not verbatim:
            if _NEWLINE.match(text, pos):
                raise Unsupported('newline in regular C# string')
            if char == '\\':
                if pos + 1 == len(text) or _NEWLINE.match(text, pos + 1):
                    raise Unsupported('invalid C# string escape')
                pos += 2
                continue
        if interpolated and char in '{}':
            if text.startswith(char * 2, pos):
                pos += 2
                continue
            if char == '}':
                raise Unsupported('unescaped closing brace in C# interpolation')
            end = _interpolation_end(text, pos + 1)
            parts.append((False, text[chunk_start:pos]))
            parts.append((True, text[pos + 1:end]))
            pos = chunk_start = end + 1
            continue
        pos += 1
    raise Unsupported('unterminated C# string literal')


def lex_csharp(text):
    """Tokenize the supported C# subset and preserve line/column diagnostics."""
    text = text.removeprefix('\ufeff')
    line_starts = [0] + [match.end() for match in _NEWLINE.finditer(text)]
    out = []
    pos = 0
    while pos < len(text):
        newline = _NEWLINE.match(text, pos)
        if newline:
            pos = newline.end()
            continue
        if text[pos] in ' \t\v\f':
            pos += 1
            continue
        start = pos
        line = bisect_right(line_starts, start)
        col = start - line_starts[line - 1] + 1
        try:
            comment = _comment_end(text, pos)
            if comment is not None:
                pos = comment
                continue
            prefix = _STRING_START.match(text, pos)
            if prefix:
                pos, _ = _scan_string(text, prefix)
            else:
                match = _TOKEN.match(text, pos) or _CHARACTER.match(text, pos)
                if not match:
                    raise Unsupported(f'unsupported C# character {text[pos]!r}')
                pos = match.end()
        except Unsupported as err:
            raise Unsupported(f'line {line}:{col}: {err}') from err
        out.append(Token(text[start:pos], line, col, col + pos - start))
    eof_line = len(line_starts) + (line_starts[-1] != len(text))
    return out + [Token('<eof>', eof_line)]


def _decode_string_segment(segment, *, verbatim, interpolated):
    def replace_escape(match):
        sequence = match[0][1:]
        if len(sequence) > 1:
            value = int(sequence[1:], 16)
            if value <= 0x10FFFF:
                return chr(value)
        elif sequence in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[sequence]
        raise Unsupported('invalid C# string escape ' + repr(match[0]))

    if interpolated:
        segment = segment.replace('{{', '{').replace('}}', '}')
    decoded = segment.replace('""', '"') if verbatim else _STRING_ESCAPE.sub(replace_escape, segment)
    if '\0' in decoded:
        raise Unsupported('NUL in C# strings is outside the portable subset')
    try:
        # C# strings contain UTF-16 code units. Normalize a valid escaped
        # surrogate pair to the same scalar as its direct Unicode spelling.
        return decoded.encode('utf-16-le', 'surrogatepass').decode('utf-16-le')
    except UnicodeDecodeError as err:
        raise Unsupported('unpaired UTF-16 surrogate in C# string') from err


@dataclass
class _LocalScope:
    bindings: dict[str, str] = field(default_factory=dict)
    descendant_names: set[str] = field(default_factory=set)
    member_references: set[str] = field(default_factory=set)


class CSharpParser:
    """Parse a supported C# console program."""
    lang = 'csharp'

    def __init__(self, text):
        self.tokens = lex_csharp(text)
        self.i = 0
        self.funcs = []
        self.main = None
        self.imports = {}
        self.using_namespaces = set()
        self.local_scopes = []
        # Interpolation expressions also reference source identifiers. Reserve
        # their spellings before introducing any synthetic local names.
        self.used_identifiers = set(re.findall(r'[A-Za-z_][A-Za-z_0-9]*', text))
        self.synthetic_counter = 0
        self.class_name = None
        self.loop_stack = []

    def peek(self):
        return self.tokens[self.i].text

    def error(self, message):
        token = self.tokens[self.i]
        raise Unsupported(f'line {token.line}:{token.col}: {message} (at {token.text!r})')

    def pop(self):
        token = self.peek()
        if token == '<eof>':
            self.error('unexpected end of C# input')
        self.i += 1
        return token

    def take(self, token):
        if self.peek() == token:
            self.i += 1
            return True
        return False

    def need(self, token):
        if not self.take(token):
            self.error(f'expected {token}')

    def name(self):
        token = self.peek()
        if (not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', token)
                or token in _KEYWORDS):
            self.error('expected supported identifier')
        return self.pop()

    def type(self):
        source_type = self.peek()
        out = _TYPES.get(source_type)
        if out is None:
            self.error('expected long, int, double, bool, or string')
        self.pop()
        if source_type in ('int', 'long') and self.take('['):
            self.need(']')
            return 'list'
        return out

    def variable_name(self, name):
        """Return the method-wide IR name of a visible source local."""
        for scope in reversed(self.local_scopes):
            if name in scope.bindings:
                return scope.bindings[name]
        return name

    def local_is_active(self, name):
        return any(name in scope.bindings for scope in self.local_scopes)

    def declare_local(self, name, *, for_initializer=False):
        if self.local_is_active(name):
            if for_initializer:
                self.error('for-local shadows an active local or parameter')
            self.error('local declaration shadows an active local or parameter')
        scope = self.local_scopes[-1]
        if name in scope.descendant_names:
            self.error('local declaration conflicts with a local in a nested scope')
        if name in scope.member_references:
            self.error('local shadows a member name already used in its scope')
        ir_name = name
        if for_initializer or len(self.local_scopes) > 2:
            ir_name = self.synthetic_variable('for' if for_initializer else 'local')
        scope.bindings[name] = ir_name
        return ir_name

    def close_local_scope(self):
        scope = self.local_scopes.pop()
        if self.local_scopes:
            parent = self.local_scopes[-1]
            parent.descendant_names.update(scope.bindings, scope.descendant_names)
            parent.member_references.update(scope.member_references)

    def use_member_name(self, name):
        if self.local_is_active(name):
            self.error('cannot use a scalar local or parameter as a member name')
        if self.local_scopes:
            self.local_scopes[-1].member_references.add(name)

    def synthetic_variable(self, kind):
        """Give narrow-scope locals private names before flattening the IR."""
        while True:
            candidate = f'__um_csharp_{kind}_{self.synthetic_counter}'
            self.synthetic_counter += 1
            if candidate not in self.used_identifiers:
                self.used_identifiers.add(candidate)
                return candidate

    @staticmethod
    def always_returns(body):
        """Whether the last statement in a block returns on every path."""
        if not body:
            return False
        last = body[-1]
        if last[0] == 'return':
            return True
        return (
            last[0] == 'if'
            and bool(last[3])
            and CSharpParser.always_returns(last[2])
            and CSharpParser.always_returns(last[3])
        )

    @staticmethod
    def update_for_continue(body, update):
        out = []
        for node in body:
            if node[0] == 'continue' and update is not None:
                out.extend((('set', update[0], None, update[1]), node))
            elif node[0] == 'if':
                out.append(('if', node[1], CSharpParser.update_for_continue(node[2], update),
                            CSharpParser.update_for_continue(node[3], update)))
            elif node[0] in ('while', 'do_while'):
                out.append(node)
            else:
                out.append(node)
        return out

    @staticmethod
    def has_declaration(body):
        for node in body:
            if node[0] == 'decl':
                return True
            if node[0] == 'if' and (CSharpParser.has_declaration(node[2]) or CSharpParser.has_declaration(node[3])):
                return True
            if node[0] in ('while', 'do_while') and CSharpParser.has_declaration(node[2]):
                return True
        return False

    def lower_array_foreach(self, array, array_temp, index_temp, item_name, body):
        zero = ('literal', 'int', 0)
        one = ('literal', 'int', 1)
        increment = ('binary', '+', ('var', index_temp), one)
        loop_body = [('decl', item_name, 'int', ('native_index', ('var', array_temp), ('var', index_temp))), *body]
        loop_body = self.update_for_continue(loop_body, (index_temp, increment))
        if falls_through(loop_body):
            loop_body.append(('set', index_temp, None, increment))
        condition = ('binary', '<', ('var', index_temp), ('array_length', ('var', array_temp)))
        return [('decl', array_temp, 'list', array), ('decl', index_temp, 'int', zero), ('while', condition, loop_body)]

    def lower_array_fill(self, array, value):
        array_temp = self.synthetic_variable('fill_array')
        value_temp = self.synthetic_variable('fill_value')
        index_temp = self.synthetic_variable('fill_index')
        zero = ('literal', 'int', 0)
        one = ('literal', 'int', 1)
        increment = ('set', index_temp, None, ('binary', '+', ('var', index_temp), one))
        condition = ('binary', '<', ('var', index_temp), ('array_length', ('var', array_temp)))
        body = [('native_store', array_temp, ('var', index_temp), ('var', value_temp)), increment]
        return [('decl', array_temp, 'list', array), ('decl', value_temp, None, value),
                ('decl', index_temp, 'int', zero), ('while', condition, body)]

    def lower_array_copy(self, args):
        names = [self.synthetic_variable('copy_arg') for _ in args]
        declarations = [('decl', name, None, value) for name, value in zip(names, args)]
        return declarations + [('array_copy', *(('var', name) for name in names))]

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
                inner = CSharpParser(value)
                inner.local_scopes = self.local_scopes
                expression = inner.expr()
                if inner.peek() in (',', ':'):
                    inner.error('C# interpolation alignment and format clauses are unsupported')
                inner.need('<eof>')
                values.append(('text', expression))
        except Unsupported as err:
            raise Unsupported(f'line {origin.line}:{origin.col}: {err}') from err
        if not values:
            return ('literal', 'str', '')
        result = values[0]
        for value in values[1:]:
            result = ('binary', '+', result, value)
        return result

    def expr(self, minimum=0):
        origin = self.tokens[self.i]
        token = self.pop()
        if token in ('-', '!'):
            following = self.peek().replace('_', '').rstrip('lL').lstrip('0')
            if token == '-' and following == '9223372036854775808':
                self.pop()
                left = ('literal', 'int', -(1 << 63))
            else:
                left = ('unary', 'not' if token == '!' else '-', self.expr(80))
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
            left = ('literal', 'int', int(digits))
        elif re.fullmatch(_DOUBLE, token):
            value = float(token.replace('_', '').rstrip('dD'))
            if not math.isfinite(value):
                self.error('non-finite double literal')
            left = ('literal', 'float', value)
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
        elif token == 'checked':
            self.need('(')
            left = self.expr()
            self.need(')')
        elif token == 'new':
            element = self.pop()
            if element not in ('int', 'long'):
                self.error('only int[] and long[] are supported')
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
            if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', token) and token not in _KEYWORDS:
                if self.take('('):
                    self.use_member_name(token)
                    left = ('call', token, tuple(self.args()))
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
            if precedence == 30 and compared:
                self.error('chained comparisons are unsupported')
            compared |= precedence == 30
            self.pop()
            left = ('binary', operator, left, self.expr(precedence + 1))
        if minimum <= 5 and self.take('?'):
            yes = self.expr()
            self.need(':')
            no = self.expr(5)
            left = ('conditional', left, yes, no)
        return left

    def block(self):
        self.need('{')
        self.local_scopes.append(_LocalScope())
        out = []
        while not self.take('}'):
            if self.peek() == '<eof>':
                self.error('unterminated block')
            out.extend(self.statement())
        self.close_local_scope()
        return out

    def embedded_statement(self):
        """Parse a C# embedded statement, which excludes local declarations."""
        if self.peek() in _TYPES or self.peek() == 'var':
            self.error('local declarations in control-flow bodies require braces')
        return self.statement()

    def statement(self):
        if self.take(';'):
            return []
        if self.peek() in ('break', 'continue'):
            control = self.pop()
            if not self.loop_stack:
                self.error(control + ' outside loop')
            if control == 'continue' and not any(kind in ('while', 'do', 'for', 'foreach') for kind in self.loop_stack):
                self.error('continue outside loop')
            if control == 'break' and self.loop_stack[-1] == 'switch':
                self.error('break must end a switch case directly or occur in a loop')
            self.need(';')
            return [(control,)]
        if self.take('{'):
            self.i -= 1
            return self.block()
        if self.take('if'):
            self.need('(')
            cond = self.expr()
            self.need(')')
            yes = self.embedded_statement()
            no = []
            if self.take('else'):
                if self.peek() == 'if':
                    no = self.statement()
                else:
                    no = self.embedded_statement()
            return [('if', cond, yes, no)]
        if self.take('while'):
            self.need('(')
            cond = self.expr()
            self.need(')')
            self.loop_stack.append('while')
            try:
                body = self.embedded_statement()
            finally:
                self.loop_stack.pop()
            return [('while', cond, body)]
        if self.take('do'):
            self.loop_stack.append('do')
            try:
                body = self.embedded_statement()
            finally:
                self.loop_stack.pop()
            self.need('while')
            self.need('(')
            cond = self.expr()
            self.need(')')
            self.need(';')
            return [('do_while', cond, body)]
        if self.take('switch'):
            self.need('(')
            selector = self.expr()
            self.need(')')
            if selector[0] != 'var':
                self.error('switch selector must be an integer or string variable')
            self.need('{')
            cases = []
            default = None
            labels = set()
            self.loop_stack.append('switch')
            try:
                while not self.take('}'):
                    if self.take('case'):
                        label = self.expr()
                        if label[0] == 'unary' and label[1] == '-' and label[2][0] == 'literal' and label[2][1] == 'int':
                            label = ('literal', 'int', -label[2][2])
                        if label[0] != 'literal' or label[1] not in ('int', 'str'):
                            self.error('switch labels must be integer or string literals')
                        if label[2] in labels:
                            self.error('duplicate switch case')
                        labels.add(label[2])
                        self.need(':')
                        body = []
                        terminated = False
                    elif self.take('default'):
                        if default is not None:
                            self.error('duplicate default label')
                        self.need(':')
                        label = None
                        body = []
                        terminated = False
                    else:
                        self.error('expected case or default label')
                    while self.peek() not in ('case', 'default', '}'):
                        if self.peek() == 'break':
                            self.pop()
                            self.need(';')
                            terminated = True
                            break
                        body.extend(self.statement())
                    if self.has_declaration(body):
                        self.error('switch case declarations are unsupported')
                    if not terminated and not self.always_returns(body):
                        self.error('each switch case must end with break or return')
                    if label is None:
                        default = body
                    else:
                        cases.append((label, body))
            finally:
                self.loop_stack.pop()
            if not cases and default is None:
                self.error('switch requires at least one case')
            fallback = default or []
            for label, body in reversed(cases):
                condition = ('string_equals', selector, label) if label[1] == 'str' else ('binary', '==', selector, label)
                fallback = [('if', condition, body, fallback)]
            return fallback
        if self.take('foreach'):
            self.need('(')
            declared_type = None if self.take('var') else self.type()
            if declared_type not in (None, 'int'):
                self.error('foreach currently requires an integer array element')
            source_name = self.name()
            self.need('in')
            array = self.expr()
            self.need(')')
            array_temp = self.synthetic_variable('foreach_array')
            index_temp = self.synthetic_variable('foreach_index')
            self.local_scopes.append(_LocalScope())
            item_name = self.declare_local(source_name)
            self.loop_stack.append('foreach')
            try:
                body = self.embedded_statement()
            finally:
                self.loop_stack.pop()
                self.close_local_scope()
            return self.lower_array_foreach(array, array_temp, index_temp, item_name, body)
        if self.take('for'):
            self.need('(')
            prefix = []
            loop_ir_name = None
            self.local_scopes.append(_LocalScope())

            if self.peek() in _TYPES or self.peek() == 'var':
                declared_type = None if self.take('var') else self.type()
                loop_ir_name = self.declare_local(self.name(), for_initializer=True)
                self.need('=')
                initial = self.expr()
                prefix.append(('decl', loop_ir_name, declared_type, initial))
                if self.peek() == ',':
                    self.error('multiple for initializers are unsupported')
                self.need(';')
            elif not self.take(';'):
                loop_ir_name = self.variable_name(self.name())
                self.need('=')
                initial = self.expr()
                prefix.append(('set', loop_ir_name, None, initial))
                if self.peek() == ',':
                    self.error('multiple for initializers are unsupported')
                self.need(';')

            if self.peek() == ';':
                self.error('for loops without a condition are unsupported')
            condition = self.expr()
            self.need(';')

            update = None
            if self.peek() != ')':
                update_name, update = self.for_update()
                if loop_ir_name is not None and update_name != loop_ir_name:
                    self.error('for initializer and iterator must update the same variable')
                if self.peek() == ',':
                    self.error('multiple for iterators are unsupported')
            self.need(')')
            self.loop_stack.append('for')
            try:
                body = self.embedded_statement()
            finally:
                self.loop_stack.pop()
            self.close_local_scope()
            # A for-continue executes its iterator before the next test.
            body = self.update_for_continue(body, (update_name, update) if update is not None else None)
            # The shared IR has no for node, so append the iterator on normal
            # completion and let break/return leave it untouched.
            if update is not None and falls_through(body):
                body.append(('set', update_name, None, update))
            prefix.append(('while', condition, body))
            return prefix
        if self.take('return'):
            value = self.expr()
            self.need(';')
            return [('return', value)]
        if self.peek() == 'Array' and self.tokens[self.i + 1].text == '.':
            if self.class_name == 'Array':
                self.error('Array refers to the current class in this scope')
            self.use_member_name(self.pop())
            self.need('.')
            method = self.pop()
            self.need('(')
            if method == 'Fill':
                array = self.expr()
                self.need(',')
                value = self.expr()
                self.need(')')
                self.need(';')
                return self.lower_array_fill(array, value)
            if method == 'Copy':
                args = self.args()
                self.need(';')
                if len(args) != 5:
                    self.error('Array.Copy requires source, source index, target, target index, and count')
                return self.lower_array_copy(args)
            self.error('only Array.Fill and the five-argument Array.Copy are supported')
        if self.peek() == 'Console' and self.tokens[self.i + 1].text == '.':
            if self.class_name == 'Console':
                self.error('Console refers to the current class in this scope')
            self.use_member_name(self.pop())
            self.need('.')
            method = self.pop()
            if method not in ('Write', 'WriteLine'):
                self.error('only Console.Write and Console.WriteLine are supported')
            self.need('(')
            if method == 'WriteLine' and self.take(')'):
                self.need(';')
                return [('print', ('literal', 'str', ''))]
            value = self.expr()
            self.need(')')
            self.need(';')
            return [('print' if method == 'WriteLine' else 'write', value)]
        if self.peek() in _TYPES or self.peek() == 'var':
            declared_type = None if self.take('var') else self.type()
            name = self.declare_local(self.name())
            self.need('=')
            value = self.expr()
            self.need(';')
            return [('decl', name, declared_type, value)]
        if self.peek() in ('++', '--'):
            update_name, value = self.for_update()
            self.need(';')
            return [('set', update_name, None, value)]
        start = self.i
        name = self.name()
        if self.peek() in ('++', '--', '+=', '-='):
            self.i = start
            update_name, value = self.for_update()
            self.need(';')
            return [('set', update_name, None, value)]
        if self.take('['):
            index = self.expr()
            self.need(']')
            name = self.variable_name(name)
            if self.peek() in ('++', '--', '+=', '-='):
                operator = self.pop()
                value = ('literal', 'int', 1) if operator in ('++', '--') else self.expr()
                self.need(';')
                return native_array_update(name, index, operator[0], value, self.synthetic_variable('array_index'),
                                           self.synthetic_variable('array_previous'))
            self.need('=')
            value = self.expr()
            self.need(';')
            return [('native_store', name, index, value)]
        name = self.variable_name(name)
        self.need('=')
        value = self.expr()
        self.need(';')
        return [('set', name, None, value)]

    def for_update(self):
        """Parse the supported single-variable C# for-iterator forms."""
        prefix = self.take('++') or self.take('--')
        if prefix:
            operator = self.tokens[self.i - 1].text
            source_name = self.name()
            name = self.variable_name(source_name)
            operation = '+' if operator == '++' else '-'
            value = ('binary', operation, ('var', name), ('literal', 'int', 1))
            return name, value

        source_name = self.name()
        name = self.variable_name(source_name)
        if self.take('++') or self.take('--'):
            operator = self.tokens[self.i - 1].text
            operation = '+' if operator == '++' else '-'
            value = ('binary', operation, ('var', name), ('literal', 'int', 1))
            return name, value
        if self.take('+=') or self.take('-='):
            operator = self.tokens[self.i - 1].text
            value = ('binary', '+' if operator == '+=' else '-', ('var', name), self.expr())
            return name, value
        self.need('=')
        return name, self.expr()

    def parameters(self):
        self.need('(')
        out = []
        if self.take(')'):
            return out
        while True:
            ty = self.type()
            name = self.name()
            out.append((name, ty))
            if not self.take(','):
                break
        self.need(')')
        return out

    def qualified_name(self):
        names = [self.name()]
        while self.take('.'):
            names.append(self.name())
        return '.'.join(names)

    def using_directives(self):
        while self.take('using'):
            name = self.qualified_name()
            if name not in _STANDARD_NAMESPACES:
                self.error('unsupported C# using namespace ' + name)
            self.need(';')
            self.using_namespaces.add(name)

    def globalization_member(self, name):
        if self.take('System'):
            self.need('.')
            self.need('Globalization')
            self.need('.')
        elif 'System.Globalization' not in self.using_namespaces:
            self.error('invariant long.Parse requires using System.Globalization or a fully qualified name')
        self.need(name)

    def method_body(self, params, *, entry=False):
        self.local_scopes = [_LocalScope({name: name for name, _ in params})]
        if self.take('=>'):
            if entry:
                body = self.statement()
            else:
                body = [('return', self.expr())]
                self.need(';')
        else:
            body = self.block()
        self.local_scopes = []
        return body

    def program(self):
        self.using_directives()
        namespace_block = False
        if self.take('namespace'):
            self.qualified_name()
            if not self.take(';'):
                self.need('{')
                namespace_block = True
            self.using_directives()
        elif self.peek() not in {'class', 'public', 'internal', '<eof>'} | _CLASS_MODIFIERS:
            self.local_scopes = [_LocalScope({'args': 'args'})]
            self.main = []
            while self.peek() != '<eof>':
                self.main.extend(self.statement())
            self.local_scopes = []
            self.need('<eof>')
            return self
        if self.peek() in ('public', 'internal'):
            self.pop()
        modifiers = set()
        while self.peek() in _CLASS_MODIFIERS:
            modifier = self.pop()
            if modifier in modifiers:
                self.error('duplicate C# class modifier ' + modifier)
            modifiers.add(modifier)
        if {'static', 'sealed'} <= modifiers:
            self.error('static C# classes cannot declare sealed')
        self.need('class')
        self.class_name = self.name()
        self.need('{')
        saw_main = False
        while not self.take('}'):
            if self.peek() == '<eof>':
                self.error('unterminated class')
            if self.peek() in ('public', 'private', 'internal', 'protected'):
                self.pop()
            self.need('static')
            if self.peek() == 'async':
                self.error('async methods require C# task lowering')
            if self.peek() == 'void':
                self.pop()
                method = self.name()
                if method != 'Main' or saw_main:
                    self.error('only one static void Main entry point is supported')
                self.need('(')
                main_parameters = []
                if not self.take(')'):
                    self.need('string')
                    self.need('[')
                    self.need(']')
                    arg = self.name()
                    main_parameters.append((arg, None))
                    self.need(')')
                self.main = self.method_body(main_parameters, entry=True)
                saw_main = True
            else:
                result = self.type()
                name = self.name()
                params = self.parameters()
                body = self.method_body(params)
                if name == 'Main':
                    self.error('Main must return void')
                self.funcs.append((name, params, result, body))
        if namespace_block:
            self.need('}')
        if not saw_main:
            self.error('missing static void Main entry point')
        self.need('<eof>')
        return self


class CSharpEmit(RichEmit):
    """Compatibility entry point for the shared C# backend."""

    def __init__(self):
        super().__init__('csharp')


def translate_csharp(source, target, *, optimize_ir=True):
    """Translate the supported C# subset to an existing target or to C#.

    The caller is responsible for registering ``csharp`` as a source and
    ``csharp`` as a target in the CLI language choices.
    """
    parsed = CSharpParser(source).program()
    ir = TypedIR({'entry': parsed}, 'entry')
    if optimize_ir:
        from optimizer import optimize_typed
        optimize_typed(ir)
    if target not in ('python', 'c', 'cpp', 'java', 'rust', 'csharp'):
        raise Unsupported('unknown target language: ' + target)
    return RichEmit(target).render(ir)
