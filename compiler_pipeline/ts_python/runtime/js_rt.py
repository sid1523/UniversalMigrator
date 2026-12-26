"""Zero-dependency Python 3.12+ runtime for compiler-backed TypeScript/JS -> Python translations."""
from __future__ import annotations

import asyncio
import functools
import json
import math
import re
import sys
from typing import Any, Callable

TRAP_EXIT_CODE = 70


def _trap(member: str) -> Any:
    sys.stderr.write(f"TRAP: unmapped JS/TS runtime member: {member}\n")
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
        return str(int(x))
    s = repr(x)
    s = s.replace("e+", "e")
    return s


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
    sys.stdout.write(" ".join(js_log_val(a) for a in args) + "\n")
    sys.stdout.flush()


def js_console_error(*args: Any) -> None:
    sys.stderr.write(" ".join(js_log_val(a) for a in args) + "\n")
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
        return a + b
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


def js_get(obj: Any, key: Any) -> Any:
    if obj is None or obj is UNDEFINED:
        raise JSTypeError(f"Cannot read properties of {obj} (reading {key!r})")
    if isinstance(obj, str):
        if key == "length":
            return len(obj.encode("utf-16-le")) // 2
        if isinstance(key, (int, float)):
            i = int(key)
            return obj[i] if 0 <= i < len(obj) else UNDEFINED
    if isinstance(obj, JSArray):
        if key == "length":
            return len(obj)
        if isinstance(key, (int, float)):
            i = int(key)
            return obj[i] if 0 <= i < len(obj) else UNDEFINED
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
    if isinstance(obj, JSArray) and isinstance(key, (int, float)):
        i = int(key)
        while len(obj) <= i:
            obj.append(UNDEFINED)
        obj[i] = val
        return val
    if isinstance(obj, dict):
        obj[str(key) if not isinstance(key, str) else key] = val
        return val
    setattr(obj, str(key), val)
    return val


def _call_cb(fn: Callable, *args: Any) -> Any:
    import inspect
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
            return fn(*args)
        return fn(*args[:len(params)])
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

    def slice(self, start: Any = 0, end: Any = UNDEFINED) -> "JSArray":
        n = len(self)
        s = 0 if (start is UNDEFINED or start is None) else int(start)
        e = n if (end is UNDEFINED or end is None) else int(end)
        if s < 0:
            s = max(0, n + s)
        if e < 0:
            e = max(0, n + e)
        return JSArray(list.__getitem__(self, slice(s, e)))

    def splice(self, start: int, delete_count: Any = UNDEFINED, *items: Any) -> "JSArray":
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

    def concat(self, *others: Any) -> "JSArray":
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

    def reverse(self) -> "JSArray":
        list.reverse(self)
        return self

    def sort(self, cmp: Callable | None = None) -> "JSArray":
        if cmp is None:
            list.sort(self, key=lambda x: js_str(x))
        else:
            def _cmp(a, b):
                r = js_num(cmp(a, b))
                return -1 if r < 0 else (1 if r > 0 else 0)
            list.sort(self, key=functools.cmp_to_key(_cmp))
        return self

    def map(self, fn: Callable) -> "JSArray":
        return JSArray([_call_cb(fn, el, i, self) for i, el in enumerate(self)])

    def filter(self, fn: Callable) -> "JSArray":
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

    def flat(self, depth: int = 1) -> "JSArray":
        out = JSArray()
        for el in self:
            if isinstance(el, list) and depth > 0:
                out.extend(JSArray(el).flat(depth - 1))
            else:
                out.append(el)
        return out

    def flatMap(self, fn: Callable) -> "JSArray":
        return self.map(fn).flat(1)

    def fill(self, val: Any, start: int = 0, end: Any = UNDEFINED) -> "JSArray":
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


class JSMap:
    def __init__(self, entries=()):
        self._data: dict[Any, Any] = {}
        for k, v in entries:
            self._data[k] = v

    @property
    def size(self) -> int:
        return len(self._data)

    def get(self, k: Any) -> Any:
        return self._data.get(k, UNDEFINED)

    def set(self, k: Any, v: Any) -> "JSMap":
        self._data[k] = v
        return self

    def has(self, k: Any) -> bool:
        return k in self._data

    def delete(self, k: Any) -> bool:
        return self._data.pop(k, None) is not None

    def clear(self) -> None:
        self._data.clear()

    def keys(self) -> JSArray:
        return JSArray(self._data.keys())

    def values(self) -> JSArray:
        return JSArray(self._data.values())

    def entries(self) -> JSArray:
        return JSArray([JSArray([k, v]) for k, v in self._data.items()])

    def forEach(self, fn: Callable) -> None:
        for k, v in self._data.items():
            _call_cb(fn, v, k, self)

    def __iter__(self):
        return iter([JSArray([k, v]) for k, v in self._data.items()])

    def __len__(self) -> int:
        return len(self._data)


class JSSet:
    def __init__(self, items=()):
        self._data: dict[Any, None] = {}
        for x in items:
            self._data[x] = None

    @property
    def size(self) -> int:
        return len(self._data)

    def add(self, x: Any) -> "JSSet":
        self._data[x] = None
        return self

    def has(self, x: Any) -> bool:
        return x in self._data

    def delete(self, x: Any) -> bool:
        return self._data.pop(x, None) is not None

    def clear(self) -> None:
        self._data.clear()

    def values(self) -> JSArray:
        return JSArray(self._data.keys())

    def forEach(self, fn: Callable) -> None:
        for x in list(self._data.keys()):
            _call_cb(fn, x, x, self)

    def __iter__(self):
        return iter(self._data.keys())

    def __len__(self) -> int:
        return len(self._data)


class JSRegExp:
    def __init__(self, pattern: str, flags: str = ""):
        self.source = pattern
        self.flags = flags
        py_flags = 0
        if "i" in flags:
            py_flags |= re.IGNORECASE
        if "m" in flags:
            py_flags |= re.MULTILINE
        if "s" in flags:
            py_flags |= re.DOTALL
        self._pat = re.compile(pattern, py_flags)
        self.global_ = "g" in flags

    def test(self, text: str) -> bool:
        return self._pat.search(js_str(text)) is not None

    def exec(self, text: str) -> Any:
        m = self._pat.search(js_str(text))
        if m is None:
            return None
        return JSArray([m.group(0), *m.groups()])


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


def js_str_replace(s: str, search: Any, repl: Any) -> str:
    text = js_str(s)
    if isinstance(search, JSRegExp):
        count = 0 if search.global_ else 1
        return search._pat.sub(js_str(repl), text, count=count)
    return text.replace(js_str(search), js_str(repl), 1)


def js_str_replace_all(s: str, search: Any, repl: Any) -> str:
    text = js_str(s)
    if isinstance(search, JSRegExp):
        return search._pat.sub(js_str(repl), text)
    return text.replace(js_str(search), js_str(repl))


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
        found = rx._pat.findall(text)
        return JSArray(found) if found else None
    return rx.exec(text)


def js_str_char_code_at(s: str, idx: int) -> float:
    text = js_str(s)
    i = int(idx)
    if i < 0 or i >= len(text):
        return math.nan
    return float(ord(text[i]))


class JSMath:
    PI = math.pi
    E = math.e
    floor = staticmethod(lambda x: float(math.floor(js_num(x))))
    ceil = staticmethod(lambda x: float(math.ceil(js_num(x))))
    trunc = staticmethod(lambda x: float(math.trunc(js_num(x))))
    round = staticmethod(js_round)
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


class JSNumber:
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
            if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
                return None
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
