"""Zero-dependency Python 3.12+ runtime for compiler-backed TypeScript/JS -> Python translations."""
from __future__ import annotations

import asyncio
import base64
import datetime
import decimal
import functools
import hashlib
import hmac
import json
import math
import os
import posixpath
import re
import struct
import sys
import unicodedata
import urllib.parse
from typing import Any, Callable

TRAP_EXIT_CODE = 70


def _trap(member: str) -> Any:
    _utf8(sys.stderr).write(f"TRAP: unmapped JS/TS runtime member: {member}\n")
    sys.stderr.flush()
    raise SystemExit(TRAP_EXIT_CODE)


class _UndefinedType:
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "undefined"

    def __str__(self) -> str:
        return "undefined"


UNDEFINED = _UndefinedType()


class JSSymbol:
    """Unique ECMAScript Symbol value with identity equality."""

    def __init__(self, description: Any = UNDEFINED):
        self.description = UNDEFINED if description is UNDEFINED else js_str(description)

    def toString(self) -> str:
        desc = "" if self.description is UNDEFINED else self.description
        return f"Symbol({desc})"

    def __repr__(self) -> str:
        return self.toString()


class _StaticProperty:
    """Descriptor for ES6 ``static get`` accessors on classes (works on Python 3.12+)."""

    def __init__(self, fget: Callable[[], Any]):
        self.fget = fget

    def __get__(self, obj: Any, objtype: Any = None) -> Any:
        return self.fget()


def js_process_env() -> JSObj:
    """Snapshot of process environment variables (``process.env``)."""
    return JSObj(os.environ)


class _Break(BaseException):
    def __init__(self, label: str = ""):
        self.label = label


class _Continue(BaseException):
    def __init__(self, label: str = ""):
        self.label = label


class JSError(Exception):
    def __init__(self, message: Any = "", name: str = "Error"):
        self.name = name
        self.message = "" if message is UNDEFINED else js_str(message)
        super().__init__(self.message)

    def toString(self) -> str:
        return f"{self.name}: {self.message}" if self.message else self.name


class JSTypeError(JSError):
    def __init__(self, message: Any = ""):
        super().__init__(message, "TypeError")


class JSRangeError(JSError):
    def __init__(self, message: Any = ""):
        super().__init__(message, "RangeError")


def js_i32(x: Any) -> int:
    n = js_num(x)
    if math.isnan(n) or math.isinf(n) or n == 0:
        return 0
    v = int(math.trunc(n)) & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def js_u32(x: Any) -> int:
    return js_i32(x) & 0xFFFFFFFF


def _utf8(stream: Any) -> Any:
    """Node.js always writes UTF-8; a Windows console page or a C locale cannot print most text."""
    if hasattr(stream, "reconfigure") and stream.encoding.lower() != "utf-8":
        stream.reconfigure(encoding="utf-8")
    return stream


def js_num(x: Any) -> float:
    if x is UNDEFINED:
        return math.nan
    if x is None or x is False:
        return 0.0
    if x is True:
        return 1.0
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        s = x.strip()
        if s == "":
            return 0.0
        try:
            return float(s)
        except ValueError:
            return math.nan
    return math.nan


def js_num_str(x: float | int) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "-Infinity" if x < 0 else "Infinity"
    if x == 0.0:
        return "0"
    if x.is_integer() and abs(x) < 1e21:
        # Shortest digits that identify the number, then zeros: 9223372036854776000, not ...775808.
        return str(int(decimal.Decimal(repr(x))))
    s = repr(x)
    if "e-" in s and abs(x) >= 1e-6:
        return format(decimal.Decimal(s), "f")
    return s.replace("e-0", "e-")


def js_str(x: Any) -> str:
    if x is UNDEFINED:
        return "undefined"
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, (int, float)):
        return js_num_str(x)
    if isinstance(x, str):
        return x
    if isinstance(x, JSArray):
        return ",".join("" if (el is None or el is UNDEFINED) else js_str(el) for el in x)
    if isinstance(x, JSError):
        return x.toString()
    if hasattr(x, "toString") and callable(x.toString):
        return str(x.toString())
    if isinstance(x, dict):
        return "[object Object]"
    return str(x)


def js_log_val(x: Any) -> str:
    if x is UNDEFINED:
        return "undefined"
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, (int, float)):
        if isinstance(x, float) and x == 0.0 and math.copysign(1.0, x) < 0:
            return "-0"
        return js_num_str(x)
    if isinstance(x, str):
        return x
    if isinstance(x, JSArray):
        return "[ " + ", ".join(repr(el) if isinstance(el, str) else js_log_val(el) for el in x) + " ]"
    if isinstance(x, JSError):
        return x.toString()
    return str(x)


def js_console_log(*args: Any) -> None:
    _utf8(sys.stdout).write(" ".join(js_log_val(a) for a in args) + "\n")
    sys.stdout.flush()


def js_console_error(*args: Any) -> None:
    _utf8(sys.stderr).write(" ".join(js_log_val(a) for a in args) + "\n")
    sys.stderr.flush()


def js_truthy(x: Any) -> bool:
    if x is UNDEFINED or x is None or x is False:
        return False
    if isinstance(x, (int, float)):
        return x != 0 and not math.isnan(x)
    if isinstance(x, str):
        return len(x) > 0
    return True


def js_typeof(x: Any) -> str:
    if x is UNDEFINED:
        return "undefined"
    if x is None:
        return "object"
    if isinstance(x, bool):
        return "boolean"
    if isinstance(x, (int, float)):
        return "number"
    if isinstance(x, str):
        return "string"
    if isinstance(x, JSSymbol):
        return "symbol"
    if callable(x):
        return "function"
    return "object"


def js_strict_eq(a: Any, b: Any) -> bool:
    if a is UNDEFINED or b is UNDEFINED:
        return a is b
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) or math.isnan(b):
            return False
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a is b


def js_eq(a: Any, b: Any) -> bool:
    if (a is None and b is UNDEFINED) or (a is UNDEFINED and b is None):
        return True
    if type(a) is type(b) or (isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)) and not isinstance(b, bool)):
        return js_strict_eq(a, b)
    if isinstance(a, bool):
        return js_eq(1 if a else 0, b)
    if isinstance(b, bool):
        return js_eq(a, 1 if b else 0)
    if isinstance(a, (int, float)) and isinstance(b, str):
        return js_strict_eq(float(a), js_num(b))
    if isinstance(a, str) and isinstance(b, (int, float)):
        return js_strict_eq(js_num(a), float(b))
    return a is b


def js_add(a: Any, b: Any) -> Any:
    if isinstance(a, str) or isinstance(b, str):
        return js_str(a) + js_str(b)
    if isinstance(a, int) and not isinstance(a, bool) and isinstance(b, int) and not isinstance(b, bool):
        total = a + b
        return total if -(2**53) <= total <= 2**53 else float(total)
    return js_num(a) + js_num(b)


def js_div(a: Any, b: Any) -> float:
    af, bf = js_num(a), js_num(b)
    if bf == 0.0:
        if af == 0.0 or math.isnan(af):
            return math.nan
        sign = -1.0 if (math.copysign(1.0, af) * math.copysign(1.0, bf)) < 0 else 1.0
        return math.copysign(math.inf, sign)
    return af / bf


def js_mod(a: Any, b: Any) -> float:
    af, bf = js_num(a), js_num(b)
    if bf == 0.0 or math.isnan(af) or math.isnan(bf) or math.isinf(af):
        return math.nan
    if math.isinf(bf):
        return af
    return math.fmod(af, bf)


def js_bigint_div(a: Any, b: Any) -> int:
    ai, bi = int(a), int(b)
    if bi == 0:
        raise JSRangeError("Division by zero")
    q = abs(ai) // abs(bi)
    return -q if (ai < 0) ^ (bi < 0) else q


def js_bigint_mod(a: Any, b: Any) -> int:
    ai, bi = int(a), int(b)
    if bi == 0:
        raise JSRangeError("Division by zero")
    r = abs(ai) % abs(bi)
    return -r if ai < 0 else r


def js_bigint_shl(a: Any, b: Any) -> int:
    ai, bi = int(a), int(b)
    return ai << bi if bi >= 0 else ai >> (-bi)


def js_bigint_shr(a: Any, b: Any) -> int:
    ai, bi = int(a), int(b)
    return ai >> bi if bi >= 0 else ai << (-bi)


def js_fround(x: Any) -> float:
    xf = js_num(x)
    if math.isnan(xf) or math.isinf(xf) or xf == 0.0:
        return xf
    try:
        return struct.unpack("f", struct.pack("f", xf))[0]
    except OverflowError:
        return math.copysign(math.inf, xf)


def js_round(x: Any) -> float:
    # ECMAScript Math.round: half toward +infinity
    xf = js_num(x)
    if math.isnan(xf) or math.isinf(xf) or xf == 0.0:
        return xf
    if -0.5 <= xf < 0.0:
        return -0.0
    return float(math.floor(xf + 0.5))


def js_to_fixed(x: Any, digits: int = 0) -> str:
    xf = js_num(x)
    if math.isnan(xf):
        return "NaN"
    if math.isinf(xf):
        return "-Infinity" if xf < 0 else "Infinity"
    d = max(0, int(digits))
    return f"{xf:.{d}f}"


def js_parse_int(s: Any, radix: Any = UNDEFINED) -> float:
    txt = js_str(s).strip()
    if not txt:
        return math.nan
    r = 0 if (radix is UNDEFINED or radix is None) else js_i32(radix)
    sign = 1
    if txt[0] in ("+", "-"):
        sign = -1 if txt[0] == "-" else 1
        txt = txt[1:]
    if r == 0:
        if txt.lower().startswith("0x"):
            r = 16
            txt = txt[2:]
        else:
            r = 10
    elif r == 16 and txt.lower().startswith("0x"):
        txt = txt[2:]
    if r < 2 or r > 36:
        return math.nan
    valid = "0123456789abcdefghijklmnopqrstuvwxyz"[:r]
    end = 0
    while end < len(txt) and txt[end].lower() in valid:
        end += 1
    if end == 0:
        return math.nan
    return float(sign * int(txt[:end], r))


def js_parse_float(s: Any) -> float:
    txt = js_str(s).strip()
    m = re.match(r"^[+-]?(?:Infinity|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)", txt)
    if not m:
        return math.nan
    token = m.group(0)
    if token.endswith("Infinity"):
        return -math.inf if token.startswith("-") else math.inf
    return float(token)


class JSObj(dict):
    """JS object supporting both dot-attribute and bracket access."""

    def __getattr__(self, key: str) -> Any:
        if key in self:
            return self[key]
        return UNDEFINED

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value

    def __delattr__(self, key: str) -> None:
        self.pop(key, None)


class JSNamespace(JSObj):
    """The exports of a module. A live export is read from its variable each time."""

    def live(self, name: str, read: Callable[[], Any]) -> None:
        dict.__setitem__(self, name, _LiveExport(read))

    def live_all(self, other: JSNamespace) -> None:
        for name in other:
            if name != "default" and name not in self:
                self.live(name, functools.partial(other.get, name, UNDEFINED))

    def get(self, key: str, default: Any = UNDEFINED) -> Any:
        value = dict.get(self, key, default)
        return value.read() if isinstance(value, _LiveExport) else value

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def values(self) -> Any:
        return [self.get(name) for name in self]

    def items(self) -> Any:
        return [(name, self.get(name)) for name in self]


class _LiveExport:
    def __init__(self, read: Callable[[], Any]):
        self.read = read


def js_builtin(obj: Any) -> Any:
    """`obj`, if its methods call back at once and keep nothing. Stops for any other object."""
    if obj is None or obj is UNDEFINED or isinstance(obj, (str, list, JSMap, JSSet)):
        return obj
    return _trap("callback made in a loop and given to an object of unknown type")


def js_str_ends_with(s: Any, sub: Any, end: Any = UNDEFINED) -> bool:
    txt = js_str(s)
    return (txt if end is UNDEFINED else txt[:max(0, js_i32(end))]).endswith(js_str(sub))


def js_str_pad(s: Any, at_start: bool, width: Any = 0, fill: Any = UNDEFINED) -> str:
    txt = js_str(s)
    unit = " " if fill is UNDEFINED else js_str(fill)
    need = js_i32(width) - len(txt.encode("utf-16-le", "surrogatepass")) // 2
    if need <= 0 or not unit:
        return txt
    pad = (unit * (need // len(unit) + 1))[:need]
    return pad + txt if at_start else txt + pad


def _index_of_key(key: Any) -> int | None:
    """The element a property key names, or None when it names an ordinary property such as -1 or 1.5."""
    if isinstance(key, bool):
        return None
    if isinstance(key, str):
        return int(key) if key.isascii() and key.isdigit() and str(int(key)) == key else None
    if isinstance(key, (int, float)) and key >= 0 and key == key and key != math.inf and int(key) == key:
        return int(key)
    return None


def js_method(obj: Any, name: str) -> Any:
    """The method `name` of `obj`, where a plain object's own member wins over the dict method."""
    if type(obj) in (JSObj, JSNamespace) and name in obj:
        return obj[name]
    return getattr(obj, name)


def js_get(obj: Any, key: Any) -> Any:
    if obj is None or obj is UNDEFINED:
        raise JSTypeError(f"Cannot read properties of {obj} (reading {key!r})")
    if isinstance(obj, str):
        if key == "length":
            return len(obj.encode("utf-16-le", "surrogatepass")) // 2
        i = _index_of_key(key)
        if i is not None:
            if obj.isascii():
                return obj[i] if i < len(obj) else UNDEFINED
            unit = obj.encode("utf-16-le", "surrogatepass")[2 * i:2 * i + 2]
            return unit.decode("utf-16-le", "surrogatepass") if unit else UNDEFINED
    if isinstance(obj, JSArray):
        if key == "length":
            return len(obj)
        i = _index_of_key(key)
        if i is not None:
            return obj[i] if i < len(obj) else UNDEFINED
        if not isinstance(key, str):
            return vars(obj).get(js_str(key), UNDEFINED)
    if isinstance(obj, (JSMap, JSSet)):
        if key == "size":
            return len(obj)
    if isinstance(obj, dict):
        return obj.get(str(key) if not isinstance(key, str) else key, UNDEFINED)
    if hasattr(obj, str(key)):
        return getattr(obj, str(key))
    return UNDEFINED


def js_set(obj: Any, key: Any, val: Any) -> Any:
    if obj is None or obj is UNDEFINED:
        raise JSTypeError(f"Cannot set properties of {obj} (setting {key!r})")
    if isinstance(obj, JSArray):
        i = _index_of_key(key)
        if i is not None:
            while len(obj) <= i:
                obj.append(UNDEFINED)
            obj[i] = val
            return val
        if not isinstance(key, str):
            setattr(obj, js_str(key), val)
            return val
    if isinstance(obj, dict):
        obj[str(key) if not isinstance(key, str) else key] = val
        return val
    setattr(obj, str(key), val)
    return val


def js_update_prop(obj: Any, key: Any, delta: int | float, post: bool = True) -> Any:
    old = js_num(js_get(obj, key))
    new = old + delta
    js_set(obj, key, new)
    return old if post else new


def _call_cb(fn: Callable, *args: Any) -> Any:
    import inspect
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
            return fn(*args)
        return fn(*args[:sum(p.kind != inspect.Parameter.KEYWORD_ONLY for p in params)])
    except (TypeError, ValueError):
        return fn(*args)


class JSArray(list):
    def __init__(self, items=()):
        super().__init__(items)

    @property
    def length(self) -> int:
        return len(self)

    @length.setter
    def length(self, n: int) -> None:
        sz = max(0, int(n))
        if sz < len(self):
            del self[sz:]
        elif sz > len(self):
            self.extend([UNDEFINED] * (sz - len(self)))

    def push(self, *items: Any) -> int:
        self.extend(items)
        return len(self)

    def pop(self, index: int = -1) -> Any:
        if not self:
            return UNDEFINED
        return super().pop(index)

    def shift(self) -> Any:
        if not self:
            return UNDEFINED
        return super().pop(0)

    def unshift(self, *items: Any) -> int:
        self[0:0] = list(items)
        return len(self)

    def slice(self, start: Any = 0, end: Any = UNDEFINED) -> JSArray:
        n = len(self)
        s = 0 if (start is UNDEFINED or start is None) else int(start)
        e = n if (end is UNDEFINED or end is None) else int(end)
        if s < 0:
            s = max(0, n + s)
        if e < 0:
            e = max(0, n + e)
        return JSArray(list.__getitem__(self, slice(s, e)))

    def splice(self, start: int, delete_count: Any = UNDEFINED, *items: Any) -> JSArray:
        n = len(self)
        s = int(start)
        if s < 0:
            s = max(0, n + s)
        else:
            s = min(s, n)
        dc = n - s if delete_count is UNDEFINED else max(0, int(delete_count))
        removed = JSArray(self[s:s + dc])
        self[s:s + dc] = list(items)
        return removed

    def concat(self, *others: Any) -> JSArray:
        out = JSArray(self)
        for o in others:
            if isinstance(o, list):
                out.extend(o)
            else:
                out.append(o)
        return out

    def join(self, sep: Any = ",") -> str:
        s = "," if sep is UNDEFINED else js_str(sep)
        return s.join("" if (el is None or el is UNDEFINED) else js_str(el) for el in self)

    def includes(self, val: Any) -> bool:
        return any(js_strict_eq(el, val) or (isinstance(el, float) and math.isnan(el) and isinstance(val, float) and math.isnan(val)) for el in self)

    def indexOf(self, val: Any, start: int = 0) -> int:
        for i in range(max(0, int(start)), len(self)):
            if js_strict_eq(self[i], val):
                return i
        return -1

    def lastIndexOf(self, val: Any) -> int:
        for i in range(len(self) - 1, -1, -1):
            if js_strict_eq(self[i], val):
                return i
        return -1

    def reverse(self) -> JSArray:
        list.reverse(self)
        return self

    def sort(self, cmp: Callable | None = None) -> JSArray:
        if cmp is None:
            list.sort(self, key=lambda x: js_str(x))
        else:
            def _cmp(a, b):
                r = js_num(cmp(a, b))
                return -1 if r < 0 else (1 if r > 0 else 0)
            list.sort(self, key=functools.cmp_to_key(_cmp))
        return self

    def map(self, fn: Callable) -> JSArray:
        return JSArray([_call_cb(fn, el, i, self) for i, el in enumerate(self)])

    def filter(self, fn: Callable) -> JSArray:
        return JSArray([el for i, el in enumerate(self) if js_truthy(_call_cb(fn, el, i, self))])

    def forEach(self, fn: Callable) -> None:
        for i, el in enumerate(self):
            _call_cb(fn, el, i, self)

    def reduce(self, fn: Callable, init: Any = UNDEFINED) -> Any:
        if init is UNDEFINED:
            if not self:
                raise JSTypeError("Reduce of empty array with no initial value")
            acc = self[0]
            start = 1
        else:
            acc = init
            start = 0
        for i in range(start, len(self)):
            acc = _call_cb(fn, acc, self[i], i, self)
        return acc

    def find(self, fn: Callable) -> Any:
        for i, el in enumerate(self):
            if js_truthy(_call_cb(fn, el, i, self)):
                return el
        return UNDEFINED

    def findIndex(self, fn: Callable) -> int:
        for i, el in enumerate(self):
            if js_truthy(_call_cb(fn, el, i, self)):
                return i
        return -1

    def some(self, fn: Callable) -> bool:
        return any(js_truthy(_call_cb(fn, el, i, self)) for i, el in enumerate(self))

    def every(self, fn: Callable) -> bool:
        return all(js_truthy(_call_cb(fn, el, i, self)) for i, el in enumerate(self))

    def flat(self, depth: int = 1) -> JSArray:
        out = JSArray()
        for el in self:
            if isinstance(el, list) and depth > 0:
                out.extend(JSArray(el).flat(depth - 1))
            else:
                out.append(el)
        return out

    def flatMap(self, fn: Callable) -> JSArray:
        return self.map(fn).flat(1)

    def fill(self, val: Any, start: int = 0, end: Any = UNDEFINED) -> JSArray:
        n = len(self)
        s = max(0, int(start))
        e = n if end is UNDEFINED else min(n, int(end))
        for i in range(s, e):
            self[i] = val
        return self

    def __getitem__(self, i: Any) -> Any:
        if isinstance(i, slice):
            return super().__getitem__(i)
        idx = int(i)
        return super().__getitem__(idx) if 0 <= idx < len(self) else UNDEFINED

    def __setitem__(self, i: Any, val: Any) -> None:
        if isinstance(i, slice):
            super().__setitem__(i, val)
            return
        idx = int(i)
        while len(self) <= idx:
            self.append(UNDEFINED)
        super().__setitem__(idx, val)

    # ES2022 Array methods
    def at(self, idx: int) -> Any:
        i = int(idx)
        n = len(self)
        if i < 0:
            i += n
        return list.__getitem__(self, i) if 0 <= i < n else UNDEFINED

    def findLast(self, fn: Callable) -> Any:
        for i in range(len(self) - 1, -1, -1):
            if js_truthy(_call_cb(fn, self[i], i, self)):
                return self[i]
        return UNDEFINED

    def findLastIndex(self, fn: Callable) -> int:
        for i in range(len(self) - 1, -1, -1):
            if js_truthy(_call_cb(fn, self[i], i, self)):
                return i
        return -1

    def toSorted(self, cmp: Callable | None = None) -> JSArray:
        return JSArray(self).sort(cmp)

    def toReversed(self) -> JSArray:
        return JSArray(reversed(self))

    def reduceRight(self, fn: Callable, init: Any = UNDEFINED) -> Any:
        if init is UNDEFINED:
            if not self:
                raise JSTypeError("Reduce of empty array with no initial value")
            acc = self[-1]
            start = len(self) - 2
        else:
            acc = init
            start = len(self) - 1
        for i in range(start, -1, -1):
            acc = _call_cb(fn, acc, self[i], i, self)
        return acc


class JSIterator(JSArray):
    """ECMAScript iterable iterator returned by Map/Set keys(), values(), entries()."""

    def __init__(self, items=()):
        super().__init__(items)
        self._iter_pos = 0

    def next(self) -> JSObj:
        if self._iter_pos < len(self):
            val = list.__getitem__(self, self._iter_pos)
            self._iter_pos += 1
            return JSObj({"value": val, "done": False})
        return JSObj({"value": UNDEFINED, "done": True})


_NAN_KEY = object()


def _map_key(k: Any) -> Any:
    """A Python key with JavaScript's SameValueZero equality: true is not 1, NaN is itself, objects compare by identity."""
    if isinstance(k, bool):
        return (bool, k)
    if isinstance(k, float) and k != k:
        return _NAN_KEY
    if k is None or k is UNDEFINED or isinstance(k, (int, float, str)):
        return k
    return (id, id(k))


class JSMap:
    def __init__(self, entries=()):
        self._data: dict[Any, tuple[Any, Any]] = {}
        for k, v in () if entries is None or entries is UNDEFINED else entries:
            self.set(k, v)

    @property
    def size(self) -> int:
        return len(self._data)

    def get(self, k: Any) -> Any:
        return self._data.get(_map_key(k), (k, UNDEFINED))[1]

    def set(self, k: Any, v: Any) -> JSMap:
        at = _map_key(k)
        kept = self._data.get(at)
        self._data[at] = (kept[0] if kept else 0 if at == 0 else k, v)
        return self

    def has(self, k: Any) -> bool:
        return _map_key(k) in self._data

    def delete(self, k: Any) -> bool:
        return self._data.pop(_map_key(k), None) is not None

    def clear(self) -> None:
        self._data.clear()

    def keys(self) -> JSIterator:
        return JSIterator([k for k, _ in self._data.values()])

    def values(self) -> JSIterator:
        return JSIterator([v for _, v in self._data.values()])

    def entries(self) -> JSIterator:
        return JSIterator([JSArray(pair) for pair in self._data.values()])

    def forEach(self, fn: Callable) -> None:
        for k, v in list(self._data.values()):
            _call_cb(fn, v, k, self)

    def __iter__(self):
        return iter([JSArray(pair) for pair in self._data.values()])

    def __len__(self) -> int:
        return len(self._data)


class JSSet:
    def __init__(self, items=()):
        self._data: dict[Any, tuple[Any]] = {}
        for x in () if items is None or items is UNDEFINED else items:
            self.add(x)

    @property
    def size(self) -> int:
        return len(self._data)

    def add(self, x: Any) -> JSSet:
        at = _map_key(x)
        self._data.setdefault(at, (0 if at == 0 else x,))
        return self

    def has(self, x: Any) -> bool:
        return _map_key(x) in self._data

    def delete(self, x: Any) -> bool:
        return self._data.pop(_map_key(x), None) is not None

    def clear(self) -> None:
        self._data.clear()

    def values(self) -> JSIterator:
        return JSIterator(self)

    def forEach(self, fn: Callable) -> None:
        for x in self:
            _call_cb(fn, x, x, self)

    def __iter__(self):
        return iter([x for x, in self._data.values()])

    def __len__(self) -> int:
        return len(self._data)


class JSRegExp:
    def __init__(self, pattern: str, flags: Any = ""):
        self.source = js_str(pattern)
        self.flags = "" if (flags is UNDEFINED or flags is None) else js_str(flags)
        py_flags = 0
        if "i" in self.flags:
            py_flags |= re.IGNORECASE
        if "m" in self.flags:
            py_flags |= re.MULTILINE
        if "s" in self.flags:
            py_flags |= re.DOTALL
        self._pat = re.compile(self.source, py_flags)
        self.global_ = "g" in self.flags
        self.sticky = "y" in self.flags
        self.lastIndex = 0

    def test(self, text: Any) -> bool:
        if self.global_ or self.sticky:
            return self.exec(text) is not None
        return self._pat.search(js_str(text)) is not None

    def exec(self, text: Any) -> Any:
        s = js_str(text)
        if self.global_ or self.sticky:
            raw_idx = self.lastIndex
            start = 0 if (raw_idx is UNDEFINED or raw_idx is None) else max(0, int(raw_idx))
            if start > len(s):
                self.lastIndex = 0
                return None
            m = self._pat.match(s, start) if self.sticky else self._pat.search(s, start)
            if m is None:
                self.lastIndex = 0
                return None
            self.lastIndex = m.end()
        else:
            m = self._pat.search(s)
            if m is None:
                return None
        groups = [UNDEFINED if g is None else g for g in m.groups()]
        res = JSArray([m.group(0), *groups])
        res.index = m.start()
        res.input = s
        return res


def js_str_split(s: str, sep: Any, limit: Any = UNDEFINED) -> JSArray:
    text = js_str(s)
    if isinstance(sep, JSRegExp):
        parts = sep._pat.split(text)
    elif sep == "":
        parts = list(text)
    else:
        parts = text.split(js_str(sep))
    if limit is not UNDEFINED:
        parts = parts[:max(0, int(limit))]
    return JSArray(parts)


_JS_REPL_RE = re.compile(r"\$(\$|&|`|\'|\d{1,2})")


def _js_re_sub(pat: re.Pattern[str], repl: Any, text: str, count: int = 0) -> str:
    if callable(repl):
        def _cb(m: re.Match[str]) -> str:
            groups = [UNDEFINED if g is None else g for g in m.groups()]
            return js_str(_call_cb(repl, m.group(0), *groups, m.start(), text))
        return pat.sub(_cb, text, count=count)
    repl_s = js_str(repl)

    def _expand(m: re.Match[str]) -> str:
        def _token(tm: re.Match[str]) -> str:
            tok = tm.group(1)
            if tok == "$":
                return "$"
            if tok == "&":
                return m.group(0)
            if tok == "`":
                return text[:m.start()]
            if tok == "'":
                return text[m.end():]
            idx = int(tok)
            if 1 <= idx <= (pat.groups or 0):
                grp = m.group(idx)
                return "" if grp is None else grp
            if idx >= 10 and 1 <= (idx // 10) <= (pat.groups or 0):
                grp = m.group(idx // 10)
                return ("" if grp is None else grp) + str(idx % 10)
            return tm.group(0)
        return _JS_REPL_RE.sub(_token, repl_s)

    return pat.sub(_expand, text, count=count)


def js_str_replace(s: str, search: Any, repl: Any) -> str:
    text = js_str(s)
    if isinstance(search, JSRegExp):
        count = 0 if search.global_ else 1
        if search.global_:
            search.lastIndex = 0
        return _js_re_sub(search._pat, repl, text, count=count)
    needle = js_str(search)
    if callable(repl):
        idx = text.find(needle)
        if idx < 0:
            return text
        return text[:idx] + js_str(_call_cb(repl, needle, idx, text)) + text[idx + len(needle):]
    return text.replace(needle, js_str(repl), 1)


def js_str_replace_all(s: str, search: Any, repl: Any) -> str:
    text = js_str(s)
    if isinstance(search, JSRegExp):
        return _js_re_sub(search._pat, repl, text, count=0)
    needle = js_str(search)
    if callable(repl):
        return _js_re_sub(re.compile(re.escape(needle)), repl, text, count=0)
    return text.replace(needle, js_str(repl))


def js_str_slice(s: str, start: Any = 0, end: Any = UNDEFINED) -> str:
    text = js_str(s)
    n = len(text)
    a = 0 if start is UNDEFINED else int(start)
    b = n if end is UNDEFINED else int(end)
    if a < 0:
        a = max(0, n + a)
    if b < 0:
        b = max(0, n + b)
    return text[a:b]


def js_slice(obj: Any, start: Any = 0, end: Any = UNDEFINED) -> Any:
    if isinstance(obj, str):
        return js_str_slice(obj, start, end)
    return obj.slice(start, end)


def js_includes(obj: Any, val: Any) -> bool:
    if isinstance(obj, str):
        return js_str(val) in obj
    return obj.includes(val)


def js_index_of(obj: Any, val: Any, start: int = 0) -> int:
    if isinstance(obj, str):
        st = max(0, int(start))
        return obj.find(js_str(val), st)
    return obj.indexOf(val, start)


def js_at(obj: Any, idx: int) -> Any:
    if isinstance(obj, str):
        return js_str_at(obj, idx)
    return obj.at(idx)


def js_str_substring(s: str, start: Any = 0, end: Any = UNDEFINED) -> str:
    text = js_str(s)
    n = len(text)
    a = max(0, min(n, int(start))) if start is not UNDEFINED else 0
    b = max(0, min(n, int(end))) if end is not UNDEFINED else n
    if a > b:
        a, b = b, a
    return text[a:b]


def js_str_match(s: str, pattern: Any) -> Any:
    text = js_str(s)
    rx = pattern if isinstance(pattern, JSRegExp) else JSRegExp(js_str(pattern))
    if rx.global_:
        rx.lastIndex = 0
        found = rx._pat.findall(text)
        return JSArray(found) if found else None
    return rx.exec(text)


def js_str_char_code_at(s: str, idx: int) -> float:
    text = js_str(s)
    i = int(idx)
    if i < 0 or i >= len(text):
        return math.nan
    return float(ord(text[i]))


def _js_integral(fn: Any, x: Any) -> float:
    """Math.floor/ceil/trunc: NaN, the infinities and signed zero pass through."""
    n = float(js_num(x))
    return math.copysign(float(fn(n)), n) if math.isfinite(n) else n


class JSMath:
    PI = math.pi
    E = math.e
    floor = staticmethod(lambda x: _js_integral(math.floor, x))
    ceil = staticmethod(lambda x: _js_integral(math.ceil, x))
    trunc = staticmethod(lambda x: _js_integral(math.trunc, x))
    round = staticmethod(js_round)
    fround = staticmethod(js_fround)
    abs = staticmethod(lambda x: abs(js_num(x)))
    sqrt = staticmethod(lambda x: math.nan if js_num(x) < 0 else math.sqrt(js_num(x)))
    pow = staticmethod(lambda a, b: math.pow(js_num(a), js_num(b)))
    sin = staticmethod(lambda x: math.sin(js_num(x)))
    cos = staticmethod(lambda x: math.cos(js_num(x)))
    tan = staticmethod(lambda x: math.tan(js_num(x)))
    log = staticmethod(lambda x: math.nan if js_num(x) < 0 else (-math.inf if js_num(x) == 0 else math.log(js_num(x))))
    exp = staticmethod(lambda x: math.exp(js_num(x)))
    sign = staticmethod(lambda x: math.nan if math.isnan(js_num(x)) else (0.0 if js_num(x) == 0 else (1.0 if js_num(x) > 0 else -1.0)))
    clz32 = staticmethod(lambda x: 32 - js_u32(x).bit_length())
    imul = staticmethod(lambda a, b: js_i32(js_i32(a) * js_i32(b)))

    @staticmethod
    def min(*args: Any) -> float:
        if not args:
            return math.inf
        vals = [js_num(a) for a in args]
        if any(math.isnan(v) for v in vals):
            return math.nan
        return min(vals)

    @staticmethod
    def max(*args: Any) -> float:
        if not args:
            return -math.inf
        vals = [js_num(a) for a in args]
        if any(math.isnan(v) for v in vals):
            return math.nan
        return max(vals)


class JSObject:
    @staticmethod
    def keys(obj: Any) -> JSArray:
        return JSArray(list(obj.keys())) if isinstance(obj, dict) else JSArray()

    @staticmethod
    def values(obj: Any) -> JSArray:
        return JSArray(list(obj.values())) if isinstance(obj, dict) else JSArray()

    @staticmethod
    def entries(obj: Any) -> JSArray:
        return JSArray([JSArray([k, v]) for k, v in obj.items()]) if isinstance(obj, dict) else JSArray()

    @staticmethod
    def assign(target: Any, *sources: Any) -> Any:
        for src in sources:
            if isinstance(src, dict):
                target.update(src)
        return target

    @staticmethod
    def fromEntries(entries: Any) -> JSObj:
        out = JSObj()
        for k, v in entries:
            out[str(k)] = v
        return out

    @staticmethod
    def hasOwn(obj: Any, key: Any) -> bool:
        return isinstance(obj, dict) and str(key) in obj

    @staticmethod
    def freeze(obj: Any) -> Any:
        return obj

    @staticmethod
    def is_(a: Any, b: Any) -> bool:
        if a is UNDEFINED or b is UNDEFINED or a is None or b is None:
            return a is b
        if isinstance(a, bool) or isinstance(b, bool):
            return type(a) is type(b) and a == b
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if math.isnan(a) and math.isnan(b):
                return True
            if a == 0 and b == 0:
                return math.copysign(1.0, float(a)) == math.copysign(1.0, float(b))
            return a == b
        if isinstance(a, str) and isinstance(b, str):
            return a == b
        return a is b


class JSNumber:
    MAX_SAFE_INTEGER = 9007199254740991
    MIN_SAFE_INTEGER = -9007199254740991
    MAX_VALUE = 1.7976931348623157e+308
    MIN_VALUE = 5e-324
    EPSILON = 2.220446049250313e-16
    POSITIVE_INFINITY = math.inf
    NEGATIVE_INFINITY = -math.inf
    NaN = math.nan
    isNaN = staticmethod(lambda x: isinstance(x, float) and math.isnan(x))
    isFinite = staticmethod(lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x))
    isInteger = staticmethod(lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and float(x).is_integer())
    parseInt = staticmethod(js_parse_int)
    parseFloat = staticmethod(js_parse_float)


class JSJSON:
    @staticmethod
    def stringify(val: Any) -> str:
        def _clean(x):
            if x is UNDEFINED:
                return None
            if isinstance(x, float):
                if math.isnan(x) or math.isinf(x):
                    return None
                if x.is_integer() and abs(x) < 1e21:
                    return int(x)
            if isinstance(x, dict):
                return {k: _clean(v) for k, v in x.items() if v is not UNDEFINED}
            if isinstance(x, list):
                return [_clean(el) for el in x]
            return x
        return json.dumps(_clean(val), separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def parse(text: str) -> Any:
        def _wrap(x):
            if isinstance(x, dict):
                return JSObj({k: _wrap(v) for k, v in x.items()})
            if isinstance(x, list):
                return JSArray([_wrap(el) for el in x])
            return x
        return _wrap(json.loads(text))


def _drive_coro(coro: Any) -> Any:
    """Drive a pure-Python async coroutine deterministically without OS socketpairs."""
    if not asyncio.iscoroutine(coro):
        return coro
    stack: list[Any] = [coro]
    value: Any = None
    exc: BaseException | None = None
    while stack:
        top = stack[-1]
        try:
            if exc is not None:
                cur_exc = exc
                exc = None
                nxt = top.throw(cur_exc)
            else:
                nxt = top.send(value)
                value = None
        except StopIteration as stop:
            stack.pop()
            value = stop.value
        except BaseException as err:
            stack.pop()
            exc = err
        else:
            if asyncio.iscoroutine(nxt):
                stack.append(nxt)
            else:
                value = nxt
    if exc is not None:
        raise exc
    return value


class JSPromise:
    @staticmethod
    async def resolve(val: Any = UNDEFINED) -> Any:
        if asyncio.iscoroutine(val):
            return await val
        return val

    @staticmethod
    async def reject(err: Any) -> Any:
        if isinstance(err, Exception):
            raise err
        raise JSError(err)

    @staticmethod
    async def all(items: Any) -> JSArray:
        out = JSArray()
        for x in items:
            out.append(await x if asyncio.iscoroutine(x) else x)
        return out


def js_promise_then(coro_or_val: Any, on_fulfilled: Callable) -> Any:
    if asyncio.iscoroutine(coro_or_val):
        res = _drive_coro(coro_or_val)
        return _call_cb(on_fulfilled, res)
    return _call_cb(on_fulfilled, coro_or_val)


class JSArrayStatic:
    @staticmethod
    def isArray(x: Any) -> bool:
        return isinstance(x, JSArray)

    @staticmethod
    def from_(x: Any, map_fn: Callable | None = None) -> JSArray:
        arr = JSArray(list(x)) if not isinstance(x, dict) else JSArray([UNDEFINED] * int(x.get("length", 0)))
        return arr.map(map_fn) if map_fn is not None else arr


# ---- ES2022 String & Number helpers -------------------------------------------------------

def js_str_at(s: str, idx: int) -> Any:
    text = js_str(s)
    i = int(idx)
    if i < 0:
        i += len(text)
    return text[i] if 0 <= i < len(text) else UNDEFINED


def js_str_code_point_at(s: str, idx: int) -> Any:
    text = js_str(s)
    i = int(idx)
    return ord(text[i]) if 0 <= i < len(text) else UNDEFINED


def js_str_from_char_code(*codes: Any) -> str:
    return "".join(chr(js_i32(c) & 0xFFFF) for c in codes)


def js_str_from_code_point(*codes: Any) -> str:
    return "".join(chr(int(c)) for c in codes)


def js_str_normalize(s: str, form: str = "NFC") -> str:
    return unicodedata.normalize(js_str(form), js_str(s))


def js_str_locale_compare(a: str, b: str) -> int:
    sa, sb = js_str(a), js_str(b)
    return -1 if sa < sb else (1 if sa > sb else 0)


def js_num_to_radix(n: Any, radix: Any = 10) -> str:
    r = 10 if (radix is UNDEFINED or radix is None) else int(radix)
    is_exact_int = isinstance(n, int) and not isinstance(n, bool)
    if r == 10:
        return str(n) if is_exact_int else js_num_str(js_num(n))
    iv = n if is_exact_int else int(math.trunc(js_num(n)))
    neg = iv < 0
    iv = abs(iv)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if iv == 0:
        return "0"
    out = []
    while iv:
        out.append(digits[iv % r])
        iv //= r
    return ("-" if neg else "") + "".join(reversed(out))


def js_num_to_precision(n: Any, prec: Any = UNDEFINED) -> str:
    xf = js_num(n)
    if prec is UNDEFINED:
        return js_num_str(xf)
    p = int(prec)
    if math.isnan(xf):
        return "NaN"
    if math.isinf(xf):
        return "-Infinity" if xf < 0 else "Infinity"
    return f"{xf:.{p}g}"


def js_num_to_exponential(n: Any, digits: Any = UNDEFINED) -> str:
    xf = js_num(n)
    if math.isnan(xf):
        return "NaN"
    if math.isinf(xf):
        return "-Infinity" if xf < 0 else "Infinity"
    if digits is UNDEFINED:
        s = repr(xf)
        if "e" not in s:
            s = f"{xf:.6e}"
    else:
        s = f"{xf:.{int(digits)}e}"
    # Normalize e+05 -> e+5, e-05 -> e-5
    m = re.match(r"^([^e]+)e([+-])0*(\d+)$", s)
    return f"{m.group(1)}e{m.group(2)}{m.group(3)}" if m else s


# ---- JSDate -------------------------------------------------------------------------------

class JSDate:
    def __init__(self, *args: Any):
        if len(args) == 0:
            self._ms = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
        elif len(args) == 1:
            v = args[0]
            if isinstance(v, (int, float)):
                self._ms = int(v)
            else:
                s = js_str(v).replace("Z", "+00:00")
                dt = datetime.datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                self._ms = int(round(dt.timestamp() * 1000))
        else:
            y = int(args[0])
            mo = int(args[1]) + 1
            d = int(args[2]) if len(args) > 2 else 1
            h = int(args[3]) if len(args) > 3 else 0
            mi = int(args[4]) if len(args) > 4 else 0
            se = int(args[5]) if len(args) > 5 else 0
            ms = int(args[6]) if len(args) > 6 else 0
            dt = datetime.datetime(y, mo, d, h, mi, se, ms * 1000, tzinfo=datetime.timezone.utc)
            self._ms = int(round(dt.timestamp() * 1000))

    @staticmethod
    def UTC(*args: Any) -> int:
        return JSDate(*args).getTime()

    def _dt(self) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(self._ms / 1000.0, tz=datetime.timezone.utc)

    def getTime(self) -> int:
        return self._ms

    def getUTCFullYear(self) -> int:
        return self._dt().year

    def getUTCMonth(self) -> int:
        return self._dt().month - 1

    def getUTCDate(self) -> int:
        return self._dt().day

    def getUTCHours(self) -> int:
        return self._dt().hour

    def getUTCMinutes(self) -> int:
        return self._dt().minute

    def getUTCSeconds(self) -> int:
        return self._dt().second

    def getUTCMilliseconds(self) -> int:
        return self._ms % 1000

    def toISOString(self) -> str:
        dt = self._dt()
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{self._ms % 1000:03d}Z"

    def toString(self) -> str:
        return self.toISOString()


# ---- URL & URLSearchParams ----------------------------------------------------------------

class JSURLSearchParams:
    def __init__(self, init: Any = ""):
        self._pairs: list[list[str]] = []
        if isinstance(init, str):
            raw = init[1:] if init.startswith("?") else init
            if raw:
                for k, v in urllib.parse.parse_qsl(raw, keep_blank_values=True):
                    self._pairs.append([k, v])
        elif isinstance(init, dict):
            for k, v in init.items():
                self._pairs.append([js_str(k), js_str(v)])

    def get(self, key: str) -> Any:
        for k, v in self._pairs:
            if k == key:
                return v
        return None

    def getAll(self, key: str) -> JSArray:
        return JSArray([v for k, v in self._pairs if k == key])

    def has(self, key: str) -> bool:
        return any(k == key for k, _ in self._pairs)

    def set(self, key: str, val: Any) -> None:
        sv = js_str(val)
        replaced = False
        new_pairs = []
        for k, v in self._pairs:
            if k == key:
                if not replaced:
                    new_pairs.append([key, sv])
                    replaced = True
            else:
                new_pairs.append([k, v])
        if not replaced:
            new_pairs.append([key, sv])
        self._pairs = new_pairs

    def append(self, key: str, val: Any) -> None:
        self._pairs.append([key, js_str(val)])

    def delete(self, key: str) -> None:
        self._pairs = [[k, v] for k, v in self._pairs if k != key]

    def sort(self) -> None:
        self._pairs.sort(key=lambda pair: pair[0])

    def keys(self) -> JSArray:
        return JSArray([k for k, _ in self._pairs])

    def values(self) -> JSArray:
        return JSArray([v for _, v in self._pairs])

    def entries(self) -> JSArray:
        return JSArray([JSArray([k, v]) for k, v in self._pairs])

    def toString(self) -> str:
        return urllib.parse.urlencode([(k, v) for k, v in self._pairs], quote_via=urllib.parse.quote_plus)


class JSURL:
    def __init__(self, url: str, base: Any = UNDEFINED):
        full = urllib.parse.urljoin(js_str(base), js_str(url)) if (base is not UNDEFINED and base is not None) else js_str(url)
        p = urllib.parse.urlsplit(full)
        self.protocol = (p.scheme + ":") if p.scheme else ""
        self.hostname = p.hostname or ""
        self.port = "" if p.port is None else str(p.port)
        self.host = f"{self.hostname}:{self.port}" if self.port else self.hostname
        self.pathname = p.path or "/"
        self.search = f"?{p.query}" if p.query else ""
        self.hash = f"#{p.fragment}" if p.fragment else ""
        self.origin = f"{self.protocol}//{self.host}" if (self.protocol and self.host) else "null"
        self.searchParams = JSURLSearchParams(p.query)

    @property
    def href(self) -> str:
        q = self.searchParams.toString()
        search = f"?{q}" if q else ""
        return f"{self.protocol}//{self.host}{self.pathname}{search}{self.hash}"

    def toString(self) -> str:
        return self.href


# ---- Buffer, Uint8Array, TextEncoder, TextDecoder -----------------------------------------

def _buf_enc(enc: str | None) -> str:
    if not enc:
        return "utf-8"
    low = enc.lower().replace("-", "")
    if low in ("utf8",):
        return "utf-8"
    if low in ("ascii",):
        return "ascii"
    if low in ("latin1", "binary"):
        return "latin-1"
    if low in ("utf16le", "ucs2"):
        return "utf-16-le"
    return enc


class JSBuffer(bytearray):
    def __init__(self, data=b""):
        if isinstance(data, int):
            super().__init__(max(0, data))
        else:
            super().__init__(data)

    @property
    def length(self) -> int:
        return len(self)

    @staticmethod
    def from_(data: Any, encoding: Any = "utf8") -> JSBuffer:
        if isinstance(data, str):
            enc = "utf8" if encoding is UNDEFINED else js_str(encoding)
            low = enc.lower().replace("-", "")
            if low == "hex":
                return JSBuffer(bytes.fromhex(data))
            if low == "base64":
                return JSBuffer(base64.b64decode(data))
            if low == "base64url":
                pad = (-len(data)) % 4
                return JSBuffer(base64.urlsafe_b64decode(data + ("=" * pad)))
            return JSBuffer(data.encode(_buf_enc(enc)))
        if isinstance(data, (bytes, bytearray, list)):
            return JSBuffer(bytes((int(b) & 0xFF) for b in data))
        raise JSTypeError(f"Unsupported Buffer.from input: {type(data)}")

    @staticmethod
    def alloc(size: int, fill: Any = 0) -> JSBuffer:
        n = max(0, int(size))
        f = 0 if fill is UNDEFINED else (int(fill) & 0xFF)
        return JSBuffer(bytes([f]) * n)

    @staticmethod
    def concat(items: Any) -> JSBuffer:
        out = bytearray()
        for item in items:
            out.extend(item)
        return JSBuffer(out)

    @staticmethod
    def byteLength(s: str, encoding: Any = "utf8") -> int:
        return len(JSBuffer.from_(js_str(s), encoding))

    def toString(self, encoding: Any = "utf8", start: int = 0, end: Any = UNDEFINED) -> str:
        s = int(start)
        e = len(self) if end is UNDEFINED else int(end)
        chunk = bytes(self[s:e])
        enc = "utf8" if encoding is UNDEFINED else js_str(encoding)
        low = enc.lower().replace("-", "")
        if low == "hex":
            return chunk.hex()
        if low == "base64":
            return base64.b64encode(chunk).decode("ascii")
        if low == "base64url":
            return base64.urlsafe_b64encode(chunk).decode("ascii").rstrip("=")
        return chunk.decode(_buf_enc(enc), errors="replace")

    def slice(self, start: int = 0, end: Any = UNDEFINED) -> JSBuffer:
        e = len(self) if end is UNDEFINED else int(end)
        return JSBuffer(bytes(self[int(start):e]))

    def subarray(self, start: int = 0, end: Any = UNDEFINED) -> JSBuffer:
        return self.slice(start, end)

    def readUInt32BE(self, offset: int = 0) -> int:
        return struct.unpack_from(">I", self, int(offset))[0]

    def readInt32BE(self, offset: int = 0) -> int:
        return struct.unpack_from(">i", self, int(offset))[0]

    def readUInt16BE(self, offset: int = 0) -> int:
        return struct.unpack_from(">H", self, int(offset))[0]

    def readUInt32LE(self, offset: int = 0) -> int:
        return struct.unpack_from("<I", self, int(offset))[0]

    def writeUInt32BE(self, value: int, offset: int = 0) -> int:
        struct.pack_into(">I", self, int(offset), int(value) & 0xFFFFFFFF)
        return int(offset) + 4

    def equals(self, other: Any) -> bool:
        return bytes(self) == bytes(other)


class JSTextEncoder:
    def encode(self, text: str = "") -> JSBuffer:
        return JSBuffer(js_str(text).encode("utf-8"))


class JSTextDecoder:
    def __init__(self, label: Any = "utf-8"):
        self._enc = _buf_enc("utf-8" if label is UNDEFINED else js_str(label))

    def decode(self, data: Any = b"") -> str:
        return bytes(data).decode(self._enc, errors="replace")


# ---- Node.js crypto & path ----------------------------------------------------------------

class _JSHash:
    def __init__(self, alg: str, key: bytes | None = None):
        low = alg.lower().replace("-", "")
        if low not in ("md5", "sha1", "sha256", "sha512"):
            _trap(f"node:crypto.hash#{alg}")
        self._hmac = hmac.new(key, digestmod=low) if key is not None else None
        self._h = None if self._hmac is not None else hashlib.new(low)

    def update(self, data: Any, encoding: Any = "utf8") -> _JSHash:
        raw = JSBuffer.from_(data, encoding) if isinstance(data, str) else bytes(data)
        if self._hmac is not None:
            self._hmac.update(raw)
        else:
            self._h.update(raw)
        return self

    def digest(self, encoding: Any = UNDEFINED) -> Any:
        raw = self._hmac.digest() if self._hmac is not None else self._h.digest()
        buf = JSBuffer(raw)
        return buf if (encoding is UNDEFINED or encoding is None) else buf.toString(encoding)


class JSNodeCrypto:
    @staticmethod
    def createHash(alg: str) -> _JSHash:
        return _JSHash(js_str(alg))

    @staticmethod
    def createHmac(alg: str, key: Any) -> _JSHash:
        raw_key = JSBuffer.from_(key, "utf8") if isinstance(key, str) else bytes(key)
        return _JSHash(js_str(alg), raw_key)


class JSNodePathPosix:
    @staticmethod
    def join(*parts: Any) -> str:
        return posixpath.normpath("/".join(js_str(p) for p in parts if js_str(p)))

    @staticmethod
    def dirname(p: str) -> str:
        res = posixpath.dirname(js_str(p))
        return res if res else "."

    @staticmethod
    def basename(p: str, ext: Any = UNDEFINED) -> str:
        b = posixpath.basename(js_str(p).rstrip("/"))
        if ext is not UNDEFINED and ext and b.endswith(js_str(ext)):
            b = b[:-len(js_str(ext))]
        return b

    @staticmethod
    def extname(p: str) -> str:
        b = posixpath.basename(js_str(p))
        if b in ("", ".", ".."):
            return ""
        root, ext = posixpath.splitext(b)
        return ext if root else ""

    @staticmethod
    def normalize(p: str) -> str:
        return posixpath.normpath(js_str(p))

    @staticmethod
    def isAbsolute(p: str) -> bool:
        return posixpath.isabs(js_str(p))

    @staticmethod
    def resolve(*parts: Any) -> str:
        cur = ""
        for p in parts:
            s = js_str(p)
            if not s:
                continue
            cur = s if s.startswith("/") else (f"{cur}/{s}" if cur else s)
        return posixpath.normpath(cur if cur.startswith("/") else "/" + cur)


class JSNodePath(JSNodePathPosix):
    posix = JSNodePathPosix
