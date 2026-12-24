# Stream 3 — Repository intelligence (pass 1)

## Port an evaluated CMake target to C++

Capture a CMake File API `codemodel-v2` reply from the original configuration in
an isolated environment. Pass its index and the selected executable name to the
migrator. Use `--configuration` when more than one configuration has that name.

```sh
python migrator.py repository cxx-port source build/.cmake/api/v1/reply/index-REPLY.json app generated --trusted
cmake -G Ninja -S generated -B generated/build -DCMAKE_CXX_COMPILER=clang++
cmake --build generated/build
```

The port reads the evaluated source groups, local include paths, definitions and
supported flags for each C unit. It reconstructs the selected executable and its
local static archives, retaining the original archive order. A mixed-language
repository can have unrelated targets outside that closure. Generated source,
dynamic libraries, unresolved link inputs and unmodeled flags in the selected
closure reject generation. The output includes C++ units, `CMakeLists.txt`, and
source hashes. Build and compare the original and migrated targets independently.

## Generate a declared Python console target

The `repository` report lists console target IDs such as
`target:tools/pyproject.toml#demo`. Generate a selected target with:

```sh
python migrator.py repository generate checkout 'target:tools/pyproject.toml#demo' generated --to cpp --legacy-portable
cmake -S generated -B generated/build
cmake --build generated/build
```

The generator accepts a direct `module:function` binding, follows supported
imports from a conventional project root or `src` layout, and links a local
zero-argument function through the portable compiler. It uses Python import
semantics for the entry, so a `__main__` guard does not execute. Unsupported
bindings, ambiguous declarations and unresolved required imports reject
generation. Packaging backend evaluation, resources and GUI entry points are
outside this route. The report records the repository target, input hashes and
generated artifact. Run behavior checks independently for the target you build.

This is an additive repository-analysis layer, **not a universal build evaluator or a certified whole-repository translator**. It emits evidence and an explicit plan, then hands selected native functions to the original strict compiler pipeline. No LLM, dependency installation, build-script execution, or automatic legacy-portable fallback is involved.

## Measure planning performance

Run the same fixture on each revision and compare the SHA-256 values first.
The first command measures planning for one target and for all targets in an
in-memory graph. The second includes discovery, parsing, scheduling and suite
selection for a generated Makefile. It never executes the Makefile.

```sh
python benchmarks/repository_planning.py --targets 4000 --memory
python benchmarks/repository_planning.py --targets 1200 --makefile
```

Times are medians of three warm runs. The optional memory figure measures peak
Python allocations in a separate run. Results depend on project structure and
exclude compilation and translation.

## Commands

Python 3.12+; the dependency Pygments is required for non-Python lexical evidence. Use a fresh destination outside the source tree.

```sh
python migrator.py repository path/to/source path/to/new-report --to cpp
python migrator.py repository --help
```

`repository-report.json` contains versioned nodes, typed edges, diagnostics, SCCs, digest, per-target candidate closures, twelve stage statuses, and layout evidence. The digest covers the graph, not the derived plans; source hashes describe the captured bytes. Compile databases and compiler reports preserve their host-specific paths, so their graphs are not relocatable digests. Without host-specific inputs, relative paths and sorted ordering make identical snapshots deterministic.

For trusted C/C++ inputs, optionally import a report from the existing compiler API inventory (run that existing command only in an appropriate controlled environment):

```sh
python migrator.py analyze api path/to/source/a.c path/to/new-api-report --language c --trusted
python migrator.py repository path/to/source path/to/new-report --compiler-evidence path/to/new-api-report/analysis-report.json --to cpp
```

The importer checks the source and every in-repository dependency digest against the inventory, preserves declaration/call evidence and adds local dependency edges. It does not execute Clang. An externally supplied report is not authenticated and cannot authorize emission. System headers, linkage, exact build configuration and indirect calls remain unresolved. The original compiler API is for trusted sources; its resource bounds are not a security sandbox.

### Explicit native handoff

If a C/C++ target has a compile database, select functions from its candidate closure. Example `selection.json`:

```json
{
  "target_profile": {"language":"cpp"},
  "selections": [
    {"file":"a.c","functions":["inc"]},
    {"file":"b.c","functions":["calc"]}
  ]
}
```

```sh
python migrator.py repository handoff path/to/source 'target:CMakeLists.txt#my_library' selection.json new-selection.json
# Existing strict, trusted-only compiler path; use a controlled environment.
python migrator.py native flow path/to/source new-selection.json new-library --trusted --compile
```

The handoff rejects selection outside the candidate closure, duplicate selections, missing/ambiguous compile database, changed selected source or database, and flags rejected by the existing `build_context.load`. The original native flow pipeline validates the actual compilation units, extracts the closed call graph, lowers it, and reconstructs the library, headers, and CMake/Cargo files. No competing registry or IR is introduced. Native flow generation is selected-function export, not whole-repository migration. Source/header snapshots are not atomically pinned across the two commands; the compiler must revalidate and the caller must keep sources quiescent. Compilation/link checks alone are not proof of behavioral equivalence.

### Development corpus

Use the existing hash-pinned archives already downloaded to `benchmark-cache/`. The new runner will not fetch, build, or execute a repository. Exclusion is by repository identity (case-insensitive), not merely revision, to avoid cross-revision holdout contamination.

```sh
python migrator.py repository corpus benchmark-cache stream3-dev \
  benchmarks/real_codebases/python-pilot.json \
  benchmarks/real_codebases/python-medium.json \
  benchmarks/real_codebases/c-medium.json \
  benchmarks/real_codebases/four-medium.json \
  --exclude-manifest benchmarks/real_codebases/holdout.json
```

Keep independent validation and final holdout outputs separate. The corpus runner validates archive hashes, rejects traversal, links/nonregular members, duplicate/case-colliding paths and excessive declared archive size. Its blocker counts count unique diagnostic codes once per analyzed repository. `ARCHIVE_MISSING`/`ARCHIVE_UNVERIFIED` are input availability statuses, not migration outcomes. The runner measures discovery only; full migration and behavioral benchmarks must still use the existing verification pipelines after suitable build/sandbox support is developed.

## Evidence coverage

| Ecosystem | Extracted evidence | Not evaluated |
|---|---|---|
| C/C++ | Literal CMake targets, source lists, links and target options; literal Make/Autotools rule prerequisites; Ninja build edges; Bazel literal Starlark-compatible rules; limited Meson literal calls; compile DB records and argument-array option evidence | Effective configuration, generated sources, scripts, macro expansion, linker resolution, target membership inferred from DB alone |
| Rust | Cargo packages, workspace candidate members, library/bin roots, explicit example/test/bench roots, feature tables, conditional/build/dev dependencies, lock candidates, module-file candidates | Effective features and workspace inheritance, build.rs, proc macros, cfg evaluation, package resolution |
| Python | AST declarations, import/alias evidence, guarded entry candidates, conventional root/src imports, pyproject scripts and declared packages, setuptools cfg, requirements and optional groups, Poetry/uv lock records | Dynamic binding, arbitrary package roots, full PEP 508 resolution, backend/resource rules; setup.py is detection only |
| Java | Maven coordinates, module/parent links, dependencies/scopes and candidate sources; Gradle literal dependency candidates; Ant target/task evidence | Effective POM, plugins, Gradle/Kotlin scripts, annotation processing, classpath, native bindings |
| C# | Solution project references; project properties, SDK compile candidates, MSBuild/NuGet package/project references, conditional metadata and NuGet lock candidates | Effective MSBuild, SDK imports, item globs and removals, restore, Roslyn semantics, source generators |

Graph file roles are heuristics, not exclusions from explicit target membership. Build metadata and lock records are observations, not resolved package identities or verified target-library equivalents. In particular Python import names and distribution names are not assumed equivalent. All dependency mapping actions remain rejected pending verified compatibility. The planner keeps unrelated source errors out of a known target's candidate closure, but graph incompleteness prevents any automatic claim of maximum safe migration. All twelve verification stages are represented; unavailable downstream stages remain `not_attempted`.

## Interfaces and security

- `repository_engine.inventory.Limits` and `inventory` bound the read-only scan and file hashes. The default scan covers up to 100,000 files and 200,000 directory entries, including skipped entries. The entry budget is always at least the file budget. If a directory exceeds the remaining entry budget, the scan reports `FILE_LIMIT` and stops before processing that directory. The scanner skips links, nonregular files and selected cache directories. Keep the tree stable during inspection because a parent directory could change between checks.
- `repository_engine.model.Graph`: stable IDs, node types, explicit edges, diagnostics, iterative SCC and closure. `report()` serializes a sorted versioned graph. Mutable graph construction is internal; schema v1 is the integration boundary.
- `repository_engine.builds.Builds`: static manifest extraction, separated from source facts.
- `repository_engine.sources.ParseCache`: bounded in-process LRU by content hash/language, rebuilt path bindings after each scan; no persistent cache or semantic fingerprints yet. The memory charge is approximate, not a hard RSS limit.
- `repository_engine.engine.analyze` / `plan` / `report`: target-oriented analysis and explicit retain/reject actions. Aggregate target closure membership has a limit; graph itself and AST allocations are not hard-RSS-limited. No parallel parsing yet.
- `repository_engine.compiler_evidence.attach`: consumes existing compiler API inventory, local digest checks, reported declaration/call/dependency evidence; no IR changes.
- `repository_engine.handoff.native_flow_manifest`: original strict `build_context` / `project_migration` validation, manifest accepted by existing `native flow`; no new compiler or semantic adapter.
- `repository_engine.corpus`: pinned offline benchmark; no upstream edits or execution.

Run declared upstream and target suites with a local Linux toolchain image.
Each invocation gets a separate offline container and a writable copy of its
own checkout. Both commands must exit successfully. Exact mode also compares
stdout and stderr. Use `exit-only` for suites that print timing information.
The host hashes both streams incrementally, keeping up to 2,000 bytes per stream
for failure diagnostics. A combined output above 512 MiB fails the run in either
mode. Containers disable image health checks, Docker logging and core dumps,
limit open descriptors to 1,024 and set the combined memory and swap limit to
2 GiB. Use a dedicated checkout without secrets. The entire checkout is readable
by the suite. Filesystem roots are rejected and the read-only bind mount excludes
nested mounts. Docker must support `bind-recursive=disabled`.

```sh
umig repository verify-suite original generated suite.json suite-report.json --image umig-ci
```

```json
{
  "schema": "repository-suite-v1",
  "cases": [
    {"id": "tests", "original": ["python", "-m", "unittest"],
     "target": ["cargo", "test", "--offline"], "output": "exit-only", "timeout": 120}
  ]
}
```

The new CLI only reads files and writes fresh outputs. It never runs arbitrary commands, including those present in compile databases, CMake, Make, build.rs, setup.py, Gradle or MSBuild. Existing trusted compiler execution is not a security sandbox and remains opt-in; no untrusted code execution capability is being claimed. Raw build records may contain private paths or dependency URLs: review reports before sharing. Input limits do not guarantee protection from every parser denial-of-service; run on hostile material inside an external sandbox.

## Verification and merge

```sh
python -m pytest -q test_repository_engine.py
python -m pytest -q
```

See `validation/STREAM3_PASS.md` and `validation/stream3/` for actual runs. The only modified original source file is `migrator.py` (three-line dispatch). All new code resides in the repository package and tests, making a merge with semantic/core branches relatively isolated. Keep the existing `build_context`, `flow_project`, compiler API report format and manifest validators stable or update the explicit handoff/import integration tests.

## Pass 2 additions (supersede the corresponding Pass 1 limitations)

The graph remains schema `repository-intelligence-v1` with additive node types and edges. Dependency IDs now include their declaring owner so identical package specifications in independent projects cannot alias. Consumers must not persist the old dependency IDs as stable identities across the upgrade. No core compiler files changed in Pass 2.

### Evaluated CMake evidence (offline ingestion)

An existing CMake File API `codemodel-v2` reply can be read using the index file:

```sh
python migrator.py repository SOURCE NEW_REPORT --cmake-reply BUILD/.cmake/api/v1/reply/index-EXACT.json --to cpp
```

Replace `index-EXACT.json` with the actual index filename from your separately configured build. **Discovery never invokes CMake.** Obtain the reply using CMake's documented `codemodel-v2` query only in a trusted or independently isolated build environment. The importer checks the codemodel root, object paths, configuration/target identity and compile-group indexes, bounds read size and stages the graph update atomically. Each observed configuration has separate targets, source membership, target dependencies, compile groups, linker fragments, artifact paths and backtrace build inputs. It retains the static targets separately; select the observed target ID where appropriate. Generated/external files are explicit unresolved evidence. File API replies contain no source hash attestation, so stale replies, effective header dependencies and toolchain configuration are not independently certified. No observed reply authorizes a translation.

Compiler API imports now add target-scoped, exact reported mangled/qualified/type identity candidates linking call sites to definitions across translation units. Matching compiler versions are required; uniqueness is checked within each target candidate closure. This is not linker resolution: internal linkage, weak symbols, ABI and configuration are unproven. The original native-flow verifier remains the authority.

### Local dependency graph and Python binding evidence

Pass 2 links literal connected CMake subdirectories, Bazel root-workspace package labels, Cargo path libraries and MSBuild project references to candidate target closures. Workspace membership is not treated as dependency membership. Cargo lock matching supports stable numeric caret, tilde, exact and full-version comparison operators, with unknown syntax reported conservatively. PyPI constraints use `packaging` (install it in the engine environment if needed; if unavailable, versions stay unverified), NuGet exact bracket pins are recognized. Lock matching is scoped to the declaring project, or explicitly associated Cargo workspace; source identity, lock alternatives and activation remain unverified. Transitive lock records and cycles are retained. No registry queries or install operations occur. Requirements `-r` local includes are expanded from the bounded hashed inventory; `-c` constraint files are recorded but not applied as a solver. Markers, feature sets, dependency scopes, alternate registries, full version solving, Maven inheritance and source generators still require more work.

Python uses AST plus CPython symtable, with nearest conventional package roots, direct module-level definitions, imports and re-export alias chains. Local shadows, repeated/conditional bindings, decorators, dynamic globals and ambiguous module candidates constrain resolution. Candidate call edges are not authorization: monkey-patching, import hooks, runtime initialization, object dispatch, `sys.path`, cross-project packaging and dataflow remain unresolved.

### Persistent cache and incremental evidence

```sh
python migrator.py repository SOURCE REPORT1 --cache /trusted/local/parse-facts.db
# Change source, then:
python migrator.py repository SOURCE REPORT2 --cache /trusted/local/parse-facts.db
python migrator.py repository impact REPORT1/repository-report.json REPORT2/repository-report.json impact.json
```

Use a trusted cache directory outside both source and report directories. SQLite JSON payloads are content-addressed by language, bytes, Python/Pygments version and parser implementation; the disk cache has a page budget and checksum checks. SQLite journals and process allocations are not a strict combined RSS/disk limit. The cache is not authenticated and should not be shared with untrusted writers. No cached facts authorize native handoff; path bindings and graph relationships are rebuilt each analysis. Cache counters are emitted to stderr, not included in the deterministic graph report. Every plan now exposes `closure_nodes` and an `input_fingerprint`; `impact` verifies graph digest integrity, rebuilds plans and compares target evidence. The digest is not a signature. An unchanged fingerprint is not a guarantee of unchanged compilation or behavior, especially with incomplete or external inputs. Compare reports of the same repository and analysis configuration. Parallel parsing and true incremental compiler evaluation remain unimplemented.

Target planning follows dependency and project-ownership links in one bounded traversal per target. Plans reuse serialized evidence records within each planning run when the full record applies to the target. Records with filtered links or diagnostics are serialized for that target. Fingerprints use the existing JSON encoding and include the same evidence.

### External differential verification

Capture before/after filesystem snapshots of each independently isolated execution; the observer never launches the application or a build script:

```sh
python migrator.py repository snapshot sandbox/work before.json
# Run the original or target independently, with your external sandbox/harness.
python migrator.py repository snapshot sandbox/work after.json
python migrator.py repository observe case-spec.json original-observations.json
python migrator.py repository observe target-spec.json target-observations.json
python migrator.py repository verify original-observations.json target-observations.json differential.json --category pure-native
```

`case-spec.json` is an array, one row per case, with paths relative to the spec file:

```json
[
  {"case_id":"case-1","input":"input.bin","stdout":"stdout.bin","stderr":"stderr.bin","exit_code":0,"before":"before.json","after":"after.json","return_value":"return.bin","serialized":{"output.json":"output.json"}}
]
```

`return_value` and `serialized` are optional explicit byte observations. Missing return value is not a verified return value. The comparison checks input, initial tree, exact output digests and sizes, exit status, file/directory changes and supplied serialized outputs. It rejects missing cases, malformed observations, abnormal signal exits and incomparable input states. Snapshotting rejects links and special files; timestamps, ownership, external filesystem/network effects and unobserved side effects are out of scope. Categories (`pure-native`, `compatibility-runtime`, `ffi-assisted`, `partial`) are separate *declared* classifications, not independently certified. CLI exits 0 for all observed cases matching, 1 for mismatches, 2 for invalid inputs; `success_category` remains null and `proof` false. External sandbox isolation, complete original test execution, timeouts and evidence provenance are still the caller's responsibility.

See `validation/STREAM3_PASS2.md` and `validation/stream3-pass2/` for actual tests and benchmark artifacts. Reproduce synthetic measurements with `python benchmarks/repository_stream3_pass2.py NEW_OUTPUT --baseline PASS1_CHECKOUT`.

## Stream 3 Pass 3: evaluated models and dependency-first handoff

This release adds three independent readers of **externally supplied** effective build metadata. None invokes a build tool. The older static targets remain visible as separate candidates; do not merge them by name with observed targets. The source tree must be quiescent while analyzing or proposing exports.

```sh
# Metadata must already have been captured in a separately controlled environment.
python migrator.py repository source_repo analysis \
  --cargo-metadata /path/to/cargo-metadata.json \
  --nuget-assets /path/to/project.assets.json \
  --msbuild-items /path/to/evaluated-items.json
```

* Cargo: accepts `cargo metadata --format-version 1` JSON with `packages`, `workspace_members` and `resolve.nodes`. It requires the reported workspace root to match the analyzed root. It preserves package IDs (including distinct versions/sources), resolved features, target kinds, crate roots, dependency aliases, dev/build/normal scopes and target conditions. Crate roots are not a full Rust module graph; cfg conditions, proc macros, generated sources, build-script outputs and individual target activation remain unresolved. Normal transitive edges are traversed; dev dependencies are candidates for test/example/benchmark targets, build dependencies for build scripts. Same-package library/build script relationships are conservative candidates. Missing resolution is explicit.
* NuGet: accepts `project.assets.json` version 3, retaining separate framework/runtime target configurations, exact package identities, transitive package edges, compile/runtime/native/resource/build asset names, content and hash metadata. Asset paths are evidence only; files are never fetched, read, or linked by the importer. Restore assets alone do not establish Compile items. Missing package edges and unknown project paths are diagnosed.
* MSBuild: accepts JSON output from a multi-property/multi-item query (MSBuild 17.8+). Required properties: `MSBuildProjectFullPath`, `TargetFramework`; recommended: `RuntimeIdentifier`, `Configuration`, `Platform`, `AssemblyName`, `OutputType`, `MSBuildAllProjects`, `DefineConstants`, `LangVersion`, `Nullable`, `AllowUnsafeBlocks`. Required item arrays: `Compile`, `ProjectReference`; optional: `EmbeddedResource`, `Content`, `None`, `Reference`, `PackageReference`, `Analyzer`, `AdditionalFiles`. Local paths come from the item's `FullPath`. The user must capture one model per effective configuration. References link only to an unambiguous observation with matching project path, framework/RID, configuration and platform, and without recognized configuration overrides. Restore evidence links by exact project and framework/RID. Other framework negotiation and missing/ambiguous observations remain diagnostics. Generated sources and evaluated target execution are not inferred.

All three readers apply size and graph-expansion limits. Reports are explicitly unauthenticated. IDs include an observation digest: different model inputs create distinct observations, not silently overwritten targets. This conservatively invalidates observation identities when model data changes, including unrelated package records. Metadata capture may itself evaluate untrusted build logic and is **not** offered by discovery. Supply it only from an independently isolated, controlled environment.

### Dependency-first migration work queue

```sh
python migrator.py repository schedule analysis/repository-report.json schedule.json \
  --target 'target:CMakeLists.txt#my_library' \
  --before older/repository-report.json
```

`--target` may be repeated or omitted to include every candidate. The schedule recomputes target closures from the graph (not stored plans), finds SCCs in candidate target dependencies, and orders condensed components dependency-first. `parallel_wave` is the dependency depth; it does not launch work. Cyclic components are grouped together. New/changed versus unchanged evidence does not authorize reuse of binaries or prove unaffected runtime behavior. Blockers are preserved. For very dense graphs the existing aggregate target-closure limit applies.

### Automatic native library selection

```sh
# First generate compiler evidence with the existing trusted compiler API
# workflow in a controlled environment; collect a report for each native unit.
python migrator.py repository source_repo analysis \
  --compiler-evidence /path/to/a-api.json \
  --compiler-evidence /path/to/b-api.json
# profile.json contains e.g. {"language":"cpp"}
python migrator.py repository auto-handoff source_repo \
  analysis/repository-report.json 'target:CMakeLists.txt#my_library' \
  profile.json selection-bundle
# Run only with trusted sources in a separately controlled environment:
python migrator.py native flow source_repo \
  selection-bundle/native-selection.json migrated-library --trusted --compile
```

Automatic selection requires native library targets and one compiler inventory per candidate native translation unit, unambiguous plain names, no observed initializer calls, matching current hashes for all candidate files, and existing strict compile-database validation. It proposes all reported function definitions, rather than requiring manually listed names. The sidecar `selection-evidence.json` records the scope and blockers and sets `authorization:false`. The existing strict flow independently re-extracts and validates the selected functions and emits a conventional library project. No claim is made that all global state, macros, original ABI exports, generated sources, resources or build behavior have been captured. A report with matching hashes is not an authenticated proof; newly added files and concurrent mutations are not covered by a saved candidate closure. Compilation/linking and finite differential matches remain separate from migration success.

### Reproducible validation

```sh
python -m pytest -q test_repository_engine.py test_repository_engine_pass2.py \
  test_repository_verification.py test_repository_engine_pass3.py
python benchmarks/repository_stream3_pass3.py comparison --baseline /path/to/pass2
```

The comparison uses two unchanged synthetic repositories and three criteria. Cargo/MSBuild/NuGet output JSON is authored fixture data (these tools were not installed in the validation environment), not actual tool captures. The native integration test uses real Clang/Clang++ and, when present, CMake to build the generated project. The final holdout remains untouched.

## Stream 3 Pass 4 — attributed Java, effective Ninja/Maven/Meson evidence, verification contracts

Discovery remains read-only and executes no build scripts. The two new
collectors require explicit `--trusted` and are **not security sandboxes**.
For untrusted input, capture observations in a separately isolated environment
and use only the import commands here. No tool is downloaded or invoked by
ordinary repository analysis. Tool evidence is not an emission authorization.

### Whole-source-set Java attribution

```sh
python migrator.py repository java-collect source_repo /tmp/java.json \
  src/main/java/pkg/App.java src/main/java/pkg/Lib.java --trusted
python migrator.py repository source_repo analysis --java-evidence /tmp/java.json
```

The collector uses the JDK's public `JavacTask`, `Trees`, `Types` and `Elements`
APIs across explicitly selected compilation units (JDK with source-launcher
support and `ElementKind.isField`, tested on the installed JDK). It disables
annotation processing and implicit compilation, supplies an empty classpath and
sourcepath, and strips Java option injection variables from the environment.
It reports fully qualified binary class identities, erased method parameter
signatures, selected overloads and constructors, member references, fields,
source-file ownership, inferred expression types, modifiers and UTF-16 source
positions. Local declaration/call edges are imported into the common graph; a
same-package dependency need not have an explicit import statement. External
symbols and nonunique declaration nodes remain diagnosed. Dispatch is static
compiler attribution, not a runtime call-target proof. The source set must be
selected explicitly; third-party JARs, modules requiring custom compiler flags,
annotation-generated code, build configuration and dynamic dispatch are not
resolved by this collector. Any compilation errors reject the entire capture.

Source paths and pre/post byte hashes are checked. An imported report must
match the current inventoried Java sources. Unrelated files in the observation
are not added directly to a target's closure, although the observation digest
conservatively participates in the fingerprint. Max 2,000 files, 2 MiB per file,
32 MiB aggregate source, 200,000 records, 512 MiB JVM heap, timeout and bounded
combined stdout/stderr. The CLI's generic observation JSON import is limited to
32 MiB, so especially large captures may require partitioning by source set.

### Ninja evaluated input closure

```sh
python migrator.py repository ninja-collect source_repo /path/to/build \
  /tmp/ninja.json app core.o --trusted
python migrator.py repository source_repo analysis --ninja-evidence /tmp/ninja.json
```

Uses Ninja's `-t inputs` (requires a Ninja version supporting this subtool;
tested with 1.12.1). It does not invoke build commands. Resolves variable-expanded
and escaped input names, including explicit, implicit and order-only inputs, for
up to 128 explicitly selected outputs. Local paths are matched to the inventory;
selected outputs can link to other selected outputs by normalized path identity.
Order-only inputs are candidates, not necessarily compilation units. Validation
inputs, included build scripts, generated artifacts, dyndep, depfiles, command
lines and exact link semantics are not fully modeled. An observed root manifest
hash must match if the manifest is inside the analyzed inventory. External
build directories are marked unattested. Ninja may read external includes, so
trusted-only collection is not an isolation boundary.

### Maven and Meson effective-model import

```sh
python migrator.py repository source_repo analysis \
  --maven-tree submodule/pom.xml /tmp/dependency-tree.json \
  --meson-targets /absolute/build/dir /tmp/intro-targets.json
```

Maven consumes `dependency:tree` JSON (maven-dependency-plugin 3.7+).
The POM must be repository-relative and match the current inventory and any
literal group/artifact/version coordinates. The tree preserves exact artifact
coordinates, classifier, type, optional flag, effective scope and dependency
occurrences. It creates a `dependency-model` target, not a Java build target;
reactor selection, effective source roots, profiles, artifact bytes and compiler
classpath still require further evidence. Test and provided dependencies are
retained with scope metadata, not silently treated as runtime dependencies.

Meson consumes `intro-targets.json` with `id`, `name`, `type`, `defined_in`,
`filename`, `target_sources` and optional `depends`, `dependencies`,
`extra_files`. Compile groups and artifact paths are preserved. Absolute local
source paths are matched against the repository; generated/unavailable sources
and external dependencies are explicit diagnostics. Only exact observed target
IDs are linked; an external dependency name does not establish an internal
link. The build directory is explicit and the model is unauthenticated.
Neither importer invokes Maven or Meson; live validation of those formats is
still required. Both models are imported atomically on validation failure.

### Stronger differential observation coverage

```sh
python migrator.py repository verify original.json migrated.json report.json \
  --category pure-native --contract required-cases.json
```

A contract declares independent expected input hashes, case IDs, expected exit
codes, required return-value bytes and named serialized outputs. Example schema:

```json
{
  "schema": "repository-verification-contract-v1",
  "cases": [{
    "case_id": "empty-input",
    "input": {"sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "size": 0},
    "return_value_required": true,
    "serialized_required": ["result.json"],
    "expected_exit_code": 0
  }]
}
```

Missing/unexpected cases, wrong input hashes, absent required outputs or wrong
exit codes fail the comparison even if both sides are identically incomplete.
The comparator also validates directory ancestry in both initial and reconstructed
final trees. `contract_checked` and `contract_satisfied` describe the supplied
contract only. The contract is optional for backwards compatibility; without it,
matching finite observations remain a weaker check. Neither mode independently
proves original test-suite completeness, execution provenance or equivalence;
`success_category` remains null.

### Compatibility and limits

CMake observed target IDs now include the observation digest, allowing two
captures of the same build directory/configuration to coexist. Reverse compile
group membership and duplicate indexes are checked. Existing consumers must
regenerate observed target IDs and treat changed model identities as added/removed
observations rather than stable target IDs. No shared compiler-core files changed.
The trusted tool helper bounds combined output while reading and enforces timeout;
POSIX process-group cleanup is best effort, Windows guarantees only direct child
termination. It is not a sandbox or a hard total-memory limit.

```sh
python -m pytest -q test_repository_engine_pass4.py
python benchmarks/repository_stream3_pass4.py comparison --baseline /path/to/pass3
```

The benchmark uses four authored unchanged source repositories. Java and Ninja
observations use installed tools; Maven and Meson inputs are authored format
fixtures. These are targeted discovery criteria, not upstream migration coverage.

## Stream 3 Pass 4 bug-fix release

This maintenance release adds no build readers, compiler backends, migration
categories or CLI options. It corrects existing behavior and tightens evidence
validation:

- Manual native handoff uses the same candidate closure as the planner, including
  the exclusion of unrelated workspace membership. Existing strict native-flow
  revalidation is still mandatory.
- Compiler-link candidates and diagnostics scoped to one target no longer affect
  a sibling's blockers, fingerprint or change-impact evidence. Restored graphs
  must be canonical and their reported cycles must match recomputed SCCs.
- Python binding candidates are suppressed for explicit alias member mutation
  and possible module-level writes in declaration expressions. This is deliberately
  conservative, not runtime mutation or dispatch analysis.
- Declared Cargo crate roots use crate-relative module lookup even if their name
  is neither `lib.rs` nor `main.rs`; conditional or multi-context modules remain
  candidates only. Same-line lexical declarations are kept distinct; identical
  compile commands are deduplicated as evidence, not approved for strict export.
- PyPI lock matching treats unknown or alternative registry identities as
  unverified. Compiler inventories require a version and well-formed dependency
  hashes and binding fields; in-tree Ninja manifests must exist in the inventory.
- Filesystem snapshots reject unsupported paths at capture, and both initial and
  final trees are validated before computing deltas. External observations are
  still independently validated by the comparator.
- A busy persistent cache read falls back to parsing; an unreadable corpus archive
  is rejected without aborting the entire batch. Case-colliding implicit ZIP
  directories are rejected using interned path prefixes.

Regenerate reports after upgrading: target fingerprints and collision-only symbol
IDs can change. Malformed snapshots that previously survived capture now fail
immediately; noncanonical graph reports and incomplete compiler observations
are rejected. The public schemas and command syntax remain unchanged. No new
semantic authorization is introduced, and these changes do not make repository
analysis a sandbox or an equivalence proof.

```sh
python -m pytest -q test_repository_engine_bugfix.py
python -m pytest -q test_repository_engine*.py test_repository_verification.py
python -m pytest -q
```

See [validation/STREAM3_BUGFIX.md](validation/STREAM3_BUGFIX.md) for the
reproductions and validation scope.
