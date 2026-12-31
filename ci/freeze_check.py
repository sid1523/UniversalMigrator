"""P0 freeze guard: fail on new languages, version/round-suffixed modules, or new IR engines."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FROZEN_CORE_LANGS = frozenset({"python", "c", "cpp", "java", "rust", "csharp"})
FROZEN_UNIVERSAL_LANGS = FROZEN_CORE_LANGS | frozenset({"javascript", "typescript"})
FROZEN_IR_SCHEMAS = frozenset({
    "scalar-mir-v1",
    "scalar-mir-v2",
    "umig-lir-v1",
    "umig-ir-verification-v1",
})
SUFFIX_PATTERN = re.compile(r".*(_round\d+|_v\d{2,}|_pass\d+)\.py$")
IR_SCHEMA_PATTERN = re.compile(r".*-(ir|mir|lir)-.*")
SKIP_DIRS = frozenset({".git", ".venv", "build", "dist", "__pycache__", "benchmark-cache", "ci-results"})

LEGACY_PORTABLE_MAX_LINES = 3535
LEGACY_PORTABLE_FILES = (
    "universal_migrator/legacy/workspace.py",
    "universal_migrator/legacy/discover.py",
    "universal_migrator/legacy/project.py",
    "universal_migrator/legacy/portable_argparse.py",
    "universal_migrator/legacy/portable_cli_algorithms.py",
    "universal_migrator/legacy/portable_collections.py",
    "universal_migrator/legacy/portable_files.py",
    "universal_migrator/legacy/portable_inference.py",
    "universal_migrator/legacy/portable_library.py",
    "universal_migrator/legacy/portable_regex.py",
    "universal_migrator/portable.py",
    "universal_migrator/emit/portable.py",
)

# Existing historical files present at v0.16.0. Entries may be removed as they are folded in P1.
FROZEN_SUFFIXED_FILES = frozenset({
    "benchmarks/capability_expansion_round2.py",
    "benchmarks/capability_expansion_round3.py",
    "benchmarks/framework_round5.py",
    "benchmarks/repository_stream3_pass2.py",
    "benchmarks/repository_stream3_pass3.py",
    "benchmarks/repository_stream3_pass4.py",
    "tests/test_audit_v14.py",
    "tests/test_capability_expansion_round2.py",
    "tests/test_capability_expansion_round3.py",
    "tests/test_framework_round5.py",
    "tests/test_framework_round6.py",
    "tests/test_framework_round7.py",
    "tests/test_framework_round8.py",
    "tests/test_repository_engine_pass2.py",
    "tests/test_repository_engine_pass3.py",
    "tests/test_repository_engine_pass4.py",
})


def check_freeze(root: Path, *, check_imports: bool = True) -> list[str]:
    """Return a list of P0 freeze violations found under root."""
    violations: list[str] = []
    root_path = Path(root)

    if check_imports:
        import migrator
        from universal_migrator.schemas import SCHEMAS
        from universal_migrator.uir.pipeline import LANGS as UIR_LANGS

        if frozenset(migrator.LANGS) != FROZEN_CORE_LANGS:
            violations.append(
                f"migrator.LANGS changed from frozen 6 languages: {sorted(migrator.LANGS)}"
            )
        if frozenset(migrator.UNIVERSAL_LANGS) != FROZEN_UNIVERSAL_LANGS:
            violations.append(
                f"migrator.UNIVERSAL_LANGS changed from frozen 8 languages: {sorted(migrator.UNIVERSAL_LANGS)}"
            )
        if frozenset(UIR_LANGS) != FROZEN_UNIVERSAL_LANGS:
            violations.append(
                f"universal_migrator.uir.pipeline.LANGS changed from frozen 8 languages: {sorted(UIR_LANGS)}"
            )
        ir_schemas = {name for name in SCHEMAS if IR_SCHEMA_PATTERN.match(name)}
        extra_ir = sorted(ir_schemas - FROZEN_IR_SCHEMAS)
        if extra_ir:
            violations.append(f"new IR engine schemas added during freeze: {', '.join(extra_ir)}")

    for py_file in sorted(root_path.rglob("*.py")):
        rel = py_file.relative_to(root_path)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if SUFFIX_PATTERN.match(py_file.name):
            rel_posix = rel.as_posix()
            if rel_posix not in FROZEN_SUFFIXED_FILES:
                violations.append(f"new version/round/pass-suffixed module forbidden during freeze: {rel_posix}")

    legacy_lines = 0
    for rel_str in LEGACY_PORTABLE_FILES:
        lp = root_path / rel_str
        if lp.is_file():
            legacy_lines += len(lp.read_text(encoding="utf-8").splitlines())
    if legacy_lines > LEGACY_PORTABLE_MAX_LINES:
        violations.append(
            f"legacy portable line count grew beyond freeze cap: {legacy_lines} > {LEGACY_PORTABLE_MAX_LINES}"
        )

    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--files-only", action="store_true", help="Skip language and IR schema import checks")
    args = parser.parse_args(argv)
    violations = check_freeze(args.root, check_imports=not args.files_only)
    if violations:
        for msg in violations:
            print(f"FREEZE VIOLATION: {msg}", file=sys.stderr)
        return 1
    print("P0 freeze check passed: 8 frozen languages, no new IR engines, no new suffixed modules.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
