"""Lint ratchet: fail if per-rule diagnostic counts exceed the recorded baseline."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

DEFAULT_PATHS = ("compiler_pipeline", "repository_engine", "universal_migrator", "adapter_catalogs")
DEFAULT_IGNORE = (
    "COM812", "D206", "D300", "E111", "E114", "E117", "E501",
    "ISC001", "ISC002", "Q000", "Q001", "Q002", "Q003", "W191",
)


def count_ruff_codes(items: list[dict]) -> dict[str, int]:
    """Count Ruff JSON diagnostics by rule code."""
    counts: Counter[str] = Counter()
    for item in items:
        code = item.get("code")
        if code:
            counts[str(code)] += 1
    return dict(sorted(counts.items()))


def compare_counts(current: dict[str, int], baseline: dict[str, int]) -> list[tuple[str, int, int]]:
    """Return (code, baseline_count, current_count) tuples where current exceeds baseline."""
    regressions: list[tuple[str, int, int]] = []
    for code, count in sorted(current.items()):
        base = baseline.get(code, 0)
        if count > base:
            regressions.append((code, base, count))
    return regressions


def run_ruff_json(paths: tuple[str, ...] = DEFAULT_PATHS) -> list[dict]:
    cmd = [
        "ruff", "check", "--select", "ALL",
        "--ignore", ",".join(DEFAULT_IGNORE),
        "--output-format", "json",
        *paths,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed ({proc.returncode}): {proc.stderr}")
    raw = proc.stdout.strip()
    return json.loads(raw) if raw else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lint_ratchet", description=__doc__)
    parser.add_argument("baseline", type=Path, help="Path to baseline JSON file")
    parser.add_argument("--update", action="store_true", help="Write current counts as the new baseline")
    parser.add_argument("--from-json", type=Path, help="Read pre-generated ruff JSON output instead of running ruff")
    args = parser.parse_args(argv)

    if args.from_json is not None:
        items = json.loads(args.from_json.read_text(encoding="utf-8"))
    else:
        items = run_ruff_json()
    current = count_ruff_codes(items)

    if args.update:
        args.baseline.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"updated lint baseline ({sum(current.values())} total diagnostics across {len(current)} rules)")
        return 0

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    regressions = compare_counts(current, baseline)
    if regressions:
        for code, base, cur in regressions:
            print(f"lint regression {code}: {base} -> {cur} (+{cur - base})", file=sys.stderr)
        return 1
    improved = sum(max(0, baseline.get(c, 0) - current.get(c, 0)) for c in baseline)
    print(f"lint ratchet ok ({sum(current.values())} total; {improved} resolved vs baseline)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
