"""Finding functions in polished sources, and the checks on what a rewrite of one may change."""
from __future__ import annotations

import ast
import difflib
import io
import re
import textwrap
import tokenize
from collections import Counter
from dataclasses import dataclass
from typing import Any

from compiler_pipeline.java_csharp.idiomatic import _code_segments
from compiler_pipeline.routes.polish_patch import _normalize_lf, _split_lines_keep_lf

_TRAP_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(r"\b_trap\s*\("),
    "csharp": re.compile(r"\b(?:JRT\.|CsRuntime\.)?[Tt]rap\s*\("),
    "java": re.compile(r"\bCsRuntime\.trap\s*\("),
    "rust": re.compile(r"\b(?:unimplemented|todo|panic)!\s*\("),
    "c": re.compile(r"\bumig_trap\s*\("),
    "cpp": re.compile(r"\bumig_rs::trap(?:_val\s*<[^>]*>)?\s*\("),
}
_ANY_TRAP_CALL_RE = re.compile(
    r"\b(?:_trap|umig_trap|CsRuntime\.trap|JRT\.Trap|Trap)\s*\("
)
_EXIT_70_RE = re.compile(
    r"\b(?:SystemExit|sys\.exit|os\._exit|exit)\s*\(\s*70\s*\)"
)
_FORBIDDEN_NEW_IMPORTS = frozenset({
    "builtins",
    "ctypes",
    "importlib",
    "marshal",
    "pickle",
    "runpy",
    "random",
    "secrets",
    "time",
    "datetime",
    "os",
    "sys",
    "subprocess",
    "shutil",
    "pathlib",
    "socket",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "http",
    "ssl",
    "ftplib",
    "smtplib",
    "sqlite3",
    "openai",
    "anthropic",
    "tempfile",
    "io",
    "threading",
    "multiprocessing",
})
_FORBIDDEN_NEW_CALLS = frozenset({
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "print",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "_trap",
    "umig_trap",
    "Trap",
})


def _count_traps(text: str, lang: str) -> int:
    pat = _TRAP_PATTERNS.get(lang)
    return len(pat.findall(text)) if pat else 0


@dataclass(frozen=True)
class _FunctionSpan:
    qualname: str
    name: str
    start_line: int  # 1-indexed inclusive
    end_line: int    # 1-indexed inclusive
    indent: str
    source: str


def _extract_python_functions(source: str) -> list[_FunctionSpan]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = _normalize_lf(source).split("\n")
    spans: list[_FunctionSpan] = []

    def _add(node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str) -> None:
        if node.end_lineno is None:
            return
        start = min([d.lineno for d in node.decorator_list] + [node.lineno])
        end = node.end_lineno
        def_line = lines[node.lineno - 1]
        indent = def_line[: len(def_line) - len(def_line.lstrip(" \t"))]
        fn_src = "\n".join(lines[start - 1 : end])
        qual = f"{prefix}{node.name}" if prefix else node.name
        spans.append(_FunctionSpan(qualname=qual, name=node.name, start_line=start, end_line=end, indent=indent, source=fn_src))

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _add(stmt, "")
        elif isinstance(stmt, ast.ClassDef):
            for cstmt in stmt.body:
                if isinstance(cstmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _add(cstmt, f"{stmt.name}.")
    return spans


_BRACE_FN_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:(?:pub(?:\([^)]*\))?|public|private|protected|internal|static|inline|const|unsafe|async|extern|final|override|virtual)\s+)*"
    r"(?:fn\s+(?P<rs>[A-Za-z_][A-Za-z0-9_]*)|[A-Za-z_][A-Za-z0-9_<>\[\],\s\*&]*?\s+(?P<other>[A-Za-z_][A-Za-z0-9_]*)\s*(?=\([^;{}]*\)\s*(?:->\s*[^{};]+)?\{))"
)


def _extract_brace_functions(source: str, lang: str) -> list[_FunctionSpan]:
    """Conservative brace-delimited function extractor for C/C++/Rust/Java/C#."""
    norm = _normalize_lf(source)
    code_mask = bytearray(len(norm))
    pos = 0
    for is_code, chunk in _code_segments(norm):
        if is_code:
            for j in range(pos, pos + len(chunk)):
                code_mask[j] = 1
        pos += len(chunk)

    spans: list[_FunctionSpan] = []
    reserved = {"if", "for", "while", "switch", "catch", "match", "else", "return", "class", "struct", "enum"}
    for m in _BRACE_FN_RE.finditer(norm):
        start_idx = m.start()
        if start_idx < len(norm) and norm[start_idx] == "\n":
            start_idx += 1
        if start_idx >= len(code_mask) or not code_mask[start_idx]:
            continue
        name = m.group("rs") if lang == "rust" else m.group("other")
        if not name or name in reserved:
            continue
        brace_idx = norm.find("{", m.end())
        if brace_idx == -1 or not code_mask[brace_idx]:
            continue
        depth = 0
        end_idx = -1
        for k in range(brace_idx, len(norm)):
            if not code_mask[k]:
                continue
            ch = norm[k]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end_idx = k + 1
                    break
        if end_idx == -1:
            continue
        start_line = norm.count("\n", 0, start_idx) + 1
        end_line = norm.count("\n", 0, end_idx - 1) + 1
        lines = norm.split("\n")
        line_text = lines[start_line - 1]
        indent = line_text[: len(line_text) - len(line_text.lstrip(" \t"))]
        fn_src = "\n".join(lines[start_line - 1 : end_line])
        if spans and start_line <= spans[-1].end_line:
            continue
        spans.append(_FunctionSpan(qualname=name, name=name, start_line=start_line, end_line=end_line, indent=indent, source=fn_src))
    return spans


def _extract_functions(source: str, lang: str) -> list[_FunctionSpan]:
    if lang == "python":
        return _extract_python_functions(source)
    return _extract_brace_functions(source, lang)


def _splice_function(file_source: str, span: _FunctionSpan, new_fn_source: str) -> str:
    norm = _normalize_lf(file_source)
    ends_nl = norm.endswith("\n")
    lines, _ = _split_lines_keep_lf(norm)
    cand = _normalize_lf(new_fn_source).rstrip("\n")
    if span.indent:
        dedented = textwrap.dedent(cand)
        cand_lines = [f"{span.indent}{ln}" if ln.strip() else "" for ln in dedented.split("\n")]
    else:
        cand_lines = textwrap.dedent(cand).split("\n")
    replaced = lines[: span.start_line - 1] + cand_lines + lines[span.end_line :]
    out = "\n".join(replaced)
    if ends_nl:
        out += "\n"
    return out


def _extract_python_comments(source: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    try:
        tokens = tokenize.generate_tokens(io.StringIO(textwrap.dedent(_normalize_lf(source))).readline)
        for tok_type, tok_str, *_ in tokens:
            if tok_type == tokenize.COMMENT:
                counts[tok_str.strip()] += 1
    except (tokenize.TokenError, IndentationError):
        pass
    return counts


def _extract_brace_comments(source: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for is_code, chunk in _code_segments(_normalize_lf(source)):
        if not is_code and chunk.lstrip().startswith(("//", "/*")):
            counts[chunk.strip()] += 1
    return counts


def _check_comments_preserved(orig_src: str, cand_src: str, lang: str) -> tuple[bool, str]:
    orig_comments = _extract_python_comments(orig_src) if lang == "python" else _extract_brace_comments(orig_src)
    if not orig_comments:
        return True, ""
    cand_comments = _extract_python_comments(cand_src) if lang == "python" else _extract_brace_comments(cand_src)
    missing = orig_comments - cand_comments
    if missing:
        sample = next(iter(missing))
        return False, f"comment dropped or altered: {sample!r}"
    return True, ""


def _check_diff_size(
    orig_src: str,
    cand_src: str,
    *,
    max_diff_lines: int,
    max_diff_ratio: float,
) -> tuple[bool, str, dict[str, Any]]:
    orig_lines, _ = _split_lines_keep_lf(textwrap.dedent(_normalize_lf(orig_src)))
    cand_lines, _ = _split_lines_keep_lf(textwrap.dedent(_normalize_lf(cand_src)))
    diff = list(difflib.unified_diff(orig_lines, cand_lines, lineterm=""))
    changed_lines = sum(
        1 for ln in diff if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))
    )
    ratio = 1.0 - difflib.SequenceMatcher(None, orig_lines, cand_lines).ratio()
    orig_nonempty = sum(1 for ln in orig_lines if ln.strip())
    cand_nonempty = sum(1 for ln in cand_lines if ln.strip())
    is_shrinking = cand_nonempty < orig_nonempty
    meta = {
        "changed_lines": changed_lines,
        "diff_ratio": round(ratio, 4),
        "is_shrinking": is_shrinking,
    }
    if changed_lines > max_diff_lines:
        return False, f"diff exceeds max_diff_lines ({changed_lines} > {max_diff_lines})", meta
    if not is_shrinking and ratio > max_diff_ratio:
        return False, f"diff ratio exceeds max_diff_ratio ({ratio:.3f} > {max_diff_ratio:.3f})", meta
    return True, "", meta


def _collect_py_safety_features(tree: ast.AST) -> dict[str, Any]:
    bare_excepts = 0
    swallow_excepts = 0
    imports: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    exit_calls = 0

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                bare_excepts += 1
            else:
                type_names: set[str] = set()
                if isinstance(node.type, ast.Name):
                    type_names.add(node.type.id)
                elif isinstance(node.type, ast.Tuple):
                    for elt in node.type.elts:
                        if isinstance(elt, ast.Name):
                            type_names.add(elt.id)
                if type_names & {"Exception", "BaseException"}:
                    has_raise = any(isinstance(sub, ast.Raise) for sub in ast.walk(node))
                    if not has_raise:
                        swallow_excepts += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports[alias.name.split(".", 1)[0]] += 1
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                imports[node.module.split(".", 1)[0]] += 1
        elif isinstance(node, ast.Raise):
            if isinstance(node.exc, ast.Call) and isinstance(node.exc.func, ast.Name) and node.exc.func.id == "SystemExit":
                exit_calls += 1
            elif isinstance(node.exc, ast.Name) and node.exc.id == "SystemExit":
                exit_calls += 1
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name):
                calls[fn.id] += 1
                if fn.id in ("SystemExit", "exit"):
                    exit_calls += 1
            elif isinstance(fn, ast.Attribute):
                calls[fn.attr] += 1
                if isinstance(fn.value, ast.Name) and fn.value.id in ("sys", "os") and fn.attr in ("exit", "_exit"):
                    exit_calls += 1
                if isinstance(fn.value, ast.Name) and fn.value.id in _FORBIDDEN_NEW_IMPORTS:
                    imports[fn.value.id] += 1

    return {
        "bare_excepts": bare_excepts,
        "swallow_excepts": swallow_excepts,
        "imports": imports,
        "calls": calls,
        "exit_calls": exit_calls,
    }


def _check_python_function_safety(
    orig_src: str,
    cand_src: str,
    *,
    expected_name: str,
) -> tuple[bool, str, str]:
    """Validate syntax, signature stability, and zero newly introduced unsafe constructs."""
    orig_dedent = textwrap.dedent(_normalize_lf(orig_src))
    cand_dedent = textwrap.dedent(_normalize_lf(cand_src))
    try:
        orig_tree = ast.parse(orig_dedent)
    except SyntaxError as exc:
        return False, "syntax", f"original function parse error: {exc}"
    try:
        cand_tree = ast.parse(cand_dedent)
    except SyntaxError as exc:
        return False, "syntax", f"candidate syntax error: {exc}"

    if len(cand_tree.body) != 1 or not isinstance(cand_tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False, "syntax", "candidate must contain exactly one function definition"
    orig_fn = orig_tree.body[0]
    cand_fn = cand_tree.body[0]
    assert isinstance(orig_fn, (ast.FunctionDef, ast.AsyncFunctionDef))

    if cand_fn.name != expected_name:
        return False, "static_safety", f"function renamed: expected {expected_name!r}, got {cand_fn.name!r}"

    # Signature & annotation stability check.
    if len(orig_fn.args.args) != len(cand_fn.args.args):
        return False, "static_safety", "parameter count changed"
    if len(orig_fn.args.posonlyargs) != len(cand_fn.args.posonlyargs):
        return False, "static_safety", "positional-only parameter count changed"
    if [a.arg for a in orig_fn.args.kwonlyargs] != [a.arg for a in cand_fn.args.kwonlyargs]:
        return False, "static_safety", "keyword-only parameters changed"
    if bool(orig_fn.args.vararg) != bool(cand_fn.args.vararg) or bool(orig_fn.args.kwarg) != bool(cand_fn.args.kwarg):
        return False, "static_safety", "vararg/kwarg signature changed"
    orig_ret = ast.unparse(orig_fn.returns) if orig_fn.returns is not None else None
    cand_ret = ast.unparse(cand_fn.returns) if cand_fn.returns is not None else None
    if orig_ret is not None and cand_ret != orig_ret:
        return False, "static_safety", f"return type annotation changed: {orig_ret!r} -> {cand_ret!r}"
    for oa, ca in zip(orig_fn.args.args, cand_fn.args.args):
        oann = ast.unparse(oa.annotation) if oa.annotation is not None else None
        cann = ast.unparse(ca.annotation) if ca.annotation is not None else None
        if oann is not None and cann != oann:
            return False, "static_safety", f"parameter {oa.arg!r} annotation changed: {oann!r} -> {cann!r}"

    # Static trap & exit-70 checks.
    if len(_ANY_TRAP_CALL_RE.findall(cand_dedent)) > len(_ANY_TRAP_CALL_RE.findall(orig_dedent)):
        return False, "traps_static", "candidate introduces new trap call"
    if len(_EXIT_70_RE.findall(cand_dedent)) > len(_EXIT_70_RE.findall(orig_dedent)):
        return False, "traps_static", "candidate introduces new exit(70) / SystemExit(70)"

    of = _collect_py_safety_features(orig_tree)
    cf = _collect_py_safety_features(cand_tree)

    if cf["exit_calls"] > of["exit_calls"]:
        return False, "traps_static", "candidate introduces new exit/SystemExit call"
    if cf["bare_excepts"] > of["bare_excepts"]:
        return False, "static_safety", "candidate introduces bare except handler"
    if cf["swallow_excepts"] > of["swallow_excepts"]:
        return False, "static_safety", "candidate introduces exception-swallowing handler"

    for mod in sorted(_FORBIDDEN_NEW_IMPORTS):
        if cf["imports"][mod] > of["imports"][mod]:
            return False, "static_safety", f"candidate introduces forbidden/non-deterministic module reference: {mod!r}"

    for name in sorted(_FORBIDDEN_NEW_CALLS):
        if cf["calls"][name] > of["calls"][name]:
            return False, "static_safety", f"candidate introduces forbidden/side-effect call: {name!r}"

    return True, "", ""


def _brace_header(src: str) -> str:
    """The declaration in front of a body, without comments and spacing."""
    code = "".join(chunk if is_code else (" " if chunk.startswith("/") else chunk) for is_code, chunk in _code_segments(_normalize_lf(src)))
    return " ".join(re.split(r"\{|=>", code, maxsplit=1)[0].split())


def _check_brace_function_safety(orig_src: str, cand_src: str, lang: str) -> tuple[bool, str, str]:
    if _count_traps(cand_src, lang) > _count_traps(orig_src, lang):
        return False, "traps_static", "candidate introduces new trap call"
    if len(_ANY_TRAP_CALL_RE.findall(cand_src)) > len(_ANY_TRAP_CALL_RE.findall(orig_src)):
        return False, "traps_static", "candidate introduces new trap call"
    if len(_EXIT_70_RE.findall(cand_src)) > len(_EXIT_70_RE.findall(orig_src)):
        return False, "traps_static", "candidate introduces new exit(70)"
    # Check balanced braces across non-comment/string segments.
    depth = 0
    for is_code, chunk in _code_segments(_normalize_lf(cand_src)):
        if not is_code:
            continue
        for ch in chunk:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    return False, "syntax", "unbalanced closing brace in candidate"
    if depth != 0:
        return False, "syntax", "unbalanced braces in candidate"
    if _brace_header(orig_src) != _brace_header(cand_src):
        return False, "signature", "candidate changes the declaration in front of the body"
    return True, "", ""
