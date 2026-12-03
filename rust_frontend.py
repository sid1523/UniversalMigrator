"""Strict, typed Rust scalar parser. Not a substitute for rustc semantic APIs.
Only explicitly enumerated grammar is accepted, and rustc syntax/type validation
is required by default. No macros, traits, casts to bool, or dependency loading.
"""
from __future__ import annotations
import re, hashlib, tempfile
from dataclasses import replace
from pathlib import Path
try:
    from . import semantic_core as s
except ImportError:
    import semantic_core as s

_TOKEN=re.compile(r'\s+|//[^\n]*|[A-Za-z_][A-Za-z_0-9]*|[0-9]+(?:[iu](?:128|64|32|16|8))?|->|==|!=|<=|>=|<<|>>|&&|\|\||\+=|-=|\*=|/=|%=|[{}():;,=+*/%&|^.!<>-]')
_TYPES={f'{c}{w}':s.IntegerType(w,c=='i') for c in 'iu' for w in (8,16,32,64,128)}
_PREC={'||':1,'&&':2,'==':3,'!=':3,'<':3,'<=':3,'>':3,'>=':3,'|':4,'^':5,'&':6,'<<':7,'>>':7,'+':8,'-':8,'*':9,'/':9,'%':9,'as':10}
_OPS={v:k for k,v in {**s.OPS,**s.CMP,**s.BIT,**s.SHIFTS}.items()}

class Parser:
    def __init__(self,path,text,profile,bounds):
        self.path,self.text,self.profile,self.bounds=path,text,profile,bounds
        self.tokens=[]; pos=0
        while pos<len(text):
            m=_TOKEN.match(text,pos)
            if not m: self.fail('unsupported token at character '+str(pos))
            v=m.group(); pos=m.end()
            if not v.isspace() and not v.startswith('//'): self.tokens.append((v,m.start(),m.end()))
        self.tokens.append(('<eof>',len(text),len(text))); self.i=0
        if len(self.tokens)>20000: self.fail('token limit exceeded')
    def fail(self,msg): raise s.SemanticError('RUST_SUBSET_UNSUPPORTED',msg)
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
        return s.Span(str(self.path),len(self.text[:a].encode()),len(self.text[:b].encode()))
    def literal(self,negative=False):
        tok=self.take(); m=re.fullmatch(r'([0-9]+)([iu](?:128|64|32|16|8))',tok)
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
    def integer_method(self, left, method, env, start):
        t=left.type
        zero=s.Expr('literal',t,value=0)
        def cmp(op,a,b): return s.Expr(op,s.BOOL,(a,b))
        def choose(c,a,b): return s.Expr('select',t,(c,a,b),span=self.span(start))
        def negate(mode):
            sem=s.IntegerSemantics(t,s.OverflowMode(mode),invalid_division='panic')
            return s.Expr('sub',t,(zero,left),span=self.span(start),semantics=sem)
        def bound_reuse(*nodes):
            # Existing core expressions are trees at validation/lowering time.
            # Limit the added duplication of pure receiver/argument expressions.
            pending=list(nodes); count=0
            while pending:
                node=pending.pop();count+=1
                if count>1024:self.fail('integer method expression expansion limit')
                pending.extend(node.args)
        self.take('(')
        binary=re.fullmatch(r'(wrapping|saturating)_(add|sub|mul)',method)
        unary=re.fullmatch(r'(wrapping|saturating)_(neg|abs)',method)
        if binary or method in ('min','max'):
            rhs,rb=self.expression(env);self.take(')')
            if rb or rhs.type!=t:self.fail('method argument type mismatch')
            if binary:
                sem=s.IntegerSemantics(t,s.OverflowMode(binary[1]),invalid_division='panic')
                return s.Expr(binary[2],t,(left,rhs),span=self.span(start),semantics=sem),False
            bound_reuse(left,rhs)
            return choose(cmp('le' if method=='min' else 'ge',left,rhs),left,rhs),False
        if unary:
            self.take(')')
            if not t.signed and (unary[2]=='abs' or unary[1]=='saturating'):
                self.fail('method requires a signed integer')
            neg=negate(unary[1])
            if unary[2]=='neg':return neg,False
            bound_reuse(left)
            return choose(cmp('lt',left,zero),neg,left),False
        if method in ('is_positive','is_negative','signum'):
            self.take(')')
            if not t.signed:self.fail('method requires a signed integer')
            if method!='signum':return cmp('gt' if method=='is_positive' else 'lt',left,zero),True
            bound_reuse(left)
            return choose(cmp('lt',left,zero),s.Expr('literal',t,value=-1),
                          choose(cmp('gt',left,zero),s.Expr('literal',t,value=1),zero)),False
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
            start = self.i
            self.accept('pub')
            self.take('fn')
            name = s.ident(self.take())
            if name in names:
                self.fail('duplicate function: ' + name)
            names.add(name)
            if name not in selected:
                # The scalar lexer still imposes its file-wide token subset.
                # Do not resolve expressions or enforce scalar signatures here.
                while self.peek() not in ('{', '<eof>'):
                    self.take()
                self.take('{')
                depth = 1
                while depth:
                    token = self.take()
                    depth += (token == '{') - (token == '}')
                continue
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
    path=Path(path).resolve(); data=path.read_bytes(); text=data.decode('utf-8'); names=list(function_names)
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
    if path.read_bytes()!=data: raise s.SemanticError('SOURCE_CHANGED',str(path))
    return [by[n] for n in names]
