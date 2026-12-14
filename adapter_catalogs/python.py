"""Python 3 type, standard library, and module inventory."""
from universal_migrator.stdlib_registry import as_adapter_operations

from .records import module, type_entry
from .shared import scalar_operations

LANGUAGE = 'python'
STANDARD = 'Python 3.12+'

TYPES = dict(sorted({
    'bool': type_entry('bool'),
    'bytes': type_entry('bytearray', ownership='managed', representation='mutable byte buffer'),
    'char': type_entry('str', representation='single Unicode scalar str'),
    'dict': type_entry('dict[{T0}, {T1}]', arity=(2,), ownership='managed', representation='hash map'),
    'f32': type_entry('float', requirements=('python_float_is_ieee754_f64',)),
    'f64': type_entry('float'),
    'i16': type_entry('int', requirements=('python_int_arbitrary_precision_range_checked',)),
    'i32': type_entry('int', requirements=('python_int_arbitrary_precision_range_checked',)),
    'i64': type_entry('int', requirements=('python_int_arbitrary_precision_range_checked',)),
    'i8': type_entry('int', requirements=('python_int_arbitrary_precision_range_checked',)),
    'isize': type_entry('int', requirements=('python_int_arbitrary_precision_range_checked',)),
    'list': type_entry('list[{T0}]', arity=(1,), ownership='managed', representation='dynamic list'),
    'option': type_entry('{T0} | None', arity=(1,), ownership='managed', representation='nullable reference'),
    'set': type_entry('set[{T0}]', arity=(1,), ownership='managed', representation='hash set'),
    'string': type_entry('str', ownership='managed', representation='immutable UTF-8/Unicode str'),
    'tuple': type_entry('tuple[{T0}, ...]', arity=(1,), ownership='managed', representation='immutable tuple'),
    'u16': type_entry('int', requirements=('python_int_nonnegative_range_checked',)),
    'u32': type_entry('int', requirements=('python_int_nonnegative_range_checked',)),
    'u64': type_entry('int', requirements=('python_int_nonnegative_range_checked',)),
    'u8': type_entry('int', requirements=('python_int_nonnegative_range_checked',)),
    'unit': type_entry('None'),
    'usize': type_entry('int', requirements=('python_int_nonnegative_range_checked',)),
}.items()))

TYPE_ALIASES = {
    'None': 'unit',
    'bool': 'bool',
    'bytearray': 'bytes',
    'bytes': 'bytes',
    'dict': 'dict',
    'float': 'f64',
    'int': 'i64',
    'list': 'list',
    'set': 'set',
    'str': 'string',
    'tuple': 'tuple',
}

GENERIC_ALIASES = {
    'Optional': 'option',
    'dict': 'dict',
    'list': 'list',
    'set': 'set',
    'tuple': 'tuple',
}

PROFILE_ALIASES = {}

OPERATIONS = dict(sorted({
    **scalar_operations(),
    **as_adapter_operations('python'),
}.items()))

MODULES = {
    'base64': module('Base64 encoding/decoding', 'import base64'),
    'bisect': module('binary search on sorted lists', 'import bisect'),
    'collections': module('specialized container datatypes', 'import collections'),
    'functools': module('higher-order functions', 'import functools'),
    'hashlib': module('cryptographic hash digests', 'import hashlib'),
    'heapq': module('binary heap queue algorithm', 'import heapq'),
    'itertools': module('iterator combinators', 'import itertools'),
    'json': module('JSON encoder and decoder', 'import json'),
    'math': module('mathematical functions', 'import math'),
    'os': module('operating system interfaces', 'import os'),
    'pathlib': module('object-oriented filesystem paths', 'import pathlib'),
    'random': module('pseudo-random number generators', 'import random'),
    're': module('regular expression operations', 'import re'),
    'statistics': module('statistical functions', 'import statistics'),
    'struct': module('binary struct packing', 'import struct'),
    'sys': module('system-specific parameters and functions', 'import sys'),
    'time': module('time access and conversions', 'import time'),
}

SEMANTICS = {
    'concurrency': 'threading, multiprocessing, asyncio',
    'errors': 'exceptions (try/except/finally)',
    'evaluation': 'strict left-to-right operand evaluation; arbitrary-precision integers',
    'memory': 'reference counting + cyclic garbage collection',
    'strings': 'immutable Unicode code-point sequences',
}

KEYWORDS = frozenset("""
False None True and as assert async await break class continue def del elif else except
finally for from global if import in is lambda nonlocal not or pass raise return try
while with yield match case
""".split())
