"""Zero-dependency Python 3.12+ runtime for compiler-backed Java -> Python translations."""
from __future__ import annotations

import base64
import bisect
import datetime
import decimal
import functools
import hashlib
import io
import itertools
import math
import pathlib
import random
import re
import struct
import sys
import threading
import time
import traceback
import types
import unicodedata
import zlib
from typing import Any, Callable

TRAP_EXIT_CODE = 70
_INT_MIN = -2147483648
_INT_MAX = 2147483647
_LONG_MIN = -9223372036854775808
_LONG_MAX = 9223372036854775807
# what Python raises itself where Java throws a NullPointerException or a StackOverflowError
_NATIVE = (AttributeError, TypeError, RecursionError)


def _trap(member: str) -> Any:
    sys.stderr.write(f"TRAP: unmapped Java runtime member: {member}\n")
    sys.stderr.flush()
    raise SystemExit(TRAP_EXIT_CODE)


# ---- control-flow sentinels ---------------------------------------------------------------

class _Break(BaseException):
    def __init__(self, label: str = ""):
        self.label = label


class _Continue(BaseException):
    def __init__(self, label: str = ""):
        self.label = label


# ---- Java exception hierarchy -------------------------------------------------------------

class JThrowable(Exception):
    def __init__(self, message: Any = None, cause: Any = None):
        if isinstance(message, JThrowable) and cause is None:
            cause = message
            message = cause.toString()
        self._message = None if message is None else _jstr(message)
        self._cause = cause
        self._suppressed: list[Any] = []
        super().__init__("" if self._message is None else self._message)

    def getMessage(self) -> str | None:
        return self._message

    def getLocalizedMessage(self) -> str | None:
        return self.getMessage()

    def getCause(self) -> Any:
        return self._cause

    def initCause(self, cause: Any) -> Any:
        self._cause = cause
        return self

    def addSuppressed(self, other: Any) -> None:
        self._suppressed.append(other)

    def getSuppressed(self) -> JArray:
        return JArray(self._suppressed)

    def fillInStackTrace(self) -> Any:
        return self

    def getStackTrace(self) -> Any:
        return _trap("java.lang.Throwable#getStackTrace")

    def getClass(self) -> Any:
        return _JClass(type(self))

    def equals(self, other: Any) -> bool:
        return self is other

    def __eq__(self, other: Any) -> bool:
        return self is other or other is not None and bool(self.equals(other))

    def __hash__(self) -> int:
        return _i32(self.hashCode())

    def hashCode(self) -> int:
        return _i32(id(self) >> 4)

    def toString(self) -> str:
        name, message = _JClass(type(self)).getName(), self.getLocalizedMessage()
        return name if message is None else f"{name}: {message}"

    def printStackTrace(self, stream: Any = None) -> None:
        if stream is not None:
            _trap("java.lang.Throwable#printStackTrace to a stream")
        sys.stderr.write(self.toString() + "\n")


class JException(JThrowable):
    pass


class JRuntimeException(JException):
    pass


class JIllegalArgumentException(JRuntimeException):
    pass


class JIllegalStateException(JRuntimeException):
    pass


class JNumberFormatException(JIllegalArgumentException):
    pass


class JNullPointerException(JRuntimeException):
    pass


class JArithmeticException(JRuntimeException):
    pass


class JIndexOutOfBoundsException(JRuntimeException):
    pass


class JArrayIndexOutOfBoundsException(JIndexOutOfBoundsException):
    pass


class JStringIndexOutOfBoundsException(JIndexOutOfBoundsException):
    pass


class JUnsupportedOperationException(JRuntimeException):
    pass


class JNoSuchElementException(JRuntimeException):
    pass


class JClassCastException(JRuntimeException):
    pass


class JError(JThrowable):
    pass


class JAssertionError(JError):
    pass


class JVirtualMachineError(JError):
    pass


class JStackOverflowError(JVirtualMachineError):
    pass


class JExceptionInInitializerError(JError):
    pass


class JOutOfMemoryError(JVirtualMachineError):
    pass


class JIOException(JException):
    pass


class JFileNotFoundException(JIOException):
    pass


class JEOFException(JIOException):
    pass


class JUnsupportedEncodingException(JIOException):
    pass


class JUncheckedIOException(JRuntimeException):
    pass


class JInterruptedException(JException):
    pass


class JTimeoutException(JException):
    pass


class JExecutionException(JException):
    pass


class JCloneNotSupportedException(JException):
    pass


class JSecurityException(JRuntimeException):
    pass


class JNegativeArraySizeException(JRuntimeException):
    pass


class JArrayStoreException(JRuntimeException):
    pass


class JConcurrentModificationException(JRuntimeException):
    pass


class JEmptyStackException(JRuntimeException):
    pass


class JInputMismatchException(JNoSuchElementException):
    pass


class JIllegalFormatException(JIllegalArgumentException):
    pass


class JUnknownFormatConversionException(JIllegalFormatException):
    pass


class JMissingFormatArgumentException(JIllegalFormatException):
    pass


class JMissingFormatWidthException(JIllegalFormatException):
    pass


class JIllegalFormatConversionException(JIllegalFormatException):
    pass


class JIllegalFormatPrecisionException(JIllegalFormatException):
    pass


class JPatternSyntaxException(JIllegalArgumentException):
    pass


class JGeneralSecurityException(JException):
    pass


class JNoSuchAlgorithmException(JGeneralSecurityException):
    pass


# ---- fixed-width primitives & operators ---------------------------------------------------

def _i8(x: int) -> int:
    return ((x + 0x80) & 0xFF) - 0x80


def _i16(x: int) -> int:
    return ((x + 0x8000) & 0xFFFF) - 0x8000


def _i32(x: int) -> int:
    return x if -2147483648 <= x <= 2147483647 else ((x + 0x80000000) & 0xFFFFFFFF) - 0x80000000


def _i64(x: int) -> int:
    if -9223372036854775808 <= x <= 9223372036854775807:
        return x
    return ((x + 0x8000000000000000) & 0xFFFFFFFFFFFFFFFF) - 0x8000000000000000


def _u16(x: int | str) -> int:
    return ord(x[0]) if isinstance(x, str) else x & 0xFFFF


_FLOAT = struct.Struct("f")


def _f32(x: int | float) -> float:
    try:
        return _FLOAT.unpack(_FLOAT.pack(x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def _f2i(x: float) -> int:
    if -2147483648.0 <= x <= 2147483647.0:
        return int(x)
    return 0 if x != x else _INT_MAX if x > 0 else _INT_MIN


def _f2l(x: float) -> int:
    if -9223372036854775808.0 <= x < 9223372036854775808.0:
        return int(x)
    return 0 if x != x else _LONG_MAX if x > 0 else _LONG_MIN


def _idiv(a: int, b: int) -> int:
    if b > 0:
        return a // b if a >= 0 else -(-a // b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    return _i32(-(a // -b) if a >= 0 else -a // -b)


def _irem(a: int, b: int) -> int:
    if b == 0:
        raise JArithmeticException("/ by zero")
    if b < 0:
        b = -b
    return a % b if a >= 0 else -(-a % b)


def _ldiv(a: int, b: int) -> int:
    if b > 0:
        return a // b if a >= 0 else -(-a // b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    return _i64(-(a // -b) if a >= 0 else -a // -b)


def _lrem(a: int, b: int) -> int:
    return _irem(a, b)


def _ishl(a: int, b: int) -> int:
    return _i32(a << (b & 31))


def _ishr(a: int, b: int) -> int:
    return a >> (b & 31)


def _iushr(a: int, b: int) -> int:
    return _i32((a & 0xFFFFFFFF) >> (b & 31))


def _lshl(a: int, b: int) -> int:
    return _i64(a << (b & 63))


def _lshr(a: int, b: int) -> int:
    return a >> (b & 63)


def _lushr(a: int, b: int) -> int:
    return _i64((a & 0xFFFFFFFFFFFFFFFF) >> (b & 63))


def _jdiv_f(a: float, b: float) -> float:
    if b:
        return a / b
    if a != a or b != b or a == 0.0:
        return math.nan
    return math.inf if (a > 0) == (math.copysign(1.0, b) > 0) else -math.inf


def _jrem_f(a: float, b: float) -> float:
    af, bf = float(a), float(b)
    if bf == 0.0 or math.isnan(af) or math.isnan(bf) or math.isinf(af):
        return math.nan
    if math.isinf(bf):
        return af
    return math.fmod(af, bf)


def _chr(c: Any) -> str:
    if c is None:
        return "null"
    if isinstance(c, str):
        return c[0] if c else "\0"
    return chr(int(c) & 0xFFFF)


_INSIGNIFICANT = (
    0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9, 9, 10, 10, 10,
    11, 11, 11, 12, 12, 12, 12, 13, 13, 13, 14, 14, 14, 15, 15, 15, 15, 16, 16, 16, 17, 17, 17, 18, 18, 18, 19,
)
_N_5_BITS = tuple((5 ** _i).bit_length() if _i else 0 for _i in range(28))


@functools.lru_cache(maxsize=4096)
def _java_digits(x: float, single: bool = False, compat: bool = True) -> tuple[str, int]:
    """Digits and decimal exponent (``0.DIGITS * 10**exp``) that JDK 17 gives a positive finite number.

    JDK 17 does not always print the shortest text (``2.0E-3`` has it, ``2.2E-322`` does not), so this follows
    ``FloatingDecimal.dtoa`` step by step, including its fixed-width arithmetic.
    """
    if single:
        raw = struct.unpack(">I", struct.pack(">f", x))[0]
        fract, bin_exp, width, bias = raw & 0x7FFFFF, raw >> 23, 24, 127
    else:
        raw = struct.unpack(">Q", struct.pack(">d", x))[0]
        fract, bin_exp, width, bias = raw & 0xFFFFFFFFFFFFF, raw >> 52, 53, 1023
    if bin_exp == 0:
        significant = fract.bit_length()
        fract <<= width - significant
        bin_exp = 1 - (width - significant)
    else:
        fract |= 1 << (width - 1)
        significant = width
    bin_exp -= bias
    fract <<= 53 - width
    tail = (fract & -fract).bit_length() - 1
    n_fract = 53 - tail
    tiny = max(0, n_fract - bin_exp - 1)
    if tiny == 0 and -21 <= bin_exp <= 62 and n_fract < 64:
        value = fract << (bin_exp - 52) if bin_exp >= 52 else fract >> (52 - bin_exp)
        extra = 0
        if bin_exp > significant:
            shift = bin_exp - significant - 1
            drop = _INSIGNIFICANT[shift] if shift > 1 else 0
            if drop:
                value, rest = divmod(value, 10 ** drop)
                value += rest >= 10 ** drop // 2
                extra = drop
        text = str(value)
        return text.rstrip("0"), len(text) + extra
    mantissa = 1.0 + (fract & 0xFFFFFFFFFFFFF) / 4503599627370496.0
    dec_exp = math.floor((mantissa - 1.5) * 0.289529654 + 0.176091259 + bin_exp * 0.301029995663981)
    b5, s5 = max(0, -dec_exp), max(0, dec_exp)
    b2, s2 = b5 + tiny + bin_exp, s5 + tiny
    m2 = b2 - significant
    fract >>= tail
    b2 -= n_fract - 1
    common = min(b2, s2)
    b2, s2, m2 = b2 - common, s2 - common, m2 - common
    if n_fract == 1:
        m2 -= 1
    if m2 < 0:
        b2, s2, m2 = b2 - m2, s2 - m2, 0
    b_bits = n_fract + b2 + (_N_5_BITS[b5] if b5 < 28 else b5 * 3)
    s_bits = s2 + 1 + (_N_5_BITS[s5 + 1] if s5 + 1 < 28 else (s5 + 1) * 3)
    b, s, m = fract * 5 ** b5 << b2, 5 ** s5 << s2, 5 ** b5 << m2
    if b_bits < 64 and s_bits < 64:
        wrap = _i32 if b_bits < 32 and s_bits < 32 else _i64
    else:
        wrap = None
    tens = s * 10
    out: list[str] = []
    first = True
    while True:
        q, b = divmod(b, s)
        b *= 10
        m *= 10
        if wrap is None:
            low, high = b < m, b + m >= tens
        else:
            m = wrap(m)
            if first or m > 0:
                low, high = b < m, wrap(b + m) > tens
            else:
                low = high = True
        if first:
            first = False
            if q == 0 and not high:
                dec_exp -= 1
            else:
                out.append(chr(48 + q))
            if not compat or dec_exp < -3 or dec_exp >= 8:
                low = high = False
        else:
            out.append(chr(48 + q))
        if low or high:
            break
    exp = dec_exp + 1
    if high:
        diff = 2 * b - tens
        if not low or diff > 0 or diff == 0 and (ord(out[-1]) & 1):
            value = int("".join(out)) + 1
            text = str(value).rjust(len(out), "0")
            if len(text) > len(out):
                exp += 1
                text = "1" + "0" * (len(out) - 1)
            return text, exp
    return "".join(out), exp


def _jfloat_str(x: float, single: bool = False) -> str:
    if x != x:
        return "NaN"
    if x in (math.inf, -math.inf):
        return "-Infinity" if x < 0 else "Infinity"
    sign = "-" if math.copysign(1.0, x) < 0 else ""
    if x == 0.0:
        return sign + "0.0"
    digits, exp = _java_digits(abs(x), single)
    if 0 < exp < 8:
        whole = digits[:exp].ljust(exp, "0")
        return f"{sign}{whole}.{digits[exp:] or '0'}"
    if -3 < exp <= 0:
        return f"{sign}0.{'0' * -exp}{digits}"
    return f"{sign}{digits[0]}.{digits[1:] or '0'}E{exp - 1}"


def _round_digits(x: float, places: int, scientific: bool) -> tuple[str, int]:
    """Half-up rounding of the digits of ``x`` to ``places`` decimals, as ``java.util.Formatter`` does it."""
    if x == 0.0:
        return "0" * (places + 1), 1
    digits, exp = _java_digits(x, False, False)
    keep = places + 1 if scientific else exp + places
    if keep >= len(digits):
        return digits + "0" * (keep - len(digits)), exp
    if keep < 0:
        return "", exp
    kept = int(digits[:keep] or "0") + (digits[keep] >= "5")
    text = str(kept).rjust(keep, "0") if keep else ("1" if kept else "")
    if len(text) > keep:
        exp += 1
        if scientific:
            text = text[:-1]
    return text, exp


def _fixed(x: float, places: int) -> str:
    text, exp = _round_digits(x, places, False) if x else ("", 0)
    value = text.rjust(places + 1, "0") if text else "0" * (places + 1)
    del exp
    return (value[:-places] + "." + value[-places:]) if places else value


def _scientific(x: float, places: int) -> str:
    text, exp = _round_digits(x, places, True)
    power = exp - 1 if x else 0
    return f"{text[0]}{'.' + text[1:] if places else ''}e{'-' if power < 0 else '+'}{abs(power):02d}"


def _jstr(x: Any) -> str:
    if type(x) is str:
        return x
    if x is None:
        return "null"
    if isinstance(x, int):
        if isinstance(x, bool):
            return "true" if x else "false"
        return x.ch if isinstance(x, JChar) else int.__repr__(x)
    if isinstance(x, float):
        return _jfloat_str(x, isinstance(x, JFloat))
    if isinstance(x, (JObject, JThrowable)):
        return x.toString()
    if isinstance(x, JArray):
        return f"[{_ARRAY_CODES.get(x.elem_kind, 'Ljava.lang.Object;')}@{id(x) & 0x7FFFFFFF:x}"
    return str(x)


_ARRAY_CODES = {"int": "I", "long": "J", "byte": "B", "short": "S", "char": "C", "double": "D", "float": "F", "boolean": "Z"}


def _nvl_check(x: Any) -> Any:
    if x is None:
        raise JNullPointerException()
    return x


def _jset_attr(obj: Any, name: str, val: Any) -> Any:
    setattr(obj, name, val)
    return val


def _jset_idx(arr: Any, idx: int, val: Any) -> Any:
    arr[idx] = val
    return val


def _same(a: Any, b: Any) -> bool:
    """``==`` on two references that may be boxed values or strings."""
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if not _jeq(a, b):
            return False
        if isinstance(a, bool) or isinstance(a, int) and -128 <= a <= 127:
            return True
        # Java compares two objects here, and whether they are one depends on where each was boxed
        return _trap("== on boxed values outside the cache of Integer.valueOf")
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a is b


def _jeq(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if a is None or b is None:
        return False
    if isinstance(a, float) and isinstance(b, float):
        return JDouble.compare(a, b) == 0 and isinstance(a, JFloat) == isinstance(b, JFloat)
    if isinstance(a, JArray) or isinstance(b, JArray):
        return False
    if isinstance(a, (JObject, JThrowable)):
        return bool(a.equals(b))
    if isinstance(a, bool) != isinstance(b, bool) or isinstance(a, float) != isinstance(b, float):
        return False
    if type(a) is not type(b) and isinstance(a, int) and isinstance(b, int):
        # an Integer never equals a Long or a Character; a plain int may be any of the narrower types
        return type(a) not in _BOXES and type(b) not in _BOXES and int(a) == int(b)
    return a == b


@functools.lru_cache(maxsize=65536)
def _str_hash(x: str) -> int:
    h = 0
    for unit in memoryview(_u16_units(x)).cast("H"):
        h = (31 * h + unit) & 0xFFFFFFFF
    return _i32(h)


def _jhash(x: Any) -> int:
    if type(x) is str:
        return _str_hash(x)
    if x is None:
        return 0
    if isinstance(x, bool):
        return 1231 if x else 1237
    if isinstance(x, int):
        if not isinstance(x, JLongBox) and _INT_MIN <= x <= _INT_MAX:
            return int(x)
        v = _i64(x) & 0xFFFFFFFFFFFFFFFF
        return _i32(v ^ (v >> 32))
    if isinstance(x, float):
        if x != x:
            return 2143289344 if isinstance(x, JFloat) else 2146959360
        if isinstance(x, JFloat):
            return struct.unpack(">i", struct.pack(">f", x))[0]
        v = struct.unpack(">Q", struct.pack(">d", x))[0]
        return _i32(v ^ (v >> 32))
    if hasattr(x, "hashCode"):
        return _i32(x.hashCode())
    return _i32(id(x) >> 4)


def _jcmp(a: Any, b: Any) -> int:
    if a is None or b is None:
        raise JNullPointerException()
    if type(a) is str:
        return _jstr_cmp(a, b)
    if isinstance(a, float):
        return JDouble.compare(a, b)
    if isinstance(a, (JChar, JByteBox, JShortBox)):
        return int(a) - int(b)
    if isinstance(a, int):
        return (a > b) - (a < b)
    if not hasattr(a, "compareTo"):
        method = next((getattr(a, n) for n in dir(a) if n.startswith("compareTo__")), None)
        if method is None:
            raise JClassCastException(f"class {_JClass(type(a)).getName()} cannot be cast to class java.lang.Comparable")
        return _i32(method(b))
    return _i32(a.compareTo(b))


class JChar(int):
    """A boxed ``Character``: an ``int`` that knows how to print itself."""

    __slots__ = ()

    @property
    def ch(self) -> str:
        return chr(self)

    def __str__(self) -> str:
        return chr(self)

    def __eq__(self, other: Any) -> bool:
        return type(other) is JChar and int.__eq__(self, other)

    __hash__ = int.__hash__


class JLongBox(int):
    """A boxed ``Long``, whose hash code, equality and hexadecimal text differ from an ``Integer``."""

    __slots__ = ()
    _BITS = 64

    def __eq__(self, other: Any) -> bool:
        return type(other) is type(self) and int.__eq__(self, other)

    __hash__ = int.__hash__


class JByteBox(int):
    """A boxed ``Byte``, which equals no other kind of number and has two hexadecimal digits."""

    __slots__ = ()
    _BITS = 8
    __eq__ = JLongBox.__eq__
    __hash__ = int.__hash__


class JShortBox(int):
    """A boxed ``Short``."""

    __slots__ = ()
    _BITS = 16
    __eq__ = JLongBox.__eq__
    __hash__ = int.__hash__


class JFloat(float):
    """A boxed ``Float``, which prints fewer digits than a ``Double``."""

    __slots__ = ()


_BOXES = (JChar, JLongBox, JByteBox, JShortBox)


def _box_char(c: Any) -> Any:
    return c if c is None else JChar(_u16(c))


def _box_float(x: Any) -> Any:
    return x if x is None else JFloat(x)


def _box_long(x: Any) -> Any:
    return x if x is None else JLongBox(x)


class JObject:
    def equals(self, other: Any) -> bool:
        return self is other

    def hashCode(self) -> int:
        return _i32(id(self) >> 4)

    def __eq__(self, other: Any) -> bool:
        return self is other or other is not None and bool(self.equals(other))

    def __hash__(self) -> int:
        return _i32(self.hashCode())

    def __iter__(self):
        # a class of the program that implements Iterable (or an iterator the runtime hands out)
        it = self.iterator()
        while it.hasNext():
            yield it.next()

    def toString(self) -> str:
        return f"{_JClass(type(self)).getName()}@{self.hashCode() & 0xFFFFFFFF:x}"

    def getClass(self) -> Any:
        return _JClass(type(self))


def _sam(iface: type, name: str, fn: Any) -> Any:
    """An object of the functional interface `iface` whose one abstract method is `fn`."""
    obj = iface.__new__(iface)
    setattr(obj, name, fn)
    return obj


def _anon(obj: Any, outer: Any, _setup: Any = None, **kept: Any) -> Any:
    """Give an anonymous object the object it was made in and the local variables it uses."""
    obj._outer = outer
    obj.__dict__.update(kept)
    if _setup is not None:
        _setup(obj)
    return obj


def _invoke(fn: Any, name: str, *args: Any) -> Any:
    """Call the abstract method `name` of a functional object, which may be a plain function."""
    if fn is None:
        raise JNullPointerException(None)
    if isinstance(fn, (types.FunctionType, types.BuiltinFunctionType, types.MethodType, type)):
        return fn(*args)
    method = getattr(fn, name, None)
    if method is None:
        method = next((getattr(fn, n) for n in dir(fn) if n.startswith(name + "__")), fn)
    return method(*args)


def _fn(fn: Any) -> Callable[..., Any]:
    """What the runtime can call for ``fn``: a function, or an object of a class with one abstract method."""
    if fn is None:
        raise JNullPointerException()
    if isinstance(fn, (types.FunctionType, types.BuiltinFunctionType, types.MethodType, functools.partial, JComparator, type)):
        return fn
    for name in _SAM_NAMES:
        method = getattr(fn, name, None) or next((getattr(fn, n) for n in dir(fn) if n.startswith(name + "__")), None)
        if method is not None:
            return method
    return fn


_SAM_NAMES = ("compare", "apply", "accept", "test", "get", "applyAsInt", "applyAsLong", "applyAsDouble", "run", "call",
              "getAsInt", "getAsLong", "getAsDouble", "getAsBoolean")


def _key(cmp: Any) -> Any:
    return functools.cmp_to_key(_jcmp if cmp is None else _fn(cmp))


def _native(e: BaseException) -> Any:
    """The Java exception for one that Python raised itself; any other error of the runtime goes on unchanged."""
    if isinstance(e, RecursionError):
        return JStackOverflowError()
    if isinstance(e, (AttributeError, TypeError)) and "NoneType" in str(e):
        made = JNullPointerException()
        made.__traceback__ = e.__traceback__
        return made
    if isinstance(e, JThrowable):
        return e
    raise e


def _close_all(resources: list[Any], pending: BaseException | None) -> None:
    """Close the resources of a ``try`` in reverse; what closing throws is suppressed by ``pending``."""
    for res in reversed(resources):
        if res is None:
            continue
        try:
            res.close()
        except (JThrowable, AttributeError, TypeError, RecursionError) as raw:
            e = _native(raw)
            if pending is None:
                pending = e
            elif isinstance(pending, JThrowable):
                pending.addSuppressed(e)
    if pending is not None:
        raise pending


def _cannot_cast(x: Any, name: str) -> JClassCastException:
    a = _class_name(x)

    def home(n: str) -> str:
        return "module java.base of loader 'bootstrap'" if n.startswith("java.") else "unnamed module of loader 'app'"
    where = f"{a} and {name} are in {home(a)}" if home(a) == home(name) else f"{a} is in {home(a)}; {name} is in {home(name)}"
    return JClassCastException(f"class {a} cannot be cast to class {name} ({where})")


def _cast(x: Any, cls: Any, name: str) -> Any:
    if x is None or isinstance(x, cls):
        return x
    raise _cannot_cast(x, name)


_NUMBER_KINDS = {"java.lang.Character": JChar, "java.lang.Long": JLongBox, "java.lang.Byte": JByteBox, "java.lang.Short": JShortBox, "java.lang.Float": JFloat}


def _is_box(x: Any, name: str) -> bool:
    """``x instanceof`` one of the classes of ``java.lang`` that a Python number stands for."""
    if name == "java.lang.Integer":
        return isinstance(x, int) and not isinstance(x, (bool, *_BOXES))
    if name == "java.lang.Double":
        return isinstance(x, float) and not isinstance(x, JFloat)
    if name == "java.lang.Boolean":
        return isinstance(x, bool)
    if name == "java.lang.Number":
        return isinstance(x, (int, float)) and not isinstance(x, (bool, JChar))
    if name == "java.lang.Object":
        return x is not None
    if name == "java.lang.Comparable":
        return isinstance(x, (int, float, str)) or hasattr(x, "compareTo") or any(n.startswith("compareTo__") for n in dir(x))
    if name == "java.lang.String":
        return isinstance(x, str)
    if name == "java.lang.CharSequence":
        return isinstance(x, (str, JStringBuilder))
    return isinstance(x, _NUMBER_KINDS[name])


def _cast_box(x: Any, name: str) -> Any:
    if x is None or _is_box(x, name):
        return x
    raise _cannot_cast(x, name)


def _class_name(x: Any) -> str:
    if isinstance(x, str):
        return "java.lang.String"
    for name in ("Boolean", "Character", "Long", "Byte", "Short", "Integer", "Float", "Double"):
        if _is_box(x, "java.lang." + name):
            return "java.lang." + name
    return _JClass(type(x)).getName()


def _get_class(x: Any) -> Any:
    if x is None:
        raise JNullPointerException()
    if isinstance(x, (str, int, float)):
        return _JClass(_class_name(x))
    return x.getClass()


class _Overloads:
    """The overloads of ``read`` or ``write`` that a user's stream class has; others are inherited."""

    def __init__(self, own: dict[Any, Any]):
        self._own = own

    def __set_name__(self, owner: type, name: str) -> None:
        self._owner, self._name = owner, name

    def __get__(self, obj: Any, objtype: Any = None) -> Any:
        return self if obj is None else functools.partial(self._call, obj)

    def _call(self, obj: Any, *args: Any) -> Any:
        kind = "int" if len(args) == 1 and isinstance(args[0], int) else len(args)
        if kind in self._own:
            return self._own[kind](obj, *args)
        return getattr(super(self._owner, obj), self._name)(*args)


def _java_name(cls: type, name: str, simple: str) -> None:
    cls._java_names = (cls, name, simple)


class _JClass:
    _known: dict[Any, _JClass] = {}

    def __new__(cls, cls_or_name: type | str) -> _JClass:
        # one object per class, because `==` compares identity
        if isinstance(cls_or_name, type):
            cls_or_name = cls_or_name.__dict__.get("_java_names", (0, _library_name(cls_or_name.__name__)))[1]
        return cls._known.setdefault(cls_or_name, super().__new__(cls))

    def __init__(self, cls_or_name: type | str):
        self._cls: type | None = None
        self._simple: str | None = None
        self._name = cls_or_name if isinstance(cls_or_name, str) else cls_or_name.__name__
        if not isinstance(cls_or_name, str):
            self._cls = cls_or_name
            _, self._name, self._simple = cls_or_name.__dict__.get("_java_names", (None, _library_name(self._name), None))

    def getName(self) -> str:
        return self._name

    def getSimpleName(self) -> str:
        if self._simple is not None:
            return self._simple
        return re.split(r"[.$]", self._name)[-1]

    def getClassLoader(self) -> JClassLoader:
        return JClassLoader()

    def hashCode(self) -> int:
        return _i32(id(self) >> 4)

    def equals(self, other: Any) -> bool:
        return self is other

    def toString(self) -> str:
        return f"class {self.getName()}"


_LIBRARY_NAMES = {
    "java.lang": "JObject JThrowable JException JRuntimeException JError JIllegalArgumentException JIllegalStateException "
                 "JNumberFormatException JNullPointerException JArithmeticException JIndexOutOfBoundsException "
                 "JArrayIndexOutOfBoundsException JStringIndexOutOfBoundsException JUnsupportedOperationException JClassCastException "
                 "JAssertionError JOutOfMemoryError JStackOverflowError JVirtualMachineError JNegativeArraySizeException "
                 "JArrayStoreException JCloneNotSupportedException JInterruptedException JSecurityException "
                 "JExceptionInInitializerError JStringBuilder",
    "java.util.concurrent": "JTimeoutException JExecutionException",
    "java.util.regex": "JPatternSyntaxException JPattern",
    "java.security": "JGeneralSecurityException JNoSuchAlgorithmException",
    "java.io": "JIOException JFileNotFoundException JEOFException JUnsupportedEncodingException JUncheckedIOException",
    "java.math": "JBigInteger JBigDecimal",
}
_COLLECTION_NAMES = {"JList": "ArrayList", "JMap": "HashMap", "JLinkedMap": "LinkedHashMap", "JSet": "HashSet", "JLinkedSet": "LinkedHashSet",
                     "JDeque": "ArrayDeque"}


def _library_name(name: str) -> str:
    """The Java name of a class of this runtime; the rest of them are in ``java.util``."""
    for package, names in _LIBRARY_NAMES.items():
        if name in names.split():
            return f"{package}.{name[1:]}"
    return "java.util." + _COLLECTION_NAMES.get(name, name[1:]) if re.match(r"J[A-Z]", name) and name in globals() else name


class _Lazy(type):
    """The type of a class that is not initialized yet. Its first use as Java defines it runs ``_clinit``."""

    def __getattribute__(cls, name: str) -> Any:
        if name[:2] != "__" and name not in _QUIET and cls in _PENDING:
            hidden = type.__getattribute__(cls, "__dict__").get(name)
            if name in type.__getattribute__(cls, "__dict__").get("_constants", ()):
                return hidden
            if hidden is None or isinstance(hidden, (staticmethod, classmethod)) or not callable(hidden):
                _initialize(cls)
        return type.__getattribute__(cls, name)

    def __setattr__(cls, name: str, value: Any) -> None:
        if cls in _PENDING and name not in _QUIET:
            _initialize(cls)
        type.__setattr__(cls, name, value)


class _Ready(_Lazy):
    __getattribute__ = type.__getattribute__
    __setattr__ = type.__setattr__


_QUIET = {"_java_names", "_clinit", "mro"}
_PENDING = set()   # classes that wait for their first use


def _lazy(cls: Any, pending: bool = True) -> None:
    """Whether a class waits for its first use; one that only inherits from an interface that does is ready."""
    if pending:
        _PENDING.add(cls)
    else:
        cls.__class__ = _Ready


def _initialize(cls: Any) -> None:
    if cls not in _PENDING:
        return
    _PENDING.discard(cls)
    for base in cls.__mro__[1:]:
        if base in _PENDING and "_init_fields" in base.__dict__:   # superclasses, but not interfaces
            _initialize(base)
            break
    if "_clinit" in cls.__dict__:
        try:
            cls._clinit()
        except JError:
            raise
        except (JThrowable, *_NATIVE) as raw:
            e = JExceptionInInitializerError()
            e._cause = _native(raw)
            raise e from raw
    cls.__class__ = _Ready


def _run_main(main: Any, args: list[str] | None = None) -> None:
    """Runs a program with a stack about as deep as Java's; an exception nobody catches ends it with status 1."""
    status: list[Any] = []

    def run() -> None:
        try:
            main(JArray(sys.argv[1:] if args is None else args, "str"))
        except SystemExit as e:
            status.append(e.code)
        except BaseException as e:
            sys.stdout.flush()
            if isinstance(e, RecursionError):
                name = "java.lang.StackOverflowError"
            elif isinstance(e, (AttributeError, TypeError)) and "NoneType" in str(e):
                name = "java.lang.NullPointerException"
            else:
                name = e.toString() if isinstance(e, JThrowable) else type(e).__name__
            sys.stderr.write(f'Exception in thread "main" {name}\n')
            traceback.print_exception(e, limit=-20)
            status.append(1)

    sys.set_int_max_str_digits(0)
    sys.setrecursionlimit(9000)
    threading.stack_size(255 << 20)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    sys.stdout.flush()
    if status:
        sys.exit(status[0])


def _jclass(name: str) -> _JClass:
    return _JClass(name)


class JClassLoader(JObject):
    """Minimal safe resource loader resolving relative paths inside the module directory."""

    def __init__(self, base_dir: pathlib.Path | None = None):
        self._base_dir = (base_dir or pathlib.Path(__file__).resolve().parent).resolve()

    def getResourceAsStream(self, name: str) -> JInputStream | None:
        if not name or "\x00" in name:
            return None
        rel = name.lstrip("/")
        parts = pathlib.PurePosixPath(rel).parts
        if any(part in ("", ".", "..") for part in parts):
            return None
        candidate = (self._base_dir / pathlib.Path(*parts)).resolve()
        if not candidate.is_relative_to(self._base_dir) or not candidate.is_file():
            return None
        raw = candidate.read_bytes()
        return JByteArrayInputStream(JArray([_i8(x) for x in raw], "byte"))


class JEnum(JObject):
    _name: str
    _ordinal: int

    @classmethod
    def _declaring(cls) -> Any:
        """The enum of a constant, which may have a class of its own."""
        return next(c for c in reversed(cls.__mro__) if "values" in c.__dict__)

    def name(self) -> str:
        return self._name

    def ordinal(self) -> int:
        return self._ordinal

    def toString(self) -> str:
        return self._name

    def compareTo(self, other: JEnum) -> int:
        return self._ordinal - other._ordinal

    def getDeclaringClass(self) -> Any:
        return _JClass(self._declaring())

    def equals(self, other: Any) -> bool:
        return self is other

    def __eq__(self, other: Any) -> bool:
        return self is other

    def __hash__(self) -> int:
        return id(self) >> 4

    def hashCode(self) -> int:
        return _i32(id(self) >> 4)


class JArray(list):
    """Java array wrapper exposing ``.length`` and bounds checking."""

    __slots__ = ("elem_kind",)

    def __init__(self, items: Any = (), elem_kind: str = "ref"):
        list.__init__(self, items)
        self.elem_kind = elem_kind

    @property
    def length(self) -> int:
        return len(self)

    def _bad(self, i: int) -> JArrayIndexOutOfBoundsException:
        return JArrayIndexOutOfBoundsException(f"Index {i} out of bounds for length {len(self)}")

    def __getitem__(self, i: Any, _get: Any = list.__getitem__) -> Any:
        try:
            if i >= 0:
                return _get(self, i)
        except IndexError:
            pass
        except TypeError:
            return _get(self, i)   # a slice
        raise self._bad(i)

    def __setitem__(self, i: Any, v: Any, _set: Any = list.__setitem__) -> None:
        try:
            if i >= 0:
                return _set(self, i, v)
        except IndexError:
            pass
        except TypeError:
            return _set(self, i, v)
        raise self._bad(i)

    def __eq__(self, other: Any) -> bool:
        return self is other

    def __hash__(self) -> int:
        return _i32(id(self) >> 4)

    def hashCode(self) -> int:
        return _i32(id(self) >> 4)

    def getClass(self) -> Any:
        return _JClass("[" + _ARRAY_CODES.get(self.elem_kind, "Ljava.lang.Object;"))

    def clone(self) -> JArray:
        return JArray(self, self.elem_kind)


def _new_array(dims: list[int], default: Any = None, elem_kind: str = "ref") -> JArray:
    n = dims[0]
    if n < 0:
        raise JNegativeArraySizeException(str(n))
    if len(dims) == 1:
        return JArray([default] * n, elem_kind)
    return JArray([_new_array(dims[1:], default, elem_kind) for _ in range(n)], "ref")


def _arraycopy(src: JArray, src_pos: int, dst: JArray, dst_pos: int, length: int) -> None:
    if src is None or dst is None:
        raise JNullPointerException()
    if src_pos < 0 or dst_pos < 0 or length < 0 or src_pos + length > len(src) or dst_pos + length > len(dst):
        def kind(arr: JArray) -> str:
            return "object array[" + str(len(arr)) + "]" if arr.elem_kind in ("ref", "str") else f"{arr.elem_kind}[{len(arr)}]"
        if length < 0:
            text = f"length {length} is negative"
        elif src_pos < 0:
            text = f"source index {src_pos} out of bounds for {kind(src)}"
        elif dst_pos < 0:
            text = f"destination index {dst_pos} out of bounds for {kind(dst)}"
        elif src_pos + length > len(src):
            text = f"last source index {src_pos + length} out of bounds for {kind(src)}"
        else:
            text = f"last destination index {dst_pos + length} out of bounds for {kind(dst)}"
        raise JArrayIndexOutOfBoundsException("arraycopy: " + text)
    list.__setitem__(dst, slice(dst_pos, dst_pos + length), list.__getitem__(src, slice(src_pos, src_pos + length)))


# ---- String helpers (UTF-16 aware) --------------------------------------------------------

def _u16_units(s: str) -> bytes:
    return s.encode("utf-16-le", errors="surrogatepass")


def _jstr_len(s: str) -> int:
    if s is None:
        raise JNullPointerException()
    return len(_u16_units(s)) // 2


def _jstr_char_at(s: str, idx: int) -> int:
    if s is None:
        raise JNullPointerException()
    i = _i32(idx)
    raw = _u16_units(s)
    n = len(raw) // 2
    if i < 0 or i >= n:
        raise JStringIndexOutOfBoundsException(f"String index out of range: {i}")
    return int.from_bytes(raw[i * 2:i * 2 + 2], "little")


def _jstr_substring(s: str, start: int, end: int | None = None) -> str:
    if s is None:
        raise JNullPointerException()
    raw = _u16_units(s)
    n = len(raw) // 2
    a = _i32(start)
    b = n if end is None else _i32(end)
    if a < 0 or b > n or a > b:
        raise JStringIndexOutOfBoundsException(f"begin {a}, end {b}, length {n}")
    return raw[a * 2:b * 2].decode("utf-16-le", errors="surrogatepass")


def _needle(needle: Any) -> str | None:
    """The text to look for. Java also takes a code point, and finds nothing for one that does not exist."""
    if isinstance(needle, int):
        return chr(needle) if 0 <= needle <= 0x10FFFF else None
    return needle


def _jstr_index_of(s: str, needle: Any, start: int = 0) -> int:
    if s is None:
        raise JNullPointerException()
    needle = _needle(needle)
    st = max(0, _i32(start))
    if needle is None:
        return -1
    if s.isascii():
        return min(st, len(s)) if not needle else s.find(needle, st)
    raw, want = _u16_units(s), _u16_units(needle)
    at = raw.find(want, min(2 * st, len(raw)))
    while at % 2 and at >= 0:  # a match has to start on a UTF-16 unit
        at = raw.find(want, at + 1)
    return at // 2 if at >= 0 else -1


def _jstr_last_index_of(s: str, needle: Any, start: int | None = None) -> int:
    if s is None:
        raise JNullPointerException()
    needle = _needle(needle)
    st = len(s) * 2 if start is None else _i32(start)
    if needle is None or st < 0:
        return -1
    if s.isascii():
        return s.rfind(needle, 0, min(len(s), st + len(needle)))
    raw, want = _u16_units(s), _u16_units(needle)
    at = raw.rfind(want, 0, min(len(raw), 2 * st + len(want)))
    while at % 2 and at >= 0:
        at = raw.rfind(want, 0, at - 1 + len(want))
    return at // 2 if at >= 0 else -1


def _is_java_whitespace(ch: str) -> bool:
    cp = ord(ch)
    if cp in (0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x1C, 0x1D, 0x1E, 0x1F):
        return True
    if cp in (0x00A0, 0x2007, 0x202F):
        return False
    return unicodedata.category(ch) in ("Zs", "Zl", "Zp")


def _jstr_strip(s: str) -> str:
    if s is None:
        raise JNullPointerException()
    lo, hi = 0, len(s)
    while lo < hi and _is_java_whitespace(s[lo]):
        lo += 1
    while hi > lo and _is_java_whitespace(s[hi - 1]):
        hi -= 1
    return s[lo:hi]


def _jstr_strip_leading(s: str) -> str:
    if s is None:
        raise JNullPointerException()
    lo, hi = 0, len(s)
    while lo < hi and _is_java_whitespace(s[lo]):
        lo += 1
    return s[lo:hi]


def _jstr_strip_trailing(s: str) -> str:
    if s is None:
        raise JNullPointerException()
    hi = len(s)
    while hi > 0 and _is_java_whitespace(s[hi - 1]):
        hi -= 1
    return s[:hi]


def _jstr_is_blank(s: str) -> bool:
    if s is None:
        raise JNullPointerException()
    return all(_is_java_whitespace(ch) for ch in s)


def _jstr_code_point_count(s: str, begin_index: int, end_index: int) -> int:
    sub = _jstr_substring(s, begin_index, end_index)
    raw = _u16_units(sub)
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    count = 0
    i = 0
    n = len(units)
    while i < n:
        if 0xD800 <= units[i] <= 0xDBFF and i + 1 < n and 0xDC00 <= units[i + 1] <= 0xDFFF:
            i += 2
        else:
            i += 1
        count += 1
    return count


def _jcs_len(cs: Any) -> int:
    if cs is None:
        raise JNullPointerException()
    if isinstance(cs, str):
        return _jstr_len(cs)
    return cs.length()


def _jcs_char_at(cs: Any, idx: int) -> int:
    if cs is None:
        raise JNullPointerException()
    if isinstance(cs, str):
        return _jstr_char_at(cs, idx)
    return cs.charAt(idx)


def _jstr_region_matches(s: str, *args: Any) -> bool:
    if s is None:
        raise JNullPointerException()
    if len(args) == 4:
        ignore_case = False
        toffset, other, ooffset, length = args
    else:
        ignore_case, toffset, other, ooffset, length = args
    if other is None:
        raise JNullPointerException()
    to, oo, ln = _i32(toffset), _i32(ooffset), _i32(length)
    a_raw = _u16_units(s)
    b_raw = _u16_units(str(other))
    a_len = len(a_raw) // 2
    b_len = len(b_raw) // 2
    if to < 0 or oo < 0 or to > a_len - ln or oo > b_len - ln:
        return False
    if ln <= 0:
        return True
    sub_a = a_raw[to * 2:(to + ln) * 2].decode("utf-16-le", errors="surrogatepass")
    sub_b = b_raw[oo * 2:(oo + ln) * 2].decode("utf-16-le", errors="surrogatepass")
    if not ignore_case:
        return sub_a == sub_b
    for ca, cb in zip(sub_a, sub_b):
        if ca != cb and ca.upper() != cb.upper() and ca.lower() != cb.lower():
            return False
    return True


def _jstr_trim(s: str) -> str:
    if s is None:
        raise JNullPointerException()
    lo, hi = 0, len(s)
    while lo < hi and ord(s[lo]) <= 0x20:
        lo += 1
    while hi > lo and ord(s[hi - 1]) <= 0x20:
        hi -= 1
    return s[lo:hi]


def _jstr_replace(s: str, old: Any, new: Any) -> str:
    if s is None or old is None or new is None:
        raise JNullPointerException()
    if isinstance(old, int):
        old = chr(old & 0xFFFF)
    if isinstance(new, int):
        new = chr(new & 0xFFFF)
    return s.replace(_jstr(old), _jstr(new))


_REGEX_CLASSES = {
    "Alpha": "a-zA-Z", "Digit": "0-9", "Alnum": "a-zA-Z0-9", "Upper": "A-Z", "Lower": "a-z", "Space": r" \t\n\x0b\f\r",
    "Blank": r" \t", "XDigit": "0-9a-fA-F", "Punct": r"!-/:-@\[-`{-~", "ASCII": r"\x00-\x7f", "Cntrl": r"\x00-\x1f\x7f",
    "Graph": "!-~", "Print": " -~",
}


@functools.lru_cache(maxsize=512)
def _regex(regex: str, flags: int = 0) -> re.Pattern[str]:
    """The Python pattern for a Java one. What means something else in Python and has no translation is a trap."""
    if flags & 16:
        regex, flags = re.escape(regex), flags & ~16
    out: list[str] = []
    i, n, in_class, start = 0, len(regex), False, 0
    while i < n:
        ch = regex[i]
        if ch == "\\" and i + 1 < n:
            nx = regex[i + 1]
            i += 2
            if nx == "Q":
                end = regex.find("\\E", i)
                end = n if end < 0 else end
                out.append(re.escape(regex[i:end]))
                i = end + 2
            elif nx in "pP":
                if i < n and regex[i] == "{":
                    end = regex.index("}", i)
                    name, i = regex[i + 1:end], end + 1
                else:
                    name, i = regex[i], i + 1
                body = _REGEX_CLASSES.get(name)
                if body is None or in_class and nx == "P":
                    _trap(f"java.util.regex.Pattern: \\{nx}{{{name}}}")
                out.append(body if in_class else f"[{'^' if nx == 'P' else ''}{body}]")
            elif nx == "Z":
                out.append(r"(?=\n?\Z)")
            elif nx == "z":
                out.append(r"\Z")
            elif nx == "h":
                out.append(r" \t\xa0" if in_class else r"[ \t\xa0]")
            elif nx == "R":
                out.append(r"(?:\r\n|[\n\x0b\f\r\x85\u2028\u2029])")
            elif nx == "e":
                out.append(r"\x1b")
            elif nx == "k":
                end = regex.index(">", i)
                out.append(f"(?P={regex[i + 1:end]})")
                i = end + 1
            elif nx in "GXHNvV" or nx == "x" and i < n and regex[i] == "{":
                _trap("java.util.regex.Pattern: \\" + nx)
            elif nx.isalnum() or nx in "\\]^-":
                out.append("\\" + nx)
            else:
                out.append(re.escape(nx))
            continue
        if in_class:
            if ch == "[" or regex.startswith("&&", i):
                _trap("java.util.regex.Pattern: nested character class")
            if ch == "]" and i > start:
                in_class = False
        elif ch == "[":
            in_class = True
            out.append(ch)
            i += 1
            if i < n and regex[i] == "^":
                out.append("^")
                i += 1
            start = i
            continue
        elif regex.startswith("(?<", i) and i + 3 < n and regex[i + 3] not in "=!":
            out.append("(?P<")
            i += 3
            continue
        elif ch == "$" and not flags & 8:
            out.append(r"(?=\n?\Z)")
            i += 1
            continue
        out.append(ch)
        i += 1
    py = re.ASCII if not flags & 256 else 0
    for bit, flag in ((2, re.IGNORECASE), (4, re.VERBOSE), (8, re.MULTILINE), (32, re.DOTALL)):
        if flags & bit:
            py |= flag
    try:
        return re.compile("".join(out), py)
    except re.error as exc:
        raise JPatternSyntaxException(f"{exc.msg} near index {exc.pos}\n{regex}") from exc


def _expand(match: re.Match[str], repl: str) -> str:
    """The replacement text of ``Matcher.replaceAll``: ``$1`` and ``${name}`` are groups, a backslash quotes."""
    if "$" not in repl and "\\" not in repl:
        return repl
    out: list[str] = []
    i, n = 0, len(repl)
    while i < n:
        ch = repl[i]
        i += 1
        if ch == "\\":
            if i == n:
                raise JIllegalArgumentException("character to be escaped is missing")
            out.append(repl[i])
            i += 1
        elif ch == "$":
            if i == n:
                raise JIllegalArgumentException("Illegal group reference: group index is missing")
            if repl[i] == "{":
                end = repl.index("}", i)
                group: Any = repl[i + 1:end]
                i = end + 1
                if group not in match.re.groupindex:
                    raise JIllegalArgumentException(f"No group with name {{{group}}}")
            elif repl[i] in "0123456789":
                group = int(repl[i])
                i += 1
                if group > match.re.groups:
                    raise JIndexOutOfBoundsException(f"No group {group}")
                while i < n and repl[i] in "0123456789" and group * 10 + int(repl[i]) <= match.re.groups:
                    group = group * 10 + int(repl[i])
                    i += 1
            else:
                raise JIllegalArgumentException("Illegal group reference")
            out.append(match.group(group) or "")
        else:
            out.append(ch)
    return "".join(out)


def _jstr_split(s: str, regex: str, limit: int = 0) -> JArray:
    if s is None:
        raise JNullPointerException()
    return JArray(_split(_regex(regex), s, limit), "str")


def _split(pattern: re.Pattern[str], s: str, limit: int) -> list[str]:
    parts: list[str] = []
    index = 0
    for m in pattern.finditer(s):
        if limit > 0 and len(parts) == limit - 1:
            break
        if index == 0 and m.start() == 0 and m.end() == 0:
            continue
        parts.append(s[index:m.start()])
        index = m.end()
    if index == 0 and not parts:
        return [s]
    parts.append(s[index:])
    if limit == 0:
        while parts and parts[-1] == "":
            parts.pop()
    return parts


def _jstr_cmp(a: str, b: str) -> int:
    if a is None or b is None:
        raise JNullPointerException()
    if a == b:
        return 0
    if not (a.isascii() and b.isascii()):
        ua, ub = (memoryview(_u16_units(x)).cast("H") for x in (a, b))
        for x, y in zip(ua, ub):
            if x != y:
                return x - y
        return len(ua) - len(ub)
    for x, y in zip(a, b):
        if x != y:
            return ord(x) - ord(y)
    return len(a) - len(b)


def _fold(s: str) -> str:
    return "".join(c if c < "\x80" and not "A" <= c <= "Z" else (c.upper()[0] if len(c.upper()) == 1 else c).lower()[0] for c in s)


def _jstr_eq_ic(a: str, b: Any) -> bool:
    if a is None:
        raise JNullPointerException()
    return b is not None and len(a) == len(b) and _fold(a) == _fold(b)


def _jstr_chars(s: str) -> JArray:
    return JArray([ord(c) for c in s] if s.isascii() else memoryview(_u16_units(s)).cast("H").tolist(), "char")


def _jstr_lines(s: str) -> list[str]:
    out = re.split(r"\r\n|\r|\n", s)
    return out[:-1] if out[-1] == "" else out


def _jstr_repeat(s: str, n: int) -> str:
    if n < 0:
        raise JIllegalArgumentException(f"count is negative: {n}")
    return s * n


def _jstr_code_point_at(s: str, idx: int) -> int:
    unit = _jstr_char_at(s, idx)
    if 0xD800 <= unit < 0xDC00 and idx + 1 < _jstr_len(s):
        low = _jstr_char_at(s, idx + 1)
        if 0xDC00 <= low < 0xE000:
            return ((unit - 0xD800) << 10) + (low - 0xDC00) + 0x10000
    return unit


def _jstr_starts(s: str, prefix: str, offset: int = 0) -> bool:
    return 0 <= offset <= len(s) and s.startswith(prefix, offset)


def _jstr_join(sep: Any, items: Any) -> str:
    return _jstr(sep).join(_jstr(x) for x in items)


def _pairs(s: str) -> str:
    """Join surrogates that a program put together one by one, which Python keeps apart."""
    if s.isascii():
        return s
    return s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _jstr_cmp_ic(a: str, b: str) -> int:
    return _jstr_cmp(_fold(a), _fold(b))


_FORMAT = re.compile(r"%(?:(\d+)\$|(<))?([-#+ 0,(]*)(\d+)?(?:\.(\d+))?([a-zA-Z%])")


def _group3(digits: str) -> str:
    whole, dot, rest = digits.partition(".")
    return f"{int(whole):,}".rjust(len(whole), "0") + dot + rest if whole else digits


def _format_number(body: str, negative: bool, flags: str, width: int) -> str:
    """Sign, grouping and zero padding, which come together in ``java.util.Formatter``."""
    if "," in flags and body[:1].isdigit():
        body = _group3(body)
    if negative:
        head, tail = ("(", ")") if "(" in flags else ("-", "")
    else:
        head, tail = "+" if "+" in flags else (" " if " " in flags else ""), ""
    if "0" in flags and body[:1].isdigit():
        body = body.rjust(width - len(head) - len(tail), "0")
    return head + body + tail


def _jstr_format(fmt: Any, *args: Any) -> str:
    if len(args) == 1 and isinstance(args[0], JArray) and args[0].elem_kind in ("ref", "str"):
        args = tuple(args[0])
    out: list[str] = []
    pos = next_arg = 0
    last = -1
    while True:
        at = fmt.find("%", pos)
        if at < 0:
            out.append(fmt[pos:])
            return "".join(out)
        out.append(fmt[pos:at])
        m = _FORMAT.match(fmt, at)
        if m is None:
            raise JUnknownFormatConversionException("Conversion = '%'")
        pos = m.end()
        index, again, flags, width_s, prec_s, conv = m.groups()
        width = int(width_s) if width_s else 0
        prec = int(prec_s) if prec_s is not None else None
        if ("-" in flags or "0" in flags) and not width:
            raise JMissingFormatWidthException(m.group())
        lc = conv.lower()
        if lc not in "bhscdoxefgan%" or conv.isupper() and lc in "dofn":
            if lc == "t":
                _trap("java.util.Formatter: %" + conv)
            raise JUnknownFormatConversionException(f"Conversion = '{conv}'")
        if conv in "n%":
            txt = "\n" if conv == "n" else "%"
            if conv == "%":
                txt = txt.ljust(width) if "-" in flags else txt.rjust(width)
            out.append(txt)
            continue
        if index:
            last = int(index) - 1
        elif not again:
            last, next_arg = next_arg, next_arg + 1
        if not 0 <= last < len(args):
            raise JMissingFormatArgumentException(f"Format specifier '{m.group()}'")
        val = args[last]

        def mismatch(val: Any = val, conv: str = conv) -> Any:
            return JIllegalFormatConversionException(f"{conv} != {_class_name(val)}")

        if lc == "b":
            txt = "false" if val is None or val is False else "true"
        elif lc == "h":
            txt = "null" if val is None else format(_jhash(val) & 0xFFFFFFFF, "x")
        elif val is None:
            txt = "null"
        elif lc == "s":
            txt = _jstr(val)
        elif lc == "c":
            if isinstance(val, (bool, float, str)) or isinstance(val, JLongBox):
                raise mismatch()
            txt = chr(val)
        elif lc in "dox":
            number = val._v if isinstance(val, JBigInteger) else val
            if isinstance(number, (bool, float, str, JChar)) or not isinstance(number, int):
                raise mismatch()
            if prec is not None:
                raise JIllegalFormatPrecisionException(str(prec))
            if lc == "d":
                txt = _format_number(str(abs(number)), number < 0, flags, width)
            else:
                big = isinstance(val, JBigInteger)
                if number < 0 and not big:
                    number += 1 << getattr(val, "_BITS", 64 if number < _INT_MIN else 32)
                txt = ("-" if number < 0 else "") + ("0x" if lc == "x" and "#" in flags else "0" if "#" in flags else "")
                txt += format(abs(number), lc).rjust(width - len(txt) if "0" in flags else 0, "0")
        else:
            if isinstance(val, JBigDecimal):
                if lc != "f":
                    _trap("java.util.Formatter: %" + conv + " of a BigDecimal")
                quantum = decimal.Decimal(1).scaleb(-(6 if prec is None else prec))
                exact = decimal.Context(prec=2000, rounding=decimal.ROUND_HALF_UP).quantize(decimal.Decimal(val.toPlainString()), quantum)
                txt = _format_number(format(abs(exact), "f"), exact < 0, flags, width)
            elif not isinstance(val, float):
                raise mismatch()
            elif lc == "a":
                _trap("java.util.Formatter: %a")
            else:
                x = float(_jfloat_str(val, True)) if isinstance(val, JFloat) else float(val)
                negative, x = math.copysign(1.0, x) < 0, abs(x)
                places = 6 if prec is None else prec
                if x != x:
                    txt = "NaN"
                elif x == math.inf:
                    txt = _format_number("Infinity", negative, flags, width)
                else:
                    if lc == "f":
                        body = _fixed(x, places)
                    elif lc == "e":
                        body = _scientific(x, places)
                    else:
                        places = places or 1
                        rounded = float(_scientific(x, places - 1)) if x else 0.0
                        if x == 0 or 1e-4 <= rounded < 10.0 ** places:
                            power = math.floor(math.log10(rounded)) if rounded else 0
                            if rounded and 10.0 ** (power + 1) <= rounded:
                                power += 1
                            body = _fixed(x, max(0, places - power - 1))
                        else:
                            body = _scientific(x, places - 1)
                    txt = _format_number(body, negative, flags, width)
        if prec is not None and lc in "bhs":
            txt = txt[:prec]
        if conv.isupper():
            txt = txt.upper()
        out.append(txt.ljust(width) if "-" in flags else txt.rjust(width))


def _jstr_get_bytes(s: str, charset: Any = "UTF-8") -> JArray:
    cs = _charset_name(charset)
    if cs == "utf-16":   # in Java: big-endian, with a mark
        data = b"\xfe\xff" + s.encode("utf-16-be", errors="replace") if s else b""
    else:
        data = s.encode(cs, errors="replace")
    return JArray([_i8(b) for b in data], "byte")


def _jstr_from_bytes(arr: Any, offset: int | str | None = None, length: int | None = None, charset: Any = "UTF-8") -> str:
    if isinstance(offset, str) or (offset is not None and not isinstance(offset, int)):
        charset = offset
        offset = None
    cs = _charset_name(charset)
    raw = bytes((int(b) & 0xFF) for b in arr)
    if offset is not None and length is not None:
        raw = raw[_i32(offset):_i32(offset) + _i32(length)]
    if cs == "utf-16" and raw[:2] not in (b"\xfe\xff", b"\xff\xfe"):
        cs = "utf-16-be"
    return raw.decode(cs, errors="replace")


def _jstr_from_chars(arr: Any, offset: int | None = None, count: int | None = None) -> str:
    if offset is not None and count is not None:
        arr = arr[_i32(offset):_i32(offset) + _i32(count)]
    return "".join(_chr(c) for c in arr)


def _charset_name(cs: Any) -> str:
    if cs is None:
        return "utf-8"
    name = str(cs).upper()
    if name in ("UTF-8", "UTF_8", "UTF8"):
        return "utf-8"
    if name in ("US-ASCII", "ASCII", "US_ASCII"):
        return "ascii"
    if name in ("ISO-8859-1", "ISO_8859_1", "LATIN1"):
        return "latin-1"
    if name in ("UTF-16", "UTF_16"):
        return "utf-16"
    if name in ("UTF-16BE", "UTF_16BE"):
        return "utf-16-be"
    if name in ("UTF-16LE", "UTF_16LE"):
        return "utf-16-le"
    if re.fullmatch(r"(UTF|ISO|WINDOWS|CP|IBM|X|KOI8|GB|EUC|BIG5|SHIFT)[-_\w]*|CESU-8", name):
        _trap(f"java.nio.charset.Charset#{name}")
    raise JUnsupportedEncodingException(str(cs))


# ---- StringBuilder ------------------------------------------------------------------------

class JStringBuilder(JObject):
    def __init__(self, initial: Any = ""):
        if initial is None:
            raise JNullPointerException()
        self._parts: list[str] = [] if isinstance(initial, int) else [_jstr(initial)]

    def _flat(self) -> str:
        parts = self._parts
        if len(parts) != 1:
            self._parts = parts = ["".join(parts)]
        return parts[0]

    def _units(self) -> str:
        """The text with one Python character for each Java ``char``."""
        s = self._flat()
        if s.isascii() or all(c < "\U00010000" for c in s):
            return s
        return "".join(map(chr, memoryview(_u16_units(s)).cast("H")))

    def _index(self, i: int, n: int) -> int:
        if i < 0 or i >= n:
            raise JStringIndexOutOfBoundsException(f"index {i},length {n}")
        return i

    def append(self, x: Any, start: int | None = None, end: int | None = None) -> JStringBuilder:
        if isinstance(x, JArray):
            text = "".join(_chr(c) for c in x)
            if start is not None and end is not None:   # append(char[], offset, length)
                text = text[start:start + end]
        else:
            text = _jstr(x)
            if start is not None and end is not None:
                if start < 0 or start > end or end > len(text):
                    raise JIndexOutOfBoundsException(f"start {start}, end {end}, length {len(text)}")
                text = text[start:end]
        self._parts.append(text)
        return self

    def appendCodePoint(self, cp: int) -> JStringBuilder:
        self._parts.append(chr(cp))
        return self

    def insert(self, offset: int, x: Any) -> JStringBuilder:
        s = self._units()
        if offset < 0 or offset > len(s):
            raise JStringIndexOutOfBoundsException(f"offset {offset}, length {len(s)}")
        text = "".join(_chr(c) for c in x) if isinstance(x, JArray) else _jstr(x)
        self._parts = [s[:offset], text, s[offset:]]
        return self

    def deleteCharAt(self, index: int) -> JStringBuilder:
        s = self._units()
        i = self._index(index, len(s))
        self._parts = [s[:i] + s[i + 1:]]
        return self

    def _range(self, start: int, end: int, n: int) -> int:
        end = min(end, n)
        if start < 0 or start > end:
            raise JStringIndexOutOfBoundsException(f"start {start}, end {end}, length {n}")
        return end

    def delete(self, start: int, end: int) -> JStringBuilder:
        s = self._units()
        end = self._range(start, end, len(s))
        self._parts = [s[:start] + s[end:]]
        return self

    def replace(self, start: int, end: int, repl: str) -> JStringBuilder:
        s = self._units()
        end = self._range(start, end, len(s))
        self._parts = [s[:start] + repl + s[end:]]
        return self

    def reverse(self) -> JStringBuilder:
        self._parts = [_pairs(self._flat())[::-1]]
        return self

    def setLength(self, new_len: int) -> None:
        if new_len < 0:
            raise JStringIndexOutOfBoundsException(f"String index out of range: {new_len}")
        self._parts = [self._units()[:new_len].ljust(new_len, "\0")]

    def setCharAt(self, index: int, ch: int | str) -> None:
        s = self._units()
        i = self._index(index, len(s))
        self._parts = [s[:i] + _chr(ch) + s[i + 1:]]

    def charAt(self, index: int) -> int:
        s = self._units()
        return ord(s[self._index(index, len(s))])

    def length(self) -> int:
        return len(self._units())

    def isEmpty(self) -> bool:
        return not self._flat()

    def capacity(self) -> int:
        return _trap("java.lang.StringBuilder#capacity")

    def ensureCapacity(self, n: int) -> None:
        pass

    def substring(self, start: int, end: int | None = None) -> str:
        return _jstr_substring(self._flat(), start, end)

    def subSequence(self, start: int, end: int) -> str:
        return _jstr_substring(self._flat(), start, end)

    def indexOf(self, needle: str, start: int = 0) -> int:
        return _jstr_index_of(self._flat(), needle, start)

    def lastIndexOf(self, needle: str, start: int | None = None) -> int:
        return _jstr_last_index_of(self._flat(), needle, start)

    def compareTo(self, other: JStringBuilder) -> int:
        return _jstr_cmp(self._flat(), other._flat())

    def toString(self) -> str:
        return _pairs(self._flat())


# ---- Collections --------------------------------------------------------------------------

class _Collection(JObject):
    """What every collection of the runtime can do, given ``__iter__``, ``__len__`` and ``add_val``."""

    def size(self) -> int:
        return len(self)

    def isEmpty(self) -> bool:
        return len(self) == 0

    def __bool__(self) -> bool:
        return True

    def contains(self, val: Any) -> bool:
        return any(_jeq(val, item) for item in self)

    def containsAll(self, other: Any) -> bool:
        return all(self.contains(x) for x in other)

    def addAll(self, other: Any, items: Any = None) -> bool:
        changed = False
        for x in list(other):
            changed = self.add_val(x) or changed
        return changed

    def removeIf(self, pred: Any) -> bool:
        pred = _fn(pred)
        gone = [x for x in self if pred(x)]
        return self._drop(gone)

    def removeAll(self, other: Any) -> bool:
        return self._drop([x for x in self if other.contains(x)])

    def retainAll(self, other: Any) -> bool:
        return self._drop([x for x in self if not other.contains(x)])

    def _drop(self, gone: list[Any]) -> bool:
        for x in gone:
            self.remove_val(x)
        return bool(gone)

    def forEach(self, fn: Any) -> None:
        fn = _fn(fn)
        for x in self:
            fn(x)

    def toArray(self, arr: Any = None) -> JArray:
        return JArray(list(self))

    def stream(self) -> JStream:
        return JStream(self)

    def iterator(self) -> JIterator:
        return JIterator(self)

    def toString(self) -> str:
        return "[" + ", ".join("(this Collection)" if x is self else _jstr(x) for x in self) + "]"


class JIterator(JObject):
    """An iterator over the elements a collection has now; ``remove`` takes the last one out again."""

    def __init__(self, owner: Any):
        self._owner, self._items, self._pos = owner, list(owner), 0
        self._size, self._last = len(owner), False

    def hasNext(self) -> bool:
        return self._pos < len(self._items)

    def next(self) -> Any:
        if len(self._owner) != self._size:
            raise JConcurrentModificationException()
        if self._pos >= len(self._items):
            raise JNoSuchElementException()
        self._pos += 1
        self._last = True
        return self._items[self._pos - 1]

    def remove(self) -> None:
        if not self._last:
            raise JIllegalStateException()
        self._last = False
        self._owner.remove_val(self._items[self._pos - 1])
        self._size = len(self._owner)

    def __iter__(self):
        while self.hasNext():
            yield self.next()


class JListIterator(JObject):
    def __init__(self, owner: Any, pos: int = 0):
        self._owner, self._pos, self._last, self._size = owner, pos, -1, len(owner)

    def _check(self) -> None:
        if len(self._owner) != self._size:
            raise JConcurrentModificationException()

    def hasNext(self) -> bool:
        return self._pos != len(self._owner)

    def hasPrevious(self) -> bool:
        return self._pos != 0

    def nextIndex(self) -> int:
        return self._pos

    def previousIndex(self) -> int:
        return self._pos - 1

    def next(self) -> Any:
        self._check()
        if self._pos >= len(self._owner):
            raise JNoSuchElementException()
        self._last = self._pos
        self._pos += 1
        return list.__getitem__(self._owner, self._last)

    def previous(self) -> Any:
        self._check()
        if self._pos <= 0:
            raise JNoSuchElementException()
        self._pos -= 1
        self._last = self._pos
        return list.__getitem__(self._owner, self._last)

    def remove(self) -> None:
        if self._last < 0:
            raise JIllegalStateException()
        self._check()
        self._owner.remove_at(self._last)
        self._pos, self._last, self._size = self._last, -1, len(self._owner)

    def set(self, x: Any) -> None:
        if self._last < 0:
            raise JIllegalStateException()
        self._owner.set(self._last, x)

    def add(self, x: Any) -> None:
        self._check()
        self._owner.add_at(self._pos, x)
        self._pos, self._last, self._size = self._pos + 1, -1, len(self._owner)

    def __iter__(self):
        while self.hasNext():
            yield self.next()


class JList(_Collection, list):
    def __init__(self, items: Any = ()):
        if isinstance(items, int):
            if items < 0:
                raise JIllegalArgumentException(f"Illegal Capacity: {items}")
            items = ()
        list.__init__(self, items)

    __hash__ = JObject.__hash__

    def __eq__(self, other: Any) -> bool:
        return self is other or self.equals(other)

    def __iter__(self):
        # Java notices a change when it asks for the next element, unless the list now ends right here
        n, i = len(self), 0
        for x in list.__iter__(self):
            if len(self) != n:
                raise JConcurrentModificationException()
            yield x
            i += 1
        if len(self) != i:
            raise JConcurrentModificationException()

    def _bad(self, i: int) -> JIndexOutOfBoundsException:
        return JIndexOutOfBoundsException(f"Index {i} out of bounds for length {len(self)}")

    def add(self, a: Any, *b: Any) -> Any:
        return self.add_at(a, b[0]) if b else self.add_val(a)

    def add_val(self, x: Any) -> bool:
        list.append(self, x)
        return True

    def add_at(self, idx: int, x: Any) -> None:
        if idx < 0 or idx > len(self):
            raise JIndexOutOfBoundsException(f"Index: {idx}, Size: {len(self)}")
        list.insert(self, idx, x)

    def addAll(self, other: Any, items: Any = None) -> bool:
        if items is not None:
            if other < 0 or other > len(self):
                raise JIndexOutOfBoundsException(f"Index: {other}, Size: {len(self)}")
            new = list(items)
            list.__setitem__(self, slice(other, other), new)
            return bool(new)
        new = list(other)
        list.extend(self, new)
        return bool(new)

    def get(self, idx: int) -> Any:
        if idx < 0 or idx >= len(self):
            raise self._bad(idx)
        return list.__getitem__(self, idx)

    def set(self, idx: int, val: Any) -> Any:
        if idx < 0 or idx >= len(self):
            raise self._bad(idx)
        old = list.__getitem__(self, idx)
        list.__setitem__(self, idx, val)
        return old

    def remove_at(self, idx: int) -> Any:
        if idx < 0 or idx >= len(self):
            raise self._bad(idx)
        return list.pop(self, idx)

    def remove_val(self, val: Any) -> bool:
        i = self.indexOf(val)
        if i >= 0:
            list.pop(self, i)
        return i >= 0

    def _drop(self, gone: list[Any]) -> bool:
        if gone:
            left = {id(x): x for x in gone}
            list.__setitem__(self, slice(None), [x for x in list.__iter__(self) if id(x) not in left])
        return bool(gone)

    def contains(self, val: Any) -> bool:
        return self.indexOf(val) >= 0

    def indexOf(self, val: Any) -> int:
        for i, item in enumerate(list.__iter__(self)):
            if _jeq(val, item):
                return i
        return -1

    def lastIndexOf(self, val: Any) -> int:
        for i in range(len(self) - 1, -1, -1):
            if _jeq(val, list.__getitem__(self, i)):
                return i
        return -1

    def sort(self, cmp: Any = None) -> None:
        _sort(self, cmp)

    def replaceAll(self, fn: Any) -> None:
        fn = _fn(fn)
        for i in range(len(self)):
            list.__setitem__(self, i, fn(list.__getitem__(self, i)))

    def subList(self, lo: int, hi: int) -> JList:
        if lo < 0:
            raise JIndexOutOfBoundsException(f"fromIndex = {lo}")
        if hi > len(self):
            raise JIndexOutOfBoundsException(f"toIndex = {hi}")
        if lo > hi:
            raise JIllegalArgumentException(f"fromIndex({lo}) > toIndex({hi})")
        return JSubList(self, lo, hi)

    def iterator(self) -> JListIterator:
        return JListIterator(self)

    def listIterator(self, pos: int = 0) -> JListIterator:
        return JListIterator(self, pos)

    def equals(self, other: Any) -> bool:
        if other is self:
            return True
        if not isinstance(other, JList) or len(self) != len(other):
            return False
        return all(_jeq(a, b) for a, b in zip(list.__iter__(self), list.__iter__(other)))

    def hashCode(self) -> int:
        h = 1
        for x in list.__iter__(self):
            h = (31 * h + _jhash(x)) & 0xFFFFFFFF
        return _i32(h)

    def clone(self) -> JList:
        return type(self)(list(list.__iter__(self)))

    def trimToSize(self) -> None:
        pass

    def ensureCapacity(self, n: int) -> None:
        pass

    # ends of the list, for LinkedList, ArrayDeque and Stack

    def _end(self, i: int) -> Any:
        if not len(self):
            raise JNoSuchElementException()
        return list.__getitem__(self, i)

    def getFirst(self) -> Any:
        return self._end(0)

    def getLast(self) -> Any:
        return self._end(-1)

    def element(self) -> Any:
        return self._end(0)

    def firstElement(self) -> Any:
        return self._end(0)

    def lastElement(self) -> Any:
        return self._end(-1)

    def removeFirst(self) -> Any:
        self._end(0)
        return list.pop(self, 0)

    def removeLast(self) -> Any:
        self._end(-1)
        return list.pop(self)

    def addFirst(self, x: Any) -> None:
        self.add_at(0, x)

    def addLast(self, x: Any) -> None:
        self.add_val(x)

    def offer(self, x: Any) -> bool:
        return self.add_val(x)

    def offerLast(self, x: Any) -> bool:
        return self.add_val(x)

    def offerFirst(self, x: Any) -> bool:
        self.add_at(0, x)
        return True

    def poll(self) -> Any:
        return list.pop(self, 0) if len(self) else None

    def pollFirst(self) -> Any:
        return list.pop(self, 0) if len(self) else None

    def pollLast(self) -> Any:
        return list.pop(self) if len(self) else None

    def peekFirst(self) -> Any:
        return list.__getitem__(self, 0) if len(self) else None

    def peekLast(self) -> Any:
        return list.__getitem__(self, -1) if len(self) else None

    def peek(self) -> Any:
        return self.peekFirst()

    def push(self, x: Any) -> Any:
        self.add_at(0, x)
        return x

    def pop(self) -> Any:
        return self.removeFirst()

    def descendingIterator(self) -> JIterator:
        return JIterator(JList(list(list.__iter__(self))[::-1]))


def _sort(items: list[Any], cmp: Any = None) -> None:
    """Stable sort of a list or a part of an array in place."""
    values = list(list.__iter__(items))
    if cmp is None:
        kinds = {type(x) for x in values}
        if kinds <= {int} or kinds == {JChar} or kinds == {JLongBox} or kinds == {str} and all(x.isascii() for x in values):
            values.sort()
        else:
            values.sort(key=_key(None))
    else:
        values.sort(key=_key(cmp))
    list.__setitem__(items, slice(None), values)


def _write_through(name: str) -> Any:
    method = getattr(JList, name)

    def call(self: JSubList, *args: Any) -> Any:
        old = len(self)
        result = method(self, *args)
        self._sync(old)
        return result
    return call


class JSubList(JList):
    """A view: what is written through it reaches the list it is a part of."""

    def __init__(self, owner: JList, lo: int, hi: int):
        list.__init__(self, list.__getitem__(owner, slice(lo, hi)))
        self._owner, self._lo = owner, lo
        self._sizes = len(owner)

    def _sync(self, old: int) -> None:
        if len(self._owner) != self._sizes:
            raise JConcurrentModificationException()
        new = list(list.__iter__(self))
        owner = self._owner
        before = len(owner)
        list.__setitem__(owner, slice(self._lo, self._lo + old), new)
        if isinstance(owner, JSubList):
            owner._sync(before)
        self._sizes = len(owner)

    def clone(self) -> JList:
        return JList(self)

    add_val = _write_through("add_val")
    add_at = _write_through("add_at")
    addAll = _write_through("addAll")
    set = _write_through("set")
    remove_at = _write_through("remove_at")
    remove_val = _write_through("remove_val")
    _drop = _write_through("_drop")
    sort = _write_through("sort")
    replaceAll = _write_through("replaceAll")
    clear = _write_through("clear")
    removeFirst = _write_through("removeFirst")
    removeLast = _write_through("removeLast")


class JStack(JList):
    def push(self, x: Any) -> Any:
        list.append(self, x)
        return x

    def pop(self) -> Any:
        if not len(self):
            raise JEmptyStackException()
        return list.pop(self)

    def peek(self) -> Any:
        if not len(self):
            raise JEmptyStackException()
        return list.__getitem__(self, -1)

    def empty(self) -> bool:
        return not len(self)

    def search(self, x: Any) -> int:
        i = self.lastIndexOf(x)
        return len(self) - i if i >= 0 else -1

    def _bad(self, i: int) -> JIndexOutOfBoundsException:
        return JArrayIndexOutOfBoundsException(f"Array index out of range: {i}" if i >= 0 else f"Index {i} out of bounds for length {len(self)}")


class JLinkedList(JList):
    def _bad(self, i: int) -> JIndexOutOfBoundsException:
        return JIndexOutOfBoundsException(f"Index: {i}, Size: {len(self)}")


class JImmutableList(JList):
    """``List.of`` and ``Collections.unmodifiableList`` of a list that nobody else changes."""

    def _refuse(self, *_a: Any) -> Any:
        raise JUnsupportedOperationException()

    def iterator(self) -> JListIterator:
        made = JListIterator(self)
        made.remove = self._refuse
        return made

    add_val = add_at = addAll = set = remove_at = remove_val = removeIf = removeAll = retainAll = sort = _refuse
    replaceAll = clear = push = pop = removeFirst = removeLast = addFirst = addLast = _refuse


def _list_of(items: Any) -> JImmutableList:
    made = JImmutableList(items)
    if any(x is None for x in list.__iter__(made)):
        raise JNullPointerException()
    return made


def _forward(name: str) -> Any:
    return lambda self, *args: getattr(self._owner, name)(*args)


class JListView(JImmutableList):
    """``Collections.unmodifiableList``: refuses changes, but shows those made to the list below it."""

    def __init__(self, owner: JList):
        list.__init__(self)
        self._owner = owner

    get = _forward("get")
    size = _forward("size")
    isEmpty = _forward("isEmpty")
    contains = _forward("contains")
    indexOf = _forward("indexOf")
    lastIndexOf = _forward("lastIndexOf")
    toString = _forward("toString")
    equals = _forward("equals")
    hashCode = _forward("hashCode")
    stream = _forward("stream")
    forEach = _forward("forEach")
    toArray = _forward("toArray")
    containsAll = _forward("containsAll")
    subList = _forward("subList")
    __iter__ = _forward("__iter__")
    __len__ = _forward("__len__")
    __hash__ = JObject.__hash__


class JDeque(JList):
    """``ArrayDeque``: no null elements, and compared by identity."""

    def add_val(self, x: Any) -> bool:
        if x is None:
            raise JNullPointerException()
        list.append(self, x)
        return True

    def equals(self, other: Any) -> bool:
        return self is other

    def hashCode(self) -> int:
        return JObject.hashCode(self)


class JPriorityQueue(_Collection):
    """The binary heap of ``java.util.PriorityQueue``, so that printing and iterating give the same order."""

    def __init__(self, first: Any = None, cmp: Any = None):
        self._q: list[Any] = []
        if isinstance(first, int):
            first = None
        elif first is not None and isinstance(first, _Collection):
            if isinstance(first, JPriorityQueue):
                self._cmp, self._q = first._cmp, list(first._q)
            else:
                self._cmp, self._q = _jcmp, list(first)
                for i in range(len(self._q) // 2 - 1, -1, -1):
                    self._down(i, self._q[i])
            return
        order = first if first is not None else cmp
        self._cmp = _jcmp if order is None else _fn(order)

    def __len__(self) -> int:
        return len(self._q)

    def __iter__(self):
        n = len(self._q)
        for i in range(n):
            if len(self._q) != n:
                raise JConcurrentModificationException()
            yield self._q[i]

    def _up(self, k: int, x: Any) -> None:
        q, cmp = self._q, self._cmp
        while k > 0:
            parent = (k - 1) >> 1
            if cmp(x, q[parent]) >= 0:
                break
            q[k] = q[parent]
            k = parent
        q[k] = x

    def _down(self, k: int, x: Any) -> None:
        q, cmp = self._q, self._cmp
        n = len(q)
        half = n >> 1
        while k < half:
            child = 2 * k + 1
            if child + 1 < n and cmp(q[child], q[child + 1]) > 0:
                child += 1
            if cmp(x, q[child]) <= 0:
                break
            q[k] = q[child]
            k = child
        q[k] = x

    def add_val(self, x: Any) -> bool:
        if x is None:
            raise JNullPointerException()
        if not self._q:
            self._cmp(x, x)
        self._q.append(x)
        self._up(len(self._q) - 1, x)
        return True

    add = offer = add_val

    def peek(self) -> Any:
        return self._q[0] if self._q else None

    def element(self) -> Any:
        if not self._q:
            raise JNoSuchElementException()
        return self._q[0]

    def poll(self) -> Any:
        q = self._q
        if not q:
            return None
        top, last = q[0], q.pop()
        if q:
            self._down(0, last)
        return top

    def removeFirst(self) -> Any:
        self.element()
        return self.poll()

    def remove_val(self, x: Any) -> bool:
        q = self._q
        for i, item in enumerate(q):
            if _jeq(x, item):
                moved = q.pop()
                if i < len(q):
                    self._down(i, moved)
                    if q[i] is moved:
                        self._up(i, moved)
                return True
        return False

    def _drop(self, gone: list[Any]) -> bool:
        if gone:
            left = {id(x) for x in gone}
            self._q = [x for x in self._q if id(x) not in left]
            for i in range(len(self._q) // 2 - 1, -1, -1):
                self._down(i, self._q[i])
        return bool(gone)

    def clear(self) -> None:
        self._q.clear()


class JComparator(JObject):
    """Composable ``java.util.Comparator`` callable compatible with ``functools.cmp_to_key``."""

    def __init__(self, cmp_fn: Callable[[Any, Any], int]):
        self._cmp = _fn(cmp_fn)

    def __call__(self, a: Any, b: Any) -> int:
        return self._cmp(a, b)

    def compare(self, a: Any, b: Any) -> int:
        return self._cmp(a, b)

    def thenComparing(self, other: Any, cmp: Any = None) -> JComparator:
        first, fn = self._cmp, _fn(other)
        if cmp is not None or not _takes_two(fn):
            fn = JComparator.comparing(fn, cmp)
        return JComparator(lambda a, b: first(a, b) or fn(a, b))

    def thenComparingInt(self, key_fn: Any) -> JComparator:
        return self.thenComparing(JComparator.comparing(key_fn))

    thenComparingLong = thenComparingDouble = thenComparingInt

    def reversed(self) -> JComparator:
        first = self._cmp
        return JComparator(lambda a, b: first(b, a))

    @staticmethod
    def comparing(key_fn: Any, cmp_fn: Any = None) -> JComparator:
        key, cmp = _fn(key_fn), _jcmp if cmp_fn is None else _fn(cmp_fn)
        return JComparator(lambda a, b: cmp(key(a), key(b)))

    comparingInt = comparingLong = comparingDouble = comparing

    @staticmethod
    def naturalOrder() -> JComparator:
        return JComparator(_jcmp)

    @staticmethod
    def reverseOrder(cmp: Any = None) -> JComparator:
        order = _jcmp if cmp is None else _fn(cmp)
        return JComparator(lambda a, b: order(b, a))

    @staticmethod
    def nullsFirst(cmp: Any) -> JComparator:
        order = _jcmp if cmp is None else _fn(cmp)
        return JComparator(lambda a, b: (0 if b is None else -1) if a is None else 1 if b is None else order(a, b))

    @staticmethod
    def nullsLast(cmp: Any) -> JComparator:
        order = _jcmp if cmp is None else _fn(cmp)
        return JComparator(lambda a, b: (0 if b is None else 1) if a is None else -1 if b is None else order(a, b))


def _takes_two(fn: Any) -> bool:
    if isinstance(fn, JComparator) or getattr(fn, "__name__", "").startswith("compare"):
        return True
    code = getattr(getattr(fn, "__func__", fn), "__code__", None)
    if code is None:
        return _trap("java.util.Comparator#thenComparing of a function whose parameters are not known")
    return code.co_argcount - (hasattr(fn, "__self__")) == 2 and not code.co_flags & 4


class JMapEntry(JObject):
    def __init__(self, key: Any, value: Any, owner: Any = None):
        self._key = key
        self._value = value
        self._owner = owner

    def getKey(self) -> Any:
        return self._key

    def getValue(self) -> Any:
        if self._owner is not None and self._owner.containsKey(self._key):
            self._value = self._owner.get(self._key)
        return self._value

    def setValue(self, v: Any) -> Any:
        old = self.getValue()
        self._value = v
        if self._owner is not None:
            self._owner.put(self._key, v)
        return old

    def equals(self, other: Any) -> bool:
        return isinstance(other, JMapEntry) and _jeq(self._key, other._key) and _jeq(self.getValue(), other.getValue())

    def hashCode(self) -> int:
        return _i32(_jhash(self._key) ^ _jhash(self.getValue()))

    def toString(self) -> str:
        return f"{_jstr(self._key)}={_jstr(self.getValue())}"

    @staticmethod
    def comparingByKey(cmp: Any = None) -> JComparator:
        return JComparator.comparing(lambda e: e.getKey(), cmp)

    @staticmethod
    def comparingByValue(cmp: Any = None) -> JComparator:
        return JComparator.comparing(lambda e: e.getValue(), cmp)


class JFixedEntry(JMapEntry):
    """``Map.entry`` and the entries that a TreeMap hands out."""

    def setValue(self, v: Any) -> Any:
        raise JUnsupportedOperationException()


def _table_size(n: int) -> int:
    return 1 if n <= 1 else 1 << (n - 1).bit_length()


class JMap(JObject):
    """``HashMap``: iterates in the order of the buckets that Java's table would have at this size."""

    def __init__(self, other: Any = None, load: Any = None):
        self._data: dict[Any, Any] = {}
        self._order: list[Any] | None = None
        self._heads: dict[Any, int] = {}   # keys that went to the front of their bucket, the latest lowest
        self._cap = 0
        self._first = 16
        if load is not None and load != 0.75:
            _trap("java.util.HashMap with a load factor other than 0.75")
        if isinstance(other, int):
            if other < 0:
                raise JIllegalArgumentException(f"Illegal initial capacity: {other}")
            self._first = _table_size(other)
        elif other is not None:
            self.putAll(other)

    def __len__(self) -> int:
        return len(self._data)

    def __bool__(self) -> bool:
        return True

    def _grew(self) -> None:
        self._order = None
        cap = self._cap or self._first
        while len(self._data) > cap * 0.75:
            cap *= 2
        self._cap = cap

    def _keys(self) -> list[Any]:
        order = self._order
        if order is None:
            order = list(self._data)
            if self._heads:
                order.sort(key=lambda k: self._heads.get(k, 0))
            mask = self._cap - 1
            if mask > 0:
                def bucket(k: Any) -> int:
                    h = _jhash(k) & 0xFFFFFFFF
                    return (h ^ (h >> 16)) & mask
                order.sort(key=bucket)
            self._order = order
        return order

    def _add(self, k: Any, v: Any) -> None:
        """A new key of ``merge`` or ``compute``: HashMap puts it first in its bucket, and grows one key later than ``put``."""
        if isinstance(self, (JLinkedMap, JTreeMap)):
            self.put(k, v)
            return
        if not self._cap:
            self._cap = self._first
        elif len(self._data) > self._cap * 0.75:
            self._cap *= 2
        self._data[k] = v
        self._heads[k] = self._heads[next(reversed(self._heads))] - 1 if self._heads else -1
        self._order = None

    def _iter(self) -> Any:
        keys = self._keys()
        n, last = len(keys), len(keys) - 1
        for i, k in enumerate(keys):
            yield k
            if len(self._data) != n and i != last:
                raise JConcurrentModificationException()

    def put(self, k: Any, v: Any) -> Any:
        data = self._data
        if k in data:
            old = data[k]
            data[k] = v
            return old
        data[k] = v
        self._grew()
        return None

    def putIfAbsent(self, k: Any, v: Any) -> Any:
        old = self.get(k)
        if old is None:
            self.put(k, v)
        return old

    def putAll(self, other: Any) -> None:
        n = len(other)
        if n and type(self) is JMap:
            if self._cap == 0:
                self._first = max(self._first if self._first != 16 else 1, _table_size(int(n / 0.75 + 1.0)))
            while n > self._cap * 0.75 and self._cap:
                self._cap *= 2
        for k in list(other._iter()):
            self.put(k, other.get(k))

    def get(self, k: Any) -> Any:
        return self._data.get(k)

    def getOrDefault(self, k: Any, default: Any) -> Any:
        return self.get(k) if self.containsKey(k) else default

    def containsKey(self, k: Any) -> bool:
        return k in self._data

    def containsValue(self, v: Any) -> bool:
        return any(_jeq(v, self.get(k)) for k in self._keys())

    def remove(self, k: Any, *v: Any) -> Any:
        if v:
            if not self.containsKey(k) or not _jeq(self.get(k), v[0]):
                return False
            self.remove(k)
            return True
        if k not in self._data:
            return None
        self._order = None
        self._heads.pop(k, None)
        return self._data.pop(k)

    def replace(self, k: Any, *v: Any) -> Any:
        if len(v) == 2:
            if not self.containsKey(k) or not _jeq(self.get(k), v[0]):
                return False
            self.put(k, v[1])
            return True
        return self.put(k, v[0]) if self.containsKey(k) else None

    def clear(self) -> None:
        self._data.clear()
        self._heads.clear()
        self._order = None

    def size(self) -> int:
        return len(self)

    def isEmpty(self) -> bool:
        return len(self) == 0

    def keySet(self) -> JSet:
        return JMapView(self, lambda k: k, self.containsKey)

    navigableKeySet = keySet

    def values(self) -> Any:
        return JMapView(self, self.get, self.containsValue, False)

    def entrySet(self) -> JSet:
        return JMapView(self, lambda k: JMapEntry(k, self.get(k), self),
                        lambda e: isinstance(e, JMapEntry) and self.containsKey(e._key) and _jeq(self.get(e._key), e.getValue()))

    def _changed(self, n: int) -> None:
        if len(self) != n:
            raise JConcurrentModificationException()

    def computeIfAbsent(self, k: Any, fn: Any) -> Any:
        old = self.get(k)
        if old is not None:
            return old
        n = len(self)
        val = _fn(fn)(k)
        self._changed(n)
        if val is not None:
            if self.containsKey(k):
                self.put(k, val)
            else:
                self._add(k, val)
        return val

    def computeIfPresent(self, k: Any, fn: Any) -> Any:
        old = self.get(k)
        return None if old is None else self._store(k, fn, k, old)

    def compute(self, k: Any, fn: Any) -> Any:
        return self._store(k, fn, k, self.get(k))

    def merge(self, k: Any, v: Any, fn: Any) -> Any:
        if v is None or fn is None:
            raise JNullPointerException()
        old = self.get(k)
        if old is None:
            if self.containsKey(k):
                self.put(k, v)
            else:
                self._add(k, v)
            return v
        return self._store(k, fn, old, v)

    def _store(self, k: Any, fn: Any, *args: Any) -> Any:
        n = len(self)
        new = _fn(fn)(*args)
        self._changed(n)
        if new is None:
            self.remove(k)
        elif self.containsKey(k):
            self.put(k, new)
        else:
            self._add(k, new)
        return new

    def forEach(self, fn: Any) -> None:
        fn = _fn(fn)
        for k in self._iter():
            fn(k, self.get(k))

    def replaceAll(self, fn: Any) -> None:
        fn = _fn(fn)
        for k in list(self._keys()):
            self.put(k, fn(k, self.get(k)))

    def equals(self, other: Any) -> bool:
        if self is other:
            return True
        if not isinstance(other, JMap) or len(self) != len(other):
            return False
        return all(other.containsKey(k) and _jeq(self.get(k), other.get(k)) for k in self._keys())

    def hashCode(self) -> int:
        return _i32(sum(_jhash(k) ^ _jhash(self.get(k)) for k in self._keys()))

    def clone(self) -> JMap:
        return type(self)(self)

    def toString(self) -> str:
        def show(x: Any) -> str:
            return "(this Map)" if x is self else _jstr(x)
        return "{" + ", ".join(f"{show(k)}={show(self.get(k))}" for k in self._keys()) + "}"


class JLinkedMap(JMap):
    """``LinkedHashMap``; with ``access`` the entry used last goes to the end."""

    def __init__(self, other: Any = None, load: Any = None, access: bool = False):
        self._access = access
        super().__init__(other)

    def _grew(self) -> None:
        eldest = getattr(self, "removeEldestEntry", None)
        if eldest is not None:
            k = next(iter(self._data))
            if eldest(JMapEntry(k, self._data[k], self)):
                self._data.pop(k, None)

    def _keys(self) -> list[Any]:
        return list(self._data)

    def _touch(self, k: Any) -> None:
        if self._access and k in self._data:
            self._data[k] = self._data.pop(k)

    def get(self, k: Any) -> Any:
        if self._access:
            self._touch(k)
        return self._data.get(k)

    def put(self, k: Any, v: Any) -> Any:
        old = JMap.put(self, k, v)
        if self._access:
            self._touch(k)
        return old

    def forEach(self, fn: Any) -> None:
        fn = _fn(fn)
        for k in self._iter():
            fn(k, self._data[k])

    def toString(self) -> str:
        return "{" + ", ".join(f"{_jstr(k)}={_jstr(v)}" for k, v in self._data.items()) + "}"


class JImmutableMap(JLinkedMap):
    """``Map.of`` and the read-only views of ``Collections``. Java's own order for ``Map.of`` changes from run to run."""

    def __init__(self, items: Any = (), view: Any = None):
        super().__init__()
        self._data = dict(items) if view is None else view._data
        self._view = view

    def _keys(self) -> list[Any]:
        return list(self._data) if self._view is None else self._view._keys()

    def get(self, k: Any) -> Any:
        return self._data.get(k) if self._view is None else self._view.get(k)

    def containsKey(self, k: Any) -> bool:
        return k in self._data if self._view is None else self._view.containsKey(k)

    def __len__(self) -> int:
        return len(self._data) if self._view is None else len(self._view)

    def toString(self) -> str:
        return JMap.toString(self) if self._view is None else self._view.toString()

    def forEach(self, fn: Any) -> None:
        JMap.forEach(self, fn)

    def _refuse(self, *_a: Any) -> Any:
        raise JUnsupportedOperationException()

    put = putIfAbsent = putAll = remove = clear = replace = replaceAll = _refuse
    computeIfAbsent = computeIfPresent = compute = merge = _refuse


def _map_of(*kv: Any) -> JImmutableMap:
    data: dict[Any, Any] = {}
    for k, v in zip(kv[::2], kv[1::2]):
        if k is None or v is None:
            raise JNullPointerException()
        if k in data:
            raise JIllegalArgumentException(f"duplicate key: {_jstr(k)}")
        data[k] = v
    return JImmutableMap(data)


class JTreeMap(JMap):
    """Sorted parallel lists, searched with the map's own comparator (which also decides what an equal key is)."""

    def __init__(self, other: Any = None):
        self._ks: list[Any] = []
        self._vs: list[Any] = []
        self._cmp = _jcmp
        self._user: Any = None
        self._frozen = False
        if isinstance(other, JTreeMap):
            self._ks, self._vs, self._cmp, self._user = list(other._ks), list(other._vs), other._cmp, other._user
        elif isinstance(other, JMap):
            self.putAll(other)
        elif other is not None:
            self._cmp, self._user = _fn(other), other

    def __len__(self) -> int:
        return len(self._ks)

    def comparator(self) -> Any:
        return self._user

    def _find(self, k: Any) -> tuple[int, bool]:
        """Where ``k`` is, or where it belongs."""
        ks = self._ks
        if self._cmp is _jcmp and type(k) is int and (not ks or type(ks[0]) is int):
            i = bisect.bisect_left(ks, k)
            return i, i < len(ks) and ks[i] == k
        if k is None and self._cmp is _jcmp:
            raise JNullPointerException()
        lo, hi, cmp = 0, len(ks), self._cmp
        if not hi:
            return 0, False
        while lo < hi:
            mid = (lo + hi) >> 1
            c = cmp(k, ks[mid])
            if c == 0:
                return mid, True
            if c < 0:
                hi = mid
            else:
                lo = mid + 1
        return lo, False

    def _keys(self) -> list[Any]:
        return list(self._ks)

    def _iter(self) -> Any:
        n = len(self._ks)
        for i, k in enumerate(list(self._ks)):
            yield k
            if len(self._ks) != n and i != n - 1:
                raise JConcurrentModificationException()

    def _writable(self) -> None:
        if self._frozen:
            _trap("java.util.TreeMap: change through a part or a descending view of a map")

    def put(self, k: Any, v: Any) -> Any:
        self._writable()
        if not self._ks:
            self._cmp(k, k)
        i, found = self._find(k)
        if found:
            old, self._vs[i] = self._vs[i], v
            return old
        self._ks.insert(i, k)
        self._vs.insert(i, v)
        return None

    def get(self, k: Any) -> Any:
        i, found = self._find(k)
        return self._vs[i] if found else None

    def containsKey(self, k: Any) -> bool:
        return self._find(k)[1]

    def remove(self, k: Any, *v: Any) -> Any:
        self._writable()
        i, found = self._find(k)
        if v:
            if not found or not _jeq(self._vs[i], v[0]):
                return False
            del self._ks[i], self._vs[i]
            return True
        if not found:
            return None
        del self._ks[i]
        return self._vs.pop(i)

    def clear(self) -> None:
        self._writable()
        self._ks.clear()
        self._vs.clear()

    def _at(self, i: int) -> Any:
        return self._ks[i] if 0 <= i < len(self._ks) else None

    def _entry(self, i: int) -> Any:
        return JFixedEntry(self._ks[i], self._vs[i]) if 0 <= i < len(self._ks) else None

    def _near(self, k: Any, kind: str) -> int:
        i, found = self._find(k)
        if kind == "floor":
            return i if found else i - 1
        if kind == "lower":
            return i - 1
        return i + 1 if found and kind == "higher" else i

    def floorKey(self, k: Any) -> Any:
        return self._at(self._near(k, "floor"))

    def lowerKey(self, k: Any) -> Any:
        return self._at(self._near(k, "lower"))

    def ceilingKey(self, k: Any) -> Any:
        return self._at(self._near(k, "ceiling"))

    def higherKey(self, k: Any) -> Any:
        return self._at(self._near(k, "higher"))

    def floorEntry(self, k: Any) -> Any:
        return self._entry(self._near(k, "floor"))

    def lowerEntry(self, k: Any) -> Any:
        return self._entry(self._near(k, "lower"))

    def ceilingEntry(self, k: Any) -> Any:
        return self._entry(self._near(k, "ceiling"))

    def higherEntry(self, k: Any) -> Any:
        return self._entry(self._near(k, "higher"))

    def firstKey(self) -> Any:
        if not self._ks:
            raise JNoSuchElementException()
        return self._ks[0]

    def lastKey(self) -> Any:
        if not self._ks:
            raise JNoSuchElementException()
        return self._ks[-1]

    def firstEntry(self) -> Any:
        return self._entry(0)

    def lastEntry(self) -> Any:
        return self._entry(len(self._ks) - 1)

    def pollFirstEntry(self) -> Any:
        return self._poll(0)

    def pollLastEntry(self) -> Any:
        return self._poll(len(self._ks) - 1)

    def _poll(self, i: int) -> Any:
        self._writable()
        e = self._entry(i)
        if e is not None:
            del self._ks[i], self._vs[i]
        return e

    def _part(self, lo: int, hi: int) -> JTreeMap:
        part = JTreeMap()
        part._cmp, part._user = self._cmp, self._user
        part._ks, part._vs, part._frozen = self._ks[lo:hi], self._vs[lo:hi], True
        return part

    def headMap(self, to: Any, inclusive: bool = False) -> JTreeMap:
        i, found = self._find(to)
        return self._part(0, i + (found and inclusive))

    def tailMap(self, start: Any, inclusive: bool = True) -> JTreeMap:
        i, found = self._find(start)
        return self._part(i + (found and not inclusive), len(self._ks))

    def subMap(self, lo: Any, a: Any, b: Any = None, c: Any = None) -> JTreeMap:
        hi, lo_in, hi_in = (a, True, False) if c is None else (b, a, c)
        if self._cmp(lo, hi) > 0:
            raise JIllegalArgumentException("fromKey > toKey")
        i, found = self._find(lo)
        j, last = self._find(hi)
        return self._part(i + (found and not lo_in), j + (last and hi_in))

    def descendingMap(self) -> JTreeMap:
        part = self._part(0, len(self._ks))
        part._ks.reverse()
        part._vs.reverse()
        order = self._cmp
        part._cmp = lambda a, b: order(b, a)
        return part

    def descendingKeySet(self) -> Any:
        return self.descendingMap().keySet()


class _AnySet(_Collection):
    def equals(self, other: Any) -> bool:
        return self is other or isinstance(other, _AnySet) and len(self) == len(other) and self.containsAll(other)

    def hashCode(self) -> int:
        return _i32(sum(_jhash(x) for x in self))


class JMapView(_AnySet):
    """``keySet``, ``values`` or ``entrySet``: always shows, and takes elements out of, the map itself."""

    def __init__(self, owner: JMap, show: Any, contains: Any, is_set: bool = True):
        self._map, self._show, self._has, self._is_set = owner, show, contains, is_set

    def __len__(self) -> int:
        return len(self._map)

    def __iter__(self):
        for k in self._map._iter():
            yield self._show(k)

    def contains(self, x: Any) -> bool:
        return self._has(x)

    def add_val(self, x: Any) -> bool:
        raise JUnsupportedOperationException()

    add = add_val

    def _take(self, gone: Any, once: bool = False) -> bool:
        keys = []
        for k in list(self._map._iter()):
            if gone(self._show(k)):
                keys.append(k)
                if once:
                    break
        for k in keys:
            self._map.remove(k)
        return bool(keys)

    def remove_val(self, x: Any) -> bool:
        return self._take(lambda y: _jeq(x, y), True)

    remove = remove_val

    def removeIf(self, pred: Any) -> bool:
        return self._take(_fn(pred))

    def removeAll(self, other: Any) -> bool:
        return self._take(other.contains)

    def retainAll(self, other: Any) -> bool:
        return self._take(lambda x: not other.contains(x))

    def clear(self) -> None:
        self._map.clear()

    def first(self) -> Any:
        return self._map.firstKey()

    def last(self) -> Any:
        return self._map.lastKey()

    def equals(self, other: Any) -> bool:
        return _AnySet.equals(self, other) if self._is_set else self is other

    def hashCode(self) -> int:
        return _AnySet.hashCode(self) if self._is_set else JObject.hashCode(self)


class JSet(_AnySet):
    """``HashSet``, on top of a map as in Java."""

    _map_type: Any = JMap

    def __init__(self, items: Any = None, load: Any = None):
        if isinstance(items, int):
            self._m = self._map_type(items, load)
            return
        self._m = self._map_type()
        if items is not None:
            if type(self._m) is JMap and hasattr(items, "__len__"):
                self._m._first = _table_size(max(int(len(items) / 0.75) + 1, 16))
            for x in items:
                self._m.put(x, True)

    def __len__(self) -> int:
        return len(self._m)

    def __iter__(self):
        return self._m._iter()

    def add_val(self, x: Any) -> bool:
        return self._m.put(x, True) is None

    add = add_val

    def contains(self, x: Any) -> bool:
        return self._m.containsKey(x)

    def remove_val(self, x: Any) -> bool:
        return self._m.remove(x) is not None

    remove = remove_val

    def clear(self) -> None:
        self._m.clear()

    def clone(self) -> JSet:
        made = type(self)()
        made._m = self._m.clone()
        return made


class JLinkedSet(JSet):
    _map_type = JLinkedMap


class JImmutableSet(JLinkedSet):
    def _refuse(self, *_a: Any) -> Any:
        raise JUnsupportedOperationException()

    add = add_val = remove = remove_val = removeIf = removeAll = retainAll = addAll = clear = _refuse


def _set_of(items: Any) -> JImmutableSet:
    made = JImmutableSet(items)
    if len(made) != len(items):
        raise JIllegalArgumentException("duplicate element: " + next(_jstr(x) for i, x in enumerate(items) if x in items[:i]))
    return made


def _set_view(owner: Any) -> JImmutableSet:
    made = JImmutableSet()
    made._m = owner._m if isinstance(owner, JSet) else JSet._map_type()
    if not isinstance(owner, JSet):
        made = JImmutableSet(owner)
    return made


class JTreeSet(JSet):
    _map_type = JTreeMap

    def __init__(self, items: Any = None):
        if isinstance(items, JTreeSet):
            self._m = JTreeMap(items._m)
        elif items is None or isinstance(items, _Collection):
            super().__init__(items)
        else:
            self._m = JTreeMap(items)

    def _of(self, m: JTreeMap) -> JTreeSet:
        made = JTreeSet()
        made._m = m
        return made

    def first(self) -> Any:
        return self._m.firstKey()

    def last(self) -> Any:
        return self._m.lastKey()

    def floor(self, k: Any) -> Any:
        return self._m.floorKey(k)

    def lower(self, k: Any) -> Any:
        return self._m.lowerKey(k)

    def ceiling(self, k: Any) -> Any:
        return self._m.ceilingKey(k)

    def higher(self, k: Any) -> Any:
        return self._m.higherKey(k)

    def pollFirst(self) -> Any:
        e = self._m.pollFirstEntry()
        return None if e is None else e.getKey()

    def pollLast(self) -> Any:
        e = self._m.pollLastEntry()
        return None if e is None else e.getKey()

    def headSet(self, to: Any, inclusive: bool = False) -> JTreeSet:
        return self._of(self._m.headMap(to, inclusive))

    def tailSet(self, start: Any, inclusive: bool = True) -> JTreeSet:
        return self._of(self._m.tailMap(start, inclusive))

    def subSet(self, *args: Any) -> JTreeSet:
        return self._of(self._m.subMap(*args))

    def descendingSet(self) -> JTreeSet:
        return self._of(self._m.descendingMap())

    def descendingIterator(self) -> JIterator:
        return JIterator(self.descendingSet())

class JEnumSet(JTreeSet):
    """``EnumSet``: the constants of one enum in their order."""

    _type: Any = None

    @staticmethod
    def _made(cls: Any, items: Any) -> JEnumSet:
        made = JEnumSet()
        made._type = getattr(cls, "_cls", cls)
        for x in items:
            made.add(x)
        return made

    @staticmethod
    def noneOf(cls: Any) -> JEnumSet:
        return JEnumSet._made(cls, ())

    @staticmethod
    def allOf(cls: Any) -> JEnumSet:
        return JEnumSet._made(cls, cls._cls.values())

    @staticmethod
    def of(*items: Any) -> JEnumSet:
        return JEnumSet._made(_nvl_check(items[0])._declaring(), items)

    @staticmethod
    def range(a: Any, b: Any) -> JEnumSet:
        if a.ordinal() > b.ordinal():
            raise JIllegalArgumentException(f"{_jstr(a)} > {_jstr(b)}")
        return JEnumSet._made(a._declaring(), list(a._declaring().values())[a.ordinal():b.ordinal() + 1])

    @staticmethod
    def copyOf(items: Any) -> JEnumSet:
        found = list(items)
        if not found and not isinstance(items, JEnumSet):
            raise JIllegalArgumentException("Collection is empty")
        return JEnumSet._made(items._type if isinstance(items, JEnumSet) else found[0]._declaring(), found)

    @staticmethod
    def complementOf(items: JEnumSet) -> JEnumSet:
        return JEnumSet._made(items._type, (x for x in items._type.values() if not items.contains(x)))

    def clone(self) -> JEnumSet:
        return JEnumSet.copyOf(self)


class JBitSet(JObject):
    """``BitSet``, as the bits of one integer."""

    def __init__(self, size: int = 64):
        if size < 0:
            raise JNegativeArraySizeException(f"nbits < 0: {size}")
        self._bits = 0

    @staticmethod
    def _at(i: int, name: str = "bitIndex") -> int:
        if i < 0:
            raise JIndexOutOfBoundsException(f"{name} < 0: {i}")
        return i

    def _mask(self, args: tuple[Any, ...]) -> int:
        if len(args) == 1:
            return 1 << self._at(args[0])
        start, end = self._at(args[0], "fromIndex"), self._at(args[1], "toIndex")
        if start > end:
            raise JIndexOutOfBoundsException(f"fromIndex: {start} > toIndex: {end}")
        return (1 << end) - (1 << start)

    def set(self, *args: Any) -> None:
        on = args[-1] if isinstance(args[-1], bool) else True
        mask = self._mask(tuple(a for a in args if not isinstance(a, bool)))
        self._bits = self._bits | mask if on else self._bits & ~mask

    def clear(self, *args: Any) -> None:
        self._bits = self._bits & ~self._mask(args) if args else 0

    def flip(self, *args: Any) -> None:
        self._bits ^= self._mask(args)

    def get(self, i: int) -> bool:
        return self._bits >> self._at(i) & 1 == 1

    def cardinality(self) -> int:
        return self._bits.bit_count()

    def length(self) -> int:
        return self._bits.bit_length()

    def isEmpty(self) -> bool:
        return not self._bits

    def nextSetBit(self, i: int) -> int:
        rest = self._bits >> self._at(i, "fromIndex")
        return i + (rest & -rest).bit_length() - 1 if rest else -1

    def nextClearBit(self, i: int) -> int:
        rest = ~(self._bits >> self._at(i, "fromIndex"))
        return i + (rest & -rest).bit_length() - 1

    def previousSetBit(self, i: int) -> int:
        return (self._bits & (1 << (i + 1)) - 1).bit_length() - 1

    def and_(self, other: JBitSet) -> None:
        self._bits &= other._bits

    def or_(self, other: JBitSet) -> None:
        self._bits |= other._bits

    def xor(self, other: JBitSet) -> None:
        self._bits ^= other._bits

    def andNot(self, other: JBitSet) -> None:
        self._bits &= ~other._bits

    def intersects(self, other: JBitSet) -> bool:
        return self._bits & other._bits != 0

    def _items(self) -> Any:
        return (i for i in range(self._bits.bit_length()) if self._bits >> i & 1)

    def stream(self) -> Any:
        return JIntStream(self._items())

    def clone(self) -> JBitSet:
        made = JBitSet()
        made._bits = self._bits
        return made

    def equals(self, other: Any) -> bool:
        return isinstance(other, JBitSet) and self._bits == other._bits

    def hashCode(self) -> int:
        h, rest, at = 1234, self._bits, 1
        while rest:
            h ^= (rest & 0xFFFFFFFFFFFFFFFF) * at
            rest >>= 64
            at += 1
        h &= 0xFFFFFFFFFFFFFFFF
        return _i32(h >> 32 ^ h)

    def toString(self) -> str:
        return "{" + ", ".join(map(str, self._items())) + "}"


class JOptional(JObject):
    _label = "Optional"

    def __init__(self, value: Any = None):
        self._value = value

    @staticmethod
    def of(value: Any) -> JOptional:
        if value is None:
            raise JNullPointerException()
        return JOptional(value)

    @staticmethod
    def ofNullable(value: Any) -> JOptional:
        return JOptional(value)

    @staticmethod
    def empty() -> JOptional:
        return JOptional(None)

    def isPresent(self) -> bool:
        return self._value is not None

    def isEmpty(self) -> bool:
        return self._value is None

    def get(self) -> Any:
        if self._value is None:
            raise JNoSuchElementException("No value present")
        return self._value

    getAsInt = getAsLong = getAsDouble = get

    def orElse(self, other: Any) -> Any:
        return other if self._value is None else self._value

    def orElseGet(self, supplier: Any) -> Any:
        return _fn(supplier)() if self._value is None else self._value

    def orElseThrow(self, supplier: Any = None) -> Any:
        if self._value is None and supplier is not None:
            raise _fn(supplier)()
        return self.get()

    def map(self, fn: Any) -> JOptional:
        return JOptional(None if self._value is None else _fn(fn)(self._value))

    def flatMap(self, fn: Any) -> JOptional:
        return self if self._value is None else _fn(fn)(self._value)

    def filter(self, pred: Any) -> JOptional:
        return self if self._value is None or _fn(pred)(self._value) else JOptional(None)

    def ifPresent(self, fn: Any) -> None:
        if self._value is not None:
            _fn(fn)(self._value)

    def ifPresentOrElse(self, fn: Any, other: Any) -> None:
        if self._value is not None:
            _fn(fn)(self._value)
        else:
            _fn(other)()

    def or_(self, supplier: Any) -> JOptional:
        return self if self._value is not None else _fn(supplier)()

    def stream(self) -> JStream:
        return JStream(() if self._value is None else (self._value,))

    def equals(self, other: Any) -> bool:
        return type(other) is type(self) and _jeq(self._value, other._value)

    def hashCode(self) -> int:
        return _jhash(self._value)

    def toString(self) -> str:
        return f"{self._label}.empty" if self._value is None else f"{self._label}[{_jstr(self._value)}]"


class JOptionalInt(JOptional):
    _label = "OptionalInt"


class JOptionalLong(JOptional):
    _label = "OptionalLong"


class JOptionalDouble(JOptional):
    _label = "OptionalDouble"


# ---- Math, Character, Integer/Long/Double, Arrays, Collections, Objects -------------------

class JMath:
    PI = math.pi
    E = math.e

    @staticmethod
    def abs(x: int | float) -> int | float:
        return abs(x)

    @staticmethod
    def abs_i(x: int) -> int:
        return _i32(abs(x))

    @staticmethod
    def abs_l(x: int) -> int:
        return _i64(abs(x))

    @staticmethod
    def min(a: Any, b: Any) -> Any:
        if a != a or b != b:
            return math.nan
        if a == b == 0 and isinstance(a, float):
            return a if math.copysign(1.0, a) < 0 else b
        return a if a <= b else b

    @staticmethod
    def max(a: Any, b: Any) -> Any:
        if a != a or b != b:
            return math.nan
        if a == b == 0 and isinstance(a, float):
            return b if math.copysign(1.0, a) < 0 else a
        return a if a >= b else b

    @staticmethod
    def round(x: float) -> int:
        if x != x:
            return 0
        if abs(x) >= 4503599627370496.0:
            return _f2l(x)
        low = math.floor(x)
        return low + (x - low >= 0.5)

    @staticmethod
    def round_f(x: float) -> int:
        return max(_INT_MIN, min(_INT_MAX, JMath.round(x)))

    @staticmethod
    def rint(x: float) -> float:
        return x if x != x or math.isinf(x) else math.copysign(float(round(x)), x)

    @staticmethod
    def floor(x: float) -> float:
        return x if x != x or math.isinf(x) else math.copysign(float(math.floor(x)), x)

    @staticmethod
    def ceil(x: float) -> float:
        return x if x != x or math.isinf(x) else math.copysign(float(math.ceil(x)), x)

    @staticmethod
    def sqrt(x: float) -> float:
        return math.nan if x < 0.0 else math.sqrt(x)

    @staticmethod
    def cbrt(x: float) -> float:
        """Compute the cube root as Java and V8 do, by fdlibm; the C library of Linux gives 3.0000000000000004 for 27."""
        if x == 0.0 or not math.isfinite(x):
            return x
        a = abs(x)
        if a < sys.float_info.min:
            bits = struct.unpack("<Q", struct.pack("<d", 18014398509481984.0 * a))[0]
            bits = ((bits >> 32) // 3 + 696219795) << 32 | bits & 0xFFFFFFFF
        else:
            bits = ((struct.unpack("<Q", struct.pack("<d", a))[0] >> 32) // 3 + 715094163) << 32
        t = struct.unpack("<d", struct.pack("<Q", bits))[0]
        s = 19 / 35 + t * t / a * t
        t *= 5 / 14 + 45 / 28 / (s + 99 / 70 + -864 / 1225 / s)
        bits = ((struct.unpack("<Q", struct.pack("<d", t))[0] >> 32) + 1) << 32
        t = struct.unpack("<d", struct.pack("<Q", bits))[0]
        r = a / (t * t)
        t += t * ((r - t) / (t + t + r))
        return math.copysign(t, x)

    @staticmethod
    def hypot(x: float, y: float) -> float:
        return math.hypot(x, y)

    @staticmethod
    def signum(x: float) -> float:
        return x if x != x or x == 0.0 else math.copysign(1.0, x)

    @staticmethod
    def toRadians(x: float) -> float:
        return x * 0.017453292519943295

    @staticmethod
    def toDegrees(x: float) -> float:
        return x * 57.29577951308232

    @staticmethod
    def pow(a: float, b: float) -> float:
        a, b = float(a), float(b)
        if b != b or a != a and b != 0.0 or abs(a) == 1.0 and math.isinf(b):
            return math.nan
        odd = not math.isinf(b) and b == math.floor(b) and abs(b) < 9007199254740992.0 and int(b) % 2 == 1
        try:
            return math.pow(a, b)
        except ValueError:
            if a == 0.0:   # a negative power of zero
                return -math.inf if odd and math.copysign(1.0, a) < 0 else math.inf
            return math.nan
        except OverflowError:
            return -math.inf if a < 0 and odd else math.inf

    @staticmethod
    def sin(x: float) -> float:
        return math.nan if math.isinf(x) else math.sin(x)

    @staticmethod
    def cos(x: float) -> float:
        return math.nan if math.isinf(x) else math.cos(x)

    @staticmethod
    def tan(x: float) -> float:
        return math.nan if math.isinf(x) else math.tan(x)

    @staticmethod
    def asin(x: float) -> float:
        return math.nan if not -1.0 <= x <= 1.0 else math.asin(x)

    @staticmethod
    def acos(x: float) -> float:
        return math.nan if not -1.0 <= x <= 1.0 else math.acos(x)

    @staticmethod
    def atan(x: float) -> float:
        return math.atan(x)

    @staticmethod
    def atan2(y: float, x: float) -> float:
        return math.atan2(y, x)

    @staticmethod
    def sinh(x: float) -> float:
        try:
            return math.sinh(x)
        except OverflowError:
            return math.copysign(math.inf, x)

    @staticmethod
    def cosh(x: float) -> float:
        try:
            return math.cosh(x)
        except OverflowError:
            return math.inf

    @staticmethod
    def tanh(x: float) -> float:
        return math.tanh(x)

    @staticmethod
    def exp(x: float) -> float:
        try:
            return math.exp(x)
        except OverflowError:
            return math.inf

    @staticmethod
    def log(x: float) -> float:
        return math.nan if x < 0.0 else -math.inf if x == 0.0 else math.log(x)

    @staticmethod
    def log10(x: float) -> float:
        return math.nan if x < 0.0 else -math.inf if x == 0.0 else math.log10(x)

    @staticmethod
    def random() -> float:
        return random.random()

    @staticmethod
    def floorDiv(a: int, b: int) -> int:
        if b == 0:
            raise JArithmeticException("/ by zero")
        return a // b

    @staticmethod
    def floorMod(a: int, b: int) -> int:
        if b == 0:
            raise JArithmeticException("/ by zero")
        return a % b

    @staticmethod
    def exact_i(r: int) -> int:
        if r < _INT_MIN or r > _INT_MAX:
            raise JArithmeticException("integer overflow")
        return r

    @staticmethod
    def exact_l(r: int) -> int:
        if r < _LONG_MIN or r > _LONG_MAX:
            raise JArithmeticException("long overflow")
        return r

    @staticmethod
    def addExact_i(a: int, b: int) -> int:
        return JMath.exact_i(a + b)

    @staticmethod
    def subtractExact_i(a: int, b: int) -> int:
        return JMath.exact_i(a - b)

    @staticmethod
    def multiplyExact_i(a: int, b: int) -> int:
        return JMath.exact_i(a * b)


class JCharacter:
    @staticmethod
    def isDigit(c: int) -> bool:
        return chr(c).isdecimal()

    @staticmethod
    def isLetter(c: int) -> bool:
        return chr(c).isalpha()

    @staticmethod
    def isAlphabetic(c: int) -> bool:
        return chr(c).isalpha()

    @staticmethod
    def isLetterOrDigit(c: int) -> bool:
        return chr(c).isalpha() or chr(c).isdecimal()

    @staticmethod
    def isWhitespace(c: int) -> bool:
        return _is_java_whitespace(chr(c))

    @staticmethod
    def isSpaceChar(c: int) -> bool:
        return unicodedata.category(chr(c)).startswith("Z")

    @staticmethod
    def isUpperCase(c: int) -> bool:
        return chr(c).isupper()

    @staticmethod
    def isLowerCase(c: int) -> bool:
        return chr(c).islower()

    @staticmethod
    def toUpperCase(c: int) -> int:
        up = chr(c).upper()
        return ord(up) if len(up) == 1 else c

    @staticmethod
    def toLowerCase(c: int) -> int:
        low = chr(c).lower()
        return ord(low) if len(low) == 1 else ord(low[0])

    @staticmethod
    def digit(c: int, radix: int) -> int:
        v = JCharacter.getNumericValue(c)
        return v if 2 <= radix <= 36 and 0 <= v < radix else -1

    @staticmethod
    def getNumericValue(c: int) -> int:
        ch = chr(c)
        if ch.isdecimal():
            return unicodedata.decimal(ch)
        if "a" <= ch.lower() <= "z" and ch.isascii():
            return ord(ch.lower()) - 87
        return -1 if not ch.isnumeric() else _trap("java.lang.Character#getNumericValue of a numeric letter")

    @staticmethod
    def forDigit(d: int, radix: int) -> int:
        if d < 0 or d >= radix or radix < 2 or radix > 36:
            return 0
        return 48 + d if d < 10 else 87 + d

    @staticmethod
    def toChars(c: int) -> JArray:
        return _jstr_chars(chr(c))

    @staticmethod
    def charCount(c: int) -> int:
        return 2 if c >= 0x10000 else 1


def _digits(n: int, radix: int) -> str:
    if radix < 2 or radix > 36:
        radix = 10
    if radix == 10:
        return str(n)
    if radix in (2, 8, 16):
        return format(n, {2: "b", 8: "o", 16: "x"}[radix])
    out, left = [], abs(n)
    while left:
        left, d = divmod(left, radix)
        out.append("0123456789abcdefghijklmnopqrstuvwxyz"[d])
    return ("-" if n < 0 else "") + ("".join(reversed(out)) or "0")


class _Integral:
    """What ``Integer`` and ``Long`` have in common, for values of ``_BITS`` bits."""

    _BITS = 32
    _MASK = 0xFFFFFFFF
    MIN_VALUE = _INT_MIN
    MAX_VALUE = _INT_MAX

    @classmethod
    def _signed(cls, u: int) -> int:
        return u - cls._MASK - 1 if u > cls.MAX_VALUE else u

    @classmethod
    def _parse(cls, s: str | None, radix: int, low: int, high: int) -> int:
        if s is None:
            raise JNumberFormatException("Cannot parse null string" if cls._BITS == 32 else "Cannot parse null string")
        if radix < 2 or radix > 36:
            word = "less than Character.MIN_RADIX" if radix < 2 else "greater than Character.MAX_RADIX"
            raise JNumberFormatException(f"radix {radix} {word}")
        body = s[1:] if s[:1] in ("+", "-") else s
        if body and all(0 <= JCharacter.digit(ord(c), radix) for c in body):
            v = int(s, radix)
            if low <= v <= high:
                return v
        raise JNumberFormatException(f'For input string: "{s}"' + ("" if radix == 10 or cls._BITS == 32 and not s else f" under radix {radix}"))

    @classmethod
    def parseUnsigned(cls, s: str, radix: int = 10) -> int:
        return cls._signed(cls._parse(s, radix, 0, cls._MASK))

    @staticmethod
    def toString(v: int, radix: int = 10) -> str:
        return _digits(v, radix)

    @classmethod
    def toUnsignedString(cls, v: int, radix: int = 10) -> str:
        return _digits(v & cls._MASK, radix)

    @classmethod
    def toHexString(cls, v: int) -> str:
        return format(v & cls._MASK, "x")

    @classmethod
    def toOctalString(cls, v: int) -> str:
        return format(v & cls._MASK, "o")

    @classmethod
    def toBinaryString(cls, v: int) -> str:
        return format(v & cls._MASK, "b")

    @classmethod
    def bitCount(cls, v: int) -> int:
        return (v & cls._MASK).bit_count()

    @classmethod
    def numberOfLeadingZeros(cls, v: int) -> int:
        return cls._BITS - (v & cls._MASK).bit_length()

    @classmethod
    def numberOfTrailingZeros(cls, v: int) -> int:
        return (v & -v).bit_length() - 1 if v else cls._BITS

    @classmethod
    def highestOneBit(cls, v: int) -> int:
        return cls._signed(1 << ((v & cls._MASK).bit_length() - 1)) if v else 0

    @classmethod
    def lowestOneBit(cls, v: int) -> int:
        return cls._signed(v & -v & cls._MASK)

    @classmethod
    def rotateLeft(cls, v: int, dist: int) -> int:
        u, d = v & cls._MASK, dist & (cls._BITS - 1)
        return cls._signed((u << d | u >> (cls._BITS - d)) & cls._MASK)

    @classmethod
    def rotateRight(cls, v: int, dist: int) -> int:
        return cls.rotateLeft(v, -dist)

    @classmethod
    def reverse(cls, v: int) -> int:
        return cls._signed(int(format(v & cls._MASK, f"0{cls._BITS}b")[::-1], 2))

    @classmethod
    def reverseBytes(cls, v: int) -> int:
        return int.from_bytes((v & cls._MASK).to_bytes(cls._BITS // 8, "big"), "little", signed=True)

    @staticmethod
    def signum(v: int) -> int:
        return (v > 0) - (v < 0)

    @staticmethod
    def compare(a: int, b: int) -> int:
        return (a > b) - (a < b)

    @classmethod
    def compareUnsigned(cls, a: int, b: int) -> int:
        a, b = a & cls._MASK, b & cls._MASK
        return (a > b) - (a < b)

    @classmethod
    def divideUnsigned(cls, a: int, b: int) -> int:
        if b == 0:
            raise JArithmeticException("/ by zero")
        return cls._signed((a & cls._MASK) // (b & cls._MASK))

    @classmethod
    def remainderUnsigned(cls, a: int, b: int) -> int:
        if b == 0:
            raise JArithmeticException("/ by zero")
        return cls._signed((a & cls._MASK) % (b & cls._MASK))


class JInteger(_Integral):
    @staticmethod
    def parseInt(s: str, radix: int = 10) -> int:
        return JInteger._parse(s, radix, _INT_MIN, _INT_MAX)

    @staticmethod
    def parseSmall(s: str, radix: int, bits: int) -> int:
        v = JInteger.parseInt(s, radix)
        if not -1 << (bits - 1) <= v < 1 << (bits - 1):
            raise JNumberFormatException(f'Value out of range. Value:"{s}" Radix:{radix}')
        return v


class JLong(_Integral):
    _BITS = 64
    _MASK = 0xFFFFFFFFFFFFFFFF
    MIN_VALUE = _LONG_MIN
    MAX_VALUE = _LONG_MAX

    @staticmethod
    def parseLong(s: str, radix: int = 10) -> int:
        return JLong._parse(s, radix, _LONG_MIN, _LONG_MAX)


class JDouble:
    MAX_VALUE = sys.float_info.max
    MIN_VALUE = 5e-324
    NaN = math.nan
    POSITIVE_INFINITY = math.inf
    NEGATIVE_INFINITY = -math.inf

    @staticmethod
    def parseDouble(s: str) -> float:
        if s is None:
            raise JNullPointerException()
        text = s.strip("".join(map(chr, range(33))))
        if re.fullmatch(r"[+-]?(NaN|Infinity|((\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)[fFdD]?)", text, re.ASCII):
            return float(text if text.endswith(("N", "y")) else text.rstrip("fFdD"))
        if re.match(r"[+-]?0[xX]", text):
            _trap("java.lang.Double#parseDouble of a hexadecimal number")
        raise JNumberFormatException(f'For input string: "{text}"' if text else "empty String")

    @staticmethod
    def isNaN(x: float) -> bool:
        return x != x

    @staticmethod
    def isInfinite(x: float) -> bool:
        return math.isinf(x)

    @staticmethod
    def isFinite(x: float) -> bool:
        return math.isfinite(x)

    @staticmethod
    def compare(a: float, b: float) -> int:
        if a < b:
            return -1
        if a > b:
            return 1
        if a == b:
            if a != 0.0:
                return 0
            sa, sb = math.copysign(1.0, a), math.copysign(1.0, b)
            return (sa > sb) - (sa < sb)
        return (a != a) - (b != b)

    @staticmethod
    def toString(x: float) -> str:
        return _jfloat_str(x)

    @staticmethod
    def doubleToLongBits(x: float) -> int:
        return struct.unpack(">q", struct.pack(">d", x))[0] if x == x else 0x7FF8000000000000

    doubleToRawLongBits = doubleToLongBits

    @staticmethod
    def longBitsToDouble(v: int) -> float:
        return struct.unpack(">d", struct.pack(">q", v))[0]

    @staticmethod
    def floatToIntBits(x: float) -> int:
        return struct.unpack(">i", struct.pack(">f", x))[0] if x == x else 0x7FC00000

    floatToRawIntBits = floatToIntBits

    @staticmethod
    def intBitsToFloat(v: int) -> float:
        return struct.unpack(">f", struct.pack(">i", v))[0]


def _number(x: Any, kind: str) -> Any:
    """``Number.intValue()`` and its like for whatever number ``x`` is."""
    if x is None:
        raise JNullPointerException()
    if isinstance(x, JObject):
        return getattr(x, kind + "Value")()
    if kind in ("double", "float"):
        return float(x) if kind == "double" else _f32(x)
    v = (_f2l(x) if kind == "long" else _f2i(x)) if isinstance(x, float) else int(x)
    return {"int": _i32, "long": _i64, "short": _i16, "byte": _i8}[kind](v)


class JArrays:
    @staticmethod
    def _range(arr: JArray, lo: int, hi: int) -> None:
        if lo > hi:
            raise JIllegalArgumentException(f"fromIndex({lo}) > toIndex({hi})")
        if lo < 0 or hi > len(arr):
            raise JArrayIndexOutOfBoundsException(f"Array index out of range: {lo if lo < 0 else hi}")

    @staticmethod
    def sort(arr: JArray, lo: Any = None, hi: Any = None, cmp: Any = None) -> None:
        if hi is None:
            _sort(arr, lo)
            return
        JArrays._range(arr, lo, hi)
        part = arr[lo:hi]
        _sort(part, cmp)
        arr[lo:hi] = part

    @staticmethod
    def fill(arr: JArray, *args: Any) -> None:
        lo, hi = (0, len(arr)) if len(args) == 1 else args[:2]
        JArrays._range(arr, lo, hi)
        arr[lo:hi] = [args[-1]] * (hi - lo)

    @staticmethod
    def setAll(arr: JArray, fn: Any) -> None:
        for i in range(len(arr)):
            arr[i] = _fn(fn)(i)

    @staticmethod
    def copyOf(arr: JArray, new_len: int) -> JArray:
        if new_len < 0:
            raise JNegativeArraySizeException(str(new_len))
        return JArrays.copyOfRange(arr, 0, new_len)

    @staticmethod
    def copyOfRange(arr: JArray, lo: int, hi: int) -> JArray:
        if lo > hi:
            raise JIllegalArgumentException(f"{lo} > {hi}")
        if lo < 0 or lo > len(arr):
            raise JArrayIndexOutOfBoundsException(f"Array index out of range: {lo}")
        kind = arr.elem_kind
        default: Any = {"ref": None, "str": None, "boolean": False, "float": 0.0, "double": 0.0}.get(kind, 0)
        part = arr[lo:hi]
        return JArray(part + [default] * (hi - lo - len(part)), kind)

    @staticmethod
    def equals(a: JArray | None, b: JArray | None) -> bool:
        if a is b:
            return True
        return a is not None and b is not None and len(a) == len(b) and all(map(_jeq, a, b))

    @staticmethod
    def deepHashCode(a: Any) -> int:
        if a is None:
            return 0
        h = 1
        for x in a if a.elem_kind == "ref" else JArrays._boxes(a):
            h = _i32(31 * h + (JArrays.deepHashCode(x) if isinstance(x, JArray) else _jhash(x)))
        return h

    @staticmethod
    def deepEquals(a: Any, b: Any) -> bool:
        if isinstance(a, JArray) and isinstance(b, JArray):
            return len(a) == len(b) and all(map(JArrays.deepEquals, a, b))
        return _jeq(a, b)

    @staticmethod
    def _boxes(arr: JArray) -> Any:
        return map({"char": JChar, "long": JLongBox, "float": JFloat}.get(arr.elem_kind, lambda x: x), arr)

    @staticmethod
    def hashCode(arr: JArray | None) -> int:
        if arr is None:
            return 0
        h = 1
        for x in JArrays._boxes(arr):
            h = (31 * h + _jhash(x)) & 0xFFFFFFFF
        return _i32(h)

    @staticmethod
    def toString(arr: JArray | None) -> str:
        if arr is None:
            return "null"
        return "[" + ", ".join(map(_jstr, JArrays._boxes(arr))) + "]"

    @staticmethod
    def deepToString(arr: JArray | None) -> str:
        if arr is None:
            return "null"
        return "[" + ", ".join(JArrays.deepToString(x) if isinstance(x, JArray) else _jstr(x) for x in JArrays._boxes(arr)) + "]"

    @staticmethod
    def stream(arr: JArray, *part: int) -> JStream:
        kind = _STREAM_KINDS.get(arr.elem_kind, JStream)
        return kind(arr[part[0]:part[1]] if part else arr)

    @staticmethod
    def asList(*items: Any) -> JList:
        if len(items) == 1 and isinstance(items[0], JArray):
            return JArrayList(items[0], items[0])
        return JArrayList(items, None)

    @staticmethod
    def binarySearch(arr: Any, *args: Any) -> int:
        lo, hi = 0, len(arr)
        cmp = _jcmp
        if len(args) >= 3:
            lo, hi, key = args[:3]
        else:
            key = args[0]
            if len(args) == 2 and args[1] is not None:
                cmp = _fn(args[1])
        hi -= 1
        while lo <= hi:
            mid = (lo + hi) >> 1
            c = cmp(list.__getitem__(arr, mid), key)
            if c < 0:
                lo = mid + 1
            elif c > 0:
                hi = mid - 1
            else:
                return mid
        return -(lo + 1)


class JArrayList(JList):
    """``Arrays.asList``: of a fixed size, and writing to it writes to the array."""

    def __init__(self, items: Any, arr: JArray | None = None):
        list.__init__(self, items)
        self._arr = arr

    def _refuse(self, *_a: Any) -> Any:
        raise JUnsupportedOperationException()

    add_val = add_at = addAll = remove_at = remove_val = removeIf = removeAll = retainAll = clear = _refuse

    def set(self, idx: int, val: Any) -> Any:
        old = JList.set(self, idx, val)
        if self._arr is not None:
            self._arr[idx] = val
        return old

    def sort(self, cmp: Any = None) -> None:
        JList.sort(self, cmp)
        if self._arr is not None:
            self._arr[:] = list(list.__iter__(self))

    def get(self, idx: int) -> Any:
        if idx < 0 or idx >= len(self):
            raise JArrayIndexOutOfBoundsException(f"Index {idx} out of bounds for length {len(self)}")
        return list.__getitem__(self, idx)


class JCollections:
    @staticmethod
    def sort(lst: JList, cmp: Any = None) -> None:
        lst.sort(cmp)

    @staticmethod
    def _assign(lst: JList, values: list[Any]) -> None:
        for i, x in enumerate(values):
            lst.set(i, x)

    @staticmethod
    def reverse(lst: JList) -> None:
        JCollections._assign(lst, list(lst)[::-1])

    @staticmethod
    def shuffle(lst: JList, *rnd: Any) -> None:
        if not rnd:
            _trap("java.util.Collections#shuffle without a Random")
        for i in range(len(lst), 1, -1):
            JCollections.swap(lst, i - 1, rnd[0].nextInt(i))

    @staticmethod
    def rotate(lst: JList, distance: int) -> None:
        if len(lst):
            d = distance % len(lst)
            values = list(lst)
            JCollections._assign(lst, values[len(values) - d:] + values[:len(values) - d])

    @staticmethod
    def fill(lst: JList, x: Any) -> None:
        JCollections._assign(lst, [x] * len(lst))

    @staticmethod
    def min(lst: Any, cmp: Any = None) -> Any:
        return JStream(lst).min(cmp).get()

    @staticmethod
    def max(lst: Any, cmp: Any = None) -> Any:
        order = _jcmp if cmp is None else _fn(cmp)
        return JStream(lst)._best(lambda best, x: 1 if order(x, best) <= 0 else -1, 1).get()

    @staticmethod
    def frequency(lst: Any, x: Any) -> int:
        return sum(1 for y in lst if _jeq(x, y))

    @staticmethod
    def nCopies(n: int, x: Any) -> JList:
        if n < 0:
            raise JIllegalArgumentException(f"List length = {n}")
        return JImmutableList([x] * n)

    @staticmethod
    def addAll(target: Any, *items: Any) -> bool:
        if len(items) == 1 and isinstance(items[0], JArray):
            items = tuple(items[0])
        return any([target.add_val(x) for x in items])

    @staticmethod
    def disjoint(a: Any, b: Any) -> bool:
        return not any(b.contains(x) for x in a)

    @staticmethod
    def binarySearch(lst: JList, key: Any, cmp: Any = None) -> int:
        return JArrays.binarySearch(lst, key, cmp)

    @staticmethod
    def reverseOrder(cmp: Any = None) -> JComparator:
        return JComparator.reverseOrder(cmp)

    @staticmethod
    def emptyList() -> JList:
        return JImmutableList()

    @staticmethod
    def emptyMap() -> JMap:
        return JImmutableMap()

    @staticmethod
    def emptySet() -> JSet:
        return JImmutableSet()

    @staticmethod
    def singletonList(x: Any) -> JList:
        return JImmutableList([x])

    @staticmethod
    def singleton(x: Any) -> JSet:
        return JImmutableSet([x])

    @staticmethod
    def singletonMap(k: Any, v: Any) -> JMap:
        return JImmutableMap({k: v})

    @staticmethod
    def unmodifiableList(lst: JList) -> JList:
        return JListView(lst)

    unmodifiableCollection = unmodifiableList

    @staticmethod
    def unmodifiableMap(m: JMap) -> JMap:
        return JImmutableMap(view=m)

    @staticmethod
    def unmodifiableSet(s: Any) -> JSet:
        return _set_view(s)

    @staticmethod
    def swap(lst: JList, i: int, j: int) -> None:
        lst.set(i, lst.set(j, lst.get(i)))


class JObjects:
    @staticmethod
    def equals(a: Any, b: Any) -> bool:
        return _jeq(a, b)

    @staticmethod
    def hashCode(x: Any) -> int:
        return _jhash(x)

    @staticmethod
    def hash(*vals: Any) -> int:
        h = 1
        for v in vals:
            h = (31 * h + _jhash(v)) & 0xFFFFFFFF
        return _i32(h)

    @staticmethod
    def requireNonNull(x: Any, msg: Any = None) -> Any:
        if x is None:
            raise JNullPointerException(msg)
        return x

    @staticmethod
    def requireNonNullBy(x: Any, supplier: Any) -> Any:
        if x is None:
            raise JNullPointerException(_fn(supplier)())
        return x

    @staticmethod
    def requireNonNullElse(x: Any, other: Any) -> Any:
        return x if x is not None else JObjects.requireNonNull(other, "defaultObj")

    @staticmethod
    def toString(x: Any, default: str = "null") -> str:
        return default if x is None else _jstr(x)

    @staticmethod
    def isNull(x: Any) -> bool:
        return x is None

    @staticmethod
    def nonNull(x: Any) -> bool:
        return x is not None

    @staticmethod
    def compare(a: Any, b: Any, cmp: Any) -> int:
        return 0 if a is b else _fn(cmp)(a, b)

    @staticmethod
    def checkIndex(i: int, n: int) -> int:
        if i < 0 or i >= n:
            raise JIndexOutOfBoundsException(f"Index {i} out of bounds for length {n}")
        return i


class JFunctions:
    """The default and static methods of ``java.util.function``."""

    @staticmethod
    def identity() -> Any:
        return lambda x: x

    @staticmethod
    def andThen(f: Any, g: Any) -> Any:
        f, g = _fn(f), _fn(g)
        return lambda *a: g(f(*a))

    @staticmethod
    def compose(f: Any, g: Any) -> Any:
        f, g = _fn(f), _fn(g)
        return lambda x: f(g(x))

    @staticmethod
    def both(f: Any, g: Any) -> Any:
        f, g = _fn(f), _fn(g)

        def run(*a: Any) -> None:
            f(*a)
            g(*a)
        return run

    @staticmethod
    def and_(f: Any, g: Any) -> Any:
        f, g = _fn(f), _fn(g)
        return lambda *a: f(*a) and g(*a)

    @staticmethod
    def or_(f: Any, g: Any) -> Any:
        f, g = _fn(f), _fn(g)
        return lambda *a: f(*a) or g(*a)

    @staticmethod
    def negate(f: Any) -> Any:
        f = _fn(f)
        return lambda *a: not f(*a)

    not_ = negate

    @staticmethod
    def isEqual(x: Any) -> Any:
        return lambda y: _jeq(x, y)

    @staticmethod
    def minBy(cmp: Any) -> Any:
        return lambda a, b: a if _fn(cmp)(a, b) <= 0 else b

    @staticmethod
    def maxBy(cmp: Any) -> Any:
        return lambda a, b: a if _fn(cmp)(a, b) >= 0 else b


def _for_each(items: Any, fn: Any) -> None:
    fn = _fn(fn)
    for x in items:
        fn(x)


class JRandom(JObject):
    """The linear congruential generator that ``java.util.Random`` specifies."""

    def __init__(self, seed: int | None = None):
        self.setSeed(time.time_ns() if seed is None else seed)

    def setSeed(self, seed: int) -> None:
        self._seed = (seed ^ 0x5DEECE66D) & 0xFFFFFFFFFFFF
        self._gauss: float | None = None

    def _next(self, bits: int) -> int:
        self._seed = (self._seed * 0x5DEECE66D + 0xB) & 0xFFFFFFFFFFFF
        return _i32(self._seed >> (48 - bits))

    def nextInt(self, low: int | None = None, high: int | None = None) -> int:
        if low is None:
            return self._next(32)
        if high is None:
            return self._below(low)
        if low >= high:
            raise JIllegalArgumentException("bound must be greater than origin")
        n = _i32(high - low)
        r = self._next(32)
        if n <= 0:
            while not low <= r < high:
                r = self._next(32)
            return r
        if n & (n - 1) == 0:
            return (r & (n - 1)) + low
        u = (r & 0xFFFFFFFF) >> 1
        while u + n - 1 - u % n > _INT_MAX:
            u = (self._next(32) & 0xFFFFFFFF) >> 1
        return u % n + low

    def _below(self, bound: int) -> int:
        if bound <= 0:
            raise JIllegalArgumentException("bound must be positive")
        r = self._next(31)
        if bound & (bound - 1) == 0:
            return bound * r >> 31
        while r - r % bound + bound - 1 > _INT_MAX:
            r = self._next(31)
        return r % bound

    def nextLong(self) -> int:
        high = self._next(32)
        return _i64((high << 32) + self._next(32))

    def nextBoolean(self) -> bool:
        return self._next(1) != 0

    def nextDouble(self) -> float:
        high = self._next(26)
        return ((high << 27) + self._next(27)) * 2.0 ** -53

    def nextFloat(self) -> float:
        return self._next(24) / 16777216.0

    def nextGaussian(self) -> float:
        if self._gauss is not None:
            value, self._gauss = self._gauss, None
            return value
        while True:
            a, b = 2 * self.nextDouble() - 1, 2 * self.nextDouble() - 1
            s = a * a + b * b
            if 0 < s < 1:
                break
        scale = math.sqrt(-2 * math.log(s) / s)
        self._gauss = b * scale
        return a * scale


class JStringJoiner(JObject):
    def __init__(self, delimiter: Any, prefix: Any = "", suffix: Any = ""):
        self._parts: list[str] = []
        self._sep, self._prefix, self._suffix = _jstr(delimiter), _jstr(prefix), _jstr(suffix)
        self._empty: str | None = None

    def add(self, x: Any) -> JStringJoiner:
        self._parts.append(_jstr(x))
        return self

    def setEmptyValue(self, x: Any) -> JStringJoiner:
        self._empty = _jstr(x)
        return self

    def length(self) -> int:
        return _jstr_len(self.toString())

    def toString(self) -> str:
        if not self._parts and self._empty is not None:
            return self._empty
        return self._prefix + self._sep.join(self._parts) + self._suffix


class JAtomicReference(JObject):
    def __init__(self, value: Any = None):
        self._value = value

    def get(self) -> Any:
        return self._value

    intValue = longValue = get

    def set(self, value: Any) -> None:
        self._value = value

    def getAndSet(self, value: Any) -> Any:
        old, self._value = self._value, value
        return old

    def compareAndSet(self, expected: Any, value: Any) -> bool:
        if not _same(self._value, expected):
            return False
        self._value = value
        return True

    def updateAndGet(self, fn: Any) -> Any:
        self._value = _fn(fn)(self._value)
        return self._value

    def getAndUpdate(self, fn: Any) -> Any:
        return self.getAndSet(_fn(fn)(self._value))

    def accumulateAndGet(self, x: Any, fn: Any) -> Any:
        self._value = _fn(fn)(self._value, x)
        return self._value

    def toString(self) -> str:
        return _jstr(self._value)


class JAtomicInteger(JAtomicReference):
    _wrap = staticmethod(_i32)

    def __init__(self, value: int = 0):
        self._value = value

    def compareAndSet(self, expected: int, value: int) -> bool:
        if self._value != expected:
            return False
        self._value = value
        return True

    def addAndGet(self, n: int) -> int:
        self._value = self._wrap(self._value + n)
        return self._value

    def getAndAdd(self, n: int) -> int:
        return self.getAndSet(self._wrap(self._value + n))

    def incrementAndGet(self) -> int:
        return self.addAndGet(1)

    def decrementAndGet(self) -> int:
        return self.addAndGet(-1)

    def getAndIncrement(self) -> int:
        return self.getAndAdd(1)

    def getAndDecrement(self) -> int:
        return self.getAndAdd(-1)


class JAtomicLong(JAtomicInteger):
    _wrap = staticmethod(_i64)


class JPattern(JObject):
    CASE_INSENSITIVE, COMMENTS, MULTILINE, LITERAL, DOTALL, UNICODE_CASE = 2, 4, 8, 16, 32, 64

    def __init__(self, regex: str, flags: int = 0):
        self._text = regex
        self._pat = _regex(regex, flags)

    @staticmethod
    def compile(regex: str, flags: int = 0) -> JPattern:
        return JPattern(regex, flags)

    @staticmethod
    def quote(text: str) -> str:
        return "\\Q" + text + "\\E"

    @staticmethod
    def matches(regex: str, text: Any) -> bool:
        return _regex(regex).fullmatch(_jstr(text)) is not None

    def pattern(self) -> str:
        return self._text

    def matcher(self, text: Any) -> JMatcher:
        return JMatcher(self._pat, _jstr(text))

    def split(self, text: Any, limit: int = 0) -> JArray:
        return JArray(_split(self._pat, _jstr(text), limit), "str")

    def toString(self) -> str:
        return self._text


class JMatcher(JObject):
    def __init__(self, pat: re.Pattern[str], text: str):
        self._pat = pat
        self._text = text
        self._match: re.Match[str] | None = None
        self._pos = 0
        self._copied = 0

    def matches(self) -> bool:
        return self._found(self._pat.fullmatch(self._text))

    def lookingAt(self) -> bool:
        return self._found(self._pat.match(self._text))

    def _found(self, m: re.Match[str] | None) -> bool:
        self._match = m
        if m is not None:
            self._pos = m.end() + (m.end() == m.start())
        return m is not None

    def find(self, start: int | None = None) -> bool:
        if start is not None:
            self._pos = start
        if self._pos > len(self._text):
            self._match = None
            return False
        return self._found(self._pat.search(self._text, self._pos))

    def reset(self) -> JMatcher:
        self._match, self._pos, self._copied = None, 0, 0
        return self

    def hitEnd(self) -> bool:
        return _trap("java.util.regex.Matcher#hitEnd")

    def _now(self) -> re.Match[str]:
        if self._match is None:
            raise JIllegalStateException("No match found")
        return self._match

    def group(self, idx: Any = 0) -> str | None:
        m = self._now()
        try:
            return m.group(idx)
        except IndexError:
            if isinstance(idx, str):
                raise JIllegalArgumentException(f"No group with name <{idx}>") from None
            raise JIndexOutOfBoundsException(f"No group {idx}") from None

    def groupCount(self) -> int:
        return self._pat.groups

    def start(self, idx: Any = 0) -> int:
        return self._now().start(idx)

    def end(self, idx: Any = 0) -> int:
        return self._now().end(idx)

    def replaceAll(self, repl: Any) -> str:
        if isinstance(repl, str):
            return self._pat.sub(lambda m: _expand(m, repl), self._text)
        fn = _fn(repl)

        def one(m: re.Match[str]) -> str:
            made = JMatcher(self._pat, self._text)
            made._match = m
            return _expand(m, fn(made))
        return self._pat.sub(one, self._text)

    def replaceFirst(self, repl: str) -> str:
        return self._pat.sub(lambda m: _expand(m, repl), self._text, count=1)

    def appendReplacement(self, sb: JStringBuilder, repl: str) -> JMatcher:
        m = self._now()
        sb.append(self._text[self._copied:m.start()] + _expand(m, repl))
        self._copied = m.end()
        return self

    def appendTail(self, sb: JStringBuilder) -> JStringBuilder:
        return sb.append(self._text[self._copied:])

    @staticmethod
    def quoteReplacement(text: str) -> str:
        return text.replace("\\", "\\\\").replace("$", "\\$")


class JInputStream(JObject):
    """Minimal base mirroring java.io.InputStream."""

    def _init_fields(self) -> None:
        pass

    def _ctor(self) -> None:
        pass

    def read(self, b: Any = None, off: int | None = None, length: int | None = None) -> int:
        if b is None:
            return -1
        if off is None and length is None:
            return self.read(b, 0, len(b))
        start = _i32(off or 0)
        count = _i32(length or 0)
        if start < 0 or count < 0 or start > len(b) or start + count > len(b):
            raise JIndexOutOfBoundsException("read bounds out of range")
        if count == 0:
            return 0
        first = self.read()
        if first == -1:
            return -1
        b[start] = _i8(first)
        n = 1
        while n < count:
            nxt = self.read()
            if nxt == -1:
                break
            b[start + n] = _i8(nxt)
            n += 1
        return n

    def readAllBytes(self) -> JArray:
        out: list[int] = []
        while True:
            ch = self.read()
            if ch == -1:
                break
            out.append(_i8(ch))
        return JArray(out, "byte")

    def readNBytes(self, n: int) -> JArray:
        limit = _i32(n)
        if limit < 0:
            raise JIllegalArgumentException("n < 0")
        out: list[int] = []
        while len(out) < limit:
            ch = self.read()
            if ch == -1:
                break
            out.append(_i8(ch))
        return JArray(out, "byte")

    def skip(self, n: int) -> int:
        todo = _i64(n)
        if todo <= 0:
            return 0
        skipped = 0
        while skipped < todo:
            if self.read() == -1:
                break
            skipped += 1
        return skipped

    def available(self) -> int:
        return 0

    def mark(self, readlimit: int) -> None:
        pass

    def reset(self) -> None:
        raise JIOException("mark/reset not supported")

    def markSupported(self) -> bool:
        return False

    def close(self) -> None:
        pass


class _Stdin(JInputStream):
    """``System.in``."""

    def read(self, b: Any = None, off: int | None = None, length: int | None = None) -> int:
        if b is not None:
            return JInputStream.read(self, b, off, length)
        got = sys.stdin.buffer.read(1)
        return got[0] if got else -1

    def _line(self) -> bytes:
        return sys.stdin.buffer.readline()


class JReader(JObject):
    """A source of text. ``_line`` gives the next line with its end, or as much as there is."""

    def _line(self) -> str:
        raise NotImplementedError

    def __init__(self) -> None:
        self._rest = ""
        self._open = True

    def _more(self) -> bool:
        """Whether there is text to read, after getting the next line if there was none."""
        if not self._open:
            raise JIOException("Stream closed")
        if not self._rest:
            self._rest = self._line()
        return self._rest != ""

    def read(self, buf: Any = None, off: int = 0, length: int | None = None) -> int:
        if buf is None:
            if not self._more():
                return -1
            c, self._rest = self._rest[0], self._rest[1:]
            return ord(c)
        count = len(buf) - off if length is None else length
        if off < 0 or count < 0 or off + count > len(buf):
            raise JIndexOutOfBoundsException()
        done = 0
        while done < count and self._more():
            part = self._rest[:count - done]
            buf[off + done:off + done + len(part)] = map(ord, part)
            self._rest = self._rest[len(part):]
            done += len(part)
        return done or (0 if count == 0 else -1)

    def ready(self) -> bool:
        return self._more()

    def close(self) -> None:
        self._open = False


class JStringReader(JReader):
    def __init__(self, text: str):
        super().__init__()
        self._rest = _nvl_check(text)

    def _line(self) -> str:
        return ""


class JInputStreamReader(JReader):
    """Bytes as UTF-8 text, in which a character of more than 16 bits is two."""

    def __init__(self, source: Any, _charset: Any = None):
        super().__init__()
        self._source = source

    def _line(self) -> str:
        if isinstance(self._source, _Stdin):
            data = self._source._line()
        else:
            data = bytes(b & 255 for b in self._source.readAllBytes())
        return data.decode("utf-8", "replace")


class JBufferedReader(JReader):
    def __init__(self, source: Any, _size: int = 0):
        super().__init__()
        self._source = source

    def _line(self) -> str:
        source = self._source
        text = source._rest or source._line()
        source._rest = ""
        return text

    def readLine(self) -> str | None:
        if not self._more():
            return None
        while True:
            end = re.search(r"\r\n|\n|\r(?!$)", self._rest)
            if end:
                line, self._rest = self._rest[:end.start()], self._rest[end.end():]
                return line
            more = self._line()
            if not more:
                line, self._rest = self._rest.removesuffix("\r"), ""
                return line
            self._rest += more

    def lines(self) -> Any:
        return JStream(iter(self.readLine, None))

    def close(self) -> None:
        self._open = False
        self._source.close()


class JScanner(JObject):
    """``Scanner`` over words and lines, with its default delimiter."""

    _SPACE = re.compile(r"[\s\x1c-\x1f]*")
    _LINE = re.compile(r"\r\n|[\n\r\u2028\u2029\x85]")

    def __init__(self, source: Any, _charset: Any = None):
        self._rest = source if isinstance(source, str) else ""
        self._reader = None if isinstance(source, str) else source if isinstance(source, JReader) else JInputStreamReader(source)
        self._open = True

    def _fill(self) -> bool:
        if self._reader is None or not self._reader._more():
            return False
        self._rest += self._reader._rest
        self._reader._rest = ""
        return True

    def _peek(self) -> tuple[str, int] | None:
        """The next word and where it ends."""
        if not self._open:
            raise JIllegalStateException("Scanner closed")
        while True:
            start = self._SPACE.match(self._rest).end()
            word = re.compile(r"[^\s\x1c-\x1f]+").match(self._rest, start)
            if word and word.end() < len(self._rest) or not self._fill():
                return (word[0], word.end()) if word else None

    def _value(self, parse: Any, name: str) -> Any:
        found = self._peek()
        if found is None:
            raise JNoSuchElementException()
        try:
            value = parse(found[0])
        except JNumberFormatException as e:
            raise JInputMismatchException(e.getMessage()) from None
        except ValueError:
            raise JInputMismatchException() from None
        self._rest = self._rest[found[1]:]
        return value

    def _whole(self, bits: int, radix: int = 10) -> Any:
        def parse(word: str) -> int:
            if not re.fullmatch(r"[+-]?(\d+|\d{1,3}(,\d{3})+)", word):
                raise ValueError
            value = int(word.replace(",", ""), radix)
            if not -1 << (bits - 1) <= value < 1 << (bits - 1):
                raise JNumberFormatException(f'For input string: "{word}"')
            return value
        return parse

    @staticmethod
    def _decimal(word: str) -> float:
        if not re.fullmatch(r"[+-]?((\d+|\d{1,3}(,\d{3})+)\.?\d*|\.\d+)([eE][+-]?\d+)?|[+-]?(NaN|Infinity)", word):
            raise ValueError
        return float(word.replace(",", ""))

    @staticmethod
    def _truth(word: str) -> bool:
        if word.lower() not in ("true", "false"):
            raise ValueError
        return word.lower() == "true"

    def _fits(self, parse: Any) -> bool:
        found = self._peek()
        try:
            return found is not None and parse(found[0]) is not None
        except (ValueError, JNumberFormatException):
            return False

    def next(self) -> str:
        return self._value(str, "")

    def nextInt(self, radix: int = 10) -> int:
        return self._value(self._whole(32, radix), "int")

    def nextLong(self) -> int:
        return self._value(self._whole(64), "long")

    def nextShort(self) -> int:
        return self._value(self._whole(16), "short")

    def nextByte(self) -> int:
        return self._value(self._whole(8), "byte")

    def nextDouble(self) -> float:
        return self._value(self._decimal, "double")

    def nextFloat(self) -> float:
        return _f32(self._value(self._decimal, "float"))

    def nextBoolean(self) -> bool:
        return self._value(self._truth, "boolean")

    def hasNext(self) -> bool:
        return self._peek() is not None

    def hasNextInt(self) -> bool:
        return self._fits(self._whole(32))

    def hasNextLong(self) -> bool:
        return self._fits(self._whole(64))

    def hasNextDouble(self) -> bool:
        return self._fits(self._decimal)

    def hasNextBoolean(self) -> bool:
        return self._fits(self._truth)

    def hasNextLine(self) -> bool:
        if not self._open:
            raise JIllegalStateException("Scanner closed")
        return self._rest != "" or self._fill()

    def nextLine(self) -> str:
        if not self.hasNextLine():
            raise JNoSuchElementException("No line found")
        while True:
            end = self._LINE.search(self._rest)
            if end and (end[0] != "\r" or end.end() < len(self._rest)) or not self._fill():
                break
        if end is None:
            line, self._rest = self._rest, ""
        else:
            line, self._rest = self._rest[:end.start()], self._rest[end.end():]
        return line

    def close(self) -> None:
        self._open = False


class JFilterInputStream(JInputStream):
    """Minimal base mirroring java.io.FilterInputStream."""

    def _init_fields(self) -> None:
        self.in_: Any = None

    def _ctor(self, inp: Any) -> None:
        self.in_ = inp

    def read(self, b: Any = None, off: int | None = None, length: int | None = None) -> int:
        if self.in_ is None:
            raise JNullPointerException("underlying InputStream is null")
        if b is None:
            return self.in_.read()
        if off is None and length is None:
            return self.read(b, 0, len(b))
        return self.in_.read(b, off, length)

    def skip(self, n: int) -> int:
        return self.in_.skip(n)

    def available(self) -> int:
        return self.in_.available()

    def mark(self, readlimit: int) -> None:
        self.in_.mark(readlimit)

    def reset(self) -> None:
        self.in_.reset()

    def markSupported(self) -> bool:
        return self.in_.markSupported()

    def close(self) -> None:
        if self.in_ is not None:
            self.in_.close()


class JOutputStream(JObject):
    """Minimal base mirroring java.io.OutputStream."""

    def _init_fields(self) -> None:
        pass

    def _ctor(self) -> None:
        pass

    def write(self, b: Any, off: int | None = None, length: int | None = None) -> None:
        if isinstance(b, int):
            raise JIOException("OutputStream.write(int) not implemented")
        if off is None and length is None:
            self.write(b, 0, len(b))
            return
        start = _i32(off or 0)
        count = _i32(length or 0)
        if start < 0 or count < 0 or start > len(b) or start + count > len(b):
            raise JIndexOutOfBoundsException("write bounds out of range")
        for idx in range(start, start + count):
            self.write(int(b[idx]))

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class JFilterOutputStream(JOutputStream):
    """Minimal base mirroring java.io.FilterOutputStream."""

    def _init_fields(self) -> None:
        self.out: Any = None

    def _ctor(self, out: Any) -> None:
        self.out = out

    def write(self, b: Any, off: int | None = None, length: int | None = None) -> None:
        if self.out is None:
            raise JNullPointerException("underlying OutputStream is null")
        if isinstance(b, int):
            self.out.write(b)
        else:
            super().write(b, off, length)

    def flush(self) -> None:
        if self.out is not None:
            self.out.flush()

    def close(self) -> None:
        if self.out is not None:
            try:
                self.flush()
            finally:
                self.out.close()


class JByteArrayOutputStream(JOutputStream):
    def __init__(self, size: int = 32):
        self._buf = io.BytesIO()

    def write(self, b: Any, off: int | None = None, length: int | None = None) -> None:
        if isinstance(b, int):
            self._buf.write(bytes([b & 0xFF]))
        else:
            raw = bytes((int(x) & 0xFF) for x in b)
            if off is not None and length is not None:
                raw = raw[_i32(off):_i32(off) + _i32(length)]
            self._buf.write(raw)

    def toByteArray(self) -> JArray:
        return JArray([_i8(x) for x in self._buf.getvalue()], "byte")

    def toString(self, charset: Any = "UTF-8") -> str:
        return self._buf.getvalue().decode(_charset_name(charset), errors="replace")

    def size(self) -> int:
        return len(self._buf.getvalue())

    def reset(self) -> None:
        self._buf = io.BytesIO()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class JByteArrayInputStream(JInputStream):
    def __init__(self, data: JArray, off: int = 0, length: int | None = None):
        raw = bytes((int(x) & 0xFF) for x in data)
        if length is not None:
            raw = raw[_i32(off):_i32(off) + _i32(length)]
        self._data = raw
        self._pos = 0
        self._mark = 0

    def read(self, b: Any = None, off: int | None = None, length: int | None = None) -> int:
        if b is None:
            if self._pos >= len(self._data):
                return -1
            val = self._data[self._pos]
            self._pos += 1
            return val
        if off is None and length is None:
            return self.read(b, 0, len(b))
        start = _i32(off or 0)
        count = _i32(length or 0)
        if start < 0 or count < 0 or start > len(b) or start + count > len(b):
            raise JIndexOutOfBoundsException("read bounds out of range")
        if self._pos >= len(self._data):
            return -1
        avail = len(self._data) - self._pos
        take = min(count, avail)
        for i in range(take):
            b[start + i] = _i8(self._data[self._pos + i])
        self._pos += take
        return take

    def skip(self, n: int) -> int:
        avail = len(self._data) - self._pos
        step = min(max(0, _i64(n)), avail)
        self._pos += step
        return step

    def available(self) -> int:
        return len(self._data) - self._pos

    def mark(self, readlimit: int) -> None:
        self._mark = self._pos

    def reset(self) -> None:
        self._pos = self._mark

    def markSupported(self) -> bool:
        return True

    def close(self) -> None:
        pass


class JBigInteger(JObject):
    ZERO: JBigInteger
    ONE: JBigInteger
    TWO: JBigInteger
    TEN: JBigInteger

    def __init__(self, val: int | str, radix: int = 10):
        if isinstance(val, str):
            body = val[1:] if val[:1] in ("+", "-") else val
            if not body:
                raise JNumberFormatException("Zero length BigInteger")
            if any(JCharacter.digit(ord(c), radix) < 0 for c in body):
                raise JNumberFormatException(f'For input string: "{val}"')
            val = int(val, radix)
        self._v = int(val)

    @staticmethod
    def valueOf(val: int) -> JBigInteger:
        return JBigInteger(val)

    def add(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v + o._v)

    def subtract(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v - o._v)

    def multiply(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v * o._v)

    def divideAndRemainder(self, o: JBigInteger) -> JArray:
        if o._v == 0:
            raise JArithmeticException("BigInteger divide by zero")
        q, r = divmod(abs(self._v), abs(o._v))
        return JArray([JBigInteger(-q if (self._v < 0) != (o._v < 0) else q), JBigInteger(-r if self._v < 0 else r)])

    def divide(self, o: JBigInteger) -> JBigInteger:
        return self.divideAndRemainder(o)[0]

    def remainder(self, o: JBigInteger) -> JBigInteger:
        return self.divideAndRemainder(o)[1]

    def _modulus(self, o: JBigInteger) -> int:
        if o._v <= 0:
            raise JArithmeticException("BigInteger: modulus not positive")
        return o._v

    def mod(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v % self._modulus(o))

    def modPow(self, e: JBigInteger, m: JBigInteger) -> JBigInteger:
        try:
            return JBigInteger(pow(self._v, e._v, self._modulus(m)))
        except ValueError:
            raise JArithmeticException("BigInteger not invertible.") from None

    def modInverse(self, m: JBigInteger) -> JBigInteger:
        return self.modPow(JBigInteger(-1), m)

    def pow(self, exp: int) -> JBigInteger:
        if exp < 0:
            raise JArithmeticException("Negative exponent")
        return JBigInteger(self._v ** exp)

    def gcd(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(math.gcd(self._v, o._v))

    def sqrt(self) -> JBigInteger:
        if self._v < 0:
            raise JArithmeticException("Negative BigInteger")
        return JBigInteger(math.isqrt(self._v))

    def isProbablePrime(self, certainty: int) -> bool:
        n = abs(self._v)
        if certainty <= 0 or n == 2:
            return True
        if n < 2 or n % 2 == 0:
            return False
        d, s = n - 1, 0
        while d % 2 == 0:
            d, s = d // 2, s + 1
        for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41):
            x = pow(a, d, n)
            if a % n == 0 or x in (1, n - 1):
                continue
            for _ in range(s - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                return False
        return True

    def negate(self) -> JBigInteger:
        return JBigInteger(-self._v)

    def abs(self) -> JBigInteger:
        return JBigInteger(abs(self._v))

    def signum(self) -> int:
        return (self._v > 0) - (self._v < 0)

    def max(self, o: JBigInteger) -> JBigInteger:
        return self if self._v > o._v else o

    def min(self, o: JBigInteger) -> JBigInteger:
        return self if self._v < o._v else o

    def shiftLeft(self, n: int) -> JBigInteger:
        return JBigInteger(self._v << n if n >= 0 else self._v >> -n)

    def shiftRight(self, n: int) -> JBigInteger:
        return self.shiftLeft(-n)

    def testBit(self, n: int) -> bool:
        if n < 0:
            raise JArithmeticException("Negative bit address")
        return self._v >> n & 1 == 1

    def bitCount(self) -> int:
        return (self._v if self._v >= 0 else ~self._v).bit_count()

    def and_(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v & o._v)

    def or_(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v | o._v)

    def xor(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v ^ o._v)

    def not_(self) -> JBigInteger:
        return JBigInteger(~self._v)

    def intValue(self) -> int:
        return _i32(self._v)

    def longValue(self) -> int:
        return _i64(self._v)

    def doubleValue(self) -> float:
        try:
            return float(self._v)
        except OverflowError:
            return math.inf if self._v > 0 else -math.inf

    def compareTo(self, o: JBigInteger) -> int:
        return (self._v > o._v) - (self._v < o._v)

    def equals(self, o: Any) -> bool:
        return isinstance(o, JBigInteger) and self._v == o._v

    def hashCode(self) -> int:
        mag, h, words = abs(self._v), 0, []
        while mag:
            words.append(mag & 0xFFFFFFFF)
            mag >>= 32
        for w in reversed(words):
            h = (31 * h + w) & 0xFFFFFFFF
        return _i32(h * self.signum())

    def bitLength(self) -> int:
        return (self._v if self._v >= 0 else ~self._v).bit_length()

    def toByteArray(self) -> JArray:
        raw = self._v.to_bytes(self.bitLength() // 8 + 1, "big", signed=True)
        return JArray([_i8(b) for b in raw], "byte")

    def toString(self, radix: int = 10) -> str:
        return _digits(self._v, radix)


JBigInteger.ZERO = JBigInteger(0)
JBigInteger.ONE = JBigInteger(1)
JBigInteger.TWO = JBigInteger(2)
JBigInteger.TEN = JBigInteger(10)


class _PrintStream:
    def __init__(self, stream: Any):
        # A Windows console page or a C locale cannot print most text.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
        self._stream = stream

    def println(self, x: Any = "") -> None:
        self._stream.write((x if type(x) is str else _jstr(x)) + "\n")

    def print(self, x: Any = "") -> None:
        self._stream.write(_pairs(_jstr(x)))

    def printf(self, fmt: str, *args: Any) -> _PrintStream:
        self._stream.write(_pairs(_jstr_format(fmt, *args)))
        return self

    def write(self, b: int) -> None:
        self._stream.write(chr(b & 0xFF))

    def flush(self) -> None:
        self._stream.flush()


class JSystem:
    out = _PrintStream(sys.stdout)
    err = _PrintStream(sys.stderr)
    in_ = _Stdin()

    @staticmethod
    def arraycopy(src: JArray, sp: int, dst: JArray, dp: int, ln: int) -> None:
        _arraycopy(src, sp, dst, dp, ln)

    @staticmethod
    def identityHashCode(x: Any) -> int:
        return _i32(id(x))

    @staticmethod
    def currentTimeMillis() -> int:
        return _i64(int(time.time() * 1000))

    @staticmethod
    def nanoTime() -> int:
        return _i64(time.monotonic_ns())

    @staticmethod
    def exit(code: int) -> None:
        raise SystemExit(_i32(code))


# ---- Streams & Collectors -----------------------------------------------------------------

class JStream(JObject):
    """A lazy sequence: like in Java, elements go through the whole chain one at a time."""

    _optional: Any = JOptional

    def __init__(self, items: Any = ()):
        self._it: Any = items
        self._used = False

    def _items(self) -> Any:
        if self._used:
            raise JIllegalStateException("stream has already been operated upon or closed")
        self._used = True
        return iter(self._it)

    def __iter__(self):
        return self._items()

    @staticmethod
    def of(*items: Any) -> JStream:
        if len(items) == 1 and isinstance(items[0], JArray):
            arr = items[0]
            kind = _STREAM_KINDS.get(arr.elem_kind, JStream)
            return kind(list(arr))
        return JStream(items)

    @staticmethod
    def empty() -> JStream:
        return JStream()

    @staticmethod
    def concat(a: JStream, b: JStream) -> JStream:
        return JStream(itertools.chain(a._items(), b._items()))

    @classmethod
    def iterate(cls, seed: Any, *fns: Any) -> JStream:
        def run() -> Any:
            x = seed
            step = _fn(fns[-1])
            more = _fn(fns[0]) if len(fns) == 2 else None
            while more is None or more(x):
                yield x
                x = step(x)
        return cls(run())

    @classmethod
    def generate(cls, fn: Any) -> JStream:
        make = _fn(fn)
        return cls(make() for _ in itertools.count())

    def _next(self, items: Any) -> JStream:
        return type(self)(items)

    def filter(self, pred: Any) -> JStream:
        return self._next(filter(_fn(pred), self._items()))

    def map(self, fn: Any) -> JStream:
        return self._next(map(_fn(fn), self._items()))

    def mapToObj(self, fn: Any) -> JStream:
        return JStream(map(_fn(fn), self._items()))

    def mapToInt(self, fn: Any) -> JIntStream:
        return JIntStream(map(_fn(fn), self._items()))

    def mapToLong(self, fn: Any) -> JLongStream:
        return JLongStream(map(_fn(fn), self._items()))

    def mapToDouble(self, fn: Any) -> JDoubleStream:
        return JDoubleStream(float(x) for x in map(_fn(fn), self._items()))

    def flatMap(self, fn: Any) -> JStream:
        fn = _fn(fn)
        return self._next(x for part in self._items() for x in (fn(part) or ()))

    def peek(self, fn: Any) -> JStream:
        fn = _fn(fn)

        def run(items: Any) -> Any:
            for x in items:
                fn(x)
                yield x
        return self._next(run(self._items()))

    def distinct(self) -> JStream:
        def run(items: Any) -> Any:
            seen = set()
            for x in items:
                if x not in seen:
                    seen.add(x)
                    yield x
        return self._next(run(self._items()))

    def sorted(self, cmp: Any = None) -> JStream:
        def run(items: Any) -> Any:
            values = list(items)
            _sort(values, cmp)
            yield from values
        return self._next(run(self._items()))

    def limit(self, n: int) -> JStream:
        if n < 0:
            raise JIllegalArgumentException(str(n))
        return self._next(itertools.islice(self._items(), n))

    def skip(self, n: int) -> JStream:
        if n < 0:
            raise JIllegalArgumentException(str(n))
        return self._next(itertools.islice(self._items(), n, None))

    def takeWhile(self, pred: Any) -> JStream:
        return self._next(itertools.takewhile(_fn(pred), self._items()))

    def dropWhile(self, pred: Any) -> JStream:
        return self._next(itertools.dropwhile(_fn(pred), self._items()))

    def boxed(self) -> JStream:
        return JStream(self._items())

    def sequential(self) -> JStream:
        return self

    def iterator(self) -> JIterator:
        return JIterator(JList(self._items()))

    def forEach(self, fn: Any) -> None:
        fn = _fn(fn)
        for x in self._items():
            fn(x)

    forEachOrdered = forEach

    def count(self) -> int:
        return sum(1 for _ in self._items())

    def anyMatch(self, pred: Any) -> bool:
        return any(map(_fn(pred), self._items()))

    def allMatch(self, pred: Any) -> bool:
        return all(map(_fn(pred), self._items()))

    def noneMatch(self, pred: Any) -> bool:
        return not any(map(_fn(pred), self._items()))

    def findFirst(self) -> JOptional:
        for x in self._items():
            return self._optional(x) if type(self) is not JStream else JOptional.of(x)
        return self._optional()

    findAny = findFirst

    def reduce(self, *args: Any) -> Any:
        items = self._items()
        if len(args) == 1:
            fn = _fn(args[0])
            for acc in items:
                for x in items:
                    acc = fn(acc, x)
                return self._optional(acc)
            return self._optional()
        acc, fn = args[0], _fn(args[1])
        for x in items:
            acc = fn(acc, x)
        return acc

    def min(self, cmp: Any = None) -> JOptional:
        return self._best(_jcmp if cmp is None else _fn(cmp), -1)

    def max(self, cmp: Any = None) -> JOptional:
        return self._best(_jcmp if cmp is None else _fn(cmp), 1)

    def _best(self, cmp: Any, sign: int) -> JOptional:
        items = self._items()
        for best in items:
            for x in items:
                c = cmp(best, x) * sign
                if c < 0:
                    best = x
            return self._optional(best)
        return self._optional()

    def toArray(self, make: Any = None) -> JArray:
        return JArray(self._items(), {JIntStream: "int", JLongStream: "long", JDoubleStream: "double"}.get(type(self), "ref"))

    def toList(self) -> JList:
        return JImmutableList(self._items())

    def collect(self, collector: Any, *more: Any) -> Any:
        if more:
            box, add = _fn(collector)(), _fn(more[0])
            for x in self._items():
                add(box, x)
            return box
        return collector(self._items())


class _NumberStream(JStream):
    def average(self) -> JOptionalDouble:
        values = list(self._items())
        if not values:
            return JOptionalDouble()
        return JOptionalDouble((_double_sum(values) if isinstance(self, JDoubleStream) else float(_i64(sum(values)))) / len(values))

    def asDoubleStream(self) -> JDoubleStream:
        return JDoubleStream(map(float, self._items()))

    def summaryStatistics(self) -> JStatistics:
        return JStatistics(list(self._items()), type(self))


class JIntStream(_NumberStream):
    _optional = JOptionalInt

    @staticmethod
    def of(*items: Any) -> JIntStream:
        return JIntStream(items[0] if len(items) == 1 and isinstance(items[0], JArray) else items)

    @classmethod
    def range(cls, start: int, end: int) -> JIntStream:
        return cls(range(start, end))

    @classmethod
    def rangeClosed(cls, start: int, end: int) -> JIntStream:
        return cls(range(start, end + 1))

    def sum(self) -> int:
        return _i32(sum(self._items()))

    def asLongStream(self) -> JLongStream:
        return JLongStream(self._items())


class JLongStream(_NumberStream):
    _optional = JOptionalLong

    @staticmethod
    def of(*items: Any) -> JLongStream:
        return JLongStream(items[0] if len(items) == 1 and isinstance(items[0], JArray) else items)

    range = classmethod(JIntStream.range.__func__)
    rangeClosed = classmethod(JIntStream.rangeClosed.__func__)

    def boxed(self) -> JStream:
        return JStream(map(JLongBox, self._items()))

    def sum(self) -> int:
        return _i64(sum(self._items()))


def _double_sum(values: Any) -> float:
    """Kahan summation, as ``DoubleStream.sum`` does it."""
    total = comp = simple = 0.0
    for x in values:
        simple += x
        y = x - comp
        t = total + y
        comp = (t - total) - y
        total = t
    # JDK 17 subtracts the compensation (JDK-8214761)
    result = total - comp
    return simple if result != result and math.isinf(simple) else result


class JDoubleStream(_NumberStream):
    _optional = JOptionalDouble

    @staticmethod
    def of(*items: Any) -> JDoubleStream:
        return JDoubleStream(items[0] if len(items) == 1 and isinstance(items[0], JArray) else items)

    def sum(self) -> float:
        return _double_sum(self._items())


_STREAM_KINDS = {"int": JIntStream, "long": JLongStream, "double": JDoubleStream}


class JStatistics(JObject):
    def __init__(self, values: list[Any], kind: Any):
        self._n, self._kind = len(values), kind
        double = kind is JDoubleStream
        self._sum = _double_sum(values) if double else _i64(sum(values))
        low, high = (math.inf, -math.inf) if double else (_INT_MAX, _INT_MIN) if kind is JIntStream else (_LONG_MAX, _LONG_MIN)
        self._min, self._max = functools.reduce(JMath.min, values, low), functools.reduce(JMath.max, values, high)

    def getCount(self) -> int:
        return self._n

    def getSum(self) -> Any:
        return self._sum

    def getMin(self) -> Any:
        return self._min

    def getMax(self) -> Any:
        return self._max

    def getAverage(self) -> float:
        return self._sum / self._n if self._n else 0.0

    def toString(self) -> str:
        name = self._kind.__name__[1:-6]
        if name == "Double":
            nums = [_fixed_signed(x) for x in (self._sum, self._min, self.getAverage(), self._max)]
        else:
            nums = [str(self._sum), str(self._min), _fixed_signed(self.getAverage()), str(self._max)]
        return f"{name}SummaryStatistics{{count={self._n}, sum={nums[0]}, min={nums[1]}, average={nums[2]}, max={nums[3]}}}"


def _fixed_signed(x: float) -> str:
    return _jstr_format("%f", x)


class JCollectors:
    """Each collector is a function from the elements to the result."""

    @staticmethod
    def toList() -> Any:
        return JList

    @staticmethod
    def toUnmodifiableList() -> Any:
        return _list_of

    @staticmethod
    def toSet() -> Any:
        def run(items: Any) -> JSet:
            made = JSet()
            for x in items:
                made.add_val(x)
            return made
        return run

    @staticmethod
    def toCollection(make: Any) -> Any:
        def run(items: Any) -> Any:
            made = _fn(make)()
            for x in items:
                made.add_val(x)
            return made
        return run

    @staticmethod
    def toMap(key: Any, value: Any, merge: Any = None, make: Any = None) -> Any:
        key, value = _fn(key), _fn(value)

        def run(items: Any) -> JMap:
            made = JMap() if make is None else _fn(make)()
            for x in items:
                k, v = key(x), value(x)
                if v is None:
                    raise JNullPointerException()
                if merge is not None:
                    made.merge(k, v, merge)
                elif made.get(k) is not None:
                    raise JIllegalStateException(f"Duplicate key {_jstr(k)} (attempted merging values {_jstr(made.get(k))} and {_jstr(v)})")
                else:
                    made.put(k, v)
            return made
        return run

    @staticmethod
    def joining(delimiter: Any = "", prefix: Any = "", suffix: Any = "") -> Any:
        return lambda items: _jstr(prefix) + _jstr(delimiter).join(map(_jstr, items)) + _jstr(suffix)

    @staticmethod
    def counting() -> Any:
        return lambda items: JLongBox(sum(1 for _ in items))

    @staticmethod
    def summingInt(fn: Any) -> Any:
        return lambda items: _i32(sum(map(_fn(fn), items)))

    @staticmethod
    def summingLong(fn: Any) -> Any:
        return lambda items: JLongBox(_i64(sum(map(_fn(fn), items))))

    @staticmethod
    def summingDouble(fn: Any) -> Any:
        return lambda items: _double_sum(map(_fn(fn), items))

    @staticmethod
    def averagingInt(fn: Any) -> Any:
        def run(items: Any) -> float:
            values = list(map(_fn(fn), items))
            return sum(values) / len(values) if values else 0.0
        return run

    averagingLong = averagingInt

    @staticmethod
    def averagingDouble(fn: Any) -> Any:
        def run(items: Any) -> float:
            values = list(map(_fn(fn), items))
            return _double_sum(values) / len(values) if values else 0.0
        return run

    @staticmethod
    def minBy(cmp: Any) -> Any:
        return lambda items: JStream(items).min(cmp)

    @staticmethod
    def maxBy(cmp: Any) -> Any:
        return lambda items: JStream(items).max(cmp)

    @staticmethod
    def mapping(fn: Any, downstream: Any) -> Any:
        return lambda items: downstream(map(_fn(fn), items))

    @staticmethod
    def filtering(pred: Any, downstream: Any) -> Any:
        return lambda items: downstream(filter(_fn(pred), items))

    @staticmethod
    def reducing(*args: Any) -> Any:
        if len(args) == 3:
            return lambda items: JStream(map(_fn(args[1]), items)).reduce(args[0], args[2])
        return lambda items: JStream(items).reduce(*args)

    @staticmethod
    def collectingAndThen(downstream: Any, fn: Any) -> Any:
        return lambda items: _fn(fn)(downstream(items))

    @staticmethod
    def groupingBy(classifier: Any, *rest: Any) -> Any:
        classify = _fn(classifier)
        make, downstream = rest if len(rest) == 2 else (JMap, rest[0] if rest else JList)

        def run(items: Any) -> JMap:
            made = _fn(make)()
            for x in items:
                k = classify(x)
                if k is None:
                    raise JNullPointerException("element cannot be mapped to a null key")
                made.computeIfAbsent(k, lambda _k: []).append(x)
            for k in list(made._keys()):
                made.put(k, downstream(iter(made.get(k))))
            return made
        return run

    @staticmethod
    def partitioningBy(pred: Any, downstream: Any = JList) -> Any:
        def run(items: Any) -> JMap:
            parts: dict[bool, list[Any]] = {False: [], True: []}
            for x in items:
                parts[bool(_fn(pred)(x))].append(x)
            made = JLinkedMap()
            for k, v in parts.items():
                made.put(k, downstream(iter(v)))
            return made
        return run


# ---- ByteBuffer & ByteOrder ---------------------------------------------------------------

class JByteOrder:
    BIG_ENDIAN = ">"
    LITTLE_ENDIAN = "<"


class JByteBuffer(JObject):
    def __init__(self, buf: bytearray, offset: int = 0, length: int | None = None):
        self._buf = buf
        self._pos = offset
        self._lim = len(buf) if length is None else (offset + length)
        self._endian = ">"

    @staticmethod
    def allocate(capacity: int) -> JByteBuffer:
        return JByteBuffer(bytearray(max(0, _i32(capacity))))

    @staticmethod
    def wrap(arr: JArray, offset: int = 0, length: int | None = None) -> JByteBuffer:
        raw = bytearray((int(b) & 0xFF) for b in arr)
        return JByteBuffer(raw, _i32(offset), None if length is None else _i32(length))

    def order(self, endian: str | None = None) -> Any:
        if endian is None:
            return self._endian
        self._endian = endian
        return self

    def position(self, new_pos: int | None = None) -> Any:
        if new_pos is None:
            return self._pos
        self._pos = _i32(new_pos)
        return self

    def limit(self, new_lim: int | None = None) -> Any:
        if new_lim is None:
            return self._lim
        self._lim = _i32(new_lim)
        return self

    def remaining(self) -> int:
        return max(0, self._lim - self._pos)

    def hasRemaining(self) -> bool:
        return self._pos < self._lim

    def flip(self) -> JByteBuffer:
        self._lim = self._pos
        self._pos = 0
        return self

    def rewind(self) -> JByteBuffer:
        self._pos = 0
        return self

    def clear(self) -> JByteBuffer:
        self._pos = 0
        self._lim = len(self._buf)
        return self

    def array(self) -> JArray:
        return JArray([_i8(b) for b in self._buf], "byte")

    def hasArray(self) -> bool:
        return True

    def _put_raw(self, data: bytes) -> JByteBuffer:
        end = self._pos + len(data)
        self._buf[self._pos:end] = data
        self._pos = end
        return self

    def _get_raw(self, n: int) -> bytes:
        data = bytes(self._buf[self._pos:self._pos + n])
        self._pos += n
        return data

    def put_byte(self, b: int) -> JByteBuffer:
        return self._put_raw(bytes([int(b) & 0xFF]))

    def put_bytes(self, arr: JArray, off: int = 0, length: int | None = None) -> JByteBuffer:
        raw = bytes((int(b) & 0xFF) for b in arr)
        if length is not None:
            raw = raw[_i32(off):_i32(off) + _i32(length)]
        return self._put_raw(raw)

    def get_byte(self, index: int | None = None) -> int:
        if index is not None:
            return _i8(self._buf[_i32(index)])
        return _i8(self._get_raw(1)[0])

    def putShort(self, v: int) -> JByteBuffer:
        return self._put_raw(struct.pack(self._endian + "h", _i16(v)))

    def getShort(self) -> int:
        return struct.unpack(self._endian + "h", self._get_raw(2))[0]

    def putInt(self, v: int) -> JByteBuffer:
        return self._put_raw(struct.pack(self._endian + "i", _i32(v)))

    def getInt(self) -> int:
        return struct.unpack(self._endian + "i", self._get_raw(4))[0]

    def putLong(self, v: int) -> JByteBuffer:
        return self._put_raw(struct.pack(self._endian + "q", _i64(v)))

    def getLong(self) -> int:
        return struct.unpack(self._endian + "q", self._get_raw(8))[0]

    def putFloat(self, v: float) -> JByteBuffer:
        return self._put_raw(struct.pack(self._endian + "f", float(v)))

    def getFloat(self) -> float:
        return struct.unpack(self._endian + "f", self._get_raw(4))[0]

    def putDouble(self, v: float) -> JByteBuffer:
        return self._put_raw(struct.pack(self._endian + "d", float(v)))

    def getDouble(self) -> float:
        return struct.unpack(self._endian + "d", self._get_raw(8))[0]


class JCharset(JObject):
    def __init__(self, name: str):
        self._name = str(name)

    @staticmethod
    def defaultCharset() -> JCharset:
        return JCharset("UTF-8")

    @staticmethod
    def forName(name: str) -> JCharset:
        if name is None:
            raise JIllegalArgumentException("Null charset name")
        return JCharset(name)

    def name(self) -> str:
        return self._name

    def toString(self) -> str:
        return self._name

    def __str__(self) -> str:
        return self._name

    def equals(self, other: Any) -> bool:
        return isinstance(other, JCharset) and self._name.upper() == other._name.upper()


# ---- MessageDigest, Base64, CRC32, Adler32 ------------------------------------------------

class JMessageDigest(JObject):
    _ALGS = {"MD5": "md5", "SHA-1": "sha1", "SHA1": "sha1", "SHA-256": "sha256", "SHA256": "sha256", "SHA-512": "sha512", "SHA512": "sha512"}

    def __init__(self, name: str):
        alg = self._ALGS.get(name.upper())
        if not alg:
            _trap(f"java.security.MessageDigest#{name}")
        self._alg = alg
        self._h = hashlib.new(alg)

    @staticmethod
    def getInstance(name: str) -> JMessageDigest:
        return JMessageDigest(name)

    def update(self, data: Any, off: int = 0, length: int | None = None) -> None:
        if isinstance(data, int):
            self._h.update(bytes([data & 0xFF]))
        else:
            raw = bytes((int(b) & 0xFF) for b in data)
            if length is not None:
                raw = raw[_i32(off):_i32(off) + _i32(length)]
            self._h.update(raw)

    def digest(self, data: Any = None) -> JArray:
        if data is not None:
            self.update(data)
        out = JArray([_i8(b) for b in self._h.digest()], "byte")
        self._h = hashlib.new(self._alg)
        return out

    def reset(self) -> None:
        self._h = hashlib.new(self._alg)


class _JBase64Encoder(JObject):
    def __init__(self, url: bool = False, pad: bool = True):
        self._url = url
        self._pad = pad

    def withoutPadding(self) -> _JBase64Encoder:
        return _JBase64Encoder(self._url, False)

    def encode(self, arr: JArray) -> JArray:
        return _jstr_get_bytes(self.encodeToString(arr), "US-ASCII")

    def encodeToString(self, arr: JArray) -> str:
        raw = bytes((int(b) & 0xFF) for b in arr)
        enc = base64.urlsafe_b64encode(raw) if self._url else base64.b64encode(raw)
        s = enc.decode("ascii")
        return s if self._pad else s.rstrip("=")


class _JBase64Decoder(JObject):
    _STD_RE = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")
    _URL_RE = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")

    def __init__(self, url: bool = False):
        self._url = url

    def decode(self, src: Any) -> JArray:
        import binascii

        try:
            s = src if isinstance(src, str) else bytes((int(b) & 0xFF) for b in src).decode("ascii")
        except UnicodeDecodeError as exc:
            raise JIllegalArgumentException(f"Illegal base64 character: {exc}") from exc
        pattern = self._URL_RE if self._url else self._STD_RE
        if not pattern.match(s):
            raise JIllegalArgumentException("Illegal base64 character")
        if len(s) % 4 == 1:
            raise JIllegalArgumentException("Last unit does not have enough valid bits")
        pad = (-len(s)) % 4
        if pad:
            s += "=" * pad
        try:
            raw = base64.urlsafe_b64decode(s) if self._url else base64.b64decode(s, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise JIllegalArgumentException(str(exc)) from exc
        return JArray([_i8(b) for b in raw], "byte")


class JBase64:
    @staticmethod
    def getEncoder() -> _JBase64Encoder:
        return _JBase64Encoder(False, True)

    @staticmethod
    def getUrlEncoder() -> _JBase64Encoder:
        return _JBase64Encoder(True, True)

    @staticmethod
    def getDecoder() -> _JBase64Decoder:
        return _JBase64Decoder(False)

    @staticmethod
    def getUrlDecoder() -> _JBase64Decoder:
        return _JBase64Decoder(True)


class JCRC32(JObject):
    def __init__(self):
        self._v = 0

    def update(self, data: Any, off: int = 0, length: int | None = None) -> None:
        if isinstance(data, int):
            raw = bytes([data & 0xFF])
        else:
            raw = bytes((int(b) & 0xFF) for b in data)
            if length is not None:
                raw = raw[_i32(off):_i32(off) + _i32(length)]
        self._v = zlib.crc32(raw, self._v) & 0xFFFFFFFF

    def getValue(self) -> int:
        return self._v

    def reset(self) -> None:
        self._v = 0


class JAdler32(JObject):
    def __init__(self):
        self._v = 1

    def update(self, data: Any, off: int = 0, length: int | None = None) -> None:
        if isinstance(data, int):
            raw = bytes([data & 0xFF])
        else:
            raw = bytes((int(b) & 0xFF) for b in data)
            if length is not None:
                raw = raw[_i32(off):_i32(off) + _i32(length)]
        self._v = zlib.adler32(raw, self._v) & 0xFFFFFFFF

    def getValue(self) -> int:
        return self._v

    def reset(self) -> None:
        self._v = 1


# ---- java.time (LocalDate, Instant, Duration) ---------------------------------------------

class JLocalDate(JObject):
    def __init__(self, d: datetime.date):
        self._d = d

    @staticmethod
    def of(year: int, month: int, day: int) -> JLocalDate:
        return JLocalDate(datetime.date(_i32(year), _i32(month), _i32(day)))

    @staticmethod
    def parse(text: str) -> JLocalDate:
        return JLocalDate(datetime.date.fromisoformat(text))

    def plusDays(self, days: int) -> JLocalDate:
        return JLocalDate(self._d + datetime.timedelta(days=_i64(days)))

    def minusDays(self, days: int) -> JLocalDate:
        return JLocalDate(self._d - datetime.timedelta(days=_i64(days)))

    def getYear(self) -> int:
        return self._d.year

    def getMonthValue(self) -> int:
        return self._d.month

    def getDayOfMonth(self) -> int:
        return self._d.day

    def isBefore(self, other: JLocalDate) -> bool:
        return self._d < other._d

    def isAfter(self, other: JLocalDate) -> bool:
        return self._d > other._d

    def toString(self) -> str:
        return self._d.isoformat()


class JDuration(JObject):
    def __init__(self, millis: int):
        self._ms = int(millis)

    @staticmethod
    def ofSeconds(s: int) -> JDuration:
        return JDuration(_i64(s) * 1000)

    @staticmethod
    def ofMillis(ms: int) -> JDuration:
        return JDuration(_i64(ms))

    @staticmethod
    def ofMinutes(m: int) -> JDuration:
        return JDuration(_i64(m) * 60000)

    @staticmethod
    def ofHours(h: int) -> JDuration:
        return JDuration(_i64(h) * 3600000)

    @staticmethod
    def between(a: JInstant, b: JInstant) -> JDuration:
        return JDuration(b._ms - a._ms)

    def toMillis(self) -> int:
        return _i64(self._ms)

    def getSeconds(self) -> int:
        return _i64(self._ms // 1000)

    def plus(self, other: JDuration) -> JDuration:
        return JDuration(self._ms + other._ms)

    def minus(self, other: JDuration) -> JDuration:
        return JDuration(self._ms - other._ms)


class JInstant(JObject):
    def __init__(self, millis: int):
        self._ms = int(millis)

    @staticmethod
    def ofEpochMilli(ms: int) -> JInstant:
        return JInstant(_i64(ms))

    @staticmethod
    def ofEpochSecond(sec: int) -> JInstant:
        return JInstant(_i64(sec) * 1000)

    def toEpochMilli(self) -> int:
        return _i64(self._ms)

    def getEpochSecond(self) -> int:
        return _i64(self._ms // 1000)

    def plusSeconds(self, sec: int) -> JInstant:
        return JInstant(self._ms + _i64(sec) * 1000)

    def plusMillis(self, ms: int) -> JInstant:
        return JInstant(self._ms + _i64(ms))

    def toString(self) -> str:
        dt = datetime.datetime.fromtimestamp(self._ms / 1000.0, tz=datetime.timezone.utc)
        if self._ms % 1000 == 0:
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{self._ms % 1000:03d}Z"


# ---- BigDecimal & RoundingMode ------------------------------------------------------------

class JRoundingMode:
    HALF_UP = "HALF_UP"
    HALF_EVEN = "HALF_EVEN"
    HALF_DOWN = "HALF_DOWN"
    FLOOR = "FLOOR"
    CEILING = "CEILING"
    UP = "UP"
    DOWN = "DOWN"
    UNNECESSARY = "UNNECESSARY"


def _round_div(a: int, b: int, mode: str) -> int:
    """``a / b`` as an integer, rounded as ``mode`` says."""
    negative = (a < 0) != (b < 0)
    q, r = divmod(abs(a), abs(b))
    if r:
        if mode == "UNNECESSARY":
            raise JArithmeticException("Rounding necessary")
        half = 2 * r - abs(b)
        up = {"UP": True, "DOWN": False, "FLOOR": negative, "CEILING": not negative}.get(mode)
        if up is None:
            up = half > 0 or half == 0 and (mode == "HALF_UP" or mode == "HALF_EVEN" and q % 2 == 1)
        q += up
    return -q if negative else q


class JBigDecimal(JObject):
    """An unscaled integer and a scale, as in Java, so that nothing is ever rounded unless asked."""

    ZERO: JBigDecimal
    ONE: JBigDecimal
    TEN: JBigDecimal

    def __init__(self, val: Any, scale: int = 0):
        if isinstance(val, JBigInteger):
            val = val._v
        if isinstance(val, int):
            self._u, self._s = int(val), scale
            return
        text = val
        if isinstance(val, float):
            if val != val or math.isinf(val):
                raise JNumberFormatException("Infinite or NaN")
            text = format(decimal.Decimal(val), "f")
        m = re.fullmatch(r"([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?", text, re.ASCII)
        if m is None or not (m[2] or m[3]):
            raise JNumberFormatException(None if not text else f"Character {text[0]} is neither a decimal digit number, decimal point, nor \"e\" notation exponential mark.")
        self._u = int(m[1] + (m[2] or "") + (m[3] or ""))
        self._s = len(m[3] or "") - int(m[4] or 0)

    @staticmethod
    def valueOf(val: Any, scale: int = 0) -> JBigDecimal:
        return JBigDecimal(_jfloat_str(val) if isinstance(val, float) else val, scale)

    def _align(self, o: JBigDecimal) -> tuple[int, int, int]:
        s = max(self._s, o._s)
        return self._u * 10 ** (s - self._s), o._u * 10 ** (s - o._s), s

    def add(self, o: JBigDecimal) -> JBigDecimal:
        a, b, s = self._align(o)
        return JBigDecimal(a + b, s)

    def subtract(self, o: JBigDecimal) -> JBigDecimal:
        a, b, s = self._align(o)
        return JBigDecimal(a - b, s)

    def multiply(self, o: JBigDecimal) -> JBigDecimal:
        return JBigDecimal(self._u * o._u, self._s + o._s)

    def divide(self, o: JBigDecimal, scale: Any = None, mode: str | None = None) -> JBigDecimal:
        if o._u == 0:
            raise JArithmeticException("Division undefined" if self._u == 0 and scale is None else "/ by zero" if scale is not None else "Division by zero")
        if isinstance(scale, str):
            scale, mode = self._s, scale
        if scale is not None:
            shift = scale + o._s - self._s
            return JBigDecimal(_round_div(self._u * 10 ** max(shift, 0), o._u * 10 ** max(-shift, 0), mode or "UNNECESSARY"), scale)
        want = self._s - o._s
        if self._u == 0:
            return JBigDecimal(0, want)
        den = abs(o._u) // math.gcd(self._u, o._u)
        twos = fives = 0
        while den % 2 == 0:
            den, twos = den // 2, twos + 1
        while den % 5 == 0:
            den, fives = den // 5, fives + 1
        if den != 1:
            raise JArithmeticException("Non-terminating decimal expansion; no exact representable decimal result.")
        extra = max(twos, fives)
        q = JBigDecimal(self._u * 10 ** extra // o._u, want + extra)
        while q._s > want and q._u % 10 == 0:
            q = JBigDecimal(q._u // 10, q._s - 1)
        return q

    def remainder(self, o: JBigDecimal) -> JBigDecimal:
        if o._u == 0:
            raise JArithmeticException("Division by zero")
        a, b, s = self._align(o)
        r = abs(a) % abs(b)
        return JBigDecimal(-r if a < 0 else r, s)

    def pow(self, n: int) -> JBigDecimal:
        if n < 0:
            raise JArithmeticException("Invalid operation")
        return JBigDecimal(self._u ** n, self._s * n)

    def setScale(self, scale: int, mode: str = "UNNECESSARY") -> JBigDecimal:
        if scale >= self._s:
            return JBigDecimal(self._u * 10 ** (scale - self._s), scale)
        return JBigDecimal(_round_div(self._u, 10 ** (self._s - scale), mode), scale)

    def stripTrailingZeros(self) -> JBigDecimal:
        if self._u == 0:
            return JBigDecimal(0)
        u, s = self._u, self._s
        while u % 10 == 0:
            u, s = u // 10, s - 1
        return JBigDecimal(u, s)

    def negate(self) -> JBigDecimal:
        return JBigDecimal(-self._u, self._s)

    def abs(self) -> JBigDecimal:
        return JBigDecimal(abs(self._u), self._s)

    def signum(self) -> int:
        return (self._u > 0) - (self._u < 0)

    def scale(self) -> int:
        return self._s

    def precision(self) -> int:
        return len(str(abs(self._u)))

    def unscaledValue(self) -> JBigInteger:
        return JBigInteger(self._u)

    def max(self, o: JBigDecimal) -> JBigDecimal:
        return self if self.compareTo(o) >= 0 else o

    def min(self, o: JBigDecimal) -> JBigDecimal:
        return self if self.compareTo(o) <= 0 else o

    def compareTo(self, o: JBigDecimal) -> int:
        a, b, _ = self._align(o)
        return (a > b) - (a < b)

    def equals(self, o: Any) -> bool:
        return isinstance(o, JBigDecimal) and self._u == o._u and self._s == o._s

    def hashCode(self) -> int:
        if -_LONG_MAX <= self._u <= _LONG_MAX:
            u = abs(self._u)
            h = _i32((u >> 32) * 31 + (u & 0xFFFFFFFF))
            return _i32(31 * (-h if self._u < 0 else h) + self._s)
        return _i32(31 * JBigInteger(self._u).hashCode() + self._s)

    def _whole(self) -> int:
        q = abs(self._u) * 10 ** max(-self._s, 0) // 10 ** max(self._s, 0)
        return -q if self._u < 0 else q

    def toBigInteger(self) -> JBigInteger:
        return JBigInteger(self._whole())

    def intValue(self) -> int:
        return _i32(((self._whole() + 0x80000000) & 0xFFFFFFFF) - 0x80000000)

    def longValue(self) -> int:
        return _i64(self._whole())

    def doubleValue(self) -> float:
        return float(f"{self._u}e{-self._s}")

    def toPlainString(self) -> str:
        if self._s <= 0:
            return str(self._u * 10 ** -self._s)
        digits = str(abs(self._u)).rjust(self._s + 1, "0")
        return ("-" if self._u < 0 else "") + digits[:-self._s] + "." + digits[-self._s:]

    def toString(self) -> str:
        digits = str(abs(self._u))
        exp = len(digits) - 1 - self._s
        if self._s >= 0 and exp >= -6:
            return self.toPlainString() if self._s else str(self._u)
        text = digits[0] + ("." + digits[1:] if len(digits) > 1 else "")
        return ("-" if self._u < 0 else "") + text + (f"E{exp:+d}" if exp else "")


# ---- DataOutputStream & DataInputStream ---------------------------------------------------

class JDataOutputStream(JObject):
    def __init__(self, out: JByteArrayOutputStream):
        self._out = out

    def writeByte(self, v: int) -> None:
        self._out._buf.write(bytes([int(v) & 0xFF]))

    def writeShort(self, v: int) -> None:
        self._out._buf.write(struct.pack(">h", _i16(v)))

    def writeInt(self, v: int) -> None:
        self._out._buf.write(struct.pack(">i", _i32(v)))

    def writeLong(self, v: int) -> None:
        self._out._buf.write(struct.pack(">q", _i64(v)))

    def writeFloat(self, v: float) -> None:
        self._out._buf.write(struct.pack(">f", float(v)))

    def writeDouble(self, v: float) -> None:
        self._out._buf.write(struct.pack(">d", float(v)))

    def writeUTF(self, s: str) -> None:
        raw = s.encode("utf-8")
        self._out._buf.write(struct.pack(">H", len(raw)))
        self._out._buf.write(raw)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class JDataInputStream(JObject):
    def __init__(self, inp: JByteArrayInputStream):
        self._inp = inp

    def _read_exact(self, n: int) -> bytes:
        chunk = self._inp._data[self._inp._pos:self._inp._pos + n]
        if len(chunk) < n:
            raise JIOException("EOFException")
        self._inp._pos += n
        return chunk

    def readByte(self) -> int:
        return _i8(self._read_exact(1)[0])

    def readUnsignedByte(self) -> int:
        return self._read_exact(1)[0]

    def readShort(self) -> int:
        return struct.unpack(">h", self._read_exact(2))[0]

    def readUnsignedShort(self) -> int:
        return struct.unpack(">H", self._read_exact(2))[0]

    def readInt(self) -> int:
        return struct.unpack(">i", self._read_exact(4))[0]

    def readLong(self) -> int:
        return struct.unpack(">q", self._read_exact(8))[0]

    def readFloat(self) -> float:
        return struct.unpack(">f", self._read_exact(4))[0]

    def readDouble(self) -> float:
        return struct.unpack(">d", self._read_exact(8))[0]

    def readUTF(self) -> str:
        n = struct.unpack(">H", self._read_exact(2))[0]
        return self._read_exact(n).decode("utf-8")

    def close(self) -> None:
        pass


JBigDecimal.ZERO = JBigDecimal(0)
JBigDecimal.ONE = JBigDecimal(1)
JBigDecimal.TEN = JBigDecimal(10)
