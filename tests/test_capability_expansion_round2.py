"""Round-two source/target differential tests and rejection contracts."""
import random
import re
import subprocess
import sys
import unittest
import pytest
from migrator import LANGS, translate, translate_legacy, Unsupported
from test_migrator import execute, execute_many, available
from test_capability_expansion import java_main
from universal_migrator.legacy.portable_regex import compile_fullmatch
from universal_migrator.portable import translate_modules

LIBRARY = '''import math as m
import calendar
import posixpath as p
import json
import re
x = -9223372036854775808
print(m.gcd(x, 6))
print(m.lcm(-21, 6))
print(m.isqrt(9223372036854775807))
print(calendar.isleap(2000))
print(calendar.leapdays(-400, 2001))
print(calendar.weekday(2024, 2, 29))
s = "//a/../b//🌍/"
print(p.normpath(s))
print(p.basename(s))
print(p.dirname(s))
print(p.join("a", "/b"))
print(p.isabs(s))
print(json.dumps("é🌍\\n\\t\\\""))
print(json.dumps([1, -2, 3]))
print(json.dumps(True))
a = json.loads("[1,-2,3]")
b = json.loads(json.dumps(a))
b[0] = 99
print(a[0])
print(b[0])
print(json.loads("true"))
print(re.escape("a.b [x]-🌍"))
print(re.fullmatch("(?:ab|c)+[0-9]?", "abc8") is not None)
print(re.fullmatch("[^a]+", "🌍é") is not None)
print(re.fullmatch("a.b", "a\\nb") is not None)
'''
FILES = '''import csv
import json
p = "data.txt"
s = "é🌍\\r\\nline\\r"
with open(p, "w", encoding="utf-8", newline="") as f:
    n = f.write(s)
print(n)
with open(p, "a", encoding="utf-8", newline="\\n") as f:
    f.write("z\\n")
with open(p, "r", encoding="utf-8") as f:
    text = f.read()
print(json.dumps(text))
with open(p, "r", encoding="utf-8", newline="") as f:
    raw = f.read()
print(json.dumps(raw))
row = [1, -2, 30]
with open(p, "w", encoding="utf-8", newline="") as f:
    n = csv.writer(f).writerow(row)
print(n)
with open(p, "r", encoding="utf-8", newline="") as f:
    raw = f.read()
print(json.dumps(raw))
'''
EXCEPTIONS = '''def check(x: int) -> int:
    if x < 0:
        raise IndexError("bad " + "index")
    if x == 0:
        raise ZeroDivisionError("zero")
    return x + 1
def run(x: int) -> int:
    y = 0
    try:
        y = check(x)
    except (KeyError, IndexError):
        y = 11
    except ArithmeticError:
        y = 22
    except ValueError:
        y = 33
    else:
        y = y + 100
    return y
print(run(-1))
print(run(0))
print(run(5))
'''
GATHER = '''import asyncio
async def one(x: int) -> int:
    return x + 2
async def two(x: int) -> int:
    a = await one(x)
    b = await asyncio.gather(one(a), one(x))
    return b[0] * 10 + b[1]
print(asyncio.run(two(5)))
'''
OBJECTS = '''class Base:
    def __init__(self, x: int) -> None:
        self.x = x
    def get(self) -> int:
        return self.x
class Child(Base):
    def __init__(self, x: int, y: int) -> None:
        super().__init__(x)
        self.y = y
    def get(self) -> int:
        return self.x + self.y
class Third(Child):
    def __init__(self, a: int, b: int) -> None:
        self.x = a
        self.y = b
    def get(self) -> int:
        return self.x * self.y
def get(c: Base) -> int:
    return c.get()
a: Base = Child(2, 3)
b: Base = Third(4, 4)
print(get(a))
print(get(b))
'''
JAVA = java_main('''int a = 0; int i = 0; boolean b = true;
while (i < 7) { if (i % 2 == 0 && b) { a += i; } else { a -= i; } i++; }
if (a >= 0) { int z = 2; System.out.println(z); } else { int z = 3; System.out.println(z); }
long l = 0x1_0000_0001L; int n = (int) l;
System.out.println(b ? n : 0); System.out.println(a); System.out.println(!b);''')

class RoundTwo(unittest.TestCase):
    def differential(self, source, **opts):
        jobs = [('ref', 'python', source)]
        for target in LANGS:
            with self.subTest(target=target):
                code = translate_legacy(source, 'python', target, **opts)
                self.assertEqual(code, translate_legacy(source, 'python', target, **opts))
                if available(target):
                    jobs.append((target, target, code))
        results = execute_many(jobs)
        expected = results['ref']
        for target, actual in results.items():
            if target != 'ref':
                with self.subTest(target=target):
                    self.assertEqual(actual, expected)
    def test_library(self): self.differential(LIBRARY, rich=True)
    def test_files_csv(self): self.differential(FILES, rich=True)

    def test_checked_integer_reductions(self):
        self.differential('''from math import prod as product
print(sum([], -5))
print(sum([2, -3, 7], 10))
print(product([]))
print(product([-2, 3, 7]))
print(product([9223372036854775807, 3, 0]))
print(product([-9223372036854775808, 1]))
''', rich=True)
    def test_exceptions(self): self.differential(EXCEPTIONS, advanced=True)
    @pytest.mark.network
    def test_gather(self):
        # Windows asyncio can require a loopback socket for its wake-up pipe.
        try:
            probe = subprocess.run(
                [sys.executable, '-c', 'import socket; a,b=socket.socketpair(); a.close(); b.close()'],
                capture_output=True, text=True, timeout=5,
            )
        except subprocess.TimeoutExpired:
            self.skipTest('sandbox loopback socketpair timed out')
        if probe.returncode:
            reason = probe.stderr.strip().splitlines()
            self.skipTest('sandbox loopback socketpair unavailable' + (f' ({reason[-1]})' if reason else ''))
        self.differential(GATHER, advanced=True)
    def test_constructors(self): self.differential(OBJECTS, advanced=True)
    @unittest.skipUnless(available('java'), 'JDK unavailable')
    def test_strict_java(self):
        self.assertEqual(execute('python', translate(JAVA, 'java', 'python')), execute('java', JAVA))
    def test_regex_oracle(self):
        rng = random.Random(9052)
        patterns = ['','a*','(?:ab|c)+[0-9]?','[^a]+','[a-zA-Z0-9_-]+','a.b','a??b','(a|)*','[\\n\\t]','\\.','[a-c]*z?']
        for pattern in patterns:
            _, classes, transitions, accepting, width = compile_fullmatch(pattern)
            for text in ['', 'abc8','🌍','a\nb'] + [''.join(rng.choices('abcxyz09_🌍é\n\t.', k=rng.randrange(12))) for _ in range(200)]:
                state = 0
                for c in text:
                    state = transitions[state*width+classes[ord(c) if ord(c)<128 else 0]]
                    if state < 0: break
                self.assertEqual(state>=0 and bool(accepting[state]), re.fullmatch(pattern,text) is not None, (pattern,text))
    def test_rejections(self):
        for source in ['import json\ns = "{}"\nprint(json.loads(s))\n', 'import re\nprint(re.fullmatch("(?=a)a", "a") is not None)\n', 'import re\nprint(re.fullmatch("a", "a") is not None == True)\n', 'with open("x", "r") as f:\n    s = f.read()\n', 'with open("x", "w", encoding="utf-8") as f:\n    f.write("a")\n']:
            with self.subTest(source=source), self.assertRaises(Unsupported): translate_legacy(source,'python','python',rich=True)
        for body in ['while (true) {}', 'boolean b = ~true;', 'while (false) { int i = 0; }']:
            with self.subTest(body=body), self.assertRaises(Unsupported): translate(java_main(body),'java','python')
    def test_linked_library_and_optimization(self):
        sources = {'main':'from util import get\nprint(get(12))\n', 'util':'import math\ndef get(x: int) -> int:\n    return math.gcd(x, 8)\n'}
        jobs = []
        for target in LANGS:
            for optimize in (False, True):
                code = translate_modules(sources,'main',target,optimize_ir=optimize)
                if available(target):
                    jobs.append(((target, optimize), target, code))
        for (target, optimize), actual in execute_many(jobs).items():
            with self.subTest(target=target, optimize=optimize):
                self.assertEqual(actual, '4\n')
        with self.assertRaises(Unsupported): translate_modules({'main':'import math\nprint(math.gcd(1,2))\n','math':'def gcd(x: int,y: int) -> int:\n    return x\n'},'main','python')

if __name__ == '__main__': unittest.main()
