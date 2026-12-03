"""Original Python subset extension: nominal objects, specialization and structured control."""
from frontend import Unsupported, python_integer
from rich import RichParser, TypedIR, RichEmit, OPS, TYPES, lowercase_boolean
from exception_contract import TAGS as EXCEPTION_TAGS, CATCHES as EXCEPTION_CATCHES
EXCEPTION_NAMES = set(EXCEPTION_TAGS)

L=lambda v: ('literal','bool' if type(v) is bool else 'int',v)
V=lambda n: ('var',n)
B=lambda op,a,b: ('binary',op,a,b)

def require(ok,msg):
    if not ok: raise Unsupported(msg)

class AdvancedParser(RichParser):
    def __init__(self,text):
        super().__init__(text); self.classes={};self.generic={};self.asyncs=set();self.asyncio=False;self.threadpool=False;self.exceptions=False;self.future_annotations=False
    def name(self):
        n=super().name();require(not n.startswith('__mig_'),'reserved compiler name');return n
    def typ(self):
        if self.peek() in TYPES:return super().typ()
        if self.take('None'):return 'None'
        t=self.name()
        if self.take('|'):self.need('None');return t+'?'
        return t
    def expr(self,minimum=0):
        x=self.pop()
        if x=='await':left=('await',self.expr(80))
        elif x in ('-','not'):
            if x=='-' and python_integer(self.tokens[self.i])==1<<63:self.pop();left=L(-(1<<63))
            else:left=('unary',x,self.expr(35 if x=='not' else 80))
        elif x=='(':left=self.expr();self.need(')')
        elif x=='[':
            vals=[]
            if not self.take(']'):
                vals.append(self.expr())
                if self.peek()=='for':
                    clauses=[]
                    while self.take('for'):
                        name=self.name();self.need('in')
                        if self.peek()=='range' and self.tokens[self.i+1].text=='(':
                            self.pop();self.need('(');args=tuple(self.args())
                            require(1<=len(args)<=3,'comprehension range arity')
                            if len(args)==1:args=(L(0),args[0],L(1))
                            elif len(args)==2:args=(*args,L(1))
                            iterable=('range',args)
                        else:iterable=('list',self.expr(6))
                        guards=[]
                        while self.take('if'):guards.append(self.expr(6))
                        clauses.append((name,iterable,tuple(guards)))
                    self.need(']');left=('comprehension',vals[0],tuple(clauses))
                else:
                    while self.take(','):
                        if self.peek()==']':break
                        vals.append(self.expr())
                    self.need(']');left=('list',tuple(vals))
            else:left=('list',())
        elif x in ('True','False'):left=L(x=='True')
        elif x=='None':left=('null',)
        elif (literal := self.python_literal(self.tokens[self.i - 1])) is not None:
            left=literal
        else:
            self.i-=1;n=self.pop() if x in ('len',) else self.name();left=('call',n,tuple(self.args())) if self.take('(') else V(n)
        compared=False
        while True:
            if minimum<=90 and self.take('.'):
                n=self.name();left=('method',left,n,tuple(self.args())) if self.take('(') else ('field',left,n);continue
            if minimum<=90 and self.take('['):
                i=self.expr();self.need(']');left=('index',left,i);continue
            if self.peek()=='is' and minimum<=40:
                require(not compared,'chained identity comparison unsupported');compared=True;self.pop();neg=self.take('not');self.need('None');left=('null_test',left,neg);continue
            if self.peek() not in OPS:break
            p,op=OPS[self.peek()]
            if p<minimum:break
            if p==40 and compared:self.err('chained comparison unsupported')
            compared|=p==40;self.pop();left=B(op,left,self.expr(p+1))
        return self.python_conditional(left, minimum)
    def python_assignment(self, name, annotation):
        op = self.peek()
        if annotation is None and op in ('+=', '-=', '*=', '/=', '//=', '%='):
            self.pop()
            value = ('binary', op[:-1], ('var', name), self.expr())
        else:
            self.need('=')
            value = self.expr()
        self.end()
        return ('set', name, annotation, value)
    def stmt(self):
        x=self.peek()
        if x in ('if','while','print','pass'):return super().stmt()
        if self.take('return'):
            if self.peek()=='<nl>':self.end();return ('return_void',)
            v=self.expr();self.end();return ('return',v)
        if self.take('with'):
            self.need('ThreadPoolExecutor');self.need('(');self.need('max_workers');self.need('=');w=self.pop();require(w.isdigit() and 1<=int(w)<=32,'max_workers must be literal 1..32');self.need(')');self.need('as');pool=self.name();self.need(':');self.end();self.need('<indent>');n=self.name();ann=self.typ() if self.take(':') else None;self.need('=');self.need('list');self.need('(');self.need(pool);self.need('.');self.need('map');self.need('(');f=self.name();self.need(',');e=tuple(self.args());require(1<=len(e)<=2,'parallel map requires one or two integer lists');self.need(')');self.end();self.need('<dedent>');return ('pmapset',pool,n,ann,f,e,int(w))
        if self.take('try'):
            self.exceptions = True
            body = self.block(); handlers = []
            while self.take('except'):
                tupled = self.take('('); tags = []
                while True:
                    kind = self.pop()
                    require(kind in EXCEPTION_CATCHES,'unsupported explicit exception type '+kind)
                    tags.extend(EXCEPTION_CATCHES[kind])
                    if not tupled or not self.take(',') or self.peek() == ')': break
                if tupled: self.need(')')
                handlers.append((tuple(sorted(set(tags))), self.block()))
            require(handlers,'explicit try requires a typed except handler')
            otherwise = self.block() if self.take('else') else []
            return ('try',body,tuple(handlers),otherwise)
        if self.take('raise'):
            self.exceptions = True
            kind = self.pop()
            require(kind in EXCEPTION_TAGS,'unsupported explicit exception type '+kind)
            self.need('('); value = self.expr(); self.take(','); self.need(')'); self.end()
            return ('raise', EXCEPTION_TAGS[kind],value)
        if self.take('for'):
            n=self.name();self.need('in');self.need('range');self.need('(');a=self.args()
            require(1<=len(a)<=3,'range accepts one, two, or three positional arguments')
            if len(a)==1:return ('for',n,a[0],self.block())
            return ('for_range',n,tuple(a),self.block())
        if x in ('break','continue'):self.pop();self.end();return (x,)
        if self.peek() == 'super' and self.tokens[self.i+1].text == '(':
            for token in ('super','(',')','.','__init__','('): self.need(token)
            args=tuple(self.args());self.end();return ('super_ctor',args)
        n=self.name();base=V(n)
        if self.take('.'):
            field=self.name()
            if self.take('('):
                args=self.args();self.end();return ('effect',('method',base,field,tuple(args)))
            self.need('=');v=self.expr();self.end();return ('fieldset',n,field,v)
        if self.take('['):
            i=self.expr();self.need(']');self.need('=');v=self.expr();self.end();return ('store',n,i,v)
        return self.python_assignment(n, self.typ() if self.take(':') else None)
    def func(self,cls=None):
        n=self.name();g=None
        if self.take('['):
            params=[self.name()]
            while self.take(','):
                if self.peek()==']': break
                params.append(self.name())
            self.need(']');require(cls is None,'generic methods unsupported')
            require(len(set(params))==len(params) and not set(params)&TYPES,'duplicate or reserved type parameter')
            g=tuple(params)
        self.need('(');a=[]
        if cls:
            self.need('self');a.append(('self',cls))
            if self.peek()!=')':self.need(',')
        if not self.take(')'):
            while True:
                p=self.name();self.need(':');a.append((p,self.typ()))
                if not self.take(',') or self.peek()==')':break
            self.need(')')
        self.need('->');return n,g,a,self.typ(),self.block(docstring=True)
    def program(self):
        self.discard_docstring()
        while self.peek()!='<eof>':
            if self.take('from'):
                if self.take('__future__'):
                    require(not self.future_annotations and not self.funcs and not self.classes and not self.main and not self.generic and not self.threadpool and not self.asyncio,'future import must precede code');self.need('import');self.need('annotations');self.end();self.future_annotations=True;continue
                require(not self.funcs and not self.classes and not self.main and not self.generic and not self.threadpool,'import must precede declarations');self.need('concurrent');self.need('.');self.need('futures');self.need('import');self.need('ThreadPoolExecutor');self.end();self.threadpool=True;continue
            if self.take('import'):
                require(not self.funcs and not self.classes and not self.main and not self.generic and not self.asyncio,'import must precede declarations')
                if not self.take('asyncio'):self.err('module import requires a supported runtime mapping')
                self.end();self.asyncio=True;continue
            if self.take('class'):
                require(not self.main,'class after entry statements');n=self.name();parent=None
                if self.take('('):parent=self.name();self.need(')')
                require(n not in self.classes,'duplicate class');self.need(':');self.end();self.need('<indent>');methods={}
                self.discard_docstring()
                while not self.take('<dedent>'):
                    if self.take('pass'):self.end();continue
                    self.need('def');m,g,a,t,b=self.func(n);require(m not in methods and not g,'duplicate/generic method');methods[m]=(a,t,b)
                self.classes[n]=(parent,methods);continue
            a=self.take('async')
            if a or self.peek()=='def':
                self.need('def');require(not self.main,'function after entry');n,g,p,t,b=self.func()
                require(n not in self.generic and n not in {f[0] for f in self.funcs},'duplicate function')
                if a:require(not g,'generic async unsupported');self.asyncs.add(n)
                if g:self.generic[n]=(g,p,t,b)
                else:self.funcs.append((n,p,t,b))
            elif (guard := self.entry_guard()) is not None:
                self.main.extend(guard)
            elif self.peek()=='@':
                self.err('decorators require a supported runtime mapping')
            else:
                self.main.append(self.stmt())
        return self

class AdvancedIR(TypedIR):
    def __init__(self,p):
        self.p=p;self.graph_mode=p.lang=='python' and (any(ty!='int' for _,(_,ms) in p.classes.items() for _,ty in ms.get('__init__',([],None,[]))[0][1:]) or getattr(p,'future_annotations',False));self.exception_mode=getattr(p,'exceptions',False);require(not (self.exception_mode and getattr(p,'threadpool',False)),'explicit exceptions with parallel maps unsupported');self.source_lang=p.lang;self.sigs={};self.funcs=[];self.locals={};self.names={};self.classes={};self.pending=[];self.generic=p.generic;require(not set(self.generic)&(EXCEPTION_NAMES|{'range','asyncio','ThreadPoolExecutor','self'}),'reserved generic name');self.special={};self.counter=0;self.loop=0;self.handler=None;self.is_async=False;self.in_entry=False;self.callbacks=set();self.gather_callbacks=set();self.comp_bindings={}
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
            n,a,t,b=self.pending.pop(0);self.declared=dict(a);self.is_async=n in self.p.asyncs;self.loop=0;self.handler=None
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

# Managed C/C++ heap. All live values are explicitly rooted by generated frames;
# records/lists contain only integers, so the object graph has no heap edges.
C_MANAGED_HEAD=r"""
#include <string.h>
#include <stddef.h>
typedef struct Array { int64_t n,cap; int64_t *p; } *Arr;
typedef struct Obj { void *p; int array; int marked; struct Obj *next; } Obj;
typedef struct Frame { const void **roots; size_t n; struct Frame *prev; } Frame;
#ifdef __cplusplus
#define MIG_MANAGED_LOCAL thread_local
#else
#define MIG_MANAGED_LOCAL _Thread_local
#endif
static MIG_MANAGED_LOCAL Obj *heap;
static MIG_MANAGED_LOCAL Frame *frames;
static MIG_MANAGED_LOCAL size_t live, peak, collections, next_collection=32;
#undef MIG_MANAGED_LOCAL
static void push(Frame *f,const void **roots,size_t n) {f->roots=roots; f->n=n; f->prev=frames; frames=f;}
static void pop(Frame *f) {if(frames!=f) trap(); frames=f->prev;}
typedef struct { Obj **slots; size_t mask; } RootIndex;
static size_t root_index_slot(RootIndex index,const void *pointer) {
    uintptr_t address=(uintptr_t)pointer;
    size_t key=(size_t)((address ^ (address>>16)) * (uintptr_t)0x9e3779b1u);
    size_t at=(key ^ (key>>13)) & index.mask;
    while(index.slots[at] && index.slots[at]->p!=pointer) at=(at+1)&index.mask;
    return at;
}
static RootIndex index_roots(void) {
    if(live>SIZE_MAX/2)trap();
    size_t capacity=8;
    while(capacity<live*2){
        if(capacity>SIZE_MAX/2)trap();
        capacity*=2;
    }
    if(capacity>SIZE_MAX/sizeof(Obj*))trap();
    RootIndex index={(Obj**)calloc(capacity,sizeof(Obj*)),capacity-1};
    if(!index.slots)trap();
    for(Obj *o=heap;o;o=o->next)index.slots[root_index_slot(index,o->p)]=o;
    return index;
}
static Obj *find_root(RootIndex index,const void *pointer) {
    return pointer ? index.slots[root_index_slot(index,pointer)] : NULL;
}
"""
C_MANAGED_RELEASE=r"""
static void release(Obj *o) {if(o->array) free(((Arr)o->p)->p); free(o->p); free(o);}
"""
C_MANAGED_SWEEP=r"""
static void sweep(void) {
    Obj **p=&heap;
    while(*p) {
        Obj *o=*p;
        if(!o->marked){*p=o->next;release(o);--live;}
        else{o->marked=0;p=&o->next;}
    }
    size_t increment=live/2>32?live/2:32;
    next_collection=live>SIZE_MAX-increment?SIZE_MAX:live+increment;
    ++collections;
}
"""
C_MANAGED_COLLECT=r"""
static void gc(void) {
    RootIndex index=index_roots();
    for(Frame *f=frames;f;f=f->prev) for(size_t i=0;i<f->n;i++){
        Obj *object=find_root(index,f->roots[i]);
        if(object)object->marked=1;
    }
    free(index.slots);
    sweep();
}
"""
C_MANAGED_TAIL=r'''static void gc_tick(void){if(live>=next_collection)gc();}
static void cleanup(void){while(heap){Obj *o=heap;heap=o->next;release(o);}if(getenv("MIG_GC_STATS"))fprintf(stderr,"peak=%zu collections=%zu\n",peak,collections);}
static void *alloc_obj(size_t n,int arr){void *p=malloc(n?n:1);Obj *o=(Obj*)malloc(sizeof(Obj));if(!p||!o)trap();o->p=p;o->array=arr;o->marked=0;o->next=heap;heap=o;if(++live>peak)peak=live;return p;}
static Arr make_arr(const int64_t *p,int64_t n){if(n<0 || (uint64_t)n>SIZE_MAX/sizeof(int64_t))trap();Arr a=(Arr)alloc_obj(sizeof(*a),1);a->n=n;a->cap=n;a->p=n?(int64_t*)malloc((size_t)n*sizeof(int64_t)):NULL;if(n&&!a->p)trap();if(n){if(p)memcpy(a->p,p,(size_t)n*sizeof(int64_t));else memset(a->p,0,(size_t)n*sizeof(int64_t));}return a;}
static int64_t idx(Arr a,int64_t i){if(i<0)i+=a->n;if(i<0||i>=a->n)trap();return a->p[i];}
static void store(Arr a,int64_t i,int64_t v){if(i<0)i+=a->n;if(i<0||i>=a->n)trap();a->p[i]=v;}
static void append(Arr a,int64_t v){if(a->n==a->cap){if(a->cap>INT64_MAX/2)trap();int64_t cap=a->cap?a->cap*2:4;if((uint64_t)cap>SIZE_MAX/sizeof(int64_t))trap();int64_t *p=(int64_t*)realloc(a->p,(size_t)cap*sizeof(int64_t));if(!p)trap();a->p=p;a->cap=cap;}a->p[a->n++]=v;}
static int64_t alen(Arr a){return a->n;}
static int64_t slen(const char *s){int64_t n=0;while(*s){if(((unsigned char)*s&0xc0)!=0x80)++n;++s;}return n;}
static const char *cat(const char *a,const char *b){size_t x=strlen(a),y=strlen(b);if(y==SIZE_MAX||x>SIZE_MAX-y-1)trap();char *s=(char*)alloc_obj(x+y+1,0);memcpy(s,a,x);memcpy(s+x,b,y+1);return s;}
static int seq(const char *a,const char *b){return strcmp(a,b)==0;}
static double float_div(double a,double b){if(b==0.0)trap();return a/b;}
'''
JAVA_MANAGED='''    static long idx(java.util.ArrayList<Long> a,long i){if(i<0)i+=a.size();if(i<0||i>=a.size())throw new IndexOutOfBoundsException();return a.get((int)i);}
    static void store(java.util.ArrayList<Long> a,long i,long v){if(i<0)i+=a.size();if(i<0||i>=a.size())throw new IndexOutOfBoundsException();a.set((int)i,v);}
    static void append(java.util.ArrayList<Long> a,long v){a.add(v);}
    static long alen(java.util.ArrayList<Long> a){return a.size();}
    static java.util.ArrayList<Long> make_list(long... vs){java.util.ArrayList<Long> a=new java.util.ArrayList<>();for(long v:vs)a.add(v);return a;}
    static long slen(String s){return s.codePointCount(0,s.length());}
    static String cat(String a,String b){return a+b;}
    static boolean seq(String a,String b){return a.equals(b);}
    static double float_div(double a,double b){if(b==0.0)throw new ArithmeticException();return a/b;}
'''
CSHARP_MANAGED='''    private static int list_index(List<long> a, long i) {
        if (i < 0) i += a.Count;
        if (i < 0 || i >= a.Count) throw new IndexOutOfRangeException();
        return (int)i;
    }
    private static long idx(List<long> a, long i) => a[list_index(a, i)];
    private static void store(List<long> a, long i, long v) => a[list_index(a, i)] = v;
    private static void append(List<long> a, long v) => a.Add(v);
    private static long alen(List<long> a) => a.Count;
    private static long range_advance(long i, long step, long stop) {
        try { return checked(i + step); } catch (OverflowException) { return stop; }
    }
'''
class AdvancedEmit(RichEmit):
    def __init__(self,target,classes,pure):super().__init__(target);self.classes=classes;self.pure=pure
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
        return {'int':'0','float':'0.0','bool':'false' if self.class_target or self.r else '0','str':'String::new()' if self.r else 'null' if self.class_target else 'NULL','list':'Rc::new(RefCell::new(Vec::new()))' if self.r else 'null' if self.class_target else 'NULL'}[self.erase(t)]
    def prologue(self,ir,n,a,d):return []
    def c_managed_runtime(self):
        return C_MANAGED_HEAD+C_MANAGED_RELEASE+C_MANAGED_SWEEP+C_MANAGED_COLLECT+C_MANAGED_TAIL

    def render(self,ir):
        from rich import PY_RUNTIME,PY_EXTRA,JAVA_RUNTIME,CSHARP_RUNTIME,RUST_RUNTIME,RUST_EXTRA,C_RUNTIME,C_TEXT_INT,CPP_EXTRA
        if self.py:runtime=PY_RUNTIME+PY_EXTRA+'\ndef append(a,v): a.append(v)\ndef range_advance(i, step, stop):\n    n = i + step\n    return stop if n < -(1 << 63) or n > (1 << 63) - 1 else n\n'
        elif self.j:runtime=JAVA_RUNTIME+JAVA_MANAGED+'\n    static long range_advance(long i,long step,long stop){try{return Math.addExact(i,step);}catch(ArithmeticException e){return stop;}}\n'
        elif self.cs:runtime='using System.Collections.Generic;\n'+CSHARP_RUNTIME+CSHARP_MANAGED
        elif self.r:runtime=RUST_RUNTIME+RUST_EXTRA+'\nfn append(a:Arr,v:i64) {a.borrow_mut().push(v);}\nfn range_advance(i:i64,step:i64,stop:i64)->i64 {i.checked_add(step).unwrap_or(stop)}\n'
        else:runtime=C_RUNTIME+self.c_managed_runtime()+C_TEXT_INT+(CPP_EXTRA if self.t=='cpp' else '')+'\nstatic int64_t range_advance(int64_t i,int64_t step,int64_t stop){int64_t n;if(__builtin_add_overflow(i,step,&n))return stop;return n;}\n'
        if ir.callbacks:
            if self.c:runtime=runtime.replace('exit(2);','_Exit(2);') # never free shared memory while workers may be running
            runtime+=PARALLEL[self.t]
        lines=[runtime];d=1 if self.class_target else 0;p='    '*d;q=p+'    '
        if self.c:lines.extend(self.sig(n,a,t)+';' for n,a,t,_ in ir.funcs)
        for n,a,t,b in ir.funcs+[(None,[],None,ir.main)]:
            self.env=ir.locals[n or 'entry'];self.managed=n not in self.pure;sig=self.sig(n,a,t) if n else self.entry_signature();lines.append(p+sig+('' if self.py else ' {'))
            if not self.py:
                for v,ty in sorted(self.env.items()):
                    if v in dict(a):continue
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

def translate_advanced(source,target):
    ir=AdvancedIR(AdvancedParser(source).program())
    if ir.exception_mode:
        from exceptions_v06 import ExceptionNormalize, ExceptionEmit
        ExceptionNormalize(ir).run();emitter=ExceptionEmit;pure=set()
    else:
        Normalize(ir).run();pure=pure_functions(ir);require(ir.callbacks<=pure,'parallel callback must be proven scalar and side-effect-free');require(ir.gather_callbacks<=pure,'gather coroutine must be proven scalar and side-effect-free');emitter=AdvancedEmit
    if ir.graph_mode:
        from graph_v06 import GraphMixin
        emitter=type('GraphEmitter',(GraphMixin,emitter),{})
    return emitter(target,ir.classes,pure).render(ir)

# Deliberately conservative closed-world effect analysis. No references, heap
# operations, I/O, or non-scalar callees in callbacks; recursion is allowed.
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

C_PARALLEL=r'''
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <process.h>
#else
#include <threads.h>
#endif
typedef struct Task { int64_t (*f)(int64_t); int64_t (*f2)(int64_t,int64_t); Arr a,b,other; int64_t lo,hi; } Task;
static void task_apply(void *p) {
    Task *t = (Task *)p;
    for (int64_t i = t->lo; i < t->hi; ++i) t->b->p[i] = t->f2 ? t->f2(t->a->p[i],t->other->p[i]) : t->f(t->a->p[i]);
}
#ifdef _WIN32
typedef HANDLE MigThread;
static unsigned __stdcall task_run(void *p) { task_apply(p); return 0; }
static void task_start(MigThread *id, Task *task) {
    uintptr_t handle = _beginthreadex(NULL, 0, task_run, task, 0, NULL);
    if (!handle) trap();
    *id = (HANDLE)handle;
}
static void task_join(MigThread id) {
    if (WaitForSingleObject(id, INFINITE) != WAIT_OBJECT_0 || !CloseHandle(id)) trap();
}
#else
typedef thrd_t MigThread;
static int task_run(void *p) { task_apply(p); return 0; }
static void task_start(MigThread *id, Task *task) {
    if (thrd_create(id, task_run, task) != thrd_success) trap();
}
static void task_join(MigThread id) {
    int result;
    if (thrd_join(id, &result) != thrd_success || result) trap();
}
#endif
static Arr parallel_map_common(int64_t(*f)(int64_t),int64_t(*f2)(int64_t,int64_t),Arr a,Arr other,int workers){
    int64_t n=other && other->n<a->n?other->n:a->n;
    Arr b=make_arr(NULL,n);if(!n)return b;
    if(n<workers)workers=(int)n;Task tasks[32];MigThread ids[32];
    int64_t q=n/workers,r=n%workers,lo=0;
    for(int i=0;i<workers;++i){tasks[i].f=f;tasks[i].f2=f2;tasks[i].a=a;tasks[i].other=other;tasks[i].b=b;tasks[i].lo=lo;lo+=q+(i<r);tasks[i].hi=lo;task_start(&ids[i],&tasks[i]);}
    for(int i=0;i<workers;++i)task_join(ids[i]);
    return b;
}
static Arr parallel_map(int64_t(*f)(int64_t),Arr a,int workers){return parallel_map_common(f,NULL,a,NULL,workers);}
static Arr parallel_map2(int64_t(*f)(int64_t,int64_t),Arr a,Arr other,int workers){return parallel_map_common(NULL,f,a,other,workers);}
'''
PARALLEL={'c':C_PARALLEL,'cpp':C_PARALLEL,'python':'''\ndef parallel_map(f,a,workers):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(f,a))
''','csharp':'''    private static List<long> parallel_map(Func<long, long> f, List<long> values, int workers) {
        long[] result = new long[values.Count];
        var options = new System.Threading.Tasks.ParallelOptions { MaxDegreeOfParallelism = workers };
        System.Threading.Tasks.Parallel.For(0, values.Count, options, i => { result[i] = f(values[i]); });
        return new List<long>(result);
    }
''','java':'''    static java.util.ArrayList<Long> parallel_map(java.util.function.LongUnaryOperator f,java.util.ArrayList<Long> a,int workers) {
        int n=a.size();long[] b=new long[n];if(n==0)return make_list();workers=Math.min(workers,n);
        java.util.concurrent.ExecutorService pool=java.util.concurrent.Executors.newFixedThreadPool(workers);
        java.util.ArrayList<java.util.concurrent.Future<?>> jobs=new java.util.ArrayList<>();
        int q=n/workers,r=n%workers,lo=0;
        try {for(int i=0;i<workers;i++){final int start=lo;lo+=q+(i<r?1:0);final int end=lo;jobs.add(pool.submit(()->{for(int j=start;j<end;j++)b[j]=f.applyAsLong(a.get(j));}));}
             for(java.util.concurrent.Future<?> job:jobs)job.get();}
        catch(InterruptedException e){Thread.currentThread().interrupt();throw new RuntimeException(e);}
        catch(java.util.concurrent.ExecutionException e){throw new RuntimeException(e.getCause());}
        finally {pool.shutdownNow();}
        return make_list(b);
    }
''','rust':'''fn parallel_map(f:fn(i64)->i64,a:Arr,workers:usize)->Arr {
    let vals=a.borrow().clone(); let n=vals.len(); if n==0 {return Rc::new(RefCell::new(Vec::new()));}
    let workers=workers.min(n);let q=n/workers;let r=n%workers;let mut lo=0;let mut jobs=Vec::new();
    for i in 0..workers {let hi=lo+q+(if i<r {1} else {0});let chunk=vals[lo..hi].to_vec();lo=hi;jobs.push(std::thread::spawn(move || chunk.into_iter().map(f).collect::<Vec<i64>>()));}
    let mut result=Vec::with_capacity(n);for job in jobs {result.extend(job.join().expect("worker failed"));}Rc::new(RefCell::new(result))
}
'''}

# Ordered zip-map: use the shortest input, matching Executor.map. Callbacks
# still pass the existing transitive scalar effect check before code emission.
PARALLEL['python'] += "\ndef parallel_map2(f,a,b,workers):\n    from concurrent.futures import ThreadPoolExecutor\n    with ThreadPoolExecutor(max_workers=workers) as pool:\n        return list(pool.map(f,a,b))\n"
PARALLEL['java'] += PARALLEL['java'].replace('parallel_map(', 'parallel_map2(').replace('LongUnaryOperator','LongBinaryOperator').replace('a,int workers','a,java.util.ArrayList<Long> other,int workers').replace('int n=a.size();','int n=Math.min(a.size(),other.size());').replace('f.applyAsLong(a.get(j))','f.applyAsLong(a.get(j),other.get(j))')
PARALLEL['csharp'] += PARALLEL['csharp'].replace('parallel_map(', 'parallel_map2(').replace('Func<long, long>','Func<long, long, long>').replace('values, int workers','values, List<long> other, int workers').replace('long[] result = new long[values.Count];','int n = Math.Min(values.Count,other.Count); long[] result = new long[n];').replace('0, values.Count, options','0, n, options').replace('f(values[i])','f(values[i],other[i])')
PARALLEL['rust'] += """
fn parallel_map2(f:fn(i64,i64)->i64,a:Arr,b:Arr,workers:usize)->Arr {
    let vals=a.borrow().clone();let other=b.borrow().clone();let n=vals.len().min(other.len());
    if n==0{return Rc::new(RefCell::new(Vec::new()));}
    let workers=workers.min(n);let q=n/workers;let r=n%workers;let mut lo=0;let mut jobs=Vec::new();
    for i in 0..workers {let hi=lo+q+(if i<r {1} else {0});let left=vals[lo..hi].to_vec();let right=other[lo..hi].to_vec();lo=hi;jobs.push(std::thread::spawn(move || left.into_iter().zip(right).map(|(x,y)|f(x,y)).collect::<Vec<i64>>()));}
    let mut result=Vec::with_capacity(n);for job in jobs{result.extend(job.join().expect("worker failed"));}Rc::new(RefCell::new(result))
}
"""
