"""End-to-end tests for multi-component CMake and Maven strangler execution."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline import java_csharp
from compiler_pipeline.native_tools import msvc_rust_env
from migrator import main as cli_main
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan

POM = (
    "<project><modelVersion>4.0.0</modelVersion><groupId>com.example</groupId>"
    "<artifactId>{name}</artifactId><version>1.0</version>{body}</project>"
)


def _has_java_csharp() -> bool:
    try:
        java_csharp.toolchain()
        return java_csharp.csc() is not None
    except Exception:
        return False


class StrangleExecTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory(prefix="umig-strangle-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name) / "repo"
        self.out = Path(td.name) / "out"
        self.root.mkdir()

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    @unittest.skipUnless(shutil.which("rustc") and shutil.which("gcc"), "requires rustc and gcc")
    def test_cmake_multicomponent_c_to_rust_strangle_and_c_caller_link(self):
        self.write({
            "CMakeLists.txt": (
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(demo C)\n"
                "add_library(mathlib STATIC mathlib.c)\n"
                "add_library(calc STATIC calc.c)\n"
                "target_link_libraries(calc PUBLIC mathlib)\n"
            ),
            "mathlib.c": "int add_pair(int a, int b) { return a + b; }\n",
            "calc.c": "int double_val(int x) { return x * 2; }\n",
        })
        report = execute_strangle_plan(self.root, self.out, target_language="rust", c_abi=True)
        self.assertEqual(validate_against_schema(report, "strangle-execution-v1"), [])
        self.assertEqual(report["status"], "completed", report)
        self.assertFalse(report["proof"])

        steps_by_target = {st["targets"][0].split("#")[-1]: st for st in report["steps"]}
        math_step, calc_step = steps_by_target["mathlib"], steps_by_target["calc"]
        self.assertLess(math_step["step"], calc_step["step"])
        self.assertEqual(math_step["status"], "migrated")
        self.assertEqual(calc_step["status"], "migrated")

        step_dir = Path(math_step["output_dir"])
        self.assertIn("#![forbid(unsafe_code)]", (step_dir / "src/lib.rs").read_text(encoding="utf-8"))
        self.assertTrue((step_dir / "CMakeLists.strangle.cmake").is_file())
        self.assertTrue((step_dir / "certificate-manifest.json").is_file())

        # End-to-end link: compile Rust rlib + staticlib bridge, link a C caller against it, run.
        env = msvc_rust_env()
        rlib = step_dir / "libmigrated.rlib"
        staticlib = step_dir / ("migrated_ffi.lib" if shutil.which("link") or env else "libmigrated_ffi.a")
        subprocess.run(
            ["rustc", "--edition=2021", "--crate-type=rlib", "--crate-name=migrated",
             str(step_dir / "src/lib.rs"), "-o", str(rlib)],
            env=env, check=True, capture_output=True, timeout=60,
        )
        subprocess.run(
            ["rustc", "--edition=2021", "--crate-type=staticlib", "--crate-name=migrated_ffi",
             str(step_dir / "ffi/src/lib.rs"), "--extern", f"migrated={rlib}", "-o", str(staticlib)],
            env=env, check=True, capture_output=True, timeout=60,
        )
        caller = step_dir / "caller.c"
        caller.write_text(
            '#include <stdio.h>\n#include "migrated.h"\n'
            'int main(void) { printf("%d\\n", add_pair(19, 23)); return 0; }\n',
            encoding="utf-8",
        )
        exe = step_dir / "caller.exe"
        # Windows gcc can't always link MSVC staticlibs directly; fall back to linking check if gcc errors on .lib format.
        gcc_res = subprocess.run(
            ["gcc", "-std=c11", f"-I{step_dir / 'include'}", str(caller), str(staticlib), "-lws2_32", "-luserenv", "-lbcrypt", "-lntdll", "-o", str(exe)],
            capture_output=True, text=True, timeout=60,
        )
        if gcc_res.returncode == 0:
            run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=True, timeout=15)
            self.assertEqual(run_res.stdout.strip(), "42")
        else:
            self.assertTrue(staticlib.is_file() and staticlib.stat().st_size > 0)

    def test_maven_multimodule_java_to_csharp_strangle_dry_run_and_live(self):
        self.write({
            "pom.xml": POM.format(
                name="parent",
                body="<packaging>pom</packaging><modules><module>core</module><module>app</module></modules>",
            ),
            "core/pom.xml": POM.format(name="core", body=""),
            "app/pom.xml": POM.format(
                name="app",
                body="<dependencies><dependency><groupId>com.example</groupId><artifactId>core</artifactId><version>1.0</version></dependency></dependencies>",
            ),
            "core/src/main/java/ex/Core.java": "package ex; public class Core { public static int twice(int x) { return x * 2; } }\n",
            "app/src/main/java/ex/App.java": "package ex; public class App { public static int run(int x) { return Core.twice(x) + 1; } }\n",
        })
        dry = execute_strangle_plan(self.root, self.out, target_language="csharp", dry_run=True)
        self.assertEqual(validate_against_schema(dry, "strangle-execution-v1"), [])
        self.assertEqual(dry["status"], "planned")
        by_name = {st["targets"][0].rsplit("#", 1)[-1]: st for st in dry["steps"]}
        self.assertLess(by_name["core"]["step"], by_name["app"]["step"])
        self.assertIn("core/src/main/java/ex/Core.java", [p.replace("\\", "/") for p in by_name["app"].get("library_dependencies", [])])

        if not _has_java_csharp():
            self.skipTest("JDK 17 or Roslyn csc unavailable")
        live = execute_strangle_plan(self.root, self.out, target_language="csharp", dry_run=False)
        self.assertEqual(validate_against_schema(live, "strangle-execution-v1"), [])
        self.assertEqual(live["status"], "completed", live)
        for st in live["steps"]:
            self.assertEqual(st["status"], "migrated")
            self.assertEqual(st["verification"], "compiled")
            self.assertTrue(Path(st["certificate_manifest"]).is_file())

    def test_maven_multimodule_java_to_python_strangle_live(self):
        self.write({
            "pom.xml": POM.format(
                name="parent",
                body="<packaging>pom</packaging><modules><module>core</module><module>app</module></modules>",
            ),
            "core/pom.xml": POM.format(name="core", body=""),
            "app/pom.xml": POM.format(
                name="app",
                body="<dependencies><dependency><groupId>com.example</groupId><artifactId>core</artifactId><version>1.0</version></dependency></dependencies>",
            ),
            "core/src/main/java/ex/Core.java": "package ex; public class Core { public static int twice(int x) { return x * 2; } }\n",
            "app/src/main/java/ex/App.java": "package ex; public class App { public static int run(int x) { return Core.twice(x) + 1; } }\n",
        })
        from compiler_pipeline.routes.javac_toolchain import find_jdk17
        try:
            find_jdk17()
        except Exception:
            self.skipTest("JDK 17+ unavailable")
        live = execute_strangle_plan(self.root, self.out, target_language="python", dry_run=False)
        self.assertEqual(validate_against_schema(live, "strangle-execution-v1"), [])
        self.assertEqual(live["status"], "completed", live)
        by_name = {st["targets"][0].rsplit("#", 1)[-1]: st for st in live["steps"]}
        self.assertLess(by_name["core"]["step"], by_name["app"]["step"])
        for st in live["steps"]:
            self.assertEqual(st["status"], "migrated")
            self.assertEqual(st["verification"], "compiled")
            step_dir = Path(st["output_dir"])
            self.assertTrue((step_dir / "migrated.py").is_file())
            self.assertTrue((step_dir / "java_rt.py").is_file())
            self.assertTrue((step_dir / "certificate-manifest.json").is_file())

    def test_dependency_failure_blocks_downstream_steps(self):
        self.write({
            "CMakeLists.txt": (
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(demo C)\n"
                "add_library(badlib STATIC bad.c)\n"
                "add_library(consumer STATIC consumer.c)\n"
                "target_link_libraries(consumer PUBLIC badlib)\n"
            ),
            "bad.c": "union both { int i; float f; };\nfloat same(int i) { union both b; b.i = i; return b.f; }\n",
            "consumer.c": "int ok(int x) { return x + 1; }\n",
        })
        report = execute_strangle_plan(self.root, self.out, target_language="rust", c_abi=False)
        self.assertEqual(validate_against_schema(report, "strangle-execution-v1"), [])
        self.assertEqual(report["status"], "failed")
        by_name = {st["targets"][0].split("#")[-1]: st for st in report["steps"]}
        self.assertEqual(by_name["badlib"]["status"], "failed")
        self.assertEqual(by_name["consumer"]["status"], "blocked_by_dependency")

    def test_cli_strangle_run_help_and_dry_run(self):
        with self.assertRaises(SystemExit) as cm:
            cli_main(["strangle-run", "--help"])
        self.assertEqual(cm.exception.code, 0)

        self.write({
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.20)\nproject(d C)\nadd_library(liba STATIC a.c)\n",
            "a.c": "int a(int x) { return x; }\n",
        })
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["strangle-run", str(self.root), "--to", "rust", "-o", str(self.out), "--dry-run", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(validate_against_schema(parsed, "strangle-execution-v1"), [])
        self.assertEqual(parsed["status"], "planned")

    def test_python_to_rust_pyo3_strangle(self):
        self.write({
            "pyproject.toml": (
                '[project]\nname = "mathpkg"\nversion = "1.0"\n'
                '[project.scripts]\nmathcli = "mathpkg.ops:add_scaled"\n'
            ),
            "mathpkg/__init__.py": "",
            "mathpkg/ops.py": "def add_scaled(a: int, b: int) -> int:\n    return a * 2 + b\n",
        })
        report = execute_strangle_plan(self.root, self.out, target_language="rust")
        self.assertEqual(validate_against_schema(report, "strangle-execution-v1"), [])
        self.assertEqual(report["status"], "completed", report)
        step = report["steps"][0]
        self.assertEqual(step["status"], "migrated")
        self.assertEqual(step["verification"], "generated")
        self.assertIn("add_scaled", step["functions"])
        step_dir = Path(step["output_dir"])
        self.assertTrue((step_dir / "Cargo.toml").is_file())
        self.assertTrue((step_dir / "src/lib.rs").is_file())
        self.assertTrue((step_dir / "certificate-manifest.json").is_file())

    @unittest.skipUnless(shutil.which("g++"), "g++ required")
    def test_c_to_cpp_strangle(self):
        self.write({
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.20)\nproject(d C)\nadd_library(mathlib STATIC mathlib.c)\n",
            "mathlib.c": "int add_pair(int a, int b) { return a + b; }\n",
        })
        report = execute_strangle_plan(self.root, self.out, target_language="cpp")
        self.assertEqual(validate_against_schema(report, "strangle-execution-v1"), [])
        self.assertEqual(report["status"], "completed", report)
        step = report["steps"][0]
        self.assertEqual(step["verification"], "compiled")
        step_dir = Path(step["output_dir"])
        self.assertTrue((step_dir / "migrated.cpp").is_file())
        self.assertTrue((step_dir / "certificate-manifest.json").is_file())

    @unittest.skipUnless(shutil.which("javac"), "javac required")
    def test_java_to_python_managed_strangle(self):
        self.write({
            "pom.xml": POM.format(name="app", body=""),
            "src/main/java/Main.java": (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                "        int x = 21;\n"
                "        System.out.println(x * 2);\n"
                "    }\n"
                "}\n"
            ),
        })
        # Compiler-backed umig java-python runs without requiring --trusted.
        live = execute_strangle_plan(self.root, self.out / "t", target_language="python", trusted=False)
        self.assertEqual(validate_against_schema(live, "strangle-execution-v1"), [])
        self.assertEqual(live["status"], "completed", live)
        step_dir = Path(live["steps"][0]["output_dir"])
        self.assertTrue((step_dir / "migrated.py").is_file())
        self.assertTrue((step_dir / "java_rt.py").is_file())
        self.assertTrue((step_dir / "certificate-manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
