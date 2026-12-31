# Migration Dossier: `python-semver` (Python → C++ and Rust)

> **Inspection scope:** The upstream `python-semver/python-semver` source checkout (`benchmark-cache/`) is **not present** inside `<repo>`, and no downloads were performed. All facts below come strictly from readable files in `<repo>`. Anything requiring the upstream checkout is explicitly marked **`not inspected`**.

## Identification

- **Repository:** `python-semver/python-semver` (from `benchmarks/real_codebases/python-medium.json`)
- **Pinned commit:** `5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a` (`python-medium.json`, `validation/corpus-64.csv`, `validation/v016-entries.json`)
- **Pinned archive SHA-256:** `d9513b9a98b1ea6f227ee66f8cbfae8c5fd86523ddaff488f9cd6c54b77e73bf` (`python-medium.json`)
- **Selected benchmark entry:** `src/semver/version.py` (`python-medium.json`)
- **Entry file SHA-256 (`validation/v016-entries.json`):** `0ed9ad51e7a56f205373c39148a02ed2125d24b04c6866dfe67b41729babee2e`
- **Target routes:** Python → C++17 (`umig universal ... --to cpp`) and Python → Rust (`umig universal ... --to rust`)

## Size

- **Files counted by UIR scan:** `7` Python files in `validation/corpus-64.csv` (3 valid before and final, 2 with counted code, 0 entry passes).
- **Lines of code / byte size / total file count (including tests and docs):** **not inspected**.

## Licence

- **Upstream licence text / `LICENSE.txt` / package metadata:** **not inspected** (upstream archive not present in `<repo>`). Verify directly from the target checkout before redistributing any translated output.

## Language Features (Verified vs Not Inspected)

Verified from readable repo diagnostics (`validation/corpus-64.csv`, `validation/v016-entries.json`, `PYTHON_MEDIUM.md`, `CORPUS_ENGINE_PASS.md`):
- **Non-identifier test filename:** `tests/test_max-min.py` triggered `Invalid Python module path tests/test_max-min.py` in whole-repository discovery (`PYTHON_MEDIUM.md` line 11).
- **Dotted standard-library import:** `src/semver/__main__.py:13:15` triggered `unsupported dotted standard-library import (at '<nl>')` (`validation/corpus-64.csv`).
- **Unsupported `FunctionDef` form in `src/semver/version.py`:** `version:52:5` triggered `ValueError: version:52:5: unsupported Python FunctionDef` (`validation/corpus-64.csv`, `validation/v016-entries.json`). (Exact syntax on line 52 — e.g., decorator, keyword-only args, type annotations, overload, or docstring — is **not inspected**.)
- **Class API (`Version`):** `python_medium.py` line 124 invokes `semver.Version(a, b, c).compare(semver.Version(x, y, z))`, confirming a `Version` class with constructor and `.compare(...)` method (tested up to `2**40` in major version).
- **CPython-embedded build:** `CORPUS_ENGINE_PASS.md` line 35 reports `python-semver` contributed to `--cython-script` embedded builds without a declared execution workload.
- **Full Python syntax inventory (regex, `@classmethod`/`@staticmethod`/`@property`, dunder comparison methods, exceptions, `NamedTuple`/`dataclass`, f-strings, CLI `argparse`, prerelease/build parsing):** **not inspected**.

## Library Calls Used (Verified vs Not Inspected)

- **Exact stdlib/third-party import list and call sites in `src/semver/`:** **not inspected** (upstream source not present in `<repo>`).
- **Known from `corpus-64.csv`:** At least one dotted standard-library import exists in `src/semver/__main__.py:13`.

## Test Setup

- **Upstream test suite configuration (`pyproject.toml` / `pytest` / `tox` / test file count):** **not inspected**.
- **What repository docs confirm:**
  - `tests/test_max-min.py` exists (`PYTHON_MEDIUM.md` line 11) and breaks discovery due to `-` in filename.
  - `benchmarks/real_codebases/python_medium.py` lines 114–124 test only the adapted 3-integer `compare(a, b, c, x, y, z)` function across `7 × 7 = 49` pairs of triples (`(0,0,0)`, `(0,9,100)`, `(1,0,0)`, `(1,0,5)`, `(1,2,0)`, `(2,0,0)`, `(2**40,0,0)`), matching across all 5 targets in the legacy-rich benchmark (`PYTHON_MEDIUM.md` line 28).
  - No declared CLI execution workload existed for `python-semver` in `CORPUS_ENGINE_PASS.md` line 35.

## Likely Blockers (Python → C++ and Rust)

1. **`umig universal` entry failure at `src/semver/version.py:52:5`:** Rejected immediately before emission with `ValueError: version:52:5: unsupported Python FunctionDef` (`validation/v016-entries.json`). This must be diagnosed on the upstream file and supported (or explicitly scoped) first.
2. **Discovery blockers:** `tests/test_max-min.py` (hyphen in filename) and `src/semver/__main__.py:13:15` (dotted stdlib import). Use explicit `--entry` rather than whole-repository discovery.
3. **Python arbitrary-precision integers vs 64-bit signed targets:** `docs/UNIVERSAL.md` lines 90 and 176 state `umig universal` Python → C++17 and Rust restrict integers to signed 64-bit (overflow stops C++ and Rust output). Note `python_medium.py` already probes `2**40`, and real SemVer specs allow arbitrary-length numeric identifiers — if numeric identifiers exceed `i64::MAX`, C++/Rust must either refuse or use big-integer representation.
4. **Classes, methods, dunder operators, and properties:** `Version(a, b, c).compare(...)` is object-oriented; C++17 and Rust have very different models for inheritance/subclassing, operator overloading (`<`, `==`), hashing, string representation, and mutability/aliasing (`docs/UNIVERSAL.md` lines 84–85: mutating shared objects is refused for C++ and Rust when two names can alias a mutable value).
5. **Text/regex/parsing/formatting semantics (general Python → C++/Rust caveats from `docs/UNIVERSAL.md`):**
   - Unicode code-point indexing vs UTF-8 byte indexing in Rust/C++ (`docs/UNIVERSAL.md` lines 89, 176).
   - Python string slicing/negative indices and `ValueError`/`TypeError` exceptions vs C++ exceptions / Rust `Result` or panic (`docs/UNIVERSAL.md` line 88).
   - `re` vs C++ `<regex>` / Rust regex crates (whether `python-semver` uses `re` is **not inspected**).
   - Python `dict` insertion order vs C++ `std::unordered_map` / Rust `HashMap` (`docs/UNIVERSAL.md` line 83).
   - Sets, `sort(key=...)`, and decimal precision in f-strings are refused by `umig universal` (`docs/UNIVERSAL.md` line 87).
6. **Optional CLI / `src/semver/__main__.py`:** `argparse` and dotted stdlib imports are outside the core version model and should be deferred behind the library API.

## Suggested Migration Order

*(Order derived from verified engine behavior; finalize after inspecting all 7 files in `src/semver/`.)*

1. **Inspect upstream checkout first:** Read all 7 files, `LICENSE`, `pyproject.toml`, tests, and line 52 of `src/semver/version.py`; catalog exact imports, decorators, regexes, exceptions, and integer-width assumptions.
2. **Unblock `src/semver/version.py` frontend parsing:** Diagnose and support (or explicitly refuse by name) the construct at line 52:5 of `version.py`.
3. **Pure integer/tuple precedence core:** Expand beyond the existing `compare(a, b, c, x, y, z)` probe (`python_medium.py`) to full `Version` struct/class representation with explicit 64-bit bounds (or big-int refusal/support).
4. **Parsing, prerelease/build identifiers, and formatting:** Once inspected, map any regex/string ops explicitly, refusing unmodelled Unicode/regex differences by name.
5. **Comparison/equality/bump/match methods & error types:** Decide explicit C++ exception vs Rust `Result`/error-code ABI (noting `docs/UNIVERSAL.md` line 88 says current UIR stops programs with the target's own error).
6. **CLI (`__main__.py`):** Handle last (or keep separate from the library target `--library --export`).
7. **Target checks:** Run `umig universal ... --to cpp --check` and `--to rust --check`, and port `python-semver`'s upstream test cases into differential drivers comparing Python vs C++ vs Rust outputs (keeping `tests/test_max-min.py` outside `--repo-tree` discovery).
