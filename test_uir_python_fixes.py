"""Python UIR unpacking and enumeration regressions."""
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from test_uir import _run_java, _run_python_code
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import migrate_source


class PythonLoweringTests(unittest.TestCase):
    def check_output(self, source, expected):
        code = migrate_source(source, "python", "python", use_cache=False)
        with TemporaryDirectory() as directory:
            proc = _run_python_code(code, Path(directory))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, expected)

    def test_unpack_literals(self):
        self.check_output(
            "a, *b, c = [1, 2, 3, 4]\nprint(a, b, c)\n"
            "*d, e = (5, 6)\nprint(d, e)\nf, *g = [7]\nprint(f, g)",
            "1 [2, 3] 4\n[5] 6\n7 []\n",
        )

    def test_chained_assignment_evaluates_once(self):
        self.check_output(
            "def sample() -> int:\n    print(42)\n    return 3\nx = y = sample()\n"
            "x = z = x + 1\nprint(x, y, z)",
            "42\n4 3 4\n",
        )

    def test_enumerate_start(self):
        for suffix, expected in [("", 2), (", 5", 7), (", start=-4", -2)]:
            with self.subTest(suffix=suffix):
                self.check_output(
                    f"for [i, v] in enumerate([3, 5, 7]{suffix}):\n"
                    "    if v == 5:\n        continue\n    print(i, v)\n    i = 99",
                    f"{expected - 2} 3\n{expected} 7\n",
                )

    @unittest.skipUnless(shutil.which("javac"), "requires JDK")
    def test_java_enumerate_continue(self):
        source = (
            "for i, v in enumerate([3, 7], start=-2):\n"
            "    if v == 3:\n        continue\n    print(i, v)"
        )
        with TemporaryDirectory() as directory:
            proc = _run_java(migrate_source(source, "python", "java", use_cache=False), Path(directory))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "-1 7\n")

    def test_invalid_arguments(self):
        for suffix in [", 1, start=3", ", 1.5", ", begin=2"]:
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "enumerate"):
                parse_to_uir(f"for i, v in enumerate([1]{suffix}):\n    print(i)", "python")

    def test_invalid_unpacking(self):
        for source in ["a, b = [1, 2, 3]", "a, *b, c = [1]", "a, *b, c = xs"]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_to_uir(source, "python")
