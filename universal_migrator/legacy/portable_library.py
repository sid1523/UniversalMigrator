"""Portable standard-library algorithms, compiled through the normal typed IR.

The public surface is deliberately bounded: Unicode scalar strings, signed i64,
integer lists, explicit POSIX paths, and Boolean full-match regex predicates.
No target runtime imports the source language or executes its source code.
"""
from universal_migrator.legacy.frontend import Unsupported

MODULE = '_um_stdlib'
MODULES = frozenset(('math', 'posixpath', 'calendar', 'json', 're', 'csv', 'bisect', 'builtins'))
# (source module, member): (argument types, result, internal implementation)
SIGNATURES = {
    ('builtins', 'sum'): {('list',): ('int', 'sum_ints'), ('list', 'int'): ('int', 'sum_ints_from')},
    ('builtins', 'min'): {('list',): ('int', 'min_ints')},
    ('builtins', 'max'): {('list',): ('int', 'max_ints')},
    ('builtins', 'any'): {('list',): ('bool', 'any_ints')},
    ('builtins', 'all'): {('list',): ('bool', 'all_ints')},
    ('math', 'gcd'): {('int', 'int'): ('int', 'gcd2'), ('int',): ('int', 'gcd1'), (): ('int', 'gcd0')},
    ('math', 'lcm'): {('int', 'int'): ('int', 'lcm2'), ('int',): ('int', 'gcd1'), (): ('int', 'lcm0')},
    ('math', 'isqrt'): {('int',): ('int', 'isqrt1')},
    ('math', 'prod'): {('list',): ('int', 'prod_ints')},
    ('calendar', 'isleap'): {('int',): ('bool', 'isleap')},
    ('calendar', 'leapdays'): {('int', 'int'): ('int', 'leapdays')},
    ('calendar', 'weekday'): {('int','int','int'): ('int','weekday')},
    ('posixpath', 'basename'): {('str',): ('str', 'basename')},
    ('posixpath', 'dirname'): {('str',): ('str', 'dirname')},
    ('posixpath', 'isabs'): {('str',): ('bool', 'isabs')},
    ('posixpath', 'normpath'): {('str',): ('str', 'normpath')},
    ('posixpath', 'join'): {('str', 'str'): ('str', 'join2'), ('str',): ('str', 'identity')},
    ('json', 'dumps'): {('int',): ('str', 'dump_int'), ('bool',): ('str', 'dump_bool'),
                        ('str',): ('str', 'dump_string'), ('list',): ('str', 'dump_list')},
    ('re', 'escape'): {('str',): ('str', 're_escape')},
}

# Algorithms written in the existing portable language. No generated source is
# reparsed from the original user program. Explicit helper names are private to
# a distinct linked module. Keep loops in the checked-i64 domain.
SOURCE = r'''
def upper_text(text: str, keys: str, values: str) -> str:
    result = ""
    for i in range(len(text)):
        char = text[i]
        offset = keys.find(char)
        if offset < 0:
            result = result + char
        else:
            result = result + values[offset * 3:offset * 3 + 3].rstrip(" ")
    return result

def trim_space(char: str) -> bool:
    code = ord(char)
    return (code >= 9 and code <= 13) or (code >= 28 and code <= 32) or code == 133 or code == 160 or code == 5760 or (code >= 8192 and code <= 8202) or code == 8232 or code == 8233 or code == 8239 or code == 8287 or code == 12288

def trim_match(text: str, chars: str, whitespace: bool) -> bool:
    return trim_space(text) if whitespace else chars.find(text) >= 0

def trim_text(text: str, chars: str, whitespace: bool, left: bool, right: bool) -> str:
    lo = 0
    hi = len(text)
    if left:
        while lo < hi and trim_match(text[lo], chars, whitespace):
            lo = lo + 1
    if right:
        while hi > lo and trim_match(text[hi - 1], chars, whitespace):
            hi = hi - 1
    return text[lo:hi]

def concat_ints(left: list[int], right: list[int]) -> list[int]:
    first = len(left)
    second = len(right)
    dest = _portable_zeros(first + second)
    for index in range(first):
        dest[index] = left[index]
    for index in range(second):
        dest[first + index] = right[index]
    return dest

def repeat_ints(items: list[int], count: int) -> list[int]:
    if count <= 0 or len(items) == 0:
        return []
    size = len(items)
    copied = _portable_zeros(size * count)
    for index in range(len(copied)):
        copied[index] = items[index % size]
    return copied

def repeat_ints_left(count: int, items: list[int]) -> list[int]:
    return repeat_ints(items, count)

def contains_int(needle: int, items: list[int]) -> bool:
    for index in range(len(items)):
        if items[index] == needle:
            return True
    return False

def contains_text(needle: str, text: str) -> bool:
    return text.find(needle) >= 0

def sum_ints(items: list[int]) -> int:
    return sum_ints_from(items, 0)

def sum_ints_from(items: list[int], start: int) -> int:
    result = start
    for index in range(len(items)):
        result = result + items[index]
    return result

def prod_ints(items: list[int]) -> int:
    # With integer inputs, a zero makes the exact result fit even when the
    # preceding nonzero factors would overflow checked arithmetic.
    for index in range(len(items)):
        if items[index] == 0:
            return 0
    result = 1
    for index in range(len(items)):
        result = result * items[index]
    return result

def min_ints(items: list[int]) -> int:
    result = items[0]
    for index in range(1, len(items)):
        if items[index] < result:
            result = items[index]
    return result

def max_ints(items: list[int]) -> int:
    result = items[0]
    for index in range(1, len(items)):
        if items[index] > result:
            result = items[index]
    return result

def any_ints(items: list[int]) -> bool:
    for index in range(len(items)):
        if items[index] != 0:
            return True
    return False

def all_ints(items: list[int]) -> bool:
    for index in range(len(items)):
        if items[index] == 0:
            return False
    return True

def identity(s: str) -> str:
    return s

def gcd0() -> int:
    return 0

def lcm0() -> int:
    return 1

def gcd1(a: int) -> int:
    return -a if a < 0 else a

def gcd_neg(a: int, b: int) -> int:
    x = -a if a > 0 else a
    y = -b if b > 0 else b
    while y != 0:
        r = x % y
        x = y
        y = r
    return x

def gcd2(a: int, b: int) -> int:
    return -gcd_neg(a, b)

def lcm2(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    g = gcd_neg(a, b)
    # Negative gcd avoids overflow for MIN_I64. If the quotient itself
    # overflows, the positive result cannot fit in the portable domain.
    q = a // g
    v = q * b
    return -v if v < 0 else v

def isqrt1(a: int) -> int:
    a = _portable_nonnegative(a)
    lo = 0
    hi = 3037000500
    while lo + 1 < hi:
        mid = lo + (hi - lo) // 2
        if mid <= a // mid:
            lo = mid
        else:
            hi = mid
    return lo

def isleap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)

def leap_before(y: int) -> int:
    # floor((y-1)/d) without subtracting 1 from MIN_I64.
    a = y // 4 - (1 if y % 4 == 0 else 0)
    b = y // 100 - (1 if y % 100 == 0 else 0)
    c = y // 400 - (1 if y % 400 == 0 else 0)
    return a - b + c

def leapdays(a: int, b: int) -> int:
    return leap_before(b) - leap_before(a)

def weekday(y: int, m: int, d: int) -> int:
    # Python calendar uses a proleptic Gregorian calendar with Monday=0.
    y = y % 400 + 2000
    if m < 1 or m > 12:
        return _portable_nonnegative(-1)
    lengths = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    n = lengths[m - 1]
    if m == 2 and isleap(y):
        n = 29
    if d < 1 or d > n:
        return _portable_nonnegative(-1)
    days = 365 * (y - 1) + leap_before(y) + d - 1
    i = 1
    while i < m:
        days = days + lengths[i - 1]
        if i == 2 and isleap(y):
            days = days + 1
        i = i + 1
    return days % 7

def isabs(s: str) -> bool:
    return s.startswith("/")

def basename(s: str) -> str:
    return s[s.rfind("/") + 1:]

def dirname(s: str) -> str:
    head = s[:s.rfind("/") + 1]
    end = len(head)
    while end > 0 and head[end - 1] == "/":
        end = end - 1
    return head[:end] if end > 0 else head

def join2(a: str, b: str) -> str:
    if b.startswith("/") or a == "":
        return b
    if a.endswith("/"):
        return a + b
    return a + "/" + b

def normpath(s: str) -> str:
    root = ""
    if s.startswith("/"):
        root = "//" if s.startswith("//") and not s.startswith("///") else "/"
    out = ""
    i = 0
    n = len(s)
    while i < n:
        j = i
        while j < n and s[j] != "/":
            j = j + 1
        part = s[i:j]
        i = j + 1
        if part == "" or part == ".":
            continue
        if part == "..":
            if out != "" and basename(out) != "..":
                out = dirname(out)
                continue
            if root != "":
                continue
        out = join2(out, part)
    if root == "" and out == "":
        return "."
    return root + out

def dump_int(v: int) -> str:
    return f"{v}"

def dump_bool(v: bool) -> str:
    return "true" if v else "false"

def hex4(v: int) -> str:
    digits = "0123456789abcdef"
    return digits[v // 4096 % 16] + digits[v // 256 % 16] + digits[v // 16 % 16] + digits[v % 16]

def dump_string(s: str) -> str:
    out = '"'
    i = 0
    while i < len(s):
        c = s[i]
        n = ord(c)
        if c == '"' or c == "\\":
            out = out + "\\" + c
        elif n == 8:
            out = out + "\\b"
        elif n == 9:
            out = out + "\\t"
        elif n == 10:
            out = out + "\\n"
        elif n == 12:
            out = out + "\\f"
        elif n == 13:
            out = out + "\\r"
        elif n < 32 or n >= 127:
            if n > 65535:
                n = n - 65536
                out = out + "\\u" + hex4(55296 + n // 1024) + "\\u" + hex4(56320 + n % 1024)
            else:
                out = out + "\\u" + hex4(n)
        else:
            out = out + c
        i = i + 1
    return out + '"'

def dump_list(a: list[int]) -> str:
    out = "["
    i = 0
    while i < len(a):
        if i != 0:
            out = out + ", "
        out = out + dump_int(a[i])
        i = i + 1
    return out + "]"

def csv_row(a: list[int]) -> str:
    out = ""
    i = 0
    while i < len(a):
        if i != 0:
            out = out + ","
        out = out + dump_int(a[i])
        i = i + 1
    return out + "\r\n"

def re_escape(s: str) -> str:
    specials = "()[]{}?*+-|^$\\.&~# \t\n\r\v\f"
    out = ""
    i = 0
    while i < len(s):
        c = s[i]
        if specials.find(c) >= 0:
            out = out + "\\"
        out = out + c
        i = i + 1
    return out

def regex_match(s: str, alphabet: str, classes: list[int], transitions: list[int], accepting: list[int], width: int) -> bool:
    state = 0
    i = 0
    while i < len(s):
        symbol = alphabet.find(s[i]) + 1
        state = transitions[state * width + classes[symbol]]
        if state < 0:
            return False
        i = i + 1
    return accepting[state] == 1
'''


def resolve(module, member, types):
    spec = SIGNATURES.get((module, member), {}).get(types)
    if spec is None:
        raise Unsupported(f'unsupported portable library signature: {module}.{member}{types}')
    return spec

# Dynamic parsing uses explicit result types and the same checked portable IR.
# Malformed/out-of-domain input terminates; exception class equivalence is not promised.
SOURCE += r'''
def json_ws(c: str) -> bool:
    return " \t\r\n".find(c) >= 0

def json_trim(s: str) -> str:
    a = 0
    b = len(s)
    while a < b and json_ws(s[a]):
        a = a + 1
    while b > a and json_ws(s[b - 1]):
        b = b - 1
    return s[a:b]

def load_int(s: str) -> int:
    s = json_trim(s)
    i = 1 if s.startswith("-") else 0
    if i >= len(s):
        return _portable_nonnegative(-1)
    if s[i] == "0" and len(s) != i + 1:
        return _portable_nonnegative(-1)
    while i < len(s):
        if "0123456789".find(s[i]) < 0:
            return _portable_nonnegative(-1)
        i = i + 1
    return int(s)

def load_bool(s: str) -> bool:
    s = json_trim(s)
    if s == "true":
        return True
    if s == "false":
        return False
    return _portable_nonnegative(-1) == 0

def load_list(s: str) -> list[int]:
    s = json_trim(s)
    if not s.startswith("[") or not s.endswith("]"):
        return _portable_zeros(_portable_nonnegative(-1))
    inner = json_trim(s[1:-1])
    if inner == "":
        return []
    n = inner.count(",") + 1
    out = _portable_zeros(n)
    start = 0
    i = 0
    while i < n:
        end = len(inner)
        tail = inner[start:]
        pos = tail.find(",")
        if pos >= 0:
            end = start + pos
        out[i] = load_int(inner[start:end])
        start = end + 1
        i = i + 1
    return out

def json_hex(s: str) -> int:
    if len(s) != 4:
        return _portable_nonnegative(-1)
    i = 0
    value = 0
    while i < 4:
        d = "0123456789abcdef".find(s[i])
        if d < 0:
            d = "0123456789ABCDEF".find(s[i])
        value = value * 16 + _portable_nonnegative(d)
        i = i + 1
    return value

def load_str(s: str) -> str:
    s = json_trim(s)
    n = len(s)
    if n < 2 or not s.startswith('"') or not s.endswith('"'):
        return _portable_chr(_portable_nonnegative(-1))
    i = 1
    out = ""
    while i < n - 1:
        c = s[i]
        i = i + 1
        if c == '"' or ord(c) < 32:
            return _portable_chr(_portable_nonnegative(-1))
        if c == "\\":
            if i >= n - 1:
                return _portable_chr(_portable_nonnegative(-1))
            esc = s[i]
            i = i + 1
            if esc == "u":
                if i + 4 > n - 1:
                    return _portable_chr(_portable_nonnegative(-1))
                value = json_hex(s[i:i+4])
                i = i + 4
                if value >= 55296 and value <= 56319:
                    if i + 6 > n - 1 or s[i:i+2] != "\\u":
                        return _portable_chr(_portable_nonnegative(-1))
                    low = json_hex(s[i+2:i+6])
                    if low < 56320 or low > 57343:
                        return _portable_chr(_portable_nonnegative(-1))
                    value = 65536 + (value - 55296) * 1024 + low - 56320
                    i = i + 6
                c = _portable_chr(value)
            elif esc == '"' or esc == "\\" or esc == "/":
                c = esc
            elif esc == "b":
                c = "\b"
            elif esc == "f":
                c = "\f"
            elif esc == "n":
                c = "\n"
            elif esc == "r":
                c = "\r"
            elif esc == "t":
                c = "\t"
            else:
                return _portable_chr(_portable_nonnegative(-1))
        out = out + c
    return out
'''

# Binary searches share one implementation and preserve left/right duplicate
# insertion semantics. Bounds are checked against the portable list domain.
for _name,_right in (('bisect_left',False),('bisect_right',True),('bisect',True)):
    _prefix='bisect_r' if _right else 'bisect_l'
    SIGNATURES[('bisect',_name)]={('list','int'):('int',_prefix+'2'),('list','int','int'):('int',_prefix+'3'),('list','int','int','int'):('int',_prefix+'4')}
SOURCE += r'''
def bisect_core(a: list[int], x: int, lo: int, hi: int, right: bool) -> int:
    lo = _portable_nonnegative(lo)
    if hi < 0 or hi > len(a):
        return _portable_nonnegative(-1)
    while lo < hi:
        m = lo + (hi - lo) // 2
        if a[m] < x or (right and a[m] == x):
            lo = m + 1
        else:
            hi = m
    return lo

def bisect_l2(a: list[int], x: int) -> int:
    return bisect_core(a,x,0,len(a),False)

def bisect_l3(a: list[int], x: int, lo: int) -> int:
    return bisect_core(a,x,lo,len(a),False)

def bisect_l4(a: list[int], x: int, lo: int, hi: int) -> int:
    return bisect_core(a,x,lo,hi,False)

def bisect_r2(a: list[int], x: int) -> int:
    return bisect_core(a,x,0,len(a),True)

def bisect_r3(a: list[int], x: int, lo: int) -> int:
    return bisect_core(a,x,lo,len(a),True)

def bisect_r4(a: list[int], x: int, lo: int, hi: int) -> int:
    return bisect_core(a,x,lo,hi,True)

def csv_int_read(s: str) -> list[int]:
    # One logical record, default dialect, representable ASCII decimal fields.
    # Reject non-ASCII numeric fields rather than silently changing values.
    if not s.isascii():
        return _portable_zeros(_portable_nonnegative(-1))
    n = len(s)
    if n > 0 and s[n-1] == "\n":
        n = n - 1
    if n > 0 and s[n-1] == "\r":
        n = n - 1
    if n == 0:
        return []
    out = _portable_zeros(s[:n].count(",") + 1)
    i = 0
    used = 0
    more = True
    while more:
        field = ""
        if i < n and s[i] == '"':
            i = i + 1
            closed = False
            while i < n and not closed:
                c = s[i]
                i = i + 1
                if c == '"':
                    if i < n and s[i] == '"':
                        field = field + '"'
                        i = i + 1
                    else:
                        closed = True
                else:
                    field = field + c
            if not closed:
                return _portable_zeros(_portable_nonnegative(-1))
        else:
            start = i
            while i < n and s[i] != ",":
                if s[i] == "\r" or s[i] == "\n":
                    return _portable_zeros(_portable_nonnegative(-1))
                i = i + 1
            field = s[start:i]
        out[used] = int(field)
        used = used + 1
        if i == n:
            more = False
        elif s[i] == ",":
            i = i + 1
        else:
            return _portable_zeros(_portable_nonnegative(-1))
    return out[:used]
'''
