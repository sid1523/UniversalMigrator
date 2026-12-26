"""Build and differentially test linked workspaces for all 30 directed language pairs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from stages import LANGUAGES, measure, run_original
from universal_migrator.io import json_bytes, write_new_file


INPUTS = (-7, 0, 21, 4611686018427387903)


def native_sources(language):
    suffix = 'c' if language == 'c' else 'cpp'
    preamble = '#include <inttypes.h>\n#include <stdio.h>\n' if language == 'c' else '#include <iostream>\n'
    def print_call(n):
        call = f'adjust({n}LL)'
        if language == 'c':
            return f'    printf("%" PRId64 "\\n", (int64_t)({call}));'
        return f'    std::cout << {call} << std::endl;'

    entry = f'app.{suffix}'
    return entry, {
        entry: preamble + '#include <ops/value.h>\nint main(void) {\n' + '\n'.join(map(print_call, INPUTS)) + '\n}\n',
        f'ops.{suffix}': '''#include <ops/value.h>
#define USE_LINEAR_RULE
#if 0
#error unreachable
#elif defined(USE_LINEAR_RULE)
int64_t adjust(int64_t n) {
    if (n < 0LL) { return -n; }
    return (2LL * n) + 1LL;
}
#else
#error unreachable
#endif
''',
        'include/ops/value.h': '''#ifndef MATRIX_VALUE_H
#define MATRIX_VALUE_H
#include <stdint.h>
int64_t adjust(int64_t n);
#endif
''',
    }, {'additional_sources': [f'ops.{suffix}'], 'include_dirs': ['include']}


def project(language):
    if language in ('c', 'cpp'):
        return native_sources(language)
    if language == 'python':
        calls = ''.join(f'    print(adjust({n}))\n' for n in INPUTS)
        return 'app.py', {
            'app.py': 'from ops import adjust\nif __name__ == "__main__":\n' + calls,
            'ops.py': 'def adjust(n: int) -> int:\n    if n < 0:\n        return -n\n    return 2 * n + 1\n',
        }, {}
    if language == 'java':
        calls = ''.join(f'        System.out.println(Ops.adjust({n}L));\n' for n in INPUTS)
        return 'client/App.java', {
            'client/App.java': 'package client;\nimport calc.Ops;\npublic class App {\n'
                               '    public static void main(String[] args) {\n' + calls + '    }\n}\n',
            'calc/Ops.java': 'package calc;\npublic class Ops {\n    private Ops() {}\n'
                             '    public static long adjust(long n) { return n < 0L ? -n : 2L * n + 1L; }\n}\n',
        }, {'additional_sources': ['calc/Ops.java'], 'main_class': 'client.App'}
    if language == 'rust':
        calls = ''.join(f'    println!("{{}}", calculate({n}i64));\n' for n in INPUTS)
        return 'app.rs', {
            'app.rs': 'mod ops;\nuse self::ops::{adjust as calculate};\nfn main() {\n' + calls + '}\n',
            'ops.rs': 'pub(crate) fn adjust(n: i64) -> i64 { if n < 0i64 { return -n; } 2i64 * n + 1i64 }\n',
        }, {}
    calls = ''.join(f'        Console.WriteLine(Ops.Adjust({n}L));\n' for n in INPUTS)
    return 'App.cs', {
        'App.cs': 'using System;\nusing Calc;\nnamespace Client;\nstatic class App {\n'
                  '    static void Main() {\n' + calls + '    }\n}\n',
        'Ops.cs': 'namespace Calc;\ninternal static class Ops {\n'
                  '    internal static long Adjust(long n) => n < 0L ? -n : 2L * n + 1L;\n}\n',
    }, {'additional_sources': ['Ops.cs']}


def evaluate(language, root):
    work = root / language
    source = work / 'source'
    entry, files, options = project(language)
    for name, data in files.items():
        file = source / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data, encoding='utf-8')
    if language != 'python':
        (source / 'unrelated.py').write_text('import unsupported_dependency\n', encoding='utf-8')
    workload = {'entry': entry, 'cases': [[]], 'normalize_newlines': True, **options}
    original, command = run_original(source, language, work, workload)
    return {'language': language, 'original': original,
            **measure(source, language, work, workload, original=command, entry=entry)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    if args.jobs < 1 or args.report.exists():
        parser.error('report must be a new file and jobs must be positive')
    with TemporaryDirectory(prefix='um-directions-', dir=args.report.resolve().parent) as directory:
        root = Path(directory)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            reports = list(pool.map(lambda language: evaluate(language, root), LANGUAGES))
    report = {'schema': 1, 'workload_inputs': INPUTS, 'sources': reports}
    write_new_file(args.report, json_bytes(report))
    passed = sum(target['equivalence']['status'] == 'passed' for source in reports for target in source['targets'])
    print(f'{passed}/{len(LANGUAGES) * (len(LANGUAGES) - 1)} directed workspace comparisons passed')
    return 0 if passed == len(LANGUAGES) * (len(LANGUAGES) - 1) else 1


if __name__ == '__main__':
    raise SystemExit(main())
