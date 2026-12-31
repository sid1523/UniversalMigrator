"""Original, dependency-free lexer/parser for a documented integer-only language subset."""
import ast
import keyword
import re
import token as python_token
import tokenize
from dataclasses import dataclass
from io import StringIO
from typing import NoReturn

from universal_migrator.errors import Unsupported as Unsupported


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    line: int
    col: int = 1
    end_col: int = 1
    kind: int | None = None

TOKEN = re.compile(r'''[ \t]+|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|==|!=|<=|>=|&&|\|\||->|::|//|[+*/%<>=!.,:;(){}\[\]&-]''')
_C_INCLUDE_RE = re.compile(r'\s*#\s*include\s*<(stdint\.h|inttypes\.h|stdio\.h|cstdint|cinttypes|cstdio|iostream)>\s*')
_IDENT_FULL_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_UNSUPPORTED_IDENT_WORDS = frozenset({
    'if', 'else', 'while', 'break', 'continue', 'return', 'print', 'def', 'pass',
    'int', 'long', 'i64', 'int64_t', 'fn', 'static', 'true', 'false', 'True', 'False',
    'and', 'or', 'not', 'mut', 'let', 'class', 'public', 'void', 'System', 'printf', 'println', 'std',
})
_PY_OPENING = {'(': ')', '[': ']', '{': '}'}
_PY_CLOSING = frozenset(_PY_OPENING.values())
_PY_MARKERS = {
    python_token.NEWLINE: '<nl>', python_token.INDENT: '<indent>',
    python_token.DEDENT: '<dedent>', python_token.ENDMARKER: '<eof>',
}
_PY_INTERP_START = frozenset(
    k for k in (getattr(python_token, 'FSTRING_START', None), getattr(python_token, 'TSTRING_START', None))
    if k is not None
)
_PY_INTERP_END = frozenset(
    k for k in (getattr(python_token, 'FSTRING_END', None), getattr(python_token, 'TSTRING_END', None))
    if k is not None
)
_PY_SKIP_KINDS = frozenset((python_token.NL, python_token.COMMENT))
_PY_LANG_TYPES = {'python': 'int', 'c': 'int64_t', 'cpp': 'int64_t', 'java': 'long', 'rust': 'i64'}


def lex_python(text):
    """Use Python's lexical rules, leaving subset validation to the parser."""
    if '\r' in text:
        text = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')
    tokens = []
    append = tokens.append
    opening = _PY_OPENING
    closing = _PY_CLOSING
    markers = _PY_MARKERS
    interp_start = _PY_INTERP_START
    interp_end = _PY_INTERP_END
    skip_kinds = _PY_SKIP_KINDS
    delimiters = []
    interpolation_depth = 0
    interpolation_start = None
    at_statement_start = True
    try:
        for part in tokenize.generate_tokens(StringIO(text).readline):
            kind, raw, (line, col), (end_line, end_col), _ = part
            if kind in interp_start:
                if interpolation_depth == 0:
                    interpolation_start = (line, col)
                interpolation_depth += 1
                continue
            if interpolation_depth:
                if kind not in interp_end:
                    continue
                interpolation_depth -= 1
                if interpolation_depth:
                    continue
                line, col = interpolation_start
                if line == end_line:
                    raw = lines[line - 1][col:end_col]
                else:
                    raw = '\n'.join((lines[line - 1][col:], *lines[line:end_line - 1],
                                     lines[end_line - 1][:end_col]))
                kind = python_token.STRING
            if kind in skip_kinds:
                continue
            if kind == python_token.ERRORTOKEN:
                if raw.isspace():
                    continue
                if raw == '\\':
                    raise Unsupported(f'line {line}:{col + 1}: unexpected character after line continuation')
                raise Unsupported(f'line {line}:{col + 1}: unsupported character {raw!r}')
            symbol = markers.get(kind)
            if symbol is None:
                symbol = raw
                if at_statement_start and '\t' in lines[line - 1][:col]:
                    raise Unsupported(f'line {line}: only space indentation is supported')
                at_statement_start = False
            elif kind == python_token.NEWLINE:
                at_statement_start = True
            out = Token(symbol, line, col + 1, end_col + 1, kind)
            if kind == python_token.OP:
                if symbol in opening:
                    delimiters.append(out)
                elif symbol in closing:
                    if not delimiters or opening[delimiters[-1].text] != symbol:
                        raise Unsupported(f'line {line}:{col + 1}: unmatched closing delimiter {symbol!r}')
                    delimiters.pop()
            append(out)
    except tokenize.TokenError as error:
        message, (line, col) = error.args
        if 'multi-line statement' in message and not delimiters:
            last = len(lines) - (1 if not lines[-1] else 0)
            if last and lines[last - 1].endswith('\\'):
                raise Unsupported(f'line {last}:{len(lines[last - 1])}: unfinished line continuation') from error
        if 'line continuation' in message and 0 < line <= len(lines):
            backslash = lines[line - 1].rfind('\\', 0, col + 1)
            if backslash >= 0:
                raise Unsupported(f'line {line}:{backslash + 1}: unexpected character after line continuation') from error
        if 'multi-line statement' not in message or not delimiters:
            raise Unsupported(f'line {line}:{col + 1}: {message}') from error
    except IndentationError as error:
        raise Unsupported(f'line {error.lineno}: {error.msg}') from error
    if delimiters:
        last = delimiters[-1]
        raise Unsupported(f'line {last.line}:{last.col}: unclosed delimiter {last.text!r}')
    return tokens


def python_integer(token):
    if token.kind != python_token.NUMBER:
        return None
    try:
        return int(token.text, 0)
    except ValueError:
        return None


def is_plain_python_string(token):
    return token.kind == python_token.STRING and token.text.lstrip('rRuU').startswith(('"', "'"))


def decode_python_string(token):
    try:
        value = ast.literal_eval(token.text)
    except (SyntaxError, ValueError) as error:
        raise Unsupported(f'line {token.line}:{token.col}: invalid Python string literal') from error
    if type(value) is not str:
        raise Unsupported(f'line {token.line}:{token.col}: expected a Python text literal')
    return value

def lex(text, lang):
    if lang == 'python':
        return lex_python(text)
    out=[]; lines=text.splitlines()
    for line, raw in enumerate(lines,1):
        if lang in ('c','cpp') and raw.lstrip().startswith('#'):
            if not _C_INCLUDE_RE.fullmatch(raw): raise Unsupported(f'line {line}: unsupported preprocessor directive')
            continue
        pos=0
        while pos<len(raw):
            if raw.startswith('//',pos): break
            if raw[pos] in ' \t':
                pos+=1
                while pos<len(raw) and raw[pos] in ' \t':pos+=1
                continue
            if lang in ('c', 'cpp', 'java') and raw.startswith(('++', '--'), pos):
                out.append(Token(raw[pos:pos+2],line,pos+1,pos+3));pos+=2;continue
            m=TOKEN.match(raw,pos)
            if not m: raise Unsupported(f'line {line}:{pos+1}: unsupported token {raw[pos]!r}')
            s=m.group();start=pos;pos=m.end()
            if not s.isspace():out.append(Token(s,line,start+1,pos+1))
    return out+[Token('<eof>',len(lines)+1)]

# Python gives every comparison equal precedence. Native syntax binds relationals
# more tightly than equality. Both reject unparenthesized chaining in this subset.
_NATIVE_OPERATORS = {
    'or': (10, 'logic', '||'), '||': (10, 'logic', '||'),
    'and': (20, 'logic', '&&'), '&&': (20, 'logic', '&&'),
    '==': (60, 'cmp', '=='), '!=': (60, 'cmp', '!='),
    '<': (70, 'cmp', '<'), '<=': (70, 'cmp', '<='),
    '>': (70, 'cmp', '>'), '>=': (70, 'cmp', '>='),
    '+': (80, 'add', None), '-': (80, 'sub', None),
    '*': (85, 'mul', None), '/': (85, 'tdiv', None),
    '//': (85, 'div', None), '%': (85, 'tmod', None),
}
_PYTHON_OPERATORS = {
    **_NATIVE_OPERATORS, '==': (70, 'cmp', '=='), '!=': (70, 'cmp', '!='), '%': (85, 'mod', None),
}


class Parser:
    def __init__(self,text,lang):
        self.source=text;self.lang=lang;self.py=lang=='python';self.funcs=[];self.main=None;self.cmain=False
        self.i=0
        if not self.py:
            self.tokens=lex(text,lang)
    def __getattr__(self, name):
        if name == 'tokens':
            tokens = lex(self.source, self.lang)
            self.tokens = tokens
            return tokens
        raise AttributeError(f'{type(self).__name__!r} object has no attribute {name!r}')
    def peek(self):return self.tokens[self.i].text
    def err(self,msg) -> NoReturn:raise Unsupported(f'line {self.tokens[self.i].line}:{self.tokens[self.i].col}: {msg} (at {self.peek()!r})')
    def pop(self):
        x=self.peek()
        if x=='<eof>':self.err('unexpected end of file')
        self.i+=1;return x
    def take(self,x):
        if self.peek()==x:self.i+=1;return True
        return False
    def need(self,x):
        if not self.take(x):self.err(f'expected {x}')
    def name(self):
        x=self.peek()
        if self.py and (keyword.iskeyword(x) or x=='__name__'):self.err('unsupported identifier')
        if (not _IDENT_FULL_RE.fullmatch(x)
                or x in _UNSUPPORTED_IDENT_WORDS
                or (x=='main' and not self.py)):self.err('unsupported identifier')
        return self.pop()
    def typ(self):self.need(_PY_LANG_TYPES[self.lang])
    def expr(self,minimum=0):
        x=self.peek()
        if x in ('-','!','not'):
            self.pop()
            if (self.py and x=='!') or (not self.py and x=='not'): self.err('invalid unary operator')
            minimum_integer = (python_integer(self.tokens[self.i]) == 1 << 63 if self.py
                               else self.peek()=='9223372036854775808')
            if x=='-' and minimum_integer:
                self.pop()
                if self.lang in ('c','cpp'): self.err('use an expression for minimum signed integer in C/C++')
                if not self.py:self.need('L' if self.lang=='java' else 'i64')
                left=('lit',-2**63)
            else:left=('neg' if x=='-' else 'not',self.expr(65 if x=='not' else 90))
        elif self.take('('):left=self.expr();self.need(')')
        elif x in ('true','false','True','False'):
            if self.lang=='c' or (x[0].isupper()) != self.py:self.err('invalid boolean literal')
            self.pop();left=('bool',x.lower()=='true')
        elif (n := python_integer(self.tokens[self.i]) if self.py else (int(x) if x.isdigit() else None)) is not None:
            self.pop()
            if n>2**63-1:self.err('literal outside signed 64-bit domain')
            if not self.py and len(x)>1 and x.startswith('0'):self.err('leading zero not supported')
            if not self.py:self.need({'java':'L','rust':'i64','c':'LL','cpp':'LL'}[self.lang])
            left=('lit',n)
        else:
            name=self.name()
            if self.take('('):left=('call',name,tuple(self.args()))
            else:left=('var',name)
        operators = _PYTHON_OPERATORS if self.py else _NATIVE_OPERATORS
        compared=False
        while True:
            op = self.peek()
            entry = operators.get(op)
            if entry is None:
                break
            prec,k,detail=entry
            if prec<minimum:break
            if (self.py and op in ('/','&&','||')) or (not self.py and op in ('//','and','or')):self.err('operator not supported for source language')
            if k=='cmp' and compared:self.err('chained comparison unsupported')
            self.pop();right=self.expr(prec+1)
            if k=='cmp':left=(k,detail,left,right)
            elif k=='logic':left=(k,detail,(left,right))
            else:left=(k,left,right)
            compared |= k=='cmp'
        return left
    def args(self):
        out=[]
        if not self.take(')'):
            out.append(self.expr())
            while self.take(','):
                if self.py and self.peek()==')':break
                out.append(self.expr())
            self.need(')')
        return out
    def end(self):self.need('<nl>' if self.py else ';')
    def discard_docstring(self):
        pos = self.i
        while self.tokens[pos].text == '(':
            pos += 1
        parens, start = pos - self.i, pos
        while is_plain_python_string(self.tokens[pos]):
            pos += 1
        if pos == start or any(tok.text != ')' for tok in self.tokens[pos:pos + parens]):
            return
        if pos + parens >= len(self.tokens) or self.tokens[pos + parens].text != '<nl>':
            return
        for token in self.tokens[start:pos]:
            decode_python_string(token)
        self.i = pos + parens + 1

    def entry_guard(self):
        if [tok.text for tok in self.tokens[self.i:self.i + 3]] != ['if', '__name__', '==']:
            return None
        literal = self.tokens[self.i + 3]
        if not is_plain_python_string(literal) or decode_python_string(literal) != '__main__':
            self.err('expected a canonical __main__ entry guard')
        self.i += 4
        body = self.block()
        if self.peek() != '<eof>':
            self.err('the __main__ guard must be the final top-level statement')
        return body

    def block(self, *, docstring=False):
        if self.py:self.need(':');self.need('<nl>');self.need('<indent>');end='<dedent>'
        else:self.need('{');end='}'
        if docstring:
            self.discard_docstring()
        out=[]
        while not self.take(end):out.append(self.stmt())
        return out
    def if_stmt(self):
        cond=self.expr();body=self.block()
        if self.take('elif'):
            otherwise=[self.if_stmt()]
        elif self.take('else'):
            otherwise=self.block()
        else:
            otherwise=[]
        return ('if',cond,body,otherwise)
    def print_stmt(self):
        self.need('(');value=self.expr();self.take(',');self.need(')');self.end()
        return ('print',value)
    def stmt(self):
        if self.py and self.take('if'):return self.if_stmt()
        x=self.peek()
        if x in ('break','continue'):
            self.pop();self.end();return (x,)
        if x in ('if','while'):
            self.pop()
            paren=not self.py and self.lang!='rust'
            if paren:self.need('(')
            cond=self.expr()
            if paren:self.need(')')
            a=self.block()
            if x=='if':return ('if',cond,a,self.block() if self.take('else') else [])
            return ('while',cond,a)
        if self.take('return'):
            if self.cmain and self.peek()=='0' and self.tokens[self.i+1].text==';':self.pop();v=('lit',0)
            else:v=self.expr()
            self.end();return ('return',v)
        if self.py and self.take('pass'):self.end();return ('pass',)
        if self.py and self.take('print'):return self.print_stmt()
        if self.lang=='java' and self.take('System'):
            for t in ('.','out','.','println','('):self.need(t)
            v=self.expr();self.need(')');self.end();return ('print',v)
        if self.lang in ('c','cpp') and self.take('printf'):
            for t in ('(','"%"','PRId64','"\\n"',','):self.need(t)
            self.need('(');self.typ();self.need(')');self.need('(');v=self.expr();self.need(')');self.need(')');self.end();return ('print',v)
        if self.lang=='cpp' and self.take('std'):
            for t in ('::','cout','<','<'):self.need(t)
            # use printf in subset; shifts not supported, so expression parser would consume <.
            self.err('use portable printf form instead of streams')
        if self.lang=='rust' and self.take('println'):
            for t in ('!','(','"{}"',','):self.need(t)
            v=self.expr();self.need(')');self.end();return ('print',v)
        decl=False
        if self.lang=='rust' and self.take('let'):
            self.need('mut');name=self.name();self.need(':');self.typ();decl=True
        elif not self.py and self.peek()=={'c':'int64_t','cpp':'int64_t','java':'long','rust':'i64'}[self.lang]:self.typ();name=self.name();decl=True
        else:
            name=self.name()
            if self.py and self.take(':'):self.typ()
        self.need('=');v=self.expr();self.end();return ('decl' if decl else 'set',name,v)
    def params(self):
        out=[];self.need('(')
        if not self.take(')'):
            if self.lang in ('c','cpp') and self.take('void'):self.need(')');return out
            while True:
                if self.py or self.lang=='rust':
                    if self.lang=='rust':self.take('mut')
                    n=self.name();self.need(':');self.typ()
                else:self.typ();n=self.name()
                out.append(n)
                if not self.take(',') or (self.py and self.peek()==')'):break
            self.need(')')
        return out
    def program(self, *, require_entry=True):
        if self.py:
            from compiler_pipeline.native.python_scalar_ast import parse
            self.funcs,self.main=parse(self.source)
            return self
        else:
            if self.lang=='java':
                for t in ('public','class','Main','{'):self.need(t)
            end='}' if self.lang=='java' else '<eof>'
            while self.peek()!=end:
                if self.lang=='java' and self.take('public'):
                    for t in ('static','void','main','(','String','[',']'):self.need(t)
                    self.name();self.need(')');self.entry(self.block());continue
                if self.lang=='rust':self.need('fn')
                else:
                    self.take('static') if self.lang in ('c','cpp') else self.need('static')
                    if self.lang in ('c','cpp') and self.take('int'):
                        self.need('main');self.need('(');self.take('void');self.need(')');self.cmain=True;b=self.block();self.cmain=False
                        if not b or b[-1]!=('return',('lit',0)):self.err('main must end in return 0')
                        self.entry(b[:-1]);continue
                    self.typ()
                if self.lang=='rust' and self.take('main'):
                    self.need('(');self.need(')');self.entry(self.block());continue
                n=self.name();a=self.params()
                if self.lang=='rust':self.need('->');self.typ()
                self.funcs.append((n,a,self.block()))
            if self.lang=='java':self.need('}')
            if self.main is None:
                if require_entry:self.err('missing main')
                self.main=[]
        self.need('<eof>');return self
    def entry(self,b):
        if self.main is not None:self.err('duplicate main')
        self.main=b
