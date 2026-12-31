# Intermediate representation

This draft specifies the native scalar IR. The pipeline builds MIR from structured HIR. Native emission consumes MIR loop reachability, closed call edges, and interval results. Java and C# use a shared managed scalar representation. The portable path has its own lowering.

## Structured HIR

`compiler_pipeline.native.semantic_core.FunctionIR` describes a scalar expression function. `compiler_pipeline.native.flow_engine.Program` describes a closed set of structured functions with typed local declarations, assignments, branches, loops, returns and resolved direct calls. Values carry a typed expression and an ordered sequence of calls. Each call has a result slot, symbol, selected signature and typed arguments.

Integer types specify signedness and width explicitly. The supported IDs are `i8`, `i16`, `i32`, `i64`, `i128` and their unsigned `u` counterparts. Native comparisons produce `u8` with values in the range 0–1. Source frontends resolve promotions and conversion types before MIR construction.

The native source profile records the language, ABI, signed wrapping option, and Rust overflow and panic options. Integer operations use their resolved type and operation semantics, including overflow, rounding and the treatment of invalid division. Use the source profile to interpret operations that carry no explicit semantics override. Switching targets must preserve the source contract over the domain accepted by validation.

## Scalar MIR version 1

A program summary carries `schema: "scalar-mir-v1"` and `ir_version: 1`. Its `functions` map contains per-function MIR objects with the same `ir_version`. A function records its entry block, parameter definitions, return type, source profile and block map. Historical function objects without an explicit version are accepted as version 1. Unsupported explicit versions are rejected by the function validator.

Each block records predecessors, phi definitions, operations and a terminator. Phi inputs are keyed by predecessor. MIR construction computes exact dominators, immediate dominators, and dominance frontiers to place minimal iterated-dominance-frontier (IDF) phis and rename definitions in dominator-tree preorder. Operations define an SSA ID with a type, expression and use bindings. Terminators are jumps, two-way branches or returns. Their operands resolve against definitions available at that point. Optional `parameter_bounds` records explicit parameter interval contracts for downstream interval analysis and export. The validator checks the graph structure, types and dominance. Derivation replay compares validated MIR with a fresh build from its source HIR.

The program summary includes direct and transitive call edges, function effects and `call_effects`. Call summaries are indexed by caller and block and identify the result slot and resolved callee. The closed scalar model can read and write local scalar state. It excludes allocation, deallocation and I/O. Arithmetic may still require a source-domain check. The contract's determinism applies to defined execution and gives no assurance of termination. Reachable external calls, addressable memory and exception dispatch are outside this format's supported lowering.

## Scalar MIR version 2

`compiler_pipeline.mir.build_v2`, `validate_v2`, and `summarize_v2` produce and validate `schema: "scalar-mir-v2"` with `ir_version: 2`, keeping `validate()` strictly pinned to version 1 for backward compatibility. Version 2 adds:

- `external_effects`: mapping external symbol names to explicit effect contracts from `{local_scalar, memory_read, memory_write, allocation, deallocation, io, may_trap, unknown}`.
- `exceptional_targets` on block terminators: exceptional control-flow successors that participate in predecessor consistency, reachability, dominance, phi input, and SSA def/use validation.
- `ownership`: structured allocation-site annotations (`sites`, `single_owner_sites`, `aliased_sites`, `escaping_sites`) validated for site membership and single-owner/aliased disjointness.

## Remaining extension points

- Full codegen directly from `umig-lir-v1` (replacing per-language UIR emitters) remains a separate future milestone.
- Concurrency/atomics, arbitrary raw pointer arithmetic, external FFI summaries, and unbounded loop equivalence proofs remain future work.

## Unified Native/Managed LIR (`umig-lir-v1`)

`compiler_pipeline/lir.py` defines `schema: "umig-lir-v1"` (`ir_version: 1`), a single canonical SSA/CFG representation bridging native and managed IRs:

- **Explicit semantic contracts**: Every function and module carries a validated `SemanticContract` (`runtime_model`, `abi`, `signed_overflow`, `unsigned_overflow`, `division_mode`, `invalid_division`, `shift_semantics`, `null_deref`, `bounds_check`, `memory_management`, `aliasing_model`, `evaluation_order`, `exception_model`).
- **Unified typed handles**: `ptr` (native pointers/borrows) and `ref` (managed object/container references) explicitly encode `elem`, `region` (`stack`, `heap`, `gc_heap`, `arena`, `static`, `managed_cell`, `external`), `mutability` (`const`/`mut`), `nullable`, and `ownership` (`raw`, `unique`, `shared`, `gc_shared`, `borrowed_shared`, `borrowed_mut`, `value`).
- **Adapters**: `from_scalar_mir` (`scalar-mir-v1`/`v2`), `from_uir` (`UIRModule`), `from_ownership_report` (`ownership_flow`), and `from_managed_scalar_ast` (javac/Roslyn scalar trees).
- **Sound lowering & optimization**: `optimize_lir` performs contract-aware constant folding, algebraic identities, scalar copy propagation (never collapsing pointer/reference provenance), and dead pure instruction elimination. `lower_lir_for_target` preserves source semantic variants and selects sound native ownership (`unique` for single-owner non-escaping sites; `arena`/`shared` for aliased or externally mutated sites).
- **Validation & digest**: `validate_lir_function` and `validate_lir_module` check Cooper-Harvey-Kennedy SSA dominance including `exceptional_targets`, memory op attributes, and contracts. `lir_semantic_digest` produces a canonical location-independent SHA-256 digest.

## Memory-Model Equivalence (`umig-memory-equivalence-v1`)

`compiler_pipeline/memory_model.py` combines flow-insensitive Andersen inclusion points-to (`compiler_pipeline/points_to.py`) with bounded path-sensitive ownership, borrow, lifetime, nullability, bounds, and object-mutation exploration over `umig-lir-v1`. `verify_memory_equivalence` verifies five explicit dimensions: `pointers`, `ownership`, `aliasing`, `lifetimes`, and `object_mutation`. It rejects unsound lowerings such as exclusive `unique` ownership for aliased sites, deep clones that break alias-observable mutations, `MUTABLE_ALIAS_CONFLICT` under `xor_mutability`, `STACK_ESCAPE_DANGLING`, `FREE_WHILE_BORROWED`, leaks on normal or exceptional paths, and dropped/spurious observable mutations.

## IR Transformation Verification (`umig-ir-verification-v1`)

`compiler_pipeline/ir_verify.py` verifies source-to-target transformation chains (`verify_lir_transformation` and `verify_pipeline`):

- Pure-Python static semantic-variant preservation matrix (`overflow_variants`, `division_variants`, `shift_variants`, `short_circuit_and_traps`, `null_bounds_exceptions`, `memory_model`).
- Normalized symbolic DAG equivalence for acyclic scalar functions with automatic Z3 `QF_BV` SMT escalation when `z3-solver` / `libz3` is installed.
- Deterministic reference LIR interpreter (`eval_lir_function`) supporting fixed-width overflow/division/shift variants, heap aliasing, containers, and exceptional edges for exhaustive bounded proofs or corner-case differential checking.
- Integrated into `umig verify-ir`, `umig universal --verify-lir` (bypasses cache), `universal_migrator/schemas.py`, and Ed25519 certificate replay (`lir_equivalence_proof` in `compiler_pipeline/certificate.py`).

New serialized IR formats should carry their own explicit version. Format versions are separate from semantic, provenance and artifact digest domains.
