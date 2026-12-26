"""Original native generic-function frontends for a checked scalar subset.
C++ template<class T>, Java static <T>, Rust fn name<T>. Generic bodies
must only return a T parameter or choose between parameters on bool inputs.
This avoids pretending to implement template overloads, Java erasure identity,
Rust trait bounds or arbitrary generic move semantics.
"""
from universal_migrator.emit.advanced import AdvancedEmit
from universal_migrator.frontends.brace import BraceParser, lex
from universal_migrator.ir.object_nodes import require
from universal_migrator.ir.object_normalization import Normalize
from universal_migrator.ir.object_typing import AdvancedIR, pure_functions
from universal_migrator.legacy.frontend import Unsupported


def contains_generics(source,lang):
    if lang not in ('cpp','java','rust'):return False
    ts=[t.text for t in lex(source,lang)]
    if lang=='cpp':return 'template' in ts
    if lang=='java':return any(a=='static' and b=='<' for a,b in zip(ts,ts[1:]))
    return any(ts[i]=='fn' and ts[i+2]=='<' for i in range(len(ts)-2))

class GenericParser(BraceParser):
    def __init__(self,text,lang):
        super().__init__(text,lang);self.generic={};self.classes={};self.asyncs=set();self.asyncio=False;self.threadpool=False;self.g=None
    def typ(self):
        if self.g is not None and self.peek()==self.g:return self.pop()
        return super().typ()
    def type_param(self):
        self.need('<')
        if self.lang=='cpp':require(self.take('typename') or self.take('class'),'template must declare one type parameter')
        n=self.name();self.need('>');return n
    def check_generic(self,n,a,t,b):
        g=self.g;params=dict(a);require(t==g and g in params.values() and all(ty in (g,'bool') for ty in params.values()),'generic signature requires T return and T/bool parameters');require(len(params)==len(a),'duplicate generic parameter')
        def check(stmts):
            require(len(stmts)==1,'generic body must be one return or complete conditional');s=stmts[0]
            if s[0]=='return':require(s[1][0]=='var' and params.get(s[1][1])==g,'generic return must be a T parameter')
            elif s[0]=='if':require(s[1][0]=='var' and params.get(s[1][1])=='bool','generic selection requires a bool parameter');check(s[2]);check(s[3])
            else:raise Unsupported('generic operations/side effects are unsupported')
        check(b);require(n not in self.generic and n not in {f[0] for f in self.funcs},'duplicate function '+n);self.generic[n]=(g,a,t,b)
    def program(self):
        j=self.lang=='java';r=self.lang=='rust'
        if j:
            self.java_preamble()
            self.java_class_header()
        if r:self.rust_crate_preamble()
        end='}' if j else '<eof>'
        while self.peek()!=end:
            self.reset_member();self.g=None
            if j:
                public=self.java_static_member()
                if self.take('void'):
                    require(public,'Java main must be public');self.need('main');self.java_main_parameters();self.entry(self.block());continue
            if r:
                if self.rust_item_visibility():continue
                self.need('fn')
                if self.take('main'):self.need('(');self.need(')');self.entry(self.block());continue
                n=self.name()
                if self.peek()=='<':self.g=self.type_param()
                a=self.params();self.need('->');t=self.typ()
            else:
                if j:
                    if self.peek()=='<':self.g=self.type_param()
                else:
                    if self.take('template'):self.g=self.type_param()
                    self.take('static')
                if not j and self.take('int'):
                    require(self.g is None,'generic entry unsupported');self.entry(self.c_main_body());continue
                t=self.typ();n=self.name();a=self.params()
            b=self.function_body()
            if self.g is not None:self.check_generic(n,a,t,b)
            else:require(n not in self.generic and n not in {f[0] for f in self.funcs},'duplicate function '+n);self.funcs.append((n,a,t,b))
        if j:self.need('}')
        self.need('<eof>');require(self.main is not None,'missing main');return self

def translate_native_generics(source,lang,target):
    ir=AdvancedIR(GenericParser(source,lang).program());Normalize(ir).run();return AdvancedEmit(target,ir.classes,pure_functions(ir)).render(ir)
