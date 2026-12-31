"""Python's own list, map and text methods and comprehensions, checked by running the program and its migrations."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size

START = 'def main() -> None:\n    a: list[int] = [5, 3, 9, 3]\n    b: list[str] = ["x", "y", "z"]\n    s: str = "a,b,,c"\n    i: int = 2\n'
MAP = '    d: dict[str, int] = {"k": 1, "j": 2}\n'
SAME = {
    "lists": """print(a.pop(0), a.pop(i), len(a))
a.insert(1, 7)
a.insert(-1, 8)
a.insert(99, 6)
print(a[0], a[1], a[2], a[3], a[4], len(a))
a.remove(7)
del a[0]
print(a[0], a.index(6), a.count(3), sum(a), max(a), min(a))""",
    "order": """print(sorted(a)[0], a[0], max(3, i, 9), min(b[0], b[1], b[2]))
b.sort(reverse=True)
print(b[0], a == [5, 3, 9, 3], b != ["x"])
c = list(a)
c.append(i)
print(len(a), len(c))
for p, q in zip(a, b):
    print(p, q)""",
    "text": """print(s.count(","), s.index("b"), s.strip("ac"), s.lstrip("a"), s.rstrip("c,"))
print(f"{i:>5}|{i:<4}|{i:^5}|{-i:05d}|{b[0]:4}|{b[1]:>3}|")
print(int(" 42 ") + int("-7"))""",
    "float_sum": "print(sum([0.1, 0.2]))",
    "comprehensions": """print([v * 2 for v in a if v > 3][1], [v * w for v in a for w in a if v != w][3])
c = [x for x in b if x != "y"]
print(len(c), c[1], sum(v * v for v in a), "+".join(str(v) for v in a))
print(any(v > 8 for v in a), all(v > 8 for v in a))
while any(v == 5 for v in a):
    a.pop(0)
print(len(a))""",
}
MAPS = """print(d.pop("k"), d.pop("zz", 5), len(d))
d["q"] = 4
del d["j"]
print(len(d), d.get("zz", 4), "q" in d)"""
STOPS = ["a.pop()\n    a.pop()\n    a.pop()\n    a.pop()\n    a.pop()", "a.remove(77)", "print(a.index(77))", 'print(s.index("q"))', "a[i + 5] = 1", 'print(int("4x"))', 'print(int(""))', 'print(float("4x"))', "print(max(a[9:]))"]
REFUSED = ["print(len(set(a)))", "print(len([1 for v in a]) if i > 1 else 0)", "a.sort(key=str)", 'print(f"{i / 2:.3e}")', "print(dict(x=1))"]


def program(body: str, start: str = START) -> str:
    return start + "".join(f"    {line}\n" for line in body.replace("\n    ", "\n    ").split("\n")) + "\nmain()\n"


def everywhere(source: str, targets=tuple(t for t in oracle.ALL_LANGS if t != "python")) -> None:
    expected = oracle.observe_program(source, "python")[:2]
    assert expected[0] == 0
    ready = oracle.available_toolchains()

    def one(target):
        code = migrate_source(source, "python", target, use_cache=False)
        return oracle.observe_program(code, target)[:2] if ready[target] else expected

    with ThreadPoolExecutor(pool_size(4)) as pool:
        assert dict(zip(targets, pool.map(one, targets))) == dict.fromkeys(targets, expected)


@pytest.mark.parametrize("name", SAME)
def test_methods_mean_the_same_everywhere(name):
    everywhere(program(SAME[name]))


def test_maps_mean_the_same_everywhere():
    everywhere(program(MAPS, 'def main() -> None:\n' + MAP))
    everywhere(program("for k, v in d.items():\n    print(k, v)\nfor w in d.values():\n    print(w)", 'def main() -> None:\n' + MAP), ("java", "csharp", "javascript", "typescript"))


@pytest.mark.parametrize("line", STOPS)
def test_what_stops_python_stops_the_others(line):
    source = program(line.replace("\n    ", "\n"))
    ready = oracle.available_toolchains()
    for target in ("c", "cpp", "javascript"):
        if ready[target]:
            code, printed, _ = oracle.observe_program(migrate_source(source, "python", target, use_cache=False), target)
            assert code != 0 and not printed, target


@pytest.mark.parametrize("line", REFUSED)
def test_what_is_not_known_exactly_is_refused(line):
    for target in ("java", "cpp", "javascript"):
        with pytest.raises(ValueError):
            migrate_source(program(line), "python", target, use_cache=False)
