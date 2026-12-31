"""Tests for Ticket 2.4 (cast & idiom cleanup) and Ticket 2.5a (UMIG_BLAME audit)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from compiler_pipeline import java_csharp
from compiler_pipeline.java_csharp import JavaCSharpError
from compiler_pipeline.java_csharp.idiomatic import REWRITE_LEVELS

if java_csharp.csc() is None:
    raise unittest.SkipTest("no Roslyn csc compiler")

REPO_ROOT = Path(__file__).resolve().parent.parent
INTERVAL_MERGER = REPO_ROOT / "benchmarks" / "regression_holdout_v1" / "java" / "IntervalMerger.java"


class JavaCSharpIdiomsAndBlame(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        try:
            java_csharp.toolchain()   # not on import: every pytest worker would start its own JVM at once
        except JavaCSharpError as error:
            raise unittest.SkipTest(str(error)) from error

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def _run_both(self, src: Path, main: str, out_name: str, *, idiomatic: bool = True) -> tuple[str, str, java_csharp.Migration]:
        out = self.root / out_name
        migration = java_csharp.migrate([src], out, main=main, idiomatic=idiomatic, use_daemon=False)
        exe = java_csharp.build(migration)
        home, _, _ = java_csharp.toolchain()
        cls_dir = java_csharp._compile_java(home, self.root, [src], (), None, 60, folder=f"{out_name}-java")
        jvm = subprocess.run(
            [str(home / "bin" / "java"), "-Dfile.encoding=UTF-8", "-cp", str(cls_dir), main],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        cs = subprocess.run(
            java_csharp.run_command(exe),
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        self.assertEqual(cs.stderr, "")
        return jvm.stdout.replace("\r\n", "\n"), cs.stdout.replace("\r\n", "\n"), migration

    def test_umig_blame_is_deterministic_and_does_not_alter_outputs(self) -> None:
        out_plain = self.root / "im-plain"
        out_blame_1 = self.root / "im-blame-1"
        out_blame_2 = self.root / "im-blame-2"
        blame_1 = self.root / "blame-1.json"
        blame_2 = self.root / "blame-2.json"

        with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "UMIG_BLAME"}, clear=True):
            m_plain = java_csharp.migrate([INTERVAL_MERGER], out_plain, main="IntervalMerger", use_daemon=False)
        with mock.patch.dict(os.environ, {"UMIG_BLAME": str(blame_1)}):
            m_b1 = java_csharp.migrate([INTERVAL_MERGER], out_blame_1, main="IntervalMerger", use_daemon=False)
        with mock.patch.dict(os.environ, {"UMIG_BLAME": str(blame_2)}):
            m_b2 = java_csharp.migrate([INTERVAL_MERGER], out_blame_2, main="IntervalMerger", use_daemon=False)

        self.assertTrue(blame_1.is_file())
        self.assertTrue(blame_2.is_file())
        # Blame JSON must be byte-identical across runs.
        b1_text = blame_1.read_text(encoding="utf-8")
        b2_text = blame_2.read_text(encoding="utf-8")
        self.assertEqual(b1_text, b2_text)

        # Canonical report.json and emitted .cs files must be untouched by UMIG_BLAME.
        self.assertEqual(
            (out_plain / "report.json").read_text(encoding="utf-8"),
            (out_blame_1 / "report.json").read_text(encoding="utf-8"),
        )
        self.assertEqual(m_plain.report, m_b1.report)
        self.assertEqual(m_plain.report, m_b2.report)
        self.assertEqual(
            (out_plain / "src" / "IntervalMerger.cs").read_text(encoding="utf-8"),
            (out_blame_1 / "src" / "IntervalMerger.cs").read_text(encoding="utf-8"),
        )

        # Validate blame tree structure after Ticket 2.5b JDK reachability pruning.
        blame_data = json.loads(b1_text)
        self.assertEqual(blame_data["version"], 1)
        self.assertLessEqual(blame_data["counts"]["runtime_lines"], 15000)
        self.assertIn("native-section", blame_data["edge_kind_counts"])
        self.assertIn("override", blame_data["edge_kind_counts"])
        self.assertEqual(blame_data["reflection_triggers"], {})
        self.assertTrue(blame_data["packages"])
        self.assertTrue(blame_data["top_files"])
        self.assertNotIn(
            "jdk/java/util/regex/Pattern.cs",
            [item["file"] for item in blame_data["top_files"]],
        )
        self.assertTrue(blame_data["top_files"][0]["blame_chain"])

    def test_interval_merger_redundant_casts_cleaned_and_agrees_with_jvm(self) -> None:
        jvm_out, cs_out, migration = self._run_both(INTERVAL_MERGER, "IntervalMerger", "im-idiom", idiomatic=True)
        self.assertEqual(cs_out, jvm_out)

        cs_text = (migration.directory / "src" / "IntervalMerger.cs").read_text(encoding="utf-8")
        # Provably unnecessary widening overload casts are eliminated.
        self.assertIn("new global::java.util.ArrayList(input)", cs_text)
        self.assertNotIn("(Collection)input", cs_text)
        self.assertIn("JavaSystem.@out.println(iv);", cs_text)
        self.assertNotIn("println((object)iv);", cs_text)
        # Required erased-generic checkcasts from object MUST remain!
        self.assertIn("((IntervalMerger.Interval)@out.get(", cs_text)
        self.assertIn("(IntervalMerger.Interval)merged.get(", cs_text)
        # final fields stay readonly.
        self.assertIn("public readonly int start;", cs_text)
        self.assertIn("public readonly int end;", cs_text)

        rw = migration.report["idiomatic_rewrites"]["rewrites"]
        self.assertEqual(list(rw.keys()), sorted(REWRITE_LEVELS.keys()))
        self.assertGreaterEqual(rw["redundant_typed_cast"]["count"], 2)
        self.assertEqual(rw["redundant_typed_cast"]["level"], "proved")

    def test_negative_casts_and_final_reflection_preserved(self) -> None:
        src = self._write(
            "CastGuards.java",
            (
                "import java.lang.reflect.Field;\n"
                "public class CastGuards {\n"
                "  static class Base { int v = 1; }\n"
                "  static class Sub extends Base { int w = 2; }\n"
                "  static class Holder { private final int x; Holder(int v) { this.x = v; } }\n"
                "  static class Shop { String f(Base b) { return \"shop-base\"; } String f(String s) { return \"shop-str\"; } }\n"
                "  static class SubShop extends Shop { String f(Sub s) { return \"sub\"; } }\n"
                "  static String pick(String s) { return \"str:\" + s; }\n"
                "  static String pick(Object o) { return \"obj\"; }\n"
                "  static String pickH(Base b) { return \"base\"; }\n"
                "  static String pickH(Object o) { return \"obj\"; }\n"
                "  static boolean id(boolean b) { return b ? true : false; }\n"
                "  static boolean inv(boolean b) { return b ? false : true; }\n"
                "  static int narrow(long x) { return (int) x; }\n"
                "  static byte trunc(int x) { return (byte) x; }\n"
                "  static double widen(int x) { return (double) x; }\n"
                "  public static void main(String[] args) throws Exception {\n"
                "    System.out.println(pick(\"a\") + \"|\" + pick((Object) \"a\"));\n"
                "    Sub s = new Sub();\n"
                "    System.out.println(pickH(s) + \"|\" + pickH((Object) s));\n"
                "    System.out.println(new SubShop().f((Base) s) + \"|\" + new SubShop().f(s));\n"
                "    System.out.println(id(true) + \"|\" + id(false) + \"|\" + inv(true) + \"|\" + inv(false));\n"
                "    System.out.println(narrow(5000000000L) + \"|\" + trunc(300) + \"|\" + widen(3));\n"
                "    int unboxed = Integer.valueOf(-5).intValue();\n"
                "    String raw = args.length > 0 ? \"arg\" : \"ok\";\n"
                "    String same = (String) raw;\n"
                "    System.out.println(unboxed + \"|\" + same);\n"
                "    Holder h = new Holder(7);\n"
                "    Field f = Holder.class.getDeclaredField(\"x\");\n"
                "    f.setAccessible(true);\n"
                "    f.setInt(h, 42);\n"
                "    System.out.println(h.x + \"|\" + f.getInt(h));\n"
                "  }\n"
                "}\n"
            ),
        )
        jvm_out, cs_out, migration = self._run_both(src, "CastGuards", "guards-idiom", idiomatic=True)
        self.assertEqual(cs_out, jvm_out)

        cs_text = (migration.directory / "src" / "CastGuards.cs").read_text(encoding="utf-8")
        # Overload-disambiguating casts must stay.
        self.assertIn("CastGuards.pick((object)\"a\")", cs_text)
        self.assertIn("CastGuards.pickH((object)s)", cs_text)
        self.assertIn("CastGuards.pickH((CastGuards.Base)s)", cs_text)
        # Numeric narrowing/widening casts must stay.
        self.assertIn("(int)x", cs_text)
        self.assertIn("(sbyte)x", cs_text)
        self.assertIn("(double)x", cs_text)
        # Boolean ternaries simplified cleanly.
        self.assertIn("return b;", cs_text)
        self.assertIn("return !b;", cs_text)
        # No double parens from boxing/unboxing simplification on negative literal.
        self.assertIn("int unboxed = (-5);", cs_text)
        self.assertNotIn("((-5))", cs_text)
        # Identity cast removed cleanly.
        self.assertIn("string same = raw;", cs_text)

        rw = migration.report["idiomatic_rewrites"]["rewrites"]
        self.assertEqual(rw["redundant_boolean_ternary"]["count"], 2)
        self.assertGreaterEqual(rw["redundant_typed_cast"]["count"], 1)
        self.assertEqual(rw["redundant_boxing_unboxing"]["count"], 1)


if __name__ == "__main__":
    unittest.main()
