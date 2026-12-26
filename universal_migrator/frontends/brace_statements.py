"""Statements and loops in the portable brace-language grammar."""
from universal_migrator.frontends.python import (
    native_array_copy,
    native_array_fill,
    native_array_foreach,
    native_array_update,
    string,
    with_loop_update,
)
from universal_migrator.legacy.frontend import Unsupported

from .brace_grammar import T
from .brace_lexer import java_text


def java_for_update(self):
    prefix=self.take('++') or self.take('--')
    if prefix:
        op=self.tokens[self.i-1].text;name=self.resolved_variable(self.name());sign='+' if op=='++' else '-'
        return ('set',name,None,('binary',sign,('var',name),('literal','int32',1)))
    name=self.resolved_variable(self.name())
    if self.take('++') or self.take('--'):
        op=self.tokens[self.i-1].text;sign='+' if op=='++' else '-';value=('binary',sign,('var',name),('literal','int32',1))
    elif self.take('+=') or self.take('-='):
        op=self.tokens[self.i-1].text;value=('binary','+' if op=='+=' else '-',('var',name),self.expr())
    elif self.take('='):value=self.expr()
    else:self.err('expected a simple Java for-loop update')
    return ('set',name,None,value)


def rust_output(self):
    method=self.pop();self.need('!');self.need('(')
    if method=='println' and self.take(')'):
        self.end();return ('print',('literal','str',''))
    pattern=self.pop()
    if not pattern.startswith('"'):self.err('expected a Rust print format literal')
    if pattern=='"{}"':
        self.need(',')
        value=('literal','str',string(self.pop())) if self.peek().startswith('"') else self.expr()
        self.take(',')
    else:
        value=string(pattern)
        if '{' in value or '}' in value:self.err('Rust output supports a literal or one {} placeholder')
        value=('literal','str',value)
        self.take(',')
    self.need(')');self.end();return ('print' if method=='println' else 'write',value)


def stmt(self):
    x=self.peek();r=self.lang=='rust'
    if x=='{' and self.lang=='java':return self.block()
    if self.lang=='java':
        if x in ('++','--'):
            op=self.pop();name=self.resolved_variable(self.name());self.end()
            return ('set',name,None,('binary','+' if op=='++' else '-',('var',name),('literal','int32',1)))
        start=self.i
        try:name=self.name()
        except Unsupported:self.i=start
        else:
            if self.peek() in ('++','--','+=','-='):
                op=self.pop();name=self.resolved_variable(name)
                if op in ('++','--'):value=('binary','+' if op=='++' else '-',('var',name),('literal','int32',1))
                else:value=('binary','+' if op=='+=' else '-',('var',name),self.expr())
                self.end();return ('set',name,None,value)
            self.i=start
    if self.lang=='java' and self.take('do'):
        self.loop_stack.append('do')
        try:body=self.block()
        finally:self.loop_stack.pop()
        self.need('while');self.need('(');cond=self.expr();self.need(')');self.need(';')
        return ('do_while',cond,body)
    if self.lang=='java' and self.take('for'):
        self.need('(')
        self.variable_aliases.append({})
        self.loop_stack.append('for')
        try:
            prefix=[]
            if self.peek() in T['java'] or self.peek()=='var':
                source_type=self.peek()
                element_type=None if self.take('var') else self.typ()
                element_name=self.name()
                if self.take(':'):
                    if element_type not in (None,'int'):self.err('enhanced for requires an integer array')
                    array=self.expr();self.need(')')
                    item=self.java_declare(element_name,source_type)
                    return native_array_foreach(array, self.synthetic_variable('foreach_array'),
                                                self.synthetic_variable('foreach_index'), item, self.embedded_statement())
                name=self.java_declare(element_name,source_type if element_type!='list' else None)
                self.need('=');prefix.append(('decl',name,element_type,self.expr()));self.need(';')
            elif not self.take(';'):
                prefix.append(self.java_for_update());self.need(';')
            if self.take(';'):cond=('literal','bool',True)
            else:cond=self.expr();self.need(';')
            update=None if self.peek()==')' else self.java_for_update()
            self.need(')');body=self.embedded_statement()
        finally:self.loop_stack.pop();self.variable_aliases.pop()
        return prefix + [('while', cond, with_loop_update(body, update))]
    if self.lang=='java' and self.take('switch'):
        self.need('(');selector=self.expr();self.need(')')
        if selector[0]!='var' or selector[1] not in (self.java_int_names|self.java_string_names):self.err('Java switch selector must be an int or String variable')
        self.need('{');cases=[];default=None;labels=set();self.loop_stack.append('switch')
        try:
            while not self.take('}'):
                if self.take('case'):
                    label=self.expr()
                    if label[0]=='unary' and label[1]=='-' and label[2][0]=='literal' and label[2][1] in ('int','int32'):label=('literal',label[2][1],-label[2][2])
                    if label[0]!='literal' or label[1] not in ('int','int32','str'):self.err('switch labels must be integer or string literals')
                    if label[2] in labels:self.err('duplicate switch case')
                    labels.add(label[2]);self.need(':');body=[];terminated=False
                elif self.take('default'):
                    if default is not None:self.err('duplicate default label')
                    self.need(':');label=None;body=[];terminated=False
                else:self.err('expected case or default label')
                while self.peek() not in ('case','default','}'):
                    if self.take('break'):
                        self.end();terminated=True;break
                    node=self.stmt();body.extend(node if isinstance(node,list) else [node])
                if self.has_declaration(body):self.err('switch case declarations are unsupported')
                if not terminated and not self.always_returns(body):self.err('each switch case must end with break or return')
                if label is None:default=body
                else:cases.append((label,body))
        finally:self.loop_stack.pop()
        if not cases and default is None:self.err('switch requires at least one case')
        fallback=default or []
        for label,body in reversed(cases):
            condition=('string_equals',selector,label) if label[1]=='str' else ('binary','==',selector,label)
            fallback=[('if',condition,body,fallback)]
        return fallback
    if x in ('if','while'):
        self.pop()
        if not r:self.need('(')
        c=self.expr()
        if not r:self.need(')')
        if x=='while':self.loop_stack.append('while')
        try:b=self.embedded_statement() if self.lang=='java' else self.block()
        finally:
            if x=='while':self.loop_stack.pop()
        if x=='while':return ('while',c,b)
        other=[]
        if self.take('else'):
            other=self.embedded_statement() if self.lang=='java' else [self.stmt()] if self.peek()=='if' else self.block()
        return ('if',c,b,other)
    if x in ('break','continue'):
        if x=='break' and (not self.loop_stack or self.loop_stack[-1]=='switch'):self.err('break must end a switch case directly or occur in a loop')
        if x=='continue' and not any(kind in ('while','do','for') for kind in self.loop_stack):self.err('continue outside loop')
        self.pop();self.end();return (x,)
    if self.take('return'):
        if self.cmain and self.peek()=='0' and self.tokens[self.i+1].text==';':
            self.pop();statement=('return',('literal','int',0))
        else:statement=self.return_expression()
        self.end();return statement
    if self.lang=='java' and self.take('System'):
        self.need('.')
        if self.take('arraycopy'):
            self.need('(');args=self.args();self.end()
            if len(args)!=5:self.err('System.arraycopy requires five arguments')
            return native_array_copy(args, self.synthetic_variable)
        self.need('out');self.need('.')
        method=self.pop()
        if method not in ('println','print'):self.err('only System.out.print and println are supported')
        self.need('(')
        if method=='println' and self.take(')'):
            self.end();return ('print',('literal','str',''))
        if self.peek().startswith("'"):
            v=('literal','str',java_text(self.pop()))
        else:v=self.expr()
        self.need(')');self.end();return ('print' if method=='println' else 'write',v)
    if self.lang=='java' and self.peek()=='Arrays' and self.tokens[self.i+1].text=='.':
        self.pop()
        if (not self.java_arrays_imported or self.class_name=='Arrays' or 'Arrays' in self.java_parameter_names
                or any('Arrays' in scope for scope in self.variable_aliases)):
            self.err('java.util.Arrays binding required')
        self.need('.');member=self.pop();self.need('(')
        args=tuple(self.args());self.end()
        if member=='fill' and len(args)==2:return native_array_fill(*args, self.synthetic_variable)
        if member=='sort' and len(args)==1:return ('portable_mutation','list_sort',args)
        self.err('unsupported Arrays mutation signature')
    if self.lang in ('c','cpp') and self.take('printf'):
        for t in ('(','"%"','PRId64','"\\n"',',','(','int64_t',')','('):self.need(t)
        v=self.expr();self.need(')');self.need(')');self.end();return ('print',v)
    if self.lang in ('c','cpp') and self.take('puts'):
        self.need('(');value=self.pop()
        if not value.startswith('"'):self.err('puts requires a supported string literal')
        self.need(')');self.end();return ('print',('literal','str',string(value)))
    if self.lang=='cpp' and self.take('std'):
        self.need('::');self.need('cout');self.need('<<')
        value=('literal','str',string(self.pop())) if self.peek().startswith('"') else self.expr()
        newline=self.take('<<')
        if newline:self.need('std');self.need('::');self.need('endl')
        self.end();return ('print' if newline else 'write',value)
    if r and x in ('print','println') and self.tokens[self.i+1].text=='!':return self.rust_output()
    if r and self.take('let'):
        m=self.take('mut');n=self.name();t=self.typ() if self.take(':') else None
        if m:self.mutable.add(n)
        k='decl'
    elif self.lang=='java' and self.take('var'):
        n=self.java_declare(self.name(),'var');k='decl';t=None
    elif not r and x in T[self.lang]:
        source_type=x;t=self.typ();n=self.name();k='decl'
        if self.lang=='java':n=self.java_declare(n,source_type if t!='list' else None)
    else:
        n=self.name();t=None;k='set'
        if self.lang=='java':n=self.resolved_variable(n)
        if r and n not in self.mutable:self.err('assignment to immutable variable')
        if self.lang=='java' and self.take('['):
            index=self.expr();self.need(']')
            op=self.pop()
            if op in ('++','--','+=','-='):
                value=('literal','int32',1) if op in ('++','--') else self.expr()
                self.end();return native_array_update(n,index,op[0],value,self.synthetic_variable('array_index'),
                                                      self.synthetic_variable('array_previous'))
            if op!='=':self.err('expected array assignment or update')
            value=self.expr();self.end();return ('native_store',n,index,value)
    if k=='set' and self.peek() in ('++','--','+=','-=','*=','/=','%=') and self.lang in ('c','cpp','rust'):
        op=self.pop();value=('literal','int',1) if op in ('++','--') else self.expr()
        self.end();return (k,n,t,('binary',op[0],('var',n),value))
    self.need('=');v=self.expr();self.end();return (k,n,t,v)
