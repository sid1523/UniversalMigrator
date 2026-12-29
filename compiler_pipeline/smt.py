"""Translation validation for total, fixed-width bitvector expressions.

Uses the Z3 C API from a system library or the optional z3-solver wheel. No proof is
returned for undefined, trapping, implementation-defined or unsupported nodes.
"""
import ctypes as C
import ctypes.util
import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import NamedTuple

import compiler_pipeline.native.semantic_core as core


class UnsupportedModel(ValueError):
    pass


def bv(value, width):
    return f'(_ bv{value % (1 << width)} {width})'


def term(e, profile, symbols, *, defined=None):
    w = e.type.width
    if e.kind == 'literal':
        if type(e.value) is not int or not e.type.lo <= e.value <= e.type.hi:
            raise UnsupportedModel('invalid literal')
        return bv(e.value, w)
    if e.kind == 'parameter':
        if e.value not in symbols or symbols[e.value][1] != e.type:
            raise UnsupportedModel('unresolved parameter')
        return symbols[e.value][0]
    if e.kind == 'let':
        initializer, body = e.args
        initial = term(initializer,profile,symbols,defined=defined)
        name = f'local{len(symbols)}'
        tail_guards = [] if defined is not None else None
        tail = term(body,profile,{**symbols,e.value:(name,initializer.type)},defined=tail_guards)
        if tail_guards:
            combined = tail_guards[0] if len(tail_guards) == 1 else '(and ' + ' '.join(tail_guards) + ')'
            defined.append(f'(let (({name} {initial})) {combined})')
        return f'(let (({name} {initial})) {tail})'
    guards = [[] for _ in e.args]
    args = [term(a, profile, symbols, defined=g if defined is not None else None)
            for a, g in zip(e.args, guards)]
    if defined is not None:
        if e.kind == 'select':
            condition = f'(distinct {args[0]} {bv(0,e.args[0].type.width)})'
            defined.extend(guards[0])
            defined.extend(f'(=> {condition} {guard})' for guard in guards[1])
            defined.extend(f'(=> (not {condition}) {guard})' for guard in guards[2])
        else:
            for group in guards:
                defined.extend(group)
    if e.kind in ('add', 'sub', 'mul'):
        mode = core._sem(e, profile).overflow
        result = f'(bv{e.kind} {args[0]} {args[1]})'
        if mode != core.OverflowMode.WRAPPING:
            if defined is None or mode == core.OverflowMode.SATURATING:
                raise UnsupportedModel('non-total arithmetic')
            extension = 'sign_extend' if e.type.signed else 'zero_extend'
            wide = ' '.join(f'((_ {extension} {w}) {arg})' for arg in args)
            defined.append(f'(= ((_ {extension} {w}) {result}) (bv{e.kind} {wide}))')
        return result
    if e.kind in ('div', 'rem') and defined is not None:
        a, b = args
        semantics = core._sem(e, profile)
        defined.append(f'(distinct {b} {bv(0,w)})')
        wrapping_min = semantics.overflow == core.OverflowMode.WRAPPING and semantics.invalid_division in ('exception','panic')
        if e.type.signed and not wrapping_min:
            defined.append(f'(not (and (= {a} {bv(e.type.lo,w)}) (= {b} {bv(-1,w)})))')
        sign = 's' if e.type.signed else 'u'
        return f'(bv{sign}{e.kind} {a} {b})'
    if e.kind in core.SHIFTS:
        a, b = args
        width = e.args[1].type.width
        masks_shift_count = profile.language in ('java', 'csharp')  # every shift has a value there
        if profile.language == 'rust' and profile.rust_overflow_checks is False:
            b = f'(bvand {b} {bv(w-1,width)})'
        elif masks_shift_count:
            b = f'(bvand {b} {bv(w-1,width)})'
        else:
            if defined is None:
                raise UnsupportedModel('shift count requires a totality proof')
            defined.append(f'(bvult {b} {bv(w,width)})')
        if width > w:
            b = f'((_ extract {w-1} 0) {b})'
        elif width < w:
            b = f'((_ zero_extend {w-width}) {b})'
        op = 'bvshl' if e.kind == 'shl' else 'bvashr' if e.type.signed else 'bvlshr'
        result = f'({op} {a} {b})'
        if profile.language != 'rust' and not masks_shift_count and e.type.signed:
            defined.append(f'(bvsge {a} {bv(0,w)})')
            if e.kind == 'shl':
                defined.extend((f'(bvsge {result} {bv(0,w)})',f'(= (bvlshr {result} {b}) {a})'))
        return result
    if e.kind in core.BIT:
        op = {'and': 'bvand', 'or': 'bvor', 'xor': 'bvxor'}.get(e.kind)
        if op is None:
            raise UnsupportedModel(e.kind)
        return f'({op} {args[0]} {args[1]})'
    if e.kind in core.CMP:
        signed = 's' if e.args[0].type.signed else 'u'
        a, b = args
        if e.kind == 'eq': cond = f'(= {a} {b})'
        elif e.kind == 'ne': cond = f'(not (= {a} {b}))'
        else: cond = f'(bv{signed}{e.kind} {a} {b})'
        return f'(ite {cond} {bv(1,w)} {bv(0,w)})'
    if e.kind == 'select':
        return f'(ite (distinct {args[0]} {bv(0,e.args[0].type.width)}) {args[1]} {args[2]})'
    if e.kind == 'cast':
        source = e.args[0].type
        if e.type.signed and profile.language in ('c', 'cpp') and not (e.type.lo <= source.lo and source.hi <= e.type.hi):
            raise UnsupportedModel('C signed conversion')
        if source.width == w: return args[0]
        if source.width > w: return f'((_ extract {w-1} 0) {args[0]})'
        extension = 'sign_extend' if source.signed else 'zero_extend'
        return f'((_ {extension} {w-source.width}) {args[0]})'
    if e.kind == 'sequence' and defined is not None:
        return args[1]
    raise UnsupportedModel(e.kind)


_Z3_ERROR_HANDLER_TYPE = C.CFUNCTYPE(None, C.c_void_p, C.c_uint)


class _Z3Api(NamedTuple):
    lib: C.CDLL
    mk_config: object
    del_config: object
    set_param_value: object
    mk_context: object
    del_context: object
    set_error_handler: object
    mk_string_symbol: object
    mk_solver_for_logic: object
    solver_inc_ref: object
    solver_dec_ref: object
    solver_from_string: object
    solver_check: object
    solver_get_model: object
    model_inc_ref: object
    model_dec_ref: object
    model_to_string: object


@lru_cache(maxsize=1)
def find_z3_library():
    system_library = ctypes.util.find_library('z3') or ctypes.util.find_library('libz3')
    if system_library:
        return system_library
    spec = find_spec('z3')
    if spec is None or spec.origin is None:
        return None
    filename = {'win32': 'libz3.dll', 'darwin': 'libz3.dylib'}.get(sys.platform, 'libz3.so')
    library = Path(spec.origin).resolve().parent / 'lib' / filename
    return str(library) if library.is_file() else None


@lru_cache(maxsize=4)
def _z3_api(name: str) -> _Z3Api:
    lib = C.CDLL(name)
    ptr = C.c_void_p

    def bind(fn_name, result, *args):
        f = getattr(lib, fn_name)
        f.restype, f.argtypes = result, args
        return f

    return _Z3Api(
        lib=lib,
        mk_config=bind('Z3_mk_config', ptr),
        del_config=bind('Z3_del_config', None, ptr),
        set_param_value=bind('Z3_set_param_value', None, ptr, C.c_char_p, C.c_char_p),
        mk_context=bind('Z3_mk_context', ptr, ptr),
        del_context=bind('Z3_del_context', None, ptr),
        set_error_handler=bind('Z3_set_error_handler', None, ptr, _Z3_ERROR_HANDLER_TYPE),
        mk_string_symbol=bind('Z3_mk_string_symbol', ptr, ptr, C.c_char_p),
        mk_solver_for_logic=bind('Z3_mk_solver_for_logic', ptr, ptr, ptr),
        solver_inc_ref=bind('Z3_solver_inc_ref', None, ptr, ptr),
        solver_dec_ref=bind('Z3_solver_dec_ref', None, ptr, ptr),
        solver_from_string=bind('Z3_solver_from_string', None, ptr, ptr, C.c_char_p),
        solver_check=bind('Z3_solver_check', C.c_int, ptr, ptr),
        solver_get_model=bind('Z3_solver_get_model', ptr, ptr, ptr),
        model_inc_ref=bind('Z3_model_inc_ref', None, ptr, ptr),
        model_dec_ref=bind('Z3_model_dec_ref', None, ptr, ptr),
        model_to_string=bind('Z3_model_to_string', C.c_char_p, ptr, ptr),
    )


@lru_cache(maxsize=2048)
def _run_z3_cached(name: str, script: str):
    api = _z3_api(name)
    option, _, assertions = script.partition('\n(set-logic QF_BV)\n')
    timeout = option.removeprefix('(set-option :timeout ').removesuffix(')')
    if not assertions.endswith('\n(check-sat)') or not timeout.isdecimal():
        return 'error'
    config = api.mk_config()
    api.set_param_value(config, b'timeout', timeout.encode())
    context = api.mk_context(config)
    api.del_config(config)
    # Avoid the default native fatal error handler; malformed queries are not proofs.
    errors = []
    handler = _Z3_ERROR_HANDLER_TYPE(lambda _, code: errors.append(code))
    api.set_error_handler(context, handler)
    try:
        solver = api.mk_solver_for_logic(context, api.mk_string_symbol(context, b'QF_BV'))
        api.solver_inc_ref(context, solver)
        try:
            api.solver_from_string(context, solver, assertions.removesuffix('\n(check-sat)').encode())
            if errors:
                return 'error'
            result = api.solver_check(context, solver)
            if result != 1:
                return {-1: 'unsat', 0: 'unknown'}.get(result, 'error') if not errors else 'error'
            model = api.solver_get_model(context, solver)
            if not model:
                return 'error'
            api.model_inc_ref(context, model)
            try:
                value = api.model_to_string(context, model)
                return ('sat\n' + value.decode()) if value is not None and not errors else 'error'
            finally:
                api.model_dec_ref(context, model)
        finally:
            api.solver_dec_ref(context, solver)
    finally:
        api.del_context(context)


def run_z3(script):
    name = find_z3_library()
    if not name:
        return None
    return _run_z3_cached(name, script)


def clear_z3_cache():
    find_z3_library.cache_clear()
    _z3_api.cache_clear()
    _run_z3_cached.cache_clear()


def verify(before, after, parameters, profile, *, timeout_ms=1000, prove_defined=False):
    if before.type != after.type or type(timeout_ms) is not int or not 1 <= timeout_ms <= 10000:
        return {'status': 'unsupported', 'reason': 'type or timeout'}
    parameters = tuple(parameters)
    if len({p.name for p in parameters}) != len(parameters):
        return {'status': 'unsupported', 'reason': 'duplicate parameter'}
    symbols = {p.name: (f'v{i}', p.type) for i, p in enumerate(parameters)}
    try:
        for expression in (before, after):
            core.validate_ir(core.FunctionIR('validate_expr', parameters, expression.type, expression, profile))
        guards = [] if prove_defined else None
        a, b = (term(expression, profile, symbols, defined=guards) for expression in (before, after))
    except (UnsupportedModel, core.SemanticError) as e:
        return {'status': 'unsupported', 'reason': str(e)}
    lines = [f'(set-option :timeout {timeout_ms})', '(set-logic QF_BV)']
    for p in parameters:
        name, t = symbols[p.name]
        lines.append(f'(declare-const {name} (_ BitVec {t.width}))')
        if p.bounds is not None:
            lo, hi = p.bounds
            sign = 's' if t.signed else 'u'
            lines.append(f'(assert (and (bv{sign}ge {name} {bv(lo,t.width)}) (bv{sign}le {name} {bv(hi,t.width)})))')
    equal = f'(= {a} {b})'
    claim = f'(and {" ".join(guards)} {equal})' if guards else equal
    lines += [f'(assert (not {claim}))', '(check-sat)']
    query = '\n'.join(lines)
    try:
        output = run_z3(query)
        if output is None:
            return {'status': 'unavailable', 'reason': 'Z3 shared library not found'}
        status = output.strip().splitlines()[0] if output.strip() else ''
        result = {'status': {'unsat': 'equivalent', 'sat': 'counterexample', 'unknown': 'unknown'}.get(status, 'error'),
                  'solver': 'Z3 C API', 'logic': 'QF_BV', 'query': query,
                  'scope': 'expression values on declared total bitvector domain; not native execution'}
        if status == 'sat':
            result['model'] = output.partition('\n')[2]
        return result
    except (OSError, AttributeError) as e:
        return {'status': 'unavailable', 'reason': str(e)}
