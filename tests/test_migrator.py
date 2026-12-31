"""Differential execution against original programs; no third-party libraries."""
import argparse, os, shutil, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from ctypes import c_long, c_void_p, sizeof
from functools import lru_cache
from pathlib import Path
from compiler_pipeline.managed_frontend import jdk_launcher
from compiler_pipeline.native_tools import msvc_rust_env, rust_linker_available
from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
from migrator import translate_legacy as translate, LANGS, Unsupported
from universal_migrator.io import json_bytes, write_new_file
from pools import pool_size

_EXEC_CACHE: dict[tuple[str, str], str] = {}
_EXEC_CACHE_LOCK = threading.Lock()
_DEFAULT_WORKERS = pool_size(4)

NATIVE_ABI = ('ILP32' if sizeof(c_void_p) == 4 else
              'LP64' if sizeof(c_long) == 8 else 'LLP64')

PY_CASES={
 'recursion': 'def fib(n: int) -> int:\n    if n <= 1:\n        return n\n    else:\n        return fib(n-1)+fib(n-2)\nprint(fib(10))\n',
 'division': 'x = -17\ny = 5\nprint(x // y)\nprint(x % y)\nprint(17 // -5)\nprint(17 % -5)\n',
 'loop': 'i = 0\ns = 0\nwhile i < 10:\n    if i % 2 == 0:\n        s = s + i\n    else:\n        s = s - i\n    i = i + 1\nprint(s)\n',
 'short_circuit': 'x = 0\nif x != 0 and 7 // x > 1:\n    print(9)\nelse:\n    print(42)\nif not (x != 0) or 7 // x > 1:\n    print(6)\n',
 'wide_integer': 'x = 3000000000\nprint(x * x)\nprint(-9223372036854775808)\n',
}

def source(lang,case):
    if lang=='python':return PY_CASES[case]
    rust=lang=='rust';java=lang=='java';csharp=lang=='csharp';typ='i64' if rust else 'long' if java or csharp else 'int64_t';suffix='i64' if rust else 'L' if java or csharp else 'LL'
    def n(x):return str(x)+suffix
    def decl(v,e):return f'let mut {v}: i64 = {e};' if rust else f'{typ} {v} = {e};'
    def pr(e):return f'println!("{{}}", {e});' if rust else f'System.out.println({e});' if java else f'Console.WriteLine({e});' if csharp else f'printf("%" PRId64 "\\n", (int64_t)({e}));'
    def cond(e):return e if rust else '('+e+')'
    funcs='';b=[]
    if case=='recursion':
        sig='fn fib(n: i64) -> i64' if rust else f'static {typ} fib({typ} n)'
        funcs=sig+' { if '+cond('n <= '+n(1))+' { return n; } else { return fib(n-'+n(1)+')+fib(n-'+n(2)+'); } }\n';b=[pr('fib('+n(10)+')')]
    elif case=='division':b=[decl('x',n(-17)),decl('y',n(5)),pr('x / y'),pr('x % y'),pr(n(17)+' / '+n(-5)),pr(n(17)+' % '+n(-5))]
    elif case=='loop':b=[decl('i',n(0)),decl('s',n(0)),f'while {cond("i < "+n(10))} {{ if {cond("i % "+n(2)+" == "+n(0))} {{ s = s + i; }} else {{ s = s - i; }} i = i + {n(1)}; }}',pr('s')]
    elif case=='short_circuit':b=[decl('x',n(0)),f'if {cond("x != "+n(0)+" && "+n(7)+" / x > "+n(1))} {{ {pr(n(9))} }} else {{ {pr(n(42))} }}',f'if {cond("!(x != "+n(0)+") || "+n(7)+" / x > "+n(1))} {{ {pr(n(6))} }}']
    elif case=='wide_integer':b=[decl('x',n(3000000000)),pr('x * x'),pr(n(-9223372036854775807)+' - '+n(1))]
    if rust:return funcs+'fn main() {\n'+'\n'.join(b)+'\n}\n'
    if java:return 'public class Main {\n'+funcs+'public static void main(String[] args) {\n'+'\n'.join(b)+'\n}\n}\n'
    if csharp:return 'using System;\npublic static class Program {\n'+funcs+'public static void Main(string[] args) {\n'+'\n'.join(b)+'\n}\n}\n'
    return '#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>\n'+funcs+'int main(void) {\n'+'\n'.join(b)+'\nreturn 0;\n}\n'

TOOLS = {'python': (sys.executable,), 'c': (os.environ.get('CC', 'gcc'),),
         'cpp': (os.environ.get('CXX', 'g++'),), 'java': ('javac', 'java'),
         'rust': ('rustc',), 'csharp': ('dotnet',)}
TEST_LANGS = LANGS
STANDARDS = {'c': '-std=c11', 'cpp': '-std=c++17'}
SOURCE_NAMES = {'python': 'main.py', 'c': 'main.c', 'cpp': 'main.cpp', 'java': 'Main.java',
                'rust': 'main.rs', 'csharp': 'Program.cs'}
LEAK_DETECTION_SUPPORTED = sys.platform.startswith('linux')  # Apple's compiler has no leak checker


@lru_cache(maxsize=None)
def csharp_sdk_available():
    if not shutil.which('dotnet'):
        return False
    info = subprocess.run(['dotnet', '--list-sdks'], capture_output=True, text=True, timeout=20)
    return info.returncode == 0 and any(line.startswith('10.') for line in info.stdout.splitlines())


def csharp_compiler():
    return shutil.which(os.environ.get('CSC', 'csc')) if os.name == 'nt' else None


@lru_cache(maxsize=None)
def available(lang):
    if lang == 'csharp':
        return csharp_sdk_available() or csharp_compiler() is not None
    if lang == 'rust':
        return rust_linker_available()
    if not all(shutil.which(tool) for tool in TOOLS[lang]):
        return False
    return True


def native_program(directory, name='program'):
    return directory / (name + '.exe' if os.name == 'nt' else name)


@lru_cache(maxsize=None)
def sanitizer_flags(lang, *sanitizers):
    if not available(lang):
        return ()
    flags = ('-fsanitize=' + ','.join(sanitizers),)
    if 'undefined' in sanitizers:
        flags += ('-fno-sanitize-recover=undefined',)
    if 'address' in sanitizers and os.name != 'nt':
        flags += ('-fno-pie', '-no-pie')
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        path = directory / SOURCE_NAMES[lang]
        path.write_text('int main(void) { return 0; }\n', encoding='utf-8')
        program = native_program(directory)
        compiled = subprocess.run([TOOLS[lang][0], STANDARDS[lang], *flags, str(path), '-o', str(program)],
                                  capture_output=True, timeout=20)
        if compiled.returncode:
            return ()
        tested = subprocess.run([str(program)], capture_output=True, timeout=20)
        return flags if tested.returncode == 0 else ()


def execute(lang, text):
    cache_key = (lang, text)
    with _EXEC_CACHE_LOCK:
        cached = _EXEC_CACHE.get(cache_key)
    if cached is not None:
        return cached
    with tempfile.TemporaryDirectory() as td:
        directory = Path(td)
        name = SOURCE_NAMES[lang]
        (directory / name).write_text(text, encoding='utf-8')

        def run(command):
            base_env = (msvc_rust_env() if lang == 'rust' else None) or os.environ
            return subprocess.run(command, cwd=directory, capture_output=True, encoding='utf-8', timeout=60,
                                  env={**base_env, 'PYTHONIOENCODING': 'utf-8'})

        def build(command):
            result = run(command)
            if result.returncode:
                raise RuntimeError('compile: ' + result.stdout + result.stderr)

        if lang == 'python':
            command = [sys.executable, name]
        elif lang == 'java':
            build(['javac', '-J-Xmx128m', '-J-XX:+UseSerialGC', '-J-XX:TieredStopAtLevel=1', '-encoding', 'UTF-8', name])
            command = [jdk_launcher() or 'java', '-Xmx64m', '-XX:TieredStopAtLevel=1', '-Dfile.encoding=UTF-8', '-cp', td, 'Main']
        elif lang == 'csharp':
            if csharp_sdk_available():
                (directory / PROJECT_FILE).write_text(PROJECT_TEXT, encoding='utf-8')
                build(['dotnet', 'build', PROJECT_FILE, '--configuration', 'Release', '--nologo', '--verbosity', 'quiet'])
                command = ['dotnet', str(directory / 'bin' / 'Release' / 'net10.0' / 'UniversalMigrator.dll')]
            else:
                program = native_program(directory)
                build([csharp_compiler(), '/nologo', '/codepage:65001', f'/out:{program}', name])
                command = [str(program)]
        else:
            program = native_program(directory)
            san = sanitizer_flags(lang, 'undefined') if lang != 'rust' else ()
            opt_flag = '-O1' if san else '-O0'
            flags = ['-C', 'overflow-checks=yes'] if lang == 'rust' else [STANDARDS[lang], opt_flag, *san]
            build([TOOLS[lang][0], *flags, name, '-o', str(program)])
            command = [str(program)]
        result = run(command)
        if result.returncode:
            raise RuntimeError('run: ' + result.stderr)
        out = result.stdout
    with _EXEC_CACHE_LOCK:
        if len(_EXEC_CACHE) < 1024:
            _EXEC_CACHE[cache_key] = out
    return out


def execute_many(jobs):
    """Execute (key, lang, text) triples in parallel and return {key: stdout}."""
    items = list(jobs)
    if not items:
        return {}
    if len(items) == 1:
        k, lang, text = items[0]
        return {k: execute(lang, text)}
    with ThreadPoolExecutor(max_workers=min(_DEFAULT_WORKERS, len(items))) as pool:
        futs = [(k, pool.submit(execute, lang, text)) for k, lang, text in items]
        return {k: fut.result() for k, fut in futs}

def one(job):
    s,t,c,ref=job;res={'source':s,'target':t,'case':c}
    try:
        original=source(s,c);generated=translate(original,s,t);res['deterministic']=generated==translate(original,s,t)
        if not res['deterministic']:raise RuntimeError('nondeterministic output')
        if ref is None or not available(t):res['status']='skip';res['reason']='source or target compiler missing'
        else:
            got=execute(t,generated);res['status']='pass' if got==ref else 'fail';res.update(expected=ref,actual=got)
    except Exception as e:res.update(status='fail',error=str(e))
    return res

REJECT=[('python','import os\n'),('python','print(unknown)\n'),('python','print(4 / 2)\n'),('python','if 1:\n    print(2)\n'),('python','if True:\n    a = 1\nprint(a)\n'),('python','def f(a: int) -> int:\n    pass\n'),('python','print(1 < 2 < 3)\n'),('python','print(9223372036854775808)\n'),('c','#define X 2\nint main(void) { return 0; }'),('c','int main(void) { int64_t x = 1; return 0; }'),('cpp','int main(void) { int64_t x = 1LL; if (x == 1LL) { int64_t x = 2LL; } return 0; }'),('java','public class Main { public static void main(String[] args) { long x = 1L; if (x == 1L) { long y = 2L; } System.out.println(y); } }'),('rust','fn main() { let mut x: i64 = 1i64; x = unknown; }')]

def report_path(argv):
    parser = argparse.ArgumentParser(description='Run differential checks.')
    parser.add_argument('--report', type=Path, help='write JSON evidence to a new file')
    return parser.parse_args(argv).report


def save_test_report(path, report):
    if path is not None:
        write_new_file(path, json_bytes(report))


def main(argv=None):
    report_destination = report_path(argv)
    refs={};errors=[]
    ref_jobs = [(s, c) for s in TEST_LANGS for c in PY_CASES]
    def _run_ref(item):
        s, c = item
        if not available(s):
            return s, c, None, None
        try:
            return s, c, execute(s, source(s, c)), None
        except Exception as e:
            return s, c, None, {'source': s, 'case': c, 'error': str(e)}
    with ThreadPoolExecutor(max_workers=_DEFAULT_WORKERS) as p:
        for s, c, val, err in p.map(_run_ref, ref_jobs):
            refs[s, c] = val
            if err is not None:
                errors.append(err)
        jobs=[(s,t,c,refs[s,c]) for s in TEST_LANGS for t in TEST_LANGS if s!=t for c in PY_CASES]
        results=list(p.map(one,jobs))
    rejections=[]
    for lang,code in REJECT:
        try:translate(code,lang,'python',scalar=True);ok=False
        except Unsupported:ok=True
        rejections.append({'source':lang,'input':code,'status':'pass' if ok else 'fail'})
    report={'toolchains':{l:available(l) for l in TEST_LANGS},'reference_errors':errors,'migration_tests':results,'rejection_tests':rejections}
    save_test_report(report_destination, report)
    print('Migration:',{k:sum(x['status']==k for x in results) for k in ['pass','fail','skip']});print('Deterministic:',sum(x.get('deterministic',False) for x in results),'/',len(results));print('Rejections:',sum(x['status']=='pass' for x in rejections),'/',len(rejections));print('Reference errors:',errors)
    for r in results:
        if r['status']=='fail':print(r)
    return int(bool(errors or any(r['status']=='fail' for r in results+rejections)))


import unittest as _unittest


class MigratorMatrixTests(_unittest.TestCase):
    def test_scalar_differential_matrix(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())
