"""Cross-implementation regression fixtures with independently executed oracles."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from universal_migrator.legacy.discover import migrate_discovered
from universal_migrator.errors import Unsupported
from migrator import LANGS, main, translate_legacy
from repository_engine.engine import analyze, plan
from test_migrator import available, execute
from universal_migrator.legacy.workspace import migrate_workspace_data
from pools import pool_size


class IntegratedProjectTests(unittest.TestCase):
    def test_declared_console_target_uses_package_layout_and_invokes_named_function(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / 'checkout'
            pkg = src / 'tools' / 'src' / 'pkg'
            pkg.mkdir(parents=True)
            (src / 'tools' / 'pyproject.toml').write_text(
                '[project.scripts]\ndemo = "pkg.app:start"\nother = "pkg.unrelated:main"\n')
            (pkg / '__init__.py').write_text('"""Package docstring."""\n')
            (pkg / 'app.py').write_text('from .helper import values\ndef start() -> None:\n'
                                       '    print(sum(values()))\n    return None\n'
                                       'if __name__ == "__main__":\n    print(99)\n')
            (pkg / 'helper.py').write_text('def values() -> list[int]:\n    return [20, 22]\n')
            (pkg / 'unrelated.py').write_text('import missing_dependency\n')
            expected = subprocess.check_output(
                [sys.executable, '-B', '-c', 'from pkg.app import start; raise SystemExit(start())'],
                cwd=pkg.parent, text=True)
            for language in LANGS:
                with self.subTest(language=language):
                    out = root / language
                    self.assertEqual(main(['repository', 'generate', str(src),
                                           'target:tools/pyproject.toml#demo', str(out),
                                           '--to', language, '--legacy-portable']), 0)
                    report = json.loads((out / 'migration.json').read_text(encoding='utf-8'))
                    self.assertEqual(set(report['inputs']), {'pkg', 'pkg.app', 'pkg.helper'})
                    self.assertEqual(report['status'], 'generated')
                    self.assertEqual(report['verification'], 'not executed')
                    self.assertEqual(report['migration_mode'], 'legacy-portable')
                    self.assertIn('tools/src/pkg/helper.py', (out / 'discovered-workspace.json').read_text())
                    if available(language):
                        self.assertEqual(execute(language, (out / report['output']).read_text(encoding='utf-8')), expected)
                    manifest = json.loads((out / 'discovered-workspace.json').read_text(encoding='utf-8'))
                    replay = migrate_workspace_data(src, manifest, root / ('replay-' + language), language, 'python')
                    self.assertEqual(replay['sha256'], report['sha256'])

    def test_console_status_and_unsupported_targets(self):
        from repository_engine.generate import generate_console

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / 'source'
            src.mkdir()
            (src / 'setup.cfg').write_text('[options.entry_points]\nconsole_scripts =\n'
                                          '  good = app:status\n  wrong = app:wrong\n'
                                          '  duplicate = app:status\n  duplicate = app:wrong\n'
                                          'gui_scripts =\n  gui = app:status\n')
            (src / 'app.py').write_text('def status() -> int:\n    return 23\n'
                                        'def wrong(n: int) -> int:\n    return n\n')
            out = root / 'out'
            report = generate_console(src, 'target:setup.cfg#good', out, 'python')
            expected = subprocess.run([sys.executable, '-c', 'from app import status; raise SystemExit(status())'],
                                      cwd=src, capture_output=True, check=False)
            actual = subprocess.run([sys.executable, out / report['output']], capture_output=True, check=False)
            self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                             (expected.returncode, expected.stdout, expected.stderr))
            for name, diagnostic in [('gui', 'console target'), ('duplicate', 'console target'),
                                     ('wrong', 'zero-argument')]:
                with self.subTest(name=name), self.assertRaisesRegex(Unsupported, diagnostic):
                    generate_console(src, 'target:setup.cfg#' + name, root / name, 'python')
                self.assertFalse((root / name).exists())

    def test_setuptools_entry_and_imported_list_reductions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / 'source'
            src.mkdir()
            (src / 'setup.cfg').write_text('[options.entry_points]\nconsole_scripts =\n  demo = app:main\n')
            (src / 'app.py').write_text(
                'import helpers as h\ndef main():\n    h.run()\n'
                'if __name__ == "__main__":\n    main()\n')
            (src / 'helpers.py').write_text(
                'from builtins import max as largest\ndef run():\n'
                '    a = [4, -7, 0, 9]\n    print(sum(a), min(a), largest(a))\n'
                '    print(any(a), all(a), sum([]), any([]), all([]))\n')
            (src / 'test_extra.py').write_text('import unavailable_dependency\n')
            target = next(p for p in plan(analyze(src)) if p['target'] == 'target:setup.cfg#demo')
            self.assertIn('file:helpers.py', target['candidate_files'])
            self.assertNotIn('file:test_extra.py', target['candidate_files'])
            expected = subprocess.check_output([sys.executable, '-B', str(src / 'app.py')], text=True)
            for lang in LANGS:
                with self.subTest(target=lang):
                    out = root / lang
                    report = migrate_discovered(src, out, lang, 'python')
                    self.assertEqual(set(report['inputs']), {'app', 'helpers'})
                    self.assertEqual(report['verification'], 'not executed')
                    code = (out / report['output']).read_text(encoding='utf8')
                    if available(lang):
                        self.assertEqual(execute(lang, code), expected)

    def test_builtin_binding_and_cache_isolation(self):
        def emit(source):
            return translate_legacy(source, 'python', 'python', rich=True)
        shadow = 'def sum(items: list[int]) -> int:\n    return 99\nprint(sum([1, 2]))\n'
        self.assertEqual(execute('python', emit(shadow)), '99\n')
        with self.assertRaises(Unsupported):
            emit('def f(sum: int) -> int:\n    return sum([1])\nprint(f(2))\n')
        sources = ['print(sum([1, 2]))\n', 'print(max([-2, -4]))\n'] * 4
        with ThreadPoolExecutor(pool_size(4)) as pool:
            actual = list(pool.map(emit, sources))
        self.assertEqual(actual, [emit(source) for source in sources])

    def test_generated_native_build_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / 'src'
            src.mkdir()
            (src / 'app.py').write_text('print(sum([20, 22]))\n')
            for target in ('c', 'cpp', 'rust'):
                with self.subTest(target=target):
                    out = root / target
                    migrate_discovered(src, out, target, 'python')
                    if target == 'rust':
                        if not shutil.which('cargo') or not available('rust'):
                            self.skipTest('Cargo or Rust native linker unavailable')
                        cmd = ['cargo', 'run', '--quiet', '--release', '--offline']
                    else:
                        if not shutil.which('cmake') or not available(target):
                            self.skipTest('CMake and native compiler required')
                        configure = ['cmake', '-S', '.', '-B', 'build']
                        if os.name == 'nt' and shutil.which('mingw32-make'):
                            configure += ['-G', 'MinGW Makefiles']
                        subprocess.run(configure, cwd=out, check=True, capture_output=True, timeout=60)
                        subprocess.run(['cmake', '--build', 'build'], cwd=out, check=True,
                                       capture_output=True, timeout=60)
                        cmd = [str(out / 'build' / ('program.exe' if os.name == 'nt' else 'program'))]
                    from compiler_pipeline.native_tools import msvc_rust_env
                    self.assertEqual(subprocess.check_output(cmd, cwd=out, text=True, timeout=60,
                                                             env=msvc_rust_env() if target == 'rust' else None), '42\n')
