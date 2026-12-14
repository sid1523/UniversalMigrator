"""C operation templates and semantic requirements."""
from .records import operation
from .shared import (
    NATIVE_PRECOND_CONTRACT,
    c_runtime_operations,
    math_f64_operations,
    scalar_operations,
)

_C_NATIVE = (
    ('c.bsearch', 'bsearch({key}, {base}, {count}, {size}, {cmp})', 'nullable_pointer', ('key', 'base', 'count', 'size', 'cmp'), 'bsearch', 'read', 'expression', ('stdlib.h',)),
    ('c.clock', 'clock()', 'clock_t', (), 'clock', 'time', 'expression', ('time.h',)),
    ('c.mtx_lock', 'mtx_lock({m})', 'status_int', ('m',), 'mtx_lock', 'synchronization', 'expression', ('threads.h',)),
    ('c.mtx_unlock', 'mtx_unlock({m})', 'status_int', ('m',), 'mtx_unlock', 'synchronization', 'expression', ('threads.h',)),
    ('c.qsort', 'qsort({base}, {count}, {size}, {cmp});', 'unit', ('base', 'count', 'size', 'cmp'), 'qsort', 'write', 'statement', ('stdlib.h',)),
    ('c.strtod', 'strtod({s}, {end})', 'f64', ('s', 'end'), 'strtod', 'write', 'expression', ('stdlib.h',)),
    ('c.strtol', 'strtol({s}, {end}, {base})', 'long', ('s', 'end', 'base'), 'strtol', 'write', 'expression', ('stdlib.h',)),
    ('c.thrd_join', 'thrd_join({t}, {out})', 'status_int', ('t', 'out'), 'thrd_join', 'synchronization', 'expression', ('threads.h',)),
    ('c.time', 'time({p})', 'time_t', ('p',), 'time', 'time', 'expression', ('time.h',)),
)

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **c_runtime_operations('c'),
    **math_f64_operations('c'),
    **{
        op_id: operation(
            tmpl, returns=ret, parameters=params, symbols=(sym,),
            requirements=NATIVE_PRECOND_CONTRACT, effect=eff, form=form, imports=imp,
        )
        for op_id, tmpl, ret, params, sym, eff, form, imp in _C_NATIVE
    },
    'layout.alignof_type': operation('_Alignof({T})', returns='usize', parameters=(), symbols=('_Alignof',), requirements=('type_is_sized_and_layout_preserved',), type_parameters=('T',)),
    'layout.sizeof_type': operation('sizeof({T})', returns='usize', parameters=(), symbols=('sizeof',), requirements=('type_is_sized_and_layout_preserved',), type_parameters=('T',)),
    'pointer.is_null': operation('{p} == NULL', returns='bool', parameters=('p',), symbols=('NULL',), requirements=('operand_is_raw_pointer',), imports=('stddef.h',)),
    'pointer.null_const': operation('((const {T} *)0)', returns='raw_const_pointer', parameters=(), symbols=('NULL',), requirements=('pointee_type_is_sized_and_ffi_compatible',), type_parameters=('T',)),
    'pointer.null_mut': operation('(({T} *)0)', returns='raw_mut_pointer', parameters=(), symbols=('NULL',), requirements=('pointee_type_is_sized_and_ffi_compatible',), type_parameters=('T',)),
}.items()))
