"""C# (.NET 8/10) type, standard library, and module inventory."""
from universal_migrator.stdlib_registry import as_adapter_operations

from .records import module, type_entry
from .shared import scalar_operations

LANGUAGE = 'csharp'
STANDARD = 'C# 12 / .NET 10'

TYPES = dict(sorted({
    'bool': type_entry('bool'),
    'bytes': type_entry('byte[]', ownership='managed', representation='fixed byte array'),
    'char': type_entry('char', representation='UTF-16 code unit'),
    'dict': type_entry('Dictionary<{T0}, {T1}>', arity=(2,), imports=('System.Collections.Generic',), ownership='managed', representation='hash dictionary'),
    'f32': type_entry('float'),
    'f64': type_entry('double'),
    'i16': type_entry('short'),
    'i32': type_entry('int'),
    'i64': type_entry('long'),
    'i8': type_entry('sbyte'),
    'isize': type_entry('nint'),
    'list': type_entry('List<{T0}>', arity=(1,), imports=('System.Collections.Generic',), ownership='managed', representation='resizable list'),
    'option': type_entry('{T0}?', arity=(1,), ownership='managed', representation='nullable value/reference'),
    'set': type_entry('HashSet<{T0}>', arity=(1,), imports=('System.Collections.Generic',), ownership='managed', representation='hash set'),
    'string': type_entry('string', ownership='managed', representation='immutable UTF-16 string'),
    'u16': type_entry('ushort'),
    'u32': type_entry('uint'),
    'u64': type_entry('ulong'),
    'u8': type_entry('byte'),
    'unit': type_entry('void'),
    'usize': type_entry('nuint'),
}.items()))

TYPE_ALIASES = {
    'Boolean': 'bool',
    'Byte': 'u8',
    'Char': 'char',
    'Double': 'f64',
    'Int16': 'i16',
    'Int32': 'i32',
    'Int64': 'i64',
    'SByte': 'i8',
    'Single': 'f32',
    'String': 'string',
    'UInt16': 'u16',
    'UInt32': 'u32',
    'UInt64': 'u64',
    'bool': 'bool',
    'byte': 'u8',
    'byte[]': 'bytes',
    'char': 'char',
    'double': 'f64',
    'float': 'f32',
    'int': 'i32',
    'long': 'i64',
    'nint': 'isize',
    'nuint': 'usize',
    'sbyte': 'i8',
    'short': 'i16',
    'string': 'string',
    'uint': 'u32',
    'ulong': 'u64',
    'ushort': 'u16',
    'void': 'unit',
}

GENERIC_ALIASES = {
    'Dictionary': 'dict',
    'HashSet': 'set',
    'List': 'list',
    'Nullable': 'option',
}

PROFILE_ALIASES = {}

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **as_adapter_operations('csharp'),
}.items()))

MODULES = {
    'System': module('core runtime, Math, Convert, Console, Environment', 'using System;'),
    'System.Buffers.Binary': module('endianness and binary primitives', 'using System.Buffers.Binary;'),
    'System.Collections.Generic': module('List, Dictionary, HashSet', 'using System.Collections.Generic;'),
    'System.Diagnostics': module('Stopwatch and process diagnostics', 'using System.Diagnostics;'),
    'System.Globalization': module('CultureInfo.InvariantCulture parsing/formatting', 'using System.Globalization;'),
    'System.IO': module('File, Path, Directory, Stream I/O', 'using System.IO;'),
    'System.Linq': module('LINQ query operators', 'using System.Linq;'),
    'System.Numerics': module('BitOperations and BigInteger', 'using System.Numerics;'),
    'System.Security.Cryptography': module('SHA256 and cryptographic primitives', 'using System.Security.Cryptography;'),
    'System.Text': module('Encoding.UTF8 and StringBuilder', 'using System.Text;'),
    'System.Text.Json': module('built-in JSON serialization', 'using System.Text.Json;'),
    'System.Text.RegularExpressions': module('regular expressions', 'using System.Text.RegularExpressions;'),
}

SEMANTICS = {
    'concurrency': 'Task/async/await, Thread, lock, System.Collections.Concurrent',
    'errors': 'exceptions (try/catch/finally)',
    'evaluation': 'strict left-to-right; unchecked by default, optional checked context',
    'memory': 'generational garbage collection + stack value types (struct/Span)',
    'strings': 'immutable UTF-16 code unit sequences',
}

KEYWORDS = frozenset("""
abstract as base bool break byte case catch char checked class const continue decimal default
delegate do double else enum event explicit extern false finally fixed float for foreach goto
if implicit in int interface internal is lock long namespace new null object operator out
override params private protected public readonly ref return sbyte sealed short sizeof
stackalloc static string struct switch this throw true try typeof uint ulong unchecked unsafe
ushort using virtual void volatile while record init required
""".split())
