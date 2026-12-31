"""YARPGen/Csmith-style random program generator, AST shrinker, and differential oracle."""
from __future__ import annotations

import hashlib
import json
import random
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from compiler_pipeline.oracle_programs import (
    ALL_LANGS,
    OAssign,
    OAugAssign,
    OBinary,
    OCall,
    OContinue,
    ODecl,
    OExpr,
    OForRange,
    OIf,
    OInt,
    OPrint,
    OracleProgram,
    OStmt,
    OTernary,
    OUnary,
    OVar,
    OWhile,
    generate_program,
    render_program,
    shrink_program,
)

from .oracle_tools import available_toolchains as available_toolchains
from .oracle_tools import observe_directory, observe_program

if TYPE_CHECKING:
    from collections.abc import Callable

# Used by other modules under this name.
_REEXPORTED = (OAssign, OAugAssign, OBinary, OCall, OContinue, ODecl, OExpr, OForRange, OIf, OInt, OPrint, OStmt, OTernary, OUnary, OVar, OWhile, available_toolchains)


ADVERSARIAL_STRINGS = ("ß", "é", "²", "\u00a0", "😀", "a\x00b")
TRAP_EXIT_CODE = 70

# Registered compiler-backed route mapping: (src, dst) -> route CLI name.
COMPILER_BACKED_ROUTES: dict[tuple[str, str], str] = {
    ("java", "python"): "java-python",
    ("typescript", "python"): "ts-python",
    ("javascript", "python"): "ts-python",
    ("csharp", "java"): "csharp-java",
    ("c", "rust"): "c-rust",
    ("rust", "c"): "rust-c",
    ("rust", "cpp"): "rust-cpp",
    ("cpp", "csharp"): "cpp-csharp",
    ("c", "python"): "c-python",
    ("rust", "java"): "rust-java",
    ("python", "c"): "py-migrate",
    ("python", "cpp"): "py-migrate",
    ("python", "java"): "py-migrate",
    ("python", "rust"): "py-migrate",
    ("python", "csharp"): "py-migrate",
    ("python", "javascript"): "py-migrate",
    ("python", "typescript"): "py-migrate",
}


def resolve_route(src: str, dst: str) -> str | None:
    """Return the registered compiler-backed route name for ``(src, dst)``, or ``None``."""
    return COMPILER_BACKED_ROUTES.get((src, dst))


@dataclass(frozen=True, slots=True)
class AdversarialProbe:
    """Self-contained source program targeting a known cross-language semantic trap."""
    probe_id: str
    category: str          # boundary_int | float_edge | unicode | scoping_aliasing | trap_boundary
    lang: str
    code: str
    expects_trap: bool
    description: str


# ---------------------------------------------------------------------------
# Adversarial Semantic-Trap Probe Generator (5 Categories)
# ---------------------------------------------------------------------------

def generate_adversarial_probes(lang: str, *, seed: int = 0) -> list[AdversarialProbe]:
    """Return deterministic, self-contained semantic-trap probes for ``lang``.

    Covers all five categories missed by safe-sandbox fuzzing:
    1. ``boundary_int``     — i32/i64 MIN/MAX, shift-by-width (<< 31, << 32, >> 63)
    2. ``float_edge``       — -0.0, NaN, Inf, f32 precision at 2^24, 2.5 / -1.5 rounding
    3. ``unicode``          — "ß", "é", "²", NBSP "\\u00a0", emoji "😀", embedded NUL "\\0"
    4. ``scoping_aliasing`` — block shadowing, mutation during iteration, duplicate map keys
    5. ``trap_boundary``    — div-by-zero, INT_MIN / -1, out-of-range index, missing substring
    """
    if lang not in ALL_LANGS:
        raise ValueError(f"unsupported language: {lang!r}")
    rng = random.Random(f"adv-probes:{lang}:{seed}")
    salt = rng.randint(1, 5)  # minor deterministic variation without hiding bugs
    probes: list[AdversarialProbe] = []

    if lang == "python":
        probes = [
            AdversarialProbe(f"py-int-bounds-{seed}", "boundary_int", lang,
                f"a = -2147483648\nb = 2147483647\nc = -9223372036854775808\nd = 9223372036854775807\n"
                f"print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))\n"
                f"print(({salt} << 65))\n",
                False, "i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift"),
            AdversarialProbe(f"py-float-edge-{seed}", "float_edge", lang,
                "import math\n"
                "nz = -0.0\ninf = float('inf')\nnan = float('nan')\n"
                "print(nz, math.copysign(1.0, nz), inf > 1e300, math.isnan(nan))\n"
                "print(round(2.5), round(-1.5), float(16777216) + 1.0)\n",
                False, "-0.0 sign, Inf/NaN, ties-to-even rounding at 2.5/-1.5, 2^24 float"),
            AdversarialProbe(f"py-unicode-{seed}", "unicode", lang,
                "s = 'ßé²\\u00a0😀'\n"
                "print(len(s), 'ß'.upper(), len('ß'.upper()))\n"
                "print('²'.isdigit(), 'é'.isalpha(), 'a\\u00a0b'.split(), len('a\\x00b'))\n",
                False, "non-ASCII case expansion, Unicode digit/alpha, NBSP split, embedded NUL"),
            AdversarialProbe(f"py-scoping-alias-{seed}", "scoping_aliasing", lang,
                "xs = [1, 2]\nseen = []\n"
                "for x in xs:\n    seen.append(x)\n    if x == 1:\n        xs.append(3)\n"
                "m = {'k': 1, 'k': 2}\n"
                "print(len(seen), seen[-1], m['k'])\n",
                False, "container mutation during iteration and duplicate map key last-wins"),
            AdversarialProbe(f"py-trap-div0-{seed}", "trap_boundary", lang,
                "print(1 // 0)\n", True, "integer division by zero must trap or refuse"),
            AdversarialProbe(f"py-trap-index-{seed}", "trap_boundary", lang,
                "print('abc'.index('z'))\n", True, "missing substring index() must raise or refuse"),
            AdversarialProbe(f"py-trap-oob-{seed}", "trap_boundary", lang,
                "xs = [1, 2]\nprint(xs[5])\n", True, "out-of-range list index must raise or refuse"),
        ]
    elif lang == "java":
        probes = [
            AdversarialProbe(f"java-int-bounds-{seed}", "boundary_int", lang,
                "public class Main {\n    public static void main(String[] args) {\n"
                "        int a = Integer.MIN_VALUE; int b = Integer.MAX_VALUE;\n"
                "        long c = Long.MIN_VALUE; long d = Long.MAX_VALUE;\n"
                "        System.out.println(a + \" \" + b + \" \" + c + \" \" + d);\n"
                f"        System.out.println((1 << 31) + \" \" + ({salt} << 32) + \" \" + (c >> 63));\n"
                "        System.out.println((int) 1e20);\n    }\n}\n",
                False, "i32/i64 bounds, shift-by-31/32/63 masking, saturating double->int"),
            AdversarialProbe(f"java-float-edge-{seed}", "float_edge", lang,
                "public class Main {\n    public static void main(String[] args) {\n"
                "        double nz = -0.0; float f = 16777216.0f;\n"
                "        System.out.println(Math.round(2.5) + \" \" + Math.round(-1.5));\n"
                "        System.out.println((f + 1.0f) + \" \" + Double.isNaN(0.0 / 0.0) + \" \" + (1.0 / nz < 0));\n"
                "    }\n}\n",
                False, "Math.round half-up at 2.5/-1.5, f32 2^24 precision, -0.0, NaN"),
            AdversarialProbe(f"java-unicode-{seed}", "unicode", lang,
                "public class Main {\n    public static void main(String[] args) {\n"
                "        String s = \"ßé²\\u00a0😀\";\n"
                "        System.out.println(s.length() + \" \" + s.codePointCount(0, s.length()));\n"
                "        System.out.println(\"ß\".toUpperCase(java.util.Locale.ROOT) + \" \" + \"a\\u0000b\".length());\n"
                "    }\n}\n",
                False, "UTF-16 vs codePointCount, sharp-S uppercase, NBSP, emoji surrogate, NUL"),
            AdversarialProbe(f"java-scoping-alias-{seed}", "scoping_aliasing", lang,
                "import java.util.*;\npublic class Main {\n    public static void main(String[] args) {\n"
                "        int x = 1; { int y = 2; x += y; }\n"
                "        List<Integer> a = new ArrayList<>(List.of(1, 2));\n"
                "        List<Integer> b = a; b.add(3);\n"
                "        Map<String, Integer> m = new HashMap<>(); m.put(\"k\", 1); m.put(\"k\", 2);\n"
                "        System.out.println(x + \" \" + a.size() + \" \" + m.get(\"k\"));\n    }\n}\n",
                False, "block scope, list aliasing mutation, duplicate map key overwrite"),
            AdversarialProbe(f"java-trap-div0-{seed}", "trap_boundary", lang,
                "public class Main {\n    public static void main(String[] args) {\n"
                "        int z = 0; System.out.println(1 / z);\n    }\n}\n",
                True, "integer division by zero must trap or refuse"),
            AdversarialProbe(f"java-trap-oob-{seed}", "trap_boundary", lang,
                "public class Main {\n    public static void main(String[] args) {\n"
                "        int[] a = {1, 2}; System.out.println(a[5]);\n    }\n}\n",
                True, "out-of-range array access must throw or refuse"),
        ]
    elif lang == "csharp":
        probes = [
            AdversarialProbe(f"cs-int-bounds-{seed}", "boundary_int", lang,
                "using System;\nclass Program {\n    static void Main() {\n"
                "        int a = int.MinValue; int b = int.MaxValue;\n"
                "        long c = long.MinValue; long d = long.MaxValue;\n"
                "        Console.WriteLine(a + \" \" + b + \" \" + c + \" \" + d);\n"
                f"        Console.WriteLine((1 << 31) + \" \" + ({salt} << 32) + \" \" + (c >> 63));\n"
                "    }\n}\n",
                False, "i32/i64 MIN/MAX and shift-by-31/32/63 masking"),
            AdversarialProbe(f"cs-float-edge-{seed}", "float_edge", lang,
                "using System;\nclass Program {\n    static void Main() {\n"
                "        float f = 16777216.0f + 1.0f;\n"
                "        Console.WriteLine(f + \" \" + Math.Round(2.5) + \" \" + Math.Round(-1.5));\n"
                "        Console.WriteLine(double.IsNaN(0.0 / 0.0) + \" \" + double.IsInfinity(1.0 / 0.0));\n"
                "    }\n}\n",
                False, "f32 precision at 2^24, ties-to-even Math.Round(2.5/-1.5), NaN/Inf"),
            AdversarialProbe(f"cs-unicode-{seed}", "unicode", lang,
                "using System;\nclass Program {\n    static void Main() {\n"
                "        string s = \"ßé²\\u00a0😀\";\n"
                "        Console.WriteLine(s.Length + \" \" + \"ß\".ToUpperInvariant() + \" \" + \"a\\u0000b\".Length);\n"
                "    }\n}\n",
                False, "UTF-16 length, sharp-S ToUpperInvariant, NBSP, emoji surrogate, NUL"),
            AdversarialProbe(f"cs-scoping-alias-{seed}", "scoping_aliasing", lang,
                "using System;\nusing System.Collections.Generic;\nclass Program {\n    static void Main() {\n"
                "        int[] a = {1, 2}; int[] b = {1, 2};\n"
                "        var m = new Dictionary<string, int>(); m[\"k\"] = 1; m[\"k\"] = 2;\n"
                "        Console.WriteLine((a == b) + \" \" + m[\"k\"]);\n    }\n}\n",
                False, "array reference identity vs value equality, duplicate map key"),
            AdversarialProbe(f"cs-trap-minabs-{seed}", "trap_boundary", lang,
                "using System;\nclass Program {\n    static void Main() {\n"
                "        int m = int.MinValue; Console.WriteLine(Math.Abs(m));\n    }\n}\n",
                True, "Math.Abs(int.MinValue) throws OverflowException"),
            AdversarialProbe(f"cs-trap-div0-{seed}", "trap_boundary", lang,
                "using System;\nclass Program {\n    static void Main() {\n"
                "        int z = 0; Console.WriteLine(1 / z);\n    }\n}\n",
                True, "integer division by zero must trap or refuse"),
        ]
    elif lang == "rust":
        probes = [
            AdversarialProbe(f"rs-int-bounds-{seed}", "boundary_int", lang,
                "fn main() {\n"
                "    let a: i32 = i32::MIN; let b: i32 = i32::MAX;\n"
                "    let c: i64 = i64::MIN; let d: i64 = i64::MAX;\n"
                "    println!(\"{} {} {} {}\", a, b, c, d);\n"
                f"    println!(\"{{}} {{}} {{}}\", 1i32.wrapping_shl(31), {salt}i32.wrapping_shl(32), c >> 63);\n"
                "    println!(\"{}\", 1u8.leading_zeros());\n}\n",
                False, "i32/i64 bounds, wrapping shifts at width, u8 leading_zeros"),
            AdversarialProbe(f"rs-float-edge-{seed}", "float_edge", lang,
                "fn main() {\n"
                "    let nz: f64 = -0.0; let f: f32 = 16777216.0_f32 + 1.0_f32;\n"
                "    println!(\"{} {} {} {}\", nz.is_sign_negative(), f, (2.5_f64).round(), (-1.5_f64).round());\n"
                "    println!(\"{} {}\", (0.0_f64 / 0.0_f64).is_nan(), (1.0_f64 / 0.0_f64).is_infinite());\n}\n",
                False, "-0.0 sign bit, f32 2^24 precision, round half away from zero, NaN/Inf"),
            AdversarialProbe(f"rs-unicode-{seed}", "unicode", lang,
                "fn main() {\n"
                "    let s = \"ßé²\\u{00a0}😀\";\n"
                "    println!(\"{} {} {}\", s.len(), s.chars().count(), \"ß\".to_uppercase());\n"
                "    println!(\"{}\", \"a\\0b\".len());\n}\n",
                False, "UTF-8 bytes vs chars, sharp-S uppercase expansion, NBSP, emoji, NUL"),
            AdversarialProbe(f"rs-scoping-shadow-{seed}", "scoping_aliasing", lang,
                "use std::collections::HashMap;\nfn main() {\n"
                "    let x = 1;\n    {\n        let x = 2;\n        println!(\"{}\", x);\n    }\n"
                "    let mut m = HashMap::new(); m.insert(\"k\", 1); m.insert(\"k\", 2);\n"
                "    println!(\"{} {}\", x, m[\"k\"]);\n}\n",
                False, "block-scoped shadowing and HashMap duplicate key overwrite"),
            AdversarialProbe(f"rs-trap-min-div-{seed}", "trap_boundary", lang,
                "fn main() {\n    let a: i64 = i64::MIN; let b: i64 = -1;\n    println!(\"{}\", a / b);\n}\n",
                True, "i64::MIN / -1 must panic/trap or refuse"),
            AdversarialProbe(f"rs-trap-oob-{seed}", "trap_boundary", lang,
                "fn main() {\n    let xs = vec![1, 2];\n    println!(\"{}\", xs[5]);\n}\n",
                True, "out-of-range slice index must panic/trap or refuse"),
        ]
    elif lang == "c":
        probes = [
            AdversarialProbe(f"c-int-bounds-{seed}", "boundary_int", lang,
                "#include <limits.h>\n#include <stdint.h>\n#include <stdio.h>\n"
                "int main(void) {\n"
                "    int32_t a = INT32_MIN; int32_t b = INT32_MAX;\n"
                "    int64_t c = INT64_MIN; int64_t d = INT64_MAX;\n"
                "    printf(\"%d %d %lld %lld\\n\", a, b, (long long)c, (long long)d);\n"
                f"    printf(\"%u %lld\\n\", (unsigned)({salt}u << 31), (long long)(c >> 63));\n"
                "    return 0;\n}\n",
                False, "INT32/INT64 MIN/MAX, unsigned << 31, arithmetic >> 63"),
            AdversarialProbe(f"c-float-edge-{seed}", "float_edge", lang,
                "#include <math.h>\n#include <stdio.h>\n"
                "int main(void) {\n"
                "    double nz = -0.0; float f = 16777216.0f + 1.0f;\n"
                "    printf(\"%d %.0f %.0f %.0f\\n\", signbit(nz) != 0, f, round(2.5), round(-1.5));\n"
                "    printf(\"%d %d\\n\", isnan(0.0 / 0.0) != 0, isinf(1.0 / 0.0) != 0);\n"
                "    return 0;\n}\n",
                False, "signbit(-0.0), f32 2^24, round(2.5/-1.5), isnan/isinf"),
            AdversarialProbe(f"c-unicode-{seed}", "unicode", lang,
                "#include <stdio.h>\n#include <string.h>\n"
                "int main(void) {\n"
                "    const char *s = \"\\xc3\\x9f\\xc3\\xa9\\xc2\\xb2\\xc2\\xa0\";\n"
                "    const char nul_s[3] = {'a', '\\0', 'b'};\n"
                "    printf(\"%zu %zu %d\\n\", strlen(s), sizeof(nul_s), (unsigned char)nul_s[2]);\n"
                "    return 0;\n}\n",
                False, "UTF-8 byte length for ß/é/²/NBSP and embedded NUL buffer"),
            AdversarialProbe(f"c-scoping-shadow-{seed}", "scoping_aliasing", lang,
                "#include <stdio.h>\n"
                "int main(void) {\n"
                "    int x = 1;\n    { int x = 2; printf(\"%d \", x); }\n"
                "    int a[2] = {10, 20}; int *p = a; p[1] = 99;\n"
                "    printf(\"%d %d\\n\", x, a[1]);\n    return 0;\n}\n",
                False, "block-scoped shadowing and pointer aliasing write"),
            AdversarialProbe(f"c-trap-min-div-{seed}", "trap_boundary", lang,
                "#include <stdint.h>\n#include <stdio.h>\n"
                "int main(void) {\n"
                "    volatile int64_t a = INT64_MIN; volatile int64_t b = -1;\n"
                "    printf(\"%lld\\n\", (long long)(a / b));\n    return 0;\n}\n",
                True, "INT64_MIN / -1 UB must trap or refuse"),
        ]
    elif lang == "cpp":
        probes = [
            AdversarialProbe(f"cpp-int-bounds-{seed}", "boundary_int", lang,
                "#include <cstdint>\n#include <iostream>\n#include <limits>\n"
                "int main() {\n"
                "    int32_t a = std::numeric_limits<int32_t>::min();\n"
                "    int32_t b = std::numeric_limits<int32_t>::max();\n"
                "    int64_t c = std::numeric_limits<int64_t>::min();\n"
                "    int64_t d = std::numeric_limits<int64_t>::max();\n"
                "    std::cout << a << ' ' << b << ' ' << c << ' ' << d << '\\n';\n"
                f"    std::cout << (uint32_t({salt}) << 31) << ' ' << (c >> 63) << '\\n';\n"
                "    return 0;\n}\n",
                False, "numeric_limits i32/i64 MIN/MAX and shift-by-width"),
            AdversarialProbe(f"cpp-float-edge-{seed}", "float_edge", lang,
                "#include <cmath>\n#include <iostream>\n"
                "int main() {\n"
                "    double nz = -0.0; float f = 16777216.0f + 1.0f;\n"
                "    std::cout << std::signbit(nz) << ' ' << (long long)f << ' ' << std::round(2.5) << ' ' << std::round(-1.5) << '\\n';\n"
                "    std::cout << std::isnan(0.0 / 0.0) << ' ' << std::isinf(1.0 / 0.0) << '\\n';\n"
                "    return 0;\n}\n",
                False, "signbit(-0.0), f32 2^24, std::round(2.5/-1.5), NaN/Inf"),
            AdversarialProbe(f"cpp-unicode-{seed}", "unicode", lang,
                "#include <iostream>\n#include <string>\n"
                "int main() {\n"
                "    std::string s = \"\\xc3\\x9f\\xc3\\xa9\\xc2\\xb2\\xc2\\xa0\";\n"
                "    std::string z(\"a\\0b\", 3);\n"
                "    std::cout << s.size() << ' ' << z.size() << ' ' << (int)(unsigned char)z[1] << '\\n';\n"
                "    return 0;\n}\n",
                False, "std::string UTF-8 byte sizes and embedded NUL"),
            AdversarialProbe(f"cpp-scoping-alias-{seed}", "scoping_aliasing", lang,
                "#include <iostream>\n#include <map>\n#include <vector>\n"
                "int main() {\n"
                "    int x = 1; { int x = 2; std::cout << x << ' '; }\n"
                "    std::vector<int> v = {1, 2}; auto copy = v; copy.push_back(3);\n"
                "    std::map<std::string, int> m; m[\"k\"] = 1; m[\"k\"] = 2;\n"
                "    std::cout << x << ' ' << v.size() << ' ' << copy.size() << ' ' << m[\"k\"] << '\\n';\n"
                "    return 0;\n}\n",
                False, "block shadowing, vector value copy vs alias, map duplicate key"),
            AdversarialProbe(f"cpp-trap-oob-{seed}", "trap_boundary", lang,
                "#include <iostream>\n#include <vector>\n"
                "int main() {\n    std::vector<int> v = {1, 2};\n    std::cout << v.at(5) << '\\n';\n    return 0;\n}\n",
                True, "vector::at out-of-range throws std::out_of_range"),
        ]
    else:  # javascript / typescript
        is_ts = lang == "typescript"
        t_num = ": number" if is_ts else ""
        t_str = ": string" if is_ts else ""
        probes = [
            AdversarialProbe(f"{lang[:2]}-int-bounds-{seed}", "boundary_int", lang,
                f"const a{t_num} = -2147483648; const b{t_num} = 2147483647;\n"
                f"console.log(a, b, (1 << 31), ({salt} << 32), (-1 >> 63));\n",
                False, "i32 bounds and JS shift-distance mod-32 semantics"),
            AdversarialProbe(f"{lang[:2]}-float-edge-{seed}", "float_edge", lang,
                f"const nz{t_num} = -0.0;\n"
                "console.log(Object.is(nz, -0), Math.round(2.5), Math.round(-1.5));\n"
                "console.log(Number.isNaN(0 / 0), !Number.isFinite(1 / 0), Math.fround(16777216) + Math.fround(1));\n",
                False, "-0.0 identity, Math.round half-toward-+inf at 2.5/-1.5, NaN/Inf, fround"),
            AdversarialProbe(f"{lang[:2]}-unicode-{seed}", "unicode", lang,
                f"const s{t_str} = \"ßé²\\u00a0😀\";\n"
                "console.log(s.length, Array.from(s).length, \"ß\".toUpperCase(), \"a\\u0000b\".length);\n",
                False, "UTF-16 code units vs code points, sharp-S uppercase, NBSP, emoji, NUL"),
            AdversarialProbe(f"{lang[:2]}-scoping-alias-{seed}", "scoping_aliasing", lang,
                f"let x{t_num} = 1; {{ let x{t_num} = 2; console.log(x); }}\n"
                "const a = [1, 2]; const b = [1, 2];\n"
                "const m = new Map<string, number>(); m.set(\"k\", 1); m.set(\"k\", 2);\n".replace("<string, number>" if not is_ts else "__NONE__", "") +
                "console.log(x, a === b, m.get(\"k\"));\n",
                False, "block shadowing, array reference identity, Map duplicate key overwrite"),
            AdversarialProbe(f"{lang[:2]}-trap-throw-{seed}", "trap_boundary", lang,
                "function boom(): never { throw new Error('trap'); }\nboom();\n".replace(": never" if not is_ts else "__NONE__", ""),
                True, "explicit thrown error must trap or refuse"),
        ]
    return probes


# ---------------------------------------------------------------------------
# Compiler-Backed Route Runner & Outcome Classifier
# ---------------------------------------------------------------------------

def _classify_route_error(route: str, exc: Exception) -> str:
    msg = str(exc).lower()
    if route == "c-rust" and "compilation failed" in msg:
        return "build_failed"
    if "compilation failed" in msg and "original" not in msg:
        return "build_failed"
    return "clean_refusal"


def _invoke_compiler_route(
    route: str,
    src_path: Path,
    out_dir: Path,
    src: str,
    dst: str,
    *,
    timeout: int = 60,
) -> tuple[dict[str, Any], str | None]:
    """Invoke a registered compiler-backed route with ``build=False`` (except c-rust).

    Returns ``(report_dict, entry_hint)``.
    """
    if route == "java-python":
        from compiler_pipeline.java_python import migrate
        report = migrate([src_path], out_dir, main=src_path.stem, timeout=timeout)
        return report, "migrated.py"
    if route == "ts-python":
        from compiler_pipeline.ts_python import migrate
        report = migrate([src_path], out_dir, entry=src_path, timeout=timeout)
        return report, "migrated.py"
    if route == "csharp-java":
        from compiler_pipeline.csharp_java import migrate
        report = migrate([src_path], out_dir, build=False, timeout=timeout)
        entry_cls = report.get("entry_class") if isinstance(report, dict) else None
        return report, (str(entry_cls) if entry_cls else None)
    if route == "c-rust":
        from compiler_pipeline.c_rust import migrate
        report = migrate([src_path], out_dir, build=True, compare=False)
        return report, "src/main.rs"
    if route in ("rust-c", "rust-cpp"):
        from compiler_pipeline.rust_c import migrate
        report = migrate([src_path], out_dir, target=dst, build=False)
        return report, f"src/migrated.{dst}"
    if route == "cpp-csharp":
        from compiler_pipeline.cpp_csharp import migrate
        report = migrate([src_path], out_dir, build=False)
        return report, None
    if route == "c-python":
        from compiler_pipeline.c_python import migrate
        report = migrate([src_path], out_dir, build=False)
        return report, "migrated.py"
    if route == "rust-java":
        from compiler_pipeline.rust_java import migrate
        report = migrate([src_path], out_dir, build=False)
        return report, "Main"
    if route == "py-migrate":
        from compiler_pipeline.py_target import migrate
        report = migrate([src_path], out_dir, target=dst, build=False)
        return report, None
    raise ValueError(f"unsupported compiler-backed route: {route!r}")


def _source_filename(src: str) -> str:
    return {
        "python": "prog.py",
        "c": "prog.c",
        "cpp": "prog.cpp",
        "java": "Main.java",
        "rust": "main.rs",
        "csharp": "Program.cs",
        "javascript": "app.mjs",
        "typescript": "app.ts",
    }[src]


def run_route_once(
    source: str,
    src: str,
    dst: str,
    *,
    route: str | None = None,
    expects_trap: bool = False,
    filename: str | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Run one source program through a registered compiler-backed route and classify outcome.

    Distinguishes:
    - ``matched``             — source and target agree (or both trap on a trap boundary)
    - ``clean_refusal``       — fail-closed route rejection
    - ``runtime_trap``        — target exited with TRAP_EXIT_CODE (70)
    - ``build_failed``        — generated target failed to compile / syntax-check
    - ``silent_wrong_output`` — P0 bug: target ran without trapping and disagreed with source
    - ``migrator_crash``      — unexpected exception in route implementation
    - ``timeout``             — build or runtime timeout
    - ``baseline_failed``     — source program failed to compile (or failed unexpectedly)
    """
    from tempfile import TemporaryDirectory

    from compiler_pipeline.c_rust import CRustError
    from compiler_pipeline.routes.contract import RouteError

    route_name = route or resolve_route(src, dst)
    if not route_name:
        return {"status": "clean_refusal", "route": None, "detail": f"no compiler-backed route for {src}->{dst}"}

    try:
        base_rc, base_out, base_err = observe_program(source, src, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "baseline_failed", "route": route_name, "detail": "source timeout"}
    except Exception as exc:
        return {"status": "baseline_failed", "route": route_name, "detail": f"source build failed: {str(exc)[:400]}"}

    if base_rc != 0 and not expects_trap:
        return {
            "status": "baseline_failed",
            "route": route_name,
            "expected": [base_rc, base_out, base_err],
            "detail": f"source exited {base_rc}: {base_err[:300]}",
        }

    expected = [base_rc, base_out, base_err]
    with TemporaryDirectory(prefix=f"umig-oracle-{route_name}-") as td:
        work = Path(td)
        src_path = work / (filename or _source_filename(src))
        src_path.write_text(source, encoding="utf-8-sig" if src == "csharp" else "utf-8")
        out_dir = work / "out"
        try:
            report, entry_hint = _invoke_compiler_route(
                route_name, src_path, out_dir, src, dst, timeout=max(60, timeout * 4),
            )
        except (RouteError, CRustError, ValueError) as exc:
            kind = _classify_route_error(route_name, exc)
            return {"status": kind, "route": route_name, "expected": expected, "detail": str(exc)[:600]}
        except Exception as exc:
            return {
                "status": "migrator_crash",
                "route": route_name,
                "expected": expected,
                "detail": f"{type(exc).__name__}: {str(exc)[:500]}",
            }

        stage, act_rc, act_out, act_err = observe_directory(out_dir, dst, entry=entry_hint, timeout=timeout)
        if stage == "timeout":
            return {"status": "timeout", "route": route_name, "expected": expected, "detail": act_err}
        if stage == "build_failed":
            return {"status": "build_failed", "route": route_name, "expected": expected, "detail": act_err[:600]}

        actual = [act_rc, act_out, act_err]
        # Trap boundary: source failed/raised.
        if base_rc != 0:
            if act_rc != 0:
                return {
                    "status": "matched",
                    "route": route_name,
                    "expected": expected,
                    "actual": actual,
                    "trap_matched": True,
                    "detail": f"both failed/trapped (source rc={base_rc}, target rc={act_rc})",
                }
            return {
                "status": "silent_wrong_output",
                "route": route_name,
                "expected": expected,
                "actual": actual,
                "detail": f"source failed (rc={base_rc}) but target exited 0 with stdout={act_out[:200]!r}",
            }

        # Source succeeded (rc == 0).
        if act_rc == TRAP_EXIT_CODE:
            return {
                "status": "runtime_trap",
                "route": route_name,
                "expected": expected,
                "actual": actual,
                "detail": f"target trapped with exit {TRAP_EXIT_CODE}: {act_err[:300]}",
            }
        if act_rc == 0 and act_out == base_out:
            return {
                "status": "matched",
                "route": route_name,
                "expected": expected,
                "actual": actual,
                "traps_declared": len((report or {}).get("traps", {}) or {}),
            }
        err_hint = f" stderr={act_err.strip().splitlines()[-1][:160]!r}" if act_err.strip() else ""
        return {
            "status": "silent_wrong_output",
            "route": route_name,
            "expected": expected,
            "actual": actual,
            "detail": f"rc {base_rc}->{act_rc} stdout expected={base_out[:180]!r} actual={act_out[:180]!r}{err_hint}",
        }

def _stability_entry(src: str, dst: str, source: str, expected: list[Any], seed: int) -> dict[str, Any]:
    digest = hashlib.sha256(f"{src}:{dst}:{source}".encode("utf-8")).hexdigest()[:10]
    return {
        "id": f"oracle-{src}-{dst}-{digest}",
        "source": source,
        "src": src,
        "dst": dst,
        "expected": expected,
        "reject": None,
        "seed": seed,
    }


def _check_lir_once(source: str, src: str, dst: str) -> dict[str, Any]:
    """Run LIR lowering + memory verification + dual-optimizer eval_lir_function."""
    from compiler_pipeline.ir_verify import eval_lir_function
    from compiler_pipeline.lir import (
        contract_for_language,
        from_uir,
        lower_lir_for_target,
        optimize_lir,
    )
    from compiler_pipeline.memory_model import verify_memory_equivalence
    from universal_migrator.uir.disposition import enforce_dispositions
    from universal_migrator.uir.frontends import parse_to_uir
    from universal_migrator.uir.optimizer import optimize_uir
    from universal_migrator.uir.typecheck import infer_types

    try:
        mod = parse_to_uir(source, src, module_name="oracle_mod")
        enforce_dispositions(mod.dispositions, allow_partial=False)
        infer_types(mod)
        src_contract = contract_for_language(src)
        tgt_contract = contract_for_language(dst)
        src_lir = from_uir(mod, source_contract=src_contract)
        tgt_off = lower_lir_for_target(src_lir, tgt_contract)
        mem_off = verify_memory_equivalence(src_lir, tgt_off)
        if mem_off["status"] in ("UNSOUND_LOWERING", "MISMATCH"):
            return {"status": "runtime_mismatch", "detail": f"mem_off={mem_off['status']}"}

        optimize_uir(mod)
        opt_lir = optimize_lir(from_uir(mod, source_contract=src_contract))
        tgt_on = lower_lir_for_target(opt_lir, tgt_contract)
        mem_on = verify_memory_equivalence(opt_lir, tgt_on)
        if mem_on["status"] in ("UNSOUND_LOWERING", "MISMATCH"):
            return {"status": "runtime_mismatch", "detail": f"mem_on={mem_on['status']}"}
    except Exception as exc:
        return {"status": "rejected", "detail": str(exc)[:400]}

    # Evaluate __main__ across source, opt=False target, and opt=True target
    if "__main__" not in src_lir["functions"]:
        return {"status": "rejected", "detail": "no __main__"}
    s_res = eval_lir_function(src_lir["functions"]["__main__"], [], max_steps=5000, callees=src_lir["functions"])
    t_off = eval_lir_function(tgt_off["functions"]["__main__"], [], max_steps=5000, callees=tgt_off["functions"])
    t_on = eval_lir_function(tgt_on["functions"]["__main__"], [], max_steps=5000, callees=tgt_on["functions"])
    if "unsupported" in (s_res["status"], t_off["status"], t_on["status"]):
        return {"status": "rejected", "detail": f"eval unsupported: {s_res.get('error_kind') or t_off.get('error_kind') or t_on.get('error_kind')}"}
    if s_res["status"] != "ok":
        return {"status": "baseline_failed", "detail": f"source eval {s_res['status']}:{s_res.get('error_kind')}"}

    s_key = (s_res["status"], s_res["value"], s_res.get("stdout", ""))
    off_key = (t_off["status"], t_off["value"], t_off.get("stdout", ""))
    on_key = (t_on["status"], t_on["value"], t_on.get("stdout", ""))
    if off_key != on_key and off_key == s_key:
        return {"status": "opt_divergence", "expected": [0, s_key[2], ""], "off": off_key, "on": on_key, "source": s_key}
    if off_key != s_key or on_key != s_key:
        return {"status": "runtime_mismatch", "expected": [0, s_key[2], ""], "off": off_key, "on": on_key, "source": s_key}
    return {"status": "matched", "expected": [0, s_key[2], ""]}


def _check_exec_once(source: str, src: str, dst: str, *, timeout: int = 15) -> dict[str, Any]:
    """Run real source compiler/runtime vs migrate_source(opt=False & opt=True) on target toolchain."""
    from universal_migrator.uir.pipeline import migrate_source

    try:
        baseline = list(observe_program(source, src, timeout=timeout))
    except subprocess.TimeoutExpired:
        return {"status": "baseline_failed", "detail": "source timeout"}
    except Exception as exc:
        return {"status": "baseline_failed", "detail": str(exc)[:400]}
    if baseline[0] != 0:
        return {"status": "baseline_failed", "detail": f"source rc={baseline[0]}: {baseline[2][:300]}"}

    try:
        code_off = migrate_source(source, src, dst, optimize=False, use_cache=False)
        code_on = migrate_source(source, src, dst, optimize=True, use_cache=False)
    except Exception as exc:
        return {"status": "rejected", "detail": str(exc)[:400]}

    try:
        res_off = list(observe_program(code_off, dst, timeout=timeout))
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "expected": baseline, "detail": "target opt=False timeout"}
    except Exception as exc:
        return {"status": "build_failed", "expected": baseline, "detail": f"opt=False: {str(exc)[:400]}"}

    try:
        res_on = list(observe_program(code_on, dst, timeout=timeout))
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "expected": baseline, "detail": "target opt=True timeout"}
    except Exception as exc:
        return {"status": "build_failed", "expected": baseline, "detail": f"opt=True: {str(exc)[:400]}"}

    if res_off == baseline and res_on != baseline:
        return {"status": "opt_divergence", "expected": baseline, "off": res_off, "on": res_on}
    if res_off != baseline or res_on != baseline:
        return {"status": "runtime_mismatch", "expected": baseline, "off": res_off, "on": res_on}
    return {"status": "matched", "expected": baseline}


def run_direction_oracle(
    src: str,
    dst: str,
    *,
    count: int = 100,
    exec_count: int = 0,
    mode: str = "lir",
    engine: str = "uir",
    adversarial: bool = False,
    base_seed: int = 1,
    complexity: int = 2,
    data_count: int = 0,
    max_shrink_cases: int = 5,
    max_shrink_steps: int = 120,
    timeout: int = 15,
) -> dict[str, Any]:
    """Run differential fuzzing for one direction and return fixed-denominator metrics.

    ``engine`` selects ``"uir"`` (default, ``migrate_source`` / LIR), ``"routes"``
    (registered compiler-backed routes), or ``"both"``.
    ``adversarial=True`` injects boundary ints, float edge cases, non-ASCII Unicode,
    block shadowing / aliasing / mutation-during-iteration, and trap-boundary probes.
    ``data_count`` programs over text, lists, maps and objects are compiled and run as well (see oracle_data; C has none).
    """
    from compiler_pipeline import oracle_data

    if src not in ALL_LANGS or dst not in ALL_LANGS or src == dst:
        raise ValueError(f"invalid direction: {src!r} -> {dst!r}")
    if mode not in ("lir", "exec", "hybrid"):
        raise ValueError(f"invalid oracle mode: {mode!r}")
    if engine not in ("uir", "routes", "both"):
        raise ValueError(f"invalid oracle engine: {engine!r}")

    t0 = time.monotonic()
    route_name = resolve_route(src, dst)
    stats = {
        "direction": f"{src}-{dst}",
        "source": src,
        "target": dst,
        "mode": mode,
        "engine": engine,
        "route": route_name,
        "adversarial": adversarial,
        "generated": 0,
        "baseline_ok": 0,
        "accepted": 0,
        "rejected": 0,
        "clean_refusal": 0,
        "matched_opt_off": 0,
        "matched_opt_on": 0,
        "matched": 0,
        "runtime_trap": 0,
        "build_failed": 0,
        "timeout": 0,
        "runtime_mismatch": 0,
        "silent_wrong_output": 0,
        "migrator_crash": 0,
        "opt_divergence": 0,
    }
    mismatches: list[dict[str, Any]] = []
    seen_shrink = 0

    def record_result(
        prog: Any,
        seed: int,
        res: dict[str, Any],
        checker: Callable[[str], dict[str, Any]] | None,
        label: str,
        *,
        source_text: str | None = None,
    ) -> None:
        nonlocal seen_shrink
        data = isinstance(prog, oracle_data.DataProgram)

        def spell(p: Any) -> str:
            if isinstance(p, str):
                return p
            if isinstance(p, AdversarialProbe):
                return p.code
            return oracle_data.render(p) if data else render_program(p, src)

        st = res["status"]
        stats["generated"] += 1
        if st == "baseline_failed":
            return
        stats["baseline_ok"] += 1
        if st in ("rejected", "clean_refusal"):
            stats["rejected"] += 1
            stats["clean_refusal"] += 1
            return
        stats["accepted"] += 1
        if st == "matched":
            stats["matched"] += 1
            stats["matched_opt_off"] += 1
            stats["matched_opt_on"] += 1
            return
        if st == "silent_wrong_output":
            stats["silent_wrong_output"] += 1
            stats["runtime_mismatch"] += 1
        elif st == "runtime_mismatch":
            stats["runtime_mismatch"] += 1
            stats["silent_wrong_output"] += 1
        elif st in stats:
            stats[st] += 1
        else:
            stats["runtime_mismatch"] += 1
            stats["silent_wrong_output"] += 1

        if seen_shrink < max_shrink_cases:
            seen_shrink += 1
            shrunk_src = source_text if source_text is not None else spell(prog)
            shrink_steps = 0
            if checker is not None and isinstance(prog, (OracleProgram, oracle_data.DataProgram)):
                def pred(cand: Any) -> bool:
                    cr = checker(spell(cand))
                    return cr["status"] == st
                if data:
                    shrunk_prog = oracle_data.shrink(prog, pred, max_steps=max_shrink_steps)
                    shrink_steps = max_shrink_steps
                else:
                    shrunk_prog, shrink_steps = shrink_program(prog, src, pred, max_steps=max_shrink_steps)
                shrunk_src = spell(shrunk_prog)
                shrunk_res = checker(shrunk_src)
                exp_val = shrunk_res.get("expected", res.get("expected", [0, "", ""]))
            else:
                exp_val = res.get("expected", [0, "", ""])
            entry = _stability_entry(src, dst, shrunk_src, exp_val, seed)
            mismatches.append({
                "kind": st,
                "layer": label,
                "route": res.get("route"),
                "seed": seed,
                "shrink_steps": shrink_steps,
                "detail": res.get("detail") or f"off={res.get('off')} on={res.get('on')}",
                "stability_case": entry,
            })

    if engine in ("uir", "both"):
        if mode in ("lir", "hybrid"):
            for i in range(count):
                seed = base_seed + i
                prog = generate_program(seed, src, complexity=complexity, adversarial=adversarial)
                source = render_program(prog, src)
                res = _check_lir_once(source, src, dst)
                record_result(prog, seed, res, lambda s: _check_lir_once(s, src, dst), "lir")

        exec_iters = count if mode == "exec" else (exec_count if mode == "hybrid" else 0)
        if exec_iters > 0:
            for i in range(exec_iters):
                seed = base_seed + i
                prog = generate_program(seed, src, complexity=complexity, adversarial=adversarial)
                source = render_program(prog, src)
                res = _check_exec_once(source, src, dst, timeout=timeout)
                record_result(prog, seed, res, lambda s: _check_exec_once(s, src, dst, timeout=timeout), "exec")
        for seed in range(base_seed, base_seed + data_count) if src in oracle_data.SOURCES and mode != "lir" else ():
            program = oracle_data.generate(seed, src, adversarial=adversarial)
            res = _check_exec_once(oracle_data.render(program), src, dst, timeout=timeout)
            record_result(program, seed, res, lambda s: _check_exec_once(s, src, dst, timeout=timeout), "data")

    if engine in ("routes", "both") and route_name is not None:
        route_iters = count if (engine == "routes" and mode == "exec") else (exec_count if exec_count > 0 else count)
        for i in range(route_iters):
            seed = base_seed + i
            prog = generate_program(seed, src, complexity=complexity, adversarial=adversarial)
            source = render_program(prog, src)
            res = run_route_once(source, src, dst, route=route_name, timeout=timeout)
            record_result(
                prog,
                seed,
                res,
                lambda s: run_route_once(s, src, dst, route=route_name, timeout=timeout),
                f"route:{route_name}",
            )
        if adversarial:
            for probe in generate_adversarial_probes(src, seed=base_seed):
                res = run_route_once(
                    probe.code,
                    src,
                    dst,
                    route=route_name,
                    expects_trap=probe.expects_trap,
                    timeout=timeout,
                )
                record_result(
                    probe,
                    base_seed,
                    res,
                    None,
                    f"route:{route_name}:adversarial:{probe.category}",
                    source_text=probe.code,
                )
        for seed in range(base_seed, base_seed + data_count) if src in oracle_data.SOURCES else ():
            program = oracle_data.generate(seed, src, adversarial=adversarial)
            source = oracle_data.render(program)
            res = run_route_once(source, src, dst, route=route_name, timeout=timeout)
            record_result(
                program,
                seed,
                res,
                lambda s: run_route_once(s, src, dst, route=route_name, timeout=timeout),
                f"route:{route_name}:data",
            )

    elapsed = max(1e-6, time.monotonic() - t0)
    acc = stats["accepted"]
    gen = stats["generated"]
    stats["reliability"] = (stats["matched"] / acc) if acc else None
    stats["mismatch_rate"] = ((acc - stats["matched"]) / acc) if acc else None
    stats["acceptance_rate"] = (acc / gen) if gen else None
    stats["elapsed_s"] = round(elapsed, 3)
    stats["programs_per_sec"] = round(gen / elapsed, 1)
    stats["mismatches"] = mismatches
    return stats


# ---------------------------------------------------------------------------
# Stability Corpus Appender (Idempotent)
# ---------------------------------------------------------------------------

def append_stability_cases(path: Path, cases: list[dict[str, Any]]) -> int:
    """Append unique minimal oracle cases to validation/uir-stability.json."""
    existing: list[dict[str, Any]] = []
    if path.is_file():
        existing = json.loads(path.read_text(encoding="utf-8"))
    seen_ids = {row["id"] for row in existing}
    seen_keys = {(row["src"], row["dst"], row["source"]) for row in existing}
    added = 0
    for item in cases:
        case = item.get("stability_case", item)
        key = (case["src"], case["dst"], case["source"])
        if case["id"] in seen_ids or key in seen_keys:
            continue
        clean = {
            "id": case["id"],
            "source": case["source"],
            "src": case["src"],
            "dst": case["dst"],
            "expected": case["expected"],
            "reject": case.get("reject"),
        }
        existing.append(clean)
        seen_ids.add(clean["id"])
        seen_keys.add(key)
        added += 1
    if added:
        path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return added
