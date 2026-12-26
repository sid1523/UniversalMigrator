"""Restricted native reference frontends: C/C++ pointers, C++ lvalue references,
Rust direct mutable borrows. All non-escaping scalar cells lower to shared
managed storage. No pointer arithmetic, casts, address comparison, null, or FFI.
"""
import math
import re

from universal_migrator.emit.advanced import AdvancedEmit
from universal_migrator.frontends.brace import OPS, BraceParser, T
from universal_migrator.frontends.python import falls_through, lowercase_boolean
from universal_migrator.ir.object_nodes import B, L, V, require
from universal_migrator.ir.object_normalization import Normalize
from universal_migrator.ir.object_typing import pure_functions
from universal_migrator.ir.portable import TypedIR
from universal_migrator.legacy.frontend import Unsupported

_FLOAT_LIT_RE = re.compile(r'(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')

class RefParser(BraceParser):
    def typ(self):
        if self.lang=='rust' and self.take('&'):
            self.need('mut');self.need('i64');return 'ref'
        t=super().typ()
        if self.lang in ('c','cpp') and self.peek() in ('*','&'):
            k=self.pop();require(t=='int' and (k=='*' or self.lang=='cpp'),'only signed 64-bit scalar reference types');return 'ref' if k=='*' else 'alias'
        return t
    def expr(self,minimum=0):
        x=self.pop()
        if x in ('-','!','*','&'):
            if x=='-' and self.peek()=='9223372036854775808' and self.lang=='rust':self.pop();self.take('i64');left=L(-(1<<63))
            elif x=='&':
                if self.lang=='rust':self.need('mut')
                left=('address',self.expr(80))
            elif x=='*':left=('deref',self.expr(80))
            else:left=('unary','not' if x=='!' else '-',self.expr(80))
        elif x=='(':left=self.expr();self.need(')')
        elif x in ('true','false'):left=L(x=='true')
        elif x.isdigit():
            left=self.native_integer(x)
        elif (limit:=self.native_integer_limit(x)) is not None:left=limit
        elif _FLOAT_LIT_RE.fullmatch(x):
            v=float(x);require(math.isfinite(v),'nonfinite literal');self.take('f64') if self.lang=='rust' else None;left=('literal','float',v)
        else:
            self.i-=1;n=self.name();left=('call',n,tuple(self.args())) if self.take('(') else V(n)
        while self.peek() in OPS:
            p,op=OPS[self.peek()]
            if p<minimum:break
            self.pop();left=B(op,left,self.expr(p+1))
        return left
    def for_clause(self):
        """Parse one supported C or C++ declaration or assignment clause."""
        if self.peek() in T[self.lang]:
            t=self.typ();n=self.name()
            if self.lang=='c':require(t=='int','C for declarations require int64_t')
            else:require(t in ('int','float','bool'),'C++ for declarations require a supported scalar type')
            self.need('=');return ('decl',n,t,self.expr(),True)
        prefix=self.pop() if self.peek() in ('++','--') else None
        n=self.name()
        if prefix:return ('set',n,None,B(prefix[0],V(n),L(1)),True)
        if self.take('='):return ('set',n,None,self.expr(),True)
        if self.peek() in ('++','--'):return ('set',n,None,B(self.pop()[0],V(n),L(1)),True)
        if self.peek() in ('+=','-='):
            op=self.pop()
            return ('set',n,None,B(op[0],V(n),self.expr()),True)
        self.err('for clause supports a scalar declaration, assignment, or increment/decrement')
    def for_stmt(self):
        self.need('for');self.need('(')
        initial=None if self.take(';') else self.for_clause()
        if initial is not None:self.need(';')
        condition=None if self.peek()==';' else self.expr()
        self.need(';')
        update=None if self.peek()==')' else self.for_clause()
        require(update is None or update[0]=='set','C for iteration expression must be an assignment or increment/decrement')
        self.need(')')
        body=self.block() if self.peek()=='{' else [self.stmt()]
        return ('for_c',initial,condition,update,body)
    def cpp_for_stmt(self):
        self.need('for');self.need('(')
        initial=None if self.take(';') else self.for_clause()
        if self.peek()==',':self.err('comma-separated C++ for initializers are unsupported')
        if initial is not None:self.need(';')
        condition=None if self.peek()==';' else self.expr()
        if self.peek()==',':self.err('comma expressions in C++ for conditions are unsupported')
        self.need(';')
        update=None if self.peek()==')' else self.for_clause()
        require(update is None or update[0]=='set','C++ for iteration expression must be an assignment or increment/decrement')
        if self.peek()==',':self.err('comma-separated C++ for updates are unsupported')
        self.need(')')
        body=self.block() if self.peek()=='{' else [self.stmt()]
        return ('for_cpp',initial,condition,update,body)
    def rust_range_for_stmt(self):
        """Parse bounded integer ranges with Rust's exclusive/inclusive ends."""
        self.need('for')
        if self.peek() in ('(', '[', '{', '&'):
            self.err('Rust range-for supports a single identifier pattern only')
        mutable=self.take('mut')
        name=self.name()
        if self.peek()!='in':
            self.err('Rust range-for supports a single identifier pattern only')
        self.need('in')
        if self.peek()=='.':
            self.err('open-ended Rust ranges are unsupported; provide a start and end')
        start=self.expr()
        if self.peek()!='.':
            self.err('Rust for loops support bounded integer ranges only; other iterators are unsupported')
        self.need('.');self.need('.')
        inclusive=self.take('=')
        if self.peek() in ('{','<eof>','.'):
            self.err('open-ended Rust ranges are unsupported; provide a start and end')
        try:end=self.expr()
        except Unsupported:self.err('Rust range end must be a supported signed 64-bit integer expression before the loop body')
        if self.peek()!='{':
            self.err('Rust range end must be a supported signed 64-bit integer expression before the loop body')
        was_mutable=name in self.mutable
        if mutable:self.mutable.add(name)
        try:body=self.block()
        finally:
            if mutable and not was_mutable:self.mutable.remove(name)
        return ('for_rust_range',name,mutable,start,end,inclusive,body)
    def stmt(self):
        x=self.peek();r=self.lang=='rust'
        if x=='for':
            if self.lang=='c':return self.for_stmt()
            if self.lang=='cpp':return self.cpp_for_stmt()
            return self.rust_range_for_stmt()
        if r and x=='if':
            self.pop();condition=self.expr();yes=self.block();no=[]
            if self.take('else'):
                no=[self.stmt()] if self.peek()=='if' else self.block()
            return ('if',condition,yes,no)
        if x in ('if','while','return','printf','puts','println','std') or (x=='print' and self.tokens[self.i+1].text=='!'):return super().stmt()
        if x in ('break','continue'):self.pop();self.end();return (x,)
        if self.take('*'):
            n=self.name();self.need('=');v=self.expr();self.end();return ('derefset',n,v)
        if r and self.take('let'):
            m=self.take('mut');n=self.name();t=self.typ() if self.take(':') else None;require(t!='ref','Rust stored borrows unsupported; borrow directly at a call');k='decl'
            if m:self.mutable.add(n)
        elif not r and x in T[self.lang]:t=self.typ();n=self.name();m=True;k='decl'
        else:
            n=self.name();t=None;m=True;k='set'
            if self.take('('):v=('call',n,tuple(self.args()));self.end();return ('effect',v)
            if r and n not in self.mutable:self.err('assignment to immutable variable')
            if self.peek() in ('++','--','+=','-=','*=','/=','%='):
                op=self.pop();value=L(1) if op in ('++','--') else self.expr()
                self.end();return (k,n,t,B(op[0],V(n),value),m)
        self.need('=');v=self.expr();self.end();return (k,n,t,v,m)
    def params(self):
        a=[];self.need('(')
        if self.take(')'):return a
        if self.lang in ('c','cpp') and self.take('void'):self.need(')');return a
        while True:
            if self.lang=='rust':
                m=self.take('mut');n=self.name();self.need(':');t=self.typ()
                if m:self.mutable.add(n)
            else:t=self.typ();n=self.name();m=True
            a.append((n,t,m))
            if not self.take(','):break
        self.need(')');return a

class RefIR(TypedIR):
    @staticmethod
    def _collect_addressed(nodes, source_sigs):
        addressed = set()
        def scan_expr(e):
            if not isinstance(e, tuple) or not e:
                return
            k = e[0]
            if k == 'address' and len(e) > 1 and isinstance(e[1], tuple) and e[1][0] == 'var':
                addressed.add(e[1][1])
            elif k == 'call':
                sig = source_sigs.get(e[1])
                if sig:
                    for want, arg in zip(sig[0], e[2]):
                        if want == 'alias' and isinstance(arg, tuple) and arg[0] == 'var':
                            addressed.add(arg[1])
                        scan_expr(arg)
                    return
            for part in e[1:]:
                if isinstance(part, tuple):
                    scan_expr(part)
                elif isinstance(part, list):
                    for item in part:
                        scan_expr(item)
        def scan_stmts(stmts):
            for s in stmts:
                if not isinstance(s, tuple) or not s:
                    continue
                k = s[0]
                if k == 'decl' and s[2] == 'alias' and isinstance(s[3], tuple) and s[3][0] == 'var':
                    addressed.add(s[3][1])
                for part in s[1:]:
                    if isinstance(part, list):
                        scan_stmts(part)
                    elif isinstance(part, tuple):
                        if part and part[0] in ('decl', 'set'):
                            scan_stmts([part])
                        else:
                            scan_expr(part)
        scan_stmts(nodes)
        return addressed

    def __init__(self,p):
        self.source_lang=p.lang;self.classes={'ref':None};self.callbacks=set();self.funcs=[];self.locals={};self.sigs={};self.source_sigs={};self.counter=0
        for n,a,t,b in p.funcs:
            require(n not in self.source_sigs and n!='entry' and t in ('int','float','bool'),'duplicate function or escaping reference return');require(len({x for x,_,_ in a})==len(a),'duplicate parameter');self.source_sigs[n]=(tuple(ty for _,ty,_ in a),t);self.sigs[n]=(tuple(self.erase(ty) for _,ty,_ in a),t)
        for n,a,t,b in p.funcs+[(None,[],None,p.main)]:
            self.declared={};self.used=set();self.depth=0;self.loop=0;self.entry=n is None;args=[];prefix=[];env={}
            self.addressed=self._collect_addressed(b, self.source_sigs)
            for v,ty,m in a:
                physical=self.fresh(v);self.used.add(v)
                if ty=='int' and v in self.addressed:
                    incoming=self.fresh('param_'+v);args.append((incoming,'int'));self.declared[incoming]='int';self.declared[physical]='list';prefix.append(('set',physical,'list',('list',(V(incoming),))))
                    env[v]=('int',physical,m,0,True)
                else:
                    args.append((physical,self.erase(ty)));self.declared[physical]=self.erase(ty)
                    env[v]=(ty,physical,m,0,ty=='alias')
            body,ret=self.block(b,env,t);require(n is None or ret,'missing return '+str(n));self.locals[n or 'entry']=self.declared.copy()
            if n:self.funcs.append((n,args,t,prefix+body))
            else:self.main=prefix+body
    @staticmethod
    def erase(t):return 'ref' if t in ('ref','alias') else t
    def fresh(self,n):self.counter+=1;return f'__mig_ref_{self.counter}_{n}'
    def lookup(self,n,env):require(n in env,'uninitialized or out-of-scope variable '+n);return env[n]
    def assign(self,n,e,env):
        ty,p,mutable,d,boxed=self.lookup(n,env);require(mutable and not(self.source_lang=='rust' and ty=='ref'),'immutable or escaping reference assignment')
        t,v=self.expr(e,env);require(t==('int' if ty=='alias' else ty),'assignment type mismatch')
        return ('store',p,L(0),v) if boxed else ('set',p,self.erase(ty),v)
    @staticmethod
    def loop_continues(body,update):
        """Run the current counted-loop update on continues owned by this loop."""
        out=[]
        for s in body:
            if s[0]=='continue':out.extend(update);out.append(s)
            elif s[0]=='if':out.append(('if',s[1],RefIR.loop_continues(s[2],update),RefIR.loop_continues(s[3],update)))
            else:out.append(s)  # Nested loops own their own continue statements.
        return out
    @staticmethod
    def reads_name(expression,name):
        if not isinstance(expression,tuple):return False
        if expression and expression[0]=='var':return expression[1]==name
        return any(RefIR.reads_name(part,name) for part in expression[1:] if isinstance(part,tuple))
    def lvalue(self,e,env):
        if e[0]=='var':
            t,v,m,d,boxed=self.lookup(e[1],env);require(t in ('int','alias') and d==0 and boxed,'address must refer to function-scope scalar');require(self.source_lang!='rust' or m,'mutable borrow requires mutable scalar');return V(v)
        if e[0]=='deref':
            t,v=self.expr(e[1],env);require(t=='ref','dereference requires reference');return v
        raise Unsupported('address requires scalar lvalue')
    def effectful(self,e):
        if e[0]=='call':return any(t in ('ref','alias') for t in self.source_sigs.get(e[1],((),None))[0]) or any(self.effectful(a) for a in e[2])
        if e[0] in ('binary',):return self.effectful(e[2]) or self.effectful(e[3])
        if e[0] in ('unary',):return self.effectful(e[2])
        if e[0] in ('address','deref'):return self.effectful(e[1])
        return False
    def expr(self,e,env):
        k=e[0]
        if k=='var':
            t,v,m,d,boxed=self.lookup(e[1],env);return ('int',('index',V(v),L(0))) if boxed else (t,V(v))
        if k=='address':return 'ref',self.lvalue(e[1],env)
        if k=='deref':
            t,v=self.expr(e[1],env);require(t=='ref','dereference requires pointer');return 'int',('index',v,L(0))
        if k=='call':
            n=e[1];sig=self.source_sigs.get(n);require(sig is not None and len(sig[0])==len(e[2]),'unknown function or arity mismatch '+n)
            args=[]
            for want,a in zip(sig[0],e[2]):
                require(not self.effectful(a),'nested effectful reference calls unsupported')
                if want=='alias':v=self.lvalue(a,env)
                else:
                    got,v=self.expr(a,env);require(got==want,'argument type mismatch')
                if want=='ref' and self.source_lang=='rust':
                    # The portable subset admits only direct borrows/reborrows and a single mutable reference argument.
                    require(len(e[2])==1 and a[0] in ('address','var'),'Rust mutable-borrow calls must have one argument')
                args.append(v)
            return sig[1],('call',n,tuple(args))
        if k=='binary' and self.source_lang in ('c','cpp') and e[1] in ('and','or'):
            # C and C++ sequence the left operand of &&/|| before the right operand.
            # Permit a direct bool-returning call on either side; compound
            # effectful operands remain rejected because their internal
            # operand evaluation order may be unspecified.
            for operand in e[2:4]:
                require(not self.effectful(operand) or operand[0]=='call',
                        'effectful reference call must be a complete logical operand')
        elif k in ('binary','unary') and self.source_lang in ('c','cpp'):
            require(not self.effectful(e),'effectful reference call must be a complete expression')
        if k in ('binary','unary') and self.source_lang=='rust':
            require(not self.effectful(e),'nested effectful borrow calls unsupported')
        return super().expr(e,env)
    def block(self,body,env,ret_type):
        env=env.copy();out=[];ret=False
        for s in body:
            require(not ret,'unreachable statement');k=s[0]
            if k in ('decl','set'):
                _,n,ann,e,m=s
                if k=='decl':
                    require(n not in self.used and n not in self.sigs,'duplicate or shadowed declaration '+n);self.used.add(n);p=self.fresh(n)
                    if ann=='alias':t='alias';v=self.lvalue(e,env)
                    else:t,v=self.expr(e,env);require(ann is None or t==ann,'initializer type mismatch')
                    ann=t
                    require(not (self.source_lang=='rust' and t=='ref'),'stored Rust borrow unsupported')
                    boxed_int=ann=='int' and n in self.addressed and self.depth==0
                    boxed=ann=='alias' or boxed_int
                    env[n]=(ann,p,m,self.depth,boxed)
                    physical='list' if boxed_int else self.erase(ann);self.declared[p]=physical;out.append(('set',p,physical,('list',(v,)) if boxed_int else v))
                else:out.append(self.assign(n,e,env))
            elif k=='derefset':
                ty,p,m,d,_=self.lookup(s[1],env);require(ty=='ref','dereference assignment requires pointer');t,v=self.expr(s[2],env);require(t=='int' and not self.effectful(s[2]),'pointer write requires scalar effect-free RHS');out.append(('store',p,L(0),v))
            elif k=='effect':
                t,v=self.expr(s[1],env);p=self.fresh('discard');self.declared[p]=t;out.append(('set',p,t,v))
            elif k in ('return','print','write'):
                t,v=self.expr(s[1],env)
                if k=='return':require(t==ret_type and t!='ref','return type mismatch');ret=True
                else:
                    allowed=('int','str','bool') if self.source_lang=='rust' else ('int','str')
                    require(self.entry and t in allowed,'unsupported print type or scope')
                    if t=='bool':t,v='str',lowercase_boolean(v)
                out.append((k,t,v))
            elif k in ('if','while'):
                t,v=self.expr(s[1],env);require(t=='bool','condition requires bool');self.depth+=1
                if k=='while':self.loop+=1
                a,ar=self.block(s[2],env,ret_type)
                if k=='while':self.loop-=1;out.append((k,v,a))
                else:b,br=self.block(s[3],env,ret_type);ret=ar and br;out.append((k,v,a,b))
                self.depth-=1
            elif k=='for_c':
                _,initial,condition,update,body=s;loop_env=env.copy();self.depth+=1
                if initial is not None:
                    _,n,ann,e,m=initial
                    if initial[0]=='decl':
                        require((n not in self.used or n in loop_env) and n not in self.sigs,'duplicate or shadowed declaration '+n);self.used.add(n)
                        t,v=self.expr(e,loop_env);require(t==ann,'initializer type mismatch')
                        p=self.fresh(n);loop_env[n]=(ann,p,m,self.depth,False);self.declared[p]='int';out.append(('set',p,'int',v))
                    else:out.append(self.assign(n,e,loop_env))
                if condition is None:cond=L(True)
                else:
                    t,cond=self.expr(condition,loop_env);require(t=='bool','C for condition requires a boolean expression')
                update_ir=[] if update is None else [self.assign(update[1],update[3],loop_env)]
                self.loop+=1;a,_=self.block(body,loop_env,ret_type);self.loop-=1
                a=self.loop_continues(a,update_ir)
                if falls_through(a):a.extend(update_ir)
                out.append(('while',cond,a));self.depth-=1
            elif k=='for_cpp':
                _,initial,condition,update,body=s;loop_env=env.copy();old_used=self.used.copy();self.depth+=1
                if initial is not None:
                    _,n,ann,e,m=initial
                    if initial[0]=='decl':
                        require(n not in self.sigs,'C++ for variable shadows a function '+n)
                        require(not self.reads_name(e,n),'self-referential C++ for initializer is unsupported')
                        t,v=self.expr(e,loop_env);require(t==ann,'initializer type mismatch')
                        p=self.fresh(n);loop_env[n]=(ann,p,m,self.depth,False)
                        physical=self.erase(ann);self.declared[p]=physical
                        out.append(('set',p,physical,v))
                    else:out.append(self.assign(n,e,loop_env))
                if condition is None:cond=L(True)
                else:
                    t,cond=self.expr(condition,loop_env);require(t=='bool','C++ for condition requires a boolean expression')
                update_ir=[] if update is None else [self.assign(update[1],update[3],loop_env)]
                self.loop+=1;a,_=self.block(body,loop_env,ret_type);self.loop-=1
                a=self.loop_continues(a,update_ir)
                if falls_through(a):a.extend(update_ir)
                out.append(('while',cond,a))
                self.depth-=1;self.used=old_used
            elif k=='for_rust_range':
                require(self.source_lang=='rust','Rust range loop in non-Rust source')
                _,n,mutable,start,end,inclusive,body=s
                # A Rust for-pattern introduces a binding in a nested scope,
                # so it may shadow an outer local; function items remain out
                # of scope for this deliberately small call-resolution model.
                require(n not in self.sigs,'Rust for binding shadows a function '+n)
                start_type,start_value=self.expr(start,env);end_type,end_value=self.expr(end,env)
                require(end_type=='int','Rust range end must be a supported signed 64-bit integer expression')
                require(start_type=='int','Rust range start must be a supported signed 64-bit integer expression')
                old_used=self.used.copy();self.used.add(n);self.depth+=1
                start_name=self.fresh('rust_range_start');self.declared[start_name]='int'
                end_name=self.fresh('rust_range_end');self.declared[end_name]='int'
                counter_name=self.fresh('rust_range_next');self.declared[counter_name]='int'
                item_name=self.fresh(n);self.declared[item_name]='int'
                # Separate assignments preserve left-to-right, once-only bound evaluation.
                out.append(('set',start_name,'int',start_value))
                out.append(('set',end_name,'int',end_value))
                out.append(('set',counter_name,'int',V(start_name)))
                out.append(('set',item_name,'int',V(counter_name)))
                loop_env=env.copy();loop_env[n]=('int',item_name,mutable,self.depth,False)
                self.loop+=1
                loop_body,_=self.block(body,loop_env,ret_type)
                self.loop-=1
                typed=lambda op,left,right,ty:('binary',op,ty,left,right)
                increment=typed('+',V(counter_name),L(1),'int')
                update=[('if',typed('==',V(counter_name),V(end_name),'bool'),[('break',)],
                         [('set',counter_name,'int',increment)])]
                if not inclusive:update=[('set',counter_name,'int',increment)]
                loop_body=[('set',item_name,'int',V(counter_name)), *loop_body]
                loop_body=self.loop_continues(loop_body,update)
                if falls_through(loop_body):loop_body.extend(update)
                operator='<=' if inclusive else '<'
                out.append(('while',typed(operator,V(counter_name),V(end_name),'bool'),loop_body))
                self.depth-=1;self.used=old_used
            elif k in ('break','continue'):require(self.loop>0,'loop control outside loop');out.append((k,));ret=True
            else:raise Unsupported('unsupported reference statement '+k)
        return out,ret

def translate_references(source,lang,target):
    require(lang in ('c','cpp','rust'),'reference frontend supports C, C++, Rust');p=RefParser(source,lang).program();ir=RefIR(p);Normalize(ir).run();return AdvancedEmit(target,ir.classes,pure_functions(ir)).render(ir)
