"""Strict, typed Rust scalar parser. Not a substitute for rustc semantic APIs.
Only explicitly enumerated grammar is accepted, and rustc syntax/type validation
is required by default. No macros, traits, casts to bool, or dependency loading.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

try:
    from . import semantic_core as s
except ImportError:
    import compiler_pipeline.native.semantic_core as s

_SIMPLE_TOKEN=re.compile(r'[A-Za-z_][A-Za-z_0-9]*|[0-9]+(?:[iu](?:128|64|32|16|8))?|::|\.\.=|\.\.|=>|->|==|!=|<=|>=|<<|>>|&&|\|\||\+=|-=|\*=|/=|%=|[{}()\[\]:;,=+*/%&|^.!<>?#@-]')
_RAW_STR_RE = re.compile(r'b?r(#*)"')
_CHAR_LIT_RE = re.compile(r"'(?:[^'\\\n]|\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.))'")
_LIFETIME_RE = re.compile(r"'[A-Za-z_][A-Za-z_0-9]*")
_INT_LIT_RE = re.compile(r'([0-9]+)([iu](?:128|64|32|16|8))')
_WRAPPING_BIN_RE = re.compile(r'(wrapping|saturating)_(add|sub|mul)')
_WRAPPING_UN_RE = re.compile(r'(wrapping|saturating)_(neg|abs)')
_TYPES={f'{c}{w}':s.IntegerType(w,c=='i') for c in 'iu' for w in (8,16,32,64,128)}
_PREC={'||':1,'&&':2,'==':3,'!=':3,'<':3,'<=':3,'>':3,'>=':3,'|':4,'^':5,'&':6,'<<':7,'>>':7,'+':8,'-':8,'*':9,'/':9,'%':9,'as':10}
_OPS={v:k for k,v in {**s.OPS,**s.CMP,**s.BIT,**s.SHIFTS}.items()}


def _lex_rust(text, fail):
    tokens = []
    pos = 0
    length = len(text)
    while pos < length:
        ch = text[pos]
        if ch.isspace():
            pos += 1
            continue
        if text.startswith('//', pos):
            end = text.find('\n', pos)
            pos = length if end < 0 else end + 1
            continue
        if text.startswith('/*', pos):
            depth = 1
            pos += 2
            while pos < length and depth:
                if text.startswith('/*', pos):
                    depth += 1
                    pos += 2
                elif text.startswith('*/', pos):
                    depth -= 1
                    pos += 2
                else:
                    pos += 1
            if depth:
                fail('unterminated Rust block comment')
            continue
        # Raw strings: r"...", r#"..."#, br#"..."# (O(1) char-guarded match without slicing)
        if ch in ('r', 'b') and (raw := _RAW_STR_RE.match(text, pos)):
            hashes = raw.group(1)
            start = pos
            pos = raw.end()
            closing = '"' + hashes
            end = text.find(closing, pos)
            if end < 0:
                fail('unterminated Rust raw string')
            pos = end + len(closing)
            tokens.append(('<string>', start, pos))
            continue
        # Byte/normal string literals: "..." or b"..."
        if ch == '"' or (ch == 'b' and pos + 1 < length and text[pos + 1] == '"'):
            start = pos
            pos += 2 if ch == 'b' else 1
            while pos < length and text[pos] != '"':
                if text[pos] == '\\':
                    pos += 2
                else:
                    pos += 1
            if pos >= length:
                fail('unterminated Rust string literal')
            pos += 1
            tokens.append(('<string>', start, pos))
            continue
        # Byte/char literals or lifetimes: 'a', '\n', b'x', 'static
        if ch == "'" or (ch == 'b' and pos + 1 < length and text[pos + 1] == "'"):
            start = pos
            if ch == 'b':
                pos += 1
            char_match = _CHAR_LIT_RE.match(text, pos)
            if char_match:
                pos = char_match.end()
                tokens.append(('<char>', start, pos))
                continue
            life_match = _LIFETIME_RE.match(text, pos) if ch == "'" else None
            if life_match:
                pos = life_match.end()
                tokens.append(('<lifetime>', start, pos))
                continue
            fail('unsupported token at character ' + str(start))
        m = _SIMPLE_TOKEN.match(text, pos)
        if not m:
            fail('unsupported token at character ' + str(pos))
        tokens.append((m.group(), m.start(), m.end()))
        pos = m.end()
    tokens.append(('<eof>', length, length))
    return tokens


class Parser:
    def __init__(self,path,text,profile,bounds):
        self.path,self.text,self.profile,self.bounds=path,text,profile,bounds
        self._is_ascii = text.isascii()
        if not self._is_ascii:
            offsets = [0] * (len(text) + 1)
            acc = 0
            for idx, ch in enumerate(text):
                acc += len(ch.encode('utf-8'))
                offsets[idx + 1] = acc
            self._byte_offsets = offsets
        else:
            self._byte_offsets = None
        self.tokens=_lex_rust(text, self.fail)
        self.i=0
        self.let_counter=0
        if len(self.tokens)>20000: self.fail('token limit exceeded')
    def fail(self,msg) -> NoReturn: raise s.SemanticError('RUST_SUBSET_UNSUPPORTED',msg)
    def peek(self): return self.tokens[self.i][0]
    def take(self,v=None):
        tok=self.peek()
        if tok=='<eof>' or (v is not None and tok!=v): self.fail(f'expected {v}, found {tok}')
        self.i+=1; return tok
    def accept(self,v):
        if self.peek()==v: self.take(); return True
        return False
    def typ(self):
        v=self.take()
        if v not in _TYPES: self.fail('explicit fixed-width integer type required: '+v)
        return _TYPES[v]
    def span(self,start):
        a=self.tokens[start][1]; b=self.tokens[self.i-1][2]
        if self._is_ascii:
            return s.Span(str(self.path), a, b)
        return s.Span(str(self.path), self._byte_offsets[a], self._byte_offsets[b])
    def literal(self,negative=False):
        tok=self.take(); m=_INT_LIT_RE.fullmatch(tok)
        if not m: self.fail('integer literal must carry explicit type suffix: '+tok)
        v=int(m[1]); t=_TYPES[m[2]]
        if negative:
            if not t.signed: self.fail('negative unsigned literal')
            v=-v
        if not t.lo<=v<=t.hi: self.fail('integer literal outside type range')
        return s.Expr('literal',t,value=v),False
    def expression(self,env,minp=1):
        start=self.i; tok=self.peek()
        if self.accept('if'):
            c,cb=self.expression(env)
            if not cb: self.fail('if requires boolean condition')
            a,ab=self.block(dict(env)); self.take('else'); b,bb=self.block(dict(env))
            if a.type!=b.type or ab!=bb: self.fail('branch type mismatch')
            left,boolean=s.Expr('select',a.type,(c,a,b),span=self.span(start)),ab
        elif self.accept('('):
            left,boolean=self.expression(env); self.take(')')
        elif self.accept('-'):
            if self.peek()[0].isdigit():
                left,boolean=self.literal(True)
                if self.peek()=='.': self.fail('parenthesize negative literal before method call')
            else:
                a,ab=self.expression(env,11)
                if ab or not a.type.signed: self.fail('signed unary negation required')
                left,boolean=s.Expr('sub',a.type,(s.Expr('literal',a.type,value=0),a)),False
        elif self.accept('!'):
            a,ab=self.expression(env,11)
            if ab:
                left,boolean=s.Expr('eq',s.BOOL,(a,s.Expr('literal',a.type,value=0))),True
            else:
                # The complement is MAX-x for unsigned integers and -1-x
                # for signed integers. Both are range-safe at every width.
                mask=s.Expr('literal',a.type,value=-1 if a.type.signed else a.type.hi)
                sem=s.IntegerSemantics(a.type,s.OverflowMode.CHECKED,invalid_division='panic')
                left,boolean=s.Expr('sub',a.type,(mask,a),semantics=sem),False
        elif tok[0].isdigit(): left,boolean=self.literal()
        elif tok in ('true','false'):
            self.take(); left,boolean=s.Expr('literal',s.BOOL,value=int(tok=='true')),True
        elif tok in env:
            self.take(); left,boolean=env[tok]
        elif tok in getattr(self,'function_signatures',{}):
            left,boolean=self.call_expression(env)
        else: self.fail('unresolved expression: '+tok)
        while True:
            if self.accept('.'):
                method=self.take()
                if boolean: self.fail('unsupported boolean method '+method)
                left,boolean=self.integer_method(left,method,env,start)
                continue
            op=self.peek(); prec=_PREC.get(op,0)
            if prec<minp: break
            self.take()
            if op=='as':
                typ=self.typ(); left=s.Expr('cast',typ,(left,),span=self.span(start)); boolean=False; continue
            rhs,rb=self.expression(env,prec+1)
            if op in ('&&','||'):
                if not boolean or not rb: self.fail('boolean short-circuit operands required')
                const=s.Expr('literal',s.BOOL,value=int(op=='||'))
                left=s.Expr('select',s.BOOL,(left,const,rhs) if op=='||' else (left,rhs,const),span=self.span(start)); boolean=True; continue
            if (op not in s.SHIFTS.values() and left.type!=rhs.type) or boolean!=rb: self.fail('operand type mismatch')
            kind=_OPS[op]
            if kind in s.CMP:
                left=s.Expr(kind,s.BOOL,(left,rhs),span=self.span(start)); boolean=True
            else:
                if boolean: self.fail('integer operands required')
                left=s.Expr(kind,left.type,(left,rhs),span=self.span(start)); boolean=False
        return left,boolean
    def _fresh_let(self, prefix, env):
        while True:
            self.let_counter += 1
            candidate = f'um_rs_{prefix}_{self.let_counter}'
            if candidate not in env:
                return candidate

    def _skip_balanced(self, open_tok, close_tok):
        self.take(open_tok)
        depth = 1
        while depth:
            token = self.take()
            depth += (token == open_tok) - (token == close_tok)

    def _skip_attributes(self):
        skipped = False
        while self.peek() == '#':
            skipped = True
            self.take('#')
            self.accept('!')
            self._skip_balanced('[', ']')
        return skipped

    def _skip_item_body(self):
        while self.peek() not in ('{', ';', '<eof>'):
            if self.peek() == '(':
                self._skip_balanced('(', ')')
            elif self.peek() == '[':
                self._skip_balanced('[', ']')
            else:
                self.take()
        if self.peek() == '{':
            self._skip_balanced('{', '}')
        elif self.peek() == ';':
            self.take(';')

    def integer_method(self, left, method, env, start):
        t=left.type
        zero=s.Expr('literal',t,value=0)
        def cmp(op,a,b): return s.Expr(op,s.BOOL,(a,b))
        def choose(c,a,b): return s.Expr('select',t,(c,a,b),span=self.span(start))
        def negate(target_expr, mode):
            sem=s.IntegerSemantics(t,s.OverflowMode(mode),invalid_division='panic')
            return s.Expr('sub',t,(zero,target_expr),span=self.span(start),semantics=sem)
        def let_bind(prefix, expr_node, builder):
            if expr_node.kind in ('literal', 'parameter'):
                return builder(expr_node)
            name = self._fresh_let(prefix, env)
            ref = s.Expr('parameter', expr_node.type, value=name)
            return s.Expr('let', t, (expr_node, builder(ref)), value=name, span=self.span(start))
        self.take('(')
        binary=_WRAPPING_BIN_RE.fullmatch(method)
        unary=_WRAPPING_UN_RE.fullmatch(method)
        if binary or method in ('min','max'):
            rhs,rb=self.expression(env);self.take(')')
            if rb or rhs.type!=t:self.fail('method argument type mismatch')
            if binary:
                sem=s.IntegerSemantics(t,s.OverflowMode(binary[1]),invalid_division='panic')
                return s.Expr(binary[2],t,(left,rhs),span=self.span(start),semantics=sem),False
            op = 'le' if method == 'min' else 'ge'
            return let_bind('lhs', left, lambda l: let_bind('rhs', rhs, lambda r: choose(cmp(op, l, r), l, r))), False
        if unary:
            self.take(')')
            if not t.signed and (unary[2]=='abs' or unary[1]=='saturating'):
                self.fail('method requires a signed integer')
            if unary[2]=='neg':return negate(left, unary[1]),False
            return let_bind('abs', left, lambda l: choose(cmp('lt', l, zero), negate(l, unary[1]), l)), False
        if method in ('is_positive','is_negative','signum'):
            self.take(')')
            if not t.signed:self.fail('method requires a signed integer')
            if method!='signum':return cmp('gt' if method=='is_positive' else 'lt',left,zero),True
            return let_bind('sgn', left, lambda l: choose(
                cmp('lt', l, zero), s.Expr('literal', t, value=-1),
                choose(cmp('gt', l, zero), s.Expr('literal', t, value=1), zero),
            )), False
        self.fail('unsupported method '+method)

    def block(self,env,*,terminal=False):
        self.take('{'); bindings=[]
        while self.accept('let'):
            name=s.ident(self.take()); self.take(':'); typ=self.typ(); self.take('='); a,ab=self.expression(env); self.take(';')
            if ab or a.type!=typ or name in env: self.fail('local type or shadowing unsupported')
            bindings.append((name,a)); env[name]=(s.Expr('parameter',typ,value=name),False)
        early=self.accept('return')
        if early and not terminal: self.fail('nonlocal return unsupported')
        result,boolean=self.expression(env)
        if early: self.take(';')
        self.take('}')
        for name,a in reversed(bindings): result=s.Expr('let',result.type,(a,result),value=name)
        return result,boolean
    def functions(self, selected):
        """Parse only requested bodies; scan all headers and balance other bodies.

        Scalar extraction does not support calls. Use the flow frontend for a
        closed call graph. The complete file still goes through rustc unless
        the caller explicitly requests a model-only preview.
        """
        selected = set(selected)
        source_digest = hashlib.sha256(self.text.encode()).hexdigest()
        out = []
        names = set()
        while self.peek() != '<eof>':
            has_attr = self._skip_attributes()
            if self.peek() == '<eof>':
                break
            start = self.i
            if self.accept('pub') and self.peek() == '(':
                self._skip_balanced('(', ')')
            if self.peek() in ('use', 'const', 'static', 'type', 'mod', 'struct', 'enum', 'trait', 'impl', 'extern'):
                self._skip_item_body()
                continue
            self.take('fn')
            name = s.ident(self.take())
            if name in names:
                self.fail('duplicate function: ' + name)
            names.add(name)
            if name not in selected:
                self._skip_item_body()
                continue
            if has_attr:
                self.fail('attributes on selected Rust function require review: ' + name)
            self.take('(')
            ps = []
            env = {}
            while self.peek() != ')':
                pn = s.ident(self.take())
                self.take(':')
                typ = self.typ()
                if pn in env:
                    self.fail('duplicate parameter ' + pn)
                ps.append(s.Parameter(pn, typ, self.bounds.get(name, {}).get(pn)))
                env[pn] = (s.Expr('parameter', typ, value=pn), False)
                if not self.accept(','):
                    break
            self.take(')')
            self.take('->')
            ret = self.typ()
            body, boolean = self.block(env, terminal=True)
            if boolean or body.type != ret:
                self.fail('return type mismatch')
            if set(self.bounds.get(name, {})) - set(env):
                self.fail('unknown parameter bound')
            fn = s.FunctionIR(name, tuple(ps), ret, body, self.profile,
                              self.span(start), source_digest,
                              'rust_subset_parsed_not_compiled')
            s.validate_ir(fn)
            out.append(fn)
        return out


def _validate_source(data, profile, *, compiler='rustc', timeout, cfg_errors='replace',
                     accept_partial_cfg=False):
    """Type-check the same bytes the parser consumed under the declared profile."""
    tool = s._tool(compiler)
    cfg = s._run([tool, '--print', 'cfg'], timeout=timeout)
    expected = s._rust_pointer_width(profile)
    accepted_codes = (0, None) if accept_partial_cfg else (0,)
    if (cfg['returncode'] not in accepted_codes
            or expected not in cfg['stdout'].decode(errors=cfg_errors).splitlines()):
        raise s.SemanticError('ABI_MISMATCH', expected)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / 'source.rs'
        source.write_bytes(data)
        result = s._run([
            tool, '--crate-name', 'migration_source', '--crate-type', 'lib', '--edition=2021',
            '--emit=metadata', *s._rust_codegen_flags(profile), str(source),
            '-o', str(source.with_suffix('.rmeta')),
        ], timeout=timeout, cwd=directory)
        if result['returncode'] != 0:
            raise s.SemanticError('RUSTC_VALIDATION_FAILED', result['stderr'].decode(errors='replace')[:4000])


def extract(path,profile,function_names,*,bounds=None,trusted=False,allow_uncompiled=False,compiler=None,timeout=30):
    if profile.language!='rust': raise s.SemanticError('PROFILE_LANGUAGE_MISMATCH',profile.language)
    from universal_migrator.io import read_bounded_bytes
    raw_path=Path(path)
    data=read_bounded_bytes(raw_path, 4*1024*1024, reject_links=True, error_cls=lambda m: s.SemanticError('RUST_SUBSET_UNSUPPORTED', m))
    path=raw_path.resolve(); text=data.decode('utf-8'); names=list(function_names)
    if not names or len(set(names))!=len(names): raise s.SemanticError('FUNCTION_SELECTION_INVALID','explicit unique names required')
    if set(bounds or {}) - set(names):
        raise s.SemanticError('DOMAIN_INVALID', 'bounds must refer to selected functions')
    try: parsed=Parser(path,text,profile,bounds or {}).functions(names)
    except RecursionError as exc: raise s.SemanticError('RUST_SUBSET_UNSUPPORTED','nesting limit') from exc
    by={f.name:f for f in parsed}
    if set(names)-set(by): raise s.SemanticError('FUNCTION_UNRESOLVED',str(set(names)-set(by)))
    if not allow_uncompiled:
        if not trusted: raise s.SemanticError('TRUST_REQUIRED','rustc validation requires trusted input')
        if profile.rust_overflow_checks is None or profile.rust_panic is None: raise s.SemanticError('BUILD_PROFILE_REQUIRED','Rust profile incomplete')
        _validate_source(data, profile, compiler=compiler or 'rustc', timeout=timeout)
        by={k:replace(v,source_validation='rustc_type_checked') for k,v in by.items()}
    if read_bounded_bytes(path, 4*1024*1024, error_cls=lambda m: s.SemanticError('SOURCE_CHANGED', m))!=data: raise s.SemanticError('SOURCE_CHANGED',str(path))
    return [by[n] for n in names]
