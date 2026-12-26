"""Expressions in the portable brace-language grammar."""
import math
import re

from .brace_grammar import OPS
from .brace_lexer import java_text

_FLOAT_RE = re.compile(r'(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_EXACT_BINARY_OPS = {'addExact': '+', 'subtractExact': '-', 'multiplyExact': '*'}


def native_integer(self, token):
    if len(token)>19 or int(token)>=(1<<63) or (len(token)>1 and token.startswith('0')):
        self.err('integer outside syntax/domain')
    if self.lang=='java':
        if self.take('L'):
            return ('literal','int',int(token))
        if int(token)>=(1<<31):
            self.err('integer literal outside signed 32-bit domain')
        return ('literal','int32',int(token))
    self.take('i64') if self.lang=='rust' else self.need('LL')
    return ('literal','int',int(token))


def native_integer_limit(self, token):
    if self.lang in ('c','cpp') and token in ('INT64_MIN','INT64_MAX'):
        return ('literal','int',-(1<<63) if token=='INT64_MIN' else (1<<63)-1)
    if self.lang=='rust' and token=='i64' and self.take('::'):
        if self.take('MIN'):return ('literal','int',-(1<<63))
        self.need('MAX');return ('literal','int',(1<<63)-1)
    return None


def expr(self,minimum=0):
    x=self.pop()
    if x in ('-','!'):
        if x=='-' and self.peek()=='9223372036854775808' and self.lang in ('java','rust'):
            self.pop()
            if self.lang=='java':self.need('L')
            else:self.take('i64')
            left=('literal','int',-(1<<63))
        elif x=='-' and self.lang=='java' and self.peek()=='2147483648' and self.tokens[self.i+1].text!='L':
            self.pop()
            left=('literal','int32',-(1<<31))
        else:left=('unary','not' if x=='!' else '-',self.expr(80))
    elif x=='(':left=self.expr();self.need(')')
    elif x in ('true','false'):left=('literal','bool',x=='true')
    elif self.lang=='java' and x.startswith('"'):left=('literal','str',java_text(x))
    elif x.isdigit():
        left=self.native_integer(x)
    elif (limit:=self.native_integer_limit(x)) is not None:left=limit
    elif _FLOAT_RE.fullmatch(x):
        v=float(x)
        if not math.isfinite(v):self.err('non-finite literal')
        if self.lang=='rust':self.take('f64')
        elif self.lang=='java':self.take('d')
        left=('literal','float',v)
    elif self.lang=='java' and x=='Arrays' and self.peek()=='.':
        if (not self.java_arrays_imported or self.class_name=='Arrays' or x in self.java_parameter_names
                or any(x in scope for scope in self.variable_aliases)):
            self.err('java.util.Arrays binding required')
        self.need('.');member=self.pop()
        helper={'equals':'list_equal','copyOf':'list_resize_copy'}.get(member)
        if helper is None:self.err('unsupported Arrays value method')
        self.need('(');left=('portable_array',helper,tuple(self.args()))
    elif self.lang=='java' and x=='Math':
        self.need('.');member=self.pop()
        if member in ('addExact','subtractExact','multiplyExact'):
            self.need('(');args=self.args()
            if len(args)!=2:self.err('checked Math arithmetic requires two integer values')
            left=('checked_binary',_EXACT_BINARY_OPS[member],args[0],args[1])
        elif member in ('negateExact','incrementExact','decrementExact'):
            self.need('(');args=self.args()
            if len(args)!=1:self.err('checked unary Math arithmetic requires one integer value')
            if member=='negateExact':left=('checked_unary','-',args[0])
            else:left=('checked_binary','+' if member=='incrementExact' else '-',args[0],('literal','int32',1))
        elif member in ('min','max','abs','floorDiv','floorMod'):
            self.need('(');args=tuple(self.args())
            if member in ('floorDiv','floorMod'):
                if len(args)!=2:self.err('floor division and remainder require two integer values')
                left=('binary','floor_div' if member=='floorDiv' else 'floor_mod',args[0],args[1])
            else:left=('call','__math_'+member,args)
        else:self.err('unsupported Java Math method')
    elif self.lang=='java' and x=='Long':
        self.need('.');member=self.pop()
        if member in ('MIN_VALUE','MAX_VALUE'):
            left=('literal','int',-(1<<63) if member=='MIN_VALUE' else (1<<63)-1)
        elif member=='signum':
            self.need('(');left=('call','__math_sign',tuple(self.args()))
        elif member=='parseLong':
            self.need('(');value=self.expr();self.need(')');left=('parse_i64',value)
        else:self.err('unsupported Long member')
    elif self.lang=='java' and x=='new':
        element=self.pop()
        if element!='long':self.err('only long[] arrays are supported')
        self.need('[')
        if self.take(']'):
            self.need('{');items=[]
            if not self.take('}'):
                items.append(self.expr())
                while self.take(','):
                    if self.peek()=='}':break
                    items.append(self.expr())
                self.need('}')
            left=('list',tuple(items))
        else:
            size=self.expr();self.need(']');left=('array_zeros',size)
    else:
        self.i -= 1
        n = self.name()
        if self.take('('):
            left = ('call', n, tuple(self.args()))
        elif (self.workspace_static and self.lang == 'java'
              and n not in self.java_parameter_names
              and not any(n in scope for scope in self.variable_aliases)
              and self.i + 2 < len(self.tokens)
              and self.peek() == '.' and self.tokens[self.i + 2].text == '('):
            self.need('.')
            member = self.name()
            self.need('(')
            alias = member
            if n != self.class_name:
                alias = f'{n}.{member}'
                self.static_calls[alias] = n, member
            left = ('call', alias, tuple(self.args()))
        elif self.workspace_static and self.lang == 'rust' and self.take('::'):
            member = self.name()
            self.need('(')
            alias = f'{n}::{member}'
            self.static_calls[alias] = n, member
            left = ('call', alias, tuple(self.args()))
        else:
            left = ('var', self.resolved_variable(n))
    compared=False
    while True:
        if self.lang=='java' and self.take('['):
            index=self.expr();self.need(']');left=('native_index',left,index);continue
        if self.lang=='java' and self.take('.'):
            if self.take('length'):
                if self.take('('):self.need(')');left=('utf16_length',left)
                else:left=('array_length',left)
            elif self.take('isEmpty'):
                self.need('(');self.need(')');left=('string_empty',left)
            elif self.take('equals'):
                self.need('(');right=self.expr();self.need(')');left=('string_equals',left,right)
            elif self.take('replace'):
                self.need('(');old=self.expr();self.need(',');new=self.expr();self.need(')');left=('string_replace',left,old,new)
            elif self.take('contains'):
                self.need('(');right=self.expr();self.need(')');left=('string_contains',left,right)
            elif self.take('startsWith'):
                self.need('(');right=self.expr();self.need(')');left=('string_starts_with',left,right)
            elif self.take('endsWith'):
                self.need('(');right=self.expr();self.need(')');left=('string_ends_with',left,right)
            elif self.take('indexOf'):
                self.need('(');right=self.expr();self.need(')');left=('string_index_of',left,right)
            elif self.take('lastIndexOf'):
                self.need('(');right=self.expr();self.need(')');left=('string_last_index_of',left,right)
            else:self.err('unsupported String method')
            continue
        if self.peek() not in OPS:break
        p,op=OPS[self.peek()]
        if p<minimum:break
        if p in (30,40) and compared:self.err('chained comparison unsupported')
        self.pop();left=('binary',op,left,self.expr(p+1))
        compared |= p in (30,40)
    if self.lang=='java' and minimum<=5 and self.take('?'):
        yes=self.expr();self.need(':');no=self.expr(5)
        left=('conditional',left,yes,no)
    return left
