"""Regression tests for exception propagation and tracing nominal object graphs."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os,re,subprocess,sys,tempfile
from migrator import translate_legacy as translate,LANGS,Unsupported
from test_migrator import execute, available, native_program, sanitizer_flags, LEAK_DETECTION_SUPPORTED, STANDARDS, TOOLS, report_path, save_test_report
TEST_LANGS=LANGS
NODE='''from __future__ import annotations
class Node:
    def __init__(self, v: int, next: Node | None) -> None:
        self.value = v
        self.next = next
    def get(self) -> int:
        return self.value
class Double(Node):
    def get(self) -> int:
        return self.value * 2
'''
FAIL='''def fail(x: int) -> int:
    if x == 0:
        raise ValueError("zero")
    return x + 1
'''
CASES={
'cross_call':FAIL+'''def pair(x: int, y: int) -> int:
    return x + y
def f(x: int) -> int:
    try:
        return pair(fail(x), fail(3))
    except ValueError:
        return 99
print(f(0))
print(f(2))
''',
'nested_handlers':FAIL+'''def f(x: int) -> int:
    r = 0
    try:
        try:
            r = fail(x)
        except ValueError:
            r = 10
            raise ValueError("again")
        r = r + 2
    except ValueError:
        r = r + 100
    return r
print(f(0))
print(f(2))
''',
'ordered_effects':FAIL+'''def effect(a: list[int]) -> int:
    a.append(9)
    return len(a)
def pair(x: int, y: int) -> int:
    return x + y
a = [1]
try:
    print(pair(fail(0), effect(a)))
except ValueError:
    print(len(a))
try:
    print(pair(effect(a), fail(0)))
except ValueError:
    print(len(a))
try:
    print(False and fail(0) > 1)
    print(True or fail(0) > 1)
except ValueError:
    print(99)
''',
'loops':FAIL+'''s = 0
try:
    for i in range(8):
        if i == 1:
            continue
        s = s + i
        if i == 3:
            s = s + fail(0)
except ValueError:
    print(s)
try:
    while fail(0) > 0:
        print(100)
except ValueError:
    print(7)
try:
    for j in range(fail(0)):
        print(j)
except ValueError:
    print(8)
''',
'recursion':'''def recurse(n: int) -> int:
    if n == 0:
        raise ValueError("base")
    if n < 0:
        return 0
    return 1 + recurse(n - 1)
try:
    print(recurse(25))
except ValueError:
    print(42)
print(recurse(-1))
''',
'cyclic_records':NODE+'''x: Node = Double(4, None)
y = Node(2, x)
x.next = y
print(x.get())
print(x.next.value)
print(x.next.next.value)
print(x.next is None)
print(y.next is not None)
x.next = None
print(x.next is None)
''',
'graph_return':NODE+'''def make(n: int) -> Node:
    a = Node(n, None)
    b = Node(n + 1, a)
    a.next = b
    return a
x = make(4)
y: Node | None = x.next
print(y.value)
print(y.next.value)
y.value = 9
print(x.next.value)
y = None
print(y is None)
''',
'graph_exceptions':NODE+FAIL+'''def f(x: int) -> Node:
    a = Node(x, None)
    b = Node(fail(x), a)
    a.next = b
    return a
try:
    a = f(0)
except ValueError:
    print(101)
b = f(2)
print(b.next.value)
''',
'unhandled':FAIL+'print(123)\nprint(fail(0))\nprint(456)\n',
}

def case(job):
    name,target=job;s=CASES[name];r={'case':name,'target':target}
    try:
        g=translate(s,'python',target,advanced=True);r['deterministic']=g==translate(s,'python',target,advanced=True)
        assert r['deterministic']
        if not available(target):r.update(status='skip',reason='missing compiler');return r
        if name=='unhandled':
            for lang,code in [('python',s),(target,g)]:
                try:execute(lang,code);raise AssertionError('exception not reported')
                except RuntimeError as e:assert 'ValueError' in str(e) and 'zero' in str(e) and str(e).startswith('run:'),str(e)
            r.update(status='pass',note='nonzero exit and exception class/message marker; platform traceback not compared')
        else:
            ref=execute('python',s);actual=execute(target,g);r.update(status='pass' if ref==actual else 'fail',expected=ref,actual=actual)
    except Exception as e:r.update(status='fail',error=repr(e))
    return r

def stress(target):
    s=NODE+'''head = Node(77, None)
keep = Node(88, head)
head.next = keep
i = 0
while i < 20000:
    a = Node(i, None)
    b = Node(i + 1, a)
    a.next = b
    i = i + 1
print(head.next.next.value)
print(keep.next.next.value)
'''
    r={'case':'cyclic_graph_20000','target':target}
    if not available(target):
        return dict(r, status='skip', reason='missing compiler')
    try:
        flags = sanitizer_flags(target, 'address', 'undefined')
        r['sanitizers'] = ['address', 'undefined'] if flags else []
        r['leak_detection'] = bool(flags and LEAK_DETECTION_SUPPORTED)
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);name='main.c' if target=='c' else 'main.cpp';(d/name).write_text(translate(s,'python',target,advanced=True),encoding='utf-8');exe=native_program(d,'app');p=subprocess.run([TOOLS[target][0],STANDARDS[target],'-O1','-g',*flags,name,'-o',str(exe)],cwd=d,capture_output=True,text=True,timeout=25);assert p.returncode==0,p.stderr
            p=subprocess.run([str(exe)],cwd=d,capture_output=True,encoding='utf-8',timeout=25,env={**os.environ,'MIG_GC_STATS':'1','ASAN_OPTIONS':f"detect_leaks={int(r['leak_detection'])}:halt_on_error=1"});assert p.returncode==0,p.stderr
            m=re.fullmatch(r'peak=(\d+) collections=(\d+)\n',p.stderr);assert m,p.stderr;peak,collections=map(int,m.groups());ref=execute('python',s);r.update(status='pass' if p.stdout==ref and peak<256 and collections>0 else 'fail',peak=peak,collections=collections,expected=ref,actual=p.stdout)
    except Exception as e:r.update(status='fail',error=repr(e))
    return r

def rejection():
    cases={'unknown_optional':NODE+'a: Unknown | None = None\n','wrong_field':NODE+'a = Node(1,None)\na.next = 4\n','nonnullable_none':NODE+'a: Node = None\n','unknown_exception':FAIL+'raise RuntimeError("x")\n','finally':FAIL+'try:\n    print(1)\nfinally:\n    print(2)\n','parallel_exceptions':'''from concurrent.futures import ThreadPoolExecutor\ntry:\n    print(1)\nexcept ValueError:\n    print(2)\n'''}
    out=[]
    for n,s in cases.items():
        try:translate(s,'python','c',advanced=True);out.append({'case':n,'status':'fail'})
        except Unsupported as e:out.append({'case':n,'status':'pass','diagnostic':str(e)})
        except Exception as e:out.append({'case':n,'status':'fail','error':repr(e)})
    return out

def main(argv=None):
    report_destination = report_path(argv)
    from test_migrator import _DEFAULT_WORKERS
    with ThreadPoolExecutor(max_workers=_DEFAULT_WORKERS) as pool:
        rows_fut = pool.map(case, [(n, t) for n in CASES for t in TEST_LANGS])
        gc_fut = pool.map(stress, ['c', 'cpp'])
        rows = list(rows_fut); gc = list(gc_fut)
    report={'migrations':rows,'cyclic_gc':gc,'rejections':rejection()};save_test_report(report_destination, report)
    for k,v in report.items():
        print(k,{s:sum(r['status']==s for r in v) for s in ('pass','fail','skip')},flush=True)
        for r in v:
            if r['status']=='fail':print(r,flush=True)
    return int(any(r['status']=='fail' for v in report.values() for r in v))


import unittest as _unittest


class ManagedGraphExceptionTests(_unittest.TestCase):
    def test_managed_graphs_exceptions_and_cyclic_gc(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())
