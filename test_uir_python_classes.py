"""Python properties, methods that call methods, and constructors of a base class."""
import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

TARGETS = [t for t in oracle.ALL_LANGS if t != "python"]

PROPERTIES = """
class Shape:
    def __init__(self, w: int, h: int) -> None:
        self.w: int = w
        self.h: int = h

    @property
    def area(self) -> int:
        return self.w * self.h

    @property
    def twice(self) -> int:
        return self.area * 2

    def grow(self) -> None:
        self.w += self.area


class Counter:
    def __init__(self) -> None:
        self.reads: int = 0

    @property
    def next_id(self) -> int:
        self.reads += 1
        return self.reads


def main() -> None:
    s = Shape(3, 4)
    print(s.area, s.twice)
    s.grow()
    print(s.area, s.twice + s.area, s.area > 50)
    if s.area == 60:
        print("sixty")
    c = Counter()
    print(c.next_id + c.next_id * 10)
    print(c.next_id, c.reads)


main()
"""

ONCE_REFUSED = {
    "arguments for the constructor of a base class": """
class A:
    def __init__(self, n: int) -> None:
        self.n: int = n + 1


class B(A):
    def __init__(self, n: int) -> None:
        super().__init__(n * 2)
        self.m: int = n


def main() -> None:
    b = B(5)
    print(b.n, b.m)


main()
""",
    "does not start with super().__init__()": """
class A:
    def __init__(self) -> None:
        print("A made")
        self.n: int = 1


class B(A):
    def __init__(self) -> None:
        print("B made")
        self.m: int = 2


class C(A):
    pass


b = B()
print(b.m)
c = C()
print(c.n)
""",
    "a base class whose constructor takes parameters": """
class Animal:
    def __init__(self, legs: int) -> None:
        self.legs: int = legs

    @property
    def score(self) -> int:
        return self.legs

    def show(self) -> int:
        return self.score + 100


class Dog(Animal):
    @property
    def score(self) -> int:
        return self.legs * 10


def main() -> None:
    a = Animal(4)
    d = Dog(4)
    print(a.score, d.score)
    print(a.show(), d.show())


main()
""",
}


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("calls", [False, True], ids=["properties", "methods"])
def test_prints_the_same(target, calls):
    if not oracle.available_toolchains()[target]:
        pytest.skip(f"cannot run {target} here")
    source = PROPERTIES
    if calls:   # the same program with plain methods
        source = source.replace("@property", "")
        for name in ("area", "twice", "next_id"):
            source = source.replace(f".{name}", f".{name}()")
    want = oracle.observe_program(source, "python")
    assert want[0] == 0
    code = migrate_source(source, "python", target, use_cache=False)
    assert oracle.observe_program(code, target)[:2] == want[:2]


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", ONCE_REFUSED)
def test_constructors_of_base_classes(name, target):
    if not oracle.available_toolchains()[target]:
        pytest.skip(f"cannot run {target} here")
    want = oracle.observe_program(ONCE_REFUSED[name], "python")
    assert want[0] == 0 and want[1]
    assert oracle.observe_program(migrate_source(ONCE_REFUSED[name], "python", target, use_cache=False), target)[:2] == want[:2]


REFUSED = {
    "a name that is a property": """
class A:
    def __init__(self) -> None:
        self.n: int = 1
    @property
    def v(self) -> int:
        return 2
class B:
    def __init__(self) -> None:
        self.v: int = 3
print(A().v, B().v)
""",
}


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("reason", REFUSED)
def test_refused_by_name(reason, target):
    with pytest.raises(ValueError, match=reason):
        migrate_source(REFUSED[reason], "python", target, use_cache=False)
