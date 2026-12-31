# Universal Migrator v1.0

Offline, deterministic source-to-source migration between Python, C, C++, Java, Rust, C#, JavaScript and TypeScript. It contains no language model: the same sources give the same output. Each route supports a subset of its source language, and refuses what it cannot translate or stops the program with exit code 70 where such code is reached.

**A translation that succeeds, or compiles, is not shown to behave like the source.** `--compare --trusted` runs both programs and compares them. Without it, `report.json` says no more than `generated` or `compiled`.

## Quickstart

```sh
python -m pip install -e .
umig doctor                                                  # which compilers are here, and what they allow
umig migrate app.py --from python --to rust -o out
umig migrate app.py --from python --to rust -o checked --compare --trusted
```

`umig migrate --from <lang> --to <lang> --plan` shows the route of a pair without running it.

| From \ To | Python | C | C++ | Java | Rust | C# | JS | TS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Python** | | yes | yes | yes | yes | yes | yes | yes |
| **Java** | yes | yes | yes | | yes | yes | yes | yes |
| **JavaScript** | yes | yes | yes | yes | yes | yes | | yes |
| **TypeScript** | yes | yes | yes | yes | yes | yes | yes | |
| **C** | yes | | yes | 2 steps | yes | 2 steps | 2 steps | 2 steps |
| **C++** | - | - | | 2 steps | - | yes | - | - |
| **Rust** | 2 steps | yes | yes | yes | | 2 steps | 2 steps | 2 steps |
| **C#** | 2 steps | 2 steps | 2 steps | yes | 2 steps | | 2 steps | 2 steps |

36 of the 56 pairs have a route of their own, 15 go through a third language with `--chained`, and 5 from C++ have none.

## Two ways of translating

- **Typed routes** find a type of the target language for each expression. The output can be read and maintained. What they do not model is refused.
- **[The dynamic engine](docs/DYNAMIC_ENGINE.md)** keeps the values and library of the source language, for sources in Python, Java, JavaScript and TypeScript. It accepts far more programs, but the output is not idiomatic. It is the route for JavaScript and TypeScript, except TypeScript to Python, and for Java to C, C++, Rust, JavaScript and TypeScript. It takes over when a typed route from Python, Java or TypeScript refuses a program; the report then has `fallback_from`.

What has been measured on real code: in a corpus of 400 repositories, 1,302 of the 1,378 targets tried from those four languages got through the dynamic engine. Of these, 1,061 were only compiled and 241 also had one module imported; **none was compared with its source**. The C, C++, C# and Rust sources of that corpus did badly with earlier code and have not been run again. See the [state of the engine](validation/handoff/dynamic-engine-2026-12-30.md) and the [benchmarks on pinned repositories](benchmarks/real_codebases/README.md).

## Java to C#

The deepest route migrates whole Java programs and libraries — cross-platform on `.NET 8`/`10` (default `--tfm auto`) as well as `.NET Framework 4.8` on Windows — including the parts of the Java library they use:

```sh
umig java-csharp src/main/java --tests src/test/java --resources src/main/resources --out out --trusted
```

Apache Commons Codec 1.17.1 migrates with its own test suite: 971 of 973 results are identical, and the other two pass with fewer charsets. Jackson core and ASM produce identical output on the drivers used. Code it cannot translate is an error with every reason listed. Pass `--idiomatic` to apply seven checked ABI-preserving `proved` rewrites (`#6`, `#8`, `#10`, `#11`, `#13`, `#14`, `#15`) to generated user C#, or `--idiomatic-bounded` to also enable four literal-guarded `bounded` rewrites (`#20`–`#23`). All 38 conformance programs (including `Proxies.java`) match JDK 17 call-by-call. See the [guide, results and known differences](docs/JAVA_CSHARP.md).

## C to Safe Rust

`umig c-rust` translates supported C11 libraries and programs into standalone Cargo projects whose core crate enforces `#![forbid(unsafe_code)]` and `-C overflow-checks=yes`. `--memory typed` (the default) writes slices and owned blocks; `--memory flat` keeps C's memory as one checked array and accepts more; `--memory hybrid` chooses per function. It supports `--frontend auto|clang|pycparser` (Clang JSON AST + `--compile-commands` when `clang` is installed, `pycparser` fallback), typed scalar and struct slices, `struct`/`enum`/`typedef`, scoped `malloc`/`calloc`/`free` (`Vec<T>`), recursion, safe `<string.h>`/`<ctype.h>`/`<math.h>`/`<stdlib.h>`/`<stdio.h>`/`<memory.h>` helpers, and an opt-in `--c-abi` strangler bridge crate (`ffi/` + `include/migrated.h`). Verified with Ed25519 `source_kind: "upstream-repo"` certificates on 6 unmodified upstream C libraries: `antirez/smaz` (93/93 vectors + `--c-abi`) and 5 `b-con/crypto-algorithms` libraries (`sha256`, `md5`, `sha1`, `rot-13`, `arcfour`). See the [guide, subset and refusals](docs/C_RUST.md).

## Compiler-Backed Multi-Language Routes (`compiler_pipeline/routes/`)

Alongside `umig java-csharp` and `umig c-rust`, real compiler-backed direct-emitting routes follow the same fail-closed contract (real compiler AST/symbols, exit-70 runtime traps, honest `tested-only` differential reports, `proof: false`). Use **`umig migrate <sources...> --from <lang> --to <lang> -o <out>`** as the unified front door (with `--dry-run`/`--plan`, opt-in `--chained`/`--auto-pivot`, or explicit `--fallback uir`):

- **`umig c-cpp`** — C11 (Clang JSON AST + `clang++` C++17/20 compatibility lowering via `compiler_pipeline/native/cxx_port.py`, schema `c-cpp-v1`) → C++17/20 with `extern "C"` linkage preservation, macro projection, C++ keyword renaming, and optional `--compare --trusted` differential gate.
- **`umig java-python`** — Java 17 (`javac` attributed AST) → Python 3.12+ with OOP/overloads/enums/records, Streams/Collectors, ByteBuffer/DataStreams, MessageDigest/Base64/CRC32/Adler32, `java.time`, `BigDecimal`, probe-backed tests, JVM differential gate, and unmodified upstream `apache/commons-codec` 1.17.1 (34 files, 0 traps; 220/220 compared cases). See [docs/JAVA_PYTHON.md](docs/JAVA_PYTHON.md).
- **`umig ts-python`** — TypeScript/JS ES modules (`ts.createProgram` + `TypeChecker`) → Python 3.12+ with IEEE-754 floats, BigInt, classes/enums/generics, `async`/`await` + `Promise.all`, hoisted multi-statement arrows, `Date`/`URL`/`Buffer`/`TextEncoder`/`node:crypto`/`node:path`, ES2022 helpers, probe-backed tests, Node differential gate, and unmodified npm packages (`bytes.js` 94/94, `ms` 55/55, `node-semver` 7.6.3 1,341/1,341, 0 traps). See [docs/TS_PYTHON.md](docs/TS_PYTHON.md).
- **`umig cpp-csharp`** — C++17 (Clang JSON AST via `--frontend auto|clang|builtin` when `clang++` is installed, with builtin C++17 parser fallback and `g++` syntax gate) → C# with C++ value semantics, destructors, templates and a checked runtime. See [docs/CPP_CSHARP.md](docs/CPP_CSHARP.md).
- **`umig csharp-java`** — C# (Roslyn `CSharpCompilation` + `SemanticModel` via Visual Studio `csc.exe`, no `dotnet` CLI required) → Java 17 with value-copy structs, bare array initializers, extended LINQ, `Regex`, `Convert`/Base64/`Encoding`/`BitConverter`, `DateTime`/`TimeSpan`/`Guid`/`Path`, `SortedDictionary`/`BigInteger`, ties-to-even `Math.Round`, probe-backed tests, and CLR differential gate (`8/8` live tests passing). See [docs/CSHARP_JAVA.md](docs/CSHARP_JAVA.md).
- **`umig c-python`** — C11 (`gcc -std=c11 -fsyntax-only`, `data_model="host"`: LLP64 on Windows x64, LP64 on Linux/macOS) → standalone Python 3 via UIR/LIR fixed-width helpers with UB/data-model refusals and `gcc` differential gate. See [docs/C_PYTHON.md](docs/C_PYTHON.md).
- **`umig rust-c` & `umig rust-cpp`** — Safe Rust 2021 (`rustc --edition=2021 --emit=metadata` source gate + fail-closed Rust AST parser) → standalone ISO C11 (`rust-c-v1`) and C++17 (`rust-cpp-v1`) with checked/wrapping/saturating arithmetic, exact bit-width intrinsics, saturating float-to-int casts, block-scoped shadowing, structs/impl/traits/ADT enums/match, `Vec`/`String`/`Option`/`Result`+`?`/`HashMap`, multi-file `mod` resolution, exit-70 traps for unmapped `std::*`, `--compare --trusted` against `rustc`, and `--random FIRST:LAST` differential testing (`8/8` test methods, `14/14` subtests passing). See [docs/RUST_C.md](docs/RUST_C.md).
- **`umig rust-java`** — Safe Rust 2021 (`rustc --edition=2021 --emit=metadata` + UIR/LIR) → standalone Java 17 with `rustc` validation and JVM differential gate. See [docs/RUST_JAVA.md](docs/RUST_JAVA.md).
- **`umig py-migrate`** — Python 3 (`ast` + `py_target` desugar + UIR/LIR) → standalone C, C++, Rust, C#, JavaScript (ES modules), and TypeScript (strict) with target compiler checks and CPython differential gate. One file to Rust, C++, JavaScript or TypeScript uses whole-program type inference (`py_direct`) instead. See [docs/PY_MIGRATE.md](docs/PY_MIGRATE.md).
- **`umig python-java`** — Python 3 (`ast` + `py_target` desugar + UIR/LIR) → standalone Java 17 on the shared engine harness with CPython differential gate (`python-java-v1`; canonical registry entry for `("python", "java")`). See [docs/PYTHON_JAVA.md](docs/PYTHON_JAVA.md).

## Complete 8×8 Language Mappings Matrix

- `universal_migrator/stdlib_registry.py` covers all 8 frozen languages (`python`, `c`, `cpp`, `java`, `rust`, `csharp`, `javascript`, `typescript`) with **166 operations** (`complete_6x6: True`, `complete_8x8: True`, zero missing entries).
- `validation/library_mappings/` contains all **56/56 directed pairs** (`umig-handoff-library-mapping-v1`, generated by `ci/generate_library_mappings.py` across all 8 real runtimes): **2,016 total rows** (`1,646` exact, `331` differs, `39` none, `1,977` live-tested).
- Use `compiler_pipeline.routes.conformance.library_mapping_matrix_summary()` and `tests/test_library_mappings_matrix.py` to inspect and validate the matrix.

All compiler-backed routes share `compiler_pipeline/routes/` (`javac_toolchain.py`, `roslyn_toolchain.py`, `node_toolchain.py`, `contract.py`, `conformance.py`, `c_cpp.py`, `chained.py`, `migrate_cli.py`). Each `CompilerRoute` carries an explicit `tier` (`direct-compiler` vs `uir-engine`). Use `compiler_pipeline.routes.route_matrix()` or `umig migrate --from <src> --to <dst> --plan` to inspect direct vs 2-hop coverage across all 56 directed pairs, and `umig universal` (UIR) remains frozen as the experimental small-snippet tier.

### Unified Front Door (`umig migrate`) & Opt-In Chained Pivots (`A -> B -> C`)

`umig migrate` dispatches to registered compiler-backed routes by default. For long-tail pairs with no direct route (or explicit experimentation), pass `--chained` (or run `umig chained` / `python -m compiler_pipeline.routes.chained`) to compose two registered compiler-backed routes inside a scratch intermediate directory and publish atomically with `chained: true`, `pivot: <lang>`, `proof: false`, and full SHA-256 provenance digests:

```sh
umig migrate app.c --from c --to cpp -o out
umig migrate --from c --to java --chained --auto-pivot --plan
umig chained math.c --from c --to cpp --pivot rust --library -o out
umig migrate app.c --from c --to java --fallback uir -o out   # explicit experimental UIR fallback
```

## Repository Layout

The root directory keeps only `migrator.py` as a thin CLI entry and compatibility facade (`umig = "universal_migrator.cli:main"`):

- `universal_migrator/` — `cli.py`, `io.py`, `doctor.py`, `assess.py`, `explain.py`, `schemas.py`, `strangle_plan.py`, `strangle_exec.py`, `frameworks/`, `bridges/`, `legacy/`, `frontends/`, `ir/`, `emit/`, and `uir/`.
- `compiler_pipeline/` — `routes/`, `dynamic/`, `py_direct/`, `py_target/`, `java_csharp/`, `java_python/`, `ts_python/`, `csharp_java/`, `cpp_csharp/`, `c_rust/`, `rust_c/`, `lir_emit/`, `native/`, MIR/LIR verification, and certificate tooling (`flagship_cert.py`).
- `adapter_catalogs/` — language catalogs, `runtime.py`, `c_adapter.py`, `cpp_adapter.py`, `rust_adapter.py`, and `library_rules.json`.
- `repository_engine/` — static repository inventory, build-graph planning, and offline verification suites.
- `tests/` — the test suite (`tests/conftest.py` keeps repo root and `tests/` importable).

## Strict-by-default policy

The default single-file CLI and `migrator.translate()` lower javac (JDK 17+) and Roslyn (.NET 10 SDK) trees to Python through a shared fixed-width scalar evaluator and reject unsupported constructs before writing output. No silent fallback from the strict path is permitted.

- **Compiler-backed native routes:** `umig native`, `umig strangle`, `umig pyo3`, `umig managed`, and `umig analyze` cover scoped C/C++/Rust/Java/C# subsets with compiler ASTs, `scalar-mir-v1`/`scalar-mir-v2`, ownership extraction, and finite/SMT/affine verification (`umig prove` / `umig verify-proof`, `umig sign-cert` / `umig verify-cert`).
- **Frozen / deprecated (`umig universal` / `--legacy-portable`):** Clearly marked frozen/deprecated in `umig --help` and `umig doctor`. Use `umig migrate` or the compiler-backed flagship routes (`java-csharp`, `c-rust`, `c-cpp`, `java-python`, `ts-python`, `csharp-java`, `cpp-csharp`, `rust-c`, `rust-cpp`, opt-in `--chained`) for new migrations.
- **Test-gated polish (`umig polish`):** Deterministic Stage-2 cleanups (Python AST-verified, C# `idiomatic.py`, brace-language double-semicolon/whitespace) strictly gated by syntax/build checks, exit-70 trap non-regression, and optional test/differential checks (`polish-report-v1`, `proof: false`).
- **Legacy compatibility (`--legacy-portable`):** Explicit opt-in to the frozen prior checked-64-bit portable engine (`--rich`, `--advanced`, `--scalar`, `--discover`, `--project`, `--workspace`, `--cxx-port`, `--cython*`, `--csharp-tasks`). Not equivalence-verified.
- **Unified IR (`umig universal` / `--universal`, frozen/deprecated experimental)** supports eight source and target languages for small-snippet experimentation. See [project migration](docs/UNIVERSAL.md) for limits.

## More commands

```sh
umig explain SEMANTIC_PATH_UNAVAILABLE
umig assess ./checkout --to rust
umig strangle-plan ./checkout --to rust
umig schema --list
```

Try the bundled two-file Python application. The JavaScript version prints `3750` and `13500` on separate lines.

```sh
umig universal examples/uir_project --entry app.py --to javascript -o converted --check --report invoice.json
node converted/migrated.mjs
```

Change `--to` to `python`, `c`, `cpp`, `java`, `rust`, `csharp` or `typescript` and choose a fresh destination. Node.js and a TypeScript installation on PATH are needed for JS/TS input. Only the target compiler is required for `--check`. Generation does not execute the application.

For [optional UIR verification](docs/UNIVERSAL.md#verify-function-contracts), install `.[smt]`. Use `--verify-uir` for automatic safety checks or `--contracts FILE` for named functions with preconditions and postconditions. Both check that optimization preserves return values within the supported UIR model. Source lowering and generated code remain outside the proof.

Strict Java-to-Python and native/repository workflows:

```sh
umig Main.java migrated.py --from java --to python
umig repository ./checkout ./repository-report --to rust
umig repository discover-suite ./checkout --json
umig render-report ./repository-report/repository-report.json -o report.md
umig universal input.py -o out.rs --from python --to rust   # experimental, unverified
```

Legacy portable CLI examples:

```sh
umig input.py output.rs --legacy-portable --from python --to rust
umig repository generate ./checkout 'target:pyproject.toml#demo' ./generated --to rust --legacy-portable
```

## Development and Testing

`python -m pip install -e .` installs `umig` (run `umig --help` for the subcommands). Optional extras include `.[certificates]`, `.[packaging]`, `.[llvm]`, `.[smt]`, `.[wasm]`, `.[cython]`, `.[dev]`, and `.[all]`. Run `umig doctor` to inspect locally available compilers (`gcc`, `g++`, `clang`, `javac`, `dotnet`, `rustc`), LLVM/Alive2 tools, and Python extras.

```sh
python -m pytest -ra
ruff check --select E9,F compiler_pipeline repository_engine universal_migrator adapter_catalogs tests ci
python ci/lint_ratchet.py ci/lint_baseline.json          # no new Ruff findings
python ci/pyright_ratchet.py ci/pyright_baseline.json    # no new type errors
python ci/freeze_check.py --root .
python ci/uir_matrix.py -o matrix.json
python ci/uir_bounds.py
```

The [toolchain workflow](.github/workflows/ci.yml) checks Linux (`ci/Dockerfile`), Windows, and macOS. The [nightly corpus workflow](.github/workflows/corpus.yml) reruns the verified archive set with the benchmark container's network disabled.

## Known Gaps

- Strict Java-to-Python and C#-to-Python console subsets share a scalar emission IR; mutable objects and exception handling remain open.
- Native scalar MIR builds minimal IDF SSA (`scalar-mir-v1`) and validates `scalar-mir-v2` external-effect contracts, exceptional CFG edges, and ownership annotations; escaping pointers, general lifetimes, and a unified native/managed emission LIR remain open.
- The [64-repository Windows recheck](validation/CORPUS_64.md) matched 15 of 320 whole-repository portable directions across three repositories. The [earlier Linux report](validation/CORPUS_ENGINE_PASS.md) recorded 10 whole-repository matches and five separate declared-entry matches.
- Signed migration certificates verify Ed25519 signatures, artifact hashes, optional `semantic_artifact` digests, and replay `finite_proof`, `affine_proof`, `native_finite_proof`, and `smt_proof` claims; `umig repository verify-suite` runs declared upstream and migrated commands in offline containers (`umig repository discover-suite` inspects manifests to suggest candidate test commands).
- `umig universal` (UIR) is experimental. It rejects what it does not model, which is a lot: On 26 small programs in eight languages (`benchmarks/unseen`) it matches 127 of 182 translations, refuses 48, 0 fail to compile, 7 stop with an error and none prints something else. The engine was improved with these programs in view, so expect less on yours: when first tried, the two halves matched 7 and 21 of 91, and the second half had 3 wrong results, since fixed. Smaller probes did find wrong results, now fixed or rejected, so check its output with `--check`.
- `umig java-csharp` supports cross-platform `.NET 8`/`10` (and `.NET Framework 4.8` on Windows), though its default output still reads like translated Java unless `--idiomatic` / `umig polish` is applied.

## Documentation

- [CHANGELOG.md](CHANGELOG.md) — release history
- [docs/ROADMAP.md](docs/ROADMAP.md) — goals met, missed and open; [docs/HISTORY.md](docs/HISTORY.md) has the milestones up to v0.17
- [docs/DYNAMIC_ENGINE.md](docs/DYNAMIC_ENGINE.md) — how it works, known differences from each source language
- [docs/LIMITATIONS.md](docs/LIMITATIONS.md) — what does not work; [validation/ROUTE_FUZZ.md](validation/ROUTE_FUZZ.md) — random programs per route
- [docs/JAVA_CSHARP.md](docs/JAVA_CSHARP.md) — Java to C#: use, results, known differences
- [docs/C_RUST.md](docs/C_RUST.md) — C to safe Rust: use, supported subset, `--c-abi` strangler bridge, refusals
- [docs/IR.md](docs/IR.md) — `scalar-mir-v1` / `scalar-mir-v2` specifications
- [ARCHITECTURE.md](ARCHITECTURE.md) · [COMPILER_PIPELINE.md](COMPILER_PIPELINE.md) · [REPOSITORY_ENGINE.md](REPOSITORY_ENGINE.md) · [CORPUS_PIPELINE.md](CORPUS_PIPELINE.md) · [FRAMEWORK_INTEGRATION.md](FRAMEWORK_INTEGRATION.md) · [AUDIT_REMEDIATION.md](AUDIT_REMEDIATION.md) · [docs/audit-2026-12-14/STATUS.md](docs/audit-2026-12-14/STATUS.md)
- [validation/README.md](validation/README.md) · [benchmarks/real_codebases/README.md](benchmarks/real_codebases/README.md)
