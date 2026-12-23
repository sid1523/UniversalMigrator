"""Unified Native/Managed Low-Level IR (umig-lir-v1).

Provides a single canonical, JSON-serializable, SSA/CFG representation bridging
native scalar MIR (v1/v2), managed scalar ASTs, ownership CFGs, and portable
UIR modules. Every semantic variant (overflow, division, shifts, nullability,
bounds checks, aliasing, ownership, memory region, and exception model) is
carried explicitly — never inferred implicitly from target syntax.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from typing import Any

import semantic_core as core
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
        if name in ('file_read', 'file_write', 'file_exists', 'file_size', 'stdin_read', 'cli_exit'):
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
                for name, fn in sorted(mod_or_fn['functions'].items())
            },
            'call_graph': {k: sorted(v) for k, v in sorted(mod_or_fn.get('call_graph', {}).items())},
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
        'external_effects': {k: sorted(v) for k, v in sorted(fn.get('external_effects', {}).items())},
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
    types: dict[str, dict[str, Any]] = {}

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
        types[pid] = pt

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
            pt = _validate_type(phi.get('type'))
            locations[pid] = (b, -1)
            types[pid] = pt

        insts = block.get('instructions')
        require(isinstance(insts, list), f'block {b} instructions must be list')
        for i, inst in enumerate(insts):
            require(isinstance(inst, dict), f'instruction {i} in {b} must be dict')
            op = inst.get('op')
            require(op in INSTRUCTION_OPS, f'unknown op {op!r} in {b}:{i}')
            it = _validate_type(inst.get('type'))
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
                types[iid] = it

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
# Internal SSA / CFG Builder helper (minimal IDF phis)
# ---------------------------------------------------------------------------

class _RawBlock:
    __slots__ = ('name', 'instructions', 'terminator')

    def __init__(self, name: str):
        self.name = name
        self.instructions: list[dict[str, Any]] = []
        self.terminator: dict[str, Any] = {
            'kind': 'unreachable', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {},
        }


def _finalize_cfg_to_ssa(
    name: str,
    params: list[tuple[str, dict[str, Any], tuple[int, int] | None, bool, str]],
    return_type: dict[str, Any],
    contract: dict[str, str],
    entry: str,
    raw_blocks: dict[str, _RawBlock],
    var_types: dict[str, dict[str, Any]],
    *,
    external_effects: dict[str, list[str]] | None = None,
    ownership_hints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prune unreachable blocks, place minimal IDF phis for mutable locals, rename to SSA."""
    # Reachability including exceptional edges
    reachable: set[str] = set()
    stack = [entry]
    while stack:
        b = stack.pop()
        if b in reachable:
            continue
        reachable.add(b)
        t = raw_blocks[b].terminator
        stack.extend(t['targets'])
        stack.extend(t.get('exceptional_targets', ()))
    blocks = {b: raw_blocks[b] for b in raw_blocks if b in reachable}

    preds: dict[str, list[str]] = {b: [] for b in blocks}
    for b, blk in blocks.items():
        t = blk.terminator
        for succ in (*t['targets'], *t.get('exceptional_targets', ())):
            if succ in preds and b not in preds[succ]:
                preds[succ].append(b)

    # Identify mutable variable reads/writes (marked with '$var:<name>')
    var_prefix = '$var:'
    var_defs: dict[str, set[str]] = {}
    uses: dict[str, set[str]] = {b: set() for b in blocks}
    defs: dict[str, set[str]] = {b: set() for b in blocks}
    for b, blk in blocks.items():
        for inst in blk.instructions:
            for a in inst['args']:
                if a.startswith(var_prefix):
                    vn = a[len(var_prefix):]
                    if vn not in defs[b]:
                        uses[b].add(vn)
            iid = inst['id']
            if iid and iid.startswith(var_prefix):
                vn = iid[len(var_prefix):]
                defs[b].add(vn)
                var_defs.setdefault(vn, set()).add(b)
        tval = blk.terminator.get('value')
        if isinstance(tval, str) and tval.startswith(var_prefix):
            vn = tval[len(var_prefix):]
            if vn not in defs[b]:
                uses[b].add(vn)

    def _succs(b: str) -> tuple[str, ...]:
        t = blocks[b].terminator
        exc = t.get('exceptional_targets', ())
        return (*t['targets'], *exc) if exc else tuple(t['targets'])

    rpo, idom, children, _, _, df = dominator_tree(entry, _succs, lambda b: preds[b], compute_df=True)

    # Backward liveness over mutable variables
    live_in: dict[str, set[str]] = {b: set() for b in blocks}
    work = deque(reversed(rpo))
    in_q = set(rpo)
    while work:
        b = work.popleft()
        in_q.discard(b)
        out_b: set[str] = set()
        for succ in _succs(b):
            out_b.update(live_in[succ])
        inc_b = uses[b] | (out_b - defs[b])
        if inc_b != live_in[b]:
            live_in[b] = inc_b
            for p in preds[b]:
                if p not in in_q:
                    in_q.add(p)
                    work.append(p)

    # Minimal pruned IDF phi placement
    phi_names: dict[str, set[str]] = {b: set() for b in blocks}
    for vn, def_blocks in var_defs.items():
        w = list(def_blocks)
        placed: set[str] = set()
        while w:
            d = w.pop()
            for y in df[d]:
                if y not in placed and vn in live_in[y] and len(preds[y]) >= 2:
                    placed.add(y)
                    phi_names[y].add(vn)
                    if y not in def_blocks:
                        w.append(y)

    # Also keep an initial env for parameters (and default-zero fallback if variable live on entry)
    phis: dict[str, dict[str, str]] = {
        b: {vn: f'{b}:phi:{vn}' for vn in sorted(phi_names[b])}
        for b in blocks
    }
    param_specs = []
    init_env: dict[str, str] = {}
    for pname, ptype, pbounds, pis_ref, pown in params:
        pid = f'arg:{pname}'
        init_env[pname] = pid
        param_specs.append({
            'id': pid,
            'name': pname,
            'type': deepcopy(ptype),
            'bounds': list(pbounds) if pbounds is not None else None,
            'is_ref': bool(pis_ref),
            'ownership': pown,
        })

    incoming: dict[str, dict[str, str]] = {}
    outgoing: dict[str, dict[str, str]] = {}
    renames: dict[str, list[dict[str, Any]]] = {}
    counters: dict[str, int] = {}

    def _fresh_var(b: str, vn: str) -> str:
        c = counters.get((b, vn), 0)
        counters[(b, vn)] = c + 1
        return f'{b}:v:{vn}:{c}'

    rename_stack = [(entry, init_env)]
    while rename_stack:
        b, env = rename_stack.pop()
        cur = dict(env)
        for vn, pid in phis[b].items():
            cur[vn] = pid
        incoming[b] = dict(cur)
        new_insts = []
        for inst in blocks[b].instructions:
            new_args = [
                cur[a[len(var_prefix):]] if a.startswith(var_prefix) else a
                for a in inst['args']
            ]
            new_id = inst['id']
            if new_id and new_id.startswith(var_prefix):
                vn = new_id[len(var_prefix):]
                new_id = _fresh_var(b, vn)
                cur[vn] = new_id
            new_insts.append({
                'id': new_id,
                'op': inst['op'],
                'type': inst['type'],
                'args': new_args,
                'attrs': inst['attrs'],
                'effects': inst['effects'],
            })
        renames[b] = new_insts
        outgoing[b] = cur
        for child in reversed(children[b]):
            rename_stack.append((child, cur))

    out_blocks: dict[str, dict[str, Any]] = {}
    for b, blk in blocks.items():
        phi_list = []
        for vn, pid in phis[b].items():
            phi_inputs = {p: outgoing[p][vn] for p in preds[b]}
            phi_list.append({
                'id': pid,
                'type': deepcopy(var_types[vn]),
                'inputs': phi_inputs,
            })
        term = deepcopy(blk.terminator)
        tval = term.get('value')
        if isinstance(tval, str) and tval.startswith(var_prefix):
            term['value'] = outgoing[b][tval[len(var_prefix):]]
        out_blocks[b] = {
            'predecessors': list(preds[b]),
            'phis': phi_list,
            'instructions': renames[b],
            'terminator': term,
        }

    return {
        'name': name,
        'ir_version': LIR_VERSION,
        'entry': entry,
        'parameters': param_specs,
        'return_type': deepcopy(return_type),
        'contract': deepcopy(contract),
        'blocks': out_blocks,
        'external_effects': {k: sorted(set(v)) for k, v in sorted((external_effects or {}).items())},
        'ownership_hints': deepcopy(ownership_hints or {}),
    }


# ---------------------------------------------------------------------------
# Adapter 1: From scalar-mir-v1 / scalar-mir-v2
# ---------------------------------------------------------------------------

def from_scalar_mir(mir_summary: dict[str, Any], *, source_contract: dict[str, str] | None = None, name: str = 'mir_module') -> dict[str, Any]:
    """Lift a scalar-mir-v1 or scalar-mir-v2 program summary into umig-lir-v1."""
    schema = mir_summary.get('schema', 'scalar-mir-v1')
    if schema not in ('scalar-mir-v1', 'scalar-mir-v2'):
        raise core.SemanticError('LIR_INVALID', f'unsupported MIR schema: {schema!r}')
    lir_funcs: dict[str, dict[str, Any]] = {}
    first_contract: dict[str, str] | None = source_contract

    for fname, mfn in mir_summary['functions'].items():
        contract = validate_contract(source_contract) if source_contract is not None else contract_from_scalar_profile(mfn['profile'])
        if first_contract is None:
            first_contract = contract
        bounds_map = mfn.get('parameter_bounds', {})
        params = [
            {
                'id': pid,
                'name': pid.removeprefix('arg:'),
                'type': scalar_type(tid),
                'bounds': list(bounds_map[pid]) if pid in bounds_map else None,
                'is_ref': False,
                'ownership': 'value',
            }
            for pid, tid in mfn['parameters'].items()
        ]
        blocks: dict[str, dict[str, Any]] = {}
        tmp_counter = 0

        def fresh() -> str:
            nonlocal tmp_counter
            tmp_counter += 1
            return f'_m{tmp_counter}'

        def lower_node(node: dict[str, Any], env: dict[str, str], insts: list[dict[str, Any]]) -> str:
            op = node['op']
            tid = node['type']
            ltype = scalar_type(tid)
            if op == 'literal':
                dst = fresh()
                insts.append(make_inst(dst, 'const', ltype, (), {'value': node['value']}))
                return dst
            if op == 'parameter':
                return env[node['value']]
            if op == 'let':
                init_id = lower_node(node['args'][0], env, insts)
                return lower_node(node['args'][1], {**env, node['value']: init_id}, insts)
            if op == 'sequence':
                lower_node(node['args'][0], env, insts)
                return lower_node(node['args'][1], env, insts)
            if op == 'select':
                c = lower_node(node['args'][0], env, insts)
                t = lower_node(node['args'][1], env, insts)
                f = lower_node(node['args'][2], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'select', ltype, [c, t, f]))
                return dst
            if op == 'cast':
                a = lower_node(node['args'][0], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'cast', ltype, [a], {'from_type': node['args'][0]['type'], 'checked': False}))
                return dst
            if op in _CMP_ALIASES:
                a = lower_node(node['args'][0], env, insts)
                b = lower_node(node['args'][1], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'cmp', ltype, [a, b], {'operator': _CMP_ALIASES[op], 'signed': is_signed_int(node['args'][0]['type'])}))
                return dst
            if op in _BINOP_ALIASES:
                a = lower_node(node['args'][0], env, insts)
                b = lower_node(node['args'][1], env, insts)
                dst = fresh()
                sem = node.get('semantics')
                if sem is None:
                    sem = contract['signed_overflow'] if is_signed_int(tid) else contract['unsigned_overflow']
                attrs: dict[str, Any] = {'operator': _BINOP_ALIASES[op], 'overflow': sem}
                if op in ('div', 'rem'):
                    attrs['division'] = contract['division_mode']
                    attrs['invalid_division'] = contract['invalid_division']
                if op in ('shl', 'shr', 'ushr'):
                    attrs['shift_mode'] = contract['shift_semantics']
                insts.append(make_inst(dst, 'binop', ltype, [a, b], attrs))
                return dst
            raise core.SemanticError('LIR_INVALID', f'unsupported MIR op: {op!r}')

        def lower_value(payload: dict[str, Any], uses: dict[str, str], insts: list[dict[str, Any]]) -> str:
            env = dict(uses)
            for call in payload.get('calls', ()):
                cargs = [lower_value(arg, uses, insts) for arg in call['args']]
                dst = fresh()
                insts.append(make_inst(
                    dst, 'call', scalar_type(call['type']), cargs,
                    {'callee': call['symbol'], 'signature': call['signature'], 'external': False},
                ))
                env[call['slot']] = dst
            return lower_node(payload['core'], env, insts)

        for bname, mblk in mfn['blocks'].items():
            phis = [
                {'id': p['id'], 'type': scalar_type(p['type']), 'inputs': dict(p['inputs'])}
                for p in mblk['phis']
            ]
            insts: list[dict[str, Any]] = []
            for mop in mblk['operations']:
                val_id = lower_value(mop['expression'], mop['uses'], insts)
                insts.append(make_inst(mop['id'], 'copy', scalar_type(mop['type']), [val_id]))
            mt = mblk['terminator']
            tval = None
            if mt['expression'] is not None:
                tval = lower_value(mt['expression'], mt['uses'], insts)
            blocks[bname] = {
                'predecessors': list(mblk['predecessors']),
                'phis': phis,
                'instructions': insts,
                'terminator': {
                    'kind': mt['kind'],
                    'targets': list(mt['targets']),
                    'exceptional_targets': list(mt.get('exceptional_targets', ())),
                    'value': tval,
                    'attrs': {},
                },
            }

        lir_funcs[fname] = {
            'name': fname,
            'ir_version': LIR_VERSION,
            'entry': mfn['entry'],
            'parameters': params,
            'return_type': scalar_type(mfn['return_type']),
            'contract': contract,
            'blocks': blocks,
            'external_effects': deepcopy(mfn.get('external_effects', {})),
            'ownership_hints': deepcopy(mfn.get('ownership', {})),
        }

    assert first_contract is not None
    return make_lir_module(name, lir_funcs, first_contract)


# ---------------------------------------------------------------------------
# Adapter 2: From ownership_flow / ownership_extract report
# ---------------------------------------------------------------------------

def from_ownership_report(
    report: dict[str, Any],
    *,
    language: str = 'c',
    literal_stores: dict[Any, int] | None = None,
) -> dict[str, Any]:
    """Lift an ownership_flow/ownership_extract CFG report into umig-lir-v1."""
    contract = contract_for_language(language)
    fname = report.get('function', 'ownership_fn')
    entry = report['entry']
    raw_blocks: dict[str, _RawBlock] = {}
    i32 = scalar_type('i32')
    p_i32 = ptr_type(i32, region='heap', mutability='mut', nullable=True, ownership='raw')
    var_types: dict[str, dict[str, Any]] = {}
    stores = literal_stores or {}
    tmp = 0

    def fresh() -> str:
        nonlocal tmp
        tmp += 1
        return f'_ow{tmp}'

    cfg_blocks = {b['name']: b for b in report['cfg']}
    for bname in cfg_blocks:
        raw_blocks[bname] = _RawBlock(bname)

    for bname, bspec in cfg_blocks.items():
        rb = raw_blocks[bname]
        events = bspec['events']
        write_count = sum(1 for e in events if e['op'] == 'write')
        for idx, ev in enumerate(events):
            op = ev['op']
            if op == 'alloc':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(
                    f'$var:{ev["dest"]}', 'alloc', p_i32, (),
                    {
                        'site': ev['site'],
                        'region': 'heap',
                        'family': ev.get('family', 'malloc'),
                        'elem_type': i32,
                        'count': 1,
                        'ownership': 'raw',
                        'fallible': True,
                    },
                ))
            elif op == 'null':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'const', p_i32, (), {'value': None}))
            elif op == 'copy':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'copy', p_i32, [f'$var:{ev["src"]}']))
            elif op == 'assume_nonnull':
                rb.instructions.append(make_inst(None, 'assume_nonnull', scalar_type('void'), [f'$var:{ev["src"]}']))
            elif op == 'assume_null':
                rb.instructions.append(make_inst(None, 'assume_null', scalar_type('void'), [f'$var:{ev["src"]}']))
            elif op == 'read':
                rb.instructions.append(make_inst(fresh(), 'load', i32, [f'$var:{ev["src"]}'], {'null_checked': False, 'bounds_checked': False}))
            elif op == 'write':
                key = (bname, idx)
                val = stores.get(key, stores.get(bname, 0) if write_count == 1 else 0)
                cid = fresh()
                rb.instructions.append(make_inst(cid, 'const', i32, (), {'value': int(val)}))
                rb.instructions.append(make_inst(None, 'store', scalar_type('void'), [f'$var:{ev["src"]}', cid], {'null_checked': False, 'bounds_checked': False}))
            elif op == 'free':
                rb.instructions.append(make_inst(None, 'free', scalar_type('void'), [f'$var:{ev["src"]}'], {'family': ev.get('family', 'malloc')}))
            elif op == 'escape':
                rb.instructions.append(make_inst(None, 'escape', scalar_type('void'), [f'$var:{ev["src"]}'], {'reason': 'ownership_event'}))
            elif op == 'unknown':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'const', p_i32, (), {'value': 'unknown'}))
            else:
                raise core.SemanticError('LIR_INVALID', f'unsupported ownership event: {op!r}')

        succs = list(bspec['successors'])
        if not succs:
            rb.terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
        elif len(succs) == 1:
            rb.terminator = {'kind': 'jump', 'targets': succs, 'exceptional_targets': [], 'value': None, 'attrs': {}}
        elif len(succs) == 2:
            # Determine condition pointer from assume_nonnull/assume_null successors
            cptr = None
            nonnull_b = null_b = None
            for sb in succs:
                sevs = cfg_blocks[sb]['events']
                if sevs and sevs[0]['op'] == 'assume_nonnull':
                    nonnull_b = sb
                    cptr = sevs[0]['src']
                elif sevs and sevs[0]['op'] == 'assume_null':
                    null_b = sb
                    cptr = sevs[0]['src']
            if nonnull_b and null_b and cptr:
                null_id = fresh()
                cond_id = fresh()
                rb.instructions.append(make_inst(null_id, 'const', p_i32, (), {'value': None}))
                rb.instructions.append(make_inst(cond_id, 'cmp', scalar_type('bool'), [f'$var:{cptr}', null_id], {'operator': 'ne'}))
                rb.terminator = {'kind': 'branch', 'targets': [nonnull_b, null_b], 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
            else:
                cond_id = fresh()
                rb.instructions.append(make_inst(cond_id, 'const', scalar_type('bool'), (), {'value': True}))
                rb.terminator = {'kind': 'branch', 'targets': succs, 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
        else:
            raise core.SemanticError('LIR_INVALID', f'unsupported ownership branch arity: {len(succs)}')

    fn = _finalize_cfg_to_ssa(
        fname, [], scalar_type('void'), contract, entry, raw_blocks, var_types,
    )
    return make_lir_module(fname, {fname: fn}, contract)


# ---------------------------------------------------------------------------
# Adapter 3: From UIRModule
# ---------------------------------------------------------------------------

def _uir_type_to_lir(ty, contract: dict[str, str]) -> dict[str, Any]:
    k = ty.kind
    if k in SCALAR_KINDS:
        return scalar_type(k)
    if k in ('list', 'dict', 'struct'):
        params = [_uir_type_to_lir(p, contract) for p in ty.params]
        inner = container_type(k, params, ty.name)
        if contract['runtime_model'] == 'managed':
            return ref_type(inner, region='gc_heap', mutability='mut', nullable=True, ownership='gc_shared')
        return inner
    if k in ('tuple', 'opt', 'enum'):
        params = [_uir_type_to_lir(p, contract) for p in ty.params]
        return container_type(k, params, ty.name)
    return scalar_type('any')


_CONTAINER_MUT_MAP = {
    'list_push': 'push',
    'list_pop': 'pop',
    'list_set': 'set',
    'list_clear': 'clear',
    'list_extend': 'extend',
    'list_sort': 'sort',
    'list_reverse': 'reverse',
    'dict_set': 'dict_set',
    'dict_del': 'dict_del',
}


def _lir_const_value(expr) -> tuple[bool, Any]:
    from universal_migrator.uir import nodes as ir
    if isinstance(expr, ir.Lit):
        return True, expr.value
    if isinstance(expr, ir.Unary) and isinstance(expr.operand, ir.Lit):
        v = expr.operand.value
        if expr.op == '-' and type(v) in (int, float):
            return True, -v
        if expr.op == '+' and type(v) in (int, float):
            return True, +v
        if expr.op == '!' and type(v) is bool:
            return True, not v
    return False, None


def from_uir(uir_mod, *, source_contract: dict[str, str] | None = None) -> dict[str, Any]:
    """Lower a typed UIRModule into umig-lir-v1 with explicit memory & semantic contracts."""
    from universal_migrator.uir import nodes as ir

    contract = validate_contract(source_contract) if source_contract is not None else contract_for_language(uir_mod.source_lang)
    structs: dict[str, Any] = {}
    for st in uir_mod.structs:
        structs[st.name] = {
            'fields': [
                {
                    'name': f.name,
                    'type': _uir_type_to_lir(f.ty, contract),
                    **({'default': _lir_const_value(f.default)[1]} if f.default is not None and _lir_const_value(f.default)[0] else {}),
                }
                for f in st.fields
            ],
            'constants': [
                {
                    'name': c.name,
                    'type': _uir_type_to_lir(c.ty, contract),
                    'is_public': bool(c.is_public),
                    **({'value': _lir_const_value(c.value)[1]} if _lir_const_value(c.value)[0] else {}),
                }
                for c in st.constants
            ],
            'is_public': bool(st.is_public),
            'base': st.base,
            'method_names': [m.name for m in st.methods],
            'static_method_names': [m.name for m in st.static_methods],
        }

    enums: list[dict[str, Any]] = [
        {
            'name': en.name,
            'variants': [[vn, int(vv)] for vn, vv in en.variants],
            'is_public': bool(en.is_public),
        }
        for en in uir_mod.enums
    ]

    constants: list[dict[str, Any]] = []
    const_map: dict[str, Any] = {}
    for c in uir_mod.constants:
        ok, val = _lir_const_value(c.value)
        c_rec: dict[str, Any] = {
            'name': c.name,
            'type': _uir_type_to_lir(c.ty, contract),
            'is_public': bool(c.is_public),
        }
        if isinstance(c.value, ir.Var):
            c_rec['ref'] = c.value.name
        elif ok:
            c_rec['value'] = val
        constants.append(c_rec)
        const_map[c.name] = c

    known_funcs: set[str] = {fn.name for fn in uir_mod.functions}
    for st in uir_mod.structs:
        for m in st.static_methods:
            known_funcs.add(f'{st.name}.{m.name}')
        for m in st.methods:
            known_funcs.add(f'{st.name}.{m.name}')

    lir_funcs: dict[str, dict[str, Any]] = {}

    def lower_func(fn_name: str, ufn, *, seed_constants: bool = False) -> dict[str, Any]:
        raw_blocks: dict[str, _RawBlock] = {}
        var_types: dict[str, dict[str, Any]] = {}
        tmp = 0
        site_counter = 0

        def new_block() -> str:
            b = f'b{len(raw_blocks)}'
            raw_blocks[b] = _RawBlock(b)
            return b

        def fresh(prefix: str = '_t') -> str:
            nonlocal tmp
            tmp += 1
            return f'{prefix}{tmp}'

        def fresh_site(prefix: str = 'site') -> str:
            nonlocal site_counter
            site_counter += 1
            return f'{fn_name}:{prefix}_{site_counter}'

        params = []
        param_names: set[str] = set()
        for p in ufn.params:
            lt = _uir_type_to_lir(p.ty, contract)
            if p.is_ref and not is_handle_type(lt):
                lt = ptr_type(lt, region='stack', mutability='mut', nullable=False, ownership='borrowed_mut')
                own = 'borrowed_mut'
            elif is_handle_type(lt):
                own = lt['ownership']
            elif is_reference_like_type(lt):
                own = 'gc_shared' if contract['runtime_model'] == 'managed' else 'shared'
            else:
                own = 'value'
            var_types[p.name] = lt
            param_names.add(p.name)
            params.append((p.name, lt, None, bool(p.is_ref), own))

        ret_ty = _uir_type_to_lir(ufn.return_ty, contract)
        var_ref_set = {p.name for p in ufn.params if p.is_ref}

        def lower_expr(e, cur: str, exc_target: str | None) -> tuple[str, str]:
            blk = raw_blocks[cur]
            et = _uir_type_to_lir(e.ty, contract)
            if isinstance(e, ir.Lit):
                dst = fresh()
                if isinstance(e.value, bytes):
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', et, (), {'value': e.value.hex(), 'encoding': 'bytes_hex'}))
                else:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', et, (), {'value': e.value}))
                return dst, cur
            if isinstance(e, ir.Var):
                if e.name in var_ref_set and e.ty.kind not in ('list', 'dict', 'struct', 'bytes'):   # reading one of those must not copy it
                    dst = fresh()
                    blk.instructions.append(make_inst(dst, 'load', et, [f'$var:{e.name}'], {'null_checked': False}))
                    return dst, cur
                return f'$var:{e.name}', cur
            if isinstance(e, ir.Unary):
                operand, cur = lower_expr(e.operand, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'unary', et, [operand], {'operator': e.op}))
                return dst, cur
            if isinstance(e, ir.Binary):
                if e.op in ('&&', '||'):
                    left, cur = lower_expr(e.left, cur, exc_target)
                    rhs_b = new_block()
                    short_b = new_block()
                    join_b = new_block()
                    tmp_var = fresh('sc_')
                    preserve_operand = et['kind'] != 'bool'
                    res_ty = et if preserve_operand else scalar_type('bool')
                    var_types[tmp_var] = res_ty
                    sc_attrs = {
                        'short_circuit': e.op, 'result_var': tmp_var,
                        'join_block': join_b, 'short_block': short_b, 'rhs_block': rhs_b,
                    }
                    if e.op == '&&':
                        raw_blocks[cur].terminator = {
                            'kind': 'branch', 'targets': [rhs_b, short_b],
                            'exceptional_targets': [exc_target] if exc_target else [],
                            'value': left, 'attrs': sc_attrs,
                        }
                        if preserve_operand:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [left]))
                        else:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'const', res_ty, (), {'value': False}))
                    else:
                        raw_blocks[cur].terminator = {
                            'kind': 'branch', 'targets': [short_b, rhs_b],
                            'exceptional_targets': [exc_target] if exc_target else [],
                            'value': left, 'attrs': sc_attrs,
                        }
                        if preserve_operand:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [left]))
                        else:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'const', res_ty, (), {'value': True}))
                    raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    right, rhs_end = lower_expr(e.right, rhs_b, exc_target)
                    raw_blocks[rhs_end].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [right]))
                    raw_blocks[rhs_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    return f'$var:{tmp_var}', join_b
                left, cur = lower_expr(e.left, cur, exc_target)
                right, cur = lower_expr(e.right, cur, exc_target)
                dst = fresh()
                if e.op in _CMP_ALIASES:
                    signed = is_signed_int(_uir_type_to_lir(e.left.ty, contract)['kind'])
                    raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [left, right], {'operator': _CMP_ALIASES[e.op], 'signed': signed}))
                else:
                    op_name = _BINOP_ALIASES.get(e.op, e.op)
                    ov = contract['signed_overflow'] if is_signed_int(et['kind']) else contract['unsigned_overflow']
                    attrs: dict[str, Any] = {'operator': op_name, 'overflow': ov}
                    if op_name in ('div', 'fdiv', 'rem'):
                        attrs['division'] = 'floor' if op_name == 'fdiv' else contract['division_mode']
                        attrs['invalid_division'] = contract['invalid_division']
                    if op_name in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = contract['shift_semantics']
                    raw_blocks[cur].instructions.append(make_inst(dst, 'binop', et, [left, right], attrs))
                return dst, cur
            if isinstance(e, ir.Ternary):
                cond, cur = lower_expr(e.cond, cur, exc_target)
                yes_b, no_b, join_b = new_block(), new_block(), new_block()
                tmp_var = fresh('ter_')
                var_types[tmp_var] = et
                raw_blocks[cur].terminator = {
                    'kind': 'branch', 'targets': [yes_b, no_b],
                    'exceptional_targets': [exc_target] if exc_target else [],
                    'value': cond,
                    'attrs': {'ternary': True, 'result_var': tmp_var, 'join_block': join_b},
                }
                yv, ye = lower_expr(e.then_expr, yes_b, exc_target)
                raw_blocks[ye].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', et, [yv]))
                raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                nv, ne = lower_expr(e.else_expr, no_b, exc_target)
                raw_blocks[ne].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', et, [nv]))
                raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return f'$var:{tmp_var}', join_b
            if isinstance(e, ir.Cast):
                val, cur = lower_expr(e.expr, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'cast', et, [val],
                    {'from_type': _uir_type_to_lir(e.expr.ty, contract)['kind'], 'checked': contract['signed_overflow'] == 'checked'},
                ))
                return dst, cur
            if isinstance(e, (ir.Call, ir.StaticCall)):
                is_static = isinstance(e, ir.StaticCall)
                callee = e.callee if not is_static else f'{e.owner}.{e.method}'
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                call_attrs: dict[str, Any] = {
                    'callee': callee, 'signature': '', 'external': callee not in known_funcs,
                    'call_kind': 'static' if is_static else 'func',
                }
                if is_static:
                    call_attrs['owner'] = e.owner
                    call_attrs['method'] = e.method
                raw_blocks[cur].instructions.append(make_inst(dst, 'call', et, arg_ids, call_attrs))
                return dst, cur
            if isinstance(e, ir.MethodCall):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'call', et, [recv, *arg_ids],
                    {'callee': f'.{e.method}', 'signature': '', 'external': True, 'call_kind': 'method', 'method': e.method},
                ))
                return dst, cur
            if isinstance(e, ir.FieldAccess):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'load', et, [recv],
                    {'field': e.field_name, 'null_checked': contract['null_deref'] in ('exception', 'panic')},
                ))
                return dst, cur
            if isinstance(e, ir.Index):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                idx_id, cur = lower_expr(e.index, cur, exc_target)
                dst = fresh()
                bc = contract['bounds_check'] != 'unchecked_ub'
                nw = contract['bounds_check'] == 'negative_wrap_then_exception'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'load', et, [recv, idx_id],
                    {'null_checked': contract['null_deref'] in ('exception', 'panic'), 'bounds_checked': bc, 'negative_wrap': nw},
                ))
                return dst, cur
            if isinstance(e, ir.Slice):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                arg_ids = [recv]
                for part in (e.start, e.stop, e.step):
                    if part is not None:
                        pid, cur = lower_expr(part, cur, exc_target)
                        arg_ids.append(pid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'clone', et, arg_ids,
                    {
                        'deep': True,
                        'site': fresh_site('slice'),
                        'slice': True,
                        'has_start': e.start is not None,
                        'has_stop': e.stop is not None,
                        'has_step': e.step is not None,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.ListLit):
                item_ids = []
                for item in e.items:
                    iid, cur = lower_expr(item, cur, exc_target)
                    item_ids.append(iid)
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, item_ids,
                    {
                        'alloc_kind': 'list',
                        'site': fresh_site('list'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'vec',
                        'elem_type': _uir_type_to_lir(e.elem_ty, contract),
                        'count': len(item_ids),
                        'ownership': own,
                        'fallible': False,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.DictLit):
                pair_ids = []
                for k, v in e.pairs:
                    kid, cur = lower_expr(k, cur, exc_target)
                    vid, cur = lower_expr(v, cur, exc_target)
                    pair_ids.extend((kid, vid))
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, pair_ids,
                    {
                        'alloc_kind': 'dict',
                        'site': fresh_site('dict'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'map',
                        'key_type': _uir_type_to_lir(e.key_ty, contract),
                        'elem_type': _uir_type_to_lir(e.val_ty, contract),
                        'count': len(e.pairs),
                        'ownership': own,
                        'fallible': False,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.TupleLit):
                item_ids = []
                for item in e.items:
                    iid, cur = lower_expr(item, cur, exc_target)
                    item_ids.append(iid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'intrinsic', et, item_ids, {'name': 'tuple_make'}))
                return dst, cur
            if isinstance(e, ir.NewStruct):
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                for _, v in sorted(e.named_args.items()):
                    vid, cur = lower_expr(v, cur, exc_target)
                    arg_ids.append(vid)
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, arg_ids,
                    {
                        'alloc_kind': 'struct',
                        'struct_name': e.struct_name,
                        'site': fresh_site(f'struct_{e.struct_name}'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'struct',
                        'elem_type': container_type('struct', (), e.struct_name),
                        'count': 1,
                        'ownership': own,
                        'fallible': False,
                        **({'named_arg_keys': sorted(e.named_args.keys())} if e.named_args else {}),
                    },
                ))
                return dst, cur
            if isinstance(e, ir.Intrinsic):
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                if e.name in _CONTAINER_MUT_MAP and arg_ids:
                    raw_blocks[cur].instructions.append(make_inst(
                        dst, 'mutate_container', et, arg_ids,
                        {
                            'mutation': _CONTAINER_MUT_MAP[e.name],
                            'bounds_checked': contract['bounds_check'] != 'unchecked_ub',
                            'negative_wrap': contract['bounds_check'] == 'negative_wrap_then_exception',
                        },
                    ))
                elif e.name == 'list_copy' and arg_ids:
                    raw_blocks[cur].instructions.append(make_inst(
                        dst, 'clone', et, arg_ids[:1], {'deep': True, 'site': fresh_site('list_copy')},
                    ))
                else:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'intrinsic', et, arg_ids, {'name': e.name}))
                return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported UIR expression: {type(e).__name__}')

        def lower_stmts(stmts, cur: str | None, loop_ctx, exc_target: str | None) -> str | None:
            for st in stmts:
                if cur is None:
                    break
                if isinstance(st, ir.Decl):
                    dt = _uir_type_to_lir(st.ty, contract)
                    var_types[st.name] = dt
                    decl_attrs = {'decl': True, 'is_const': bool(st.is_const), 'had_init': st.init is not None}
                    if st.init is not None:
                        val_id, cur = lower_expr(st.init, cur, exc_target)
                        raw_blocks[cur].instructions.append(make_inst(f'$var:{st.name}', 'copy', dt, [val_id], decl_attrs))
                    else:
                        decl_attrs['value'] = None if is_handle_type(dt) else 0
                        raw_blocks[cur].instructions.append(make_inst(f'$var:{st.name}', 'const', dt, (), decl_attrs))
                elif isinstance(st, (ir.Assign, ir.AugAssign)):
                    if isinstance(st.target, ir.Var):
                        vt = var_types.get(st.target.name, _uir_type_to_lir(st.target.ty, contract))
                        if isinstance(st, ir.Assign):
                            rhs_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            cur_val, cur = lower_expr(st.target, cur, exc_target)
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            rhs_id = fresh()
                            op_name = _BINOP_ALIASES.get(st.op, st.op)
                            ov = contract['signed_overflow'] if is_signed_int(vt['kind']) else contract['unsigned_overflow']
                            raw_blocks[cur].instructions.append(make_inst(rhs_id, 'binop', vt, [cur_val, delta], {'operator': op_name, 'overflow': ov}))
                        if st.target.name in var_ref_set:
                            raw_blocks[cur].instructions.append(make_inst(None, 'store', scalar_type('void'), [f'$var:{st.target.name}', rhs_id], {'null_checked': False}))
                        else:
                            raw_blocks[cur].instructions.append(make_inst(f'$var:{st.target.name}', 'copy', vt, [rhs_id]))
                    elif isinstance(st.target, ir.Index):
                        recv, cur = lower_expr(st.target.receiver, cur, exc_target)
                        idx_id, cur = lower_expr(st.target.index, cur, exc_target)
                        if isinstance(st, ir.Assign):
                            val_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            old_id = fresh()
                            et = _uir_type_to_lir(st.target.ty, contract)
                            raw_blocks[cur].instructions.append(make_inst(old_id, 'load', et, [recv, idx_id], {'bounds_checked': contract['bounds_check'] != 'unchecked_ub'}))
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            val_id = fresh()
                            raw_blocks[cur].instructions.append(make_inst(val_id, 'binop', et, [old_id, delta], {'operator': _BINOP_ALIASES.get(st.op, st.op)}))
                        raw_blocks[cur].instructions.append(make_inst(
                            None, 'store', scalar_type('void'), [recv, idx_id, val_id],
                            {
                                'bounds_checked': contract['bounds_check'] != 'unchecked_ub',
                                'negative_wrap': contract['bounds_check'] == 'negative_wrap_then_exception',
                            },
                        ))
                    elif isinstance(st.target, ir.FieldAccess):
                        recv, cur = lower_expr(st.target.receiver, cur, exc_target)
                        if isinstance(st, ir.Assign):
                            val_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            old_id = fresh()
                            et = _uir_type_to_lir(st.target.ty, contract)
                            raw_blocks[cur].instructions.append(make_inst(old_id, 'load', et, [recv], {'field': st.target.field_name}))
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            val_id = fresh()
                            raw_blocks[cur].instructions.append(make_inst(val_id, 'binop', et, [old_id, delta], {'operator': _BINOP_ALIASES.get(st.op, st.op)}))
                        raw_blocks[cur].instructions.append(make_inst(
                            None, 'store', scalar_type('void'), [recv, val_id],
                            {'field': st.target.field_name, 'null_checked': contract['null_deref'] in ('exception', 'panic')},
                        ))
                elif isinstance(st, ir.If):
                    cond, cur = lower_expr(st.cond, cur, exc_target)
                    yes_b, no_b, join_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {
                        'kind': 'branch', 'targets': [yes_b, no_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {},
                    }
                    ye = lower_stmts(st.then_body, yes_b, loop_ctx, exc_target)
                    ne = lower_stmts(st.else_body, no_b, loop_ctx, exc_target)
                    for end in (ye, ne):
                        if end is not None:
                            raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = join_b if (ye is not None or ne is not None) else None
                elif isinstance(st, ir.While):
                    head_b, body_b, done_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cond, head_end = lower_expr(st.cond, head_b, exc_target)
                    raw_blocks[head_end].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, head_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = done_b
                elif isinstance(st, ir.DoWhile):
                    body_b, cond_b, done_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {
                        'kind': 'jump', 'targets': [body_b], 'exceptional_targets': [], 'value': None,
                        'attrs': {'do_while_entry': True, 'body_block': body_b, 'cond_block': cond_b, 'done_block': done_b},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, cond_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [cond_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cond, cond_end = lower_expr(st.cond, cond_b, exc_target)
                    raw_blocks[cond_end].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {'loop_kind': 'do_while', 'body_block': body_b},
                    }
                    cur = done_b
                elif isinstance(st, ir.ForRange):
                    vt = _uir_type_to_lir(st.var_ty, contract)
                    var_types[st.var] = vt
                    start_id, cur = lower_expr(st.start, cur, exc_target)
                    stop_id, cur = lower_expr(st.stop, cur, exc_target)
                    if st.step is not None:
                        step_id, cur = lower_expr(st.step, cur, exc_target)
                    else:
                        step_id = fresh()
                        raw_blocks[cur].instructions.append(make_inst(step_id, 'const', vt, (), {'value': 1}))
                    raw_blocks[cur].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [start_id]))
                    head_b, body_b, step_b, done_b = new_block(), new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cmp_id = fresh()
                    neg_step = (
                        isinstance(st.step, ir.Lit) and type(st.step.value) is int and st.step.value < 0
                    ) or (
                        isinstance(st.step, ir.Unary) and st.step.op == '-'
                        and isinstance(st.step.operand, ir.Lit) and type(st.step.operand.value) is int
                        and st.step.operand.value > 0
                    )
                    if neg_step:
                        cmp_op = 'ge' if st.inclusive else 'gt'
                    else:
                        cmp_op = 'le' if st.inclusive else 'lt'
                    cmp_attrs: dict[str, Any] = {'operator': cmp_op, 'signed': is_signed_int(vt['kind'])}
                    if st.step is not None and not isinstance(st.step, (ir.Lit, ir.Unary)):
                        cmp_attrs['step_mode'] = 'dynamic'
                    raw_blocks[head_b].instructions.append(make_inst(cmp_id, 'cmp', scalar_type('bool'), [f'$var:{st.var}', stop_id], cmp_attrs))
                    raw_blocks[head_b].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [],
                        'value': cmp_id,
                        'attrs': {'loop_kind': 'for_range', 'var': st.var, 'step_block': step_b, 'inclusive': bool(st.inclusive)},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, step_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [step_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    nxt_id = fresh()
                    raw_blocks[step_b].instructions.append(make_inst(nxt_id, 'binop', vt, [f'$var:{st.var}', step_id], {'operator': 'add', 'overflow': contract['signed_overflow']}))
                    raw_blocks[step_b].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [nxt_id]))
                    raw_blocks[step_b].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {'latch_of': head_b}}
                    cur = done_b
                elif isinstance(st, ir.ForEach):
                    iter_id, cur = lower_expr(st.iterable, cur, exc_target)
                    vt = _uir_type_to_lir(st.var_ty, contract)
                    var_types[st.var] = vt
                    idx_name = st.index_var or fresh('idx_')
                    var_types[idx_name] = scalar_type('i64')
                    z_id = fresh()
                    len_id = fresh()
                    raw_blocks[cur].instructions.append(make_inst(z_id, 'const', scalar_type('i64'), (), {'value': 0}))
                    raw_blocks[cur].instructions.append(make_inst(f'$var:{idx_name}', 'copy', scalar_type('i64'), [z_id]))
                    raw_blocks[cur].instructions.append(make_inst(len_id, 'intrinsic', scalar_type('i64'), [iter_id], {'name': 'list_len'}))
                    head_b, body_b, step_b, done_b = new_block(), new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cmp_id = fresh()
                    raw_blocks[head_b].instructions.append(make_inst(cmp_id, 'cmp', scalar_type('bool'), [f'$var:{idx_name}', len_id], {'operator': 'lt', 'signed': True}))
                    raw_blocks[head_b].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [],
                        'value': cmp_id,
                        'attrs': {'loop_kind': 'for_each', 'var': st.var, 'index_var': st.index_var, 'step_block': step_b},
                    }
                    elem_id = fresh()
                    raw_blocks[body_b].instructions.append(make_inst(elem_id, 'load', vt, [iter_id, f'$var:{idx_name}'], {'bounds_checked': True}))
                    raw_blocks[body_b].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [elem_id]))
                    body_end = lower_stmts(st.body, body_b, (done_b, step_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [step_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    one_id = fresh()
                    nxt_id = fresh()
                    raw_blocks[step_b].instructions.append(make_inst(one_id, 'const', scalar_type('i64'), (), {'value': 1}))
                    raw_blocks[step_b].instructions.append(make_inst(nxt_id, 'binop', scalar_type('i64'), [f'$var:{idx_name}', one_id], {'operator': 'add', 'overflow': contract['signed_overflow']}))
                    raw_blocks[step_b].instructions.append(make_inst(f'$var:{idx_name}', 'copy', scalar_type('i64'), [nxt_id]))
                    raw_blocks[step_b].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {'latch_of': head_b}}
                    cur = done_b
                elif isinstance(st, ir.TryCatch):
                    try_b, catch_b, join_b = new_block(), new_block(), new_block()
                    if st.catch_var:
                        var_types[st.catch_var] = scalar_type('str')
                    raw_blocks[cur].terminator = {
                        'kind': 'jump', 'targets': [try_b], 'exceptional_targets': [catch_b], 'value': None,
                        'attrs': {
                            'try_catch': True, 'catch_type': st.catch_type, 'catch_var': st.catch_var,
                            'join_block': join_b, 'has_finally': bool(st.finally_body),
                        },
                    }
                    try_end = lower_stmts(st.try_body, try_b, loop_ctx, catch_b)
                    if st.catch_var:
                        raw_blocks[catch_b].instructions.append(make_inst(f'$var:{st.catch_var}', 'const', scalar_type('str'), (), {'value': st.catch_type or 'Exception'}))
                    catch_end = lower_stmts(st.catch_body, catch_b, loop_ctx, exc_target)
                    for end in (try_end, catch_end):
                        if end is not None:
                            end = lower_stmts(st.finally_body, end, loop_ctx, exc_target)
                            if end is not None:
                                raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = join_b if (try_end is not None or catch_end is not None) else None
                elif isinstance(st, ir.Throw):
                    msg_id, cur = lower_expr(st.message, cur, exc_target)
                    raw_blocks[cur].terminator = {
                        'kind': 'throw', 'targets': [],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': msg_id, 'attrs': {'exc_type': st.exc_type},
                    }
                    cur = None
                elif isinstance(st, ir.Switch):
                    val_id, cur = lower_expr(st.expr, cur, exc_target)
                    done_b = new_block()
                    default_case = None
                    case_cur = cur
                    for case in st.cases:
                        if not case.values:
                            default_case = case
                            continue
                        body_b = new_block()
                        next_b = new_block()
                        cond_id = None
                        for cv in case.values:
                            cv_id, case_cur = lower_expr(cv, case_cur, exc_target)
                            eq_id = fresh()
                            raw_blocks[case_cur].instructions.append(make_inst(eq_id, 'cmp', scalar_type('bool'), [val_id, cv_id], {'operator': 'eq'}))
                            if cond_id is None:
                                cond_id = eq_id
                            else:
                                or_id = fresh()
                                raw_blocks[case_cur].instructions.append(make_inst(or_id, 'binop', scalar_type('bool'), [cond_id, eq_id], {'operator': 'lor'}))
                                cond_id = or_id
                        raw_blocks[case_cur].terminator = {'kind': 'branch', 'targets': [body_b, next_b], 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
                        end_b = lower_stmts(case.body, body_b, (done_b, loop_ctx[1] if loop_ctx else None), exc_target)
                        if end_b is not None:
                            raw_blocks[end_b].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                        case_cur = next_b
                    if default_case is not None:
                        end_b = lower_stmts(default_case.body, case_cur, (done_b, loop_ctx[1] if loop_ctx else None), exc_target)
                        if end_b is not None:
                            raw_blocks[end_b].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    else:
                        raw_blocks[case_cur].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = done_b
                elif isinstance(st, ir.Return):
                    if st.value is not None:
                        val_id, cur = lower_expr(st.value, cur, exc_target)
                        raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': val_id, 'attrs': {}}
                    else:
                        raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = None
                elif isinstance(st, ir.Break):
                    if loop_ctx is not None and loop_ctx[0] is not None:
                        raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [loop_ctx[0]], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                        cur = None
                    else:
                        raw_blocks[cur].instructions.append(make_inst(None, 'intrinsic', scalar_type('void'), (), {'name': 'switch_break'}))
                elif isinstance(st, ir.Continue) and loop_ctx is not None and loop_ctx[1] is not None:
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [loop_ctx[1]], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = None
                elif isinstance(st, ir.ExprStmt):
                    _, cur = lower_expr(st.expr, cur, exc_target)
                elif isinstance(st, ir.Print):
                    arg_ids = []
                    for a in st.args:
                        aid, cur = lower_expr(a, cur, exc_target)
                        arg_ids.append(aid)
                    raw_blocks[cur].instructions.append(make_inst(
                        None, 'print', scalar_type('void'), arg_ids,
                        {'newline': st.newline, 'stderr': st.stderr, 'sep': st.sep},
                    ))
                else:
                    raise core.SemanticError('LIR_INVALID', f'unsupported UIR statement: {type(st).__name__}')
            return cur

        entry = new_block()
        init_cur = entry
        if seed_constants and uir_mod.constants:
            for c in uir_mod.constants:
                if c.name not in param_names:
                    ct = _uir_type_to_lir(c.ty, contract)
                    var_types[c.name] = ct
                    val_id, init_cur = lower_expr(c.value, init_cur, None)
                    raw_blocks[init_cur].instructions.append(make_inst(f'$var:{c.name}', 'copy', ct, [val_id]))
        end = lower_stmts(ufn.body, init_cur, None, None)
        if end is not None:
            raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
        # Seed any referenced module-level constants (or external/class symbols) not shadowed by params/locals.
        defined_vars = set(param_names)
        referenced_vars: set[str] = set()
        for blk in raw_blocks.values():
            for inst in blk.instructions:
                iid = inst['id']
                if iid and iid.startswith('$var:'):
                    defined_vars.add(iid[5:])
                for a in inst['args']:
                    if a.startswith('$var:'):
                        referenced_vars.add(a[5:])
            tv = blk.terminator.get('value')
            if isinstance(tv, str) and tv.startswith('$var:'):
                referenced_vars.add(tv[5:])
        missing_vars = sorted(referenced_vars - defined_vars)
        if missing_vars:
            saved_insts = raw_blocks[entry].instructions
            raw_blocks[entry].instructions = []
            for vn in missing_vars:
                if not seed_constants and vn in const_map:
                    c = const_map[vn]
                    ct = _uir_type_to_lir(c.ty, contract)
                    var_types[vn] = ct
                    cid, _ = lower_expr(c.value, entry, None)
                    raw_blocks[entry].instructions.append(make_inst(f'$var:{vn}', 'copy', ct, [cid], {'seeded_const': True}))
                else:
                    st_ty = var_types.get(vn, scalar_type('any'))
                    var_types[vn] = st_ty
                    raw_blocks[entry].instructions.append(make_inst(f'$var:{vn}', 'const', st_ty, (), {'symbol': vn}))
            raw_blocks[entry].instructions.extend(saved_insts)
        fn_doc = _finalize_cfg_to_ssa(fn_name, params, ret_ty, contract, entry, raw_blocks, var_types)
        fn_doc['is_public'] = bool(getattr(ufn, 'is_public', True))
        fn_doc['is_static'] = bool(getattr(ufn, 'is_static', False))
        fn_doc['is_ctor'] = bool(getattr(ufn, 'is_ctor', False))
        for p_spec, p_uir in zip(fn_doc['parameters'], ufn.params):
            if p_uir.default is not None:
                ok, dval = _lir_const_value(p_uir.default)
                if ok:
                    p_spec['default'] = dval
        return fn_doc

    for ufn in uir_mod.functions:
        lir_funcs[ufn.name] = lower_func(ufn.name, ufn)
    for st in uir_mod.structs:
        for m in st.static_methods:
            name = f'{st.name}.{m.name}'
            lir_funcs[name] = lower_func(name, m)
        for m in st.methods:
            name = f'{st.name}.{m.name}'
            lir_funcs[name] = lower_func(name, m)
    if uir_mod.main_body and '__main__' not in lir_funcs:
        from universal_migrator.uir.nodes import T_VOID, UIRFunc
        main_fn = UIRFunc('__main__', [], T_VOID, list(uir_mod.main_body))
        lir_funcs['__main__'] = lower_func('__main__', main_fn, seed_constants=True)

    if not lir_funcs and not (constants or enums or structs):
        raise core.SemanticError('LIR_INVALID', 'UIRModule contains no functions or declarations to lower')
    module_flags = {
        'uses_cli': bool(uir_mod.uses_cli),
        'uses_files': bool(uir_mod.uses_files),
        'uses_math': bool(uir_mod.uses_math),
        'uses_regex': bool(uir_mod.uses_regex),
        'uses_json': bool(uir_mod.uses_json),
        'source_files': list(uir_mod.source_files),
        'resolutions': deepcopy(uir_mod.resolutions),
        'dispositions': deepcopy(getattr(uir_mod, 'dispositions', [])),
    }
    return make_lir_module(
        uir_mod.name, lir_funcs, contract,
        structs=structs, constants=constants, enums=enums, module_flags=module_flags,
    )


# ---------------------------------------------------------------------------
# Adapter 4: From managed_scalar_ir AST JSON
# ---------------------------------------------------------------------------

_MANAGED_BINOPS = {
    'PLUS': 'add', 'MINUS': 'sub', 'MULTIPLY': 'mul', 'DIVIDE': 'div', 'REMAINDER': 'rem',
    'LEFT_SHIFT': 'shl', 'RIGHT_SHIFT': 'shr', 'UNSIGNED_RIGHT_SHIFT': 'ushr',
    'AND': 'and', 'OR': 'or', 'XOR': 'xor',
    'CONDITIONAL_AND': 'land', 'CONDITIONAL_OR': 'lor',
    'EQUAL_TO': 'eq', 'NOT_EQUAL_TO': 'ne', 'LESS_THAN': 'lt',
    'GREATER_THAN': 'gt', 'LESS_THAN_EQUAL': 'le', 'GREATER_THAN_EQUAL': 'ge',
}
_MANAGED_TYPES = {'boolean': 'bool', 'int': 'i32', 'long': 'i64'}


def from_managed_scalar_ast(
    ast_node: dict[str, Any],
    *,
    language: str = 'java',
    func_name: str = 'main',
) -> dict[str, Any]:
    """Lift a normalized managed scalar AST (javac/Roslyn schema) into umig-lir-v1."""
    if language not in ('java', 'csharp'):
        raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar language: {language!r}')
    contract = contract_for_language(language)
    raw_blocks: dict[str, _RawBlock] = {}
    var_types: dict[str, dict[str, Any]] = {}
    scope_stack: list[dict[str, str]] = [{}]
    tmp = 0
    scope_counter = 0

    def new_block() -> str:
        b = f'b{len(raw_blocks)}'
        raw_blocks[b] = _RawBlock(b)
        return b

    def fresh(prefix: str = '_j') -> str:
        nonlocal tmp
        tmp += 1
        return f'{prefix}{tmp}'

    def resolve_var(name: str) -> str:
        for frame in reversed(scope_stack):
            if name in frame:
                return frame[name]
        return name

    def declare_var(name: str, vt: dict[str, Any]) -> str:
        nonlocal scope_counter
        if name in var_types:
            scope_counter += 1
            scoped = f'{name}__s{scope_counter}'
        else:
            scoped = name
        scope_stack[-1][name] = scoped
        var_types[scoped] = vt
        return scoped

    def mtype(node: dict[str, Any]) -> dict[str, Any]:
        tname = node.get('type', 'int')
        if tname not in _MANAGED_TYPES:
            raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar type: {tname!r}')
        return scalar_type(_MANAGED_TYPES[tname])

    def _is_java_static_member(node: dict[str, Any], owner: str) -> bool:
        children = node.get('children', [])
        return (
            node.get('kind') == 'MEMBER_SELECT'
            and len(children) == 1
            and children[0].get('binding_kind') == 'CLASS'
            and children[0].get('type') == 'java.lang.' + owner
        )

    def lower_expr(node: dict[str, Any], cur: str) -> tuple[str, str]:
        kind = node['kind']
        children = node.get('children', [])
        if kind in ('INT_LITERAL', 'LONG_LITERAL', 'BOOLEAN_LITERAL'):
            dst = fresh()
            val = (node['literal'] == 'true') if kind == 'BOOLEAN_LITERAL' else int(node['literal'])
            raw_blocks[cur].instructions.append(make_inst(dst, 'const', mtype(node), (), {'value': val}))
            return dst, cur
        if kind == 'IDENTIFIER':
            return f'$var:{resolve_var(node["name"])}', cur
        if kind == 'MEMBER_SELECT' and node.get('name') in ('MIN_VALUE', 'MAX_VALUE', 'SIZE', 'BYTES'):
            for owner, width in (('Integer', 32), ('Long', 64)):
                if _is_java_static_member(node, owner):
                    half = 1 << (width - 1)
                    vals = {
                        'MIN_VALUE': -half,
                        'MAX_VALUE': half - 1,
                        'SIZE': width,
                        'BYTES': width // 8,
                    }
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', mtype(node), (), {'value': vals[node['name']]}))
                    return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed member select: {node.get("name")!r}')
        if kind == 'METHOD_INVOCATION' and language == 'java' and children:
            method, *arguments = children
            owner = next((name for name in ('Math', 'Integer', 'Long') if _is_java_static_member(method, name)), None)
            if owner is not None:
                from java_integer_ops import BOX_ARITIES, MATH_ARITIES
                arities = MATH_ARITIES if owner == 'Math' else BOX_ARITIES
                mname = method.get('name', '')
                sel = node.get('selected_type', '')
                params = [p for p in sel.partition(')')[0].removeprefix('(').split(',') if p]
                if len(arguments) != arities.get(mname) or any(p not in ('int', 'long') for p in params):
                    raise core.SemanticError('LIR_INVALID', f'unsupported Java integer call: {node.get("signature", mname)!r}')
                arg_ids = []
                for arg in arguments:
                    aid, cur = lower_expr(arg, cur)
                    arg_ids.append(aid)
                width = 32 if mname == 'toIntExact' else max(32 if p == 'int' else 64 for p in params)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'intrinsic', mtype(node), arg_ids,
                    {'name': 'java_integer_api', 'api': mname, 'width': width},
                ))
                return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed method invocation: {node.get("signature", "")!r}')
        if kind in ('PARENTHESIZED', 'UNARY_PLUS'):
            return lower_expr(children[0], cur)
        if kind in ('UNARY_MINUS', 'BITWISE_COMPLEMENT', 'LOGICAL_COMPLEMENT'):
            val_id, cur = lower_expr(children[-1], cur)
            dst = fresh()
            op = {'UNARY_MINUS': '-', 'BITWISE_COMPLEMENT': '~', 'LOGICAL_COMPLEMENT': '!'}[kind]
            raw_blocks[cur].instructions.append(make_inst(dst, 'unary', mtype(node), [val_id], {'operator': op}))
            return dst, cur
        if kind == 'TYPE_CAST':
            val_id, cur = lower_expr(children[-1], cur)
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'cast', mtype(node), [val_id], {'checked': False}))
            return dst, cur
        if kind in ('CONDITIONAL_AND', 'CONDITIONAL_OR'):
            sc_op = '&&' if kind == 'CONDITIONAL_AND' else '||'
            left, cur = lower_expr(children[0], cur)
            rhs_b, short_b, join_b = new_block(), new_block(), new_block()
            tv = fresh('sc_')
            res_ty = scalar_type('bool')
            var_types[tv] = res_ty
            sc_attrs = {
                'short_circuit': sc_op, 'result_var': tv,
                'join_block': join_b, 'short_block': short_b, 'rhs_block': rhs_b,
            }
            if sc_op == '&&':
                raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [rhs_b, short_b], 'exceptional_targets': [], 'value': left, 'attrs': sc_attrs}
                raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', res_ty, (), {'value': False}))
            else:
                raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [short_b, rhs_b], 'exceptional_targets': [], 'value': left, 'attrs': sc_attrs}
                raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', res_ty, (), {'value': True}))
            raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            right, rhs_end = lower_expr(children[1], rhs_b)
            raw_blocks[rhs_end].instructions.append(make_inst(f'$var:{tv}', 'copy', res_ty, [right]))
            raw_blocks[rhs_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', join_b
        if kind in _MANAGED_BINOPS:
            # ``a + b + c + …`` leans left; walk that side in a loop so its length is not limited
            chain = [node]
            while chain[-1]['children'][0]['kind'] in _MANAGED_BINOPS:
                chain.append(chain[-1]['children'][0])
            l_id, cur = lower_expr(chain[-1]['children'][0], cur)
            for part in reversed(chain):
                op = _MANAGED_BINOPS[part['kind']]
                r_id, cur = lower_expr(part['children'][1], cur)
                dst = fresh()
                if op in _CMP_ALIASES:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [l_id, r_id], {'operator': op, 'signed': True}))
                else:
                    attrs: dict[str, Any] = {'operator': op, 'overflow': contract['signed_overflow']}
                    if op in ('div', 'rem'):
                        attrs['division'] = contract['division_mode']
                        attrs['invalid_division'] = contract['invalid_division']
                    if op in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = contract['shift_semantics']
                    raw_blocks[cur].instructions.append(make_inst(dst, 'binop', mtype(part), [l_id, r_id], attrs))
                l_id = dst
            return l_id, cur
        if kind == 'CONDITIONAL_EXPRESSION':
            c_id, cur = lower_expr(children[0], cur)
            y_b, n_b, j_b = new_block(), new_block(), new_block()
            tv = fresh('ter_')
            vt = mtype(node)
            var_types[tv] = vt
            raw_blocks[cur].terminator = {
                'kind': 'branch', 'targets': [y_b, n_b], 'exceptional_targets': [], 'value': c_id,
                'attrs': {'ternary': True, 'result_var': tv, 'join_block': j_b},
            }
            yv, ye = lower_expr(children[1], y_b)
            raw_blocks[ye].instructions.append(make_inst(f'$var:{tv}', 'copy', vt, [yv]))
            raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            nv, ne = lower_expr(children[2], n_b)
            raw_blocks[ne].instructions.append(make_inst(f'$var:{tv}', 'copy', vt, [nv]))
            raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', j_b
        raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar expr: {kind!r}')

    def lower_stmt(node: dict[str, Any], cur: str) -> str:
        kind = node['kind']
        children = node.get('children', [])
        if kind == 'BLOCK':
            scope_stack.append({})
            try:
                for child in children:
                    cur = lower_stmt(child, cur)
            finally:
                scope_stack.pop()
            return cur
        if kind == 'VARIABLE':
            parts = [c for c in children if c['kind'] != 'MODIFIERS']
            vt = mtype(node)
            val_id, cur = lower_expr(parts[-1], cur)
            vname = declare_var(node['name'], vt)
            raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', vt, [val_id], {'decl': True, 'had_init': True}))
            return cur
        if kind == 'EXPRESSION_STATEMENT':
            expr = children[0]
            ek = expr['kind']
            ech = expr.get('children', [])
            if ek == 'METHOD_INVOCATION':
                if ech and ech[0].get('kind') == 'MEMBER_SELECT':
                    mname = ech[0].get('name', 'println')
                    arg_nodes = ech[1:]
                else:
                    mname = expr.get('name', 'WriteLine')
                    arg_nodes = ech
                args = []
                for arg in arg_nodes:
                    aid, cur = lower_expr(arg, cur)
                    args.append(aid)
                newline = mname in ('println', 'WriteLine')
                raw_blocks[cur].instructions.append(make_inst(
                    None, 'print', scalar_type('void'), args,
                    {'newline': newline, 'stderr': False, 'sep': ''},
                ))
                return cur
            if ek == 'ASSIGNMENT':
                vname = resolve_var(ech[0]['name'])
                val_id, cur = lower_expr(ech[1], cur)
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', var_types[vname], [val_id]))
                return cur
            op_key = 'PLUS' if ek in ('PREFIX_INCREMENT', 'POSTFIX_INCREMENT') else (
                'MINUS' if ek in ('PREFIX_DECREMENT', 'POSTFIX_DECREMENT') else ek.removesuffix('_ASSIGNMENT')
            )
            if op_key in _MANAGED_BINOPS:
                vname = resolve_var(ech[0]['name'])
                vt = var_types[vname]
                if len(ech) == 2:
                    rhs, cur = lower_expr(ech[1], cur)
                else:
                    rhs = fresh()
                    raw_blocks[cur].instructions.append(make_inst(rhs, 'const', vt, (), {'value': 1}))
                res = fresh()
                raw_blocks[cur].instructions.append(make_inst(res, 'binop', vt, [f'$var:{vname}', rhs], {'operator': _MANAGED_BINOPS[op_key], 'overflow': contract['signed_overflow']}))
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', vt, [res]))
                return cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed expr statement: {ek!r}')
        if kind == 'IF':
            cond, cur = lower_expr(children[0], cur)
            y_b, n_b, j_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [y_b, n_b], 'exceptional_targets': [], 'value': cond, 'attrs': {}}
            ye = lower_stmt(children[1], y_b)
            raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            ne = lower_stmt(children[2], n_b) if len(children) == 3 else n_b
            raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return j_b
        if kind == 'WHILE_LOOP':
            h_b, b_b, d_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [h_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            cond, he = lower_expr(children[0], h_b)
            raw_blocks[he].terminator = {'kind': 'branch', 'targets': [b_b, d_b], 'exceptional_targets': [], 'value': cond, 'attrs': {'loop_kind': 'while'}}
            be = lower_stmt(children[1], b_b)
            raw_blocks[be].terminator = {'kind': 'jump', 'targets': [h_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return d_b
        raise core.SemanticError('LIR_INVALID', f'unsupported managed statement: {kind!r}')

    entry = new_block()
    end = lower_stmt(ast_node, entry)
    raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
    fn = _finalize_cfg_to_ssa(func_name, [], scalar_type('void'), contract, entry, raw_blocks, var_types)
    return make_lir_module(func_name, {func_name: fn}, contract)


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
    return ('ok', u >> b)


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
# Sound, Contract-Aware Optimizer
# ---------------------------------------------------------------------------

def _is_pure_removable(inst: dict[str, Any]) -> bool:
    return inst['effects'] == ['pure'] and inst['op'] in ('const', 'copy', 'unary', 'binop', 'cmp', 'cast', 'select')


def optimize_lir(lir_mod: dict[str, Any]) -> dict[str, Any]:
    """Run sound, contract-preserving LIR optimizations (never removes memory/trap/alias ops)."""
    validate_lir_module(lir_mod)
    mod = deepcopy(lir_mod)

    for fn in mod['functions'].values():
        contract = fn['contract']
        # Build SSA types table
        ssa_types: dict[str, dict[str, Any]] = {p['id']: p['type'] for p in fn['parameters']}
        for blk in fn['blocks'].values():
            for phi in blk['phis']:
                ssa_types[phi['id']] = phi['type']
            for inst in blk['instructions']:
                if inst['id'] is not None:
                    ssa_types[inst['id']] = inst['type']

        consts: dict[str, tuple[dict[str, Any], Any]] = {}
        scalar_copies: dict[str, str] = {}

        def resolve(sid: str) -> str:
            seen: set[str] = set()
            while sid in scalar_copies and sid not in seen:
                seen.add(sid)
                sid = scalar_copies[sid]
            return sid

        # Pass 1: Constant folding, algebraic identities, pure scalar copy propagation
        for blk in fn['blocks'].values():
            new_insts: list[dict[str, Any]] = []
            for inst in blk['instructions']:
                inst = deepcopy(inst)
                inst['args'] = [resolve(a) for a in inst['args']]
                op = inst['op']
                it = inst['type']
                ik = it['kind']
                attrs = inst['attrs']
                iid = inst['id']

                if op == 'const' and iid is not None:
                    consts[iid] = (it, attrs.get('value'))
                elif op == 'copy' and iid is not None and len(inst['args']) == 1:
                    src = inst['args'][0]
                    # NEVER propagate pointer/reference provenance copies or named source variables
                    # (mutating intrinsics like post_inc and structured loop/ternary emitters rely on them).
                    is_named_var = ':v:' in iid
                    if (not is_named_var
                            and not is_reference_like_type(it)
                            and not is_reference_like_type(ssa_types.get(src, {}))):
                        scalar_copies[iid] = src
                        if src in consts:
                            consts[iid] = consts[src]
                elif op == 'unary' and len(inst['args']) == 1 and inst['args'][0] in consts:
                    _, cv = consts[inst['args'][0]]
                    uop = attrs.get('operator')
                    if uop == '!' and type(cv) is bool:
                        inst = make_inst(iid, 'const', scalar_type('bool'), (), {'value': not cv})
                        if iid:
                            consts[iid] = (inst['type'], not cv)
                    elif uop == '-' and type(cv) is int and ik in INT_KINDS:
                        if fits_int(-cv, ik):
                            inst = make_inst(iid, 'const', it, (), {'value': -cv})
                            if iid:
                                consts[iid] = (it, -cv)
                elif op == 'binop' and len(inst['args']) == 2:
                    a, b = inst['args']
                    bop = attrs.get('operator')
                    ov = attrs.get('overflow', contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow'])
                    if a in consts and b in consts and ik in INT_KINDS:
                        _, av = consts[a]
                        _, bv = consts[b]
                        if type(av) is int and type(bv) is int:
                            folded = None
                            if bop in ('add', 'sub', 'mul'):
                                st, res = apply_int_arith(bop, av, bv, ik, ov)
                                if st == 'ok':
                                    folded = res
                            elif bop in ('and', 'or', 'xor'):
                                raw = av & bv if bop == 'and' else (av | bv if bop == 'or' else av ^ bv)
                                if fits_int(raw, ik):
                                    folded = raw
                            elif bop in ('div', 'fdiv', 'rem') and bv != 0:
                                if not (is_signed_int(ik) and av == _INT_BOUNDS[ik][0] and bv == -1):
                                    dmode = attrs.get('division', contract['division_mode'])
                                    st, res = apply_int_div(bop, av, bv, ik, dmode, attrs.get('invalid_division', contract['invalid_division']))
                                    if st == 'ok':
                                        folded = res
                            if folded is not None and fits_int(folded, ik):
                                inst = make_inst(iid, 'const', it, (), {'value': folded})
                                if iid:
                                    consts[iid] = (it, folded)
                    # Algebraic identities (pure, overflow-safe)
                    if inst['op'] == 'binop' and ik in INT_KINDS:
                        if bop == 'add' and b in consts and consts[b][1] == 0:
                            inst = make_inst(iid, 'copy', it, [a])
                            if iid:
                                scalar_copies[iid] = a
                        elif bop == 'add' and a in consts and consts[a][1] == 0:
                            inst = make_inst(iid, 'copy', it, [b])
                            if iid:
                                scalar_copies[iid] = b
                        elif bop == 'sub' and b in consts and consts[b][1] == 0:
                            inst = make_inst(iid, 'copy', it, [a])
                            if iid:
                                scalar_copies[iid] = a
                        elif bop == 'mul' and b in consts and consts[b][1] == 1:
                            inst = make_inst(iid, 'copy', it, [a])
                            if iid:
                                scalar_copies[iid] = a
                        elif bop == 'mul' and a in consts and consts[a][1] == 1:
                            inst = make_inst(iid, 'copy', it, [b])
                            if iid:
                                scalar_copies[iid] = b
                        elif bop in ('or', 'xor') and b in consts and consts[b][1] == 0:
                            inst = make_inst(iid, 'copy', it, [a])
                            if iid:
                                scalar_copies[iid] = a
                        elif bop in ('and', 'or') and a == b:
                            inst = make_inst(iid, 'copy', it, [a])
                            if iid:
                                scalar_copies[iid] = a
                elif op == 'cmp' and len(inst['args']) == 2:
                    a, b = inst['args']
                    cop = attrs.get('operator')
                    if a in consts and b in consts:
                        _, av = consts[a]
                        _, bv = consts[b]
                        if type(av) is int and type(bv) is int:
                            res = {'eq': av == bv, 'ne': av != bv, 'lt': av < bv, 'le': av <= bv, 'gt': av > bv, 'ge': av >= bv}[cop]
                            inst = make_inst(iid, 'const', scalar_type('bool'), (), {'value': res})
                            if iid:
                                consts[iid] = (inst['type'], res)
                new_insts.append(inst)
            blk['instructions'] = new_insts
            tval = blk['terminator'].get('value')
            if tval is not None:
                blk['terminator']['value'] = resolve(tval)

        # Update phi inputs for resolved scalar copies
        for blk in fn['blocks'].values():
            for phi in blk['phis']:
                phi['inputs'] = {p: resolve(v) for p, v in phi['inputs'].items()}

        # Pass 2: Dead pure instruction elimination (iterated to fixpoint)
        changed = True
        while changed:
            changed = False
            used: set[str] = set()
            for blk in fn['blocks'].values():
                for phi in blk['phis']:
                    used.update(phi['inputs'].values())
                for inst in blk['instructions']:
                    used.update(inst['args'])
                tval = blk['terminator'].get('value')
                if tval is not None:
                    used.add(tval)
            for blk in fn['blocks'].values():
                kept = []
                for inst in blk['instructions']:
                    if inst['id'] is not None and inst['id'] not in used and _is_pure_removable(inst):
                        changed = True
                        continue
                    kept.append(inst)
                blk['instructions'] = kept

    return _finalize_lir_module(mod)


# ---------------------------------------------------------------------------
# Sound Target Lowering (Native <-> Managed Contract & Memory Adaptation)
# ---------------------------------------------------------------------------

def lower_lir_for_target(
    lir_mod: dict[str, Any],
    target_contract: dict[str, str],
    *,
    memory_strategy: str = 'auto',
) -> dict[str, Any]:
    """Lower LIR from source_contract to target_contract with explicit semantic guards."""
    from compiler_pipeline.memory_model import analyze_lir_memory

    validate_lir_module(lir_mod)
    tc = validate_contract(target_contract)
    sc = lir_mod['source_contract']
    lowered = deepcopy(lir_mod)
    lowered['target_contract'] = tc

    for fn in lowered['functions'].values():
        mem = analyze_lir_memory(fn)
        single_owner = set(mem['single_owner_sites'])
        aliased = set(mem['aliased_sites'])
        escaping = set(mem['escaping_sites'])
        mutated = set(mem['mutated_sites'])

        for p in fn['parameters']:
            if is_reference_like_type(p['type']):
                if tc['runtime_model'] == 'managed':
                    p['ownership'] = 'gc_shared'
                elif p.get('ownership') in ('gc_shared', 'value'):
                    p['ownership'] = 'shared'

        for blk in fn['blocks'].values():
            new_insts: list[dict[str, Any]] = []
            for inst in blk['instructions']:
                op = inst['op']
                attrs = dict(inst['attrs'])
                it = deepcopy(inst['type'])

                if op == 'binop':
                    bop = attrs.get('operator')
                    # Preserve source overflow variant explicitly
                    src_ov = attrs.get('overflow')
                    if src_ov is None:
                        src_ov = sc['signed_overflow'] if is_signed_int(it['kind']) else sc['unsigned_overflow']
                    attrs['overflow'] = src_ov
                    # Preserve source division mode explicitly
                    if bop in ('div', 'fdiv', 'rem'):
                        attrs['division'] = 'floor' if bop == 'fdiv' else sc['division_mode']
                        attrs['invalid_division'] = sc['invalid_division']
                    # Preserve source shift mode explicitly
                    if bop in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = sc['shift_semantics']
                    # Insert explicit overflow_check when source checks overflow and target defaults to wrapping/UB
                    tgt_ov = tc['signed_overflow'] if is_signed_int(it['kind']) else tc['unsigned_overflow']
                    if bop in ('add', 'sub', 'mul') and is_int_kind(it['kind']) and src_ov == 'checked' and tgt_ov != 'checked':
                        fail_mode = 'panic' if tc['runtime_model'] == 'native' else ('trap' if sc['runtime_model'] == 'managed' else 'exception')
                        new_insts.append(make_inst(
                            None, 'overflow_check', scalar_type('void'), list(inst['args']),
                            {'operator': bop, 'on_fail': fail_mode},
                        ))
                    inst = make_inst(inst['id'], op, it, inst['args'], attrs, inst['effects'])

                elif op == 'alloc':
                    site = attrs['site']
                    region = attrs['region']
                    if memory_strategy == 'auto':
                        if tc['runtime_model'] == 'managed':
                            region = 'gc_heap'
                            own = 'gc_shared'
                        else:
                            # Native target (e.g., Rust / C++): choose ownership soundly!
                            if site in single_owner and site not in escaping and site not in aliased:
                                region = 'heap'
                                own = 'unique'
                            elif site in aliased or (site in mutated and site in escaping):
                                # Aliased or externally mutated sites MUST use arena/shared handle
                                region = 'arena' if tc['aliasing_model'] == 'xor_mutability' else 'heap'
                                own = 'shared'
                            elif attrs.get('ownership') == 'gc_shared':
                                region = 'arena' if tc['aliasing_model'] == 'xor_mutability' else 'heap'
                                own = 'shared'
                            else:
                                own = 'unique' if tc['memory_management'] in ('raii', 'ownership_borrow') else 'raw'
                        attrs['region'] = region
                        attrs['ownership'] = own
                        if is_handle_type(it):
                            it['region'] = region
                            it['ownership'] = own
                    inst = make_inst(inst['id'], op, it, inst['args'], attrs, inst['effects'])

                elif op in ('load', 'store', 'mutate_container'):
                    if sc['null_deref'] in ('exception', 'panic') and attrs.get('null_checked'):
                        attrs['null_checked'] = True
                    if sc['bounds_check'] != 'unchecked_ub' and attrs.get('bounds_checked'):
                        attrs['bounds_checked'] = True
                        if sc['bounds_check'] == 'negative_wrap_then_exception':
                            attrs['negative_wrap'] = True
                    inst = make_inst(inst['id'], op, it, inst['args'], attrs, inst['effects'])

                elif op == 'clone' and tc['runtime_model'] == 'managed':
                    attrs['region'] = 'gc_heap'
                    attrs['ownership'] = 'gc_shared'
                    if is_handle_type(it):
                        it['region'] = 'gc_heap'
                        it['ownership'] = 'gc_shared'
                    inst = make_inst(inst['id'], op, it, inst['args'], attrs, inst['effects'])

                new_insts.append(inst)
            blk['instructions'] = new_insts

        if sc['memory_management'] == 'gc' and tc['memory_management'] in ('raii', 'ownership_borrow'):
            blocks = fn['blocks']
            def _succs(b: str) -> tuple[str, ...]:
                t = blocks[b]['terminator']
                exc = t.get('exceptional_targets', [])
                return (*t['targets'], *exc) if exc else tuple(t['targets'])
            _, _, _, tin, tout, _ = dominator_tree(
                fn['entry'], _succs, lambda b: blocks[b]['predecessors'], compute_df=False
            )
            returned_ids = {
                blk['terminator']['value']
                for blk in blocks.values()
                if blk['terminator']['kind'] == 'return' and blk['terminator'].get('value')
            }
            ext_escaped_sites: set[str] = set()
            pts = mem.get('points_to', {})
            for blk in blocks.values():
                for inst in blk['instructions']:
                    if inst['op'] == 'call' and inst['attrs'].get('external'):
                        for a in inst['args']:
                            ext_escaped_sites.update(pts.get(a, ()))
                    elif inst['op'] == 'escape':
                        for a in inst['args']:
                            ext_escaped_sites.update(pts.get(a, ()))
            for value in returned_ids:   # also what is returned under another name
                ext_escaped_sites.update(pts.get(value, ()))
            unique_allocs: list[tuple[str, str, str]] = []
            for bname, blk in blocks.items():
                for inst in blk['instructions']:
                    if (inst['op'] == 'alloc' and inst['id'] is not None
                            and inst['attrs'].get('region') == 'heap'
                            and inst['attrs'].get('ownership') in ('unique', 'shared')
                            and inst['attrs']['site'] not in ext_escaped_sites
                            and inst['id'] not in returned_ids):
                        unique_allocs.append((bname, inst['id'], inst['attrs']['site']))
            if unique_allocs:
                for bname, blk in blocks.items():
                    if blk['terminator']['kind'] in ('return', 'throw'):
                        tb = tin[bname]
                        for alloc_b, alloc_id, site in unique_allocs:
                            if tin[alloc_b] <= tb <= tout[alloc_b]:
                                blk['instructions'].append(make_inst(
                                    None, 'drop', scalar_type('void'), [alloc_id],
                                    {'site': site, 'raii_auto': True},
                                ))

    return _finalize_lir_module(lowered)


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
