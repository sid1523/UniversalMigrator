# Architecture and release boundary

This is a compiler infrastructure milestone built on v0.10 correctness hardening, not the completion of the proposed compiler rewrite. See [COMPILER_PIPELINE.md](COMPILER_PIPELINE.md) for new implemented boundaries and exact status.

## Implemented boundary

- `semantic_core.py`: fixed-width type, integer semantics, interval/domain validation, expression evaluation and native scalar lowering. `java_scalar.py` consumes its explicit Java arithmetic contract and evaluator; it does not use the erased-width legacy IR. Java lowering is still its own narrow entry-program frontend and emitter, not full HIR/MIR integration.
- `flow_engine.py` / `rust_flow.py`: structured mutable locals, explicit calls, control flow, shared core expressions and native lowering. A validated scalar CFG/SSA sidecar is now built before lowering; structured HIR remains the emission input. Full effects and general memory analysis are not implemented.
- `adapter_runtime.py`: shared catalog parsing and fragment lowering, consolidated from the identical implementation duplicated in the three language adapters. `adapter_catalogs/` separates generated inventory data; `c_adapter.py`, `cpp_adapter.py`, `rust_adapter.py` retain their public APIs. These modules are no longer standalone single-file distributions. The fragment catalog is a compatibility layer, not an alternative proof engine.
- `migrator.py`: strict dispatcher with no implicit legacy fallback. Older tuple-based typed, object, reference and scalar engines remain as explicitly opted-in compatibility routes. Direct imports of legacy internal modules are not guarded by the dispatcher.
- `project_migration.py`, `flow_project.py`: independent semantic/provenance/artifact digests; reports retain per-file hashes and provenance records. A digest match is identity under the documented normalization, not proof of equivalent behavior.

## Target hierarchy (proposed, not implemented)

| Layer | Required invariant before crossing boundary |
|---|---|
| Lossless source | Token, trivia and span round-trip; source identity separate from semantics |
| HIR | Resolved symbols, overloads, type widths, source-specific arithmetic, generics and effects |
| MIR | Explicit CFG, SSA definitions dominate uses, phi inputs match predecessors; lifetime/ownership/effect obligations represented |
| LIR | Resolved layout, ABI, fixed-width operations, atomic orderings and calling conventions |
| Target lowering | Every operation justified by a declared rule or compatibility runtime; unsupported contracts reject |
| Translation validation | Typed transformation trace, solver obligations under explicit models, executable differential evidence where applicable |

## Outstanding milestones

P0: finish moving Java, C#, Python and legacy native frontends to the shared semantic representation without erased-width arithmetic; model exceptional execution and source-specific types. Current strict coverage is intentionally narrow, and older paths can still mismatch when explicitly enabled.

P1: compiler-backed Java and C# frontends, automatic ownership-event extraction from Clang ASTs, full CFG/SSA, interprocedural/escape/points-to analysis and effect tracking. Build abstract interpretation on the common MIR. Add SMT translation validation with explicit assumptions and counterexamples. Introduce typed e-graph rules only after equivalence contracts exist; never optimize on a rule whose side conditions are unknown.

P2: standard library/dependency registry, incremental FFI migration and semantic dependency graph. Benchmark real pinned repositories with build/test/run and behavioral checks; separate compiler-assisted ports from independent IR migration. Measure emitted native/retained FFI code, safe Rust, manual interventions, runtime and memory. Target ten small repos before claiming broad applicability.

P3: migrate and behaviorally validate a real codebase over 10,000 lines. No such result is claimed in this release.
