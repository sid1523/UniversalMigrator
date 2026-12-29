"""Zero-dependency Python 3.12+ runtime for compiler-backed Java -> Python translations."""
from __future__ import annotations

import base64
import bisect
import datetime
import decimal
import functools
import hashlib
import io
import math
import pathlib
import re
import struct
import sys
import time
import unicodedata
import zlib
from typing import Any, Callable

TRAP_EXIT_CODE = 70
_INT_MIN = -2147483648
_INT_MAX = 2147483647
_LONG_MIN = -9223372036854775808
_LONG_MAX = 9223372036854775807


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
            message = str(cause)
        self._message = None if message is None else str(message)
        self._cause = cause
        super().__init__("" if self._message is None else self._message)

    def getMessage(self) -> str | None:
        return self._message

    def getLocalizedMessage(self) -> str | None:
        return self._message

    def getCause(self) -> Any:
        return self._cause

    def toString(self) -> str:
        cls = type(self).__name__
        return cls if self._message is None else f"{cls}: {self._message}"

    def printStackTrace(self, stream: Any = None) -> None:
        out = stream if stream is not None else sys.stderr
        out.write(self.toString() + "\n")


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


class JAssertionError(JThrowable):
    pass


class JOutOfMemoryError(JThrowable):
    pass


class JIOException(JException):
    pass


# ---- fixed-width primitives & operators ---------------------------------------------------

def _i8(x: int | float) -> int:
    v = int(x) & 0xFF
    return v - 0x100 if v >= 0x80 else v


def _i16(x: int | float) -> int:
    v = int(x) & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _i32(x: int | float) -> int:
    v = int(x) & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def _i64(x: int | float) -> int:
    v = int(x) & 0xFFFFFFFFFFFFFFFF
    return v - 0x10000000000000000 if v >= 0x8000000000000000 else v


def _u16(x: int | str) -> int:
    if isinstance(x, str):
        return ord(x[0]) & 0xFFFF if x else 0
    return int(x) & 0xFFFF


def _f32(x: int | float) -> float:
    try:
        return struct.unpack("f", struct.pack("f", float(x)))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def _f2i(x: float) -> int:
    xf = float(x)
    if math.isnan(xf):
        return 0
    if xf >= _INT_MAX:
        return _INT_MAX
    if xf <= _INT_MIN:
        return _INT_MIN
    return int(math.trunc(xf))


def _f2l(x: float) -> int:
    xf = float(x)
    if math.isnan(xf):
        return 0
    if xf >= 9223372036854775808.0:
        return _LONG_MAX
    if xf <= -9223372036854775808.0:
        return _LONG_MIN
    return _i64(int(math.trunc(xf)))


def _idiv(a: int, b: int) -> int:
    a, b = _i32(a), _i32(b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    if a == _INT_MIN and b == -1:
        return _INT_MIN
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def _irem(a: int, b: int) -> int:
    a, b = _i32(a), _i32(b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def _ldiv(a: int, b: int) -> int:
    a, b = _i64(a), _i64(b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    if a == _LONG_MIN and b == -1:
        return _LONG_MIN
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def _lrem(a: int, b: int) -> int:
    a, b = _i64(a), _i64(b)
    if b == 0:
        raise JArithmeticException("/ by zero")
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def _ishl(a: int, b: int) -> int:
    return _i32(_i32(a) << (int(b) & 31))


def _ishr(a: int, b: int) -> int:
    return _i32(_i32(a) >> (int(b) & 31))


def _iushr(a: int, b: int) -> int:
    return _i32((_i32(a) & 0xFFFFFFFF) >> (int(b) & 31))


def _lshl(a: int, b: int) -> int:
    return _i64(_i64(a) << (int(b) & 63))


def _lshr(a: int, b: int) -> int:
    return _i64(_i64(a) >> (int(b) & 63))


def _lushr(a: int, b: int) -> int:
    return _i64((_i64(a) & 0xFFFFFFFFFFFFFFFF) >> (int(b) & 63))


def _jdiv_f(a: float, b: float) -> float:
    af, bf = float(a), float(b)
    if bf == 0.0:
        if af == 0.0 or math.isnan(af):
            return math.nan
        sign = -1.0 if (math.copysign(1.0, af) * math.copysign(1.0, bf)) < 0 else 1.0
        return math.copysign(math.inf, sign)
    return af / bf


def _jrem_f(a: float, b: float) -> float:
    af, bf = float(a), float(b)
    if bf == 0.0 or math.isnan(af) or math.isnan(bf) or math.isinf(af):
        return math.nan
    if math.isinf(bf):
        return af
    return math.fmod(af, bf)


def _chr(c: Any) -> str:
    if isinstance(c, str):
        return c[0] if c else "\0"
    return chr(int(c) & 0xFFFF)


def _jfloat_str(x: float) -> str:
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "-Infinity" if x < 0 else "Infinity"
    if x == 0.0:
        return "-0.0" if math.copysign(1.0, x) < 0 else "0.0"
    d = decimal.Decimal(repr(float(x)))
    sign = "-" if d < 0 else ""
    ad = abs(d)
    exp = ad.adjusted()
    if -3 <= exp < 7:
        s = format(ad, "f")
        if "." in s:
            s = s.rstrip("0")
            if s.endswith("."):
                s += "0"
        else:
            s += ".0"
        return sign + s
    tup = ad.as_tuple()
    digits = "".join(str(dg) for dg in tup.digits).rstrip("0") or "0"
    mant = digits[0] + "." + (digits[1:] if len(digits) > 1 else "0")
    return f"{sign}{mant}E{exp}"


def _jstr(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, float):
        return _jfloat_str(x)
    if isinstance(x, JChar):
        return x.ch
    if isinstance(x, JObject):
        return x.toString()
    if isinstance(x, JEnum):
        return x.toString()
    if isinstance(x, JThrowable):
        return x.toString()
    if isinstance(x, JList):
        return x.toString()
    if isinstance(x, JMap):
        return x.toString()
    if isinstance(x, JSet):
        return x.toString()
    return str(x)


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


def _jupd_attr(obj: Any, name: str, fn: Callable[[Any], Any], post: bool = False) -> Any:
    old = getattr(obj, name)
    new = fn(old)
    setattr(obj, name, new)
    return old if post else new


def _jupd_idx(arr: Any, idx: int, fn: Callable[[Any], Any], post: bool = False) -> Any:
    old = arr[idx]
    new = fn(old)
    arr[idx] = new
    return old if post else new


def _jeq(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if a is None or b is None:
        return False
    if hasattr(a, "equals"):
        return bool(a.equals(b))
    return a == b


def _jhash(x: Any) -> int:
    if x is None:
        return 0
    if isinstance(x, bool):
        return 1231 if x else 1237
    if isinstance(x, int):
        v = _i64(x)
        if _INT_MIN <= v <= _INT_MAX:
            return v  # Integer.hashCode; a small negative long has no type of its own here
        return _i32(v ^ ((v & 0xFFFFFFFFFFFFFFFF) >> 32))
    if isinstance(x, str):
        h = 0
        for unit in memoryview(_u16_units(x)).cast("H"):
            h = (31 * h + unit) & 0xFFFFFFFF
        return _i32(h)
    if hasattr(x, "hashCode"):
        return _i32(x.hashCode())
    return _i32(hash(x))


def _jcmp(a: Any, b: Any) -> int:
    if a is None or b is None:
        raise JNullPointerException()
    if hasattr(a, "compareTo"):
        return _i32(a.compareTo(b))
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


class JChar:
    __slots__ = ("val",)

    def __init__(self, c: int | str):
        self.val = _u16(c)

    @property
    def ch(self) -> str:
        return chr(self.val)

    def __str__(self) -> str:
        return self.ch


class JObject:
    def equals(self, other: Any) -> bool:
        return self is other

    def hashCode(self) -> int:
        return _i32(id(self))

    def toString(self) -> str:
        return f"{type(self).__name__}@{id(self) & 0xFFFFFFFF:x}"

    def getClass(self) -> Any:
        return _JClass(type(self))


def _sam(iface: type, name: str, fn: Any) -> Any:
    """An object of the functional interface `iface` whose one abstract method is `fn`."""
    obj = iface.__new__(iface)
    setattr(obj, name, fn)
    return obj


def _anon(obj: Any, outer: Any, **kept: Any) -> Any:
    """Give an anonymous object the object it was made in and the local variables it uses."""
    obj._outer = outer
    obj.__dict__.update(kept)
    return obj


def _invoke(fn: Any, name: str, *args: Any) -> Any:
    """Call the abstract method `name` of a functional object, which may be a plain function."""
    if fn is None:
        raise JNullPointerException(None)
    method = getattr(fn, name, None)
    return fn(*args) if method is None else method(*args)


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
        return cls._known.setdefault(cls_or_name, super().__new__(cls))

    def __init__(self, cls_or_name: type | str):
        self._simple: str | None = None
        if isinstance(cls_or_name, str):
            self._cls: type | None = None
            self._name = cls_or_name
        else:
            self._cls = cls_or_name
            self._name = cls_or_name.__name__
            owner, name, simple = getattr(cls_or_name, "_java_names", (None, "", ""))
            if owner is cls_or_name:
                self._name, self._simple = name, simple

    def getName(self) -> str:
        return self._name

    def getSimpleName(self) -> str:
        if self._simple is not None:
            return self._simple
        return re.split(r"[.$]", self._name)[-1].split("_")[-1]

    def getClassLoader(self) -> JClassLoader:
        return JClassLoader()

    def toString(self) -> str:
        return f"class {self.getName()}"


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

    def name(self) -> str:
        return self._name

    def ordinal(self) -> int:
        return self._ordinal

    def toString(self) -> str:
        return self._name

    def compareTo(self, other: JEnum) -> int:
        return _i32(self._ordinal - other._ordinal)

    def equals(self, other: Any) -> bool:
        return self is other

    def hashCode(self) -> int:
        return _i32(id(self))


class JArray(list):
    """Java array wrapper exposing ``.length`` and bounds checking."""

    def __init__(self, items=(), elem_kind: str = "ref"):
        super().__init__(items)
        self.elem_kind = elem_kind

    @property
    def length(self) -> int:
        return len(self)

    def _idx(self, i: int) -> int:
        idx = _i32(i)
        if idx < 0 or idx >= len(self):
            raise JArrayIndexOutOfBoundsException(f"Index {idx} out of bounds for length {len(self)}")
        return idx

    def __getitem__(self, i: Any) -> Any:
        if isinstance(i, slice):
            return super().__getitem__(i)
        return super().__getitem__(self._idx(i))

    def __setitem__(self, i: Any, v: Any) -> None:
        if isinstance(i, slice):
            super().__setitem__(i, v)
            return
        super().__setitem__(self._idx(i), v)

    def clone(self) -> JArray:
        return JArray(list(self), self.elem_kind)


def _new_array(dims: list[int], default: Any = None, elem_kind: str = "ref") -> JArray:
    n = _i32(dims[0])
    if n < 0:
        raise JRuntimeException(f"NegativeArraySizeException: {n}")
    if len(dims) == 1:
        return JArray([default] * n, elem_kind)
    return JArray([_new_array(dims[1:], default, elem_kind) for _ in range(n)], "ref")


def _arraycopy(src: JArray, src_pos: int, dst: JArray, dst_pos: int, length: int) -> None:
    sp, dp, ln = _i32(src_pos), _i32(dst_pos), _i32(length)
    if src is None or dst is None:
        raise JNullPointerException()
    if sp < 0 or dp < 0 or ln < 0 or sp + ln > len(src) or dp + ln > len(dst):
        raise JArrayIndexOutOfBoundsException("arraycopy bounds")
    chunk = list(src[sp:sp + ln])
    for i, val in enumerate(chunk):
        dst[dp + i] = val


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
    if s is None:
        raise JNullPointerException()
    if isinstance(old, int):
        old = chr(old & 0xFFFF)
    if isinstance(new, int):
        new = chr(new & 0xFFFF)
    return s.replace(str(old), str(new))


def _jstr_split(s: str, regex: str, limit: int = 0) -> JArray:
    if s is None:
        raise JNullPointerException()
    lim = _i32(limit)
    if lim == 0:
        parts = re.split(regex, s)
        while parts and parts[-1] == "":
            parts.pop()
        return JArray(parts, "str")
    if lim > 0:
        return JArray(re.split(regex, s, maxsplit=lim - 1), "str")
    return JArray(re.split(regex, s), "str")


def _jstr_cmp(a: str, b: str) -> int:
    if a is None or b is None:
        raise JNullPointerException()
    return 0 if a == b else (-1 if a < b else 1)


def _jstr_cmp_ic(a: str, b: str) -> int:
    return _jstr_cmp(a.lower(), b.lower())


def _jstr_format(fmt: str, *args: Any) -> str:
    out: list[str] = []
    i = 0
    ai = 0
    n = len(fmt)
    while i < n:
        ch = fmt[i]
        if ch != "%":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            break
        if fmt[i] == "%":
            out.append("%")
            i += 1
            continue
        if fmt[i] == "n":
            out.append("\n")
            i += 1
            continue
        m = re.match(r"(?:(\d+)\$)?([-+# 0,(]*)(\d*)(?:\.(\d+))?([a-zA-Z])", fmt[i:])
        if not m:
            out.append("%" + fmt[i])
            i += 1
            continue
        i += m.end()
        arg_idx_s, flags, width_s, prec_s, conv = m.groups()
        if arg_idx_s:
            val = args[int(arg_idx_s) - 1]
        else:
            val = args[ai] if ai < len(args) else None
            ai += 1
        width = int(width_s) if width_s else 0
        prec = int(prec_s) if prec_s is not None else None
        left = "-" in flags
        zero = "0" in flags and not left
        plus = "+" in flags
        lc = conv.lower()
        if lc == "s":
            txt = _jstr(val)
            if prec is not None:
                txt = txt[:prec]
        elif lc == "d":
            iv = int(val)
            sign = "-" if iv < 0 else ("+" if plus else "")
            digits = str(abs(iv))
            if zero and width > len(sign) + len(digits):
                digits = digits.zfill(width - len(sign))
            txt = sign + digits
        elif lc in ("x", "o"):
            iv = int(val)
            base = "x" if lc == "x" else "o"
            if conv == "X":
                base = "X"
            if iv < 0:
                iv = iv & 0xFFFFFFFF
            digits = format(iv, base)
            if zero and width > len(digits):
                digits = digits.zfill(width)
            txt = digits
        elif lc == "f":
            p = 6 if prec is None else prec
            fv = float(val)
            if math.isnan(fv):
                txt = "NaN"
            elif math.isinf(fv):
                txt = "-Infinity" if fv < 0 else "Infinity"
            else:
                dec = decimal.Decimal.from_float(fv).quantize(
                    decimal.Decimal(1).scaleb(-p), rounding=decimal.ROUND_HALF_UP
                )
                txt = format(dec, "f")
                if plus and not txt.startswith("-"):
                    txt = "+" + txt
        elif lc == "c":
            txt = _chr(val)
        elif lc == "b":
            txt = "true" if bool(val) else "false"
            if conv == "B":
                txt = txt.upper()
        else:
            txt = _jstr(val)
        if len(txt) < width:
            pad = " " * (width - len(txt))
            txt = (txt + pad) if left else (pad + txt)
        out.append(txt)
    return "".join(out)


def _jstr_get_bytes(s: str, charset: Any = "UTF-8") -> JArray:
    cs = _charset_name(charset)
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
    _trap(f"java.nio.charset.Charset#{name}")
    return "utf-8"


# ---- StringBuilder ------------------------------------------------------------------------

class JStringBuilder(JObject):
    def __init__(self, initial: Any = ""):
        if isinstance(initial, int):
            self._parts: list[str] = []
        else:
            self._parts = [str(initial)] if initial is not None else ["null"]

    def _flat(self) -> str:
        s = "".join(self._parts)
        self._parts = [s]
        return s

    def append(self, x: Any, start: int | None = None, end: int | None = None) -> JStringBuilder:
        if isinstance(x, JArray):
            chars = [_chr(c) for c in x]
            if start is not None and end is not None:
                # Java StringBuilder.append(char[], offset, len)
                chars = chars[_i32(start):_i32(start) + _i32(end)]
            self._parts.append("".join(chars))
        elif start is not None and end is not None:
            self._parts.append(_jstr(x)[_i32(start):_i32(end)])
        else:
            self._parts.append(_jstr(x))
        return self

    def appendCodePoint(self, cp: int) -> JStringBuilder:
        self._parts.append(chr(_i32(cp)))
        return self

    def insert(self, offset: int, x: Any) -> JStringBuilder:
        s = self._flat()
        i = _i32(offset)
        self._parts = [s[:i] + _jstr(x) + s[i:]]
        return self

    def deleteCharAt(self, index: int) -> JStringBuilder:
        s = self._flat()
        i = _i32(index)
        self._parts = [s[:i] + s[i + 1:]]
        return self

    def delete(self, start: int, end: int) -> JStringBuilder:
        s = self._flat()
        self._parts = [s[:_i32(start)] + s[_i32(end):]]
        return self

    def replace(self, start: int, end: int, repl: str) -> JStringBuilder:
        s = self._flat()
        self._parts = [s[:_i32(start)] + str(repl) + s[_i32(end):]]
        return self

    def reverse(self) -> JStringBuilder:
        self._parts = [self._flat()[::-1]]
        return self

    def setLength(self, new_len: int) -> None:
        s = self._flat()
        n = _i32(new_len)
        if n <= len(s):
            self._parts = [s[:n]]
        else:
            self._parts = [s + "\0" * (n - len(s))]

    def setCharAt(self, index: int, ch: int | str) -> None:
        s = self._flat()
        i = _i32(index)
        self._parts = [s[:i] + _chr(ch) + s[i + 1:]]

    def charAt(self, index: int) -> int:
        return _jstr_char_at(self._flat(), index)

    def length(self) -> int:
        return _jstr_len(self._flat())

    def substring(self, start: int, end: int | None = None) -> str:
        return _jstr_substring(self._flat(), start, end)

    def indexOf(self, needle: str, start: int = 0) -> int:
        return _jstr_index_of(self._flat(), needle, start)

    def toString(self) -> str:
        return self._flat()


# ---- Collections --------------------------------------------------------------------------

class JList(JObject, list):
    def __init__(self, items=()):
        list.__init__(self, items)

    def add(self, a: Any, b: Any = None) -> Any:
        # handled via add_idx / add_val in emitted code; fallback single-arg
        if b is None:
            list.append(self, a)
            return True
        list.insert(self, _i32(a), b)
        return None

    def add_val(self, x: Any) -> bool:
        list.append(self, x)
        return True

    def add_at(self, idx: int, x: Any) -> None:
        i = _i32(idx)
        if i < 0 or i > len(self):
            raise JIndexOutOfBoundsException(f"Index: {i}, Size: {len(self)}")
        list.insert(self, i, x)

    def addAll(self, other: Any) -> bool:
        items = list(other)
        list.extend(self, items)
        return bool(items)

    def get(self, idx: int) -> Any:
        i = _i32(idx)
        if i < 0 or i >= len(self):
            raise JIndexOutOfBoundsException(f"Index {i} out of bounds for length {len(self)}")
        return list.__getitem__(self, i)

    def set(self, idx: int, val: Any) -> Any:
        i = _i32(idx)
        if i < 0 or i >= len(self):
            raise JIndexOutOfBoundsException(f"Index {i} out of bounds for length {len(self)}")
        old = list.__getitem__(self, i)
        list.__setitem__(self, i, val)
        return old

    def remove_at(self, idx: int) -> Any:
        i = _i32(idx)
        if i < 0 or i >= len(self):
            raise JIndexOutOfBoundsException(f"Index {i} out of bounds for length {len(self)}")
        return list.pop(self, i)

    def remove_val(self, val: Any) -> bool:
        for i, item in enumerate(self):
            if _jeq(item, val):
                list.pop(self, i)
                return True
        return False

    def size(self) -> int:
        return len(self)

    def isEmpty(self) -> bool:
        return len(self) == 0

    def contains(self, val: Any) -> bool:
        return any(_jeq(item, val) for item in self)

    def indexOf(self, val: Any) -> int:
        for i, item in enumerate(self):
            if _jeq(item, val):
                return i
        return -1

    def lastIndexOf(self, val: Any) -> int:
        for i in range(len(self) - 1, -1, -1):
            if _jeq(list.__getitem__(self, i), val):
                return i
        return -1

    def toArray(self, arr: JArray | None = None) -> JArray:
        return JArray(list(self))

    def sort(self, cmp: Callable | None = None) -> None:
        if cmp is None:
            list.sort(self, key=functools.cmp_to_key(_jcmp))
        else:
            list.sort(self, key=functools.cmp_to_key(cmp))

    def subList(self, lo: int, hi: int) -> JList:
        return JList(list.__getitem__(self, slice(_i32(lo), _i32(hi))))

    def toString(self) -> str:
        return "[" + ", ".join(_jstr(x) for x in self) + "]"

    def equals(self, other: Any) -> bool:
        if not isinstance(other, list) or len(self) != len(other):
            return False
        return all(_jeq(a, b) for a, b in zip(self, other))

    # Stack / Deque conveniences
    def push(self, x: Any) -> Any:
        list.append(self, x)
        return x

    def pop(self, index: int = -1) -> Any:
        if not self:
            raise JNoSuchElementException()
        return list.pop(self, index)

    def peek(self) -> Any:
        return list.__getitem__(self, -1) if self else None

    def offer(self, x: Any) -> bool:
        list.append(self, x)
        return True

    def poll(self) -> Any:
        return list.pop(self, 0) if self else None

    def removeFirst(self) -> Any:
        if not self:
            raise JNoSuchElementException()
        return list.pop(self, 0)

    def removeLast(self) -> Any:
        if not self:
            raise JNoSuchElementException()
        return list.pop(self, -1)

    def addFirst(self, x: Any) -> None:
        list.insert(self, 0, x)

    def addLast(self, x: Any) -> None:
        list.append(self, x)

    def peekFirst(self) -> Any:
        return list.__getitem__(self, 0) if self else None

    def peekLast(self) -> Any:
        return list.__getitem__(self, -1) if self else None

    def stream(self) -> JStream:
        return JStream(list(self))


class JDeque(JList):
    def push(self, x: Any) -> Any:
        list.insert(self, 0, x)
        return x

    def pop(self, index: int = 0) -> Any:
        if not self:
            raise JNoSuchElementException()
        return list.pop(self, index)

    def peek(self) -> Any:
        return list.__getitem__(self, 0) if self else None


class JComparator(JObject):
    """Composable ``java.util.Comparator`` callable compatible with ``functools.cmp_to_key``."""

    def __init__(self, cmp_fn: Callable[[Any, Any], int]):
        self._cmp = cmp_fn

    def __call__(self, a: Any, b: Any) -> int:
        return self._cmp(a, b)

    def compare(self, a: Any, b: Any) -> int:
        return self._cmp(a, b)

    def thenComparing(self, other: Callable[[Any, Any], int]) -> JComparator:
        first = self._cmp
        return JComparator(lambda a, b: first(a, b) or other(a, b))

    def thenComparingInt(self, key_fn: Callable[[Any], int]) -> JComparator:
        first = self._cmp
        return JComparator(lambda a, b: first(a, b) or _jcmp(_i32(key_fn(a)), _i32(key_fn(b))))

    def thenComparingLong(self, key_fn: Callable[[Any], int]) -> JComparator:
        first = self._cmp
        return JComparator(lambda a, b: first(a, b) or _jcmp(_i64(key_fn(a)), _i64(key_fn(b))))

    def reversed(self) -> JComparator:
        first = self._cmp
        return JComparator(lambda a, b: -first(a, b))

    @staticmethod
    def comparingInt(key_fn: Callable[[Any], int]) -> JComparator:
        return JComparator(lambda a, b: _jcmp(_i32(key_fn(a)), _i32(key_fn(b))))

    @staticmethod
    def comparingLong(key_fn: Callable[[Any], int]) -> JComparator:
        return JComparator(lambda a, b: _jcmp(_i64(key_fn(a)), _i64(key_fn(b))))

    @staticmethod
    def comparing(key_fn: Callable[[Any], Any], cmp_fn: Callable[[Any, Any], int] | None = None) -> JComparator:
        if cmp_fn is not None:
            return JComparator(lambda a, b: cmp_fn(key_fn(a), key_fn(b)))
        return JComparator(lambda a, b: _jcmp(key_fn(a), key_fn(b)))

    @staticmethod
    def naturalOrder() -> JComparator:
        return JComparator(_jcmp)

    @staticmethod
    def reverseOrder() -> JComparator:
        return JComparator(lambda a, b: -_jcmp(a, b))


class JMapEntry(JObject):
    def __init__(self, key: Any, value: Any):
        self._key = key
        self._value = value

    def getKey(self) -> Any:
        return self._key

    def getValue(self) -> Any:
        return self._value

    def setValue(self, v: Any) -> Any:
        old = self._value
        self._value = v
        return old

    def toString(self) -> str:
        return f"{_jstr(self._key)}={_jstr(self._value)}"


class JMap(JObject):
    def __init__(self, other: Any = None, sorted_keys: bool = False):
        self._data: dict[Any, Any] = {}
        self._sorted = sorted_keys
        if isinstance(other, JMap):
            for k, v in other._data.items():
                self._data[k] = v
        elif isinstance(other, dict):
            self._data.update(other)

    def _keys(self) -> list[Any]:
        ks = list(self._data.keys())
        if self._sorted:
            ks.sort(key=functools.cmp_to_key(_jcmp))
        return ks

    def put(self, k: Any, v: Any) -> Any:
        old = self._data.get(k, None)
        self._data[k] = v
        return old

    def putIfAbsent(self, k: Any, v: Any) -> Any:
        if k not in self._data or self._data[k] is None:
            old = self._data.get(k, None)
            self._data[k] = v
            return old
        return self._data[k]

    def putAll(self, other: JMap) -> None:
        self._data.update(other._data)

    def get(self, k: Any) -> Any:
        return self._data.get(k, None)

    def getOrDefault(self, k: Any, default: Any) -> Any:
        return self._data.get(k, default)

    def containsKey(self, k: Any) -> bool:
        return k in self._data

    def containsValue(self, v: Any) -> bool:
        return any(_jeq(item, v) for item in self._data.values())

    def remove(self, k: Any) -> Any:
        return self._data.pop(k, None)

    def clear(self) -> None:
        self._data.clear()

    def size(self) -> int:
        return len(self._data)

    def isEmpty(self) -> bool:
        return len(self._data) == 0

    def keySet(self) -> JSet:
        return JSet(self._keys(), sorted_items=self._sorted)

    def values(self) -> JList:
        return JList([self._data[k] for k in self._keys()])

    def entrySet(self) -> JSet:
        return JSet([JMapEntry(k, self._data[k]) for k in self._keys()])

    def computeIfAbsent(self, k: Any, fn: Callable[[Any], Any]) -> Any:
        if k not in self._data or self._data[k] is None:
            val = fn(k)
            if val is not None:
                self._data[k] = val
            return val
        return self._data[k]

    def merge(self, k: Any, v: Any, fn: Callable[[Any, Any], Any]) -> Any:
        old = self._data.get(k, None)
        nv = v if old is None else fn(old, v)
        if nv is None:
            self._data.pop(k, None)
        else:
            self._data[k] = nv
        return nv

    def toString(self) -> str:
        return "{" + ", ".join(f"{_jstr(k)}={_jstr(self._data[k])}" for k in self._keys()) + "}"

    def __iter__(self):
        return iter(self._keys())


class JSet(JObject):
    def __init__(self, items=(), sorted_items: bool = False):
        self._items: list[Any] = []
        self._seen: set[Any] = set()
        self._sorted = sorted_items
        for x in items:
            self.add(x)

    def add(self, x: Any) -> bool:
        try:
            if x in self._seen:
                return False
            self._seen.add(x)
            self._items.append(x)
            return True
        except TypeError:
            if any(_jeq(i, x) for i in self._items):
                return False
            self._items.append(x)
            return True

    def add_val(self, x: Any) -> bool:
        return self.add(x)

    def contains(self, x: Any) -> bool:
        try:
            return x in self._seen
        except TypeError:
            return any(_jeq(i, x) for i in self._items)

    def remove(self, x: Any) -> bool:
        for i, item in enumerate(self._items):
            if _jeq(item, x):
                self._items.pop(i)
                try:
                    self._seen.discard(x)
                except TypeError:
                    pass
                return True
        return False

    def clear(self) -> None:
        self._items.clear()
        self._seen.clear()

    def size(self) -> int:
        return len(self._items)

    def isEmpty(self) -> bool:
        return len(self._items) == 0

    def _ordered(self) -> list[Any]:
        if self._sorted:
            return sorted(self._items, key=functools.cmp_to_key(_jcmp))
        return list(self._items)

    def __iter__(self):
        return iter(self._ordered())

    def toString(self) -> str:
        return "[" + ", ".join(_jstr(x) for x in self._ordered()) + "]"

    def stream(self) -> JStream:
        return JStream(self._ordered())


class JOptional(JObject):
    def __init__(self, value: Any):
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

    def orElse(self, other: Any) -> Any:
        return self._value if self._value is not None else other

    def orElseGet(self, supplier: Callable[[], Any]) -> Any:
        return self._value if self._value is not None else supplier()

    def map(self, fn: Callable[[Any], Any]) -> JOptional:
        return JOptional.ofNullable(None if self._value is None else fn(self._value))


# ---- Math, Character, Integer/Long/Double, Arrays, Collections, Objects -------------------

class JMath:
    PI = math.pi
    E = math.e

    @staticmethod
    def abs(x: int | float) -> int | float:
        return abs(x)

    @staticmethod
    def abs_i(x: int) -> int:
        return _i32(abs(_i32(x)))

    @staticmethod
    def abs_l(x: int) -> int:
        return _i64(abs(_i64(x)))

    @staticmethod
    def min(a: Any, b: Any) -> Any:
        if isinstance(a, float) and math.isnan(a):
            return a
        if isinstance(b, float) and math.isnan(b):
            return b
        return a if a <= b else b

    @staticmethod
    def max(a: Any, b: Any) -> Any:
        if isinstance(a, float) and math.isnan(a):
            return a
        if isinstance(b, float) and math.isnan(b):
            return b
        return a if a >= b else b

    @staticmethod
    def round(x: float) -> int:
        # Java Math.round: floor(x + 0.5) (ties toward +infinity)
        xf = float(x)
        if math.isnan(xf):
            return 0
        if xf >= 9223372036854775807.0:
            return _LONG_MAX
        if xf <= -9223372036854775808.0:
            return _LONG_MIN
        return _i64(math.floor(xf + 0.5))

    @staticmethod
    def round_f(x: float) -> int:
        xf = _f32(x)
        if math.isnan(xf):
            return 0
        return _f2i(math.floor(xf + 0.5))

    @staticmethod
    def rint(x: float) -> float:
        xf = float(x)
        if math.isnan(xf) or math.isinf(xf) or xf == 0.0:
            return xf
        r = float(round(xf))
        if r == 0.0 and xf < 0.0:
            return -0.0
        return r

    @staticmethod
    def floor(x: float) -> float:
        return float(math.floor(float(x)))

    @staticmethod
    def ceil(x: float) -> float:
        return float(math.ceil(float(x)))

    @staticmethod
    def sqrt(x: float) -> float:
        xf = float(x)
        return math.nan if xf < 0.0 else math.sqrt(xf)

    @staticmethod
    def pow(a: float, b: float) -> float:
        return math.pow(float(a), float(b))

    @staticmethod
    def sin(x: float) -> float:
        return math.sin(float(x))

    @staticmethod
    def cos(x: float) -> float:
        return math.cos(float(x))

    @staticmethod
    def tan(x: float) -> float:
        return math.tan(float(x))

    @staticmethod
    def exp(x: float) -> float:
        return math.exp(float(x))

    @staticmethod
    def log(x: float) -> float:
        xf = float(x)
        if xf < 0.0:
            return math.nan
        if xf == 0.0:
            return -math.inf
        return math.log(xf)

    @staticmethod
    def log10(x: float) -> float:
        xf = float(x)
        if xf < 0.0:
            return math.nan
        if xf == 0.0:
            return -math.inf
        return math.log10(xf)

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
    def addExact_i(a: int, b: int) -> int:
        r = _i32(a) + _i32(b)
        if r < _INT_MIN or r > _INT_MAX:
            raise JArithmeticException("integer overflow")
        return r

    @staticmethod
    def subtractExact_i(a: int, b: int) -> int:
        r = _i32(a) - _i32(b)
        if r < _INT_MIN or r > _INT_MAX:
            raise JArithmeticException("integer overflow")
        return r

    @staticmethod
    def multiplyExact_i(a: int, b: int) -> int:
        r = _i32(a) * _i32(b)
        if r < _INT_MIN or r > _INT_MAX:
            raise JArithmeticException("integer overflow")
        return r


class JCharacter:
    @staticmethod
    def isDigit(c: int | str) -> bool:
        return _chr(c).isdigit()

    @staticmethod
    def isLetter(c: int | str) -> bool:
        return _chr(c).isalpha()

    @staticmethod
    def isLetterOrDigit(c: int | str) -> bool:
        return _chr(c).isalnum()

    @staticmethod
    def isWhitespace(c: int | str) -> bool:
        return _is_java_whitespace(_chr(c))

    @staticmethod
    def isUpperCase(c: int | str) -> bool:
        return _chr(c).isupper()

    @staticmethod
    def isLowerCase(c: int | str) -> bool:
        return _chr(c).islower()

    @staticmethod
    def toUpperCase(c: int | str) -> int:
        return ord(_chr(c).upper()[0])

    @staticmethod
    def toLowerCase(c: int | str) -> int:
        return ord(_chr(c).lower()[0])

    @staticmethod
    def digit(c: int | str, radix: int) -> int:
        r = _i32(radix)
        if r < 2 or r > 36:
            return -1
        ch = _chr(c)
        if "0" <= ch <= "9":
            v = ord(ch) - ord("0")
        elif "a" <= ch <= "z":
            v = ord(ch) - ord("a") + 10
        elif "A" <= ch <= "Z":
            v = ord(ch) - ord("A") + 10
        else:
            return -1
        return v if v < r else -1

    @staticmethod
    def forDigit(d: int, radix: int) -> int:
        d, r = _i32(d), _i32(radix)
        if d < 0 or d >= r or r < 2 or r > 36:
            return 0
        return ord("0") + d if d < 10 else ord("a") + (d - 10)


class JInteger:
    MAX_VALUE = _INT_MAX
    MIN_VALUE = _INT_MIN

    @staticmethod
    def parseInt(s: str, radix: int = 10) -> int:
        try:
            v = int(s, _i32(radix))
        except ValueError as exc:
            raise JNumberFormatException(f'For input string: "{s}"') from exc
        if v < _INT_MIN or v > _INT_MAX:
            raise JNumberFormatException(f'For input string: "{s}"')
        return v

    @staticmethod
    def toString(v: int, radix: int = 10) -> str:
        n = _i32(v)
        r = _i32(radix)
        if r == 10:
            return str(n)
        neg = n < 0
        n = abs(n)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"
        if n == 0:
            return "0"
        out = []
        while n:
            out.append(digits[n % r])
            n //= r
        return ("-" if neg else "") + "".join(reversed(out))

    @staticmethod
    def toUnsignedString(v: int, radix: int = 10) -> str:
        u = _i32(v) & 0xFFFFFFFF
        r = _i32(radix)
        if r < 2 or r > 36:
            r = 10
        if r == 10:
            return str(u)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"
        if u == 0:
            return "0"
        out = []
        while u:
            out.append(digits[u % r])
            u //= r
        return "".join(reversed(out))

    @staticmethod
    def toHexString(v: int) -> str:
        return format(_i32(v) & 0xFFFFFFFF, "x")

    @staticmethod
    def toBinaryString(v: int) -> str:
        return format(_i32(v) & 0xFFFFFFFF, "b")

    @staticmethod
    def bitCount(v: int) -> int:
        return (_i32(v) & 0xFFFFFFFF).bit_count()

    @staticmethod
    def numberOfLeadingZeros(v: int) -> int:
        u = _i32(v) & 0xFFFFFFFF
        return 32 - u.bit_length()

    @staticmethod
    def numberOfTrailingZeros(v: int) -> int:
        u = _i32(v) & 0xFFFFFFFF
        if u == 0:
            return 32
        return (u & -u).bit_length() - 1

    @staticmethod
    def highestOneBit(v: int) -> int:
        u = _i32(v) & 0xFFFFFFFF
        return 0 if u == 0 else _i32(1 << (u.bit_length() - 1))

    @staticmethod
    def rotateLeft(v: int, dist: int) -> int:
        u = _i32(v) & 0xFFFFFFFF
        d = _i32(dist) & 31
        return _i32(((u << d) | (u >> ((32 - d) & 31))) & 0xFFFFFFFF)

    @staticmethod
    def rotateRight(v: int, dist: int) -> int:
        u = _i32(v) & 0xFFFFFFFF
        d = _i32(dist) & 31
        return _i32(((u >> d) | (u << ((32 - d) & 31))) & 0xFFFFFFFF)

    @staticmethod
    def compare(a: int, b: int) -> int:
        a, b = _i32(a), _i32(b)
        return -1 if a < b else (1 if a > b else 0)

    @staticmethod
    def compareUnsigned(a: int, b: int) -> int:
        ua, ub = _i32(a) & 0xFFFFFFFF, _i32(b) & 0xFFFFFFFF
        return -1 if ua < ub else (1 if ua > ub else 0)

    @staticmethod
    def reverseBytes(v: int) -> int:
        return int.from_bytes((_i32(v) & 0xFFFFFFFF).to_bytes(4, "big"), "little", signed=True)


class JLong:
    MAX_VALUE = _LONG_MAX
    MIN_VALUE = _LONG_MIN

    @staticmethod
    def parseLong(s: str, radix: int = 10) -> int:
        try:
            v = int(s, _i32(radix))
        except ValueError as exc:
            raise JNumberFormatException(f'For input string: "{s}"') from exc
        if v < _LONG_MIN or v > _LONG_MAX:
            raise JNumberFormatException(f'For input string: "{s}"')
        return v

    @staticmethod
    def toString(v: int, radix: int = 10) -> str:
        n = _i64(v)
        r = _i32(radix)
        if r == 10:
            return str(n)
        neg = n < 0
        n = abs(n)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"
        if n == 0:
            return "0"
        out = []
        while n:
            out.append(digits[n % r])
            n //= r
        return ("-" if neg else "") + "".join(reversed(out))

    @staticmethod
    def toHexString(v: int) -> str:
        return format(_i64(v) & 0xFFFFFFFFFFFFFFFF, "x")

    @staticmethod
    def toBinaryString(v: int) -> str:
        return format(_i64(v) & 0xFFFFFFFFFFFFFFFF, "b")

    @staticmethod
    def bitCount(v: int) -> int:
        return (_i64(v) & 0xFFFFFFFFFFFFFFFF).bit_count()

    @staticmethod
    def numberOfLeadingZeros(v: int) -> int:
        u = _i64(v) & 0xFFFFFFFFFFFFFFFF
        return 64 - u.bit_length()

    @staticmethod
    def compare(a: int, b: int) -> int:
        a, b = _i64(a), _i64(b)
        return -1 if a < b else (1 if a > b else 0)

    @staticmethod
    def reverseBytes(v: int) -> int:
        return int.from_bytes((_i64(v) & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big"), "little", signed=True)

    @staticmethod
    def rotateLeft(v: int, dist: int) -> int:
        u = _i64(v) & 0xFFFFFFFFFFFFFFFF
        d = _i32(dist) & 63
        return _i64(((u << d) | (u >> ((64 - d) & 63))) & 0xFFFFFFFFFFFFFFFF)

    @staticmethod
    def rotateRight(v: int, dist: int) -> int:
        u = _i64(v) & 0xFFFFFFFFFFFFFFFF
        d = _i32(dist) & 63
        return _i64(((u >> d) | (u << ((64 - d) & 63))) & 0xFFFFFFFFFFFFFFFF)


class JDouble:
    MAX_VALUE = sys.float_info.max
    MIN_VALUE = 4.9e-324
    NaN = math.nan
    POSITIVE_INFINITY = math.inf
    NEGATIVE_INFINITY = -math.inf

    @staticmethod
    def parseDouble(s: str) -> float:
        try:
            return float(s.strip())
        except ValueError as exc:
            raise JNumberFormatException(f'For input string: "{s}"') from exc

    @staticmethod
    def isNaN(x: float) -> bool:
        return math.isnan(float(x))

    @staticmethod
    def isInfinite(x: float) -> bool:
        return math.isinf(float(x))

    @staticmethod
    def compare(a: float, b: float) -> int:
        af, bf = float(a), float(b)
        if math.isnan(af):
            return 0 if math.isnan(bf) else 1
        if math.isnan(bf):
            return -1
        if af < bf:
            return -1
        if af > bf:
            return 1
        if af == 0.0 and bf == 0.0:
            sa = 1 if math.copysign(1.0, af) < 0 else 0
            sb = 1 if math.copysign(1.0, bf) < 0 else 0
            return -1 if sa > sb else (1 if sa < sb else 0)
        return 0

    @staticmethod
    def toString(x: float) -> str:
        return _jfloat_str(float(x))


class JArrays:
    @staticmethod
    def sort(arr: JArray, lo: int | None = None, hi: int | None = None) -> None:
        if lo is None or hi is None:
            arr.sort(key=functools.cmp_to_key(_jcmp))
        else:
            sub = sorted(arr[_i32(lo):_i32(hi)], key=functools.cmp_to_key(_jcmp))
            arr[_i32(lo):_i32(hi)] = sub

    @staticmethod
    def fill(arr: JArray, val: Any) -> None:
        for i in range(len(arr)):
            arr[i] = val

    @staticmethod
    def copyOf(arr: JArray, new_len: int) -> JArray:
        n = _i32(new_len)
        default = 0 if arr.elem_kind in ("int", "long", "byte", "short", "char") else (0.0 if arr.elem_kind == "float" else None)
        res = list(arr[:n])
        if len(res) < n:
            res.extend([default] * (n - len(res)))
        return JArray(res, arr.elem_kind)

    @staticmethod
    def copyOfRange(arr: JArray, lo: int, hi: int) -> JArray:
        return JArray(list(arr[_i32(lo):_i32(hi)]), arr.elem_kind)

    @staticmethod
    def equals(a: JArray | None, b: JArray | None) -> bool:
        if a is b:
            return True
        if a is None or b is None or len(a) != len(b):
            return False
        return all(_jeq(x, y) for x, y in zip(a, b))

    @staticmethod
    def toString(arr: JArray | None) -> str:
        if arr is None:
            return "null"
        return "[" + ", ".join(_jstr(x) for x in arr) + "]"

    @staticmethod
    def asList(*items: Any) -> JList:
        if len(items) == 1 and isinstance(items[0], JArray):
            return JList(items[0])
        return JList(items)

    @staticmethod
    def binarySearch(arr: JArray, key: Any) -> int:
        idx = bisect.bisect_left(arr, key)
        if idx < len(arr) and arr[idx] == key:
            return idx
        return -(idx + 1)


class JCollections:
    @staticmethod
    def sort(lst: JList, cmp: Callable | None = None) -> None:
        lst.sort(cmp)

    @staticmethod
    def reverse(lst: JList) -> None:
        list.reverse(lst)

    @staticmethod
    def min(lst: Any) -> Any:
        return min(lst, key=functools.cmp_to_key(_jcmp))

    @staticmethod
    def max(lst: Any) -> Any:
        return max(lst, key=functools.cmp_to_key(_jcmp))

    @staticmethod
    def emptyList() -> JList:
        return JList()

    @staticmethod
    def emptyMap() -> JMap:
        return JMap()

    @staticmethod
    def emptySet() -> JSet:
        return JSet()

    @staticmethod
    def singletonList(x: Any) -> JList:
        return JList([x])

    @staticmethod
    def unmodifiableList(lst: JList) -> JList:
        return JList(lst)

    @staticmethod
    def swap(lst: JList, i: int, j: int) -> None:
        i, j = _i32(i), _i32(j)
        lst[i], lst[j] = lst[j], lst[i]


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
            h = _i32(31 * h + _jhash(v))
        return h

    @staticmethod
    def requireNonNull(x: Any, msg: Any = None) -> Any:
        if x is None:
            raise JNullPointerException(msg)
        return x

    @staticmethod
    def toString(x: Any, default: str = "null") -> str:
        return default if x is None else _jstr(x)

    @staticmethod
    def isNull(x: Any) -> bool:
        return x is None

    @staticmethod
    def nonNull(x: Any) -> bool:
        return x is not None


class JPattern(JObject):
    def __init__(self, regex: str, flags: int = 0):
        self._regex = regex
        self._pat = re.compile(regex, flags)

    @staticmethod
    def compile(regex: str, flags: int = 0) -> JPattern:
        return JPattern(regex, flags)

    def matcher(self, text: str) -> JMatcher:
        return JMatcher(self._pat, str(text))

    def split(self, text: str, limit: int = 0) -> JArray:
        return _jstr_split(str(text), self._regex, limit)


class JMatcher(JObject):
    def __init__(self, pat: re.Pattern[str], text: str):
        self._pat = pat
        self._text = text
        self._match: re.Match[str] | None = None
        self._pos = 0

    def matches(self) -> bool:
        self._match = self._pat.fullmatch(self._text)
        return self._match is not None

    def find(self) -> bool:
        self._match = self._pat.search(self._text, self._pos)
        if self._match is None:
            return False
        self._pos = self._match.end()
        return True

    def group(self, idx: int = 0) -> str | None:
        if self._match is None:
            raise JIllegalStateException("No match found")
        return self._match.group(_i32(idx))

    def start(self, idx: int = 0) -> int:
        if self._match is None:
            raise JIllegalStateException("No match found")
        return self._match.start(_i32(idx))

    def end(self, idx: int = 0) -> int:
        if self._match is None:
            raise JIllegalStateException("No match found")
        return self._match.end(_i32(idx))

    def replaceAll(self, repl: str) -> str:
        return self._pat.sub(repl, self._text)

    def replaceFirst(self, repl: str) -> str:
        return self._pat.sub(repl, self._text, count=1)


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
    TEN: JBigInteger

    def __init__(self, val: int | str, radix: int = 10):
        if isinstance(val, str):
            self._v = int(val.strip(), _i32(radix))
        else:
            self._v = int(val)

    @staticmethod
    def valueOf(val: int) -> JBigInteger:
        return JBigInteger(int(val))

    def add(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v + o._v)

    def subtract(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v - o._v)

    def multiply(self, o: JBigInteger) -> JBigInteger:
        return JBigInteger(self._v * o._v)

    def divide(self, o: JBigInteger) -> JBigInteger:
        if o._v == 0:
            raise JArithmeticException("BigInteger divide by zero")
        q = abs(self._v) // abs(o._v)
        return JBigInteger(-q if (self._v < 0) ^ (o._v < 0) else q)

    def remainder(self, o: JBigInteger) -> JBigInteger:
        if o._v == 0:
            raise JArithmeticException("BigInteger divide by zero")
        r = abs(self._v) % abs(o._v)
        return JBigInteger(-r if self._v < 0 else r)

    def mod(self, o: JBigInteger) -> JBigInteger:
        if o._v <= 0:
            raise JArithmeticException("BigInteger: modulus not positive")
        return JBigInteger(self._v % o._v)

    def pow(self, exp: int) -> JBigInteger:
        return JBigInteger(pow(self._v, _i32(exp)))

    def negate(self) -> JBigInteger:
        return JBigInteger(-self._v)

    def abs(self) -> JBigInteger:
        return JBigInteger(abs(self._v))

    def intValue(self) -> int:
        return _i32(self._v)

    def longValue(self) -> int:
        return _i64(self._v)

    def compareTo(self, o: JBigInteger) -> int:
        return -1 if self._v < o._v else (1 if self._v > o._v else 0)

    def equals(self, o: Any) -> bool:
        return isinstance(o, JBigInteger) and self._v == o._v

    def bitLength(self) -> int:
        return self._v.bit_length() if self._v >= 0 else (-self._v - 1).bit_length()

    def toByteArray(self) -> JArray:
        if self._v == 0:
            return JArray([0], "byte")
        nbytes = (self.bitLength() + 8) // 8
        raw = self._v.to_bytes(nbytes, "big", signed=True)
        return JArray([_i8(b) for b in raw], "byte")

    def toString(self, radix: int = 10) -> str:
        if radix == 10:
            return str(self._v)
        return JLong.toString(self._v, radix)


JBigInteger.ZERO = JBigInteger(0)
JBigInteger.ONE = JBigInteger(1)
JBigInteger.TEN = JBigInteger(10)


class _PrintStream:
    def __init__(self, stream):
        # A Windows console page or a C locale cannot print most text.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
        self._stream = stream

    def println(self, x: Any = "") -> None:
        self._stream.write(_jstr(x) + "\n")
        self._stream.flush()

    def print(self, x: Any = "") -> None:
        self._stream.write(_jstr(x))
        self._stream.flush()

    def printf(self, fmt: str, *args: Any) -> _PrintStream:
        self._stream.write(_jstr_format(fmt, *args))
        self._stream.flush()
        return self


class JSystem:
    out = _PrintStream(sys.stdout)
    err = _PrintStream(sys.stderr)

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
    def __init__(self, items):
        self._items = list(items)

    @staticmethod
    def of(*items: Any) -> JStream:
        if len(items) == 1 and isinstance(items[0], JArray):
            return JStream(list(items[0]))
        return JStream(list(items))

    def filter(self, pred: Callable[[Any], bool]) -> JStream:
        return JStream([x for x in self._items if pred(x)])

    def map(self, fn: Callable[[Any], Any]) -> JStream:
        return JStream([fn(x) for x in self._items])

    def mapToInt(self, fn: Callable[[Any], int]) -> JIntStream:
        return JIntStream([_i32(fn(x)) for x in self._items])

    def flatMap(self, fn: Callable[[Any], Any]) -> JStream:
        out = []
        for x in self._items:
            sub = fn(x)
            out.extend(sub._items if isinstance(sub, JStream) else list(sub))
        return JStream(out)

    def distinct(self) -> JStream:
        out = []
        seen = []
        for x in self._items:
            if not any(_jeq(s, x) for s in seen):
                seen.append(x)
                out.append(x)
        return JStream(out)

    def sorted(self, cmp: Callable | None = None) -> JStream:
        if cmp is None:
            return JStream(sorted(self._items, key=functools.cmp_to_key(_jcmp)))
        return JStream(sorted(self._items, key=functools.cmp_to_key(cmp)))

    def limit(self, n: int) -> JStream:
        return JStream(self._items[:max(0, _i64(n))])

    def skip(self, n: int) -> JStream:
        return JStream(self._items[max(0, _i64(n)):])

    def forEach(self, fn: Callable[[Any], None]) -> None:
        for x in self._items:
            fn(x)

    def count(self) -> int:
        return len(self._items)

    def anyMatch(self, pred: Callable[[Any], bool]) -> bool:
        return any(pred(x) for x in self._items)

    def allMatch(self, pred: Callable[[Any], bool]) -> bool:
        return all(pred(x) for x in self._items)

    def noneMatch(self, pred: Callable[[Any], bool]) -> bool:
        return not any(pred(x) for x in self._items)

    def findFirst(self) -> JOptional:
        return JOptional.ofNullable(self._items[0]) if self._items else JOptional.empty()

    def reduce(self, *args: Any) -> Any:
        if len(args) == 1:
            fn = args[0]
            if not self._items:
                return JOptional.empty()
            acc = self._items[0]
            for x in self._items[1:]:
                acc = fn(acc, x)
            return JOptional.ofNullable(acc)
        acc, fn = args[0], args[1]
        for x in self._items:
            acc = fn(acc, x)
        return acc

    def toList(self) -> JList:
        return JList(self._items)

    def collect(self, collector: Callable[[list[Any]], Any]) -> Any:
        return collector(self._items)


class JIntStream(JStream):
    @staticmethod
    def range(start: int, end: int) -> JIntStream:
        return JIntStream(range(_i32(start), _i32(end)))

    @staticmethod
    def rangeClosed(start: int, end: int) -> JIntStream:
        return JIntStream(range(_i32(start), _i32(end) + 1))

    def sum(self) -> int:
        return _i32(sum(self._items))

    def min(self) -> JOptional:
        return JOptional.of(min(self._items)) if self._items else JOptional.empty()

    def max(self) -> JOptional:
        return JOptional.of(max(self._items)) if self._items else JOptional.empty()

    def boxed(self) -> JStream:
        return JStream(self._items)


class JCollectors:
    @staticmethod
    def toList() -> Callable[[list[Any]], JList]:
        return lambda items: JList(items)

    @staticmethod
    def toSet() -> Callable[[list[Any]], JSet]:
        return lambda items: JSet(items)

    @staticmethod
    def joining(delimiter: str = "", prefix: str = "", suffix: str = "") -> Callable[[list[Any]], str]:
        return lambda items: prefix + delimiter.join(_jstr(x) for x in items) + suffix

    @staticmethod
    def counting() -> Callable[[list[Any]], int]:
        return lambda items: len(items)

    @staticmethod
    def summingInt(fn: Callable[[Any], int]) -> Callable[[list[Any]], int]:
        return lambda items: _i32(sum(_i32(fn(x)) for x in items))

    @staticmethod
    def groupingBy(classifier: Callable[[Any], Any], downstream: Callable | None = None) -> Callable[[list[Any]], JMap]:
        def _collect(items: list[Any]) -> JMap:
            groups: dict[Any, list[Any]] = {}
            for x in items:
                k = classifier(x)
                groups.setdefault(k, []).append(x)
            res = JMap()
            for k, v in groups.items():
                res.put(k, downstream(v) if downstream is not None else JList(v))
            return res
        return _collect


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
    HALF_UP = decimal.ROUND_HALF_UP
    HALF_EVEN = decimal.ROUND_HALF_EVEN
    HALF_DOWN = decimal.ROUND_HALF_DOWN
    FLOOR = decimal.ROUND_FLOOR
    CEILING = decimal.ROUND_CEILING
    UP = decimal.ROUND_UP
    DOWN = decimal.ROUND_DOWN


class JBigDecimal(JObject):
    def __init__(self, val: Any):
        if isinstance(val, decimal.Decimal):
            self._d = val
        elif isinstance(val, JBigDecimal):
            self._d = val._d
        elif isinstance(val, float):
            self._d = decimal.Decimal(str(val))
        else:
            self._d = decimal.Decimal(str(val))

    @staticmethod
    def valueOf(val: Any) -> JBigDecimal:
        return JBigDecimal(val)

    def add(self, o: JBigDecimal) -> JBigDecimal:
        return JBigDecimal(self._d + o._d)

    def subtract(self, o: JBigDecimal) -> JBigDecimal:
        return JBigDecimal(self._d - o._d)

    def multiply(self, o: JBigDecimal) -> JBigDecimal:
        return JBigDecimal(self._d * o._d)

    def divide(self, o: JBigDecimal, scale: int | None = None, mode: str | None = None) -> JBigDecimal:
        if scale is not None and mode is not None:
            return JBigDecimal((self._d / o._d).quantize(decimal.Decimal(1).scaleb(-_i32(scale)), rounding=mode))
        return JBigDecimal(self._d / o._d)

    def setScale(self, scale: int, mode: str = decimal.ROUND_HALF_EVEN) -> JBigDecimal:
        return JBigDecimal(self._d.quantize(decimal.Decimal(1).scaleb(-_i32(scale)), rounding=mode))

    def compareTo(self, o: JBigDecimal) -> int:
        return -1 if self._d < o._d else (1 if self._d > o._d else 0)

    def toPlainString(self) -> str:
        return format(self._d, "f")

    def doubleValue(self) -> float:
        return float(self._d)

    def intValue(self) -> int:
        return _i32(int(self._d))

    def toString(self) -> str:
        return format(self._d, "f")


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
