"""C++ types as the translator knows them, and what each one is in C#."""
from __future__ import annotations

from functools import lru_cache
import shutil
import subprocess

from .parser import Ty, Unsupported

INTS = {  # C# name, bits, signed, conversion rank
    "bool": ("bool", 1, False, 0), "char": ("sbyte", 8, True, 1), "schar": ("sbyte", 8, True, 1), "uchar": ("byte", 8, False, 1),
    "short": ("short", 16, True, 2), "ushort": ("ushort", 16, False, 2), "int": ("int", 32, True, 3), "uint": ("uint", 32, False, 3),
    "long": ("int", 32, True, 4), "ulong": ("uint", 32, False, 4), "llong": ("long", 64, True, 5), "ullong": ("ulong", 64, False, 5),
}
FLOATS = {"float": "float", "double": "double"}
ALIASES = {"size_t": "ullong", "ptrdiff_t": "llong", "int8_t": "schar", "int16_t": "short", "int32_t": "int", "int64_t": "llong", "uint8_t": "uchar",
           "uint16_t": "ushort", "uint32_t": "uint", "uint64_t": "ullong", "intptr_t": "llong", "uintptr_t": "ullong", "intmax_t": "llong", "uintmax_t": "ullong", "nullptr_t": "null",
           "size_type": "ullong", "difference_type": "llong", "string_view": "string"}
SEQUENCES = {"vector", "deque", "array", "carray", "stack", "queue"}
TREES = {"map", "unordered_map", "set", "unordered_set", "multiset", "multimap"}
STREAMS = {"ostream", "istream", "ostringstream", "istringstream", "stringstream"}
OBJECTS = SEQUENCES | TREES | STREAMS | {"pair", "tuple", "optional", "priority_queue", "class", "error"}
ERRORS = {"exception": None, "runtime_error": "exception", "logic_error": "exception", "invalid_argument": "logic_error", "out_of_range": "logic_error",
          "domain_error": "logic_error", "length_error": "logic_error", "range_error": "runtime_error", "overflow_error": "runtime_error",
          "underflow_error": "runtime_error", "bad_optional_access": "exception", "bad_function_call": "exception"}
POINTERS = {"ptr", "unique_ptr", "shared_ptr"}

BOOL, CHAR, INT, UINT, LLONG, SIZE, DOUBLE = (Ty(n) for n in ("bool", "char", "int", "uint", "llong", "ullong", "double"))
VOID, STRING, CSTR, NULL = Ty("void"), Ty("string"), Ty("cstr"), Ty("null")


@lru_cache(maxsize=1)
def long_bits():
    """Bits of ``long`` for the compiler that checks the source: 32 on Windows, 64 elsewhere."""
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler:
        out = subprocess.run([compiler, "-dM", "-E", "-x", "c++", "-"], input="", capture_output=True, text=True, timeout=60).stdout
        for line in out.splitlines():
            if line.startswith("#define __SIZEOF_LONG__ "):
                return int(line.split()[-1]) * 8
    raise Unsupported("g++ or clang++ is needed to know the size of long")


def int_info(ty):
    if ty.name in ("long", "ulong") and long_bits() == 64:
        return ("long", 64, True, 4) if ty.name == "long" else ("ulong", 64, False, 4)
    return INTS[ty.name]


def is_int(ty):
    return ty.name in INTS


def is_num(ty):
    return ty.name in INTS or ty.name in FLOATS


def is_text(ty):
    return ty.name in ("string", "cstr")


def is_object(ty):
    """Held by reference in C#: copying it takes work."""
    return ty.name in OBJECTS


def by_reference(ty):
    """A pointer to it is the C# reference itself."""
    return is_object(ty)


def plain(ty):
    """Without a top-level const."""
    return Ty(ty.name, ty.args) if ty.const else ty


def same(a, b):
    a, b = plain(a), plain(b)
    if a.name != b.name or len(a.args) != len(b.args):
        return False
    return all(same(x, y) if isinstance(x, Ty) and isinstance(y, Ty) else x == y for x, y in zip(a.args, b.args))


def promoted(ty):
    return INT if is_int(ty) and int_info(ty)[1] < 32 else plain(ty)


def common(a, b):
    """The usual arithmetic conversions."""
    if "double" in (a.name, b.name):
        return DOUBLE
    if "float" in (a.name, b.name):
        return Ty("float")
    a, b = promoted(a), promoted(b)
    if a.name == b.name:
        return a
    (_, abits, asigned, arank), (_, bbits, bsigned, brank) = int_info(a), int_info(b)
    if asigned == bsigned:
        return a if arank >= brank else b
    unsigned, signed = (b, a) if asigned else (a, b)
    ubits, urank = (bbits, brank) if asigned else (abits, arank)
    sbits, srank = (abits, arank) if asigned else (bbits, brank)
    if urank >= srank:
        return unsigned
    return signed if sbits > ubits else Ty("u" + signed.name)
