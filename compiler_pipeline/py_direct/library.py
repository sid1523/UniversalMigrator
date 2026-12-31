"""Signatures of the built-in methods and library functions this route knows.

``E`` is the element type, ``K`` and ``V`` those of a dict, ``S`` the receiver's own type. ``?`` marks an argument
that may be left out. Every entry is a function of the same name in each target's runtime, e.g. ``str_split``.
"""
from __future__ import annotations

_STR = """
upper lower strip? title capitalize swapcase casefold : str
isdigit isalpha isalnum isspace isupper islower isdecimal isnumeric isidentifier : bool
"""

METHODS: dict[str, dict[str, tuple[str, str]]] = {
    "str": {
        **{m: ("", "str") for m in "upper lower title capitalize swapcase casefold".split()},
        **{m: ("", "bool") for m in "isdigit isalpha isalnum isspace isupper islower isdecimal isnumeric".split()},
        **{m: ("str?", "str") for m in ("strip", "lstrip", "rstrip")},
        "split": ("str? int?", "list[str]"), "rsplit": ("str? int?", "list[str]"), "splitlines": ("", "list[str]"),
        "join": ("iter[str]", "str"), "replace": ("str str int?", "str"), "zfill": ("int", "str"),
        **{m: ("str int? int?", "int") for m in ("find", "rfind", "index", "rindex", "count")},
        "startswith": ("str int?", "bool"), "endswith": ("str", "bool"),
        **{m: ("int str?", "str") for m in ("center", "ljust", "rjust")},
        "partition": ("str", "tuple[str,str,str]"), "rpartition": ("str", "tuple[str,str,str]"),
        "removeprefix": ("str", "str"), "removesuffix": ("str", "str"), "encode": ("str?", "bytes"),
        "expandtabs": ("int?", "str"),
    },
    "bytes": {"decode": ("str?", "str"), "hex": ("", "str")},
    "list": {
        "append": ("E", "none"), "extend": ("iter[E]", "none"), "insert": ("int E", "none"), "pop": ("int?", "E"),
        "remove": ("E", "none"), "clear": ("", "none"), "index": ("E int? int?", "int"), "count": ("E", "int"),
        "reverse": ("", "none"), "copy": ("", "S"),
    },
    "deque": {
        "append": ("E", "none"), "appendleft": ("E", "none"), "pop": ("", "E"), "popleft": ("", "E"),
        "extend": ("iter[E]", "none"), "extendleft": ("iter[E]", "none"), "clear": ("", "none"),
        "rotate": ("int?", "none"), "reverse": ("", "none"), "count": ("E", "int"), "copy": ("", "S"),
    },
    "set": {
        "add": ("E", "none"), "discard": ("E", "none"), "remove": ("E", "none"), "clear": ("", "none"), "copy": ("", "S"),
        "update": ("iter[E]", "none"), "union": ("iter[E]", "S"), "intersection": ("iter[E]", "S"),
        "difference": ("iter[E]", "S"), "issubset": ("S", "bool"), "issuperset": ("S", "bool"), "isdisjoint": ("S", "bool"),
    },
    "dict": {
        "keys": ("", "iter[K]"), "values": ("", "iter[V]"), "items": ("", "iter[tuple[K,V]]"), "clear": ("", "none"),
        "copy": ("", "S"), "setdefault": ("K V", "V"), "popitem": ("", "tuple[K,V]"), "update": ("S", "none"),
    },
    "int": {"bit_length": ("", "int"), "bit_count": ("", "int")},
    "float": {"is_integer": ("", "bool")},
    "bytearray": {"append": ("int", "none"), "extend": ("iter[int]", "none"), "clear": ("", "none"), "pop": ("int?", "int"), "reverse": ("", "none")},
    "vtuple": {"index": ("E", "int"), "count": ("E", "int")},
    "pattern": {
        "match": ("str", "opt[match]"),
        "search": ("str", "opt[match]"),
        "fullmatch": ("str", "opt[match]"),
        "findall": ("str", "list[str]"),
        "sub": ("str str int?", "str"),
        "split": ("str int?", "list[str]"),
    },
    "match": {
        "groups": ("str?", "vtuple[str]"),
        "groupdict": ("str?", "dict[str,str]"),
        "start": ("int?", "int"),
        "end": ("int?", "int"),
        "span": ("int?", "tuple[int,int]"),
    },
    "iter": {},
}

MODULES: dict[str, dict[str, tuple[str, str]]] = {
    "math": {
        **{m: ("float", "float") for m in
           "sqrt exp log2 log10 log1p expm1 sin cos tan asin acos atan sinh cosh tanh degrees radians fabs".split()},
        "log": ("float float?", "float"), "pow": ("float float", "float"), "atan2": ("float float", "float"),
        "hypot": ("float float", "float"), "fmod": ("float float", "float"), "copysign": ("float float", "float"),
        "floor": ("float", "int"), "ceil": ("float", "int"), "trunc": ("float", "int"), "isqrt": ("int", "int"),
        "gcd": ("int int", "int"), "lcm": ("int int", "int"), "factorial": ("int", "int"), "comb": ("int int", "int"),
        "perm": ("int int", "int"), "isnan": ("float", "bool"), "isinf": ("float", "bool"), "isfinite": ("float", "bool"),
        "isclose": ("float float", "bool"),
    },
}
CONSTANTS: dict[str, dict[str, object]] = {
    "math": {"pi": 3.141592653589793, "e": 2.718281828459045, "tau": 6.283185307179586, "inf": float("inf"), "nan": float("nan")},
    "sys": {"maxsize": 9223372036854775807},
    "string": {
        "ascii_lowercase": "abcdefghijklmnopqrstuvwxyz", "ascii_uppercase": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "ascii_letters": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ", "digits": "0123456789",
        "hexdigits": "0123456789abcdefABCDEF", "octdigits": "01234567",
        "punctuation": "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~", "whitespace": " \t\n\r\x0b\x0c",
    },
    "re": {
        "IGNORECASE": 2, "I": 2,
        "MULTILINE": 8, "M": 8,
        "DOTALL": 16, "S": 16,
        "VERBOSE": 64, "X": 64,
        "ASCII": 256, "A": 256,
        "NOFLAG": 0,
    },
}
from .re_pathlib_prelude import RE_PATHLIB_PRELUDE

IGNORED_IMPORTS = {"typing", "__future__", "dataclasses", "enum", "abc", "collections", "collections.abc", "functools", "itertools", "heapq", "bisect", "sys", "math", "string", "operator", "base64", "hashlib", "json", "re", "pathlib"}

EXCEPTIONS: dict[str, str] = {
    "BaseException": "", "Exception": "BaseException", "SystemExit": "BaseException", "KeyboardInterrupt": "BaseException",
    "ArithmeticError": "Exception", "ZeroDivisionError": "ArithmeticError", "OverflowError": "ArithmeticError",
    "LookupError": "Exception", "IndexError": "LookupError", "KeyError": "LookupError", "ValueError": "Exception",
    "UnicodeError": "ValueError", "TypeError": "Exception", "AttributeError": "Exception", "RuntimeError": "Exception",
    "NotImplementedError": "RuntimeError", "RecursionError": "RuntimeError", "AssertionError": "Exception",
    "StopIteration": "Exception", "NameError": "Exception", "UnboundLocalError": "NameError", "OSError": "Exception",
    "SyntaxError": "Exception",
}

# Library functions written in Python. They go through the same pipeline as the program and only when it uses them.
PRELUDE = '''
def _py_heapq_heappush(heap, item):
    heap.append(item)
    pos = len(heap) - 1
    while pos > 0:
        parent = (pos - 1) >> 1
        if not item < heap[parent]:
            break
        heap[pos] = heap[parent]
        pos = parent
    heap[pos] = item

def _py_heapq__siftup(heap, pos):
    end = len(heap)
    start = pos
    item = heap[pos]
    child = 2 * pos + 1
    while child < end:
        right = child + 1
        if right < end and not heap[child] < heap[right]:
            child = right
        heap[pos] = heap[child]
        pos = child
        child = 2 * pos + 1
    while pos > start:
        parent = (pos - 1) >> 1
        if not item < heap[parent]:
            break
        heap[pos] = heap[parent]
        pos = parent
    heap[pos] = item

def _py_heapq_heappop(heap):
    last = heap.pop()
    if len(heap) == 0:
        return last
    top = heap[0]
    heap[0] = last
    _py_heapq__siftup(heap, 0)
    return top

def _py_heapq_heapify(heap):
    for i in range(len(heap) // 2 - 1, -1, -1):
        _py_heapq__siftup(heap, i)

def _py_heapq_heapreplace(heap, item):
    top = heap[0]
    heap[0] = item
    _py_heapq__siftup(heap, 0)
    return top

def _py_heapq_heappushpop(heap, item):
    if len(heap) > 0 and heap[0] < item:
        top = heap[0]
        heap[0] = item
        _py_heapq__siftup(heap, 0)
        return top
    return item

def _py_heapq_nlargest(n, items):
    return sorted(items, reverse=True)[:max(n, 0)]

def _py_heapq_nsmallest(n, items):
    return sorted(items)[:max(n, 0)]

def _py_int_bit_length(n):
    n = abs(n)
    count = 0
    while n > 0:
        n >>= 1
        count += 1
    return count

def _py_int_bit_count(n):
    n = abs(n)
    count = 0
    while n > 0:
        count += n & 1
        n >>= 1
    return count

def _py_math_prod(items):
    total = 1
    for item in items:
        total = total * item
    return total

def _py_bisect_bisect_right(a, x):
    lo = 0
    hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if x < a[mid]:
            hi = mid
        else:
            lo = mid + 1
    return lo

def _py_bisect_bisect_left(a, x):
    lo = 0
    hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo

def _py_bisect_insort(a, x):
    a.insert(_py_bisect_bisect_right(a, x), x)

def _py_functools_reduce(f, items, start):
    total = start
    for item in items:
        total = f(total, item)
    return total

def _py_functools_reduce1(f, items):
    values = list(items)
    if not values:
        raise TypeError("reduce() of empty iterable with no initial value")
    total = values[0]
    for i in range(1, len(values)):
        total = f(total, values[i])
    return total

def _py_itertools_permutations(items):
    return _py_itertools_permutations2(items, len(list(items)))

def _py_itertools_permutations2(items, r):
    pool = list(items)
    n = len(pool)
    out = []
    if r > n:
        return out
    indices = list(range(n))
    cycles = list(range(n, n - r, -1))
    out.append(tuple([pool[i] for i in indices[:r]]))
    while n:
        done = True
        for i in range(r - 1, -1, -1):
            cycles[i] -= 1
            if cycles[i] == 0:
                moved = indices[i]
                for k in range(i, n - 1):
                    indices[k] = indices[k + 1]
                indices[n - 1] = moved
                cycles[i] = n - i
            else:
                j = n - cycles[i]
                kept = indices[i]
                indices[i] = indices[j]
                indices[j] = kept
                out.append(tuple([pool[k] for k in indices[:r]]))
                done = False
                break
        if done:
            break
    return out

def _py_itertools_combinations(items, r):
    pool = list(items)
    n = len(pool)
    out = []
    if r > n:
        return out
    indices = list(range(r))
    out.append(tuple([pool[i] for i in indices]))
    while True:
        i = r - 1
        while i >= 0 and indices[i] == i + n - r:
            i -= 1
        if i < 0:
            return out
        indices[i] += 1
        for j in range(i + 1, r):
            indices[j] = indices[j - 1] + 1
        out.append(tuple([pool[k] for k in indices]))

def _py_itertools_combinations_with_replacement(items, r):
    pool = list(items)
    n = len(pool)
    out = []
    if n == 0 and r > 0:
        return out
    indices = [0] * r
    out.append(tuple([pool[i] for i in indices]))
    while True:
        i = r - 1
        while i >= 0 and indices[i] == n - 1:
            i -= 1
        if i < 0:
            return out
        value = indices[i] + 1
        for j in range(i, r):
            indices[j] = value
        out.append(tuple([pool[k] for k in indices]))

def _py_itertools_product(a, b):
    left = list(a)
    right = list(b)
    return [(x, y) for x in left for y in right]

def _py_itertools_product_repeat(items, repeat):
    pool = list(items)
    rows = [[x for x in pool[:0]]]
    for _ in range(repeat):
        rows = [row + [x] for row in rows for x in pool]
    return [tuple(row) for row in rows]

def _py_itertools_accumulate(items):
    out = []
    values = list(items)
    if not values:
        return out
    total = values[0]
    out.append(total)
    for i in range(1, len(values)):
        total = total + values[i]
        out.append(total)
    return out

def _py_itertools_chain(a, b):
    out = list(a)
    out.extend(b)
    return out

def _py_itertools_chain_from_iterable(rows):
    return [x for row in rows for x in row]

def _py_itertools_pairwise(items):
    values = list(items)
    return [(values[i], values[i + 1]) for i in range(len(values) - 1)]

def _py_b64_encode_alpha(data, alpha):
    raw = list(data)
    out = []
    n = len(raw)
    i = 0
    while i < n:
        b0 = raw[i]
        b1 = raw[i + 1] if i + 1 < n else 0
        b2 = raw[i + 2] if i + 2 < n else 0
        out.append(ord(alpha[(b0 >> 2) & 63]))
        out.append(ord(alpha[((b0 & 3) << 4) | ((b1 >> 4) & 15)]))
        if i + 1 < n:
            out.append(ord(alpha[((b1 & 15) << 2) | ((b2 >> 6) & 3)]))
        else:
            out.append(61)
        if i + 2 < n:
            out.append(ord(alpha[b2 & 63]))
        else:
            out.append(61)
        i += 3
    return bytes(out)

def _py_base64_b64encode(data):
    return _py_b64_encode_alpha(data, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")

def _py_base64_urlsafe_b64encode(data):
    return _py_b64_encode_alpha(data, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

def _py_b64_decode_alpha(data, alpha):
    raw = [b for b in data if b != 10 and b != 13 and b != 32 and b != 9]
    n = len(raw)
    if n % 4 != 0:
        raise ValueError("Invalid base64-encoded string")
    vals = []
    for b in raw:
        if b == 61:
            vals.append(-1)
        else:
            idx = alpha.find(chr(b))
            if idx < 0:
                raise ValueError("Invalid base64 character")
            vals.append(idx)
    out = []
    i = 0
    while i < n:
        v0 = vals[i]
        v1 = vals[i + 1]
        v2 = vals[i + 2]
        v3 = vals[i + 3]
        if v0 < 0 or v1 < 0:
            raise ValueError("Invalid base64 padding")
        out.append(((v0 << 2) | (v1 >> 4)) & 255)
        if v2 >= 0:
            out.append((((v1 & 15) << 4) | (v2 >> 2)) & 255)
            if v3 >= 0:
                out.append((((v2 & 3) << 6) | v3) & 255)
        elif v3 >= 0:
            raise ValueError("Invalid base64 padding")
        i += 4
    return bytes(out)

def _py_base64_b64decode(data):
    return _py_b64_decode_alpha(data, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")

def _py_base64_urlsafe_b64decode(data):
    return _py_b64_decode_alpha(data, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

def _py_rotr32(x, n):
    x = x & 0xffffffff
    return ((x >> n) | (x << (32 - n))) & 0xffffffff

def _py_rotl32(x, n):
    x = x & 0xffffffff
    return ((x << n) | (x >> (32 - n))) & 0xffffffff

def _py_hashlib_sha256_digest(data):
    k = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ]
    msg = list(data)
    bit_len = len(msg) * 8
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    for shift in range(56, -1, -8):
        msg.append((bit_len >> shift) & 0xff)
    h0 = 0x6a09e667
    h1 = 0xbb67ae85
    h2 = 0x3c6ef372
    h3 = 0xa54ff53a
    h4 = 0x510e527f
    h5 = 0x9b05688c
    h6 = 0x1f83d9ab
    h7 = 0x5be0cd19
    pos = 0
    while pos < len(msg):
        w = [0] * 64
        for i in range(16):
            j = pos + i * 4
            w[i] = ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) & 0xffffffff
        for i in range(16, 64):
            s0 = _py_rotr32(w[i - 15], 7) ^ _py_rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3)
            s1 = _py_rotr32(w[i - 2], 17) ^ _py_rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10)
            w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xffffffff
        a = h0
        b = h1
        c = h2
        d = h3
        e = h4
        f = h5
        g = h6
        hh = h7
        for i in range(64):
            s1 = _py_rotr32(e, 6) ^ _py_rotr32(e, 11) ^ _py_rotr32(e, 25)
            ch = (e & f) ^ ((~e & 0xffffffff) & g)
            temp1 = (hh + s1 + ch + k[i] + w[i]) & 0xffffffff
            s0 = _py_rotr32(a, 2) ^ _py_rotr32(a, 13) ^ _py_rotr32(a, 22)
            maj = (a & b) ^ (a & c) ^ (b & c)
            temp2 = (s0 + maj) & 0xffffffff
            hh = g
            g = f
            f = e
            e = (d + temp1) & 0xffffffff
            d = c
            c = b
            b = a
            a = (temp1 + temp2) & 0xffffffff
        h0 = (h0 + a) & 0xffffffff
        h1 = (h1 + b) & 0xffffffff
        h2 = (h2 + c) & 0xffffffff
        h3 = (h3 + d) & 0xffffffff
        h4 = (h4 + e) & 0xffffffff
        h5 = (h5 + f) & 0xffffffff
        h6 = (h6 + g) & 0xffffffff
        h7 = (h7 + hh) & 0xffffffff
        pos += 64
    out = []
    for word in [h0, h1, h2, h3, h4, h5, h6, h7]:
        for shift in range(24, -1, -8):
            out.append((word >> shift) & 0xff)
    return bytes(out)

def _py_hashlib_sha1_digest(data):
    msg = list(data)
    bit_len = len(msg) * 8
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    for shift in range(56, -1, -8):
        msg.append((bit_len >> shift) & 0xff)
    h0 = 0x67452301
    h1 = 0xefcdab89
    h2 = 0x98badcfe
    h3 = 0x10325476
    h4 = 0xc3d2e1f0
    pos = 0
    while pos < len(msg):
        w = [0] * 80
        for i in range(16):
            j = pos + i * 4
            w[i] = ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) & 0xffffffff
        for i in range(16, 80):
            w[i] = _py_rotl32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1)
        a = h0
        b = h1
        c = h2
        d = h3
        e = h4
        for i in range(80):
            if i < 20:
                f = (b & c) | ((~b & 0xffffffff) & d)
                kk = 0x5a827999
            elif i < 40:
                f = b ^ c ^ d
                kk = 0x6ed9eba1
            elif i < 60:
                f = (b & c) | (b & d) | (c & d)
                kk = 0x8f1bbcdc
            else:
                f = b ^ c ^ d
                kk = 0xca62c1d6
            temp = (_py_rotl32(a, 5) + f + e + kk + w[i]) & 0xffffffff
            e = d
            d = c
            c = _py_rotl32(b, 30)
            b = a
            a = temp
        h0 = (h0 + a) & 0xffffffff
        h1 = (h1 + b) & 0xffffffff
        h2 = (h2 + c) & 0xffffffff
        h3 = (h3 + d) & 0xffffffff
        h4 = (h4 + e) & 0xffffffff
        pos += 64
    out = []
    for word in [h0, h1, h2, h3, h4]:
        for shift in range(24, -1, -8):
            out.append((word >> shift) & 0xff)
    return bytes(out)

def _py_hashlib_md5_digest(data):
    s = [
        7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
        5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
        4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
        6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
    ]
    k = [
        0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
        0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
        0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
        0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
        0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
        0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
        0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
        0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
    ]
    msg = list(data)
    bit_len = len(msg) * 8
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    for shift in range(0, 64, 8):
        msg.append((bit_len >> shift) & 0xff)
    a0 = 0x67452301
    b0 = 0xefcdab89
    c0 = 0x98badcfe
    d0 = 0x10325476
    pos = 0
    while pos < len(msg):
        m = [0] * 16
        for i in range(16):
            j = pos + i * 4
            m[i] = (msg[j] | (msg[j + 1] << 8) | (msg[j + 2] << 16) | (msg[j + 3] << 24)) & 0xffffffff
        a = a0
        b = b0
        c = c0
        d = d0
        for i in range(64):
            if i < 16:
                f = (b & c) | ((~b & 0xffffffff) & d)
                g = i
            elif i < 32:
                f = (d & b) | ((~d & 0xffffffff) & c)
                g = (5 * i + 1) % 16
            elif i < 48:
                f = b ^ c ^ d
                g = (3 * i + 5) % 16
            else:
                f = c ^ (b | (~d & 0xffffffff))
                g = (7 * i) % 16
            f = (f + a + k[i] + m[g]) & 0xffffffff
            a = d
            d = c
            c = b
            b = (b + _py_rotl32(f, s[i])) & 0xffffffff
        a0 = (a0 + a) & 0xffffffff
        b0 = (b0 + b) & 0xffffffff
        c0 = (c0 + c) & 0xffffffff
        d0 = (d0 + d) & 0xffffffff
        pos += 64
    out = []
    for word in [a0, b0, c0, d0]:
        for shift in range(0, 32, 8):
            out.append((word >> shift) & 0xff)
    return bytes(out)

def _py_json_escape(text: str) -> str:
    out = ['"']
    for ch in text:
        code = ord(ch)
        if ch == '"':
            out.append('\\\\"')
        elif ch == "\\\\":
            out.append("\\\\\\\\")
        elif code == 8:
            out.append("\\\\b")
        elif code == 12:
            out.append("\\\\f")
        elif code == 10:
            out.append("\\\\n")
        elif code == 13:
            out.append("\\\\r")
        elif code == 9:
            out.append("\\\\t")
        elif code < 32:
            out.append("\\\\u" + hex(code)[2:].zfill(4))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)
''' + RE_PATHLIB_PRELUDE
RENAMED = {"bisect": {"bisect": "bisect_right", "insort_right": "insort"}}
del _STR
