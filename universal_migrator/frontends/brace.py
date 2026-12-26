"""Handwritten scalar-typed grammar for C, C++, Java and Rust.
Int64 and binary64 only; avoids implicitly widening source types.
"""
import re

from universal_migrator.emit.portable import RichEmit
from universal_migrator.frontends import (
    brace_expressions,
    brace_preamble,
    brace_statements,
)
from universal_migrator.frontends.brace_grammar import OPS as OPS
from universal_migrator.frontends.brace_grammar import T
from universal_migrator.frontends.brace_lexer import (
    c_include_guard as c_include_guard,
)
from universal_migrator.frontends.brace_lexer import (
    java_text as java_text,
)
from universal_migrator.frontends.brace_lexer import (
    lex,
)
from universal_migrator.frontends.python import (
    RichParser,
    always_returns,
    has_declaration,
)
from universal_migrator.ir.portable import TypedIR
from universal_migrator.legacy.frontend import Unsupported

_IDENT_FULL_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_BASE_RESERVED = frozenset({
    'fn', 'main', 'public', 'static', 'class', 'System', 'println', 'printf', 'void',
    'mut', 'let', 'return', 'if', 'else', 'while', 'true', 'false', 'int', 'float',
    'double', 'boolean', 'bool', 'char', 'for', 'switch', 'break', 'continue', 'const',
    'struct', 'enum', 'new', 'try', 'catch', 'throw', 'async', 'await', 'unsafe',
    'extern', 'match', 'use', 'mod', 'package', 'import', 'null', 'self', 'Self',
    'super', 'crate', 'final', 'private', 'protected', 'long', 'short', 'unsigned',
    'signed', 'default', 'do', 'goto', 'sizeof', 'typedef', 'union', 'this',
    'namespace', 'template',
})
_RESERVED_BY_LANG = {
    'c': _BASE_RESERVED,
    'rust': _BASE_RESERVED,
    'java': _BASE_RESERVED | frozenset({'var', 'Math', 'Long'}),
    'cpp': _BASE_RESERVED | frozenset({'std'}),
}


class BraceParser(RichParser):
    def __init__(self,text,lang,*,include=None,macros=None,assumed_undefined=None):
        self.lang=lang;self.py=False;self.tokens=lex(text,lang,include=include,macros=macros,assumed_undefined=assumed_undefined);self.i=0;self.funcs=[];self.main=None;self.imports={};self.cmain=False;self.loop_stack=[];self.java_arrays_imported=False;self.variable_aliases=[];self.synthetic_counter=0;self.source_identifiers={token.text for token in self.tokens}
        self.workspace_static = False
        self.namespace = ''
        self.class_name = None
        self.java_class_public = False
        self.java_has_constructor = False
        self.java_imports = {}
        self.java_public_members = set()
        self.static_calls = {}
        self.reset_member()
    def reset_member(self):
        self.mutable=set()
        self.java_int_names=set()
        self.java_string_names=set()
        self.java_parameter_names=set()
    def resolved_variable(self,name):
        for aliases in reversed(self.variable_aliases):
            if name in aliases:return aliases[name]
        return name
    def synthetic_variable(self,kind):
        while True:
            name=f'__um_java_{kind}_{self.synthetic_counter}';self.synthetic_counter+=1
            if name not in self.source_identifiers:self.source_identifiers.add(name);return name
    def name(self):
        x=self.peek()
        reserved = _RESERVED_BY_LANG.get(self.lang, _BASE_RESERVED)
        if x in T[self.lang] or x in reserved:self.err('reserved identifier')
        if not _IDENT_FULL_RE.fullmatch(x):self.err('expected identifier')
        return self.pop()
    def block(self):
        self.need('{');out=[]
        if self.lang=='java':self.variable_aliases.append({})
        try:
            while not self.take('}'):
                if self.peek()=='<eof>':self.err('unterminated block')
                node=self.stmt();out.extend(node if isinstance(node,list) else [node])
        finally:
            if self.lang=='java':self.variable_aliases.pop()
        return out
    def java_declare(self,name,source_type):
        if name in self.java_parameter_names or any(name in scope for scope in self.variable_aliases):
            self.err('Java declaration shadows an active local or parameter')
        physical=name if len(self.variable_aliases)==1 else self.synthetic_variable('local')
        self.variable_aliases[-1][name]=physical
        if source_type in ('int','var'):self.java_int_names.add(physical)
        if source_type in ('String','var'):self.java_string_names.add(physical)
        return physical
    def embedded_statement(self):
        if self.peek()=='{':return self.block()
        if self.take(';'):return []
        if self.peek() in T[self.lang] or self.peek()=='var':self.err('embedded declarations require braces')
        node=self.stmt()
        return node if isinstance(node,list) else [node]
    def c_main_body(self):
        self.need('main');self.need('(');self.take('void');self.need(')')
        self.cmain=True
        try:body=self.block()
        finally:self.cmain=False
        if body and body[-1][0]=='return':
            if body[-1]!=('return',('literal','int',0)):self.err('main must return 0 or fall through')
            body.pop()
        return body
    def typ(self):
        if self.lang=='java' and self.peek() in ('int','long'):
            source_type=self.pop()
            if self.take('['):
                self.need(']')
                if source_type!='long':self.err('only long[] arrays are supported')
                return 'list'
            return 'int32' if source_type=='int' else 'int'
        t=T[self.lang].get(self.peek())
        if t is None:self.err('expected supported scalar type')
        self.pop();return t
    qualified_name = brace_preamble.qualified_name
    java_preamble = brace_preamble.java_preamble
    java_annotations = brace_preamble.java_annotations
    java_class_header = brace_preamble.java_class_header
    java_empty_private_constructor = brace_preamble.java_empty_private_constructor
    java_main_parameters = brace_preamble.java_main_parameters
    java_static_member = brace_preamble.java_static_member
    rust_attribute = brace_preamble.rust_attribute
    rust_crate_preamble = brace_preamble.rust_crate_preamble
    rust_item_visibility = brace_preamble.rust_item_visibility

    def function_body(self):
        if self.lang != 'rust':
            return self.block()
        self.need('{')
        statements = []
        while not self.take('}'):
            first=self.peek()
            macro=first in ('print','println') and self.tokens[self.i+1].text=='!'
            if not macro and first not in {'<eof>','if','while','for','return','let','break','continue'}:
                start = self.i
                value = self.expr()
                if self.take('}'):
                    statements.append(('return', value))
                    break
                self.i = start
            statements.append(self.stmt())
        return statements

    def return_expression(self):
        value = self.expr()
        if self.lang == 'rust' or not self.take('?'):
            return ('return', value)
        yes = self.return_expression()
        self.need(':')
        no = self.return_expression()
        return ('if', value, [yes], [no])

    native_integer = brace_expressions.native_integer
    native_integer_limit = brace_expressions.native_integer_limit
    expr = brace_expressions.expr
    always_returns = staticmethod(always_returns)
    has_declaration = staticmethod(has_declaration)

    java_for_update = brace_statements.java_for_update
    rust_output = brace_statements.rust_output
    stmt = brace_statements.stmt

    def params(self):
        a=[];self.need('(')
        if self.take(')'):return a
        if self.lang in ('c','cpp') and self.take('void'):self.need(')');return a
        while True:
            if self.lang=='rust':
                m=self.take('mut');n=self.name();self.need(':');t=self.typ()
                if m:self.mutable.add(n)
            else:
                source_type=self.peek();t=self.typ();n=self.name()
                if self.lang=='java':self.java_parameter_names.add(n)
                if self.lang=='java' and source_type=='int' and t=='int32':self.java_int_names.add(n)
                if self.lang=='java' and source_type=='String':self.java_string_names.add(n)
            a.append((n,t))
            if not self.take(','):break
        self.need(')');return a
    def program(self):
        j=self.lang=='java';r=self.lang=='rust'
        if j:
            self.java_preamble()
            self.java_class_header()
        if r:self.rust_crate_preamble()
        end='}' if j else '<eof>'
        while self.peek()!=end:
            self.reset_member()
            if j:
                public = self.java_static_member()
                if self.take('void'):
                    if not public:self.err('Java main must be public')
                    self.need('main');self.java_main_parameters();self.entry(self.block());continue
            if r:
                if self.rust_item_visibility():continue
                self.need('fn')
                if self.take('main'):self.need('(');self.need(')');self.entry(self.block());continue
                n=self.name();a=self.params();self.need('->');t=self.typ()
            else:
                private=not j and self.take('static')
                if self.lang in ('c','cpp') and self.take('int'):
                    if private:self.err('main cannot have a linkage modifier')
                    self.entry(self.c_main_body());continue
                t=self.typ();n=self.name();a=self.params()
            self.funcs.append((n,a,t,self.function_body()))
        if j:self.need('}')
        if self.main is None:self.err('missing main')
        self.need('<eof>');return self


def translate_brace(source,lang,target,*,optimize_ir=True):
    if lang in ('c','cpp'):
        from universal_migrator.legacy.workspace import UnitParser
        parsed=UnitParser(source,lang).program()
        if not parsed.has_main:raise Unsupported('missing main')
        if parsed.protos:
            raise Unsupported('unresolved native prototypes require a workspace: '+', '.join(sorted(parsed.protos)))
    else:
        parsed=BraceParser(source,lang).program()
    ir=TypedIR({'entry':parsed},'entry')
    if optimize_ir:
        from universal_migrator.legacy.optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)
