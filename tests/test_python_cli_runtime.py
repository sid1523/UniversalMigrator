"""Exercise portable command-line operations through the public migration paths."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from universal_migrator.legacy.discover import migrate_discovered
from universal_migrator.legacy.frontend import Unsupported
from migrator import translate


class PythonCliRuntimeTests(unittest.TestCase):
    def test_discovery_preserves_help_status_and_last_file_selection(self):
        source = '''import os as files
import sys as command

def report(path):
    size = files.path.getsize(path)
    print(int(size / 2**3), "units")

if __name__ == "__main__":
    if len(command.argv) == 1:
        print("""usage:
choose a file""")
        command.exit(0)
    report(command.argv[-1])
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            upstream = root / 'source'
            upstream.mkdir()
            (upstream / 'app.py').write_text(source, encoding='utf-8')
            output = root / 'generated'
            migrate_discovered(upstream, output, 'python', 'python')
            data = root / 'data with spaces.txt'
            data.write_bytes(b'x' * 33)
            for argv, expected in (([], 'usage:\nchoose a file\n'),
                                   (['ignore this', str(data)], '4 units\n')):
                with self.subTest(argv=argv):
                    run = subprocess.run([sys.executable, str(output / 'main.py'), *argv],
                                         text=True, capture_output=True, check=True, timeout=15)
                    self.assertEqual(run.stdout, expected)
                    self.assertEqual(run.stderr, '')

    def test_print_evaluates_all_arguments_before_emitting_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / 'missing'
            generated = translate(f'import os\nprint("prefix", os.path.getsize({str(missing)!r}))\n',
                                  'python', 'python', legacy_portable=True)
            run = subprocess.run([sys.executable, '-c', generated], capture_output=True, timeout=15)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, b'')

    def test_rejects_unsupported_runtime_operations(self):
        sources = ('import argparse\n', 'import sys\nprint(sys.argv)\n',
                   'import os\nprint(os.listdir("folder"))\n',
                   'def guess(value):\n    print(value)\n',
                   'def guess(value):\n    print(value)\nguess(1)\nguess("different type")\n')
        for source in sources:
            with self.subTest(source=source), self.assertRaises(Unsupported):
                translate(source, 'python', 'python', rich=True, legacy_portable=True)

    def test_power_of_two_division_preserves_float_rounding(self):
        src = 'print(int(9007199254740995 / 2**1))\n'
        generated = translate(src, 'python', 'python', legacy_portable=True)
        run = subprocess.run([sys.executable, '-c', generated], capture_output=True, text=True,
                             check=True, timeout=15)
        self.assertEqual(run.stdout, f'{int(9007199254740995 / 2)}\n')

    def test_range_continues_and_optional_integer_is_checked(self):
        source = '''import sys
n = int(sys.argv[1])
x = None
__um_python_present_x = 0
for i in range(2, n):
    if i < 3:
        continue
    if n % i == 0:
        x = i
        break
if x is not None:
    print(x + __um_python_present_x)
else:
    sys.exit(sys.argv[0] + ": no factor")
'''
        with tempfile.TemporaryDirectory() as td:
            generated = Path(td) / 'generated.py'
            generated.write_text(translate(source, 'python', 'python', legacy_portable=True), encoding='utf-8')
            args = [sys.executable, str(generated)]
            found = subprocess.run([*args, '15'], capture_output=True, text=True, timeout=10)
            absent = subprocess.run([*args, '2'], capture_output=True, text=True, timeout=10)
            self.assertEqual((found.returncode, found.stdout, found.stderr), (0, '3\n', ''))
            self.assertEqual((absent.returncode, absent.stdout, absent.stderr),
                             (1, '', f'{generated}: no factor\n'))
        for invalid in ('x = None\nprint(x)\n',
                        'x = None\nif x is not None:\n    x = None\n    print(x)\n',
                        'for i in range(0):\n    print(i)\nprint(i)\n'):
            with self.subTest(invalid=invalid), self.assertRaises(Unsupported):
                translate(invalid, 'python', 'python', legacy_portable=True)


if __name__ == '__main__':
    unittest.main()
