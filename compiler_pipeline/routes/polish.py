"""Test-gated Stage-2 deterministic polish pass (``umig polish``).

Applies conservative, language-specific cleanup rewrites inside an isolated
staging copy and publishes changes **only** when every verification gate passes:
1. Target syntax check (``compile()`` for Python) and optional ``--build-cmd``.
2. Static trap non-regression check (cannot introduce new exit-70 trap calls).
3. Optional ``--test-cmd`` (must exit 0, never exit 70).
4. Optional ``--baseline-cmd`` vs ``--target-cmd`` differential match
   (exact exit code, stdout, and stderr; never exit 70).

Never claims formal equivalence (``proof: False``).
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

from compiler_pipeline.java_csharp.idiomatic import (
    _code_segments,
    apply_rewrites as apply_csharp_rewrites,
)
from compiler_pipeline.routes.egraph_polish import polish_expressions_detailed

TRAP_EXIT_CODE = 70
SCHEMA = "polish-report-v1"

_EXT_BY_LANG: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "csharp": (".cs",),
    "java": (".java",),
    "rust": (".rs",),
    "c": (".c", ".h"),
    "cpp": (".cpp", ".hpp", ".cc", ".cxx"),
}

_TRAP_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(r"\b_trap\s*\("),
    "csharp": re.compile(r"\b(?:JRT\.|CsRuntime\.)?[Tt]rap\s*\("),
    "java": re.compile(r"\bCsRuntime\.trap\s*\("),
    "rust": re.compile(r"\b(?:unimplemented|todo|panic)!\s*\("),
    "c": re.compile(r"\bumig_trap\s*\("),
    "cpp": re.compile(r"\bumig_rs::trap(?:_val\s*<[^>]*>)?\s*\("),
}


def _count_traps(text: str, lang: str) -> int:
    pat = _TRAP_PATTERNS.get(lang)
    return len(pat.findall(text)) if pat else 0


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
                        if isinstance(st, ast.Pass) and st.lineno == st.end_lineno:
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
        description="Test-gated Stage-2 deterministic polish pass for migrated outputs.",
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
    parser.add_argument("--in-place", action="store_true", help="Write polished files back only after all gates pass")
    parser.add_argument("-o", "--output", type=Path, help="Write polished staging copy to a new output directory")
    parser.add_argument("--dry-run", action="store_true", help="Report planned rewrites and gate outcomes without writing")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args(argv)
    try:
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
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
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
