# Intermediate representation

This draft specifies the native scalar IR. The pipeline builds MIR from structured HIR. Native emission consumes MIR loop reachability, closed call edges, and interval results. Java and C# use a shared managed scalar representation. The portable path has its own lowering.

## Structured HIR

`semantic_core.FunctionIR` describes a scalar expression function. `flow_engine.Program` describes a closed set of structured functions with typed local declarations, assignments, branches, loops, returns and resolved direct calls. Values carry a typed expression and an ordered sequence of calls. Each call has a result slot, symbol, selected signature and typed arguments.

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

- The portable `universal_migrator` TypedIR and strict scalar HIR/MIR models still use separate type hierarchies. A common LIR and MIR-driven emission across all targets remain separate future milestones.
- General interprocedural heap/alias proofs and managed exception lowering beyond `scalar-mir-v2` validation remain future work.

New serialized IR formats should carry their own explicit version. Format versions are separate from semantic, provenance and artifact digest domains.
