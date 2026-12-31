"""Regression tests for the pinned feedback loop and reusable Python integer operation."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from compiler_pipeline.managed_frontend import jdk_launcher
from migrator import translate

BENCH = Path(__file__).resolve().parents[1] / 'benchmarks' / 'real_codebases'
sys.path.insert(0, str(BENCH))
try:
    from feedback import run, load_records, DEFAULTS
    from stages import behavior_stages, measure_embedded, run_cases
finally:
    sys.path.remove(str(BENCH))


class FeedbackTests(unittest.TestCase):
    def test_file_arguments_are_independent_and_included_in_observations(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            original = [sys.executable, '-c',
                        'import sys; from pathlib import Path; p = Path(sys.argv[1]); '
                        'print(p.stat().st_size); p.write_bytes(b"changed")']
            migrated = [sys.executable, '-c',
                        'import sys; from pathlib import Path; print(Path(sys.argv[1]).stat().st_size)']
            workload = {'cases': [['file:input'], ['file:input']], 'file_sizes': {'input': 2}}
            cases = run_cases(root, root, 'python', original, migrated, workload)
            self.assertEqual([case['status'] for case in cases], ['mismatch', 'mismatch'])
            for case in cases:
                self.assertEqual(case['differing_paths'], ['fixtures/input'])
                self.assertNotIn('original_stdout', case)
            for index in range(2):
                self.assertEqual((root / f'migrated-run-{index}/fixtures/input').read_bytes(), b'\0\0')

    def test_empty_workload_and_different_file_effects_cannot_pass(self):
        execution, equivalence = behavior_stages([])
        self.assertEqual((execution['status'], equivalence['status']), ('skipped', 'incomplete'))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / 'out'
            out.mkdir()
            before = [sys.executable, '-c', 'from pathlib import Path; Path("result").write_bytes(b"a")']
            after = [sys.executable, '-c', 'from pathlib import Path; Path("result").write_bytes(b"b")']
            cases = run_cases(root, out, 'python', before, after, {'cases': [[]], 'runtime_assets': {}})
            self.assertEqual(cases[0]['differing_paths'], ['result'])
            self.assertEqual(behavior_stages(cases)[1]['status'], 'failed')

    def test_runtime_assets_seed_independent_directories_for_each_execution(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'source'
            output = root / 'output'
            source.mkdir()
            output.mkdir()
            (source / 'input.txt').write_text('archive input', encoding='utf-8')
            script = source / 'demo.py'
            script.write_text('''from pathlib import Path
path = Path('data/input.txt')
print(path.read_text(encoding='utf-8'))
path.write_text('changed at runtime', encoding='utf-8')
''', encoding='utf-8')
            command = [sys.executable, '-B', str(script)]
            workload = {'cases': [[], []], 'runtime_assets': {'data/input.txt': 'input.txt'}}
            cases = run_cases(source, output, 'python', command, command, workload)
            self.assertEqual([case['status'] for case in cases], ['exact', 'exact'])
            self.assertEqual((source / 'input.txt').read_text(encoding='utf-8'), 'archive input')
            self.assertFalse((source / 'data').exists())
            self.assertEqual((output / 'migrated-run-1/data/input.txt').read_text(encoding='utf-8'), 'changed at runtime')

    def test_default_manifest(self):
        self.assertEqual(len(load_records(DEFAULTS)), 64)

    def test_generation_only_leaves_compilation_and_execution_unattempted(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            repo, rev = 'owner/example', 'a' * 40
            archive = cache / repo / (rev + '.zip')
            archive.parent.mkdir(parents=True)
            with zipfile.ZipFile(archive, 'w') as contents:
                contents.writestr('example/main.py', 'print(42)\n')
            record = {'repo': repo, 'commit': rev, 'language': 'python',
                      'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
            workloads = {repo: {'commit': rev, 'entry': 'main.py', 'entry_discovery': True}}
            scratch = cache / 'scratch'
            scratch.mkdir()
            with patch('stages.build', side_effect=AssertionError('unexpected build')), \
                 patch('feedback.run_original', side_effect=AssertionError('unexpected original execution')):
                report = run([record], cache, generate_discovery=True, scan_inventory=False, workloads=workloads,
                             work_directory=scratch)
            self.assertEqual(list(scratch.iterdir()), [])
            for key in ('stages', 'entry_discovery_stages'):
                target = report[key]['target_stages']
                self.assertEqual(target['translation'], {'passed': 5})
                for stage in ('compile', 'execution', 'equivalence'):
                    self.assertEqual(target[stage], {'skipped': 5})

    def test_archive_failures_do_not_hide_other_repositories(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            records = []
            for name, source in [('a', None), ('b', 'import os\nprint(1)\nprint(2)\n'), ('c', 'import os\nprint(3)\nlocal()\n')]:
                repo, rev = 'owner/' + name, 'a' * 40
                path = cache / repo / (rev + '.zip')
                digest = '0' * 64
                if source is not None:
                    path.parent.mkdir(parents=True)
                    with zipfile.ZipFile(path, 'w') as z:
                        z.writestr(name + '/main.py', source)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                records.append({'repo': repo, 'commit': rev, 'archive_sha256': digest, 'language': 'python'})
            report = run(records, cache)
            self.assertEqual(report, run(records, cache))
            self.assertEqual(report['repositories_scanned'], 2)
            self.assertEqual(report['repositories'][0]['status'], 'FAILED')
            first = report['top_50_per_language']['python'][0]
            self.assertEqual((first['symbol'], first['repository_count'], first['call_count']), ('print', 2, 3))
            self.assertEqual(first['evidence'][0]['files'][0]['path'], 'b/main.py')
            self.assertTrue(any(row['feature'] == 'import:os' and row['repository_count'] == 2 for row in report['feature_worklist']))

    def test_top_calls_tie_breaking_and_full_operation_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            repo, revision = 'owner/example', 'a' * 40
            archive = cache / repo / (revision + '.zip')
            archive.parent.mkdir(parents=True)
            with zipfile.ZipFile(archive, 'w') as contents:
                contents.writestr('example/main.py', 'pass\n')
            record = {'repo': repo, 'commit': revision, 'language': 'python',
                      'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
            calls = [{'language': 'python', 'mode': 'ast', 'binding': 'candidate',
                      'symbol': f'call_{i:02}', 'count': 1,
                      'catalog_candidates': [{'operation': 'last_operation'}] if i == 50 else []}
                     for i in range(50, -1, -1)]
            scan = {'api_rank': calls, 'failed': 0, 'attempted': 1, 'scanned': 1}

            with patch('feedback.scan_entries', return_value=scan):
                report = run([record], cache)

            leaders = report['top_50_per_language']
            self.assertEqual([row['symbol'] for row in leaders['python']],
                             [f'call_{i:02}' for i in range(50)])
            self.assertEqual(leaders['java'], [])
            self.assertEqual(report['operation_worklist'], [
                {'operation': 'last_operation', 'repository_count': 1,
                 'call_candidate_count': 1, 'repositories': [repo]},
            ])

    @unittest.skipUnless(importlib.util.find_spec('Cython') and shutil.which('gcc') and shutil.which('g++'),
                         'Cython and C/C++ compilers are required')
    def test_embedded_script_executes_the_same_argparse_workload(self):
        from universal_migrator.bridges.cython_backend import translate_script

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'source'
            source.mkdir()
            script = source / 'demo.py'
            script.write_text('''import argparse

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--value', required=True, type=int)
    value = parser.parse_args().value
    if value == 7:
        print(unknown_name)
    print(value)
''', encoding='utf-8')
            self.assertEqual(translate_script(script, 'c'), translate_script(script, 'c'))
            report = measure_embedded(source, root, {'entry': 'demo.py', 'normalize_usage_program': True,
                                                     'normalize_newlines': True, 'normalize_traceback': True,
                                                     'cases': [['--value', '-1'], ['--value=0'], ['--help'],
                                                               [], ['--value', 'bad'], ['--value', '7']]})
            self.assertEqual(report['parse']['status'], 'passed')
            for row in report['targets']:
                with self.subTest(target=row['target']):
                    for stage in ('translation', 'compile', 'execution', 'equivalence'):
                        self.assertEqual(row[stage]['status'], 'passed', row[stage])


class PortablePythonIntTests(unittest.TestCase):
    def test_runtime_differential(self):
        source = 'import sys\nprint(int(sys.argv[1]))\n'
        values = ['  +12  ', '\t-1_000\r', '0_0', '-0', '00012', '9223372036854775807', '-9223372036854775808',
                  '1__2', '_1', '1_', '+_1', '1 2', '', '  ', '+', '9223372036854775808', '-9223372036854775809']
        commands = {'python': (None, 'main.py'), 'c': ('gcc', 'main.c'), 'cpp': ('g++', 'main.cpp'),
                    'java': ('javac', 'Main.java'), 'rust': ('rustc', 'main.rs')}
        from compiler_pipeline.native_tools import msvc_rust_env, rust_linker_available
        for target, (tool, filename) in commands.items():
            if target == 'rust' and not rust_linker_available():
                continue
            if tool and not shutil.which(tool):
                continue
            with self.subTest(target=target), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                path = root / filename
                path.write_text(translate(source, 'python', target, legacy_portable=True), encoding='utf-8')
                if target == 'python': command = [sys.executable, str(path)]
                elif target == 'java':
                    subprocess.run([tool, filename], cwd=root, check=True, capture_output=True, timeout=30)
                    command = [jdk_launcher() or 'java', '-cp', str(root), 'Main']
                else:
                    subprocess.run([tool, filename, '-o', 'app'], cwd=root, check=True, capture_output=True, timeout=30,
                                   env=msvc_rust_env() if target == 'rust' else None)
                    command = [str(root / 'app')]
                for value in values:
                    with self.subTest(value=value):
                        actual = subprocess.run([*command, value], cwd=root, capture_output=True, text=True, timeout=10)
                        try:
                            expected = int(value)
                            if not -(2**63) <= expected < 2**63: raise OverflowError
                        except (ValueError, OverflowError):
                            self.assertNotEqual(actual.returncode, 0)
                        else:
                            self.assertEqual((actual.returncode, actual.stdout), (0, str(expected) + '\n'))
