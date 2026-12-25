"""Regression tests for real-world 60-repo UIR fixes."""
from __future__ import annotations

import ast
import py_compile
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import migrate_repository, migrate_source


class UIRRealWorldRegressions(unittest.TestCase):
    def _assert_valid_python(self, code: str) -> None:
        ast.parse(code)
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "out.py"
            p.write_text(code, encoding="utf-8")
            py_compile.compile(str(p), doraise=True)

    def test_c_bool_negation_cast_and_char_literals_matching_delimiters(self):
        src = (
            "#include <string.h>\n"
            "int check(char *buf, int n, int flag) {\n"
            "    int x = -(!flag);\n"
            "    buf[0] = ')';\n"
            "    buf[n - 1] = 0;\n"
            "    return x;\n"
            "}\n"
        )
        py = migrate_source(src, "c", "python", use_cache=False)
        self._assert_valid_python(py)
        self.assertIn("_um_str_set", py)

    def test_c_cast_pointer_and_fnptr_decl_and_indirect_call(self):
        src = (
            "typedef double (*unary_fn)(double);\n"
            "struct Node { void *fn; };\n"
            "double eval(struct Node *n, unsigned char **data, double x) {\n"
            "    unsigned char *a = (unsigned char *) *data + 1;\n"
            "    double (*const f)(double) = 0;\n"
            "    return ((unary_fn)n->fn)(x) + (double)(a != 0) + (f != 0 ? 1. : 0.);\n"
            "}\n"
        )
        parse_to_uir(src, "c")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "type Node has no method fn"):
            migrate_source(src, "c", "python", use_cache=False)

    def test_c_preproc_token_paste_multiline_macro_and_expr_assign(self):
        src = (
            "#define ERR_CODE(name) ERR_##name\n"
            "#define WRAP(block) do { int v = 0; block } while (0)\n"
            "int f(int *p, int x) {\n"
            "    int ERR_OK = 0;\n"
            "    int z = (x += 3);\n"
            "    *--p = z;\n"
            "    WRAP({\n"
            "        v = ERR_CODE(OK);\n"
            "    });\n"
            "    return v + z;\n"
            "}\n"
        )
        parse_to_uir(src, "c")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "a pointer used as a value"):
            migrate_source(src, "c", "python", use_cache=False)

    def test_c_switch_block_break_and_duffs_device(self):
        src = (
            "int g(int k, int n) {\n"
            "    switch (k) {\n"
            "        case 1: {\n"
            "            if (n < 0) return -1;\n"
            "            break;\n"
            "        }\n"
            "        default:\n"
            "            return 0;\n"
            "    }\n"
            "    return 1;\n"
            "}\n"
            "int duff(int n) {\n"
            "    int c = 0;\n"
            "    switch (n & 1) {\n"
            "        for (;;) {\n"
            "        case 0: c += 1; if (--n <= 0) break;\n"
            "        case 1: c += 2; if (--n <= 0) break;\n"
            "        }\n"
            "    }\n"
            "    return c;\n"
            "}\n"
        )
        py = migrate_source(src, "c", "python", use_cache=False)
        self._assert_valid_python(py)

    def test_migrate_repository_preserves_headers_without_collision(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "src"
            out = Path(tmp) / "out"
            root.mkdir()
            (root / "vec.h").write_text("int helper(int x) { return x + 1; }\n", encoding="utf-8")
            (root / "vec.c").write_text('#include "vec.h"\nint main(void) { return helper(2); }\n', encoding="utf-8")
            rep = migrate_repository(root, out, "c", "python")
            self.assertEqual(rep["total_files"], 2)
            self.assertEqual(rep["migrated_files"], 2)
            self.assertTrue((out / "vec.py").is_file())
            self.assertTrue((out / "vec_h.py").is_file())

    def test_python_to_cpp_tuples_kwargs_hoisting_and_math(self):
        src = (
            "import math\n"
            "def helper(this, scale=2, *extra, **kw):\n"
            "    if scale > 0:\n"
            "        res = math.log(8, 2) + round(scale)\n"
            "    return (res, scale)\n"
            "def dict_loop(d: dict[str, int]) -> int:\n"
            "    total = 0\n"
            "    for k, v in d.items():\n"
            "        total += v\n"
            "    return total\n"
            "def main() -> int:\n"
            "    pair = helper(1, scale=3)\n"
            "    return int(pair[0]) + dict_loop({'a': 4})\n"
        )
        cpp = migrate_source(src, "python", "cpp", use_cache=False)
        self.assertIn("_this,", cpp)
        self.assertNotIn("_this =", cpp)  # required parameters cannot acquire a default
        self.assertIn("_um_user_main", cpp)
        self.assertIn("_um_dict_items", cpp)
        self.assertNotIn("before 'this'", cpp)

    def test_python_to_cpp_struct_toposort_void_as_value_and_tuple_index(self):
        src = (
            "def side_effect(x):\n"
            "    y = x + 1\n"
            "TABLE = side_effect(5)\n"
            "class Outer:\n"
            "    def make(self, n: int) -> 'Inner':\n"
            "        return Inner(n)\n"
            "class Inner:\n"
            "    def __init__(self, v: int):\n"
            "        self.v = v\n"
        )
        cpp = migrate_source(src, "python", "cpp", use_cache=False)
        self.assertLess(cpp.index("struct Inner {"), cpp.index("struct Outer {"))
        self.assertIn("_um_any side_effect", cpp)

    def test_java_labels_expr_assign_annotations_and_lambdas(self):
        src = (
            "import java.util.*;\n"
            "public enum Tag {\n"
            "    @Deprecated\n"
            "    A(1), B(2);\n"
            "    Tag(int x) {}\n"
            "}\n"
            "public class Demo {\n"
            "    public static int scan(@Nullable Object @Nullable ... args) {\n"
            "        int n = 0;\n"
            "        int k;\n"
            "        OUTER: for (final int v : new int[]{1, 2, 3}) {\n"
            "            if ((k = v) == 2) break OUTER;\n"
            "            n += k;\n"
            "        }\n"
            "        for (Map.Entry<String, Integer> e : entries) {}\n"
            "        Class<?> cls = Boolean[].class;\n"
            "        return n;\n"
            "    }\n"
            "}\n"
        )
        parse_to_uir(src, "java")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "unknown name entries"):
            migrate_source(src, "java", "python", use_cache=False)

    def test_rust_empty_enum_turbofish_slices_macros_and_patterns(self):
        src = (
            "pub enum Marker {}\n"
            "pub struct Pair(pub u32, pub u64);\n"
            "macro_rules! mk { ($v:expr) => { $v }; }\n"
            "pub fn run(buf: &[u8], &(a, b): &(usize, usize)) -> usize {\n"
            "    let s = &buf[..2];\n"
            "    let z = 0usize;\n"
            "    let p = from_val::<usize>(z);\n"
            "    let r = unsafe { p };\n"
            "    for (i, v) in s.iter().enumerate() {\n"
            "        if let Some(k) = v {\n"
            "            println!(\"{}\", i);\n"
            "        }\n"
            "    }\n"
            "    a + b + r\n"
            "}\n"
        )
        parse_to_uir(src, "rust")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "not translated: unsafe block near line 8"):
            migrate_source(src, "rust", "python", use_cache=False)

    def test_csharp_patterns_null_coalesce_tuples_lambdas_and_collections(self):
        src = (
            "using System;\n"
            "public enum Mode {\n"
            "    [Obsolete]\n"
            "    Fast = 1,\n"
            "    Slow = 2\n"
            "}\n"
            "public class Demo {\n"
            "    public int A { get; set; }\n"
            "    public (int, int) GetPair() => (1, 2);\n"
            "    public int Run(string? s, object obj) {\n"
            "        s ??= \"ok\";\n"
            "        var n = s?.Length ?? 0;\n"
            "        var f = (s is not null) ? 1 : 0;\n"
            "        (int a, int b) = GetPair();\n"
            "        var (c, d) = GetPair();\n"
            "        int[] arr = [1, 2, 3];\n"
            "        var x = new Demo { A = 5 };\n"
            "        Func<int, int> fn = k => k + 1;\n"
            "        var m = n switch { 1 => 10, _ => 20 };\n"
            "        try { return fn(a + b + c + d + m + f + x.A + arr[0]); }\n"
            "        catch (Exception e) when (e != null) { return 0; }\n"
            "    }\n"
            "}\n"
        )
        parse_to_uir(src, "csharp")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "not translated: lambda near line 18"):
            migrate_source(src, "csharp", "python", use_cache=False)

    def test_csharp_interp_local_funcs_multidim_ranges_and_labels(self):
        src = (
            "using System;\n"
            "using System.Collections.Generic;\n"
            "public class BaseCfg { public BaseCfg(object x) {} }\n"
            "public class SubCfg : BaseCfg {\n"
            "    public SubCfg() : base(new object()) {}\n"
            "    public int Compute(string fmt, int[,] grid, IEnumerable<(string k, int v)> pairs, object obj) {\n"
            "        bool has(string s) => fmt.Contains(s);\n"
            "        static int scale(int n) { return n * 2; }\n"
            "        var txt = $\"val={fmt.ToLower()} pct={(has(\"x\") ? 1 : 0):0.##} sub={$\"a\"}\";\n"
            "        var raw = $$\"\"\"raw {{container}} here\"\"\";\n"
            "        var arity = obj is BaseCfg ? 1 : 2;\n"
            "        var m = new int[2, 3];\n"
            "        var c = m[0, 1] + grid[0, 0] + fmt[..^1].Length + (default(Demo)?.A ?? 0);\n"
            "        var total = 0;\n"
            "        foreach (var (k, v) in pairs) { total += v; }\n"
            "        Action noop = static (_, _) => { };\n"
            "        unchecked { total += arity + scale(c); }\n"
            "    Retry:\n"
            "        try { if (total < 0) throw; return total + txt.Length + raw.Length; }\n"
            "        catch (Exception) { return 0; }\n"
            "    }\n"
            "}\n"
        )
        parse_to_uir(src, "csharp")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, r"not translated: \?\. near line 13"):
            migrate_source(src, "csharp", "python", use_cache=False)

    def test_cpp_templates_packs_if_constexpr_and_parenthesized_calls(self):
        src = (
            "struct PairHolder { int self = 1; };\n"
            "template <int C, int R> struct Mat {};\n"
            "template <int C, int R> int pick(const Mat<(C < R ? C : R), R>& m, const char (&arr)[4]) { return 1; }\n"
            "template <typename T> bool check_concept() {\n"
            "    return is_valid<T const> && !is_empty<T const>;\n"
            "}\n"
            "template <typename... Args>\n"
            "int sum_pack(Args&&... args) {\n"
            "    int vals[] = {args...};\n"
            "    int x = (std::numeric_limits<int>::max)();\n"
            "    int* p = &x;\n"
            "    ++*p;\n"
            "    if constexpr (sizeof...(Args) > 0) {\n"
            "        if (auto const rem = x % 3) { return rem; }\n"
            "    }\n"
            "    return (vals[0] > 0 ? 1 : 2), vals[0];\n"
            "}\n"
        )
        parse_to_uir(src, "cpp")  # the syntax is understood
        with self.assertRaisesRegex(ValueError, "unknown name is_valid"):
            migrate_source(src, "cpp", "python", use_cache=False)

    def test_semver_255_differential_gate(self):
        import shutil
        from benchmarks.real_codebases.semver_universal import run_gate

        targets = [t for t, tool in (("cpp", "g++"), ("rust", "rustc")) if shutil.which(tool)]
        if not targets:
            self.skipTest("requires g++ or rustc")
        rep = run_gate(targets=tuple(targets))
        self.assertEqual(rep["python_source"]["matched"], 255)
        for t in targets:
            self.assertEqual(rep["targets"][t]["status"], "tested-only", rep["targets"][t])
            self.assertEqual(rep["targets"][t]["matched"], 255)

    def test_codec_core_245_java_to_python_gate(self):
        from benchmarks.real_codebases.codec_python import run_gate

        rep = run_gate()
        if "java_source" in rep:
            self.assertEqual(rep["java_source"]["matched"], 245, rep["java_source"])
        self.assertEqual(rep["python_target"]["status"], "tested-only", rep["python_target"])
        self.assertEqual(rep["python_target"]["matched"], 245)


if __name__ == "__main__":
    unittest.main()
