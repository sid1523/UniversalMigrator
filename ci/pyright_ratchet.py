"""Pyright ratchet: fail if any file gains errors of a rule over the recorded baseline."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Which optional packages are installed decides these, not the code.
IGNORED_RULES = frozenset({"reportMissingImports", "reportMissingModuleSource"})


def count_errors(items: list[dict], root: Path = ROOT) -> dict[str, int]:
    """Count Pyright errors by ``file:rule``, with paths from the repository root."""
    counts: Counter[str] = Counter()
    for item in items:
        rule = str(item.get("rule") or "error")
        if item.get("severity") == "error" and rule not in IGNORED_RULES:
            path = Path(item["file"])
            name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
            counts[f"{name}:{rule}"] += 1
    return dict(sorted(counts.items()))


def run_pyright(jobs: int) -> list[dict]:
    """Every diagnostic of the project's own configuration."""
    exe = shutil.which("pyright")
    if exe is None:
        raise RuntimeError("pyright is not installed")
    cmd = [exe, "--project", str(ROOT / "ci" / "pyrightconfig.json"), "--outputjson", "--threads", str(jobs)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"pyright failed ({proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)["generalDiagnostics"]


def main(argv: list[str] | None = None) -> int:
    """Compare with the baseline, or write a new one with ``--update``."""
    parser = argparse.ArgumentParser(prog="pyright_ratchet", description=__doc__)
    parser.add_argument("baseline", type=Path, help="Path to baseline JSON file")
    parser.add_argument("--update", action="store_true", help="Write current counts as the new baseline")
    parser.add_argument("--from-json", type=Path, help="Read Pyright's JSON output instead of running it")
    parser.add_argument("--jobs", type=int, default=4, help="Pyright processes (default 4)")
    args = parser.parse_args(argv)

    if args.from_json is not None:
        items = json.loads(args.from_json.read_text(encoding="utf-8"))["generalDiagnostics"]
    else:
        items = run_pyright(args.jobs)
    current = count_errors(items)
    total = sum(current.values())
    if args.update:
        args.baseline.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"updated pyright baseline ({total} errors)")
        return 0

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    worse = [(key, baseline.get(key, 0), count) for key, count in current.items() if count > baseline.get(key, 0)]
    for key, before, now in worse:
        print(f"pyright regression {key}: {before} -> {now}", file=sys.stderr)
    if worse:
        return 1
    print(f"pyright ratchet ok ({total} errors; {sum(baseline.values()) - total} resolved vs baseline)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
