"""Emit normalized portable object programs."""
from universal_migrator.emit.managed_runtime import (
    C_MANAGED_COLLECT,
    C_MANAGED_HEAD,
    C_MANAGED_RELEASE,
    C_MANAGED_SWEEP,
    C_MANAGED_TAIL,
    CSHARP_MANAGED,
    JAVA_MANAGED,
    PARALLEL,
)
from universal_migrator.emit.portable import RichEmit
from universal_migrator.emit.runtime import C_TEXT_INT, CPP_EXTRA, PY_EXTRA, RUST_EXTRA
from universal_migrator.frontends.advanced_python import AdvancedParser
from universal_migrator.ir.object_nodes import V, require
from universal_migrator.ir.object_normalization import Normalize
from universal_migrator.ir.object_typing import AdvancedIR, pure_functions
from universal_migrator.legacy.backend import (
    C_RUNTIME,
    CSHARP_RUNTIME,
    JAVA_RUNTIME,
    PY_RUNTIME,
    RUST_RUNTIME,
)

_INITIAL_BY_TARGET = {
    'class': {'int': '0', 'float': '0.0', 'bool': 'false', 'str': 'null', 'list': 'null'},
    'rust': {'int': '0', 'float': '0.0', 'bool': 'false', 'str': 'String::new()', 'list': 'Rc::new(RefCell::new(Vec::new()))'},
    'c': {'int': '0', 'float': '0.0', 'bool': '0', 'str': 'NULL', 'list': 'NULL'},
}


class AdvancedEmit(RichEmit):
    def __init__(self,target,classes,pure):
        super().__init__(target);self.classes=classes;self.pure=pure
        self._init_map = _INITIAL_BY_TARGET['rust' if self.r else 'class' if self.class_target else 'c']
    def erase(self,t):return 'list' if t in self.classes else t
    def typ(self,t):
        t=self.erase(t)
        if self.cs and t=='list':return 'List<long>'
        return 'java.util.ArrayList<Long>' if self.j and t=='list' else super().typ(t)
    def expr(self,e):
        if e[0]=='pmap':
            cb='f_'+e[1];a=', '.join(map(self.expr,e[2]));w=str(e[3]);return ('parallel_map2' if len(e[2])==2 else 'parallel_map')+'('+('Main::'+cb if self.j else cb)+', '+a+', '+w+')'
        if e[0]=='var' and self.r and self.erase(self.env[e[1]])=='list':return 'v_'+e[1]+'.clone()'
        if e[0]=='list' and self.j:return 'make_list('+', '.join(map(self.expr,e[1]))+')'
        if e[0]=='list' and self.cs:return 'new List<long> {'+', '.join(map(self.expr,e[1]))+'}'
        return super().expr(e)
    def stmts(self,body,d):
        p='    '*d;out=[];end='' if self.py else ';'
        for s in body:
            k=s[0]
            if k=='append':out.append(p+'append('+self.expr(V(s[1]))+', '+self.expr(s[2])+')'+end)
            elif k=='range_check':
                step=self.expr(V(s[1]))
                if self.py:out.append(p+f'if {step} == 0: raise ValueError("range() arg 3 must not be zero")')
                elif self.j:out.append(p+f'if ({step} == 0) throw new IllegalArgumentException("range() arg 3 must not be zero");')
                elif self.cs:out.append(p+f'if ({step} == 0) throw new ArgumentException("range() arg 3 must not be zero");')
                elif self.r:out.append(p+f'assert!({step} != 0, "range() arg 3 must not be zero");')
                else:out.append(p+f'if ({step} == 0) trap();')
            elif k=='range_advance':
                out.append(p+f'{self.expr(V(s[1]))} = range_advance({self.expr(V(s[1]))}, {self.expr(V(s[2]))}, {self.expr(V(s[3]))})'+end)
            elif k in ('break','continue'):out.append(p+k+end)
            elif k=='return' and self.c and self.managed:out.extend([p+'pop(&frame);',p+'return '+self.expr(s[2])+';'])
            else:out+=super().stmts([s],d)
            if self.c and self.managed and k=='set':
                if s[1] in self.roots:out.append(p+f'roots[{self.roots[s[1]]}] = (const void*)v_{s[1]};')
                out.append(p+'gc_tick();')
        return out or ([p+'pass'] if self.py else [])
    def initial(self,t):
        return self._init_map[self.erase(t)]
    def prologue(self,ir,n,a,d):return []
    def c_managed_runtime(self):
        return C_MANAGED_HEAD+C_MANAGED_RELEASE+C_MANAGED_SWEEP+C_MANAGED_COLLECT+C_MANAGED_TAIL

    def runtime_helpers(self):
        return ''

    def render(self,ir):
        if self.py:runtime=self.runtime_helpers()+PY_RUNTIME+PY_EXTRA+'\ndef append(a,v): a.append(v)\ndef range_advance(i, step, stop):\n    n = i + step\n    return stop if n < -(1 << 63) or n > (1 << 63) - 1 else n\n'
        elif self.j:runtime=JAVA_RUNTIME+JAVA_MANAGED+self.runtime_helpers()+'\n    static long range_advance(long i,long step,long stop){try{return Math.addExact(i,step);}catch(ArithmeticException e){return stop;}}\n'
        elif self.cs:runtime='using System.Collections.Generic;\n'+CSHARP_RUNTIME+CSHARP_MANAGED+self.runtime_helpers()
        elif self.r:runtime=RUST_RUNTIME+RUST_EXTRA+self.runtime_helpers()+'\nfn append(a:Arr,v:i64) {a.borrow_mut().push(v);}\nfn range_advance(i:i64,step:i64,stop:i64)->i64 {i.checked_add(step).unwrap_or(stop)}\n'
        else:runtime=C_RUNTIME+self.c_managed_runtime()+C_TEXT_INT+(CPP_EXTRA if self.t=='cpp' else '')+self.runtime_helpers()+'\nstatic int64_t range_advance(int64_t i,int64_t step,int64_t stop){int64_t n;if(__builtin_add_overflow(i,step,&n))return stop;return n;}\n'
        if ir.callbacks:
            if self.c:runtime=runtime.replace('exit(2);','_Exit(2);') # never free shared memory while workers may be running
            runtime+=PARALLEL[self.t]
        lines=[runtime];d=1 if self.class_target else 0;p='    '*d;q=p+'    '
        if self.c:lines.extend(self.sig(n,a,t)+';' for n,a,t,_ in ir.funcs)
        for n,a,t,b in ir.funcs+[(None,[],None,ir.main)]:
            self.env=ir.locals[n or 'entry'];self.managed=n not in self.pure;sig=self.sig(n,a,t) if n else self.entry_signature();lines.append(p+sig+('' if self.py else ' {'))
            if not self.py:
                param_names = {v for v, _ in a}
                for v,ty in sorted(self.env.items()):
                    if v in param_names:continue
                    init=self.initial(ty)
                    lines.append(q+('let mut v_'+v+': '+self.typ(ty)+' = '+init if self.r else self.typ(ty)+' v_'+v+' = '+init)+';')
            if self.c and self.managed:
                self.roots={v:i for i,v in enumerate(sorted(v for v,ty in self.env.items() if self.erase(ty) in ('list','str','record')))}
                lines.append(q+f'const void *roots[{max(1,len(self.roots))}] = {{0}}; Frame frame; push(&frame,roots,{len(self.roots)});')
                for v,_ in a:
                    if v in self.roots:lines.append(q+f'roots[{self.roots[v]}]=(const void*)v_{v};')
                if n is None:lines.append(q+'atexit(cleanup);')
            lines+=self.prologue(ir,n,a,d+1)
            lines+=self.stmts(b,d+1)
            if self.c and n is None:lines.append(q+'pop(&frame); return 0;')
            if not self.py:lines.append(p+'}')
        if self.class_target:lines.append('}')
        if self.py:lines.append('\nif __name__ == "__main__":\n    main()')
        return '\n'.join(lines)+'\n'


def translate_advanced(source, target):
    ir = AdvancedIR(AdvancedParser(source).program())
    if ir.exception_mode:
        from universal_migrator.emit.object_extensions import (
            ExceptionEmit,
            ExceptionNormalize,
        )
        ExceptionNormalize(ir).run()
        emitter = ExceptionEmit
        pure = set()
    else:
        Normalize(ir).run()
        pure = pure_functions(ir)
        require(ir.callbacks <= pure, 'parallel callback must be proven scalar and side-effect-free')
        require(ir.gather_callbacks <= pure, 'gather coroutine must be proven scalar and side-effect-free')
        emitter = AdvancedEmit
    if ir.graph_mode:
        from universal_migrator.emit.object_extensions import GraphMixin
        emitter = type('GraphEmitter', (GraphMixin, emitter), {})
    return emitter(target, ir.classes, pure).render(ir)
