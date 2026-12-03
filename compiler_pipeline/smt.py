"""Translation validation for total, fixed-width bitvector expressions.

Uses the Z3 C API from a system library or the optional z3-solver wheel. No proof is
returned for undefined, trapping, implementation-defined or unsupported nodes.
"""
import ctypes as C
import ctypes.util
from importlib.util import find_spec
from pathlib import Path
import sys
import semantic_core as core


class UnsupportedModel(ValueError):
    pass


def bv(value, width):
    return f'(_ bv{value % (1 << width)} {width})'


def term(e, profile, symbols):
    w = e.type.width
    if e.kind == 'literal':
        if type(e.value) is not int or not e.type.lo <= e.value <= e.type.hi:
            raise UnsupportedModel('invalid literal')
        return bv(e.value, w)
    if e.kind == 'parameter':
        if e.value not in symbols or symbols[e.value][1] != e.type:
            raise UnsupportedModel('unresolved parameter')
        return symbols[e.value][0]
    args = [term(a, profile, symbols) for a in e.args]
    if e.kind in ('add', 'sub', 'mul'):
        if core._sem(e, profile).overflow != core.OverflowMode.WRAPPING:
            raise UnsupportedModel('non-total arithmetic')
        return f'(bv{e.kind} {args[0]} {args[1]})'
    if e.kind in core.BIT:
        op = {'and': 'bvand', 'or': 'bvor', 'xor': 'bvxor', 'bitand': 'bvand', 'bitor': 'bvor', 'bitxor': 'bvxor'}.get(e.kind)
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
        if e.type.signed and profile.language == 'c' and not (e.type.lo <= source.lo and source.hi <= e.type.hi):
            raise UnsupportedModel('C signed conversion')
        if source.width == w: return args[0]
        if source.width > w: return f'((_ extract {w-1} 0) {args[0]})'
        extension = 'sign_extend' if source.signed else 'zero_extend'
        return f'((_ {extension} {w-source.width}) {args[0]})'
    raise UnsupportedModel(e.kind)


def find_z3_library():
    system_library = ctypes.util.find_library('z3')
    if system_library:
        return system_library
    spec = find_spec('z3')
    if spec is None or spec.origin is None:
        return None
    filename = {'win32': 'libz3.dll', 'darwin': 'libz3.dylib'}.get(sys.platform, 'libz3.so')
    library = Path(spec.origin).resolve().parent / 'lib' / filename
    return str(library) if library.is_file() else None


def run_z3(script):
    name = find_z3_library()
    if not name:
        return None
    lib = C.CDLL(name)
    def bind(n, result, *args):
        f = getattr(lib, n)
        f.restype, f.argtypes = result, args
        return f
    ptr = C.c_void_p
    config = bind('Z3_mk_config', ptr)()
    destroy_config = bind('Z3_del_config', None, ptr)
    create = bind('Z3_mk_context', ptr, ptr)
    context = create(config)
    destroy_config(config)
    destroy = bind('Z3_del_context', None, ptr)
    evaluate = bind('Z3_eval_smtlib2_string', C.c_char_p, ptr, C.c_char_p)
    # Avoid the default native fatal error handler; malformed queries are not proofs.
    handler_type = C.CFUNCTYPE(None, ptr, C.c_uint)
    errors = []
    handler = handler_type(lambda _, code: errors.append(code))
    bind('Z3_set_error_handler', None, ptr, handler_type)(context, handler)
    try:
        result = evaluate(context, script.encode())
        return result.decode() if result and not errors else 'error'
    finally:
        destroy(context)


def verify(before, after, parameters, profile, *, timeout_ms=1000):
    if before.type != after.type or type(timeout_ms) is not int or not 1 <= timeout_ms <= 10000:
        return {'status': 'unsupported', 'reason': 'type or timeout'}
    parameters = tuple(parameters)
    if len({p.name for p in parameters}) != len(parameters):
        return {'status': 'unsupported', 'reason': 'duplicate parameter'}
    symbols = {p.name: (f'v{i}', p.type) for i, p in enumerate(parameters)}
    try:
        for expression in (before, after):
            core.validate_ir(core.FunctionIR('validate_expr', parameters, expression.type, expression, profile))
        a, b = term(before, profile, symbols), term(after, profile, symbols)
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
    lines += [f'(assert (distinct {a} {b}))', '(check-sat)']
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
            result['model'] = run_z3(query + '\n(get-model)')
        return result
    except (OSError, AttributeError) as e:
        return {'status': 'unavailable', 'reason': str(e)}
