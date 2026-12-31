"""Deterministic oracle for python-semver/python-semver (commit 5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a).

Usage:
    python semver_oracle.py PATH_TO_EXTRACTED_SRC_DIR OUT_JSON
"""
from __future__ import annotations

import json
from pathlib import Path
import sys


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: semver_oracle.py SRC_DIR OUT_JSON")
    src_dir = Path(sys.argv[1]).resolve()
    out_path = Path(sys.argv[2]).resolve()
    sys.path.insert(0, str(src_dir))

    import semver
    from semver import Version

    cases: list[dict] = []

    def add(op: str, inp, fn) -> None:
        row: dict = {"op": op, "input": inp}
        try:
            row["expected"] = fn()
        except Exception as exc:
            row["error"] = type(exc).__name__
            row["message"] = str(exc)
        cases.append(row)

    # 1. Parsing (strict and optional_minor_and_patch)
    parse_inputs = [
        "0.0.0",
        "1.2.3",
        "10.20.30",
        "1.2.3-alpha",
        "1.2.3-alpha.1",
        "1.2.3-0.3.7",
        "1.2.3-x.7.z.92",
        "1.2.3-x-y-z.--",
        "1.2.3+20130313144700",
        "1.2.3-beta+exp.sha.5114f85",
        "1.2.3+21AF26D3----117B344092BD",
        "1.0.0-alpha.0valid",
        # Invalid SemVer 2.0.0 strings
        "",
        "1",
        "1.2",
        "1.2.3.4",
        "01.2.3",
        "1.02.3",
        "1.2.03",
        "1.2.3-01",
        "1.2.3-",
        "1.2.3+",
        "1.2.3-alpha..1",
        "1.2.3+build..1",
        "v1.2.3",
        "1.2.3-alpha_beta",
        " 1.2.3",
    ]
    for s in parse_inputs:
        add("is_valid", s, lambda s=s: Version.is_valid(s))
        add("parse", s, lambda s=s: list(Version.parse(s).to_tuple()))
        add("parse_str", s, lambda s=s: str(Version.parse(s)))
        add("parse_dict", s, lambda s=s: Version.parse(s).to_dict())

    for s in ["1", "1.2", "1.2.3", "1-alpha", "1.2+build", "01", ""]:
        add("parse_optional", s, lambda s=s: str(Version.parse(s, optional_minor_and_patch=True)))

    # 2. Precedence & comparison (SemVer 2.0.0 section 11)
    pairs = [
        ("1.0.0", "2.0.0"),
        ("2.0.0", "2.1.0"),
        ("2.1.0", "2.1.1"),
        ("1.0.0-alpha", "1.0.0"),
        ("1.0.0-alpha", "1.0.0-alpha.1"),
        ("1.0.0-alpha.1", "1.0.0-alpha.beta"),
        ("1.0.0-alpha.beta", "1.0.0-beta"),
        ("1.0.0-beta", "1.0.0-beta.2"),
        ("1.0.0-beta.2", "1.0.0-beta.11"),
        ("1.0.0-beta.11", "1.0.0-rc.1"),
        ("1.0.0-rc.1", "1.0.0"),
        ("1.0.0-1", "1.0.0-alpha"),
        ("1.0.0-alpha.1", "1.0.0-alpha.01a"),
        ("1.0.0+20130313144700", "1.0.0+21AF26D3"),
        ("1.0.0-alpha+build.1", "1.0.0-alpha+build.2"),
        ("1.0.0-0", "1.0.0-00a"),
        ("10.0.0", "2.0.0"),
        ("0.0.0", "0.0.0"),
    ]
    for a, b in pairs:
        add("compare", [a, b], lambda a=a, b=b: Version.parse(a).compare(b))
        add("compare_rev", [b, a], lambda a=a, b=b: Version.parse(b).compare(a))
        add("eq", [a, b], lambda a=a, b=b: Version.parse(a) == Version.parse(b))
        add("lt", [a, b], lambda a=a, b=b: Version.parse(a) < Version.parse(b))

    # 3. Bumping & finalize & next_version
    bump_inputs = [
        "0.0.0",
        "1.2.3",
        "1.2.3-alpha",
        "1.2.3-alpha.1",
        "1.2.3-alpha.9+build.5",
        "1.2.3+build.1",
        "1.2.3+build.001",
    ]
    for s in bump_inputs:
        v = Version.parse(s)
        add("bump_major", s, lambda v=v: str(v.bump_major()))
        add("bump_minor", s, lambda v=v: str(v.bump_minor()))
        add("bump_patch", s, lambda v=v: str(v.bump_patch()))
        add("bump_prerelease", s, lambda v=v: str(v.bump_prerelease()))
        add("bump_build", s, lambda v=v: str(v.bump_build()))
        add("finalize_version", s, lambda v=v: str(v.finalize_version()))

    add("bump_prerelease_token", ["1.2.3", "alpha"], lambda: str(Version.parse("1.2.3").bump_prerelease("alpha")))
    add("bump_build_token", ["1.2.3", "exp"], lambda: str(Version.parse("1.2.3").bump_build("exp")))
    add("next_version_major", "1.2.3-rc.1", lambda: str(Version.parse("1.2.3-rc.1").next_version("major")))
    add("next_version_minor", "1.2.3-rc.1", lambda: str(Version.parse("1.2.3-rc.1").next_version("minor")))
    add("next_version_patch", "1.2.3-rc.1", lambda: str(Version.parse("1.2.3-rc.1").next_version("patch")))
    add("next_version_patch_final", "1.2.3", lambda: str(Version.parse("1.2.3").next_version("patch")))
    add("next_version_pre", "1.2.3", lambda: str(Version.parse("1.2.3").next_version("prerelease")))
    add("next_version_pre_custom", ["1.2.3-rc.1", "alpha"], lambda: str(Version.parse("1.2.3-rc.1").next_version("prerelease", "alpha")))
    add("next_version_invalid", ["1.2.3", "bogus"], lambda: str(Version.parse("1.2.3").next_version("bogus")))

    # 4. Matching
    match_cases = [
        ("1.2.3", ">=1.0.0"),
        ("1.2.3", "<=1.2.3"),
        ("1.2.3", "==1.2.3"),
        ("1.2.3", "!=1.2.4"),
        ("1.2.3", ">1.2.3"),
        ("1.2.3", "<1.2.3"),
        ("1.2.3+b1", "==1.2.3+b2"),
        ("1.2.3-alpha.1", ">=1.2.3-alpha"),
        ("1.2.3-alpha.1", "<1.2.3"),
        ("1.2.3", "1.2.3"),
        ("1.2.3", "~=1.2.3"),
        ("1.2.3", ">=notaversion"),
    ]
    for ver, expr in match_cases:
        add("match", [ver, expr], lambda ver=ver, expr=expr: Version.parse(ver).match(expr))

    # 5. Replace
    add("replace_minor", "1.2.3-rc.1+b1", lambda: str(Version.parse("1.2.3-rc.1+b1").replace(minor=9)))
    add("replace_clear_pre", "1.2.3-rc.1+b1", lambda: str(Version.parse("1.2.3-rc.1+b1").replace(prerelease=None)))
    add("replace_neg_major", "1.2.3", lambda: str(Version.parse("1.2.3").replace(major=-1)))

    # 6. Constructor validation & direct numeric accessors
    add("ctor_neg_patch", [1, 2, -1], lambda: str(Version(1, 2, -1)))
    add("ctor_default", [], lambda: str(Version(0)))

    payload = {
        "library": "python-semver/python-semver",
        "version": semver.__version__,
        "commit": "5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a",
        "archive_sha256": "d9513b9a98b1ea6f227ee66f8cbfae8c5fd86523ddaff488f9cd6c54b77e73bf",
        "directions": ["python->cpp", "python->rust"],
        "python": sys.version.split()[0],
        "case_count": len(cases),
        "cases": cases,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} python-semver {semver.__version__} cases to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
