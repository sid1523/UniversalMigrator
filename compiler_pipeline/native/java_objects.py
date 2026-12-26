"""Handwritten Java long-field object subset, lowered to original nominal IR."""
import math
import re

from universal_migrator.emit.advanced import AdvancedEmit
from universal_migrator.frontends.brace import OPS, BraceParser, java_text
from universal_migrator.ir.object_nodes import B, L, V, require
from universal_migrator.ir.object_normalization import Normalize
from universal_migrator.ir.object_typing import AdvancedIR, pure_functions
from universal_migrator.legacy.frontend import Unsupported

_JAVA_FLOAT_RE = re.compile(r'(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_JAVA_IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_JAVA_PRIM_MAP = {'long': 'int', 'double': 'float', 'boolean': 'bool'}

class JavaParser(BraceParser):
    def __init__(self,text):
        super().__init__(text,'java');self.classes={};self.generic={};self.asyncs=set();self.asyncio=False;self.threadpool=False;self.main=None;self.method_names=set();self.active_for_vars=set();self.for_counter=0
    def name(self):
        n=super().name();require(not n.startswith('__mig_') and n!='self','reserved identifier');return n
    def typ(self):
        if self.peek() in _JAVA_PRIM_MAP:return _JAVA_PRIM_MAP[self.pop()]
        return self.name()
    def expr(self,minimum=0):
        x=self.pop()
        if x in ('-','!'):
            if x=='-' and self.peek()=='9223372036854775808':self.pop();self.need('L');left=L(-(1<<63))
            else:left=('unary','not' if x=='!' else '-',self.expr(80))
        elif x=='(':left=self.expr();self.need(')')
        elif x in ('true','false'):left=L(x=='true')
        elif x.startswith('"'):left=('literal','str',java_text(x))
        elif x.isdigit():require(int(x)<1<<63 and not(len(x)>1 and x.startswith('0')),'integer outside domain');self.need('L');left=L(int(x))
        elif _JAVA_FLOAT_RE.fullmatch(x):
            v=float(x);require(math.isfinite(v),'nonfinite literal');self.take('d');left=('literal','float',v)
        elif x=='new':n=self.name();self.need('(');left=('call',n,tuple(self.args()))
        elif x=='this':left=V('self')
        else:
            self.i-=1;n=self.name();left=('call',n,tuple(self.args())) if self.take('(') else V(n)
        while True:
            if minimum<=90 and self.take('.'):
                n=self.name();left=('method',left,n,tuple(self.args())) if self.take('(') else ('field',left,n);continue
            if self.peek() not in OPS:break
            p,op=OPS[self.peek()]
            if p<minimum:break
            self.pop();left=B(op,left,self.expr(p+1))
        return left
    def stmt(self):
        x=self.peek()
        if self.take('for'):
            return self.for_stmt()
        if self.take('if'):
            self.need('(');condition=self.expr();self.need(')');yes=self.block();no=[]
            if self.take('else'):
                no=[self.stmt()] if self.peek()=='if' else self.block()
            return ('if',condition,yes,no)
        if x in ('if','while','return','System'):return super().stmt()
        if x in ('break','continue'):self.pop();self.end();return (x,)
        if x in _JAVA_PRIM_MAP or (_JAVA_IDENT_RE.fullmatch(x) and _JAVA_IDENT_RE.fullmatch(self.tokens[self.i+1].text)):
            t=self.typ();n=self.name();require(n not in self.active_for_vars,'local declaration shadows active for variable');self.need('=');v=self.expr();self.end();self.method_names.add(n);return ('decl',n,t,v)
        n='self' if self.take('this') else self.name()
        if self.take('.'):
            f=self.name()
            if self.take('('):a=self.args();self.end();return ('effect',('method',V(n),f,tuple(a)))
            self.need('=');v=self.expr();self.end();return ('fieldset',n,f,v)
        self.need('=');v=self.expr();self.end();return ('set',n,None,v)
    def block(self):
        self.need('{');out=[]
        while not self.take('}'):
            statement=self.stmt()
            if isinstance(statement,list):out.extend(statement)
            else:out.append(statement)
        return out
    def method_block(self,params):
        previous=self.method_names;self.method_names={n for n,_ in params}
        try:return self.block()
        finally:self.method_names=previous
    def for_stmt(self):
        self.need('(');init=None;loop_name=None;declared=False
        if not self.take(';'):
            x=self.peek()
            is_decl=x in _JAVA_PRIM_MAP or (_JAVA_IDENT_RE.fullmatch(x) and _JAVA_IDENT_RE.fullmatch(self.tokens[self.i+1].text))
            if is_decl:
                ty=self.typ();loop_name=self.name();require(loop_name not in self.method_names and loop_name not in self.active_for_vars,'for variable shadows an in-scope local');self.need('=');value=self.expr();declared=True
                self.for_counter+=1;ir_name=f'__mig_for{self.for_counter}_{loop_name}';init=('decl',ir_name,ty,value)
            else:
                init=self.header_assignment()
            self.need(';')
        if self.take(';'):condition=('literal','bool',True)
        else:condition=self.expr();self.need(';')
        update=None
        if not self.take(')'):
            update=self.header_assignment();self.need(')')
        if declared:
            require(loop_name is not None,'invalid for declaration')
            self.active_for_vars.add(loop_name)
        try:body=self.block()
        finally:
            if declared:self.active_for_vars.remove(loop_name)
        if declared:
            init=self.rename_statement(init,loop_name,ir_name)
            condition=self.rename_expression(condition,loop_name,ir_name)
            if update is not None:update=self.rename_statement(update,loop_name,ir_name)
            body=self.rename_block(body,loop_name,ir_name,update)
        elif update is not None:
            body=self.rewrite_continues(body,update)
        if update is not None and not self.cannot_fall_through(body):body.append(update)
        lowered=[]
        if init is not None:lowered.append(init)
        lowered.append(('while',condition,body))
        return lowered
    def header_assignment(self):
        require(not self.take('this'),'for initializer/update supports simple local assignments only')
        n=self.name();require(not self.take('.'),'for initializer/update supports simple local assignments only');self.need('=');return ('set',n,None,self.expr())
    def rename_expression(self,e,old,new):
        k=e[0]
        if k=='var':return ('var',new if e[1]==old else e[1])
        if k in ('literal','null'):return e
        if k=='call':return ('call',e[1],tuple(self.rename_expression(a,old,new) for a in e[2]))
        if k=='method':return ('method',self.rename_expression(e[1],old,new),e[2],tuple(self.rename_expression(a,old,new) for a in e[3]))
        if k=='field':return ('field',self.rename_expression(e[1],old,new),e[2])
        if k=='unary':return ('unary',e[1],self.rename_expression(e[2],old,new))
        if k=='binary':return ('binary',e[1],self.rename_expression(e[2],old,new),self.rename_expression(e[3],old,new))
        raise Unsupported('unsupported expression in for loop')
    def rename_statement(self,s,old,new):
        k=s[0]
        if k in ('decl','set'):
            return (k,new if s[1]==old else s[1],s[2],self.rename_expression(s[3],old,new))
        if k=='if':return ('if',self.rename_expression(s[1],old,new),self.rename_block(s[2],old,new),self.rename_block(s[3],old,new))
        if k=='while':return ('while',self.rename_expression(s[1],old,new),self.rename_block(s[2],old,new))
        if k=='return':return ('return',self.rename_expression(s[1],old,new))
        if k=='print':return ('print',self.rename_expression(s[1],old,new))
        if k=='effect':return ('effect',self.rename_expression(s[1],old,new))
        if k=='fieldset':return ('fieldset',new if s[1]==old else s[1],s[2],self.rename_expression(s[3],old,new))
        if k in ('break','continue'):return s
        raise Unsupported('unsupported statement in for loop')
    def rename_block(self,body,old,new,update=None,depth=0):
        out=[]
        for s in body:
            if s[0]=='continue' and depth==0:
                if update is not None:out.append(update)
                out.append(s);continue
            k=s[0]
            if k=='if':out.append(('if',self.rename_expression(s[1],old,new),self.rename_block(s[2],old,new,update,depth),self.rename_block(s[3],old,new,update,depth)))
            elif k=='while':out.append(('while',self.rename_expression(s[1],old,new),self.rename_block(s[2],old,new,update,depth+1)))
            else:out.append(self.rename_statement(s,old,new))
        return out
    def rewrite_continues(self,body,update):
        def visit(block,depth=0):
            out=[]
            for statement in block:
                if statement[0]=='continue' and depth==0:out.extend((update,statement))
                elif statement[0]=='if':out.append(('if',statement[1],visit(statement[2],depth),visit(statement[3],depth)))
                elif statement[0]=='while':out.append(('while',statement[1],visit(statement[2],depth+1)))
                else:out.append(statement)
            return out
        return visit(body)
    def cannot_fall_through(self,body):
        if not body:return False
        s=body[-1]
        if s[0] in ('break','continue','return'):return True
        if s[0]=='if':return bool(s[2]) and bool(s[3]) and self.cannot_fall_through(s[2]) and self.cannot_fall_through(s[3])
        return False
    def params(self):
        a=[];self.need('(')
        if self.take(')'):return a
        while True:
            t=self.typ();n=self.name();a.append((n,t))
            if not self.take(','):break
        self.need(')');return a
    def class_def(self):
        n=self.name();require(n!='String','Java class may not shadow java.lang.String');base=self.name() if self.take('extends') else None;require(n not in self.classes and (base is None or base in self.classes),'duplicate class or missing earlier base');self.need('{');fields=set();methods={};ctor=None
        while not self.take('}'):
            self.take('public')
            if self.peek()==n and self.tokens[self.i+1].text=='(':
                self.pop();require(ctor is None,'multiple constructors unsupported');a=self.params()
                if base:
                    self.need('{');self.need('super');self.need('(');args=self.args();self.end();self.need('}');parent=self.classes[base][2];require(tuple(t for _,t in a)==tuple(t for _,t in parent) and tuple(args)==tuple(V(x) for x,_ in a),'derived constructor must forward all arguments to parent');ctor=a
                else:
                    b=self.method_block([('self',n)]+a);ctor=a;methods['__init__']=([('self',n)]+a,'None',b)
                continue
            t=self.typ();m=self.name()
            if self.take(';'):
                require(not base and t=='int' and m not in fields,'only root long fields supported');fields.add(m);continue
            a=self.params();b=self.method_block([('self',n)]+a);require(m not in methods,'overloaded methods unsupported');methods[m]=([('self',n)]+a,t,b)
        require(ctor is not None,'explicit constructor required')
        if not base:
            b=methods['__init__'][2];require(all(s[0]=='fieldset' for s in b) and {s[2] for s in b}==fields,'constructor must initialize exactly all declared fields')
        self.classes[n]=(base,methods,ctor)
    def program(self):
        self.java_preamble()
        while self.take('class'):self.class_def()
        self.java_class_header()
        while not self.take('}'):
            public=self.java_static_member()
            if self.take('void'):
                require(public,'Java main must be public');self.need('main');arg=self.java_main_parameters();require(self.main is None,'duplicate main');self.main=self.method_block([(arg,'str')])
            else:
                t=self.typ();n=self.name();a=self.params();self.funcs.append((n,a,t,self.method_block(a)))
        self.need('<eof>');require(self.main is not None,'missing main');self.classes={n:(base,ms) for n,(base,ms,_) in self.classes.items()};return self

def translate_java_objects(source,target):
    p=JavaParser(source).program();ir=AdvancedIR(p);Normalize(ir).run();return AdvancedEmit(target,ir.classes,pure_functions(ir)).render(ir)
