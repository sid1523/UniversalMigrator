# Integration inventory

Git has one root revision, `6fb2d51`. Neither imported snapshot contains a Git database. That revision establishes the original tracked baseline, but does not establish the children's exact fork point. The root already had uncommitted changes before integration.

| Area | Selected behavior and integration dependencies |
| --- | --- |
| Shared compiler | All three share the scalar frontend, semantic profiles, MIR, flow analysis, LLVM export, proof infrastructure and adapter catalogs. A normalized recursive comparison found 182 identical files across the three inputs. |
| Root | Keep guarded Python entry selection, Java package and access checks, Rust workspace imports, include search and guards, Cython script mode, and AST-based C++ porting. Keep staged corpus measurements, workload assets and C library drivers. The older child versions of these paths omit root behavior. |
| Stream 3 | Add the repository graph, manifest readers, target closure, incremental analysis, compiler evidence ingestion, native handoff and independent observation comparison. A plan is evidence for further validation. It cannot authorize source execution or certify migration. Preserve the CLI, corpus tooling and six repository test modules. |
| Round 9 | Integrate portable library and collection operations through the typed frontend, optimizer and emitters. Preserve checked manifest decoding, Java integer operations, Rust ownership extraction, typed managed exceptions and framework-specific project generation. The framework route has its own explicit binding and type contracts. Preserve nine test modules. |
| Shared edits | Combine repository and framework subcommands with the root CLI. Integrate Java and C# array operations without replacing workspace-aware binding. Carry local-module edges and runtime-shadow checks into root discovery and linking. Keep the newer root archive scanner, workload definitions and C++ rewrite machinery. |
| Principal regression risks | Qualified import binding, domain guards, eager evaluation, runtime helper inclusion, manifest validation, and historical tests that assume platform-specific tools. |

The recoverable input checkpoint is `benchmark-cache/integration-inputs-v1.zip`. It contains 823 source, documentation, benchmark and evidence files and passed a ZIP integrity check. Generated caches and Git metadata were excluded.

## Integration and stabilization recheck

The root served as the integration base because it already combined both imported
engines with newer discovery, preprocessing, project emission and corpus work.
The recheck compared 282 Stream 3 files and 326 Round 9 files recursively. At the
start of the pass, 223 Stream 3 files and 229 Round 9 files matched the root after
normalizing line endings. Branch-only paths held historical documentation and
evidence. The root has a counterpart for every test file in both snapshots.

The repository graph now hands a declared Python console target to the workspace
linker. It records console and GUI declarations separately and detects ambiguous
entry names. Generation follows the selected import closure, preserves the
module's import-time entry behavior, and emits a replayable workspace manifest
alongside the project. Python `None` procedure annotations and returns, `sum`
with an integer start value, and integer-list `math.prod` reach all six portable
emitters through the shared typed compiler. C and C++ now open UTF-8 paths with the
Windows wide-character file API. Inventory and observation snapshots share link
and junction detection. The native regression fixtures load their matching
Windows libraries and release memory through the allocator used by each fixture.

| Current verification | Result |
| --- | --- |
| Combined unittest discovery | 411 ran, 326 passed, 85 skipped, zero failures |
| Focused generation-only corpus regression added after combined discovery started | Passed |
| C++ port checks with the cached Clang adapter | Six passed separately |
| Portable scalar execution | 150/150 across 30 directions, 150/150 deterministic, 13/13 rejection controls |
| Multi-file workspace execution | 30/30 directed comparisons |
| Development inventory | 64/64 archives hash-verified and scanned, with 13,782 of 13,785 attempted files inventoried under the configured bounds |
| Holdout archives | Six hash-verified |

In the isolated Ubuntu run, four C/C++ outputs from two pinned development
repositories matched all declared cases before and after the changes. Both runs
generated ten whole-repository artifacts and five additional artifacts for a
selected Java CLI, with all 15 hashes matching in the generation-only comparison.
Three outputs of the Java CLI built in the isolated environment. Its original
needed a JDK, so those builds carry generation and build evidence. The isolated
Linux environment had GCC, G++, Python and Python development headers. Its
compiler gaps included Clang, JDK, Rust and .NET.

In both CPython-assisted development runs, six C/C++ targets built. Four
matched every declared case, including the two FizzBuzz targets. The two base58
builds had no declared behavior workload. The holdout yielded zero standalone
portable outputs. Two CPython-assisted builds of speedtest-cli matched all six
offline comparisons. Four declared console entries discovered in the development
corpus reached the portable compiler and were rejected for unsupported source
constructs. The major whole-repository blockers were mixed-language layouts,
native preprocessing and header resolution, and package or library imports.

The library microbenchmark generated the same six-language workload nine times
per implementation after warming the parser cache. Median time went from 29.0 ms
to 13.7 ms. The profiled call count went from 41,627 to 16,703 after limiting type
checking to reachable helpers. The microbenchmark output bytes changed because
unneeded runtime code was omitted. The measurement applies to this workload.

The active engine is at the root, with graph and evidence handling in
`repository_engine/`, native IR and compiler integration in `compiler_pipeline/`,
and framework bindings in the `framework_*.py` modules. The exact child snapshots
are recoverable under `benchmark-cache/imported-implementations/` and in the
verified 901-file pre-change checkpoint `benchmark-cache/integration-inputs-current.zip`.
Current raw reports are `current-combined-unittest.log`, `current-cxx-port.log`,
`current-performance-comparison.log`, and the `current-*-generation.json` and
`current-isolated-*.json` reports in `benchmark-cache/`. Earlier validation
reports describe the measurements from their own runs.

The three initial suites also ran separately. The root reported 407 tests with
eight failures, 15 errors and 90 skips. Stream 3 reported 321 tests with nine
failures, five errors and 69 skips. Round 9 reported 305 tests with eight
failures, 12 errors and 79 skips. Those raw runs used the inherited Windows
environment. The combined run selected the matching JDK launcher, the available
MinGW CMake generator, and the local .NET, Ninja and Cython tools. Junction and
asyncio fixtures ran with host permissions. Remaining skips cover unavailable
toolchains, optional frameworks and backend-specific platform requirements.
