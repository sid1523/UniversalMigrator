# Architecture and release boundaries

The target remains lossless source -> HIR -> MIR -> LIR -> target lowering -> verification. The current implementation is not that complete architecture. The dispatcher stays strict by default, with legacy-portable explicitly opt-in. All semantic/hash regressions from earlier releases remain covered by tests.

| Layer | Actual boundary |
|---|---|
| Source | Clang AST, narrow native/Rust parsers, and compiler-attributed javac and Roslyn trees for strict managed console programs. |
| HIR | Typed scalar/native structured flow and explicit source profiles. Legacy object/reference/managed engines remain separate. |
| MIR | Validated minimal-IDF scalar CFG/SSA (`scalar-mir-v1`) plus `scalar-mir-v2` (explicit external effects, exceptional CFG edges, and ownership annotations), conservative interval fixed point with parameter bounds, call dependency graph, and bounded expression e-graph with Ruler rule ingestion. Actual LLVM analyses run on separate compiler-generated IR. |
| LIR | `compiler_pipeline/lir.py` owns the `umig-lir-v1` API, types, contracts, digests and validation. `lir_adapters.py` handles MIR, ownership and managed scalar input, and `lir_from_c.py`, `lir_from_rust.py` and `lir_from_python.py` scalar functions of those languages. `lir_uir.py` handles UIR. Both use `lir_ssa.py` for SSA construction. Optimization and target lowering live in `lir_passes.py`. |
| Lowering | Strict native scalar/flow, shared Java and C# scalar emission to Python, safe Rust for local C allocations (direct `Option<Box<[c_int]>>` for single-owner sites and indexed storage for aliased sites), selected mixed C/C++ wrapper migration, and contract-preserving `lower_lir_for_target`. |
| Verification | Hash domains, native compilation and finite differential checks, Z3 total-expression checks, pure-Python `umig-ir-verification-v1` + `umig-memory-equivalence-v1` (with automatic Z3 `QF_BV` escalation), and signed certificates replaying `finite_proof`, `affine_proof`, `native_finite_proof`, `smt_proof`, `lir_equivalence_proof`, and `semantic_artifact` digests; no general whole-program equivalence proof. |

## Java to C#

`compiler_pipeline/java_csharp/` is a separate closed-world translator written against javac's own tree and symbols. It does not use LIR: it keeps classes, dispatch and exceptions as they are, because C# has them too. `Translator.java` drives it, `World.java` decides what is reachable, `Emitter.java` writes C#, and `runtime/` holds the hand-written bottom layer. It supports cross-platform `.NET 8`/`10` SDK builds (`--tfm auto|net8.0|net10.0|net48`) alongside `.NET Framework 4.8` on Windows. See [docs/JAVA_CSHARP.md](docs/JAVA_CSHARP.md).

## Compiler-backed route framework

`compiler_pipeline/routes/` formalizes the `java-csharp` contract for all real-compiler routes (`CompilerRoute` registry with explicit `tier` metadata distinguishing `direct-compiler` vs `uir-engine`, `RouteError`, exit-70 traps, honest `proof: false` reports, atomic `publish_outputs`, shared toolchain discovery in `javac_toolchain.py` / `roslyn_toolchain.py` / `node_toolchain.py`, unified front door `migrate_cli.py`, opt-in 2-hop `chained.py`, and zero-waste loaders for `validation/probes/cases/` and `validation/library_mappings/`):

- `compiler_pipeline/routes/migrate_cli.py` — unified `umig migrate` front door dispatching to registered `CompilerRoute` modules, opt-in `chained` 2-hop pivots, or explicit `--fallback uir` (`tier: "uir-fallback"`).
- `compiler_pipeline/routes/c_cpp.py` — Clang JSON AST + `clang++` C++17/20 compatibility lowering (`compiler_pipeline/native/cxx_port.py`, schema `c-cpp-v1`, `umig c-cpp`).
- `compiler_pipeline/java_python/` — `javac 17` attributed AST → Python 3.12+ (`java_rt.py`, schema `java-python-v1`). See [docs/JAVA_PYTHON.md](docs/JAVA_PYTHON.md).
- `compiler_pipeline/ts_python/` — TypeScript `ts.createProgram` + `TypeChecker` → Python 3.12+ (`js_rt.py`, schema `ts-python-v1`). See [docs/TS_PYTHON.md](docs/TS_PYTHON.md).
- `compiler_pipeline/cpp_csharp/` — Clang JSON AST (`--frontend auto|clang|builtin`, preferring `clang++ -Xclang -ast-dump=json` with builtin C++17 parser fallback) and typed lowering → C# (`runtime/Std.cs`, schema `cpp-csharp-v1`). See [docs/CPP_CSHARP.md](docs/CPP_CSHARP.md).
- `compiler_pipeline/csharp_java/` — Roslyn `CSharpCompilation` + `SemanticModel` (via Visual Studio `csc.exe`) → Java 17 (`CsRuntime.java`, schema `csharp-java-v1`). See [docs/CSHARP_JAVA.md](docs/CSHARP_JAVA.md).
- `compiler_pipeline/c_rust/clang_frontend.py` — optional Clang JSON AST → `pycparser.c_ast` frontend with `compile_commands.json` support (`--frontend auto|clang|pycparser`). See [docs/C_RUST.md](docs/C_RUST.md).
- `compiler_pipeline/rust_c/` — `rustc --edition=2021 --emit=metadata` source gate + Rust 2021 AST parser/type resolver → standalone ISO C11 (`umig_rust_rt.h`, schema `rust-c-v1`) and C++17 (`umig_rust_rt.hpp`, schema `rust-cpp-v1`), with exit-70 traps for unmapped `std::*` and live `rustc` differential checks. See [docs/RUST_C.md](docs/RUST_C.md).
- Complete 8×8 mappings layer: `universal_migrator/stdlib_registry.py` (166 ops across all 8 frozen languages) and `validation/library_mappings/` (56/56 directed pairs, 2,016 rows, 1,977 live-tested via `ci/generate_library_mappings.py`).

`universal_migrator/uir/` remains frozen as the experimental small-snippet tier.

## Universal engine gate

`universal_migrator/uir/closed.py` runs after type inference and before every emitter. A frontend that meets something it cannot represent leaves a marker; the gate rejects any module that still contains one, or that uses a name, function, type or method nobody defined.

## Known Gaps

- The portable Python frontend, typed program, emitter, CLI, I/O, frameworks, bridges, and legacy engine are organized under `universal_migrator/` (`cli.py`, `io.py`, `frameworks/`, `bridges/`, `legacy/`, `frontends/`, `ir/`, `emit/`, `uir/`). Root `migrator.py` is a thin compatibility facade (`umig = "universal_migrator.cli:main"`).
- Native C/C++/Rust flow, ownership, and proof modules live in `compiler_pipeline/native/`. Adapter runtime and language adapters live in `adapter_catalogs/`. All 112 test modules live in `tests/`. Native and portable lowering still use separate IR models.
- `scalar-mir-v2` validates external effect contracts, exceptional edges, and ownership annotations, but end-to-end interprocedural heap/exception lowering across all frontends remains future work.
- Certificate verification checks the supplied Ed25519 key, referenced artifact bytes, optional signed `semantic_artifact` digest, and replayed `finite_proof`/`affine_proof`/`native_finite_proof`/`smt_proof` claims; claims without attached proof artifacts remain signer attestations.

## v0.12 milestone inventory

| Requested work | Current status |
|---|---|
| Rust regressions and selection | Fixed in v0.10; toolchain tests still skipped when Rust absent. |
| Java overflow mismatch | Fixed for strict supported scalar entry-program subset. |
| Location-independent IR hashes | Implemented normalized semantic hash distinct from provenance and artifact hashes. |
| Eliminate silent mismatches on all paths | Incomplete; unsupported default routes reject, explicit legacy mode remains unverified. |
| Unify old/new semantic implementations, full HIR/MIR/LIR | Incomplete. |
| Automatic Clang ownership events | Straight-line restricted C audit, not general extraction. |
| Full CFG and SSA | Implemented for structured native scalar IR; not all languages/effects. |
| Abstract interpretation | Scalar fixed point with widening, not full relational or interprocedural analysis. |
| Andersen points-to | Function-local flow/field-insensitive inclusion constraints with address/copy/load/store; no general sound heap model. |
| Escape analysis | Restricted allocation-site escape propagation; no allocation transformation. |
| Interprocedural analysis | Call dependency closure and invalidation; LLVM ThinLTO separate. Not a complete semantic summary engine. |
| Effect system | Restricted metadata; no full effect contracts or tracking. |
| SMT translation validation | Z3 total-expression disequality checks; no whole-program validation. |
| E-graphs/equality saturation | Bounded typed congruence closure and cost extraction, optional SMT gating. |
| Counterexample-guided refinement | Ruler can restrict candidate rules to domains that Z3 proves. |
| Semantic dependency graphs | Native scalar function fingerprints/closure; no large-project orchestration. |
| Language-specific profiles | Existing native integer profiles and narrow Java integer contract; managed and object semantics incomplete. |
| Compiler-backed Java and C# | Strict Java and C# console programs lower through a shared scalar IR to Python. Roslyn inspection and C# lowering require the .NET 10 SDK. |
| Library/dependency mappings | Eight declarative native rules, two executable; LLVM libcall analysis independent. No universal dependency registry. |
| Incremental migration via FFI | Explicit mixed C/C++ body replacement with retained source and C ABI wrappers, compiled and executed on selected examples. No automatic arbitrary-repository FFI or safe Rust inference. |
| Ten real repositories | Not achieved. Two small installed selected-function probes matched; one is a four-line CMake toolchain control. |
| >10,000-line migration | Not achieved. |
| Runtime, memory, safe Rust and manual-intervention benchmarks | Not established at repository scope. |
| Complete hygiene/refactor | Consolidated: only `migrator.py` remains in root; all source modules live in packages and all 112 tests live in `tests/`. |

Compiler and test availability: Clang/LLD, GCC, JDK, LLVM shared library, llvmlite and Z3 were available in the release environment. Rust, .NET, MLIR, Alive2, TableGen, FileCheck and lit executables were not. The pinned upstream corpus remains absent. See validation for exact observed results, not historical claims.

## v0.13 extension

See `CORPUS_PIPELINE.md` for current measured corpus and semantic API infrastructure. It does not replace the incomplete managed MIR or universal effect and memory model. The new compatibility path is explicitly separate from strict semantic lowering.

## Integrated engine

`migrator.py` is the entry point. `repository_engine/` inventories files, reads
static build metadata, imports compiler observations and reports target closures.
Its selected Python console route passes repository-relative file snapshots to
the existing `workspace.py` linker. The linker supplies frontend programs to
`rich.TypedIR`, including their signatures and resolved imports. The portable
library implements operations in that same typed representation. The compiler
type-checks only the private helpers reachable from the entry and user functions.
`RichEmit` lowers the linked program and `project.py` writes the target sources,
build manifests and provenance. The observation comparator takes independent
execution evidence and keeps verification status distinct from generation.

The strict native flow and MIR pipeline in `compiler_pipeline/` uses source
language profiles and its own validation contracts. See the [IR format draft](docs/IR.md).
The framework translation
entry point uses explicit operation-specific bindings and type contracts. See
[repository discovery and verification](REPOSITORY_ENGINE.md) and [framework capabilities](FRAMEWORK_INTEGRATION.md).

## Shared implementation

- `migrator.py` delegates to `universal_migrator/cli.py`, which imports each command's implementation on demand.
- The typed Java and C# frontends share array and loop lowering in `universal_migrator/frontends/python.py`.
  The lowering evaluates the array, fill value, and copy arguments in source
  order. An iterator runs before a `continue` in its own loop and after normal
  body completion. Nested loops own their iterator and jumps.
- `adapter_catalogs/runtime.py` binds the existing C, C++, and Rust module APIs to their
  language-specific instances and serves their catalog CLIs. Built-in operation
  migration reads a single rule. External adapters continue to supply rules
  through the catalog contract.
- Scalar and flow Rust extraction share type checking of the parsed source
  snapshot. Native build and differential verification use the same profile
  flags and pointer-width criterion.
- MIR summary construction uses one CFG per function for SSA, call edges, and the loop block identities used by native lowering.
  Invalidation follows callers in the union of the old and new dependency
  graphs, which covers removed functions and changed edges.
- Repository evidence readers share bounded manifest parsing. Each caller
  supplies its byte budget. Framework emitters share project manifests and
  the canonical web bootstrap for each supported Python framework.
