"""JavaScript values and operators for generated programs.

undefined is None, null is NULL, booleans are bool, numbers are float, BigInts are int, and a string is a str whose
characters are UTF-16 units: a character beyond U+FFFF is a pair of surrogates here and one character on output.
"""
import math
import os
import platform
import random
import struct
import sys
import threading
import time
import unicodedata
from decimal import Decimal

NAN = math.nan
INF = math.inf
T = True
UNMAPPED = frozenset(["@UNMAPPED@"])


class _Null:
    __slots__ = ()

    def __repr__(self):
        return "null"


class _Hole:
    __slots__ = ()


NULL = _Null()
HOLE = _Hole()
_NONE = object()


class Sym:
    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text


class Prop:
    """A property with an accessor or with other than the usual attributes."""

    __slots__ = ("flags", "get", "set", "value")

    def __init__(self, value, flags, get=None, set_=None):
        self.value, self.flags, self.get, self.set = value, flags, get, set_


class Obj:
    __slots__ = ("cls", "fixed", "props", "proto", "slot")

    def __init__(self, proto):
        self.proto, self.props, self.cls, self.slot, self.fixed = proto, {}, "Object", None, False

    def own(self, k):
        return self.props.get(k, _NONE)


class Arr(Obj):
    __slots__ = ("a", "elt", "length_fixed")

    def __init__(self, a):
        Obj.__init__(self, array_proto)
        self.a, self.elt, self.length_fixed, self.cls = a, 0, False, "Array"

    def own(self, k):
        i = index(k)
        if i >= 0:
            return self.a[i] if i < len(self.a) and self.a[i] is not HOLE else _NONE
        if k == "length":
            return Prop(float(len(self.a)), 0 if self.elt or self.length_fixed else 1)
        return self.props.get(k, _NONE)


class Fn(Obj):
    __slots__ = ("code", "env", "ready")

    def __init__(self, code, env):
        Obj.__init__(self, function_proto)
        self.code, self.env, self.ready, self.cls = code, env, False, "Function"

    def own(self, k):
        r = self.props.get(k, _NONE)
        if r is _NONE and k == "prototype" and not self.ready:
            self.ready = True
            p = Obj(object_proto)
            p.props["constructor"] = Prop(self, 5)
            r = self.props["prototype"] = Prop(p, 1)
        return r


class Proxy(Obj):
    __slots__ = ("callable",)

    def __init__(self, callable_):
        Obj.__init__(self, None)
        self.callable, self.cls = callable_, "Function" if callable_ else "Object"


class Missing(Obj):
    """Stands for a module or global that the output does not have."""

    __slots__ = ("name",)

    def __init__(self, name):
        Obj.__init__(self, None)
        self.name = name


class Throw(Exception):
    def __init__(self, value):
        Exception.__init__(self)
        self.value = value

    def __str__(self):
        return str(get(self.value, "stack")) if isinstance(self.value, Obj) else str(self.value)


class Trap(BaseException):
    pass


object_proto = Obj(None)
function_proto = array_proto = object_proto
function_proto = Fn(lambda f, s, a: None, ())
function_proto.proto, function_proto.ready = object_proto, True
array_proto = Arr([])
array_proto.proto = object_proto
global_object = Obj(object_proto)
_intrinsics = {}
_protos = {}


def trap(what):
    _flush()
    sys.stderr.write("umig trap: " + _out(what) + " has no counterpart in this program\n")
    sys.stderr.flush()
    os._exit(70)


def _error(kind, message):
    return Throw(call(_intrinsics["error"], None, kind, message))


def raise_(v):
    return Throw(v)


def caught(e):
    if isinstance(e, Throw):
        return e.value
    if isinstance(e, RecursionError):
        return _error("RangeError", "Maximum call stack size exceeded").value
    raise e


# ---- values ----
def fn(code, name, length, *env):
    f = Fn(code, env)
    f.props["length"] = Prop(float(length), 4)
    f.props["name"] = Prop(name, 4)
    return f


def obj():
    return Obj(object_proto)


def arr(*items):
    return Arr(list(items))


def arguments(args):
    o = Obj(object_proto)
    for i, v in enumerate(args):
        o.props[str(i)] = v
    o.props["length"] = Prop(float(len(args)), 5)
    o.props[_intrinsics["@iterator"]] = Prop(_intrinsics["argumentsIterator"], 5)
    o.cls = "Arguments"
    return o


def arg(a, i):
    return a[i] if i < len(a) else None


def sloppy(v):
    return global_object if v is None or v is NULL else n_box(v)


def push(a, v):
    a.a.append(v)


def missing(name):
    return Missing(name)


def bigint(s):
    return int(s)


def regex(source, flags):
    return call(_intrinsics["regexp"], None, source, flags)


def _proto_of(v):
    return _protos["string" if isinstance(v, str) else "number" if isinstance(v, float) else "boolean" if isinstance(v, bool) else "symbol" if isinstance(v, Sym) else "bigint"]


def n_box(v):
    if isinstance(v, Obj):
        return v
    if v is None or v is NULL:
        return Obj(object_proto)
    o = Obj(_proto_of(v))
    o.slot = v
    o.cls = "String" if isinstance(v, str) else "Number" if isinstance(v, float) else "Boolean" if isinstance(v, bool) else "Symbol" if isinstance(v, Sym) else "BigInt"
    if isinstance(v, str):
        for i, c in enumerate(v):
            o.props[str(i)] = Prop(c, 2)
        o.props["length"] = Prop(float(len(v)), 0)
    return o


def truthy(v):
    if v is True or v is False:
        return v
    if v is None or v is NULL:
        return False
    if isinstance(v, float):
        return v == v and v != 0
    if isinstance(v, (str, int)):
        return bool(v)
    if isinstance(v, Missing):
        trap(v.name)
    return True


def nullish(v):
    return v is None or v is NULL


def isUndef(v):
    return v is None


def typeof(v):
    if isinstance(v, str):
        return "string"
    if isinstance(v, float):
        return "number"
    if isinstance(v, bool):
        return "boolean"
    if v is None:
        return "undefined"
    if v is NULL:
        return "object"
    if isinstance(v, Fn):
        return "function"
    if isinstance(v, Missing):
        trap(v.name)
    if isinstance(v, Proxy):
        return "function" if v.callable else "object"
    return "symbol" if isinstance(v, Sym) else "bigint" if isinstance(v, int) else "object"


def n_prim(v, hint):
    if not isinstance(v, Obj):
        return v
    if isinstance(v, Missing):
        trap(v.name)
    f = get(v, _intrinsics["@toPrimitive"])
    if f is not None and f is not NULL:
        r = call(f, v, hint)
        if isinstance(r, Obj):
            raise _error("TypeError", "Cannot convert object to primitive value")
        return r
    for m in ("toString", "valueOf") if hint == "string" else ("valueOf", "toString"):
        f = get(v, m)
        if isinstance(f, (Fn, Proxy)):
            r = call(f, v)
            if not isinstance(r, Obj):
                return r
    raise _error("TypeError", "Cannot convert object to primitive value")


_SPACE = "\t\n\x0b\x0c\r \xa0\ufeff\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"


def to_num(v):
    if isinstance(v, float):
        return v
    if isinstance(v, str):
        return _parse(v)
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if v is None:
        return NAN
    if v is NULL:
        return 0.0
    if isinstance(v, Sym):
        raise _error("TypeError", "Cannot convert a Symbol value to a number")
    if isinstance(v, int):
        raise _error("TypeError", "Cannot convert a BigInt value to a number")
    return to_num(n_prim(v, "number"))


def _parse(s):
    s = s.strip(_SPACE)
    if not s:
        return 0.0
    if s[0] == "0" and len(s) > 2 and s[1] in "xXoObB":
        try:
            return float(int(s[2:], {"x": 16, "o": 8, "b": 2}[s[1].lower()])) if "_" not in s and s[2] not in "+- " else NAN
        except ValueError:
            return NAN
    if s in ("Infinity", "+Infinity"):
        return INF
    if s == "-Infinity":
        return -INF
    for c in s:
        if c not in "0123456789.eE+-":
            return NAN
    try:
        return float(s)
    except ValueError:
        return NAN


def num_text(d):
    if d == math.floor(d) if -1e21 < d < 1e21 else False:
        return str(int(d)) if abs(d) < 1e15 else _digits(d)
    if d != d:
        return "NaN"
    if d in (INF, -INF):
        return "Infinity" if d > 0 else "-Infinity"
    return _digits(d)


def _digits(d):
    neg = "-" if d < 0 else ""
    sign, digits, exp = Decimal(repr(abs(d))).normalize().as_tuple()
    digits = "".join(map(str, digits))
    k = len(digits)
    n = k + exp
    if k <= n <= 21:
        return neg + digits + "0" * (n - k)
    if 0 < n <= 21:
        return neg + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return neg + "0." + "0" * -n + digits
    e = n - 1
    return neg + digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + ("-" if e < 0 else "+") + str(abs(e))


def str_(v):
    if isinstance(v, str):
        return v
    if isinstance(v, float):
        return num_text(v)
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "undefined"
    if v is NULL:
        return "null"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, Sym):
        raise _error("TypeError", "Cannot convert a Symbol value to a string")
    return str_(n_prim(v, "string"))


def propkey(k):
    if isinstance(k, (str, Sym)):
        return k
    if isinstance(k, Obj):
        return propkey(n_prim(k, "string"))
    return str_(k)


# ---- operators ----
def _big(v):
    return isinstance(v, int) and not isinstance(v, bool)


def add(a, b):
    if type(a) is type(b) and (type(a) is float or type(a) is str):
        return a + b
    a, b = n_prim(a, "default"), n_prim(b, "default")
    if isinstance(a, str) or isinstance(b, str):
        return str_(a) + str_(b)
    if _big(a) and _big(b):
        return a + b
    _mixed(a, b)
    return to_num(a) + to_num(b)


def _mixed(a, b):
    if _big(a) or _big(b):
        raise _error("TypeError", "Cannot mix BigInt and other types, use explicit conversions")


def _numeric(v):
    v = n_prim(v, "number")
    return v if _big(v) else to_num(v)


def _two(a, b):
    a, b = _numeric(a), _numeric(b)
    if _big(a) != _big(b):
        _mixed(a, b)
    return a, b


def _i32(d):
    if d != d or d in (INF, -INF):
        return 0
    i = int(d) & 0xffffffff
    return i - 0x100000000 if i >= 0x80000000 else i


def sub(a, b):
    a, b = _two(a, b)
    return a - b


def mul(a, b):
    a, b = _two(a, b)
    return a * b


def _nonzero(b):
    if b == 0:
        raise _error("RangeError", "Division by zero")


def div(a, b):
    a, b = _two(a, b)
    if _big(a):
        _nonzero(b)
        q = abs(a) // abs(b)
        return q if (a < 0) == (b < 0) else -q
    if b == 0:
        return NAN if a == 0 or a != a else math.copysign(INF, a) * math.copysign(1.0, b)
    return a / b


def mod(a, b):
    a, b = _two(a, b)
    if _big(a):
        _nonzero(b)
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    if b == 0 or a != a or b != b or a in (INF, -INF):
        return NAN
    return math.fmod(a, b)


def n_pow(x, y):
    if y != y or (abs(x) == 1 and y in (INF, -INF)):
        return NAN
    if y == 0:
        return 1.0
    try:
        return math.pow(x, y)
    except OverflowError:
        return -INF if x < 0 and y % 2 == 1 else INF
    except ValueError:
        if x == 0:
            return -INF if math.copysign(1.0, x) < 0 and y % 2 == 1 else INF
        return NAN


def pow(a, b):
    a, b = _two(a, b)
    if _big(a):
        if b < 0:
            raise _error("RangeError", "Exponent must be non-negative")
        return a ** b
    return n_pow(a, b)


def band(a, b):
    a, b = _two(a, b)
    return a & b if _big(a) else float(_i32(a) & _i32(b))


def bor(a, b):
    a, b = _two(a, b)
    return a | b if _big(a) else float(_i32(a) | _i32(b))


def bxor(a, b):
    a, b = _two(a, b)
    return a ^ b if _big(a) else float(_i32(a) ^ _i32(b))


def shl(a, b):
    a, b = _two(a, b)
    if _big(a):
        return a << b if b >= 0 else a >> -b
    return float(_i32(float(_i32(a) << (_i32(b) & 31))))


def shr(a, b):
    a, b = _two(a, b)
    if _big(a):
        return a >> b if b >= 0 else a << -b
    return float(_i32(a) >> (_i32(b) & 31))


def ushr(a, b):
    a, b = _two(a, b)
    if _big(a):
        raise _error("TypeError", "BigInts have no unsigned right shift, use >> instead")
    return float((_i32(a) & 0xffffffff) >> (_i32(b) & 31))


def num(v):
    v = n_prim(v, "number")
    return to_num(v)


def neg(v):
    return -_numeric(v)


def bitnot(v):
    v = _numeric(v)
    return ~v if _big(v) else float(~_i32(v))


def inc(v):
    v = _numeric(v)
    return v + 1


def dec(v):
    v = _numeric(v)
    return v - 1


def seq(a, b):
    if a is b:
        return a == a if type(a) is float else True
    t = type(a)
    return t is type(b) and t in (float, str, int) and a == b


def sne(a, b):
    return not seq(a, b)


def eq(a, b):
    if nullish(a) or nullish(b):
        for v in (a, b):
            if isinstance(v, Missing):
                trap(v.name)
        return nullish(a) and nullish(b)
    if type(a) is type(b) or (isinstance(a, Obj) and isinstance(b, Obj)):
        return seq(a, b)
    if isinstance(a, Obj):
        return eq(n_prim(a, "default"), b)
    if isinstance(b, Obj):
        return eq(a, n_prim(b, "default"))
    if isinstance(a, Sym) or isinstance(b, Sym):
        return False
    return (a if _big(a) else to_num(a)) == (b if _big(b) else to_num(b))


def ne(a, b):
    return not eq(a, b)


def _pair(a, b):
    a, b = n_prim(a, "number"), n_prim(b, "number")
    if isinstance(a, str) and isinstance(b, str):
        return a, b
    return (a if _big(a) else to_num(a)), (b if _big(b) else to_num(b))


def lt(a, b):
    if type(a) is not float or type(b) is not float:
        a, b = _pair(a, b)
    return a < b


def gt(a, b):
    if type(a) is not float or type(b) is not float:
        a, b = _pair(a, b)
    return a > b


def le(a, b):
    a, b = _pair(a, b)
    return a <= b


def ge(a, b):
    a, b = _pair(a, b)
    return a >= b


def instanceOf(v, c):
    if not isinstance(c, Obj):
        raise _error("TypeError", "Right-hand side of 'instanceof' is not an object")
    if isinstance(c, Missing):
        trap(c.name)
    h = get(c, _intrinsics["@hasInstance"])
    if not nullish(h):
        return truthy(call(h, c, v))
    if not _callable(c):
        raise _error("TypeError", "Right-hand side of 'instanceof' is not callable")
    if not isinstance(v, Obj):
        return False
    p = get(c, "prototype")
    if not isinstance(p, Obj):
        raise _error("TypeError", "Function has non-object prototype '" + str_(p) + "' in instanceof check")
    o = n_proto(v)
    while o is not NULL:
        if o is p:
            return True
        o = n_proto(o)
    return False


def hasProp(k, o):
    if not isinstance(o, Obj):
        raise _error("TypeError", "Cannot use 'in' operator to search for '" + str_(k) + "' in " + str_(o))
    k = propkey(k)
    while o is not None:
        if isinstance(o, Missing):
            trap(o.name)
        if isinstance(o, Proxy):
            return truthy(call(_intrinsics["proxy"], None, "has", o, k))
        if o.own(k) is not _NONE:
            return True
        o = o.proto
    return False


# ---- properties ----
def index(k):
    """The array index that a key names, or -1."""
    if type(k) is not str or not k or len(k) > 9 or not (k.isascii() and k.isdigit()):
        return -1
    return -1 if k[0] == "0" and len(k) > 1 else int(k)


def _describe(k):
    return "Symbol(" + str_(k.text) + ")" if isinstance(k, Sym) else str(k)


def _value(p, self):
    if p.get is None and p.set is None:
        return p.value
    return None if p.get is None or p.get is NULL else call(p.get, self)


def get(o, k):
    t = type(o)
    if type(k) is float and k >= 0 and k < 4e9:
        i = int(k)
        if i == k:
            if t is Arr:
                if i < len(o.a):
                    v = o.a[i]
                    if v is not HOLE:
                        return _value(v, o) if type(v) is Prop else v
            elif t is str:
                if i < len(o):
                    return o[i]
    if o is None or o is NULL:
        raise _error("TypeError", "Cannot read properties of " + str_(o) + " (reading '" + _describe(propkey(k)) + "')")
    if type(k) is not str and type(k) is not Sym:
        k = propkey(k)
    if t is str:
        if k == "length":
            return float(len(o))
        i = index(k)
        if i >= 0:
            return o[i] if i < len(o) else None
        return n_getWith(_protos["string"], k, o)
    return n_getWith(o if isinstance(o, Obj) else _proto_of(o), k, o)


def n_getWith(o, k, self):
    while o is not None:
        t = type(o)
        if t is Proxy:
            return call(_intrinsics["proxy"], None, "get", o, k, self)
        if t is Missing:
            return True if k == "__esModule" else None if isinstance(k, Sym) else Missing(o.name + "." + k)
        v = o.props.get(k, _NONE) if t is Obj else o.own(k)
        if v is not _NONE:
            return _value(v, self) if type(v) is Prop else v
        o = o.proto
    return None


def set(o, k, v):
    if type(o) is Arr and type(k) is float and 0 <= k < len(o.a) and not o.length_fixed:
        i = int(k)
        if i == k and o.a[i] is not HOLE and type(o.a[i]) is not Prop:
            o.a[i] = _coerce(o.elt, v) if o.elt else v
            return
    if o is None or o is NULL:
        raise _error("TypeError", "Cannot set properties of " + str_(o) + " (setting '" + _describe(propkey(k)) + "')")
    k = propkey(k)
    if not isinstance(o, Obj):
        return
    if not n_setWith(o, k, v, o):
        raise _error("TypeError", "Cannot add property " + _describe(k) + ", object is not extensible" if o.own(k) is _NONE else "Cannot assign to read only property '" + _describe(k) + "' of object")


def n_setWith(o, k, v, self):
    while o is not None:
        if isinstance(o, Proxy):
            return truthy(call(_intrinsics["proxy"], None, "set", o, k, v, self))
        if isinstance(o, Missing):
            trap(o.name)
        p = o.own(k)
        if p is _NONE:
            o = o.proto
            continue
        if type(p) is Prop:
            if p.get is not None or p.set is not None:
                if p.set is None or p.set is NULL:
                    return False
                call(p.set, self, v)
                return True
            if not p.flags & 1:
                return False
            if o is self and not (type(o) is Arr and k == "length"):
                p.value = v
                return True
        break
    return isinstance(self, Obj) and _create(self, k, v)


def _coerce(elt, v):
    d = to_num(v)
    if elt == 1:
        return float(_i32(d) & 255)
    if elt == 2:
        i = _i32(d) & 255
        return float(i - 256 if i > 127 else i)
    if elt == 3:
        return 0.0 if d != d else float(round(max(0.0, min(255.0, d))))
    if elt == 4:
        i = _i32(d) & 65535
        return float(i - 65536 if i > 32767 else i)
    if elt == 5:
        return float(_i32(d) & 65535)
    if elt == 6:
        return float(_i32(d))
    if elt == 7:
        return float(_i32(d) & 0xffffffff)
    return _fround(d) if elt == 8 else d


def _fround(d):
    try:
        return struct.unpack("f", struct.pack("f", d))[0]
    except OverflowError:
        return math.copysign(INF, d)


def _resize(a, n):
    if n > len(a):
        a.extend([HOLE] * (n - len(a)))
    else:
        del a[n:]


def _create(o, k, v):
    if type(o) is Arr:
        i = index(k)
        a = o.a
        if i >= 0:
            if o.elt:
                if i < len(a):
                    a[i] = _coerce(o.elt, v)
                return True
            if i >= len(a):
                if o.fixed or o.length_fixed:
                    return False
                if i > len(a) + 50000000:
                    trap("an array with a hole of " + str(i - len(a)) + " places")
                _resize(a, i + 1)
            elif a[i] is HOLE and o.fixed:
                return False
            a[i] = v
            return True
        if k == "length":
            d = to_num(v)
            if not d >= 0 or d != math.floor(d) or d > 4294967295:
                raise _error("RangeError", "Invalid array length")
            if d > 200000000:
                trap("an array of " + num_text(d) + " places")
            if o.length_fixed:
                return False
            _resize(a, int(d))
            return True
    if o.fixed and o.own(k) is _NONE:
        return False
    o.props[k] = v
    return True


def put(o, k, v):
    k = propkey(k)
    if type(o.props.get(k)) is Prop:
        del o.props[k]
    o.props[k] = v


def setProtoLit(o, p):
    if isinstance(p, Obj):
        o.proto = p
    elif p is NULL:
        o.proto = None


def _half(o, k, f, getter):
    k = propkey(k)
    p = o.own(k)
    if type(p) is not Prop or (p.get is None and p.set is None):
        p = Prop(None, 6)
    if getter:
        p.get = f
    else:
        p.set = f
    o.props[k] = p


def defGet(o, k, f):
    _half(o, k, f, True)


def defSet(o, k, f):
    _half(o, k, f, False)


def del_(o, k):
    if nullish(o):
        raise _error("TypeError", "Cannot convert undefined or null to object")
    if not isinstance(o, Obj):
        return True
    k = propkey(k)
    if isinstance(o, Proxy):
        return truthy(call(_intrinsics["proxy"], None, "deleteProperty", o, k))
    p = o.own(k)
    if p is _NONE:
        return True
    if type(p) is Prop and not p.flags & 4:
        raise _error("TypeError", "Cannot delete property '" + _describe(k) + "' of " + str_(call(get(object_proto, "toString"), o)))
    if type(o) is Arr and index(k) >= 0:
        o.a[index(k)] = HOLE
        return True
    del o.props[k]
    return True


def global_(name):
    v = global_object.own(name)
    if v is not _NONE:
        return _value(v, global_object) if type(v) is Prop else v
    if name in UNMAPPED:
        return Missing(name)
    raise _error("ReferenceError", name + " is not defined")


def globalOr(name):
    v = global_object.own(name)
    if v is not _NONE:
        return _value(v, global_object) if type(v) is Prop else v
    return Missing(name) if name in UNMAPPED else None


def setGlobal(name, v):
    set(global_object, name, v)


def forIn(o):
    r = []
    if nullish(o):
        return r
    seen = {}
    start = p = n_box(o)
    while p is not NULL:
        if isinstance(p, Missing):
            trap(p.name)
        if isinstance(p, Proxy):
            r.extend(k for k in call(get(global_("Object"), "keys"), None, p).a if k not in seen)
            break
        on = n_keys(p, 0.0).a
        r.extend(k for k in on if k not in seen)
        seen.update(dict.fromkeys(on))
        if p is not start and p.proto is not None:
            seen.update(dict.fromkeys(n_keys(p, 1.0).a))
        p = n_proto(p)
    return r


def forNext(keys, at):
    i = int(at)
    return keys[i] if i < len(keys) else None


# ---- calls ----
def _callable(f):
    return isinstance(f, Fn) or (isinstance(f, Proxy) and f.callable)


def _kind(f):
    return '"' + f + '"' if isinstance(f, str) else "object" if isinstance(f, Obj) else "Symbol()" if isinstance(f, Sym) else str_(f)


def call(f, self, *args):
    if type(f) is Fn:
        return f.code(f, self, args)
    if isinstance(f, Missing):
        trap(f.name)
    if _callable(f):
        return call(_intrinsics["proxy"], None, "apply", f, self, Arr(list(args)))
    raise _error("TypeError", _kind(f) + " is not a function")


def callm(o, k, *args):
    f = get(o, k)
    if type(f) is Fn:
        return f.code(f, o, args)
    if isinstance(f, Missing) or _callable(f):
        return call(f, o, *args)
    raise _error("TypeError", _describe(propkey(k)) + " is not a function")


def make(f, *args):
    return n_construct(f, Arr(list(args)), f)


def n_construct(f, args, target):
    if isinstance(f, Missing):
        trap(f.name)
    if not _callable(f):
        raise _error("TypeError", _kind(f) + " is not a constructor")
    if isinstance(f, Proxy):
        r = call(_intrinsics["proxy"], None, "construct", f, args, target)
        if not isinstance(r, Obj):
            raise _error("TypeError", "proxy [[Construct]] must return an object")
        return r
    p = get(target, "prototype")
    self = Obj(p if isinstance(p, Obj) else object_proto)
    r = f.code(f, self, args.a)
    return r if isinstance(r, Obj) else self


def n_apply(f, self, args):
    return call(f, self, *[None if v is HOLE else v for v in args.a])


# ---- what the library in prelude.py is built on ----
def n_global():
    return global_object


def n_objectProto():
    return object_proto


def n_functionProto():
    return function_proto


def n_arrayProto():
    return array_proto


n_missing = missing
n_trap = trap
n_propKey = propkey


def n_intrinsic(name, v):
    _intrinsics[name] = v
    if name in ("string", "number", "boolean", "symbol", "bigint"):
        _protos[name] = v


def n_objNew(p):
    return Obj(p if isinstance(p, Obj) else None)


def n_proto(o):
    if isinstance(o, Proxy):
        return call(_intrinsics["proxy"], None, "getPrototypeOf", o)
    return NULL if o.proto is None else o.proto


def n_setProto(o, p):
    q = p if isinstance(p, Obj) else None
    p = q
    while q is not None:
        if q is o:
            raise _error("TypeError", "Cyclic __proto__ value")
        q = q.proto
    o.proto = p


def n_keys(o, mode):
    r = []
    if isinstance(o, Missing):
        trap(o.name)
    if type(o) is Arr and mode != 2:
        r = [str(i) for i, v in enumerate(o.a) if v is not HOLE and (mode == 1 or type(v) is not Prop or v.flags & 2)]
        if mode == 1:
            r.append("length")
    if mode == 1 and type(o) is Fn:
        o.own("prototype")
    nums, late = [], []
    for k, v in o.props.items():
        if (type(k) is Sym) != (mode == 2) or (mode == 0 and type(v) is Prop and not v.flags & 2):
            continue
        if index(k) >= 0:
            nums.append(k)
        else:
            late.append(k)
    nums.sort(key=int)
    return Arr(r + nums + late)


def n_getOwn(o, k):
    if isinstance(o, Missing):
        trap(o.name)
    p = o.own(k)
    if p is _NONE:
        return None
    if type(p) is not Prop:
        return arr(p, True, True, not (type(o) is Arr and o.elt))
    e, c = bool(p.flags & 2), bool(p.flags & 4)
    if p.get is None and p.set is None and not p.flags & 8:
        return arr(p.value, bool(p.flags & 1), e, c)
    return arr(None, False, e, c, p.get, p.set)


def _place(o, k, p):
    if type(o) is Arr and index(k) >= 0:
        i = index(k)
        if i >= len(o.a):
            _resize(o.a, i + 1)
        o.a[i] = p
    else:
        o.props[k] = p


def n_define(o, k, value, flags):
    if type(o) is Fn and k == "prototype":
        o.ready = True
    if type(o) is Arr and k == "length":
        if to_num(value) != len(o.a):
            _create(o, k, value)
        if not int(flags) & 1:
            o.length_fixed = True
        return
    _place(o, k, value if flags == 7 else Prop(value, int(flags)))


def n_defineAcc(o, k, getter, setter, flags):
    _place(o, k, Prop(None, int(flags) | 8, getter, setter))


def n_ext(o):
    return not o.fixed


def n_noExt(o):
    o.fixed = True


def n_cls(o):
    return o.cls if isinstance(o, Obj) else ""


def n_setCls(o, s):
    o.cls = s


def n_slot(o):
    return o.slot if isinstance(o, Obj) else None


def n_setSlot(o, v):
    o.slot = v


def n_isObj(v):
    return isinstance(v, Obj)


def n_isArr(v):
    return type(v) is Arr and not v.elt


def n_elt(v):
    return float(v.elt) if type(v) is Arr else 0.0


def n_typed(kind, n):
    a = Arr([0.0] * int(n))
    a.elt, a.cls = int(kind), "Typed"
    return a


def n_isProxy(v):
    return type(v) is Proxy


def n_proxy(slot, callable_):
    p = Proxy(callable_)
    p.slot = slot
    return p


def n_del(o, k):
    try:
        return del_(o, k)
    except Throw:
        return False


def n_slice(v, a, b):
    a, b = int(a), int(b)
    if type(v) is not Arr:
        return Arr([get(v, float(i)) for i in range(a, b)])
    r = v.a[a:max(a, b)]
    for i, x in enumerate(r):
        if type(x) is Prop:
            r[i] = _value(x, v)
    return Arr(r)


def n_splice(v, at, count, items):
    if type(v) is not Arr:
        trap("splice of an object that is not an array")
    if v.fixed or v.length_fixed:
        raise _error("TypeError", "Cannot add/remove sealed array elements")
    at, end = int(at), int(at) + int(count)
    gone = v.a[at:end]
    v.a[at:end] = items.a
    return Arr(gone)


def n_sub(s, a, b):
    return s[int(a):int(b)]


def n_code(s, i):
    return float(ord(s[int(i)]))


def n_index(s, t, i):
    return float(s.find(t, int(i)))


def n_fromCodes(a):
    return "".join([chr(_i32(to_num(c)) & 65535) for c in a.a])


def _join(s):
    """Python's own text for a string of UTF-16 units."""
    if s.isascii():
        return s
    return s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _split(s):
    if s.isascii() or max(s) <= "\uffff":
        return s
    return "".join(c if c <= "\uffff" else chr(0xd800 + (ord(c) - 65536 >> 10)) + chr(0xdc00 + (ord(c) - 65536 & 1023)) for c in s)


def _out(s):
    return _join(s).encode("utf-8", "replace").decode("utf-8") if not s.isascii() else s


def n_lower(s):
    return _split(_join(s).lower())


def n_upper(s):
    return _split(_join(s).upper())


def n_norm(s, form):
    return _split(unicodedata.normalize(form, _join(s)))


def n_join(a, sep):
    return sep.join(a.a)


def n_exact(x):
    return "%.60f" % x


def _log(f):
    def g(x):
        return -INF if x == 0 else NAN if x < 0 or x != x else f(x)
    return g


def _floor(x):
    return x if x != x or x in (INF, -INF) or x == 0 else float(math.floor(x))


def _ceil(x):
    return x if x != x or x in (INF, -INF) or x == 0 else math.copysign(float(math.ceil(x)), x)


def _cbrt(x: float) -> float:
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


_MATH = [_floor, _ceil, math.sqrt, _cbrt, math.sin, math.cos, math.tan, math.asin, math.acos, math.atan, math.sinh, math.cosh, math.tanh, math.asinh, math.acosh, math.atanh, math.exp, math.expm1, _log(math.log), _log(math.log2), _log(math.log10), lambda x: -INF if x == -1 else math.log1p(x), _fround]


def n_math(which, x):
    try:
        return _MATH[int(which)](x)
    except ValueError:
        return math.copysign(INF, x) if which == 15 and abs(x) == 1 else NAN
    except OverflowError:
        return -INF if which == 10 and x < 0 else INF


def n_atan2(a, b):
    return math.atan2(a, b)


def n_random():
    return random.random()


def n_sym(text):
    return Sym(text)


def n_symDesc(s):
    return s.text


def n_bigNum(v):
    try:
        return float(v)
    except OverflowError:
        return INF if v > 0 else -INF


def n_bigStr(v, radix):
    radix = int(radix)
    if radix == 10:
        return str(v)
    s, x = "", abs(v)
    while x:
        x, d = divmod(x, radix)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[d] + s
    return ("-" if v < 0 else "") + (s or "0")


def n_bigFrom(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if v != v or v in (INF, -INF) or v != math.floor(v):
            raise _error("RangeError", "The number " + num_text(v) + " cannot be converted to a BigInt because it is not an integer")
        return int(v)
    if isinstance(v, str):
        s = v.strip(_SPACE)
        try:
            if "_" in s:
                raise ValueError
            return int(s, {"x": 16, "o": 8, "b": 2}[s[1].lower()]) if len(s) > 2 and s[0] == "0" and s[1] in "xXoObB" else int(s or "0")
        except ValueError:
            raise _error("SyntaxError", "Cannot convert " + v + " to a BigInt") from None
    raise _error("TypeError", "Cannot convert " + str_(v) + " to a BigInt")


class Table(Obj):
    """Insertion-ordered table behind Map and Set; removed places stay so that running iterators keep their position."""

    __slots__ = ("at", "ks", "vs")

    def __init__(self):
        Obj.__init__(self, None)
        self.at, self.ks, self.vs = {}, [], []


_NAN_KEY = object()


def _norm(k):
    if type(k) is float:
        return (float, _NAN_KEY if k != k else k + 0.0)
    return (type(k), k) if type(k) in (int, bool) else k


def n_map():
    return Table()


def n_mapGet(m, k):
    i = m.at.get(_norm(k), -1)
    return m.vs[i] if i >= 0 else None


def n_mapIdx(m, k):
    return float(m.at.get(_norm(k), -1))


def n_mapSet(m, k, v):
    n = _norm(k)
    i = m.at.get(n, -1)
    if i >= 0:
        m.vs[i] = v
        return
    m.at[n] = len(m.ks)
    m.ks.append(k + 0.0 if type(k) is float else k)
    m.vs.append(v)


def n_mapDel(m, k):
    i = m.at.pop(_norm(k), -1)
    if i < 0:
        return False
    m.ks[i] = HOLE
    m.vs[i] = None
    return True


def n_mapClear(m):
    m.at.clear()
    m.ks[:] = [HOLE] * len(m.ks)
    m.vs[:] = [None] * len(m.vs)


def n_mapSize(m):
    return float(len(m.at))


def n_mapEnd(m):
    return float(len(m.ks))


def n_mapLive(m, i):
    return m.ks[int(i)] is not HOLE


def n_mapKey(m, i):
    return m.ks[int(i)]


def n_mapVal(m, i):
    return m.vs[int(i)]


# ---- the outside ----
_pending = []


def _flush():
    if _pending:
        sys.stdout.buffer.write("".join(_pending).encode("utf-8"))
        _pending.clear()
    sys.stdout.buffer.flush()


def n_write(fd, s):
    if fd == 1:
        _pending.append(_out(s))
        if len(_pending) > 200:
            _flush()
    else:
        _flush()
        sys.stderr.buffer.write(_out(s).encode("utf-8"))
        sys.stderr.buffer.flush()


def n_exit(code):
    _flush()
    os._exit(int(code) & 0xffffffff)


def n_read(path):
    try:
        if path == "":
            data = sys.stdin.buffer.read()
        else:
            with open(_join(path), "rb") as f:
                data = f.read()
    except (OSError, ValueError):
        return None
    return Arr([float(b) for b in data])


def n_save(path, a):
    try:
        with open(_join(path), "wb") as f:
            f.write(bytes(_i32(to_num(v)) & 255 for v in a.a))
        return True
    except (OSError, ValueError):
        return False


def n_exists(path):
    return os.path.exists(_join(path))


def n_env():
    o = Obj(object_proto)
    o.props.update({k: _split(v) for k, v in os.environ.items()})
    return o


def n_args():
    return Arr([sys.executable, _split(sys.argv[0])] + [_split(a) for a in sys.argv[1:]])


def n_platform():
    return "win32" if os.name == "nt" else "darwin" if platform.system() == "Darwin" else "linux"


def n_cwd():
    return _split(os.getcwd())


def n_now():
    return float(int(time.time() * 1000))


_begin = time.perf_counter()


def n_perf():
    return (time.perf_counter() - _begin) * 1000


def n_sleep(ms):
    _flush()
    time.sleep(ms / 1000)


def _local(t):
    return time.localtime(max(0.0, min(32503680000.0, t / 1000)))


def n_tz(t):
    return _local(t).tm_gmtoff / 60


def n_tzName(t):
    return _local(t).tm_zone


# ---- modules ----
def start(prelude):
    sys.setrecursionlimit(20000)
    call(fn(prelude, "", 0), None)


def define(name, load):
    call(_intrinsics["defineModule"], None, name, fn(load, "", 5))


def require(name):
    return call(_intrinsics["require"], None, name)


def guard(entry):
    """Runs the program on a thread with room for deep recursion."""
    threading.stack_size(255 * 1024 * 1024)
    t = threading.Thread(target=lambda: call(_intrinsics["main"], None, entry))
    t.start()
    t.join()
