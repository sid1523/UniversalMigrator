"""Normalize portable object IR and preserve evaluation order."""
from universal_migrator.ir.object_nodes import L, V
from universal_migrator.legacy.frontend import Unsupported


class Normalize:
    """A-normal form makes evaluation order and GC safe points explicit."""
    def __init__(self,ir):self.ir=ir;self.n=0
    def temp(self,t):
        self.n+=1;n='__mig_anf'+str(self.n);self.env[n]=t;return n
    def type(self,e):
        k=e[0]
        if k=='literal':return e[1]
        if k=='var':return self.env[e[1]]
        if k=='null':return 'null'
        if k=='null_test':return 'bool'
        if k=='record_make':return e[1]
        if k=='field_get':return e[1]
        if k=='call':return self.ir.sigs[e[1]][1]
        if k=='text':return 'str'
        if k=='conditional':return self.type(e[2])
        if k in ('list','pmap','comprehension'):return 'list'
        if k in ('index','length'):return 'int'
        if k=='unary':return e[2]
        if k=='binary':return 'bool' if e[1] in ('and','or','==','!=','<','>','<=','>=') else e[2]
        raise Unsupported('unknown ANF expression')
    def expr(self,e,*,expected=None):
        k=e[0];t=expected or self.type(e)
        # Snapshot even variable reads: a later operand may mutate/rebind a shared value.
        pre=[]
        if k=='comprehension':
            result=self.temp('list');body=[('append',result,e[1])]
            for var,kind,source,tests in reversed(e[2]):
                for test in reversed(tests):body=[('if',test,body,[])]
                if kind=='range':body=[('range_step',var,*source,body)]
                else:body=[('comp_iter',var,source,body)]
            return [('set',result,'list',('list',()))]+self.block(body),V(result)
        def arg(a):
            p,v=self.expr(a);pre.extend(p);return v
        if k=='binary' and e[1] in ('and','or'):
            a=arg(e[3]);n=self.temp('bool');pre.append(('set',n,'bool',a));p,b=self.expr(e[4]);p.append(('set',n,'bool',b));cond=V(n) if e[1]=='and' else ('unary','not','bool',V(n));pre.append(('if',cond,p,[]));return pre,V(n)
        if k=='conditional':
            condition=arg(e[1]);n=self.temp(t)
            yes,y=self.expr(e[2],expected=t);no,z=self.expr(e[3],expected=t)
            pre.append(('if',condition,yes+[('set',n,t,y)],no+[('set',n,t,z)]))
            return pre,V(n)
        if k=='record_make':
            vals=[(ty,arg(v)) for ty,v in e[3]];n=self.temp(t);pre.append(('set',n,t,('record_new',e[2],len(vals))))
            for i,(ty,v) in enumerate(vals,1):pre.append(('field_set',ty,V(n),i,v))
            return pre,V(n)
        if k=='field_get':e=(*e[:2],arg(e[2]),e[3])
        elif k=='null_test':e=('null_test',arg(e[1]),e[2])
        elif k=='call':e=('call',e[1],tuple(arg(a) for a in e[2]))
        elif k=='pmap':e=('pmap',e[1],tuple(arg(a) for a in e[2]),e[3])
        elif k=='list':e=('list',tuple(arg(a) for a in e[1]))
        elif k=='index':e=('index',arg(e[1]),arg(e[2]))
        elif k=='length':e=('length',e[1],arg(e[2]))
        elif k=='text':e=('text',e[1],arg(e[2]))
        elif k=='unary':e=(*e[:3],arg(e[3]))
        elif k=='binary':e=(*e[:3],arg(e[3]),arg(e[4]))
        n=self.temp(t);pre.append(('set',n,t,e));return pre,V(n)
    def guard(self,flag):return ('unary','not','bool',V(flag))
    def block(self,body,flag=None):
        out=[]
        for s in body:
            k=s[0];q=[]
            if k=='set':p,v=self.expr(s[3],expected=s[2]);q=p+[('set',s[1],s[2],v)]
            elif k=='field_set':
                p,v=self.expr(s[4],expected=s[1]);r,a=self.expr(s[2]);q=p+r+[('field_set',s[1],a,s[3],v)]
            elif k=='store':
                # Python assignment evaluates RHS first, then receiver and index.
                p,v=self.expr(s[3]);r,a=self.expr(V(s[1]));z,i=self.expr(s[2]);q=p+r+z+[('store',a[1],i,v)]
            elif k=='append':
                # Receiver before argument for a method call.
                p,a=self.expr(V(s[1]));r,v=self.expr(s[2]);q=p+r+[('append',a[1],v)]
            elif k in ('return','print','write'):p,v=self.expr(s[2],expected=s[1]);q=p+[(k,s[1],v)]
            elif k=='if':p,v=self.expr(s[1]);q=p+[('if',v,self.block(s[2],flag),self.block(s[3],flag))]
            elif k=='while':
                p,v=self.expr(s[1]);b=self.block(s[2],flag);test=p+[('if',('unary','not','bool',v),[('break',)],[])]+b
                if flag:test=[('if',V(flag),[('break',)],[])]+test
                q=[('while',L(True),test)]
            elif k=='range':
                _,n,lim,stop,b=s;p,v=self.expr(stop);i=self.temp('int');q=p+[('set',lim,'int',v),('set',i,'int',L(0)),('while',('binary','<','int',V(i),V(lim)),[('set',n,'int',V(i)),('set',i,'int',('binary','+','int',V(i),L(1)))]+self.block(b))]
            elif k=='comp_iter':
                _,n,source,b=s;p,v=self.expr(source);i=self.temp('int');arr=self.temp('list')
                cond=('binary','<','int',V(i),('length','list',V(arr)))
                q=p+[('set',arr,'list',v),('set',i,'int',L(0)),('while',cond,[('set',n,'int',('index',V(arr),V(i))),('set',i,'int',('binary','+','int',V(i),L(1)))]+self.block(b))]
            elif k=='range_step':
                _,n,start,stop,step,b=s
                p0,v0=self.expr(start);p1,v1=self.expr(stop);p2,v2=self.expr(step)
                i=self.temp('int')
                typed=lambda op,a,b,t:('binary',op,t,a,b)
                cond=typed('or',typed('and',typed('>',v2,L(0),'int'),typed('<',V(i),v1,'int'),'bool'),typed('and',typed('<',v2,L(0),'int'),typed('>',V(i),v1,'int'),'bool'),'bool')
                loop=[('set',n,'int',V(i)),('range_advance',i,v2[1],v1[1])]+self.block(b)
                q=p0+p1+p2+[('range_check',v2[1]),('set',i,'int',v0),('while',cond,loop)]
            elif k=='try':
                f=s[1];q=[('set',f,'bool',L(False))]+self.block(s[2],f)+[('if',V(f),self.block(s[3]),[])]
            elif k=='raise':q=[('set',s[1],'bool',L(True))]
            elif k in ('break','continue'):q=[s]
            else:raise Unsupported('unknown normalization statement '+k)
            out.append(('if',self.guard(flag),q,[])) if flag else out.extend(q)
        return out
    def run(self):
        for i,(n,a,t,b) in enumerate(self.ir.funcs):
            self.env=self.ir.locals[n];self.ir.funcs[i]=(n,a,t,self.block(b))
        self.env=self.ir.locals['entry'];self.ir.main=self.block(self.ir.main);return self.ir
