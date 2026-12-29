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
}
IGNORED_IMPORTS = {"typing", "__future__", "dataclasses", "enum", "abc", "collections", "collections.abc", "functools", "itertools", "heapq", "bisect", "sys", "math", "string", "operator"}

EXCEPTIONS: dict[str, str] = {
    "BaseException": "", "Exception": "BaseException", "SystemExit": "BaseException", "KeyboardInterrupt": "BaseException",
    "ArithmeticError": "Exception", "ZeroDivisionError": "ArithmeticError", "OverflowError": "ArithmeticError",
    "LookupError": "Exception", "IndexError": "LookupError", "KeyError": "LookupError", "ValueError": "Exception",
    "UnicodeError": "ValueError", "TypeError": "Exception", "AttributeError": "Exception", "RuntimeError": "Exception",
    "NotImplementedError": "RuntimeError", "RecursionError": "RuntimeError", "AssertionError": "Exception",
    "StopIteration": "Exception", "NameError": "Exception", "UnboundLocalError": "NameError", "OSError": "Exception",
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
'''
RENAMED = {"bisect": {"bisect": "bisect_right", "insort_right": "insort"}}
del _STR
