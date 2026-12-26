"""Type, scope and definite-assignment validation for the shared semantic IR."""
from universal_migrator.legacy.frontend import Unsupported


class IR:
    def __init__(self,parser):
        self.lang=parser.lang;self.sigs={};self.funcs=[];self.loop_depth=0
        for name,args,_ in parser.funcs:
            if name in self.sigs:raise Unsupported('duplicate function '+name)
            self.sigs[name]=len(args)
        for name,args,body in parser.funcs:
            if len(set(args))!=len(args) or set(args)&self.sigs.keys():raise Unsupported('duplicate or shadowing parameter')
            self.declared=set(args)
            b,_,ret=self.block(body,set(args),True)
            if not ret:raise Unsupported('missing return: '+name)
            self.funcs.append((name,args,b))
        self.declared=set();self.main,_,_=self.block(parser.main,set(),False)
    def check(self,n,env,expected):
        k=n[0];actual='int'
        if k=='var':
            if n[1] not in env:raise Unsupported('unresolved or uninitialized variable '+n[1])
        elif k=='call':
            if self.sigs.get(n[1])!=len(n[2]):raise Unsupported('unknown function or wrong arity '+n[1])
            for a in n[2]:self.check(a,env,'int')
        elif k=='cmp':
            actual='bool';self.check(n[2],env,'int');self.check(n[3],env,'int')
        elif k=='logic':
            actual='bool'
            for a in n[2]:self.check(a,env,'bool')
        elif k=='not':actual='bool';self.check(n[1],env,'bool')
        elif k=='bool':actual='bool'
        elif k=='neg':self.check(n[1],env,'int')
        elif k in ('add','sub','mul','div','mod','tdiv','tmod'):
            self.check(n[1],env,'int');self.check(n[2],env,'int')
        elif k!='lit':raise Unsupported('unknown expression '+k)
        if actual!=expected:raise Unsupported(f'expected {expected}, received {actual}')
    def block(self,body,env,fn):
        out=[];env=set(env);ret=False
        for n in body:
            if ret:raise Unsupported('unreachable statement')
            k=n[0]
            if k=='pass':continue
            if k in ('decl','set'):
                name=n[1];self.check(n[2],env,'int')
                if name in self.sigs:raise Unsupported('shadowing function '+name)
                if k=='decl':
                    if name in self.declared:raise Unsupported('duplicate or shadowing declaration '+name)
                    self.declared.add(name)
                elif self.lang!='python' and name not in env:raise Unsupported('assignment to undeclared '+name)
                env.add(name);out.append(('set',name,n[2]))
            elif k=='return':
                if not fn:raise Unsupported('return outside integer function')
                self.check(n[1],env,'int');out.append(n);ret=True
            elif k=='print':
                if fn:raise Unsupported('functions must be pure')
                self.check(n[1],env,'int');out.append(n)
            elif k=='if':
                self.check(n[1],env,'bool');a,ae,ar=self.block(n[2],env,fn);b,be,br=self.block(n[3],env,fn)
                out.append(('if',n[1],a,b));ret=ar and br
                if self.lang=='python':env=be if ar else ae if br else ae&be
            elif k=='while':
                self.check(n[1],env,'bool');self.loop_depth+=1
                try:a,_,_=self.block(n[2],env,fn)
                finally:self.loop_depth-=1
                out.append(('while',n[1],a))
            elif k in ('break','continue'):
                if not self.loop_depth:raise Unsupported(k+' outside loop')
                out.append(n)
            else:raise Unsupported('unknown statement '+k)
        return out,env,ret
