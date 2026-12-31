"""Doc."""
from __future__ import annotations
import sys, os, re, json, math, itertools, functools, collections, asyncio
from collections import defaultdict, Counter, OrderedDict, deque, namedtuple
from dataclasses import dataclass, field, asdict
from enum import Enum, IntEnum, auto, Flag
from abc import ABC, abstractmethod
from contextlib import contextmanager
from typing import Any, Optional, List, NamedTuple, Generic, TypeVar, Protocol
T = TypeVar("T")

class Shape(ABC):
    count = 0
    def __init__(self, name: str):
        self.name = name
        Shape.count += 1
    @abstractmethod
    def area(self) -> float: ...
    @property
    def label(self): return f"{self.name}:{self.area():.2f}"
    @label.setter
    def label(self, v): self.name = v
    @classmethod
    def make(cls, *a, **k): return cls(*a, **k)
    @staticmethod
    def twice(x): return x * 2
    def __repr__(self): return f"<{type(self).__name__} {self.name!r}>"
    def __lt__(self, o): return self.area() < o.area()

class Circle(Shape):
    def __init__(self, r=1.0):
        super().__init__("circle")
        self.r = r
    def area(self): return math.pi * self.r ** 2
class Sq(Shape):
    def __init__(self, s, *, tag=None):
        super().__init__("sq"); self.s = s; self.tag = tag
    def area(self): return self.s * self.s

c = Circle.make(2)
print(c, c.label, Shape.twice(4), Shape.count)
c.label = "round"; print(c.label, sorted([Sq(5), c, Sq(1, tag="x")]))
try: Shape("x")
except TypeError as e: print(e)

@dataclass(order=True)
class P:
    x: int
    y: float = 1.5
    tags: list[str] = field(default_factory=list, compare=False)
@dataclass(frozen=True)
class F:
    a: int = 0
print(P(1), P(1) == P(1, 1.5, ["q"]), P(1) < P(2), asdict(P(3, 2.0, ["z"])), {F(1): 2}[F(1)])
try: F().a = 3
except Exception as e: print(type(e).__name__, e)

class Color(Enum):
    RED = 1; GREEN = "g"; BLUE = auto() if False else 3
    @property
    def low(self): return self.name.lower()
class N(IntEnum):
    A = 1
    B = 2
class Fl(Flag):
    R = auto(); W = auto(); X = auto()
print(Color.RED, repr(Color.GREEN), Color("g"), Color["BLUE"].low, list(Color), N.B + 1, N.A < N.B, f"{N.B}", Fl.R | Fl.X, bool(Fl.R & Fl.W))
try: Color(9)
except ValueError as e: print(e)

def gen(n):
    try:
        for i in range(n):
            got = yield i
            if got: print("got", got)
    finally: print("closed")
    return "end"
g = gen(3); print(next(g), g.send("hey")); g.close()
def outer():
    r = yield from gen(2)
    print("r", r)
print(list(outer()))
print([x*y for x in range(4) if x % 2 for y in (1, 2)], {k: v for k, v in zip("abc", range(3))}, {1, 2, 2}, sum(x for x in range(10)))
print(1/3, 7//2, -7//2, -7 % 3, 2**100, 2**-1, 10**20 // 7, 1e16, 1e-5, 0.1+0.2, 5.0, -0.0, 1e300*1e10, round(2.5), round(2.675, 2), int("42"), int("ff", 16), 0xff ^ 1, ~5, 1 << 70, -5 >> 1)
print("%s %d %05.1f %r %x" % ("a", 3, 2.25, "q", 255), "{:>8}|{:<5}|{:^7}|{:,}|{:.3e}|{:08.3f}|{!r}".format("a", "b", "c", 1234567, 12345.678, 3.14159, "z"), f"{3.0} {1e10:g} {255:#x} {0.5:.0%} {'x':*^5} {10:+d}")
print("Hello World".split("o"), " a b  c ".split(), "a,b,c".split(",", 1), "abc"[::-1], "abc"[-2:], "x".join(["1", "2"]), "abc".find("z"), "Hi".swapcase(), "hello world".title(), "abc" < "abd", "é".encode(), b"ab\x00\xff", "a\tb\n'")
a, *b = [1, 2, 3]; (p, q), r = (1, 2), 3; print(a, b, p, q, r)
l = [3, 1, 2]; l.sort(key=lambda v: -v); l[1:2] = [9, 9]; del l[0]; l += (7,); print(l, l.index(9), l.pop(), l * 2, sorted(l, reverse=True), l[::-1])
d = {"a": 1, 2: [1], (1, 2): None, None: 3.0, True: "t"}; d.setdefault("z", []).append(4); print(d, d.get("q", 5), list(d.items())[0], "a" in d, d.pop("a"), len(d)); print({**d, "k": 1})
try: d["nope"]
except KeyError as e: print("KeyError", e, repr(e))
def f(a, b=2, *args, c, d=4, **kw): return (a, b, args, c, d, kw)
print(f(1, c=3), f(1, 2, 3, 4, c=5, e=6), f(*[1, 2], **{"c": 3}))
for bad in (lambda: f(1), lambda: f(), lambda: [1][5], lambda: "a" + 1, lambda: 1 + "a", lambda: None.x, lambda: int("z"), lambda: 1 / 0, lambda: len(5), lambda: undefined_name, lambda: {}[1], lambda: [].pop()):
    try: bad()
    except Exception as e: print(type(e).__name__, e)
def deco(n):
    def w(fn):
        @functools.wraps(fn)
        def inner(*a, **k): return fn(*a, **k) * n
        return inner
    return w
@deco(3)
def h(x):
    "doc h"
    return x
print(h(2), h.__name__, h.__doc__)
@functools.lru_cache(maxsize=None)
def fib(n): return n if n < 2 else fib(n-1) + fib(n-2)
print(fib(90), fib.cache_info())
@contextmanager
def cm(x):
    print("enter", x)
    try: yield x + 1
    except ValueError as e: print("caught", e)
    finally: print("exit")
with cm(1) as v, cm(v) as w: print(v, w); raise ValueError("boom")
print(Counter("abracadabra").most_common(2), Counter("aab"), dict(defaultdict(list, a=[1])), deque([1, 2, 3], maxlen=2), OrderedDict(a=1))
Pt = namedtuple("Pt", "x y"); pt = Pt(1, y=2); print(pt, pt.x, pt._replace(x=5), pt == (1, 2))
class NT(NamedTuple):
    a: int
    b: str = "q"
print(NT(1), NT(1).b)
print(json.dumps({"a": [1, 2.0, None, True, "é\n"], "b": {}}), json.dumps([1, {"x": 2}], indent=2), json.loads('{"a": [1, 2.5, "\\u00e9", null]}'))
print(re.sub(r"(\w+) (\w+)", r"\2 \1", "hello world"), re.findall(r"\d+", "a1b22"), re.match(r"(?P<n>\w+)@(\w+)", "me@home").groupdict(), re.split(r"[,;]", "a,b;c"), re.search("x", "abc"))
print(list(itertools.chain([1], [2, 3])), list(itertools.combinations("abc", 2)), [(k, list(g)) for k, g in itertools.groupby("aabbb")], list(itertools.accumulate([1, 2, 3])), functools.reduce(lambda a, b: a * b, [1, 2, 3, 4]))
def m(x):
    match x:
        case 0: return "zero"
        case [a, *rest]: return f"seq {a} {rest}"
        case {"k": v, **r}: return f"map {v} {r}"
        case P(x=xx): return f"P {xx}"
        case str() as s if s: return "str " + s
        case int() | float(): return "num"
        case _: return "other"
print([m(v) for v in (0, [1, 2, 3], {"k": 1, "z": 2}, P(4), "s", 5, 2.5, "")])
async def work(n):
    await asyncio.sleep(0.01 * n); print("w", n); return n * 2
async def agen():
    for i in range(2): await asyncio.sleep(0); yield i
async def main():
    print(await asyncio.gather(work(2), work(1)))
    async for i in agen(): print("ag", i)
    print([i async for i in agen()])
    try: await asyncio.wait_for(asyncio.sleep(5), 0.01)
    except asyncio.TimeoutError: print("timeout")
asyncio.run(main())
class Vec:
    __slots__ = ("x", "y")
    def __init__(s, x, y): s.x, s.y = x, y
    def __add__(s, o): return Vec(s.x + o.x, s.y + o.y)
    def __eq__(s, o): return isinstance(o, Vec) and (s.x, s.y) == (o.x, o.y)
    def __hash__(s): return hash((s.x, s.y))
    def __iter__(s): return iter((s.x, s.y))
    def __getitem__(s, i): return (s.x, s.y)[i]
    def __len__(s): return 2
    def __call__(s, k): return Vec(s.x * k, s.y * k)
    def __repr__(s): return f"Vec({s.x}, {s.y})"
    def __bool__(s): return s.x != 0
    def __contains__(s, v): return v in (s.x, s.y)
v = Vec(1, 2); print(v + v, v == Vec(1, 2), {v: 1}[Vec(1, 2)], list(v), v[1], len(v), v(3), bool(Vec(0, 1)), 2 in v, max(v), [*v], Vec(1,2) != v)
class MyErr(ValueError):
    def __init__(self, code, msg="m"): super().__init__(f"{msg}: {code}"); self.code = code
def ff():
    try:
        try: raise MyErr(7)
        except KeyError: print("no")
        else: print("no")
        finally: print("fin")
    except ValueError as e:
        print(e, e.code, isinstance(e, MyErr)); raise RuntimeError("wrap") from e
try: ff()
except RuntimeError as e: print(repr(e), repr(e.__cause__))
class D(dict):
    def __getattr__(self, k): return self[k]
    def __missing__(self, k): return "miss " + k
dd = D(a=1); dd["b"] = 2; print(dd, dd.a, dd["zz"], isinstance(dd, dict), type(dd).__name__)
class Stack(Generic[T]):
    def __init__(self): self.items: list[T] = []
    def push(self, i: T) -> "Stack[T]": self.items.append(i); return self
print(Stack[int]().push(1).push(2).items, hasattr(v, "z"), getattr(v, "z", 9), callable(ff), type(3), type(None), int, list[int], Optional)
x = 5
def scope():
    global x
    x += 1
    y = 1
    def inn():
        nonlocal y; y += x; return y
    return inn() + inn()
print(scope(), x)
i = 0
while True:
    i += 1
    if i == 3: continue
    if i > 5: break
else: print("never")
for i in range(3): pass
else: print("else", i)
print(any([0, 1]), all([]), min(3, 1), max("a", "b", key=ord), abs(-3.5), divmod(17, 5), pow(3, 4, 5), list(map(str, [1, 2])), list(enumerate("ab", 1)), list(reversed([1, 2])), bin(5), hex(255), chr(97), ord("a"), isinstance(True, int), str(1.0), repr("a'b"), 3 == 3.0, True + True)
print(os.path.join("a", "b").replace("\\", "/"), os.path.basename("x/y.txt"), os.path.splitext("a/b.tar.gz"), sorted({"b": 1, "a": 2}), "a" "b", not 1, 1 if x else 2, x and 0 or "dflt", 1 < x < 10, [] or [1], (lambda *a: a)(1, 2))
print("end", file=sys.stderr)
if __name__ == "__main__": sys.exit(3)
