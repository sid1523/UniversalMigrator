# Phase 7 Review — `py-migrate` on Whole-Program Types (`py_direct`)

- **Branch / Worktree:** `feat/v1.0` (`C:/Siddarth/umig-v1`, branched from `release/v0.18.0` at `84ac6bb`)
- **Commit range:** `84ac6bb..00c0fd4` (9 commits)
  - `465e621` `feat(py-direct): import initial uncommitted prototype unchanged`
  - `a8b534c` `fix(py-direct): fix 7 known bugs and add CPython vs Node regression tests`
  - `c6a3c9b` `feat(py-direct): explicitly refuse eval/exec/introspection and monkey-patching`
  - `8cdf95a` `feat(py-direct): add direct C++17 emitter and standalone py_rt.hpp runtime`
  - `066f438` `feat(py-direct): add direct Rust 2021 emitter (#![forbid(unsafe_code)]) and py_rt.rs`
  - `05f22f4` `feat(py-direct): wire rust/cpp targets, fix prelude order, print order, IntEnum, total_ordering`
  - `5cce865` `feat(py-direct): add pure-Python base64, hashlib (sha256/sha1/md5), and json.dumps`
  - `f8bc2f0` `fix(py-direct): evaluate RHS before subscript and attribute assignment targets`
  - `00c0fd4` `feat(py-direct): add pure-Python re.escape and pathlib helpers`

## What Works

1. **7 known prototype bugs fixed + regression tests** (`tests/test_py_direct_bugs.py`, 10/10 passing):
   - `bytes` keys in `dict`, `set`, and nested inside `tuple` (`py_key` in `py_rt.ts`, prefixed to prevent `str`/`bytes`/`tuple` collisions)
   - `'abc'.count('', 10) == 0` (and clamped slice bounds matching CPython)
   - `round(-0.0, -1)` preserves `-0.0` sign
   - `@final` and `@unique` keep class attributes (`hasattr(cls, "data") or cls.row is not None` instead of `bool(cls.node.decorator_list)`)
   - `f'{False:>6}'` prints `'     0'` (empty format spec prints `'True'`/`'False'`, non-empty delegates to `int`)
   - `[nan] == [nan]` returns `True` inside containers via `py_item_eq` while keeping direct `nan == nan` as `False`
   - `Walker.nested_functions` and `Walker.lambdas` moved from class attributes to instance attributes; `py_hash` replaced `return 0n` with deterministic 64-bit hashing; `py_input` falls back to `require("fs")` when `process.getBuiltinModule` is absent (pre-Node 22.3)
   - Plus **RHS-before-LHS evaluation order fix** (`f8bc2f0`) caught by fuzzing (`oracle_data.py` seed 166): `store()` now evaluates RHS before subscript and attribute target expressions.
2. **Phase 7.1 typed frontend refusals** (`tests/test_py_direct_frontend.py`):
   - Explicit `Unsupported` refusals for `eval`, `exec`, `compile`, `__import__`, `setattr`, `delattr`, `getattr`, `globals`, `locals`, `vars`.
   - Explicit `Unsupported` refusals for monkey-patching class methods, dunder attributes, and undeclared class attributes (while allowing declared class attribute mutation like `Counter.count += self.step`).
   - Classes, inheritance, `super()`, `@dataclass` (`frozen`, `order`, `field`, `__post_init__`), exceptions (`try`/`except`/`finally`), closures (`nonlocal`), generators (JS/TS), `IntEnum`, `@total_ordering`.
3. **Phase 7.2 direct Rust 2021 emitter** (`compiler_pipeline/py_direct/rust.py`, `runtime/py_rt.rs`, `tests/test_py_direct_rust.py`):
   - Emits standalone `#![forbid(unsafe_code)]` Rust 2021 with zero external crates, checked `i64` arithmetic trapping exit `70` on overflow, `BTreeMap`-indexed insertion-ordered `PyDict`/`PySet`, `Result<T, PyErr>` exceptions, single-inheritance root enums.
   - `10 passed, 4 subtests passed` including all 4 `benchmarks/regression_holdout_v1/python/*.py` programs matching CPython byte-for-byte.
4. **Phase 7.3 direct C++17 emitter** (`compiler_pipeline/py_direct/cpp.py`, `runtime/py_rt.hpp`, `tests/test_py_direct_cpp.py`):
   - Emits standalone deterministic C++17 (`g++ -std=c++17 -O1`/`-O2`) with checked `int64_t` arithmetic trapping exit `70`, exact `PyBigUint` `round()`/`format()`, insertion-ordered `PyDict`, RAII `finally`, virtual inheritance.
   - `10 passed` including all 4 `benchmarks/regression_holdout_v1/python/*.py` programs matching CPython byte-for-byte.
5. **Phase 7.4 standard library** (`tests/test_py_direct_stdlib.py`):
   - Cross-target (JavaScript, Rust 2021, C++17) byte-for-byte match vs CPython for:
     - `itertools` (`combinations`, `permutations`, `pairwise`, `product`, `combinations_with_replacement`) unlocked by registering `PRELUDE` AST nodes in `Builder.order`
     - `print()` left-to-right argument evaluation order before `str()`
     - `enum.IntEnum` and `functools.total_ordering`
     - `base64` (`b64encode`, `b64decode`, `urlsafe_b64encode`, `urlsafe_b64decode`)
     - `hashlib` (`sha256`, `sha1`, `md5` `.hexdigest()` and `.digest()`)
     - `json.dumps` (scalars, `None`, `list`, `tuple`, `dict[str, V]`)
     - `re.escape`

## Commands & Measured Output

- **Targeted unit/differential tests:**
  - `python -m pytest -n 1 tests/test_py_direct_bugs.py` -> `10 passed in 6.42s`
  - `python -m pytest -n 2 tests/test_py_direct_frontend.py tests/test_py_direct_bugs.py` -> `15 passed in 5.03s` (prior to RHS-before-LHS test addition)
  - `python -m pytest -n 1 tests/test_py_direct_cpp.py -v` -> `10 passed in 75.26s`
  - `python -m pytest -n 1 tests/test_py_direct_rust.py -v` -> `10 passed, 4 subtests passed in 58.60s`
  - `python -m pytest -n 1 tests/test_py_direct_stdlib.py -k json_dumps -v` -> `1 passed, 3 subtests passed in 12.84s`
  - `python -m pytest -n 1 tests/test_py_direct_stdlib.py -k re_escape -v` -> `1 passed, 3 subtests passed in 8.52s`
- **Holdout v1 Python (`benchmarks/regression_holdout_v1/python/*.py`):**
  - **4 / 4 (100%)** match CPython byte-for-byte on JavaScript, Rust 2021, and C++17 (`base64_codec.py`, `bfs_maze.py`, `diff_lcs.py`, `semver_matcher.py`).
- **Random differential fuzzing (`oracle.py` + `oracle_data.py`):**
  - JavaScript: **200/200** scalar + **200/200** data/container matched (0 mismatches, 0 traps, 0 refusals) after fixing `oracle_data.py` seed 166.
  - C++17: **50/50** scalar + **50/50** data/container matched (0 mismatches, 0 traps, 0 refusals).
  - Rust 2021: **50/50** scalar + **50/50** data/container matched (0 mismatches, 0 traps, 0 refusals).
- **Static guards (run before each commit):**
  - `ruff check compiler_pipeline/py_direct tests/test_py_direct_*.py` -> `All checks passed!`
  - `python ci/freeze_check.py` -> `P0 freeze check passed: 8 frozen languages, no new IR engines, no new suffixed modules.`
  - `python ci/no_ai_guard.py` -> `No-AI / no-network guard passed: 363 core files scanned, 0 violations (3 allowlisted corpus file(s)).`

## Final Verification Update (Branch `feat/v1.0-complete`)

- **Ticket 7.5 (`py-migrate` dispatch, packaging, determinism):** COMPLETE.
  - `compiler_pipeline/py_direct/route.py` wired as the default backend for single-file `py-migrate` targeting `rust`, `cpp`, `javascript`, `typescript` (`tier="direct-compiler"`, UIR kept strictly behind `--fallback uir`).
  - `ci/determinism_check.py` passes byte-identical across all 4 direct targets (`py-rust`, `py-cpp`, `py-javascript`, `py-typescript`).
  - `tests/test_py_target_route.py` passes across all targets including `typescript` (compiled via `tsc --outDir` before Node execution).
- **Ticket 7.6 (`python-semver` 3.2.0 + Holdout v1 + fuzz):** COMPLETE.
  - **255/255** cases of `validation/corpus/python_semver/expected.json` pass byte-for-byte on Rust 2021 (`#![forbid(unsafe_code)]`), C++17, and JavaScript via `tests/test_py_direct_semver.py` (using `re.VERBOSE` + named capture groups `(?P<name>...)`).
  - **Holdout v1 Python:** **4/4 (100%)** match CPython byte-for-byte across JS, Rust 2021, and C++17 (12/12 runs, plus 36 complex fuzz runs in `tests/test_py_direct_holdout_and_fuzz.py`).
  - Fixed premature backtracking return in `match_rep` in both `py_rt.rs` and `py_rt.hpp`, and `fullmatch` sticky flag in `py_rt.ts`.
  - **Honest host note:** `pyright` CLI is not installed on this Windows host, so `compiler_pipeline/py_direct/pyright_hook.py` gracefully falls back to deterministic local bidirectional type inference. Rust & C++17 generators (`yield`) and arbitrary-precision integers beyond `i64` remain explicitly refused (`Unsupported`). Java 17 direct emitter (optional stretch) was not implemented.
  - **Combined verification:** `python -m pytest -n 2 tests/test_py_direct_semver.py tests/test_py_target_route.py -v` -> **10 passed, 42 subtests passed in 93.26s**.
