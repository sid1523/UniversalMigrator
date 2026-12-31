"""Static types of the direct Python route."""
from __future__ import annotations


class Unsupported(ValueError):
    """The program uses something this route does not translate."""

    def __init__(self, node, message: str):
        line = getattr(node, "lineno", None)
        super().__init__(f"line {line}: {message}" if line else message)


class T:
    """A type, or a variable for one that is still unknown (``k == "var"``).

    Kinds: int float num bool str bytes none | opt list set deque iter vtuple (one argument) | dict counter |
    tuple | func (parameters, then the result) | class (``n`` is its name) | cls (the class itself) | module.
    ``num`` is a value that is an int or a float at run time.
    """

    __slots__ = ("k", "a", "n", "ref", "key")

    def __init__(self, k: str, *a: T, n: str = "", key: str = ""):
        self.k, self.a, self.n, self.ref, self.key = k, list(a), n, None, key

    def __repr__(self) -> str:
        t = res(self)
        name = t.n or t.k
        return f"{name}[{', '.join(map(repr, t.a))}]" if t.a else name


def res(t: T) -> T:
    while t.ref is not None:
        t = t.ref
    return t


def keys(t: T) -> list[str]:
    out = []
    while t is not None:
        if t.key:
            out.append(t.key)
        t = t.ref
    return out


def final(t: T) -> T:
    """The type with every variable replaced; variables nothing ever fixed become ``none``."""
    t = res(t)
    if t.k == "var":
        return NONE
    return T(t.k, *map(final, t.a), n=t.n) if t.a else t


def same(a: T, b: T) -> bool:
    a, b = res(a), res(b)
    return a.k == b.k and a.n == b.n and len(a.a) == len(b.a) and all(map(same, a.a, b.a))


INT, FLOAT, NUM, BOOL, STR, BYTES, NONE = (T(k) for k in ("int", "float", "num", "bool", "str", "bytes", "none"))
SCALARS = {"int", "float", "num", "bool", "str", "bytes", "none"}
ONE_ARGUMENT = {"list", "set", "deque", "iter", "vtuple"}
NUMERIC = {"int", "float", "num", "bool"}
