"""Regression tests for scope-aware binding and dependency propagation."""
from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_uir_projects import NODE, TSC, run
from universal_migrator.uir import nodes as ir
from universal_migrator.uir.binding import nearby_names
from universal_migrator.uir.closure import prune_to_exports
from universal_migrator.uir.emitters import emit_target
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import main, migrate_files, migrate_project, migrate_source
from universal_migrator.uir.typecheck import TypeInferencer, infer_types


# This suite explicitly exercises the optional correction path.
correct_source = partial(migrate_source, allow_corrections=True)
correct_project = partial(migrate_project, allow_corrections=True)


class BindingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "src"
        self.root.mkdir()

    def check(self, code, expected="42\n"):
        result = run(code, "python", self.root)
        self.assertEqual((result.returncode, result.stdout), (0, expected), result.stderr)

    def test_edit_boundaries(self):
        for spelling in ("amoutn", "amoun", "amounts", "amohnt", "Amount"):
            self.assertEqual(nearby_names(spelling, {"amount"}), ["amount"])
        for spelling in ("amount", "amnot", "ámount", "amt", "__amount"):
            self.assertEqual(nearby_names(spelling, {"amount"}), [])
        self.assertEqual(nearby_names("foo", {"food"}), [])
        large = {f"unrelated{i}" for i in range(2000)} | {"scale", "sale", "skale", "scales", "scalp"}
        self.assertEqual(nearby_names("scle", large), ["sale", "scale"])
        self.assertEqual(nearby_names("scela", large), [])
        self.assertEqual(nearby_names("sclae", large), ["scale"])

    def test_type_and_arity_evidence(self):
        source = ("def scale(number: int) -> int:\n return number * 2\n"
                  "def shale(word: str) -> str:\n return word\n"
                  "def stale(a, b):\n return a + b\n"
                  "def compute(value: int):\n return sale(value)\n"
                  "print(compute(21))")
        for optimize in (True, False):
            self.check(correct_source(source, "python", "python", optimize=optimize))
        self.check(correct_source(source.replace("sale(value)", "sale(value, 21)"), "python", "python"))
        with self.assertRaisesRegex(ValueError, "ambiguous.*did you mean scale, shale"):
            correct_source(source.replace("value: int", "value"), "python", "rust")
        with self.assertRaisesRegex(ValueError, "incompatible.*scale"):
            correct_source(source.replace("sale(value)", "sale(True)"), "python", "python")

    def test_exact_bindings_win(self):
        source = ("def scale(x):\n return 123\ndef sale(x):\n return x * 2\n"
                  "def helper(amount, amuont):\n return amuont\nprint(sale(helper(5, 21)))")
        self.check(correct_source(source, "python", "python"))
        self.assertFalse(parse_to_uir(source, "python").resolutions)
        self.assertFalse(parse_to_uir("from other import sale\ndef scale(x):\n return x\nsale(1)", "python").resolutions)
        with self.assertRaisesRegex(ValueError, "incompatible"):
            correct_source("def scale(x):\n return x\ndef test(scale):\n return sale(1)", "python", "rust")
        first, second = self.root / "one.py", self.root / "two.py"
        first.write_text("def scale(x):\n return 123\nprint(sale(21))")
        second.write_text("def sale(x):\n return x * 2")
        mod, code = migrate_files([first, second], "python", "python")
        self.assertFalse(mod.resolutions)
        self.check(code)

    def test_keyword_slots_and_rejections(self):
        fn = "def price(count, /, unit=7, *, factor):\n return count * unit * factor\n"
        self.check(correct_source(fn + "print(price(2, facotr=3))", "python", "python"))
        self.check(correct_source(fn + "print(price(2, factor=3, unit=7))", "python", "python"))
        for call in ("price(2)", "price(count=2, factor=3)", "price(2, 7, 3)",
                     "price(2, 7, unit=42, factor=3)", "price(2, factor=3, missing=1)",
                     "price(2, factor=3, factor=4)", "price(2, **opts)",
                     "price(2, factor=foo(), unit=bar())"):
            with self.subTest(call=call), self.assertRaises(ValueError):
                correct_source(fn + call, "python", "python")

    def test_linked_aliases_local_reads_and_reports(self):
        (self.root / "ops.py").write_text("def multiply(amount, scale=2):\n return amuont * scale\n")
        src = self.root / "app.py"
        original = ("import ops\nfrom ops import multiply as double\n"
                    "print(ops.mutliply(21))\nprint(dobule(21))\nprint(double(21, scael=2))")
        src.write_text(original)
        output = self.root.parent / "target.py"
        report = self.root.parent / "report.json"
        args = [str(self.root), "--allow-corrections", "--entry", "app.py", "--to", "python", "-o", str(output), "--report", str(report)]
        self.assertEqual(main(args), 0)
        self.assertEqual(src.read_text(), original)
        self.check(output.read_text(), "42\n" * 3)
        records = json.loads(report.read_text())["resolutions"]
        self.assertEqual([(r["source"], r["target"]) for r in records],
                         [("amuont", "amount"), ("mutliply", "multiply"), ("dobule", "double"), ("scael", "scale")])
        self.assertTrue(all(r["method"] == "identifier_correction" for r in records))
        saved = output.read_bytes(), report.read_bytes()
        src.write_text("def scale(x):\n return x\ndef shale(x):\n return x\nprint(sale(1))")
        self.assertEqual(main([*args, "--force"]), 2)
        self.assertEqual((output.read_bytes(), report.read_bytes()), saved)

    def test_library_slice_keeps_repair_candidates(self):
        (self.root / "lib.py").write_text("def times(x):\n return x * 2\n"
                                          "def compute(n):\n return tiems(n)\n"
                                          "def unused():\n yield 3\n")
        mod, code = correct_project(self.root, "lib.py", "python", exports=["compute"], include_main=False)
        self.assertEqual([f.name for f in mod.functions], ["times", "compute"])
        self.check(code + "\nprint(compute(21))")
        emit_target(mod, "javascript", include_main=False)
        self.assertEqual(len(mod.resolutions), 1)

    def test_math_and_shadowing(self):
        source = "import math as m\nprint(int(m.sqtr(1764)))"
        self.check(correct_source(source, "python", "python"))
        with self.assertRaisesRegex(ValueError, "shadowed"):
            correct_source("import math as m\ndef f(m):\n return m.sqtr(2)", "python", "java")
        self.assertFalse(parse_to_uir("import math\nprint(math.sqrt(4))", "python").resolutions)

    def test_static_projects(self):
        cases = [
            ("main.c", '#include "box.h"\nint main(){printf("%d\\n",tiwce(21));return 0;}',
             "box.h", "int twice(int x){return x*2;}"),
            ("main.cpp", '#include "box.hpp"\nint main(){printf("%d\\n",tiwce(21));return 0;}',
             "box.hpp", "int twice(int x){return x*2;}"),
            ("Main.java", "class Main { public static void main(String[] args) { System.out.println(Box.tiwce(21)); }}",
             "Box.java", "class Box { static long twice(long x) { return x*2; }}"),
            ("Program.cs", "using System; class Program { static void Main(string[] args) { Console.WriteLine(Box.Tiwce(21)); }}",
             "Box.cs", "class Box { public static long Twice(long x) { return x*2; }}"),
            ("main.rs", 'mod helper; fn main() { println!("{}", helper::tiwce(21)); }',
             "helper.rs", "pub fn twice(n: i64) -> i64 { n*2 }"),
        ]
        for name, text, dep, body in cases:
            with self.subTest(name):
                (self.root / name).write_text(text)
                (self.root / dep).write_text(body)
                mod, code = correct_project(self.root, name, "python")
                self.assertEqual(len(mod.resolutions), 1)
                self.check(code)

    @unittest.skipUnless(NODE and TSC, "requires Node and TypeScript")
    def test_script_binding(self):
        for lang in ("javascript", "typescript"):
            self.check(correct_source("function twice(n) { return n*2; } console.log(tiwce(21));", lang, "python"))


class DependencyTests(unittest.TestCase):
    def test_reverse_initializers_have_linear_work(self):
        class CountingInferencer(TypeInferencer):
            visits = 0

            def _infer_expr(self, expr, env):
                self.visits += 1
                return super()._infer_expr(expr, env)

        n = 1500
        mod = ir.UIRModule("m", "python", constants=[
            ir.UIRConst(f"v{i}", ir.T_ANY, ir.Var(f"v{i+1}") if i+1 < n else ir.Lit(ir.T_I64, 42))
            for i in range(n)
        ])
        solver = CountingInferencer(mod)
        solver.run()
        self.assertLessEqual(solver.visits, n * 3)
        self.assertTrue(all(c.ty == ir.T_I64 for c in mod.constants))
        code = emit_target(mod, "cpp")
        self.assertLess(code.index("v1499 ="), code.index("v0 ="))

    def test_branch_join_is_symmetric(self):
        for a, b, expected in [("1", "'hello'", ir.T_ANY), ("1", "2.5", ir.T_F64)]:
            for first, second in [(a, b), (b, a)]:
                source = f"def f(flag):\n if flag:\n  x={first}\n else:\n  x={second}\n return x"
                fn, = infer_types(parse_to_uir(source, "python")).functions
                self.assertEqual(fn.return_ty, expected)

    def test_numeric_reassignment_widens_storage_and_return(self):
        src = "def select(flag):\n x=2\n if flag:\n  x=3.5\n return x"
        fn, = infer_types(parse_to_uir(src, "python")).functions
        self.assertEqual((fn.body[0].ty, fn.return_ty), (ir.T_F64, ir.T_F64))

    def test_optimizer_stops_at_folded_return(self):
        src = "def answer():\n if True:\n  return 42\n return unused()"
        self.assertNotIn("unused()", correct_source(src, "python", "python"))
        self.assertIn("unused()", correct_source(src, "python", "python", optimize=False))

    def test_deep_scoped_method_closure_and_cycles(self):
        n = 1600
        methods = [ir.UIRFunc(f"f{i}", [], ir.T_I64, [ir.Return(ir.StaticCall("Ops", f"f{(i+1)%n}", []))],
                             is_static=True) for i in range(n)]
        unused = ir.UIRFunc("unused", [], ir.T_VOID, [], is_static=True)
        mod = ir.UIRModule("m", "python", structs=[ir.UIRStruct("Ops", [], static_methods=[*methods, unused])])
        pruned = prune_to_exports(mod, ["Ops.f0"])
        self.assertEqual(pruned.structs[0].static_methods, methods)
        self.assertEqual(len(prune_to_exports(mod, ["Ops", "Ops.f0"]).structs[0].static_methods), n + 1)
        self.assertEqual(len(mod.structs[0].static_methods), n + 1)

    def test_instance_and_constructor_dependencies(self):
        mod = parse_to_uir("class Box:\n def __init__(self):\n  self.init()\n def init(self):\n  pass\n"
                           " def run(self):\n  return self.helper()\n def helper(self):\n  return 42\n"
                           " def unused(self):\n  pass", "python")
        box, = prune_to_exports(mod, ["Box.run"]).structs
        self.assertEqual([f.name for f in box.methods], ["__init__", "init", "run", "helper"])
