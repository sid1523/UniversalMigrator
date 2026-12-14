"""C type, ABI and module inventory."""
from .c_operations import OPERATIONS as OPERATIONS
from .records import module, type_entry
from .shared import c_abi_aliases, c_compatible_types


LANGUAGE = 'c'
STANDARD = 'C17'

TYPES = dict(sorted({
    **c_compatible_types(),
    'bool': type_entry('bool', imports=('stdbool.h',)),
    'c_char16': type_entry(
        'char16_t', imports=('uchar.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_char32': type_entry(
        'char32_t', imports=('uchar.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_clock': type_entry(
        'clock_t', imports=('time.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_condition': type_entry(
        'cnd_t', imports=('threads.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_file': type_entry(
        'FILE', imports=('stdio.h',), ownership='untracked', representation='opaque stream',
    ),
    'c_long_double': type_entry(
        'long double', requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_mutex': type_entry(
        'mtx_t', imports=('threads.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_thread': type_entry(
        'thrd_t', imports=('threads.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_time': type_entry(
        'time_t', imports=('time.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'c_wchar': type_entry(
        'wchar_t', imports=('stddef.h',),
        requirements=('native_abi_and_optional_library_support_preserved',),
    ),
    'i16': type_entry(
        'int16_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i32': type_entry(
        'int32_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i64': type_entry(
        'int64_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'i8': type_entry(
        'int8_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'isize': type_entry('ptrdiff_t', imports=('stddef.h',), requirements=('ptrdiff_t_matches_ir_isize',)),
    'u16': type_entry(
        'uint16_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u32': type_entry(
        'uint32_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u64': type_entry(
        'uint64_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'u8': type_entry(
        'uint8_t', imports=('stdint.h',), requirements=('target_has_exact_width_integer_types',),
    ),
    'usize': type_entry('size_t', imports=('stddef.h',), requirements=('size_t_matches_ir_usize',)),
}.items()))

TYPE_ALIASES = {'FILE': 'c_file',
 '_Bool': 'bool',
 'bool': 'bool',
 'char': 'c_char',
 'char16_t': 'c_char16',
 'char32_t': 'c_char32',
 'clock_t': 'c_clock',
 'cnd_t': 'c_condition',
 'double': 'f64',
 'float': 'f32',
 'int16_t': 'i16',
 'int32_t': 'i32',
 'int64_t': 'i64',
 'int8_t': 'i8',
 'long double': 'c_long_double',
 'mtx_t': 'c_mutex',
 'ptrdiff_t': 'isize',
 'size_t': 'usize',
 'thrd_t': 'c_thread',
 'time_t': 'c_time',
 'uint16_t': 'u16',
 'uint32_t': 'u32',
 'uint64_t': 'u64',
 'uint8_t': 'u8',
 'void': 'unit',
 'wchar_t': 'c_wchar'}

GENERIC_ALIASES = {}

PROFILE_ALIASES = c_abi_aliases()

MODULES = {
    'assert.h': module('assertions', '#include <assert.h>'),
    'complex.h': module('complex numbers', '#include <complex.h>'),
    'ctype.h': module('character classification', '#include <ctype.h>'),
    'errno.h': module('thread-local error indicator', '#include <errno.h>'),
    'fenv.h': module('floating environment', '#include <fenv.h>'),
    'float.h': module('floating-point limits', '#include <float.h>'),
    'inttypes.h': module('integer formatting', '#include <inttypes.h>'),
    'limits.h': module('integer limits', '#include <limits.h>'),
    'locale.h': module('locale', '#include <locale.h>'),
    'math.h': module('floating math', '#include <math.h>', link='m'),
    'setjmp.h': module('nonlocal jumps', '#include <setjmp.h>'),
    'signal.h': module('signals', '#include <signal.h>'),
    'stdarg.h': module('variadic functions', '#include <stdarg.h>'),
    'stdatomic.h': module('atomic objects and operations', '#include <stdatomic.h>'),
    'stdbool.h': module('boolean macros', '#include <stdbool.h>'),
    'stddef.h': module('size, pointer differences and NULL', '#include <stddef.h>'),
    'stdint.h': module('fixed-width integers', '#include <stdint.h>'),
    'stdio.h': module('buffered I/O', '#include <stdio.h>'),
    'stdlib.h': module('allocation, conversions and sorting', '#include <stdlib.h>'),
    'string.h': module('byte strings and memory', '#include <string.h>'),
    'threads.h': module('optional C11 threads', '#include <threads.h>'),
    'time.h': module('time and clocks', '#include <time.h>'),
    'uchar.h': module('Unicode code unit types', '#include <uchar.h>'),
    'wchar.h': module('wide characters', '#include <wchar.h>'),
}

SEMANTICS = {'concurrency': 'C11 atomics/threads subject to implementation support',
 'errors': 'status values, errno, explicit cleanup',
 'evaluation': 'unspecified operand evaluation order in many expressions; signed overflow undefined',
 'memory': 'manual allocator families; no standard generic owning containers',
 'strings': 'NUL-terminated byte strings by convention, not validated UTF-8',
 'unsupported': ['full declarator grammar',
                 'preprocessor expansion',
                 'bitfield layout',
                 'variadic ABI',
                 'VLA',
                 'generic collection runtime',
                 'ownership inference']}

KEYWORDS = frozenset("""
NULL _Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn _Static_assert
_Thread_local auto bool break case char const continue default do double else enum extern false
float for goto if inline int long register restrict return short signed sizeof static struct
switch true typedef union unsigned void volatile while
""".split())
