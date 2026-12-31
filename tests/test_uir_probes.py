"""Small programs that once printed something else in another language.

Each target has to print what the source prints, or be refused, or stop while it runs. It may never print something else."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

CASES = sorted((Path(__file__).resolve().parents[1] / "validation" / "probes" / "cases").iterdir())
LANGUAGES = {".c": "c", ".py": "python", ".java": "java", ".cs": "csharp", ".rs": "rust", ".mjs": "javascript"}
# The programs where some targets stop, though the source goes on: whole numbers of more than 64 bits, and letters or blanks other than ASCII.
STOPS = {"python_abs", "python_alpha", "python_digit", "python_floatint", "python_int", "python_split", "python_upper", "python_whitespace", "csharp_char"}


def _code(result) -> str:
    return result if isinstance(result, str) else result.code


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.stem)
def test_never_prints_something_else(case):
    source = LANGUAGES[case.suffix]
    text = case.read_text(encoding="utf-8")
    ready = oracle.available_toolchains()
    if not ready[source]:
        pytest.skip(f"cannot run {source} here")
    exit_code, expected, _ = oracle.observe_program(text, source)

    def run(target):
        try:
            code = _code(migrate_source(text, source, target, use_cache=False))
        except ValueError:
            return None   # refused
        return oracle.observe_program(code, target)[:2]

    targets = [t for t in oracle.ALL_LANGS if t != source and ready[t]]
    with ThreadPoolExecutor(2) as pool:
        for target, found in zip(targets, pool.map(run, targets)):
            if found is None:
                continue
            if found[0] and (exit_code or case.stem in STOPS):
                assert expected.startswith(found[1]), target
            else:
                assert (bool(found[0]), found[1]) == (bool(exit_code), expected), target
