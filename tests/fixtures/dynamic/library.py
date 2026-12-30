import argparse, logging, datetime, time, random, string, copy, io, textwrap, heapq, bisect, operator, types, enum, uuid, hashlib, base64, struct, inspect, pathlib, tempfile, statistics, decimal, fractions
from datetime import timedelta, date
from pathlib import Path


print(date(2024, 2, 29) + timedelta(days=1), datetime.datetime(2024, 1, 2, 3, 4, 5).isoformat(), (date(2024, 3, 1) - date(2024, 1, 1)).days, datetime.datetime(2024, 1, 2, 3, 4, 5).strftime("%Y-%m-%d %H:%M:%S %a %B %j"), timedelta(hours=25, seconds=3), datetime.datetime.strptime("2024-05-06", "%Y-%m-%d"), datetime.datetime(2024,1,1,tzinfo=datetime.timezone.utc), date(2024, 1, 1).weekday(), repr(timedelta(1, 2)), repr(date(2020, 1, 2)))
print(copy.deepcopy({"a": [1, {2}]}), copy.copy([1]), string.ascii_lowercase[:3])
h = [5, 1, 4]; heapq.heapify(h); heapq.heappush(h, 0); print(heapq.heappop(h), h, heapq.nlargest(2, h), bisect.bisect([1, 2, 2, 3], 2))
s = io.StringIO(); s.write("a\nb"); print(s.getvalue().splitlines(), textwrap.dedent("  a\n    b"), operator.itemgetter(1)([1, 2]), types.SimpleNamespace(a=1))
print(hashlib.md5(b"a").hexdigest(), hashlib.sha256(b"abc").hexdigest(), base64.b64encode(b"hello"), base64.b64decode("aGk="), struct.pack("<IH", 1, 2))
p = argparse.ArgumentParser(description="d"); p.add_argument("name", nargs="?", default="n"); p.add_argument("--count", "-c", type=int, default=2); p.add_argument("--flag", action="store_true")
a = p.parse_args(["bob", "--count", "3", "--flag"]); print(a.name, a.count, a.flag, a)
print(Path("a/b") / "c.txt" == Path("a/b/c.txt"), Path("a/b.txt").suffix, Path("a/b.txt").stem, Path("a/b.txt").name, Path("a/b.txt").parent.name)
print(statistics.mean([1, 2, 3, 4]), statistics.median([3, 1, 2]), struct.unpack("<fd", struct.pack("<fd", 1.5, -2.1)))
print(inspect.isfunction(print), inspect.isclass(int), str(uuid.UUID("12345678123456781234567812345678")))
logging.basicConfig(level=logging.INFO); logging.getLogger("x").info("hi %s", 1)
class Meta(type):
    reg = {}
    def __new__(mcs, name, bases, ns, **kw):
        c = super().__new__(mcs, name, bases, ns); mcs.reg[name] = kw; return c
    def __init__(cls, name, bases, ns, **kw): super().__init__(name, bases, ns)
class A(metaclass=Meta, tag=1): pass
class B(A):
    def __init_subclass__(cls, **kw): super().__init_subclass__(); print("sub", cls.__name__, kw)
class C(B, k=2): pass
print(Meta.reg, type(A).__name__)
class Desc:
    def __set_name__(self, o, n): self.n = "_" + n
    def __get__(self, i, o): return self if i is None else getattr(i, self.n, 0)
    def __set__(self, i, v): setattr(i, self.n, v * 2)
class U:
    x = Desc()
    def __enter__(self): return self
    def __exit__(self, t, v, tb): print("ex", t and t.__name__, v); return True
u = U(); u.x = 4; print(u.x, u.__dict__, vars(u))
with U() as q: raise KeyError("k")
def fn(x: int, *, y: str = "a") -> bool: ...
print(fn.__annotations__, fn.__defaults__, fn(1))
print([*range(3)], list(range(10, 0, -3)), range(5)[1:3], sum([0.1] * 10), sum([[1], [2]], []))
exec_globals = {}
try: {}["x"]
except (KeyError, ValueError): print("multi")
print("%-5s|%5.2f|%s" % ("ab", 3.14159, [1]), "{0} {1} {0} {x[a]} {y.real}".format(1, 2, x={"a": 5}, y=3))
import collections.abc
print(isinstance([], collections.abc.Sequence), isinstance({}, collections.abc.Mapping), issubclass(list, collections.abc.Iterable))
print(time.strftime("%Y", time.gmtime(0)), f"{1234.5:,.1f}", f"{'é':>3}", f"{5=}", "\N{BULLET}", 1_000, 1j if False else 0)
raise ValueError("last")
