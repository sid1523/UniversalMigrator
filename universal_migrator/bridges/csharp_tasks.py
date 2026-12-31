"""Lower sequential C# console Task programs to Python with a small BCL mapping."""

import re
from dataclasses import dataclass

from universal_migrator.frontends.csharp import (
    _CLASS_MODIFIERS,
    _INTEGER,
    _STRING_START,
    CSharpParser,
    _decode_string_segment,
    _scan_string,
)

_NUMERIC = {'int', 'long'}
_TYPES = _NUMERIC | {'bool', 'string', 'byte', 'char'}
_ARRAYS = {'string[]', 'byte[]', 'char[]'}
_STATICS = {'Console', 'Encoding', 'File', 'FileAccess', 'FileMode', 'FileShare', 'SeekOrigin', 'Task'}
_FIELDS = {
    'Console.OutputEncoding': ('encoding', '_cs_console.output_encoding'),
    'Encoding.UTF8': ('encoding', '"utf-8"'),
    'FileMode.Open': ('file-mode', '1'),
    'FileAccess.Read': ('file-access', '1'),
    'FileShare.Read': ('file-share', '1'),
    'FileShare.ReadWrite': ('file-share', '3'),
    'FileShare.Delete': ('file-share', '4'),
    'SeekOrigin.Begin': ('seek-origin', '0'),
}
_CALLS = {
    'Console.WriteLine': (('string',), 'void', '_cs_console.line'),
    'Console.Error.WriteLine': (('string',), 'void', '_cs_console.error_line'),
    'Console.Write': (('char[]', 'int', 'int'), 'void', '_cs_console.write'),
    'File.Exists': (('string',), 'bool', '_cs_file_exists'),
    'Task.Delay': (('int', 'token'), 'task:void', '_cs_delay'),
}
_CTOR = {
    'CancellationTokenSource': ((), 'token-source', '_CSCancellationSource'),
    'FileInfo': (('string',), 'file-info', '_CSFileInfo'),
    'FileStream': (('string', 'file-mode', 'file-access', 'file-share'), 'stream', '_CSFileStream'),
}
_MEMBERS = {
    ('token-source', 'Token'): ('token', 'Token'),
    ('token', 'IsCancellationRequested'): ('bool', 'IsCancellationRequested'),
    ('cancel-event', 'Cancel'): ('bool', 'Cancel'),
    ('file-info', 'Length'): ('long', 'Length'),
    ('stream', 'Length'): ('long', 'Length'),
}
_METHODS = {
    ('token-source', 'Cancel'): ((), 'void', 'Cancel'),
    ('encoding', 'GetDecoder'): ((), 'decoder', None),
    ('decoder', 'Reset'): ((), 'void', 'Reset'),
    ('decoder', 'GetChars'): (('byte[]', 'int', 'int', 'char[]', 'int'), 'int', 'GetChars'),
    ('stream', 'Seek'): (('long', 'seek-origin'), 'long', 'Seek'),
    ('stream', 'ReadAsync'): (('byte[]', 'int', 'int', 'token'), 'task:int', 'ReadAsync'),
}
_OPS = {
    '||': 10, '&&': 20, '|': 25, '==': 30, '!=': 30,
    '<': 40, '>': 40, '<=': 40, '>=': 40, '+': 60, '-': 60, '*': 70,
}


@dataclass(frozen=True)
class _Value:
    code: str
    kind: str
    local: bool = False
    writable: bool = False
    invocation: bool = False
    when_true: frozenset[str] = frozenset()
    when_false: frozenset[str] = frozenset()

    @property
    def assigned(self):
        return self.when_true & self.when_false


@dataclass(frozen=True)
class _Method:
    name: str
    params: tuple
    result: str
    asynchronous: bool
    body_index: int


def _indent(lines):
    return ['    ' + line for line in lines or ['pass']]


def _compatible(expected, actual):
    return actual == expected or (expected == 'long' and actual == 'int')


class _TaskParser(CSharpParser):
    def __init__(self, text):
        super().__init__(text)
        self.methods = {}
        self.scopes = []
        self.initialized = set()
        self.dispose = []
        self.loop_depth = 0
        self.result = None
        self.handler = False

    def csharp_type(self):
        kind = self.peek()
        if kind not in _TYPES:
            self.error('unsupported C# task-subset type')
        self.pop()
        if self.take('['):
            self.need(']')
            kind += '[]'
        if kind not in (_TYPES - {'byte', 'char'}) | _ARRAYS:
            self.error('unsupported C# task-subset type ' + kind)
        return kind

    def headers(self):
        self.using_directives()
        block_namespace = False
        if self.take('namespace'):
            self.qualified_name()
            if not self.take(';'):
                self.need('{')
                block_namespace = True
            self.using_directives()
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
        class_name = self.name()
        if class_name in _STATICS or class_name in _CTOR:
            self.error('class name shadows a mapped .NET type')
        self.need('{')
        while not self.take('}'):
            if self.peek() in ('public', 'private', 'internal', 'protected'):
                self.pop()
            self.need('static')
            asynchronous = self.take('async')
            if asynchronous:
                self.need('Task')
                result = 'void'
                if self.take('<'):
                    result = self.csharp_type()
                    self.need('>')
            else:
                result = 'void' if self.take('void') else self.csharp_type()
            name = self.name()
            if name in self.methods:
                self.error('C# method overloads are outside the Task subset')
            self.need('(')
            params = []
            if not self.take(')'):
                while True:
                    kind = self.csharp_type()
                    parameter = self.name()
                    if any(existing == parameter for existing, _ in params):
                        self.error('duplicate C# method parameter')
                    params.append((parameter, kind))
                    if not self.take(','):
                        break
                self.need(')')
            self.methods[name] = _Method(name, tuple(params), result, asynchronous, self.i)
            self.need('{')
            depth = 1
            while depth:
                token = self.pop()
                depth += (token == '{') - (token == '}')
        if block_namespace:
            self.need('}')
        self.need('<eof>')
        main = self.methods.get('Main')
        if main is None or not main.asynchronous or main.result not in ('void', 'int'):
            self.error('expected async Task or Task<int> Main')
        if tuple(kind for _, kind in main.params) not in ((), ('string[]',)):
            self.error('Main accepts no parameters or string[] arguments')
        return main

    def bind(self, name, kind):
        if name in self.scopes[-1] or any(name in scope for scope in self.scopes[:-1]):
            self.error('duplicate or shadowing C# local ' + name)
        value = _Value(self.synthetic_variable('task_' + name), kind, local=True, writable=True)
        self.scopes[-1][name] = value
        return value

    def lookup(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def read(self, value):
        if value.local and value.code not in self.initialized:
            self.error('use of unassigned C# local')
        if value.kind.startswith('task:'):
            self.error('C# Task results must be awaited directly')
        if value.kind in ('path', 'void'):
            self.error('expected a C# value')
        return value

    def expect(self, value, kind):
        self.read(value)
        if not _compatible(kind, value.kind):
            self.error(f'expected {kind}, got {value.kind}')
        return value

    def args(self):
        self.need('(')
        values = []
        if not self.take(')'):
            while True:
                values.append(self.expr())
                if not self.take(','):
                    break
            self.need(')')
        return values

    def call(self, params, result, method):
        args = self.args()
        if len(params) != len(args):
            self.error('argument count does not match mapped C# method')
        for param, value in zip(params, args):
            self.expect(value, param)
        return _Value(f'{method}({", ".join(arg.code for arg in args)})', result, invocation=True)

    def string(self, token):
        prefix = _STRING_START.match(token)
        _, segments = _scan_string(token, prefix)
        pieces = []
        for expression, payload in segments:
            if expression:
                # Use the same bindings for holes, but restore the enclosing
                # token stream even if the interpolation is rejected.
                from universal_migrator.frontends.csharp import lex_csharp
                saved = self.tokens, self.i
                self.tokens, self.i = lex_csharp(payload), 0
                try:
                    value = self.read(self.expr())
                    self.need('<eof>')
                finally:
                    self.tokens, self.i = saved
                if value.kind not in _NUMERIC | {'bool', 'string'}:
                    self.error('interpolation requires an integer, bool, or string')
                pieces.append(f'str({value.code})')
            else:
                pieces.append(repr(_decode_string_segment(
                    payload, verbatim='@' in prefix[0], interpolated='$' in prefix[0],
                )))
        return _Value('(' + ' + '.join(pieces) + ')', 'string')

    def primary(self):
        token = self.pop()
        if token == '(':
            value = self.expr()
            if self.take('='):
                if not value.local or self.handler:
                    self.error('assignment expressions require a local variable')
                right = self.expect(self.expr(), value.kind)
                written = frozenset({value.code})
                value = _Value(f'({value.code} := {right.code})', value.kind,
                               when_true=right.when_true | written, when_false=right.when_false | written)
            self.need(')')
            return value
        if token == 'new':
            name = self.pop()
            if name in ('byte', 'char') and self.take('['):
                length = self.expect(self.expr(), 'int')
                self.need(']')
                return _Value(f'_cs_array({name!r}, {length.code})', name + '[]', invocation=True)
            constructor = _CTOR.get(name)
            if constructor is None:
                self.error(f'unsupported C# construction of {name}')
            return self.call(*constructor)
        if _STRING_START.match(token):
            return self.string(token)
        if token in ('true', 'false'):
            return _Value(token.title(), 'bool')
        if re.fullmatch(_INTEGER, token):
            digits = token.rstrip('lL').replace('_', '').lstrip('0') or '0'
            if len(digits) > 19 or int(digits) >= 1 << 63:
                self.error('C# integer literal outside signed 64-bit subset')
            number = int(digits)
            kind = 'long' if token[-1] in 'lL' or number >= 1 << 31 else 'int'
            return _Value(str(number), kind)
        self.i -= 1
        name = self.name()
        local = self.lookup(name)
        if local is not None:
            return local
        method = self.methods.get(name)
        if method is not None and self.peek() == '(':
            kind = ('task:' if method.asynchronous else '') + method.result
            return self.call(tuple(ty for _, ty in method.params), kind, '_cs_f_' + name)
        if name in _STATICS:
            return _Value(name, 'path')
        self.error('unknown name in C# Task subset ' + name)

    def postfix(self):
        value = self.primary()
        while True:
            if self.take('.'):
                name = self.name()
                if value.kind == 'path':
                    path = f'{value.code}.{name}'
                    if path in _CALLS:
                        value = self.call(*_CALLS[path])
                    elif path in _FIELDS:
                        kind, code = _FIELDS[path]
                        value = _Value(code, kind, writable=path == 'Console.OutputEncoding')
                    else:
                        value = _Value(path, 'path')
                    continue
                self.read(value)
                key = value.kind, name
                if key in _METHODS:
                    params, result, method = _METHODS[key]
                    if method is None:
                        self.need('(')
                        self.need(')')
                        value = _Value(f'_CSDecoder({value.code})', result, invocation=True)
                    else:
                        value = self.call(params, result, f'({value.code}).{method}')
                elif key in _MEMBERS:
                    kind, field = _MEMBERS[key]
                    value = _Value(f'({value.code}).{field}', kind, writable=key == ('cancel-event', 'Cancel'))
                elif name == 'Length' and value.kind in _ARRAYS:
                    value = _Value(f'len({value.code})', 'int')
                elif name == 'Message' and value.kind == 'exception':
                    value = _Value(f'str({value.code})', 'string')
                else:
                    self.error(f'unsupported C# member {value.kind}.{name}')
            elif self.take('['):
                self.read(value)
                if value.kind not in _ARRAYS:
                    self.error('C# indexing requires a supported array')
                index = self.expect(self.expr(), 'int')
                self.need(']')
                value = _Value(f'_cs_index({value.code}, {index.code})', value.kind[:-2])
            else:
                return value

    def expr(self, minimum=0):
        if self.take('await'):
            awaitable = self.expr(80)
            if not awaitable.kind.startswith('task:') or not self.asynchronous or self.handler:
                self.error('await requires a supported Task in an async method')
            left = _Value(awaitable.code, awaitable.kind.removeprefix('task:'), invocation=True)
        elif self.take('!'):
            arg = self.expect(self.expr(80), 'bool')
            left = _Value(f'(not {arg.code})', 'bool', when_true=arg.when_false, when_false=arg.when_true)
        elif self.take('-'):
            arg = self.read(self.expr(80))
            if arg.kind not in _NUMERIC:
                self.error('numeric operand required')
            left = _Value(f'_cs_wrap(-{arg.code}, {32 if arg.kind == "int" else 64})', arg.kind)
        else:
            left = self.postfix()
        while _OPS.get(self.peek(), -1) >= minimum:
            op = self.pop()
            self.read(left)
            saved = self.initialized
            assigned = left.when_true if op == '&&' else left.when_false if op == '||' else left.assigned
            self.initialized = saved | assigned
            try:
                right = self.read(self.expr(_OPS[op] + 1))
            finally:
                self.initialized = saved
            left = self.binary(op, left, right)
        return left

    def binary(self, op, left, right):
        both = left.assigned | right.assigned
        if op in ('&&', '||'):
            if left.kind != 'bool' or right.kind != 'bool':
                self.error('logical operators require bool')
            if op == '&&':
                return _Value(f'({left.code} and {right.code})', 'bool',
                              when_true=left.when_true | right.when_true,
                              when_false=left.when_false & (left.when_true | right.when_false))
            return _Value(f'({left.code} or {right.code})', 'bool',
                          when_true=left.when_true & (left.when_false | right.when_true),
                          when_false=left.when_false | right.when_false)
        if op == '|' and left.kind == right.kind == 'file-share':
            return _Value(f'({left.code} | {right.code})', 'file-share')
        both_numeric = left.kind in _NUMERIC and right.kind in _NUMERIC
        if op in ('==', '!=') and (both_numeric or (left.kind == right.kind and left.kind in ('string', 'bool'))):
            return _Value(f'({left.code} {op} {right.code})', 'bool', when_true=both, when_false=both)
        if op in ('<', '>', '<=', '>=') and both_numeric:
            return _Value(f'({left.code} {op} {right.code})', 'bool', when_true=both, when_false=both)
        if op == '+' and left.kind == right.kind == 'string':
            return _Value(f'({left.code} + {right.code})', 'string', when_true=both, when_false=both)
        if op in ('+', '-', '*') and both_numeric:
            kind = 'long' if 'long' in (left.kind, right.kind) else 'int'
            return _Value(f'_cs_wrap({left.code} {op} {right.code}, {32 if kind == "int" else 64})', kind,
                          when_true=both, when_false=both)
        self.error(f'unsupported C# operation {left.kind} {op} {right.kind}')

    def block(self, on_entry=frozenset()):
        self.need('{')
        self.scopes.append({})
        self.dispose.append(None)
        before = self.initialized
        self.initialized = before | on_entry
        lines = []
        returned = False
        while not self.take('}'):
            if returned:
                self.error('unreachable statement')
            statement, returned = self.statement()
            lines.extend(statement)
        resource_stack = self.dispose.pop()
        self.scopes.pop()
        self.initialized = before
        if resource_stack:
            lines = [f'with _cs_ExitStack() as {resource_stack}:'] + _indent(lines)
        return lines, returned

    def declaration(self, resource):
        inferred = self.take('var')
        kind = None if inferred else self.csharp_type()
        name = self.name()
        if self.take('='):
            initial = self.read(self.expr())
            if kind is None:
                kind = initial.kind
            self.expect(initial, kind)
            local = self.bind(name, kind)
            self.initialized.update(initial.assigned | {local.code})
            value = initial.code
            if resource:
                if kind not in ('stream', 'token-source'):
                    self.error('using declaration requires a mapped disposable')
                stack = self.dispose[-1] or self.synthetic_variable('resources')
                self.dispose[-1] = stack
                value = f'{stack}.enter_context({value})'
            lines = [f'{local.code} = {value}']
        else:
            if inferred or resource:
                self.error('declaration requires an initializer')
            self.bind(name, kind)
            lines = []
        self.need(';')
        return lines

    def cancel_handler(self):
        for token in ('Console', '.', 'CancelKeyPress', '+=', '('):
            self.need(token)
        self.scopes.append({})
        saved = self.initialized
        sender = self.bind(self.name(), 'opaque')
        self.need(',')
        event = self.bind(self.name(), 'cancel-event')
        self.need(')')
        self.need('=>')
        self.initialized = saved | {sender.code, event.code}
        self.handler = True
        lines, _ = self.block()
        self.handler = False
        self.initialized = saved
        self.scopes.pop()
        self.need(';')
        handler = self.synthetic_variable('cancel_handler')
        return [f'def {handler}({sender.code}, {event.code}):', *_indent(lines),
                f'_cs_console.add_cancel_handler({handler})']

    def try_statement(self):
        body, returned = self.block()
        lines = ['try:', *_indent(body)]
        caught = set()
        while self.take('catch'):
            self.need('(')
            kind = self.name()
            if kind not in ('OperationCanceledException', 'Exception') or kind in caught or 'Exception' in caught:
                self.error('unsupported or unreachable C# exception handler')
            caught.add(kind)
            native = '_CSOperationCanceled' if kind == 'OperationCanceledException' else 'Exception'
            self.scopes.append({})
            before = self.initialized
            parameter = ''
            if self.peek() != ')':
                variable = self.bind(self.name(), 'exception')
                self.initialized = before | {variable.code}
                parameter = ' as ' + variable.code
            self.need(')')
            handler, ends = self.block()
            returned &= ends
            self.scopes.pop()
            self.initialized = before
            lines.extend([f'except {native}{parameter}:', *_indent(handler)])
        if not caught:
            self.error('try requires a mapped catch handler')
        return lines, returned

    def statement(self):
        if self.take('if'):
            self.need('(')
            condition = self.expect(self.expr(), 'bool')
            self.need(')')
            yes, yes_return = self.block(condition.when_true)
            lines = [f'if {condition.code}:', *_indent(yes)]
            if self.take('else'):
                no, no_return = self.block(condition.when_false)
                return lines + ['else:', *_indent(no)], yes_return and no_return
            return lines, False
        if self.take('while'):
            self.need('(')
            condition = self.expect(self.expr(), 'bool')
            self.need(')')
            self.loop_depth += 1
            body, _ = self.block(condition.when_true)
            self.loop_depth -= 1
            return [f'while {condition.code}:', *_indent(body)], False
        if self.peek() in ('break', 'continue'):
            jump = self.pop()
            if self.loop_depth == 0 or self.handler:
                self.error(f'{jump} requires a loop in the current C# method')
            self.need(';')
            return [jump], False
        if self.take('return'):
            kind = 'void' if self.handler else self.result
            if kind == 'void':
                self.need(';')
                return ['return'], True
            value = self.expect(self.expr(), kind)
            self.need(';')
            return ['return ' + value.code], True
        if self.take('try'):
            return self.try_statement()
        if self.take('using'):
            return self.declaration(resource=True), False
        if self.peek() in _TYPES | {'var'}:
            return self.declaration(resource=False), False
        if [token.text for token in self.tokens[self.i:self.i + 4]] == ['Console', '.', 'CancelKeyPress', '+=']:
            if self.handler:
                self.error('nested console handlers are unsupported')
            return self.cancel_handler(), False
        value = self.expr()
        if self.peek() in ('=', '+=', '-='):
            op = self.pop()
            if not value.writable or (self.handler and value.local):
                self.error('assignment requires a writable C# local or supported property')
            right = self.expr()
            if op != '=':
                right = self.binary(op[0], self.read(value), self.read(right))
            self.expect(right, value.kind)
            if value.local:
                self.initialized.add(value.code)
            self.initialized.update(right.assigned)
            value = _Value(f'{value.code} = {right.code}', 'void')
        elif not value.invocation or value.kind.startswith('task:'):
            self.error('statement requires a mapped call or assignment; Task calls require await')
        self.need(';')
        return [value.code], False

    def render(self):
        main = self.headers()
        lines = []
        for method in self.methods.values():
            self.i = method.body_index
            self.scopes = [{}]
            params = [self.bind(name, kind).code for name, kind in method.params]
            self.initialized = set(params)
            self.result = method.result
            self.asynchronous = method.asynchronous
            body, returned = self.block()
            if method.result != 'void' and not returned:
                self.error('non-void C# method may complete without returning')
            lines.extend([f'def _cs_f_{method.name}({", ".join(params)}):', *_indent(body), ''])
        call = '_cs_f_Main(_cs_sys.argv[1:])' if main.params else '_cs_f_Main()'
        lines.extend(['if __name__ == "__main__":', f'    raise SystemExit({call})', ''])
        return '\n'.join(lines)


def translate_csharp_tasks(source):
    from universal_migrator.bridges.csharp_task_runtime import PYTHON_RUNTIME
    return PYTHON_RUNTIME + '\n\n' + _TaskParser(source).render()
