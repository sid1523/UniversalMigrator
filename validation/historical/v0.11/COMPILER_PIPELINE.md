# v0.11 — compiler infrastructure milestone

This release builds on v0.10 without relaxing the strict default or pretending that compiler-inspired Python implementations are LLVM components. The existing native flow frontend now constructs a CFG and SSA analysis view before lowering. Structured flow IR still drives the final C/C++/Rust emitter. Legacy managed and object paths are not consolidated.

## Usage

```sh
# Existing native flow export, deterministic default
python migrator.py native flow project manifest.json out --trusted --compile
# Explicit optional Z3-validated expression optimization
python migrator.py native flow project manifest.json optimized --trusted --compile --smt-optimize
# Real Clang + LLVM inspection (optional llvmlite)
python migrator.py analyze llvm file.c llvm-out --trusted
# AST-based calls and restricted C ownership events
python migrator.py analyze clang file.c audit-out --functions f --trusted
# JDK compiler semantic tree inspection, not yet a translation frontend
python migrator.py analyze java Main.java java-out --trusted
# Standard-dialect textual preview; validation/conversion requires mlir-opt
python migrator.py analyze mlir file.c mlir-out --functions f --trusted
```

Each analysis command requires a new output directory. LLVM and Java inspections are independent analyses, not semantic certification. `mlir` writes a preview and reports `UNAVAILABLE` with nonzero exit status if `mlir-opt` is missing. Its conversion flags have not been exercised against an installed MLIR version. Use only on trusted files. No implicit project build, dependency download, or untrusted compiler execution is authorized.

## What is implemented

| Requested component | Delivered scope |
|---|---|
| TargetLibraryInfo | Declarative language/ABI-keyed registry: 8 symbol records; not actual LLVM TLI, OS/version/locale bindings are not established |
| SimplifyLibCalls | Two executable compiler-intrinsic rules (`__builtin_expect` with a literal hint, `__builtin_abs` with a representable signed literal). Six libc entries remain review-only; no name-based replacement of ordinary calls |
| TableGen | Validated JSON-driven rule lookup; no LLVM TableGen generator |
| Clang AST Matchers | Real Clang JSON AST semantic traversal; direct call inventory, restricted C malloc/copy/free events; not the C++ AST Matchers API |
| MLIR dialects | Textual `func`, `arith`, `cf` preview for total scalar CFGs; no custom dialect, no compiler-verified output here |
| MLIR conversion | Optional real `mlir-opt` invocation; unavailable/untested in this environment; no automatic fallback |
| Pass Manager | Deterministic run-scoped dependency scheduling and semantic-keyed analysis cache; actual LLVM new pass manager for optional inspection |
| Alias Analysis | Existing finite ownership event analyzer fed by straight-line Clang extraction. Not general alias or Andersen points-to analysis |
| MemorySSA | Not implemented; scalar SSA is not MemorySSA |
| ScalarEvolution | Interval fixed point with widening on scalar SSA; not LLVM SCEV, no recurrence or termination proof |
| Alive2 | Not installed or integrated; actual Z3 QF_BV checks only total typed expression models |
| InstCombine | Real LLVM SROA, InstCombine, SimplifyCFG on compiler-produced LLVM IR through llvmlite; separate optional bounded SMT-gated source expression simplification |
| FileCheck & lit | Not integrated; unittest regressions and executable differential tests added |
| ThinLTO | Not integrated; source-level call dependency closure/invalidation only |
| LLVM ADT | Not integrated; Python data structures |

## Invariants and verification

- CFG block edges and phi predecessor sets must agree; SSA definitions are unique and dominate uses (including edge uses of phi operands). Phi types match incoming definitions. Phi insertion is liveness-based and may include redundant phis. Analysis reports are location-independent, and do not include Clang pointer IDs.
- Scalar ranges are overapproximations, widened at merges; call results are full type ranges. No proof of memory effects, exceptions, resource usage or termination. The existing strict semantic-core domain validator still controls target emission.
- The pass cache lives within a run; no persistent cross-machine cache or automatic incremental rebuild. The dependency graph invalidates modified/removed functions and transitive callers across old/new graphs.
- Z3 checks disequality of before/after bitvector expressions under explicit parameter bounds. Only `unsat` authorizes a replacement, and the candidate must pass the existing target-domain validation. Unsupported, unknown, unavailable or counterexample results retain original code. Rewrites are opt-in because installing Z3 should not change default output. The solver is not an Alive2 substitute for poison/undef/memory/whole-program validation.
- LLVM optimization verifies module structure before and after actual passes; it does not establish source-to-target equivalence or authorize migration.
- Clang audit recognizes direct calls and candidate registry names, does not prove ordinary library symbol binding. Ownership extraction deliberately accepts only local straight-line C allocation/copy/free/null statements, with standard allocator/no-interposition assumptions. Unsupported branches, pointer arithmetic, effects and unknown statements reject the ownership model. No safe Rust code is inferred.
- MLIR preview supports total fixed-width scalar arithmetic and control flow only, with restricted casts; rejects non-total arithmetic and calls. It is not an authoritative LIR or an independently verified conversion. The optional converter returns status rather than inventing success.
- JDK `JavacTask` parses and analyzes actual source with annotation processors disabled and empty external class/source paths. Resolved types and UTF-16 source positions are returned. The Java strict translator still uses its existing narrow parser; the inspection does not authorize migration.

## Remaining milestones

The full lossless source/CST → HIR → MIR → LIR → target hierarchy, single managed/native semantic model, complete CFG for all languages, general ownership/points-to and escape analysis, MemorySSA, interprocedural effects and abstract interpretation, compiler-backed C# and Java-to-HIR, full e-graphs/equality saturation, Alive2, CEGAR, MLIR legality-driven fallback, standard-library and dependency mapping across languages, automated incremental FFI, real repository-scale validation and performance metrics remain incomplete. Existing explicit FFI generator is retained; no automatic fallback is enabled. Ten successful real repositories and a successful >10,000-line migration remain unmet, and no safe Rust percentage is measured. See `validation/` for actual results.
