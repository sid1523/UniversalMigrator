"""Write the C, C#, Java and Rust versions of ``runtime/js_math.py`` of the dynamic engine; ``--check`` only compares them.

The C# of java-csharp gets those that StrictMath of Java leaves to native code.

Only what that file uses is known here: functions over float, int and list, ``if``, ``while`` and arithmetic.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent.parent / "compiler_pipeline" / "dynamic" / "runtime"
SOURCE = RUNTIME / "js_math.py"
STRICT = RUNTIME.parent.parent / "java_csharp" / "runtime" / "maths.txt"
STRICT_NAMES = ("sin", "cos", "tan", "asin", "acos", "atan", "atan2", "log10", "sinh", "cosh", "tanh", "expm1", "log1p")
ONLY_V8 = (   # here Java gives another last digit: that of fdlibm
    "            if x == 1.0:\n                return 2.718281828459045\n",
    "    if hi(b) - hi(a) >= 0x3D00000:\n        return 1.57079632679489655800e00 if down == 0 else -1.57079632679489655800e00\n",
)
NOTE = """Written by ci/make_math.py from js_math.py: Math of JavaScript, bit for bit as V8 computes it.
{0}The algorithms are those of fdlibm 5.3: Copyright (C) 1993, 2004 by Sun Microsystems, Inc. All rights reserved. Permission to
{0}use, copy, modify, and distribute this software is freely granted, provided that this notice is preserved."""
INT_MAX = 0x7FFFFFFF
OPS = {ast.Add: ("+", 5), ast.Sub: ("-", 5), ast.Mult: ("*", 6), ast.Div: ("/", 6), ast.FloorDiv: ("/", 6)}
BITS = {ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^", ast.RShift: ">>"}
COMPARE = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}
NAMES = {
    "c": {"float": "double", "int": "long long", "abs": "fabs", "floor": "floor", "sqrt": "sqrt", "INF": "INFINITY", "NAN": "NAN"},
    "cs": {"float": "double", "int": "long", "abs": "Math.Abs", "floor": "Math.Floor", "sqrt": "Math.Sqrt", "INF": "double.PositiveInfinity", "NAN": "double.NaN"},
    "java": {"float": "double", "int": "long", "abs": "Math.abs", "floor": "Math.floor", "sqrt": "Math.sqrt", "INF": "Double.POSITIVE_INFINITY", "NAN": "Double.NaN"},
    "rs": {"float": "f64", "int": "i64", "abs": "f64::abs", "floor": "f64::floor", "sqrt": "f64::sqrt", "INF": "f64::INFINITY", "NAN": "f64::NAN"},
}
HEAD = {
    "c": """/* {note} */
#if defined(__clang__)
#pragma STDC FP_CONTRACT OFF
#elif defined(__GNUC__) && !defined(__x86_64__) && !defined(__i386__)
#pragma GCC optimize ("fp-contract=off") /* a fused multiply-add would round once instead of twice */
#endif
#include <math.h>
#include <string.h>
#include "js_runtime.h"

static long long hi(double x) {{ unsigned long long b; memcpy(&b, &x, 8); return (long long)(b >> 32); }}
static long long lo(double x) {{ unsigned long long b; memcpy(&b, &x, 8); return (long long)(b & 0xFFFFFFFFu); }}
static double words(long long h, long long l) {{ unsigned long long b = (unsigned long long)h << 32 | (unsigned long long)l; double x; memcpy(&x, &b, 8); return x; }}
""",
    "cs": """// {note}
#pragma warning disable 1718 // x != x finds NaN
using System;

public static class JsMath {{
    static long hi(double x) {{ return (long)((ulong)BitConverter.DoubleToInt64Bits(x) >> 32); }}
    static long lo(double x) {{ return BitConverter.DoubleToInt64Bits(x) & 0xFFFFFFFFL; }}
    static double words(long h, long l) {{ return BitConverter.Int64BitsToDouble(h << 32 | l); }}
""",
    "java": """// {note}
final class JsMath {{
    static long hi(double x) {{ return Double.doubleToRawLongBits(x) >>> 32; }}
    static long lo(double x) {{ return Double.doubleToRawLongBits(x) & 0xFFFFFFFFL; }}
    static double words(long h, long l) {{ return Double.longBitsToDouble(h << 32 | l); }}
""",
    "rs": """// {note}

fn hi(x: f64) -> i64 {{ (x.to_bits() >> 32) as i64 }}
fn lo(x: f64) -> i64 {{ (x.to_bits() & 0xFFFF_FFFF) as i64 }}
fn words(h: i64, l: i64) -> f64 {{ f64::from_bits((h as u64) << 32 | l as u64) }}
""",
}


class Writer:
    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.names = NAMES[lang]
        self.base = "    " if lang in ("cs", "java") else ""
        self.lines: list[str] = []
        self.arrays: set[str] = set()
        self.params: set[str] = set()

    def number(self, node: ast.Constant) -> str:
        if isinstance(node.value, float):
            return repr(node.value)
        text = hex(node.value) if node.value > 0xFFF else str(node.value)
        if node.value > INT_MAX and self.lang != "rs":
            return text + ("LL" if self.lang == "c" else "L")
        return text

    def inner(self, node: ast.expr, level: int, *, right: bool = False) -> str:
        """``node`` as an operand of an operator of ``level``."""
        text = self.expr(node)
        if isinstance(node, ast.BinOp):
            own = OPS[type(node.op)][1] if type(node.op) in OPS else 0
            return f"({text})" if own < level or own == 0 or (right and own == level) else text
        if isinstance(node, (ast.IfExp, ast.Compare, ast.BoolOp)) or (isinstance(node, ast.UnaryOp) and right):
            return f"({text})"
        return text

    def binary(self, node: ast.BinOp) -> str:
        if isinstance(node.op, ast.LShift):   # a product: shifting a negative number is undefined in C
            one = {"c": "1LL", "cs": "1L", "java": "1L", "rs": "1i64"}[self.lang]
            return f"{self.inner(node.left, 6)} * ({one} << {self.count(node.right)})"
        if type(node.op) in OPS:
            sign, level = OPS[type(node.op)]
            return f"{self.inner(node.left, level)} {sign} {self.inner(node.right, level, right=True)}"
        right = self.count(node.right) if isinstance(node.op, ast.RShift) else self.inner(node.right, 9)
        return f"{self.inner(node.left, 9)} {BITS[type(node.op)]} {right}"

    def count(self, node: ast.expr) -> str:
        return self.expr(node) if isinstance(node, ast.Constant) else ("(int)" if self.lang == "cs" else "") + f"({self.expr(node)})"

    def call(self, node: ast.Call) -> str:
        assert isinstance(node.func, ast.Name)
        name = node.func.id
        if name in ("float", "int"):
            text = self.expr(node.args[0])
            return f"(({text}) as {self.names[name]})" if self.lang == "rs" else f"({self.names[name]})({text})"
        given = [("&mut " if self.lang == "rs" and isinstance(a, ast.Name) and a.id in self.arrays - self.params else "") + self.expr(a) for a in node.args]
        return f"{self.names.get(name, name)}({', '.join(given)})"

    def expr(self, node: ast.expr) -> str:  # noqa: PLR0911 (one for each kind of node)
        match node:
            case ast.Constant():
                return self.number(node)
            case ast.Name():
                return self.names.get(node.id, node.id)
            case ast.BinOp():
                return self.binary(node)
            case ast.UnaryOp(op=ast.USub()):
                return "-" + self.inner(node.operand, 9)
            case ast.UnaryOp(op=ast.Not()):
                return f"!({self.expr(node.operand)})"
            case ast.BoolOp():
                sign = " && " if isinstance(node.op, ast.And) else " || "
                return sign.join(f"({self.expr(v)})" if isinstance(v, ast.BoolOp) else self.expr(v) for v in node.values)
            case ast.Compare(ops=[op], comparators=[other]):
                return f"{self.inner(node.left, 1)} {COMPARE[type(op)]} {self.inner(other, 1)}"
            case ast.IfExp():
                yes, no, test = self.expr(node.body), self.expr(node.orelse), self.expr(node.test)
                return f"if {test} {{ {yes} }} else {{ {no} }}" if self.lang == "rs" else f"{test} ? {yes} : {no}"
            case ast.Subscript(value=ast.Name(id=name)):
                index = self.expr(node.slice)
                if isinstance(node.slice, ast.Constant):
                    return f"{name}[{index}]"
                return f"{name}[{f'({index}) as usize' if self.lang == 'rs' else f'(int)({index})' if self.lang == 'java' else index}]"
            case ast.Call():
                return self.call(node)
        raise SystemExit(f"{SOURCE.name}:{node.lineno}: cannot write {ast.unparse(node)}")

    def declare(self, node: ast.AnnAssign) -> str:
        assert isinstance(node.target, ast.Name) and isinstance(node.annotation, ast.Name) and node.value
        name, kind = node.target.id, node.annotation.id
        if kind != "list":
            value = self.expr(node.value)
            return f"let mut {name}: {self.names[kind]} = {value};" if self.lang == "rs" else f"{self.names[kind]} {name} = {value};"
        assert isinstance(node.value, ast.BinOp)
        self.arrays.add(name)
        size = self.expr(node.value.right)
        return {"c": f"double {name}[{size}] = {{0}};", "rs": f"let mut {name} = [0.0f64; {size}];"}.get(self.lang, f"double[] {name} = new double[{size}];")

    def block(self, body: list[ast.stmt], pad: str) -> None:
        for node in body:
            match node:
                case ast.AnnAssign():
                    self.lines.append(pad + self.declare(node))
                case ast.Assign(targets=[target]):
                    self.lines.append(f"{pad}{self.expr(target)} = {self.expr(node.value)};")
                case ast.Return(value=ast.expr() as value):
                    self.lines.append(f"{pad}return {self.expr(value)};")
                case ast.While() | ast.If():
                    self.branch(node, pad, pad)
                case _:
                    raise SystemExit(f"{SOURCE.name}:{node.lineno}: cannot write this statement")

    def branch(self, node: ast.While | ast.If, pad: str, start: str) -> None:
        word, test = "while" if isinstance(node, ast.While) else "if", self.expr(node.test)
        self.lines.append(f"{start}{word} {test if self.lang == 'rs' else f'({test})'} {{")
        self.block(node.body, pad + "    ")
        if isinstance(node, ast.If) and len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            self.branch(node.orelse[0], pad, pad + "} else ")
            return
        if node.orelse:
            self.lines.append(pad + "} else {")
            self.block(node.orelse, pad + "    ")
        self.lines.append(pad + "}")

    def function(self, node: ast.FunctionDef) -> None:
        kinds = {a.arg: a.annotation.id for a in node.args.args if isinstance(a.annotation, ast.Name)}
        self.arrays = {n for n, k in kinds.items() if k == "list"}
        self.params = set(self.arrays)
        assert isinstance(node.returns, ast.Name)
        gives, shared = self.names[node.returns.id], node.name.startswith("m_")
        if self.lang == "rs":
            given = ", ".join(f"{n}: &mut [f64]" if k == "list" else f"mut {n}: {self.names[k]}" for n, k in kinds.items())
            head = f"{'pub ' if shared else ''}fn {node.name}({given}) -> {gives}"
        else:
            array = "double *" if self.lang == "c" else "double[] "
            given = ", ".join(array + n if k == "list" else f"{self.names[k]} {n}" for n, k in kinds.items())
            mark = {"c": "" if shared else "static ", "cs": "public static " if shared else "static ", "java": "static "}[self.lang]
            head = f"{mark}{gives} {node.name}({given})"
        self.lines += ["", f"{self.base}{head} {{"]
        self.block(node.body, self.base + "    ")
        self.lines.append(self.base + "}")

    def constant(self, node: ast.Assign) -> None:
        name = ast.unparse(node.targets[0])
        if name in ("INF", "NAN"):
            return
        many = isinstance(node.value, ast.Tuple)
        values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
        kind = self.names["int" if name in ("TWO_OVER_PI", "PI_MULTIPLES") else "float"]
        text = [self.expr(v) for v in values]
        row = f"\n{self.base}    ".join(", ".join(text[i:i + 8]) + ("," if i + 8 < len(text) else "") for i in range(0, len(text), 8))
        if not many:
            row = text[0]
        self.lines.append(self.base + {
            "c": f"static const {kind} {name}{'[]' if many else ''} = {f'{{{row}}}' if many else row};",
            "cs": f"static readonly {kind}[] {name} = {{{row}}};" if many else f"const {kind} {name} = {row};",
            "java": f"static final {kind}{'[]' if many else ''} {name} = {f'{{{row}}}' if many else row};",
            "rs": f"const {name}: {f'[{kind}; {len(text)}] = [{row}]' if many else f'{kind} = {row}'};",
        }[self.lang])

    def write(self, tree: ast.Module) -> str:
        for node in tree.body:
            if isinstance(node, ast.Assign):
                self.constant(node)
            elif isinstance(node, ast.FunctionDef) and node.name not in ("hi", "lo", "words"):
                self.function(node)
        text = HEAD[self.lang].format(note=NOTE.format("   " if self.lang == "c" else "// ")) + "\n".join(self.lines) + "\n"
        return text + ("}\n" if self.base else "")


def strict() -> str:
    """The section of overrides for the native methods of StrictMath."""
    source = SOURCE.read_text(encoding="utf-8")
    for part in ONLY_V8:
        if source.count(part) != 1:
            raise SystemExit(f"a special case of V8 has moved: {part}")
        source = source.replace(part, "")
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    needed: set[str] = set()
    todo = ["m_" + n for n in STRICT_NAMES]
    while todo:
        name = todo.pop()
        if name in functions and name not in needed:
            needed.add(name)
            todo += [n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name)]
    tree.body = [n for n in tree.body if not isinstance(n, ast.FunctionDef) or n.name in needed]
    text = Writer("cs").write(tree).replace("using System;\n\npublic static class JsMath", "public static class JRT_Maths")
    text = text.replace(" BitConverter.", " global::System.BitConverter.").replace(")BitConverter.", ")global::System.BitConverter.").replace("Math.", "global::System.Math.")
    text = text.replace("Math of JavaScript, bit for bit as V8 computes it.", "the native methods of StrictMath in Java, bit for bit.")
    methods = []
    for name in STRICT_NAMES:
        kinds, given = ("double,double", "double a, double b") if name == "atan2" else ("double", "double a")
        methods.append(f"//@replace java.lang.StrictMath#{name}({kinds}) uses umig.Maths\n    public static double {name}({given}) => JRT_Maths.m_{name}({'a, b' if name == 'atan2' else 'a'});\n")
    return "//@native umig.Maths\n" + text + "".join(methods)


def outputs() -> dict[Path, str]:
    """The text of every generated runtime, by file."""
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    return {STRICT: strict()} | {RUNTIME / name: Writer(lang).write(tree) for name, lang in {"js_math.c": "c", "JsMath.cs": "cs", "JsMath.java": "java", "js_math.rs": "rs"}.items()}


def main() -> int:
    stale = [p.name for p, text in outputs().items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv[1:]:
        if stale:
            print("run ci/make_math.py: not up to date:", ", ".join(stale))
        return 1 if stale else 0
    for path, text in outputs().items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
