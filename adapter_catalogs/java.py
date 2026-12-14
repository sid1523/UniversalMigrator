"""Java 17+ type, standard library, and module inventory."""
from universal_migrator.stdlib_registry import as_adapter_operations

from .records import module, type_entry
from .shared import scalar_operations

LANGUAGE = 'java'
STANDARD = 'Java 17+'

TYPES = dict(sorted({
    'bool': type_entry('boolean'),
    'bytes': type_entry('byte[]', ownership='managed', representation='fixed byte array'),
    'char': type_entry('char', representation='UTF-16 code unit'),
    'dict': type_entry('java.util.HashMap<{T0}, {T1}>', arity=(2,), imports=('java.util.HashMap',), ownership='managed', representation='hash map'),
    'f32': type_entry('float'),
    'f64': type_entry('double'),
    'i16': type_entry('short'),
    'i32': type_entry('int'),
    'i64': type_entry('long'),
    'i8': type_entry('byte'),
    'isize': type_entry('long'),
    'list': type_entry('java.util.ArrayList<{T0}>', arity=(1,), imports=('java.util.ArrayList',), ownership='managed', representation='resizable array list'),
    'option': type_entry('java.util.Optional<{T0}>', arity=(1,), imports=('java.util.Optional',), ownership='managed', representation='optional container'),
    'set': type_entry('java.util.HashSet<{T0}>', arity=(1,), imports=('java.util.HashSet',), ownership='managed', representation='hash set'),
    'string': type_entry('String', ownership='managed', representation='immutable UTF-16 String'),
    'u16': type_entry('char', requirements=('java_unsigned_16bit_char_semantics',)),
    'u32': type_entry('int', requirements=('java_unsigned_int_api_required',)),
    'u64': type_entry('long', requirements=('java_unsigned_long_api_required',)),
    'u8': type_entry('int', requirements=('java_unsigned_byte_mask_0xff',)),
    'unit': type_entry('void'),
    'usize': type_entry('long', requirements=('java_nonnegative_index_checked',)),
}.items()))

TYPE_ALIASES = {
    'Boolean': 'bool',
    'Byte': 'i8',
    'Character': 'char',
    'Double': 'f64',
    'Float': 'f32',
    'Integer': 'i32',
    'Long': 'i64',
    'Short': 'i16',
    'String': 'string',
    'boolean': 'bool',
    'byte': 'i8',
    'byte[]': 'bytes',
    'char': 'char',
    'double': 'f64',
    'float': 'f32',
    'int': 'i32',
    'long': 'i64',
    'short': 'i16',
    'void': 'unit',
}

GENERIC_ALIASES = {
    'ArrayList': 'list',
    'HashMap': 'dict',
    'HashSet': 'set',
    'List': 'list',
    'Map': 'dict',
    'Optional': 'option',
    'Set': 'set',
}

PROFILE_ALIASES = {}

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **as_adapter_operations('java'),
}.items()))

MODULES = {
    'java.io': module('blocking I/O streams and files', 'import java.io.*;'),
    'java.lang.Math': module('IEEE-754 floating and integer math', 'import java.lang.Math;'),
    'java.math.BigInteger': module('arbitrary-precision integers', 'import java.math.BigInteger;'),
    'java.nio.charset.StandardCharsets': module('standard UTF-8/ASCII charsets', 'import java.nio.charset.StandardCharsets;'),
    'java.nio.file': module('NIO.2 Path and Files operations', 'import java.nio.file.*;'),
    'java.security.MessageDigest': module('cryptographic hash digests', 'import java.security.MessageDigest;'),
    'java.time.Instant': module('UTC epoch timestamps', 'import java.time.Instant;'),
    'java.util': module('collections, Arrays, Base64, HexFormat', 'import java.util.*;'),
    'java.util.concurrent.ThreadLocalRandom': module('fast PRNG', 'import java.util.concurrent.ThreadLocalRandom;'),
    'java.util.regex.Pattern': module('regular expressions', 'import java.util.regex.Pattern;'),
    'java.util.stream': module('stream collectors and pipelines', 'import java.util.stream.*;'),
}

SEMANTICS = {
    'concurrency': 'JVM threads, java.util.concurrent, volatile/synchronized',
    'errors': 'checked and unchecked exceptions',
    'evaluation': 'strict left-to-right; two-complement wrapping signed integers',
    'memory': 'tracing garbage collection',
    'strings': 'immutable UTF-16 code unit sequences',
}

KEYWORDS = frozenset("""
abstract assert boolean break byte case catch char class const continue default do double
else enum extends final finally float for goto if implements import instanceof int interface
long native new package private protected public return short static strictfp super switch
synchronized this throw throws transient try void volatile while true false null record var
yield sealed permits
""".split())
