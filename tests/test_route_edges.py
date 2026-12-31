"""Small programs aimed at silent wrong answers in the C -> Python, Rust -> Java and Python -> Java routes."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes.contract import RouteError
from pools import pool_size

FIXTURES = Path(__file__).resolve().parent / "fixtures"
JAVA = bool(shutil.which("javac") and shutil.which("java"))


class RouteEdgeTests(unittest.TestCase):
    def check(self, name: str, suffix: str) -> None:
        route = importlib.import_module(f"compiler_pipeline.{name}")
        programs = sorted((FIXTURES / name).glob(f"*{suffix}"))
        self.assertGreater(len(programs), 8)

        def run(source: Path) -> str:
            try:
                return "" if route.migrate([source], Path(tmp) / source.stem, compare=True, trusted=True)["comparison"]["matched"] else "differs"
            except RouteError as exc:
                return str(exc)

        with TemporaryDirectory() as tmp, ThreadPoolExecutor(pool_size(3)) as pool:
            for source, problem in zip(programs, pool.map(run, programs)):
                with self.subTest(source.stem):
                    self.assertEqual(problem, "")

    @unittest.skipUnless(shutil.which("gcc"), "requires gcc")
    def test_c_to_python(self):
        self.check("c_python", ".c")

    @unittest.skipUnless(shutil.which("rustc") and JAVA, "requires rustc and a JDK")
    def test_rust_to_java(self):
        self.check("rust_java", ".rs")

    @unittest.skipUnless(JAVA, "requires a JDK")
    def test_python_to_java(self):
        self.check("python_java", ".py")

    @unittest.skipUnless(shutil.which("gcc"), "requires gcc")
    def test_c_names_that_would_be_mixed_up_are_refused(self):
        from compiler_pipeline.c_python import migrate

        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "hide.c"
            source.write_text("int main(void) { int s = 0; for (int i = 0; i < 3; i++) { int i = 9; i++; s += i; } return s; }\n", encoding="utf-8")
            with self.assertRaisesRegex(RouteError, "hides the one that the loop counts with"):
                migrate([source], Path(tmp) / "out")

    @unittest.skipUnless(shutil.which("gcc"), "requires gcc")
    def test_c_writes_through_a_second_name_of_a_text_are_refused(self):
        from compiler_pipeline.c_python import migrate

        # Found on lemire/fastbase64: every write through p was dropped and the output still counted as compiled.
        for start in ("char *p = dest;", "char *p; p = dest;", "unsigned char *p = (unsigned char *)dest;"):
            for write in ("*p++ = 'x';", "p[0] = 'x';"):
                with self.subTest(start + write), TemporaryDirectory() as tmp:
                    source = Path(tmp) / "write.c"
                    source.write_text(f'#include <stdio.h>\nvoid put(char *dest) {{ {start} {write} }}\nint main(void) {{ char b[4] = "abc"; put(b); puts(b); return 0; }}\n', encoding="utf-8")
                    with self.assertRaisesRegex(RouteError, "the pointer p, which (writes into|walks one text)"):
                        migrate([source], Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
