"""C++17 to C# (`umig cpp-csharp`): the g++ build and the C# build of every program must behave the same."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.cpp_csharp import RUNTIME, USINGS, RouteError, migrate, to_csharp
from compiler_pipeline.cpp_csharp.cli import main as cli_main
from compiler_pipeline.routes.roslyn_toolchain import (
    dotnet_reference_dlls,
    find_csc,
    find_dotnet_roslyn,
    find_framework_csc,
    run_managed_cmd,
    write_runtimeconfig,
)
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan
from pools import pool_size

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "cpp_csharp"
GXX = shutil.which("g++")
READY = bool(GXX and find_csc())

REFUSED = {  # program -> words of the reason
    "int main(){ std::unordered_map<int,int> m; for(auto&k:m) std::cout<<k.first; }": "order of an unordered container",
    "struct A{}; struct B{}; struct C:A,B{}; int main(){C c;}": "multiple inheritance",
    "struct A{int a; virtual int f(){return 1;}}; struct B:A{int f()override{return 2;}}; int main(){B b; A a=b; return a.f();}": "part of a derived object",
    "struct A{int a;}; int main(){A x[2]; A*p=x; p++; return p->a;}": "array of objects",
    "template<typename...T> int f(T...t){return 0;} int main(){return f(1);}": "variadic",
    "template<class T> struct S{int v=1;}; template<> struct S<int>{int v=2;}; int main(){return S<int>().v;}": "specialization",
    "struct D{~D(){std::cout<<1;}}; int main(){std::vector<D> v(2);}": "container of objects whose destructor",
    "struct D{int n; ~D(){std::cout<<n;} int k(){return n;}}; int main(){return D{1}.k();}": "temporary object whose destructor",
    "struct A{A(){f();} virtual void f(){}}; struct B:A{void f()override{std::cout<<1;}}; int main(){B b;}": "virtual function from a constructor",
    "struct A{int v;}; int main(){A a,b; return &a<&b;}": "addresses is not defined",
    "int main(){int x=1; auto p=reinterpret_cast<char*>(&x); return *p;}": "reinterpret_cast",
    "union U{int a; float b;}; int main(){U u; u.a=1; return u.a;}": "unions",
    "int main(){ std::vector<int> v{1}; for(auto i=v.rbegin();i!=v.rend();++i) std::cout<<*i; }": "reverse iterator",
    "int main(){ std::ifstream f(\"a\"); int x; f>>x; }": "ifstream is not supported",
    "int main(){ goto end; end: return 0; }": "goto",
    "int main(){ long double x=1; return (int)x; }": "long double",
    "int main(){ std::weak_ptr<int> w; return w.expired(); }": "weak_ptr is not supported",
}


def _compile_cs(
    source: Path,
    out_stem: Path,
    *,
    library: bool = False,
    refs: tuple[Path, ...] = (),
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    dn = None if os.environ.get("UMIG_CSC") else find_dotnet_roslyn()
    if dn is not None:
        dotnet_exe, roslyn_dir, tfm, ref_dir = dn
        out_bin = out_stem.with_suffix(".dll")
        ref_args = [f"-r:{dll}" for dll in dotnet_reference_dlls(ref_dir)]
        ref_args += [f"-r:{ref}" for ref in refs]
        cmd = [
            dotnet_exe,
            str(roslyn_dir / "csc.dll"),
            "-nologo",
            "-langversion:latest",
            "-warn:0",
            "-target:library" if library else "-target:exe",
            *ref_args,
            f"-out:{out_bin}",
            str(source),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode == 0 and not library:
            write_runtimeconfig(out_bin.with_suffix(".runtimeconfig.json"), tfm)
        return proc, [] if library else run_managed_cmd(out_bin, dotnet_exe=dotnet_exe)
    csc_cmd = find_framework_csc()
    if not csc_cmd:
        raise RuntimeError("no Roslyn compiler found")
    out_bin = out_stem.with_suffix(".dll" if library else ".exe")
    cmd = [
        *csc_cmd,
        "-nologo",
        "-noconfig",
        "-langversion:latest",
        "-warn:0",
        "-r:System.dll",
        "-r:System.Core.dll",
        *(f"-r:{ref}" for ref in refs),
        "-target:library" if library else "-target:exe",
        f"-out:{out_bin}",
        str(source),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc, [] if library else [str(out_bin)]


STANDARD_HEADERS = (
    "algorithm", "array", "bitset", "cassert", "cctype", "cerrno", "cfloat", "chrono", "climits", "cmath", "complex", "cstdint", "cstdio", "cstdlib",
    "cstring", "deque", "exception", "forward_list", "fstream", "functional", "initializer_list", "iomanip", "iostream", "iterator", "limits", "list",
    "locale", "map", "memory", "numeric", "optional", "ostream", "queue", "random", "regex", "set", "sstream", "stack", "stdexcept", "string",
    "string_view", "tuple", "type_traits", "typeinfo", "unordered_map", "unordered_set", "utility", "variant", "vector",
)


def prepare(work: Path) -> None:
    """Build what every program shares once: the C++ standard headers and the C# runtime."""
    (work / "bits").mkdir()
    own = "".join(f"#include <{name}>\n" for name in STANDARD_HEADERS)   # the library of macOS has no such header
    (work / "bits" / "stdc++.h").write_text(f"#if __has_include_next(<bits/stdc++.h>)\n#include_next <bits/stdc++.h>\n#else\n{own}#endif\n", encoding="utf-8")
    header = ["-std=c++17", "-x", "c++-header", str(work / "bits" / "stdc++.h"), "-o", str(work / "bits" / "stdc++.h.gch")]
    subprocess.run([GXX, *header], check=True, capture_output=True, timeout=120)
    (work / "Std.cs").write_text(USINGS.replace("using Std;", "") + RUNTIME.read_text(encoding="utf-8"), encoding="utf-8")
    built_std, _ = _compile_cs(work / "Std.cs", work / "Std", library=True)
    if built_std.returncode:
        raise subprocess.CalledProcessError(built_std.returncode, "csc", built_std.stdout, built_std.stderr)


def compare(source: Path, work: Path) -> str | None:
    """None when both builds print the same and end the same way; otherwise what went wrong."""
    base = work / source.stem
    subprocess.run([GXX, "-std=c++17", f"-I{work}", str(source), "-o", f"{base}_cpp.exe"], check=True, capture_output=True, timeout=120)
    Path(f"{base}.cs").write_text(to_csharp([source], "csharp", False, []).split("\nnamespace Std\n")[0], encoding="utf-8")
    built, cs_cmd = _compile_cs(Path(f"{base}.cs"), Path(f"{base}_cs"), refs=(work / "Std.dll",))
    if built.returncode:
        return "csc: " + "\n".join(line for line in (built.stdout + "\n" + built.stderr).splitlines() if "error" in line)[:600]
    given = source.with_suffix(".in")
    data = given.read_bytes().replace(b"\r\n", b"\n") if given.exists() else b""
    runs = [subprocess.run(cmd, input=data, capture_output=True, timeout=60) for cmd in ([f"{base}_cpp.exe"], cs_cmd)]
    want, got = ((r.returncode, r.stdout.replace(b"\r\n", b"\n").replace(b"-nan", b"nan")) for r in runs)   # C++ leaves the sign of a NaN open
    if want[0] == 0xC0000409:   # abort() of the Universal CRT: another exit code than msvcrt's 3, and what is buffered is lost
        want = (3, got[1] if got[1].startswith(want[1]) else want[1])
    return None if want == got else f"wanted {want}, got {got}"


@unittest.skipUnless(READY, "requires g++ and Roslyn csc")
class CppCsharpRouteTests(unittest.TestCase):
    def _run_fixture_shard(self, shard: int, total: int) -> None:
        all_programs = sorted(FIXTURES.glob("*.cpp"))
        self.assertGreaterEqual(len(all_programs), 40)
        programs = [p for idx, p in enumerate(all_programs) if idx % total == shard]
        self.assertTrue(programs)
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(pool_size(4)) as pool:
            prepare(Path(tmp))
            for source, problem in zip(programs, pool.map(lambda p: compare(p, Path(tmp)), programs)):
                with self.subTest(source.stem):
                    self.assertIsNone(problem)

    def test_programs_behave_as_their_gxx_build_0(self):
        self._run_fixture_shard(0, 4)

    def test_programs_behave_as_their_gxx_build_1(self):
        self._run_fixture_shard(1, 4)

    def test_programs_behave_as_their_gxx_build_2(self):
        self._run_fixture_shard(2, 4)

    def test_programs_behave_as_their_gxx_build_3(self):
        self._run_fixture_shard(3, 4)

    def _run_new_program_shard(self, shard: int, total: int) -> None:
        all_programs = sorted((ROOT / "benchmarks" / "cpp_csharp_new").glob("*.cpp"))
        self.assertEqual(len(all_programs), 10)
        programs = [p for idx, p in enumerate(all_programs) if idx % total == shard]
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(pool_size(3)) as pool:
            reports = pool.map(lambda p: migrate([p], Path(tmp) / p.stem, compare=True, trusted=True), programs)
            for source, report in zip(programs, reports):
                with self.subTest(source.stem):
                    self.assertEqual(validate_against_schema(report, "cpp-csharp-v1"), [])
                    self.assertEqual(report["status"], "tested-only")
                    self.assertTrue(report["comparison"]["matched"])
                    self.assertFalse(report["proof"])
                    self.assertIn("no compiler syntax tree", report["frontend"])

    def test_new_programs_through_the_route_0(self):
        self._run_new_program_shard(0, 2)

    def test_new_programs_through_the_route_1(self):
        self._run_new_program_shard(1, 2)

    def test_unsupported_code_is_refused_with_its_place(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.cpp"
            for program, reason in REFUSED.items():
                with self.subTest(reason):
                    source.write_text("#include <bits/stdc++.h>\n" + program + "\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, rf"bad\.cpp:2:\d+: .*{reason}"):
                        to_csharp([source], "csharp", False, [], frontend="builtin")

    def test_undefined_behaviour_stops_with_70(self):
        with TemporaryDirectory() as tmp:
            for name, body in {"index": "std::vector<int> v(2); std::size_t i=v.size(); std::cout<<\"a\"; return v[i];",
                               "overflow": "int x=2147483647; std::cout<<\"a\"; x=x+std::cin.get()+2; return x;",
                               "empty": "std::optional<int> o; std::cout<<\"a\"; return *o;"}.items():
                source = Path(tmp) / f"{name}.cpp"
                source.write_text("#include <bits/stdc++.h>\nint main(){" + body + "}\n", encoding="utf-8")
                source.with_suffix(".cs").write_text(to_csharp([source], "csharp", False, []), encoding="utf-8")
                built, cs_cmd = _compile_cs(source.with_suffix(".cs"), Path(tmp) / name)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                ran = subprocess.run(cs_cmd, input=b"\x05", capture_output=True, timeout=30)
                self.assertEqual((ran.returncode, ran.stdout), (70, b"a"), name)

    def test_files_library_cli_and_source_errors(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "shape.hpp").write_text("#pragma once\n#include <string>\nclass Shape { int n_; public: explicit Shape(int n); std::string name() const; };\nextern int made;\n", encoding="utf-8")
            (root / "shape.cpp").write_text('#include "shape.hpp"\nint made = 0;\nShape::Shape(int n) : n_(n) { ++made; }\nstd::string Shape::name() const { return "s" + std::to_string(n_); }\n', encoding="utf-8")
            (root / "main.cpp").write_text('#include <iostream>\n#include "shape.hpp"\nint main() { Shape a(3), b(4); std::cout << a.name() << b.name() << made << "\\n"; }\n', encoding="utf-8")
            args = [str(root / "main.cpp"), str(root / "shape.cpp"), "--out", str(root / "out"), "--compare", "--trusted"]
            self.assertEqual(cli_main(args), 0)
            self.assertEqual(json.loads((root / "out" / "report.json").read_text(encoding="utf-8"))["status"], "tested-only")
            self.assertEqual(migrate([root / "shape.cpp"], root / "lib", library=True)["status"], "compiled")
            (root / "one.cpp").write_text("static int hidden = 1;\nint one() { return hidden; }\n", encoding="utf-8")
            (root / "two.cpp").write_text("static int hidden = 2;\nint one();\nint main() { return one() * 10 + hidden; }\n", encoding="utf-8")
            with self.assertRaisesRegex(RouteError, "their own hidden"):
                migrate([root / "two.cpp", root / "one.cpp"], root / "clash")
            (root / "wrong.cpp").write_text("int main() { return undeclared; }\n", encoding="utf-8")
            with self.assertRaises(RouteError):
                migrate([root / "wrong.cpp"], root / "bad")
            self.assertEqual(json.loads((root / "bad" / "report.json").read_text(encoding="utf-8"))["status"], "source_error")

    def test_strangler_uses_the_route(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "src"
            root.mkdir()
            shutil.copy(ROOT / "benchmarks" / "cpp_csharp_new" / "bank.cpp", root / "bank.cpp")
            plan = build_strangle_plan(root, target_language="csharp")
            self.assertIn("umig cpp-csharp", json.dumps(plan))
            result = execute_strangle_plan(root, Path(tmp) / "out", target_language="csharp")
            self.assertIn('"compiled"', json.dumps(result, default=str))


if __name__ == "__main__":
    unittest.main()
