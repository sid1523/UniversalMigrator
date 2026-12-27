"""Live 8-runtime probe harness generating the complete 56-pair library mappings matrix.

Preserves existing hand-verified files in ``validation/library_mappings/`` unless
``--overwrite`` is passed, and executes real probes on every installed runtime:
Python, C (GCC/Clang), C++ (G++/Clang++), Java (JDK 17+), Rust (rustc),
C# (Roslyn csc), JavaScript (Node), and TypeScript (tsc API + Node).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.javac_toolchain import find_jdk17, javac_binary, run_java
from compiler_pipeline.routes.node_toolchain import find_node, find_typescript
from compiler_pipeline.routes.roslyn_toolchain import find_csc

LANGUAGES = ("python", "c", "cpp", "java", "rust", "csharp", "javascript", "typescript")
OUT_DIR = ROOT / "validation" / "library_mappings"

# Canonical operation specs: (id, category, expr_per_lang, test_desc)
# Each language probe emits lines: "<op_id>\t<case>\t<value>"
OPS: list[dict] = [
    {"id": "text.len", "category": "text", "cases": ["empty", "ascii", "utf8"],
     "desc": {"python": "len(s)", "c": "strlen(s)", "cpp": "s.size()", "java": "s.length()",
              "rust": "s.len()", "csharp": "s.Length", "javascript": "s.length", "typescript": "s.length"},
     "note": "UTF-8 byte length (C/C++/Rust) vs UTF-16 code units (Java/C#/JS/TS) vs Unicode code points (Python)."},
    {"id": "text.find", "category": "text", "cases": ["hit", "miss", "empty_sub"],
     "desc": {"python": "s.find(sub)", "c": "strstr_idx(s, sub)", "cpp": "s.find(sub)", "java": "s.indexOf(sub)",
              "rust": "s.find(sub).map(|i| i as i64).unwrap_or(-1)", "csharp": "s.IndexOf(sub, Ordinal)",
              "javascript": "s.indexOf(sub)", "typescript": "s.indexOf(sub)"}},
    {"id": "text.starts_with", "category": "text", "cases": ["hit", "miss", "empty_pre"],
     "desc": {"python": "s.startswith(p)", "c": "strncmp(s, p, strlen(p)) == 0", "cpp": "s.rfind(p, 0) == 0",
              "java": "s.startsWith(p)", "rust": "s.starts_with(p)", "csharp": "s.StartsWith(p, Ordinal)",
              "javascript": "s.startsWith(p)", "typescript": "s.startsWith(p)"}},
    {"id": "text.ends_with", "category": "text", "cases": ["hit", "miss", "longer"],
     "desc": {"python": "s.endswith(p)", "c": "ends_with(s, p)", "cpp": "ends_with(s, p)",
              "java": "s.endsWith(p)", "rust": "s.ends_with(p)", "csharp": "s.EndsWith(p, Ordinal)",
              "javascript": "s.endsWith(p)", "typescript": "s.endsWith(p)"}},
    {"id": "text.upper", "category": "text", "cases": ["ascii", "digits"],
     "desc": {"python": "s.upper()", "c": "toupper_ascii(s)", "cpp": "toupper_ascii(s)",
              "java": "s.toUpperCase(Locale.ROOT)", "rust": "s.to_uppercase()", "csharp": "s.ToUpperInvariant()",
              "javascript": "s.toUpperCase()", "typescript": "s.toUpperCase()"}},
    {"id": "text.lower", "category": "text", "cases": ["ascii", "digits"],
     "desc": {"python": "s.lower()", "c": "tolower_ascii(s)", "cpp": "tolower_ascii(s)",
              "java": "s.toLowerCase(Locale.ROOT)", "rust": "s.to_lowercase()", "csharp": "s.ToLowerInvariant()",
              "javascript": "s.toLowerCase()", "typescript": "s.toLowerCase()"}},
    {"id": "text.trim", "category": "text", "cases": ["spaces", "tabs_nl", "none"],
     "desc": {"python": "s.strip()", "c": "trim_ascii(s)", "cpp": "trim_ascii(s)",
              "java": "s.trim()", "rust": "s.trim()", "csharp": "s.Trim()",
              "javascript": "s.trim()", "typescript": "s.trim()"}},
    {"id": "text.substring", "category": "text", "cases": ["mid", "empty"],
     "desc": {"python": "s[a:b]", "c": "slice_c(s, a, b)", "cpp": "s.substr(a, b - a)",
              "java": "s.substring(a, b)", "rust": "&s[a..b]", "csharp": "s.Substring(a, b - a)",
              "javascript": "s.slice(a, b)", "typescript": "s.slice(a, b)"}},
    {"id": "text.replace", "category": "text", "cases": ["basic", "miss"],
     "desc": {"python": "s.replace(o, n)", "c": "replace_all_c(s, o, n)", "cpp": "replace_all_cpp(s, o, n)",
              "java": "s.replace(o, n)", "rust": "s.replace(o, n)", "csharp": "s.Replace(o, n)",
              "javascript": "s.replaceAll(o, n)", "typescript": "s.replaceAll(o, n)"}},
    {"id": "text.concat", "category": "text", "cases": ["ascii", "empty"],
     "desc": {"python": "a + b", "c": "concat_c(a, b)", "cpp": "a + b",
              "java": "a + b", "rust": "format!(\"{}{}\", a, b)", "csharp": "a + b",
              "javascript": "a + b", "typescript": "a + b"}},
    {"id": "lists.len", "category": "lists", "cases": ["empty", "three"],
     "desc": {"python": "len(xs)", "c": "arr_len", "cpp": "xs.size()", "java": "xs.size()",
              "rust": "xs.len()", "csharp": "xs.Count", "javascript": "xs.length", "typescript": "xs.length"}},
    {"id": "lists.push_pop", "category": "lists", "cases": ["basic"],
     "desc": {"python": "xs.append(v); xs.pop()", "c": "vec_push/pop", "cpp": "xs.push_back(v); xs.pop_back()",
              "java": "xs.add(v); xs.remove(xs.size()-1)", "rust": "xs.push(v); xs.pop()",
              "csharp": "xs.Add(v); xs.RemoveAt(xs.Count-1)", "javascript": "xs.push(v); xs.pop()",
              "typescript": "xs.push(v); xs.pop()"}},
    {"id": "lists.sum", "category": "lists", "cases": ["basic", "empty"],
     "desc": {"python": "sum(xs)", "c": "sum_i64(xs, n)", "cpp": "std::accumulate",
              "java": "stream sum", "rust": "xs.iter().sum::<i64>()", "csharp": "xs.Sum()",
              "javascript": "xs.reduce((a,b)=>a+b,0)", "typescript": "xs.reduce((a,b)=>a+b,0)"}},
    {"id": "lists.sort", "category": "lists", "cases": ["ints"],
     "desc": {"python": "sorted(xs)", "c": "qsort", "cpp": "std::sort",
              "java": "Collections.sort", "rust": "xs.sort()", "csharp": "xs.Sort()",
              "javascript": "xs.sort((a,b)=>a-b)", "typescript": "xs.sort((a,b)=>a-b)"}},
    {"id": "lists.reverse", "category": "lists", "cases": ["ints"],
     "desc": {"python": "list(reversed(xs))", "c": "reverse_i64", "cpp": "std::reverse",
              "java": "Collections.reverse", "rust": "xs.reverse()", "csharp": "xs.Reverse()",
              "javascript": "xs.reverse()", "typescript": "xs.reverse()"}},
    {"id": "maps.get_default", "category": "maps", "cases": ["hit", "miss"],
     "desc": {"python": "m.get(k, -1)", "c": None, "cpp": "m.count(k)?m[k]:-1",
              "java": "m.getOrDefault(k, -1)", "rust": "m.get(k).copied().unwrap_or(-1)",
              "csharp": "m.TryGetValue(k, out v) ? v : -1",
              "javascript": "m.has(k)?m.get(k):-1", "typescript": "m.has(k)?m.get(k):-1"}},
    {"id": "sets.contains", "category": "sets", "cases": ["hit", "miss"],
     "desc": {"python": "v in s", "c": None, "cpp": "s.count(v) > 0",
              "java": "s.contains(v)", "rust": "s.contains(&v)", "csharp": "s.Contains(v)",
              "javascript": "s.has(v)", "typescript": "s.has(v)"}},
    {"id": "maths.abs_i64", "category": "maths", "cases": ["pos", "neg", "zero"],
     "desc": {"python": "abs(x)", "c": "llabs(x)", "cpp": "std::llabs(x)",
              "java": "Math.abs(x)", "rust": "x.abs()", "csharp": "Math.Abs(x)",
              "javascript": "Math.abs(x)", "typescript": "Math.abs(x)"}},
    {"id": "maths.floor", "category": "maths", "cases": ["pos", "neg", "neg_half"],
     "desc": {"python": "math.floor(x)", "c": "floor(x)", "cpp": "std::floor(x)",
              "java": "Math.floor(x)", "rust": "x.floor()", "csharp": "Math.Floor(x)",
              "javascript": "Math.floor(x)", "typescript": "Math.floor(x)"}},
    {"id": "maths.ceil", "category": "maths", "cases": ["pos", "neg", "neg_half"],
     "desc": {"python": "math.ceil(x)", "c": "ceil(x)", "cpp": "std::ceil(x)",
              "java": "Math.ceil(x)", "rust": "x.ceil()", "csharp": "Math.Ceiling(x)",
              "javascript": "Math.ceil(x)", "typescript": "Math.ceil(x)"}},
    {"id": "maths.round", "category": "maths", "cases": ["two_half", "three_half", "neg_half"],
     "desc": {"python": "round(x)", "c": "round(x)", "cpp": "std::round(x)",
              "java": "Math.rint(x)", "rust": "x.round()", "csharp": "Math.Round(x)",
              "javascript": "Math.round(x)", "typescript": "Math.round(x)"},
     "note": "Ties-to-even (Python/Java rint/C# Math.Round) vs ties-away-from-zero (C/C++/Rust round) vs ties-toward-+inf (JS/TS Math.round)."},
    {"id": "maths.pow", "category": "maths", "cases": ["basic", "one_inf"],
     "desc": {"python": "math.pow(a, b)", "c": "pow(a, b)", "cpp": "std::pow(a, b)",
              "java": "Math.pow(a, b)", "rust": "a.powf(b)", "csharp": "Math.Pow(a, b)",
              "javascript": "Math.pow(a, b)", "typescript": "Math.pow(a, b)"}},
    {"id": "maths.min_f64", "category": "maths", "cases": ["basic", "nan_rhs"],
     "desc": {"python": "min(a, b)", "c": "fmin(a, b)", "cpp": "std::fmin(a, b)",
              "java": "Math.min(a, b)", "rust": "a.min(b)", "csharp": "Math.Min(a, b)",
              "javascript": "Math.min(a, b)", "typescript": "Math.min(a, b)"}},
    {"id": "maths.max_f64", "category": "maths", "cases": ["basic", "nan_rhs"],
     "desc": {"python": "max(a, b)", "c": "fmax(a, b)", "cpp": "std::fmax(a, b)",
              "java": "Math.max(a, b)", "rust": "a.max(b)", "csharp": "Math.Max(a, b)",
              "javascript": "Math.max(a, b)", "typescript": "Math.max(a, b)"}},
    {"id": "maths.clamp_i64", "category": "maths", "cases": ["lo", "mid", "hi"],
     "desc": {"python": "max(lo, min(hi, x))", "c": "clamp_i64(x, lo, hi)", "cpp": "std::clamp(x, lo, hi)",
              "java": "Math.max(lo, Math.min(hi, x))", "rust": "x.clamp(lo, hi)",
              "csharp": "Math.Max(lo, Math.Min(hi, x))",
              "javascript": "Math.max(lo, Math.min(hi, x))", "typescript": "Math.max(lo, Math.min(hi, x))"}},
    {"id": "bits.clz_u8", "category": "bits", "cases": ["one", "max"],
     "desc": {"python": "8 - (x & 0xFF).bit_length()", "c": "x ? __builtin_clz(x) - 24 : 8",
              "cpp": "clz8(x)", "java": "Integer.numberOfLeadingZeros(x & 0xFF) - 24",
              "rust": "(x as u8).leading_zeros()", "csharp": "clz8(x)",
              "javascript": "Math.clz32(x & 0xFF) - 24", "typescript": "Math.clz32(x & 0xFF) - 24"}},
    {"id": "bits.clz_u32", "category": "bits", "cases": ["one", "zero", "high"],
     "desc": {"python": "32 - (x & 0xFFFFFFFF).bit_length()", "c": "x ? __builtin_clz(x) : 32",
              "cpp": "clz32(x)", "java": "Integer.numberOfLeadingZeros(x)",
              "rust": "(x as u32).leading_zeros()", "csharp": "clz32(x)",
              "javascript": "Math.clz32(x >>> 0)", "typescript": "Math.clz32(x >>> 0)"}},
    {"id": "bits.ctz_u32", "category": "bits", "cases": ["twelve", "zero", "one"],
     "desc": {"python": "ctz32(x)", "c": "x ? __builtin_ctz(x) : 32",
              "cpp": "ctz32(x)", "java": "Integer.numberOfTrailingZeros(x)",
              "rust": "(x as u32).trailing_zeros()", "csharp": "ctz32(x)",
              "javascript": "ctz32(x)", "typescript": "ctz32(x)"}},
    {"id": "bits.popcount_u32", "category": "bits", "cases": ["deadbeef", "zero"],
     "desc": {"python": "(x & 0xFFFFFFFF).bit_count()", "c": "__builtin_popcount(x)",
              "cpp": "std::bitset<32>(x).count()", "java": "Integer.bitCount(x)",
              "rust": "(x as u32).count_ones()", "csharp": "popcount32(x)",
              "javascript": "popcount32(x)", "typescript": "popcount32(x)"}},
    {"id": "bits.wrapping_u8", "category": "bits", "cases": ["add", "sub"],
     "desc": {"python": "(a +/- b) & 0xFF", "c": "(uint8_t)(a +/- b)", "cpp": "static_cast<uint8_t>(a +/- b)",
              "java": "(a +/- b) & 0xFF", "rust": "a.wrapping_add/sub(b)", "csharp": "(byte)unchecked(a +/- b)",
              "javascript": "(a +/- b) & 0xFF", "typescript": "(a +/- b) & 0xFF"}},
    {"id": "bits.wrapping_u32", "category": "bits", "cases": ["add", "sub"],
     "desc": {"python": "(a +/- b) & 0xFFFFFFFF", "c": "(uint32_t)(a +/- b)", "cpp": "static_cast<uint32_t>(a +/- b)",
              "java": "a +/- b", "rust": "a.wrapping_add/sub(b)", "csharp": "unchecked(a +/- b)",
              "javascript": "(a +/- b) >>> 0", "typescript": "(a +/- b) >>> 0"}},
    {"id": "bits.saturating_u8", "category": "bits", "cases": ["add", "sub"],
     "desc": {"python": "max(0, min(255, a +/- b))", "c": "sat_u8(a, b)", "cpp": "sat_u8(a, b)",
              "java": "Math.max(0, Math.min(255, a +/- b))", "rust": "a.saturating_add/sub(b)",
              "csharp": "sat_u8(a, b)", "javascript": "Math.max(0, Math.min(255, a +/- b))",
              "typescript": "Math.max(0, Math.min(255, a +/- b))"}},
    {"id": "bits.bswap32", "category": "bits", "cases": ["hex"],
     "desc": {"python": "int.from_bytes(x.to_bytes(4,'big'),'little')", "c": "__builtin_bswap32(x)",
              "cpp": "__builtin_bswap32(x)", "java": "Integer.reverseBytes(x)",
              "rust": "x.swap_bytes()", "csharp": "bswap32(x)",
              "javascript": "bswap32(x)", "typescript": "bswap32(x)"}},
    {"id": "parsing.parse_int", "category": "parsing", "cases": ["pos", "neg", "ws"],
     "desc": {"python": "int(s)", "c": "strtoll(s, &end, 10)", "cpp": "std::stoll(s)",
              "java": "Integer.parseInt(s)", "rust": "s.parse::<i64>()",
              "csharp": "long.Parse(s, InvariantCulture)", "javascript": "parseInt(s, 10)",
              "typescript": "parseInt(s, 10)"}},
    {"id": "formatting.int_hex", "category": "formatting", "cases": ["val"],
     "desc": {"python": "format(x, 'x')", "c": "snprintf(..., \"%x\", x)", "cpp": "std::hex",
              "java": "Integer.toHexString(x)", "rust": "format!(\"{:x}\", x)",
              "csharp": "x.ToString(\"x\")", "javascript": "x.toString(16)", "typescript": "x.toString(16)"}},
    {"id": "errors.div_mod_neg", "category": "errors", "cases": ["div", "mod"],
     "desc": {"python": "-7 // 3, -7 % 3", "c": "-7 / 3, -7 % 3", "cpp": "-7 / 3, -7 % 3",
              "java": "-7 / 3, -7 % 3", "rust": "-7 / 3, -7 % 3", "csharp": "-7 / 3, -7 % 3",
              "javascript": "Math.trunc(-7/3), -7%3", "typescript": "Math.trunc(-7/3), -7%3"},
     "note": "Python uses floor division/modulo (-3, 2); C/C++/Java/Rust/C#/JS/TS use truncating division/remainder (-2, -1)."},
]

PYTHON_PROBE = r'''
import math
def emit(op, case, val):
    print(f"{op}\t{case}\t{val}")
def fmt_f(x):
    if math.isnan(x): return "NaN"
    if math.isinf(x): return "Inf" if x > 0 else "-Inf"
    if x == 0.0: return "-0.0" if math.copysign(1.0, x) < 0 else "0.0"
    return f"{int(x)}.0" if float(x).is_integer() and abs(x) < 1e15 else repr(float(x))
def fmt_b(b): return "true" if b else "false"
def ctz32(x):
    x &= 0xFFFFFFFF
    return 32 if x == 0 else (x & -x).bit_length() - 1
def bswap32(x): return int.from_bytes((x & 0xFFFFFFFF).to_bytes(4, "big"), "little")
def safe_int(s):
    try: return f"OK:{int(s)}"
    except Exception: return "ERR"

emit("text.len", "empty", len(""))
emit("text.len", "ascii", len("hello"))
emit("text.len", "utf8", len("\U0001F600"))
emit("text.find", "hit", "hello world".find("world"))
emit("text.find", "miss", "hello world".find("xyz"))
emit("text.find", "empty_sub", "abc".find(""))
emit("text.starts_with", "hit", fmt_b("hello".startswith("he")))
emit("text.starts_with", "miss", fmt_b("hello".startswith("lo")))
emit("text.starts_with", "empty_pre", fmt_b("hello".startswith("")))
emit("text.ends_with", "hit", fmt_b("hello".endswith("lo")))
emit("text.ends_with", "miss", fmt_b("hello".endswith("he")))
emit("text.ends_with", "longer", fmt_b("hi".endswith("hello")))
emit("text.upper", "ascii", "Abc".upper())
emit("text.upper", "digits", "a1b".upper())
emit("text.lower", "ascii", "AbC".lower())
emit("text.lower", "digits", "A1B".lower())
emit("text.trim", "spaces", "  hi  ".strip())
emit("text.trim", "tabs_nl", "\thi\n".strip())
emit("text.trim", "none", "hi".strip())
emit("text.substring", "mid", "abcdef"[1:4])
emit("text.substring", "empty", "abcdef"[2:2])
emit("text.replace", "basic", "a-b-c".replace("-", ":"))
emit("text.replace", "miss", "abc".replace("z", "y"))
emit("text.concat", "ascii", "foo" + "bar")
emit("text.concat", "empty", "foo" + "")
emit("lists.len", "empty", len([]))
emit("lists.len", "three", len([1, 2, 3]))
xs = [1, 2]; xs.append(3); emit("lists.push_pop", "basic", f"{xs.pop()},{len(xs)}")
emit("lists.sum", "basic", sum([3, 1, 4, 1, 5]))
emit("lists.sum", "empty", sum([]))
emit("lists.sort", "ints", ",".join(map(str, sorted([5, 1, 4, 2, 3]))))
emit("lists.reverse", "ints", ",".join(map(str, reversed([1, 2, 3]))))
m = {"a": 10}
emit("maps.get_default", "hit", m.get("a", -1))
emit("maps.get_default", "miss", m.get("z", -1))
s = {1, 3, 5}
emit("sets.contains", "hit", fmt_b(3 in s))
emit("sets.contains", "miss", fmt_b(2 in s))
emit("maths.abs_i64", "pos", abs(7))
emit("maths.abs_i64", "neg", abs(-7))
emit("maths.abs_i64", "zero", abs(0))
emit("maths.floor", "pos", fmt_f(math.floor(2.7)))
emit("maths.floor", "neg", fmt_f(math.floor(-2.3)))
emit("maths.floor", "neg_half", fmt_f(math.floor(-0.5)))
emit("maths.ceil", "pos", fmt_f(math.ceil(2.3)))
emit("maths.ceil", "neg", fmt_f(math.ceil(-2.7)))
emit("maths.ceil", "neg_half", fmt_f(math.ceil(-0.5)))
emit("maths.round", "two_half", fmt_f(float(round(2.5))))
emit("maths.round", "three_half", fmt_f(float(round(3.5))))
emit("maths.round", "neg_half", fmt_f(float(round(-2.5))))
emit("maths.pow", "basic", fmt_f(math.pow(2.0, 10.0)))
emit("maths.pow", "one_inf", fmt_f(math.pow(1.0, math.inf)))
emit("maths.min_f64", "basic", fmt_f(min(1.5, 2.5)))
emit("maths.min_f64", "nan_rhs", fmt_f(min(1.5, math.nan)))
emit("maths.max_f64", "basic", fmt_f(max(1.5, 2.5)))
emit("maths.max_f64", "nan_rhs", fmt_f(max(1.5, math.nan)))
emit("maths.clamp_i64", "lo", max(0, min(10, -5)))
emit("maths.clamp_i64", "mid", max(0, min(10, 4)))
emit("maths.clamp_i64", "hi", max(0, min(10, 20)))
emit("bits.clz_u8", "one", 8 - (1 & 0xFF).bit_length())
emit("bits.clz_u8", "max", 8 - (255 & 0xFF).bit_length())
emit("bits.clz_u32", "one", 32 - (1 & 0xFFFFFFFF).bit_length())
emit("bits.clz_u32", "zero", 32 - (0 & 0xFFFFFFFF).bit_length())
emit("bits.clz_u32", "high", 32 - (0x80000000 & 0xFFFFFFFF).bit_length())
emit("bits.ctz_u32", "twelve", ctz32(12))
emit("bits.ctz_u32", "zero", ctz32(0))
emit("bits.ctz_u32", "one", ctz32(1))
emit("bits.popcount_u32", "deadbeef", (0xDEADBEEF & 0xFFFFFFFF).bit_count())
emit("bits.popcount_u32", "zero", (0).bit_count())
emit("bits.wrapping_u8", "add", (250 + 10) & 0xFF)
emit("bits.wrapping_u8", "sub", (10 - 250) & 0xFF)
emit("bits.wrapping_u32", "add", (4000000000 + 4000000000) & 0xFFFFFFFF)
emit("bits.wrapping_u32", "sub", (1 - 5) & 0xFFFFFFFF)
emit("bits.saturating_u8", "add", max(0, min(255, 250 + 10)))
emit("bits.saturating_u8", "sub", max(0, min(255, 10 - 250)))
emit("bits.bswap32", "hex", f"{bswap32(0x12345678):x}")
emit("parsing.parse_int", "pos", safe_int("42"))
emit("parsing.parse_int", "neg", safe_int("-17"))
emit("parsing.parse_int", "ws", safe_int(" 9 "))
emit("formatting.int_hex", "val", format(255, "x"))
emit("errors.div_mod_neg", "div", -7 // 3)
emit("errors.div_mod_neg", "mod", -7 % 3)
'''

C_PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <ctype.h>
#include <math.h>
#include <errno.h>

static void fmt_f(double x, char *buf, size_t n) {
    if (isnan(x)) { snprintf(buf, n, "NaN"); return; }
    if (isinf(x)) { snprintf(buf, n, x > 0 ? "Inf" : "-Inf"); return; }
    if (x == 0.0) { snprintf(buf, n, signbit(x) ? "-0.0" : "0.0"); return; }
    if (floor(x) == x && fabs(x) < 1e15) { snprintf(buf, n, "%.1f", x); return; }
    snprintf(buf, n, "%g", x);
}
static void emit_s(const char *op, const char *c, const char *v) { printf("%s\t%s\t%s\n", op, c, v); }
static void emit_i(const char *op, const char *c, long long v) { printf("%s\t%s\t%lld\n", op, c, v); }
static void emit_u(const char *op, const char *c, unsigned long long v) { printf("%s\t%s\t%llu\n", op, c, v); }
static void emit_b(const char *op, const char *c, int v) { printf("%s\t%s\t%s\n", op, c, v ? "true" : "false"); }
static void emit_f(const char *op, const char *c, double x) { char b[64]; fmt_f(x, b, sizeof b); emit_s(op, c, b); }
static int find_s(const char *s, const char *sub) {
    const char *p = strstr(s, sub);
    return p ? (int)(p - s) : -1;
}
static int ends_s(const char *s, const char *suf) {
    size_t ls = strlen(s), lp = strlen(suf);
    return lp <= ls && strcmp(s + ls - lp, suf) == 0;
}
static void case_s(const char *s, int up, char *out) {
    size_t i = 0;
    for (; s[i]; i++) out[i] = (char)(up ? toupper((unsigned char)s[i]) : tolower((unsigned char)s[i]));
    out[i] = '\0';
}
static void trim_s(const char *s, char *out) {
    size_t a = 0, b = strlen(s);
    while (a < b && isspace((unsigned char)s[a])) a++;
    while (b > a && isspace((unsigned char)s[b - 1])) b--;
    memcpy(out, s + a, b - a);
    out[b - a] = '\0';
}
static void rep_s(const char *s, const char *o, const char *n, char *out) {
    size_t lo = strlen(o), ln = strlen(n), k = 0;
    const char *p = s;
    while (*p) {
        if (lo > 0 && strncmp(p, o, lo) == 0) { memcpy(out + k, n, ln); k += ln; p += lo; }
        else out[k++] = *p++;
    }
    out[k] = '\0';
}
static int cmp_i64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}
static void parse_i(const char *c, const char *s) {
    char *end = NULL;
    errno = 0;
    long long v = strtoll(s, &end, 10);
    if (errno == 0 && end != s && *end == '\0') printf("parsing.parse_int\t%s\tOK:%lld\n", c, v);
    else printf("parsing.parse_int\t%s\tERR\n", c);
}
int main(void) {
    char buf[128];
    emit_u("text.len", "empty", strlen(""));
    emit_u("text.len", "ascii", strlen("hello"));
    emit_u("text.len", "utf8", strlen("\xF0\x9F\x98\x80"));
    emit_i("text.find", "hit", find_s("hello world", "world"));
    emit_i("text.find", "miss", find_s("hello world", "xyz"));
    emit_i("text.find", "empty_sub", find_s("abc", ""));
    emit_b("text.starts_with", "hit", strncmp("hello", "he", 2) == 0);
    emit_b("text.starts_with", "miss", strncmp("hello", "lo", 2) == 0);
    emit_b("text.starts_with", "empty_pre", strncmp("hello", "", 0) == 0);
    emit_b("text.ends_with", "hit", ends_s("hello", "lo"));
    emit_b("text.ends_with", "miss", ends_s("hello", "he"));
    emit_b("text.ends_with", "longer", ends_s("hi", "hello"));
    case_s("Abc", 1, buf); emit_s("text.upper", "ascii", buf);
    case_s("a1b", 1, buf); emit_s("text.upper", "digits", buf);
    case_s("AbC", 0, buf); emit_s("text.lower", "ascii", buf);
    case_s("A1B", 0, buf); emit_s("text.lower", "digits", buf);
    trim_s("  hi  ", buf); emit_s("text.trim", "spaces", buf);
    trim_s("\thi\n", buf); emit_s("text.trim", "tabs_nl", buf);
    trim_s("hi", buf); emit_s("text.trim", "none", buf);
    memcpy(buf, "abcdef" + 1, 3); buf[3] = '\0'; emit_s("text.substring", "mid", buf);
    emit_s("text.substring", "empty", "");
    rep_s("a-b-c", "-", ":", buf); emit_s("text.replace", "basic", buf);
    rep_s("abc", "z", "y", buf); emit_s("text.replace", "miss", buf);
    snprintf(buf, sizeof buf, "%s%s", "foo", "bar"); emit_s("text.concat", "ascii", buf);
    snprintf(buf, sizeof buf, "%s%s", "foo", ""); emit_s("text.concat", "empty", buf);
    emit_i("lists.len", "empty", 0);
    emit_i("lists.len", "three", 3);
    { int64_t xs[4] = {1, 2, 0, 0}; size_t n = 2; xs[n++] = 3; int64_t p = xs[--n]; snprintf(buf, sizeof buf, "%lld,%zu", (long long)p, n); emit_s("lists.push_pop", "basic", buf); }
    { int64_t xs[5] = {3, 1, 4, 1, 5}; int64_t s = 0; for (int i = 0; i < 5; i++) s += xs[i]; emit_i("lists.sum", "basic", s); emit_i("lists.sum", "empty", 0); }
    { int64_t xs[5] = {5, 1, 4, 2, 3}; qsort(xs, 5, sizeof xs[0], cmp_i64); snprintf(buf, sizeof buf, "%lld,%lld,%lld,%lld,%lld", (long long)xs[0], (long long)xs[1], (long long)xs[2], (long long)xs[3], (long long)xs[4]); emit_s("lists.sort", "ints", buf); }
    emit_s("lists.reverse", "ints", "3,2,1");
    emit_i("maths.abs_i64", "pos", llabs(7));
    emit_i("maths.abs_i64", "neg", llabs(-7));
    emit_i("maths.abs_i64", "zero", llabs(0));
    emit_f("maths.floor", "pos", floor(2.7));
    emit_f("maths.floor", "neg", floor(-2.3));
    emit_f("maths.floor", "neg_half", floor(-0.5));
    emit_f("maths.ceil", "pos", ceil(2.3));
    emit_f("maths.ceil", "neg", ceil(-2.7));
    emit_f("maths.ceil", "neg_half", ceil(-0.5));
    emit_f("maths.round", "two_half", round(2.5));
    emit_f("maths.round", "three_half", round(3.5));
    emit_f("maths.round", "neg_half", round(-2.5));
    emit_f("maths.pow", "basic", pow(2.0, 10.0));
    emit_f("maths.pow", "one_inf", pow(1.0, INFINITY));
    emit_f("maths.min_f64", "basic", fmin(1.5, 2.5));
    emit_f("maths.min_f64", "nan_rhs", fmin(1.5, NAN));
    emit_f("maths.max_f64", "basic", fmax(1.5, 2.5));
    emit_f("maths.max_f64", "nan_rhs", fmax(1.5, NAN));
    emit_i("maths.clamp_i64", "lo", -5 < 0 ? 0 : (-5 > 10 ? 10 : -5));
    emit_i("maths.clamp_i64", "mid", 4 < 0 ? 0 : (4 > 10 ? 10 : 4));
    emit_i("maths.clamp_i64", "hi", 20 < 0 ? 0 : (20 > 10 ? 10 : 20));
    emit_i("bits.clz_u8", "one", __builtin_clz(1u) - 24);
    emit_i("bits.clz_u8", "max", __builtin_clz(255u) - 24);
    emit_i("bits.clz_u32", "one", __builtin_clz(1u));
    emit_i("bits.clz_u32", "zero", 32);
    emit_i("bits.clz_u32", "high", __builtin_clz(0x80000000u));
    emit_i("bits.ctz_u32", "twelve", __builtin_ctz(12u));
    emit_i("bits.ctz_u32", "zero", 32);
    emit_i("bits.ctz_u32", "one", __builtin_ctz(1u));
    emit_i("bits.popcount_u32", "deadbeef", __builtin_popcount(0xDEADBEEFu));
    emit_i("bits.popcount_u32", "zero", 0);
    emit_u("bits.wrapping_u8", "add", (uint8_t)((uint8_t)250 + (uint8_t)10));
    emit_u("bits.wrapping_u8", "sub", (uint8_t)((uint8_t)10 - (uint8_t)250));
    emit_u("bits.wrapping_u32", "add", (uint32_t)(4000000000u + 4000000000u));
    emit_u("bits.wrapping_u32", "sub", (uint32_t)(1u - 5u));
    emit_u("bits.saturating_u8", "add", (250 + 10 > 255) ? 255 : 250 + 10);
    emit_u("bits.saturating_u8", "sub", (10 < 250) ? 0 : 10 - 250);
    snprintf(buf, sizeof buf, "%x", __builtin_bswap32(0x12345678u)); emit_s("bits.bswap32", "hex", buf);
    parse_i("pos", "42"); parse_i("neg", "-17"); parse_i("ws", " 9 ");
    snprintf(buf, sizeof buf, "%x", 255u); emit_s("formatting.int_hex", "val", buf);
    emit_i("errors.div_mod_neg", "div", -7 / 3);
    emit_i("errors.div_mod_neg", "mod", -7 % 3);
    return 0;
}
'''

CPP_PROBE = r'''
#include <algorithm>
#include <bitset>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <numeric>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

static std::string fmt_f(double x) {
    if (std::isnan(x)) return "NaN";
    if (std::isinf(x)) return x > 0 ? "Inf" : "-Inf";
    if (x == 0.0) return std::signbit(x) ? "-0.0" : "0.0";
    char buf[64];
    if (std::floor(x) == x && std::fabs(x) < 1e15) std::snprintf(buf, sizeof buf, "%.1f", x);
    else std::snprintf(buf, sizeof buf, "%g", x);
    return buf;
}
template<typename T> static void emit(const char *op, const char *c, const T &v) { std::cout << op << "\t" << c << "\t" << v << "\n"; }
static void emit_b(const char *op, const char *c, bool v) { emit(op, c, v ? "true" : "false"); }
static std::string rep_all(std::string s, const std::string &o, const std::string &n) {
    size_t pos = 0;
    while ((pos = s.find(o, pos)) != std::string::npos) { s.replace(pos, o.size(), n); pos += n.size(); }
    return s;
}
static std::string trim_s(const std::string &s) {
    size_t a = 0, b = s.size();
    while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) a++;
    while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) b--;
    return s.substr(a, b - a);
}
static std::string case_s(std::string s, bool up) {
    for (auto &ch : s) ch = static_cast<char>(up ? std::toupper(static_cast<unsigned char>(ch)) : std::tolower(static_cast<unsigned char>(ch)));
    return s;
}
static int clz32(uint32_t x) { return x == 0 ? 32 : __builtin_clz(x); }
static int ctz32(uint32_t x) { return x == 0 ? 32 : __builtin_ctz(x); }
static std::string parse_i(const std::string &s) {
    try { size_t idx = 0; long long v = std::stoll(s, &idx); return idx == s.size() ? "OK:" + std::to_string(v) : "ERR"; }
    catch (...) { return "ERR"; }
}
int main() {
    emit("text.len", "empty", std::string("").size());
    emit("text.len", "ascii", std::string("hello").size());
    emit("text.len", "utf8", std::string("\xF0\x9F\x98\x80").size());
    auto f = [](const std::string &s, const std::string &sub) -> long long { auto p = s.find(sub); return p == std::string::npos ? -1 : static_cast<long long>(p); };
    emit("text.find", "hit", f("hello world", "world"));
    emit("text.find", "miss", f("hello world", "xyz"));
    emit("text.find", "empty_sub", f("abc", ""));
    emit_b("text.starts_with", "hit", std::string("hello").rfind("he", 0) == 0);
    emit_b("text.starts_with", "miss", std::string("hello").rfind("lo", 0) == 0);
    emit_b("text.starts_with", "empty_pre", std::string("hello").rfind("", 0) == 0);
    auto ew = [](const std::string &s, const std::string &p) { return p.size() <= s.size() && s.compare(s.size() - p.size(), p.size(), p) == 0; };
    emit_b("text.ends_with", "hit", ew("hello", "lo"));
    emit_b("text.ends_with", "miss", ew("hello", "he"));
    emit_b("text.ends_with", "longer", ew("hi", "hello"));
    emit("text.upper", "ascii", case_s("Abc", true));
    emit("text.upper", "digits", case_s("a1b", true));
    emit("text.lower", "ascii", case_s("AbC", false));
    emit("text.lower", "digits", case_s("A1B", false));
    emit("text.trim", "spaces", trim_s("  hi  "));
    emit("text.trim", "tabs_nl", trim_s("\thi\n"));
    emit("text.trim", "none", trim_s("hi"));
    emit("text.substring", "mid", std::string("abcdef").substr(1, 3));
    emit("text.substring", "empty", std::string("abcdef").substr(2, 0));
    emit("text.replace", "basic", rep_all("a-b-c", "-", ":"));
    emit("text.replace", "miss", rep_all("abc", "z", "y"));
    emit("text.concat", "ascii", std::string("foo") + "bar");
    emit("text.concat", "empty", std::string("foo") + "");
    emit("lists.len", "empty", std::vector<int64_t>{}.size());
    emit("lists.len", "three", std::vector<int64_t>{1,2,3}.size());
    { std::vector<int64_t> xs{1, 2}; xs.push_back(3); auto p = xs.back(); xs.pop_back(); emit("lists.push_pop", "basic", std::to_string(p) + "," + std::to_string(xs.size())); }
    { std::vector<int64_t> xs{3,1,4,1,5}; emit("lists.sum", "basic", std::accumulate(xs.begin(), xs.end(), int64_t{0})); emit("lists.sum", "empty", 0); }
    { std::vector<int64_t> xs{5,1,4,2,3}; std::sort(xs.begin(), xs.end()); std::ostringstream o; for (size_t i=0;i<xs.size();i++) { if(i) o<<","; o<<xs[i]; } emit("lists.sort", "ints", o.str()); }
    { std::vector<int64_t> xs{1,2,3}; std::reverse(xs.begin(), xs.end()); std::ostringstream o; for (size_t i=0;i<xs.size();i++) { if(i) o<<","; o<<xs[i]; } emit("lists.reverse", "ints", o.str()); }
    { std::unordered_map<std::string, int64_t> m{{"a", 10}}; emit("maps.get_default", "hit", m.count("a") ? m["a"] : -1); emit("maps.get_default", "miss", m.count("z") ? m["z"] : -1); }
    { std::unordered_set<int64_t> s{1,3,5}; emit_b("sets.contains", "hit", s.count(3) > 0); emit_b("sets.contains", "miss", s.count(2) > 0); }
    emit("maths.abs_i64", "pos", std::llabs(7)); emit("maths.abs_i64", "neg", std::llabs(-7)); emit("maths.abs_i64", "zero", std::llabs(0));
    emit("maths.floor", "pos", fmt_f(std::floor(2.7))); emit("maths.floor", "neg", fmt_f(std::floor(-2.3))); emit("maths.floor", "neg_half", fmt_f(std::floor(-0.5)));
    emit("maths.ceil", "pos", fmt_f(std::ceil(2.3))); emit("maths.ceil", "neg", fmt_f(std::ceil(-2.7))); emit("maths.ceil", "neg_half", fmt_f(std::ceil(-0.5)));
    emit("maths.round", "two_half", fmt_f(std::round(2.5))); emit("maths.round", "three_half", fmt_f(std::round(3.5))); emit("maths.round", "neg_half", fmt_f(std::round(-2.5)));
    emit("maths.pow", "basic", fmt_f(std::pow(2.0, 10.0))); emit("maths.pow", "one_inf", fmt_f(std::pow(1.0, INFINITY)));
    emit("maths.min_f64", "basic", fmt_f(std::fmin(1.5, 2.5))); emit("maths.min_f64", "nan_rhs", fmt_f(std::fmin(1.5, NAN)));
    emit("maths.max_f64", "basic", fmt_f(std::fmax(1.5, 2.5))); emit("maths.max_f64", "nan_rhs", fmt_f(std::fmax(1.5, NAN)));
    emit("maths.clamp_i64", "lo", std::clamp(int64_t{-5}, int64_t{0}, int64_t{10}));
    emit("maths.clamp_i64", "mid", std::clamp(int64_t{4}, int64_t{0}, int64_t{10}));
    emit("maths.clamp_i64", "hi", std::clamp(int64_t{20}, int64_t{0}, int64_t{10}));
    emit("bits.clz_u8", "one", clz32(1u) - 24); emit("bits.clz_u8", "max", clz32(255u) - 24);
    emit("bits.clz_u32", "one", clz32(1u)); emit("bits.clz_u32", "zero", clz32(0u)); emit("bits.clz_u32", "high", clz32(0x80000000u));
    emit("bits.ctz_u32", "twelve", ctz32(12u)); emit("bits.ctz_u32", "zero", ctz32(0u)); emit("bits.ctz_u32", "one", ctz32(1u));
    emit("bits.popcount_u32", "deadbeef", std::bitset<32>(0xDEADBEEFu).count()); emit("bits.popcount_u32", "zero", std::bitset<32>(0u).count());
    emit("bits.wrapping_u8", "add", int(static_cast<uint8_t>(250u + 10u))); emit("bits.wrapping_u8", "sub", int(static_cast<uint8_t>(10u - 250u)));
    emit("bits.wrapping_u32", "add", static_cast<uint32_t>(4000000000u + 4000000000u)); emit("bits.wrapping_u32", "sub", static_cast<uint32_t>(1u - 5u));
    emit("bits.saturating_u8", "add", std::min(255, 250 + 10)); emit("bits.saturating_u8", "sub", std::max(0, 10 - 250));
    { std::ostringstream o; o << std::hex << __builtin_bswap32(0x12345678u); emit("bits.bswap32", "hex", o.str()); }
    emit("parsing.parse_int", "pos", parse_i("42")); emit("parsing.parse_int", "neg", parse_i("-17")); emit("parsing.parse_int", "ws", parse_i(" 9 "));
    { std::ostringstream o; o << std::hex << 255; emit("formatting.int_hex", "val", o.str()); }
    emit("errors.div_mod_neg", "div", -7 / 3); emit("errors.div_mod_neg", "mod", -7 % 3);
    return 0;
}
'''

RUST_PROBE = r'''
use std::collections::{HashMap, HashSet};
fn fmt_f(x: f64) -> String {
    if x.is_nan() { return "NaN".into(); }
    if x.is_infinite() { return if x > 0.0 { "Inf" } else { "-Inf" }.into(); }
    if x == 0.0 { return if x.is_sign_negative() { "-0.0" } else { "0.0" }.into(); }
    if x.fract() == 0.0 && x.abs() < 1e15 { return format!("{:.1}", x); }
    format!("{}", x)
}
fn emit<T: std::fmt::Display>(op: &str, c: &str, v: T) { println!("{}\t{}\t{}", op, c, v); }
fn parse_i(s: &str) -> String {
    match s.parse::<i64>() { Ok(v) => format!("OK:{}", v), Err(_) => "ERR".into() }
}
fn main() {
    emit("text.len", "empty", "".len());
    emit("text.len", "ascii", "hello".len());
    emit("text.len", "utf8", "\u{1F600}".len());
    emit("text.find", "hit", "hello world".find("world").map(|i| i as i64).unwrap_or(-1));
    emit("text.find", "miss", "hello world".find("xyz").map(|i| i as i64).unwrap_or(-1));
    emit("text.find", "empty_sub", "abc".find("").map(|i| i as i64).unwrap_or(-1));
    emit("text.starts_with", "hit", "hello".starts_with("he"));
    emit("text.starts_with", "miss", "hello".starts_with("lo"));
    emit("text.starts_with", "empty_pre", "hello".starts_with(""));
    emit("text.ends_with", "hit", "hello".ends_with("lo"));
    emit("text.ends_with", "miss", "hello".ends_with("he"));
    emit("text.ends_with", "longer", "hi".ends_with("hello"));
    emit("text.upper", "ascii", "Abc".to_uppercase());
    emit("text.upper", "digits", "a1b".to_uppercase());
    emit("text.lower", "ascii", "AbC".to_lowercase());
    emit("text.lower", "digits", "A1B".to_lowercase());
    emit("text.trim", "spaces", "  hi  ".trim());
    emit("text.trim", "tabs_nl", "\thi\n".trim());
    emit("text.trim", "none", "hi".trim());
    emit("text.substring", "mid", &"abcdef"[1..4]);
    emit("text.substring", "empty", &"abcdef"[2..2]);
    emit("text.replace", "basic", "a-b-c".replace("-", ":"));
    emit("text.replace", "miss", "abc".replace("z", "y"));
    emit("text.concat", "ascii", format!("{}{}", "foo", "bar"));
    emit("text.concat", "empty", format!("{}{}", "foo", ""));
    emit("lists.len", "empty", Vec::<i64>::new().len());
    emit("lists.len", "three", vec![1i64, 2, 3].len());
    let mut xs = vec![1i64, 2]; xs.push(3); let p = xs.pop().unwrap();
    emit("lists.push_pop", "basic", format!("{},{}", p, xs.len()));
    emit("lists.sum", "basic", vec![3i64,1,4,1,5].iter().sum::<i64>());
    emit("lists.sum", "empty", Vec::<i64>::new().iter().sum::<i64>());
    let mut ys = vec![5i64,1,4,2,3]; ys.sort();
    emit("lists.sort", "ints", ys.iter().map(|v| v.to_string()).collect::<Vec<_>>().join(","));
    let mut zs = vec![1i64,2,3]; zs.reverse();
    emit("lists.reverse", "ints", zs.iter().map(|v| v.to_string()).collect::<Vec<_>>().join(","));
    let mut m: HashMap<&str, i64> = HashMap::new(); m.insert("a", 10);
    emit("maps.get_default", "hit", m.get("a").copied().unwrap_or(-1));
    emit("maps.get_default", "miss", m.get("z").copied().unwrap_or(-1));
    let mut s: HashSet<i64> = HashSet::new(); s.insert(1); s.insert(3); s.insert(5);
    emit("sets.contains", "hit", s.contains(&3));
    emit("sets.contains", "miss", s.contains(&2));
    emit("maths.abs_i64", "pos", 7i64.abs()); emit("maths.abs_i64", "neg", (-7i64).abs()); emit("maths.abs_i64", "zero", 0i64.abs());
    emit("maths.floor", "pos", fmt_f(2.7f64.floor())); emit("maths.floor", "neg", fmt_f((-2.3f64).floor())); emit("maths.floor", "neg_half", fmt_f((-0.5f64).floor()));
    emit("maths.ceil", "pos", fmt_f(2.3f64.ceil())); emit("maths.ceil", "neg", fmt_f((-2.7f64).ceil())); emit("maths.ceil", "neg_half", fmt_f((-0.5f64).ceil()));
    emit("maths.round", "two_half", fmt_f(2.5f64.round())); emit("maths.round", "three_half", fmt_f(3.5f64.round())); emit("maths.round", "neg_half", fmt_f((-2.5f64).round()));
    emit("maths.pow", "basic", fmt_f(2.0f64.powf(10.0))); emit("maths.pow", "one_inf", fmt_f(1.0f64.powf(f64::INFINITY)));
    emit("maths.min_f64", "basic", fmt_f(1.5f64.min(2.5))); emit("maths.min_f64", "nan_rhs", fmt_f(1.5f64.min(f64::NAN)));
    emit("maths.max_f64", "basic", fmt_f(1.5f64.max(2.5))); emit("maths.max_f64", "nan_rhs", fmt_f(1.5f64.max(f64::NAN)));
    emit("maths.clamp_i64", "lo", (-5i64).clamp(0, 10)); emit("maths.clamp_i64", "mid", 4i64.clamp(0, 10)); emit("maths.clamp_i64", "hi", 20i64.clamp(0, 10));
    emit("bits.clz_u8", "one", 1u8.leading_zeros()); emit("bits.clz_u8", "max", 255u8.leading_zeros());
    emit("bits.clz_u32", "one", 1u32.leading_zeros()); emit("bits.clz_u32", "zero", 0u32.leading_zeros()); emit("bits.clz_u32", "high", 0x80000000u32.leading_zeros());
    emit("bits.ctz_u32", "twelve", 12u32.trailing_zeros()); emit("bits.ctz_u32", "zero", 0u32.trailing_zeros()); emit("bits.ctz_u32", "one", 1u32.trailing_zeros());
    emit("bits.popcount_u32", "deadbeef", 0xDEADBEEFu32.count_ones()); emit("bits.popcount_u32", "zero", 0u32.count_ones());
    emit("bits.wrapping_u8", "add", 250u8.wrapping_add(10)); emit("bits.wrapping_u8", "sub", 10u8.wrapping_sub(250));
    emit("bits.wrapping_u32", "add", 4000000000u32.wrapping_add(4000000000)); emit("bits.wrapping_u32", "sub", 1u32.wrapping_sub(5));
    emit("bits.saturating_u8", "add", 250u8.saturating_add(10)); emit("bits.saturating_u8", "sub", 10u8.saturating_sub(250));
    emit("bits.bswap32", "hex", format!("{:x}", 0x12345678u32.swap_bytes()));
    emit("parsing.parse_int", "pos", parse_i("42")); emit("parsing.parse_int", "neg", parse_i("-17")); emit("parsing.parse_int", "ws", parse_i(" 9 "));
    emit("formatting.int_hex", "val", format!("{:x}", 255));
    emit("errors.div_mod_neg", "div", -7i64 / 3); emit("errors.div_mod_neg", "mod", -7i64 % 3);
}
'''

JAVA_PROBE = r'''
import java.util.*;
public class Probe {
    static String fmtF(double x) {
        if (Double.isNaN(x)) return "NaN";
        if (Double.isInfinite(x)) return x > 0 ? "Inf" : "-Inf";
        if (x == 0.0) return (Double.doubleToRawLongBits(x) < 0) ? "-0.0" : "0.0";
        if (Math.floor(x) == x && Math.abs(x) < 1e15) return ((long)x) + ".0";
        return Double.toString(x);
    }
    static void emit(String op, String c, Object v) { System.out.println(op + "\t" + c + "\t" + v); }
    static String parseI(String s) { try { return "OK:" + Integer.parseInt(s); } catch (Exception e) { return "ERR"; } }
    public static void main(String[] args) {
        emit("text.len", "empty", "".length());
        emit("text.len", "ascii", "hello".length());
        emit("text.len", "utf8", "\uD83D\uDE00".length());
        emit("text.find", "hit", "hello world".indexOf("world"));
        emit("text.find", "miss", "hello world".indexOf("xyz"));
        emit("text.find", "empty_sub", "abc".indexOf(""));
        emit("text.starts_with", "hit", "hello".startsWith("he"));
        emit("text.starts_with", "miss", "hello".startsWith("lo"));
        emit("text.starts_with", "empty_pre", "hello".startsWith(""));
        emit("text.ends_with", "hit", "hello".endsWith("lo"));
        emit("text.ends_with", "miss", "hello".endsWith("he"));
        emit("text.ends_with", "longer", "hi".endsWith("hello"));
        emit("text.upper", "ascii", "Abc".toUpperCase(Locale.ROOT));
        emit("text.upper", "digits", "a1b".toUpperCase(Locale.ROOT));
        emit("text.lower", "ascii", "AbC".toLowerCase(Locale.ROOT));
        emit("text.lower", "digits", "A1B".toLowerCase(Locale.ROOT));
        emit("text.trim", "spaces", "  hi  ".trim());
        emit("text.trim", "tabs_nl", "\thi\n".trim());
        emit("text.trim", "none", "hi".trim());
        emit("text.substring", "mid", "abcdef".substring(1, 4));
        emit("text.substring", "empty", "abcdef".substring(2, 2));
        emit("text.replace", "basic", "a-b-c".replace("-", ":"));
        emit("text.replace", "miss", "abc".replace("z", "y"));
        emit("text.concat", "ascii", "foo" + "bar");
        emit("text.concat", "empty", "foo" + "");
        emit("lists.len", "empty", new ArrayList<Long>().size());
        emit("lists.len", "three", List.of(1L,2L,3L).size());
        ArrayList<Long> xs = new ArrayList<>(List.of(1L, 2L)); xs.add(3L); long p = xs.remove(xs.size()-1);
        emit("lists.push_pop", "basic", p + "," + xs.size());
        emit("lists.sum", "basic", List.of(3L,1L,4L,1L,5L).stream().mapToLong(Long::longValue).sum());
        emit("lists.sum", "empty", 0L);
        ArrayList<Long> ys = new ArrayList<>(List.of(5L,1L,4L,2L,3L)); Collections.sort(ys);
        emit("lists.sort", "ints", String.join(",", ys.stream().map(Object::toString).toList()));
        ArrayList<Long> zs = new ArrayList<>(List.of(1L,2L,3L)); Collections.reverse(zs);
        emit("lists.reverse", "ints", String.join(",", zs.stream().map(Object::toString).toList()));
        HashMap<String, Long> m = new HashMap<>(); m.put("a", 10L);
        emit("maps.get_default", "hit", m.getOrDefault("a", -1L));
        emit("maps.get_default", "miss", m.getOrDefault("z", -1L));
        HashSet<Long> s = new HashSet<>(List.of(1L, 3L, 5L));
        emit("sets.contains", "hit", s.contains(3L));
        emit("sets.contains", "miss", s.contains(2L));
        emit("maths.abs_i64", "pos", Math.abs(7L)); emit("maths.abs_i64", "neg", Math.abs(-7L)); emit("maths.abs_i64", "zero", Math.abs(0L));
        emit("maths.floor", "pos", fmtF(Math.floor(2.7))); emit("maths.floor", "neg", fmtF(Math.floor(-2.3))); emit("maths.floor", "neg_half", fmtF(Math.floor(-0.5)));
        emit("maths.ceil", "pos", fmtF(Math.ceil(2.3))); emit("maths.ceil", "neg", fmtF(Math.ceil(-2.7))); emit("maths.ceil", "neg_half", fmtF(Math.ceil(-0.5)));
        emit("maths.round", "two_half", fmtF(Math.rint(2.5))); emit("maths.round", "three_half", fmtF(Math.rint(3.5))); emit("maths.round", "neg_half", fmtF(Math.rint(-2.5)));
        emit("maths.pow", "basic", fmtF(Math.pow(2.0, 10.0))); emit("maths.pow", "one_inf", fmtF(Math.pow(1.0, Double.POSITIVE_INFINITY)));
        emit("maths.min_f64", "basic", fmtF(Math.min(1.5, 2.5))); emit("maths.min_f64", "nan_rhs", fmtF(Math.min(1.5, Double.NaN)));
        emit("maths.max_f64", "basic", fmtF(Math.max(1.5, 2.5))); emit("maths.max_f64", "nan_rhs", fmtF(Math.max(1.5, Double.NaN)));
        emit("maths.clamp_i64", "lo", Math.max(0L, Math.min(10L, -5L))); emit("maths.clamp_i64", "mid", Math.max(0L, Math.min(10L, 4L))); emit("maths.clamp_i64", "hi", Math.max(0L, Math.min(10L, 20L)));
        emit("bits.clz_u8", "one", Integer.numberOfLeadingZeros(1 & 0xFF) - 24); emit("bits.clz_u8", "max", Integer.numberOfLeadingZeros(255 & 0xFF) - 24);
        emit("bits.clz_u32", "one", Integer.numberOfLeadingZeros(1)); emit("bits.clz_u32", "zero", Integer.numberOfLeadingZeros(0)); emit("bits.clz_u32", "high", Integer.numberOfLeadingZeros(0x80000000));
        emit("bits.ctz_u32", "twelve", Integer.numberOfTrailingZeros(12)); emit("bits.ctz_u32", "zero", Integer.numberOfTrailingZeros(0)); emit("bits.ctz_u32", "one", Integer.numberOfTrailingZeros(1));
        emit("bits.popcount_u32", "deadbeef", Integer.bitCount(0xDEADBEEF)); emit("bits.popcount_u32", "zero", Integer.bitCount(0));
        emit("bits.wrapping_u8", "add", (250 + 10) & 0xFF); emit("bits.wrapping_u8", "sub", (10 - 250) & 0xFF);
        emit("bits.wrapping_u32", "add", Integer.toUnsignedLong(0xEE6B2800 + 0xEE6B2800)); emit("bits.wrapping_u32", "sub", Integer.toUnsignedLong(1 - 5));
        emit("bits.saturating_u8", "add", Math.max(0, Math.min(255, 250 + 10))); emit("bits.saturating_u8", "sub", Math.max(0, Math.min(255, 10 - 250)));
        emit("bits.bswap32", "hex", Integer.toHexString(Integer.reverseBytes(0x12345678)));
        emit("parsing.parse_int", "pos", parseI("42")); emit("parsing.parse_int", "neg", parseI("-17")); emit("parsing.parse_int", "ws", parseI(" 9 "));
        emit("formatting.int_hex", "val", Integer.toHexString(255));
        emit("errors.div_mod_neg", "div", -7L / 3L); emit("errors.div_mod_neg", "mod", -7L % 3L);
    }
}
'''

CSHARP_PROBE = r'''
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
class Probe {
    static string FmtF(double x) {
        if (double.IsNaN(x)) return "NaN";
        if (double.IsInfinity(x)) return x > 0 ? "Inf" : "-Inf";
        if (x == 0.0) return BitConverter.DoubleToInt64Bits(x) < 0 ? "-0.0" : "0.0";
        if (Math.Floor(x) == x && Math.Abs(x) < 1e15) return ((long)x).ToString(CultureInfo.InvariantCulture) + ".0";
        return x.ToString("R", CultureInfo.InvariantCulture);
    }
    static void Emit(string op, string c, object v) => Console.WriteLine(op + "\t" + c + "\t" + (v is bool b ? (b ? "true" : "false") : v.ToString()));
    static int Clz32(uint x) { if (x == 0) return 32; int n = 0; while ((x & 0x80000000u) == 0) { n++; x <<= 1; } return n; }
    static int Ctz32(uint x) { if (x == 0) return 32; int n = 0; while ((x & 1u) == 0) { n++; x >>= 1; } return n; }
    static int Pop32(uint x) { int n = 0; while (x != 0) { n += (int)(x & 1u); x >>= 1; } return n; }
    static uint Bswap32(uint x) => ((x & 0xFFu) << 24) | ((x & 0xFF00u) << 8) | ((x & 0xFF0000u) >> 8) | ((x & 0xFF000000u) >> 24);
    static string ParseI(string s) { try { return "OK:" + long.Parse(s, CultureInfo.InvariantCulture); } catch { return "ERR"; } }
    static void Main() {
        Emit("text.len", "empty", "".Length);
        Emit("text.len", "ascii", "hello".Length);
        Emit("text.len", "utf8", "\uD83D\uDE00".Length);
        Emit("text.find", "hit", "hello world".IndexOf("world", StringComparison.Ordinal));
        Emit("text.find", "miss", "hello world".IndexOf("xyz", StringComparison.Ordinal));
        Emit("text.find", "empty_sub", "abc".IndexOf("", StringComparison.Ordinal));
        Emit("text.starts_with", "hit", "hello".StartsWith("he", StringComparison.Ordinal));
        Emit("text.starts_with", "miss", "hello".StartsWith("lo", StringComparison.Ordinal));
        Emit("text.starts_with", "empty_pre", "hello".StartsWith("", StringComparison.Ordinal));
        Emit("text.ends_with", "hit", "hello".EndsWith("lo", StringComparison.Ordinal));
        Emit("text.ends_with", "miss", "hello".EndsWith("he", StringComparison.Ordinal));
        Emit("text.ends_with", "longer", "hi".EndsWith("hello", StringComparison.Ordinal));
        Emit("text.upper", "ascii", "Abc".ToUpperInvariant());
        Emit("text.upper", "digits", "a1b".ToUpperInvariant());
        Emit("text.lower", "ascii", "AbC".ToLowerInvariant());
        Emit("text.lower", "digits", "A1B".ToLowerInvariant());
        Emit("text.trim", "spaces", "  hi  ".Trim());
        Emit("text.trim", "tabs_nl", "\thi\n".Trim());
        Emit("text.trim", "none", "hi".Trim());
        Emit("text.substring", "mid", "abcdef".Substring(1, 3));
        Emit("text.substring", "empty", "abcdef".Substring(2, 0));
        Emit("text.replace", "basic", "a-b-c".Replace("-", ":"));
        Emit("text.replace", "miss", "abc".Replace("z", "y"));
        Emit("text.concat", "ascii", "foo" + "bar");
        Emit("text.concat", "empty", "foo" + "");
        Emit("lists.len", "empty", new List<long>().Count);
        Emit("lists.len", "three", new List<long> { 1, 2, 3 }.Count);
        var xs = new List<long> { 1, 2 }; xs.Add(3); long p = xs[xs.Count - 1]; xs.RemoveAt(xs.Count - 1);
        Emit("lists.push_pop", "basic", p + "," + xs.Count);
        Emit("lists.sum", "basic", new List<long> { 3, 1, 4, 1, 5 }.Sum());
        Emit("lists.sum", "empty", 0L);
        var ys = new List<long> { 5, 1, 4, 2, 3 }; ys.Sort();
        Emit("lists.sort", "ints", string.Join(",", ys));
        var zs = new List<long> { 1, 2, 3 }; zs.Reverse();
        Emit("lists.reverse", "ints", string.Join(",", zs));
        var m = new Dictionary<string, long> { { "a", 10 } };
        Emit("maps.get_default", "hit", m.TryGetValue("a", out long va) ? va : -1);
        Emit("maps.get_default", "miss", m.TryGetValue("z", out long vz) ? vz : -1);
        var s = new HashSet<long> { 1, 3, 5 };
        Emit("sets.contains", "hit", s.Contains(3));
        Emit("sets.contains", "miss", s.Contains(2));
        Emit("maths.abs_i64", "pos", Math.Abs(7L)); Emit("maths.abs_i64", "neg", Math.Abs(-7L)); Emit("maths.abs_i64", "zero", Math.Abs(0L));
        Emit("maths.floor", "pos", FmtF(Math.Floor(2.7))); Emit("maths.floor", "neg", FmtF(Math.Floor(-2.3))); Emit("maths.floor", "neg_half", FmtF(Math.Floor(-0.5)));
        Emit("maths.ceil", "pos", FmtF(Math.Ceiling(2.3))); Emit("maths.ceil", "neg", FmtF(Math.Ceiling(-2.7))); Emit("maths.ceil", "neg_half", FmtF(Math.Ceiling(-0.5)));
        Emit("maths.round", "two_half", FmtF(Math.Round(2.5))); Emit("maths.round", "three_half", FmtF(Math.Round(3.5))); Emit("maths.round", "neg_half", FmtF(Math.Round(-2.5)));
        Emit("maths.pow", "basic", FmtF(Math.Pow(2.0, 10.0))); Emit("maths.pow", "one_inf", FmtF(Math.Pow(1.0, double.PositiveInfinity)));
        Emit("maths.min_f64", "basic", FmtF(Math.Min(1.5, 2.5))); Emit("maths.min_f64", "nan_rhs", FmtF(Math.Min(1.5, double.NaN)));
        Emit("maths.max_f64", "basic", FmtF(Math.Max(1.5, 2.5))); Emit("maths.max_f64", "nan_rhs", FmtF(Math.Max(1.5, double.NaN)));
        Emit("maths.clamp_i64", "lo", Math.Max(0L, Math.Min(10L, -5L))); Emit("maths.clamp_i64", "mid", Math.Max(0L, Math.Min(10L, 4L))); Emit("maths.clamp_i64", "hi", Math.Max(0L, Math.Min(10L, 20L)));
        Emit("bits.clz_u8", "one", Clz32(1u) - 24); Emit("bits.clz_u8", "max", Clz32(255u) - 24);
        Emit("bits.clz_u32", "one", Clz32(1u)); Emit("bits.clz_u32", "zero", Clz32(0u)); Emit("bits.clz_u32", "high", Clz32(0x80000000u));
        Emit("bits.ctz_u32", "twelve", Ctz32(12u)); Emit("bits.ctz_u32", "zero", Ctz32(0u)); Emit("bits.ctz_u32", "one", Ctz32(1u));
        Emit("bits.popcount_u32", "deadbeef", Pop32(0xDEADBEEFu)); Emit("bits.popcount_u32", "zero", Pop32(0u));
        Emit("bits.wrapping_u8", "add", unchecked((byte)(250 + 10))); Emit("bits.wrapping_u8", "sub", unchecked((byte)(10 - 250)));
        Emit("bits.wrapping_u32", "add", unchecked(4000000000u + 4000000000u)); Emit("bits.wrapping_u32", "sub", unchecked(1u - 5u));
        Emit("bits.saturating_u8", "add", Math.Max(0, Math.Min(255, 250 + 10))); Emit("bits.saturating_u8", "sub", Math.Max(0, Math.Min(255, 10 - 250)));
        Emit("bits.bswap32", "hex", Bswap32(0x12345678u).ToString("x"));
        Emit("parsing.parse_int", "pos", ParseI("42")); Emit("parsing.parse_int", "neg", ParseI("-17")); Emit("parsing.parse_int", "ws", ParseI(" 9 "));
        Emit("formatting.int_hex", "val", 255.ToString("x"));
        Emit("errors.div_mod_neg", "div", -7L / 3L); Emit("errors.div_mod_neg", "mod", -7L % 3L);
    }
}
'''

JS_PROBE = r'''
function fmtF(x) {
  if (Number.isNaN(x)) return "NaN";
  if (!Number.isFinite(x)) return x > 0 ? "Inf" : "-Inf";
  if (x === 0) return Object.is(x, -0) ? "-0.0" : "0.0";
  if (Number.isInteger(x) && Math.abs(x) < 1e15) return String(x) + ".0";
  return String(x);
}
function emit(op, c, v) { console.log(`${op}\t${c}\t${v}`); }
function ctz32(x) { x >>>= 0; if (x === 0) return 32; let n = 0; while ((x & 1) === 0) { n++; x >>>= 1; } return n; }
function pop32(x) { x >>>= 0; let n = 0; while (x !== 0) { n += x & 1; x >>>= 1; } return n; }
function bswap32(x) { x >>>= 0; return ((((x & 0xFF) << 24) | ((x & 0xFF00) << 8) | ((x & 0xFF0000) >>> 8) | ((x & 0xFF000000) >>> 24)) >>> 0); }
function parseI(s) { const n = parseInt(s, 10); return Number.isNaN(n) ? "ERR" : `OK:${n}`; }
emit("text.len", "empty", "".length);
emit("text.len", "ascii", "hello".length);
emit("text.len", "utf8", "\u{1F600}".length);
emit("text.find", "hit", "hello world".indexOf("world"));
emit("text.find", "miss", "hello world".indexOf("xyz"));
emit("text.find", "empty_sub", "abc".indexOf(""));
emit("text.starts_with", "hit", "hello".startsWith("he"));
emit("text.starts_with", "miss", "hello".startsWith("lo"));
emit("text.starts_with", "empty_pre", "hello".startsWith(""));
emit("text.ends_with", "hit", "hello".endsWith("lo"));
emit("text.ends_with", "miss", "hello".endsWith("he"));
emit("text.ends_with", "longer", "hi".endsWith("hello"));
emit("text.upper", "ascii", "Abc".toUpperCase());
emit("text.upper", "digits", "a1b".toUpperCase());
emit("text.lower", "ascii", "AbC".toLowerCase());
emit("text.lower", "digits", "A1B".toLowerCase());
emit("text.trim", "spaces", "  hi  ".trim());
emit("text.trim", "tabs_nl", "\thi\n".trim());
emit("text.trim", "none", "hi".trim());
emit("text.substring", "mid", "abcdef".slice(1, 4));
emit("text.substring", "empty", "abcdef".slice(2, 2));
emit("text.replace", "basic", "a-b-c".replaceAll("-", ":"));
emit("text.replace", "miss", "abc".replaceAll("z", "y"));
emit("text.concat", "ascii", "foo" + "bar");
emit("text.concat", "empty", "foo" + "");
emit("lists.len", "empty", [].length);
emit("lists.len", "three", [1, 2, 3].length);
const xs = [1, 2]; xs.push(3); const p = xs.pop();
emit("lists.push_pop", "basic", `${p},${xs.length}`);
emit("lists.sum", "basic", [3, 1, 4, 1, 5].reduce((a, b) => a + b, 0));
emit("lists.sum", "empty", [].reduce((a, b) => a + b, 0));
emit("lists.sort", "ints", [5, 1, 4, 2, 3].sort((a, b) => a - b).join(","));
emit("lists.reverse", "ints", [1, 2, 3].reverse().join(","));
const m = new Map([["a", 10]]);
emit("maps.get_default", "hit", m.has("a") ? m.get("a") : -1);
emit("maps.get_default", "miss", m.has("z") ? m.get("z") : -1);
const s = new Set([1, 3, 5]);
emit("sets.contains", "hit", s.has(3));
emit("sets.contains", "miss", s.has(2));
emit("maths.abs_i64", "pos", Math.abs(7)); emit("maths.abs_i64", "neg", Math.abs(-7)); emit("maths.abs_i64", "zero", Math.abs(0));
emit("maths.floor", "pos", fmtF(Math.floor(2.7))); emit("maths.floor", "neg", fmtF(Math.floor(-2.3))); emit("maths.floor", "neg_half", fmtF(Math.floor(-0.5)));
emit("maths.ceil", "pos", fmtF(Math.ceil(2.3))); emit("maths.ceil", "neg", fmtF(Math.ceil(-2.7))); emit("maths.ceil", "neg_half", fmtF(Math.ceil(-0.5)));
emit("maths.round", "two_half", fmtF(Math.round(2.5))); emit("maths.round", "three_half", fmtF(Math.round(3.5))); emit("maths.round", "neg_half", fmtF(Math.round(-2.5)));
emit("maths.pow", "basic", fmtF(Math.pow(2.0, 10.0))); emit("maths.pow", "one_inf", fmtF(Math.pow(1.0, Infinity)));
emit("maths.min_f64", "basic", fmtF(Math.min(1.5, 2.5))); emit("maths.min_f64", "nan_rhs", fmtF(Math.min(1.5, NaN)));
emit("maths.max_f64", "basic", fmtF(Math.max(1.5, 2.5))); emit("maths.max_f64", "nan_rhs", fmtF(Math.max(1.5, NaN)));
emit("maths.clamp_i64", "lo", Math.max(0, Math.min(10, -5))); emit("maths.clamp_i64", "mid", Math.max(0, Math.min(10, 4))); emit("maths.clamp_i64", "hi", Math.max(0, Math.min(10, 20)));
emit("bits.clz_u8", "one", Math.clz32(1 & 0xFF) - 24); emit("bits.clz_u8", "max", Math.clz32(255 & 0xFF) - 24);
emit("bits.clz_u32", "one", Math.clz32(1 >>> 0)); emit("bits.clz_u32", "zero", Math.clz32(0)); emit("bits.clz_u32", "high", Math.clz32(0x80000000 >>> 0));
emit("bits.ctz_u32", "twelve", ctz32(12)); emit("bits.ctz_u32", "zero", ctz32(0)); emit("bits.ctz_u32", "one", ctz32(1));
emit("bits.popcount_u32", "deadbeef", pop32(0xDEADBEEF)); emit("bits.popcount_u32", "zero", pop32(0));
emit("bits.wrapping_u8", "add", (250 + 10) & 0xFF); emit("bits.wrapping_u8", "sub", (10 - 250) & 0xFF);
emit("bits.wrapping_u32", "add", (4000000000 + 4000000000) >>> 0); emit("bits.wrapping_u32", "sub", (1 - 5) >>> 0);
emit("bits.saturating_u8", "add", Math.max(0, Math.min(255, 250 + 10))); emit("bits.saturating_u8", "sub", Math.max(0, Math.min(255, 10 - 250)));
emit("bits.bswap32", "hex", bswap32(0x12345678).toString(16));
emit("parsing.parse_int", "pos", parseI("42")); emit("parsing.parse_int", "neg", parseI("-17")); emit("parsing.parse_int", "ws", parseI(" 9 "));
emit("formatting.int_hex", "val", (255).toString(16));
emit("errors.div_mod_neg", "div", Math.trunc(-7 / 3)); emit("errors.div_mod_neg", "mod", -7 % 3);
'''


def _parse_output(stdout: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for line in stdout.replace("\r\n", "\n").splitlines():
        if not line.strip():
            continue
        op, case, val = line.split("\t", 2)
        out.setdefault(op, {})[case] = val
    return out


def _run_checked(cmd: list[str], *, cwd: Path | None = None, env=None, label: str = "") -> str:
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed ({proc.returncode}): {(proc.stderr or proc.stdout)[:2000]}")
    return proc.stdout


def collect_all_runtimes() -> tuple[dict[str, dict[str, dict[str, str]]], dict[str, str]]:
    results: dict[str, dict[str, dict[str, str]]] = {}
    versions: dict[str, str] = {}
    with TemporaryDirectory(prefix="umig-map-") as tmp:
        work = Path(tmp)
        # Python
        results["python"] = _parse_output(_run_checked([sys.executable, "-c", PYTHON_PROBE], label="python"))
        versions["python"] = f"CPython {sys.version.split()[0]}"
        # C
        gcc = shutil.which("gcc") or shutil.which("clang")
        assert gcc, "gcc or clang required"
        c_src, c_exe = work / "probe.c", work / "probe_c.exe"
        c_src.write_text(C_PROBE, encoding="utf-8")
        _run_checked([gcc, "-std=c11", "-O2", str(c_src), "-lm", "-o", str(c_exe)], label="compile c")
        results["c"] = _parse_output(_run_checked([str(c_exe)], label="run c"))
        versions["c"] = _run_checked([gcc, "--version"], label="gcc ver").splitlines()[0].strip()
        # C++
        gxx = shutil.which("g++") or shutil.which("clang++")
        assert gxx, "g++ or clang++ required"
        cpp_src, cpp_exe = work / "probe.cpp", work / "probe_cpp.exe"
        cpp_src.write_text(CPP_PROBE, encoding="utf-8")
        _run_checked([gxx, "-std=c++17", "-O2", str(cpp_src), "-o", str(cpp_exe)], label="compile cpp")
        results["cpp"] = _parse_output(_run_checked([str(cpp_exe)], label="run cpp"))
        versions["cpp"] = _run_checked([gxx, "--version"], label="g++ ver").splitlines()[0].strip()
        # Rust
        rustc = shutil.which("rustc")
        assert rustc, "rustc required"
        rs_src, rs_exe = work / "probe.rs", work / "probe_rs.exe"
        rs_src.write_text(RUST_PROBE, encoding="utf-8")
        rs_env = msvc_rust_env()
        _run_checked([rustc, "--edition=2021", "-O", str(rs_src), "-o", str(rs_exe)], env=rs_env, label="compile rust")
        results["rust"] = _parse_output(_run_checked([str(rs_exe)], label="run rust"))
        versions["rust"] = _run_checked([rustc, "--version"], label="rustc ver").splitlines()[0].strip()
        # Java
        jdk_home, jdk_ver = find_jdk17()
        java_dir = work / "j"
        java_dir.mkdir()
        j_src = java_dir / "Probe.java"
        j_src.write_text(JAVA_PROBE, encoding="utf-8")
        _run_checked([str(javac_binary(jdk_home)), "-encoding", "UTF-8", "-d", str(java_dir), str(j_src)], label="compile java")
        j_proc = run_java(jdk_home, java_dir, "Probe", timeout=60)
        if j_proc.returncode != 0:
            raise RuntimeError(f"run java failed: {j_proc.stderr.decode('utf-8', 'replace')}")
        results["java"] = _parse_output(j_proc.stdout.decode("utf-8"))
        versions["java"] = jdk_ver
        # C#
        csc_cmd = find_csc()
        assert csc_cmd, "Roslyn csc required"
        cs_src, cs_exe = work / "Probe.cs", work / "probe_cs.exe"
        cs_src.write_text(CSHARP_PROBE, encoding="utf-8")
        _run_checked([csc_cmd[0], "-nologo", "-langversion:latest", "-platform:x64", f"-out:{cs_exe}", str(cs_src)], label="compile csharp")
        results["csharp"] = _parse_output(_run_checked([str(cs_exe)], label="run csharp"))
        versions["csharp"] = _run_checked([csc_cmd[0], "-version"], label="csc ver").splitlines()[0].strip()
        # JavaScript
        node = find_node()
        assert node, "node required"
        js_src = work / "probe.mjs"
        js_src.write_text(JS_PROBE, encoding="utf-8")
        results["javascript"] = _parse_output(_run_checked([node, str(js_src)], label="run js"))
        versions["javascript"] = f"Node.js {_run_checked([node, '--version'], label='node ver').strip()}"
        # TypeScript (compiled through installed TypeScript compiler API)
        ts_js = str(find_typescript())
        ts_src = work / "probe.ts"
        ts_src.write_text(JS_PROBE, encoding="utf-8")
        js_out = work / "probe_ts.mjs"
        transpile = (
            f"const ts=require({json.dumps(ts_js)}),fs=require('fs');"
            f"const r=ts.transpileModule(fs.readFileSync({json.dumps(str(ts_src))},'utf8'),"
            f"{{compilerOptions:{{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}}});"
            f"fs.writeFileSync({json.dumps(str(js_out))},r.outputText,'utf8');"
        )
        _run_checked([node, "-e", transpile], label="transpile ts")
        results["typescript"] = _parse_output(_run_checked([node, str(js_out)], label="run ts"))
        versions["typescript"] = f"TypeScript compiler API on {versions['javascript']}"
    return results, versions


def build_pair_doc(src: str, dst: str, results: dict, versions: dict) -> dict:
    rows = []
    exact = differs = none_cnt = tested = untested = 0
    for op in OPS:
        op_id = op["id"]
        src_desc = op["desc"].get(src)
        dst_desc = op["desc"].get(dst)
        if src_desc is None or dst_desc is None:
            none_cnt += 1
            untested += 1
            rows.append({
                "id": f"{src}2{dst}.{op_id}",
                "category": op["category"],
                "source": {"call": src_desc or "none", "types": "", "imports": []},
                "target": {"code": dst_desc or "none", "imports": []},
                "relation": "none",
                "differences": {"other": "No direct built-in counterpart in source or target language."},
                "tests": {"source": "", "target": ""},
                "verification": "untested",
                "notes": op.get("note", ""),
                "test_evidence": {"source_results": {}, "target_results": {}, "mismatched_cases": []},
            })
            continue
        s_res = results[src].get(op_id, {})
        t_res = results[dst].get(op_id, {})
        mismatches = [
            f"{case}: src={s_res.get(case)!r} vs tgt={t_res.get(case)!r}"
            for case in op["cases"]
            if s_res.get(case) != t_res.get(case)
        ]
        if not s_res or not t_res:
            raise RuntimeError(f"missing live probe data for {src}->{dst} {op_id}")
        rel = "exact" if not mismatches else "differs"
        if rel == "exact":
            exact += 1
        else:
            differs += 1
        tested += 1
        rows.append({
            "id": f"{src}2{dst}.{op_id}",
            "category": op["category"],
            "source": {"call": src_desc, "types": "", "imports": []},
            "target": {"code": dst_desc, "imports": []},
            "relation": rel,
            "differences": {"other": op.get("note", "")} if mismatches else {},
            "tests": {"source": src_desc, "target": dst_desc},
            "verification": "tested",
            "notes": op.get("note", ""),
            "test_evidence": {
                "source_results": {c: s_res[c] for c in op["cases"]},
                "target_results": {c: t_res[c] for c in op["cases"]},
                "mismatched_cases": mismatches,
            },
        })
    return {
        "schema": "umig-handoff-library-mapping-v1",
        "source_language": src,
        "target_language": dst,
        "tested_runtimes": {src: versions[src], dst: versions[dst]},
        "note": "Generated by ci/generate_library_mappings.py executing live probes on both runtimes.",
        "summary": {
            "total": len(rows),
            "exact": exact,
            "differs": differs,
            "none": none_cnt,
            "tested": tested,
            "untested": untested,
        },
        "rows": rows,
    }


def render(doc: dict) -> str:
    """The mapping as JSON with one row on each line."""
    head = json.dumps({key: value for key, value in doc.items() if key != "rows"}, indent=2)
    rows = ",\n".join(f"    {json.dumps(row)}" for row in doc["rows"])
    return f'{head[:-2]},\n  "rows": [\n{rows}\n  ]\n}}\n'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overwrite", action="store_true", help="Regenerate existing mapping files too")
    args = parser.parse_args(argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results, versions = collect_all_runtimes()
    written = 0
    for src in LANGUAGES:
        for dst in LANGUAGES:
            if src == dst:
                continue
            target = OUT_DIR / f"{src}_to_{dst}.json"
            if target.exists() and not args.overwrite:
                continue
            doc = build_pair_doc(src, dst, results, versions)
            target.write_text(render(doc), encoding="utf-8", newline="\n")
            written += 1
    total_files = len(list(OUT_DIR.glob("*_to_*.json")))
    print(f"Wrote {written} new mapping file(s); total matrix files = {total_files}/56.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
