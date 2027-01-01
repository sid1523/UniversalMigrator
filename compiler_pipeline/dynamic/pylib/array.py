"""The array module, over a list and struct."""
import struct
import sys
from _umig import trap

typecodes = "bBuwhHiIlLqQfd"
_LONG = {} if sys.platform == "win32" else {"l": "q", "L": "Q"}   # a long of C has 32 bits on Windows, and 64 elsewhere


class array:
    def __init__(self, typecode, initializer=()):
        if typecode not in "bBhHiIlLqQfd":
            raise ValueError("bad typecode (must be b, B, u, w, h, H, i, I, l, L, q, Q, f or d)")
        self.typecode = typecode
        self.itemsize = struct.calcsize("=" + _LONG.get(typecode, typecode))
        self._a = []
        if isinstance(initializer, (bytes, bytearray)):
            self.frombytes(initializer)
        else:
            self.extend(initializer)

    def _check(self, x):
        t = self.typecode
        if t in "fd":
            if isinstance(x, str):
                raise TypeError("must be real number, not str")
            return struct.unpack("=" + t, struct.pack("=" + t, x))[0]
        if isinstance(x, float):
            raise TypeError("'float' object cannot be interpreted as an integer")
        if isinstance(x, str):
            raise TypeError("'str' object cannot be interpreted as an integer")
        bits = 8 * self.itemsize
        lo, hi = (0, 2 ** bits - 1) if t.isupper() else (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1)
        if x < lo or x > hi:
            name = {"b": "signed char", "B": "unsigned byte integer", "h": "signed short integer", "H": "unsigned short"}.get(t)
            if name is None:
                if t == "i" and _LONG and -(2 ** 63) <= x < 2 ** 63:
                    raise OverflowError(f"signed integer is {'less than minimum' if x < lo else 'greater than maximum'}")
                raise OverflowError("Python int too large to convert to C long" if t in "il" else "int too big to convert")
            raise OverflowError(f"{name} is {'less than minimum' if x < lo else 'greater than maximum'}")
        return int(x)

    def _new(self, items):
        r = array(self.typecode)
        r._a = items
        return r

    def _same(self, other):
        if not isinstance(other, array):
            raise TypeError(f'can only append array (not "{type(other).__name__}") to array')
        if other.typecode != self.typecode:
            raise TypeError("bad argument type for built-in operation")

    def append(self, x):
        self._a.append(self._check(x))

    def extend(self, items):
        for x in items:
            self._a.append(self._check(x))

    def fromlist(self, items):
        self._a += [self._check(x) for x in items]

    def insert(self, i, x):
        self._a.insert(i, self._check(x))

    def pop(self, i=-1):
        if not self._a:
            raise IndexError("pop from empty array")
        return self._a.pop(i)

    def remove(self, x):
        if x not in self._a:
            raise ValueError("array.remove(x): x not in array")
        self._a.remove(x)

    def index(self, x):
        if x not in self._a:
            raise ValueError("array.index(x): x not in array")
        return self._a.index(x)

    def count(self, x):
        return self._a.count(x)

    def reverse(self):
        self._a.reverse()

    def tolist(self):
        return list(self._a)

    def tobytes(self):
        return struct.pack(f"={len(self._a)}{_LONG.get(self.typecode, self.typecode)}", *self._a)

    def frombytes(self, data):
        if len(data) % self.itemsize:
            raise ValueError("bytes length not a multiple of item size")
        self._a += struct.unpack(f"={len(data) // self.itemsize}{_LONG.get(self.typecode, self.typecode)}", bytes(data))

    def byteswap(self):
        self._a = list(struct.unpack(f">{len(self._a)}{_LONG.get(self.typecode, self.typecode)}", struct.pack(f"<{len(self._a)}{_LONG.get(self.typecode, self.typecode)}", *self._a)))

    def buffer_info(self):
        trap("the address of an array")

    def __len__(self):
        return len(self._a)

    def __iter__(self):
        return iter(self._a)

    def __contains__(self, x):
        return x in self._a

    def __getitem__(self, i):
        if isinstance(i, slice):
            return self._new(self._a[i])
        if not -len(self._a) <= i < len(self._a):
            raise IndexError("array index out of range")
        return self._a[i]

    def __setitem__(self, i, x):
        if isinstance(i, slice):
            self._same(x)
            self._a[i] = x._a
            return
        if not -len(self._a) <= i < len(self._a):
            raise IndexError("array assignment index out of range")
        self._a[i] = self._check(x)

    def __delitem__(self, i):
        del self._a[i]

    def __add__(self, other):
        self._same(other)
        return self._new(self._a + other._a)

    def __iadd__(self, other):
        self._same(other)
        self._a += other._a
        return self

    def __mul__(self, n):
        return self._new(self._a * n)

    def __eq__(self, other):
        return self._a == other._a if isinstance(other, array) else NotImplemented

    def __lt__(self, other):
        return self._a < other._a if isinstance(other, array) else NotImplemented

    def __repr__(self):
        return f"array('{self.typecode}', {self._a})" if self._a else f"array('{self.typecode}')"


ArrayType = array
