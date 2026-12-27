"""Zero-waste loaders for existing differential probes and cross-language library mappings."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Mapping

from repository_engine.trusted_tools import run

from .contract import RouteError

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBES_DIR = REPO_ROOT / "validation" / "probes" / "cases"
LIBRARY_MAPPINGS_DIR = REPO_ROOT / "validation" / "library_mappings"

_LANG_EXTS: dict[str, tuple[str, ...]] = {
    "java": (".java",),
    "python": (".py",),
    "csharp": (".cs",),
    "c": (".c",),
    "cpp": (".cpp", ".cc", ".cxx"),
    "rust": (".rs",),
    "javascript": (".js", ".mjs"),
    "typescript": (".ts",),
}


def load_probe_cases(language: str | None = None) -> list[Path]:
    """Return sorted probe case paths from ``validation/probes/cases/``."""
    if not PROBES_DIR.is_dir():
        return []
    if language is None:
        return sorted(p for p in PROBES_DIR.iterdir() if p.is_file())
    exts = _LANG_EXTS.get(language.lower(), ())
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


def find_tool(*names: str) -> str | None:
    """The first of ``names`` that is on PATH."""
    return next(filter(None, map(shutil.which, names)), None)


def observe(command: list[str], cwd: Path) -> tuple[int, bytes, bytes]:
    proc = run(command, cwd=cwd, timeout=20, max_output=4 * 1024 * 1024)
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
