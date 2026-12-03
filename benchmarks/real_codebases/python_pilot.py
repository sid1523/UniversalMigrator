"""Benchmark four pinned Python projects and their manually adapted cores."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from benchmark import benchmark, invoke, trial
from compiler_pipeline.managed_frontend import jdk_launcher
from fetch import sha256


CORPUS = Path(__file__).with_name('python-pilot.json')
TARGETS = ('c', 'cpp', 'java', 'rust', 'csharp')
CORES = {
    'FizzBuzz': """def fizzbuzz(i: int) -> int:
    if i % 3 == 0 and i % 5 == 0:
        return 15
    if i % 3 == 0:
        return 3
    if i % 5 == 0:
        return 5
    return 0
""",
    'python-script-best-practice': """def smallest_factor(n: int) -> int:
    i: int = 2
    while i < n:
        if n % i == 0:
            return i
        i += 1
    return n
""",
    'primes-python': """def add(a: int, b: int) -> int:
    return a + b

def is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n % 2 == 0:
        return n == 2
    i: int = 3
    while i <= n // i:
        if n % i == 0:
            return False
        i += 2
    return True
""",
    'basic-python-cli': """def whole_mib(bytes_size: int) -> int:
    return bytes_size // 1048576
""",
}


def output(command, work):
    result = invoke(command, work)
    if result.returncode:
        raise RuntimeError(f'{command[0]} exited {result.returncode}: {result.stderr.strip()}')
    return result.stdout.splitlines()


def cases(name, upstream, work):
    python = sys.executable
    if name == 'FizzBuzz':
        rows = []
        for n in (-3, 0, 1, 3, 6, 16, 31):
            expected = output([python, '-I', str(upstream), '--range', str(n)], work)
            rows.append((f'''i = 0
while i < {n}:
    label = fizzbuzz(i)
    if label == 15:
        print("FizzBuzz")
    elif label == 3:
        print("Fizz")
    elif label == 5:
        print("Buzz")
    else:
        print(i)
    i += 1''', expected))
        return rows
    if name == 'python-script-best-practice':
        return [(f'print(smallest_factor({n}))', output([python, '-I', str(upstream), str(n)], work))
                for n in (1, 2, 3, 4, 9, 16, 25, 37, 49, 77, 97, 121, 169, 221, 997)]
    if name == 'primes-python':
        # The original module only defines functions and imports standard-library modules.
        from runpy import run_path
        source = run_path(str(upstream))
        rows = [(f'print(add({a}, {b}))', [str(source['add'](a, b))])
                for a, b in ((0, 0), (1, 2), (-5, 5), (123, 456), (-10, -20), (2**40, -(2**39)))]
        rows += [(f'print(is_prime({n}))', [str(source['is_prime'](n))])
                 for n in (*range(-10, 102), 997, 1024, 104729)]
        rows += [(f'''i = 2
while i <= {n}:
    if is_prime(i):
        print(i)
    i += 1''', list(map(str, source['primes_up_to'](n))))
                 for n in (0, 1, 2, 10, 30, 200)]
        return rows
    rows = []
    sample = work / 'sample.bin'
    for size in (0, 1, 1048575, 1048576, 1048577, 2097151, 2097152, 5243011):
        with sample.open('wb') as stream:
            stream.truncate(size)
        expected = output([python, '-I', str(upstream), str(sample)], work)
        rows.append((f'print(whole_mib({size}))', [expected[0].split()[0]]))
    sample.unlink()
    return rows


def check_runtime(folder, target, expected):
    executable = 'program.exe' if sys.platform == 'win32' else 'program'
    native = {
        'c': ['gcc', '-std=c11', 'main.c', '-o', executable],
        'cpp': ['g++', '-std=c++17', 'main.cpp', '-o', executable],
        'rust': ['rustc', '--edition=2021', 'main.rs', '-o', executable],
    }
    try:
        if target in native:
            build = invoke(native[target], folder)
            if build.returncode:
                return {'status': 'link_failed', 'diagnostic': build.stderr.strip()[:2000]}
            command = [str(folder / executable)]
        elif target == 'java':
            command = [jdk_launcher() or 'java', '-cp', str(folder), 'Main']
        elif target == 'python':
            command = [sys.executable, '-I', str(folder / 'main.py')]
        else:
            command = ['dotnet', str(folder / 'bin/Debug/net10.0/UniversalMigrator.dll')]
        run = invoke(command, folder)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'status': 'unavailable', 'diagnostic': str(error)}
    if run.returncode:
        return {'status': 'run_failed', 'exit_code': run.returncode, 'diagnostic': run.stderr.strip()[:2000]}
    if run.stdout.splitlines() != expected:
        (folder / 'actual.txt').write_text(run.stdout, encoding='utf-8')
        return {'status': 'mismatch'}
    return {'status': 'matched', 'lines': len(expected)}


def adapted(record, work):
    name = record['repo'].split('/')[-1]
    folder = work / 'adapted'
    folder.mkdir()
    rows = cases(name, work / 'source' / record['entry'], folder)
    return run_adapted(name, folder, CORES[name], rows)


def run_adapted(name, folder, core, rows):
    lines, expected = [], []
    for index, (call, result) in enumerate(rows):
        marker = f'case {index}'
        lines.extend((f'print("{marker}")', call))
        expected.extend((marker, *result))
    source = folder / 'portable.py'
    source.write_text(core + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
    (folder / 'expected.txt').write_text('\n'.join(expected) + '\n', encoding='utf-8')
    if output([sys.executable, '-I', str(source)], folder) != expected:
        raise RuntimeError(f'The adapted Python core differs from upstream for {name}')
    results = []
    for target in TARGETS:
        destination = folder / target
        result = trial(source, 'python', target, 'rich', destination)
        if result.get('compile', {}).get('status') == 'passed':
            result['runtime'] = check_runtime(destination, target, expected)
        results.append(result)
    print(f"{name}: {sum(row.get('runtime', {}).get('status') == 'matched' for row in results)}/{len(TARGETS)} adapted targets matched", flush=True)
    return {'input_cases': len(rows), 'source_sha256': sha256(source), 'trials': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path, help='directory containing the checksum-bearing archives')
    parser.add_argument('work', type=Path, help='new directory for source, target artifacts and results')
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True)
    records = json.loads(CORPUS.read_text(encoding='utf-8'))
    results = []
    for record in records:
        directory = work / record['repo'].split('/')[-1]
        result = benchmark(record, args.cache.resolve(), directory)
        result['adapted'] = adapted(record, directory)
        results.append(result)
    (work / 'python-pilot-results.json').write_text(
        json.dumps({'platform': sys.platform, 'python': sys.version.split()[0],
                    'tools': {name: shutil.which(name) for name in ('gcc', 'g++', 'javac', 'java', 'rustc', 'dotnet')},
                    'repositories': results}, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
