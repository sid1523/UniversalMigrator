# Intermediate representation

This draft specifies the implemented native scalar IR and records the extension points for unification. The current pipeline builds MIR from structured HIR and uses MIR analysis to inform native emission. The managed and portable paths still have their own lowering.

## Structured HIR

`semantic_core.FunctionIR` describes a scalar expression function. `flow_engine.Program` describes a closed set of structured functions with typed local declarations, assignments, branches, loops, returns and resolved direct calls. Values carry a typed expression and an ordered sequence of calls. Each call has a result slot, symbol, selected signature and typed arguments.

Integer types specify signedness and width explicitly. The supported IDs are `i8`, `i16`, `i32`, `i64`, `i128` and their unsigned `u` counterparts. Native comparisons produce `u8` with values in the range 0–1. Source frontends resolve promotions and conversion types before MIR construction.

The native source profile records the language, ABI, signed wrapping option, and Rust overflow and panic options. Integer operations use their resolved type and operation semantics, including overflow, rounding and the treatment of invalid division. Use the source profile to interpret operations that carry no explicit semantics override. Switching targets must preserve the source contract over the domain accepted by validation.

## Scalar MIR version 1

A program summary carries `schema: "scalar-mir-v1"` and `ir_version: 1`. Its `functions` map contains per-function MIR objects with the same `ir_version`. A function records its entry block, parameter definitions, return type, source profile and block map. Historical function objects without an explicit version are accepted as version 1. Unsupported explicit versions are rejected by the function validator.

Each block records predecessors, phi definitions, operations and a terminator. Phi inputs are keyed by predecessor. Operations define an SSA ID with a type, expression and use bindings. Terminators are jumps, two-way branches or returns. Their operands resolve against definitions available at that point. The validator checks the graph structure, types and dominance. Derivation replay compares validated MIR with a fresh build from its source HIR.

The program summary includes direct and transitive call edges, function effects and `call_effects`. Call summaries are indexed by caller and block and identify the result slot and resolved callee. The closed scalar model can read and write local scalar state. It excludes allocation, deallocation and I/O. Arithmetic may still require a source-domain check. The contract's determinism applies to defined execution and gives no assurance of termination. Reachable external calls, addressable memory and exception dispatch are outside this format's supported lowering.

## Planned extension points

- Catalog-backed and external calls need their own effect contracts. Unknown effects need an explicit conservative representation before they can authorize lowering.
- Exception-aware control flow will carry separate normal and exceptional successors. These successors will participate in predecessor, dominance and phi validation.
- Ownership annotations will record allocation identity, aliasing, lifetime and transfer facts as those analyses become available. Version 1 has no ownership fields.
- The portable `rich.TypedIR` and strict scalar HIR models still need a common type hierarchy. A common LIR and MIR-driven emission across all targets remain separate milestones.

New serialized IR formats should carry their own explicit version. Format versions are separate from semantic, provenance and artifact digest domains.
