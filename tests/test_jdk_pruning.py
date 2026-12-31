"""Tests for Ticket 2.5b (java-csharp JDK reachability pruning)."""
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

if java_csharp.csc() is None:
    raise unittest.SkipTest("no Roslyn csc compiler")

REPO_ROOT = Path(__file__).resolve().parent.parent
INTERVAL_MERGER = REPO_ROOT / "benchmarks" / "regression_holdout_v1" / "java" / "IntervalMerger.java"
BASELINE_JDK_LOC = 67_790
BASELINE_JDK_FILES = 511


class JdkReachabilityPruning(unittest.TestCase):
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

    def _run_both(
        self,
        src: Path,
        main: str,
        out_name: str,
        *,
        stdin: str | None = None,
    ) -> tuple[str, str, int, int, java_csharp.Migration]:
        out = self.root / out_name
        migration = java_csharp.migrate([src], out, main=main, use_daemon=False)
        exe = java_csharp.build(migration)
        home, _, _ = java_csharp.toolchain()
        cls_dir = java_csharp._compile_java(
            home, self.root, [src], (), None, 60, folder=f"{out_name}-java"
        )
        jvm = subprocess.run(
            [str(home / "bin" / "java"), "-Dfile.encoding=UTF-8", "-cp", str(cls_dir), main],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=30,
        )
        cs = subprocess.run(
            java_csharp.run_command(exe),
            input=stdin,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return (
            jvm.stdout.replace("\r\n", "\n"),
            cs.stdout.replace("\r\n", "\n"),
            jvm.returncode,
            cs.returncode,
            migration,
        )

    def test_interval_merger_pruning_budget_and_equivalence(self) -> None:
        blame_path = self.root / "blame.json"
        out = self.root / "im-out"
        with mock.patch.dict(os.environ, {"UMIG_BLAME": str(blame_path)}):
            migration = java_csharp.migrate(
                [INTERVAL_MERGER], out, main="IntervalMerger", use_daemon=False
            )

        jdk_files = sorted((out / "jdk").rglob("*.cs"))
        jdk_loc = sum(len(f.read_text(encoding="utf-8").splitlines()) for f in jdk_files)
        self.assertLessEqual(jdk_loc, 15_000, f"JDK LOC regressed: {jdk_loc} (baseline {BASELINE_JDK_LOC})")
        self.assertLess(len(jdk_files), 200, f"JDK files regressed: {len(jdk_files)} (baseline {BASELINE_JDK_FILES})")
        self.assertEqual(migration.report.get("traps"), {})

        blame = json.loads(blame_path.read_text(encoding="utf-8"))
        self.assertEqual(blame.get("reflection_triggers"), {})

        exe = java_csharp.build(migration)
        home, _, _ = java_csharp.toolchain()
        cls_dir = java_csharp._compile_java(
            home, self.root, [INTERVAL_MERGER], (), None, 60, folder="im-java"
        )
        jvm = subprocess.run(
            [str(home / "bin" / "java"), "-Dfile.encoding=UTF-8", "-cp", str(cls_dir), "IntervalMerger"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        cs = subprocess.run(
            java_csharp.run_command(exe),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(cs.stderr, "")
        self.assertEqual(cs.returncode, jvm.returncode)
        self.assertEqual(cs.stdout.replace("\r\n", "\n"), jvm.stdout.replace("\r\n", "\n"))

    def test_printstream_printf_formatter_and_floats_match_jvm(self) -> None:
        src = self._write(
            "FormatCheck.java",
            """
import java.io.ByteArrayOutputStream;
import java.io.PrintStream;
import java.util.Formatter;
import java.util.Locale;

public class FormatCheck {
    public static void main(String[] args) throws Exception {
        System.out.printf("n=%d s=%s%n", 42, "ok");
        System.out.printf(Locale.ROOT, "pi=%.2f%n", 3.14159);
        System.out.println(1.5f);
        System.out.println(2.75d);
        try (Formatter fmt = new Formatter(Locale.ROOT)) {
            fmt.format("%04d:%-5s", 7, "hi");
            System.out.println(fmt.toString());
        }
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        try (PrintStream ps = new PrintStream(baos, true, "UTF-8")) {
            ps.format("charset=%s", "utf8");
        }
        System.out.println(baos.toString("UTF-8"));
    }
}
""",
        )
        jvm_out, cs_out, jvm_rc, cs_rc, _ = self._run_both(src, "FormatCheck", "fmt-out")
        self.assertEqual(cs_rc, jvm_rc)
        self.assertEqual(cs_out, jvm_out)

    def test_object_streams_round_trip_matches_jvm(self) -> None:
        src = self._write(
            "SerCheck.java",
            """
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.ObjectInputStream;
import java.io.ObjectOutputStream;
import java.io.Serializable;
import java.util.ArrayList;
import java.util.Arrays;

public class SerCheck {
    static class Pair implements Serializable {
        private static final long serialVersionUID = 1L;
        final String name;
        final int value;
        Pair(String name, int value) { this.name = name; this.value = value; }
        @Override public String toString() { return name + "=" + value; }
    }
    public static void main(String[] args) throws Exception {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(baos)) {
            oos.writeObject(new Pair("alpha", 9));
            oos.writeObject(new ArrayList<>(Arrays.asList("x", "y")));
            oos.writeInt(12345);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(baos.toByteArray()))) {
            System.out.println(ois.readObject());
            System.out.println(ois.readObject());
            System.out.println(ois.readInt());
        }
    }
}
""",
        )
        jvm_out, cs_out, jvm_rc, cs_rc, _ = self._run_both(src, "SerCheck", "ser-out")
        self.assertEqual(cs_rc, jvm_rc)
        self.assertEqual(cs_out, jvm_out)

    def test_preconditions_out_of_bounds_messages_match_jvm(self) -> None:
        src = self._write(
            "BoundsCheck.java",
            """
import java.util.Objects;

public class BoundsCheck {
    public static void main(String[] args) {
        try { Objects.checkIndex(5, 3); } catch (IndexOutOfBoundsException e) { System.out.println(e.getMessage()); }
        try { Objects.checkFromToIndex(2, 5, 4); } catch (IndexOutOfBoundsException e) { System.out.println(e.getMessage()); }
        try { Objects.checkFromIndexSize(2, 3, 4); } catch (IndexOutOfBoundsException e) { System.out.println(e.getMessage()); }
    }
}
""",
        )
        jvm_out, cs_out, jvm_rc, cs_rc, _ = self._run_both(src, "BoundsCheck", "bounds-out")
        self.assertEqual(cs_rc, jvm_rc)
        self.assertEqual(cs_out, jvm_out)

    def test_system_in_and_classloader_work_when_used(self) -> None:
        src = self._write(
            "SysInLoaderCheck.java",
            """
public class SysInLoaderCheck {
    public static void main(String[] args) throws Exception {
        byte[] buf = new byte[4];
        int n = System.in.read(buf, 0, buf.length);
        System.out.println(n + ":" + new String(buf, 0, n, "UTF-8"));
        System.out.println(SysInLoaderCheck.class.getClassLoader() != null);
    }
}
""",
        )
        jvm_out, cs_out, jvm_rc, cs_rc, _ = self._run_both(
            src, "SysInLoaderCheck", "sysin-out", stdin="abcd"
        )
        self.assertEqual(cs_rc, jvm_rc)
        self.assertEqual(cs_out, jvm_out)


if __name__ == "__main__":
    unittest.main()
