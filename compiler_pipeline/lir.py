"""Unified Native/Managed Low-Level IR (umig-lir-v1).

Provides a single canonical, JSON-serializable, SSA/CFG representation bridging
native scalar MIR (v1/v2), managed scalar ASTs, ownership CFGs, and portable
UIR modules. Every semantic variant (overflow, division, shifts, nullability,
bounds checks, aliasing, ownership, memory region, and exception model) is
carried explicitly — never inferred implicitly from target syntax.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import compiler_pipeline.native.semantic_core as core
from universal_migrator.graph import dominator_tree

LIR_SCHEMA = 'umig-lir-v1'
LIR_VERSION = 1

SCALAR_KINDS = frozenset((
    'i8', 'i16', 'i32', 'i64', 'i128',
    'u8', 'u16', 'u32', 'u64', 'u128',
    'f32', 'f64', 'bool', 'char', 'str', 'bytes', 'void', 'any',
))
INT_KINDS = frozenset((
    'i8', 'i16', 'i32', 'i64', 'i128',
    'u8', 'u16', 'u32', 'u64', 'u128',
))
SIGNED_INT_KINDS = frozenset(('i8', 'i16', 'i32', 'i64', 'i128'))
CONTAINER_KINDS = frozenset(('list', 'dict', 'tuple', 'opt', 'struct', 'enum'))
HANDLE_KINDS = frozenset(('ptr', 'ref'))
REGIONS = frozenset(('stack', 'heap', 'gc_heap', 'arena', 'static', 'managed_cell', 'external'))
OWNERSHIP_MODES = frozenset(('raw', 'unique', 'shared', 'gc_shared', 'borrowed_shared', 'borrowed_mut', 'value'))
MUTABILITY = frozenset(('const', 'mut'))
RUNTIME_MODELS = frozenset(('native', 'managed'))
OVERFLOW_MODES = frozenset(('undefined', 'wrapping', 'checked', 'saturating', 'trap'))
UNSIGNED_OVERFLOW_MODES = frozenset(('wrapping', 'checked', 'saturating'))
DIVISION_MODES = frozenset(('truncate_toward_zero', 'floor'))
INVALID_DIVISION_MODES = frozenset(('undefined', 'panic', 'exception', 'trap'))
SHIFT_MODES = frozenset(('ub_overshift', 'masked', 'checked_panic', 'checked_exception'))
NULL_DEREF_MODES = frozenset(('undefined', 'exception', 'panic', 'nonnull_typed'))
BOUNDS_CHECK_MODES = frozenset(('unchecked_ub', 'panic', 'exception', 'negative_wrap_then_exception'))
MEMORY_MGMT_MODES = frozenset(('manual', 'raii', 'ownership_borrow', 'gc'))
ALIASING_MODES = frozenset(('unrestricted_raw', 'strict_aliasing', 'xor_mutability', 'shared_gc_refs'))
EVAL_ORDER_MODES = frozenset(('left_to_right', 'unspecified'))
EXCEPTION_MODELS = frozenset(('none', 'status', 'panic', 'unwind', 'managed_exception'))
CONTAINER_MUTATIONS = frozenset((
    'push', 'pop', 'set', 'clear', 'extend', 'sort', 'reverse', 'dict_set', 'dict_del',
))
TERMINATOR_KINDS = frozenset(('jump', 'branch', 'return', 'throw', 'unreachable'))
VALID_EFFECTS = frozenset((
    'pure', 'local_scalar', 'memory_read', 'memory_write', 'allocation',
    'deallocation', 'ownership_transfer', 'borrow', 'mutation', 'io',
    'may_trap', 'may_throw', 'escape', 'unknown',
))

INSTRUCTION_OPS = frozenset((
    'const', 'copy', 'unary', 'binop', 'cmp', 'cast', 'select', 'call', 'intrinsic',
    'alloc', 'addr_of', 'borrow', 'end_borrow', 'move', 'clone',
    'field_ptr', 'index_ptr', 'load', 'store', 'mutate_container',
    'free', 'drop', 'null_check', 'bounds_check', 'overflow_check',
    'assume_nonnull', 'assume_null', 'escape', 'print',
))

_INT_BITS = {k: int(k[1:]) for k in INT_KINDS}
_INT_BOUNDS = {
    k: (
        (-(1 << (_INT_BITS[k] - 1)), (1 << (_INT_BITS[k] - 1)) - 1)
        if k in SIGNED_INT_KINDS
        else (0, (1 << _INT_BITS[k]) - 1)
    )
    for k in INT_KINDS
}

_REQUIRED_CONTRACT_KEYS = frozenset((
    'language', 'runtime_model', 'abi',
    'signed_overflow', 'unsigned_overflow', 'division_mode', 'invalid_division',
    'shift_semantics', 'null_deref', 'bounds_check',
    'memory_management', 'aliasing_model', 'evaluation_order', 'exception_model',
))

_CMP_ALIASES = {
    '==': 'eq', '!=': 'ne', '<': 'lt', '<=': 'le', '>': 'gt', '>=': 'ge',
    'eq': 'eq', 'ne': 'ne', 'lt': 'lt', 'le': 'le', 'gt': 'gt', 'ge': 'ge',
}
_BINOP_ALIASES = {
    '+': 'add', '-': 'sub', '*': 'mul', '/': 'div', '//': 'fdiv', '%': 'rem',
    '**': 'pow', '&': 'and', '|': 'or', '^': 'xor',
    '<<': 'shl', '>>': 'shr', '>>>': 'ushr',
    '&&': 'land', '||': 'lor', 'and': 'and', 'or': 'or',
    'add': 'add', 'sub': 'sub', 'mul': 'mul', 'div': 'div', 'fdiv': 'fdiv',
    'rem': 'rem', 'pow': 'pow', 'xor': 'xor', 'shl': 'shl', 'shr': 'shr',
    'ushr': 'ushr', 'land': 'land', 'lor': 'lor', 'in': 'in', 'not_in': 'not_in',
}


def int_bounds(kind: str) -> tuple[int, int]:
    """Return inclusive (lo, hi) integer bounds for an integer LIR scalar kind."""
    if kind not in _INT_BOUNDS:
        raise core.SemanticError('LIR_INVALID', f'not an integer kind: {kind!r}')
    return _INT_BOUNDS[kind]


def int_width(kind: str) -> int:
    if kind not in _INT_BITS:
        raise core.SemanticError('LIR_INVALID', f'not an integer kind: {kind!r}')
    return _INT_BITS[kind]


def is_signed_int(kind: str) -> bool:
    return kind in SIGNED_INT_KINDS


def is_int_kind(kind: str) -> bool:
    return kind in INT_KINDS


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

def scalar_type(kind: str) -> dict[str, Any]:
    if kind not in SCALAR_KINDS:
        raise core.SemanticError('LIR_INVALID', f'unknown scalar type: {kind!r}')
    return {'kind': kind}


def _handle_type(
    kind: str,
    elem: dict[str, Any],
    *,
    region: str,
    mutability: str,
    nullable: bool,
    ownership: str,
) -> dict[str, Any]:
    _validate_type(elem)
    if region not in REGIONS:
        raise core.SemanticError('LIR_INVALID', f'invalid region: {region!r}')
    if mutability not in MUTABILITY:
        raise core.SemanticError('LIR_INVALID', f'invalid mutability: {mutability!r}')
    if ownership not in OWNERSHIP_MODES:
        raise core.SemanticError('LIR_INVALID', f'invalid ownership mode: {ownership!r}')
    if type(nullable) is not bool:
        raise core.SemanticError('LIR_INVALID', 'nullable must be bool')
    return {
        'kind': kind,
        'elem': deepcopy(elem),
        'region': region,
        'mutability': mutability,
        'nullable': nullable,
        'ownership': ownership,
    }


def ptr_type(
    elem: dict[str, Any],
    *,
    region: str = 'heap',
    mutability: str = 'mut',
    nullable: bool = True,
    ownership: str = 'raw',
) -> dict[str, Any]:
    return _handle_type('ptr', elem, region=region, mutability=mutability, nullable=nullable, ownership=ownership)


def ref_type(
    elem: dict[str, Any],
    *,
    region: str = 'gc_heap',
    mutability: str = 'mut',
    nullable: bool = True,
    ownership: str = 'gc_shared',
) -> dict[str, Any]:
    return _handle_type('ref', elem, region=region, mutability=mutability, nullable=nullable, ownership=ownership)


def container_type(kind: str, params: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (), name: str = '') -> dict[str, Any]:
    if kind not in CONTAINER_KINDS:
        raise core.SemanticError('LIR_INVALID', f'unknown container kind: {kind!r}')
    validated_params = [deepcopy(_validate_type(p)) for p in params]
    spec: dict[str, Any] = {'kind': kind}
    if validated_params:
        spec['params'] = validated_params
    if name:
        spec['name'] = str(name)
    return spec


@dataclass(frozen=True, slots=True)
class LIRType:
    """Typed wrapper around canonical JSON-serializable LIR type dicts."""
    kind: str
    params: tuple[LIRType, ...] = ()
    name: str = ''
    elem: LIRType | None = None
    region: str = ''
    mutability: str = ''
    nullable: bool = False
    ownership: str = ''

    def to_dict(self) -> dict[str, Any]:
        if self.kind in HANDLE_KINDS:
            if self.elem is None:
                raise core.SemanticError('LIR_INVALID', f'{self.kind} requires elem')
            return {
                'kind': self.kind,
                'elem': self.elem.to_dict(),
                'region': self.region or ('heap' if self.kind == 'ptr' else 'gc_heap'),
                'mutability': self.mutability or 'mut',
                'nullable': bool(self.nullable),
                'ownership': self.ownership or ('raw' if self.kind == 'ptr' else 'gc_shared'),
            }
        spec: dict[str, Any] = {'kind': self.kind}
        if self.params:
            spec['params'] = [p.to_dict() for p in self.params]
        if self.name:
            spec['name'] = self.name
        return spec

    @property
    def is_handle(self) -> bool:
        return self.kind in HANDLE_KINDS

    @property
    def is_int(self) -> bool:
        return self.kind in INT_KINDS


def parse_lir_type(spec: dict[str, Any]) -> LIRType:
    _validate_type(spec)
    kind = spec['kind']
    if kind in HANDLE_KINDS:
        return LIRType(
            kind=kind,
            elem=parse_lir_type(spec['elem']),
            region=spec['region'],
            mutability=spec['mutability'],
            nullable=spec['nullable'],
            ownership=spec['ownership'],
        )
    return LIRType(
        kind=kind,
        params=tuple(parse_lir_type(p) for p in spec.get('params', ())),
        name=spec.get('name', ''),
    )


def _validate_type(spec: Any) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise core.SemanticError('LIR_INVALID', f'type must be dict, got {type(spec).__name__}')
    kind = spec.get('kind')
    if kind in SCALAR_KINDS:
        return spec
    if kind in HANDLE_KINDS:
        if 'elem' not in spec:
            raise core.SemanticError('LIR_INVALID', f'{kind} type missing elem')
        _validate_type(spec['elem'])
        if spec.get('region') not in REGIONS:
            raise core.SemanticError('LIR_INVALID', f'invalid region: {spec.get("region")!r}')
        if spec.get('mutability') not in MUTABILITY:
            raise core.SemanticError('LIR_INVALID', f'invalid mutability: {spec.get("mutability")!r}')
        if type(spec.get('nullable')) is not bool:
            raise core.SemanticError('LIR_INVALID', 'handle nullable must be bool')
        if spec.get('ownership') not in OWNERSHIP_MODES:
            raise core.SemanticError('LIR_INVALID', f'invalid ownership: {spec.get("ownership")!r}')
        return spec
    if kind in CONTAINER_KINDS:
        params = spec.get('params', [])
        if not isinstance(params, list):
            raise core.SemanticError('LIR_INVALID', f'{kind} params must be list')
        for p in params:
            _validate_type(p)
        if 'name' in spec and not isinstance(spec['name'], str):
            raise core.SemanticError('LIR_INVALID', f'{kind} name must be str')
        return spec
    raise core.SemanticError('LIR_INVALID', f'unknown type kind: {kind!r}')


def is_handle_type(spec: dict[str, Any]) -> bool:
    return isinstance(spec, dict) and spec.get('kind') in HANDLE_KINDS


def is_container_type(spec: dict[str, Any]) -> bool:
    return isinstance(spec, dict) and spec.get('kind') in CONTAINER_KINDS


def is_reference_like_type(spec: dict[str, Any]) -> bool:
    return is_handle_type(spec) or (
        isinstance(spec, dict) and spec.get('kind') in ('list', 'dict', 'struct')
    )


def format_type(spec: dict[str, Any]) -> str:
    kind = spec['kind']
    if kind in HANDLE_KINDS:
        null_tag = '?' if spec['nullable'] else '!'
        return f"{kind}{null_tag}<{format_type(spec['elem'])}; {spec['region']}, {spec['mutability']}, {spec['ownership']}>"
    if kind in ('struct', 'enum') and spec.get('name'):
        return f"{kind}:{spec['name']}"
    params = spec.get('params')
    if params:
        return f"{kind}[{', '.join(format_type(p) for p in params)}]"
    return kind


# ---------------------------------------------------------------------------
# Semantic contracts
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SemanticContract:
    language: str
    runtime_model: str
    abi: str
    signed_overflow: str
    unsigned_overflow: str
    division_mode: str
    invalid_division: str
    shift_semantics: str
    null_deref: str
    bounds_check: str
    memory_management: str
    aliasing_model: str
    evaluation_order: str
    exception_model: str

    def to_dict(self) -> dict[str, str]:
        return {
            'language': self.language,
            'runtime_model': self.runtime_model,
            'abi': self.abi,
            'signed_overflow': self.signed_overflow,
            'unsigned_overflow': self.unsigned_overflow,
            'division_mode': self.division_mode,
            'invalid_division': self.invalid_division,
            'shift_semantics': self.shift_semantics,
            'null_deref': self.null_deref,
            'bounds_check': self.bounds_check,
            'memory_management': self.memory_management,
            'aliasing_model': self.aliasing_model,
            'evaluation_order': self.evaluation_order,
            'exception_model': self.exception_model,
        }


def validate_contract(contract: Any) -> dict[str, str]:
    if isinstance(contract, SemanticContract):
        contract = contract.to_dict()
    if not isinstance(contract, dict) or not (_REQUIRED_CONTRACT_KEYS <= contract.keys()):
        missing = sorted(_REQUIRED_CONTRACT_KEYS - (contract.keys() if isinstance(contract, dict) else set()))
        raise core.SemanticError('LIR_INVALID', f'contract missing keys: {missing}')
    checks = (
        ('runtime_model', RUNTIME_MODELS),
        ('signed_overflow', OVERFLOW_MODES),
        ('unsigned_overflow', UNSIGNED_OVERFLOW_MODES),
        ('division_mode', DIVISION_MODES),
        ('invalid_division', INVALID_DIVISION_MODES),
        ('shift_semantics', SHIFT_MODES),
        ('null_deref', NULL_DEREF_MODES),
        ('bounds_check', BOUNDS_CHECK_MODES),
        ('memory_management', MEMORY_MGMT_MODES),
        ('aliasing_model', ALIASING_MODES),
        ('evaluation_order', EVAL_ORDER_MODES),
        ('exception_model', EXCEPTION_MODELS),
    )
    if not isinstance(contract['language'], str) or not contract['language']:
        raise core.SemanticError('LIR_INVALID', 'contract language must be non-empty string')
    if contract['abi'] not in ('LP64', 'LLP64', 'ILP32', 'managed'):
        raise core.SemanticError('LIR_INVALID', f'invalid ABI: {contract["abi"]!r}')
    for key, allowed in checks:
        if contract[key] not in allowed:
            raise core.SemanticError('LIR_INVALID', f'invalid contract {key}: {contract[key]!r}')
    return {k: contract[k] for k in sorted(_REQUIRED_CONTRACT_KEYS)}


_LANGUAGE_CONTRACTS: dict[str, dict[str, str]] = {
    'c': {
        'language': 'c', 'runtime_model': 'native', 'abi': 'LP64',
        'signed_overflow': 'undefined', 'unsigned_overflow': 'wrapping',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'undefined',
        'shift_semantics': 'ub_overshift', 'null_deref': 'undefined',
        'bounds_check': 'unchecked_ub', 'memory_management': 'manual',
        'aliasing_model': 'strict_aliasing', 'evaluation_order': 'unspecified',
        'exception_model': 'status',
    },
    'cpp': {
        'language': 'cpp', 'runtime_model': 'native', 'abi': 'LP64',
        'signed_overflow': 'undefined', 'unsigned_overflow': 'wrapping',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'undefined',
        'shift_semantics': 'ub_overshift', 'null_deref': 'undefined',
        'bounds_check': 'unchecked_ub', 'memory_management': 'raii',
        'aliasing_model': 'strict_aliasing', 'evaluation_order': 'unspecified',
        'exception_model': 'unwind',
    },
    'rust': {
        'language': 'rust', 'runtime_model': 'native', 'abi': 'LP64',
        'signed_overflow': 'checked', 'unsigned_overflow': 'checked',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'panic',
        'shift_semantics': 'checked_panic', 'null_deref': 'nonnull_typed',
        'bounds_check': 'panic', 'memory_management': 'ownership_borrow',
        'aliasing_model': 'xor_mutability', 'evaluation_order': 'left_to_right',
        'exception_model': 'panic',
    },
    'python': {
        'language': 'python', 'runtime_model': 'managed', 'abi': 'managed',
        'signed_overflow': 'checked', 'unsigned_overflow': 'checked',
        'division_mode': 'floor', 'invalid_division': 'exception',
        'shift_semantics': 'checked_exception', 'null_deref': 'exception',
        'bounds_check': 'negative_wrap_then_exception', 'memory_management': 'gc',
        'aliasing_model': 'shared_gc_refs', 'evaluation_order': 'left_to_right',
        'exception_model': 'managed_exception',
    },
    'java': {
        'language': 'java', 'runtime_model': 'managed', 'abi': 'managed',
        'signed_overflow': 'wrapping', 'unsigned_overflow': 'wrapping',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'exception',
        'shift_semantics': 'masked', 'null_deref': 'exception',
        'bounds_check': 'exception', 'memory_management': 'gc',
        'aliasing_model': 'shared_gc_refs', 'evaluation_order': 'left_to_right',
        'exception_model': 'managed_exception',
    },
    'csharp': {
        'language': 'csharp', 'runtime_model': 'managed', 'abi': 'managed',
        'signed_overflow': 'wrapping', 'unsigned_overflow': 'wrapping',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'exception',
        'shift_semantics': 'masked', 'null_deref': 'exception',
        'bounds_check': 'exception', 'memory_management': 'gc',
        'aliasing_model': 'shared_gc_refs', 'evaluation_order': 'left_to_right',
        'exception_model': 'managed_exception',
    },
    'javascript': {
        'language': 'javascript', 'runtime_model': 'managed', 'abi': 'managed',
        'signed_overflow': 'checked', 'unsigned_overflow': 'checked',
        'division_mode': 'truncate_toward_zero', 'invalid_division': 'exception',
        'shift_semantics': 'masked', 'null_deref': 'exception',
        'bounds_check': 'negative_wrap_then_exception', 'memory_management': 'gc',
        'aliasing_model': 'shared_gc_refs', 'evaluation_order': 'left_to_right',
        'exception_model': 'managed_exception',
    },
}
_LANGUAGE_CONTRACTS['typescript'] = {**_LANGUAGE_CONTRACTS['javascript'], 'language': 'typescript'}


def contract_for_language(
    language: str,
    *,
    abi: str | None = None,
    signed_wrap: bool = False,
    rust_overflow_checks: bool | None = None,
    rust_panic: str | None = None,
) -> dict[str, str]:
    lang = language.lower()
    base = _LANGUAGE_CONTRACTS.get(lang)
    if base is None:
        raise core.SemanticError('LIR_INVALID', f'unsupported language for contract: {language!r}')
    contract = dict(base)
    if abi is not None:
        contract['abi'] = abi
    if lang in ('c', 'cpp') and signed_wrap:
        contract['signed_overflow'] = 'wrapping'
    elif lang == 'rust':
        checked = True if rust_overflow_checks is None else bool(rust_overflow_checks)
        contract['signed_overflow'] = 'checked' if checked else 'wrapping'
        contract['unsigned_overflow'] = 'checked' if checked else 'wrapping'
        contract['shift_semantics'] = 'checked_panic' if checked else 'masked'
    return SemanticContract(**contract).to_dict()


def contract_from_scalar_profile(profile_dict: dict[str, Any]) -> dict[str, str]:
    lang = profile_dict['language']
    return contract_for_language(
        lang,
        abi=profile_dict.get('abi'),
        signed_wrap=bool(profile_dict.get('signed_wrap', False)),
        rust_overflow_checks=profile_dict.get('rust_overflow_checks'),
        rust_panic=profile_dict.get('rust_panic'),
    )


# ---------------------------------------------------------------------------
# Builders, Digest & Validator
# ---------------------------------------------------------------------------

def make_inst(
    inst_id: str | None,
    op: str,
    typ: dict[str, Any],
    args: list[str] | tuple[str, ...] = (),
    attrs: dict[str, Any] | None = None,
    effects: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    if op not in INSTRUCTION_OPS:
        raise core.SemanticError('LIR_INVALID', f'unknown instruction op: {op!r}')
    eff = sorted(set(effects if effects is not None else _default_effects(op, attrs or {})))
    return {
        'id': inst_id,
        'op': op,
        'type': deepcopy(typ),
        'args': list(args),
        'attrs': deepcopy(attrs or {}),
        'effects': eff,
    }


def _default_effects(op: str, attrs: dict[str, Any]) -> tuple[str, ...]:
    if op in ('const', 'copy', 'unary', 'cmp', 'select', 'assume_nonnull', 'assume_null'):
        return ('pure',)
    if op == 'binop':
        operator = attrs.get('operator', '')
        if operator in ('div', 'fdiv', 'rem', 'shl', 'shr', 'ushr'):
            return ('may_trap',)
        if operator in ('add', 'sub', 'mul') and attrs.get('overflow') in ('checked', 'trap', 'undefined'):
            return ('may_trap',)
        return ('pure',)
    if op == 'cast':
        return ('may_trap',) if attrs.get('checked') else ('pure',)
    if op == 'call':
        return ('unknown', 'may_throw') if attrs.get('external') else ('local_scalar',)
    if op == 'intrinsic':
        name = attrs.get('name', '')
        if name in ('fdiv', 'fmod_py', 'str_to_int', 'str_to_float', 'bytes_get', 'list_get'):
            return ('may_trap',)
        if name in ('list_push', 'list_pop', 'list_set', 'list_clear', 'list_extend', 'list_sort', 'list_reverse', 'dict_set', 'dict_del'):
            return ('memory_write', 'mutation')
        if name in ('file_read', 'file_write', 'file_exists', 'file_size', 'stdin_read', 'cli_exit', 'error_set', 'error_is', 'error_kind', 'error_text', 'error_clear', 'error_stop'):
            return ('io',)
        return ('pure',)
    if op == 'alloc':
        return ('allocation', 'may_trap') if attrs.get('fallible') else ('allocation',)
    if op in ('addr_of', 'field_ptr', 'index_ptr'):
        return ('borrow',) if op == 'addr_of' else ('pure',)
    if op in ('borrow', 'end_borrow'):
        return ('borrow',)
    if op == 'move':
        return ('ownership_transfer',)
    if op == 'clone':
        return ('allocation', 'memory_read') if attrs.get('deep') else ('pure',)
    if op == 'load':
        eff = ['memory_read']
        if attrs.get('null_checked') or attrs.get('bounds_checked'):
            eff.append('may_trap')
        return tuple(eff)
    if op == 'store':
        eff = ['memory_write', 'mutation']
        if attrs.get('null_checked') or attrs.get('bounds_checked'):
            eff.append('may_trap')
        return tuple(eff)
    if op == 'mutate_container':
        eff = ['memory_write', 'mutation']
        if attrs.get('bounds_checked'):
            eff.append('may_trap')
        return tuple(eff)
    if op in ('free', 'drop'):
        return ('deallocation',)
    if op in ('null_check', 'bounds_check', 'overflow_check'):
        return ('may_trap', 'may_throw')
    if op == 'escape':
        return ('escape',)
    if op == 'print':
        return ('io',)
    return ('unknown',)


def _canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')


def lir_semantic_digest(mod_or_fn: dict[str, Any]) -> str:
    """Compute a location-independent canonical SHA-256 digest of a LIR module or function."""
    if mod_or_fn.get('schema') == LIR_SCHEMA:
        payload = {
            'schema': mod_or_fn['schema'],
            'ir_version': mod_or_fn['ir_version'],
            'source_contract': mod_or_fn['source_contract'],
            'target_contract': mod_or_fn['target_contract'],
            'structs': mod_or_fn.get('structs', {}),
            'constants': mod_or_fn.get('constants', []),
            'enums': mod_or_fn.get('enums', []),
            'functions': {
                name: _strip_non_semantic(fn)
                for name, fn in mod_or_fn['functions'].items()
            },
            'call_graph': {k: sorted(v) for k, v in mod_or_fn.get('call_graph', {}).items()},
        }
    else:
        payload = _strip_non_semantic(mod_or_fn)
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _strip_non_semantic(fn: dict[str, Any]) -> dict[str, Any]:
    return {
        'name': fn['name'],
        'ir_version': fn['ir_version'],
        'entry': fn['entry'],
        'parameters': fn['parameters'],
        'return_type': fn['return_type'],
        'contract': fn['contract'],
        'blocks': fn['blocks'],
        'external_effects': {k: sorted(v) for k, v in fn.get('external_effects', {}).items()},
    }


def _build_call_graph(functions: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    graph: dict[str, list[str]] = {}
    for name, fn in functions.items():
        edges: set[str] = set()
        for blk in fn['blocks'].values():
            for inst in blk['instructions']:
                if inst['op'] == 'call':
                    callee = inst['attrs'].get('callee')
                    if callee in functions:
                        edges.add(callee)
        graph[name] = sorted(edges)
    return graph


def _summarize_fn_effects(fn: dict[str, Any]) -> dict[str, Any]:
    effs: set[str] = set()
    ext_calls: set[str] = set()
    for blk in fn['blocks'].values():
        for inst in blk['instructions']:
            effs.update(inst.get('effects', ()))
            if inst['op'] == 'call' and inst['attrs'].get('external'):
                ext_calls.add(inst['attrs'].get('callee', ''))
    return {
        'effects': sorted(effs) if effs else ['pure'],
        'external_calls': sorted(ext_calls),
    }


def _finalize_lir_module(mod: dict[str, Any], *, validate: bool = True) -> dict[str, Any]:
    mod['call_graph'] = _build_call_graph(mod['functions'])
    mod['effects'] = {fn_name: _summarize_fn_effects(fn) for fn_name, fn in sorted(mod['functions'].items())}
    mod['semantic_digest'] = lir_semantic_digest(mod)
    if validate:
        validate_lir_module(mod)
    return mod


def make_lir_module(
    name: str,
    functions: dict[str, dict[str, Any]],
    source_contract: dict[str, str],
    *,
    target_contract: dict[str, str] | None = None,
    structs: dict[str, Any] | None = None,
    constants: list[dict[str, Any]] | None = None,
    enums: list[dict[str, Any]] | None = None,
    module_flags: dict[str, Any] | None = None,
    validate: bool = True,
) -> dict[str, Any]:
    sc = validate_contract(source_contract)
    tc = validate_contract(target_contract if target_contract is not None else sc)
    mod: dict[str, Any] = {
        'schema': LIR_SCHEMA,
        'ir_version': LIR_VERSION,
        'name': str(name),
        'source_contract': sc,
        'target_contract': tc,
        'structs': deepcopy(structs or {}),
        'constants': deepcopy(constants or []),
        'enums': deepcopy(enums or []),
        'module_flags': deepcopy(module_flags or {}),
        'functions': functions,
        'call_graph': {},
        'effects': {},
    }
    return _finalize_lir_module(mod, validate=validate)


def validate_lir_function(fn: dict[str, Any], *, return_dom: bool = False) -> dict[str, set[str]] | None:
    """Validate structural, typed, effect, memory-op, and SSA dominance invariants."""
    def require(ok: bool, detail: str) -> None:
        if not ok:
            raise core.SemanticError('LIR_INVALID', detail)

    require(isinstance(fn, dict), 'function must be dict')
    require(type(fn.get('ir_version')) is int and fn['ir_version'] == LIR_VERSION, 'unsupported LIR version')
    require(isinstance(fn.get('name'), str) and bool(fn['name']), 'missing function name')
    validate_contract(fn.get('contract'))
    _validate_type(fn.get('return_type'))

    params = fn.get('parameters')
    require(isinstance(params, list), 'parameters must be list')
    locations: dict[str, tuple[str, int]] = {}

    blocks = fn.get('blocks')
    entry = fn.get('entry')
    require(isinstance(blocks, dict) and bool(blocks), 'blocks must be non-empty dict')
    require(isinstance(entry, str) and entry in blocks, 'missing entry block')

    for p in params:
        require(isinstance(p, dict), 'parameter must be dict')
        pid = p.get('id')
        require(isinstance(pid, str) and bool(pid) and pid not in locations, f'invalid parameter id: {pid!r}')
        pt = _validate_type(p.get('type'))
        bounds = p.get('bounds')
        if bounds is not None:
            require(
                isinstance(bounds, (list, tuple)) and len(bounds) == 2
                and type(bounds[0]) is int and type(bounds[1]) is int
                and bounds[0] <= bounds[1],
                f'invalid parameter bounds for {pid!r}',
            )
            if pt['kind'] in INT_KINDS:
                lo, hi = _INT_BOUNDS[pt['kind']]
                require(lo <= bounds[0] and bounds[1] <= hi, f'parameter bounds outside range for {pid!r}')
        require(p.get('ownership', 'value') in OWNERSHIP_MODES, f'invalid parameter ownership for {pid!r}')
        locations[pid] = (entry, -2)

    ext_effects = fn.get('external_effects', {})
    require(isinstance(ext_effects, dict), 'external_effects must be dict')
    for sym, kinds in ext_effects.items():
        require(isinstance(sym, str) and bool(sym) and isinstance(kinds, list), 'invalid external_effects entry')

    # Predecessor & terminator validation
    expected_preds: dict[str, set[str]] = {b: set() for b in blocks}
    for b, block in blocks.items():
        require(isinstance(block, dict), f'block {b} must be dict')
        term = block.get('terminator')
        require(isinstance(term, dict), f'block {b} missing terminator')
        tkind = term.get('kind')
        require(tkind in TERMINATOR_KINDS, f'invalid terminator kind {tkind!r} in {b}')
        targets = term.get('targets', [])
        exc_targets = term.get('exceptional_targets', [])
        require(isinstance(targets, list) and isinstance(exc_targets, list), f'invalid targets in {b}')
        require(len(set(targets)) == len(targets), f'duplicate targets in {b}')
        require(len(set(exc_targets)) == len(exc_targets), f'duplicate exceptional_targets in {b}')
        if tkind == 'jump':
            require(len(targets) == 1, f'jump in {b} must have 1 target')
        elif tkind == 'branch':
            require(len(targets) == 2, f'branch in {b} must have 2 targets')
            require(isinstance(term.get('value'), str) and bool(term['value']), f'branch in {b} missing condition')
        elif tkind == 'return':
            require(len(targets) == 0, f'return in {b} must have 0 targets')
        elif tkind == 'throw':
            require(len(targets) == 0, f'throw in {b} must have 0 normal targets')
        elif tkind == 'unreachable':
            require(len(targets) == 0, f'unreachable in {b} must have 0 targets')

        for t in (*targets, *exc_targets):
            require(t in blocks, f'unknown successor {t!r} in {b}')
            expected_preds[t].add(b)

        phis = block.get('phis')
        require(isinstance(phis, list), f'block {b} phis must be list')
        for phi in phis:
            require(isinstance(phi, dict), f'phi in {b} must be dict')
            pid = phi.get('id')
            require(isinstance(pid, str) and bool(pid) and pid not in locations, f'duplicate/invalid phi id {pid!r}')
            _validate_type(phi.get('type'))
            locations[pid] = (b, -1)

        insts = block.get('instructions')
        require(isinstance(insts, list), f'block {b} instructions must be list')
        for i, inst in enumerate(insts):
            require(isinstance(inst, dict), f'instruction {i} in {b} must be dict')
            op = inst.get('op')
            require(op in INSTRUCTION_OPS, f'unknown op {op!r} in {b}:{i}')
            _validate_type(inst.get('type'))
            args = inst.get('args', [])
            require(isinstance(args, list) and all(isinstance(a, str) for a in args), f'invalid args in {b}:{i}')
            attrs = inst.get('attrs', {})
            require(isinstance(attrs, dict), f'invalid attrs in {b}:{i}')
            effs = inst.get('effects', [])
            require(isinstance(effs, list) and all(e in VALID_EFFECTS for e in effs), f'invalid effects in {b}:{i}')
            # Memory op attribute checks
            if op == 'alloc':
                require(isinstance(attrs.get('site'), str) and bool(attrs['site']), f'alloc missing site in {b}:{i}')
                require(attrs.get('region') in REGIONS, f'alloc invalid region in {b}:{i}')
                require(attrs.get('ownership', 'raw') in OWNERSHIP_MODES, f'alloc invalid ownership in {b}:{i}')
            elif op == 'borrow':
                require(attrs.get('kind') in ('shared', 'mut'), f'borrow invalid kind in {b}:{i}')
                require(isinstance(attrs.get('lifetime'), str) and bool(attrs['lifetime']), f'borrow missing lifetime in {b}:{i}')
            elif op == 'mutate_container':
                require(attrs.get('mutation') in CONTAINER_MUTATIONS, f'invalid mutation in {b}:{i}')
                require(len(args) >= 1, f'mutate_container missing receiver in {b}:{i}')
            elif op == 'binop':
                require(attrs.get('operator') in _BINOP_ALIASES.values(), f'invalid binop operator in {b}:{i}')
            elif op == 'cmp':
                require(attrs.get('operator') in _CMP_ALIASES.values(), f'invalid cmp operator in {b}:{i}')
            iid = inst.get('id')
            if iid is not None:
                require(isinstance(iid, str) and bool(iid) and iid not in locations, f'duplicate/invalid inst id {iid!r}')
                locations[iid] = (b, i)

    require(not expected_preds[entry], 'entry block must not have predecessors')
    for b, block in blocks.items():
        preds = block.get('predecessors', [])
        require(isinstance(preds, list) and len(set(preds)) == len(preds), f'duplicate predecessors in {b}')
        require(set(preds) == expected_preds[b], f'predecessor mismatch in {b}: got {sorted(preds)}, expected {sorted(expected_preds[b])}')
        if block['phis']:
            require(len(expected_preds[b]) >= 2, f'phi in non-merge block {b}')

    def _succs(b: str) -> tuple[str, ...]:
        t = blocks[b]['terminator']
        exc = t.get('exceptional_targets', [])
        return (*t['targets'], *exc) if exc else tuple(t['targets'])

    rpo, idom, _, tin, tout, _ = dominator_tree(entry, _succs, lambda b: expected_preds[b], compute_df=False)
    require(len(rpo) == len(blocks), 'unreachable blocks in LIR function')

    def _check_dom_use(val: str, use_block: str, use_idx: int, context: str) -> None:
        loc = locations.get(val)
        require(loc is not None, f'undefined use {val!r} in {context}')
        d, idx = loc
        tb = tin[use_block]
        require((tin[d] <= tb <= tout[d]) and (d != use_block or idx < use_idx), f'non-dominating use {val!r} in {context}')

    for b, block in blocks.items():
        for phi in block['phis']:
            inputs = phi.get('inputs')
            require(isinstance(inputs, dict) and set(inputs) == expected_preds[b], f'phi predecessor mismatch in {b}:{phi["id"]}')
            for p, val in inputs.items():
                loc = locations.get(val)
                require(loc is not None, f'undefined phi input {val!r} in {b}:{phi["id"]}')
                d, idx = loc
                tp = tin[p]
                require((tin[d] <= tp <= tout[d]) and (d != p or idx < len(blocks[p]['instructions'])),
                        f'non-dominating phi input {val!r} from {p} in {b}:{phi["id"]}')
        for i, inst in enumerate(block['instructions']):
            for arg in inst.get('args', ()):
                _check_dom_use(arg, b, i, f'{b}:{i}')
        term = block['terminator']
        tval = term.get('value')
        if tval is not None:
            require(isinstance(tval, str), f'terminator value must be str or None in {b}')
            _check_dom_use(tval, b, len(block['instructions']), f'{b}:term')

    if return_dom:
        from universal_migrator.graph import dominator_sets
        return {b: set(anc) for b, anc in dominator_sets(entry, rpo, idom).items()}
    return None


def validate_lir_module(mod: dict[str, Any]) -> bool:
    if not isinstance(mod, dict):
        raise core.SemanticError('LIR_INVALID', 'module must be dict')
    if mod.get('schema') != LIR_SCHEMA or mod.get('ir_version') != LIR_VERSION:
        raise core.SemanticError('LIR_INVALID', 'expected umig-lir-v1 version 1')
    validate_contract(mod.get('source_contract'))
    validate_contract(mod.get('target_contract'))
    funcs = mod.get('functions')
    has_decls = bool(mod.get('constants') or mod.get('enums') or mod.get('structs'))
    if not isinstance(funcs, dict) or (not funcs and not has_decls):
        raise core.SemanticError('LIR_INVALID', 'module must contain at least one function or declaration')
    for name, fn in funcs.items():
        if fn.get('name') != name:
            raise core.SemanticError('LIR_INVALID', f'function key mismatch: {name!r} vs {fn.get("name")!r}')
        validate_lir_function(fn, return_dom=False)
    return True


# ---------------------------------------------------------------------------
# Canonical Integer Semantics Helpers (shared by optimizer & verifier)
# ---------------------------------------------------------------------------

def wrap_int(val: int, kind: str) -> int:
    w = _INT_BITS[kind]
    u = val & ((1 << w) - 1)
    if kind in SIGNED_INT_KINDS and (u & (1 << (w - 1))):
        return u - (1 << w)
    return u


def fits_int(val: int, kind: str) -> bool:
    lo, hi = _INT_BOUNDS[kind]
    return lo <= val <= hi


def apply_int_arith(op: str, a: int, b: int, kind: str, overflow_mode: str) -> tuple[str, Any]:
    raw = a + b if op == 'add' else (a - b if op == 'sub' else a * b)
    lo, hi = _INT_BOUNDS[kind]
    if lo <= raw <= hi:
        return ('ok', raw)
    if overflow_mode == 'wrapping':
        return ('ok', wrap_int(raw, kind))
    if overflow_mode == 'saturating':
        return ('ok', max(lo, min(hi, raw)))
    if overflow_mode == 'undefined':
        return ('ub', f'OVERFLOW_{op.upper()}')
    return ('trap', f'OVERFLOW_{op.upper()}')


def apply_int_div(op: str, a: int, b: int, kind: str, div_mode: str, invalid_mode: str) -> tuple[str, Any]:
    if b == 0:
        status = 'ub' if invalid_mode == 'undefined' else ('exception' if invalid_mode == 'exception' else 'trap')
        return (status, 'DIV_BY_ZERO')
    lo, hi = _INT_BOUNDS[kind]
    if kind in SIGNED_INT_KINDS and a == lo and b == -1:
        status = 'ub' if invalid_mode == 'undefined' else ('exception' if invalid_mode == 'exception' else 'trap')
        return (status, 'INT_MIN_DIV_NEG1')
    if op == 'fdiv' or div_mode == 'floor':
        q = a // b
        val = q if op != 'rem' else (a - b * q)
    else:
        mag = abs(a) // abs(b)
        q = mag if (a < 0) == (b < 0) else -mag
        val = q if op == 'div' else (a - b * q)
    if not (lo <= val <= hi):
        return ('ok', wrap_int(val, kind))
    return ('ok', val)


def apply_int_shift(op: str, a: int, b: int, kind: str, shift_mode: str) -> tuple[str, Any]:
    w = _INT_BITS[kind]
    if b < 0 or b >= w:
        if shift_mode == 'masked':
            b = b & (w - 1)
        elif shift_mode == 'ub_overshift':
            return ('ub', 'OVERSHIFT')
        elif shift_mode == 'checked_exception':
            return ('exception', 'OVERSHIFT')
        else:
            return ('trap', 'OVERSHIFT')
    if op == 'shl':
        return ('ok', wrap_int(a << b, kind))
    if op == 'shr':
        return ('ok', a >> b)
    u = a & ((1 << w) - 1)
    return ('ok', wrap_int(u >> b, kind))   # a shift by 0 leaves a negative number negative


def effective_binop_semantics(inst: dict[str, Any], contract: dict[str, str]) -> dict[str, Any]:
    attrs = inst['attrs']
    op = attrs.get('operator', '')
    ik = inst['type']['kind']
    ov = attrs.get('overflow') or (contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow'])
    return {
        'operator': op,
        'type': ik,
        'overflow': ov,
        'division': ('floor' if op == 'fdiv' else attrs.get('division', contract['division_mode'])) if op in ('div', 'fdiv', 'rem') else None,
        'invalid_division': attrs.get('invalid_division', contract['invalid_division']) if op in ('div', 'fdiv', 'rem') else None,
        'shift_mode': attrs.get('shift_mode', contract['shift_semantics']) if op in ('shl', 'shr', 'ushr') else None,
    }


# ---------------------------------------------------------------------------
# Human-readable LIR Text Printer
# ---------------------------------------------------------------------------

def render_lir_text(lir_mod: dict[str, Any]) -> str:
    """Render a deterministic textual dump of umig-lir-v1."""
    lines = [
        f'; {lir_mod["schema"]} v{lir_mod["ir_version"]} module={lir_mod["name"]} digest={lir_mod.get("semantic_digest", "")[:16]}',
        f'; source={lir_mod["source_contract"]["language"]}({lir_mod["source_contract"]["runtime_model"]}) -> target={lir_mod["target_contract"]["language"]}({lir_mod["target_contract"]["runtime_model"]})',
    ]
    for fname, fn in sorted(lir_mod['functions'].items()):
        params = ', '.join(
            f"{p['id']}: {format_type(p['type'])}" + (f" [{p['ownership']}]" if p['ownership'] != 'value' else '')
            for p in fn['parameters']
        )
        lines.append(f'fn {fname}({params}) -> {format_type(fn["return_type"])} {{')
        for bname, blk in fn['blocks'].items():
            preds = ', '.join(blk['predecessors'])
            lines.append(f'  {bname}: ; preds=[{preds}]')
            for phi in blk['phis']:
                ins = ', '.join(f'{p}: {v}' for p, v in sorted(phi['inputs'].items()))
                lines.append(f'    {phi["id"]}: {format_type(phi["type"])} = phi [{ins}]')
            for inst in blk['instructions']:
                lhs = f'{inst["id"]}: {format_type(inst["type"])} = ' if inst['id'] is not None else ''
                args = ', '.join(inst['args'])
                attrs = f' {json.dumps(inst["attrs"], sort_keys=True)}' if inst['attrs'] else ''
                lines.append(f'    {lhs}{inst["op"]}({args}){attrs}')
            term = blk['terminator']
            targs = ', '.join(term['targets'])
            exc = f' unwind [{", ".join(term["exceptional_targets"])}]' if term.get('exceptional_targets') else ''
            tval = f' {term["value"]}' if term.get('value') is not None else ''
            lines.append(f'    {term["kind"]}{tval} [{targs}]{exc}')
        lines.append('}')
    return '\n'.join(lines) + '\n'


# Keep the public API stable without importing every adapter during validation.

def from_scalar_mir(mir_summary: dict[str, Any], *, source_contract: dict[str, str] | None = None, name: str = 'mir_module') -> dict[str, Any]:
    """Lift a scalar-mir-v1 or scalar-mir-v2 program summary into umig-lir-v1."""
    from .lir_adapters import from_scalar_mir
    return from_scalar_mir(mir_summary, source_contract=source_contract, name=name)


def from_ownership_report(
    report: dict[str, Any],
    *,
    language: str = 'c',
    literal_stores: dict[Any, int] | None = None,
) -> dict[str, Any]:
    """Lift an ownership_flow/ownership_extract CFG report into umig-lir-v1."""
    from .lir_adapters import from_ownership_report
    return from_ownership_report(report, language=language, literal_stores=literal_stores)


def from_uir(uir_mod, *, source_contract: dict[str, str] | None = None) -> dict[str, Any]:
    """Lower a typed UIRModule into umig-lir-v1 with explicit memory & semantic contracts."""
    from .lir_uir import from_uir
    return from_uir(uir_mod, source_contract=source_contract)


def from_managed_scalar_ast(
    ast_node: dict[str, Any],
    *,
    language: str = 'java',
    func_name: str = 'main',
) -> dict[str, Any]:
    """Lift a normalized managed scalar AST (javac/Roslyn schema) into umig-lir-v1."""
    from .lir_adapters import from_managed_scalar_ast
    return from_managed_scalar_ast(ast_node, language=language, func_name=func_name)


def optimize_lir(lir_mod: dict[str, Any]) -> dict[str, Any]:
    """Run sound, contract-preserving LIR optimizations (never removes memory/trap/alias ops)."""
    from .lir_passes import optimize_lir
    return optimize_lir(lir_mod)


def lower_lir_for_target(
    lir_mod: dict[str, Any],
    target_contract: dict[str, str],
    *,
    memory_strategy: str = 'auto',
) -> dict[str, Any]:
    """Lower LIR from source_contract to target_contract with explicit semantic guards."""
    from .lir_passes import lower_lir_for_target
    return lower_lir_for_target(lir_mod, target_contract, memory_strategy=memory_strategy)
