"""Differential tests of advanced mode, using only bundled synthetic programs."""
from pathlib import Path
import sys,tempfile,subprocess,os,re
from concurrent.futures import ThreadPoolExecutor
from migrator import translate_legacy as translate, LANGS, Unsupported
from test_migrator import execute, available, native_program, sanitizer_flags, LEAK_DETECTION_SUPPORTED, STANDARDS, TOOLS, report_path, save_test_report
TEST_LANGS=LANGS
ASYNC_FUNCTIONS='''async def inner(x: int) -> int:
    return x + 2
async def outer(x: int) -> int:
    a = await inner(x)
    return await inner(a)
'''
# Drive Python's coroutine protocol directly. This fixture uses only direct
# awaits, which must complete without scheduling or opening a loopback socket.
ASYNC_REFERENCE=ASYNC_FUNCTIONS+'''coroutine = outer(7)
try:
    coroutine.send(None)
except StopIteration as done:
    print(done.value)
else:
    raise AssertionError('direct coroutine suspended')
finally:
    coroutine.close()
'''
OBJECT='''class Counter:
    def __init__(self, value: int) -> None:
        self.value = value
    def add(self, amount: int) -> int:
        self.value = self.value + amount
        return self.value
    def get(self) -> int:
        return self.value
class Double(Counter):
    def get(self) -> int:
        return self.value * 2
class Triple(Double):
    def get(self) -> int:
        return self.value * 3
'''
CASES={
'object_dispatch':OBJECT+'''def get(c: Counter) -> int:
    return c.get()
c: Counter = Triple(3)
other = c
print(c.add(2))
print(get(other))
other.value = 7
print(c.get())
c = Counter(4)
print(get(c))
print(get(other))
''',
'ordered_effects':OBJECT+'''def pair(a: int, b: int) -> int:
    return a * 100 + b
c = Counter(0)
print(pair(c.add(1), c.add(1)))
print(c.value + c.add(1))
print(False and c.add(1) == 4)
print(True or c.add(1) == 4)
print(c.value)
''',
'list_alias':'''def update(xs: list[int]) -> int:
    xs.append(99)
    xs[-2] = 31
    return len(xs)
a = [1, 2]
b = a
print(update(b))
print(a[-2])
print(a[-1])
i = 0
while i < 50:
    b.append(i)
    i = i + 1
print(len(a))
print(a[-1])
''',
'generic':'''def identity[T](x: T) -> T:
    y: T = x
    return y
def twice[T](x: T) -> T:
    return x + x
print(identity(99))
print(identity("hi 🌍"))
print(identity(True))
print(identity(1.5) == 1.5)
print(twice(4))
print(twice("x"))
a = identity([1, 2])
print(a[1])
''',
'local_exceptions':'''def test(x: int) -> int:
    out = 2
    try:
        i = 0
        while i < 3:
            if i == x:
                raise ValueError("stop")
            out = out + 1
            i = i + 1
        out = out * 2
    except ValueError:
        out = out + 100
    return out
print(test(1))
print(test(9))
''',
'async_direct':'import asyncio\n'+ASYNC_FUNCTIONS+'print(asyncio.run(outer(7)))\n',
'range_control':'''total = 0
for i in range(15):
    if i == 8:
        break
    if i % 2 == 0:
        continue
    total = total + i
    i = 100
print(total)
for j in range(-2):
    total = total + 200
print(total)
''',
'gc_nested_calls':'''def make(x: int) -> list[int]:
    return [x, x + 1]
def addlist(a: list[int], b: list[int]) -> int:
    return a[0] + b[1]
def text(s: str) -> str:
    return s + "!"
print(addlist(make(3), make(8)))
print(text(text("🌍")))
a = [0]
b = a
s = ""
i = 0
while i < 3000:
    a = make(i)
    b = a
    s = text("hello")
    i = i + 1
print(b[-1])
print(s)
''',
'recursive_objects':OBJECT+'''def rec(b: Counter, n: int) -> Counter:
    if n == 0:
        return b
    else:
        c = Counter(b.get() + 1)
        return rec(c, n - 1)
a = rec(Counter(3), 70)
print(a.get())
''',
'exception_branch':'''x = 0
try:
    if True:
        raise ValueError("x")
        x = 40
    else:
        x = 7
    x = 90
except ValueError:
    x = 8
print(x)
''',
}
CASES.update({
'parallel_map':'''from concurrent.futures import ThreadPoolExecutor
def add(x: int) -> int:
    return x + 1
def square(x: int) -> int:
    y = add(x)
    return y * y
xs = [4, -3, 2, 1, 0, 6]
with ThreadPoolExecutor(max_workers=3) as pool:
    ys = list(pool.map(square, xs))
print(len(ys))
for i in range(len(ys)):
    print(ys[i])
with ThreadPoolExecutor(max_workers=8) as pool2:
    empty = list(pool2.map(square, []))
print(len(empty))
''',
})
REJECT={
'unknown_field':OBJECT+'a = Counter(1)\nprint(a.y)\n',
'unknown_type':'x: Foo = 1\n',
'unsupported_exception_type':'raise RuntimeError("x")\n',
'wrong_generic':'def f[T](x: T, y: T) -> T:\n    return x\nprint(f(1, "a"))\n',
'async_not_awaited':'async def f(x: int) -> int:\n    return x\nprint(f(2))\n',
'await_outside':'print(await f(2))\n',
'unsupported_concurrency':'import threading\n',
'unsupported_finally':'try:\n    pass\nfinally:\n    pass\n',
'break_outside':'break\n',
'list_object_confusion':OBJECT+'a = Counter(1)\na[0] = 3\n',
'bad_override':OBJECT+'class Bad(Counter):\n    def get(self) -> str:\n        return "a"\n',
'reserved_shadow':'def range(x: int) -> int:\n    return x\n',
}
REJECT['impure_callback']='''from concurrent.futures import ThreadPoolExecutor
def noisy(x: int) -> int:
    print(x)
    return x
xs = [1, 2]
with ThreadPoolExecutor(max_workers=2) as pool:
    ys = list(pool.map(noisy, xs))
'''
def case(job):
    n,t=job;r={'case':n,'target':t};src=CASES[n]
    try:
        gen=translate(src,'python',t,advanced=True);r['deterministic']=gen==translate(src,'python',t,advanced=True)
        if not r['deterministic']:raise RuntimeError('nondeterminism')
        ref=execute('python',ASYNC_REFERENCE if n=='async_direct' else src)
        if not available(t):r.update(status='skip',reason='missing compiler');return r
        got=execute(t,gen);r.update(status='pass' if got==ref else 'fail',expected=ref,actual=got)
    except Exception as e:r.update(status='fail',error=str(e))
    return r

def gc_stress(t):
    r={'target':t,'case':'allocation_reclamation'};s=CASES['gc_nested_calls'].replace('3000','20000')
    if not available(t):
        return dict(r, status='skip', reason='missing compiler')
    try:
        flags = sanitizer_flags(t, 'address', 'undefined')
        r['sanitizers'] = ['address', 'undefined'] if flags else []
        r['leak_detection'] = bool(flags and LEAK_DETECTION_SUPPORTED)
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);f=d/('main.c' if t=='c' else 'main.cpp');f.write_text(translate(s,'python',t,advanced=True),encoding='utf-8');exe=native_program(d)
            build=subprocess.run([TOOLS[t][0],STANDARDS[t],'-O1','-g',*flags,str(f),'-o',str(exe)],capture_output=True,text=True,timeout=25)
            if build.returncode:raise RuntimeError(build.stderr)
            p=subprocess.run([str(exe)],capture_output=True,encoding='utf-8',timeout=25,env={**os.environ,'MIG_GC_STATS':'1','ASAN_OPTIONS':f"detect_leaks={int(r['leak_detection'])}:halt_on_error=1"})
            if p.returncode:raise RuntimeError(p.stderr)
            m=re.fullmatch(r'peak=(\d+) collections=(\d+)\n',p.stderr)
            if not m:raise RuntimeError(p.stderr)
            peak,collections=map(int,m.groups());ref=execute('python',s);r.update(peak_live_objects=peak,collections=collections,expected=ref,actual=p.stdout,status='pass' if peak<256 and collections>0 and p.stdout==ref else 'fail')
    except Exception as e:r.update(status='fail',error=str(e))
    return r

def main(argv=None):
    report_destination = report_path(argv)
    from test_migrator import _DEFAULT_WORKERS
    with ThreadPoolExecutor(max_workers=_DEFAULT_WORKERS) as pool:
        rows_fut = pool.map(case, [(n, t) for n in CASES for t in TEST_LANGS])
        gc_fut = pool.map(gc_stress, ['c', 'cpp'])
        rows = list(rows_fut); gc = list(gc_fut)
    rejects=[]
    for n,s in REJECT.items():
        try:translate(s,'python','c',advanced=True);r={'case':n,'status':'fail'}
        except Unsupported as e:r={'case':n,'status':'pass','diagnostic':str(e)}
        rejects.append(r)
    report={'migrations':rows,'gc_stress':gc,'rejections':rejects};save_test_report(report_destination, report)
    for key,rs in report.items():print(key,{x:sum(r['status']==x for r in rs) for x in ('pass','fail','skip')},flush=True);[print(r) for r in rs if r['status']=='fail']
    return int(any(r['status']=='fail' for rs in report.values() for r in rs))


import unittest as _unittest


class AdvancedSuiteTests(_unittest.TestCase):
    def test_advanced_migrations_and_gc_stress(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())
