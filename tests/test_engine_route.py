"""The shared engine harness: source checks, original runners and honest reports for every source language."""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes import engine_route as er

PROGRAMS = {
    "c": ("app.c", '#include <stdio.h>\nint twice(int x) { return x * 2; }\nint main(void) { printf("%d\\n", twice(21)); return 3; }\n',
          "int main(void) { return x; }\n", er.check_c, er.run_c_source, "gcc"),
    "cpp": ("app.cpp", '#include <iostream>\nint twice(int x) { return x * 2; }\nint main() { std::cout << twice(21) << "\\n"; return 0; }\n',
            "int main() { return x; }\n", er.check_cpp, er.run_cpp_source, "g++"),
    "rust": ("app.rs", 'fn twice(x: i32) -> i32 { x * 2 }\nfn main() { println!("{}", twice(21)); }\n',
             "fn main() { x; }\n", er.check_rust, er.run_rust_source, "rustc"),
}


def route(lang: str, **options) -> er.EngineRoute:
    check, runner = PROGRAMS[lang][3:5]
    return er.EngineRoute(source=lang, label=lang, schema="test-v1", frontend="test", check=check, run_source=runner, **options)


class EngineRouteTests(unittest.TestCase):
    def test_each_native_source_is_checked_translated_and_compared(self):
        for lang, (name, good, bad, *_, tool) in PROGRAMS.items():
            if not shutil.which(tool):
                continue
            with self.subTest(lang=lang), TemporaryDirectory() as tmp:
                source = Path(tmp) / name
                source.write_text(good, encoding="utf-8")
                report = er.migrate(route(lang), source, Path(tmp) / "out", target="python", compare=True, trusted=True)
                self.assertEqual((report["status"], report["proof"]), ("tested-only", False))
                source.write_text(bad, encoding="utf-8")
                with self.assertRaises(er.RouteError):
                    er.migrate(route(lang), source, Path(tmp) / "bad", target="python")
                saved = json.loads((Path(tmp) / "bad" / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "source_error")

    @unittest.skipUnless(shutil.which("gcc"), "needs gcc")
    def test_refusals_and_differences_are_not_successes(self):
        name, good = PROGRAMS["c"][:2]
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / name
            source.write_text(good, encoding="utf-8")

            def refuse(text, target):
                raise ValueError("app.c:1: not modelled")

            with self.assertRaisesRegex(er.RouteError, "app.c:1"):
                er.migrate(route("c", prepare=refuse), source, Path(tmp) / "no", target="python")
            self.assertEqual(json.loads((Path(tmp) / "no" / "report.json").read_text(encoding="utf-8"))["status"], "rejected")
            with self.assertRaisesRegex(er.RouteError, "outputs differ"):
                er.migrate(route("c", prepare=lambda text, target: text.replace("21", "22")), source, Path(tmp) / "diff",
                           target="python", compare=True, trusted=True)
            self.assertFalse((Path(tmp) / "diff").exists())
            with self.assertRaisesRegex(er.RouteError, "--trusted"):
                er.migrate(route("c"), source, Path(tmp) / "x", target="python", compare=True)

    @unittest.skipUnless(shutil.which("gcc"), "needs gcc")
    def test_header_and_second_unit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lib.h").write_text("int add(int a, int b);\n", encoding="utf-8")
            (root / "lib.c").write_text('#include "lib.h"\nint add(int a, int b) { return a + b; }\n', encoding="utf-8")
            (root / "app.c").write_text('#include <stdio.h>\n#include "lib.h"\nint main(void) { printf("%d\\n", add(2, 3)); return 0; }\n', encoding="utf-8")
            report = er.migrate(route("c"), [root / n for n in ("app.c", "lib.c", "lib.h")], root / "out", target="python",
                                compare=True, trusted=True)
            self.assertEqual(report["status"], "tested-only")


if __name__ == "__main__":
    unittest.main()
