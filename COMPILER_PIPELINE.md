# Compiler pipeline — LLVM analysis, managed frontends, and incremental native migration (written for v0.15)

This page describes the LLVM, managed and native lab commands. For the routes behind `umig migrate`, see the [README](README.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

That release extended v0.11's scalar pipeline. It is a tested, incomplete experimental compiler, not a universal translator or production migration certificate.

## Commands

```sh
python migrator.py analyze llvm source.c llvm-out --trusted
python migrator.py analyze llvm-analyses source.c analyses-out --trusted
python migrator.py analyze clang source.c audit-out --functions f --trusted
python migrator.py analyze java Main.java java-out --trusted
python migrator.py analyze mlir source.c mlir-out --functions f --trusted
python migrator.py native flow project manifest.json native-out --trusted --compile --smt-optimize
python migrator.py mixed source.c mixed-out --functions f helper --trusted --compile
python migrator.py mixed source.c macro-out --functions f --trusted --compile --allow-constant-macros
python migrator.py thinlto lto-out main.c helper.c --trusted
umig Program.cs Program.py --from csharp --to python
umig native ownership-source . selection.json ownership-out --trusted --emit-rust
```

The strict C# route accepts closed console programs with top-level statements
or a single static `void Main`. It handles initialized `bool`, `int`, and `long`
locals, supported arithmetic, braced loops and conditionals, and bound scalar
`System.Console.Write` and `WriteLine` calls. Run the source with invariant
numeric formatting when comparing console output. The route rejects input,
checked overflow contexts, and exceptional execution. It resolves virtual
and interface methods for immutable local receivers of compiler-known classes.
This subset uses implicit constructors and parameterless scalar methods.

The ownership command binds `malloc(sizeof(int))` and `free` through Clang,
checks success and failure paths, and emits safe Rust for local allocations
with pointer aliases, null checks, reads, and literal writes. Single-owner
non-aliased allocations emit direct `Option<Box<[std::ffi::c_int]>>` storage;
aliased allocation sites retain fallible indexed storage (`Option<Vec<std::ffi::c_int>>`).
The command requires an issue-free ownership analysis and checks the generated source with `rustc`.

### Signed migration evidence

Install the optional certificate dependency with `python -m pip install -e ".[certificates]"`.
Provide an evidence manifest with `evidence` and `artifacts` keys. Evidence carries
the semantic and provenance SHA-256 digests, optional `semantic_artifact` path (checked
against `semantic_digest` by recomputing or matching the signed IR artifact), toolchain
versions, and function entries with a status and evidence description. Statuses are `proved`,
`bounded` with a positive `bound`, `tested-only`, or `unverified`. Artifact
paths use forward slashes and are relative to the supplied artifact root.
Signing writes a new certificate using an Ed25519 private PEM. Verification
uses the corresponding public PEM from an independently trusted source.

Function claims can attach independently replayed proof artifacts bound in the signed
artifact list:
- `finite_proof` (`bounded`): replays checked-i64 scalar IR (`verify_program.py`) on the declared input domain.
- `affine_proof` (`proved`): replays exact affine normal-form equivalence (`proof.py`).
- `native_finite_proof` (`bounded`): replays strict native `FunctionIR` model checking (`scalar_model_checks.py`).
- `smt_proof` (`proved`): replays Z3 total-domain bitvector equivalence (`smt.py`, `prove_defined=True`).

```sh
umig sign-cert evidence.json generated certificate.json --key private.pem
umig verify-cert certificate.json generated --key public.pem
```

Ruler accepts `--refinement-budget` to split a candidate domain using Z3
counterexamples. It records a restricted rule only after Z3 proves the
candidate total and equal on the retained integer box.

All output directories must be new. Trust is required for compiler operations on local source. These commands do not download dependencies or perform arbitrary build-system execution. `mixed` is an explicit partial migration path, not implicit fallback from strict translation. `--compile` compiles the two generated objects and performs a relocatable link, not a complete application build; external dependencies may still be unresolved. `thinlto` links a host executable and does not execute it. The MLIR command remains an unverified preview if MLIR is unavailable.

## LLVM integrations and boundaries

| Requested component | v0.12 implementation and boundary |
|---|---|
| TargetLibraryInfo | Actual LLVM InstCombine pipeline exercises target-library semantics in LLVM IR, including a `strlen`/`nobuiltin` regression. Direct TLI queries and a comprehensive cross-language registry remain incomplete. Existing registry has eight records. |
| SimplifyLibCalls | Actual LLVM library call simplification demonstrated under the host target triple; `nobuiltin` prevents folding. Source-level executable registry remains limited to two compiler intrinsics. |
| TableGen | JSON rules only; no TableGen generator or installed llvm-tblgen. |
| Clang AST Matchers | Clang JSON AST extraction, not the C++ AST Matchers API. New explicit constant-macro subset. |
| MLIR Dialects | Existing scalar `func`, `arith`, `cf` exporter, unverified in this environment. No universal dialect model. |
| MLIR Dialect Conversion | Optional invocation of `mlir-opt`; unavailable here. No legality-driven migration fallback. |
| LLVM Pass Manager | Actual LLVM new pass manager through llvmlite LLVM 20 and LLVM 19 C API. Scalar analysis scheduler is separate. |
| Alias Analysis | Actual LLVM `aa-eval`; independent restricted local inclusion-constraint solver. Not a general interprocedural alias proof. |
| MemorySSA | Actual LLVM `print<memoryssa>` analysis on verified LLVM IR. Not wired to HIR memory lowering or emission authorization. |
| ScalarEvolution | Actual LLVM `print<scalar-evolution>` plus existing scalar interval fixed point. No general termination proof. |
| Alive2 | Missing; Z3 total-expression validation, not an Alive2 replacement. |
| InstCombine | Real LLVM passes: SROA, InstCombine and SimplifyCFG. Separate source expression optimizer uses bounded typed e-graph and Z3. |
| FileCheck & lit | Not installed or integrated. Python unittest regression assertions and real executions. |
| ThinLTO | Actual Clang/LLD cross-unit link with per-build ThinLTO cache. No persistent repository-wide build integration. |
| LLVM ADT | Not integrated; Python internal representations remain. |

LLVM C API analysis runs in a bounded child process. Its printer output is retained as a human-readable artifact and is not assumed to be a stable structured interface. LLVM module verification and passes do not constitute source equivalence. Compiler input and external headers remain trusted. LLVM major versions can differ between the llvmlite and C API tools; reports record the shared library actually used.

## E-graph and analysis scope

`compiler_pipeline/egraph.py` implements typed e-classes, union-find, congruence rebuilding, a bounded rule set, and deterministic positive-unit-cost extraction. The optimizer only considers smaller candidates. Every emitted rewrite must pass original-expression Z3 disequality checking on the supported total bitvector domain and the target-domain validator; unsupported arithmetic, unknown, counterexample or unavailable solver retains the original. This is not full-language equality saturation or a whole-program equivalence proof. No solver installation changes default artifacts because `--smt-optimize` remains explicit.

`points_to.py` supports address, copy, load and store inclusion constraints, allocation-site identities, transitive escape propagation and conservative unknown external memory. LLVM extraction models a restricted local pointer subset. Unknown calls, aggregate/vector values, nonpointer stores and other unmodeled pointer operations report incomplete models. There is no interprocedural heap abstraction, precise field/offset tracking, or safety proof. This report never authorizes emission. The previous straight-line Clang malloc/free ownership audit remains available separately.

### Current analysis algorithms

The e-graph indexes canonical terms by hash and repairs parents of merged classes in batches. Extraction computes semantic digests for equal-cost tie breaks and keeps the deterministic unit-cost policy. [egg paper](https://arxiv.org/abs/2004.03082)

The points-to solver uses an ordered worklist. A change wakes the constraints that read the affected pointer or memory cell. Escape propagation also wakes loads that now need to account for external writes. The input order and iteration budget retain their original meaning. [SVF Andersen worklist implementation](https://svf-tools.github.io/SVF-doxygen/html/AndersenWaveDiff_8cpp_source.html)

SMT validation can load the shared library bundled in the optional `z3-solver` wheel when system discovery finds no Z3 library. The solver remains opt-in for native rewrites. Pointer extraction was exercised with llvmlite 0.50 and LLVM 22. [Z3 installation](https://github.com/Z3Prover/z3) · [llvmlite release notes](https://llvmlite.readthedocs.io/en/v0.50.0/release-notes.html)

## Mixed C/C++ migration

`mixed` lowers only an explicitly selected, closed scalar call graph. The source must pass Clang extraction and strict lowering. The original file is untouched. In a copy of the source, the selected function bodies are replaced with calls to C ABI wrappers that use compiler-derived primitive signatures; unselected code remains original. The generated C++ wraps lowered functions in a distinct namespace and checks primitive width/signedness at compile time. The report separates original source bytes, selected original body bytes and unselected original bytes, not a misleading line-based migration percentage. Build flags, headers and libraries remain caller obligations. Source-sensitive macros (`__FILE__`, `__BASE_FILE__` etc.), interposition, instrumentation and build context can change behavior; a full program differential check remains necessary.

The opt-in constant-macro path accepts compiler-expanded, side-effect-free integer expression trees from local expansion locations; other macros still reject. It retains the original AST arithmetic contract and validates the source domain. It does not authorize arbitrary macro expansion, preprocessing-dependent builds or function-like macros containing mutable expressions. The resolved expression participates in the semantic digest, but external headers/build environment are not fully snapshotted by this command.

## Remaining work

See ARCHITECTURE.md and validation/README.md for the outstanding milestones and measured evidence. Open work includes a universal managed/native emission pipeline, production-scale codebase migration, general ownership and effect modeling, Alive2, TableGen, lit/FileCheck, and verified MLIR.
