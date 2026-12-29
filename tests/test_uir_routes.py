"""Programs of every language, translated to every other. What matched once has to keep matching, and nothing may print something else.

``python test_uir_routes.py`` measures again and writes ``validation/route-programs.json``.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size

HERE = Path(__file__).resolve().parents[1]
DATA = HERE / "validation" / "route-programs.json"
LANGS = {"c": "c", "cpp": "cpp", "cs": "csharp", "java": "java", "js": "javascript", "py": "python", "rs": "rust", "ts": "typescript"}
PROGRAMS = {p.name: (LANGS[p.suffix[1:]], p.read_text(encoding="utf-8")) for p in sorted((HERE / "benchmarks" / "unseen").iterdir()) if p.suffix[1:] in LANGS}


def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"small": {}, "matches": {}}


def compare(lang: str, source: str, target: str, want) -> str:
    try:
        code = migrate_source(source, lang, target, use_cache=False)
    except ValueError:
        return "refused"
    try:
        got = oracle.observe_program(code, target)
    except RuntimeError:
        return "does not compile"
    return "match" if got[:2] == want[:2] else "stops" if got[0] and want[1].startswith(got[1]) else "WRONG"


CASES = load()
ALL = {**PROGRAMS, **{name: tuple(v) for name, v in CASES["small"].items()}}


@pytest.mark.parametrize("name", sorted(CASES["matches"]))
def test_prints_the_same(name):
    lang, source = ALL[name]
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    want = oracle.observe_program(source, lang)
    targets = [t for t in CASES["matches"][name] if ready[t]]
    with ThreadPoolExecutor(pool_size(4)) as pool:
        got = list(pool.map(lambda t: compare(lang, source, t, want), targets))
    assert dict(zip(targets, got)) == dict.fromkeys(targets, "match")


def measure() -> None:
    chosen = PROGRAMS if "--unseen" in sys.argv else ALL
    want = {name: oracle.observe_program(source, lang) for name, (lang, source) in chosen.items()}
    jobs = [(name, t) for name, (lang, _) in chosen.items() for t in oracle.ALL_LANGS if t != lang]
    with ThreadPoolExecutor(pool_size(5)) as pool:
        found = list(pool.map(lambda j: compare(*ALL[j[0]], j[1], want[j[0]]), jobs))
    for group, names in (("unseen", PROGRAMS), ("small", CASES["small"])):
        if not names.keys() <= chosen.keys():
            continue
        kinds = [k for (name, _), k in zip(jobs, found) if name in names]
        print(group, len(names), "programs", len(kinds), "routes", {k: kinds.count(k) for k in sorted(set(kinds))})
    print(*[f"{name} -> {t}: {k}" for (name, t), k in zip(jobs, found) if k in ("WRONG", "stops", "does not compile")], sep="\n")
    CASES["matches"] |= {name: [t for (n, t), k in zip(jobs, found) if n == name and k == "match"] for name in chosen}
    CASES["matches"] = {name: ts for name, ts in CASES["matches"].items() if ts}
    DATA.write_text(json.dumps(CASES, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(measure())
