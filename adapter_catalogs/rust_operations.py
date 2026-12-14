"""RUST operation templates and semantic requirements."""
from .records import operation
from .shared import (
    NATIVE_PRECOND_CONTRACT,
    c_runtime_operations,
    container_operations,
    math_f64_operations,
    scalar_operations,
)

_RS_OWN = ('rust_native_ownership_lifetime_and_failure_semantics_preserved',)
_RS_UNSAFE = (*_RS_OWN, 'unsafe_operation_contract_proven', 'unsafe_emission_authorized')
_RS_NATIVE = (
    ('rust.alloc.dealloc', 'unsafe {{ std::alloc::dealloc({p}, {layout}) }};', 'unit', ('p', 'layout'), 'dealloc', _RS_UNSAFE, 'deallocation', 'statement', ('std::alloc',), ()),
    ('rust.alloc.layout', 'std::alloc::Layout::new::<{T}>()', 'layout', (), 'Layout::new', _RS_OWN, 'pure', 'expression', ('std::alloc',), ('T',)),
    ('rust.alloc.raw', 'unsafe {{ std::alloc::alloc({layout}) }}', 'nullable_raw_u8_pointer', ('layout',), 'alloc', _RS_UNSAFE, 'allocation', 'expression', ('std::alloc',), ()),
    ('rust.alloc.zeroed', 'unsafe {{ std::alloc::alloc_zeroed({layout}) }}', 'nullable_raw_u8_pointer', ('layout',), 'alloc_zeroed', _RS_UNSAFE, 'allocation', 'expression', ('std::alloc',), ()),
    ('rust.arc.clone', 'std::sync::Arc::clone(&{p})', 'arc', ('p',), 'Arc::clone', _RS_OWN, 'write', 'expression', ('std::sync',), ()),
    ('rust.arc.new', 'std::sync::Arc::new({x})', 'arc', ('x',), 'Arc::new', _RS_OWN, 'allocation', 'expression', ('std::sync',), ()),
    ('rust.box.from_raw', 'unsafe {{ std::boxed::Box::from_raw({p}) }}', 'box', ('p',), 'Box::from_raw', _RS_UNSAFE, 'write', 'expression', ('std::boxed',), ()),
    ('rust.box.into_raw', 'std::boxed::Box::into_raw({p})', 'raw_mut_pointer', ('p',), 'Box::into_raw', _RS_OWN, 'write', 'expression', ('std::boxed',), ()),
    ('rust.box.new', 'std::boxed::Box::new({x})', 'box', ('x',), 'Box::new', _RS_OWN, 'allocation', 'expression', ('std::boxed',), ()),
    ('rust.drop', 'std::mem::drop({x});', 'unit', ('x',), 'drop', _RS_OWN, 'deallocation', 'statement', ('std::mem',), ()),
    ('rust.fs.read', 'std::fs::read({p})', 'result_bytes', ('p',), 'std::fs::read', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('std::fs',), ()),
    ('rust.fs.read_to_string', 'std::fs::read_to_string({p})', 'result_utf8_string', ('p',), 'std::fs::read_to_string', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('std::fs',), ()),
    ('rust.fs.remove_file', 'std::fs::remove_file({p})', 'result_unit', ('p',), 'std::fs::remove_file', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('std::fs',), ()),
    ('rust.fs.write', 'std::fs::write({p}, {data})', 'result_unit', ('p', 'data'), 'std::fs::write', NATIVE_PRECOND_CONTRACT, 'io', 'expression', ('std::fs',), ()),
    ('rust.mutex.lock', '{m}.lock()', 'lock_result_guard', ('m',), 'lock', NATIVE_PRECOND_CONTRACT, 'synchronization', 'expression', ('std::sync',), ()),
    ('rust.ptr.copy', 'unsafe {{ std::ptr::copy({src}, {dst}, {count}) }};', 'unit', ('src', 'dst', 'count'), 'ptr::copy', _RS_UNSAFE, 'write', 'statement', ('std::ptr',), ()),
    ('rust.ptr.copy_nonoverlapping', 'unsafe {{ std::ptr::copy_nonoverlapping({src}, {dst}, {count}) }};', 'unit', ('src', 'dst', 'count'), 'copy_nonoverlapping', _RS_UNSAFE, 'write', 'statement', ('std::ptr',), ()),
    ('rust.ptr.read', 'unsafe {{ std::ptr::read({p}) }}', 'element_value', ('p',), 'ptr::read', _RS_UNSAFE, 'read', 'expression', ('std::ptr',), ()),
    ('rust.ptr.write', 'unsafe {{ std::ptr::write({p}, {x}) }};', 'unit', ('p', 'x'), 'ptr::write', _RS_UNSAFE, 'write', 'statement', ('std::ptr',), ()),
    ('rust.ptr.write_bytes', 'unsafe {{ std::ptr::write_bytes({dst}, {byte}, {count}) }};', 'unit', ('dst', 'byte', 'count'), 'write_bytes', _RS_UNSAFE, 'write', 'statement', ('std::ptr',), ()),
    ('rust.rc.clone', 'std::rc::Rc::clone(&{p})', 'rc', ('p',), 'Rc::clone', _RS_OWN, 'write', 'expression', ('std::rc',), ()),
    ('rust.rc.new', 'std::rc::Rc::new({x})', 'rc', ('x',), 'Rc::new', _RS_OWN, 'allocation', 'expression', ('std::rc',), ()),
    ('rust.result.is_err', '{r}.is_err()', 'bool', ('r',), 'is_err', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('std::result',), ()),
    ('rust.result.is_ok', '{r}.is_ok()', 'bool', ('r',), 'is_ok', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('std::result',), ()),
    ('rust.slice.binary_search', '{v}.binary_search(&{x})', 'result_index', ('v', 'x'), 'binary_search', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('std::slice',), ()),
    ('rust.slice.reverse', '{v}.reverse();', 'unit', ('v',), 'reverse', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('std::slice',), ()),
    ('rust.slice.sort', '{v}.sort();', 'unit', ('v',), 'sort', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('std::slice',), ()),
    ('rust.slice.sort_unstable', '{v}.sort_unstable();', 'unit', ('v',), 'sort_unstable', NATIVE_PRECOND_CONTRACT, 'write', 'statement', ('std::slice',), ()),
    ('rust.string.as_bytes', '{s}.as_bytes()', 'borrowed_bytes', ('s',), 'as_bytes', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('std::str',), ()),
    ('rust.string.chars', '{s}.chars()', 'unicode_scalar_iterator', ('s',), 'chars', NATIVE_PRECOND_CONTRACT, 'read', 'expression', ('std::str',), ()),
    ('rust.string.from_utf8', 'String::from_utf8({v})', 'result_utf8_string', ('v',), 'String::from_utf8', NATIVE_PRECOND_CONTRACT, 'write', 'expression', ('std::string',), ()),
    ('rust.thread.join', '{t}.join()', 'thread_result', ('t',), 'join', NATIVE_PRECOND_CONTRACT, 'synchronization', 'expression', ('std::thread',), ()),
    ('rust.time.instant_now', 'std::time::Instant::now()', 'rust_instant', (), 'Instant::now', NATIVE_PRECOND_CONTRACT, 'time', 'expression', ('std::time',), ()),
)

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **c_runtime_operations('rust'),
    **math_f64_operations('rust'),
    **container_operations('rust'),
    **{
        op_id: operation(
            tmpl, returns=ret, parameters=params, symbols=(sym,),
            requirements=req, effect=eff, form=form, imports=imp, type_parameters=tp,
        )
        for op_id, tmpl, ret, params, sym, req, eff, form, imp, tp in _RS_NATIVE
    },
    'layout.alignof_type': operation('std::mem::align_of::<{T}>()', returns='usize', parameters=(), symbols=('std::mem::align_of', 'align_of'), requirements=('type_is_sized_and_layout_preserved',), imports=('std::mem',), type_parameters=('T',)),
    'layout.sizeof_type': operation('std::mem::size_of::<{T}>()', returns='usize', parameters=(), symbols=('std::mem::size_of', 'size_of'), requirements=('type_is_sized_and_layout_preserved',), imports=('std::mem',), type_parameters=('T',)),
    'pointer.is_null': operation('{p}.is_null()', returns='bool', parameters=('p',), symbols=('is_null',), requirements=('operand_is_raw_pointer',)),
    'pointer.null_const': operation('std::ptr::null::<{T}>()', returns='raw_const_pointer', parameters=(), symbols=('std::ptr::null',), requirements=('pointee_type_is_sized_and_ffi_compatible',), imports=('std::ptr',), type_parameters=('T',)),
    'pointer.null_mut': operation('std::ptr::null_mut::<{T}>()', returns='raw_mut_pointer', parameters=(), symbols=('std::ptr::null_mut',), requirements=('pointee_type_is_sized_and_ffi_compatible',), imports=('std::ptr',), type_parameters=('T',)),
}.items()))
