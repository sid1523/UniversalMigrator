"""CPP operation templates and semantic requirements."""
from .records import operation
from .shared import (
    NATIVE_PRECOND_CONTRACT,
    c_runtime_operations,
    container_operations,
    math_f64_operations,
    scalar_operations,
)

_CPP_OWN = ('cpp_native_ownership_lifetime_and_failure_semantics_preserved',)
_CPP_NATIVE = (
    ('cpp.algorithm.binary_search', 'std::binary_search({first}, {last}, {x})', 'bool', ('first', 'last', 'x'), 'std::binary_search', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('algorithm',), ()),
    ('cpp.algorithm.find', 'std::find({first}, {last}, {x})', 'iterator', ('first', 'last', 'x'), 'std::find', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('algorithm',), ()),
    ('cpp.algorithm.reverse', 'std::reverse({first}, {last});', 'unit', ('first', 'last'), 'std::reverse', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('algorithm',), ()),
    ('cpp.algorithm.sort', 'std::sort({first}, {last});', 'unit', ('first', 'last'), 'std::sort', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('algorithm',), ()),
    ('cpp.algorithm.stable_sort', 'std::stable_sort({first}, {last});', 'unit', ('first', 'last'), 'std::stable_sort', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('algorithm',), ()),
    ('cpp.chrono.steady_now', 'std::chrono::steady_clock::now()', 'time_point', (), 'std::chrono::steady_clock::now', NATIVE_PRECOND_CONTRACT, 'time', 'expression', ('chrono',), ()),
    ('cpp.delete.array', 'delete[] {p};', 'unit', ('p',), 'delete[]', _CPP_OWN, 'deallocation', 'statement', ('new',), ()),
    ('cpp.delete.scalar', 'delete {p};', 'unit', ('p',), 'delete', _CPP_OWN, 'deallocation', 'statement', ('new',), ()),
    ('cpp.filesystem.exists', 'std::filesystem::exists({p})', 'bool_or_exception', ('p',), 'std::filesystem::exists', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('filesystem',), ()),
    ('cpp.filesystem.remove', 'std::filesystem::remove({p})', 'bool_or_exception', ('p',), 'std::filesystem::remove', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('filesystem',), ()),
    ('cpp.move.cast', 'std::move({x})', 'xvalue', ('x',), 'std::move', _CPP_OWN, 'pure', 'expression', ('utility',), ()),
    ('cpp.mutex.lock', '{m}.lock();', 'unit', ('m',), 'lock', NATIVE_PRECOND_CONTRACT, 'synchronization', 'statement', ('mutex',), ()),
    ('cpp.mutex.unlock', '{m}.unlock();', 'unit', ('m',), 'unlock', NATIVE_PRECOND_CONTRACT, 'synchronization', 'statement', ('mutex',), ()),
    ('cpp.new.array', 'new {T}[{n}]', 'raw_mut_pointer', ('n',), 'new[]', _CPP_OWN, 'allocation', 'expression', ('new',), ('T',)),
    ('cpp.new.value', 'new {T}({x})', 'raw_mut_pointer', ('x',), 'new', _CPP_OWN, 'allocation', 'expression', ('new',), ('T',)),
    ('cpp.shared.make', 'std::make_shared<{T}>({x})', 'cpp_shared_ptr', ('x',), 'std::make_shared', _CPP_OWN, 'allocation', 'expression', ('memory',), ('T',)),
    ('cpp.thread.join', '{t}.join();', 'unit', ('t',), 'join', NATIVE_PRECOND_CONTRACT, 'synchronization', 'statement', ('thread',), ()),
    ('cpp.unique.make', 'std::make_unique<{T}>({x})', 'cpp_unique_ptr', ('x',), 'std::make_unique', _CPP_OWN, 'allocation', 'expression', ('memory',), ('T',)),
    ('cpp.unique.release', '{p}.release()', 'raw_mut_pointer', ('p',), 'release', _CPP_OWN, 'write', 'expression', ('memory',), ()),
    ('cpp.unique.reset', '{p}.reset();', 'unit', ('p',), 'reset', _CPP_OWN, 'deallocation', 'statement', ('memory',), ()),
)

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **c_runtime_operations('cpp'),
    **math_f64_operations('cpp'),
    **container_operations('cpp'),
    **{
        op_id: operation(
            tmpl, returns=ret, parameters=params, symbols=(sym,),
            requirements=req, effect=eff, form=form, imports=imp, type_parameters=tp,
        )
        for op_id, tmpl, ret, params, sym, req, eff, form, imp, tp in _CPP_NATIVE
    },
    'layout.alignof_type': operation('alignof({T})', returns='usize', parameters=(), symbols=('alignof',), requirements=('type_is_sized_and_layout_preserved',), type_parameters=('T',)),
    'layout.sizeof_type': operation('sizeof({T})', returns='usize', parameters=(), symbols=('sizeof',), requirements=('type_is_sized_and_layout_preserved',), type_parameters=('T',)),
    'pointer.is_null': operation('{p} == nullptr', returns='bool', parameters=('p',), symbols=('nullptr',), requirements=('operand_is_raw_pointer',)),
    'pointer.null_const': operation('static_cast<const {T} *>(nullptr)', returns='raw_const_pointer', parameters=(), symbols=('nullptr',), requirements=('pointee_type_is_sized_and_ffi_compatible',), type_parameters=('T',)),
    'pointer.null_mut': operation('static_cast<{T} *>(nullptr)', returns='raw_mut_pointer', parameters=(), symbols=('nullptr',), requirements=('pointee_type_is_sized_and_ffi_compatible',), type_parameters=('T',)),
}.items()))
