> Historical v3 design notes. Recorded results are not validation of the current release.

# Systems-language migrator v3

C17, C++20 and Rust 2021. Incremental upgrade of v2; Python 3.11+, no third-party Python dependencies. Use Clang and Clang++ for native C/C++ extraction and verification, and rustc for Rust validation. Compiler/execution features are for trusted source only; there is no security sandbox.

## What changed

- Shared IR 3.0: typed comparisons, bitwise operations (unsigned C/C++, integer Rust), lazy selection, short-circuit logic and explicit sequencing. Clang frontends now accept initialized scalar locals, simple assignment, blocks, conditional expressions, if/else and early returns. Pure locals are substituted as SSA-style expressions, not a full CFG/SSA compiler. Sequence nodes retain discarded initializer evaluations. Branch-sensitive interval refinement supports direct parameter/literal comparisons. Unsupported loops, calls, pointers and observable effects reject. Complexity limits prevent unbounded substitution.
- Portable wrapping and saturating add/subtract/multiply helpers for C/C++ targets, including narrow integer promotions. Signed wrap helpers avoid implementation-defined out-of-range signed casts. Rust output uses explicit wrapping/saturating methods when necessary. C signed narrowing, exceptional division, signed C/C++ bitwise representation and 128-bit C/C++ targets remain restricted.
- Rust source extraction: strict typed grammar for integer functions, typed immutable locals, if/else expressions, integer operators, casts and explicit wrapping/saturating methods. Literals must have explicit suffixes; no macros, traits, references, loops or dependency resolution. rustc validation required by default. `allow_uncompiled=True` is a model-only opt-in, not compiler-verified source.
- Native verifier checks C/C++ compiler ABI widths, Rust pointer width, uses separate fresh working directories per execution, and keeps sanitizer instrumentation. These checks do not establish complete ABI/layout compatibility or isolate malicious code. Output/exit comparisons are limited to supplied inputs and observable streams.
- `verify_models`: finite-domain exhaustive comparisons for small domains, deterministic sampling otherwise, with counterexample shrinking. It does not prove generated machine code.
- `project_migration.py`: selected independent functions across multiple files, fail-closed export, one target translation unit per function, CMake or Cargo metadata, generated headers, source/IR/code hashes and report. Optional compilation checks; no implicit build scripts, no linking of source dependencies. Rejects unsupported selections as a whole, without writing a partial project.
- All existing adapter catalogs remain available. Legacy catalog operations are not proof of semantic migration.

## Example: C to Rust

```python
import c_adapter as c
import rust_adapter as rust

# source.c:
# int adjust(int x) { if(x < 0) return x+1; return x-1; }
f = c.extract_scalar_functions('source.c', ['adjust'], trusted=True)[0]
r = c.migrate_semantic_function(f, rust, target_profile=rust.semantic_profile(
    rust_overflow_checks=True, rust_panic='unwind'))
print(r['code'])
```

For unsigned C arithmetic, a full-width operation can use Rust `wrapping_add`. Signed C operations that might overflow are rejected unless the declared domain or path analysis establishes safety. Supplied bounds are caller obligations, not automatically generated runtime checks. `strict=False` is a conditional preview.

## Example: Rust to C

```python
import rust_adapter as rust
import c_adapter as c

# source.rs:
# pub fn increment(x: i32) -> i32 { x.wrapping_add(1i32) }
profile = rust.semantic_profile(rust_overflow_checks=True, rust_panic='unwind')
f = rust.extract_scalar_functions('source.rs', ['increment'], profile=profile, trusted=True)[0]
print(rust.migrate_semantic_function(f, c)['code'])
```

Without rustc, use `allow_uncompiled=True` only to preview the restricted Rust model. The result explicitly reports `model_only_uncompiled_source`.

## Selected-function project export

Create `selection.json`:

```json
{
  "target_profile": {"language": "rust", "rust_overflow_checks": true, "rust_panic": "unwind"},
  "selections": [
    {"file": "source.c", "functions": ["adjust"], "source_profile": {"language": "c", "abi": "LP64"}}
  ]
}
```

```sh
python project_migration.py ./original selection.json ./generated --trusted --compile
```

Target languages `c`, `cpp`, `rust` are supported. The generated report distinguishes `GENERATED_NOT_COMPILED`, `COMPILE_CHECK_PASSED`, `GENERATED_COMPILE_NOT_VERIFIED` and `REJECTED_NO_OUTPUT`. C/C++ compilation checks are object compilation, not linked-library tests. Cargo output is a standalone library project. The CLI does not migrate arbitrary project dependencies or automatically replay compile databases.

## Tests

```sh
python -m unittest -v test_semantic_core test_native_scalar_semantics
```

Recorded run: 34 tests, 32 passed, 2 skipped (rustc unavailable). The expanded test suite compares 3,120 native C/C++ wrapping and saturating operation/operand cases against the reference evaluator using UBSan; it also tests native C↔C++ branching, discarded UB, short circuit, ABI mismatch, separate execution directories, unsupported memory effects, Rust subset parsing, project compilation and model counterexample shrinking. See `validation/historical/test-results.txt`. Test count is not a coverage percentage or evidence of arbitrary migration. No native Rust compilation was performed in the delivered environment.

## Still outside the verified subset

Full universal migration is not implemented. Remaining major work: lossless full-language syntax, compiler-backed Rust HIR/MIR extraction, loops and recursion, arbitrary calls, full CFG/SSA, dataflow and interprocedural alias/ownership inference, dynamic allocation translation, arrays/structs/classes/templates/traits as executable IR, floating point, panic/exception/unwind propagation, concurrency, atomics, automatic dependency resolution, build configuration replay, complete ABI/FFI layout checks, and whole-repository differential execution. Existing catalog and ownership evidence APIs remain separate from verified executable IR. No upstream repositories or complete latest `migrator.py` were available for integration testing. The native verifier compares only supplied input/output observations; not a proof of native equivalence. See v2 documentation in `README-v2.md` for earlier API contracts (superseded by this file where they conflict).
