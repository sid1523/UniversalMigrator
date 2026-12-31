"""IR transformation verifier and semantic-variant checker for umig-lir-v1.

Pure-Python deterministic verification works with zero optional dependencies:
  1. Static semantic-variant preservation matrix (overflow, division, shifts,
     short-circuit/traps, null/bounds/exceptions, and memory-model equivalence).
  2. Normalized symbolic DAG equivalence for acyclic/structured functions.
  3. Automatic Z3 SMT escalation (QF_BV via compiler_pipeline.smt.run_z3) when
     z3-solver / libz3 is installed.
  4. Deterministic reference LIR interpreter (exhaustive finite-domain proof
     for small bounded inputs, boundary differential testing otherwise).
  5. Shared pipeline orchestration helpers (verify_lir_lowering_pipeline and
     verify_uir_pipeline) used by UIR pipeline and CLI entry points.
"""
from __future__ import annotations

from collections.abc import Callable
from itertools import product
import operator
from typing import Any, NoReturn

from compiler_pipeline.lir import (
    LIR_SCHEMA,
    apply_int_arith,
    apply_int_div,
    apply_int_shift,
    contract_for_language,
    effective_binop_semantics,
    from_uir,
    int_bounds,
    int_width,
    is_handle_type,
    is_int_kind,
    is_signed_int,
    lir_semantic_digest,
    lower_lir_for_target,
    optimize_lir,
    validate_lir_module,
    wrap_int,
)
from compiler_pipeline.memory_model import verify_memory_equivalence

IR_VERIFY_SCHEMA = 'umig-ir-verification-v1'
IR_VERIFY_VERSION = 1

_VERIFY_LIMITATIONS = (
    'pure-Python symbolic DAG + optional Z3 QF_BV SMT + deterministic reference interpreter',
    'unbounded loops and external FFI calls are checked on bounded/corner-case vectors, not universally proved',
    'concurrency/atomics and floating-point rounding environment differences remain outside this verifier',
)


class _EvalTrap(Exception):
    """Internal control-flow signal for trap/exception/UB handling in the reference interpreter."""
    __slots__ = ('status', 'kind')

    def __init__(self, status: str, kind: str):
        self.status = status
        self.kind = kind


class _Unsupported(Exception):
    """An operation this interpreter does not model. Unlike a trap, no handler sees it."""


# ---------------------------------------------------------------------------
# Reference LIR Interpreter (supports scalars, heap, aliasing, containers, exceptions)
# ---------------------------------------------------------------------------

# Each interpreted call uses one Python frame, and Python stops at about 1000.
MAX_CALL_DEPTH = 400

_ARITH = {'add': operator.add, 'sub': operator.sub, 'mul': operator.mul}
_BITWISE = {'and': operator.and_, 'or': operator.or_, 'xor': operator.xor}
_COMPARE = {'eq': operator.eq, 'ne': operator.ne, 'lt': operator.lt, 'le': operator.le, 'gt': operator.gt}
_NO_EFFECT = frozenset({'assume_nonnull', 'assume_null', 'end_borrow', 'escape'})

_Step = Callable[[dict[str, Any]], Any]


def _ok(result: tuple[str, Any]) -> Any:
    if result[0] != 'ok':
        raise _EvalTrap(*result)
    return result[1]


def _js_str(val: Any) -> str:
    if isinstance(val, bool):
        return 'true' if val else 'false'
    return 'null' if val is None else str(val)


def _decode_unary(x: str, attrs: dict[str, Any], ik: str, contract: dict[str, str]) -> _Step:
    uop = attrs.get('operator')
    is_int = is_int_kind(ik)
    if uop == '!':
        return lambda env: not bool(env[x])
    if uop == '~':
        return (lambda env: wrap_int(~env[x], ik)) if is_int else (lambda env: ~env[x])
    if uop == '-':
        if not is_int:
            return lambda env: -env[x]
        ov = contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow']
        return lambda env: _ok(apply_int_arith('sub', 0, env[x], ik, ov))
    return lambda env: env[x]


def _decode_binop(x: str, y: str, attrs: dict[str, Any], ik: str, contract: dict[str, str]) -> _Step:
    bop = attrs['operator']
    is_int = is_int_kind(ik)
    if bop == 'land':
        return lambda env: bool(env[x]) and bool(env[y])
    if bop == 'lor':
        return lambda env: bool(env[x]) or bool(env[y])
    if bop in _BITWISE:
        raw_op = _BITWISE[bop]
        return (lambda env: wrap_int(raw_op(env[x], env[y]), ik)) if is_int else (lambda env: raw_op(env[x], env[y]))
    if bop in _ARITH and is_int:
        ov = attrs.get('overflow', contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow'])
        raw_op = _ARITH[bop]
        lo, hi = int_bounds(ik)

        def arith(env):
            a, b = env[x], env[y]
            if not (isinstance(a, int) and isinstance(b, int)):
                raise _EvalTrap('unsupported', f'{bop.upper()}_OF_TEXT')
            raw = raw_op(a, b)
            return raw if lo <= raw <= hi else _ok(apply_int_arith(bop, a, b, ik, ov))
        return arith
    if bop in ('div', 'fdiv', 'rem') and is_int:
        dmode = 'floor' if bop == 'fdiv' else attrs.get('division', contract['division_mode'])
        imode = attrs.get('invalid_division', contract['invalid_division'])
        return lambda env: _ok(apply_int_div(bop, env[x], env[y], ik, dmode, imode))
    if bop in ('shl', 'shr', 'ushr') and is_int:
        smode = attrs.get('shift_mode', contract['shift_semantics'])
        return lambda env: _ok(apply_int_shift(bop, env[x], env[y], ik, smode))

    def other(env):
        a, b = env[x], env[y]
        if bop == 'add':
            return f'{_js_str(a)}{_js_str(b)}' if isinstance(a, str) or isinstance(b, str) else a + b
        if bop == 'sub':
            return a - b
        if bop == 'mul':
            if (held := next((v for v in (a, b) if isinstance(v, (list, tuple, str, bytes, bytearray))), None)) is not None and any(
                    isinstance(v, int) and v * max(1, len(held)) > 1_000_000 for v in (a, b)):
                raise _EvalTrap('step_limit', 'LONG_REPETITION')
            return a * b
        if bop == 'div':
            if b == 0:
                raise _EvalTrap('exception', 'DIV_BY_ZERO')
            return a / b
        if bop == 'pow':
            return a ** b
        if bop in ('in', 'not_in') and isinstance(b, (str, bytes, list, tuple, dict, set)):
            return (a in b) == (bop == 'in')
        raise _Unsupported(f'BINOP_{bop}')
    return other


def _decode_cmp(x: str, y: str, cop: str, ik: str) -> _Step:
    compare = _COMPARE.get(cop, operator.ge)
    ordered = cop not in ('eq', 'ne')
    yes, no = (1, 0) if is_int_kind(ik) else (True, False)

    def cmp(env):
        a, b = env[x], env[y]
        if ordered and isinstance(a, str) != isinstance(b, str):
            raise _EvalTrap('unsupported', 'CMP_OF_TEXT_AND_NUMBER')
        return yes if compare(a, b) else no
    return cmp


def _decode_cast(x: str, attrs: dict[str, Any], ik: str) -> _Step:
    is_int = is_int_kind(ik)
    is_number = is_int or ik in ('f32', 'f64')
    lo, hi = int_bounds(ik) if is_int else (0, 0)

    def cast(env):
        v = env[x]
        if is_number and isinstance(v, str):
            raise _Unsupported('CAST_TEXT')
        if is_int and type(v) is int:
            if lo <= v <= hi:
                return v
            if attrs.get('checked'):
                raise _EvalTrap('exception', 'CAST_OVERFLOW')
            return wrap_int(v, ik)
        return bool(v) if ik == 'bool' else v
    return cast


def _decode_overflow_check(x: str, y: str, attrs: dict[str, Any]) -> _Step:
    bop = attrs.get('operator', 'add')
    raw_op = _ARITH.get(bop, operator.mul)
    lo, hi = int_bounds(attrs.get('int_kind', 'i64'))

    def check(env):
        a, b = env[x], env[y]
        if type(a) is int and type(b) is int and not (lo <= raw_op(a, b) <= hi):
            raise _EvalTrap('exception' if attrs.get('on_fail') == 'exception' else 'trap', f'OVERFLOW_{bop.upper()}')
    return check


def _decode_null_check(x: str, attrs: dict[str, Any]) -> _Step:
    def check(env):
        if env[x] is None:
            raise _EvalTrap('exception' if attrs.get('on_fail') == 'exception' else 'trap', 'NULL_DEREFERENCE')
    return check


def _decode_intrinsic(args: list[str], attrs: dict[str, Any]) -> _Step | None:
    name = attrs.get('name', '')
    if name == 'list_len':   # reads the heap
        return None
    if name in ('fdiv', 'fmod_py'):
        x, y = args[:2]
        divide = operator.floordiv if name == 'fdiv' else operator.mod

        def division(env):
            a, b = env[x], env[y]
            if b == 0:
                raise _EvalTrap('exception', 'DIV_BY_ZERO')
            return divide(a, b)
        return division
    if name == 'abs':
        return lambda env: abs(env[args[0]])
    if name in ('min', 'max'):
        pick = min if name == 'min' else max

        def extreme(env):
            vals = [env[a] for a in args]
            if len({isinstance(v, str) for v in vals}) > 1:   # a sample number given to a text parameter
                raise _EvalTrap('unsupported', f'{name.upper()}_OF_TEXT_AND_NUMBER')
            return pick(vals)
        return extreme
    if name == 'java_integer_api':
        from compiler_pipeline.native.java_integer_ops import _java_integer_api

        def java_api(env):
            try:
                return _java_integer_api(attrs['api'], int(attrs['width']), *[env[a] for a in args])
            except OverflowError:
                raise _EvalTrap('exception', 'JAVA_OVERFLOW')
            except ZeroDivisionError:
                raise _EvalTrap('exception', 'DIV_BY_ZERO')
        return java_api

    def unknown(env) -> NoReturn:
        raise _Unsupported(f'INTRINSIC_{name}')
    return unknown


def _decode(inst: dict[str, Any], contract: dict[str, str]) -> tuple[_Step | None, str | None]:
    """The computation of an instruction that only reads values, and the name its result gets."""
    op, args, attrs, ik = inst['op'], inst['args'], inst['attrs'], inst['type']['kind']
    if op == 'const':
        val = attrs.get('value')
        step = lambda env: val  # noqa: E731
    elif op in ('copy', 'borrow', 'field_ptr', 'index_ptr'):
        step = operator.itemgetter(args[0])
    elif op == 'unary':
        step = _decode_unary(args[0], attrs, ik, contract)
    elif op == 'binop':
        step = _decode_binop(args[0], args[1], attrs, ik, contract)
    elif op == 'cmp':
        step = _decode_cmp(args[0], args[1], attrs['operator'], ik)
    elif op == 'cast':
        step = _decode_cast(args[0], attrs, ik)
    elif op == 'select':
        test, yes, no = args[:3]
        step = lambda env: env[yes] if env[test] else env[no]  # noqa: E731
    elif op == 'intrinsic':
        step = _decode_intrinsic(args, attrs)
    elif op == 'overflow_check':
        return _decode_overflow_check(args[0], args[1], attrs), None
    elif op == 'null_check':
        return _decode_null_check(args[0], attrs), None
    elif op in _NO_EFFECT:
        return (lambda env: None), None
    else:
        return None, None
    return step, inst['id']


class _Block:
    """A basic block with everything decoded that does not depend on the values at run time."""
    __slots__ = ('exceptional', 'incoming', 'kind', 'steps', 'targets', 'term', 'value')

    def __init__(self, block: dict[str, Any], contract: dict[str, str]):
        phis = block['phis']
        # What the phis read for each predecessor. One that is not here traps.
        self.incoming = {
            prev: ([phi['id'] for phi in phis], [phi['inputs'][prev] for phi in phis])
            for prev in phis[0]['inputs'] if all(prev in phi['inputs'] for phi in phis)
        } if phis else None
        self.steps = [(*_decode(inst, contract), inst) for inst in block['instructions']]
        self.term = term = block['terminator']
        self.kind, self.value = term['kind'], term.get('value')
        self.targets, self.exceptional = term.get('targets'), term.get('exceptional_targets')


def eval_lir_function(
    fn: dict[str, Any],
    args: dict[str, Any] | list[Any] | tuple[Any, ...],
    *,
    max_steps: int = 10000,
    callees: dict[str, dict[str, Any]] | None = None,
    _heap: dict[str, dict[str, Any]] | None = None,
    _mutations: list[tuple[str, str, Any]] | None = None,
    _stdout: list[str] | None = None,
    _depth: int = 0,
    _code: dict[int, dict[str, _Block]] | None = None,
) -> dict[str, Any]:
    """Deterministically execute a umig-lir-v1 function under its exact SemanticContract.

    ``_code`` keeps decoded blocks between calls. Functions are known by identity there, so
    they must stay alive and unchanged for as long as it is used.
    """
    contract = fn['contract']
    code = _code if _code is not None else {}
    blocks = code.setdefault(id(fn), {})
    env: dict[str, Any] = {}
    heap: dict[str, dict[str, Any]] = _heap if _heap is not None else {}
    site_seq = len(heap)

    def new_obj_id(site: str) -> str:
        nonlocal site_seq
        site_seq += 1
        return f'{site}#{site_seq}'

    if isinstance(args, dict):
        for p in fn['parameters']:
            val = args.get(p['name'], args.get(p['id']))
            env[p['id']] = val
            if isinstance(val, tuple) and len(val) == 2 and val[0] == '$ptr':
                oid = val[1]
                if oid not in heap:
                    heap[oid] = {'site': oid, 'region': 'external', 'status': 'live', 'data': [0], 'fields': {}, 'kind': 'cell'}
    else:
        for p, val in zip(fn['parameters'], args):
            env[p['id']] = val

    moved_vars: set[str] = set()
    observable_mutations: list[tuple[str, str, Any]] = _mutations if _mutations is not None else []
    stdout_buf: list[str] = _stdout if _stdout is not None else []
    cur = fn['entry']
    prev: str | None = None
    steps = 0

    def _error_result(status: str, kind: str, steps: int) -> dict[str, Any]:
        return {
            'status': status,
            'error_kind': kind,
            'value': None,
            'stdout': ''.join(stdout_buf),
            'observable_mutations': list(observable_mutations),
            'leaked_sites': sorted(k for k, v in heap.items() if v['status'] == 'live' and v['region'] == 'heap'),
            'steps': steps,
        }

    def _check_idx(obj: dict[str, Any], idx_v: int, negative_wrap: bool, *, ub_status: str = 'exception') -> int:
        if not isinstance(idx_v, int):   # a key: this interpreter only models sequences
            raise _EvalTrap('unsupported', 'LOOKUP_BY_KEY')
        if negative_wrap and idx_v < 0:
            idx_v += len(obj['data'])
        if not (0 <= idx_v < len(obj['data'])):
            raise _EvalTrap(ub_status, 'OUT_OF_BOUNDS')
        return idx_v

    def _deref_live(recv: Any) -> dict[str, Any] | None:
        if recv is None:
            st = 'ub' if contract['null_deref'] == 'undefined' else ('exception' if contract['null_deref'] == 'exception' else 'trap')
            raise _EvalTrap(st, 'NULL_DEREFERENCE')
        if isinstance(recv, tuple) and recv[0] == '$ptr':
            obj = heap[recv[1]]
            if obj['status'] != 'live':
                raise _EvalTrap('trap', 'USE_AFTER_FREE')
            return obj
        return None

    while True:
        block = blocks.get(cur)
        if block is None:
            block = blocks[cur] = _Block(fn['blocks'][cur], contract)
        if block.incoming is not None:
            moves = block.incoming.get(prev)
            if moves is None:
                return {'status': 'trap', 'error_kind': 'PHI_PREDECESSOR', 'value': None, 'steps': steps}
            names, sources = moves
            if len(names) == 1:
                env[names[0]] = env[sources[0]]
            else:   # all are read before any is written
                env.update(zip(names, [env[a] for a in sources]))

        try:
            for step, result, inst in block.steps:
                steps += 1
                if steps > max_steps:
                    return {'status': 'step_limit', 'error_kind': 'STEP_LIMIT', 'value': None, 'steps': steps}
                if moved_vars and not moved_vars.isdisjoint(inst['args']):
                    raise _EvalTrap('trap', 'USE_AFTER_MOVE')
                if step is not None:
                    val = step(env)
                    if result is not None:
                        env[result] = val
                    continue

                op = inst['op']
                iid = inst['id']
                iargs = inst['args']
                attrs = inst['attrs']
                if op == 'move':
                    val = env[iargs[0]]
                    moved_vars.add(iargs[0])
                    if iid is not None:
                        env[iid] = val
                elif op == 'bounds_check':
                    obj = _deref_live(env[iargs[0]])
                    if obj is None:
                        raise _EvalTrap('trap', 'NULL_DEREFERENCE')
                    st_fail = 'exception' if attrs.get('on_fail') == 'exception' else 'trap'
                    _check_idx(obj, env[iargs[1]], bool(attrs.get('negative_wrap')), ub_status=st_fail)
                elif op == 'alloc':
                    oid = new_obj_id(attrs['site'])
                    init_vals = [env[a] for a in iargs]
                    heap[oid] = {
                        'site': attrs['site'],
                        'region': attrs['region'],
                        'status': 'live',
                        'data': init_vals if init_vals else [0] * max(1, attrs.get('count', 1)),
                        'fields': {},
                        'kind': 'container',
                    }
                    if iid is not None:
                        env[iid] = ('$ptr', oid)
                elif op == 'clone':
                    src = env[iargs[0]]
                    if attrs.get('deep') and isinstance(src, tuple) and src[0] == '$ptr':
                        sobj = heap[src[1]]
                        if sobj['status'] != 'live':
                            raise _EvalTrap('trap', 'USE_AFTER_FREE')
                        oid = new_obj_id(attrs.get('site', 'clone'))
                        heap[oid] = {
                            'site': attrs.get('site', 'clone'),
                            'region': sobj['region'],
                            'status': 'live',
                            'data': list(sobj['data']),
                            'fields': dict(sobj['fields']),
                            'kind': sobj['kind'],
                        }
                        if iid is not None:
                            env[iid] = ('$ptr', oid)
                    elif iid is not None:
                        env[iid] = src
                elif op == 'load':
                    obj = _deref_live(env[iargs[0]])
                    if obj is None:
                        res = env[iargs[0]]
                    elif 'field' in attrs:
                        res = obj['fields'].get(attrs['field'], 0)
                    elif len(iargs) >= 2:
                        ub_st = 'ub' if contract['bounds_check'] == 'unchecked_ub' else ('exception' if 'exception' in contract['bounds_check'] else 'trap')
                        idx_v = _check_idx(obj, env[iargs[1]], bool(attrs.get('negative_wrap')), ub_status=ub_st)
                        res = obj['data'][idx_v]
                    else:
                        res = obj['data'][0]
                    if iid is not None:
                        env[iid] = res
                elif op == 'store':
                    obj = _deref_live(env[iargs[0]])
                    if obj is not None:
                        if 'field' in attrs:
                            obj['fields'][attrs['field']] = env[iargs[-1]]
                            observable_mutations.append((obj['site'], f'field:{attrs["field"]}', env[iargs[-1]]))
                        elif len(iargs) >= 3:
                            ub_st = 'ub' if contract['bounds_check'] == 'unchecked_ub' else ('exception' if 'exception' in contract['bounds_check'] else 'trap')
                            idx_v = _check_idx(obj, env[iargs[1]], bool(attrs.get('negative_wrap')), ub_status=ub_st)
                            obj['data'][idx_v] = env[iargs[2]]
                            observable_mutations.append((obj['site'], f'index:{idx_v}', env[iargs[2]]))
                        else:
                            obj['data'][0] = env[iargs[1]]
                            observable_mutations.append((obj['site'], 'store', env[iargs[1]]))
                elif op == 'mutate_container':
                    obj = _deref_live(env[iargs[0]])
                    mut = attrs['mutation']
                    if obj is not None:
                        if mut == 'push':
                            obj['data'].append(env[iargs[1]])
                            observable_mutations.append((obj['site'], 'push', env[iargs[1]]))
                        elif mut == 'pop':
                            if not obj['data']:
                                raise _EvalTrap('exception', 'EMPTY_POP')
                            val = obj['data'].pop()
                            observable_mutations.append((obj['site'], 'pop', val))
                            if iid is not None:
                                env[iid] = val
                        elif mut == 'set':
                            idx_v = _check_idx(obj, env[iargs[1]], bool(attrs.get('negative_wrap')))
                            obj['data'][idx_v] = env[iargs[2]]
                            observable_mutations.append((obj['site'], f'set:{idx_v}', env[iargs[2]]))
                        elif mut == 'clear':
                            obj['data'].clear()
                            observable_mutations.append((obj['site'], 'clear', None))
                elif op in ('free', 'drop'):
                    recv = env[iargs[0]]
                    if isinstance(recv, tuple) and recv[0] == '$ptr':
                        obj = heap[recv[1]]
                        if obj['status'] == 'freed':
                            raise _EvalTrap('trap', 'DOUBLE_FREE')
                        obj['status'] = 'freed'
                        observable_mutations.append((obj['site'], 'dealloc', None))
                elif op == 'intrinsic':
                    name = attrs.get('name', '')
                    vals = [env[a] for a in iargs]
                    if isinstance(vals[0], tuple) and vals[0][0] == '$ptr':
                        res = len(heap[vals[0][1]]['data'])
                    else:
                        return {'status': 'unsupported', 'error_kind': f'INTRINSIC_{name}', 'value': None, 'steps': steps}
                    if iid is not None:
                        env[iid] = res
                elif op == 'call':
                    callee_name = attrs.get('callee', '')
                    if callees and callee_name in callees:
                        if _depth >= MAX_CALL_DEPTH:
                            return {'status': 'step_limit', 'error_kind': 'STEP_LIMIT', 'value': None, 'steps': steps}
                        cres = eval_lir_function(
                            callees[callee_name], [env[a] for a in iargs],
                            max_steps=max_steps - steps, callees=callees,
                            _heap=heap, _mutations=observable_mutations,
                            _stdout=stdout_buf, _depth=_depth + 1, _code=code,
                        )
                        steps += cres.get('steps', 0)
                        if cres['status'] != 'ok':
                            return cres
                        if iid is not None:
                            env[iid] = cres['value']
                    else:
                        return {'status': 'unsupported', 'error_kind': f'EXTERNAL_CALL_{callee_name}', 'value': None, 'stdout': ''.join(stdout_buf), 'steps': steps}
                elif op == 'print':
                    sep = str(attrs.get('sep', ' '))
                    nl = '\n' if attrs.get('newline', True) else ''
                    stdout_buf.append(sep.join(str(env[a]) for a in iargs) + nl)

            tkind = block.kind
            if tkind == 'jump':
                prev, cur = cur, block.targets[0]
            elif tkind == 'branch':
                prev, cur = cur, block.targets[0 if env[block.value] else 1]
            elif tkind == 'return':
                val = env[block.value] if block.value is not None else None
                leaked = sorted(k for k, v in heap.items() if v['status'] == 'live' and v['region'] == 'heap')
                return {
                    'status': 'ok',
                    'value': val,
                    'error_kind': None,
                    'stdout': ''.join(stdout_buf),
                    'observable_mutations': list(observable_mutations),
                    'leaked_sites': leaked,
                    'steps': steps,
                }
            elif tkind == 'throw':
                raise _EvalTrap('exception', block.term.get('attrs', {}).get('exc_type', 'Exception'))
            else:
                return {'status': 'ub', 'error_kind': 'UNREACHABLE', 'value': None, 'steps': steps}
        except _EvalTrap as trap:
            if block.exceptional:
                prev, cur = cur, block.exceptional[0]
                continue
            return _error_result(trap.status, trap.kind, steps)
        except _Unsupported as unknown:
            return {'status': 'unsupported', 'error_kind': str(unknown), 'value': None, 'steps': steps}


# ---------------------------------------------------------------------------
# Semantic-Variant Preservation Matrix
# ---------------------------------------------------------------------------

def check_semantic_variant_preservation(
    source_lir: dict[str, Any],
    target_lir: dict[str, Any],
    *,
    include_memory: bool = True,
) -> dict[str, Any]:
    """Check whether target_lir preserves every explicit semantic variant of source_lir."""
    categories = ('overflow_variants', 'division_variants', 'shift_variants', 'short_circuit_and_traps', 'null_bounds_exceptions')
    violations: dict[str, list[dict[str, str]]] = {c: [] for c in categories}

    src_funcs = source_lir['functions'] if source_lir.get('schema') == LIR_SCHEMA else {source_lir['name']: source_lir}
    tgt_funcs = target_lir['functions'] if target_lir.get('schema') == LIR_SCHEMA else {target_lir['name']: target_lir}

    for fname, sfn in sorted(src_funcs.items()):
        if fname not in tgt_funcs:
            violations['overflow_variants'].append({'function': fname, 'detail': 'missing target function'})
            continue
        tfn = tgt_funcs[fname]
        sc, tc = sfn['contract'], tfn['contract']

        src_checks, tgt_checks = (
            {(inst['attrs'].get('operator', 'add'), inst['attrs'].get('int_kind', 'i64'))
             for blk in f['blocks'].values() for inst in blk['instructions'] if inst['op'] == 'overflow_check'}
            for f in (sfn, tfn)
        )
        tgt_by_op: dict[str, list[dict[str, Any]]] = {}
        for blk in tfn['blocks'].values():
            for inst in blk['instructions']:
                if inst['op'] == 'binop':
                    sem = effective_binop_semantics(inst, tc)
                    tgt_by_op.setdefault(sem['operator'], []).append(sem)

        # One function may add wrapping and trapping numbers; what counts is a behavior the source has nowhere for that operation.
        known: dict[tuple, set] = {}
        for blk in sfn['blocks'].values():
            for inst in blk['instructions']:
                if inst['op'] == 'binop':
                    sem = effective_binop_semantics(inst, sc)
                    known.setdefault((sem['operator'], sem['type']), set()).add(sem['overflow'])
                    known.setdefault((sem['operator'], 'division'), set()).add(sem['division'])
                    known.setdefault((sem['operator'], 'shift'), set()).add(sem['shift_mode'])

        for b, blk in sfn['blocks'].items():
            for i, inst in enumerate(blk['instructions']):
                if inst['op'] != 'binop':
                    continue
                ssem = effective_binop_semantics(inst, sc)
                op = ssem['operator']
                t_matches = tgt_by_op.get(op, [])
                if not t_matches:
                    continue
                if op in ('add', 'sub', 'mul') and is_int_kind(ssem['type']):
                    same_type = [t for t in t_matches if t['type'] == ssem['type']] or t_matches
                    for tsem in same_type:
                        if tsem['overflow'] not in known[op, ssem['type']] and not (ssem['overflow'] == 'checked' and (op, tsem['type']) in tgt_checks):
                            violations['overflow_variants'].append({
                                'function': fname,
                                'location': f'{b}:{i}',
                                'detail': f'{op}({ssem["type"]}) overflow {ssem["overflow"]} -> {tsem["overflow"]}',
                            })
                elif op in ('div', 'fdiv', 'rem'):
                    for tsem in t_matches:
                        if tsem['division'] not in known[op, 'division']:
                            violations['division_variants'].append({
                                'function': fname,
                                'location': f'{b}:{i}',
                                'detail': f'{op} division mode {ssem["division"]} -> {tsem["division"]}',
                            })
                elif op in ('shl', 'shr', 'ushr'):
                    for tsem in t_matches:
                        if tsem['shift_mode'] not in known[op, 'shift']:
                            violations['shift_variants'].append({
                                'function': fname,
                                'location': f'{b}:{i}',
                                'detail': f'{op} shift mode {ssem["shift_mode"]} -> {tsem["shift_mode"]}',
                            })

        for op, kind in sorted(src_checks - tgt_checks):
            if any(t['type'] == kind and t['overflow'] in ('wrapping', 'undefined') for t in tgt_by_op.get(op, ())):
                violations['short_circuit_and_traps'].append({
                    'function': fname, 'location': 'overflow_check',
                    'detail': f'overflow check of {op}({kind}) dropped',
                })

        src_exc = sum(1 for blk in sfn['blocks'].values() if blk['terminator'].get('exceptional_targets'))
        tgt_exc = sum(1 for blk in tfn['blocks'].values() if blk['terminator'].get('exceptional_targets'))
        if src_exc > 0 and tgt_exc < src_exc:
            violations['null_bounds_exceptions'].append({
                'function': fname, 'location': 'cfg',
                'detail': f'exceptional_targets reduced from {src_exc} to {tgt_exc}',
            })

        src_nc = sum(1 for blk in sfn['blocks'].values() for inst in blk['instructions']
                     if inst['op'] in ('load', 'store') and inst['attrs'].get('null_checked'))
        tgt_nc = sum(1 for blk in tfn['blocks'].values() for inst in blk['instructions']
                     if inst['op'] in ('load', 'store', 'null_check') and (inst['op'] == 'null_check' or inst['attrs'].get('null_checked')))
        if src_nc > 0 and tgt_nc < src_nc:
            violations['null_bounds_exceptions'].append({
                'function': fname, 'location': 'null_check',
                'detail': f'null-checked memory ops reduced from {src_nc} to {tgt_nc}',
            })

        src_bc = sum(1 for blk in sfn['blocks'].values() for inst in blk['instructions']
                     if inst['op'] in ('load', 'store', 'mutate_container') and inst['attrs'].get('bounds_checked'))
        tgt_bc = sum(1 for blk in tfn['blocks'].values() for inst in blk['instructions']
                     if inst['op'] in ('load', 'store', 'mutate_container', 'bounds_check')
                     and (inst['op'] == 'bounds_check' or inst['attrs'].get('bounds_checked')))
        if src_bc > 0 and tgt_bc < src_bc:
            violations['null_bounds_exceptions'].append({
                'function': fname, 'location': 'bounds_check',
                'detail': f'bounds-checked ops reduced from {src_bc} to {tgt_bc}',
            })

        if (any(inst['attrs'].get('negative_wrap') for blk in sfn['blocks'].values() for inst in blk['instructions'])
                and not any(inst['attrs'].get('negative_wrap') for blk in tfn['blocks'].values() for inst in blk['instructions'])):
            violations['null_bounds_exceptions'].append({
                'function': fname, 'location': 'negative_wrap',
                'detail': 'source negative-index wrapping semantics dropped in target',
            })

    result: dict[str, Any] = {
        cat: {'status': 'FAIL' if violations[cat] else 'PASS', 'violations': violations[cat]}
        for cat in categories
    }
    if include_memory:
        mem_res = verify_memory_equivalence(source_lir, target_lir)
        result['memory_model'] = {
            'status': 'PASS' if mem_res['status'] == 'EQUIVALENT' else 'FAIL',
            'memory_status': mem_res['status'],
            'dimensions': mem_res['dimensions'],
        }
    return result


# ---------------------------------------------------------------------------
# Pure-Python Symbolic DAG Equivalence (for acyclic scalar functions)
# ---------------------------------------------------------------------------

def _is_acyclic_pure_scalar(fn: dict[str, Any]) -> bool:
    blocks = fn['blocks']
    color: dict[str, int] = {}

    def dfs(b: str) -> bool:
        color[b] = 1
        t = blocks[b]['terminator']
        if t['kind'] == 'throw' or t.get('exceptional_targets'):
            return False
        for nxt in t['targets']:
            c = color.get(nxt, 0)
            if c == 1 or (c == 0 and not dfs(nxt)):
                return False
        color[b] = 2
        return True

    if not dfs(fn['entry']):
        return False
    for p in fn['parameters']:
        if is_handle_type(p['type']) or not (is_int_kind(p['type']['kind']) or p['type']['kind'] == 'bool'):
            return False
    for blk in blocks.values():
        for inst in blk['instructions']:
            if inst['op'] not in ('const', 'copy', 'unary', 'binop', 'cmp', 'cast', 'select', 'overflow_check'):
                return False
    return True


def _may_overflow(op: str, a: Any, b: Any, ty: str, mode: str) -> bool:
    """Whether arithmetic can stop the program; a sum with 0 and a product with 1 cannot."""
    if mode in ('wrapping', 'saturating') or op not in ('add', 'sub', 'mul') or not is_int_kind(ty):
        return False
    if a[0] == 'const' and b[0] == 'const' and type(a[2]) is int and type(b[2]) is int:
        return apply_int_arith(op, a[2], b[2], ty, mode)[0] != 'ok'
    neutral = 1 if op == 'mul' else 0
    return not (b[0] == 'const' and b[2] == neutral or op != 'sub' and a[0] == 'const' and a[2] == neutral)


def _build_symbolic_dag(fn: dict[str, Any]) -> tuple[Any, tuple[Any, ...]] | None:
    """The value that a function returns, and everything on its paths that can stop it before that.

    The value alone is the result only when nothing stops the function, so arithmetic that traps on overflow
    is written as wrapping there and its condition is in the second part: ``(how it stops, operation, operands...)``
    or ``('branch', condition, effects if true, effects if false)``, in the order of the program.
    """
    blocks = fn['blocks']
    contract = fn['contract']
    kinds = {p['id']: p['type']['kind'] for p in fn['parameters']}
    for block in blocks.values():
        kinds.update({phi['id']: phi['type']['kind'] for phi in block['phis']})
        kinds.update({inst['id']: inst['type']['kind'] for inst in block['instructions'] if inst['id']})

    def norm_expr(node: Any) -> Any:
        if not isinstance(node, tuple):
            return node
        tag = node[0]
        if tag == 'binop':
            _, op, ty, ov, a, b = node
            a, b = norm_expr(a), norm_expr(b)
            if isinstance(a, tuple) and a[0] == 'const' and isinstance(b, tuple) and b[0] == 'const':
                av, bv = a[2], b[2]
                if type(av) is int and type(bv) is int and is_int_kind(ty) and op in ('add', 'sub', 'mul'):
                    st, rv = apply_int_arith(op, av, bv, ty, ov)
                    if st == 'ok':
                        return ('const', ty, rv)
            if op == 'add':
                if isinstance(b, tuple) and b[0] == 'const' and b[2] == 0:
                    return a
                if isinstance(a, tuple) and a[0] == 'const' and a[2] == 0:
                    return b
            elif op == 'sub':
                if isinstance(b, tuple) and b[0] == 'const' and b[2] == 0:
                    return a
            elif op == 'mul':
                if isinstance(b, tuple) and b[0] == 'const' and b[2] == 1:
                    return a
                if isinstance(a, tuple) and a[0] == 'const' and a[2] == 1:
                    return b
            elif op in ('or', 'xor'):
                if isinstance(b, tuple) and b[0] == 'const' and b[2] == 0:
                    return a
                if isinstance(a, tuple) and a[0] == 'const' and a[2] == 0:
                    return b
            elif op in ('and', 'or') and a == b:
                return a
            if op in ('add', 'mul', 'and', 'or', 'xor') and repr(b) < repr(a):
                a, b = b, a
            return ('binop', op, ty, ov, a, b)
        if tag == 'select':
            _, c, t, f = node
            c, t, f = norm_expr(c), norm_expr(t), norm_expr(f)
            if isinstance(c, tuple) and c[0] == 'const':
                return t if c[2] else f
            if t == f:
                return t
            return ('select', c, t, f)
        return node

    def stops(effects: list[Any], how: str, op: str, ty: str, a: Any, b: Any) -> None:
        """Record an overflow, unless one of the same operands was looked for before."""
        if op in ('add', 'mul') and repr(b) < repr(a):
            a, b = b, a
        if all(e[1:] != (op, ty, a, b) for e in effects):
            effects.append((how, op, ty, a, b))

    def eval_block(b: str, env: dict[str, Any], effects: list[Any]) -> tuple[Any, tuple[Any, ...]] | None:
        blk = blocks[b]
        env = dict(env)
        for inst in blk['instructions']:
            op, iid, ik, attrs = inst['op'], inst['id'], inst['type']['kind'], inst['attrs']
            args = [env[a] for a in inst['args']]
            if op == 'const':
                env[iid] = ('const', ik, attrs.get('value'))
            elif op == 'copy':
                env[iid] = args[0]
            elif op == 'unary':
                uop, ov = attrs['operator'], 'wrapping'
                if uop == '-' and is_int_kind(ik):
                    ov = contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow']
                    if ov not in ('wrapping', 'saturating'):
                        stops(effects, 'ub' if ov == 'undefined' else 'trap', 'sub', ik, ('const', ik, 0), args[0])
                env[iid] = ('unary', uop, ik, 'saturating' if ov == 'saturating' else 'wrapping', args[0])
            elif op == 'binop':
                bop = attrs['operator']
                ov = attrs.get('overflow', contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow'])
                if bop in ('div', 'fdiv', 'rem'):
                    dmode = 'floor' if bop == 'fdiv' else attrs.get('division', contract['division_mode'])
                    node = ('divop', bop, ik, dmode, args[0], args[1])
                    if not (args[1][0] == 'const' and args[1][2] not in (0, -1)):
                        effects.append((attrs.get('invalid_division', contract['invalid_division']), *node))
                elif bop in ('shl', 'shr', 'ushr'):
                    smode = attrs.get('shift_mode', contract['shift_semantics'])
                    node = ('shiftop', bop, ik, smode, args[0], args[1])
                    if smode != 'masked' and not (args[1][0] == 'const' and 0 <= args[1][2] < int_width(ik)):
                        effects.append((smode, *node))
                else:
                    if _may_overflow(bop, args[0], args[1], ik, ov):
                        stops(effects, 'ub' if ov == 'undefined' else 'trap', bop, ik, args[0], args[1])
                    node = ('binop', bop, ik, 'saturating' if ov == 'saturating' else 'wrapping', args[0], args[1])
                env[iid] = norm_expr(node)
            elif op == 'cmp':
                kind = kinds[inst['args'][0]]
                signed = is_signed_int(kind) if is_int_kind(kind) and is_int_kind(kinds[inst['args'][1]]) else None
                if signed is not None and signed != is_signed_int(kinds[inst['args'][1]]):
                    signed = None
                env[iid] = ('cmp', attrs['operator'], ik, signed, args[0], args[1])
            elif op == 'cast':
                checked = bool(attrs.get('checked'))
                env[iid] = ('cast', ik, checked, args[0])
                if checked:
                    effects.append(('exception', 'cast', ik, args[0]))
            elif op == 'select':
                env[iid] = norm_expr(('select', args[0], args[1], args[2]))
            elif op == 'overflow_check':
                bop, ty = attrs.get('operator', 'add'), attrs.get('int_kind', 'i64')
                if _may_overflow(bop, args[0], args[1], ty, 'checked'):
                    stops(effects, 'exception' if attrs.get('on_fail') == 'exception' else 'trap', bop, ty, args[0], args[1])
            else:
                return None

        term = blk['terminator']
        tkind = term['kind']
        if tkind == 'return':
            return (env[term['value']] if term.get('value') is not None else None), tuple(effects)
        if tkind == 'jump':
            nxt = term['targets'][0]
            nenv = dict(env)
            for phi in blocks[nxt]['phis']:
                nenv[phi['id']] = env[phi['inputs'][b]]
            return eval_block(nxt, nenv, effects)
        if tkind == 'branch':
            cond = env[term['value']]
            yes_b, no_b = term['targets']
            yenv, nenv = dict(env), dict(env)
            for phi in blocks[yes_b]['phis']:
                yenv[phi['id']] = env[phi['inputs'][b]]
            for phi in blocks[no_b]['phis']:
                nenv[phi['id']] = env[phi['inputs'][b]]
            yr = eval_block(yes_b, yenv, list(effects))
            nr = eval_block(no_b, nenv, list(effects))
            if yr is None or nr is None:
                return None
            yes, no = yr[1], nr[1]
            if cond[0] == 'const':
                after = yes if cond[2] else no
            elif yes == no:
                after = yes
            else:
                after = (*effects, ('branch', cond, yes[len(effects):], no[len(effects):]))
            return norm_expr(('select', cond, yr[0], nr[0])), after
        return None

    init_env = {p['id']: ('param', p['type']['kind'], p['name']) for p in fn['parameters']}
    return eval_block(fn['entry'], init_env, [])


def _same_stops(source: tuple[Any, ...], target: tuple[Any, ...]) -> bool:
    """Whether two functions stop for the same reasons in the same order."""
    if len(source) != len(target):
        return False
    for s, t in zip(source, target, strict=True):
        if s[0] == 'branch' and t[0] == 'branch':
            if s[1] != t[1] or not _same_stops(s[2], t[2]) or not _same_stops(s[3], t[3]):
                return False
        # Nothing catches a trap, so an exception for the same error stops the program just the same.
        elif s[1:] != t[1:] or s[0] != t[0] and (s[0], t[0]) not in (('trap', 'exception'), ('panic', 'exception')):
            return False
    return True


# ---------------------------------------------------------------------------
# Automatic Z3 SMT Escalation (QF_BV via compiler_pipeline.smt.run_z3)
# ---------------------------------------------------------------------------

def _z3_encode_dag(node: Any, syms: dict[str, tuple[str, str]]) -> str | None:
    if not isinstance(node, tuple):
        return None
    tag = node[0]
    if tag == 'param':
        return syms[node[2]][0]
    if tag == 'const':
        _, ty, val = node
        if ty == 'bool':
            return 'true' if val else 'false'
        if is_int_kind(ty) and type(val) is int:
            w = int_width(ty)
            return f'(_ bv{val % (1 << w)} {w})'
        return None
    if tag == 'binop':
        _, op, ty, mode, a, b = node
        ea, eb = _z3_encode_dag(a, syms), _z3_encode_dag(b, syms)
        if ea is None or eb is None or not is_int_kind(ty) or mode == 'saturating':
            return None
        zop = {'add': 'bvadd', 'sub': 'bvsub', 'mul': 'bvmul', 'and': 'bvand', 'or': 'bvor', 'xor': 'bvxor'}.get(op)
        return f'({zop} {ea} {eb})' if zop else None
    if tag == 'cmp':
        _, op, ty, signed, a, b = node
        ea, eb = _z3_encode_dag(a, syms), _z3_encode_dag(b, syms)
        if ea is None or eb is None or (signed is None and op not in ('eq', 'ne')):
            return None
        s = 's' if signed else 'u'
        cond = {
            'eq': f'(= {ea} {eb})', 'ne': f'(not (= {ea} {eb}))', 'lt': f'(bv{s}lt {ea} {eb})',
            'le': f'(bv{s}le {ea} {eb})', 'gt': f'(bv{s}gt {ea} {eb})', 'ge': f'(bv{s}ge {ea} {eb})',
        }.get(op)
        if cond is None:
            return None
        if ty == 'bool':
            return cond
        w = int_width(ty)
        return f'(ite {cond} (_ bv1 {w}) (_ bv0 {w}))'
    if tag == 'select':
        ec = _z3_encode_dag(node[1], syms)
        et = _z3_encode_dag(node[2], syms)
        ef = _z3_encode_dag(node[3], syms)
        if ec is None or et is None or ef is None:
            return None
        return f'(ite {ec} {et} {ef})'
    return None


def _try_z3_prove(
    sfn: dict[str, Any],
    s_dag: Any,
    t_dag: Any,
    bounds: dict[str, tuple[int, int]],
    *,
    timeout_ms: int = 1000,
) -> dict[str, Any] | None:
    from compiler_pipeline.smt import run_z3

    if s_dag is None or t_dag is None:
        return None
    syms = {p['name']: (f'v{i}', p['type']['kind']) for i, p in enumerate(sfn['parameters'])}
    sa, tb = _z3_encode_dag(s_dag, syms), _z3_encode_dag(t_dag, syms)
    if sa is None or tb is None:
        return None
    lines = [f'(set-option :timeout {timeout_ms})', '(set-logic QF_BV)']
    for p in sfn['parameters']:
        sname, ty = syms[p['name']]
        if ty == 'bool':
            lines.append(f'(declare-const {sname} Bool)')
        elif is_int_kind(ty):
            w = int_width(ty)
            lines.append(f'(declare-const {sname} (_ BitVec {w}))')
            if p['name'] in bounds:
                lo, hi = bounds[p['name']]
                sgn = 's' if is_signed_int(ty) else 'u'
                lines.append(f'(assert (and (bv{sgn}ge {sname} (_ bv{lo % (1 << w)} {w})) (bv{sgn}le {sname} (_ bv{hi % (1 << w)} {w}))))')
        else:
            return None
    lines.extend([f'(assert (distinct {sa} {tb}))', '(check-sat)'])
    query = '\n'.join(lines)
    try:
        output = run_z3(query)
    except (OSError, AttributeError):
        return None
    if output is None:
        return None
    first = output.strip().splitlines()[0] if output.strip() else ''
    if first == 'unsat':
        return {'status': 'PROVED', 'backend': 'z3_smt', 'query': query}
    if first == 'sat':
        return {'status': 'COUNTEREXAMPLE', 'backend': 'z3_smt', 'model': output.partition('\n')[2], 'query': query}
    return None


# ---------------------------------------------------------------------------
# Test Vector Generation
# ---------------------------------------------------------------------------

def _domain_vectors(
    fn: dict[str, Any],
    parameter_bounds: dict[str, tuple[int, int]] | None,
    finite_limit: int,
) -> tuple[bool, list[dict[str, Any]]]:
    params = fn['parameters']
    if not params:
        return True, [{}]
    domains: list[list[Any]] = []
    exhaustive = True
    total = 1
    for p in params:
        pname, pk = p['name'], p['type']['kind']
        if pk == 'bool':
            dom = [False, True]
        elif is_int_kind(pk):
            lo, hi = int_bounds(pk)
            b = (parameter_bounds or {}).get(pname) or (tuple(p['bounds']) if p.get('bounds') else None)
            if b is not None:
                blo, bhi = b
                if total * (bhi - blo + 1) <= finite_limit:
                    dom = list(range(blo, bhi + 1))
                else:
                    exhaustive = False
                    mid = (blo + bhi) // 2
                    dom = sorted({blo, min(blo + 1, bhi), mid, max(bhi - 1, blo), bhi, *(x for x in (-7, -3, -1, 0, 1, 2, 3, 7) if blo <= x <= bhi)})
            elif total * (hi - lo + 1) <= finite_limit:
                dom = list(range(lo, hi + 1))
            else:
                exhaustive = False
                w = int_width(pk)
                cands = [0, 1, 2, 3, 7, lo, lo + 1, hi - 1, hi, w - 1, w]
                if is_signed_int(pk):
                    cands.extend([-1, -2, -3, -7])
                dom = sorted({x for x in cands if lo <= x <= hi})
        elif is_handle_type(p['type']):
            exhaustive = False
            dom = [('$ptr', f'param:{pname}')]
            if p['type'].get('nullable'):
                dom.append(None)
        else:
            return False, []
        total *= len(dom)
        if total > finite_limit:
            exhaustive = False
        domains.append(dom)

    vectors: list[dict[str, Any]] = []
    pnames = [p['name'] for p in params]
    for combo in product(*domains):
        vectors.append(dict(zip(pnames, combo)))
        if len(vectors) >= finite_limit:
            exhaustive = False
            break
    return exhaustive, vectors


# ---------------------------------------------------------------------------
# Main Transformation & Pipeline Verifiers
# ---------------------------------------------------------------------------

def _verify_function_pair(
    sfn: dict[str, Any],
    tfn: dict[str, Any],
    *,
    parameter_bounds: dict[str, tuple[int, int]] | None,
    use_smt: bool,
    finite_limit: int,
    src_callees: dict[str, dict[str, Any]],
    tgt_callees: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    bounds = dict(parameter_bounds or {})
    for p in sfn['parameters']:
        if p['name'] not in bounds and p.get('bounds') is not None:
            bounds[p['name']] = tuple(p['bounds'])

    if len(sfn['parameters']) != len(tfn['parameters']):
        return {'status': 'COUNTEREXAMPLE', 'backend': 'signature_check', 'reason': 'parameter count mismatch'}
    if sfn['return_type']['kind'] != tfn['return_type']['kind']:
        return {'status': 'COUNTEREXAMPLE', 'backend': 'signature_check', 'reason': f'return type {sfn["return_type"]["kind"]} -> {tfn["return_type"]["kind"]}'}

    s_dag_pair = _build_symbolic_dag(sfn) if _is_acyclic_pure_scalar(sfn) else None
    t_dag_pair = _build_symbolic_dag(tfn) if _is_acyclic_pure_scalar(tfn) else None
    if s_dag_pair is not None and t_dag_pair is not None:
        (s_dag, s_stops), (t_dag, t_stops) = s_dag_pair, t_dag_pair
        # The values are compared as if nothing stops the function, so both must stop for the same inputs.
        if _same_stops(s_stops, t_stops):
            if s_dag == t_dag:
                return {'status': 'PROVED', 'backend': 'symbolic_dag', 'cases_tested': 0}
            if use_smt:
                z3_res = _try_z3_prove(sfn, s_dag, t_dag, bounds)
                # A model may be an input for which both stop; then the interpreter below decides.
                if z3_res is not None and (z3_res['status'] == 'PROVED' or not s_stops):
                    return z3_res

    exhaustive, vectors = _domain_vectors(sfn, bounds, finite_limit)
    if not vectors:
        return {'status': 'INCOMPLETE', 'backend': 'unsupported_domain', 'cases_tested': 0}

    tested = undecided = 0
    code: dict[int, dict[str, _Block]] = {}
    for vec in vectors:
        sr = eval_lir_function(sfn, vec, callees=src_callees, _code=code)
        if sr['status'] == 'step_limit':
            undecided += 1  # the source did not finish, so there is no result to compare
            continue
        tr = eval_lir_function(tfn, vec, callees=tgt_callees, _code=code)
        tested += 1
        if sr['status'] == 'unsupported' or tr['status'] == 'unsupported':
            return {'status': 'INCOMPLETE', 'backend': 'reference_interpreter', 'cases_tested': tested, 'reason': sr.get('error_kind') or tr.get('error_kind')}
        # A trap cannot be caught, so an exception for the same error stops the program just the same
        stops_alike = sr['status'] == 'trap' and tr['status'] == 'exception'
        if (sr['status'] != tr['status'] and not stops_alike) or sr['value'] != tr['value'] or sr.get('error_kind') != tr.get('error_kind'):
            return {
                'status': 'COUNTEREXAMPLE',
                'backend': 'exhaustive_finite_interpreter' if exhaustive else 'boundary_differential_interpreter',
                'cases_tested': tested,
                'counterexample': {
                    'inputs': vec,
                    'source': {'status': sr['status'], 'value': sr['value'], 'error_kind': sr.get('error_kind')},
                    'target': {'status': tr['status'], 'value': tr['value'], 'error_kind': tr.get('error_kind')},
                },
            }
        if sr.get('stdout', '') != tr.get('stdout', ''):
            return {
                'status': 'COUNTEREXAMPLE',
                'backend': 'exhaustive_finite_interpreter' if exhaustive else 'boundary_differential_interpreter',
                'cases_tested': tested,
                'counterexample': {
                    'inputs': vec,
                    'error_kind': 'stdout_mismatch',
                    'source_stdout': sr.get('stdout', ''),
                    'target_stdout': tr.get('stdout', ''),
                },
            }
        s_mut = sr.get('observable_mutations', [])
        t_mut = tr.get('observable_mutations', [])
        if sfn['contract']['memory_management'] == 'gc' or tfn['contract']['memory_management'] == 'gc':
            s_mut = [m for m in s_mut if m[1] != 'dealloc']
            t_mut = [m for m in t_mut if m[1] != 'dealloc']
        if s_mut != t_mut:
            return {
                'status': 'COUNTEREXAMPLE',
                'backend': 'exhaustive_finite_interpreter' if exhaustive else 'boundary_differential_interpreter',
                'cases_tested': tested,
                'counterexample': {'inputs': vec, 'source_mutations': s_mut, 'target_mutations': t_mut},
            }

    if undecided and not tested:
        return {'status': 'INCOMPLETE', 'backend': 'reference_interpreter', 'cases_tested': 0, 'reason': 'STEP_LIMIT'}
    result = {
        'status': 'PROVED_BOUNDED' if exhaustive and not undecided else 'BOUNDED_MATCH',
        'backend': 'exhaustive_finite_interpreter' if exhaustive else 'boundary_differential_interpreter',
        'cases_tested': tested,
    }
    if undecided:
        result['cases_undecided'] = undecided
    return result


def verify_lir_transformation(
    before_lir: dict[str, Any],
    after_lir: dict[str, Any],
    *,
    stage_name: str = 'transform',
    parameter_bounds: dict[str, dict[str, tuple[int, int]] | tuple[int, int]] | None = None,
    use_smt: bool = True,
    finite_limit: int = 4096,
) -> dict[str, Any]:
    """Verify semantic-variant, memory-model, and functional equivalence for one IR transformation."""
    validate_lir_module(before_lir)
    validate_lir_module(after_lir)

    before_digest = lir_semantic_digest(before_lir)
    after_digest = lir_semantic_digest(after_lir)

    mem_report = verify_memory_equivalence(before_lir, after_lir)
    variants = check_semantic_variant_preservation(before_lir, after_lir, include_memory=False)
    variants['memory_model'] = {
        'status': {'EQUIVALENT': 'PASS', 'INCOMPLETE': 'INCOMPLETE'}.get(mem_report['status'], 'FAIL'),   # not looked at to the end is no mismatch
        'memory_status': mem_report['status'],
        'dimensions': mem_report['dimensions'],
    }

    per_fn: dict[str, dict[str, Any]] = {}
    for fname, sfn in sorted(before_lir['functions'].items()):
        if fname not in after_lir['functions']:
            per_fn[fname] = {'status': 'COUNTEREXAMPLE', 'backend': 'missing_function', 'cases_tested': 0}
            continue
        fn_bounds = None
        if parameter_bounds:
            if fname in parameter_bounds and isinstance(parameter_bounds[fname], dict):
                fn_bounds = parameter_bounds[fname]
            elif all(isinstance(v, (tuple, list)) for v in parameter_bounds.values()):
                fn_bounds = parameter_bounds
        per_fn[fname] = _verify_function_pair(
            sfn, after_lir['functions'][fname],
            parameter_bounds=fn_bounds,
            use_smt=use_smt,
            finite_limit=finite_limit,
            src_callees=before_lir['functions'],
            tgt_callees=after_lir['functions'],
        )

    fn_statuses = {r['status'] for r in per_fn.values()}
    variant_failed = any(v['status'] == 'FAIL' for v in variants.values())

    if mem_report['status'] == 'UNSOUND_LOWERING':
        status = 'UNSOUND_LOWERING'
    elif 'COUNTEREXAMPLE' in fn_statuses:
        status = 'COUNTEREXAMPLE'
    elif variant_failed:
        status = 'MISMATCH'
    elif not per_fn and (after_lir['functions'] or any(
            (before_lir.get(k) or None) != (after_lir.get(k) or None) for k in ('constants', 'enums', 'structs'))):
        status = 'INCOMPLETE'   # no function was compared, and the declarations differ
    elif 'INCOMPLETE' in fn_statuses or mem_report['status'] == 'INCOMPLETE':
        status = 'INCOMPLETE'
    elif fn_statuses <= {'PROVED'}:
        status = 'PROVED'
    elif fn_statuses <= {'PROVED', 'PROVED_BOUNDED'}:
        status = 'PROVED_BOUNDED'
    else:
        status = 'BOUNDED_MATCH'

    return {
        'schema': IR_VERIFY_SCHEMA,
        'version': IR_VERIFY_VERSION,
        'stage': stage_name,
        'status': status,
        'before_digest': before_digest,
        'after_digest': after_digest,
        'semantic_variants': variants,
        'memory_equivalence': mem_report,
        'functions': per_fn,
        'limitations': list(_VERIFY_LIMITATIONS),
    }


def verify_pipeline(
    stages: list[tuple[str, dict[str, Any], dict[str, Any]]],
    *,
    parameter_bounds: dict[str, Any] | None = None,
    use_smt: bool = True,
    finite_limit: int = 4096,
) -> dict[str, Any]:
    """Verify a sequential chain of IR transformation stages and digest continuity."""
    if not stages:
        raise ValueError('verify_pipeline requires at least one stage')
    stage_results: list[dict[str, Any]] = []
    chain_ok = True
    prev_after: str | None = None

    for stage_name, before_lir, after_lir in stages:
        res = verify_lir_transformation(
            before_lir, after_lir,
            stage_name=stage_name,
            parameter_bounds=parameter_bounds,
            use_smt=use_smt,
            finite_limit=finite_limit,
        )
        if prev_after is not None and res['before_digest'] != prev_after:
            chain_ok = False
            res['chain_continuity'] = 'BROKEN'
        else:
            res['chain_continuity'] = 'OK'
        prev_after = res['after_digest']
        stage_results.append(res)

    statuses = {r['status'] for r in stage_results}
    if not chain_ok or 'COUNTEREXAMPLE' in statuses or 'MISMATCH' in statuses:
        overall = 'FAILED'
    elif 'UNSOUND_LOWERING' in statuses:
        overall = 'UNSOUND_LOWERING'
    elif 'INCOMPLETE' in statuses:
        overall = 'INCOMPLETE'
    elif statuses <= {'PROVED'}:
        overall = 'VERIFIED'
    else:
        overall = 'BOUNDED_VERIFIED'

    return {
        'schema': IR_VERIFY_SCHEMA,
        'version': IR_VERIFY_VERSION,
        'status': overall,
        'chain_continuous': chain_ok,
        'stage_count': len(stage_results),
        'stages': stage_results,
    }


def verify_lir_lowering_pipeline(
    source_lir: dict[str, Any],
    target_contract: dict[str, str],
    *,
    optimize: bool = True,
    use_smt: bool = True,
    parameter_bounds: dict[str, Any] | None = None,
    prior_stages: list[tuple[str, dict[str, Any], dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any] | None]]:
    """Shared pipeline runner: optional lir_optimize + lower_<target> verified end-to-end."""
    stages: list[tuple[str, dict[str, Any], dict[str, Any]]] = list(prior_stages or ())
    current = stages[-1][2] if stages else source_lir
    opt_lir: dict[str, Any] | None = None
    if optimize:
        opt_lir = optimize_lir(current)
        stages.append(('optimize', current, opt_lir))
        current = opt_lir
    target_lir = lower_lir_for_target(current, target_contract)
    stages.append((f'lower_{target_contract["language"]}', current, target_lir))
    report = verify_pipeline(stages, parameter_bounds=parameter_bounds, use_smt=use_smt)
    return report, {'source': source_lir, 'opt': opt_lir, 'target': target_lir}


def verify_uir_pipeline(
    pre_opt_lir: dict[str, Any],
    target_lang: str,
    *,
    post_opt_mod: Any = None,
    optimize: bool = True,
    use_smt: bool = True,
    parameter_bounds: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any] | None]]:
    """Shared UIR verification pipeline checking uir_optimize (if provided), optimize, and lower_<target>."""
    prior: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    uir_opt_lir: dict[str, Any] | None = None
    if optimize and post_opt_mod is not None:
        uir_opt_lir = from_uir(post_opt_mod, source_contract=pre_opt_lir['source_contract'])
        prior.append(('uir_optimize', pre_opt_lir, uir_opt_lir))
    report, artifacts = verify_lir_lowering_pipeline(
        pre_opt_lir,
        contract_for_language(target_lang),
        optimize=optimize,
        use_smt=use_smt,
        parameter_bounds=parameter_bounds,
        prior_stages=prior,
    )
    artifacts['uir_opt'] = uir_opt_lir
    return report, artifacts
