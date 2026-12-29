"""Tests for toolchain discovery caching, helper build caching, and Z3 SMT caching."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline import smt
from compiler_pipeline.routes import javac_toolchain as jt
from compiler_pipeline.routes import roslyn_toolchain as rt
from compiler_pipeline.routes.contract import RouteError


def _make_fake_jdk(root: Path, *, with_src_zip: bool = True) -> tuple[Path, Path]:
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    javac_name = "javac.exe" if os.name == "nt" else "javac"
    java_name = "java.exe" if os.name == "nt" else "java"
    javac_exe = bin_dir / javac_name
    java_exe = bin_dir / java_name
    javac_exe.write_text("", encoding="utf-8")
    java_exe.write_text("", encoding="utf-8")
    if with_src_zip:
        lib_dir = root / "lib"
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / "src.zip").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    return javac_exe, java_exe


class JavacToolchainCachingTests(unittest.TestCase):
    def setUp(self) -> None:
        jt.clear_toolchain_cache()

    def tearDown(self) -> None:
        jt.clear_toolchain_cache()

    def test_find_jdk17_caches_probe_and_respects_which_and_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jdk1 = Path(tmp) / "jdk17-a"
            jdk2 = Path(tmp) / "jdk17-b"
            javac1, _ = _make_fake_jdk(jdk1)
            javac2, _ = _make_fake_jdk(jdk2)

            fake_ver = subprocess.CompletedProcess(
                ["java", "-version"], 0, "", 'openjdk version "17.0.10" 2024-01-16\n'
            )

            with mock.patch.object(jt.shutil, "which", return_value=str(javac1)), \
                 mock.patch.object(jt.subprocess, "run", return_value=fake_ver) as mock_run:
                home_a, ver_a = jt.find_jdk17()
                home_b, ver_b = jt.find_jdk17()
                home_c, ver_c = jt.find_jdk17()
                self.assertEqual(home_a, jdk1.resolve())
                self.assertEqual((home_a, ver_a), (home_b, ver_b))
                self.assertEqual((home_a, ver_a), (home_c, ver_c))
                # Subprocess probe only executed once across repeated calls.
                self.assertEqual(mock_run.call_count, 1)

            # Monkeypatching shutil.which to a different JDK immediately misses cache.
            with mock.patch.object(jt.shutil, "which", return_value=str(javac2)), \
                 mock.patch.object(jt.subprocess, "run", return_value=fake_ver) as mock_run2:
                home2, _ = jt.find_jdk17()
                self.assertEqual(home2, jdk2.resolve())
                self.assertEqual(mock_run2.call_count, 1)

            # Monkeypatching PATH changes the cache key and triggers a fresh probe.
            with mock.patch.dict(os.environ, {"PATH": str(jdk1 / "bin")}), \
                 mock.patch.object(jt.shutil, "which", return_value=str(javac1)), \
                 mock.patch.object(jt.subprocess, "run", return_value=fake_ver) as mock_run3:
                jt.find_jdk17()
                jt.find_jdk17()
                self.assertEqual(mock_run3.call_count, 1)

            # Monkeypatching shutil.which to None immediately raises RouteError.
            with mock.patch.object(jt.shutil, "which", return_value=None):
                with self.assertRaises(RouteError):
                    jt.find_jdk17()

    def test_compile_helper_jar_avoids_rereading_sources_on_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jdk_home = Path(tmp) / "jdk17"
            _make_fake_jdk(jdk_home)
            src = Path(tmp) / "Helper.java"
            src.write_text("public class Helper {}\n", encoding="utf-8")
            cache_dir = Path(tmp) / "cache"

            def fake_run(cmd, **_kwargs):
                out_idx = cmd.index("-d") + 1
                out_dir = Path(cmd[out_idx])
                (out_dir / "Helper.class").write_bytes(b"\xca\xfe\xba\xbe")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(jt.subprocess, "run", side_effect=fake_run) as mock_run:
                jar1 = jt.compile_helper_jar(jdk_home, [src], cache_dir, jar_name="helper.jar")
                self.assertTrue(jar1.is_file())
                self.assertEqual(mock_run.call_count, 1)

                # Second call with unchanged stat must not re-read source bytes or re-invoke javac.
                with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected disk read")):
                    jar2 = jt.compile_helper_jar(jdk_home, [src], cache_dir, jar_name="helper.jar")
                self.assertEqual(jar1, jar2)
                self.assertEqual(mock_run.call_count, 1)

                # If the cached JAR is deleted on disk, compile_helper_jar detects and rebuilds it.
                jar1.unlink()
                jar1.parent.rmdir()
                jar3 = jt.compile_helper_jar(jdk_home, [src], cache_dir, jar_name="helper.jar")
                self.assertTrue(jar3.is_file())
                self.assertEqual(mock_run.call_count, 2)


class RoslynToolchainCachingTests(unittest.TestCase):
    def setUp(self) -> None:
        rt.clear_roslyn_cache()

    def tearDown(self) -> None:
        rt.clear_roslyn_cache()

    def _make_fake_dotnet_tree(self, root: Path) -> tuple[Path, str]:
        dotnet_exe = root / "dotnet"
        dotnet_exe.parent.mkdir(parents=True, exist_ok=True)
        dotnet_exe.write_text("fake-dotnet", encoding="utf-8")
        ver, tfm = "10.0.100", "net10.0"
        bincore = root / "sdk" / ver / "Roslyn" / "bincore"
        bincore.mkdir(parents=True, exist_ok=True)
        for dll in ("csc.dll", "Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll"):
            (bincore / dll).write_bytes(b"MZ")
        ref_dir = root / "packs" / "Microsoft.NETCore.App.Ref" / ver / "ref" / tfm
        ref_dir.mkdir(parents=True, exist_ok=True)
        (ref_dir / "System.Runtime.dll").write_bytes(b"MZ")
        fake_out = f"{ver} [{root / 'sdk'}]\n"
        return dotnet_exe, fake_out

    def test_list_dotnet_sdks_and_find_csc_caching_and_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dotnet"
            dotnet_exe, fake_out = self._make_fake_dotnet_tree(root)
            fake_run = subprocess.CompletedProcess([str(dotnet_exe), "--list-sdks"], 0, fake_out, "")

            with mock.patch.dict(os.environ, {"UMIG_DOTNET": str(dotnet_exe)}, clear=False), \
                 mock.patch.object(rt.subprocess, "run", return_value=fake_run) as mock_run:
                os.environ.pop("UMIG_CSC", None)
                self.assertEqual(rt.find_dotnet(), str(dotnet_exe))

                sdks1 = rt.list_dotnet_sdks()
                sdks2 = rt.list_dotnet_sdks()
                self.assertEqual(sdks1, sdks2)
                self.assertEqual(len(sdks1), 1)
                self.assertEqual(sdks1[0][0], "10.0.100")
                # --list-sdks subprocess only ran once.
                self.assertEqual(mock_run.call_count, 1)

                # find_dotnet_roslyn and find_csc reuse the cached SDK probe.
                with mock.patch.object(rt, "find_framework_csc", return_value=None):
                    dn1 = rt.find_dotnet_roslyn()
                    dn2 = rt.find_dotnet_roslyn()
                    self.assertIsNotNone(dn1)
                    self.assertEqual(dn1, dn2)
                    csc1 = rt.find_csc()
                    csc2 = rt.find_csc()
                    self.assertEqual(csc1, csc2)
                    self.assertEqual(csc1[0], str(dotnet_exe))
                    self.assertTrue(csc1[1].endswith("csc.dll"))
                    self.assertEqual(mock_run.call_count, 1)

            # UMIG_CSC override immediately takes precedence over cached find_csc / find_framework_csc.
            fake_csc = str(Path(tmp) / "custom-csc.exe")
            with mock.patch.dict(os.environ, {"UMIG_CSC": fake_csc}, clear=False):
                self.assertEqual(rt.find_framework_csc(), [fake_csc])
                self.assertEqual(rt.find_csc(), [fake_csc])

            # UMIG_DOTNET override to a second dotnet binary is respected immediately.
            root2 = Path(tmp) / "dotnet2"
            dotnet_exe2, fake_out2 = self._make_fake_dotnet_tree(root2)
            fake_run2 = subprocess.CompletedProcess([str(dotnet_exe2), "--list-sdks"], 0, fake_out2, "")
            with mock.patch.dict(os.environ, {"UMIG_DOTNET": str(dotnet_exe2)}, clear=False), \
                 mock.patch.object(rt.subprocess, "run", return_value=fake_run2) as mock_run2:
                self.assertEqual(rt.find_dotnet(), str(dotnet_exe2))
                sdks_other = rt.list_dotnet_sdks()
                self.assertEqual(sdks_other[0][1], root2 / "sdk")
                self.assertEqual(mock_run2.call_count, 1)

    def test_compile_roslyn_tool_avoids_rereading_source_on_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dotnet"
            dotnet_exe, fake_out = self._make_fake_dotnet_tree(root)
            src_cs = Path(tmp) / "Tool.cs"
            src_cs.write_text("class Program { static void Main() {} }\n", encoding="utf-8")
            cache_dir = Path(tmp) / "roslyn-cache"

            def fake_subproc(cmd, **_kwargs):
                if "--list-sdks" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, fake_out, "")
                out_arg = next(a for a in cmd if a.startswith("-out:"))
                Path(out_arg.removeprefix("-out:")).write_bytes(b"MZ")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            env_patch = {"UMIG_DOTNET": str(dotnet_exe)}
            with mock.patch.dict(os.environ, env_patch, clear=False), \
                 mock.patch.object(rt.subprocess, "run", side_effect=fake_subproc) as mock_run:
                os.environ.pop("UMIG_CSC", None)
                res1 = rt.compile_roslyn_tool(src_cs, cache_dir)
                self.assertTrue(Path(res1[2][-1]).is_file())
                calls_after_first = mock_run.call_count

                # Second call with unchanged source stat must not re-read source bytes or recompile.
                with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected disk read")):
                    res2 = rt.compile_roslyn_tool(src_cs, cache_dir)
                self.assertEqual(res1, res2)
                self.assertEqual(mock_run.call_count, calls_after_first)


class SmtZ3CachingTests(unittest.TestCase):
    def setUp(self) -> None:
        smt.clear_z3_cache()

    def tearDown(self) -> None:
        smt.clear_z3_cache()

    @unittest.skipUnless(smt.find_z3_library(), "Z3 shared library required")
    def test_z3_cdll_bound_once_and_queries_memoized_soundly(self) -> None:
        smt.clear_z3_cache()
        real_cdll = smt.C.CDLL
        cdll_calls = 0

        def counting_cdll(name):
            nonlocal cdll_calls
            cdll_calls += 1
            return real_cdll(name)

        q_unsat = (
            "(set-option :timeout 1000)\n"
            "(set-logic QF_BV)\n"
            "(declare-const v0 (_ BitVec 32))\n"
            "(assert (not (= (bvadd v0 (_ bv0 32)) v0)))\n"
            "(check-sat)"
        )
        q_sat_a = (
            "(set-option :timeout 1000)\n"
            "(set-logic QF_BV)\n"
            "(declare-const v0 (_ BitVec 32))\n"
            "(assert (not (= (bvadd v0 (_ bv1 32)) v0)))\n"
            "(check-sat)"
        )
        q_sat_b = (
            "(set-option :timeout 1000)\n"
            "(set-logic QF_BV)\n"
            "(declare-const v0 (_ BitVec 32))\n"
            "(assert (= v0 (_ bv42 32)))\n"
            "(check-sat)"
        )
        q_bad = "(set-option :timeout 1000)\n(set-logic QF_BV)\n(assert (not-a-valid-op v0))\n(check-sat)"

        with mock.patch.object(smt.C, "CDLL", side_effect=counting_cdll):
            r_unsat = smt.run_z3(q_unsat)
            r_sat_a = smt.run_z3(q_sat_a)
            r_sat_b = smt.run_z3(q_sat_b)
            r_bad = smt.run_z3(q_bad)

            # Distinct queries return exact distinct outcomes.
            self.assertEqual(r_unsat, "unsat")
            self.assertTrue(r_sat_a.startswith("sat\n"))
            self.assertTrue(r_sat_b.startswith("sat\n"))
            self.assertIn("#x0000002a", r_sat_b)
            self.assertEqual(r_bad, "error")
            # CDLL loaded and bound exactly ONCE across all distinct queries.
            self.assertEqual(cdll_calls, 1)

            # Repeated identical queries hit the memo cache and are dramatically faster.
            t0 = time.perf_counter()
            for _ in range(200):
                self.assertEqual(smt.run_z3(q_unsat), "unsat")
                self.assertEqual(smt.run_z3(q_sat_b), r_sat_b)
            cached_elapsed = time.perf_counter() - t0
            self.assertLess(cached_elapsed, 0.25)
            self.assertEqual(cdll_calls, 1)

            info = smt._run_z3_cached.cache_info()
            self.assertGreaterEqual(info.hits, 400)
            self.assertEqual(info.misses, 4)

    @unittest.skipUnless(smt.find_z3_library(), "Z3 shared library required")
    def test_verify_distinct_expressions_and_monkeypatched_missing_library(self) -> None:
        profile = core.SemanticProfile("c")
        u32 = core.IntegerType(32, False)
        x = core.Expr("parameter", u32, value="x")
        zero = core.Expr("literal", u32, value=0)
        one = core.Expr("literal", u32, value=1)
        params = (core.Parameter("x", u32),)

        eq_res = smt.verify(core.Expr("add", u32, (x, zero)), x, params, profile)
        ce_res = smt.verify(core.Expr("add", u32, (x, one)), x, params, profile)
        self.assertEqual(eq_res["status"], "equivalent")
        self.assertEqual(ce_res["status"], "counterexample")
        self.assertIn("model", ce_res)

        # Monkeypatching find_z3_library to None must bypass cache and report unavailable.
        with mock.patch.object(smt, "find_z3_library", return_value=None):
            self.assertIsNone(smt.run_z3(eq_res["query"]))
            unavail = smt.verify(core.Expr("add", u32, (x, zero)), x, params, profile)
            self.assertEqual(unavail["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
