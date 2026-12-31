"""A deterministic C# scalar frontend.

Accepts a console class with static methods and Main, or top-level statements.
Translation uses the shared typed IR and emitter.
"""
import re
from typing import NoReturn

from universal_migrator.emit.portable import RichEmit
from universal_migrator.frontends import csharp_expressions, csharp_statements
from universal_migrator.frontends.csharp_grammar import _KEYWORDS, _TYPES, _LocalScope
from universal_migrator.frontends.csharp_lexer import (
    _INTEGER as _INTEGER,
)
from universal_migrator.frontends.csharp_lexer import (
    _STRING_START as _STRING_START,
)
from universal_migrator.frontends.csharp_lexer import (
    _decode_string_segment as _decode_string_segment,
)
from universal_migrator.frontends.csharp_lexer import (
    _scan_string as _scan_string,
)
from universal_migrator.frontends.csharp_lexer import (
    lex_csharp,
)
from universal_migrator.frontends.python import always_returns, has_declaration
from universal_migrator.ir.portable import TypedIR
from universal_migrator.errors import Unsupported

_STANDARD_NAMESPACES = {'System', 'System.Globalization', 'System.IO', 'System.Text', 'System.Threading', 'System.Threading.Tasks'}
_CLASS_MODIFIERS = {'partial', 'sealed', 'static'}
_IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')


class CSharpParser:
    """Parse a supported C# console program."""
    lang = 'csharp'

    def __init__(self, text, *, workspace=False):
        self.tokens = lex_csharp(text)
        self.i = 0
        self.funcs = []
        self.main = None
        self.imports = {}
        self.using_namespaces = set()
        self.project_namespaces = set()
        self.local_scopes = []
        # Interpolation expressions also reference source identifiers. Reserve
        # their spellings before introducing any synthetic local names.
        self.used_identifiers = set(_IDENT_RE.findall(text))
        self.synthetic_counter = 0
        self.class_name = None
        self.loop_stack = []
        self.workspace = workspace
        self.namespace = ''
        self.static_calls = {}
        self.private = set()
        self.in_checked = False

    def peek(self):
        return self.tokens[self.i].text

    def error(self, message) -> NoReturn:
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
        if (not _IDENT_RE.fullmatch(token)
                or token in _KEYWORDS):
            self.error('expected supported identifier')
        return self.pop()

    def type(self):
        source_type = self.peek()
        out = _TYPES.get(source_type)
        if out is None:
            self.error('expected long, int, double, bool, or string')
        self.pop()
        if self.take('['):
            self.need(']')
            if source_type != 'long':
                self.error('only long[] arrays are supported')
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

    always_returns = staticmethod(always_returns)
    has_declaration = staticmethod(has_declaration)

    args = csharp_expressions.args
    string_expression = csharp_expressions.string_expression
    _unary = csharp_expressions._unary
    _binary = csharp_expressions._binary
    expr = csharp_expressions.expr

    block = csharp_statements.block
    embedded_statement = csharp_statements.embedded_statement
    statement = csharp_statements.statement
    for_update = csharp_statements.for_update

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
                if not self.workspace or self.namespace:
                    self.error('unsupported C# using namespace ' + name)
                self.project_namespaces.add(name)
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
            self.namespace = self.qualified_name()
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
            self.has_main = True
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
            access = self.pop() if self.peek() in ('public', 'private', 'internal', 'protected') else 'private'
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
                if access not in ('public', 'internal'):
                    self.private.add(name)
        if namespace_block:
            self.need('}')
        if not saw_main and not self.workspace:
            self.error('missing static void Main entry point')
        self.has_main = saw_main
        if not saw_main:
            self.main = []
        self.need('<eof>')
        return self


class CSharpEmit(RichEmit):
    """Compatibility entry point for the shared C# backend."""

    def __init__(self):
        super().__init__('csharp')


def translate_csharp(source, target, *, optimize_ir=True):
    """Translate the supported C# subset to an existing target or to C#."""
    parsed = CSharpParser(source).program()
    ir = TypedIR({'entry': parsed}, 'entry')
    if optimize_ir:
        from universal_migrator.legacy.optimizer import optimize_typed
        optimize_typed(ir)
    if target not in ('python', 'c', 'cpp', 'java', 'rust', 'csharp'):
        raise Unsupported('unknown target language: ' + target)
    return RichEmit(target).render(ir)
