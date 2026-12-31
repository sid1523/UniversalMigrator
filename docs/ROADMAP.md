# Roadmap

This is the only roadmap of the repository. Finished milestones are in [HISTORY.md](HISTORY.md), changes in the [changelog](../CHANGELOG.md).

## Rules that stay in force

- Eight languages: Python, C, C++, Java, Rust, C#, JavaScript and TypeScript. No others before v1.0.
- No new files named `*_roundN`, `*_vNN` or `*_passN`, and no new intermediate representations beside `scalar-mir-v1`, `scalar-mir-v2` and `umig-lir-v1`. `ci/freeze_check.py` enforces both.
- The engine is deterministic and contains no language model. Code it cannot translate is refused with a reason, or stops with exit 70 when it is reached.
- Wrong output without a warning is the most serious kind of bug. It stops feature work on its route until it is fixed and has a regression test.
- A goal that is missed is reported as missed.

## v0.18: status of its goals

| Goal | Status |
| --- | --- |
| No known silent mismatch; 200 matched random programs on each compiler-backed route | Partly met: six routes on Windows have 200 or more, `cpp-csharp` has 199; five more are not measured ([ROUTE_FUZZ.md](../validation/ROUTE_FUZZ.md)) |
| 35% fewer helper calls and casts in generated code | **Missed: 15%** ([gallery](READABILITY_GALLERY.md)) |
| `java-csharp` output at most half as large | Met: 81% fewer lines of runtime and JDK code |
| `node-semver` and Commons Codec 34 of 34 on their routes | Met |
| Blind holdout v2 collected and scored | **Not done.** The collector works; collecting downloads and runs third-party programs. The first holdout has been read and is now a regression suite |
| Commons Lang above 4,329 of 4,369 | **Not measured again.** Its tests need EasyMock and Hamcrest, which are not on the development machine |
| An unseen Java library, commons-csv | Cold run done: **no score.** Its tests do not compile without commons-io, JMH and other libraries ([details](design/UNSEEN_JAVA_LIBRARY_PREREG.md#6-cold-run)) |
| CI green on Linux, Windows and macOS | Open until the release branch has been pushed |

## v1.0 (Shipped — 30 December 2026)

| Area | Honest Measured Status |
| --- | --- |
| `py-migrate` v2 (`py_direct`) | **Done:** Default for single-file `rust`/`cpp`/`javascript`/`typescript` (UIR behind `--fallback uir`). **255/255** `python-semver` cases on Rust 2021, C++17, JS; **4/4 (100%)** Holdout v1 Python across all 3 targets; 4/4 determinism green. `pyright 1.1.414` installed & verified (`test_py_direct_phase7.py` passed). |
| `c-rust` hybrid & `_Alignas` | **Done & verified locally:** `<ctype.h>` helpers stay `typed`, variable-level `_Alignas` + `<stdalign.h>` supported. **6/6** upstream C repos (`tiny-regex-c`, `cJSON`, `parson`, `xxHash`, `stb`, `miniz`) pass `#![forbid(unsafe_code)]` hybrid Rust; `test_c_rust_flat_clang.py` passes with `clang 23.1.7`. |
| Real `rustc + syn` frontend & universal `--tests` | **Done:** Offline `umig-rust-ast-tool` behind `--frontend {auto,rustc-syn,builtin}` (6/6 tests); `--tests` differential gates active on `java-python`, `ts-python` (2/2), `csharp-java` (2/2). |
| `--native-bcl`, adapter packs, cache, heatmap, bootstrap | **Done (1 caveat):** `--native-bcl` replaces only `StandardCharsets`. The other 9 types behaved differently from Java and were withdrawn, so the size barely changes. 5 adapter packs validated & wired; `DiskIncrementalCache` wired into all 5 routes; `umig assess --heatmap` verified on 5 repos; `frameworks_bridge` bootstrap wired into `strangle-run`. |
| P5 100-item corpus & 3 strangler showcases | **Done:** **86/100 (86.0%) reached**, 14 fail-closed refusals, 0 silent mismatches (18 real `upstream-repo` + 82 `benchmark-module`), Ed25519 cert signed & verified. All 3 showcases (`c_to_rust`, `java_to_csharp`, `ts_to_python`) pass offline. |
| Holdout v3 (50 fresh programs) | **Done:** Cold baseline in [COLD_BASELINE.md](../benchmarks/holdout_v3/COLD_BASELINE.md) — **44/50 `tested-only`; the 6 Java programs were compiled but not compared**. The programs are very small (gcd, Fibonacci), so this does not measure real code. |
| 3-tier CLI help, `umig lab`, legacy audit | **Done:** 3-tier `--help` + `umig lab <cmd>` (all legacy aliases preserved). All 16 `universal_migrator/legacy/*.py` modules still have active callers ([LEGACY_AUDIT.md](LEGACY_AUDIT.md)); 0 removed. |
| Host toolchains & packaging | `clang`/`clang++ 23.1.7`, `.NET 8 SDK 8.0.428` (`--tfm net8.0` matched JVM), `pyright 1.1.414`, `cython 3.3.2`, `wasmtime 51.0.0`, `llvmlite 0.50.0`, `setuptools`/`wheel`/`build`, and `universal_migrator-1.0.0-py3-none-any.whl` clean-venv smoke test all verified locally. Only optional Alive2 tools (`opt`/`llvm-as`/`lli`/`alive-tv`/`FileCheck`/`lit`) remain absent. |

## Open after v1.0

- **Compare more corpus programs with their source.** 1,302 corpus targets got through the dynamic engine. A first batch of 12 small modules without
  dependencies, called with fixed inputs, gave the same output in 48 of 72 translations, and in 63 after fixes. Of the other nine, six differed in the last digit of
  `sin` and `cos`, and three in the case of rare letters in C, C++ and C#; both causes are fixed, but the batch has not been run again. Whole repositories have not been compared.
- **C, C++, C# and Rust sources of the corpus** have not been run with the current code. The dynamic engine has no front end for them; C# would be the next one, over Roslyn.
- **Last digits in `java-csharp`:** `sin`, `cos`, `tan`, `exp`, `log`, `log10` and `pow` of `Math` can differ from Java, which has its own machine code for them.
- **Regular expressions of the dynamic engine:** groups inside a look-behind are filled from left to right, not from right to left. The matcher is compiled from JavaScript, so long texts take several times as long as in Node.js.
- **Source text of functions in the dynamic engine:** `String(f)` gives the source only for functions in an array literal; others print `[native code]`.
- **BigInt in `ts-python`:** `console.log(2n)` prints `2`, not `2n`.
- **CI on GitHub:** runs on Linux, Windows and macOS since 31 December; not all of it passes yet.
- **Type errors:** `ci/pyright_baseline.json` records the ones that are left. Most come from nodes whose base class does not declare its fields (`UIRExpr`), and from mixins. New ones fail CI.
- **Large files:** `java_python/tests_gate.py`, `routes/polish.py`, `lir_adapters.py` and `oracle.py` have been split. What is left over 1,500 lines is mostly one class a file (`Walker`, `CEmitter`, `BraceBaseParser`, `Expressions`, `Translator`, `Body`, `Rust`, `Parser`) or a runtime that is copied into the output as one file.
