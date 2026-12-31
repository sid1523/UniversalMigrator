"""Fixed-width scalar IR, validation and reference evaluation."""
from __future__ import annotations

import hashlib
import json
import re
from ctypes import c_long, c_void_p, sizeof
from dataclasses import dataclass
from dataclasses import fields as dc_fields
from enum import Enum
from functools import lru_cache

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


_INT_META = {
    (w, s): (
        -(1 << (w - 1)) if s else 0,
        (1 << (w - int(s))) - 1,
        ('i' if s else 'u') + str(w),
    )
    for w in (8, 16, 32, 64, 128)
    for s in (False, True)
}


@dataclass(frozen=True, slots=True)
class IntegerType:
    width: int
    signed: bool
    def __post_init__(self):
        if type(self.width) is not int or self.width not in (8,16,32,64,128) or type(self.signed) is not bool:
            raise SemanticError('TYPE_UNSUPPORTED', repr(self))
    @property
    def lo(self): return _INT_META[(self.width, self.signed)][0]
    @property
    def hi(self): return _INT_META[(self.width, self.signed)][1]
    @property
    def id(self): return _INT_META[(self.width, self.signed)][2]


def host_abi() -> str:
    """Name the integer model of this machine's C compiler."""
    return 'ILP32' if sizeof(c_void_p) == 4 else 'LP64' if sizeof(c_long) == 8 else 'LLP64'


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
        lang = self.language
        return {
            'language': lang,
            'abi': self.abi,
            'signed_wrap': self.signed_wrap,
            'rust_overflow_checks': self.rust_overflow_checks,
            'rust_panic': self.rust_panic,
            'evaluation_order': 'left_to_right_operands' if lang == 'rust' else 'operator_specific_unspecified_or_sequenced',
            'integer_promotions': 'none' if lang == 'rust' else 'frontend_resolved',
            'floating_point': 'requires_target_fp_environment',
            'identity': 'requires_object_model',
            'nullability': 'type_and_flow_dependent',
            'exceptions': 'panic' if lang == 'rust' else 'unwind' if lang == 'cpp' else 'status_or_nonlocal_jump',
            'ownership': 'borrow_and_move' if lang == 'rust' else 'object_lifetime_and_raii' if lang == 'cpp' else 'manual',
            'concurrency': 'requires_memory_model_and_atomic_ordering_proof',
        }


@dataclass(frozen=True, slots=True)
class IntegerSemantics:
    type: IntegerType
    overflow: OverflowMode
    division: DivisionMode = DivisionMode.TRUNCATE
    invalid_division: str = 'undefined'


@dataclass(frozen=True, slots=True)
class Span:
    file: str
    start: int
    end: int
    def __post_init__(self):
        if not self.file or type(self.start) is not int or type(self.end) is not int or not 0 <= self.start <= self.end:
            raise SemanticError('SPAN_INVALID', repr(self))


@dataclass(frozen=True, slots=True)
class Expr:
    """Pure, typed expression; C integer promotions must already be explicit."""
    kind: str
    type: IntegerType
    args: tuple[Expr,...] = ()
    value: int | str | None = None
    span: Span | None = None
    semantics: IntegerSemantics | None = None


@dataclass(frozen=True, slots=True)
class Extension:
    """Losslessly carried non-core semantic payload; lowering is fail-closed."""
    dialect: str
    construct: str
    payload: str
    span: Span | None = None
    effects: tuple[str,...] = ()


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    type: IntegerType
    bounds: tuple[int,int] | None = None


@dataclass(frozen=True, slots=True)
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
_I32 = IntegerType(32, True)
_PROVENANCE_KEYS = frozenset(('span', 'source_digest', 'source_validation', 'library_rules'))
_DC_FIELDS_CACHE: dict[type, tuple[str, ...]] = {}


_RESERVED = set('as async await break case char class const continue crate default do double else enum extern false float fn for goto if impl in int let long loop match mod move mut namespace new null nullptr operator private protected pub ref return self Self short signed sizeof static struct super switch template trait true try type typedef union unsafe unsigned use virtual void volatile where while yield alignas alignof auto bool catch concept constexpr consteval constinit co_await co_return co_yield decltype delete explicit export friend inline mutable noexcept register requires restrict static_assert thread_local typename using wchar_t abstract become box final macro override priv typeof unsized virtual _Alignas _Alignof _Atomic _Bool _Complex _Generic _Noreturn _Static_assert _Thread_local'.split())


_RESERVED_EXTRA = frozenset({
    'std', 'main', 'int8_t', 'int16_t', 'int32_t', 'int64_t',
    'uint8_t', 'uint16_t', 'uint32_t', 'uint64_t',
    'INT8_MIN', 'INT16_MIN', 'INT32_MIN', 'INT64_MIN',
    'UINT8_MAX', 'UINT16_MAX', 'UINT32_MAX', 'UINT64_MAX',
})
_IDENT_RE = re.compile(r'[A-Za-z][A-Za-z0-9_]*')
_C_STDINT_RE = re.compile(
    r'(?:u?int(?:_least|_fast)?(?:8|16|32|64)_t|u?intptr_t|u?intmax_t|'
    r'(?:U?INT|UINTPTR|INTPTR|UINTMAX|INTMAX|PTRDIFF|SIZE|SIG_ATOMIC|WCHAR|WINT)[A-Z0-9_]*(?:_MIN|_MAX|_C))'
)
_RUST_PRIM_RE = re.compile(r'[iu](?:8|16|32|64|128|size)|f(?:32|64)')


@lru_cache(maxsize=4096)
def _check_ident_cached(s: str) -> bool:
    return not (
        not _IDENT_RE.fullmatch(s)
        or s.startswith('mig3_')
        or s in _RESERVED
        or s in _RESERVED_EXTRA
        or _C_STDINT_RE.fullmatch(s)
        or _RUST_PRIM_RE.fullmatch(s)
    )


def ident(s):
    if not isinstance(s, str) or not _check_ident_cached(s):
        raise SemanticError('IDENTIFIER_REQUIRES_RENAME', repr(s))
    return s


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def _ir_to_dict(value, *, strip_provenance=False):
    cls = type(value)
    if cls is IntegerType:
        return {'width': value.width, 'signed': value.signed}
    if cls is Expr:
        sem = value.semantics
        out = {
            'kind': value.kind,
            'type': {'width': value.type.width, 'signed': value.type.signed},
            'args': [_ir_to_dict(a, strip_provenance=strip_provenance) for a in value.args],
            'value': value.value,
            'semantics': (
                {
                    'type': {'width': sem.type.width, 'signed': sem.type.signed},
                    'overflow': sem.overflow,
                    'division': sem.division,
                    'invalid_division': sem.invalid_division,
                }
                if sem is not None
                else None
            ),
        }
        if not strip_provenance:
            sp = value.span
            out['span'] = {'file': sp.file, 'start': sp.start, 'end': sp.end} if sp is not None else None
        return out
    if cls is Parameter:
        return {
            'name': value.name,
            'type': {'width': value.type.width, 'signed': value.type.signed},
            'bounds': value.bounds,
        }
    if cls is SemanticProfile:
        return {
            'language': value.language,
            'abi': value.abi,
            'signed_wrap': value.signed_wrap,
            'rust_overflow_checks': value.rust_overflow_checks,
            'rust_panic': value.rust_panic,
        }
    if cls is Span:
        return {'file': value.file, 'start': value.start, 'end': value.end}
    if cls is IntegerSemantics:
        return {
            'type': {'width': value.type.width, 'signed': value.type.signed},
            'overflow': value.overflow,
            'division': value.division,
            'invalid_division': value.invalid_division,
        }
    if cls is FunctionIR:
        out = {
            'name': value.name,
            'parameters': [_ir_to_dict(p, strip_provenance=strip_provenance) for p in value.parameters],
            'returns': {'width': value.returns.width, 'signed': value.returns.signed},
            'body': _ir_to_dict(value.body, strip_provenance=strip_provenance),
            'source': _ir_to_dict(value.source, strip_provenance=strip_provenance),
        }
        if not strip_provenance:
            sp = value.span
            out['span'] = {'file': sp.file, 'start': sp.start, 'end': sp.end} if sp is not None else None
            out['source_digest'] = value.source_digest
            out['source_validation'] = value.source_validation
        return out
    if cls is Extension:
        out = {
            'dialect': value.dialect,
            'construct': value.construct,
            'payload': value.payload,
            'effects': value.effects,
        }
        if not strip_provenance:
            sp = value.span
            out['span'] = {'file': sp.file, 'start': sp.start, 'end': sp.end} if sp is not None else None
        return out
    if cls is list or cls is tuple:
        return [_ir_to_dict(item, strip_provenance=strip_provenance) for item in value]
    if cls is dict:
        if strip_provenance:
            return {
                k: _ir_to_dict(v, strip_provenance=True)
                for k, v in value.items()
                if k not in _PROVENANCE_KEYS
            }
        return {k: _ir_to_dict(v, strip_provenance=False) for k, v in value.items()}
    if hasattr(cls, '__dataclass_fields__'):
        names = _DC_FIELDS_CACHE.get(cls)
        if names is None:
            names = tuple(f.name for f in dc_fields(cls))
            _DC_FIELDS_CACHE[cls] = names
        if strip_provenance:
            return {
                name: _ir_to_dict(getattr(value, name), strip_provenance=True)
                for name in names
                if name not in _PROVENANCE_KEYS
            }
        return {name: _ir_to_dict(getattr(value, name), strip_provenance=False) for name in names}
    return value


def semantic_digest(ir):
    return digest({'schema': 'semantic-ir-v1', 'ir': _ir_to_dict(ir, strip_provenance=True)})


def provenance_digest(ir, transformations, *, context=()):
    return digest({'schema': 'provenance-v1', 'ir': _ir_to_dict(ir, strip_provenance=False),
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
        if len(e.args)!=2 or e.args[0].type!=e.args[1].type or t not in (BOOL,_I32) or e.value is not None or e.semantics is not None: raise SemanticError('COMPARISON_INVALID',repr(e))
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
    return _evaluate_validated(fn, inputs, validate_ir(fn))


def _evaluate_validated(fn, inputs, params):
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
