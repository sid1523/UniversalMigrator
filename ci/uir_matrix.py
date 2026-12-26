"""Compile and execute all available distinct directions for the bundled addition fixture."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "tests"))
sys.path.insert(0, str(_ROOT))

from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
from test_uir import _SOURCES
from test_uir_projects import JS, TS, NODE, TSC, run
from universal_migrator.uir.pipeline import LANGS, migrate_source

SOURCES = {**_SOURCES, "javascript": JS, "typescript": TS}


def observe(code: str, lang: str):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        if lang == "csharp":
            (root / PROJECT_FILE).write_text(PROJECT_TEXT, encoding="utf-8")
            (root / "Program.cs").write_text(code, encoding="utf-8")
            build = subprocess.run(["dotnet", "build", PROJECT_FILE, "--nologo", "-o", "out", "-p:NuGetAudit=false"],
                                   cwd=root, capture_output=True, timeout=90)
            if build.returncode:
                raise ValueError((build.stdout + build.stderr).decode(errors="replace")[:1000])
            proc = subprocess.run(["dotnet", "out/UniversalMigrator.dll"], cwd=root,
                                  text=True, capture_output=True, timeout=15)
        else:
            proc = run(code, lang, root)
        return proc.returncode, proc.stdout, proc.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("-o", type=Path)
    args = parser.parse_args()
    available = {"python": True, "c": shutil.which("gcc"), "cpp": shutil.which("g++"),
                 "java": shutil.which("javac"), "rust": shutil.which("rustc"), "csharp": shutil.which("dotnet"),
                 "javascript": NODE, "typescript": NODE and TSC}
    pairs = [(src, dst) for src in LANGS for dst in LANGS if src != dst]
    observations = {}
    failures = {}
    for lang, source in SOURCES.items():
        if available[lang]:
            try:
                observed = observe(source, lang)
                if observed != (0, "42\n", ""):
                    raise ValueError(f"unexpected baseline {observed}")
                observations[lang] = observed
            except Exception as exc:
                failures[lang] = str(exc)[:1500]

    def compare(pair):
        src, dst = pair
        result = {"source": src, "target": dst, "status": "unavailable"}
        if not (available[src] and available[dst] and (src not in ("javascript", "typescript") or TSC)):
            return result
        if src in failures:
            return dict(result, status="baseline_failed", error=failures[src])
        try:
            code = migrate_source(SOURCES[src], src, dst, use_cache=False)
        except Exception as exc:
            return dict(result, status="rejected", error=str(exc)[:1500])
        try:
            actual = observe(code, dst)
        except subprocess.TimeoutExpired:
            return dict(result, status="timeout")
        except Exception as exc:
            return dict(result, status="build_failed", error=str(exc)[:1500])
        if actual != observations[src]:
            return dict(result, status="mismatch", observation=actual)
        return dict(result, status="matched")

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(compare, pairs))
    totals = Counter(row["status"] for row in rows)
    report = {"fixture": "add_one(41)", "directions": len(rows), "counts": dict(totals),
              "baseline_errors": failures, "results": rows}
    if args.o:
        args.o.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report if not args.o else report["counts"], indent=2))
    allowed = {"matched"} if args.require_all else {"matched", "unavailable"}
    return int(bool(failures or set(totals) - allowed or not totals["matched"]))


if __name__ == "__main__":
    raise SystemExit(main())
