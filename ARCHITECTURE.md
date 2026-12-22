# Architecture and release boundaries

The target remains lossless source -> HIR -> MIR -> LIR -> target lowering -> verification. The current implementation is not that complete architecture. The dispatcher stays strict by default, with legacy-portable explicitly opt-in. All semantic/hash regressions from earlier releases remain covered by tests.

| Layer | Actual boundary |
|---|---|
| Source | Clang AST, narrow native/Rust parsers, and compiler-attributed javac and Roslyn trees for strict managed console programs. |
| HIR | Typed scalar/native structured flow and explicit source profiles. Legacy object/reference/managed engines remain separate. |
| MIR | Validated minimal-IDF scalar CFG/SSA (`scalar-mir-v1`) plus `scalar-mir-v2` (explicit external effects, exceptional CFG edges, and ownership annotations), conservative interval fixed point with parameter bounds, call dependency graph, and bounded expression e-graph with Ruler rule ingestion. Actual LLVM analyses run on separate compiler-generated IR. |
| LIR | Unified native/managed SSA/CFG representation (`umig-lir-v1` in `compiler_pipeline/lir.py`) bridging `scalar-mir-v1`/`v2`, `UIRModule`, `ownership_flow`, and managed scalar ASTs, with explicit semantic contracts and region/ownership-typed handles. Existing native LLVM/MLIR exporters remain separate preview/inspection routes. |
| Lowering | Strict native scalar/flow, shared Java and C# scalar emission to Python, safe Rust for local C allocations (direct `Option<Box<[c_int]>>` for single-owner sites and indexed storage for aliased sites), selected mixed C/C++ wrapper migration, and contract-preserving `lower_lir_for_target`. |
| Verification | Hash domains, native compilation and finite differential checks, Z3 total-expression checks, pure-Python `umig-ir-verification-v1` + `umig-memory-equivalence-v1` (with automatic Z3 `QF_BV` escalation), and signed certificates replaying `finite_proof`, `affine_proof`, `native_finite_proof`, `smt_proof`, `lir_equivalence_proof`, and `semantic_artifact` digests; no general whole-program equivalence proof. |

## Java to C#

`compiler_pipeline/java_csharp/` is a separate closed-world translator written against javac's own tree and symbols. It does not use LIR: it keeps classes, dispatch and exceptions as they are, because C# has them too. `Translator.java` drives it, `World.java` decides what is reachable, `Emitter.java` writes C#, and `runtime/` holds the hand-written bottom layer. See [docs/JAVA_CSHARP.md](docs/JAVA_CSHARP.md).

## Universal engine gate

`universal_migrator/uir/closed.py` runs after type inference and before every emitter. A frontend that meets something it cannot represent leaves a marker; the gate rejects any module that still contains one, or that uses a name, function, type or method nobody defined.

## Known Gaps

- The portable Python frontend, typed program and emitter live in `universal_migrator/` with `rich.py` as an in-repo compatibility shim (excluded from built wheels). Native and portable lowering still use separate IR models.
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
| Complete hygiene/refactor | Partial. Existing legacy large modules remain. |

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

- `migrator.py` imports each command's implementation when it dispatches that command.
- The typed Java and C# frontends share array and loop lowering in `rich.py`.
  The lowering evaluates the array, fill value, and copy arguments in source
  order. An iterator runs before a `continue` in its own loop and after normal
  body completion. Nested loops own their iterator and jumps.
- `adapter_runtime.py` binds the existing C, C++, and Rust module APIs to their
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
