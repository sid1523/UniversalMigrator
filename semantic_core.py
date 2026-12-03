"""Shared, conservative semantic layer for C17, C++20 and Rust 2021 adapters.
Python 3.11+ for TOML discovery. Compiler/execution APIs are for trusted local
projects only; timeouts are not a security sandbox. No package installation.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from enum import Enum
from pathlib import Path
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import random

IR_VERSION = '3.0'
LANGUAGES = {'c', 'cpp', 'rust'}

class SemanticError(ValueError):
    def __init__(self, code: str, detail: str):
        self.code, self.detail = code, detail
        super().__init__(f'{code}: {detail}')

class OverflowMode(str, Enum):
    UNDEFINED = 'undefined'
    WRAPPING = 'wrapping'
    CHECKED = 'checked'
    SATURATING = 'saturating'

class DivisionMode(str, Enum):
    TRUNCATE = 'truncate_toward_zero'
    FLOOR = 'floor'

@dataclass(frozen=True)
class IntegerType:
    width: int
    signed: bool
    def __post_init__(self):
        if type(self.width) is not int or self.width not in (8,16,32,64,128) or type(self.signed) is not bool:
            raise SemanticError('TYPE_UNSUPPORTED', repr(self))
    @property
    def lo(self): return -(1 << (self.width-1)) if self.signed else 0
    @property
    def hi(self): return (1 << (self.width-int(self.signed)))-1
    @property
    def id(self): return ('i' if self.signed else 'u') + str(self.width)

@dataclass(frozen=True)
class SemanticProfile:
    language: str
    abi: str = 'LP64'
    signed_wrap: bool = False
    rust_overflow_checks: bool | None = None
    rust_panic: str | None = None
    def __post_init__(self):
        if self.language not in LANGUAGES or self.abi not in ('LP64','LLP64','ILP32'):
            raise SemanticError('PROFILE_INVALID', repr(self))
        if type(self.signed_wrap) is not bool or (self.rust_overflow_checks is not None and type(self.rust_overflow_checks) is not bool):
            raise SemanticError('PROFILE_INVALID', 'invalid overflow configuration')
        if self.rust_panic not in (None, 'abort','unwind') or (self.language != 'rust' and (self.rust_overflow_checks is not None or self.rust_panic is not None)) or (self.language == 'rust' and self.signed_wrap):
            raise SemanticError('PROFILE_INVALID', 'language-specific option mismatch')
    def integer(self, typ: IntegerType, operation: str) -> IntegerSemantics:
        if self.language == 'rust':
            if operation in ('div','rem'):
                mode = OverflowMode.CHECKED
            elif self.rust_overflow_checks is None:
                raise SemanticError('BUILD_PROFILE_REQUIRED', 'Rust overflow-checks not resolved')
            else:
                mode = OverflowMode.CHECKED if self.rust_overflow_checks else OverflowMode.WRAPPING
        else:
            mode = OverflowMode.WRAPPING if not typ.signed or (self.signed_wrap and operation not in ('div','rem')) else OverflowMode.UNDEFINED
        return IntegerSemantics(typ, mode, DivisionMode.TRUNCATE, 'panic' if self.language == 'rust' else 'undefined')
    def describe(self):
        return {**asdict(self), 'evaluation_order': 'left_to_right_operands' if self.language=='rust' else 'operator_specific_unspecified_or_sequenced',
                'integer_promotions': 'none' if self.language=='rust' else 'frontend_resolved',
                'floating_point': 'requires_target_fp_environment', 'identity': 'requires_object_model',
                'nullability': 'type_and_flow_dependent', 'exceptions': 'panic' if self.language=='rust' else 'unwind' if self.language=='cpp' else 'status_or_nonlocal_jump',
                'ownership': 'borrow_and_move' if self.language=='rust' else 'object_lifetime_and_raii' if self.language=='cpp' else 'manual',
                'concurrency': 'requires_memory_model_and_atomic_ordering_proof'}

@dataclass(frozen=True)
class IntegerSemantics:
    type: IntegerType
    overflow: OverflowMode
    division: DivisionMode = DivisionMode.TRUNCATE
    invalid_division: str = 'undefined'

@dataclass(frozen=True)
class Span:
    file: str
    start: int
    end: int
    def __post_init__(self):
        if not self.file or type(self.start) is not int or type(self.end) is not int or not 0 <= self.start <= self.end:
            raise SemanticError('SPAN_INVALID', repr(self))

@dataclass(frozen=True)
class Expr:
    """Pure, typed expression; C integer promotions must already be explicit."""
    kind: str
    type: IntegerType
    args: tuple[Expr,...] = ()
    value: int | str | None = None
    span: Span | None = None
    semantics: IntegerSemantics | None = None

@dataclass(frozen=True)
class Extension:
    """Losslessly carried non-core semantic payload; lowering is fail-closed."""
    dialect: str
    construct: str
    payload: str
    span: Span | None = None
    effects: tuple[str,...] = ()

@dataclass(frozen=True)
class Parameter:
    name: str
    type: IntegerType
    bounds: tuple[int,int] | None = None

@dataclass(frozen=True)
class FunctionIR:
    name: str
    parameters: tuple[Parameter,...]
    returns: IntegerType
    body: Expr | Extension
    source: SemanticProfile
    span: Span | None = None
    source_digest: str | None = None
    source_validation: str = 'external_contract'

OPS = {'add':'+','sub':'-','mul':'*','div':'/','rem':'%'}
SHIFTS = {'shl':'<<','shr':'>>'}
CMP = {'eq':'==','ne':'!=','lt':'<','le':'<=','gt':'>','ge':'>='}
BIT = {'and':'&','or':'|','xor':'^'}
BOOL = IntegerType(8,False)
# Names accepted by the scalar frontend are ASCII. Reject keywords/reserved names
# rather than alter externally visible symbols silently.
_RESERVED = set('as async await break case char class const continue crate default do double else enum extern false float fn for goto if impl in int let long loop match mod move mut namespace new null nullptr operator private protected pub ref return self Self short signed sizeof static struct super switch template trait true try type typedef union unsafe unsigned use virtual void volatile where while yield alignas alignof auto bool catch concept constexpr consteval constinit co_await co_return co_yield decltype delete explicit export friend inline mutable noexcept register requires restrict static_assert thread_local typename using wchar_t abstract become box final macro override priv typeof unsized virtual _Alignas _Alignof _Atomic _Bool _Complex _Generic _Noreturn _Static_assert _Thread_local'.split())
def ident(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',s) or s.startswith('mig3_') or re.fullmatch(r'(?:u?int(?:_least|_fast)?(?:8|16|32|64)_t|u?intptr_t|u?intmax_t|(?:U?INT|UINTPTR|INTPTR|UINTMAX|INTMAX|PTRDIFF|SIZE|SIG_ATOMIC|WCHAR|WINT)[A-Z0-9_]*(?:_MIN|_MAX|_C))',s) or s in _RESERVED or s in {'std','main','int8_t','int16_t','int32_t','int64_t','uint8_t','uint16_t','uint32_t','uint64_t','INT8_MIN','INT16_MIN','INT32_MIN','INT64_MIN','UINT8_MAX','UINT16_MAX','UINT32_MAX','UINT64_MAX'} or re.fullmatch(r'[iu](8|16|32|64|128|size)|f(32|64)',s):
        raise SemanticError('IDENTIFIER_REQUIRES_RENAME', repr(s))
    return s

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()

# Hash domains are explicitly versioned and intentionally independent.
# Source coordinates and validation metadata are not program semantics.
def semantic_digest(ir):
    def normalize(value):
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()
                    if key not in ('span', 'source_digest', 'source_validation', 'library_rules')}
        if isinstance(value, (tuple, list)):
            return [normalize(item) for item in value]
        return value
    return digest({'schema': 'semantic-ir-v1', 'ir': normalize(asdict(ir))})


def provenance_digest(ir, transformations, *, context=()):
    return digest({'schema': 'provenance-v1', 'ir': asdict(ir),
                   'transformations': transformations, 'context': context})


def artifact_digest(file_hashes):
    return digest({'schema': 'artifacts-v1', 'files': file_hashes})


def _interval(t, bounds):
    if bounds is None: return (t.lo,t.hi)
    if len(bounds)!=2 or any(type(v) is not int for v in bounds) or not t.lo <= bounds[0] <= bounds[1] <= t.hi:
        raise SemanticError('DOMAIN_INVALID', str(bounds))
    return tuple(bounds)

def _trunc(a,b):
    return (abs(a)//abs(b)) * (-1 if (a<0) != (b<0) else 1)

def _raw(op,a,b):
    if op=='add': return a+b
    if op=='sub': return a-b
    if op=='mul': return a*b
    if b==0: raise SemanticError('DIVISION_BY_ZERO','source has no integer result')
    q=_trunc(a,b)
    return q if op=='div' else a-q*b

def _fit(t,v): return t.lo <= v <= t.hi

def _wrap(t,v): return (v-t.lo) % (1<<t.width) + t.lo

def _sem(e,profile):
    s=e.semantics or profile.integer(e.type,e.kind)
    if e.semantics is not None and profile.language != 'rust' and s != profile.integer(e.type,e.kind):
        raise SemanticError('SOURCE_CONTRACT_MISMATCH','explicit C/C++ arithmetic must match the configured source mode')
    if not isinstance(s.overflow, OverflowMode) or (profile.language=='rust' and (s.invalid_division!='panic' or s.overflow==OverflowMode.UNDEFINED)) or s.type!=e.type or s.division!=DivisionMode.TRUNCATE or s.invalid_division not in ('undefined','panic'):
        raise SemanticError('SEMANTIC_EXTENSION_REQUIRED','unsupported arithmetic contract')
    return s

def _validate_expr(e,params,profile):
    if not isinstance(e,Expr): raise SemanticError('EXTENSION_UNSUPPORTED','non-core expression')
    t=e.type
    if e.kind=='literal':
        if e.args or e.semantics is not None or type(e.value) is not int or not _fit(t,e.value): raise SemanticError('LITERAL_INVALID',repr(e))
    elif e.kind=='parameter':
        if e.args or e.semantics is not None or not isinstance(e.value,str) or e.value not in params or params[e.value].type!=t: raise SemanticError('SYMBOL_INVALID',repr(e))
    elif e.kind=='cast':
        if len(e.args)!=1 or e.value is not None or e.semantics is not None: raise SemanticError('CAST_INVALID',repr(e))
    elif e.kind in CMP:
        if len(e.args)!=2 or e.args[0].type!=e.args[1].type or t not in (BOOL,IntegerType(32,True)) or e.value is not None or e.semantics is not None: raise SemanticError('COMPARISON_INVALID',repr(e))
    elif e.kind in BIT:
        if len(e.args)!=2 or any(a.type!=t for a in e.args) or e.value is not None or e.semantics is not None or (profile.language!='rust' and (t.width<32 or t.signed)): raise SemanticError('BITWISE_CONTRACT_UNSUPPORTED',repr(e))
    elif e.kind in SHIFTS:
        if (len(e.args)!=2 or e.args[0].type!=t or e.value is not None or e.semantics is not None
                or (profile.language!='rust' and (t.width<32 or e.args[1].type.width<32))):
            raise SemanticError('SHIFT_CONTRACT_UNSUPPORTED',repr(e))
    elif e.kind=='select':
        if len(e.args)!=3 or any(a.type!=t for a in e.args[1:]) or e.value is not None or e.semantics is not None: raise SemanticError('SELECT_INVALID',repr(e))
    elif e.kind=='sequence':
        if len(e.args)!=2 or e.args[1].type!=t or e.value is not None or e.semantics is not None: raise SemanticError('SEQUENCE_INVALID',repr(e))
    elif e.kind=='let':
        if (len(e.args)!=2 or e.args[1].type!=t or e.semantics is not None
                or ident(e.value) in params):
            raise SemanticError('LET_INVALID',repr(e))
        initializer, body = e.args
        _validate_expr(initializer,params,profile)
        _validate_expr(body,{**params,e.value:Parameter(e.value,initializer.type)},profile)
        return
    elif e.kind in OPS:
        if len(e.args)!=2 or e.value is not None or any(a.type!=t for a in e.args): raise SemanticError('PROMOTIONS_UNRESOLVED',repr(e))
        if profile.language!='rust' and t.width<32: raise SemanticError('PROMOTIONS_UNRESOLVED','C/C++ arithmetic must use promoted operands')
        if e.semantics is not None:
            _sem(e,profile)
            if e.kind in ('div','rem') and e.semantics.overflow in (OverflowMode.WRAPPING,OverflowMode.SATURATING): raise SemanticError('DIVISION_CONTRACT_UNSUPPORTED','explicit wrapping/saturating division not modeled')
    else: raise SemanticError('NODE_UNSUPPORTED',e.kind)
    for a in e.args: _validate_expr(a,params,profile)

def validate_ir(fn):
    ident(fn.name); params={}
    for p in fn.parameters:
        ident(p.name); _interval(p.type,p.bounds)
        if p.name in params: raise SemanticError('DUPLICATE_SYMBOL',p.name)
        params[p.name]=p
    if isinstance(fn.body,Extension): raise SemanticError('EXTENSION_UNSUPPORTED',fn.body.construct)
    if fn.body.type!=fn.returns: raise SemanticError('RETURN_TYPE_MISMATCH',fn.name)
    # Bound recursive IR expansion; no silently truncated programs.
    todo=[(fn.body,0)]; count=0
    while todo:
        node,depth=todo.pop(); count+=1
        if count>2048 or depth>160: raise SemanticError('IR_COMPLEXITY_LIMIT',fn.name)
        if not isinstance(node,Expr): raise SemanticError('NODE_UNSUPPORTED',repr(node))
        todo.extend((a,depth+1) for a in node.args)
    _validate_expr(fn.body,params,fn.source)
    return params


def expression_refs(expression):
    refs = {}
    todo = [(expression,frozenset())]
    while todo:
        node, bound = todo.pop()
        if node.kind=='parameter' and node.value not in bound:
            refs[node.value]=node.type
        elif node.kind=='let':
            initializer, body = node.args
            todo.extend(((initializer,bound),(body,bound|{node.value})))
        else:
            todo.extend((argument,bound) for argument in node.args)
    return refs

def evaluate(fn, inputs):
    params=validate_ir(fn)
    if set(inputs)!=set(params): raise SemanticError('INPUT_INVALID','parameter names do not match')
    for k,p in params.items():
        lo,hi=_interval(p.type,p.bounds)
        if type(inputs[k]) is not int or not lo<=inputs[k]<=hi: raise SemanticError('INPUT_OUTSIDE_DOMAIN',k)
    inputs=dict(inputs)
    def visit(e):
        t=e.type
        if e.kind=='literal': return e.value
        if e.kind=='parameter': return inputs[e.value]
        a=visit(e.args[0])
        if e.kind=='cast':
            if _fit(t,a): return a
            if fn.source.language in ('rust','cpp') or not t.signed: return _wrap(t,a)
            raise SemanticError('SIGNED_CONVERSION_UNRESOLVED','out-of-range C/C++ signed conversion')
        if e.kind=='select': return visit(e.args[1] if a else e.args[2])
        if e.kind=='let':
            inputs[e.value]=a
            try: return visit(e.args[1])
            finally: del inputs[e.value]
        b=visit(e.args[1])
        if e.kind=='sequence': return b
        if e.kind in CMP: return int(_compare(e.kind,a,b))
        if e.kind in BIT: return _wrap(t,{'and':a&b,'or':a|b,'xor':a^b}[e.kind])
        if e.kind in SHIFTS:
            if not 0 <= b < t.width:
                if fn.source.language=='rust' and fn.source.rust_overflow_checks is False:
                    b %= t.width
                else:
                    raise SemanticError('SHIFT_COUNT_UNDEFINED','shift amount outside integer width')
            if fn.source.language!='rust' and t.signed and (a<0 or (e.kind=='shl' and a<<b>t.hi)):
                raise SemanticError('SIGNED_SHIFT_UNRESOLVED','signed shift outside portable subset')
            return _wrap(t,a<<b if e.kind=='shl' else a>>b)
        sem = _sem(e, fn.source)
        return integer_result(sem, e.kind, a, b)
    return visit(fn.body)

def integer_result(sem, operation, a, b):
    """Evaluate one fixed-width arithmetic operation under an explicit contract."""
    t = sem.type
    if operation in ('div', 'rem'):
        if b == 0:
            raise SemanticError('SOURCE_' + sem.invalid_division.upper(), 'zero divisor')
        if t.signed and a == t.lo and b == -1:
            if sem.overflow == OverflowMode.WRAPPING and sem.invalid_division in ('exception', 'panic'):
                return t.lo if operation == 'div' else 0
            raise SemanticError('SOURCE_' + sem.invalid_division.upper(), 'minimum / -1 or minimum % -1')
    v = _raw(operation, a, b)
    if _fit(t, v):
        return v
    if sem.overflow == OverflowMode.WRAPPING:
        return _wrap(t, v)
    if sem.overflow == OverflowMode.SATURATING:
        return min(t.hi, max(t.lo, v))
    raise SemanticError('SOURCE_' + ('UNDEFINED' if sem.overflow == OverflowMode.UNDEFINED else 'PANIC'),
                        'arithmetic overflow')


def java_integer_semantics(width):
    if width not in (32, 64):
        raise SemanticError('TYPE_UNSUPPORTED', 'Java integral width')
    return IntegerSemantics(IntegerType(width, True), OverflowMode.WRAPPING,
                            invalid_division='exception')


def _compare(op,a,b):
    return {'eq':a==b,'ne':a!=b,'lt':a<b,'le':a<=b,'gt':a>b,'ge':a>=b}[op]

def _refine(cond, env, truth):
    # Refine only direct parameter-to-literal comparisons; never infer through casts.
    if cond.kind not in CMP: return env
    a,b=cond.args; op=cond.kind
    if a.kind=='literal' and b.kind=='parameter':
        a,b=b,a; op={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq','ne':'ne'}[op]
    if a.kind!='parameter' or b.kind!='literal': return env
    if not truth: op={'lt':'ge','le':'gt','gt':'le','ge':'lt','eq':'ne','ne':'eq'}[op]
    lo,hi=env[a.value]; v=b.value
    if op=='lt': hi=min(hi,v-1)
    elif op=='le': hi=min(hi,v)
    elif op=='gt': lo=max(lo,v+1)
    elif op=='ge': lo=max(lo,v)
    elif op=='eq': lo=max(lo,v); hi=min(hi,v)
    elif op=='ne':
        if lo==v: lo+=1
        if hi==v: hi-=1
    if lo>hi: return None
    return {**env,a.value:(lo,hi)}

def _range(op,x,y):
    a,b=x; c,d=y
    if op=='add': return a+c,b+d
    if op=='sub': return a-d,b-c
    if op=='mul':
        v=[a*c,a*d,b*c,b*d]; return min(v),max(v)
    # conservative: for division/remainder with nonzero divisor, abs(result) <= abs(numerator)
    m=max(abs(a),abs(b))
    if op=='rem': m=max(0,min(m,max(abs(c),abs(d))-1))
    return (-m if a<0 or (op=='div' and c<0) else 0,m)

def _native_type(t,lang):
    if lang=='rust': return t.id
    if t.width==128: raise SemanticError('TARGET_TYPE_UNSUPPORTED','portable C/C++ has no required 128-bit integer')
    return ('std::' if lang=='cpp' else '') + ('int' if t.signed else 'uint') + str(t.width)+'_t'

def _literal(t,v,lang):
    if lang=='rust': return f'({v}{t.id})'
    # Decimal negative minima cannot be expressed as a positive signed literal.
    n=_native_type(t,lang)
    if v==t.lo and t.signed: return f'(({n})(-{abs(v)-1}LL - 1LL))'
    return f'(({n})({v}{"LL" if t.signed else "ULL"}))'

def lower_function(fn: FunctionIR, target: SemanticProfile, *, strict=True, private=False):
    """Prove totality over declared ranges by interval analysis. No unchecked
    source-UB or panic paths emitted in strict mode. Non-strict output is a
    conditional preview, not verified code. Unsupported contracts still reject."""
    params=validate_ir(fn); obligations=[]; provenance=[]; lang=target.language; helpers={}; temporaries=0
    bindings={}
    def helper(t,op,mode):
        name=f'mig3_{mode}_{op}_{t.id}'
        if name==fn.name or name in params: raise SemanticError('HELPER_NAME_COLLISION',name)
        if name in helpers: return name
        n=_native_type(t,lang); ut=_native_type(IntegerType(t.width,False),lang); wide=_native_type(IntegerType(max(32,t.width),False),lang)
        hi=_literal(t,t.hi,lang); lo=_literal(t,t.lo,lang); umax=_literal(IntegerType(t.width,False),(1<<t.width)-1,lang)
        if mode=='wrapping':
            operation=f'(({ut})(({wide})(({ut})a) {OPS[op]} ({wide})(({ut})b)))'
            if t.signed: body=f'{ut} u = {operation}; return u <= ({ut}){hi} ? ({n})u : ({n})(-1 - ({n})({umax} - u));'
            else: body=f'return {operation};'
        elif mode=='saturating':
            if not t.signed:
                check={'add':f'a > {hi} - b','sub':'a < b','mul':f'b != 0 && a > {hi} / b'}[op]
                clamp=lo if op=='sub' else hi
                body=f'if ({check}) return {clamp}; return ({n})(a {OPS[op]} b);'
            else:
                if op=='add': checks=f'if (b > 0 && a > {hi} - b) return {hi}; if (b < 0 && a < {lo} - b) return {lo};'
                elif op=='sub': checks=f'if (b < 0 && a > {hi} + b) return {hi}; if (b > 0 && a < {lo} + b) return {lo};'
                else: checks=f'if (a > 0 && b > 0 && a > {hi} / b) return {hi}; if (a > 0 && b < 0 && b < {lo} / a) return {lo}; if (a < 0 && b > 0 && a < {lo} / b) return {lo}; if (a < 0 && b < 0 && a < {hi} / b) return {hi};'
                body=f'{checks} return ({n})(a {OPS[op]} b);'
        else: raise SemanticError('HELPER_MODE_UNSUPPORTED',mode)
        helpers[name]=f'static inline {n} {name}({n} a, {n} b) {{ {body} }}\n'
        return name
    def require(code,e,why):
        item={'code':code,'reason':why,'span':asdict(e.span) if e.span else None}
        if strict: raise SemanticError(code,why)
        obligations.append(item)
    def discard(expression):
        return f'let _ = {expression};' if lang=='rust' else f'(void)({expression});'
    def emit(e,env,statements):
        nonlocal temporaries
        t=e.type; n=_native_type(t,lang)
        if e.kind=='literal': return _literal(t,e.value,lang),(e.value,e.value)
        if e.kind=='parameter': return bindings.get(e.value,e.value),env[e.value]
        a,x=emit(e.args[0],env,statements); rule='value_preserving_cast'
        if e.kind=='let':
            temporaries+=1
            name=f'mig3_local_{temporaries}'
            initial_type=_native_type(e.args[0].type,lang)
            statements.append(f'let {name}: {initial_type} = {a};' if lang=='rust' else f'{initial_type} {name} = {a};')
            statements.append(discard(name))
            bindings[e.value]=name
            try: return emit(e.args[1],{**env,e.value:x},statements)
            finally: del bindings[e.value]
        if e.kind=='select':
            branches=[]
            for truth,child in zip((True,False),e.args[1:]):
                sub=_refine(e.args[0],env,truth)
                if sub is None or (truth and x==(0,0)) or (not truth and not x[0]<=0<=x[1]): branches.append(None)
                else:
                    setup=[]
                    branch,ranges=emit(child,sub,setup)
                    branches.append((branch,ranges,setup))
            if branches[0] is None and branches[1] is None: raise SemanticError('UNREACHABLE_IR','both branches unreachable')
            if None in branches:
                # Condition is still evaluated (it can have arithmetic obligations).
                b,r,setup=next(v for v in branches if v is not None)
                if setup:
                    statements.extend((discard(a),*setup))
                    return b,r
                code=f'{{ let _ = {a}; {b} }}' if lang=='rust' else f'((void)({a}), ({b}))'
                return code,r
            (b,y,yes),(c,z,no)=branches
            if lang=='rust':
                code=f'(if ({a}) != 0 {{ {" ".join(yes)} {b} }} else {{ {" ".join(no)} {c} }})'
            elif yes or no:
                temporaries+=1
                code=f'mig3_select_{temporaries}'
                statements.append(f'{n} {code};')
                statements.append(f'if (({a}) != 0) {{ {" ".join(yes)} {code} = {b}; }} '
                                  f'else {{ {" ".join(no)} {code} = {c}; }}')
            else:
                code=f'(({a}) != 0 ? ({b}) : ({c}))'
            return code,(min(y[0],z[0]),max(y[1],z[1]))
        if e.kind=='sequence':
            statements.append(discard(a))
            return emit(e.args[1],env,statements)
        if e.kind in CMP:
            b,y=emit(e.args[1],env,statements)
            code=f'((({a}) {CMP[e.kind]} ({b})) as {n})' if lang=='rust' else f'(({n})(({a}) {CMP[e.kind]} ({b})))'
            if x[0]==x[1] and y[0]==y[1]:
                v=int(_compare(e.kind,x[0],y[0])); return code,(v,v)
            return code,(0,1)
        if e.kind in BIT:
            b,y=emit(e.args[1],env,statements)
            code=f'(({a}) {BIT[e.kind]} ({b}))'
            if lang!='rust':
                if t.signed: raise SemanticError('TARGET_BITWISE_UNSUPPORTED','signed bitwise representation not established')
                code=f'(({n}){code})'
            return code,(t.lo,t.hi)
        if e.kind in SHIFTS:
            b,y=emit(e.args[1],env,statements)
            if not 0 <= y[0] <= y[1] < t.width:
                raise SemanticError('SHIFT_COUNT_UNDEFINED','shift amount is not proven within integer width')
            if t.signed and (fn.source.language!='rust' or lang!='rust') and (
                    x[0]<0 or (e.kind=='shl' and x[1]<<y[1]>t.hi)):
                raise SemanticError('SIGNED_SHIFT_UNRESOLVED','signed shift outside portable subset')
            if lang=='rust':
                code=f'(({a}) {SHIFTS[e.kind]} ({b}))'
            else:
                operand = a
                if not t.signed and t.width<32:
                    operand = f'(({_native_type(IntegerType(32,False),lang)})({a}))'
                code=f'(({n})(({operand}) {SHIFTS[e.kind]} ({b})))'
            return code,(t.lo,t.hi)
        if e.kind=='cast':
            fits=t.lo<=x[0] and x[1]<=t.hi
            if not fits and t.signed and (fn.source.language=='c' or lang=='c'):
                require('SIGNED_CONVERSION_UNRESOLVED',e,'signed narrowing requires an implementation-specific conversion proof')
            if not fits: rule='modulo_cast'
            code=f'(({a}) as {n})' if lang=='rust' else f'(({n})({a}))'
            bounds=x if fits else (t.lo,t.hi)
        else:
            b,y=emit(e.args[1],env,statements); s=_sem(e,fn.source)
            if e.kind in ('div','rem'):
                if y[0]<=0<=y[1]: require('DIVISOR_MAY_BE_ZERO',e,'nonzero divisor not established')
                if t.signed and x[0]<=t.lo<=x[1] and y[0]<=-1<=y[1]:
                    require('DIVISION_OVERFLOW_POSSIBLE',e,'MIN / -1 and MIN % -1 require explicit handling')
            raw=_range(e.kind,x,y); fits=t.lo<=raw[0] and raw[1]<=t.hi
            if e.kind in ('div','rem'):
                # Once the exceptional division cases are excluded, the result fits.
                fits=True; raw=(max(t.lo,raw[0]),min(t.hi,raw[1]))
            if not fits and s.overflow in (OverflowMode.UNDEFINED,OverflowMode.CHECKED):
                require('SOURCE_OVERFLOW_POSSIBLE',e,'source overflow or panic cannot be ruled out over declared domain')
            if e.kind in ('div','rem') and e.semantics is not None and s.overflow in (OverflowMode.SATURATING,OverflowMode.WRAPPING):
                raise SemanticError('DIVISION_CONTRACT_UNSUPPORTED','explicit wrapping/saturating division not lowered')
            if s.overflow in (OverflowMode.WRAPPING,OverflowMode.SATURATING) and not fits:
                if lang=='rust':
                    code=f'({a}).{s.overflow.value}_{e.kind}({b})'; rule=s.overflow.value+'_arithmetic'
                elif s.overflow==OverflowMode.WRAPPING and not t.signed and t.width>=32:
                    code=f'(({a}) {OPS[e.kind]} ({b}))'; rule='native_wrapping_arithmetic'
                else:
                    h=helper(t,e.kind,s.overflow.value); code=f'{h}({a}, {b})'; rule=s.overflow.value+'_portable_helper'
            else:
                code=f'(({a}) {OPS[e.kind]} ({b}))'; rule='range_safe_arithmetic' if fits else 'conditional_arithmetic'
                if lang!='rust': code=f'(({n}){code})'
            bounds=raw if fits else (t.lo,t.hi)
        provenance.append({'rule':rule,'source_span':asdict(e.span) if e.span else None,'target_fragment':code,'result_bounds':list(bounds)})
        return code,bounds
    statements=[]
    body,bounds=emit(fn.body,{k:_interval(p.type,p.bounds) for k,p in params.items()},statements)
    prelude=''.join('    '+line+'\n' for line in statements)
    args=', '.join(f'{p.name}: {_native_type(p.type,lang)}' if lang=='rust' else f'{_native_type(p.type,lang)} {p.name}' for p in fn.parameters)
    rt=_native_type(fn.returns,lang)
    if lang=='rust': code=f'{"" if private else "pub "}fn {fn.name}({args}) -> {rt} {{\n{prelude}    {body}\n}}\n'
    else:
        if not args and lang=='c': args='void'
        code=f'{"static inline " if private else ""}{rt} {fn.name}({args}) {{\n{prelude}    return {body};\n}}\n'
    imports=[] if lang=='rust' else ['#include <cstdint>' if lang=='cpp' else '#include <stdint.h>']
    prefix='\n'.join(imports)+('\n\n' if imports else '')
    full=prefix+''.join(helpers.values())+code
    # Byte ranges in the emitted UTF-8 file. Repeated fragments are intentionally
    # represented as candidates rather than incorrectly claiming a unique mapping.
    # The emitter produces ASCII. Cache repeated searches and bound evidence size.
    if len(full)>262144 or len(provenance)*len(full)>8_000_000:
        raise SemanticError('EMISSION_COMPLEXITY_LIMIT',fn.name)
    matches={}; total_candidates=0
    for p in provenance:
        frag=p['target_fragment']
        if frag not in matches:
            matches[frag]=[[m.start(),m.end()] for m in re.finditer(re.escape(frag),full)]
        total_candidates+=len(matches[frag])
        if total_candidates>100000:
            raise SemanticError('EMISSION_COMPLEXITY_LIMIT',fn.name)
        p['target_byte_candidates']=matches[frag]
    return {'ir_version':IR_VERSION,'code':full,'imports':imports,'helpers':helpers,'definition':code,'requirements':obligations,'fidelity':'conditional' if obligations else 'model_only_uncompiled_source' if fn.source_validation=='rust_subset_parsed_not_compiled' else 'interval_verified_defined_domain',
            'domain':{k:list(_interval(p.type,p.bounds)) for k,p in params.items()},'result_bounds':list(bounds),'source_profile':fn.source.describe(),'target_profile':target.describe(),
            'provenance':provenance,'ir_digest':semantic_digest(fn),'semantic_digest':semantic_digest(fn),'provenance_digest':provenance_digest(fn,provenance),'artifact_digest':artifact_digest({'code':hashlib.sha256(full.encode()).hexdigest()}),'source_digest':fn.source_digest,'source_validation':fn.source_validation,'code_digest':hashlib.sha256(full.encode()).hexdigest(),
            'limitations':['pure fixed-width scalar structured control flow only; no observable memory effects','domain restrictions are caller preconditions, not runtime guards','interval analysis is not a proof of native compiler correctness','ABI, external effects and whole-program equivalence not established']}

# Project metadata discovery is deliberately read-only. No implicit configure/build.
def discover_project(root):
    import tomllib
    root=Path(root).resolve()
    if not root.is_dir(): raise SemanticError('PROJECT_NOT_FOUND',str(root))
    names={'CMakeLists.txt','Makefile','makefile','GNUmakefile','compile_commands.json','Cargo.toml','Cargo.lock','rust-toolchain','rust-toolchain.toml','build.rs'}
    ext={'.c','.h','.cc','.cpp','.cxx','.hpp','.hh','.hxx','.rs'}
    files=[]; configs=[]; units=[]; cargo=[]; issues=[]
    import os
    for base,dirs,fs in os.walk(root,followlinks=False):
        dirs[:]=sorted(d for d in dirs if d not in ('.git','target','node_modules','.venv') and not (Path(base)/d).is_symlink())
        for name in sorted(fs):
            p=Path(base)/name
            if p.is_symlink() or not p.is_file(): continue
            rel=p.relative_to(root).as_posix()
            if p.suffix in ext: files.append(rel)
            if name not in names and rel not in ('.cargo/config.toml','.cargo/config'): continue
            raw=p.read_bytes(); configs.append({'file':rel,'sha256':hashlib.sha256(raw).hexdigest()})
            if name=='compile_commands.json':
                try:
                    entries=json.loads(raw)
                    if not isinstance(entries,list): raise ValueError('expected array')
                    for entry in entries:
                        if not isinstance(entry,dict) or not all(isinstance(entry.get(k),str) for k in ('directory','file')): raise ValueError('invalid entry')
                        if 'arguments' in entry:
                            argv=entry['arguments']
                            if not isinstance(argv,list) or not argv or not all(isinstance(x,str) for x in argv): raise ValueError('invalid arguments')
                        elif isinstance(entry.get('command'),str): argv=None
                        else: raise ValueError('missing command')
                        units.append({'database':rel,'directory':entry['directory'],'file':entry['file'],'arguments':argv,'command':entry.get('command'),'output':entry.get('output'),'status':'recorded_not_executed'})
                except (ValueError,TypeError) as exc: issues.append({'file':rel,'code':'COMPILE_DATABASE_INVALID','detail':str(exc)})
            elif name=='Cargo.toml' or rel in ('.cargo/config.toml','.cargo/config'):
                try: cargo.append({'file':rel,'data':tomllib.loads(raw.decode())})
                except (ValueError,UnicodeError) as exc: issues.append({'file':rel,'code':'TOML_INVALID','detail':str(exc)})
    # TOML can contain datetime values; normalize to JSON-compatible strings.
    cargo=json.loads(json.dumps(cargo,default=str))
    return {'root':str(root),'files':sorted(files),'configurations':sorted(configs,key=lambda x:x['file']),'compile_units':units,'cargo_manifests':cargo,'diagnostics':issues,
            'limitations':['CMake/Make files inventoried, not evaluated','Cargo dependency resolution, cfg and build scripts not executed','compile database arguments must be resolved and approved before use','external include and dependency content not snapshotted']}

def profile_from_flags(language, flags, *, abi, rust_overflow_checks=None, rust_panic=None):
    """Resolve a deliberately narrow flag subset; caller supplies verified ABI and
    effective flags (not just Cargo.toml). Unknown semantic flags are rejected."""
    if language not in LANGUAGES: raise SemanticError('PROFILE_INVALID',language)
    wrap=False
    for flag in flags:
        if language in ('c','cpp') and flag in ('-fwrapv','-fno-wrapv'): wrap=flag=='-fwrapv'
        elif language=='rust' and flag.startswith('-Coverflow-checks='):
            v=flag.split('=',1)[1]
            if v not in ('yes','no','on','off','true','false'): raise SemanticError('PROFILE_FLAG_UNSUPPORTED',flag)
            rust_overflow_checks=v in ('yes','on','true')
        elif language=='rust' and flag in ('-Cpanic=abort','-Cpanic=unwind'): rust_panic=flag.split('=')[1]
        else: raise SemanticError('PROFILE_FLAG_UNSUPPORTED',flag)
    return SemanticProfile(language,abi,wrap,rust_overflow_checks,rust_panic)

# Compiler-backed scalar frontend. Do not execute arbitrary build flags/plugins.
def _clang_type(node, profile):
    q=node.get('type',{}); s=q.get('desugaredQualType',q.get('qualType',''))
    # Signedness of plain char is deliberately not inferred.
    widths={'signed char':(8,True),'unsigned char':(8,False),'short':(16,True),'short int':(16,True),'unsigned short':(16,False),'unsigned short int':(16,False),'int':(32,True),'unsigned int':(32,False),'long':(64 if profile.abi=='LP64' else 32,True),'long int':(64 if profile.abi=='LP64' else 32,True),'unsigned long':(64 if profile.abi=='LP64' else 32,False),'unsigned long int':(64 if profile.abi=='LP64' else 32,False),'long long':(64,True),'long long int':(64,True),'unsigned long long':(64,False),'unsigned long long int':(64,False)}
    if s in ('bool','_Bool'): return BOOL
    if s not in widths: raise SemanticError('CLANG_TYPE_UNSUPPORTED',s)
    return IntegerType(*widths[s])

def _run(argv, *, cwd=None, timeout=20, input_bytes=None):
    try:
        p=subprocess.run(argv,cwd=cwd,input=input_bytes,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
        return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'timeout':False}
    except subprocess.TimeoutExpired as exc:
        return {'returncode':None,'stdout':exc.stdout or b'','stderr':exc.stderr or b'','timeout':True}
    except OSError as exc: raise SemanticError('TOOL_EXECUTION_FAILED',str(exc)) from exc

def _tool(executable):
    p=shutil.which(executable)
    if not p: raise SemanticError('TOOL_UNAVAILABLE',executable)
    return p


def _rust_pointer_width(profile):
    width = 32 if profile.abi == 'ILP32' else 64
    return f'target_pointer_width="{width}"'


def _rust_codegen_flags(profile):
    overflow = 'yes' if profile.rust_overflow_checks else 'no'
    return ['-C', f'overflow-checks={overflow}', '-C', f'panic={profile.rust_panic}']


def native_verification_tool(language, flags, *, timeout=20):
    """Select a compiler that can link and execute a trivial instrumented program.

    Never retry the user's program after a compile error and never silently drop
    requested instrumentation. Return probe evidence for the certificate.
    """
    candidates = {'c': ('clang', 'gcc'), 'cpp': ('clang++', 'g++')}[language]
    evidence = []
    with tempfile.TemporaryDirectory(prefix='migration-tool-probe-') as tmp:
        source = Path(tmp) / ('probe.c' if language == 'c' else 'probe.cpp')
        source.write_text(
            'static int checked(const int *p, int n) __attribute__((nonnull(1)));\n'
            'static int checked(const int *p, int n) { return *p + n; }\n'
            'int main(void) { int value = 1; const int *volatile p = &value; return checked(p, -1); }\n',
            encoding='utf-8',
        )
        exe = Path(tmp) / 'probe.exe'
        for candidate in candidates:
            tool = shutil.which(candidate)
            if not tool:
                evidence.append({'tool': candidate, 'status': 'missing'})
                continue
            exe.unlink(missing_ok=True)
            try:
                result = _run([tool, *flags, str(source), '-o', str(exe)], cwd=tmp, timeout=timeout)
            except SemanticError as exc:
                evidence.append({'tool': tool, 'status': 'execution_failed', 'detail': str(exc)})
                continue
            item = {'tool': tool, 'compile': _jsonrun(result)}
            evidence.append(item)
            if result['returncode'] == 0 and not result['timeout']:
                try:
                    run = _run([str(exe)], cwd=tmp, timeout=timeout)
                except SemanticError as exc:
                    item['execute'] = {'status': 'execution_failed', 'detail': str(exc)}
                    continue
                item['execute'] = _jsonrun(run)
                if run['returncode'] == 0 and not run['timeout']:
                    return tool, evidence
    return None, evidence


def clang_extract(path, profile: SemanticProfile, function_names, *, bounds=None, include_dirs=(), defines=(), compiler=None, trusted=False, timeout=30):
    """Extract selected scalar functions with Clang JSON AST. Supported body is
    one return expression, no calls, memory accesses, overloaded operators, macros
    in expressions, globals, control flow or side effects. Input files trusted only.
    ABI is checked against compiler predefined macros. No compile DB replay."""
    if not trusted: raise SemanticError('TRUST_REQUIRED','compiler execution requires trusted project input')
    if profile.language not in ('c','cpp'): raise SemanticError('FRONTEND_UNSUPPORTED',profile.language)
    path=Path(path).resolve(); data=path.read_bytes(); names=list(function_names); bounds=bounds or {}
    if not names or len(names)!=len(set(names)): raise SemanticError('FUNCTION_SELECTION_INVALID','explicit unique function names required')
    for name in names: ident(name)
    exe=_tool(compiler or ('clang' if profile.language=='c' else 'clang++'))
    args=[exe,'-x','c' if profile.language=='c' else 'c++','-std=c17' if profile.language=='c' else '-std=c++20']
    if profile.signed_wrap: args+=['-fwrapv']
    for d in include_dirs: args+=['-I',str(Path(d).resolve())]
    for d in defines:
        if not isinstance(d,str) or d.startswith('_') or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*(?:=[A-Za-z_0-9+.-]+)?',d): raise SemanticError('DEFINE_UNSUPPORTED',repr(d))
        args+=['-D'+d]
    def run(a,stdin=None):
        r=_run(a,cwd=path.parent,timeout=timeout,input_bytes=stdin)
        if r['returncode']!=0: raise SemanticError('CLANG_FAILED',r['stderr'].decode(errors='replace')[:4000])
        return r['stdout']
    macros=run(args+['-dM','-E','-'],b'').decode(errors='replace')
    m=dict(re.findall(r'^#define (\w+) ([0-9]+)$',macros,re.M))
    want={'__CHAR_BIT__':8,'__SIZEOF_SHORT__':2,'__SIZEOF_INT__':4,'__SIZEOF_LONG__':8 if profile.abi=='LP64' else 4,'__SIZEOF_LONG_LONG__':8,'__SIZEOF_POINTER__':4 if profile.abi=='ILP32' else 8}
    if any(m.get(k)!=str(v) for k,v in want.items()): raise SemanticError('ABI_MISMATCH',str(want))
    ast=json.loads(run(args+['-fsyntax-only','-Xclang','-ast-dump=json',str(path)]))
    if path.read_bytes()!=data: raise SemanticError('SOURCE_CHANGED',str(path))
    def span(n):
        r=n.get('range',{}); a=r.get('begin',{}); b=r.get('end',{})
        if any(k in a or k in b for k in ('spellingLoc','expansionLoc','includedFrom')): raise SemanticError('MACRO_OR_HEADER_REQUIRES_REVIEW',n.get('kind',''))
        for loc in (a,b):
            if 'file' in loc and Path(loc['file']).resolve()!=path: raise SemanticError('EXTERNAL_SOURCE_LOCATION',str(loc))
        if 'offset' not in a or 'offset' not in b: raise SemanticError('SOURCE_LOCATION_UNKNOWN',n.get('kind',''))
        end=b['offset']+b.get('tokLen',0)
        if not 0<=a['offset']<=end<=len(data): raise SemanticError('SOURCE_LOCATION_UNKNOWN',str(r))
        return Span(str(path),a['offset'],end)
    # Clang omits repeated file fields. Track top-level provenance conservatively.
    selected={name:[] for name in names}; current_file=None
    for n in ast.get('inner',[]):
        loc=n.get('loc',{})
        if 'file' in loc: current_file=Path(loc['file']).resolve()
        if n.get('kind')!='FunctionDecl' or n.get('name') not in selected: continue
        if not any(c.get('kind')=='CompoundStmt' for c in n.get('inner',[])): continue
        if current_file!=path or 'includedFrom' in loc or 'expansionLoc' in loc: raise SemanticError('EXTERNAL_FUNCTION_REQUIRES_REVIEW',n['name'])
        selected[n['name']].append(n)
    result=[]
    for name in names:
        if len(selected[name])!=1: raise SemanticError('FUNCTION_UNRESOLVED_OR_OVERLOADED',name)
        n=selected[name][0]; sp=span(n); children=n.get('inner',[])
        if n.get('variadic') or n.get('storageClass') or n.get('inline') or n.get('constexpr') or any(x.get('kind','').endswith('Attr') for x in children):
            raise SemanticError('FUNCTION_CONTRACT_UNSUPPORTED',name)
        if any(x.get('kind') not in ('ParmVarDecl','CompoundStmt') for x in children): raise SemanticError('FUNCTION_CONTRACT_UNSUPPORTED',name)
        ps=[]; ids={}
        for p in children:
            if p['kind']!='ParmVarDecl': continue
            if p.get('inner'): raise SemanticError('PARAMETER_CONTRACT_UNSUPPORTED',str(p.get('name')))
            pn=ident(p.get('name')); t=_clang_type(p,profile);
            if p['type'].get('desugaredQualType',p['type']['qualType']) in ('bool','_Bool'): raise SemanticError('BOOLEAN_ABI_UNSUPPORTED',pn)
            ids[p['id']]=pn; ps.append(Parameter(pn,t,bounds.get(name,{}).get(pn)))
        if set(bounds.get(name,{}))-set(ids.values()): raise SemanticError('DOMAIN_UNKNOWN_PARAMETER',name)
        compound=next(x for x in children if x['kind']=='CompoundStmt'); stmts=compound.get('inner',[])
        ret=_clang_type({'type':{'qualType':n['type']['qualType'].split(' (',1)[0]}},profile)
        if n['type']['qualType'].split(' (',1)[0] in ('bool','_Bool'): raise SemanticError('BOOLEAN_ABI_UNSUPPORTED',name)
        def expr(x,env):
            k=x.get('kind'); spx=span(x); t=_clang_type(x,profile); ch=x.get('inner',[])
            if k=='IntegerLiteral': return Expr('literal',t,value=int(x['value']),span=spx)
            if k=='CXXBoolLiteralExpr': return Expr('literal',BOOL,value=int(x['value']),span=spx)
            if k=='DeclRefExpr':
                ref=x.get('referencedDecl',{}); rid=ref.get('id')
                if rid not in env: raise SemanticError('NON_LOCAL_REFERENCE',str(ref.get('name')))
                return env[rid]
            if k in ('ParenExpr','ImplicitCastExpr','CStyleCastExpr','CXXStaticCastExpr') and len(ch)==1:
                inner=expr(ch[0],env); cast=x.get('castKind')
                if k=='ParenExpr' or cast in ('LValueToRValue','NoOp'):
                    if inner.type!=t: raise SemanticError('CAST_UNSUPPORTED',str(cast))
                    return inner
                if cast=='IntegralCast': return Expr('cast',t,(inner,),span=spx)
                if cast=='IntegralToBoolean': return Expr('ne',BOOL,(inner,Expr('literal',inner.type,value=0)),span=spx)
            if k=='BinaryOperator' and len(ch)==2:
                for ops in (OPS,CMP,BIT,SHIFTS):
                    if x.get('opcode') in ops.values():
                        op=next(o for o,v in ops.items() if v==x['opcode']); return Expr(op,t,tuple(expr(c,env) for c in ch),span=spx)
                if x.get('opcode') in ('&&','||'):
                    a,b=(expr(c,env) for c in ch); b=Expr('ne',t,(b,Expr('literal',b.type,value=0)),span=spx)
                    constant=Expr('literal',t,value=int(x['opcode']=='||'))
                    return Expr('select',t,(a,constant,b) if x['opcode']=='||' else (a,b,constant),span=spx)
            if k=='ConditionalOperator' and len(ch)==3: return Expr('select',t,tuple(expr(c,env) for c in ch),span=spx)
            if k=='UnaryOperator' and len(ch)==1:
                a=expr(ch[0],env)
                if x.get('opcode')=='-': return Expr('sub',t,(Expr('literal',t,value=0,span=spx),a),span=spx)
                if x.get('opcode')=='!': return Expr('eq',t,(a,Expr('literal',a.type,value=0)),span=spx)
            raise SemanticError('CLANG_NODE_UNSUPPORTED',str(k))
        # Bind each local version once so repeated uses do not expand its initializer.
        budget=[2000]
        ordinal=0
        def bind(value, tail, env, variable, location, finish):
            nonlocal ordinal
            ordinal+=1
            name=f'v3tmp{ordinal}'
            while name in ids.values():
                ordinal+=1
                name=f'v3tmp{ordinal}'
            body=block(tail,{**env,variable:Expr('parameter',value.type,value=name)},finish)
            return Expr('let',body.type,(value,body),value=name,span=location)
        def local_writes(node,env):
            kind=node.get('kind'); children=node.get('inner',[])
            if kind in ('NullStmt','DeclStmt'):
                return set()
            if kind=='BinaryOperator' and node.get('opcode')=='=' and len(children)==2:
                variable=children[0].get('referencedDecl',{}).get('id')
                return {variable} & env.keys()
            if kind in ('CompoundStmt','IfStmt'):
                groups=[local_writes(child,env) for child in (children if kind=='CompoundStmt' else children[1:])]
                if all(group is not None for group in groups):
                    return set().union(*groups)
            return None
        def block(stmts,env,finish=None):
            budget[0]-=1
            if budget[0]<0 or len(stmts)>100: raise SemanticError('FLOW_COMPLEXITY_LIMIT',name)
            if not stmts:
                if finish is not None: return finish(env)
                raise SemanticError('MISSING_RETURN',name)
            st,*tail=stmts; k=st.get('kind'); ch=st.get('inner',[]); spx=span(st)
            if k=='ReturnStmt' and len(ch)==1:
                return expr(ch[0],env)
            if k=='NullStmt': return block(tail,env,finish)
            if k=='CompoundStmt': return block(ch+tail,dict(env),finish)
            if k=='DeclStmt' and len(ch)==1 and ch[0].get('kind')=='VarDecl':
                v=ch[0]; init=v.get('inner',[]); typ=_clang_type(v,profile)
                if len(init)!=1 or v.get('storageClass') or v.get('tls') or v.get('constexpr'): raise SemanticError('LOCAL_CONTRACT_UNSUPPORTED',str(v.get('name')))
                value=expr(init[0],env)
                if value.type!=typ: raise SemanticError('LOCAL_TYPE_MISMATCH',str(v.get('name')))
                return bind(value,tail,env,v['id'],spx,finish)
            if k=='BinaryOperator' and st.get('opcode')=='=' and len(ch)==2 and ch[0].get('kind')=='DeclRefExpr':
                rid=ch[0].get('referencedDecl',{}).get('id')
                if rid not in env: raise SemanticError('NON_LOCAL_ASSIGNMENT',name)
                value=expr(ch[1],env)
                if value.type!=env[rid].type: raise SemanticError('LOCAL_TYPE_MISMATCH',name)
                return bind(value,tail,env,rid,spx,finish)
            if k=='IfStmt' and len(ch) in (2,3) and not any(st.get(x) for x in ('hasInit','hasVar','isConstexpr','isConsteval')):
                cond=expr(ch[0],env)
                arms=[ch[1:2],ch[2:]]
                changes=[local_writes(arm[0],env) if arm else set() for arm in arms]
                if all(change is not None for change in changes):
                    merged=set().union(*changes)
                    if len(merged)<=1:
                        variable=next(iter(merged),None)
                        def result(scope):
                            return scope[variable] if variable is not None else Expr('literal',BOOL,value=0)
                        yes,no=(block(arm,dict(env),result) for arm in arms)
                        branch=Expr('select',yes.type,(cond,yes,no),span=spx)
                        if variable is not None: return bind(branch,tail,env,variable,spx,finish)
                        out=block(tail,env,finish)
                        return Expr('sequence',out.type,(branch,out),span=spx)
                yes,no=(block(arm+tail,dict(env),finish) for arm in arms)
                if yes.type!=no.type: raise SemanticError('BRANCH_TYPE_MISMATCH',name)
                return Expr('select',yes.type,(cond,yes,no),span=spx)
            raise SemanticError('CLANG_STATEMENT_UNSUPPORTED',str(k))
        env={rid:Expr('parameter',p.type,value=p.name) for rid,p in zip(ids,ps)}
        body=block(stmts,env)
        fn=FunctionIR(name,tuple(ps),ret,body,profile,sp,hashlib.sha256(data).hexdigest(),'clang_syntax_checked'); validate_ir(fn); result.append(fn)
    return result

# Ownership evidence is an independent subsystem, not a pointer-to-Box rewrite.
@dataclass(frozen=True)
class AllocationFacts:
    object_id: str
    allocator: str | None = None
    deallocator: str | None = None
    lifetime_proven: bool = False
    unique_owner_proven: bool = False
    shared_owners_proven: bool = False
    aliases_complete: bool = False
    escapes: bool | None = None
    mutable_aliases: bool | None = None
    thread_shared: bool | None = None
    synchronization_proven: bool = False
    identity_observable: bool | None = None
    ownership_edges_complete: bool = False
    destruction_order_proven: bool = False
    allocator_equivalence_proven: bool = False
    transfer_proven: bool = False

def analyze_ownership(objects, ownership_edges=()):
    """Consumes frontend-proved facts; never infers exclusivity from spelling.
    Edges represent strong ownership, not arbitrary pointers. Recommendations
    are candidates, never permission to emit native ownership code."""
    objects=list(objects); by={o.object_id:o for o in objects}
    if len(by)!=len(objects): raise SemanticError('DUPLICATE_OBJECT','duplicate allocation IDs')
    graph={k:set() for k in by}
    for a,b in ownership_edges:
        if a not in by or b not in by: raise SemanticError('OWNERSHIP_EDGE_UNKNOWN',f'{a}->{b}')
        graph[a].add(b)
    def cyclic(k):
        seen=set(); todo=list(graph[k])
        while todo:
            v=todo.pop()
            if v==k: return True
            if v not in seen: seen.add(v); todo.extend(graph[v]-seen)
        return False
    out=[]
    for k,o in sorted(by.items()):
        issues=[]; cycle=cyclic(k)
        for f in ('lifetime_proven','aliases_complete','ownership_edges_complete','destruction_order_proven','allocator_equivalence_proven','transfer_proven'):
            if getattr(o,f) is not True: issues.append(f)
        for f in ('escapes','mutable_aliases','thread_shared','identity_observable'):
            if type(getattr(o,f)) is not bool: issues.append(f+'_unknown')
        if o.unique_owner_proven==o.shared_owners_proven: issues.append('ownership_multiplicity_ambiguous')
        if not o.allocator or not o.deallocator: issues.append('allocator_family_unknown')
        if o.thread_shared and not o.synchronization_proven: issues.append('synchronization_unproven')
        if o.identity_observable: issues.append('identity_preservation_unproven')
        if o.escapes: issues.append('external_escape_requires_review')
        if cycle: issues.append('strong_ownership_cycle')
        if o.mutable_aliases: issues.append('mutable_aliasing_requires_runtime_semantics_review')
        candidate=None
        if not issues:
            candidate='Box' if o.unique_owner_proven and not o.thread_shared else 'Arc' if o.shared_owners_proven and o.thread_shared else 'Rc' if o.shared_owners_proven else None
            if candidate is None: issues.append('thread_transfer_requires_review')
        out.append({'object_id':k,'candidate':candidate,'cycle':cycle,'status':'OWNERSHIP_AMBIGUOUS: MANUAL_REVIEW_REQUIRED' if issues else 'CANDIDATE_ONLY','obligations':issues,'emission_authorized':False})
    return out

# Boundary sampling and native differential verification for explicitly trusted code.
def generate_cases(fn, *, count=64, seed=0):
    if type(count) is not int or not 1<=count<=10000: raise SemanticError('CASE_COUNT_INVALID',str(count))
    params=validate_ir(fn); rng=random.Random(seed); names=list(params); limits=[_interval(params[n].type,params[n].bounds) for n in names]
    base=[min(hi,max(lo,0)) for lo,hi in limits]; rows=[tuple(base)]
    for i,(lo,hi) in enumerate(limits):
        for v in dict.fromkeys(v for v in (lo,lo+1,-1,0,1,hi-1,hi) if lo<=v<=hi):
            row=base.copy(); row[i]=v; rows.append(tuple(row))
    rows.extend([tuple(lo for lo,hi in limits),tuple(hi for lo,hi in limits)])
    # deterministic independent random values, then dedup; count is upper bound
    rows.extend(tuple(rng.randint(lo,hi) for lo,hi in limits) for _ in range(count))
    return [dict(zip(names,row)) for row in list(dict.fromkeys(rows))[:count]]

def _jsonrun(r):
    return {**r,'stdout':r['stdout'].decode(errors='replace'),'stderr':r['stderr'].decode(errors='replace')}

def differential_verify(source_code, target_code, source: SemanticProfile, target: SemanticProfile, cases, *,
                        trusted=False, timeout=5, sanitize=True, fuzz=None):
    """Compile standalone programs and compare exit code/stdout/stderr exactly.
    Cases are stdin strings. Trusted source only; this is not a sandbox.
    No claim of proof or observation of uninstrumented undefined behavior."""
    if not trusted: raise SemanticError('TRUST_REQUIRED','native execution requires trusted code')
    cases=list(cases)
    if (not cases and fuzz is None) or any(not isinstance(s,str) for s in cases):
        raise SemanticError('CASES_INVALID','nonempty stdin strings required')
    if type(timeout) not in (int,float) or not 0<timeout<=120: raise SemanticError('TIMEOUT_INVALID',str(timeout))
    cert={'source_sha256':hashlib.sha256(source_code.encode()).hexdigest(),'target_sha256':hashlib.sha256(target_code.encode()).hexdigest(),'source_profile':source.describe(),'target_profile':target.describe(),'compiler_runs':{},'cases':[],'status':'NOT_VERIFIED','proof':False,'comparison':'exact stdout/stderr bytes and exit code; nonzero/timeout is inconclusive','limitations':['trusted code only; subprocess timeout is not isolation','sanitizers do not detect every undefined behavior','only supplied inputs and observables tested','ABI profile is caller-provided; cross-target verification not supported']}
    with tempfile.TemporaryDirectory(prefix='migration_verify_') as tmp:
        exes=[]
        for label,code,p in [('source',source_code,source),('target',target_code,target)]:
            probes = []
            suffix={'c':'.c','cpp':'.cpp','rust':'.rs'}[p.language]; f=Path(tmp)/(label+suffix); f.write_text(code,encoding='utf-8'); exe=Path(tmp)/(label+'.exe'); exes.append(str(exe))
            if p.language=='rust':
                if p.rust_overflow_checks is None or p.rust_panic is None: raise SemanticError('BUILD_PROFILE_REQUIRED','Rust effective overflow and panic config required')
                flags = ['--edition=2021', *_rust_codegen_flags(p)]
            else:
                flags=['-std=c17' if p.language=='c' else '-std=c++20','-Wall','-Wextra','-Werror']
                if p.signed_wrap: flags+=['-fwrapv']
                if sanitize: flags+=['-fsanitize=undefined','-fno-sanitize-recover=undefined']
            if p.language != 'rust':
                tool, probes = native_verification_tool(p.language, flags, timeout=max(20, timeout))
            else:
                tool = shutil.which('rustc')
            if tool is None:
                cert['status'] = 'TOOL_UNAVAILABLE'
                cert['compiler_runs'][label] = {'probes': probes, 'flags': flags}
                cert['certificate_digest'] = digest(cert)
                return cert
            if p.language!='rust':
                mrun=_run([tool,*flags,'-dM','-E','-x','c' if p.language=='c' else 'c++','-'],cwd=tmp,input_bytes=b'',timeout=timeout)
                macros=dict(re.findall(r'^#define (\w+) ([0-9]+)$',mrun['stdout'].decode(errors='replace'),re.M))
                expected={'__CHAR_BIT__':8,'__SIZEOF_INT__':4,'__SIZEOF_LONG__':8 if p.abi=='LP64' else 4,'__SIZEOF_POINTER__':4 if p.abi=='ILP32' else 8,'__SIZEOF_SHORT__':2,'__SIZEOF_LONG_LONG__':8}
                if mrun['returncode']!=0 or any(macros.get(k)!=str(v) for k,v in expected.items()):
                    cert['status']='ABI_MISMATCH'; cert['compiler_runs'][label]={'expected':expected,'observed':{k:macros.get(k) for k in expected}}; cert['certificate_digest']=digest(cert); return cert
            else:
                cfg=_run([tool,'--print','cfg'],timeout=timeout)
                if cfg['returncode'] != 0 or _rust_pointer_width(p) not in cfg['stdout'].decode(errors='replace').splitlines():
                    cert['status']='ABI_MISMATCH'; cert['certificate_digest']=digest(cert); return cert
            version=_run([tool,'--version'],timeout=timeout)
            r=_run([tool,*flags,str(f),'-o',str(exe)],cwd=tmp,timeout=max(20,timeout))
            cert['compiler_runs'][label]={'tool':tool,'version':version['stdout'].decode(errors='replace'),'flags':flags,'probes':probes,**_jsonrun(r)}
            if r['returncode']!=0: cert['status']='COMPILE_FAILED'; cert['certificate_digest']=digest(cert); return cert
        def evaluate_case(case):
            runs=[]
            for exe in exes:
                with tempfile.TemporaryDirectory(dir=tmp,prefix='case_') as cwd:
                    runs.append(_run([exe],cwd=cwd,input_bytes=case.encode(),timeout=timeout))
            a,b=runs
            good=all(r['returncode']==0 and not r['timeout'] for r in (a,b))
            match=good and a['stdout']==b['stdout'] and a['stderr']==b['stderr']
            return {'stdin':case,'status':'MATCH' if match else 'MISMATCH' if good else 'INCONCLUSIVE','source':_jsonrun(a),'target':_jsonrun(b),'source_stdout_sha256':hashlib.sha256(a['stdout']).hexdigest(),'target_stdout_sha256':hashlib.sha256(b['stdout']).hexdigest()}
        cert['cases'].extend(evaluate_case(case) for case in cases)
        if fuzz is not None:
            cert['fuzz'] = fuzz(evaluate_case)
        evidence = {case['status'] for case in cert['cases']}
        if fuzz is not None: evidence.add(cert['fuzz']['status'])
        cert['status']='MISMATCH' if 'MISMATCH' in evidence else 'INCONCLUSIVE' if evidence!={'MATCH'} else 'TESTED_EQUIVALENT'
    cert['certificate_digest']=digest(cert)
    return cert

def write_cargo_project(directory, functions, *, package='migrated', overflow_checks=True, panic='unwind'):
    """Generate new dependency-free library crate from verified scalar lowerings.
    No overwrite; refuses conditional fragments. Caller still must compile/test."""
    if not re.fullmatch(r'[a-z][a-z0-9_]*',package) or type(overflow_checks) is not bool or panic not in ('abort','unwind'):
        raise SemanticError('CARGO_CONFIG_INVALID',package)
    functions=list(functions)
    if not functions: raise SemanticError('EMPTY_PROJECT','no functions')
    profile=SemanticProfile('rust',rust_overflow_checks=overflow_checks,rust_panic=panic)
    if len({f.name for f in functions})!=len(functions): raise SemanticError('DUPLICATE_SYMBOL','duplicate function names')
    outputs=[lower_function(f,profile) for f in functions]
    from migration_io import json_bytes, write_new_directory

    directory=Path(directory)
    if directory.exists() or directory.is_symlink(): raise SemanticError('DESTINATION_EXISTS',str(directory))
    manifest=f'[package]\nname = "{package}"\nversion = "0.1.0"\nedition = "2021"\n\n'
    for mode in ('dev','release'):
        manifest+=f'[profile.{mode}]\noverflow-checks = {str(overflow_checks).lower()}\npanic = "{panic}"\n\n'
    lib='\n'.join(o['code'] for o in outputs)
    report={'status':'GENERATED_NOT_COMPILED','functions':outputs,'files':{'Cargo.toml':hashlib.sha256(manifest.encode()).hexdigest(),'src/lib.rs':hashlib.sha256(lib.encode()).hexdigest()}}
    write_new_directory(directory, {'Cargo.toml': manifest.encode('utf-8'), 'src/lib.rs': lib.encode('utf-8'),
                                    'migration-report.json': json_bytes(report)})
    return report

def verify_models(source, target, *, exhaustive_limit=10000, count=256, seed=0):
    """Compare two pure IR functions over the same declared domain. A mismatch is
    shrunk deterministically toward zero/boundaries. Model-only, never native proof.
    Exceptions/undefined behavior are inconclusive, even if their labels match.
    """
    import itertools, math
    a=validate_ir(source); b=validate_ir(target)
    if [(k,p.type,_interval(p.type,p.bounds)) for k,p in a.items()]!=[(k,p.type,_interval(p.type,p.bounds)) for k,p in b.items()] or source.returns!=target.returns:
        raise SemanticError('MODEL_SIGNATURE_MISMATCH','types, names and declared domains must match')
    if type(exhaustive_limit) is not int or not 0<=exhaustive_limit<=100000: raise SemanticError('LIMIT_INVALID',str(exhaustive_limit))
    if type(count) is not int or not 1<=count<=10000: raise SemanticError('CASE_COUNT_INVALID',str(count))
    # Exhaustive enumeration only for small finite domains; otherwise sample.
    # An error in either model makes that observation inconclusive.
    names=list(a); limits={k:_interval(p.type,p.bounds) for k,p in a.items()}; size=math.prod(hi-lo+1 for lo,hi in limits.values())
    exhaustive=size<=exhaustive_limit
    rows=(dict(zip(names,v)) for v in itertools.product(*(range(lo,hi+1) for lo,hi in limits.values()))) if exhaustive else iter(generate_cases(source,count=count,seed=seed))
    def observation(fn,row):
        try: return {'value':evaluate(fn,row)}
        except SemanticError as e: return {'error':e.code}
    def compare(row):
        x,y=observation(source,row),observation(target,row)
        status='INCONCLUSIVE' if 'error' in x or 'error' in y else 'MATCH' if x==y else 'MISMATCH'
        return {'input':dict(row),'source':x,'target':y,'status':status}
    def shrink(row):
        row=dict(row); attempts=0
        for _ in range(4):
            changed=False
            for k in names:
                lo,hi=limits[k]; v=row[k]; anchor=max(lo,min(hi,0)); options=[anchor,max(lo,min(hi,-1)),max(lo,min(hi,1)),lo,hi]
                mid=v
                while mid!=anchor and len(options)<140:
                    mid=anchor+(mid-anchor)//2 if mid>anchor else anchor-((anchor-mid)//2)
                    options.append(mid)
                for c in sorted(set(options),key=lambda n:(abs(n-anchor),n)):
                    if abs(c-anchor)>=abs(v-anchor): continue
                    candidate={**row,k:c}; attempts+=1
                    if compare(candidate)['status']=='MISMATCH': row=candidate;changed=True;break
            if not changed: break
        return compare(row),attempts
    stats={'MATCH':0,'MISMATCH':0,'INCONCLUSIVE':0}; witness=None; attempts=0
    for row in rows:
        result=compare(row); stats[result['status']]+=1
        if result['status']=='MISMATCH': witness,attempts=shrink(row); break
    status='MISMATCH' if witness else 'INCONCLUSIVE' if stats['INCONCLUSIVE'] else 'EXHAUSTIVE_MODEL_MATCH' if exhaustive else 'SAMPLED_MODEL_MATCH'
    report={'status':status,'domain_size':size,'exhaustive_requested':exhaustive,'exhaustive_completed':exhaustive and sum(stats.values())==size,'counts':stats,'counterexample':witness,'shrink_attempts':attempts,'native_proof':False,'source_ir_digest':digest(asdict(source)),'target_ir_digest':digest(asdict(target))}
    report['certificate_digest']=digest(report); return report
