# Command Examples

Run these from the repository root after `pip install -e .`, which puts `umig` on `PATH`. Without the install, `python migrator.py` does the same.

## Discover Subcommands and Schemas

```powershell
umig --help
```

Exit code `0`. Prints the 49 subcommands in three groups:

```text
Tier 1 — Core:
  migrate, assess, doctor, explain, render-report, strangle-plan, strangle-run, repository, verify-cert, sign-cert

Tier 2 — Direct Routes:
  java-csharp, c-rust, c-cpp, java-python, ts-python, csharp-java, cpp-csharp, rust-c, rust-cpp, py-migrate, chained, polish, verify-functions

Tier 3 — Lab / Deprecated (via `umig lab <cmd>`):
  universal, framework, memory-compat, collect, corpus, thinlto, mixed, llvm-compare, synthesize-rules, wasm-compare, fuzz, cycle, pyo3, managed, c-python, rust-java, python-java, analyze, verify-ir, route-oracle, native, schema, strangle, prove, verify-proof
```

List JSON report/IR schemas:

```powershell
umig schema --list
```

Observed output (exit code `0`):

```text
assess-report-v1
c-cpp-v1
c-python-v1
c-rust-static-analysis-v1
c-rust-v1
chained-plan-v1
cpp-csharp-v1
csharp-java-v1
doctor-report-v1
dynamic-v1
composed-v1
java-csharp-v1
java-python-v1
migrate-plan-v1
migration-certificate-v1
polish-layer3-report-v1
polish-manifest-v1
polish-replay-report-v1
polish-report-v1
py-target-v1
python-java-v1
repository-suite-discovery-v1
repository-suite-report-v1
route-oracle-v1
rust-c-v1
rust-cpp-v1
rust-java-v1
scalar-mir-v1
scalar-mir-v2
strangle-execution-v1
strangle-plan-v1
ts-python-v1
uir-repo-report-v1
uir-report-v1
uir-verification-v1
umig-ir-verification-v1
umig-lir-v1
umig-memory-equivalence-v1
umig-oracle-nightly-v1
umig-verify-functions-v1
```

## Explain a Diagnostic Code

```powershell
umig explain SEMANTIC_PATH_UNAVAILABLE
```

Observed output (exit code `0`):

```text
SEMANTIC_PATH_UNAVAILABLE [strict-policy] — No strict equivalence-checked lowering for this path

Summary:     The requested language pair or mode is outside the strict fixed-width compiler-backed subset.
Cause:       Default `umig` rejects unmodeled constructs rather than falling back to unverified portable semantics.
Remediation: Use `umig native` for supported C/C++/Rust functions, or explicitly opt into `--legacy-portable` or `--universal` (unverified).
Example:     umig input.py out.rs --from python --to rust --legacy-portable
```

## Assess a Project and Build a Strangler Plan

```powershell
umig assess examples/uir_project --to rust
```

Observed output (exit code `0`):

```text
Migration Readiness Assessment: <repo>\examples\uir_project
Targets: 1 | Diagnostics: 3 | Suite candidates: 0

Ranked Blockers:
  - PYTHON_BINDINGS_UNRESOLVED (x2) -> gap `python_static_module_metadata`: Check Python package roots/imports or pass explicit entry metadata.
  - BUILD_MEMBERSHIP_UNVERIFIED (x1) -> gap `production_target_selection`: Inspect diagnostic `BUILD_MEMBERSHIP_UNVERIFIED` with `umig explain BUILD_MEMBERSHIP_UNVERIFIED`.

Recommendations:
  * Detected 1 build target(s); run `umig repository` to inspect full closure and `framework_candidates`.
  * No recognized upstream test manifests detected; declare `repository-suite-v1` cases manually.
  * Resolve top blocker `PYTHON_BINDINGS_UNRESOLVED` first (run `umig explain PYTHON_BINDINGS_UNRESOLVED`).
```

Generate a strangler plan:

```powershell
umig strangle-plan examples/uir_project --to rust
```

Observed output (exit code `0`):

```text
Incremental Strangler Plan: <repo>\examples\uir_project (target: rust)
Steps: 1
  Step 1 [wave 0]: entry:app.py
    Route: umig pyo3
    Blockers: BUILD_MEMBERSHIP_UNVERIFIED, PYTHON_BINDINGS_UNRESOLVED
    Gate (verification-unavailable, none): none (verification unavailable)
```

## Translate the Bundled Two-File Project (`universal`)

### Python → Python (with `--check` and `--report`)

```powershell
umig universal examples/uir_project --entry app.py --to python -o .tmp/docs_demo/invoice.py --check --report .tmp/docs_demo/invoice_py.json
python .tmp/docs_demo/invoice.py
```

Exit codes: `0` and `0`. Running `invoice.py` printed:

```text
3750
13500
```

### Python → Rust (compile and execute)

```powershell
umig universal examples/uir_project --entry app.py --to rust -o .tmp/docs_demo/invoice.rs --check --report .tmp/docs_demo/invoice_rs.json
<home>\.cargo\bin\rustc.exe --edition=2021 .tmp/docs_demo/invoice.rs -o .tmp/docs_demo/invoice.exe
<repo>\.tmp\docs_demo\invoice.exe
```

Exit codes: `0`, `0`, `0`. Running `invoice.exe` printed:

```text
3750
13500
```

Key fields observed in `.tmp/docs_demo/invoice_rs.json`:

- `schema`: `uir-report-v1`
- `fidelity`: `unverified` (always stays `unverified`, even with `--check`)
- `entry`: `app.py`
- `check`: `{'scope': 'compiler front end', 'status': 'passed', 'tool': 'rustc.EXE'}`
- `resolutions`: `[]`

### Export a Single Library Function

```powershell
umig universal examples/uir_project/pricing.py --library --export total --to rust -o .tmp/docs_demo/pricing.rs --check
```

Exit code: `0`.

## Inspect Java → C# Options

```powershell
umig java-csharp --help
```

Exit code `0`. Documents `--out`, `--main`, `--library`, `--classpath`, `--accept CLASS#MEMBER`, `--keep CLASS#MEMBER`, `--encoding`, `--no-build`, `--idiomatic`, `--compare ARGS`, `--stdin`, `--resources DIR`, `--tests DIR`, `--java-option OPTION`, and `--random FIRST:LAST`.

## Compiler-Backed Routes & Flagship Gates

```sh
umig java-python src/ --main com.example.App --out out --compare "" --trusted
umig ts-python src/ --entry src/app.ts --out out --compare --trusted
umig csharp-java Program.cs --out out --compare "" --trusted
umig cpp-csharp main.cpp --out out --compare --trusted
umig rust-c src/main.rs --out out_c --compare --trusted
umig rust-cpp src/main.rs --out out_cpp --compare --trusted
umig rust-c --target c --random 0:10 --trusted
umig rust-cpp --random 0:10 --trusted
python ci/generate_library_mappings.py
python benchmarks/real_codebases/flagship_verify.py --out flagship-out
```

## Run the Test Suite

```sh
python -m pytest -ra
python ci/freeze_check.py --root .
python ci/lint_ratchet.py ci/lint_baseline.json
python ci/pyright_ratchet.py ci/pyright_baseline.json
```
