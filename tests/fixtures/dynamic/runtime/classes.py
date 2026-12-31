import sys, dataclasses, enum, contextlib, abc
@dataclasses.dataclass(order=True, frozen=True)
class P:
    x: int; y: float = 1.5; tags: list = dataclasses.field(default_factory=list, compare=False)
print(P(1), P(1) < P(2), P(1) == P(1), dataclasses.replace(P(1), x=3), dataclasses.asdict(P(4)))
class Col(enum.Enum): RED = 1; BLUE = "b"
print(Col.RED, repr(Col.BLUE), Col("b"), Col["RED"].value, list(Col))
class M(type):
    def __call__(cls, *a): print("make", cls.__name__); return super().__call__(*a)
class B(metaclass=M):
    __slots__ = ("v",)
    def __init__(self, v): self.v = v
    def __eq__(self, o): return isinstance(o, B) and self.v == o.v
    def __hash__(self): return hash(self.v)
    def __repr__(self): return f"B({self.v!r})"
    def __getattr__(self, n): return "no " + n
    def __add__(self, o): return NotImplemented if not isinstance(o, B) else B(self.v + o.v)
    def __radd__(self, o): return ("r", o, self.v)
    def __len__(self): return 0
    def __getitem__(self, i): return i
    def __enter__(self): print("in"); return self
    def __exit__(self, *a): print("out", a[0] and a[0].__name__); return True
print(B(1) + B(2), 5 + B(3), B(4).zip, bool(B(1)), B(1)[1:2, ...], {B(1): 1}[B(1)])
with B(9) as b: raise ValueError("swallowed")
try: b.zz = 1
except AttributeError as e: print("AttributeError")
def gen():
    try:
        x = yield 1
        while x: x = yield x * 2
    except GeneratorExit: print("closed"); raise
    finally: print("fin")
    return 5
g = gen(); print(next(g), g.send(4)); g.close()
def outer(): r = yield from inner(); print("r", r)
def inner(): yield 1; return "done"
print(list(outer()))
@contextlib.contextmanager
def cm():
    print("a")
    try: yield 7
    except KeyError as e: print("caught", e)
    finally: print("z")
with cm() as v: print(v); raise KeyError("k")
class A(abc.ABC):
    @abc.abstractmethod
    def f(self): ...
try: A()
except TypeError as e: print(e)
def f(a, /, b, *c, d=4, **e): return a, b, c, d, e
print(f(1, 2, 3, d=5, z=6))
for bad in (lambda: f(), lambda: f(1, a=2)):
    try: bad()
    except TypeError as e: print(e)
match {"k": [1, 2, 3], "t": "x"}:
    case {"k": [a, *rest], "t": str(t)} if a == 1: print(a, rest, t)
def rec(n): return 0 if n == 0 else 1 + rec(n - 1)
print(rec(900))
try: rec(10**6)
except RecursionError as e: print("RecursionError", e)
big = {}
for i in range(200000): big[i % 1013] = big.get(i % 1013, 0) + i
print(sum(big.values()), len(big))
print("to stderr", file=sys.stderr)
class E(Exception): pass
try:
    try: raise KeyError("inner")
    except KeyError as e: raise E("outer", 2) from e
except E as e: print(repr(e), repr(e.__cause__), e.args)
sys.exit("bye")
