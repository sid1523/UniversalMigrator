# Universal Migrator engineering audit and roadmap

14 December 2026 · v0.15.0 working tree · base commit `46394ed0d4fbe6d3942a78fce6694ce570b8af2e`

## Release decision

**Keep this build experimental. Fix the broken package and output handling before expanding language coverage.** The project has multiple useful translators, a strong foundation for modeling fixed-width arithmetic and a repository planner. Today a caller can also receive a successful migration after a calculation changes value, a reachable function disappears or an output replaces another file. Those are the highest-cost failures because downstream users can miss them.

The next release should make one promise precise. For a named source subset and build target, either produce an artifact with explicit evidence of what was preserved or explain where and why translation stopped. Keep the broad UIR path available for exploration, with an explicit record of every skipped or approximated construct.

### Measured baseline

| Question | Result | What it establishes |
|---|---:|---|
| Does the current package load? | 194 of 218 modules imported | 24 failures in the checkout, all through the empty shared catalog |
| Does the CLI load? | 35 of 42 help paths worked | 7 subcommands fail before argument handling |
| Can the normal suite run? | 12 collection errors | Default pytest stops before executing the suite |
| What ran with collection errors tolerated? | 299 passed, 6 failed, 48 skipped | 353 collected tests, plus 2,237 passing subtests reported separately |
| What did that run exercise? | 20,672 of 34,654 statements, 59.65% | Partial Windows line coverage. 29 packaged modules with executable statements recorded zero hits |
| Can UIR emit a trivial program? | 30 of 30 cross-language directions | All generated outputs for the addition fixture were nonempty |
| Do both sides run and agree? | 20 of 20 comparable directions for addition | Five source and target languages with available toolchains. No C# compiler on this host |
| How many pinned entry files pass the benchmark check? | 53 of 60, including four with no counted declarations or main statements | Fresh file-level validation. No upstream application behavior measured here |

**Evidence files** — [400-file inventory](inventory.csv) · [pytest outcomes](tests.csv) · [24 probe programs and observations](probes.json) · [60 entry-file results, revisions and digests](entries.csv)

## 1. Scope and confidence

I reviewed the live checkout. It contained 310 tracked files present on disk and 90 untracked files outside ignore rules. Relative to HEAD, 157 tracked files were modified and 45 deleted. **79 of the 218 modules selected by the package configuration were untracked**, including the UIR code. A build of HEAD represents a different product. Preserve the complete intended snapshot before attempting a release. Check any staging list for intentional deletions and local-only material.

I read and fingerprinted all 400 first-party files in scope, parsed and compiled all 326 Python files (65,863 physical lines, 2,523 function definitions), inspected module structure and imports, parsed JSON and TOML, and traced the main execution paths, tests, workflows and benchmark contracts. There are 49,446 Python lines across the 218 packaged modules. The inventory records each file's hash, size in lines, structural counts, imports, largest function, import result and measured coverage where applicable. Original file hashes were checked again after testing.

This combines whole-tree automated inspection with manual review of the key paths and concrete failure cases. It is not a line-by-line manual certification of every implementation or every generated runtime. Third-party checkouts, ignored output trees, tool caches, deleted material and Git internals are excluded from the first-party count. I used the local benchmark data separately. No production code or existing tests were changed.

**Environment.** Windows, Python 3.13.14, pytest 9.1.1, Ruff 0.16.1, MinGW GCC/G++ 12.1, JDK 17.0.16 and rustc 1.97.1. PATH initially selected Java 8 with javac 17. I used the JDK 17 sibling launcher and put that JDK first for the suite process. The host lacked Clang, a .NET SDK/C# compiler, cryptography, Z3, llvmlite, Wasmtime and Cython. Other skips included framework dependencies, a loopback timeout and junction creation. I did not run the Linux container workflow, a wheel installation, live signing, all optional analyzers, or full upstream suites. A missing tool is an evidence gap.

## 2. What the six-language claim means

| Surface | Actual entry and scope | Evidence boundary |
|---|---|---|
| Default single-file CLI and Python API | [migrator.py, lines 165–185](../../migrator.py#L165) dispatches Java → Python and C# → Python only. Other directed pairs reject by default. | Two strict routes out of 30 distinct pairs. Compiler attribution and restricted lowering. No automatic end-to-end proof. |
| Strict managed | [Java frontend](../../compiler_pipeline/java_scalar_frontend.py#L17) accepts a single public class with only the expected main method. [C# frontend](../../compiler_pipeline/csharp_scalar_frontend.py#L53) accepts constrained top-level/Main programs and limited local dispatch. | The shared [managed scalar evaluator](../../compiler_pipeline/managed_scalar_ir.py#L36) specializes closed programs, caps loop iterations at 1,024 and emits Python. Five Java cases matched the JVM. C# behavior remains unmeasured here. |
| Universal IR | [UIR pipeline](../../universal_migrator/uir/pipeline.py#L86) parses, infers types, optionally optimizes and emits six languages. Python uses ASTs. Other frontends share token/brace infrastructure. | All 30 directions accessible explicitly. The pipeline has no mandatory whole-program binding, target build or source comparison gate. |
| Legacy portable | [Dispatcher](../../migrator.py#L104), [typed path](../../universal_migrator/portable.py), [workspace](../../workspace.py#L380), scalar, object, graph, exception, reference and task paths | Explicit opt-in. Several models coexist. The default legacy selection may retry with the advanced frontend. It can enforce a portable subset while differing from the source language. |
| Native and mixed | [Selected-function migration](../../project_migration.py#L122), [flow](../../flow_engine.py), [MIR](../../compiler_pipeline/mir.py), [mixed builds](../../compiler_pipeline/mixed.py#L130), [ownership](../../compiler_pipeline/ownership_rust.py#L38) | Narrow subsets with profiles, CFGs, bounded models, build checks and retained original code. Some entry points are currently blocked by imports. Object linking and type checking are distinct from execution. |
| Repository | [Planning](../../repository_engine/engine.py#L93), [scheduling](../../repository_engine/schedule.py), [generation](../../repository_engine/generate.py#L35) and [suite comparison](../../repository_engine/suite.py) | Inventory, evidence attachment and dependency ordering are useful. Plans explicitly require review. Generation covers selected Python consoles/modules and a separate native port route. UIR tree mode operates file by file. |
| Specialized integrations | [Managed bridge](../../managed_bridge.py#L36), [PyO3](../../pyo3_backend.py), [Cython](../../cython_backend.py), [frameworks](../../framework_migration.py#L144), [FFI](../../ffi_bridge.py) | Preserve the distinctions between a fragment rewrite, a wrapper, an extension using a runtime, a partially retained project and a replacement implementation. Managed Java ↔ C# uses legacy typed lowering with compiler checks. |

The strongest reusable pieces are the strict rejection policy, the portable workspace's prototype and import checks, the native pass manager and MIR validators, deterministic finite counterexample generation, and repository verification's explicit scope. The weakest connection is between those pieces and the new UIR pipeline. A stronger MIR validator in one subsystem cannot validate code emitted through another.

## 3. Defects that should block a release

### P0.1 — Shared catalog implementation is missing

[adapter_catalogs/shared.py](../../adapter_catalogs/shared.py) is zero bytes. [C](../../adapter_catalogs/c_operations.py#L3), [C++](../../adapter_catalogs/cpp_operations.py#L3), [Rust](../../adapter_catalogs/rust_operations.py#L3), Java, C# and Python import symbols from it. The missing interface includes `NATIVE_PRECOND_CONTRACT`, `scalar_operations`, `c_runtime_operations`, `math_f64_operations`, `container_operations`, `c_abi_aliases` and `c_compatible_types`. [Library loading](../../compiler_pipeline/library.py#L13) imports all six catalogs together.

* Twenty-one packaged modules failed on the missing contract and three on the scalar operation builder. See the inventory's load column.
* `corpus`, `fuzz`, `native`, and repository `cxx-port`, `corpus`, `auto-handoff` and `handoff` failed even with `--help`.
* All 12 collection errors terminate in this import. Five failures were in the native CLI suite and one in Phase E. Four failure traces explicitly showed the import. Two exposed downstream symptoms, an unexpected exit and invalid JSON. Retest those after the repair.

**Repair.** Recover the intended shared builders from the refactor or reconstruct them against the prior per-language catalogs and current records. Compare operation IDs, parameter order, effect, precondition, ABI, type and import metadata. Empty placeholder maps could hide a loss of functionality. Add a wheel-installed import test for every shipped module and run all 42 help paths before the long suite. Require a clean collection and actual catalog mapping tests.

### P0.2 — Output collisions and accidental replacement

[Path allocation](../../universal_migrator/uir/pipeline.py#L236) only checks input stems within each group. In a temporary C repository containing `a.c`, `a.h` and `a_h.c`, the API produced `a.py`, `a_h.py`, `a_h.py`. [Repository migration](../../universal_migrator/uir/pipeline.py#L293) defaults to overwrite enabled. It reported **3 migrated, 0 failed, 2 distinct outputs**. The CLI passes its force flag, so a default CLI collision can instead leave a partial result. Separately, [tree report writing](../../universal_migrator/uir/pipeline.py#L427) replaced an existing report without `--force` and returned success in my test.

**Repair.** Precompute all destinations including the report, reserve names after target filesystem normalization, and reject collisions before any write. Check source/output/report overlap, protect existing files by default in both interfaces, stage a new tree and publish only after successful validation. Reuse [migration_io](../../migration_io.py#L103). Test case-only names, header suffix collisions, existing outputs, report overlap, failed writes and a failed middle file. Require one distinct artifact per declared one-to-one mapping and unchanged existing files on rejection.

### P0.3 — Successful generation can omit source behavior

[Python statements](../../universal_migrator/uir/frontends/python_fe.py#L597) discard loop `else`, keep only the first exception handler, omit `try/else`, turn raises into `ValueError`, and lower context managers without the enter/exit protocol. The final statement fallback returns an empty list. [Range lowering](../../universal_migrator/uir/frontends/python_fe.py#L682) confirms the lost `else` case. [Preprocessing](../../universal_migrator/uir/frontends/c_preproc.py#L528) can return empty content at the include visit limit or when resolution fails, and treats an invalid conditional expression as false. [Rust parsing](../../universal_migrator/uir/frontends/rust_fe.py#L473) has macro and item skipping paths.

**Repair.** Give every reachable syntax node a disposition such as lowered, retained with a dependency, rejected, or explicitly approximated. Record the location and feature. Reject unsupported reachable behavior by default. Permit an explicitly requested partial preview with machine-readable losses. Skip known inert constructs such as comments under a separate rule. Require all requested exports and entry points to survive. A file containing only runtime helpers must never count as a translated entry point.

### P0.4 — Cache collisions can select the wrong C branch

[UIR cache-key construction](../../universal_migrator/uir/pipeline.py#L116) joins sorted definitions with commas. On the same C source selecting 2 under `#ifdef B` and 1 otherwise, calling with `{"A":"1,B=2"}` and then `{"A":"1","B":"2"}` produced 1 both times. The uncached second call produced 2. The distinct inputs had the same serialized key. Also, [translate_universal](../../migrator.py#L86) with `use_cache=False` still populated the inner cache after a clear. The top-level `--universal --no-opt` path drops the optimization flag, while the `universal` subcommand passes it through.

**Repair.** Keep one cache owner, serialize a typed configuration with unambiguous boundaries, include the semantic profile and optimizer version, and propagate cache and optimization choices end to end. Test cold/warm equality, reversed call order, disabled caching and CLI/API parity.

## 4. Behavior tests that should become regressions

All rows use UIR unless marked strict. The [probe file](probes.json) contains the exact sources. These are deliberately small counterexamples. They isolate faults and cannot estimate a project-wide success rate.

| Input and route | Original | Generated result | Likely repair location |
|---|---|---|---|
| Python `-7 // 3` and `-7 % 3` → C, C++, Java, Rust | −3, 2 | −3, −1 on every target | [Python binary operators](../../universal_migrator/uir/frontends/python_fe.py#L778) use the floor helper only for division. Route integer modulo through the existing `fmod_py` operation. |
| C and C++ signed long long, Java long → Python, `-7 % 3` | −1 | 2 on all three | [Python emitter](../../universal_migrator/uir/emitters/python_emit.py#L455) excludes i64 from truncating remainder. Strict Java returned −1. The C# translation also printed 2, but its source could not be run here. |
| Java long `-9223372036854775807 / 3` → Python | −3074457345618258602 | −3074457345618258432 | [Division helper](../../universal_migrator/uir/emitters/python_emit.py#L62) goes through floating point. Divide unsigned magnitudes with integers, apply sign and enforce the source overflow rule. |
| Python `0 or 7`, `2 and 3` → C, C++, Java, Rust | 7, 3 | true, true on every target | [Boolean lowering](../../universal_migrator/uir/frontends/python_fe.py#L787) forces a Boolean. Preserve the selected operand and single evaluation, including short-circuit behavior. |
| Python `for i in range(2)` with an `else` printing 99 | 0, 1, 99 | C/C++/Rust omit 99. Java fails with a duplicate loop variable. | Lower normal completion versus break explicitly. Allocate loop bindings once. |
| Python `xs=[1,2]`, `ys=xs`, append through ys, print length of xs | 3 | C++ prints 2, Java 3. Rust has an undeclared ys. C takes the address of a non-lvalue. | Preserve reference identity and track mutation before classifying globals as constants. Reject alias-sensitive transfers until modeled. |
| Python `len(s)` with 😀 passed to a function | 1 | C and C++ print 4, Java 2, Rust 1 | [String intrinsic mapping](../../universal_migrator/uir/emitters/java_emit.py#L488) needs explicit code point, byte and UTF-16 units. A literal-only test passed everywhere because [folding](../../universal_migrator/uir/optimizer.py#L237) evaluated it in Python. |
| Rust string `"é".len()` → Python | 2 | 1 | [Rust method mapping](../../universal_migrator/uir/frontends/rust_fe.py#L665) and inferred receiver types need UTF-8 byte length. A separate byte-length helper already exists. |
| Python function with parameters `default` and `um_default` → C++ and Java | 4 | Both builds fail on duplicate `um_default` | [safe_ident](../../universal_migrator/uir/emitters/common.py#L67) escapes one name at a time. Allocate unique names by scope and symbol identity after escaping. |
| Python `(x + 1) * 0` with x at signed 64-bit maximum → Rust | Optimized target exits 0 and prints 0 | Unoptimized target panics on checked addition, exit 101 | [Optimizer](../../universal_migrator/uir/optimizer.py#L76) treats potentially trapping addition as pure enough to discard at [lines 172–175](../../universal_migrator/uir/optimizer.py#L172). Require both effect freedom and absence of traps under the selected profile. |

**Positive controls.** The default strict Java route matched javac/JVM results on signed overflow, negative long division and remainder, unsigned right shift, short-circuit division avoidance and a bounded loop. UIR matched four of those five. This supports preserving the strict implementation as a reference for the overlap. It does not extend the strict guarantee to arbitrary programs.

**Testing lesson.** [The existing 36-cell smoke test](../../test_uir.py#L94) includes six identity conversions and checks output text and a function name. There are also genuine differential tests [later in that file](../../test_uir.py#L260). All 25 tests across the two UIR test files passed here, alongside the independent counterexamples above. Run variable and literal equivalents, both optimization settings and both original and target executables. Compare exit status, stdout, stderr and observable state. Include expected rejection cases and shrinking to a minimal input.

## 5. Integration and verification defects

| Priority | Evidence | Required change and acceptance test |
|---|---|---|
| P0 for verification | [Suite runner](../../repository_engine/suite.py#L59) permits expected exit 124. Its inner timeout wrapper can return 124. A mocked pair of such subprocess results with expected exit 124 produced `matched=True`. This was a comparator test, not a live Docker timeout. | Reserve runner statuses or transmit timeout metadata separately. Two timeouts must be inconclusive even with identical output. Test the real wrapper under the pinned image. |
| P0 for claims | [Certificate replay](../../compiler_pipeline/certificate.py#L150) recomputes a full FunctionIR digest, but the alternate wrapper branch simply copies the embedded digest. The validation and replay helpers accepted a hashed JSON artifact containing `ir: null` and a matching arbitrary digest. [Evidence validation](../../compiler_pipeline/certificate.py#L84) also allows “proved” with only a description. | Recompute from canonical validated IR in every supported format. Reject unverifiable wrappers. Distinguish signed author assertions, replayed model proofs and binary observations. Test malformed nested IR and a changed IR with a stale digest. This finding concerns claim validation, not a failure of signature cryptography. |
| P1 | [Closure pruning](../../universal_migrator/uir/closure.py#L106) follows named declarations but copies main statements separately. Pruning a Python module containing `f` and `print(f(1))` to `["main"]` kept the call, dropped f and raised NameError when executed. | Seed reachability from main, initialization code and requested symbols. Resolve qualified methods and inherited dependencies. Reject missing exports and validate every reference after pruning. |
| P1 | [Plan routing](../../universal_migrator/strangle_plan.py#L14) tests for the substring `.c` before checking managed projects. A real temporary `foo.csproj` targeting Python was assigned the C/C++ strangler bridge. The fallback gate can be labeled differential and certificate while containing only an incomplete verify-suite command. | Route by graph language, target kind and supported pair. Bind available suites to the relevant component. Return missing requirements when no runnable verification exists. Test every manifest family, mixed components and unsupported destinations. |
| P1 | [Schema registry](../../universal_migrator/schemas.py#L65) declares arrays for MIR functions. Both real [v1](../../compiler_pipeline/mir.py#L488) and [v2](../../compiler_pipeline/mir.py#L824) summaries use dictionaries and failed validation. The declared certificate requires algorithm/payload while [the signer](../../compiler_pipeline/certificate.py#L250) produces statement/signature. The validator accepted an empty nested doctor Python object. The tree report has no registered schema. | Build schemas from real producer fixtures. Validate nested fields and version tags. Round-trip every report through its schema, renderer and consumer. Include deliberately invalid fixtures. |
| P1 | [Javac server](../../compiler_pipeline/managed_frontend.py#L48) performs blocking reads under a shared lock. The helper compilation and fallback receive a timeout. The server call at line 135 does not. This is a static reliability finding. | Add a request deadline, bounded response and stderr handling, process cleanup and recovery. Simulate a helper that stops after its header. The next request must succeed. |
| P1 | [Assessment](../../universal_migrator/assess.py#L46) reads gap descriptions from a sibling validation directory, absent from the [package data](../../pyproject.toml#L61). [CI](../../.github/workflows/ci.yml#L27) probes version/help and selected resources only. The new venv uses no build isolation or dependency installation, and runs from the source mount. | Ship the gap data as a package resource. Build once, install the wheel with its dependencies into a clean environment and execute from outside the checkout. Assert nonempty descriptions and run real commands. The packaging risk is based on configuration, not a reproduced wheel failure. |

**Architecture work after correctness.** [merge_modules](../../universal_migrator/uir/pipeline.py#L65) uses flat names and concatenates main bodies. [Tree migration](../../universal_migrator/uir/pipeline.py#L293) translates files independently. Neither operation imports the repository engine's resolved build graph. There is no single decision about which entry point, conditional build, dependency versions, package initialization order and symbol owners define the application. A useful integration boundary is a versioned build-target description shared by discovery, generation, and verification.

The current implementation also concentrates a lot of behavior in large routines. The inventory identifies a 365-line portable expression checker, 285-line points-to solver, 264-line C# statement parser, 251-line Clang extractor and 243-line UIR C++ expression emitter. Split these by semantic operation only after behavior tests are in place. Start with the arithmetic and string operations implicated above. Avoid a simultaneous rewrite of the strict, UIR and legacy engines.

## 6. What the real-repository evidence supports

### Fresh entry checks versus the cached full scan

I verified the SHA-256 of all 60 archives against the three medium manifests and checked each selected entry's bytes against its archive member. I reran those 60 entries with the repository's worker, include-directory selection and validator in temporary output locations. I did not revalidate every neighboring checkout file or rerun the entire 7,355-file scan. The cached totals below come from the aggregate `benchmark-cache/migrated/report_all.json`, SHA-256 `2c9a5f5675f1735264b5d8f3f6b81339a4f66f5838860354b72c4273bf342ca6`. Some separate per-language reports differ from the aggregate, so the table uses one snapshot.

| Direction | Fresh entries passing syntax | Cached files selected | Cached outputs written | Cached syntax passes | Cached suspicious outputs¹ | Repos with every selected file passing syntax |
|---|---:|---:|---:|---:|---:|---:|
| C → Python | 10/10 | 96 | 96 | 96 | 8 | 10/10 |
| C++ → Python | 10/10 | 779 | 738 | 738 | 138 | 4/10 |
| C# → Python | 10/10 | 3,484 | 3,407 | 3,407 | 0 | 0/10 |
| Java → Python | 10/10 | 2,703 | 2,639 | 2,637 | 73 | 2/10 |
| Rust → Python | 10/10 | 166 | 159 | 159 | 11 | 7/10 |
| Python → C++ | 3/10 | 127 | 127 | 95 | 0 | 1/10 |
| **Total** | **53/60** | **7,355** | **7,166** | **7,132** | **230** | **24/60** |

¹ The [benchmark heuristic](../../benchmarks/real_codebases/migrate_60_medium.py#L345) flags a sufficiently long source with a declaration hint when the five extraction counters total zero. All 230 flagged files passed validation. Across all syntax passes, **953** have zero constants, enums, structs, functions and main statements. Some inputs legitimately contain only declarations, imports or re-exports. This is a review queue, not a count of confirmed incorrect files.

Four entries independently reproduced that zero count — fast_float, bitflags, memchr and rust-base64. For example, the bitflags source declares macros and public re-exports. The cached Python file ends in runtime helpers. A useful test would invoke a translated public API or demand an explicit unsupported-macro diagnostic. The seven Python → C++ build failures were python-semver, humanize, more-itertools, base58, textdistance, cachetools and tqdm. The [entry log](entries.csv) includes compiler excerpts, including a zero returned where a Version object is required and a dynamically typed value passed to an integer function.

[Validation](../../benchmarks/real_codebases/migrate_60_medium.py#L257) runs Python AST parsing, byte compilation and a limited IR-text leak check, or G++ C++17 syntax-only compilation. It does not import the application, link a complete target, run original tests or compare behavior. [The runner](../../benchmarks/real_codebases/migrate_60_medium.py#L306) verifies the zip but reuses a checkout by slug if present, and its normal summary path returns zero regardless of failed validations. Record the revision and input hashes in each report and distinguish completing a measurement from passing a quality gate.

### Historical results need reconciliation

[README](../../README.md#L59) cites 15/320 whole-repository portable directions. Its [linked report](../../validation/CORPUS_ENGINE_PASS.md#L11) records 10/320 in whole-repository discovery, 5/20 for a declared-entry exercise and 0/30 in the portable holdout. The [benchmark index](../../benchmarks/real_codebases/README.md#L19) also describes 10 built and run directions. These scopes must stay separate. I could not substantiate 15/320 from the cited evidence. [release-summary.json](../../validation/release-summary.json) explicitly describes v0.14. Neither older results nor this entry rerun establishes a current whole-repository behavioral success rate.

## 7. Roadmap in dependency order

The sequence below is a recommendation based on demonstrated failure cost and available test infrastructure. It assumes no team size, delivery date or preferred customer language pair.

| Milestone | Engineering work | Exit condition |
|---|---|---|
| **1. Restore a reproducible build** | Recover the shared catalog. Verify the intended working tree and package resources. Install the wheel outside the checkout. Fix remaining failures and split CI into import, core, toolchain and corpus jobs. | Every shipped module imports, all 42 command help paths return successfully, no collection errors or failing tests. Required toolchain jobs run their designated tests with no tool-missing skips. |
| **2. Prevent false success and output loss** | Fix destination reservation, report writes, cache serialization, main closure, timeout handling and evidence validation. Standardize report schemas. Add structured rejection and partial-preview diagnostics. | All P0 reproductions are automated. Failed migrations preserve pre-existing data. Cold and warm results agree. Missing entry points, unsupported reachable code, timeouts and unreplayed claims cannot earn a success label above their evidence. |
| **3. Make source semantics explicit** | Give arithmetic, short circuiting, text units, error paths, mutation and identity their own typed operations or metadata. Make inference report unresolved types. Verify symbol uniqueness and references before emission. Restrict optimizations to transformations valid under the source profile. | Each example in section 4 matches the source or rejects with a stable diagnostic. The optimizer preserves exit, output and effects in supported cases. Run all 30 distinct source/target directions on a common executable core in CI, including .NET. Report how many are supported separately from how many pass. |
| **4. Ship one narrow end-to-end path** | Start with Java → Python closed numeric CLI programs. Reuse the working javac frontend. Add pure static helpers, call binding, then same-package files and small explicit input contracts. Compile and run source and target in separate workspaces. | A fresh checkout of each selected program produces runnable output, commands, tool versions, source/target digests and matching observations. Include unseen fixtures and required rejections. Publish the exact supported grammar and limits. |
| **5. Connect build targets to generation** | Feed one selected graph closure through a resolved symbol table, initialization order, dependency map and target project generator. Carry retained files and manual steps into the report. Use the existing schedule and suite runner. | One multi-file application and one library build in clean environments and pass declared upstream and differential checks. Deliberately missing dependencies and changed build flags invalidate the result. Reproduce on held-out repositories before widening the claim. |
| **6. Expand from observed blockers** | Add a second strict route, then prioritize features by blocked reachable symbols and affected projects. Keep native interop and framework adapters under separate contracts. Measure cost, memory and determinism by stage. | Every new supported feature has positive, boundary, negative and real-project fixtures. Publish a versioned matrix showing accepted, generated, built, executed and matched counts with fixed denominators and a separate holdout. |

**Why start with Java → Python?** It is the strict path I could independently compare with its source compiler. The compiler and evaluator already handle several edge cases the UIR path missed. This is a recommendation for minimizing the first release's uncertainty. If demand is chiefly native, use the same gates for a deliberately bounded C → Rust function library after restoring adapters and Clang. No evidence here establishes customer demand.

### Language-specific backlog

| Language | Next work | High-value acceptance examples |
|---|---|---|
| C | Bind the selected compile command, header search and data model. Separate defined arithmetic from unsupported cases. Model array length, aliasing and ownership before pointer rewrites. | Header-selected branches, signed/unsigned promotions, a small buffer API and an explicit rejection of escaping ownership. |
| C++ | Use compiler-resolved declarations for overloads, templates and lifetime-sensitive operations. Fix invalid C++ target defaults and dynamic conversions. | Destructor effects, overload selection, distinct namespaces, a compiled semver regression and shared versus copied containers. |
| C# | Restore a required Roslyn/.NET job. Check overflow contexts, value/reference types, interface dispatch and exceptions. Gate Task and LINQ expansion on executable comparisons. | A managed plan for a csproj, checked overflow, short circuiting, virtual calls, and structured rejection for unsupported async behavior. |
| Java | Extend strict lowering to bound helpers and package closure, then argument parsing, strings and exceptions. Preserve JVM shifts, overflow, division and UTF-16 semantics. | Helper calls, negative long remainder, boundary division, supplementary characters and a runnable multi-file CLI. |
| Rust | Bind Cargo features, module exports and macro use. Distinguish bytes from characters, move from copy, and clone from alias. Track panic/overflow configuration. | Exported macro rejection, non-ASCII length, a mutated clone, Option/Result failure paths and a crate compiled with the declared profile. |
| Python | Preserve module initialization, object identity, truthiness, remainder, exception and context-manager semantics. Narrow dynamic values before static target emission. | The Python probes above, multiple handlers, context manager cleanup, package imports and the seven failed C++ entry cases. |

### Release evidence to publish

For each selected source/target pair record the source revision, build target, semantic assumptions, toolchain versions, original baseline, declared observable behavior, diagnostics by file and span, output hashes, retained components, and test case identities. Show each stage independently. A signature confirms the signed statement. A finite comparison covers its stated cases. A model proof covers its stated model. Each claim needs its own artifact and scope.

Keep two denominators visible. **Reach** is the share of a fixed corpus accepted under the declared subset. **Reliability** is the share of accepted cases that build and match all declared observations. Also publish the unconditional matched fraction, rejected count, lost-symbol count, timeouts and unavailable-tool count. Otherwise rejecting everything or emitting empty code can improve a headline number.

## 8. Reproduction and evidence notes

Run from the repository root against the recorded snapshot. The second command is diagnostic and allows other test modules to run after collection errors.

```powershell
python -m pytest --collect-only -q --continue-on-collection-errors
python -m pytest -q -ra --continue-on-collection-errors --tb=short --cov=. --cov-report=json:coverage.json --junitxml=run.xml
python -m ruff check --select E9,F .
python migrator.py doctor
python migrator.py native --help
```

Ruff E9/F passed. The full diagnostic run took 504.23 seconds. [tests.csv](tests.csv) contains 353 collected outcomes and 12 collection records. Subtests are excluded from the CSV. Coverage includes 219 Python files under the project configuration, including the checkout-only rich.py shim. Some commands run in child processes, so a zero line count does not establish dead code. The group totals below are descriptive for this run only.

| Area | Covered / executable statements | Coverage |
|---|---:|---:|
| Root modules | 5,222 / 9,079 | 57.5% |
| UIR | 5,994 / 10,244 | 58.5% |
| Other universal_migrator code | 4,207 / 5,099 | 82.5% |
| Compiler pipeline | 2,960 / 6,455 | 45.9% |
| Repository engine | 2,252 / 3,654 | 61.6% |
| Adapter catalogs | 37 / 123 | 30.1% |

In [probes.json](probes.json), observations are arrays of exit code, trimmed decoded stdout and a stderr excerpt, or a build diagnostic or availability label. Language keys refer to UIR destinations. The strict key is default Java → Python. The addition sources are the project's own fixtures. I used GCC C11, G++ C++17, rustc edition 2021, javac plus the matching JVM, and the host Python. For the comparison tables I ignored line-ending differences and outer whitespace. This is lighter than byte-exact parity.

To reproduce an individual case, save its source with the proper extension, use a new output path, compile both sides where applicable, and compare the observations. For the `longdiv-java` case use the following commands in a fresh directory with the CLI installed and matching Java tools.

```powershell
javac Main.java
java Main
umig Main.java strict.py --from java --to python
umig universal Main.java -o experimental.py --from java --to python
python strict.py
python experimental.py
```

The entry rerun used [the existing benchmark's](../../benchmarks/real_codebases/migrate_60_medium.py#L206) per-file worker, 25-second worker limit and target validators with fresh temporary outputs. The complete benchmark driver replaces prior generated directories. Preserve previous measurements before rerunning it. The attached entry results identify the exact source snapshots and output digests used in this review.
