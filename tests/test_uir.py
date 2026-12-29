"""Comprehensive unit, regression, and differential tests for universal_migrator.uir."""
from __future__ import annotations

from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from migrator import main as migrator_main, translate_universal
from universal_migrator.uir import nodes as uir_nodes
from universal_migrator.uir.closure import prune_to_exports
from universal_migrator.uir.emitters import EMITTERS, emit_target
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.optimizer import optimize_uir
from universal_migrator.uir.pipeline import main as uir_main, merge_modules, migrate_files, migrate_source
from universal_migrator.uir.typecheck import infer_types
from pools import pool_size

_SOURCES = {
    "python": (
        "def add_one(x: int) -> int:\n"
        "    return x + 1\n"
        "print(add_one(41))\n"
    ),
    "c": (
        "#include <stdio.h>\n"
        "#include <stdint.h>\n"
        "int64_t add_one(int64_t x) { return x + 1; }\n"
        "int main(void) { printf(\"%lld\\n\", (long long)add_one(41)); return 0; }\n"
    ),
    "cpp": (
        "#include <iostream>\n"
        "#include <cstdint>\n"
        "int64_t add_one(int64_t x) { return x + 1; }\n"
        "int main() { std::cout << add_one(41) << \"\\n\"; return 0; }\n"
    ),
    "java": (
        "public class Main {\n"
        "    static long add_one(long x) { return x + 1L; }\n"
        "    public static void main(String[] args) {\n"
        "        System.out.println(add_one(41L));\n"
        "    }\n"
        "}\n"
    ),
    "rust": (
        "fn add_one(x: i64) -> i64 { x + 1 }\n"
        "fn main() { println!(\"{}\", add_one(41)); }\n"
    ),
    "csharp": (
        "using System;\n"
        "class Program {\n"
        "    static long add_one(long x) { return x + 1L; }\n"
        "    static void Main(string[] args) {\n"
        "        Console.WriteLine(add_one(41L));\n"
        "    }\n"
        "}\n"
    ),
}


def _run_python_code(code: str, tmp: Path, name: str = "prog.py", args: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    p = tmp / name
    p.write_text(code, encoding="utf-8")
    py_compile.compile(str(p), doraise=True)
    return subprocess.run([sys.executable, str(p), *(args or [])], capture_output=True, text=True, timeout=15)


def _run_c_or_cpp(code: str, tmp: Path, *, is_cpp: bool, args: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    compiler = shutil.which("g++" if is_cpp else "gcc")
    assert compiler is not None
    src = tmp / ("prog.cpp" if is_cpp else "prog.c")
    exe = tmp / ("prog_cpp.exe" if sys.platform == "win32" else "prog_cpp")
    src.write_text(code, encoding="utf-8")
    flags = ["-std=c++17"] if is_cpp else ["-std=c11"]
    subprocess.run([compiler, *flags, str(src), "-lm", "-o", str(exe)], check=True, capture_output=True, text=True, timeout=30)
    return subprocess.run([str(exe), *(args or [])], capture_output=True, text=True, timeout=15)


def _run_java(code: str, tmp: Path, args: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    javac = shutil.which("javac")
    assert javac is not None
    sibling_java = Path(javac).with_name("java.exe" if sys.platform == "win32" else "java")
    java = str(sibling_java) if sibling_java.is_file() else shutil.which("java")
    assert java is not None
    src = tmp / "Main.java"
    src.write_text(code, encoding="utf-8")
    subprocess.run([javac, str(src)], check=True, capture_output=True, text=True, timeout=30)
    return subprocess.run([java, "-cp", str(tmp), "Main", *(args or [])], capture_output=True, text=True, timeout=15)


class UIRSmokeAndRegressionTests(unittest.TestCase):
    def test_core_direction_matrix_emission(self):
        self.assertEqual(set(EMITTERS), {"python", "c", "cpp", "java", "rust", "csharp", "javascript", "typescript"})
        for src_lang, src in _SOURCES.items():
            for dst_lang in EMITTERS:
                with self.subTest(source=src_lang, target=dst_lang):
                    out = translate_universal(src, src_lang, dst_lang, use_cache=False)
                    self.assertTrue(out.strip())
                    self.assertIn("add_one", out)

    def test_b1_keyword_safe_ident_in_all_emitters(self):
        src = "def compute(default: int, match: int) -> int:\n    return default + match\nprint(compute(4, 5))\n"
        for dst in EMITTERS:
            with self.subTest(target=dst):
                out = migrate_source(src, "python", dst, use_cache=False)
                self.assertIn("compute", out)
                if dst in ("c", "cpp", "java", "csharp"):
                    self.assertIn("um_default", out)
                elif dst == "rust":
                    self.assertIn("um_match", out)

    def test_b2_b3_c_main_return_and_exit_codes(self):
        c_nonzero = "int main(void) { return 3; }\n"
        c_cond = "int main(void) { int x = 1; if (x) return 2; return 0; }\n"
        c_zero_only = "int main(void) { return 0; }\n"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            py_nz = migrate_source(c_nonzero, "c", "python", use_cache=False)
            res = _run_python_code(py_nz, root, "nz.py")
            self.assertEqual(res.returncode, 3)

            py_cond = migrate_source(c_cond, "c", "python", use_cache=False)
            res_cond = _run_python_code(py_cond, root, "cond.py")
            self.assertEqual(res_cond.returncode, 2)

            py_z = migrate_source(c_zero_only, "c", "python", use_cache=False)
            res_z = _run_python_code(py_z, root, "z.py")
            self.assertEqual(res_z.returncode, 0)

            for dst in EMITTERS:
                out_z = migrate_source(c_zero_only, "c", dst, use_cache=False)
                self.assertIn("main", out_z.lower())

    def test_b4_python_int_checked_overflow_in_rust(self):
        src = (
            "def boom(x: int) -> int:\n"
            "    return x + 1\n"
            "print(boom(9223372036854775807))\n"
        )
        rust_code = migrate_source(src, "python", "rust", use_cache=False)
        self.assertIn("checked_add", rust_code)
        self.assertNotIn("wrapping_add", rust_code.split("fn boom", 1)[1])

        c_src = "#include <stdint.h>\nint64_t wrap_ok(int64_t x) { return x + 1; }\nint main(void) { return 0; }\n"
        c_rust = migrate_source(c_src, "c", "rust", use_cache=False)
        self.assertIn("wrapping_add", c_rust)

    def test_b5_csharp_list_ops_avoid_dynamic(self):
        src = (
            "def f() -> int:\n"
            "    xs: list[int] = [1, 2, 3]\n"
            "    ys = xs.copy()\n"
            "    return ys.pop()\n"
            "print(f())\n"
        )
        cs = migrate_source(src, "python", "csharp", use_cache=False)
        self.assertNotIn("dynamic", cs)
        self.assertIn("List<long>", cs)

    def test_b6_rust_runtime_helpers_and_str_split_contract(self):
        src = (
            "def parts(s: str) -> list[str]:\n"
            "    return s.split()\n"
            "def parts_empty(s: str) -> list[str]:\n"
            "    return s.split(\"\")\n"
            "print(len(parts(\"a b\")))\n"
        )
        rust_code = migrate_source(src, "python", "rust", use_cache=False)
        self.assertIn("_um_str_split_ws", rust_code)
        self.assertIn('panic!("empty separator")', rust_code)
        self.assertIn('std::fs::metadata(path).expect("file_size")', rust_code)
        self.assertIn('expect("cli_arg index out of range")', rust_code)

        for dst in ("c", "cpp", "java", "csharp"):
            code = migrate_source(src, "python", dst, use_cache=False)
            self.assertIn("_um_str_split_ws", code)
            self.assertIn("empty separator", code)

    def test_b7_merge_modules_identical_vs_conflicting(self):
        fn1 = uir_nodes.UIRFunc("helper", [], uir_nodes.T_I64, [uir_nodes.Return(uir_nodes.Lit(uir_nodes.T_I64, 1))])
        fn1_dup = uir_nodes.UIRFunc("helper", [], uir_nodes.T_I64, [uir_nodes.Return(uir_nodes.Lit(uir_nodes.T_I64, 1))])
        fn1_diff = uir_nodes.UIRFunc("helper", [], uir_nodes.T_I64, [uir_nodes.Return(uir_nodes.Lit(uir_nodes.T_I64, 2))])
        m1 = uir_nodes.UIRModule("a", "c", functions=[fn1])
        m2 = uir_nodes.UIRModule("b", "c", functions=[fn1_dup])
        merged = merge_modules([m1, m2], "pkg", "c")
        self.assertEqual(len(merged.functions), 1)

        m3 = uir_nodes.UIRModule("c", "c", functions=[fn1_diff])
        with self.assertRaisesRegex(ValueError, "conflicting duplicate function"):
            merge_modules([m1, m3], "pkg", "c")

    def test_b8_rust_no_loop_clone_and_typechecks(self):
        src = (
            "def total(xs: list[int]) -> int:\n"
            "    s = 0\n"
            "    for i in range(len(xs)):\n"
            "        s += xs[i]\n"
            "    return s\n"
            "print(total([10, 20, 30]))\n"
        )
        rust_code = migrate_source(src, "python", "rust", use_cache=False)
        fn_section = rust_code.split("pub fn total", 1)[1].split("fn main", 1)[0]
        self.assertNotIn("xs.clone()", fn_section)
        if shutil.which("rustc"):
            with TemporaryDirectory() as tmp:
                d = Path(tmp)
                rs = d / "main.rs"
                rs.write_text(rust_code, encoding="utf-8")
                res = subprocess.run(
                    ["rustc", "--emit=metadata", "--out-dir", str(d), str(rs)],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stderr)

    def test_b9_cli_rejections_return_exit_code_2(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d / "a.py"
            src.write_text("print(1)\n", encoding="utf-8")
            out = d / "out.rs"
            # Missing output or conflicting symlink / non-matching dir -> exit 2
            empty_dir = d / "empty"
            empty_dir.mkdir()
            self.assertEqual(uir_main([str(empty_dir), "-o", str(out), "--from", "python", "--to", "rust"]), 2)
            # Unsupported mode combination via migrator CLI
            with self.assertRaises(SystemExit) as ctx:
                migrator_main([str(src), str(out), "--from", "python", "--to", "rust", "--universal", "--legacy-portable"])
            self.assertEqual(ctx.exception.code, 2)

    def test_closure_and_optimizer_edge_cases(self):
        src = (
            "def used(x: int) -> int:\n"
            "    return x + 0\n"
            "def unused(x: int) -> int:\n"
            "    return x * 2\n"
            "print(used(5))\n"
        )
        mod = parse_to_uir(src, "python")
        infer_types(mod)
        optimize_uir(mod)
        pruned = prune_to_exports(mod, ["used"])
        self.assertEqual([f.name for f in pruned.functions], ["used"])
        py_out = emit_target(pruned, "python", include_main=False)
        self.assertIn("def used", py_out)
        self.assertNotIn("unused", py_out)

    def test_multi_file_migrate_with_shared_header(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "common.h").write_text("int64_t dbl(int64_t x) { return x * 2; }\n", encoding="utf-8")
            (d / "a.c").write_text('#include "common.h"\nint64_t f(int64_t x) { return dbl(x) + 1; }\n', encoding="utf-8")
            (d / "b.c").write_text('#include "common.h"\n#include <stdio.h>\nint main(void) { printf("%lld\\n", (long long)f(20)); return 0; }\n', encoding="utf-8")
            _, py_code = migrate_files([d / "a.c", d / "b.c"], "c", "python", include_dirs=[d])
            res = _run_python_code(py_code, d)
            self.assertEqual(res.returncode, 0, res.stderr + "\n" + py_code[-400:])
            self.assertEqual(res.stdout.strip(), "41")

    def test_differential_execution_python_c_cpp_java(self):
        from concurrent.futures import ThreadPoolExecutor
        has_gcc = bool(shutil.which("gcc"))
        has_gxx = bool(shutil.which("g++"))
        has_java = bool(shutil.which("javac") and shutil.which("java"))

        def _run_pair(item):
            src_lang, dst, code = item
            with TemporaryDirectory() as sub:
                sd = Path(sub)
                if dst == "python":
                    res = _run_python_code(code, sd, f"{src_lang}_to_py.py")
                elif dst == "c":
                    res = _run_c_or_cpp(code, sd, is_cpp=False)
                elif dst == "cpp":
                    res = _run_c_or_cpp(code, sd, is_cpp=True)
                else:
                    res = _run_java(code, sd)
                return src_lang, dst, res

        jobs = []
        for src_lang, src in _SOURCES.items():
            jobs.append((src_lang, "python", migrate_source(src, src_lang, "python", use_cache=False)))
            if has_gcc:
                jobs.append((src_lang, "c", migrate_source(src, src_lang, "c", use_cache=False)))
            if has_gxx:
                jobs.append((src_lang, "cpp", migrate_source(src, src_lang, "cpp", use_cache=False)))
            if has_java:
                jobs.append((src_lang, "java", migrate_source(src, src_lang, "java", use_cache=False)))
        with ThreadPoolExecutor(max_workers=pool_size(8)) as pool:
            for src_lang, dst, res in pool.map(_run_pair, jobs):
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.strip(), "42", f"{src_lang}->{dst}")

    def test_integer_boundary_literals_across_targets(self):
        from concurrent.futures import ThreadPoolExecutor
        src = (
            "def boundaries() -> int:\n"
            "    a: int = -9223372036854775808\n"
            "    b: int = 9223372036854775807\n"
            "    c: int = -1\n"
            "    d: int = 0\n"
            "    if a < 0 and b > 0 and c == -1 and d == 0:\n"
            "        return 1\n"
            "    return 0\n"
            "print(boundaries())\n"
        )
        codes = {dst: migrate_source(src, "python", dst, use_cache=False) for dst in EMITTERS}
        for dst, code in codes.items():
            self.assertIn("boundaries", code)

        def _check(dst):
            with TemporaryDirectory() as sub:
                sd = Path(sub)
                if dst == "c":
                    res = _run_c_or_cpp(codes["c"], sd, is_cpp=False)
                    return dst, (res.returncode, res.stdout.strip()), (0, "1"), res.stderr
                if dst == "cpp":
                    res = _run_c_or_cpp(codes["cpp"], sd, is_cpp=True)
                    return dst, (res.returncode, res.stdout.strip()), (0, "1"), res.stderr
                if dst == "java":
                    res = _run_java(codes["java"], sd)
                    return dst, (res.returncode, res.stdout.strip()), (0, "1"), res.stderr
                rs = sd / "bounds.rs"
                rs.write_text(codes["rust"], encoding="utf-8")
                res = subprocess.run(
                    ["rustc", "--emit=metadata", "--out-dir", str(sd), str(rs)],
                    capture_output=True, text=True, timeout=30,
                )
                return dst, res.returncode, 0, res.stderr

        targets = []
        if shutil.which("gcc"): targets.append("c")
        if shutil.which("g++"): targets.append("cpp")
        if shutil.which("javac") and shutil.which("java"): targets.append("java")
        if shutil.which("rustc"): targets.append("rust")
        with ThreadPoolExecutor(max_workers=pool_size(4)) as pool:
            for dst, got, exp, err in pool.map(_check, targets):
                self.assertEqual(got, exp, f"{dst}: {err}")


if __name__ == "__main__":
    unittest.main()
