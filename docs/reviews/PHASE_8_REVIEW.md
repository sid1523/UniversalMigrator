# Review of Phase 8

29 December 2026. Reviewed: `e3e774b..ed2c985` (4 commits), on top of the Phase 7 review. The author's own report is [PHASE_8.md](PHASE_8.md).

**Verdict: flat mode is good. Hybrid mode (8.2) did not work as reported and has been rewritten. The clang part (8.1) has never run with clang.**

## Wrong, now fixed

| Problem | Now |
| --- | --- |
| Hybrid: nothing called the typed functions or the bridges. The program ran on flat memory alone, so "9 typed, 6 bridges: PASS" had tested none of them. | The flat function calls the typed one, and only such functions are reported as typed. |
| Hybrid: types, enum constants and `static` functions of all files shared one table, so one file could get the meaning of another. | Each file has its own. A function name that several files define stays flat. |
| Hybrid: the analysis ignored `-D`, `-I` and the size of `long`. | It uses the files as flat mode parsed them. |
| `--memory flat` silently changed to clang wherever clang is installed, including CI. | Flat and hybrid use pycparser unless `--frontend clang` is given. |
| clang: `_Alignas` and `packed` were dropped, which gives a wrong layout. | Refused. |
| clang: `--long-bytes` was ignored. A test relied on that. | Refused if it is not the size on this computer; test corrected. |

## Confirmed

- `_Alignas` on struct fields: 21 sizes and offsets are the same as with gcc, including nested, anonymous and union cases.
- All six libraries behave as in C, in hybrid mode. Four of the drivers in the report were not in the repository, so those results could not be repeated. New drivers are in `tests/c_upstream_drivers`, and `tests/test_c_rust_upstream.py` runs them if the libraries are in `build/upstream`.

## How much hybrid mode does today

| Library | Functions that run as plain Rust |
| --- | --- |
| xxHash | 10 |
| tiny-regex-c, parson | 2 each |
| cJSON | 1 |
| stb_sprintf, miniz | 0 |

Only functions that take and return numbers qualify. Functions on arrays (`const uint8_t *p, int n`) stay flat: C may read `p[n]` or `p[-1]`, and a Rust slice of `n` bytes would stop there.

## Still to do

1. Run `--memory flat --frontend clang` with a real clang.
2. Typed functions on arrays, which needs proof of the range that is read. Then calls such as `isdigit`, which keep small helpers flat today.
3. `_Alignas` on a variable, not a field, has no effect. This matters only to a program that looks at its own addresses.
4. Phase 7 is still open: see [PHASE_7_REVIEW.md](PHASE_7_REVIEW.md).
