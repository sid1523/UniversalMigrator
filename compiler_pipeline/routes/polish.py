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
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import difflib
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import tokenize
import tomllib
from typing import Any

from compiler_pipeline.java_csharp.idiomatic import (
    _code_segments,
    apply_rewrites as apply_csharp_rewrites,
)
from compiler_pipeline.routes.egraph_polish import polish_expressions_detailed
from universal_migrator.languages import ALL_SUFFIXES

TRAP_EXIT_CODE = 70
SCHEMA = "polish-report-v1"
LAYER3_SCHEMA = "polish-layer3-report-v1"
MANIFEST_SCHEMA = "polish-manifest-v1"
REPLAY_SCHEMA = "polish-replay-report-v1"

PATCH_FILENAME = "polish.patch"
MANIFEST_FILENAME = "polish.manifest.json"
REPORT_FILENAME = "polish-report.json"
_IGNORED_DIGEST_FILES = frozenset({PATCH_FILENAME, MANIFEST_FILENAME, REPORT_FILENAME})
_IGNORED_DIGEST_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache"})

_EXT_BY_LANG: dict[str, tuple[str, ...]] = {
    lang: ALL_SUFFIXES[lang] for lang in ("python", "csharp", "java", "rust", "c", "cpp")
}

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


def _count_traps(text: str, lang: str) -> int:
    pat = _TRAP_PATTERNS.get(lang)
    return len(pat.findall(text)) if pat else 0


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
# Ticket 5.3: Canonical patch generation, pure-Python replay & SHA-256 manifest
# ---------------------------------------------------------------------------

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _iter_project_files(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in _IGNORED_DIGEST_DIRS for part in rel.parts):
            continue
        if rel.suffix == ".pyc" or rel.name in _IGNORED_DIGEST_FILES:
            continue
        out[rel.as_posix()] = path.read_bytes()
    return dict(sorted(out.items()))


def compute_dir_digest(root: Path) -> tuple[str, dict[str, str]]:
    """Compute deterministic overall and per-file SHA-256 digests for a directory."""
    file_hashes = {rel: _sha256_bytes(data) for rel, data in _iter_project_files(root).items()}
    canonical = json.dumps(file_hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(canonical), file_hashes


_NO_NEWLINE = "\\ No newline at end of file"


def _split_lines_keep_lf(text: str) -> tuple[list[str], bool]:
    norm = _normalize_lf(text)
    if not norm:
        return [], True
    ends_nl = norm.endswith("\n")
    lines = norm.split("\n")
    if ends_nl:
        lines = lines[:-1]
    return lines, ends_nl


def build_canonical_patch(original_files: dict[str, str], updated_files: dict[str, str]) -> str:
    """Build a canonical LF unified diff patch with sorted paths and no timestamps."""
    chunks: list[str] = []
    for rel in sorted(set(original_files) | set(updated_files)):
        orig = _normalize_lf(original_files.get(rel, ""))
        new = _normalize_lf(updated_files.get(rel, ""))
        if orig == new:
            continue
        # Lines keep their newline, so a last line that gains or loses one is part of the diff.
        for line in difflib.unified_diff(
            re.findall(r"[^\n]*\n|[^\n]+", orig),
            re.findall(r"[^\n]*\n|[^\n]+", new),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        ):
            chunks.append(line if line.endswith("\n") else f"{line}\n{_NO_NEWLINE}\n")
    return "".join(chunks)


def _validate_patch_relpath(raw_path: str) -> str:
    if raw_path.startswith(("a/", "b/")):
        raw_path = raw_path[2:]
    if not raw_path or raw_path == "/dev/null":
        raise ValueError(f"unsupported patch file path: {raw_path!r}")
    if raw_path.startswith("/") or "\\" in raw_path or ":" in raw_path:
        raise ValueError(f"unsafe patch file path: {raw_path!r}")
    posix = PurePosixPath(raw_path)
    if posix.is_absolute() or any(part in ("", ".", "..") for part in posix.parts):
        raise ValueError(f"unsafe patch file path: {raw_path!r}")
    return posix.as_posix()


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def apply_unified_patch(base_files: dict[str, bytes], patch_text: str) -> tuple[dict[str, bytes], list[str]]:
    """Apply a canonical unified diff patch deterministically in pure Python."""
    result = dict(base_files)
    changed: list[str] = []
    norm = _normalize_lf(patch_text)
    if not norm.strip():
        return result, changed

    lines = norm.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line == "":
            i += 1
            continue
        if not line.startswith("--- "):
            raise ValueError(f"unexpected patch header at line {i + 1}: {line!r}")
        if i + 1 >= n or not lines[i + 1].startswith("+++ "):
            raise ValueError(f"missing '+++' header after line {i + 1}")
        old_raw = line[4:].split("\t", 1)[0].strip()
        new_raw = lines[i + 1][4:].split("\t", 1)[0].strip()
        old_rel = _validate_patch_relpath(old_raw)
        new_rel = _validate_patch_relpath(new_raw)
        if old_rel != new_rel:
            raise ValueError(f"patch rename not supported: {old_rel!r} -> {new_rel!r}")
        rel = new_rel
        if rel not in result:
            raise ValueError(f"patch targets missing base file: {rel!r}")
        i += 2

        base_text = _normalize_lf(result[rel].decode("utf-8"))
        base_lines, base_ends_nl = _split_lines_keep_lf(base_text)
        out_lines: list[str] = []
        cursor = 0
        new_ends_nl = base_ends_nl
        saw_hunk = False

        while i < n and lines[i].startswith("@@ "):
            saw_hunk = True
            m = _HUNK_RE.match(lines[i])
            if not m:
                raise ValueError(f"invalid hunk header at line {i + 1}: {lines[i]!r}")
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            i += 1

            target_idx = 0 if old_start == 0 else old_start - 1
            if target_idx < cursor or target_idx > len(base_lines):
                raise ValueError(f"hunk out of range in {rel} at line {old_start}")
            out_lines.extend(base_lines[cursor:target_idx])
            cursor = target_idx

            seen_old = 0
            seen_new = 0
            tag = " "
            while i < n and (seen_old < old_count or seen_new < new_count):
                hline = lines[i]
                if hline.startswith("\\"):
                    new_ends_nl = tag == "-"  # the marker describes the line above it
                    i += 1
                    continue
                if not hline:
                    raise ValueError(f"unexpected empty line inside hunk for {rel}")
                tag, content = hline[0], hline[1:]
                if tag == " ":
                    if cursor >= len(base_lines) or base_lines[cursor] != content:
                        raise ValueError(f"patch hunk context mismatch in {rel} at line {cursor + 1}")
                    out_lines.append(content)
                    cursor += 1
                    seen_old += 1
                    seen_new += 1
                elif tag == "-":
                    if cursor >= len(base_lines) or base_lines[cursor] != content:
                        raise ValueError(f"patch hunk deletion mismatch in {rel} at line {cursor + 1}")
                    cursor += 1
                    seen_old += 1
                elif tag == "+":
                    out_lines.append(content)
                    seen_new += 1
                else:
                    raise ValueError(f"invalid hunk line prefix {tag!r} in {rel}")
                i += 1

            if i < n and lines[i].startswith("\\"):
                new_ends_nl = tag == "-"
                i += 1
            if seen_old != old_count or seen_new != new_count:
                raise ValueError(f"patch hunk line count mismatch in {rel}")

        if not saw_hunk:
            raise ValueError(f"patch header for {rel} has no hunks")
        out_lines.extend(base_lines[cursor:])
        rebuilt = "\n".join(out_lines)
        if out_lines and new_ends_nl:
            rebuilt += "\n"
        result[rel] = rebuilt.encode("utf-8")
        if rel not in changed:
            changed.append(rel)

    return result, sorted(changed)


def build_polish_manifest(
    *,
    language: str,
    provider: str,
    style_profile: dict[str, Any],
    base_sha256: str,
    base_files: dict[str, str],
    patch_sha256: str,
    output_sha256: str,
    output_files: dict[str, str],
    changed_files: list[str],
    proof: bool,
) -> dict[str, Any]:
    style_bytes = json.dumps(style_profile, sort_keys=True, separators=(",", ":")).encode("utf-8")
    all_paths = sorted(set(base_files) | set(output_files))
    files_entry = {
        rel: {
            "base_sha256": base_files.get(rel, ""),
            "output_sha256": output_files.get(rel, ""),
            "changed": rel in changed_files,
        }
        for rel in all_paths
    }
    return {
        "schema": MANIFEST_SCHEMA,
        "language": language,
        "provider": provider,
        "style_profile_sha256": _sha256_bytes(style_bytes),
        "base_sha256": base_sha256,
        "patch_sha256": patch_sha256,
        "output_sha256": output_sha256,
        "changed_files": sorted(changed_files),
        "files": files_entry,
        "proof": bool(proof),
    }


def replay_polish_patch(
    base_dir: Path,
    patch_path: Path,
    *,
    out_dir: Path,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Deterministically replay a saved ``polish.patch`` with zero model calls and zero network."""
    root = Path(base_dir).resolve()
    patch_file = Path(patch_path).resolve()
    dest = Path(out_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"base directory does not exist: {root}")
    if not patch_file.is_file():
        raise ValueError(f"patch file does not exist: {patch_file}")
    if dest == root:
        raise ValueError("replay output directory must be separate from base directory")
    if dest.exists():
        raise ValueError(f"output directory already exists: {dest}")

    patch_bytes = _normalize_lf(patch_file.read_text(encoding="utf-8")).encode("utf-8")
    actual_patch_sha = _sha256_bytes(patch_bytes)

    resolved_manifest: Path | None = None
    if manifest_path is not None:
        resolved_manifest = Path(manifest_path).resolve()
        if not resolved_manifest.is_file():
            raise ValueError(f"manifest file does not exist: {resolved_manifest}")
    else:
        sibling = patch_file.parent / MANIFEST_FILENAME
        if sibling.is_file():
            resolved_manifest = sibling

    manifest: dict[str, Any] | None = None
    if resolved_manifest is not None:
        manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
            raise ValueError(f"invalid polish manifest schema in {resolved_manifest}")
        expected_patch_sha = str(manifest.get("patch_sha256") or "")
        if actual_patch_sha != expected_patch_sha:
            raise ValueError(
                f"patch SHA-256 mismatch: expected {expected_patch_sha}, got {actual_patch_sha}"
            )

    actual_base_sha, actual_base_files = compute_dir_digest(root)
    if manifest is not None:
        expected_base_sha = str(manifest.get("base_sha256") or "")
        if actual_base_sha != expected_base_sha:
            raise ValueError(
                f"base SHA-256 mismatch: expected {expected_base_sha}, got {actual_base_sha}"
            )

    base_contents = _iter_project_files(root)
    patched_contents, changed_files = apply_unified_patch(base_contents, patch_bytes.decode("utf-8"))

    with TemporaryDirectory(prefix="umig-replay-") as tmp:
        stage = Path(tmp) / "stage"
        shutil.copytree(root, stage)
        for rel in changed_files:
            target = stage / rel
            target.write_bytes(patched_contents[rel])
        actual_out_sha, actual_out_files = compute_dir_digest(stage)
        if manifest is not None:
            expected_out_sha = str(manifest.get("output_sha256") or "")
            if actual_out_sha != expected_out_sha:
                raise ValueError(
                    f"replayed output SHA-256 mismatch: expected {expected_out_sha}, got {actual_out_sha}"
                )
        shutil.copytree(stage, dest)

    return {
        "schema": REPLAY_SCHEMA,
        "status": "replayed",
        "provider": "none",
        "model_calls": 0,
        "proof": bool(manifest.get("proof", False)) if manifest else False,
        "manifest_verified": manifest is not None,
        "base_sha256": actual_base_sha,
        "patch_sha256": actual_patch_sha,
        "output_sha256": actual_out_sha,
        "files_changed": changed_files,
        "file_count": len(actual_out_files),
        "base_file_count": len(actual_base_files),
        "output": str(dest),
    }


# ---------------------------------------------------------------------------
# Ticket 5.2: Per-function extraction & 5-layer verification gate
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Per-function differential probe runner & deterministic edge-case fuzzing
# ---------------------------------------------------------------------------

def _encode_probe_value(val: Any) -> Any:
    if val is None or isinstance(val, bool):
        return val
    if type(val) is int:
        return {"__type__": "int", "v": str(val)}
    if type(val) is float:
        import math
        if math.isnan(val):
            return {"__type__": "float", "v": "nan"}
        if math.isinf(val):
            return {"__type__": "float", "v": "inf" if val > 0 else "-inf"}
        if val == 0.0:
            return {"__type__": "float", "v": "-0.0" if math.copysign(1.0, val) < 0 else "0.0"}
        return {"__type__": "float", "v": repr(val)}
    if type(val) is str:
        return val
    if type(val) is bytes:
        return {"__type__": "bytes", "v": val.hex()}
    if type(val) is tuple:
        return {"__type__": "tuple", "v": [_encode_probe_value(x) for x in val]}
    if type(val) is list:
        return [_encode_probe_value(x) for x in val]
    if type(val) is dict:
        return {"__type__": "dict", "v": [[_encode_probe_value(k), _encode_probe_value(v)] for k, v in val.items()]}
    if type(val) is set:
        return {"__type__": "set", "v": [_encode_probe_value(x) for x in val]}
    raise ValueError(f"unsupported probe value type: {type(val).__name__}")


_INT_FUZZ = (-2147483649, -2147483648, -100, -1, 0, 1, 2, 3, 5, 7, 13, 42, 100, 127, 128, 255, 256, 2147483647, 2147483648, 4294967295, 4294967296)
_FLOAT_FUZZ = (0.0, -0.0, 1.0, -1.0, 0.5, -0.5, float("inf"), float("-inf"), float("nan"), 1e-12, 1e12)
_STR_FUZZ = ("", "a", "A", "ß", "Straße", "i", "I", "İ", "ı", "İstanbul", "café", "cafe\u0301", "hello", "123", "   ")


def _fuzz_candidates_for(val: Any) -> tuple[Any, ...]:
    if type(val) is bool:
        return (False, True)
    if type(val) is int:
        return _INT_FUZZ
    if type(val) is float:
        return _FLOAT_FUZZ
    if type(val) is str:
        return _STR_FUZZ
    return ()


def _expand_probe_cases(probe_cases: Sequence[tuple[Any, ...]], *, auto_fuzz: bool = True) -> list[tuple[Any, ...]]:
    cases = [tuple(c) for c in probe_cases]
    if not auto_fuzz or not cases:
        return cases
    base = cases[0]
    seen_keys: set[str] = set()
    expanded: list[tuple[Any, ...]] = []

    def _add(tup: tuple[Any, ...]) -> None:
        key = json.dumps(_encode_probe_value(tup), sort_keys=True)
        if key not in seen_keys:
            seen_keys.add(key)
            expanded.append(tup)

    for c in cases:
        _add(c)
    arity = len(base)
    if arity == 0:
        return expanded
    # Sweep each parameter independently across deterministic edge values.
    for idx in range(arity):
        edge_vals = _fuzz_candidates_for(base[idx])
        for ev in edge_vals:
            cand = list(base)
            cand[idx] = ev
            _add(tuple(cand))
    # For binary same-type float/int functions, also test critical diagonals (NaN, -0.0, overflow).
    if arity == 2 and type(base[0]) is type(base[1]):
        if type(base[0]) is float:
            for a, b in (
                (float("nan"), 1.0),
                (1.0, float("nan")),
                (float("nan"), float("nan")),
                (-0.0, 0.0),
                (0.0, -0.0),
                (-0.0, -0.0),
                (float("-inf"), float("inf")),
            ):
                _add((a, b))
        elif type(base[0]) is int:
            for a, b in (
                (2147483647, 1),
                (-2147483648, -1),
                (0, 0),
                (-1, 1),
                (100, 100),
            ):
                _add((a, b))
    return expanded


_PROBE_RUNNER_SCRIPT = r'''
import json, math, sys

def decode(obj):
    if isinstance(obj, dict) and "__type__" in obj and len(obj) == 2:
        t = obj["__type__"]
        v = obj["v"]
        if t == "int":
            return int(v)
        if t == "float":
            if v == "nan":
                return float("nan")
            if v == "inf":
                return float("inf")
            if v == "-inf":
                return float("-inf")
            if v == "-0.0":
                return -0.0
            if v == "0.0":
                return 0.0
            return float(v)
        if t == "bytes":
            return bytes.fromhex(v)
        if t == "tuple":
            return tuple(decode(x) for x in v)
        if t == "dict":
            return {decode(k): decode(val) for k, val in v}
        if t == "set":
            return {decode(x) for x in v}
    if isinstance(obj, list):
        return [decode(x) for x in obj]
    return obj

def sem_eq(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        if a == 0.0 and b == 0.0:
            return math.copysign(1.0, a) == math.copysign(1.0, b)
        return a == b
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(sem_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(sem_eq(a[k], b[k]) for k in a)
    if isinstance(a, set):
        return a == b
    return a == b

def load_fn(path, qualname):
    ns = {"__name__": "__umig_probe__"}
    code = open(path, "r", encoding="utf-8").read()
    exec(compile(code, path, "exec"), ns)
    obj = ns
    parts = qualname.split(".")
    cur = ns[parts[0]]
    for part in parts[1:]:
        cur = getattr(cur, part)
    return cur

def main():
    spec = json.loads(sys.stdin.read())
    sys.path[:0] = spec["import_dirs"]
    orig_fn = load_fn(spec["orig_path"], spec["qualname"])
    cand_fn = load_fn(spec["cand_path"], spec["qualname"])
    cases = [decode(c) for c in spec["cases"]]
    for idx, args in enumerate(cases):
        o_exc = None
        c_exc = None
        o_val = None
        c_val = None
        try:
            o_val = orig_fn(*args)
        except BaseException as exc:
            o_exc = (type(exc).__name__, getattr(exc, "code", None))
        try:
            c_val = cand_fn(*args)
        except BaseException as exc:
            c_exc = (type(exc).__name__, getattr(exc, "code", None))
        if c_exc is not None and c_exc[0] == "SystemExit" and c_exc[1] == 70:
            print(json.dumps({"ok": False, "gate": "traps_static", "reason": f"probe #{idx} trapped with exit 70"}))
            return
        if (o_exc is None) != (c_exc is None):
            print(json.dumps({
                "ok": False,
                "gate": "differential",
                "reason": f"probe #{idx} exception mismatch for args={args!r}: orig_exc={o_exc} cand_exc={c_exc}",
            }))
            return
        if o_exc is not None and c_exc is not None:
            if o_exc[0] != c_exc[0]:
                print(json.dumps({
                    "ok": False,
                    "gate": "differential",
                    "reason": f"probe #{idx} exception type mismatch: {o_exc[0]} vs {c_exc[0]}",
                }))
                return
            continue
        if not sem_eq(o_val, c_val):
            print(json.dumps({
                "ok": False,
                "gate": "differential",
                "reason": f"probe #{idx} output mismatch for args={args!r}: orig={o_val!r} ({type(o_val).__name__}) vs cand={c_val!r} ({type(c_val).__name__})",
            }))
            return
    print(json.dumps({"ok": True, "checked": len(cases)}))

if __name__ == "__main__":
    main()
'''


def _run_python_differential_probes(
    orig_file_src: str,
    cand_file_src: str,
    qualname: str,
    probe_cases: Sequence[tuple[Any, ...]],
    *,
    timeout: int = 30,
    auto_fuzz: bool = True,
    import_dirs: Sequence[Path] = (),
) -> tuple[bool, str, str, int]:
    cases = _expand_probe_cases(probe_cases, auto_fuzz=auto_fuzz)
    with TemporaryDirectory(prefix="umig-probe-") as tmp:
        tdir = Path(tmp)
        orig_p = tdir / "orig.py"
        cand_p = tdir / "cand.py"
        runner_p = tdir / "runner.py"
        orig_p.write_text(orig_file_src, encoding="utf-8", newline="\n")
        cand_p.write_text(cand_file_src, encoding="utf-8", newline="\n")
        runner_p.write_text(_PROBE_RUNNER_SCRIPT, encoding="utf-8", newline="\n")
        payload = json.dumps({
            "orig_path": str(orig_p),
            "cand_path": str(cand_p),
            "qualname": qualname,
            "import_dirs": [str(p) for p in import_dirs],
            "cases": [_encode_probe_value(c) for c in cases],
        })
        try:
            proc = subprocess.run(
                [sys.executable, str(runner_p)],
                input=payload.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False, "differential", f"probe timeout after {timeout}s", 0
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).decode("utf-8", "replace")[:300]
            gate = "traps_static" if proc.returncode == TRAP_EXIT_CODE else "differential"
            return False, gate, f"probe runner exited {proc.returncode}: {detail}", 0
        try:
            res = json.loads(proc.stdout.decode("utf-8"))
        except ValueError:
            return False, "differential", "invalid JSON from probe runner", 0
        if not res.get("ok"):
            return False, str(res.get("gate") or "differential"), str(res.get("reason") or "probe mismatch"), 0
        return True, "", "", int(res.get("checked", len(cases)))


_COVERAGE_WRAPPER_SCRIPT = r'''
import json, os, runpy, sys

TARGET_ROOT = os.path.abspath(sys.argv[1])
OUT_PATH = sys.argv[2]
MODE = sys.argv[3]
CMD_ARGS = sys.argv[4:]

seen = {}

def _safe_repr(val):
    try:
        if isinstance(val, float):
            import math
            if math.isnan(val):
                return "float:nan"
            if val == 0.0:
                return "float:-0.0" if math.copysign(1.0, val) < 0 else "float:0.0"
        return f"{type(val).__name__}:{val!r}"[:120]
    except Exception:
        return type(val).__name__

def tracer(frame, event, arg):
    if event != "call":
        return None
    code = frame.f_code
    filename = os.path.abspath(code.co_filename)
    if not os.path.normcase(filename).startswith(os.path.normcase(TARGET_ROOT) + os.sep):
        return None
    rel = os.path.relpath(filename, TARGET_ROOT).replace(os.sep, "/")
    name = code.co_name
    if name.startswith("<"):
        return None
    args_sig = tuple(_safe_repr(frame.f_locals.get(v)) for v in code.co_varnames[: code.co_argcount])
    key = f"{rel}::{name}"
    seen.setdefault(key, set()).add(json.dumps(args_sig))
    seen.setdefault(name, set()).add(json.dumps(args_sig))
    return None

sys.path.insert(0, TARGET_ROOT)
sys.settrace(tracer)
rc = 0
try:
    if MODE == "module":
        sys.argv = CMD_ARGS
        runpy.run_module(CMD_ARGS[0], run_name="__main__", alter_sys=True)
    else:
        sys.argv = CMD_ARGS
        runpy.run_path(CMD_ARGS[0], run_name="__main__")
except SystemExit as exc:
    rc = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
finally:
    sys.settrace(None)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump({k: len(v) for k, v in seen.items()}, fh, sort_keys=True)
raise SystemExit(rc)
'''


def measure_python_coverage(project_dir: Path, test_cmd: str, *, timeout: int = 60) -> dict[str, int]:
    """Measure distinct argument-signature coverage per Python function via ``sys.settrace``."""
    argv = shlex.split(test_cmd, posix=(sys.platform != "win32"))
    if sys.platform == "win32":
        argv = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            for tok in argv
        ]
    if len(argv) < 2:
        return {}
    exe_name = Path(argv[0]).name.lower()
    if not exe_name.startswith("python"):
        return {}
    if argv[1] == "-m" and len(argv) >= 3:
        mode = "module"
        cmd_args = argv[2:]
    elif not argv[1].startswith("-"):
        mode = "script"
        cmd_args = argv[1:]
    else:
        return {}
    with TemporaryDirectory(prefix="umig-cov-") as tmp:
        tdir = Path(tmp)
        wrapper = tdir / "cov_wrap.py"
        out_json = tdir / "cov.json"
        wrapper.write_text(_COVERAGE_WRAPPER_SCRIPT, encoding="utf-8", newline="\n")
        try:
            subprocess.run(
                [sys.executable, str(wrapper), str(Path(project_dir).resolve()), str(out_json), mode, *cmd_args],
                cwd=project_dir,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            if out_json.is_file():
                data = json.loads(out_json.read_text(encoding="utf-8"))
                return {str(k): int(v) for k, v in data.items() if isinstance(v, int)}
        except (OSError, ValueError, subprocess.SubprocessError):
            return {}
    return {}


def _resolve_coverage_count(
    rel_posix: str,
    span: _FunctionSpan,
    coverage_map: dict[str, int],
    probe_cases: Sequence[tuple[Any, ...]] | None,
) -> int:
    keys = (f"{rel_posix}::{span.qualname}", f"{rel_posix}::{span.name}", span.qualname, span.name)
    best = 0
    for key in keys:
        val = coverage_map.get(key)
        if val is not None and val > best:
            best = val
    if probe_cases:
        distinct = len({json.dumps(_encode_probe_value(tuple(c)), sort_keys=True) for c in probe_cases})
        if distinct > best:
            best = distinct
    return best


def _normalize_coverage_map(raw: dict[str, Any] | None) -> dict[str, int]:
    if not raw:
        return {}
    out: dict[str, int] = {}
    for key, val in raw.items():
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            out[str(key)] = max(0, val)
        elif isinstance(val, (list, tuple, set)):
            distinct = len({json.dumps(x, sort_keys=True, default=str) for x in val})
            out[str(key)] = distinct
    return out


def _resolve_probe_cases(
    rel_posix: str,
    span: _FunctionSpan,
    probe_map: dict[str, list[tuple[Any, ...]]] | None,
) -> list[tuple[Any, ...]] | None:
    if not probe_map:
        return None
    for key in (f"{rel_posix}::{span.qualname}", f"{rel_posix}::{span.name}", span.qualname, span.name):
        if key in probe_map:
            return [tuple(c) for c in probe_map[key]]
    return None


def _verify_function_z3(
    orig_file_src: str,
    cand_file_src: str,
    lang: str,
    fn_name: str,
) -> tuple[str, str]:
    """Run optional Z3 equivalence check via ``verify_sidecar.FunctionCertifier``."""
    if lang not in ("c", "rust", "python"):
        return "skipped", f"language {lang!r} not supported by Z3 sidecar"
    try:
        from compiler_pipeline.routes.verify_sidecar import FunctionCertifier
    except ImportError as exc:
        return "skipped", f"verify_sidecar unavailable: {exc}"
    try:
        certifier = FunctionCertifier(source_lang=lang, target_lang=lang, use_smt=True)
        res = certifier.verify_sources(orig_file_src, cand_file_src, functions=[fn_name])
    except Exception as exc:
        return "skipped", f"Z3 sidecar error: {exc}"
    if fn_name in res.get("failed_functions", {}):
        entry = res["failed_functions"][fn_name]
        return "failed", f"{entry.get('status', 'MISMATCH')}: {entry.get('reason', 'Z3 mismatch')}"
    if fn_name in res.get("verified_functions", {}):
        entry = res["verified_functions"][fn_name]
        return "proved", str(entry.get("evidence") or "Z3 proved equivalence")
    reason = res.get("skipped_functions", {}).get(fn_name, "not eligible for scalar LIR proof")
    return "skipped", str(reason)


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
    args = parser.parse_args(argv)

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

        if (args.provider or "none").strip().lower() != "none":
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
