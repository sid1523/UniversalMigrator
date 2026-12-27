# Command Examples (Draft)

Every command below was executed verbatim from `<repo>` with Python `3.13.14` (`PYTHONDONTWRITEBYTECODE=1`, `TMP`/`TEMP` inside `.tmp`, `UMIG_CACHE` inside `.umig_cache`). No extra flags or unexecuted commands are shown.

## Discover Subcommands and Schemas

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py --help
```

Exit code `0`. Prints the default strict/legacy positional flags (`source output`) plus the 30 subcommands at the bottom:

```text
Subcommands (run "umig <command> --help"):
  analyze, assess, collect, corpus, cycle, doctor, explain, framework, fuzz, java-csharp, llvm-compare, managed, memory-compat, mixed, native, prove, pyo3, render-report, repository, schema, sign-cert, strangle, strangle-plan, synthesize-rules, thinlto, universal, verify-cert, verify-ir, verify-proof, wasm-compare
```

List JSON report/IR schemas:

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py schema --list
```

Observed output (exit code `0`):

```text
assess-report-v1
doctor-report-v1
migration-certificate-v1
repository-suite-discovery-v1
repository-suite-report-v1
scalar-mir-v1
scalar-mir-v2
strangle-plan-v1
uir-repo-report-v1
uir-report-v1
umig-ir-verification-v1
umig-lir-v1
umig-memory-equivalence-v1
```

## Explain a Diagnostic Code

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py explain SEMANTIC_PATH_UNAVAILABLE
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
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py assess examples/uir_project --to rust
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
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py strangle-plan examples/uir_project --to rust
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
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py universal examples/uir_project --entry app.py --to python -o .tmp/docs_demo/invoice.py --check --report .tmp/docs_demo/invoice_py.json
<home>\AppData\Local\Programs\Python\Python313\python.exe .tmp/docs_demo/invoice.py
```

Exit codes: `0` and `0`. Running `invoice.py` printed:

```text
3750
13500
```

### Python → Rust (compile and execute)

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py universal examples/uir_project --entry app.py --to rust -o .tmp/docs_demo/invoice.rs --check --report .tmp/docs_demo/invoice_rs.json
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
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py universal examples/uir_project/pricing.py --library --export total --to rust -o .tmp/docs_demo/pricing.rs --check
```

Exit code: `0`.

## Inspect Java → C# Options

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py java-csharp --help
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
python -m unittest discover -s tests
python ci/freeze_check.py --root .
python -m ruff check --select E9,F .
```
