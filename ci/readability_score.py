"""Deterministic readability metric scorer for Universal Migrator generated outputs.

Measures code-level readability metrics across 10 fixed benchmark programs spanning
``java-csharp``, ``java-python``, ``ts-python``, ``c-rust``, ``rust-c``, and
``csharp-java``:

- ``helper_calls``: runtime helper invocations in user code
  (e.g. ``_i32(``, ``_i64(``, ``_jstr(``, ``_js_*(``, ``js_*(``, ``JRT.``,
  ``umig_``, ``c_rt::``, ``CsRuntime.``)
- ``casts``: explicit target-language casts in user code
- ``redundant_parens``: nested redundant outer parentheses ``((...))`` in user code
- ``unused_imports``: unused imports/usings in user code (AST for Python,
  conservative whole-word check for Java/Rust/C# aliases)
- ``user_loc``: non-empty lines of generated user code
- ``runtime_loc``: non-empty lines of emitted runtime / translated JDK code
- ``total_loc``: ``user_loc + runtime_loc``

Supports ``--json-out``, ``--md-out``, and ``--compare-baseline`` for exact
before/after delta reporting across Phase 2 tickets.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass(frozen=True)
class BenchmarkSpec:
    id: str
    route: str
    source: str
    target_lang: str


# 10 fixed benchmark programs across 6 direct compiler-backed routes.
# All source files already exist under benchmarks/ in this repository.
BENCHMARKS: tuple[BenchmarkSpec, ...] = (
    BenchmarkSpec(
        id="java-csharp/IntervalMerger",
        route="java-csharp",
        source="benchmarks/regression_holdout_v1/java/IntervalMerger.java",
        target_lang="csharp",
    ),
    BenchmarkSpec(
        id="java-csharp/LruCache",
        route="java-csharp",
        source="benchmarks/regression_holdout_v1/java/LruCache.java",
        target_lang="csharp",
    ),
    BenchmarkSpec(
        id="java-python/IntervalMerger",
        route="java-python",
        source="benchmarks/regression_holdout_v1/java/IntervalMerger.java",
        target_lang="python",
    ),
    BenchmarkSpec(
        id="java-python/LruCache",
        route="java-python",
        source="benchmarks/regression_holdout_v1/java/LruCache.java",
        target_lang="python",
    ),
    BenchmarkSpec(
        id="ts-python/roman_numerals",
        route="ts-python",
        source="benchmarks/regression_holdout_v1/typescript/roman_numerals.ts",
        target_lang="python",
    ),
    BenchmarkSpec(
        id="ts-python/event_scheduler",
        route="ts-python",
        source="benchmarks/regression_holdout_v1/typescript/event_scheduler.ts",
        target_lang="python",
    ),
    BenchmarkSpec(
        id="c-rust/crc32_fnv",
        route="c-rust",
        source="benchmarks/regression_holdout_v1/c/crc32_fnv.c",
        target_lang="rust",
    ),
    BenchmarkSpec(
        id="c-rust/ring_buffer",
        route="c-rust",
        source="benchmarks/regression_holdout_v1/c/ring_buffer.c",
        target_lang="rust",
    ),
    BenchmarkSpec(
        id="rust-c/siphash",
        route="rust-c",
        source="benchmarks/regression_holdout_v1/rust/siphash.rs",
        target_lang="c",
    ),
    BenchmarkSpec(
        id="csharp-java/StateMachine",
        route="csharp-java",
        source="benchmarks/regression_holdout_v1/csharp/StateMachine.cs",
        target_lang="java",
    ),
)

METRIC_KEYS: tuple[str, ...] = (
    "helper_calls",
    "casts",
    "redundant_parens",
    "unused_imports",
    "user_loc",
    "runtime_loc",
    "total_loc",
)

# Runtime helper invocation patterns (measured on comment/string-stripped user code).
_HELPER_RE = re.compile(
    r"(?<![A-Za-z0-9_])("
    r"_i32\s*\("
    r"|_i64\s*\("
    r"|_u32\s*\("
    r"|_u64\s*\("
    r"|_jstr\s*\("
    r"|_trap\s*\("
    r"|_js_[A-Za-z0-9_]+\s*\("
    r"|js_[A-Za-z0-9_]+\s*\("
    r"|JRT\.[A-Za-z0-9_]+"
    r"|umig_[A-Za-z0-9_]+"
    r"|c_rt::[A-Za-z0-9_]+"
    r"|CsRuntime\.[A-Za-z0-9_]+"
    r")"
)

_PY_CAST_RE = re.compile(r"(?<![A-Za-z0-9_.])(?:int|float)\s*\(")
_RUST_CAST_RE = re.compile(
    r"\bas\s+(?:i8|i16|i32|i64|i128|isize|u8|u16|u32|u64|u128|usize|f32|f64|bool|char)\b"
)
_C_LIKE_KEYWORDS: frozenset[str] = frozenset({
    "if", "else", "for", "while", "switch", "case", "return", "catch", "sizeof",
    "new", "throw", "typeof", "nameof", "checked", "unchecked", "fixed", "lock",
    "using", "foreach", "synchronized", "super", "this", "do", "alignof",
})
_C_CAST_RE = re.compile(
    r"(?<![A-Za-z0-9_])\(\s*(?:(?:unsigned|signed)\s+)?(?:[A-Za-z_][A-Za-z0-9_.]*)\s*\*?\s*\)"
    r"\s*(?=[@A-Za-z0-9_(\-+~!\"'])"
)
_C_PRIMITIVE_CAST_TYPES: frozenset[str] = frozenset({
    "int", "long", "short", "byte", "sbyte", "char", "float", "double", "bool",
    "boolean", "uint", "ulong", "ushort", "decimal", "object", "Object", "string",
    "String", "size_t", "ssize_t", "ptrdiff_t", "int8_t", "int16_t", "int32_t",
    "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "intptr_t",
    "uintptr_t", "void", "Integer", "Long", "Double", "Float", "Short", "Byte",
    "Boolean", "Character",
})

_SOURCE_SUFFIXES: dict[str, frozenset[str]] = {
    "python": frozenset({".py"}),
    "csharp": frozenset({".cs"}),
    "java": frozenset({".java"}),
    "rust": frozenset({".rs"}),
    "c": frozenset({".c", ".h"}),
}


def _nonempty_loc(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.strip())


def _strip_python_comments_and_strings(source: str) -> str:
    """Replace Python string literals and comments with whitespace preserving newlines."""
    import io
    import tokenize

    out: list[str] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError):
        return "\n".join(re.sub(r"#.*$", "", ln) for ln in source.splitlines())

    prev_end = (1, 0)
    for tok in tokens:
        start, end = tok.start, tok.end
        if start[0] > prev_end[0]:
            out.append("\n" * (start[0] - prev_end[0]))
            out.append(" " * start[1])
        elif start[1] > prev_end[1]:
            out.append(" " * (start[1] - prev_end[1]))
        if tok.type in (tokenize.COMMENT, tokenize.STRING):
            nl_count = tok.string.count("\n")
            out.append("\n" * nl_count if nl_count else " " * len(tok.string))
        else:
            out.append(tok.string)
        prev_end = end
    return "".join(out)


def _strip_brace_comments_and_strings(source: str, *, rust: bool = False) -> str:
    """Strip C/Java/C#/Rust comments and string/char literals while preserving layout."""
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = source.find("\n", i + 2)
            if j < 0:
                break
            out.append("\n")
            i = j + 1
            continue
        if ch == "/" and nxt == "*":
            j = source.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append("\n" * source[i:end].count("\n"))
            i = end
            continue
        if ch == '"':
            j = i + 1
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == '"':
                    j += 1
                    break
                j += 1
            nl = source[i:j].count("\n")
            out.append('"' + ("\n" * nl if nl else "") + '"')
            i = j
            continue
        if ch == "'":
            if rust:
                m_char = re.match(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^'\\])'", source[i:])
                if m_char:
                    out.append("' '")
                    i += m_char.end()
                    continue
                out.append(ch)
                i += 1
                continue
            j = i + 1
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == "'":
                    j += 1
                    break
                j += 1
            out.append("' '")
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_code(source: str, lang: str) -> str:
    if lang == "python":
        return _strip_python_comments_and_strings(source)
    return _strip_brace_comments_and_strings(source, rust=(lang == "rust"))


def count_helper_calls(code: str, lang: str) -> int:
    stripped = _strip_code(code, lang)
    return len(_HELPER_RE.findall(stripped))


def count_casts(code: str, lang: str) -> int:
    stripped = _strip_code(code, lang)
    if lang == "python":
        return len(_PY_CAST_RE.findall(stripped))
    if lang == "rust":
        return len(_RUST_CAST_RE.findall(stripped))
    count = 0
    for m in _C_CAST_RE.finditer(stripped):
        raw = m.group(0)
        # Extract the parenthesized type token.
        inner = raw[1:raw.find(")")].strip()
        base = inner.rstrip("*").strip()
        if base.startswith(("unsigned ", "signed ")):
            count += 1
            continue
        if base in _C_LIKE_KEYWORDS:
            continue
        if base in _C_PRIMITIVE_CAST_TYPES:
            count += 1
            continue
        # Only count UpperCamel type casts like `(Interval)x` or `(Foo.Bar)x`,
        # avoiding false positives on `(expr) + y` or `(cond) ? a : b`.
        last = base.rsplit(".", 1)[-1]
        if last and last[0].isupper() and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", last):
            # Exclude function-call-like `foo(Bar)x` where `(` follows an identifier directly.
            before = stripped[:m.start()].rstrip()
            if before and (before[-1].isalnum() or before[-1] in "_)]"):
                continue
            count += 1
    return count


def count_redundant_parens(code: str, lang: str) -> int:
    """Count balanced paren groups whose sole top-level content is another ``(...)`` group."""
    stripped = _strip_code(code, lang)
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for idx, ch in enumerate(stripped):
        if ch == "(":
            stack.append(idx)
        elif ch == ")" and stack:
            open_idx = stack.pop()
            pairs[open_idx] = idx

    count = 0
    for open_idx, close_idx in pairs.items():
        inner_start = open_idx + 1
        while inner_start < close_idx and stripped[inner_start].isspace():
            inner_start += 1
        inner_end = close_idx - 1
        while inner_end >= inner_start and stripped[inner_end].isspace():
            inner_end -= 1
        if inner_start < inner_end and stripped[inner_start] == "(" and pairs.get(inner_start) == inner_end:
            count += 1
    return count


def count_unused_imports(code: str, lang: str) -> int:
    """Count unused imports via AST (Python) or conservative whole-word checks."""
    if lang == "python":
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return 0
        imported: list[tuple[str, int]] = []
        used: set[str] = set()

        def _collect_annotation_names(ann: ast.AST | None) -> None:
            if ann is None:
                return
            for sub in ast.walk(ann):
                if isinstance(sub, ast.Name):
                    used.add(sub.id)
                elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sub.value):
                        used.add(tok)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    local = alias.asname or alias.name.split(".", 1)[0]
                    if local != "*":
                        imported.append((local, node.lineno))
            elif isinstance(node, ast.ImportFrom):
                if node.module == "__future__":
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    imported.append((local, node.lineno))
            elif isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.AnnAssign):
                _collect_annotation_names(node.annotation)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _collect_annotation_names(node.returns)
                for arg in (
                    *node.args.posonlyargs,
                    *node.args.args,
                    *node.args.kwonlyargs,
                    *([node.args.vararg] if node.args.vararg else []),
                    *([node.args.kwarg] if node.args.kwarg else []),
                ):
                    _collect_annotation_names(arg.annotation)
            elif isinstance(node, ast.Assign):
                if any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                    for sub in ast.walk(node.value):
                        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                            used.add(sub.value)
        return sum(1 for name, _lineno in imported if name not in used)

    if lang == "java":
        stripped = _strip_code(code, lang)
        imports: list[tuple[str, str]] = []
        for m in re.finditer(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_.*]+)\s*;", stripped, re.MULTILINE):
            sym = m.group(1)
            if sym.endswith(".*"):
                continue
            imports.append((sym.rsplit(".", 1)[-1], m.group(0)))
        body = re.sub(r"^\s*import\s+.*?;\s*$", "", stripped, flags=re.MULTILINE)
        return sum(1 for name, _raw in imports if not re.search(rf"\b{re.escape(name)}\b", body))

    if lang == "csharp":
        stripped = _strip_code(code, lang)
        aliases: list[str] = []
        for m in re.finditer(r"^\s*using\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", stripped, re.MULTILINE):
            aliases.append(m.group(1))
        body = re.sub(r"^\s*using\s+[A-Za-z_][A-Za-z0-9_]*\s*=.*?;\s*$", "", stripped, flags=re.MULTILINE)
        return sum(1 for name in aliases if not re.search(rf"\b{re.escape(name)}\b", body))

    if lang == "rust":
        stripped = _strip_code(code, lang)
        items: list[str] = []
        for m in re.finditer(r"^\s*(?:pub\s+)?use\s+([^;]+);", stripped, re.MULTILINE):
            spec = m.group(1).strip()
            if spec.endswith("*"):
                continue
            if "{" in spec:
                continue
            if " as " in spec:
                name = spec.split(" as ", 1)[1].strip()
            else:
                name = spec.rsplit("::", 1)[-1].strip()
            if name and name != "_":
                items.append(name)
        body = re.sub(r"^\s*(?:pub\s+)?use\s+[^;]+;\s*$", "", stripped, flags=re.MULTILINE)
        return sum(1 for name in items if not re.search(rf"\b{re.escape(name)}\b", body))

    return 0


def _split_c_rust_runtime(text: str) -> tuple[str, str]:
    """Split embedded ``pub mod c_rt { ... }`` block from user Rust code."""
    marker = "pub mod c_rt {"
    idx = text.find(marker)
    if idx < 0:
        return text, ""
    brace_start = text.find("{", idx)
    depth = 0
    end = len(text)
    for pos in range(brace_start, len(text)):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
            if depth == 0:
                end = pos + 1
                break
    user = text[:idx] + text[end:]
    runtime = text[idx:end]
    return user, runtime


def _is_runtime_file(rel: str, route: str) -> bool:
    posix = rel.replace("\\", "/")
    name = posix.rsplit("/", 1)[-1]
    parts = posix.split("/")
    if route == "java-csharp":
        return (
            "jdk" in parts
            or "runtime" in parts
            or name in {"Runtime.cs", "JavaRt.cs", "JRT.cs", "CsRuntime.cs", "JavaRuntime.cs"}
            or name.endswith("Runtime.cs")
        )
    if route == "java-python":
        return name in {"java_rt.py", "jrt.py"} or name.endswith("_rt.py") or "runtime" in parts
    if route == "ts-python":
        return name == "js_rt.py" or "runtime" in parts
    if route == "c-rust":
        return name in {"c_rt.rs", "c_mem.rs"} or "runtime" in parts
    if route == "rust-c":
        return name.startswith(("umig_rt", "umig_rust_rt")) or "runtime" in parts
    if route == "csharp-java":
        return name == "CsRuntime.java" or "runtime" in parts
    return False


def score_output_dir(out_dir: Path, *, route: str, target_lang: str) -> dict[str, int]:
    """Measure readability metrics across all generated target files in ``out_dir``."""
    suffixes = _SOURCE_SUFFIXES.get(target_lang, frozenset())
    totals = {k: 0 for k in METRIC_KEYS}
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        if suffixes and path.suffix.lower() not in suffixes:
            continue
        rel = path.relative_to(out_dir).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if _is_runtime_file(rel, route):
            totals["runtime_loc"] += _nonempty_loc(text)
            continue
        if route == "c-rust" and path.suffix.lower() == ".rs":
            user_text, rt_text = _split_c_rust_runtime(text)
            totals["runtime_loc"] += _nonempty_loc(rt_text)
        else:
            user_text = text
        totals["user_loc"] += _nonempty_loc(user_text)
        totals["helper_calls"] += count_helper_calls(user_text, target_lang)
        totals["casts"] += count_casts(user_text, target_lang)
        totals["redundant_parens"] += count_redundant_parens(user_text, target_lang)
        totals["unused_imports"] += count_unused_imports(user_text, target_lang)
    totals["total_loc"] = totals["user_loc"] + totals["runtime_loc"]
    return totals


def score_snippet(code: str, lang: str, *, runtime_code: str = "") -> dict[str, int]:
    """Measure readability metrics on an in-memory snippet (useful for unit tests)."""
    user_loc = _nonempty_loc(code)
    runtime_loc = _nonempty_loc(runtime_code)
    return {
        "helper_calls": count_helper_calls(code, lang),
        "casts": count_casts(code, lang),
        "redundant_parens": count_redundant_parens(code, lang),
        "unused_imports": count_unused_imports(code, lang),
        "user_loc": user_loc,
        "runtime_loc": runtime_loc,
        "total_loc": user_loc + runtime_loc,
    }


def _run_route(spec: BenchmarkSpec, out_dir: Path) -> None:
    src_path = REPO_ROOT / spec.source
    if not src_path.is_file():
        raise FileNotFoundError(f"benchmark source not found: {spec.source}")
    if spec.route == "java-csharp":
        from compiler_pipeline.java_csharp import migrate
        migrate([src_path], out_dir, use_daemon=False, idiomatic=True)
    elif spec.route == "java-python":
        from compiler_pipeline.java_python import migrate
        migrate([src_path], out_dir, compare_runs=(), use_daemon=False)
    elif spec.route == "ts-python":
        from compiler_pipeline.ts_python import migrate
        migrate([src_path], out_dir, compare=False, use_daemon=False)
    elif spec.route == "c-rust":
        from compiler_pipeline.c_rust import migrate
        migrate([src_path], out_dir, build=False, compare=False)
    elif spec.route == "rust-c":
        from compiler_pipeline.rust_c import migrate
        migrate([src_path], out_dir, target="c", build=False, compare=False)
    elif spec.route == "csharp-java":
        from compiler_pipeline.csharp_java import migrate
        migrate([src_path], out_dir, build=False, compare_runs=(), use_daemon=False)
    else:
        raise ValueError(f"unsupported benchmark route: {spec.route}")


def _aggregate(results: list[dict[str, Any]]) -> dict[str, int]:
    totals = {k: 0 for k in METRIC_KEYS}
    for row in results:
        if row.get("status") != "ok":
            continue
        metrics = row["metrics"]
        for k in METRIC_KEYS:
            totals[k] += int(metrics[k])
    return totals


def _format_markdown(payload: dict[str, Any], comparison: dict[str, Any] | None = None) -> str:
    lines = [
        "# Readability of the generated code",
        "",
        "Generated deterministically by `ci/readability_score.py` across 10 fixed benchmark programs.",
        "",
        "| Benchmark | Route | Source | Status | Helper Calls | Casts | Redundant Parens | Unused Imports | User LOC | Runtime/JDK LOC | Total LOC |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in payload["benchmarks"]:
        if row["status"] == "ok":
            m = row["metrics"]
            lines.append(
                f"| `{row['id']}` | `{row['route']}` | `{row['source']}` | ok "
                f"| {m['helper_calls']} | {m['casts']} | {m['redundant_parens']} "
                f"| {m['unused_imports']} | {m['user_loc']} | {m['runtime_loc']} | {m['total_loc']} |"
            )
        else:
            lines.append(
                f"| `{row['id']}` | `{row['route']}` | `{row['source']}` | `{row['status']}` "
                f"| - | - | - | - | - | - | - |"
            )
    t = payload["totals"]
    lines.append(
        f"| **TOTAL** | all | {payload['ok_count']}/{len(payload['benchmarks'])} ok | - "
        f"| **{t['helper_calls']}** | **{t['casts']}** | **{t['redundant_parens']}** "
        f"| **{t['unused_imports']}** | **{t['user_loc']}** | **{t['runtime_loc']}** | **{t['total_loc']}** |"
    )
    if comparison is not None:
        lines.extend([
            "",
            "## Delta vs Baseline",
            "",
            "| Benchmark | Helper Δ | Casts Δ | Parens Δ | Unused Imp Δ | User LOC Δ | Runtime LOC Δ | Total LOC Δ |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ])
        for row in comparison["benchmarks"]:
            d = row["delta"]
            lines.append(
                f"| `{row['id']}` | {d['helper_calls']:+d} | {d['casts']:+d} | {d['redundant_parens']:+d} "
                f"| {d['unused_imports']:+d} | {d['user_loc']:+d} | {d['runtime_loc']:+d} | {d['total_loc']:+d} |"
            )
        td = comparison["totals_delta"]
        lines.append(
            f"| **TOTAL Δ** | **{td['helper_calls']:+d}** | **{td['casts']:+d}** | **{td['redundant_parens']:+d}** "
            f"| **{td['unused_imports']:+d}** | **{td['user_loc']:+d}** | **{td['runtime_loc']:+d}** | **{td['total_loc']:+d}** |"
        )
    lines.append("")
    lines.append("## Measurement Notes")
    lines.append("")
    lines.append("- `helper_calls`, `casts`, `redundant_parens`, and `unused_imports` are counted strictly on **user code** (runtime/JDK files excluded from noise counts).")
    lines.append("- `unused_imports` uses Python's `ast` module for `.py` outputs, whole-word checks for Java `.java` and Rust `.rs` explicit imports, and alias checks for C# `using Alias = ...;`.")
    lines.append("- `c-rust` splits the embedded `pub mod c_rt { ... }` block out of `src/main.rs` / `src/lib.rs` into `runtime_loc`.")
    lines.append("")
    return "\n".join(lines)


def _compare_to_baseline(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    base_by_id = {row["id"]: row for row in baseline.get("benchmarks", []) if row.get("status") == "ok"}
    diffs: list[dict[str, Any]] = []
    totals_delta = {k: 0 for k in METRIC_KEYS}
    for row in current.get("benchmarks", []):
        if row.get("status") != "ok" or row["id"] not in base_by_id:
            continue
        cur_m = row["metrics"]
        base_m = base_by_id[row["id"]]["metrics"]
        delta = {k: int(cur_m[k]) - int(base_m[k]) for k in METRIC_KEYS}
        for k in METRIC_KEYS:
            totals_delta[k] += delta[k]
        if any(delta.values()):
            diffs.append({"id": row["id"], "route": row["route"], "delta": delta})
        else:
            diffs.append({"id": row["id"], "route": row["route"], "delta": delta})
    return {
        "benchmarks": diffs,
        "totals_delta": totals_delta,
    }


def run_benchmarks(routes: set[str] | None = None, keep: Path | None = None) -> dict[str, Any]:
    selected = [b for b in BENCHMARKS if routes is None or b.route in routes]
    rows: list[dict[str, Any]] = []
    tmp_root = keep or Path(tempfile.mkdtemp(prefix="umig-readability-"))
    try:
        for spec in selected:
            out_dir = tmp_root / spec.id.replace("/", "__")
            try:
                _run_route(spec, out_dir)
                metrics = score_output_dir(out_dir, route=spec.route, target_lang=spec.target_lang)
                rows.append({
                    "id": spec.id,
                    "route": spec.route,
                    "source": spec.source,
                    "target_lang": spec.target_lang,
                    "status": "ok",
                    "metrics": metrics,
                })
            except Exception as exc:
                rows.append({
                    "id": spec.id,
                    "route": spec.route,
                    "source": spec.source,
                    "target_lang": spec.target_lang,
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}"[:400],
                })
    finally:
        if keep is None:
            shutil.rmtree(tmp_root, ignore_errors=True)
    ok_count = sum(1 for r in rows if r["status"] == "ok")
    return {
        "schema": "readability-baseline-v1",
        "metric_keys": list(METRIC_KEYS),
        "benchmark_count": len(rows),
        "ok_count": ok_count,
        "benchmarks": rows,
        "totals": _aggregate(rows),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", default="all", help="Comma-separated route names or 'all'.")
    parser.add_argument("--json-out", type=Path, default=None, help="Path to write JSON metrics.")
    parser.add_argument("--keep", type=Path, default=None, metavar="DIR", help="Leave the generated programs in this new directory.")
    parser.add_argument("--md-out", type=Path, default=None, help="Path to write Markdown summary.")
    parser.add_argument("--compare-baseline", type=Path, default=None, help="Baseline JSON to compute deltas against.")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # the tables use Δ, which a Windows code page lacks

    routes = None if args.routes.strip().lower() == "all" else {r.strip() for r in args.routes.split(",") if r.strip()}
    if args.keep is not None:
        args.keep.mkdir(parents=True)
    payload = run_benchmarks(routes=routes, keep=args.keep)
    comparison = None
    if args.compare_baseline is not None:
        baseline = json.loads(args.compare_baseline.read_text(encoding="utf-8"))
        comparison = _compare_to_baseline(payload, baseline)
        payload["comparison"] = comparison

    md = _format_markdown(payload, comparison=comparison)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    print(md)
    return 0 if payload["ok_count"] == payload["benchmark_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
