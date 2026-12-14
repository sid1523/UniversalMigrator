"""Conservative source-aware folding; never evaluate a trapping constant at compile time."""
import operator

LO,HI=-(1<<63),(1<<63)-1
_BINARY_TO_FOLD = {'+': 'add', '-': 'sub', '*': 'mul', '//': 'div', '%': 'mod'}
_TYPED_ARITH_OPS = frozenset(('+', '-', '*', '//', '%', 'tdiv', 'tmod'))
_CMP_OPS = {
    '==': operator.eq,
    '!=': operator.ne,
    '<': operator.lt,
    '<=': operator.le,
    '>': operator.gt,
    '>=': operator.ge,
}

def fold(n):
    k=n[0]
    if k in ('lit','bool','var','float','str'):return n
    if k=='call':return (k,n[1],tuple(fold(a) for a in n[2]))
    if k=='logic':
        a,b=n[2];a=fold(a)
        if a[0]=='bool':
            if (n[1]=='&&' and not a[1]) or (n[1]=='||' and a[1]):return a
            return fold(b)
        return (k,n[1],(a,fold(b)))
    if k=='cmp':
        a,b=fold(n[2]),fold(n[3]);return (k,n[1],a,b)
    if k not in ('neg','not','add','sub','mul','div','mod','tdiv','tmod'):return n
    args=tuple(fold(a) for a in n[1:]);out=(k,*args)
    if k=='not' and args[0][0]=='bool':return ('bool',not args[0][1])
    if not all(a[0]=='lit' for a in args):return out
    try:
        a=args[0][1];b=args[-1][1]
        if k=='neg':v=-a
        elif k=='add':v=a+b
        elif k=='sub':v=a-b
        elif k=='mul':v=a*b
        elif k=='div':v=a//b
        elif k=='mod':v=a%b
        else:
            q=abs(a)//abs(b)*(-1 if (a<0)!=(b<0) else 1)
            v=q if k=='tdiv' else a-q*b
        if LO<=v<=HI:return ('lit',v)
    except ArithmeticError:pass
    return out

def block(stmts):
    out=[]
    for n in stmts:
        k=n[0]
        if k=='set':out.append((k,n[1],fold(n[2])))
        elif k in ('print','return'):out.append((k,fold(n[1])))
        elif k=='if':out.append((k,fold(n[1]),block(n[2]),block(n[3])))
        elif k=='while':
            c=fold(n[1]);
            if c!=('bool',False):out.append((k,c,block(n[2])))
        else:out.append(n)
        if k in ('return', 'return_void'):break
    return out

def optimize(ir):
    ir.funcs=[(name,args,block(body)) for name,args,body in ir.funcs];ir.main=block(ir.main);return ir

# Typed HLIR: retain operator/source semantics and never fold floating point.
def fold_typed(e):
    k=e[0]
    if k in ('literal','var'):return e
    if k=='call':return (k,e[1],tuple(fold_typed(a) for a in e[2]))
    if k in ('cli_arg', 'file_size', 'float_to_int', 'int_to_float', 'parse_python_i64'):
        return k, fold_typed(e[1])
    if k == 'text':
        return (k, e[1], fold_typed(e[2]))
    if k == 'narrow_i32':
        a = fold_typed(e[1])
        if a[0] == 'literal' and a[1] == 'int' and -(1 << 31) <= a[2] < (1 << 31):
            return ('literal', 'int32', a[2])
        return (k, a)
    if k == 'widen_i32':
        a = fold_typed(e[1])
        if a[0] == 'literal' and a[1] == 'int32':
            return ('literal', 'int', a[2])
        return (k, a)
    if k=='intrinsic':return (k,e[1],e[2],tuple(fold_typed(a) for a in e[3]))
    if k in ('portable_op','library_op','file_op'):return (k,e[1],tuple(fold_typed(a) for a in e[2]),*e[3:])
    if k=='list':return (k,tuple(fold_typed(a) for a in e[1]))
    if k=='array_zeros':return (k,fold_typed(e[1]))
    if k=='parse_i64':
        value=fold_typed(e[1])
        if value[0]=='literal' and value[1]=='str':
            text=value[2];start=1 if text.startswith(('+','-')) else 0
            if start<len(text) and all('0'<=digit<='9' for digit in text[start:]):
                digits=text[start:].lstrip('0')
                if len(digits)<=19:
                    number=int(digits or '0')
                    if text[0]=='-':number=-number
                    if LO<=number<=HI:return ('literal','int',number)
        return (k,value)
    if k in ('index','native_index'):return (k,fold_typed(e[1]),fold_typed(e[2]))
    if k=='length':
        a=fold_typed(e[2]);return ('literal','int',len(a[2])) if e[1]=='str' and a[0]=='literal' else (k,e[1],a)
    if k=='utf16_length':
        a=fold_typed(e[1])
        return ('literal','int',len(a[2].encode('utf-16-le','surrogatepass'))//2) if a[0]=='literal' else (k,a)
    if k=='string_empty':
        a=fold_typed(e[1]);return ('literal','bool',not a[2]) if a[0]=='literal' and a[1]=='str' else (k,a)
    if k=='string_equals':
        a,b=map(fold_typed,e[1:])
        return ('literal','bool',a[2]==b[2]) if a[0]==b[0]=='literal' and a[1]==b[1]=='str' else (k,a,b)
    if k=='string_replace':
        value,old,new=map(fold_typed,e[1:])
        if value[0]==old[0]==new[0]=='literal' and value[1]==old[1]==new[1]=='str' and old[2]:
            count = value[2].count(old[2])
            projected = len(value[2]) + count * (len(new[2]) - len(old[2]))
            if projected <= 65536:
                return ('literal','str',value[2].replace(old[2],new[2]))
        return (k,value,old,new)
    if k in ('string_contains','string_starts_with','string_ends_with','string_index_of','string_last_index_of'):
        a,b=map(fold_typed,e[1:])
        if a[0]==b[0]=='literal' and a[1]==b[1]=='str':
            left,right=a[2],b[2]
            if k=='string_contains':return ('literal','bool',right in left)
            if k=='string_starts_with':return ('literal','bool',left.startswith(right))
            if k=='string_ends_with':return ('literal','bool',left.endswith(right))
            index=left.find(right) if k=='string_index_of' else left.rfind(right)
            result=-1 if index<0 else len(left[:index].encode('utf-16-le','surrogatepass'))//2
            return ('literal','int',result)
        return (k,a,b)
    if k in ('unary', 'checked_unary'):
        _,op,t,a=e;a=fold_typed(a)
        if a[0]=='literal':
            if op=='not':return ('literal','bool',not a[2])
            if t=='int' and LO<=-a[2]<=HI:return ('literal','int',-a[2])
            if k=='checked_unary' and t=='int32' and -(1<<31)<=-a[2]<(1<<31):return ('literal','int32',-a[2])
        return (k,op,t,a)
    if k=='conditional':
        _,condition,yes,no=e;condition=fold_typed(condition)
        if condition[0]=='literal' and condition[1]=='bool':return fold_typed(yes if condition[2] else no)
        return (k,condition,fold_typed(yes),fold_typed(no))
    if k in ('binary', 'checked_binary'):
        _,op,t,a,b=e;a=fold_typed(a)
        if op in ('and','or') and a[0]=='literal':
            if (op=='and' and not a[2]) or (op=='or' and a[2]):return a
            return fold_typed(b)
        b=fold_typed(b);out=(k,op,t,a,b)
        if a[0]!='literal' or b[0]!='literal':return out
        if t=='int' and op in _TYPED_ARITH_OPS:
            result=fold((_BINARY_TO_FOLD.get(op,op),('lit',a[2]),('lit',b[2])))
            if result[0]=='lit':return ('literal','int',result[1])
        if t in ('int','bool','str'):
            cmp_fn = _CMP_OPS.get(op)
            if cmp_fn is not None:
                # UTF-16 (Java/C#) and Unicode scalar (Python/Rust) ordering diverge above U+FFFF.
                if t == 'str' and op not in ('==', '!=') and not (a[2].isascii() and b[2].isascii()):
                    return out
                return ('literal','bool',cmp_fn(a[2],b[2]))
        return out
    return e

def typed_block(stmts):
    out=[]
    for n in stmts:
        k=n[0]
        if k=='set':out.append((k,n[1],n[2],fold_typed(n[3])))
        elif k in ('store','native_store'):out.append((k,n[1],fold_typed(n[2]),fold_typed(n[3])))
        elif k=='array_copy':out.append((k,*(fold_typed(value) for value in n[1:])))
        elif k=='cli_finish':out.append((k,*(fold_typed(value) for value in n[1:])))
        elif k in ('return','print','write'):out.append((k,n[1],fold_typed(n[2])))
        elif k in ('cli_exit', 'cli_exit_message', 'call_statement', 'portable_mutation','file_effect'):out.append((k, fold_typed(n[1])))
        elif k=='print_many':out.append((k, tuple((ty, fold_typed(value)) for ty, value in n[1])))
        elif k=='if':out.append((k,fold_typed(n[1]),typed_block(n[2]),typed_block(n[3])))
        elif k=='while':
            cond=fold_typed(n[1]);
            if cond!=('literal','bool',False):out.append((k,cond,typed_block(n[2])))
        elif k=='do_while':out.append((k,fold_typed(n[1]),typed_block(n[2])))
        else:out.append(n)
        if k in ('return', 'return_void'):break
    return out

_OPTIMIZED_LIB_BODIES = {}


def optimize_typed(ir):
    out_funcs = []
    for n, a, t, b in ir.funcs:
        if n.startswith('10__um_stdlib_'):
            key = (n, id(b))
            opt_b = _OPTIMIZED_LIB_BODIES.get(key)
            if opt_b is None:
                opt_b = typed_block(b)
                _OPTIMIZED_LIB_BODIES[key] = opt_b
            out_funcs.append((n, a, t, opt_b))
        else:
            out_funcs.append((n, a, t, typed_block(b)))
    ir.funcs = out_funcs
    ir.main = typed_block(ir.main)
    return ir
