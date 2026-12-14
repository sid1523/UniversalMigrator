"""CPP type, ABI and module inventory."""
from .cpp_operations import OPERATIONS as OPERATIONS
from .records import module, type_entry
from .shared import c_abi_aliases, c_compatible_types


LANGUAGE = 'cpp'
STANDARD = 'C++20'

TYPES = dict(sorted({
    **c_compatible_types(),
    'bool': type_entry('bool'),
    'c_file': type_entry(
        'std::FILE', imports=('cstdio',), ownership='untracked', representation='opaque stream',
    ),
    'cpp_array': type_entry(
        'std::array<{T0}, {extent}>', arity=(1,), attributes=('extent',), imports=('array',),
        requirements=('array_layout_and_copy_semantics_preserved',),
    ),
    'cpp_atomic': type_entry(
        'std::atomic<{T0}>', arity=(1,), imports=('atomic',), representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_byte': type_entry(
        'std::byte', imports=('cstddef',), requirements=('native_type_semantics_preserved',),
    ),
    'cpp_char16': type_entry('char16_t', requirements=('native_abi_preserved',)),
    'cpp_char32': type_entry('char32_t', requirements=('native_abi_preserved',)),
    'cpp_char8': type_entry('char8_t', requirements=('native_abi_preserved',)),
    'cpp_long_double': type_entry('long double', requirements=('native_abi_preserved',)),
    'cpp_lvalue_ref': type_entry(
        '{T0} &', arity=(1,), ownership='borrowed',
        requirements=('cpp_reference_binding_and_lifetime_preserved',),
    ),
    'cpp_mutex': type_entry(
        'std::mutex', imports=('mutex',), requirements=('native_type_semantics_preserved',),
    ),
    'cpp_pair': type_entry(
        'std::pair<{T0}, {T1}>', arity=(2,), imports=('utility',), representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_path': type_entry(
        'std::filesystem::path', imports=('filesystem',),
        requirements=('native_type_semantics_preserved',),
    ),
    'cpp_priority_queue': type_entry(
        'std::priority_queue<{T0}>', arity=(1,), imports=('queue',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_queue': type_entry(
        'std::queue<{T0}>', arity=(1,), imports=('queue',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_rvalue_ref': type_entry(
        '{T0} &&', arity=(1,), ownership='borrowed',
        requirements=('cpp_reference_binding_and_lifetime_preserved',),
    ),
    'cpp_shared_ptr': type_entry(
        'std::shared_ptr<{T0}>', arity=(1,), imports=('memory',), ownership='shared',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_span': type_entry(
        'std::span<{T0}>', arity=(1,), imports=('span',), ownership='borrowed',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_stack': type_entry(
        'std::stack<{T0}>', arity=(1,), imports=('stack',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_string': type_entry(
        'std::string', imports=('string',), requirements=('native_type_semantics_preserved',),
    ),
    'cpp_string_view': type_entry(
        'std::string_view', imports=('string_view',), requirements=('native_type_semantics_preserved',),
    ),
    'cpp_thread': type_entry(
        'std::thread', imports=('thread',), requirements=('native_type_semantics_preserved',),
    ),
    'cpp_unique_ptr': type_entry(
        'std::unique_ptr<{T0}>', arity=(1,), imports=('memory',), ownership='unique',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'cpp_variant': type_entry(
        'std::variant<{items}>', arity=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16),
        imports=('variant',), requirements=('product_or_variant_lifetime_and_layout_preserved',),
    ),
    'cpp_wchar': type_entry('wchar_t', requirements=('native_abi_preserved',)),
    'cpp_weak_ptr': type_entry(
        'std::weak_ptr<{T0}>', arity=(1,), imports=('memory',), ownership='weak',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'deque': type_entry(
        'std::deque<{T0}>', arity=(1,), imports=('deque',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'forward_list': type_entry(
        'std::forward_list<{T0}>', arity=(1,), imports=('forward_list',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'hash_map': type_entry(
        'std::unordered_map<{T0}, {T1}>', arity=(2,), imports=('unordered_map',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved', 'key_equality_order_hash_and_iteration_contract_preserved'),
    ),
    'hash_set': type_entry(
        'std::unordered_set<{T0}>', arity=(1,), imports=('unordered_set',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved', 'key_equality_order_hash_and_iteration_contract_preserved'),
    ),
    'i16': type_entry(
        'std::int16_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i32': type_entry(
        'std::int32_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i64': type_entry(
        'std::int64_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i8': type_entry(
        'std::int8_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'isize': type_entry(
        'std::ptrdiff_t', imports=('cstddef',), requirements=('ptrdiff_t_matches_ir_isize',),
    ),
    'linked_list': type_entry(
        'std::list<{T0}>', arity=(1,), imports=('list',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
    'option': type_entry(
        'std::optional<{T0}>', arity=(1,), imports=('optional',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved', 'absence_and_value_lifetime_semantics_preserved'),
    ),
    'ordered_map': type_entry(
        'std::map<{T0}, {T1}>', arity=(2,), imports=('map',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved', 'key_equality_order_hash_and_iteration_contract_preserved'),
    ),
    'ordered_set': type_entry(
        'std::set<{T0}>', arity=(1,), imports=('set',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved', 'key_equality_order_hash_and_iteration_contract_preserved'),
    ),
    'tuple': type_entry(
        'std::tuple<{items}>', arity=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16),
        imports=('tuple',), requirements=('product_or_variant_lifetime_and_layout_preserved',),
    ),
    'u16': type_entry(
        'std::uint16_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u32': type_entry(
        'std::uint32_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u64': type_entry(
        'std::uint64_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u8': type_entry(
        'std::uint8_t', imports=('cstdint',), requirements=('target_has_exact_width_integer_types',),
    ),
    'usize': type_entry('std::size_t', imports=('cstddef',), requirements=('size_t_matches_ir_usize',)),
    'vector': type_entry(
        'std::vector<{T0}>', arity=(1,), imports=('vector',), ownership='owned',
        representation='native library type',
        requirements=('container_element_and_ownership_semantics_preserved',),
    ),
}.items()))

TYPE_ALIASES = {'FILE': 'c_file',
 'bool': 'bool',
 'char': 'c_char',
 'char16_t': 'cpp_char16',
 'char32_t': 'cpp_char32',
 'char8_t': 'cpp_char8',
 'double': 'f64',
 'float': 'f32',
 'int16_t': 'i16',
 'int32_t': 'i32',
 'int64_t': 'i64',
 'int8_t': 'i8',
 'long double': 'cpp_long_double',
 'ptrdiff_t': 'isize',
 'size_t': 'usize',
 'std::FILE': 'c_file',
 'std::byte': 'cpp_byte',
 'std::filesystem::path': 'cpp_path',
 'std::int16_t': 'i16',
 'std::int32_t': 'i32',
 'std::int64_t': 'i64',
 'std::int8_t': 'i8',
 'std::mutex': 'cpp_mutex',
 'std::ptrdiff_t': 'isize',
 'std::size_t': 'usize',
 'std::string': 'cpp_string',
 'std::string_view': 'cpp_string_view',
 'std::thread': 'cpp_thread',
 'std::uint16_t': 'u16',
 'std::uint32_t': 'u32',
 'std::uint64_t': 'u64',
 'std::uint8_t': 'u8',
 'uint16_t': 'u16',
 'uint32_t': 'u32',
 'uint64_t': 'u64',
 'uint8_t': 'u8',
 'void': 'unit',
 'wchar_t': 'cpp_wchar'}

GENERIC_ALIASES = {'std::array': ('cpp_array', 2),
 'std::atomic': ('cpp_atomic', 1),
 'std::deque': ('deque', 1),
 'std::forward_list': ('forward_list', 1),
 'std::list': ('linked_list', 1),
 'std::map': ('ordered_map', 2),
 'std::optional': ('option', 1),
 'std::pair': ('cpp_pair', 2),
 'std::priority_queue': ('cpp_priority_queue', 1),
 'std::queue': ('cpp_queue', 1),
 'std::set': ('ordered_set', 1),
 'std::shared_ptr': ('cpp_shared_ptr', 1),
 'std::span': ('cpp_span', 1),
 'std::stack': ('cpp_stack', 1),
 'std::tuple': ('tuple', -1),
 'std::unique_ptr': ('cpp_unique_ptr', 1),
 'std::unordered_map': ('hash_map', 2),
 'std::unordered_set': ('hash_set', 1),
 'std::variant': ('cpp_variant', -1),
 'std::vector': ('vector', 1),
 'std::weak_ptr': ('cpp_weak_ptr', 1)}

PROFILE_ALIASES = c_abi_aliases()

MODULES = {
    'algorithm': module('sequence algorithms', '#include <algorithm>'),
    'array': module('fixed-size container', '#include <array>'),
    'atomic': module('atomic types', '#include <atomic>'),
    'bit': module('bit utilities', '#include <bit>'),
    'bitset': module('fixed bit sequences', '#include <bitset>'),
    'cassert': module('assertions', '#include <cassert>'),
    'cctype': module('character classification', '#include <cctype>'),
    'cerrno': module('error indicator', '#include <cerrno>'),
    'chrono': module('durations and clocks', '#include <chrono>'),
    'climits': module('integer limits', '#include <climits>'),
    'cmath': module('floating math', '#include <cmath>'),
    'complex': module('complex numbers', '#include <complex>'),
    'condition_variable': module('condition variables', '#include <condition_variable>'),
    'cstddef': module('sizes and byte types', '#include <cstddef>'),
    'cstdint': module('fixed-width integers', '#include <cstdint>'),
    'cstdio': module('C buffered I/O', '#include <cstdio>'),
    'cstdlib': module('C allocation and conversions', '#include <cstdlib>'),
    'cstring': module('byte strings and memory', '#include <cstring>'),
    'ctime': module('calendar time', '#include <ctime>'),
    'deque': module('double-ended queue', '#include <deque>'),
    'exception': module('exception handling', '#include <exception>'),
    'filesystem': module('filesystem paths and operations', '#include <filesystem>'),
    'forward_list': module('singly-linked sequence', '#include <forward_list>'),
    'fstream': module('file streams', '#include <fstream>'),
    'functional': module('callable objects', '#include <functional>'),
    'future': module('asynchronous results', '#include <future>'),
    'iostream': module('stream I/O', '#include <iostream>'),
    'iterator': module('iterator helpers', '#include <iterator>'),
    'limits': module('numeric limits', '#include <limits>'),
    'list': module('doubly-linked sequence', '#include <list>'),
    'map': module('ordered associative container', '#include <map>'),
    'memory': module('smart pointers and allocation', '#include <memory>'),
    'mutex': module('mutual exclusion', '#include <mutex>'),
    'new': module('operator new', '#include <new>'),
    'numeric': module('numeric algorithms', '#include <numeric>'),
    'optional': module('optional value', '#include <optional>'),
    'queue': module('queue and priority queue', '#include <queue>'),
    'random': module('random engines', '#include <random>'),
    'regex': module('regular expressions', '#include <regex>'),
    'set': module('ordered unique keys', '#include <set>'),
    'shared_mutex': module('reader-writer locking', '#include <shared_mutex>'),
    'span': module('non-owning contiguous view', '#include <span>'),
    'stack': module('stack', '#include <stack>'),
    'stdexcept': module('standard exceptions', '#include <stdexcept>'),
    'string': module('owning character sequence', '#include <string>'),
    'string_view': module('non-owning character sequence', '#include <string_view>'),
    'system_error': module('error codes', '#include <system_error>'),
    'thread': module('threads', '#include <thread>'),
    'tuple': module('heterogeneous product', '#include <tuple>'),
    'type_traits': module('compile-time type queries', '#include <type_traits>'),
    'unordered_map': module('hash associative container', '#include <unordered_map>'),
    'unordered_set': module('hash unique keys', '#include <unordered_set>'),
    'utility': module('pairs and moves', '#include <utility>'),
    'variant': module('tagged union', '#include <variant>'),
    'vector': module('dynamic contiguous sequence', '#include <vector>'),
}

SEMANTICS = {'concurrency': 'thread/mutex/atomic; thread destruction and locks differ from Rust',
 'errors': 'exceptions, status values and RAII cleanup',
 'evaluation': 'sequencing, overloads, value categories, exceptions',
 'memory': 'RAII and deterministic destruction; new/delete and malloc/free are distinct',
 'strings': 'std::string is a byte sequence, not necessarily UTF-8',
 'unsupported': ['template instantiation',
                 'overload resolution',
                 'virtual dispatch synthesis',
                 'exception lowering',
                 'custom allocators/comparators',
                 'ownership inference',
                 'full declarator grammar']}

KEYWORDS = frozenset("""
alignas alignof and and_eq asm auto bitand bitor bool break case catch char char16_t char32_t
char8_t class co_await co_return co_yield compl concept const const_cast consteval constexpr
constinit continue decltype default delete do double dynamic_cast else enum explicit export
extern false float for friend goto if inline int long mutable namespace new noexcept not not_eq
nullptr operator or or_eq private protected public register reinterpret_cast requires return
short signed sizeof static static_assert static_cast struct switch template this thread_local
throw true try typedef typeid typename union unsigned using virtual void volatile wchar_t while
xor xor_eq
""".split())
