"""Parse the portable Python object, async and exception subset."""
from universal_migrator.frontends.python import OPS, TYPES, RichParser
from universal_migrator.ir.object_nodes import B, L, V, require
from universal_migrator.legacy.exception_contract import CATCHES as EXCEPTION_CATCHES
from universal_migrator.legacy.exception_contract import TAGS as EXCEPTION_TAGS
from universal_migrator.legacy.frontend import python_integer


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
