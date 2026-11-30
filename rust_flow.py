"""Structured fixed-width Rust subset frontend for the shared v4 flow IR.
Compiler validation required unless explicitly requesting an uncompiled preview.
"""
from __future__ import annotations
from pathlib import Path
from dataclasses import replace
import hashlib, tempfile
import semantic_core as s
import flow_engine as f
from rust_frontend import Parser

class FlowParser(Parser):
    def __init__(self,path,text,profile):
        super().__init__(path,text,profile,{})
        self.function_signatures={}; self.counter=0; self.callcounter=0; self.calls=[]
    def fresh(self):
        self.counter+=1; return f'v4v{self.counter}'
    def header(self):
        self.accept('pub'); self.take('fn'); name=f._name(self.take()); self.take('('); params=[]
        while self.peek()!=')':
            mut=self.accept('mut'); pn=f._name(self.take());self.take(':');t=self.typ()
            if pn in [p[0] for p in params]: self.fail('duplicate parameter')
            params.append((pn,t,mut))
            if not self.accept(','): break
        self.take(')');self.take('->'); ret=self.typ()
        sig='rust:'+name+'('+','.join(t.id for _,t,_ in params)+')->'+ret.id
        return name,params,ret,sig
    def prescan(self):
        while self.peek()!='<eof>':
            name,ps,ret,sig=self.header()
            if name in self.function_signatures: self.fail('duplicate function')
            self.function_signatures[name]=(tuple(t for _,t,_ in ps),ret,sig)
            self.take('{');depth=1
            while depth:
                token=self.take();depth+=(token=='{')-(token=='}')
        self.i=0
    def value(self,env):
        parent=self.calls;self.calls=[]
        try:
            core,boolean=self.expression(env); calls=tuple(self.calls)
            slots={c.slot for c in calls}; pending=[(core,False)]
            while pending:
                node,lazy=pending.pop()
                if lazy and node.kind=='parameter' and node.value in slots: self.fail('call in lazy branch requires review')
                pending.extend((a,lazy or (node.kind=='select' and i>0)) for i,a in enumerate(node.args))
            return f.Value(core,calls),boolean
        finally: self.calls=parent
    def call_expression(self,env):
        start=self.i;name=self.take(); self.take('('); args=[]; pt,rt,sig=self.function_signatures[name]
        while self.peek()!=')':
            a,ab=self.value(env)
            if ab: self.fail('boolean call argument unsupported')
            args.append(a)
            if not self.accept(','): break
        self.take(')')
        if tuple(a.core.type for a in args)!=pt: self.fail('call argument mismatch')
        self.callcounter+=1;slot=f'v4call{self.callcounter}';self.calls.append(f.Call(slot,name,sig,tuple(args),rt))
        return s.Expr('parameter',rt,value=slot,span=self.span(start)),False
    def stmts(self,env,mutable,ret,*,terminal=False,loops=0,depth=0):
        if depth>50: self.fail('nesting limit')
        self.take('{');out=[]; env=dict(env);mutable=set(mutable)
        while self.peek()!='}':
            start=self.i; tok=self.peek()
            if self.accept('let'):
                mut=self.accept('mut'); name=f._name(self.take());self.take(':'); t=self.typ();self.take('=');v,boolean=self.value(env);self.take(';')
                if boolean or v.core.type!=t: self.fail('local type mismatch')
                var=self.fresh();env[name]=(s.Expr('parameter',t,value=var),False)
                if mut: mutable.add(var)
                out.append(f.Statement('let',self.span(start),var,t,v));continue
            if self.accept('return'):
                v,boolean=self.value(env); self.take(';')
                if boolean or v.core.type!=ret: self.fail('return type mismatch')
                out.append(f.Statement('return',self.span(start),value=v));continue
            if self.accept('if'):
                v,boolean=self.value(env)
                if not boolean: self.fail('if condition must be boolean')
                yes=self.stmts(env,mutable,ret,loops=loops,depth=depth+1);no=()
                if self.accept('else'): no=self.stmts(env,mutable,ret,loops=loops,depth=depth+1)
                out.append(f.Statement('if',self.span(start),value=v,body=yes,otherwise=no));continue
            if tok in ('while','loop'):
                self.take()
                if tok=='while':
                    v,boolean=self.value(env)
                    if not boolean: self.fail('while condition must be boolean')
                else: v=f.Value(s.Expr('literal',s.BOOL,value=1))
                body=self.stmts(env,mutable,ret,loops=loops+1,depth=depth+1)
                out.append(f.Statement('while',self.span(start),value=v,body=body));continue
            if tok in ('break','continue'):
                self.take();self.take(';')
                if not loops: self.fail('loop control outside loop')
                out.append(f.Statement(tok,self.span(start)));continue
            if tok=='{':
                body=self.stmts(env,mutable,ret,loops=loops,depth=depth+1);out.append(f.Statement('block',self.span(start),body=body));continue
            nxt=self.tokens[self.i+1][0] if self.i+1<len(self.tokens) else ''
            nxt2=self.tokens[self.i+2][0] if self.i+2<len(self.tokens) else ''
            if tok in env and (nxt=='=' or (nxt in s.OPS.values() and nxt2=='=')):
                self.take();lhs,_=env[tok];op=self.take()
                if lhs.value not in mutable: self.fail('assignment to immutable binding')
                if op!='=': self.take('=')
                v,boolean=self.value(env);self.take(';')
                if boolean or v.core.type!=lhs.type: self.fail('assignment type mismatch')
                if op!='=': v=f.Value(s.Expr(next(k for k,x in s.OPS.items() if x==op),lhs.type,(lhs,v.core)),v.calls)
                out.append(f.Statement('assign',self.span(start),lhs.value,lhs.type,v));continue
            if terminal:
                v,boolean=self.value(env)
                if self.peek()!='}' or boolean or v.core.type!=ret: self.fail('unsupported tail expression')
                out.append(f.Statement('return',self.span(start),value=v));break
            self.fail('unsupported statement '+tok)
        self.take('}');return tuple(out)
    def parse(self):
        self.prescan();out=[]
        while self.peek()!='<eof>':
            start=self.i;name,ps,ret,sig=self.header();env={};params=[];mutable=set()
            for pn,t,mut in ps:
                v=self.fresh();params.append(s.Parameter(v,t));env[pn]=(s.Expr('parameter',t,value=v),False)
                if mut: mutable.add(v)
            body=self.stmts(env,mutable,ret,terminal=True)
            out.append(f.Function(name,sig,tuple(params),ret,body,self.profile,self.span(start),hashlib.sha256(self.text.encode()).hexdigest(),'rust_subset_parsed_not_compiled'))
        return tuple(out)

def extract(path,profile,names,*,trusted=False,allow_uncompiled=False,timeout=30):
    if profile.language!='rust' or profile.rust_overflow_checks is None or profile.rust_panic is None: raise s.SemanticError('BUILD_PROFILE_REQUIRED','complete Rust source profile required')
    path=Path(path).resolve();data=path.read_bytes();names=tuple(names)
    if not names or len(set(names))!=len(names): raise s.SemanticError('FUNCTION_SELECTION_INVALID','explicit unique names required')
    try: functions=FlowParser(path,data.decode('utf-8'),profile).parse()
    except RecursionError as exc: raise s.SemanticError('RUST_SUBSET_UNSUPPORTED','nesting limit') from exc
    by={fn.name:fn for fn in functions}
    if set(names)-set(by): raise s.SemanticError('FUNCTION_UNRESOLVED',str(set(names)-set(by)))
    if not allow_uncompiled:
        if not trusted: raise s.SemanticError('TRUST_REQUIRED','Rust compiler validation requires trusted source')
        tool=s._tool('rustc'); cfg=s._run([tool,'--print','cfg'],timeout=timeout)
        want='target_pointer_width="'+('32' if profile.abi=='ILP32' else '64')+'"'
        if cfg['returncode'] or want not in cfg['stdout'].decode().splitlines(): raise s.SemanticError('ABI_MISMATCH',want)
        with tempfile.TemporaryDirectory() as d:
            q=Path(d)/'source.rs';q.write_bytes(data)
            r=s._run([tool,'--crate-name','migration_source','--crate-type','lib','--edition=2021','--emit=metadata','-C','overflow-checks='+('yes' if profile.rust_overflow_checks else 'no'),'-C','panic='+profile.rust_panic,str(q),'-o',str(Path(d)/'source.rmeta')],cwd=d,timeout=timeout)
            if r['returncode'] or r['timeout']: raise s.SemanticError('RUSTC_VALIDATION_FAILED',r['stderr'].decode(errors='replace')[:4000])
        by={k:replace(v,source_validation='rustc_type_checked') for k,v in by.items()}
    if path.read_bytes()!=data: raise s.SemanticError('SOURCE_CHANGED',str(path))
    return tuple(by[n] for n in names)
