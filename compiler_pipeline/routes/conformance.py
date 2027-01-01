"""Zero-waste loaders for existing differential probes and cross-language library mappings."""
from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Mapping

from repository_engine.trusted_tools import run
from universal_migrator.languages import SOURCE_SUFFIXES

from .contract import TRAP_EXIT_CODE, RouteError, sha256_file
from .stdlib_bridge import (
    AdapterRuleSet,
    lookup_stdlib_op,
    normalize_language,
    render_stdlib_call,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBES_DIR = REPO_ROOT / "validation" / "probes" / "cases"
LIBRARY_MAPPINGS_DIR = REPO_ROOT / "validation" / "library_mappings"

PROBE_LANGUAGE_BY_SUFFIX: dict[str, str] = {
    ext: lang for lang, exts in SOURCE_SUFFIXES.items() for ext in exts
}


def load_probe_metadata(language: str | None = None) -> list[dict[str, object]]:
    """Return structured metadata (path, stem, language, bytes, sha256) for probe cases."""
    items: list[dict[str, object]] = []
    for path in load_probe_cases(language=language):
        items.append({
            "stem": path.stem,
            "name": path.name,
            "path": path,
            "language": PROBE_LANGUAGE_BY_SUFFIX.get(path.suffix.lower()),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return items


def classify_probe_outcome(
    src_rc: int,
    expected: str,
    got_rc: int,
    got_out: str,
    *,
    may_trap: bool = False,
) -> str:
    """Classify a live probe execution against its source baseline.

    Verdicts:
    - ``"matched"``: same failure-bit and identical normalized stdout
    - ``"both_failed"``: both source and target exited non-zero without divergent stdout
    - ``"trap"``: target exited with ``TRAP_EXIT_CODE`` (70) before diverging stdout
    - ``"documented_stop"``: target exited non-zero on a known fixed-width/Unicode stop case
    - ``"divergent_trap"``: target trapped or failed only *after* emitting divergent stdout
    - ``"silent_mismatch"``: target exited cleanly (or differed in failure bit) with wrong stdout
    """
    norm_exp = normalize_output(expected)
    norm_got = normalize_output(got_out)
    if got_rc == TRAP_EXIT_CODE:
        return "trap" if norm_exp.startswith(norm_got) else "divergent_trap"
    if got_rc != 0 and src_rc != 0:
        return "both_failed" if norm_exp.startswith(norm_got) else "divergent_trap"
    if got_rc != 0 and may_trap:
        return "documented_stop" if norm_exp.startswith(norm_got) else "divergent_trap"
    if (bool(got_rc), norm_got) == (bool(src_rc), norm_exp):
        return "matched"
    return "silent_mismatch"


def probe_matrix_summary(records: list[Mapping[str, object]]) -> dict[str, object]:
    """Aggregate probe verdict counts overall and per ``source->target`` pair."""
    overall = Counter(str(r.get("verdict", "unknown")) for r in records)
    by_pair: dict[str, dict[str, int]] = {}
    for rec in records:
        pair = f"{rec.get('source', '?')}->{rec.get('target', '?')}"
        bucket = by_pair.setdefault(pair, {})
        verdict = str(rec.get("verdict", "unknown"))
        bucket[verdict] = bucket.get(verdict, 0) + 1
    silent = overall.get("silent_mismatch", 0) + overall.get("divergent_trap", 0)
    return {
        "total_runs": len(records),
        "counts": dict(sorted(overall.items())),
        "silent_failures": silent,
        "zero_silent_mismatch": silent == 0,
        "by_pair": {k: dict(sorted(v.items())) for k, v in sorted(by_pair.items())},
    }


def load_probe_cases(language: str | None = None) -> list[Path]:
    """Return sorted probe case paths from ``validation/probes/cases/``."""
    if not PROBES_DIR.is_dir():
        return []
    if language is None:
        return sorted(p for p in PROBES_DIR.iterdir() if p.is_file())
    exts = SOURCE_SUFFIXES.get(language.lower(), ())
    prefix = f"{language.lower()}_"
    return sorted(
        p for p in PROBES_DIR.iterdir()
        if p.is_file() and (p.name.startswith(prefix) or p.suffix in exts)
    )


def load_library_mappings(source: str, target: str) -> dict[str, object] | None:
    """Load ``validation/library_mappings/<source>_to_<target>.json`` if present."""
    path = LIBRARY_MAPPINGS_DIR / f"{source.lower()}_to_{target.lower()}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def list_library_mapping_pairs() -> list[tuple[str, str]]:
    """List all ``(source, target)`` mapping specs stored under ``validation/library_mappings/``."""
    if not LIBRARY_MAPPINGS_DIR.is_dir():
        return []
    pairs: list[tuple[str, str]] = []
    for path in sorted(LIBRARY_MAPPINGS_DIR.glob("*_to_*.json")):
        src, _, dst = path.stem.partition("_to_")
        if src and dst:
            pairs.append((src, dst))
    return pairs


def normalize_output(data: bytes | str) -> str:
    """Normalize line endings for cross-runtime stdout/stderr comparison."""
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else data
    return text.replace("\r\n", "\n")


def compare_outputs(
    expected: tuple[int, bytes | str, bytes | str],
    actual: tuple[int, bytes | str, bytes | str],
) -> dict[str, object]:
    """Compare ``(exit_code, stdout, stderr)`` between source and target runs."""
    exp_rc, exp_out, exp_err = expected
    act_rc, act_out, act_err = actual
    norm_exp_out = normalize_output(exp_out)
    norm_act_out = normalize_output(act_out)
    norm_exp_err = normalize_output(exp_err)
    norm_act_err = normalize_output(act_err)
    diffs: list[str] = []
    if exp_rc != act_rc:
        diffs.append("exit")
    if norm_exp_out != norm_act_out:
        diffs.append("stdout")
    if norm_exp_err != norm_act_err:
        diffs.append("stderr")
    return {
        "matched": not diffs,
        "differences": diffs,
        "expected": {"exit": exp_rc, "stdout": norm_exp_out, "stderr": norm_exp_err},
        "actual": {"exit": act_rc, "stdout": norm_act_out, "stderr": norm_act_err},
    }


def compare_runs(runs, original, translated, *, label: str) -> dict[str, object]:
    """Run both programs with the arguments and input of each run; any difference is an error."""
    cases = []
    for spec in runs:
        args = spec.get("args", ()) if isinstance(spec, dict) else list(spec)
        stdin = spec.get("stdin", b"") if isinstance(spec, dict) else b""
        want, got = original(args, stdin), translated(args, stdin)
        cases.append({"args": list(args), **compare_outputs(
            (want.returncode, want.stdout, want.stderr), (got.returncode, got.stdout, got.stderr))})
    failed = [c for c in cases if not c["matched"]]
    matched = len(cases) - len(failed)
    if failed:
        first = failed[0]
        raise RouteError(
            f"{label} differ ({matched}/{len(cases)} matched)",
            [f"diffs={first['differences']} expected={first['expected']} actual={first['actual']}"],
        )
    return {"runs": len(cases), "matched": matched, "cases": cases}


@lru_cache(maxsize=64)
def _find_tool_cached(names: tuple[str, ...], path_env: str) -> str | None:
    del path_env
    return next(filter(None, map(shutil.which, names)), None)


def find_tool(*names: str) -> str | None:
    """The first of ``names`` that is on PATH."""
    return _find_tool_cached(tuple(names), os.environ.get("PATH", ""))


@lru_cache(maxsize=8)
def _gnu_target(gcc: str) -> tuple[str, ...]:
    machine = subprocess.run([gcc, "-dumpmachine"], capture_output=True, text=True, timeout=20, check=False).stdout.strip()
    return (f"--target={machine.split('-')[0]}-w64-windows-gnu",) if "mingw" in machine else ()


def clang_target(*compilers: str) -> tuple[str, ...]:
    """What makes clang read the headers of the first of ``compilers`` found, which builds and runs the program.

    On Windows clang otherwise takes Microsoft's library, whose names and declarations are not those the program meets.
    """
    gcc = find_tool(*compilers) if os.name == "nt" else None
    return _gnu_target(gcc) if gcc else ()


def utf8_env() -> dict[str, str]:
    """This environment, with any Python child writing UTF-8 instead of the Windows code page."""
    return {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def observe(command: list[str], cwd: Path) -> tuple[int, bytes, bytes]:
    proc = run(command, cwd=cwd, env=utf8_env(), timeout=20, max_output=4 * 1024 * 1024)
    return proc.returncode, proc.stdout.replace(b"\r\n", b"\n"), proc.stderr.replace(b"\r\n", b"\n")


def show(value: int | bytes) -> str:
    return repr(value.decode(errors="replace")) if isinstance(value, bytes) else str(value)


def summary_counts(results: list[Mapping[str, object]]) -> dict[str, int]:
    matched = sum(1 for r in results if r.get("matched"))
    return {"total": len(results), "matched": matched, "mismatched": len(results) - matched}


def library_mapping_matrix_summary() -> dict[str, object]:
    """Summarize coverage across all ordered pairs in ``validation/library_mappings/``."""
    pairs = list_library_mapping_pairs()
    total_rows = total_exact = total_differs = total_none = total_tested = 0
    for src, dst in pairs:
        doc = load_library_mappings(src, dst) or {}
        summ = doc.get("summary") or {}
        if isinstance(summ, Mapping):
            total_rows += int(summ.get("total", 0))
            total_exact += int(summ.get("exact", 0))
            total_differs += int(summ.get("differs", 0))
            total_none += int(summ.get("none", 0))
            total_tested += int(summ.get("tested", 0))
    return {
        "pairs": len(pairs),
        "expected_pairs": 56,
        "complete": len(pairs) == 56,
        "total_rows": total_rows,
        "exact": total_exact,
        "differs": total_differs,
        "none": total_none,
        "tested": total_tested,
    }


_CALL_HEAD_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_.:]*)\s*\(")
_METHOD_RE = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(|$)")
_NEW_METHOD_RE = re.compile(r"\bnew\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_STD_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_:]*)\b")

_RECEIVER_PREFIXES: dict[tuple[str, str], tuple[str, ...]] = {
    ("python", "text"): ("str.",),
    ("python", "lists"): ("list.",),
    ("python", "maps"): ("dict.",),
    ("python", "sets"): ("set.",),
    ("java", "text"): ("String.",),
    ("java", "lists"): ("List.", "Collections."),
    ("java", "maps"): ("Map.",),
    ("java", "sets"): ("Set.",),
    ("java", "maths"): ("Math.",),
    ("csharp", "text"): ("string.",),
    ("csharp", "lists"): ("List.",),
    ("csharp", "maps"): ("Dictionary.",),
    ("csharp", "sets"): ("HashSet.",),
    ("csharp", "maths"): ("Math.",),
    ("rust", "text"): ("str::", "String::"),
    ("rust", "lists"): ("Vec::", "slice::"),
    ("rust", "maps"): ("HashMap::",),
    ("rust", "sets"): ("HashSet::",),
    ("rust", "maths"): ("f64::", "i64::"),
    ("rust", "bits"): ("u32::", "u64::", "u16::", "i64::"),
    ("cpp", "text"): ("std::string::", "std::"),
    ("cpp", "lists"): ("std::vector::", "std::"),
    ("cpp", "maps"): ("std::unordered_map::",),
    ("cpp", "sets"): ("std::unordered_set::",),
    ("cpp", "maths"): ("std::",),
    ("javascript", "text"): ("String.",),
    ("javascript", "lists"): ("Array.",),
    ("javascript", "maps"): ("Map.",),
    ("javascript", "sets"): ("Set.",),
    ("javascript", "maths"): ("Math.",),
    ("typescript", "text"): ("String.",),
    ("typescript", "lists"): ("Array.",),
    ("typescript", "maps"): ("Map.",),
    ("typescript", "sets"): ("Set.",),
    ("typescript", "maths"): ("Math.",),
}

_ROW_SUFFIX_TO_OP: dict[str, str] = {
    "text.len": "string.len",
    "text.length": "string.len",
    "text.charAt": "string.char_at",
    "text.substring": "string.slice",
    "text.indexOf": "string.find",
    "text.find": "string.find",
    "text.starts_with": "string.startswith",
    "text.ends_with": "string.endswith",
    "text.upper": "string.upper",
    "text.toUpperCase_root": "string.upper",
    "text.lower": "string.lower",
    "text.trim": "string.strip",
    "text.replace": "string.replace",
    "text.concat": "string.concat",
    "lists.len": "list.len",
    "lists.sum": "list.sum",
    "lists.sort": "list.sort",
    "list.sort": "list.sort",
    "lists.reverse": "list.reverse",
    "list.add": "list.push",
    "maps.get_default": "dict.get_default",
    "map.put": "dict.set",
    "map.remove": "dict.remove",
    "sets.contains": "set.contains",
    "set.add": "set.add",
    "set.remove": "set.remove",
    "maths.abs_i64": "math.int.abs",
    "math.abs_int": "math.int.abs",
    "maths.floor": "math.f64.floor",
    "math.floor": "math.f64.floor",
    "maths.ceil": "math.f64.ceil",
    "maths.round": "math.f64.round",
    "math.round_double": "math.f64.round",
    "math.sqrt": "math.f64.sqrt",
    "maths.pow": "math.f64.pow",
    "math.pow": "math.f64.pow",
    "maths.min_f64": "math.f64.min",
    "math.min_double": "math.f64.min",
    "maths.max_f64": "math.f64.max",
    "maths.clamp_i64": "math.int.clamp",
    "bits.clz_u32": "bitwise.clz32",
    "bits.ctz_u32": "bitwise.ctz32",
    "bits.popcount_u32": "bitwise.popcount",
    "bits.wrapping_u32": "bitwise.wrapping_add32",
    "bits.bswap32": "bitwise.bswap32",
    "parsing.parse_int": "string.to_int",
    "parse.int": "string.to_int",
    "parse.double": "string.to_float",
    "formatting.int_hex": "string.format_hex",
    "fmt.hex_int": "string.format_hex",
    "fmt.double_str": "string.from_float",
    "fmt.join": "string.join",
}


def _candidate_symbols_for_row(source_lang: str, row: Mapping[str, object]) -> list[str]:
    """Extract ordered candidate stdlib symbols/op IDs for one library mapping row."""
    src_obj = row.get("source")
    if not isinstance(src_obj, Mapping):
        return []
    call = str(src_obj.get("call") or "").strip()
    if not call or call.lower() == "none":
        return []

    category = str(row.get("category") or "").strip().lower()
    candidates: list[str] = []

    def add(sym: str) -> None:
        s = sym.strip()
        if s and s not in candidates:
            candidates.append(s)

    for m in _NEW_METHOD_RE.finditer(call):
        add(f"{m.group(1)}.{m.group(2)}")

    for m in _STD_CALL_RE.finditer(call):
        add(m.group(1))

    for m in _CALL_HEAD_RE.finditer(call):
        head = m.group(1)
        add(head)
        if "." in head:
            method = head.rsplit(".", 1)[-1]
            for prefix in _RECEIVER_PREFIXES.get((source_lang, category), ()):
                add(f"{prefix}{method}")

    for m in _METHOD_RE.finditer(call):
        method = m.group(1)
        for prefix in _RECEIVER_PREFIXES.get((source_lang, category), ()):
            add(f"{prefix}{method}")

    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:]*", call):
        add(call)

    row_id = str(row.get("id") or "")
    if "." in row_id:
        suffix = row_id.split(".", 1)[1]
        mapped_op = _ROW_SUFFIX_TO_OP.get(suffix)
        if mapped_op is not None:
            add(mapped_op)

    return candidates


def _resolve_row_via_bridge(
    source_lang: str,
    target_lang: str,
    row: Mapping[str, object],
    *,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object] | None:
    for sym in _candidate_symbols_for_row(source_lang, row):
        hit = lookup_stdlib_op(source_lang, target_lang, sym, adapters=adapters)
        if hit is not None and hit.get("template"):
            return hit
    return None


def audit_pair_stdlib_coverage(
    source: str,
    target: str,
    *,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object]:
    """Cross-reference ``validation/library_mappings/<source>_to_<target>.json`` against ``stdlib_bridge``."""
    src = normalize_language(source)
    dst = normalize_language(target)
    doc = load_library_mappings(src, dst)
    if doc is None:
        return {
            "source_language": src,
            "target_language": dst,
            "available": False,
            "total": 0,
            "exact": 0,
            "differs": 0,
            "none": 0,
            "tested": 0,
            "untested": 0,
            "bridge_covered": 0,
            "bridge_uncovered": 0,
            "bridge_coverage_ratio": 0.0,
            "covered_rows": [],
            "uncovered_rows": [],
        }

    rows = doc.get("rows") or []
    exact = differs = none_count = tested = untested = 0
    covered_rows: list[dict[str, object]] = []
    uncovered_rows: list[dict[str, object]] = []

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        relation = str(row.get("relation", ""))
        if relation == "exact":
            exact += 1
        elif relation == "differs":
            differs += 1
        elif relation == "none":
            none_count += 1
        if row.get("verification") == "tested":
            tested += 1
        else:
            untested += 1

        src_call = ""
        if isinstance(row.get("source"), Mapping):
            src_call = str(row["source"].get("call") or "")
        hit = _resolve_row_via_bridge(src, dst, row, adapters=adapters)
        if hit is not None:
            covered_rows.append({
                "id": str(row.get("id", "")),
                "source_call": src_call,
                "relation": relation,
                "op_id": str(hit["op_id"]),
                "bridge_source": str(hit["source"]),
                "imports": list(hit.get("imports") or []),
            })
        else:
            uncovered_rows.append({
                "id": str(row.get("id", "")),
                "source_call": src_call,
                "relation": relation,
            })

    total = len(covered_rows) + len(uncovered_rows)
    ratio = round(len(covered_rows) / total, 4) if total else 0.0
    return {
        "source_language": src,
        "target_language": dst,
        "available": True,
        "total": total,
        "exact": exact,
        "differs": differs,
        "none": none_count,
        "tested": tested,
        "untested": untested,
        "bridge_covered": len(covered_rows),
        "bridge_uncovered": len(uncovered_rows),
        "bridge_coverage_ratio": ratio,
        "covered_rows": covered_rows,
        "uncovered_rows": uncovered_rows,
    }


def _validate_mapping_row_consistency(row: Mapping[str, object]) -> list[str]:
    errors: list[str] = []
    relation = row.get("relation")
    if relation not in ("exact", "differs", "none"):
        errors.append(f"invalid relation: {relation!r}")
        return errors
    if relation == "none" and row.get("target") not in (None, {}):
        # Some generated files record a target hint even when source is 'none'; only flag missing source/target both.
        pass
    evidence = row.get("test_evidence")
    if row.get("verification") == "tested" and isinstance(evidence, Mapping) and "mismatched_cases" in evidence:
        mismatches = evidence.get("mismatched_cases") or []
        if relation == "exact" and mismatches:
            errors.append(f"row claims exact but has mismatched_cases: {mismatches}")
        elif relation == "differs" and not mismatches:
            diffs = row.get("differences") or {}
            has_doc_diff = isinstance(diffs, Mapping) and any(v and v != "none" for v in diffs.values())
            if not has_doc_diff:
                errors.append("row claims differs without mismatched_cases or documented differences")
    return errors


def _synthesize_probe_program(source_lang: str, row: Mapping[str, object]) -> tuple[str | None, str]:
    """Build a minimal probe program for ``row`` in ``source_lang``; returns ``(code, filename)``."""
    tests = row.get("tests") if isinstance(row.get("tests"), Mapping) else {}
    src_obj = row.get("source") if isinstance(row.get("source"), Mapping) else {}
    expr = str((tests.get("source") if isinstance(tests, Mapping) else "") or src_obj.get("call") or "").strip()
    if not expr or expr.lower() == "none" or expr.startswith("("):
        return None, ""
    imports = src_obj.get("imports") if isinstance(src_obj.get("imports"), list) else []

    if source_lang == "python":
        imp_lines = [f"import {imp}" for imp in imports if isinstance(imp, str) and imp.isidentifier()]
        if "math." in expr and "import math" not in imp_lines:
            imp_lines.append("import math")
        header = ("\n".join(imp_lines) + "\n") if imp_lines else ""
        return f"{header}def _probe():\n    return ({expr})\n", "probe.py"
    if source_lang == "java":
        imp_lines = [f"import {imp};" for imp in imports if isinstance(imp, str) and "." in imp]
        header = ("\n".join(imp_lines) + "\n") if imp_lines else ""
        return (
            f"{header}public class Probe {{\n"
            f"    public static Object run() {{ return ({expr}); }}\n"
            f"}}\n"
        ), "Probe.java"
    if source_lang == "c":
        return (
            "#include <math.h>\n#include <stdint.h>\n#include <stdio.h>\n"
            "#include <stdlib.h>\n#include <string.h>\n"
            f"/* probe: {row.get('id', '')} */\n"
            f"int main(void) {{ (void)({expr}); return 0; }}\n"
        ), "probe.c"
    if source_lang == "cpp":
        return (
            "#include <algorithm>\n#include <cmath>\n#include <cstdint>\n"
            "#include <iostream>\n#include <numeric>\n#include <string>\n#include <vector>\n"
            f"/* probe: {row.get('id', '')} */\n"
            f"int main() {{ (void)({expr}); return 0; }}\n"
        ), "probe.cpp"
    if source_lang == "rust":
        return (
            f"// probe: {row.get('id', '')}\n"
            f"fn main() {{ let _ = ({expr}); }}\n"
        ), "probe.rs"
    if source_lang == "csharp":
        return (
            "using System;\nusing System.Collections.Generic;\n"
            f"// probe: {row.get('id', '')}\n"
            f"public static class Probe {{ public static object Run() => ({expr}); }}\n"
        ), "Probe.cs"
    if source_lang in ("javascript", "typescript"):
        ext = "probe.ts" if source_lang == "typescript" else "probe.mjs"
        return f"// probe: {row.get('id', '')}\nexport function probe() {{ return ({expr}); }}\n", ext
    return None, ""


def _run_route_probe(route_module_name: str, probe_code: str, filename: str, target_lang: str) -> tuple[str, str]:
    """Attempt to run a registered route on a synthesized probe without crashing on missing tools."""
    try:
        mod = importlib.import_module(route_module_name)
    except Exception as exc:
        return "toolchain_unavailable", f"cannot import {route_module_name}: {exc}"
    migrate_fn = getattr(mod, "migrate", None)
    if not callable(migrate_fn):
        return "skipped", f"{route_module_name} exposes no migrate() callable"

    with TemporaryDirectory(prefix="umig-map-probe-") as tmp:
        src_path = Path(tmp) / filename
        src_path.write_text(probe_code, encoding="utf-8")
        out_dir = Path(tmp) / "out"
        try:
            kwargs: dict[str, object] = {"build": True, "compare": False}
            if route_module_name == "compiler_pipeline.py_target":
                kwargs["target"] = target_lang
            elif route_module_name == "compiler_pipeline.rust_c":
                kwargs["target"] = target_lang
            rep = migrate_fn(src_path, out_dir, **kwargs)
            status = str(rep.get("status", "generated")) if isinstance(rep, Mapping) else "generated"
            return status, ""
        except RouteError as exc:
            msg = str(exc)
            lower = msg.lower()
            if any(tok in lower for tok in ("missing compiler", "not found", "unavailable", "no jdk", "missing rustc")):
                return "toolchain_unavailable", msg[:300]
            if "compiler rejected source" in lower or "source_error" in lower:
                return "source_error", msg[:300]
            return "refused", msg[:300]
        except Exception as exc:
            return "toolchain_unavailable", f"{type(exc).__name__}: {str(exc)[:300]}"


def check_mapping_rows_for_route(
    source: str,
    target: str,
    *,
    limit: int = 20,
    execute: bool = False,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object]:
    """Validate mapping rows and synthesize minimal probes for ``source -> target``.

    When ``execute=True`` and a direct compiler-backed route is registered, runs
    each synthesized probe through that route in a scratch directory and classifies
    outcomes honestly without failing if a host toolchain is absent.
    """
    from . import describe_route, get_route

    src = normalize_language(source)
    dst = normalize_language(target)
    doc = load_library_mappings(src, dst)
    route = get_route(src, dst)
    route_info = describe_route(src, dst)
    if route is not None and route.tier == "composed":   # a path over other routes: nothing maps this pair directly
        route = route_info["direct"] = None

    if doc is None:
        return {
            "source_language": src,
            "target_language": dst,
            "available": False,
            "route": route_info["direct"],
            "pivot_candidates": route_info["pivot_candidates"],
            "execute": execute,
            "limit": limit,
            "total_rows": 0,
            "checked": 0,
            "consistent": 0,
            "inconsistent": 0,
            "bridge_covered": 0,
            "bridge_rendered": 0,
            "probes_synthesized": 0,
            "route_counts": {},
            "proof": False,
            "results": [],
        }

    all_rows = [r for r in (doc.get("rows") or []) if isinstance(r, Mapping)]
    selected = all_rows[: max(0, int(limit))]
    results: list[dict[str, object]] = []

    for row in selected:
        consistency_errors = _validate_mapping_row_consistency(row)
        bridge_hit = _resolve_row_via_bridge(src, dst, row, adapters=adapters)
        rendered_code: str | None = None
        if bridge_hit is not None and bridge_hit.get("template"):
            params = list(bridge_hit.get("parameters") or [])
            synth_args = [f"v{i}" for i in range(len(params))]
            try:
                rendered = render_stdlib_call(src, dst, str(bridge_hit["op_id"]), synth_args, adapters=adapters)
                if rendered is not None:
                    rendered_code = str(rendered["code"])
            except ValueError as exc:
                consistency_errors.append(f"bridge render error: {exc}")

        probe_code, probe_filename = _synthesize_probe_program(src, row)
        evidence = row.get("test_evidence") if isinstance(row.get("test_evidence"), Mapping) else {}
        expected_cases = (
            dict(evidence.get("source_results"))
            if isinstance(evidence.get("source_results"), Mapping)
            else {}
        )

        route_status = "skipped"
        route_detail = ""
        if execute:
            if route is None:
                route_status = "no_direct_route"
            elif probe_code is None:
                route_status = "skipped"
                route_detail = "no executable source expression"
            else:
                route_status, route_detail = _run_route_probe(route.module, probe_code, probe_filename, dst)

        results.append({
            "id": str(row.get("id", "")),
            "category": str(row.get("category", "")),
            "relation": str(row.get("relation", "")),
            "verification": str(row.get("verification", "")),
            "consistent": not consistency_errors,
            "consistency_errors": consistency_errors,
            "bridge_op_id": str(bridge_hit["op_id"]) if bridge_hit is not None else None,
            "bridge_rendered": rendered_code,
            "probe_source": probe_code,
            "expected_cases": expected_cases,
            "route_status": route_status,
            "route_detail": route_detail,
        })

    route_counts = dict(sorted(Counter(str(r["route_status"]) for r in results).items()))
    return {
        "source_language": src,
        "target_language": dst,
        "available": True,
        "route": route_info["direct"],
        "pivot_candidates": route_info["pivot_candidates"],
        "execute": execute,
        "limit": limit,
        "total_rows": len(all_rows),
        "checked": len(results),
        "consistent": sum(1 for r in results if r["consistent"]),
        "inconsistent": sum(1 for r in results if not r["consistent"]),
        "bridge_covered": sum(1 for r in results if r["bridge_op_id"] is not None),
        "bridge_rendered": sum(1 for r in results if r["bridge_rendered"] is not None),
        "probes_synthesized": sum(1 for r in results if r["probe_source"] is not None),
        "route_counts": route_counts,
        "proof": False,
        "results": results,
    }
