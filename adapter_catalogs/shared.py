"""Shared catalog builders reused across language adapter inventories."""
from __future__ import annotations

from .records import operation, type_entry

NATIVE_PRECOND_CONTRACT = ('native_api_preconditions_and_error_contract_preserved',)

_C_COMPATIBLE_TYPES = {
    'array': type_entry(
        '{T0}[{extent}]',
        arity=(1,),
        attributes=('extent',),
        representation='inline fixed array',
        requirements=('array_layout_and_copy_semantics_preserved',),
    ),
    'c_char': type_entry('char', requirements=('c_char_abi_matches',)),
    'c_void': type_entry('void'),
    'f32': type_entry('float', requirements=('target_float_is_ieee_binary32',)),
    'f64': type_entry('double', requirements=('target_double_is_ieee_binary64',)),
    'named': type_entry('{name}', attributes=('name',), requirements=('named_type_definition_lowered_and_available',)),
    'ptr_const': type_entry(
        'const {T0} *',
        arity=(1,),
        ownership='untracked',
        representation='raw pointer',
        requirements=('raw_pointer_provenance_and_validity_preserved',),
    ),
    'ptr_mut': type_entry(
        '{T0} *',
        arity=(1,),
        ownership='untracked',
        representation='raw pointer',
        requirements=('raw_pointer_provenance_and_validity_preserved',),
    ),
    'qualified_const': type_entry(
        'const {T0}',
        arity=(1,),
        requirements=('const_qualification_preserved',),
    ),
    'unit': type_entry('void'),
}


def c_compatible_types() -> dict[str, dict]:
    """Return shared C-ABI compatible type definitions."""
    return {k: {**v, 'imports': list(v['imports']), 'notes': list(v['notes']), 'requirements': list(v['requirements']), 'arity': list(v['arity']), 'attributes': list(v['attributes'])} for k, v in _C_COMPATIBLE_TYPES.items()}


def c_abi_aliases() -> dict[str, dict[str, str]]:
    """Return C/C++ ABI width aliases per data model profile."""
    def _profile(long_signed: str, long_unsigned: str) -> dict[str, str]:
        return {
            'int': 'i32',
            'long': long_signed,
            'long int': long_signed,
            'long long': 'i64',
            'long long int': 'i64',
            'short': 'i16',
            'short int': 'i16',
            'signed': 'i32',
            'signed char': 'i8',
            'signed int': 'i32',
            'signed long': long_signed,
            'signed long int': long_signed,
            'signed long long': 'i64',
            'signed long long int': 'i64',
            'signed short': 'i16',
            'signed short int': 'i16',
            'unsigned': 'u32',
            'unsigned char': 'u8',
            'unsigned int': 'u32',
            'unsigned long': long_unsigned,
            'unsigned long int': long_unsigned,
            'unsigned long long': 'u64',
            'unsigned long long int': 'u64',
            'unsigned short': 'u16',
            'unsigned short int': 'u16',
        }

    return {
        'ILP32': _profile('i32', 'u32'),
        'LLP64': _profile('i32', 'u32'),
        'LP64': _profile('i64', 'u64'),
        'portable': {},
    }


def scalar_operations() -> dict[str, dict]:
    """Return shared boolean, comparison, and integer scalar operations."""
    ops: dict[str, dict] = {
        'bool.and': operation(
            '{a} && {b}',
            returns='bool',
            parameters=('a', 'b'),
            symbols=('&&',),
            requirements=('boolean_operands', 'short_circuit_effects_preserved'),
        ),
        'bool.not': operation(
            '!{x}',
            returns='bool',
            parameters=('x',),
            symbols=('!',),
            requirements=('boolean_operands',),
        ),
        'bool.or': operation(
            '{a} || {b}',
            returns='bool',
            parameters=('a', 'b'),
            symbols=('||',),
            requirements=('boolean_operands', 'short_circuit_effects_preserved'),
        ),
    }
    for name, sym in (('eq', '=='), ('ge', '>='), ('gt', '>'), ('le', '<='), ('lt', '<'), ('ne', '!=')):
        ops[f'compare.{name}'] = operation(
            f'{{a}} {sym} {{b}}',
            returns='bool',
            parameters=('a', 'b'),
            symbols=(sym,),
            requirements=('comparison_semantics_preserved',),
        )
    arith_reqs = (
        'operands_same_resolved_integer_type',
        'no_integer_overflow_or_invalid_division',
        'integer_promotion_and_result_type_preserved',
    )
    bit_reqs = (
        'operands_and_promotions_preserved',
        'shift_count_and_signed_shift_behavior_valid',
    )
    for name, sym in (('add', '+'), ('div', '/'), ('mul', '*'), ('rem', '%'), ('sub', '-')):
        ops[f'integer.{name}'] = operation(
            f'{{a}} {sym} {{b}}',
            returns='integer',
            parameters=('a', 'b'),
            symbols=(sym,),
            requirements=arith_reqs,
        )
    for name, sym in (('bit_and', '&'), ('bit_or', '|'), ('bit_shl', '<<'), ('bit_shr', '>>'), ('bit_xor', '^')):
        ops[f'integer.{name}'] = operation(
            f'{{a}} {sym} {{b}}',
            returns='integer',
            parameters=('a', 'b'),
            symbols=(sym,),
            requirements=bit_reqs,
        )
    return ops


_C_RUNTIME_SPECS = (
    ('c_heap.alloc', 'malloc', '({bytes})', 'nullable_c_void_pointer', ('bytes',), 'allocation', 'expression', 'heap', 'stdlib.h', 'cstdlib', ('c_allocator_family_and_pointer_ownership_preserved', 'allocation_failure_and_zero_size_behavior_preserved')),
    ('c_heap.calloc', 'calloc', '({count}, {bytes})', 'nullable_c_void_pointer', ('count', 'bytes'), 'allocation', 'expression', 'heap', 'stdlib.h', 'cstdlib', ('c_allocator_family_and_pointer_ownership_preserved', 'allocation_failure_and_zero_size_behavior_preserved')),
    ('c_heap.free', 'free', '({p})', 'unit', ('p',), 'deallocation', 'statement', 'heap', 'stdlib.h', 'cstdlib', ('c_allocator_family_and_pointer_ownership_preserved', 'allocation_failure_and_zero_size_behavior_preserved')),
    ('c_heap.realloc', 'realloc', '({p}, {bytes})', 'nullable_c_void_pointer', ('p', 'bytes'), 'allocation', 'expression', 'heap', 'stdlib.h', 'cstdlib', ('c_allocator_family_and_pointer_ownership_preserved', 'allocation_failure_and_zero_size_behavior_preserved')),
    ('c_memory.compare', 'memcmp', '({a}, {b}, {bytes})', 'signed_ordering_int', ('a', 'b', 'bytes'), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.copy', 'memcpy', '({dst}, {src}, {bytes})', 'destination_pointer', ('dst', 'src', 'bytes'), 'write', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved', 'source_and_destination_nonoverlapping')),
    ('c_memory.cstr_compare', 'strcmp', '({a}, {b})', 'signed_ordering_int', ('a', 'b'), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.cstr_copy', 'strcpy', '({dst}, {src})', 'destination_pointer', ('dst', 'src'), 'write', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved', 'source_and_destination_nonoverlapping')),
    ('c_memory.cstr_find', 'strchr', '({s}, {ch})', 'nullable_pointer', ('s', 'ch'), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.cstr_len', 'strlen', '({s})', 'usize', ('s',), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.cstr_ncompare', 'strncmp', '({a}, {b}, {n})', 'signed_ordering_int', ('a', 'b', 'n'), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.fill', 'memset', '({dst}, {byte}, {bytes})', 'destination_pointer', ('dst', 'byte', 'bytes'), 'write', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.find', 'memchr', '({p}, {byte}, {bytes})', 'nullable_pointer', ('p', 'byte', 'bytes'), 'read', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_memory.move', 'memmove', '({dst}, {src}, {bytes})', 'destination_pointer', ('dst', 'src', 'bytes'), 'write', 'expression', 'memory', 'string.h', 'cstring', ('valid_c_memory_ranges_and_lifetimes', 'native_c_api_contract_preserved')),
    ('c_stdio.close', 'fclose', '({file})', 'status_int', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.eof', 'feof', '({file})', 'status_int', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.error', 'ferror', '({file})', 'status_int', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.flush', 'fflush', '({file})', 'status_int', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.getc', 'fgetc', '({file})', 'int_or_eof', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.open', 'fopen', '({path}, {mode})', 'nullable_file_pointer', ('path', 'mode'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.putc', 'fputc', '({ch}, {file})', 'int_or_eof', ('ch', 'file'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.puts', 'puts', '({s})', 'status_int', ('s',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.read', 'fread', '({p}, {size}, {count}, {file})', 'usize', ('p', 'size', 'count', 'file'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.remove', 'remove', '({path})', 'status_int', ('path',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.rename', 'rename', '({src}, {dst})', 'status_int', ('src', 'dst'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.seek', 'fseek', '({file}, {offset}, {origin})', 'status_int', ('file', 'offset', 'origin'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.tell', 'ftell', '({file})', 'long_or_error', ('file',), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
    ('c_stdio.write', 'fwrite', '({p}, {size}, {count}, {file})', 'usize', ('p', 'size', 'count', 'file'), 'io', 'expression', 'stdio', 'stdio.h', 'cstdio', ('c_stdio_stream_and_error_contract_preserved',)),
)

_RUST_C_RT_REQS = (
    'c_runtime_symbols_linked_and_abi_verified',
    'ffi_argument_types_and_pointer_constness_verified',
    'unsafe_operation_contract_proven',
    'unsafe_emission_authorized',
)
_RUST_C_RT_NOTE = ('Uses the platform C runtime; not std::alloc or native Rust I/O.',)


def c_runtime_operations(lang: str) -> dict[str, dict]:
    """Return shared C runtime (heap, memory, stdio) operation definitions for C/C++/Rust."""
    ops: dict[str, dict] = {}
    semi = ';'
    for op_id, fn, args, ret, params, eff, form, mod, c_hdr, cpp_hdr, reqs in _C_RUNTIME_SPECS:
        tail = semi if form == 'statement' else ''
        if lang == 'c':
            tmpl, sym, imps, full_reqs, notes = f'{fn}{args}{tail}', fn, (c_hdr,), reqs, ()
        elif lang == 'cpp':
            sym = f'std::{fn}'
            tmpl, imps, full_reqs, notes = f'{sym}{args}{tail}', (cpp_hdr,), reqs, ()
        elif lang == 'rust':
            sym = f'migrator_c_{mod}::{fn}'
            tmpl = f'unsafe {{{{ {sym}{args} }}}}{tail}'
            imps = (f'c_abi::{mod}',)
            full_reqs = (*reqs, *_RUST_C_RT_REQS)
            notes = _RUST_C_RT_NOTE
        else:
            raise ValueError(f'unsupported language for c_runtime_operations: {lang}')
        ops[op_id] = operation(
            tmpl, returns=ret, parameters=params, symbols=(sym,),
            requirements=full_reqs, effect=eff, form=form, imports=imps, notes=notes,
        )
    return ops


_MATH_F64_SPECS = (
    ('abs', 'fabs', 'abs', ('x',), False),
    ('acos', 'acos', 'acos', ('x',), False),
    ('asin', 'asin', 'asin', ('x',), False),
    ('atan', 'atan', 'atan', ('x',), False),
    ('atan2', 'atan2', 'atan2', ('a', 'b'), False),
    ('cbrt', 'cbrt', 'cbrt', ('x',), False),
    ('ceil', 'ceil', 'ceil', ('x',), False),
    ('cos', 'cos', 'cos', ('x',), False),
    ('cosh', 'cosh', 'cosh', ('x',), False),
    ('exp', 'exp', 'exp', ('x',), False),
    ('floor', 'floor', 'floor', ('x',), False),
    ('hypot', 'hypot', 'hypot', ('a', 'b'), False),
    ('is_finite', 'isfinite', 'is_finite', ('x',), True),
    ('is_infinite', 'isinf', 'is_infinite', ('x',), True),
    ('is_nan', 'isnan', 'is_nan', ('x',), True),
    ('ln', 'log', 'ln', ('x',), False),
    ('log10', 'log10', 'log10', ('x',), False),
    ('log2', 'log2', 'log2', ('x',), False),
    ('pow', 'pow', 'powf', ('a', 'b'), False),
    ('round', 'round', 'round', ('x',), False),
    ('sin', 'sin', 'sin', ('x',), False),
    ('sinh', 'sinh', 'sinh', ('x',), False),
    ('sqrt', 'sqrt', 'sqrt', ('x',), False),
    ('tan', 'tan', 'tan', ('x',), False),
    ('tanh', 'tanh', 'tanh', ('x',), False),
    ('trunc', 'trunc', 'trunc', ('x',), False),
)


def math_f64_operations(lang: str) -> dict[str, dict]:
    """Return IEEE-754 f64 math operation definitions for C/C++/Rust."""
    ops: dict[str, dict] = {}
    math_reqs = ('operands_f64', 'floating_point_accuracy_and_special_values_contract_preserved', 'errno_and_floating_environment_not_observed')
    cls_reqs = ('operands_f64', 'floating_point_classification_preserved')
    for key, c_fn, rs_fn, params, is_cls in _MATH_F64_SPECS:
        ret = 'bool' if is_cls else 'f64'
        reqs = cls_reqs if is_cls else math_reqs
        arg_str = ', '.join(f'{{{p}}}' for p in params)
        if lang == 'c':
            tmpl, syms, imps = f'{c_fn}({arg_str})', (c_fn,), ('math.h',)
        elif lang == 'cpp':
            sym = f'std::{c_fn}'
            tmpl, syms, imps = f'{sym}({arg_str})', (sym,), ('cmath',)
        elif lang == 'rust':
            q = f'f64::{rs_fn}'
            tmpl = f'{q}({arg_str})'
            syms = (rs_fn, q) if is_cls else (q, rs_fn)
            imps = ()
        else:
            raise ValueError(f'unsupported language for math_f64_operations: {lang}')
        ops[f'math.f64.{key}'] = operation(
            tmpl, returns=ret, parameters=params, symbols=syms, requirements=reqs, imports=imps,
        )
    return ops


_CONT_PROVEN = ('container_types_and_value_semantics_proven',)
_CONT_POP = ('container_types_and_value_semantics_proven', 'container_nonempty', 'discarded_element_drop_semantics_preserved')
_CONT_PUSH = ('container_types_and_value_semantics_proven', 'element_move_copy_and_allocation_failure_preserved')
_CONT_KEY = ('container_types_and_value_semantics_proven', 'key_comparison_contract_preserved')
_CONT_KEY_INS = ('container_types_and_value_semantics_proven', 'key_comparison_contract_preserved', 'key_ownership_semantics_preserved')
_CONT_MAP_HAS = ('container_types_and_value_semantics_proven', 'hash_and_key_equality_equivalent')

_CONTAINER_SPECS = (
    # (op_id, params, ret, eff, form, tp, reqs, cpp_tmpl, cpp_syms, cpp_imp, rs_tmpl, rs_syms, rs_imp)
    ('deque.len', ('v',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{v}.size()', ('size',), ('deque',), '{v}.len()', ('len',), ('std::collections',)),
    ('deque.new', (), 'deque', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::deque<{T}>{{}}', ('std::deque',), ('deque',), 'std::collections::VecDeque::<{T}>::new()', ('std::collections::VecDeque',), ('std::collections',)),
    ('deque.pop_back_discard', ('v',), 'unit', 'write', 'statement', (), _CONT_POP, '{v}.pop_back();', ('pop_back',), ('deque',), 'let _ = {v}.pop_back();', ('pop_back',), ('std::collections',)),
    ('deque.pop_front_discard', ('v',), 'unit', 'write', 'statement', (), _CONT_POP, '{v}.pop_front();', ('pop_front',), ('deque',), 'let _ = {v}.pop_front();', ('pop_front',), ('std::collections',)),
    ('deque.push_back', ('v', 'x'), 'unit', 'write', 'statement', (), _CONT_PUSH, '{v}.push_back({x});', ('push_back',), ('deque',), '{v}.push_back({x});', ('push_back',), ('std::collections',)),
    ('deque.push_front', ('v', 'x'), 'unit', 'write', 'statement', (), _CONT_PUSH, '{v}.push_front({x});', ('push_front',), ('deque',), '{v}.push_front({x});', ('push_front',), ('std::collections',)),
    ('hash_map.contains', ('m', 'k'), 'bool', 'read', 'expression', (), _CONT_MAP_HAS, '{m}.contains({k})', ('contains',), ('unordered_map',), '{m}.contains_key(&{k})', ('contains_key',), ('std::collections',)),
    ('hash_map.insert_discard', ('m', 'k', 'v'), 'unit', 'write', 'statement', (), ('container_types_and_value_semantics_proven', 'hash_and_key_equality_equivalent', 'replacement_and_key_ownership_semantics_preserved'), '{m}.insert_or_assign({k}, {v});', ('insert_or_assign',), ('unordered_map',), 'let _ = {m}.insert({k}, {v});', ('insert',), ('std::collections',)),
    ('hash_map.len', ('m',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{m}.size()', ('size',), ('unordered_map',), '{m}.len()', ('len',), ('std::collections',)),
    ('hash_map.new', (), 'hash_map', 'pure', 'expression', ('K', 'V'), _CONT_PROVEN, 'std::unordered_map<{K}, {V}>{{}}', ('std::unordered_map',), ('unordered_map',), 'std::collections::HashMap::<{K}, {V}>::new()', ('HashMap::new',), ('std::collections',)),
    ('hash_map.remove_discard', ('m', 'k'), 'unit', 'write', 'statement', (), ('container_types_and_value_semantics_proven', 'hash_and_key_equality_equivalent', 'discarded_element_drop_semantics_preserved'), '{m}.erase({k});', ('erase',), ('unordered_map',), 'let _ = {m}.remove(&{k});', ('remove',), ('std::collections',)),
    ('hash_set.contains', ('s', 'k'), 'bool', 'read', 'expression', (), _CONT_KEY, '{s}.contains({k})', ('contains',), ('unordered_set',), '{s}.contains(&{k})', ('contains',), ('std::collections',)),
    ('hash_set.insert_discard', ('s', 'k'), 'unit', 'write', 'statement', (), _CONT_KEY_INS, '{s}.insert({k});', ('insert',), ('unordered_set',), 'let _ = {s}.insert({k});', ('insert',), ('std::collections',)),
    ('hash_set.len', ('s',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{s}.size()', ('size',), ('unordered_set',), '{s}.len()', ('len',), ('std::collections',)),
    ('hash_set.new', (), 'hash_set', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::unordered_set<{T}>{{}}', ('std::unordered_set',), ('unordered_set',), 'std::collections::HashSet::<{T}>::new()', ('std::collections::HashSet',), ('std::collections',)),
    ('linked_list.len', ('v',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{v}.size()', ('size',), ('list',), '{v}.len()', ('len',), ('std::collections',)),
    ('linked_list.new', (), 'linked_list', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::list<{T}>{{}}', ('std::list',), ('list',), 'std::collections::LinkedList::<{T}>::new()', ('std::collections::LinkedList',), ('std::collections',)),
    ('linked_list.pop_back_discard', ('v',), 'unit', 'write', 'statement', (), _CONT_POP, '{v}.pop_back();', ('pop_back',), ('list',), 'let _ = {v}.pop_back();', ('pop_back',), ('std::collections',)),
    ('linked_list.pop_front_discard', ('v',), 'unit', 'write', 'statement', (), _CONT_POP, '{v}.pop_front();', ('pop_front',), ('list',), 'let _ = {v}.pop_front();', ('pop_front',), ('std::collections',)),
    ('linked_list.push_back', ('v', 'x'), 'unit', 'write', 'statement', (), _CONT_PUSH, '{v}.push_back({x});', ('push_back',), ('list',), '{v}.push_back({x});', ('push_back',), ('std::collections',)),
    ('linked_list.push_front', ('v', 'x'), 'unit', 'write', 'statement', (), _CONT_PUSH, '{v}.push_front({x});', ('push_front',), ('list',), '{v}.push_front({x});', ('push_front',), ('std::collections',)),
    ('option.is_none', ('v',), 'bool', 'read', 'expression', (), _CONT_PROVEN, '!{v}.has_value()', ('has_value',), ('optional',), '{v}.is_none()', ('is_none',), ('std::option',)),
    ('option.is_some', ('v',), 'bool', 'read', 'expression', (), _CONT_PROVEN, '{v}.has_value()', ('has_value',), ('optional',), '{v}.is_some()', ('is_some',), ('std::option',)),
    ('option.none', (), 'option', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::optional<{T}>{{}}', ('std::nullopt',), ('optional',), 'None::<{T}>', ('None',), ('std::option',)),
    ('option.some', ('x',), 'option', 'pure', 'expression', ('T',), ('container_types_and_value_semantics_proven', 'element_move_copy_semantics_preserved'), 'std::optional<{T}>{{{x}}}', ('std::optional',), ('optional',), 'Some::<{T}>({x})', ('Some',), ('std::option',)),
    ('option.unwrap_copy', ('v',), 'element_value', 'read', 'expression', (), ('container_types_and_value_semantics_proven', 'option_is_present', 'option_and_element_are_copy_or_equivalent'), '{v}.value()', ('value',), ('optional',), '{v}.unwrap()', ('unwrap',), ('std::option',)),
    ('ordered_set.contains', ('s', 'k'), 'bool', 'read', 'expression', (), _CONT_KEY, '{s}.contains({k})', ('contains',), ('set',), '{s}.contains(&{k})', ('contains',), ('std::collections',)),
    ('ordered_set.insert_discard', ('s', 'k'), 'unit', 'write', 'statement', (), _CONT_KEY_INS, '{s}.insert({k});', ('insert',), ('set',), 'let _ = {s}.insert({k});', ('insert',), ('std::collections',)),
    ('ordered_set.len', ('s',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{s}.size()', ('size',), ('set',), '{s}.len()', ('len',), ('std::collections',)),
    ('ordered_set.new', (), 'ordered_set', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::set<{T}>{{}}', ('std::set',), ('set',), 'std::collections::BTreeSet::<{T}>::new()', ('std::collections::BTreeSet',), ('std::collections',)),
    ('string.utf8_append', ('s', 'other'), 'unit', 'write', 'statement', (), ('string_is_valid_utf8', 'other_operand_has_target_string_view_type', 'allocation_failure_and_aliasing_contract_preserved'), '{s}.append({other});', ('append',), ('string',), '{s}.push_str({other});', ('push_str',), ('std::string',)),
    ('string.utf8_byte_len', ('s',), 'usize', 'read', 'expression', (), ('string_is_valid_utf8', 'string_length_measured_in_bytes'), '{s}.size()', ('size',), ('string',), '{s}.len()', ('len',), ('std::string',)),
    ('string.utf8_clear', ('s',), 'unit', 'write', 'statement', (), ('string_is_valid_utf8',), '{s}.clear();', ('clear',), ('string',), '{s}.clear();', ('clear',), ('std::string',)),
    ('string.utf8_empty', ('s',), 'bool', 'read', 'expression', (), ('string_is_valid_utf8',), '{s}.empty()', ('empty',), ('string',), '{s}.is_empty()', ('is_empty',), ('std::string',)),
    ('vector.capacity', ('v',), 'usize', 'read', 'expression', (), ('container_types_and_value_semantics_proven', 'capacity_observation_contract_preserved'), '{v}.capacity()', ('capacity',), ('vector',), '{v}.capacity()', ('capacity',), ('std::vec',)),
    ('vector.clear', ('v',), 'unit', 'write', 'statement', (), ('container_types_and_value_semantics_proven', 'element_destruction_order_not_observed'), '{v}.clear();', ('clear',), ('vector',), '{v}.clear();', ('clear',), ('std::vec',)),
    ('vector.empty', ('v',), 'bool', 'read', 'expression', (), _CONT_PROVEN, '{v}.empty()', ('empty',), ('vector',), '{v}.is_empty()', ('is_empty',), ('std::vec',)),
    ('vector.index_read', ('v', 'i'), 'element_value', 'read', 'expression', (), ('container_types_and_value_semantics_proven', 'index_in_bounds', 'element_read_is_copy_or_equivalent'), '{v}[{i}]', ('operator[]',), ('vector',), '{v}[{i}]', ('index',), ('std::vec',)),
    ('vector.index_write', ('v', 'i', 'x'), 'unit', 'write', 'statement', (), ('container_types_and_value_semantics_proven', 'index_in_bounds', 'assignment_and_drop_semantics_preserved'), '{v}[{i}] = {x};', ('operator[]',), ('vector',), '{v}[{i}] = {x};', ('index_mut',), ('std::vec',)),
    ('vector.len', ('v',), 'usize', 'read', 'expression', (), _CONT_PROVEN, '{v}.size()', ('std::vector::size', 'size'), ('vector',), '{v}.len()', ('Vec::len', 'len'), ('std::vec',)),
    ('vector.new', (), 'vector', 'pure', 'expression', ('T',), _CONT_PROVEN, 'std::vector<{T}>{{}}', ('std::vector',), ('vector',), 'std::vec::Vec::<{T}>::new()', ('Vec::new',), ('std::vec',)),
    ('vector.pop_discard', ('v',), 'unit', 'write', 'statement', (), ('container_types_and_value_semantics_proven', 'vector_nonempty', 'discarded_element_drop_semantics_preserved'), '{v}.pop_back();', ('pop_back',), ('vector',), 'let _ = {v}.pop();', ('pop',), ('std::vec',)),
    ('vector.push', ('v', 'x'), 'unit', 'write', 'statement', (), _CONT_PUSH, '{v}.push_back({x});', ('push_back',), ('vector',), '{v}.push({x});', ('push',), ('std::vec',)),
)


def container_operations(lang: str) -> dict[str, dict]:
    """Return shared container operation definitions for C++ and Rust."""
    if lang not in ('cpp', 'rust'):
        raise ValueError(f'unsupported language for container_operations: {lang}')
    ops: dict[str, dict] = {}
    for (op_id, params, ret, eff, form, tp, reqs,
         cpp_t, cpp_s, cpp_i, rs_t, rs_s, rs_i) in _CONTAINER_SPECS:
        if lang == 'cpp':
            tmpl, syms, imps = cpp_t, cpp_s, cpp_i
        else:
            tmpl, syms, imps = rs_t, rs_s, rs_i
        ops[op_id] = operation(
            tmpl, returns=ret, parameters=params, symbols=syms,
            requirements=reqs, effect=eff, form=form, imports=imps, type_parameters=tp,
        )
    return ops
