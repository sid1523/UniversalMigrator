# Milestones up to v0.17

A record of finished work, kept as it was written. Later work is in the [changelog](../CHANGELOG.md), open work in the [roadmap](ROADMAP.md). Statuses and numbers below are those of their date.

## Completed Milestones (Phases A–E)

### Phase A — Correctness, Security & Platform Bug Remediation
- **Compiler pipeline & IR:** Fixed Roslyn `AndAssignmentExpression`/`OrAssignmentExpression` compound-assignment mapping and two-pass forward class dispatch (with cycle rejection) in `compiler_pipeline/csharp_scalar_frontend.py`; restricted `ruler.py` 8/16-bit synthesis to Rust so sub-32-bit synthesis produces proven rules; added MSVC header recognition (`malloc.h`, `corecrt_malloc.h`) in `ownership_extract.py` and `(label, event_index)` store keys + branch validation in `compiler_pipeline/ownership_rust.py`; aligned Windows baseline linking in `compiler_pipeline/mixed.py`; fixed Windows binary suffix/`-lm` in `compiler_pipeline/mapping_tests.py`; added Z3 model refcounting in `compiler_pipeline/smt.py`; carried `Parameter.bounds` into `scalar-mir-v1` and `intervals.py`; fixed `WHILE_LOOP` active-guard and double-walk in `compiler_pipeline/managed_scalar_ir.py`.
- **Repository engine, `cxx_port` & corpus harness:** Raised `repository_engine/suite.py` `ulimit -f` from 512 KiB to 128 MiB (`262144` blocks), added `chmod -R u+w`, `expected_exit_code`, timeout teardown guards, and comma/symlink validation in `verify()`; fixed case-insensitive NuGet lock edges, Poetry PEP-503 normalization, leading-whitespace requirement URL bypass, root `.` Maven/Ant prefixes, MSBuild case-insensitive `EnableDefaultCompileItems`/globs, CMake generator-expression partial link preservation, Windows `shlex` backslashes in `ninja_evidence.py`/`cxx_target.py`, inter-archive CMake linking, underscore `-D` defines (`_GNU_SOURCE`, `_POSIX_C_SOURCE`, `_CRT_SECURE_NO_WARNINGS`), renamed-keyword cast rewriting and directive protection in `cxx_port.py`, post-scope symlink filtering in `discover.py`, and `.resolve()` + implicit-dir case-collision checks in `benchmarks/real_codebases/benchmark.py` and `isolated_linux.sh`.
- **Portable engine & PyO3:** Guarded C# unary `-` literal negation and chained relational comparisons; fixed C# `argparse` UTF-8 BOM (`UTF8Encoding(false)`); extended `optimizer.py` for `narrow_i32`/`widen_i32`/`checked_*`/`text`/`return_void`; fixed tab-indented `@staticmethod`, module `__builtins__`, `-2**63`, double-evaluated comparisons, and `rust-version = "1.84"` in `pyo3_backend.py`/`pyo3_structured.py`; added regular-file check to C# `file_size`.

### Phase B — Test Discovery, Packaging, CLI & CI Hardening
- Converted all 14 standalone `test_*.py` scripts (plus `test_properties.py` `PYTHONHASHSEED` checks and `test_corpus_pipeline.py`) into `unittest.TestCase` classes automatically executed by `pytest` and `unittest discover`.
- Updated `pyproject.toml`: declared `pygments>=2.17`, optional dependency groups (`certificates`, `packaging`, `llvm`, `smt`, `wasm`, `cython`, `dev`, `all`), `readme`, MIT `LICENSE`, `[tool.coverage.run]`, and relaxed setuptools pin; removed top-level `rich` from wheel `py-modules`.
- Exposed all 21 `umig` subcommands (adding `umig prove` / `umig verify-proof` and `umig --version`) and all 13 `umig repository` subcommands in `--help`; routed file/manifest reads through bounded regular-file readers.
- Hardened `.github/workflows/ci.yml` and `.github/workflows/corpus.yml` (wheel install smoke test, non-root Docker user, Windows/macOS skip budgets, `needs: recheck` on image publish, safe `changed_coverage.py`, parameterized `corpus_trend.py`, tightened `.gitignore`/`.dockerignore`).

### Phase C — Package Consolidation & Performance
- Completed `universal_migrator/` consolidation (`universal_migrator/portable.py`, `frontends/brace.py`, `frontends/csharp.py`, `emit/advanced.py`, `frameworks/versions.py`) with zero inverted imports from `universal_migrator/` back to root shims.
- Replaced fragile `code.index(...)` string splicing in `graph_v06.py` and `exceptions_v06.py` with structured `runtime_helpers()` emitter hooks.
- Added `FrameworkBudgetError` and malformed `vcpkg.json` validation in `framework_catalog.py`, and deduplicated Maven POM generation in `framework_checksums.py`.
- Cached compiled `JavaAst.class` and Roslyn `Analyzer.dll` helpers in `compiler_pipeline/managed_frontend.py`, pruned rejected-callee SCC retries in `compiler_pipeline/mixed.py`, and memoized equal-cost tie-break digests in `compiler_pipeline/egraph.py`.

### Phase D — Island Wiring, Library Targets & Hardened Frontends
- Hardened `rust_frontend.py` and `rust_flow.py` with a proper Rust lexer (strings, raw strings, char/byte literals, lifetimes, nested block comments, attributes, item skipping) and `Expr('let', ...)` operand binding in `min`/`max`/`abs`/`signum`.
- Expanded `adapter_catalogs/library_rules.json`, `preconditions.py`, and `compiler_pipeline/library.py` with checked constant compiler builtins (`__builtin_labs`, `__builtin_llabs`, `__builtin_popcount`, `__builtin_clz`, `__builtin_ctz`, `__builtin_bswap16/32/64`) and `catalog_lower_operation()`.
- Added Python library-target generation (`generate_library` / `module:<name>`) in `repository_engine/generate.py`, expanded safe CMake compile/link flags in `repository_engine/cxx_target.py`, and added strict compiler-backed Python target support to `managed_bridge.py`.

### Phase E — Compiler Architecture, Verification & Target Lowering
- **Minimal IDF SSA & complete provenance:** Implemented exact dominator-tree and Iterated-Dominance-Frontier (IDF) minimal phi placement in `compiler_pipeline/mir.py`; recorded provenance for `select`, `sequence`, `CMP`, `BIT`, and `SHIFTS` with function-body-scoped byte offsets in `compiler_pipeline/scalar_lowering.py`.
- **`scalar-mir-v2` & idiomatic safe Rust ownership:** Added `build_v2`, `validate_v2`, and `summarize_v2` in `compiler_pipeline/mir.py` with explicit `external_effects`, `exceptional_targets` (validated in predecessor/reachability/dominance/SSA checks), and `ownership` annotations; upgraded `compiler_pipeline/ownership_rust.py` + `ownership_extract.py` to emit direct `Option<Box<[std::ffi::c_int]>>` for single-owner allocations alongside `(void)*p;` read tracking.
- **Expanded e-graph, Ruler wiring & proof replay:** Added bitvector constant folding, idempotence (`&`/`|`), absorbing-zero (`*`/`&`), bounded right-associativity, and `load_ruler_rules()` custom-rule saturation in `compiler_pipeline/egraph.py` + `rewrite.py`; extended `compiler_pipeline/certificate.py` to validate signed `semantic_artifact` digests and replay `affine_proof`, `native_finite_proof`, and `smt_proof` claims alongside `finite_proof`.
- **Interval-aware MLIR/LLVM export, escape-only boxing & scoped C arena:** Added interval-guided `check_operation`, branch-condition interval refinement, and CFG-branching `select` lowering to `compiler_pipeline/mlir_export.py` and `compiler_pipeline/llvm_export.py`; switched `references.py` to escape-only boxing for unaddressed `int` locals; added `mem_mark()`/`mem_release()` scoped arena helpers to `universal_migrator/emit/runtime.py`.

### Phase F — Unified Native/Managed LIR, Memory-Model Equivalence & IR Transformation Verification
- **Unified LIR (`compiler_pipeline/lir.py`):** Added `umig-lir-v1` SSA/CFG representation with explicit `SemanticContract`, region/ownership-typed `ptr`/`ref` handles, CHK/Euler-tour validator, canonical semantic digest, adapters from `scalar-mir-v1`/`v2`, `UIRModule`, `ownership_flow`, and managed scalar ASTs, sound contract-aware optimizer, and target lowering.
- **Memory-model equivalence (`compiler_pipeline/memory_model.py`):** Combined Andersen points-to with bounded path-sensitive ownership, borrow, lifetime, nullability, bounds, and object-mutation analysis to verify `pointers`, `ownership`, `aliasing`, `lifetimes`, and `object_mutation` across source -> target lowerings (`umig-memory-equivalence-v1`).
- **IR transformation verification (`compiler_pipeline/ir_verify.py`):** Added pure-Python semantic-variant matrix, normalized symbolic DAG equivalence, automatic Z3 `QF_BV` SMT escalation, deterministic reference LIR interpreter, and multi-stage `verify_pipeline` (`umig-ir-verification-v1`).
- **Integration:** Wired `umig verify-ir` (`compiler_pipeline/lir_cli.py`), `umig universal --verify-lir`, `lir_equivalence_proof` certificate replay, JSON schemas (`universal_migrator/schemas.py`), and `docs/IR.md`.

## Active Roadmap & P0 Freeze (P0–P5)

Status on 25 December 2026. "Done" means implemented and checked on the development machine; the draft pull request shows what CI says.

| Item | Status | Done | Open |
| --- | --- | --- | --- |
| **P0** Lock the ground | Partly | Freeze check, audit table, CI definitions | Push the tag `v0.16.0` |
| **P1** One LIR engine | Done | UIR, strict javac/Roslyn and `scalar-mir-v2` lower into `umig-lir-v1`; LIR emitters for all targets; disposition ledger; gate rejecting anything unmodelled before emission; nested conditions rebuilt correctly; non-empty sources producing zero lowered declarations or statements are rejected explicitly | |
| **P2** Oracle at scale | Mostly | Generators (nested conditions, and for seven source languages text, lists, maps, objects, read-only list parameters, shared-object aliases, and order-independent map value sum loops), optimizer on/off comparison, shrinking, nightly workflow; Windows MSVC linker auto-discovery enables live Rust runs; live 8-direction `ci/oracle_nightly.py` run (`python-rust`, `python-cpp`, `python-java`, `python-csharp`, `rust-python`, `java-python`, `c-python`, `cpp-python`) generated 225, accepted 221 (98.22%), and matched **221/221** with both `opt=False` and `opt=True` (100.00% reliability, 0 mismatches, 0 opt divergences, 0 build failures, 0 timeouts) | A first full nightly run in CI |
| **P3** Flagship migrations | Done | **Java → C#**, each gated by its own tests ([results](JAVA_CSHARP.md#measured-results)): Apache Commons Codec 971 of 973 results identical, CLI 498 of 498, Text 1,220 of 1,224, Lang 4,329 of 4,369; opt-in `--idiomatic` proved ABI-preserving rewrites (`#8`, `#11`, `#13`, `#15`). **C → safe Rust** ([results](C_RUST.md#measured-results)): `umig c-rust` supports typed scalar/struct slices, `enum`/`struct`/`typedef`, scoped `malloc`/`calloc`/`free` → `Vec<T>`, `<string.h>`/`<ctype.h>`/`<math.h>`/`<stdio.h>`, recursion, and opt-in `--c-abi` strangler bridge; `antirez/smaz` 93 of 93 pinned vectors matched in C and safe Rust (`#![forbid(unsafe_code)]`). **Python → C++17 & Rust**: `python-semver` 255 of 255 fixture cases matched (`benchmarks/real_codebases/semver_universal.py`). **Java → Python**: Commons Codec (all 13 suites) 334 of 334 fixture cases matched (`benchmarks/real_codebases/codec_python.py`). **Flagship certificates**: `compiler_pipeline/flagship_cert.py` builds, validates, and Ed25519-signs evidence manifests (`umig sign-cert` / `verify-cert`) | Full upstream repository harnesses for `python-semver` and `smaz` |
| **P4** Strangler product | Done | `strangle-plan` binds suites per component, handles mixed languages, orders Maven modules, proposes only routes that exist. `umig java-csharp --tests` gates Java → C# components. `umig c-rust --c-abi` emits an opt-in `staticlib` C-ABI bridge (`ffi/` + `include/migrated.h`) keeping `src/lib.rs` `#![forbid(unsafe_code)]`. `umig strangle-run` (`universal_migrator/strangle_exec.py`, schema `strangle-execution-v1`) automates dependency-ordered multi-component execution across `c → rust` (+ CMake shim), `java → csharp` (+ sibling `libraries` wiring), `python → rust` (`pyo3`), `c → cpp` (UIR + syntax check), and `java/csharp → python` (`managed_bridge`, `--trusted`), with per-step certificate manifests and dependency-failure blocking | |
| **P5** Scale and publish | Not started | | The 1,200-repository corpus with holdout; the reach and reliability matrix |

### What comes next

1. **The gaps that Commons Lang and Text still name**: object streams, dynamic proxies and the contents of annotations are connected and measured. In Lang 35 tests still stop by name, most of them in reflection: members of hand-written library classes, access checks, and annotations on types.
2. **Additional checked rewrites to idiomatic C#.** Four ABI-preserving `proved` rewrites are wired behind `--idiomatic` (`compiler_pipeline/java_csharp/idiomatic.py`); the remaining 20 specs in `docs/design/IDIOMATIC_CSHARP.md` remain design specs.
3. **Native library types where the difference cannot be observed**, or where the user accepts it.
4. **Full upstream repository harnesses** for `python-semver` and `smaz`, plus signed certificates for flagship runs.

### Active P0 Freeze
- No new languages beyond the 8 frozen languages (`python`, `c`, `cpp`, `java`, `rust`, `csharp`, `javascript`, `typescript`) before P3 exits.
- No new `*_roundN`, `*_vNN`, or `*_passN` files (enforced against the frozen historical allowlist by `ci/freeze_check.py`).
- No new IR engines beyond the frozen IR schemas (`scalar-mir-v1`, `scalar-mir-v2`, `umig-lir-v1`).

## Future Horizons

- Interprocedural heap/ownership proofs, concurrency/atomics memory ordering, Alive2/TableGen/lit integration, and multi-repository (>10 kLOC) end-to-end migration benchmarks.

## Compiler-Backed Route Expansion & Repository Overhaul (`refactor/compiler-backed-routes`, 26 Dec 2026)

- Added shared route framework `compiler_pipeline/routes/` (`registry`, `contract`, `javac_toolchain`, `roslyn_toolchain`, `node_toolchain`, `conformance` reusing `validation/probes/cases` and `validation/library_mappings`).
- Implemented and live-verified `umig java-python` (`10/10` tests incl. probe cases), `umig ts-python` (`10/10` tests incl. probe cases), and `umig csharp-java` (`8/8` tests incl. bare array initializers & probe cases).
- Added `compiler_pipeline/c_rust/clang_frontend.py` (`compile_commands.json` + Clang JSON AST → `pycparser.c_ast`, `--frontend auto|clang|pycparser`).
- Refactored `universal_migrator/strangle_exec.py` to a `_ROUTE_HANDLERS` lookup table and wired compiler-backed `java -> python` directly to `compiler_pipeline.java_python.migrate(...)` without requiring `--trusted`.
- Expanded `compiler_pipeline/java_csharp/idiomatic.py` to **7** checked ABI-preserving `proved` rewrites (`#6`, `#8`, `#10`, `#11`, `#13`, `#14`, `#15`, via `--idiomatic`) plus **4** opt-in literal-guarded `bounded` rewrites (`#20`–`#23`, via `--idiomatic-bounded`), verified live JVM vs C#.
- Allowed `java.sql.SQLException` + constant `DriverManager#getLogWriter() -> null` and promoted `Proxies.java` into `compiler_pipeline/java_csharp/conformance/` (**38/38** conformance programs pass call-by-call). Documented exact live trap/refusal boundaries for the remaining 2 pending programs (`LocaleFormats.java`, `GenericsReflect.java`) in `validation/java_csharp_pending/README.md`.
- Added `manifest_from_route_report()` in `compiler_pipeline/flagship_cert.py` and unified flagship verification harness `benchmarks/real_codebases/flagship_verify.py` (live-verified `python-semver`: 255/255 C++ & 255/255 Rust; `commons-codec`: 334/334 Python; both Ed25519 certificates verified via `umig verify-cert`).
- Full 112-module verification passed cleanly with zero failures (Commit 5 + Batches A–C + `java_csharp` conformance/idiomatic/unit tests, plus `ci/uir_bounds.py`, `ci/freeze_check.py`, and `ruff check --select E9,F .`).
- Overhauled repository layout: moved all 112 root `test_*.py` files into `tests/` (with `tests/conftest.py`), consolidated 61 loose root `.py` modules into structured packages (`universal_migrator/{cli,io,frameworks,bridges,legacy}`, `compiler_pipeline/native/`, `adapter_catalogs/`), removed 4 obsolete shims (`brace.py`, `csharp.py`, `advanced.py`, `rich.py`), leaving only `migrator.py` in root (`296/296` package modules import cleanly).
- Cleaned 648 Ruff `I001`/`UP037`/`RUF021` diagnostics across packages while keeping `LEGACY_PORTABLE_FILES` strictly within the 3,535-line P0 freeze cap.
- Froze `universal_migrator/uir/` as the experimental small-snippet tier and wired all compiler-backed routes into `migrator.py`, `umig doctor`, `umig schema`, `umig strangle-plan`, `umig strangle-run`, and `pyproject.toml`.

## Complete 8×8 Mappings Matrix & Rust → C11 / C++17 Routes (`refactor/compiler-backed-routes`, 27 Dec 2026)

- Expanded `universal_migrator/stdlib_registry.py` from 6×6 to full 8×8 across all 8 frozen languages (**166 operations**, `complete_8x8: True`, zero missing entries, incl. `bitwise.clz32`/`ctz32`/`wrapping_add32`/`wrapping_sub32`/`saturating_add32` and full JS/TS specs).
- Added `ci/generate_library_mappings.py` and generated all 51 missing directed pairs in `validation/library_mappings/` (**56/56 pairs**, **2,016 rows**: `1,646` exact, `331` differs, `39` none, `1,977` live-tested across all 8 real runtimes), plus `library_mapping_matrix_summary()` and `tests/test_library_mappings_matrix.py`.
- Added compiler-backed `umig rust-c` (`rust-c-v1`, ISO C11) and `umig rust-cpp` (`rust-cpp-v1`, C++17) in `compiler_pipeline/rust_c/` with standalone header-only runtimes (`umig_rust_rt.h`, `umig_rust_rt.hpp`), `rustc --edition=2021 --emit=metadata` source gate, fail-closed safe-Rust parser, exit-70 stdlib traps, multi-file `mod` support, `--compare --trusted`, `--random FIRST:LAST`, and full CLI/schema/doctor/strangle/flagship_cert/`pyproject.toml` wiring. Documented in [docs/RUST_C.md](RUST_C.md).
