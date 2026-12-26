"""Type and specialize portable objects and functions."""
from collections import deque

from universal_migrator.frontends.python import TYPES, lowercase_boolean
from universal_migrator.ir.object_nodes import EXCEPTION_NAMES, L, V, require
from universal_migrator.ir.portable import TypedIR
from universal_migrator.legacy.frontend import Unsupported


class AdvancedIR(TypedIR):
    def __init__(self,p):
        self.p=p;self.graph_mode=p.lang=='python' and (any(ty!='int' for _,(_,ms) in p.classes.items() for _,ty in ms.get('__init__',([],None,[]))[0][1:]) or getattr(p,'future_annotations',False));self.exception_mode=getattr(p,'exceptions',False);require(not (self.exception_mode and getattr(p,'threadpool',False)),'explicit exceptions with parallel maps unsupported');self.source_lang=p.lang;self.sigs={};self.funcs=[];self.locals={};self.names={};self.classes={};self.pending=deque();self.generic=p.generic;require(not set(self.generic)&(EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor','self'}),'reserved generic name');self.special={};self.counter=0;self.loop=0;self.handler=None;self.is_async=False;self.in_entry=False;self.callbacks=set();self.gather_callbacks=set();self.comp_bindings={}
        for c,(base,methods) in p.classes.items():
            require(c not in TYPES and c not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor','self'}) and (base is None or base in self.classes),'base must be an earlier class')
            require(not any(n.startswith('__') and n!='__init__' for n in methods),'special methods unsupported')
            prev=self.classes[base] if base else None
            table=dict(prev['methods']) if prev else {}
            if prev and '__init__' not in methods:
                fields,field_types,ctor=prev['fields'],prev['field_types'],prev['ctor']
            else:
                require('__init__' in methods,'root class needs explicit constructor')
                a,t,b=methods['__init__'];ctor=a[1:];params=dict(ctor)
                require(t=='None' and len(dict(a))==len(a) and len(params)==len(ctor) and all(ty=='int' or (self.graph_mode and ty.rstrip('?') in p.classes) for _,ty in ctor),'constructor supports integer and nominal reference fields only')
                inherited=prev['fields'] if prev else {}
                assignments={};types={};forwarded=False
                for stmt in b:
                    if stmt[0]=='super_ctor':
                        require(self.source_lang=='python' and prev and not forwarded and not assignments and 'super' not in params and 'super' not in p.classes and 'super' not in p.generic and not any(n=='super' for n,_,_,_ in p.funcs),'super constructor must be first and unshadowed in a derived constructor')
                        args=stmt[1];parent=prev['ctor']
                        require(len(args)==len(parent) and all(x[0]=='var' and params.get(x[1])==ty for x,(_,ty) in zip(args,parent)),'super constructor requires matching typed parameters')
                        mapping={name:x[1] for x,(name,_) in zip(args,parent)}
                        for field,(_,param) in inherited.items():assignments[field]=mapping[param];types[field]=prev['field_types'][field]
                        forwarded=True;continue
                    require(stmt[0]=='fieldset' and stmt[1]=='self' and stmt[3][0]=='var' and stmt[3][1] in params and stmt[2] not in assignments,'constructor requires direct parameter-to-field assignments')
                    field,param=stmt[2],stmt[3][1];ty=params[param]
                    require(field not in inherited or prev['field_types'][field]==ty,'inherited field type mismatch')
                    require(field not in table,'field shadows inherited method')
                    assignments[field]=param;types[field]=ty
                require(assignments and inherited.keys() <= assignments.keys(),'constructor must initialize all inherited fields')
                fields={field:(i,assignments[field]) for field,(i,_) in inherited.items()}
                for field,param in assignments.items():
                    if field not in fields:fields[field]=(len(fields)+1,param)
                field_types={field:types[field] for field in fields}
            tag=len(self.classes)+1;self.classes[c]={'base':base,'tag':tag,'fields':fields,'field_types':field_types,'ctor':ctor,'methods':table}
            for m,(a,t,b) in methods.items():
                if m=='__init__':continue
                require(m not in fields,'field/method conflict');sig=(tuple(ty for _,ty in a[1:]),t)
                if m in table:require(table[m][1]==sig,'override signature mismatch')
                key=f'__mig_impl_{tag}_{m}';table[m]=(key,sig);self.register(key,a,t,b)
            self.register('__mig_ctor_'+c,ctor,c,[('return',('record',c))])
        for n,a,t,b in p.funcs:self.register(n,a,t,b)
        require(not (set(p.classes)&(set(self.names)|set(p.generic))),'class/function name collision')
        # Dispatch wrappers use closed-world tag checks; all classes are now known.
        for c,info in self.classes.items():
            for m,(_, (args,t)) in info['methods'].items():
                a=[('self',c)]+[(f'__mig_arg{i}',ty) for i,ty in enumerate(args)];cases=[]
                for d,di in self.classes.items():
                    if self.sub(d,c):cases.append((di['tag'],di['methods'][m][0],d))
                self.register('__mig_dispatch_'+c+'_'+m,a,t,[('dispatch',cases,a,t)])
        self.check_types();self.drain()
        self.declared={};self.is_async=False;self.in_entry=True;self.loop=0;self.handler=None;self.main,_,_=self.block(p.main,{},None);self.locals['entry']=self.declared.copy();self.in_entry=False;self.drain()
        if any(stmt[0]=='super_ctor' for _,methods in p.classes.values() for stmt in methods.get('__init__',([],None,[]))[2]):
            require('super' not in self.locals['entry'],'super constructor requires unshadowed builtin')
    def register(self,n,a,t,b):
        require(n not in self.names and n not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor','self','entry'}) and len(dict(a))==len(a) and not set(dict(a))&(EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}),'duplicate or reserved function/parameter '+n);self.names[n]=n;self.sigs[n]=(tuple(ty for _,ty in a),t);self.pending.append((n,a,t,b))
    def check_types(self):
        for a,t in self.sigs.values():require(all(self.valid_type(x) for x in (*a,t)),'unknown or unsupported type')
    def valid_type(self,t):return t in TYPES or t in self.classes or (self.graph_mode and t.endswith('?') and t[:-1] in self.classes)
    def isrec(self,t):return isinstance(t,str) and t.rstrip('?') in self.classes
    def sub(self,a,b):
        while a in self.classes:
            if a==b:return True
            a=self.classes[a]['base']
        return a==b
    def compatible(self,actual,expected):
        if self.graph_mode and self.isrec(expected) and expected.endswith('?'):
            return actual=='null' or (self.isrec(actual) and self.sub(actual.rstrip('?'),expected[:-1]))
        return actual==expected or (actual in self.classes and self.sub(actual,expected))
    def drain(self):
        while self.pending:
            n,a,t,b=self.pending.popleft();self.declared=dict(a);self.is_async=n in self.p.asyncs;self.loop=0;self.handler=None
            require(not set(self.declared)&(set(self.names)|set(self.classes)|set(self.generic)),'parameter shadows declaration')
            bb,_,ret=self.block(b,dict(a),t);require(ret,'missing return '+n);self.locals[n]=self.declared.copy();self.funcs.append((n,a,t,bb))
    def fresh(self,t):
        self.counter+=1;n='__mig_tmp'+str(self.counter);self.declared[n]=t;return n
    def invoke(self,n,args,env,*,allow_async=False):
        require(n not in self.p.asyncs or allow_async,'async call must be awaited or run');require(not allow_async or n in self.p.asyncs,'await requires async function')
        vals=[self.expr(x,env) for x in args];ts=tuple(t for t,_ in vals);vs=tuple(v for _,v in vals)
        if n in self.classes:n='__mig_ctor_'+n
        if n in self.generic:
            g,a,t,b=self.generic[n]
            parameters=(g,) if isinstance(g,str) else tuple(g)
            require(len(a)==len(ts),'generic arity mismatch')
            substitution={}
            for param in parameters:
                matches={actual for (_,ann),actual in zip(a,ts) if ann==param}
                require(len(matches)==1,'generic requires one inferred type per parameter')
                ty=next(iter(matches));require(ty in TYPES,'generic specialization supports built-in types only')
                substitution[param]=ty
            key=(n,tuple(substitution[p] for p in parameters))
            if key not in self.special:
                q=(f'__mig_gen_{n}_'+key[1][0] if len(key[1])==1 else f'__mig_multi_{len(n)}_{n}_'+'_'.join(key[1]));self.special[key]=q
                def subst(stmts):
                    out=[]
                    for s in stmts:
                        if s[0]=='set' and s[2] in substitution:s=(s[0],s[1],substitution[s[2]],s[3])
                        elif s[0]=='if':s=('if',s[1],subst(s[2]),subst(s[3]))
                        elif s[0] in ('while','for','for_range'):s=(*s[:-1],subst(s[-1]))
                        elif s[0]=='try':s=('try',subst(s[1]),tuple((tags,subst(h)) for tags,h in s[2]),subst(s[3]))
                        out.append(s)
                    return out
                self.register(q,[(x,substitution.get(y,y)) for x,y in a],substitution.get(t,t),subst(b));self.check_types()
            n=self.special[key]
        sig=self.sigs.get(n);require(sig is not None and len(ts)==len(sig[0]) and all(self.compatible(a,b) for a,b in zip(ts,sig[0])),'unknown function or argument mismatch: '+n);return sig[1],('call',n,vs)
    def expr(self,e,env):
        k=e[0]
        if k=='var' and e[1] in self.comp_bindings:
            return 'int',V(self.comp_bindings[e[1]])
        if k=='comprehension':
            require(not self.exception_mode,'comprehensions with explicit exception mode unsupported')
            saved=self.comp_bindings.copy();local=env.copy();clauses=[]
            try:
                for name,(kind,source),guards in e[2]:
                    require(name not in self.names and name not in self.classes and name not in self.generic and name not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}),'comprehension target shadows a declaration')
                    if kind=='range':
                        values=[self.expr(a,local) for a in source];require(all(t=='int' for t,_ in values),'comprehension range requires ints');typed=tuple(v for _,v in values)
                    else:
                        t,typed=self.expr(source,local);require(t=='list','comprehension iterable requires integer list or range')
                    var=self.fresh('int');self.comp_bindings[name]=var;local[var]='int'
                    tests=[self.expr(g,local) for g in guards];require(all(t=='bool' for t,_ in tests),'comprehension filter requires bool')
                    clauses.append((var,kind,typed,tuple(v for _,v in tests)))
                t,value=self.expr(e[1],local);require(t=='int','comprehension result must be int')
                return 'list',('comprehension',value,tuple(clauses))
            finally:self.comp_bindings=saved
        if k=='pmap':
            values=[self.expr(a,env) for a in e[2]];require(all(t=='list' for t,_ in values),'parallel map inputs must be list[int]');return 'list',('pmap',e[1],tuple(v for _,v in values),e[3])
        if k=='null':
            require(self.graph_mode,'None requires nominal graph mode');return 'null',e
        if k=='null_test':
            t,v=self.expr(e[1],env);require(self.graph_mode and (self.isrec(t) or t=='null'),'identity test requires nominal reference');return 'bool',('null_test',v,e[2])
        if k=='record':
            c=e[1];info=self.classes[c]
            if self.graph_mode:return c,('record_make',c,info['tag'],tuple((info['field_types'][n],V(p)) for n,(_,p) in info['fields'].items()))
            return c,('list',(L(info['tag']),*(V(p) for _,p in info['fields'].values())))
        if k=='field':
            t,v=self.expr(e[1],env);c=t.rstrip('?');require(c in self.classes and e[2] in self.classes[c]['fields'],'unknown field');i=self.classes[c]['fields'][e[2]][0];ty=self.classes[c]['field_types'][e[2]]
            return (ty,('field_get',ty,v,i)) if self.graph_mode else ('int',('index',v,L(i)))
        if k=='method':
            if e[1]==V('asyncio') and e[2]=='run':
                require(self.p.asyncio and self.in_entry and len(e[3])==1 and e[3][0][0]=='call','asyncio.run requires one async call outside coroutine');call=e[3][0];return self.invoke(call[1],call[2],env,allow_async=True)
            t,v=self.expr(e[1],env);require(t in self.classes and e[2] in self.classes[t]['methods'],'unknown method');return self.invoke('__mig_dispatch_'+t+'_'+e[2],(e[1],*e[3]),env)
        if k=='await':
            call=e[1]
            require(self.is_async,'await requires an async function')
            if call[0]=='method' and call[1]==V('asyncio') and call[2]=='gather':
                require(self.p.asyncio and not self.exception_mode,'gather requires asyncio and no explicit exception mode')
                values=[]
                for operand in call[3]:
                    require(operand[0]=='call' and all(a[0] in ('literal','var') for a in operand[2]),
                            'gather requires direct async calls with already evaluated arguments')
                    t,v=self.invoke(operand[1],operand[2],env,allow_async=True)
                    require(t=='int','gather requires integer-returning coroutines')
                    self.gather_callbacks.add(v[1]);values.append(v)
                return 'list',('list',tuple(values))
            require(call[0]=='call','await requires a direct async function call')
            return self.invoke(call[1],call[2],env,allow_async=True)
        if k=='call' and e[1]!='len':return self.invoke(e[1],e[2],env)
        return super().expr(e,env)
    def block(self,body,env,ret_type):
        env=env.copy();out=[];ret=False
        for s in body:
            require(not ret,'unreachable statement');k=s[0]
            if k=='pass':continue
            if k=='pmapset':
                _,pool,n,ann,f,e,w=s;require(self.p.threadpool and pool!=n and pool not in self.declared and pool not in self.names and pool not in self.classes and pool not in self.generic and pool not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}),'parallel map requires a fresh pool name');require(f not in self.p.asyncs and self.sigs.get(f)==(('int',)*len(e),'int'),'parallel callback must have matching integer signature');self.callbacks.add(f);s=('set',n,ann,('pmap',f,e,w));k='set'
            if k in ('set','decl'):
                _,n,ann,e=s;t,v=self.expr(e,env);ty=ann or self.declared.get(n,t);
                if self.source_lang!='python':
                    require((k=='decl' and n not in self.declared) or (k=='set' and n in env),'duplicate or out-of-scope variable '+n)
                require(self.valid_type(ty),'unknown variable type');require(n not in self.names and n not in self.classes and n not in self.generic and n not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}) and self.compatible(t,ty) and self.declared.get(n,ty)==ty,'incompatible variable '+n);self.declared[n]=ty;env[n]=ty;out.append(('set',n,ty,v))
            elif k in ('store','fieldset'):
                _,n,i,e=s;t,v=self.expr(e,env)
                if k=='fieldset' and self.graph_mode:
                    c=env.get(n,'').rstrip('?');require(c in self.classes and i in self.classes[c]['fields'],'unknown field');ty=self.classes[c]['field_types'][i];require(self.compatible(t,ty),'field type mismatch');out.append(('field_set',ty,V(n),self.classes[c]['fields'][i][0],v));continue
                require(t=='int','integer field/list value required')
                if k=='fieldset':require(env.get(n) in self.classes and i in self.classes[env[n]]['fields'],'unknown field');idx=L(self.classes[env[n]]['fields'][i][0])
                else:require(env.get(n)=='list','store requires list');it,idx=self.expr(i,env);require(it=='int','integer index required')
                out.append(('store',n,idx,v))
            elif k=='effect':
                e=s[1]
                if e[2]=='append' and e[1][0]=='var' and env.get(e[1][1])=='list':
                    require(len(e[3])==1,'append arity');t,v=self.expr(e[3][0],env);require(t=='int','integer append');out.append(('append',e[1][1],v))
                else:
                    t,v=self.expr(e,env);n=self.fresh(t);out.append(('set',n,t,v))
            elif k in ('return','print','write'):
                t,v=self.expr(s[1],env)
                if k=='return':require((self.exception_mode or self.handler is None) and ret_type is not None and self.compatible(t,ret_type),'invalid return or return in try');ret=True;out.append((k,ret_type,v))
                else:
                    require(t in ('int','str','bool'),'unsupported print type')
                    if t=='bool' and self.source_lang in ('java','rust'):
                        t,v='str',lowercase_boolean(v)
                    out.append((k,t,v))
            elif k in ('if','while'):
                t,v=self.expr(s[1],env);require(t=='bool','condition requires bool')
                if k=='while':self.loop+=1
                a,ae,ar=self.block(s[2],env,ret_type)
                if k=='while':self.loop-=1;out.append((k,v,a))
                else:
                    b,be,br=self.block(s[3],env,ret_type);ret=ar and br
                    if self.source_lang=='python':env=be if ar else ae if br else {x:t for x,t in ae.items() if be.get(x)==t}
                    out.append((k,v,a,b))
            elif k=='for':
                _,n,e,body=s;require(self.exception_mode or self.handler is None,'for inside try unsupported');require(n not in self.declared and n not in self.names and n not in self.classes and n not in self.generic and n not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}),'range variable must be fresh');t,stop=self.expr(e,env);require(t=='int','range stop must be integer');self.declared[n]='int';limit=self.fresh('int');self.loop+=1;a,_,_=self.block(body,{**env,n:'int'},ret_type);self.loop-=1;out.append(('range',n,limit,stop,a))
            elif k=='for_range':
                require(not self.exception_mode,'two- and three-argument range loops inside explicit exception mode are unsupported')
                _,n,args,body=s
                require(n not in self.declared and n not in self.names and n not in self.classes and n not in self.generic and n not in (EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor'}),'range variable must be fresh')
                values=[self.expr(e,env) for e in args]
                if len(values)==2:values.append(('int',L(1)))
                require(all(t=='int' for t,_ in values),'range arguments must be integers')
                self.declared[n]='int';self.loop+=1;a,_,_=self.block(body,{**env,n:'int'},ret_type);self.loop-=1
                out.append(('range_step',n,values[0][1],values[1][1],values[2][1],a))
            elif k in ('break','continue'):require(self.loop>0 and (self.exception_mode or self.handler is None),'loop control outside loop or in try');out.append((k,));ret=True
            elif k=='try' and self.exception_mode:
                body,be,br=self.block(s[1],env,ret_type)
                handlers=[];fallthrough=[]
                for tags,h in s[2]:
                    hb,he,hr=self.block(h,env,ret_type);handlers.append((tags,hb))
                    if not hr:fallthrough.append(he)
                otherwise,oe,orr=self.block(s[3],be,ret_type)
                if not br and not orr:fallthrough.append(oe)
                ret=not fallthrough
                if fallthrough:
                    env={name:ty for name,ty in fallthrough[0].items() if all(p.get(name)==ty for p in fallthrough[1:])}
                out.append(('exc_try',body,tuple(handlers),otherwise))
            elif k=='raise' and self.exception_mode:
                t,v=self.expr(s[2],env);require(t=='str','explicit exception message must be text');out.append(('exc_raise',s[1],v))
            elif k=='try':
                require(self.handler is None,'nested try unsupported');flag=self.fresh('bool');self.handler=flag;a,_,_=self.block(s[1],env,ret_type);self.handler=None;b,_,_=self.block(s[2],env,ret_type);out.append(('try',flag,a,b))
            elif k=='raise':require(self.handler is not None,'raise must be inside local try');out.append(('raise',self.handler))
            elif k=='dispatch':
                _,cases,args,t=s
                for tag,n,d in cases[:-1]:out.append(('if',('binary','==','int',('field_get','int',V('self'),0) if self.graph_mode else ('index',V('self'),L(0)),L(tag)),[('return',t,('call',n,tuple(V(x) for x,_ in args)))],[]))
                out.append(('return',t,('call',cases[-1][1],tuple(V(x) for x,_ in args))));ret=True
            else:raise Unsupported('unknown statement '+k)
        return out,env,ret


def pure_functions(ir):
    scalar={'int','float','bool'};deps={}
    def expr(e,ds):
        k=e[0]
        if k=='literal':return e[1] in scalar
        if k=='var':return True
        if k=='call':ds.add(e[1]);return all(expr(a,ds) for a in e[2])
        if k=='conditional':return all(expr(a,ds) for a in e[1:])
        if k=='unary':return e[2] in scalar and expr(e[3],ds)
        if k=='binary':return e[2] in scalar and expr(e[3],ds) and expr(e[4],ds)
        return False
    def block(body,ds):
        for s in body:
            k=s[0]
            if k=='set':ok=s[2] in scalar and expr(s[3],ds)
            elif k=='return':ok=s[1] in scalar and expr(s[2],ds)
            elif k=='if':ok=expr(s[1],ds) and block(s[2],ds) and block(s[3],ds)
            elif k=='while':ok=expr(s[1],ds) and block(s[2],ds)
            elif k in ('break','continue'):ok=True
            else:ok=False
            if not ok:return False
        return True
    for n,a,t,b in ir.funcs:
        ds=set()
        if t in scalar and set(ir.locals[n].values())<=scalar and block(b,ds):deps[n]=ds
    pure=set(deps)
    while True:
        new={n for n in pure if deps[n]<=pure}
        if new==pure:return pure
        pure=new
