"""Translate the everyday programs in ``benchmarks/routes`` to every other language and compare what they print.

Each program is run in its own language first; that output is the expected result. Outcomes: ``match``,
``wrong`` (runs, prints something else), ``no-build`` and ``rejected`` (the reason is recorded).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compiler_pipeline.oracle_tools import observe_program  # noqa: E402
from universal_migrator.uir.pipeline import LANGS, migrate_source  # noqa: E402

PROGRAMS = Path(__file__).resolve().parent / "routes"


def translate(job):
    lang, name, source, target = job
    try:
        return "", migrate_source(source, lang, target, use_cache=False)
    except (ValueError, RecursionError) as error:
        return "rejected", " ".join(str(error).split())[:300]
    except Exception as error:  # a crash is a defect of the translator, reported as its own outcome
        return "crash", f"{type(error).__name__}: {error}"[:300]


def observe(job):
    code, lang = job
    try:
        return observe_program(code, lang)
    except RuntimeError as error:
        return str(error)[:600]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="sources", action="append", choices=LANGS)
    parser.add_argument("--to", dest="targets", action="append", choices=LANGS)
    parser.add_argument("--program", action="append")
    parser.add_argument("--no-run", action="store_true", help="only translate; accepted programs are not run")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("-o", type=Path, help="write every outcome as JSON")
    parser.add_argument("--keep", type=Path, help="write translated programs into this directory")
    args = parser.parse_args(argv)
    programs = [(p.parent.name, p.stem, p.read_text(encoding="utf-8")) for p in sorted(PROGRAMS.glob("*/*.*"))
                if (not args.sources or p.parent.name in args.sources) and (not args.program or p.stem in args.program)]
    jobs = [(*p, t) for p in programs for t in args.targets or LANGS if t != p[0]]
    with ProcessPoolExecutor(args.workers) as pool:
        translated = list(pool.map(translate, jobs, chunksize=4))
    results = {job[:2] + job[3:]: outcome for job, outcome in zip(jobs, translated)}
    accepted = [key for key, (status, _) in results.items() if not status]
    if args.keep:
        for key in accepted:
            path = args.keep / f"{key[0]}-{key[1]}.{key[2]}.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(results[key][1], encoding="utf-8")
    if not args.no_run:
        with ThreadPoolExecutor(args.workers) as pool:
            expected = dict(zip([p[:2] for p in programs], pool.map(observe, [(p[2], p[0]) for p in programs])))
            for key, value in expected.items():
                if isinstance(value, str) or value[0]:
                    raise SystemExit(f"{key} does not run in its own language: {value}")
            for key, seen in zip(accepted, pool.map(observe, [(results[k][1], k[2]) for k in accepted])):
                if isinstance(seen, str):
                    results[key] = "no-build", seen
                elif seen[:2] == expected[key[:2]][:2]:
                    results[key] = "match", ""
                else:
                    results[key] = "wrong", repr(seen)[:600]
    else:
        for key in accepted:
            results[key] = "accepted", ""
    table = defaultdict(Counter)
    for (source, _, target), (status, _) in results.items():
        table[source][status] += 1
    for source, counts in table.items():
        print(f"{source:11}", dict(counts))
    print("all        ", dict(sum(table.values(), Counter())), "of", len(results))
    reasons = defaultdict(set)
    for (source, name, target), (status, detail) in results.items():
        if status in ("rejected", "crash"):
            reasons[source, re.sub(r"(line |:)\d+(:\d+)?", r"\1N", detail)[:170]].add((name, target))
        elif status in ("wrong", "no-build"):
            print(status, source, name, target, detail[:300])
    for (source, reason), where in sorted(reasons.items(), key=lambda item: (item[0][0], -len(item[1]))):
        print(f"{len(where):3} {source:10} {'/'.join(sorted({n for n, _ in where}))}: {reason}")
    if args.o:
        args.o.write_text(json.dumps([{"from": s, "program": n, "to": t, "outcome": o, "detail": d}
                                      for (s, n, t), (o, d) in results.items()], indent=1), encoding="utf-8")
    return int(any(status in ("wrong", "no-build", "crash") for status, _ in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
