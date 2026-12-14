# Deterministic Migrator Lab v0.15

An offline source-to-source migration lab for Python, C, C++, Java, Rust, C#, JavaScript and TypeScript. Each route supports a subset of its source language. The experimental universal engine can link local dependencies into a single target file. A successful translation or compiler check does not establish equivalent behavior.

The [upstream repository benchmark index](benchmarks/real_codebases/README.md) summarizes trials on 64 pinned repositories across the six source languages, with separate results for unchanged source and manually adapted cores.

## Strict-by-default policy

The default single-file CLI and `migrator.translate()` lower javac (JDK 17+) and Roslyn (.NET 10 SDK) trees to Python through a shared fixed-width scalar evaluator and reject unsupported constructs before writing output. No silent fallback from the strict path is permitted.

- **Compiler-backed native routes:** `umig native`, `umig strangle`, `umig pyo3`, `umig managed`, and `umig analyze` cover scoped C/C++/Rust/Java/C# subsets with compiler ASTs, `scalar-mir-v1`/`scalar-mir-v2`, ownership extraction, and finite/SMT/affine verification (`umig prove` / `umig verify-proof`, `umig sign-cert` / `umig verify-cert`).
- **Legacy compatibility (`--legacy-portable`):** Explicit opt-in to the prior checked-64-bit portable engine (`--rich`, `--advanced`, `--scalar`, `--discover`, `--project`, `--workspace`, `--cxx-port`, `--cython*`, `--csharp-tasks`). Not equivalence-verified.
- **Unified IR (`umig universal` / `--universal`, experimental)** supports eight source and target languages. Use the subcommand for project linking, library extraction and pre-publication compiler checks. See [project migration](docs/UNIVERSAL.md) for the supported dependency forms and limits.

## Quickstart

```sh
python -m pip install -e .
umig doctor
umig explain SEMANTIC_PATH_UNAVAILABLE
umig assess ./checkout --to rust
umig strangle-plan ./checkout --to rust
umig schema --list
```

Try the bundled two-file Python application. The JavaScript version prints `3750` and `13500` on separate lines.

```sh
umig universal examples/uir_project --entry app.py --to javascript -o converted --check --report invoice.json
node converted/migrated.mjs
```

Change `--to` to `python`, `c`, `cpp`, `java`, `rust`, `csharp` or `typescript` and choose a fresh destination. Node.js and a TypeScript installation on PATH are needed for JS/TS input. Only the target compiler is required for `--check`. Generation does not execute the application.

Strict Java-to-Python and native/repository workflows:

```sh
umig Main.java migrated.py --from java --to python
umig repository ./checkout ./repository-report --to rust
umig repository discover-suite ./checkout --json
umig render-report ./repository-report/repository-report.json -o report.md
umig universal input.py -o out.rs --from python --to rust   # experimental, unverified
```

Legacy portable CLI examples:

```sh
umig input.py output.rs --legacy-portable --from python --to rust
umig repository generate ./checkout 'target:pyproject.toml#demo' ./generated --to rust --legacy-portable
```

## Development and Testing

`python -m pip install -e .` installs `umig` (exposing 28 subcommands, `--version`, and 14 `repository` subcommands). Optional extras include `.[certificates]`, `.[packaging]`, `.[llvm]`, `.[smt]`, `.[wasm]`, `.[cython]`, `.[dev]`, and `.[all]`. Run `umig doctor` to inspect locally available compilers (`gcc`, `g++`, `clang`, `javac`, `dotnet`, `rustc`), LLVM/Alive2 tools, and Python extras.

```sh
python -m pytest -ra
python -m unittest discover
ruff check --select E9,F .
python ci/uir_matrix.py -o matrix.json
```

The [toolchain workflow](.github/workflows/ci.yml) checks Linux (`ci/Dockerfile`), Windows, and macOS. The [nightly corpus workflow](.github/workflows/corpus.yml) reruns the verified archive set with the benchmark container's network disabled.

## Known Gaps

- Strict Java-to-Python and C#-to-Python console subsets share a scalar emission IR; mutable objects and exception handling remain open.
- Native scalar MIR builds minimal IDF SSA (`scalar-mir-v1`) and validates `scalar-mir-v2` external-effect contracts, exceptional CFG edges, and ownership annotations; escaping pointers, general lifetimes, and a unified native/managed emission LIR remain open.
- The offline Linux recheck verified all 64 pinned archives and matched behavior in 15 of 320 whole-repository portable directions ([corpus engineering report](validation/CORPUS_ENGINE_PASS.md)).
- Signed migration certificates verify Ed25519 signatures, artifact hashes, optional `semantic_artifact` digests, and replay `finite_proof`, `affine_proof`, `native_finite_proof`, and `smt_proof` claims; `umig repository verify-suite` runs declared upstream and migrated commands in offline containers (`umig repository discover-suite` inspects manifests to suggest candidate test commands).
- `umig universal` (UIR) is experimental and does not yet enforce strict semantic profiles across all language pairs.

## Documentation

- [CHANGELOG.md](CHANGELOG.md) — v0.6–v0.14 release history
- [docs/ROADMAP.md](docs/ROADMAP.md) — completed Phases A–E milestone ledger and future horizons
- [docs/IR.md](docs/IR.md) — `scalar-mir-v1` / `scalar-mir-v2` specifications
- [ARCHITECTURE.md](ARCHITECTURE.md) · [COMPILER_PIPELINE.md](COMPILER_PIPELINE.md) · [REPOSITORY_ENGINE.md](REPOSITORY_ENGINE.md) · [CORPUS_PIPELINE.md](CORPUS_PIPELINE.md) · [FRAMEWORK_INTEGRATION.md](FRAMEWORK_INTEGRATION.md) · [AUDIT_REMEDIATION.md](AUDIT_REMEDIATION.md)
- [validation/README.md](validation/README.md) · [benchmarks/real_codebases/README.md](benchmarks/real_codebases/README.md)
