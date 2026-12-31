"""Round-three differential, boundary, rejection and source extraction tests."""
import itertools
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from migrator import LANGS, translate_legacy, Unsupported
from test_migrator import available, execute, execute_many
from universal_migrator.legacy.portable_regex import compile_fullmatch
from universal_migrator.portable import translate_modules
from universal_migrator.legacy.discover import migrate_discovered
from compiler_pipeline.native.semantic_core import SemanticError
from compiler_pipeline.native.ownership_extract import extract

JSON_SOURCE = '''from json import loads as parse, dumps
s = " [1, -2, -9223372036854775808, 9223372036854775807, -0] "
a: list[int] = parse(s)
print(dumps(a))
b = "[]"
v: list[int] = parse(b)
print(len(v))
c = " \\t-9223372036854775808\\n"
x: int = parse(c)
print(x)
d = "\\r true \\n"
y: bool = parse(d)
print(y)
s = '\\t"\\\\uD83D\\\\uDE00é\\\\t\\\\/\\\\\\\\\\\\u0041\\\\b\\\\f\\\\r\\\\n" '
w: str = parse(s)
print(dumps(w))
'''
CSV_SOURCE = '''import csv as c
from bisect import bisect_left, bisect_right
s = '" 1",-2,"3\\n",+4,5_0\\r\\n'
a = list(map(int, next(c.reader([s]))))
for i in range(len(a)):
    print(a[i])
s = "\\r\\n"
b = list(map(int,next(c.reader([s]))))
print(len(b))
xs = [-9223372036854775808,1,2,2,2,9223372036854775807]
print(bisect_left(xs,2))
print(bisect_right(xs,2))
print(bisect_left(xs,2,3,5))
print(bisect_right(xs,9223372036854775807))
'''
RANGE_SOURCE = '''def start() -> int:
    return 7
def stop() -> int:
    return -3
def step() -> int:
    return -2
for i in range(start(), stop(), step()):
    if i == 3:
        continue
    print(i)
for j in range(9223372036854775806, 9223372036854775807, 5):
    print(j)
for k in range(-9223372036854775807, -9223372036854775808, -5):
    print(k)
for l in range(0, -9223372036854775808, -9223372036854775808):
    print(l)
'''
COMPS = '''def value(x: int) -> int:
    print(x)
    return x * x
i = 77
x = [value(i) for i in range(5, 0, -1) if i % 2 == 1]
print(x[0])
print(x[-1])
print(i)
a = [i * j for i in [1, 2, 3] if i != 2 for j in range(i) if j > 0]
print(len(a))
print(a[0])
print(a[1])
b = [i+len([i for i in range(3) if i > 0]) for i in [4,5]]
print(b[0])
print(b[1])
print(i)
'''
PARALLEL = '''from concurrent.futures import ThreadPoolExecutor
def f(a: int, b: int) -> int:
    return a * 10 - b
with ThreadPoolExecutor(max_workers=4) as pool:
    x = list(pool.map(f, [1,2,3,4], [5,6,7]))
print(len(x))
print(x[0])
print(x[-1])
with ThreadPoolExecutor(max_workers=2) as pool:
    y = list(pool.map(f, [], [1,2]))
print(len(y))
'''
# Use actual PEP 695 source execution on Python >=3.12; on older
# interpreters compare to the equivalent typed reference output.
GENERIC = '''def first[T, U](a: T, b: U) -> T:
    v: T = a
    for i in range(1,3):
        v: T = a
    return v
def second[T, U](a: T,b: U) -> U:
    return b
print(first(7, True))
print(first("abc", 2))
print(second(2, "xyz"))
print(second(False, 9))
'''

class RoundThree(unittest.TestCase):
    def differential(self, source, *, expected=None, **options):
        jobs = [('ref', 'python', source)] if expected is None else []
        for target in LANGS:
            with self.subTest(target=target):
                code = translate_legacy(source, 'python', target, **options)
                self.assertEqual(code, translate_legacy(source, 'python', target, **options))
                if available(target):
                    jobs.append((target, target, code))
        results = execute_many(jobs)
        if expected is None:
            expected = results['ref']
        for target, actual in results.items():
            if target != 'ref':
                with self.subTest(target=target):
                    self.assertEqual(actual, expected)
    def test_dynamic_json(self): self.differential(JSON_SOURCE,rich=True)
    def test_csv_and_bisect(self): self.differential(CSV_SOURCE,rich=True)
    def test_stepped_ranges(self):
        self.differential(RANGE_SOURCE,rich=True)
        self.differential(RANGE_SOURCE,rich=True,optimize_ir=False)
    def test_comprehensions(self): self.differential(COMPS,advanced=True)
    def test_generic_specialization(self):
        self.differential(GENERIC,advanced=True,expected=None if sys.version_info >= (3,12) else '7\nabc\nxyz\n9\n')
    def test_parallel_zip_map(self): self.differential(PARALLEL,advanced=True)
    def test_regex_repetition(self):
        patterns=('a{0}','a{2,4}','(ab|c){2,3}','a{2,}','(?:a?){,3}','(?:ab{1,2}){2}','a{,}b','a{1,3}?')
        subjects=[''.join(t) for n in range(7) for t in itertools.product('abc',repeat=n)]
        for p in patterns:
            _,cl,tr,accept,width=compile_fullmatch(p)
            for text in subjects:
                state=0
                for char in text:
                    state=tr[state*width+cl[ord(char)]]
                    if state<0:break
                self.assertEqual(state>=0 and bool(accept[state]),re.fullmatch(p,text) is not None,(p,text))
        self.differential('from re import fullmatch\nprint(fullmatch("(ab|c){2,3}","abcab") is not None)\n',rich=True)
    def test_module_bindings(self):
        sources={'main':'import helper as h\nprint(h.f(8))\n','helper':'from math import gcd\ndef f(x: int) -> int:\n    return gcd(x,12)\n'}
        jobs = []
        for target in LANGS:
            code=translate_modules(sources,'main',target)
            if available(target):
                jobs.append((target, target, code))
        for target, actual in execute_many(jobs).items():
            with self.subTest(target=target):
                self.assertEqual(actual, '4\n')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';root.mkdir();(root/'pkg').mkdir();(root/'pkg'/'__init__.py').write_text('')
            (root/'main.py').write_text('import pkg.helper as h\nprint(h.f(18))\n')
            (root/'pkg'/'helper.py').write_text(sources['helper'])
            out=Path(d)/'out';report=migrate_discovered(root,out,'c','python',entry='main.py')
            self.assertEqual(set(report['inputs']),{'main','pkg','pkg.helper'})
            self.assertEqual(execute('c',(out/'main.c').read_text()),'6\n')
    def test_runtime_domain_failures(self):
        cases=[('s = "01"\na: int = j.loads(s)\n','json'),('s = "[1,]"\na: list[int] = j.loads(s)\n','json'),('s = \'"\\\\uD800"\'\na: str = j.loads(s)\n','json'),('s = "trueX"\na: bool = j.loads(s)\n','json'),('s = "1,2\\n3,4"\na = list(map(int,next(j.reader([s]))))\n','csv')]
        for text,module in cases:
            code=translate_legacy(f'import {module} as j\n'+text,'python','python',rich=True)
            result=subprocess.run([sys.executable,'-c',code],capture_output=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
        for source,mode in [('from math import gcd\ngcd = 3\n','rich'),('import missing\nprint(1)\n','rich'),('import json\ns="1"\nprint(json.loads(s))\n','rich'),('def f[T,U](a:T,b:U)->T:\n    return b\nprint(f(1,True))\n','advanced'),('from concurrent.futures import ThreadPoolExecutor\ndef f(x:int,y:int)->int:\n    print(x)\n    return x+y\nwith ThreadPoolExecutor(max_workers=2) as p:\n    a=list(p.map(f,[1],[2]))\n','advanced')]:
            with self.subTest(source=source),self.assertRaises(Unsupported):translate_legacy(source,'python','python',**{mode:True})
    @unittest.skipUnless(shutil.which('clang'),'Clang unavailable')
    def test_ownership_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'test.c'
            def analyze(body):
                path.write_text('#include <stdlib.h>\nvoid work(void) {\n'+body+'\n}\n')
                return extract(path,'work',trusted=True)
            safe=analyze('int *p=malloc(sizeof(int)); int *q=p; if(p != 0){*q=3; free(p);} else {q=0;}')
            self.assertEqual(safe['status'],'NO_ISSUE_IN_MODELED_EVENTS');self.assertFalse(safe['emission_authorized'])
            for body,expected in [('int *p=malloc(sizeof(int)); *p=1; free(p);','NULL_DEREFERENCE'),('int *p=malloc(sizeof(int)); if(p){free(p); *p=4;}','USE_AFTER_FREE'),('int *p=malloc(sizeof(int));','LOST_ALLOCATION'),('int *p=malloc(sizeof(int)); if(p){free(p); int *q=p;}','POINTER_COPY_AFTER_FREE')]:
                result=analyze(body);self.assertIn(expected,{x['code'] for x in result['diagnostics']});self.assertFalse(result['emission_authorized'])
            with self.assertRaises(SemanticError):analyze('int *p=malloc(sizeof(int)); p++; free(p);')
            with self.assertRaises(SemanticError):extract(path,'work')
            path.write_text('#include <stdlib.h>\nvoid work(void){int *p=malloc(sizeof(int));free(p);}\n')
            manifest=Path(d)/'ownership.json';manifest.write_text(json.dumps({'file':'test.c','function':'work'}));out=Path(d)/'out'
            result=subprocess.run([sys.executable,'migrator.py','native','ownership-source',d,str(manifest),str(out),'--trusted'],capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(json.loads((out/'migration-report.json').read_text())['emission_authorized'])

if __name__=='__main__':unittest.main()
