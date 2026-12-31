"""Test-gated Stage-2 deterministic polish pass and optional Layer-3 verified polish (``umig polish``).

Layer 2 (default, zero model calls, zero network):
Applies conservative, language-specific cleanup rewrites inside an isolated
staging copy and publishes changes **only** when every verification gate passes:
1. Target syntax check (``compile()`` for Python) and optional ``--build-cmd``.
2. Static trap non-regression check (cannot introduce new exit-70 trap calls).
3. Optional ``--test-cmd`` (must exit 0, never exit 70).
4. Optional ``--baseline-cmd`` vs ``--target-cmd`` differential match
   (exact exit code, stdout, and stderr; never exit 70).

Layer 3 (opt-in only via ``--provider`` != ``none`` and separate ``--out-polished``):
Per-function LLM polish gated by syntax/build, static safety & zero new exit-70
traps, comment preservation, diff-size guard, coverage guard (>= 2 distinct
inputs/paths), test suite, differential oracle (command and/or per-function
probes with deterministic edge-case fuzzing), and optional Z3 ``verify-functions``.
Failing functions are individually reverted to Layer 2. Accepted changes are
saved as a canonical unified diff (``polish.patch``) with SHA-256 manifest
(``polish.manifest.json``) for byte-identical model-free ``--replay``.

Never claims formal equivalence (``proof: False``) unless Z3 proves every
accepted function rewrite.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from compiler_pipeline.java_csharp.idiomatic import _code_segments
from compiler_pipeline.java_csharp.idiomatic import (
    apply_rewrites as apply_csharp_rewrites,
)
from compiler_pipeline.routes.egraph_polish import polish_expressions_detailed
from compiler_pipeline.routes.polish_functions import (
    _check_brace_function_safety,
    _check_comments_preserved,
    _check_diff_size,
    _check_python_function_safety,
    _count_traps,
    _extract_functions,
    _FunctionSpan,
    _splice_function,
)
from compiler_pipeline.routes.polish_patch import (
    MANIFEST_FILENAME,
    PATCH_FILENAME,
    REPORT_FILENAME,
    _normalize_lf,
    _sha256_bytes,
    apply_unified_patch,
    build_canonical_patch,
    build_polish_manifest,
    compute_dir_digest,
    replay_polish_patch,
)
from compiler_pipeline.routes.polish_probes import (
    TRAP_EXIT_CODE,
    _normalize_coverage_map,
    _resolve_coverage_count,
    _resolve_probe_cases,
    _run_python_differential_probes,
    _verify_function_z3,
    measure_python_coverage,
)
from universal_migrator.languages import ALL_SUFFIXES

# Used by other modules under this name.
_REEXPORTED = (apply_unified_patch,)


SCHEMA = "polish-report-v1"
LAYER3_SCHEMA = "polish-layer3-report-v1"


_EXT_BY_LANG: dict[str, tuple[str, ...]] = {
    lang: ALL_SUFFIXES[lang] for lang in ("python", "csharp", "java", "rust", "c", "cpp")
}


DEFAULT_STYLE_PROFILE: dict[str, Any] = {
    "naming_convention": "preserve",
    "max_line_length": 100,
    "indent_width": 4,
    "quote_style": "preserve",
    "preserve_comments": True,
    "preferred_idioms": [],
    "max_diff_lines": 40,
    "max_diff_ratio": 0.8,
    "min_coverage_inputs": 2,
}

_VALID_NAMING = frozenset({"snake_case", "camelCase", "PascalCase", "preserve"})
_VALID_QUOTES = frozenset({"single", "double", "preserve"})
_VALID_INDENTS = frozenset({2, 4, 8})
_ALLOWED_STYLE_KEYS = frozenset(DEFAULT_STYLE_PROFILE.keys())


# ---------------------------------------------------------------------------
# Layer 2 deterministic cleanup helpers (unchanged behavior)
# ---------------------------------------------------------------------------

def _polish_python_source(source: str) -> tuple[str, dict[str, int]]:
    """Apply conservative, AST-verified deterministic Python cleanups."""
    counts = {
        "redundant_pass": 0,
        "redundant_empty_str_concat": 0,
        "trailing_whitespace": 0,
        "redundant_blank_lines": 0,
    }
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, counts

    lines = source.splitlines(keepends=True)
    drop_lines: set[int] = set()

    # 1. Remove `pass` statements in multi-statement suite bodies (strictly AST-located).
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            suite = getattr(node, field, None)
            if isinstance(suite, list) and len(suite) > 1:
                kept = [st for st in suite if not isinstance(st, ast.Pass)]
                if kept:
                    for st in suite:
                        if isinstance(st, ast.Pass) and re.fullmatch(r"\s*pass\s*(#.*)?", lines[st.lineno - 1]):
                            drop_lines.add(st.lineno - 1)
                            counts["redundant_pass"] += 1

    if drop_lines:
        lines = [ln for idx, ln in enumerate(lines) if idx not in drop_lines]

    # 2. Strip trailing whitespace and collapse 4+ consecutive blank lines to 2.
    cleaned_lines: list[str] = []
    blank_run = 0
    for ln in lines:
        nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
        body = ln[:-len(nl)] if nl else ln
        stripped = body.rstrip(" \t")
        if stripped != body:
            counts["trailing_whitespace"] += 1
        if stripped == "":
            blank_run += 1
            if blank_run > 2:
                counts["redundant_blank_lines"] += 1
                continue
        else:
            blank_run = 0
        cleaned_lines.append(stripped + nl)
    updated = "".join(cleaned_lines)

    # 3. Fold constant empty-string concatenations like `"" + "abc"` or `"abc" + ""`.
    # Only touch expressions where ast.unparse keeps semantics 100% identical and parses cleanly.
    try:
        orig_ast = ast.parse(updated)
    except SyntaxError:
        return source, {k: 0 for k in counts}

    class _EmptyStrFolder(ast.NodeTransformer):
        def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
            self.generic_visit(node)
            if isinstance(node.op, ast.Add):
                if isinstance(node.left, ast.Constant) and node.left.value == "" and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
                    counts["redundant_empty_str_concat"] += 1
                    return node.right
                if isinstance(node.right, ast.Constant) and node.right.value == "" and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                    counts["redundant_empty_str_concat"] += 1
                    return node.left
            return node

    before_fold = counts["redundant_empty_str_concat"]
    folded = _EmptyStrFolder().visit(orig_ast)
    if counts["redundant_empty_str_concat"] > before_fold:
        ast.fix_missing_locations(folded)
        candidate = ast.unparse(folded) + ("\n" if updated.endswith("\n") else "")
        # Guard against unparse dropping comments only when no comments are present.
        if "#" not in updated:
            updated = candidate
        else:
            counts["redundant_empty_str_concat"] = before_fold

    # Final safety net: reject rewrite if syntax breaks.
    try:
        compile(updated, "<polish>", "exec")
    except SyntaxError:
        return source, {k: 0 for k in counts}
    return updated, counts


def _strip_redundant_semicolons(chunk: str) -> tuple[str, int]:
    """Collapse ``;;`` to ``;`` in non-comment, non-string code outside ``for (...)`` headers."""
    count = 0
    out: list[str] = []
    i = 0
    n = len(chunk)
    paren_depth = 0
    in_for_header = False
    while i < n:
        ch = chunk[i]
        if ch == "(":
            if paren_depth == 0:
                prefix = chunk[max(0, i - 16):i]
                in_for_header = bool(re.search(r"\bfor\s*$", prefix))
            paren_depth += 1
            out.append(ch)
            i += 1
            continue
        if ch == ")":
            paren_depth = max(0, paren_depth - 1)
            if paren_depth == 0:
                in_for_header = False
            out.append(ch)
            i += 1
            continue
        if ch == ";" and not in_for_header:
            j = i + 1
            while j < n and chunk[j] in (" ", "\t"):
                j += 1
            if j < n and chunk[j] == ";":
                count += 1
                out.append(";")
                i = j + 1
                while i < n and chunk[i] == ";":
                    count += 1
                    i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out), count


def _polish_brace_source(source: str, lang: str, *, include_bounded: bool = False) -> tuple[str, dict[str, int]]:
    """Apply conservative comment/string-preserving cleanups to brace languages."""
    counts: dict[str, int] = {
        "redundant_double_semicolon": 0,
        "trailing_whitespace": 0,
        "redundant_blank_lines": 0,
    }
    text = source
    if lang == "csharp":
        text, cs_counts = apply_csharp_rewrites(text, include_bounded=include_bounded)
        for k, v in cs_counts.items():
            counts[k] = v

    rebuilt: list[str] = []
    for is_code, chunk in _code_segments(text):
        if is_code:
            chunk, n = _strip_redundant_semicolons(chunk)
            counts["redundant_double_semicolon"] += n
        rebuilt.append(chunk)
    text = "".join(rebuilt)

    lines = text.splitlines(keepends=True)
    cleaned: list[str] = []
    blank_run = 0
    for ln in lines:
        nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
        body = ln[:-len(nl)] if nl else ln
        stripped = body.rstrip(" \t")
        if stripped != body:
            counts["trailing_whitespace"] += 1
        if stripped == "":
            blank_run += 1
            if blank_run > 2:
                counts["redundant_blank_lines"] += 1
                continue
        else:
            blank_run = 0
        cleaned.append(stripped + nl)
    return "".join(cleaned), counts


def _infer_lang(project_dir: Path) -> str | None:
    report_path = project_dir / "report.json"
    if report_path.is_file():
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            tgt = str(data.get("target_language") or "").lower()
            if tgt in _EXT_BY_LANG:
                return tgt
        except (OSError, ValueError):
            pass
    for lang, exts in _EXT_BY_LANG.items():
        if any(p.is_file() for ext in exts for p in project_dir.rglob(f"*{ext}")):
            return lang
    return None


def _run_cmd(cmd: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess[bytes]:
    argv = shlex.split(cmd, posix=(sys.platform != "win32"))
    if sys.platform == "win32":
        argv = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            for tok in argv
        ]
    return subprocess.run(argv, cwd=cwd, capture_output=True, timeout=timeout, check=False)


def _ignore_runtime_file(rel: Path, lang: str) -> bool:
    name = rel.name.lower()
    if lang == "python" and name in ("java_rt.py", "js_rt.py"):
        return True
    if lang == "java" and name == "csruntime.java":
        return True
    if lang == "csharp" and name == "jrt.cs":
        return True
    if lang in ("c", "cpp") and name in ("umig_rust_rt.h", "umig_rust_rt.hpp"):
        return True
    return False


def _load_ruler_report(ruler_rules: Path | str | dict[str, Any] | None) -> dict[str, Any] | None:
    if ruler_rules is None:
        return None
    if isinstance(ruler_rules, dict):
        return ruler_rules
    path = Path(ruler_rules).resolve()
    if not path.is_file():
        raise ValueError(f"ruler rules report does not exist: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"ruler rules report must be a JSON object: {path}")
    return data


# ---------------------------------------------------------------------------
# Ticket 5.4: User style profile (umig-style.toml)
# ---------------------------------------------------------------------------

def validate_style_profile(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a style profile dict strictly."""
    if not isinstance(raw, dict):
        raise ValueError("style profile must be a TOML table/object")
    unknown = sorted(set(raw.keys()) - _ALLOWED_STYLE_KEYS)
    if unknown:
        raise ValueError(f"unknown style profile key(s): {', '.join(unknown)}")
    profile = dict(DEFAULT_STYLE_PROFILE)
    profile["preferred_idioms"] = []

    if "naming_convention" in raw:
        val = raw["naming_convention"]
        if not isinstance(val, str) or val not in _VALID_NAMING:
            raise ValueError(
                f"invalid naming_convention {val!r}; expected one of {sorted(_VALID_NAMING)}"
            )
        profile["naming_convention"] = val

    if "max_line_length" in raw:
        val = raw["max_line_length"]
        if isinstance(val, bool) or not isinstance(val, int) or not (40 <= val <= 400):
            raise ValueError(f"invalid max_line_length {val!r}; expected int in [40, 400]")
        profile["max_line_length"] = val

    if "indent_width" in raw:
        val = raw["indent_width"]
        if isinstance(val, bool) or not isinstance(val, int) or val not in _VALID_INDENTS:
            raise ValueError(
                f"invalid indent_width {val!r}; expected one of {sorted(_VALID_INDENTS)}"
            )
        profile["indent_width"] = val

    if "quote_style" in raw:
        val = raw["quote_style"]
        if not isinstance(val, str) or val not in _VALID_QUOTES:
            raise ValueError(
                f"invalid quote_style {val!r}; expected one of {sorted(_VALID_QUOTES)}"
            )
        profile["quote_style"] = val

    if "preserve_comments" in raw:
        val = raw["preserve_comments"]
        if not isinstance(val, bool):
            raise ValueError(f"invalid preserve_comments {val!r}; expected bool")
        profile["preserve_comments"] = val

    if "preferred_idioms" in raw:
        val = raw["preferred_idioms"]
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            raise ValueError("invalid preferred_idioms; expected list of non-empty strings")
        profile["preferred_idioms"] = [x.strip() for x in val]

    if "max_diff_lines" in raw:
        val = raw["max_diff_lines"]
        if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 500):
            raise ValueError(f"invalid max_diff_lines {val!r}; expected int in [1, 500]")
        profile["max_diff_lines"] = val

    if "max_diff_ratio" in raw:
        val = raw["max_diff_ratio"]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not (0.0 < float(val) <= 1.0):
            raise ValueError(f"invalid max_diff_ratio {val!r}; expected float in (0.0, 1.0]")
        profile["max_diff_ratio"] = float(val)

    if "min_coverage_inputs" in raw:
        val = raw["min_coverage_inputs"]
        if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 1000):
            raise ValueError(f"invalid min_coverage_inputs {val!r}; expected int in [1, 1000]")
        profile["min_coverage_inputs"] = val

    return profile


def load_style_profile(style_path: Path | None) -> dict[str, Any]:
    """Load and strictly validate ``umig-style.toml`` via stdlib ``tomllib``."""
    if style_path is None:
        return validate_style_profile({})
    path = Path(style_path).resolve()
    if not path.is_file():
        raise ValueError(f"style profile does not exist: {path}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"failed to parse style profile {path}: {exc}") from exc
    return validate_style_profile(raw)


# ---------------------------------------------------------------------------
# Per-function differential probe runner & deterministic edge-case fuzzing
# ---------------------------------------------------------------------------


def polish_layer3_directory(
    project_dir: Path,
    *,
    out_polished: Path,
    provider: str | Any = "none",
    lang: str | None = None,
    style_path: Path | None = None,
    style_profile: dict[str, Any] | None = None,
    assume_yes: bool = False,
    confirm_input_fn: Callable[[str], str] | None = None,
    confirm_is_tty: bool | None = None,
    build_cmd: str | None = None,
    test_cmd: str | None = None,
    baseline_cmd: str | None = None,
    target_cmd: str | None = None,
    coverage_map: dict[str, Any] | None = None,
    probe_cases: dict[str, list[tuple[Any, ...]]] | None = None,
    auto_fuzz: bool = True,
    verify_functions: bool = False,
    max_diff_lines: int | None = None,
    max_diff_ratio: float | None = None,
    min_coverage_inputs: int | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """Run opt-in, per-function 5-layer verified Layer-3 polish into a separate directory."""
    root = Path(project_dir).resolve()
    dest = Path(out_polished).resolve()
    if not root.is_dir():
        raise ValueError(f"project directory does not exist: {root}")
    if dest == root:
        raise ValueError("--out-polished must be a separate directory from Layer-2 input")
    if dest.exists():
        raise ValueError(f"output directory already exists: {dest}")
    if bool(baseline_cmd) != bool(target_cmd):
        raise ValueError("provide both --baseline-cmd and --target-cmd together")

    resolved_lang = (lang or _infer_lang(root) or "").lower()
    if resolved_lang not in _EXT_BY_LANG:
        raise ValueError(f"cannot determine supported language for {root}; pass --lang")

    # Ticket 5.4: load & validate style profile.
    if style_profile is not None:
        style = validate_style_profile(style_profile)
    else:
        default_style = root / "umig-style.toml"
        style = load_style_profile(style_path if style_path is not None else (default_style if default_style.is_file() else None))

    if max_diff_lines is not None:
        style["max_diff_lines"] = validate_style_profile({"max_diff_lines": max_diff_lines})["max_diff_lines"]
    if max_diff_ratio is not None:
        style["max_diff_ratio"] = validate_style_profile({"max_diff_ratio": max_diff_ratio})["max_diff_ratio"]
    if min_coverage_inputs is not None:
        style["min_coverage_inputs"] = validate_style_profile({"min_coverage_inputs": min_coverage_inputs})["min_coverage_inputs"]

    # Ticket 5.1: lazily import polish_providers ONLY when Layer-3 runs.
    from compiler_pipeline.routes import polish_providers

    if isinstance(provider, str):
        prov_obj = polish_providers.resolve_provider(provider, timeout=timeout)
    else:
        prov_obj = provider

    exts = _EXT_BY_LANG[resolved_lang]
    target_files: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in exts:
            continue
        rel = path.relative_to(root)
        if _ignore_runtime_file(rel, resolved_lang):
            continue
        target_files.append(rel.as_posix())

    # Mandatory confirmation gate BEFORE sending any file to a non-local provider!
    if getattr(prov_obj, "requires_confirmation", False):
        polish_providers.confirm_external_send(
            prov_obj,
            target_files,
            assume_yes=assume_yes,
            input_fn=confirm_input_fn,
            is_tty=confirm_is_tty,
        )

    cov_map = _normalize_coverage_map(coverage_map)
    if not cov_map and test_cmd and resolved_lang == "python":
        cov_map = measure_python_coverage(root, test_cmd, timeout=timeout)

    base_sha256, base_file_hashes = compute_dir_digest(root)
    orig_sources: dict[str, str] = {}
    original_bytes: dict[str, bytes] = {}
    final_sources: dict[str, str] = {}
    audit: list[dict[str, Any]] = []
    changed_files: list[str] = []
    model_calls = 0

    base_oracle_proc: subprocess.CompletedProcess[bytes] | None = None
    if baseline_cmd and target_cmd:
        base_oracle_proc = _run_cmd(baseline_cmd, root, timeout)

    with TemporaryDirectory(prefix="umig-polish-l3-") as tmp:
        stage = Path(tmp) / "stage"
        shutil.copytree(root, stage)

        for rel_posix in target_files:
            file_path = stage / rel_posix
            original_bytes[rel_posix] = file_path.read_bytes()
            original_src = _normalize_lf(original_bytes[rel_posix].decode("utf-8"))
            orig_sources[rel_posix] = original_src
            spans = _extract_functions(original_src, resolved_lang)
            if not spans:
                final_sources[rel_posix] = original_src
                continue

            accepted_replacements: list[tuple[_FunctionSpan, str]] = []
            for span in spans:
                fn_probes = _resolve_probe_cases(rel_posix, span, probe_cases)
                cov_count = _resolve_coverage_count(rel_posix, span, cov_map, fn_probes)
                if cov_count < style["min_coverage_inputs"]:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "coverage_guard",
                        "reason": (
                            f"function exercised by {cov_count} distinct input(s)/path(s), "
                            f"minimum required is {style['min_coverage_inputs']}"
                        ),
                        "coverage_inputs": cov_count,
                        "proof": False,
                    })
                    continue

                req = polish_providers.PolishRequest(
                    file_path=rel_posix,
                    function_name=span.qualname,
                    language=resolved_lang,
                    source=span.source,
                    style_profile=dict(style),
                    constraints={
                        "preserve_comments": style["preserve_comments"],
                        "max_diff_lines": style["max_diff_lines"],
                        "max_diff_ratio": style["max_diff_ratio"],
                        "no_new_traps": True,
                        "no_exit_70": True,
                    },
                )
                model_calls += 1
                try:
                    resp = prov_obj.polish_function(req)
                except Exception as exc:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "provider_error",
                        "reason": str(exc),
                        "proof": False,
                    })
                    continue

                cand_fn_src = _normalize_lf(resp.rewritten_source).rstrip("\n")
                if cand_fn_src.strip() == _normalize_lf(span.source).strip():
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "unchanged",
                        "gate": "none",
                        "reason": "provider returned unchanged function",
                        "proof": False,
                    })
                    continue

                # Gate A: Diff-size guard
                diff_ok, diff_reason, diff_meta = _check_diff_size(
                    span.source,
                    cand_fn_src,
                    max_diff_lines=style["max_diff_lines"],
                    max_diff_ratio=style["max_diff_ratio"],
                )
                if not diff_ok:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "diff_size",
                        "reason": diff_reason,
                        **diff_meta,
                        "proof": False,
                    })
                    continue

                # Gate B: Comment preservation guard
                if style["preserve_comments"]:
                    cmt_ok, cmt_reason = _check_comments_preserved(span.source, cand_fn_src, resolved_lang)
                    if not cmt_ok:
                        audit.append({
                            "file": rel_posix,
                            "function": span.qualname,
                            "status": "reverted",
                            "gate": "comment_preservation",
                            "reason": cmt_reason,
                            "proof": False,
                        })
                        continue

                # Gate C: Syntax, signature stability, traps & static safety
                if resolved_lang == "python":
                    safe_ok, safe_gate, safe_reason = _check_python_function_safety(
                        span.source, cand_fn_src, expected_name=span.name
                    )
                else:
                    safe_ok, safe_gate, safe_reason = _check_brace_function_safety(
                        span.source, cand_fn_src, resolved_lang
                    )
                if not safe_ok:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": safe_gate,
                        "reason": safe_reason,
                        "proof": False,
                    })
                    continue

                # Splice ONLY this candidate function into a clean copy of the original file.
                try:
                    cand_file_src = _splice_function(original_src, span, cand_fn_src)
                except ValueError as exc:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "syntax",
                        "reason": str(exc),
                        "proof": False,
                    })
                    continue

                if resolved_lang == "python":
                    try:
                        compile(cand_file_src, rel_posix, "exec")
                    except SyntaxError as exc:
                        audit.append({
                            "file": rel_posix,
                            "function": span.qualname,
                            "status": "reverted",
                            "gate": "syntax",
                            "reason": str(exc),
                            "proof": False,
                        })
                        continue

                # Gate D: Traps non-regression at file level
                if _count_traps(cand_file_src, resolved_lang) > _count_traps(original_src, resolved_lang):
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "traps_static",
                        "reason": "file trap count increased",
                        "proof": False,
                    })
                    continue

                # Write candidate temporarily into staging dir for build/test/oracle checks.
                file_path.write_text(cand_file_src, encoding="utf-8", newline="\n")
                try:
                    if build_cmd:
                        bproc = _run_cmd(build_cmd, stage, timeout)
                        if bproc.returncode != 0:
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": "build",
                                "reason": f"build exited {bproc.returncode}: {(bproc.stderr or bproc.stdout).decode('utf-8', 'replace')[:200]}",
                                "proof": False,
                            })
                            continue

                    if test_cmd:
                        tproc = _run_cmd(test_cmd, stage, timeout)
                        if tproc.returncode != 0:
                            gate_name = "traps_static" if tproc.returncode == TRAP_EXIT_CODE else "test"
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": gate_name,
                                "reason": f"test exited {tproc.returncode}: {(tproc.stderr or tproc.stdout).decode('utf-8', 'replace')[:200]}",
                                "trapped": tproc.returncode == TRAP_EXIT_CODE,
                                "proof": False,
                            })
                            continue

                    if base_oracle_proc is not None and target_cmd:
                        cproc = _run_cmd(target_cmd, stage, timeout)
                        if cproc.returncode == TRAP_EXIT_CODE:
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": "traps_static",
                                "reason": "differential target trapped with exit 70",
                                "trapped": True,
                                "proof": False,
                            })
                            continue
                        if (
                            cproc.returncode != base_oracle_proc.returncode
                            or cproc.stdout != base_oracle_proc.stdout
                            or cproc.stderr != base_oracle_proc.stderr
                        ):
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": "differential",
                                "reason": (
                                    f"oracle mismatch (exit {base_oracle_proc.returncode} vs {cproc.returncode})"
                                ),
                                "proof": False,
                            })
                            continue

                    # Gate E: Per-function differential probe + deterministic edge-case fuzz
                    probes_checked = 0
                    if resolved_lang == "python" and fn_probes:
                        p_ok, p_gate, p_reason, probes_checked = _run_python_differential_probes(
                            original_src,
                            cand_file_src,
                            span.qualname,
                            fn_probes,
                            timeout=timeout,
                            auto_fuzz=auto_fuzz,
                            import_dirs=(file_path.parent, stage),
                        )
                        if not p_ok:
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": p_gate,
                                "reason": p_reason,
                                "proof": False,
                            })
                            continue

                    # Gate F: Optional Z3 formal equivalence check
                    z3_status = "not_requested"
                    z3_reason = ""
                    if verify_functions:
                        z3_status, z3_reason = _verify_function_z3(
                            original_src, cand_file_src, resolved_lang, span.name
                        )
                        if z3_status == "failed":
                            audit.append({
                                "file": rel_posix,
                                "function": span.qualname,
                                "status": "reverted",
                                "gate": "z3_verify",
                                "reason": z3_reason,
                                "z3_status": z3_status,
                                "proof": False,
                            })
                            continue

                    accepted_replacements.append((span, cand_fn_src))
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "accepted",
                        "gate": "all_passed",
                        "reason": resp.rationale or "all verification gates passed",
                        "coverage_inputs": cov_count,
                        "probes_checked": probes_checked,
                        "z3_status": z3_status,
                        "z3_detail": z3_reason,
                        **diff_meta,
                        "proof": False,  # a model wrote it: z3_status records what the solver found
                    })
                except subprocess.TimeoutExpired as exc:
                    audit.append({
                        "file": rel_posix,
                        "function": span.qualname,
                        "status": "reverted",
                        "gate": "timeout",
                        "reason": f"a check did not finish within {exc.timeout}s",
                        "proof": False,
                    })
                finally:
                    # Restore clean original file before testing the next sibling function.
                    file_path.write_bytes(original_bytes[rel_posix])

            # Apply all accepted sibling rewrites from bottom to top so line indices never shift.
            if accepted_replacements:
                combined = original_src
                for span, new_fn in sorted(accepted_replacements, key=lambda pair: pair[0].start_line, reverse=True):
                    combined = _splice_function(combined, span, new_fn)
                file_path.write_text(combined, encoding="utf-8", newline="\n")
                final_sources[rel_posix] = combined
                if combined != original_src:
                    changed_files.append(rel_posix)
            else:
                final_sources[rel_posix] = original_src

        # Combined post-merge re-verification across all accepted siblings.
        combined_ok = True
        combined_gate = ""

        def checked(cmd: Any) -> subprocess.CompletedProcess[bytes]:
            try:
                return _run_cmd(cmd, stage, timeout)
            except subprocess.TimeoutExpired:
                return subprocess.CompletedProcess(cmd, -1, b"", b"timed out")

        if changed_files:
            if resolved_lang == "python":
                for rel_posix in changed_files:
                    try:
                        compile(final_sources[rel_posix], rel_posix, "exec")
                    except SyntaxError as exc:
                        combined_ok = False
                        combined_gate = f"syntax:{exc}"
                        break
            if combined_ok and build_cmd:
                bproc = checked(build_cmd)
                if bproc.returncode != 0:
                    combined_ok = False
                    combined_gate = f"build:{bproc.returncode}"
            if combined_ok and test_cmd:
                tproc = checked(test_cmd)
                if tproc.returncode != 0:
                    combined_ok = False
                    combined_gate = f"test:{tproc.returncode}"
            if combined_ok and base_oracle_proc is not None and target_cmd:
                cproc = checked(target_cmd)
                if (
                    cproc.returncode == TRAP_EXIT_CODE
                    or cproc.returncode != base_oracle_proc.returncode
                    or cproc.stdout != base_oracle_proc.stdout
                    or cproc.stderr != base_oracle_proc.stderr
                ):
                    combined_ok = False
                    combined_gate = f"differential:{cproc.returncode}"

            if not combined_ok:
                # Revert entire batch safely rather than leaking an unverified combined file.
                for rel_posix in changed_files:
                    (stage / rel_posix).write_bytes(original_bytes[rel_posix])
                    final_sources[rel_posix] = orig_sources[rel_posix]
                for entry in audit:
                    if entry["status"] == "accepted":
                        entry["status"] = "reverted"
                        entry["gate"] = "combined_reverify"
                        entry["reason"] = f"combined verification failed ({combined_gate})"
                        entry["proof"] = False
                changed_files = []

        # Write canonical patch & manifest (Ticket 5.3).
        patch_text = build_canonical_patch(orig_sources, final_sources)
        patch_bytes = patch_text.encode("utf-8")
        patch_sha256 = _sha256_bytes(patch_bytes)

        output_sha256, output_file_hashes = compute_dir_digest(stage)
        accepted_entries = [e for e in audit if e["status"] == "accepted"]

        manifest = build_polish_manifest(
            language=resolved_lang,
            provider=prov_obj.spec,
            style_profile=style,
            base_sha256=base_sha256,
            base_files=base_file_hashes,
            patch_sha256=patch_sha256,
            output_sha256=output_sha256,
            output_files=output_file_hashes,
            changed_files=changed_files,
            proof=False,
        )

        (stage / PATCH_FILENAME).write_bytes(patch_bytes)
        (stage / MANIFEST_FILENAME).write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        shutil.copytree(stage, dest)

    accepted_count = len(accepted_entries)
    reverted_count = sum(1 for e in audit if e["status"] == "reverted")
    report = {
        "schema": LAYER3_SCHEMA,
        "status": "polished" if accepted_count > 0 else "reverted",
        "proof": False,
        "language": resolved_lang,
        "provider": prov_obj.spec,
        "model_calls": model_calls,
        "style_profile": style,
        "output": str(dest),
        "patch_path": str(dest / PATCH_FILENAME),
        "manifest_path": str(dest / MANIFEST_FILENAME),
        "base_sha256": base_sha256,
        "patch_sha256": patch_sha256,
        "output_sha256": output_sha256,
        "files_changed": sorted(changed_files),
        "accepted_count": accepted_count,
        "reverted_count": reverted_count,
        "functions": audit,
    }
    (dest / REPORT_FILENAME).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return report


# ---------------------------------------------------------------------------
# Layer-2 entry point (100% backwards-compatible)
# ---------------------------------------------------------------------------

def polish_directory(
    project_dir: Path,
    *,
    lang: str | None = None,
    include_bounded: bool = False,
    egraph: bool = False,
    ruler_rules: Path | str | dict[str, Any] | None = None,
    require_smt: bool = False,
    build_cmd: str | None = None,
    test_cmd: str | None = None,
    baseline_cmd: str | None = None,
    target_cmd: str | None = None,
    check_traps: bool = True,
    in_place: bool = False,
    out_dir: Path | None = None,
    dry_run: bool = False,
    timeout: int = 60,
) -> dict[str, Any]:
    """Run deterministic Stage-2 polish inside a staging copy and publish only if all gates pass."""
    root = Path(project_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"project directory does not exist: {root}")
    if bool(baseline_cmd) != bool(target_cmd):
        raise ValueError("provide both --baseline-cmd and --target-cmd together")
    resolved_lang = (lang or _infer_lang(root) or "").lower()
    if resolved_lang not in _EXT_BY_LANG:
        raise ValueError(f"cannot determine supported language for {root}; pass --lang")

    loaded_ruler = _load_ruler_report(ruler_rules) if (egraph or ruler_rules is not None) else None
    exts = _EXT_BY_LANG[resolved_lang]
    totals: dict[str, int] = {}
    changed_files: list[str] = []
    trap_before = 0
    trap_after = 0
    gates: dict[str, dict[str, Any]] = {}
    egraph_summary: dict[str, Any] = {
        "enabled": bool(egraph),
        "smt_available": False,
        "smt_proved": 0,
        "fallback_proved": 0,
        "rejected": 0,
        "ruler_rules_loaded": 0,
        "rewrites": 0,
    }

    with TemporaryDirectory(prefix="umig-polish-") as tmp:
        stage = Path(tmp) / "stage"
        shutil.copytree(root, stage)

        for path in sorted(stage.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in exts:
                continue
            rel = path.relative_to(stage)
            if _ignore_runtime_file(rel, resolved_lang):
                continue
            original = path.read_text(encoding="utf-8")
            trap_before += _count_traps(original, resolved_lang)
            if resolved_lang == "python":
                updated, counts = _polish_python_source(original)
            else:
                updated, counts = _polish_brace_source(original, resolved_lang, include_bounded=include_bounded)
            if egraph:
                updated, eg_counts, eg_meta = polish_expressions_detailed(
                    updated,
                    resolved_lang,
                    ruler_report=loaded_ruler,
                    require_smt=require_smt,
                )
                for k, v in eg_counts.items():
                    if v:
                        counts[k] = counts.get(k, 0) + v
                egraph_summary["smt_available"] = bool(eg_meta.get("smt_available"))
                egraph_summary["smt_proved"] += int(eg_meta.get("smt_proved", 0))
                egraph_summary["fallback_proved"] += int(eg_meta.get("fallback_proved", 0))
                egraph_summary["rejected"] += int(eg_meta.get("rejected", 0))
                egraph_summary["ruler_rules_loaded"] = int(eg_meta.get("ruler_rules_loaded", 0))
                egraph_summary["rewrites"] += sum(eg_counts.values())
            trap_after += _count_traps(updated, resolved_lang)
            if updated != original:
                path.write_text(updated, encoding="utf-8")
                changed_files.append(rel.as_posix())
                for k, v in counts.items():
                    if v:
                        totals[k] = totals.get(k, 0) + v

        # Gate 1: syntax check (Python always) + optional build_cmd.
        syntax_ok = True
        syntax_err = ""
        if resolved_lang == "python":
            for rel_str in changed_files:
                try:
                    compile((stage / rel_str).read_text(encoding="utf-8"), rel_str, "exec")
                except SyntaxError as exc:
                    syntax_ok = False
                    syntax_err = f"{rel_str}: {exc}"
                    break
        gates["syntax"] = {"passed": syntax_ok, "detail": syntax_err}

        if build_cmd and syntax_ok:
            proc = _run_cmd(build_cmd, stage, timeout)
            gates["build"] = {
                "passed": proc.returncode == 0,
                "exit_code": proc.returncode,
                "detail": (proc.stderr or proc.stdout).decode("utf-8", "replace")[:400],
            }

        # Gate 2: static trap non-regression.
        if check_traps:
            gates["traps_static"] = {
                "passed": trap_after <= trap_before,
                "before": trap_before,
                "after": trap_after,
            }

        all_ok = all(g["passed"] for g in gates.values())

        # Gate 3: optional test command (must exit 0 and never exit 70).
        if test_cmd and all_ok:
            proc = _run_cmd(test_cmd, stage, timeout)
            gates["test"] = {
                "passed": proc.returncode == 0,
                "exit_code": proc.returncode,
                "trapped": proc.returncode == TRAP_EXIT_CODE,
                "detail": (proc.stderr or proc.stdout).decode("utf-8", "replace")[:400],
            }
            all_ok = all_ok and gates["test"]["passed"]

        # Gate 4: optional baseline vs target differential gate (must match exactly and never exit 70).
        if baseline_cmd and target_cmd and all_ok:
            base = _run_cmd(baseline_cmd, root, timeout)
            cand = _run_cmd(target_cmd, stage, timeout)
            matched = (
                cand.returncode != TRAP_EXIT_CODE
                and cand.returncode == base.returncode
                and cand.stdout == base.stdout
                and cand.stderr == base.stderr
            )
            gates["differential"] = {
                "passed": matched,
                "baseline_exit": base.returncode,
                "candidate_exit": cand.returncode,
                "trapped": cand.returncode == TRAP_EXIT_CODE,
            }
            all_ok = all_ok and matched

        published = False
        if all_ok and not dry_run:
            if out_dir is not None:
                dest = Path(out_dir).resolve()
                if dest.exists():
                    raise ValueError(f"output directory already exists: {dest}")
                shutil.copytree(stage, dest)
                published = True
            elif in_place:
                for rel_str in changed_files:
                    shutil.copyfile(stage / rel_str, root / rel_str)
                published = True

    report: dict[str, Any] = {
        "schema": SCHEMA,
        "status": "polished" if all_ok else "reverted",
        "proof": False,
        "gate": "test-gated",
        "language": resolved_lang,
        "dry_run": dry_run,
        "published": published,
        "files_changed": changed_files,
        "rewrites": totals,
        "total_rewrites": sum(totals.values()),
        "gates": gates,
    }
    if egraph:
        report["egraph"] = egraph_summary
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="umig polish",
        description="Test-gated Stage-2 deterministic polish pass and optional Layer-3 verified polish.",
    )
    parser.add_argument("project_dir", type=Path, help="Migrated output directory")
    parser.add_argument("--lang", choices=sorted(_EXT_BY_LANG), help="Target language (inferred from report.json if omitted)")
    parser.add_argument("--include-bounded", action="store_true", help="Enable bounded literal-only C# rewrites")
    parser.add_argument("--egraph", action="store_true", help="Enable Z3-validated e-graph expression simplification pass")
    parser.add_argument("--ruler-rules", type=Path, help="Optional Ruler-synthesized JSON rules report for --egraph")
    parser.add_argument("--require-smt", action="store_true", help="Fail closed on e-graph rewrites if Z3 SMT solver is unavailable")
    parser.add_argument("--build-cmd", help="Optional build command executed inside the staging copy")
    parser.add_argument("--test-cmd", help="Optional test command executed inside the staging copy (must exit 0)")
    parser.add_argument("--baseline-cmd", help="Reference command run in original directory for differential gating")
    parser.add_argument("--target-cmd", help="Candidate command run in staging copy for differential gating")
    parser.add_argument("--no-trap-check", action="store_true", help="Disable static exit-70 trap non-regression gate")
    parser.add_argument("--in-place", action="store_true", help="Write polished files back only after all gates pass (Layer 2 only)")
    parser.add_argument("-o", "--output", type=Path, help="Write polished staging copy to a new output directory")
    parser.add_argument("--dry-run", action="store_true", help="Report planned rewrites and gate outcomes without writing")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    parser.add_argument("--timeout", type=int, default=60)
    # Layer-3 optional flags (off by default: --provider none)
    parser.add_argument("--provider", default="none", help="Opt-in Layer-3 provider (none, cmd:..., ollama:<model>, env:openai, env:anthropic)")
    parser.add_argument("--out-polished", type=Path, help="Separate output directory for Layer-3 polish or --replay")
    parser.add_argument("--replay", type=Path, help="Deterministically replay a saved polish.patch with zero model calls")
    parser.add_argument("--manifest", type=Path, help="Optional polish.manifest.json path for --replay")
    parser.add_argument("--style", type=Path, help="Optional umig-style.toml profile for Layer-3 polish")
    parser.add_argument("--yes", action="store_true", help="Confirm external send to a non-local provider for scripted use")
    parser.add_argument("--verify-functions", action="store_true", help="Run Z3 verify-functions check during Layer-3 polish")
    parser.add_argument("--max-diff-lines", type=int, help="Override style profile max_diff_lines")
    parser.add_argument("--max-diff-ratio", type=float, help="Override style profile max_diff_ratio")
    parser.add_argument("--min-coverage-inputs", type=int, help="Override style profile min_coverage_inputs")
    parser.add_argument("--coverage-map", type=Path, help="Optional JSON mapping function names to distinct coverage input counts")
    parser.add_argument("--probe-cases", type=Path, help="Optional JSON mapping function names to lists of probe arg lists")
    parser.add_argument("--trusted", action="store_true", help="Required with --build-cmd, --test-cmd, --baseline-cmd, --target-cmd and --provider, which run the project's code")
    args = parser.parse_args(argv)

    layer3 = (args.provider or "none").strip().lower() != "none"
    runs_code = layer3 or any((args.build_cmd, args.test_cmd, args.baseline_cmd, args.target_cmd))
    if args.replay is None and runs_code and not args.trusted:
        sys.stderr.write("polish rejected: these options run the project's code on this computer; add --trusted if you trust it\n")
        return 2
    try:
        if args.replay is not None:
            dest = args.output or args.out_polished
            if dest is None:
                raise ValueError("--replay requires --out / -o or --out-polished")
            rep = replay_polish_patch(
                args.project_dir,
                args.replay,
                out_dir=dest,
                manifest_path=args.manifest,
            )
            if args.json:
                print(json.dumps(rep, indent=2, sort_keys=True))
            else:
                print(
                    f"polish replay {rep['status']}: {len(rep['files_changed'])} file(s) "
                    f"(model_calls=0, manifest_verified={rep['manifest_verified']})"
                )
            return 0

        if layer3:
            out_dir = args.out_polished or args.output
            if out_dir is None:
                raise ValueError("Layer-3 polish requires --out-polished <dir> separate from Layer-2 input")
            cov_data = None
            if args.coverage_map is not None:
                cov_data = json.loads(args.coverage_map.read_text(encoding="utf-8"))
            probe_data = None
            if args.probe_cases is not None:
                probe_data = json.loads(args.probe_cases.read_text(encoding="utf-8"))
            rep = polish_layer3_directory(
                args.project_dir,
                out_polished=out_dir,
                provider=args.provider,
                lang=args.lang,
                style_path=args.style,
                assume_yes=args.yes,
                build_cmd=args.build_cmd,
                test_cmd=args.test_cmd,
                baseline_cmd=args.baseline_cmd,
                target_cmd=args.target_cmd,
                coverage_map=cov_data,
                probe_cases=probe_data,
                verify_functions=args.verify_functions,
                max_diff_lines=args.max_diff_lines,
                max_diff_ratio=args.max_diff_ratio,
                min_coverage_inputs=args.min_coverage_inputs,
                timeout=args.timeout,
            )
            if args.json:
                print(json.dumps(rep, indent=2, sort_keys=True))
            else:
                print(
                    f"polish layer3 {rep['status']}: {rep['accepted_count']} accepted, "
                    f"{rep['reverted_count']} reverted across {len(rep['files_changed'])} file(s) "
                    f"(provider={rep['provider']}, proof={rep['proof']})"
                )
            return 0 if (rep["status"] == "polished" or rep["reverted_count"] == 0) else 2

        rep = polish_directory(
            args.project_dir,
            lang=args.lang,
            include_bounded=args.include_bounded,
            egraph=bool(args.egraph or args.ruler_rules is not None),
            ruler_rules=args.ruler_rules,
            require_smt=args.require_smt,
            build_cmd=args.build_cmd,
            test_cmd=args.test_cmd,
            baseline_cmd=args.baseline_cmd,
            target_cmd=args.target_cmd,
            check_traps=not args.no_trap_check,
            in_place=args.in_place,
            out_dir=args.output,
            dry_run=args.dry_run,
            timeout=args.timeout,
        )
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"polish rejected: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(
            f"polish {rep['status']}: {rep['total_rewrites']} rewrites across "
            f"{len(rep['files_changed'])} file(s) ({rep['language']}, published={rep['published']})"
        )
    return 0 if rep["status"] == "polished" else 2


if __name__ == "__main__":
    raise SystemExit(main())
