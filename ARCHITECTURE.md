# Architecture and release boundaries

The target remains lossless source -> HIR -> MIR -> LIR -> target lowering -> verification. The current implementation is not that complete architecture. The dispatcher stays strict by default, with legacy-portable explicitly opt-in. All semantic/hash regressions from earlier releases remain covered by tests.

| Layer | Actual boundary |
|---|---|
| Source | Clang AST, narrow native/Rust parsers, javac attributed trees for strict Java-to-Python, and explicit Roslyn inspection. |
| HIR | Typed scalar/native structured flow and explicit source profiles. Legacy object/reference/managed engines remain separate. |
| MIR | Validated scalar CFG/SSA, conservative interval fixed point, call dependency graph, bounded expression e-graph. Actual LLVM analyses on separate compiler-generated IR. General memory/ownership/effects and exception edges not unified. |
| LIR | Existing native type and arithmetic lowering, separate compiler-generated LLVM inspection, experimental MLIR textual preview. No common authoritative emission LIR. |
| Lowering | Strict native scalar/flow and narrow Java-to-Python; selected mixed C/C++ wrapper migration. No automatic unproven fallback. |
| Verification | Hash domains, native compilation and finite differential checks, Z3 total-expression checks; no general equivalence proof. |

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
| Counterexample-guided refinement | Counterexamples returned; automatic refinement of rules remains pending. |
| Semantic dependency graphs | Native scalar function fingerprints/closure; no large-project orchestration. |
| Language-specific profiles | Existing native integer profiles and narrow Java integer contract; managed and object semantics incomplete. |
| Compiler-backed Java and C# | Strict Java-to-Python lowers javac trees directly. C# Roslyn inspection and the compiler-checked managed command are explicit and require the .NET 10 SDK. |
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
- MIR summary construction uses one CFG per function for SSA and call edges.
  Invalidation follows callers in the union of the old and new dependency
  graphs, which covers removed functions and changed edges.
- Repository evidence readers share bounded manifest parsing. Each caller
  supplies its byte budget. Framework emitters share project manifests and
  the canonical web bootstrap for each supported Python framework.
