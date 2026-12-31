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


class JSSyntaxError(JSError):
    def __init__(self, message: Any = ""):
        super().__init__(message, "SyntaxError")


class JSURIError(JSError):
    def __init__(self, message: Any = ""):
        super().__init__(message, "URIError")


class JSReferenceError(JSError):
    def __init__(self, message: Any = ""):
        super().__init__(message, "ReferenceError")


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


def _units(text: str) -> str:
    """`text` with one character per UTF-16 unit, which is what JavaScript counts and cuts."""
    if text.isascii() or max(text) <= "\uffff":
        return text
    data = text.encode("utf-16-le", "surrogatepass")
    return "".join(map(chr, struct.unpack(f"<{len(data) // 2}H", data)))


def _text(units: str) -> str:
    """The reverse: surrogates that ended up next to each other are one character again."""
    if units.isascii() or not _SURROGATE.search(units):
        return units
    return units.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


_SURROGATE = re.compile("[\ud800-\udfff]")


def _shown(text: str) -> str:
    """Node writes half a surrogate pair as U+FFFD."""
    return text if text.isascii() else _SURROGATE.sub("\ufffd", _text(text))


def _position(x: Any, default: int = 0) -> int:
    """ToIntegerOrInfinity, with the infinities as numbers beyond every string."""
    if x is UNDEFINED:
        return default
    n = js_num(x)
    return 0 if n != n else (2**60 if n > 2**60 else -(2**60) if n < -(2**60) else int(n))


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
    return _Inspect().value(x, 0)


def _js_quote(text: str) -> str:
    mark = "'" if "'" not in text else '"' if '"' not in text else "`" if "`" not in text and "${" not in text else "'"
    named = {"\\": "\\\\", "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f", "\v": "\\v", mark: "\\" + mark}
    return mark + "".join(named.get(c) or (f"\\x{ord(c):02X}" if c < " " or "\x7f" <= c <= "\x9f" else c) for c in text) + mark


class _Inspect:
    """What console.log writes for an object: util.inspect of Node with its default options."""

    WIDTH = 80
    DEPTH = 2
    COMPACT = 3
    MOST = 100

    def __init__(self) -> None:
        self.indent = 0
        self.deepest = 0
        self.open: list[int] = []

    def value(self, x: Any, depth: int) -> str:
        if isinstance(x, str):
            quoted = _js_quote(x)
            room = self.WIDTH - self.indent - 4
            if len(x) > 16 and len(x) > room and "\n" in x[:-1]:
                return (" +\n" + " " * (self.indent + 2)).join(_js_quote(line) for line in x.splitlines(keepends=True))
            return quoted
        if isinstance(x, JSError):
            return x.toString() if depth == 0 else f"[{x.toString()}]"
        if x is None or x is UNDEFINED or isinstance(x, (int, float)):
            return js_log_val(x)
        name = type(x).__name__
        own = type(x).__module__ == JSObj.__module__
        if isinstance(x, (JSArguments, JSInstance)):
            return _trap("console.log of arguments or of an object with a prototype")
        if isinstance(x, (JSArray, JSMap, JSSet)):
            kind = "Array" if isinstance(x, JSArray) else "Map" if isinstance(x, JSMap) else "Set"
        elif isinstance(x, dict):
            kind = "Object"
        elif isinstance(x, JSGenerator):
            kind = "Generator"
        elif own or isinstance(x, type) or callable(x) or not hasattr(x, "__dict__"):
            return _trap(f"console.log of {name}") if callable(x) else js_str(x)
        else:
            kind = name
        if isinstance(x, JSGenerator):
            return "Object [Generator] {}"
        if id(x) in self.open:
            return _trap("console.log of an object that contains itself")
        if kind == "Array" and not x:
            return "[]"
        if kind in ("Map", "Set") and not x._data:
            return f"{kind}(0) {{}}"
        if kind not in ("Array", "Map", "Set") and not (x if kind == "Object" else vars(x)):
            return "{}" if kind == "Object" else f"{kind} {{}}"
        if depth > self.DEPTH:
            return f"[{kind}]"
        self.open.append(id(x))
        self.deepest = depth
        prefix = ""
        self.indent += 2
        if kind == "Array":
            parts = [self.value(e, depth + 1) for e in x[: self.MOST]]
            size = len(x)
        elif kind == "Map":
            parts = [f"{self.value(k, depth + 1)} => {self.value(v, depth + 1)}" for k, v in x._data.values()]
            prefix, size = f"Map({len(parts)}) ", 0
        elif kind == "Set":
            parts = [self.value(v, depth + 1) for v in x]
            prefix, size = f"Set({len(parts)}) ", 0
        else:
            fields = x if kind == "Object" else vars(x)
            if kind != "Object":
                prefix = f"{kind} "
                if any(k.startswith("_") or k.endswith("_") for k in fields):
                    return _trap(f"console.log of a {kind}")
            size = 0
            parts = [f"{k if re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*', k) else _js_quote(k)}: {self.value(v, depth + 1)}" for k, v in _own_fields(fields)]
        self.indent -= 2
        self.open.pop()
        left, right = ("[", "]") if kind == "Array" else ("{", "}")
        left = prefix + left
        if not parts:
            return left + right
        count = len(parts)
        if size > self.MOST:
            more = size - self.MOST
            parts.append(f"... {more} more item{'s' if more > 1 else ''}")
        if kind == "Array" and len(parts) > 6:
            count = len(parts)
            parts = self.columns(parts, x)
        else:
            count = len(parts)
        if self.deepest - depth < self.COMPACT and count == len(parts):
            start = len(parts) + self.indent + len(left) + 10
            if sum(map(len, parts)) + len(parts) + start <= self.WIDTH and not any("\n" in p for p in parts):
                return f"{left} {', '.join(parts)} {right}"
        line = "\n" + " " * self.indent
        return f"{left}{line}  {f',{line}  '.join(parts)}{line}{right}"

    def columns(self, parts: list[str], values: Any) -> list[str]:
        """Long arrays are written as a table."""
        extra = parts[-1:] if len(values) > self.MOST else []
        shown = parts[: len(parts) - len(extra)]
        sizes = [len(p) for p in shown]
        total = sum(sizes) + 2 * len(sizes)
        widest = max(sizes) + 2
        if not (widest * 3 + self.indent < self.WIDTH and (total / widest > 5 or widest - 2 <= 6)):
            return parts
        biased = max(widest - 3 - math.sqrt(widest - total / len(parts)), 1)
        columns = min(
            math.floor(math.sqrt(2.5 * biased * len(shown)) / biased + 0.5),
            (self.WIDTH - self.indent) // widest,
            self.COMPACT * 4,
            15,
        )
        if columns <= 1:
            return parts
        widths = [max(sizes[c::columns]) + 2 for c in range(columns)]
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values[: len(parts)])
        rows = []
        for i in range(0, len(shown), columns):
            row = shown[i : i + columns]
            if numbers:
                rows.append("".join(f"{p}, ".rjust(w) for p, w in zip(row[:-1], widths)) + row[-1].rjust(widths[len(row) - 1] - 2))
            else:
                rows.append("".join(f"{p}, ".ljust(w) for p, w in zip(row[:-1], widths)) + row[-1])
        return rows + extra


def _own_fields(fields: Any) -> list[tuple[str, Any]]:
    """The properties in the order of JavaScript: whole numbers first, in ascending order."""
    items = [(str(k), v) for k, v in fields.items()]
    whole = [e for e in items if e[0].isascii() and e[0].isdigit() and str(int(e[0])) == e[0] and int(e[0]) < 2**32 - 1]
    return sorted(whole, key=lambda e: int(e[0])) + [e for e in items if e not in whole] if whole else items


def _log_line(args: tuple[Any, ...]) -> str:
    if len(args) > 1 and isinstance(args[0], str) and "%" in args[0]:
        rest = list(args[1:])

        def fill(m: re.Match[str]) -> str:
            what = m[1]
            if what == "%":
                return "%"
            if not rest:
                return m[0]
            x = rest.pop(0)
            if what == "s" and (x is None or x is UNDEFINED or isinstance(x, (str, int, float))):
                return js_log_val(x)
            if what in "dif" and isinstance(x, (str, int, float)):
                return js_log_val(js_num(x) if what == "d" else js_parse_int(x) if what == "i" else js_parse_float(x))
            return _trap(f"console.log with %{what} of {type(x).__name__}")

        first = re.sub("%([sdifjoOc%])", fill, args[0])
        return " ".join([first, *(js_log_val(a) for a in rest)])
    return " ".join(js_log_val(a) for a in args)


def js_console_log(*args: Any) -> None:
    _utf8(sys.stdout).write(_shown(_log_line(args)) + "\n")
    sys.stdout.flush()


def js_console_error(*args: Any) -> None:
    _utf8(sys.stderr).write(_shown(_log_line(args)) + "\n")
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
        return a == b or (not a.isascii() and _text(a) == _text(b))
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
        a, b = js_str(a), js_str(b)
        return _text(a + b) if a[-1:] >= "\ud800" and "\udc00" <= b[:1] <= "\udfff" else a + b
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


_EXACT = decimal.Context(prec=1200, rounding=decimal.ROUND_HALF_UP, Emin=-9999, Emax=9999)


def _digits_argument(digits: Any, low: int, method: str) -> int:
    n = js_num(digits)
    n = 0 if math.isnan(n) else n
    if not low <= n < 101:
        raise JSRangeError(f"{method} must be between {low} and 100")
    return int(n)


def js_to_fixed(x: Any, digits: Any = 0) -> str:
    """The digits come from the exact value of the double; a half goes away from zero, not to the even digit."""
    xf = js_num(x)
    d = _digits_argument(digits, 0, "toFixed() digits argument")
    if not math.isfinite(xf) or abs(xf) >= 1e21:
        return js_num_str(xf)
    text = format(decimal.Decimal(abs(xf)).quantize(decimal.Decimal(1).scaleb(-d), context=_EXACT), "f")
    return "-" + text if xf < 0 else text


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
        """A member about to be called: a function that reads ``this`` gets this object. ``js_get`` reads the bare value."""
        value = self.get(key, UNDEFINED)
        return functools.partial(value._js_fn, self) if isinstance(value, JSThisFunction) else value

    def hasOwnProperty(self, key: Any = UNDEFINED) -> bool:
        return dict.__contains__(self, js_str(key))

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value

    def __delattr__(self, key: str) -> None:
        self.pop(key, None)


class JSThisFunction:
    """A JavaScript function that reads ``this``. The call decides what it is, not the place where it was written."""

    def __init__(self, fn: Callable[..., Any]):
        self._js_fn = fn
        self.prototype = JSObj()

    def __call__(self, *args: Any) -> Any:
        return self._js_fn(UNDEFINED, *args)

    def call(self, this: Any = UNDEFINED, *args: Any) -> Any:
        return self._js_fn(this, *args)

    def apply(self, this: Any = UNDEFINED, args: Any = UNDEFINED) -> Any:
        return self._js_fn(this, *(() if args is None or args is UNDEFINED else args))

    def bind(self, this: Any = UNDEFINED, *args: Any) -> Any:
        return functools.partial(self._js_fn, this, *args)

    def __instancecheck__(self, obj: Any) -> bool:
        proto = getattr(obj, "_js_proto", None) if isinstance(obj, JSInstance) else None
        while proto is not None and proto is not self.prototype:
            proto = proto._js_proto if isinstance(proto, JSInstance) else None
        return proto is not None


class _GlobalThis:
    """The global object as `this` of a plain call. It can be passed on, but not looked into."""

    def __getattr__(self, name: str) -> Any:
        return _trap(f"{name} of the global object, which is `this` in a call without an object")

    def __setattr__(self, name: str, value: Any) -> None:
        _trap(f"{name} of the global object, which is `this` in a call without an object")


class JSSloppyFunction(JSThisFunction):
    """The same outside strict mode."""

    def __init__(self, fn: Callable[..., Any]):
        super().__init__(lambda this, *args: fn(_GLOBAL_THIS if this is None or this is UNDEFINED else this, *args))


_GLOBAL_THIS = _GlobalThis()


class JSInstance(JSObj):
    """An object with a prototype, from ``new`` of a plain function or from ``Object.create``."""

    def __init__(self, proto: Any):
        super().__init__()
        object.__setattr__(self, "_js_proto", proto)

    def get(self, key: str, default: Any = UNDEFINED) -> Any:
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        proto = object.__getattribute__(self, "_js_proto")
        return js_get(proto, key) if proto is not None else default


def js_new(ctor: Any, *args: Any) -> Any:
    if not isinstance(ctor, JSThisFunction):
        return ctor(*args) if isinstance(ctor, type) else _trap("new of a value that is not a known class")
    this = JSInstance(ctor.prototype)
    made = ctor._js_fn(this, *args)
    return made if made is not None and js_typeof(made) in ("object", "function") else this


def js_bound(obj: Any, key: Any) -> Any:
    """The member `key` of `obj`, ready to be called as a method of it."""
    value = js_get(obj, key)
    return functools.partial(value._js_fn, obj) if isinstance(value, JSThisFunction) else value


def js_template(cooked: list[str], raw: list[str]) -> JSArray:
    strings = JSArray(cooked)
    strings.raw = JSArray(raw)
    return strings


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


_RESERVED = frozenset({
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del",
    "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal",
    "not", "or", "pass", "raise", "return", "try", "while", "with", "yield", "match", "case", "type", "self", "cls",
})


def _attr(key: Any) -> str:
    """The Python attribute that holds the property `key` of a class instance (``safeId`` of the compiler)."""
    name = js_str(key).replace("$", "_d_")
    return name + "_" if name in _RESERVED else name


def _fields(obj: Any) -> list[tuple[str, Any]]:
    """The own enumerable properties of any value, in the order of JavaScript."""
    if obj is None or obj is UNDEFINED:
        raise JSTypeError("Cannot convert undefined or null to object")
    if isinstance(obj, JSArray):
        return [(str(i), v) for i, v in enumerate(obj)] + list(vars(obj).items())
    if isinstance(obj, str):
        return [(str(i), c) for i, c in enumerate(_units(obj))]
    if isinstance(obj, dict):
        return _own_fields(obj)
    if isinstance(obj, (bool, int, float, JSMap, JSSet)):
        return []
    if isinstance(obj, type) or callable(obj) or not hasattr(obj, "__dict__") or type(obj).__module__ == JSObj.__module__:
        return _trap(f"the properties of a {type(obj).__name__}")
    fields = [(k, v) for k, v in vars(obj).items() if not k.startswith("_priv_")]
    if any(k.endswith("_") or "_d_" in k for k, _ in fields):
        return _trap("the properties of an object with a name that Python reserves")
    return _own_fields(dict(fields))


def js_for_in(obj: Any) -> JSArray:
    if obj is None or obj is UNDEFINED:
        return JSArray()
    names = dict.fromkeys(k for k, _ in _fields(obj))
    while isinstance(obj, JSInstance) and obj._js_proto is not None:
        obj = obj._js_proto
        names.update(dict.fromkeys(k for k, _ in _fields(obj)))
    return JSArray(names)


def js_in(key: Any, obj: Any) -> bool:
    if isinstance(obj, JSArray):
        i = _index_of_key(key)
        return i < len(obj) if i is not None else hasattr(obj, js_str(key))
    if isinstance(obj, JSInstance):
        return dict.__contains__(obj, js_str(key)) or (obj._js_proto is not None and js_in(key, obj._js_proto))
    if isinstance(obj, dict):
        return dict.__contains__(obj, js_str(key))
    if js_typeof(obj) not in ("object", "function") or obj is None:
        raise JSTypeError(f"Cannot use 'in' operator to search for '{js_str(key)}' in {js_str(obj)}")
    return hasattr(obj, _attr(key))


def js_delete(obj: Any, key: Any) -> bool:
    if obj is None or obj is UNDEFINED:
        raise JSTypeError("Cannot convert undefined or null to object")
    if isinstance(obj, JSNamespace):
        return _trap("delete of an export")
    if isinstance(obj, JSArray) and _index_of_key(key) is not None:
        return _trap("delete of an array element, which leaves a hole") if _index_of_key(key) < len(obj) else True
    if isinstance(obj, dict):
        dict.pop(obj, js_str(key), None)
        return True
    if hasattr(obj, "__dict__") and not isinstance(obj, type):
        vars(obj).pop(_attr(key), None)
        return True
    return _trap(f"delete of a property of a {type(obj).__name__}")


def js_builtin(obj: Any) -> Any:
    """`obj`, if its methods call back at once and keep nothing. Stops for any other object."""
    if obj is None or obj is UNDEFINED or isinstance(obj, (str, list, JSMap, JSSet)):
        return obj
    return _trap("callback made in a loop and given to an object of unknown type")


def js_str_ends_with(s: Any, sub: Any, end: Any = UNDEFINED) -> bool:
    txt = _units(js_str(s))
    return txt[:max(0, _position(end, len(txt)))].endswith(_units(js_str(sub)))


def js_str_starts_with(s: Any, sub: Any, start: Any = 0) -> bool:
    txt = _units(js_str(s))
    return txt.startswith(_units(js_str(sub)), min(len(txt), max(0, _position(start))))


def js_str_trim(s: Any, start: bool = True, end: bool = True) -> str:
    txt = js_str(s)
    txt = txt.lstrip(_JS_SPACE) if start else txt
    return txt.rstrip(_JS_SPACE) if end else txt


def js_str_char_at(s: Any, idx: Any = 0) -> str:
    txt, i = _units(js_str(s)), _position(idx)
    return txt[i] if 0 <= i < len(txt) else ""


def js_str_last_index_of(obj: Any, val: Any, *start: Any) -> int:
    if not isinstance(obj, str):
        return obj.lastIndexOf(val, *start)
    txt, part = _units(obj), _units(js_str(val))
    n = js_num(start[0]) if start else math.nan
    last = len(txt) if n != n else max(0, _position(n))
    return txt.rfind(part, 0, min(last, len(txt)) + len(part))


def js_str_pad(s: Any, at_start: bool, width: Any = 0, fill: Any = UNDEFINED) -> str:
    txt = js_str(s)
    unit = " " if fill is UNDEFINED else _units(js_str(fill))
    need = js_i32(width) - len(_units(txt))
    if need <= 0 or not unit:
        return txt
    pad = _text((unit * (need // len(unit) + 1))[:need])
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
    if type(obj) in (JSObj, JSNamespace) and name in obj or isinstance(obj, JSInstance) and js_in(name, obj):
        return js_bound(obj, name)
    return getattr(obj, name)


def js_get(obj: Any, key: Any) -> Any:
    if obj is None or obj is UNDEFINED:
        raise JSTypeError(f"Cannot read properties of {obj} (reading {key!r})")
    if isinstance(obj, str):
        if key == "length":
            return len(_units(obj))
        i = _index_of_key(key)
        if i is not None:
            units = _units(obj)
            return units[i] if i < len(units) else UNDEFINED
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
    return getattr(obj, _attr(key), UNDEFINED)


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
    setattr(obj, _attr(key), val)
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


class JSArguments(JSArray):
    """The ``arguments`` of a function: like an array, but not one."""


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


class JSGenerator:
    """The object that a call of ``function*`` gives."""

    def __init__(self, run: Any) -> None:
        self._run = run
        self._started = False

    def next(self, value: Any = UNDEFINED) -> JSObj:
        try:
            made = self._run.send(value if self._started else None)
        except StopIteration:
            return JSObj({"value": UNDEFINED, "done": True})
        finally:
            self._started = True
        return JSObj({"value": made, "done": False})

    def toString(self) -> str:
        return "[object Generator]"

    def __next__(self) -> Any:
        step = self.next()
        if step["done"]:
            raise StopIteration
        return step["value"]

    def __iter__(self) -> Any:
        # A loop that is left early ends the generator, as in JavaScript.
        try:
            while True:
                step = self.next()
                if step["done"]:
                    return
                yield step["value"]
        finally:
            self._run.close()


def js_parts(items: Any, count: int | None) -> JSArray:
    """What ``[a, b] = items`` takes: an array as it is, and the first elements of anything else."""
    if isinstance(items, JSArray):
        return items
    if items is None or items is UNDEFINED or isinstance(items, (int, float, dict)) or not hasattr(items, "__iter__"):
        raise JSTypeError(f"{js_str(items) if items is None or items is UNDEFINED else 'object'} is not iterable")
    if count is None:
        return JSArray(items)
    taken = JSArray()
    source = iter(items)
    while len(taken) < count:
        try:
            taken.append(next(source))
        except StopIteration:
            break
    if hasattr(source, "close"):
        source.close()
    return taken


def js_delegate(items: Any) -> Any:
    """``yield* items``: what the caller sends goes to the inner generator."""
    inner = items if isinstance(items, JSGenerator) else iter(items)
    sent = UNDEFINED
    try:
        while True:
            if isinstance(inner, JSGenerator):
                step = inner.next(sent)
                if step["done"]:
                    return
                sent = yield step["value"]
            else:
                try:
                    value = next(inner)
                except StopIteration:
                    return
                sent = yield value
    finally:
        if isinstance(inner, JSGenerator):
            inner._run.close()


def js_generator(fn: Callable[..., Any]) -> Callable[..., JSGenerator]:
    if not fn.__code__.co_flags & 0x20:  # it has no yield, so for Python it is a plain function
        plain = fn

        def fn(*args: Any) -> Any:
            plain(*args)
            yield from ()

    @functools.wraps(fn)
    def start(*args: Any) -> JSGenerator:
        return JSGenerator(fn(*args))

    return start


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


_JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_IN_CLASS = {"d": "0-9", "w": "A-Za-z0-9_", "s": _JS_SPACE}
_WORD = "[A-Za-z0-9_]"
_LINE_END = "\n\r\u2028\u2029"
_OUTSIDE = {
    "b": f"(?:(?<={_WORD})(?!{_WORD})|(?<!{_WORD})(?={_WORD}))",
    "B": f"(?:(?<={_WORD})(?={_WORD})|(?<!{_WORD})(?!{_WORD}))",
}


def _python_pattern(source: str, flags: str) -> str:
    """The Python pattern that matches what a JavaScript one does. Both have \\d, \\s, \\b, . and $, with other meanings."""
    out: list[str] = []
    i, n, in_class = 0, len(source), False
    while i < n:
        c = source[i]
        if c == "\\" and i + 1 < n:
            e = source[i + 1]
            i += 2
            if e in "dws":
                out.append(_IN_CLASS[e] if in_class else f"[{_IN_CLASS[e]}]")
            elif e in "DWS":
                if in_class:
                    if out[-1] == "[" and source[i:i + 1] == "]":
                        out[-1] = "[^"
                        out.append(_IN_CLASS[e.lower()])
                    elif out[-1] == "[^" and source[i:i + 1] == "]":
                        out[-1] = "["
                        out.append(_IN_CLASS[e.lower()])
                    elif "\\" + e.lower() in (source[max(0, i - 4):i - 2], source[i:i + 2]):
                        out.append("\\s\\S")   # the idiom [\\s\\S]: any character
                    else:
                        _trap(f"regular expression with \\{e} among other characters: {source}")
                else:
                    out.append(f"[^{_IN_CLASS[e.lower()]}]")
            elif e in "bB" and not in_class:
                out.append(_OUTSIDE[e])
            elif e == "k" and source[i:i + 1] == "<":
                end = source.index(">", i)
                name = source[i + 1:end]
                out.append(f"(?({name})(?P={name}))")   # a group that took no part matches nothing, successfully
                i = end + 1
            elif e in "123456789" and not in_class:
                while source[i:i + 1].isdigit():
                    e += source[i]
                    i += 1
                out.append(f"(?({e})\\{e})")
            elif e == "u" and source[i:i + 1] == "{" and "u" in flags:
                end = source.index("}", i)
                out.append(re.escape(chr(int(source[i + 1:end], 16))))
                i = end + 1
            elif e == "c" and source[i:i + 1].isalpha():
                out.append(f"\\x{ord(source[i]) % 32:02x}")
                i += 1
            elif e in "pP" and "u" in flags:
                _trap(f"regular expression with \\{e}: {source}")
            elif e == "0" and not source[i:i + 1].isdigit():
                out.append("\\x00")
            elif e.isalpha() and e not in "nrtfvbxu":
                out.append(re.escape(e))   # \\a and \\Z mean nothing in JavaScript
            else:
                out.append("\\" + e)
        elif in_class:
            if c == "]":
                in_class = False
                out.append("]")
            else:
                out.append("\\" + c if c in "[&|~" else c)
            i += 1
        elif c == "[":
            if source.startswith("[]", i):
                out.append("(?!)")
                i += 2
            elif source.startswith("[^]", i):
                out.append("[\\s\\S]")
                i += 3
            else:
                in_class = True
                out.append("[^" if source[i + 1:i + 2] == "^" else "[")
                i += len(out[-1])
        else:
            i += 1
            if c == "." and "s" not in flags:
                c = f"[^{_LINE_END}]"
            elif c == "$":
                c = f"(?=[{_LINE_END}]|\\Z)" if "m" in flags else "\\Z"
            elif c == "^" and "m" in flags:
                c = f"(?:(?<=[{_LINE_END}])|\\A)"
            elif c == "(" and source.startswith("?<", i) and source[i + 2:i + 3] not in ("=", "!"):
                c = "(?P<"
                i += 2
            out.append(c)
    return "".join(out)


class JSRegExp:
    def __init__(self, pattern: Any, flags: Any = UNDEFINED):
        if isinstance(pattern, JSRegExp):
            flags = pattern.flags if flags is UNDEFINED else flags
            pattern = pattern.source
        self.source = js_str(pattern)
        self.flags = "" if flags is UNDEFINED else js_str(flags)
        if unknown := set(self.flags) - set("dgimsuy"):
            _trap(f"regular expression flags {''.join(sorted(unknown))}")
        self.unicode = "u" in self.flags
        source = self.source if self.unicode else _units(self.source)
        if "i" in self.flags and not source.isascii():
            _trap(f"regular expression that ignores the case of letters outside ASCII: {self.source}")
        # With "i", Python also folds letters outside ASCII onto k and s. JavaScript does so only with "u".
        fold = re.IGNORECASE | (0 if self.unicode else re.ASCII) if "i" in self.flags else 0
        try:
            self._pat = re.compile(_python_pattern(source, self.flags), (re.DOTALL if "s" in self.flags else 0) | fold)
        except re.error as exc:
            _trap(f"regular expression {self.source}: {exc}")
        self.global_ = "g" in self.flags
        self.sticky = "y" in self.flags
        self.lastIndex = 0

    def subject(self, text: str) -> str:
        """What the pattern runs on: UTF-16 units, or whole characters with the flag u."""
        return text if self.unicode else _units(text)

    def index(self, subject: str, at: int) -> int:
        """A position in `subject` as JavaScript counts it."""
        return len(_units(subject[:at])) if self.unicode else at

    def test(self, text: Any) -> bool:
        if self.global_ or self.sticky:
            return self.exec(text) is not None
        return self._pat.search(self.subject(js_str(text))) is not None

    def exec(self, text: Any) -> Any:
        whole = js_str(text)
        s = self.subject(whole)
        if self.global_ or self.sticky:
            start = max(0, _position(self.lastIndex))
            if start > len(_units(whole)):
                self.lastIndex = 0
                return None
            if self.unicode:
                start = len(_text(_units(whole)[:start]))
            m = self._pat.match(s, start) if self.sticky else self._pat.search(s, start)
            if m is None:
                self.lastIndex = 0
                return None
            self.lastIndex = self.index(s, m.end())
        else:
            m = self._pat.search(s)
            if m is None:
                return None
        res = JSArray([_text(m.group(0)), *_groups(m)])
        res.index = self.index(s, m.start())
        res.input = whole
        res.groups = JSObj({k: UNDEFINED if v is None else _text(v) for k, v in m.groupdict().items()}) if m.re.groupindex else UNDEFINED
        return res


def _groups(m: re.Match[str]) -> list[Any]:
    return [UNDEFINED if g is None else _text(g) for g in m.groups()]


def js_str_split(s: str, sep: Any = UNDEFINED, limit: Any = UNDEFINED) -> JSArray:
    text = js_str(s)
    if sep is UNDEFINED:
        parts = [text]
    elif isinstance(sep, JSRegExp):
        subject = sep.subject(text)
        parts, at = [], 0
        for m in sep._pat.finditer(subject):
            if m.end() == at or m.start() >= len(subject):   # nothing between two parts, or past the last one
                continue
            parts += [_text(subject[at:m.start()]), *_groups(m)]
            at = m.end()
        if subject or not sep._pat.match(subject):
            parts.append(_text(subject[at:]))
    elif js_str(sep) == "":
        parts = list(_units(text))
    else:
        parts = [_text(p) for p in _units(text).split(_units(js_str(sep)))]
    if limit is not UNDEFINED:
        parts = parts[:js_u32(limit)]
    return JSArray(parts)


_JS_REPL_RE = re.compile(r"\$(\$|&|`|\'|[0-9]{1,2}|<[^>]*>)")


def _js_expand(repl: str, whole: str, start: int, end: int, groups: list[Any], names: Any = UNDEFINED) -> str:
    """The replacement text with $$, $&, $`, $', $1 and $<name> filled in."""
    def token(tm: re.Match[str]) -> str:
        tok = tm.group(1)
        if tok == "$":
            return "$"
        if tok == "&":
            return whole[start:end]
        if tok == "`":
            return whole[:start]
        if tok == "'":
            return whole[end:]
        if tok[0] == "<":
            return tm.group(0) if names is UNDEFINED else js_str("" if (v := names.get(tok[1:-1], UNDEFINED)) is UNDEFINED else v)
        for digits in (tok, tok[:1]):
            if 1 <= int(digits) <= len(groups):
                g = groups[int(digits) - 1]
                return ("" if g is UNDEFINED else _units(g)) + tok[len(digits):]
        return tm.group(0)
    return _JS_REPL_RE.sub(token, repl)


def _js_re_sub(rx: JSRegExp, repl: Any, text: str, count: int = 0) -> str:
    subject = rx.subject(text)
    fixed = None if callable(repl) else js_str(repl)

    def replaced(m: re.Match[str]) -> str:
        groups = _groups(m)
        names = JSObj({k: UNDEFINED if v is None else _text(v) for k, v in m.groupdict().items()}) if m.re.groupindex else UNDEFINED
        if fixed is None:
            extra = [] if names is UNDEFINED else [names]
            return js_str(_call_cb(repl, _text(m.group(0)), *groups, rx.index(subject, m.start()), text, *extra))
        return _js_expand(fixed, subject, m.start(), m.end(), groups, names)
    return _text(rx._pat.sub(replaced, subject, count=count))


def _js_text_sub(needle: str, repl: Any, text: str, every: bool) -> str:
    whole, part = _units(text), _units(needle)
    out, at, found = [], 0, whole.find(part)
    while found >= 0:
        new = js_str(_call_cb(repl, needle, found, text)) if callable(repl) else _js_expand(js_str(repl), whole, found, found + len(part), [])
        out += [whole[at:found], new]
        at = found + len(part)
        found = whole.find(part, at if part else found + 1) if every and found < len(whole) else -1
    return _text("".join(out) + whole[at:])


def js_str_replace(s: str, search: Any, repl: Any) -> str:
    text = js_str(s)
    if not isinstance(search, JSRegExp):
        return _js_text_sub(js_str(search), repl, text, every=False)
    if search.sticky:
        _trap("replace with a sticky regular expression")
    if search.global_:
        search.lastIndex = 0
    return _js_re_sub(search, repl, text, count=0 if search.global_ else 1)


def js_str_replace_all(s: str, search: Any, repl: Any) -> str:
    if not isinstance(search, JSRegExp):
        return _js_text_sub(js_str(search), repl, js_str(s), every=True)
    if not search.global_:
        raise JSTypeError("replaceAll must be called with a global RegExp")
    return js_str_replace(s, search, repl)


def js_str_slice(s: str, start: Any = 0, end: Any = UNDEFINED) -> str:
    text = _units(js_str(s))
    n = len(text)
    a, b = _position(start), _position(end, n)
    return _text(text[max(0, n + a) if a < 0 else a:max(0, n + b) if b < 0 else b])


def js_slice(obj: Any, start: Any = 0, end: Any = UNDEFINED) -> Any:
    if isinstance(obj, str):
        return js_str_slice(obj, start, end)
    return obj.slice(start, end)


def js_includes(obj: Any, val: Any) -> bool:
    if isinstance(obj, str):
        return js_str(val) in obj
    return obj.includes(val)


def js_index_of(obj: Any, val: Any, start: Any = 0) -> int:
    if isinstance(obj, str):
        text = _units(obj)
        return text.find(_units(js_str(val)), min(len(text), max(0, _position(start))))
    return obj.indexOf(val, start)


def js_at(obj: Any, idx: int) -> Any:
    if isinstance(obj, str):
        return js_str_at(obj, idx)
    return obj.at(idx)


def js_str_substring(s: str, start: Any = 0, end: Any = UNDEFINED) -> str:
    text = _units(js_str(s))
    n = len(text)
    a, b = sorted((max(0, min(n, _position(start))), max(0, min(n, _position(end, n)))))
    return _text(text[a:b])


def js_str_match(s: str, pattern: Any) -> Any:
    text = js_str(s)
    rx = pattern if isinstance(pattern, JSRegExp) else JSRegExp(js_str(pattern))
    if rx.global_:
        rx.lastIndex = 0
        found = [_text(m.group(0)) for m in rx._pat.finditer(rx.subject(text))]
        return JSArray(found) if found else None
    return rx.exec(text)


def js_str_char_code_at(s: str, idx: Any = 0) -> float:
    text, i = _units(js_str(s)), _position(idx)
    return float(ord(text[i])) if 0 <= i < len(text) else math.nan


def _js_integral(fn: Any, x: Any) -> float:
    """Math.floor/ceil/trunc: NaN, the infinities and signed zero pass through."""
    n = float(js_num(x))
    return math.copysign(float(fn(n)), n) if math.isfinite(n) else n


def _js_v8(name: str, count: int = 1) -> Callable[..., float]:
    """Return a function of Math as V8 computes it; the C library of each system gives other last digits, and raises for overflow."""
    def compute(*args: object) -> float:
        import js_math  # noqa: PLC0415 (only programs that call one of these get that file)

        given = [js_num(a) for a in args[:count]]
        return getattr(js_math, f"m_{name}")(*given, *[math.nan] * (count - len(given)))
    return compute


def _js_hypot(*args: object) -> float:
    given = [abs(js_num(a)) for a in args]
    if math.inf in given:
        return math.inf
    if any(math.isnan(x) for x in given):
        return math.nan
    top = max(given, default=0.0)
    if top == 0:
        return 0.0
    total = lost = 0.0
    for x in given:   # with the digits that each sum loses, as V8 adds them
        term = x / top * (x / top) - lost
        lost = total + term - total - term
        total += term
    return math.sqrt(total) * top


class JSMath:
    PI = math.pi
    E = math.e
    LN2 = 0.6931471805599453
    LN10 = 2.302585092994046
    LOG2E = 1.4426950408889634
    LOG10E = 0.4342944819032518
    SQRT2 = 1.4142135623730951
    SQRT1_2 = 0.7071067811865476
    floor = staticmethod(lambda x: _js_integral(math.floor, x))
    ceil = staticmethod(lambda x: _js_integral(math.ceil, x))
    trunc = staticmethod(lambda x: _js_integral(math.trunc, x))
    round = staticmethod(js_round)
    fround = staticmethod(js_fround)
    abs = staticmethod(lambda x: abs(js_num(x)))
    sqrt = staticmethod(lambda x: math.nan if js_num(x) < 0 else math.sqrt(js_num(x)))
    sign = staticmethod(lambda x: math.nan if math.isnan(js_num(x)) else (0.0 if js_num(x) == 0 else (1.0 if js_num(x) > 0 else -1.0)))
    sin = staticmethod(_js_v8("sin"))
    cos = staticmethod(_js_v8("cos"))
    tan = staticmethod(_js_v8("tan"))
    asin = staticmethod(_js_v8("asin"))
    acos = staticmethod(_js_v8("acos"))
    atan = staticmethod(_js_v8("atan"))
    sinh = staticmethod(_js_v8("sinh"))
    cosh = staticmethod(_js_v8("cosh"))
    tanh = staticmethod(_js_v8("tanh"))
    asinh = staticmethod(_js_v8("asinh"))
    acosh = staticmethod(_js_v8("acosh"))
    atanh = staticmethod(_js_v8("atanh"))
    exp = staticmethod(_js_v8("exp"))
    expm1 = staticmethod(_js_v8("expm1"))
    log = staticmethod(_js_v8("log"))
    log2 = staticmethod(_js_v8("log2"))
    log10 = staticmethod(_js_v8("log10"))
    log1p = staticmethod(_js_v8("log1p"))
    cbrt = staticmethod(_js_v8("cbrt"))
    pow = staticmethod(_js_v8("pow", 2))
    atan2 = staticmethod(_js_v8("atan2", 2))
    hypot = staticmethod(_js_hypot)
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
    prototype = _StaticProperty(lambda: _object_prototype())

    @staticmethod
    def keys(obj: Any) -> JSArray:
        return JSArray(k for k, _ in _fields(obj))

    @staticmethod
    def values(obj: Any) -> JSArray:
        return JSArray(v for _, v in _fields(obj))

    @staticmethod
    def entries(obj: Any) -> JSArray:
        return JSArray(JSArray([k, v]) for k, v in _fields(obj))

    @staticmethod
    def assign(target: Any, *sources: Any) -> Any:
        for src in sources:
            if src is not None and src is not UNDEFINED:
                for k, v in _fields(src):
                    js_set(target, k, v)
        return target

    @staticmethod
    def create(proto: Any = UNDEFINED, *properties: Any) -> Any:
        if properties and properties[0] is not UNDEFINED:
            return _trap("Object.create with property descriptors")
        return JSObj() if proto is None else JSInstance(proto)

    @staticmethod
    def fromEntries(entries: Any) -> JSObj:
        out = JSObj()
        for k, v in entries:
            out[str(k)] = v
        return out

    @staticmethod
    def hasOwn(obj: Any, key: Any) -> bool:
        return js_str(key) in dict(_fields(obj))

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
        def write(x: Any) -> str:
            if x is UNDEFINED or x is None or isinstance(x, float) and not math.isfinite(x):
                return "null"
            if isinstance(x, (bool, str)):
                return json.dumps(x, ensure_ascii=False)
            if isinstance(x, (int, float)):
                return js_str(x)   # 1e-7, where json.dumps writes 1e-07
            if isinstance(x, dict):
                return "{" + ",".join(f"{json.dumps(k, ensure_ascii=False)}:{write(v)}" for k, v in x.items() if v is not UNDEFINED) + "}"
            if isinstance(x, list):
                return "[" + ",".join(map(write, x)) + "]"
            return json.dumps(x, ensure_ascii=False)   # stops for a type that JSON does not have
        text = write(val)
        return text if text.isascii() else _SURROGATE.sub(lambda m: f"\\u{ord(m.group()):04x}", _text(text))

    @staticmethod
    def parse(text: str) -> Any:
        def _wrap(x):
            if isinstance(x, dict):
                return JSObj({k: _wrap(v) for k, v in x.items()})
            if isinstance(x, list):
                return JSArray([_wrap(el) for el in x])
            return x

        def _integer(digits: str) -> int | float:
            n = int(digits)
            return n if abs(n) <= 2**53 and digits != "-0" else float(digits)

        def _constant(name: str) -> Any:
            raise JSError(f"Unexpected token {name[0]} in JSON")
        return _wrap(json.loads(js_str(text), parse_int=_integer, parse_constant=_constant))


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


async def js_await(value: Any) -> Any:
    """``await`` of a value that need not be a promise."""
    if isinstance(value, dict) and callable(js_get(value, "then")):
        return _trap("await of an object with a then method of its own")
    return await value if asyncio.iscoroutine(value) or asyncio.isfuture(value) else value


def js_promise_then(coro_or_val: Any, on_fulfilled: Callable) -> Any:
    if asyncio.iscoroutine(coro_or_val):
        res = _drive_coro(coro_or_val)
        return _call_cb(on_fulfilled, res)
    return _call_cb(on_fulfilled, coro_or_val)


class JSArrayStatic:
    prototype = _StaticProperty(lambda: _array_prototype())

    @staticmethod
    def isArray(x: Any) -> bool:
        return isinstance(x, JSArray) and not isinstance(x, JSArguments)

    @staticmethod
    def from_(x: Any, map_fn: Callable | None = None) -> JSArray:
        arr = JSArray(list(x)) if not isinstance(x, dict) else JSArray([UNDEFINED] * int(x.get("length", 0)))
        return arr.map(map_fn) if map_fn is not None else arr


def _array_method(name: str) -> JSThisFunction:
    def run(this: Any, *args: Any) -> Any:
        return getattr(this if isinstance(this, JSArray) else _trap(f"Array.prototype.{name} of a {js_typeof(this)}"), name)(*args)
    return JSThisFunction(run)


@functools.cache
def _array_prototype() -> JSObj:
    return JSObj({name: _array_method(name) for name in (
        "push", "pop", "shift", "unshift", "slice", "splice", "concat", "join", "includes", "indexOf", "lastIndexOf", "reverse",
        "sort", "map", "filter", "forEach", "reduce", "reduceRight", "find", "findIndex", "some", "every", "flat", "flatMap", "fill")})


def _tag(this: Any) -> str:
    kind = "Undefined" if this is UNDEFINED else "Null" if this is None else "Arguments" if isinstance(this, JSArguments) else ""
    kind = kind or {JSArray: "Array", JSDate: "Date", JSRegExp: "RegExp", JSMap: "Map", JSSet: "Set", JSObj: "Object", JSInstance: "Object"}.get(type(this), "")
    kind = kind or {"boolean": "Boolean", "number": "Number", "string": "String"}.get(js_typeof(this), "")
    return f"[object {kind or _trap('Object.prototype.toString of this value')}]"


@functools.cache
def _object_prototype() -> JSObj:
    return JSObj({
        "hasOwnProperty": JSThisFunction(lambda this, key=UNDEFINED, *_: JSObject.hasOwn(this, key)),
        "toString": JSThisFunction(lambda this, *_: _tag(this)),
    })


# ---- ES2022 String & Number helpers -------------------------------------------------------

def js_str_at(s: str, idx: Any = 0) -> Any:
    text, i = _units(js_str(s)), _position(idx)
    i += len(text) if i < 0 else 0
    return text[i] if 0 <= i < len(text) else UNDEFINED


def js_str_code_point_at(s: str, idx: Any = 0) -> Any:
    text, i = _units(js_str(s)), _position(idx)
    return ord(_text(text[i:i + 2])[0]) if 0 <= i < len(text) else UNDEFINED


def js_str_from_char_code(*codes: Any) -> str:
    return _text("".join(chr(js_i32(c) & 0xFFFF) for c in codes))


def js_str_from_code_point(*codes: Any) -> str:
    return _text("".join(chr(int(c)) for c in codes))


def js_str_normalize(s: str, form: str = "NFC") -> str:
    return unicodedata.normalize(js_str(form), js_str(s))


# The order of printable ASCII in Unicode's root collation, which Node uses for English: letters by
# name first, and only between equal words the small letter before the capital one.
_COLLATION = {c: i for i, c in enumerate(' _-,;:!?.\'"()[]{}@*/\\&#%`^+<=>|~$0123456789aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ')}


def js_str_locale_compare(a: Any, b: Any, *options: Any) -> int:
    sa, sb = js_str(a), js_str(b)
    if sa == sb and not options:
        return 0
    if options or not all(c in _COLLATION for c in sa + sb):
        _trap("localeCompare of text outside printable ASCII, or with a locale")
    ka, kb = ([_COLLATION[c.lower()] for c in s] for s in (sa, sb))
    if ka == kb:
        ka, kb = ([c.isupper() for c in s] for s in (sa, sb))
    return -1 if ka < kb else 1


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


def _rounded_digits(xf: float, count: int) -> tuple[str, int]:
    """``count`` digits of xf and the exponent of the first one."""
    if xf == 0:
        return "0" * count, 0
    exact = decimal.Decimal(abs(xf))
    unit = exact.adjusted() - count + 1
    whole = int(exact.scaleb(-unit, _EXACT).to_integral_value(decimal.ROUND_HALF_UP, _EXACT))
    if whole == 10 ** count:   # 9.99 became 10.0
        whole, unit = whole // 10, unit + 1
    return str(whole), unit + count - 1


def _exponential(digits: str, exponent: int) -> str:
    return f"{digits[0]}{'.' + digits[1:] if len(digits) > 1 else ''}e{'-' if exponent < 0 else '+'}{abs(exponent)}"


def js_num_to_precision(n: Any, prec: Any = UNDEFINED) -> str:
    xf = js_num(n)
    if prec is UNDEFINED or not math.isfinite(xf):
        return js_num_str(xf)
    p = _digits_argument(prec, 1, "toPrecision() argument")
    digits, e = _rounded_digits(xf, p)
    if e < -6 or e >= p:
        text = _exponential(digits, e)
    elif e < 0:
        text = "0." + "0" * (-e - 1) + digits
    else:
        text = digits[: e + 1] + ("." + digits[e + 1:] if p > e + 1 else "")
    return "-" + text if xf < 0 else text


def js_num_to_exponential(n: Any, digits: Any = UNDEFINED) -> str:
    xf = js_num(n)
    if not math.isfinite(xf):
        return js_num_str(xf)
    if digits is UNDEFINED:   # as many as tell it from every other number
        shortest = decimal.Decimal(repr(float(abs(xf)))).normalize()
        text = _exponential("".join(map(str, shortest.as_tuple().digits)), shortest.adjusted() if xf else 0)
    else:
        text = _exponential(*_rounded_digits(xf, _digits_argument(digits, 0, "toExponential() argument") + 1))
    return "-" + text if xf < 0 else text


# ---- encodeURIComponent and its kind --------------------------------------------------------

_URI_PLAIN = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'()")
_URI_RESERVED = frozenset(";/?:@&=+$,#")


def _uri_encode(value: Any, plain: frozenset[str]) -> str:
    try:
        text = js_str(value).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        raise JSURIError("URI malformed") from None
    return "".join(c if c in plain else "".join(f"%{b:02X}" for b in c.encode()) for c in text)


def _uri_decode(value: Any, keep: frozenset[str]) -> str:
    def part(m: re.Match[str]) -> str:
        try:
            text = bytes.fromhex(m.group().replace("%", "")).decode()
        except (ValueError, UnicodeDecodeError):
            raise JSURIError("URI malformed") from None
        if not keep:
            return text
        out, at = [], 0
        for c in text:   # an escape that is kept stays as it is written
            size = 3 * len(c.encode())
            out.append(m.group()[at:at + size] if c in keep else c)
            at += size
        return "".join(out)

    text = js_str(value)
    if re.search(r"%(?![0-9A-Fa-f]{2})", text):
        raise JSURIError("URI malformed")
    return re.sub(r"(?:%[0-9A-Fa-f]{2})+", part, text)


def js_encode_uri_component(value: Any = UNDEFINED, *_: Any) -> str:
    return _uri_encode(value, _URI_PLAIN)


def js_encode_uri(value: Any = UNDEFINED, *_: Any) -> str:
    return _uri_encode(value, _URI_PLAIN | _URI_RESERVED)


def js_decode_uri_component(value: Any = UNDEFINED, *_: Any) -> str:
    return _uri_decode(value, frozenset())


def js_decode_uri(value: Any = UNDEFINED, *_: Any) -> str:
    return _uri_decode(value, _URI_RESERVED)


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
