# Getting Started

## What Universal Migrator Does

Universal Migrator is an offline source-to-source migration lab covering eight frozen languages (`python`, `c`, `cpp`, `java`, `rust`, `csharp`, `javascript`, `typescript`). Its core rule is strictness: if equivalent behavior is not certain, it refuses by name or stops loudly rather than guessing. A successful translation or compiler check does **not** establish equivalent behavior.

It exposes three distinct migration paths (see `README.md` and `docs/JAVA_CSHARP.md`):

- **Default strict CLI (`umig <source> <output> --from ... --to ...`):** Lowers `javac` (JDK 17+) and Roslyn (.NET 10 SDK) trees to Python through a fixed-width scalar evaluator and rejects unsupported constructs before writing output. No silent fallback is permitted.
- **Compiler-backed routes (start here):** `umig migrate` picks one. `java-csharp` is the deepest: it translates whole Java programs and libraries with the parts of the JDK library they use, to .NET 8/10 or .NET Framework 4.8. The others are `java-python`, `ts-python`, `csharp-java`, `cpp-csharp`, `c-rust`, `c-cpp`, `c-python`, `rust-c`, `rust-cpp`, `rust-java`, `python-java` and `py-migrate`.
- **Universal IR (`universal`, frozen, experimental):** Translates across all eight languages into a standalone target file, with optional pre-publication compiler checks (`--check`) and JSON reports (`--report`). Output reports keep `fidelity: unverified`.

*(Legacy `--legacy-portable` exists as an explicit opt-in and is deprecated / not equivalence-verified.)*

## Requirements (from existing docs)

- **Python:** `>= 3.12` (`pyproject.toml`).
- **Per-route external tools:**
  - `java-csharp`: JDK 17 with `lib/src.zip`, and either the .NET 8/10 SDK or, on Windows, Roslyn `csc` for .NET Framework 4.8 (set `UMIG_CSC` to select one).
  - Strict Java → Python: JDK 17+ (`javac`).
  - Strict C# → Python and UIR C# `--check`: .NET 10 SDK (`docs/UNIVERSAL.md`, `README.md`).
  - UIR JS/TS input: Node.js and the TypeScript compiler API (`tsc` / `UMIG_TYPESCRIPT`, `docs/UNIVERSAL.md`).
  - UIR `--check` targets: Python bytecode compilation, GCC/Clang (C11/C++17), `javac` (Java 17; name output `Main.java`), Roslyn (.NET 10 SDK), `rustc` (edition 2021), Node (ES module syntax check), `tsc` (strict ES2020) (`docs/UNIVERSAL.md`).
  - Optional extras listed in `README.md` / `pyproject.toml`: `certificates`, `packaging`, `llvm`, `smt` (`z3-solver`, required for `--verify-uir` / `--contracts`), `wasm`, `cython`, `dev`, `all`.

Install with `pip install -e .` to get the `umig` command. Without it, use `python migrator.py`.

## Check Version and Local Environment

Run from the repository root.

```powershell
umig --version
```

Observed output (exit code `0`):

```text
umig 0.18.0
```

Check available compilers, Python extras, and ready/blocked capabilities:

```powershell
umig doctor
```

Observed output on this Windows machine (exit code `0`):

```text
Universal Migrator Doctor (Python 3.13.14 on win32)

Tools:
  [ok]      gcc (gcc.EXE (Rev3, Built by MSYS2 project) 12.1.0)
  [ok]      g++ (g++.EXE (Rev3, Built by MSYS2 project) 12.1.0)
  [missing] clang
  [missing] clang++
  [ok]      javac (javac 17.0.16)
  [ok]      java (java version "1.8.0_251")
  [missing] dotnet
  [ok]      csc (5.0.0-2.25529.7 (68a9207c))
  [ok]      rustc (rustc 1.97.1 (8bab26f4f 2026-07-14))
  [ok]      node (v22.16.0)
  [ok]      cargo (cargo 1.97.1 (c980f4866 2026-06-30))
  [ok]      docker (Docker version 28.4.0, build d8eb465)
  [missing] opt
  [missing] llvm-as
  [missing] lli
  [missing] alive-tv
  [missing] FileCheck
  [missing] lit
  [ok]      typescript

Python extras:
  [ok]      pygments (extra: core)
  [ok]      pycparser (extra: c-rust)
  [ok]      pytest (extra: dev)
  [ok]      ruff (extra: dev)
  [missing] pyright (extra: dev)
  [ok]      cryptography (extra: certificates)
  [ok]      packaging (extra: packaging)
  [missing] llvmlite (extra: llvm)
  [ok]      z3 (extra: smt)
  [missing] wasmtime (extra: wasm)
  [missing] Cython (extra: cython)

Capabilities:
  [ready]   c_rust (requires: pycparser>=3, rustc with linker)
  [blocked] c_rust_clang (requires: clang, rustc with linker)
  [ready]   c_python (requires: gcc (C11), python>=3.12)
  [ready]   javascript_typescript_input (requires: node, typescript)
  [ready]   strict_java_to_python (requires: javac>=17)
  [ready]   java_csharp (requires: JDK 17, Roslyn csc (Visual Studio or UMIG_CSC))
  [ready]   java_python (requires: JDK 17+)
  [ready]   ts_python (requires: node, typescript)
  [ready]   csharp_java (requires: Roslyn csc with Microsoft.CodeAnalysis.CSharp.dll, JDK 17+)
  [ready]   rust_java (requires: rustc, JDK 17+)
  [ready]   cpp_csharp (requires: g++ or clang++, Roslyn csc (Visual Studio or UMIG_CSC))
  [ready]   rust_c (requires: rustc, gcc or clang)
  [ready]   rust_cpp (requires: rustc, g++ or clang++)
  [ready]   python_java (requires: python>=3.12, JDK 17+)
  [ready]   py_migrate (requires: python>=3.12 (target compiler for --compare))
  [blocked] strict_csharp_to_python (requires: dotnet (.NET 10 SDK))
  [blocked] native_clang_flow (requires: clang)
  [ready]   native_c_cpp_compile (requires: clang/clang++ or gcc/g++)
  [ready]   rust_compile (requires: rustc, native linker)
  [blocked] llvm_analyses (requires: llvmlite)
  [ready]   smt_proofs (requires: z3-solver)
  [blocked] wasm_compare (requires: wasmtime)
  [blocked] cython_backend (requires: Cython, clang or gcc)
  [ready]   certificates (requires: cryptography)
  [ready]   repository_verify_suite (requires: docker)
  [blocked] alive2_translation_validation (requires: alive-tv, FileCheck, lit)
  [frozen]  uir_experimental (requires: python>=3.12) -- Frozen/deprecated UIR engine. Prefer compiler-backed routes: java-csharp, c-rust, java-python, ts-python, csharp-java, cpp-csharp, rust-c, rust-cpp, or opt-in --chained.
  [frozen]  legacy_portable (requires: python>=3.12) -- Frozen/deprecated --legacy-portable compatibility tier; source equivalence is not established.
  [ready]   unified_lir_verification (requires: python>=3.12)

Warnings:
  - PATH resolves javac 17 but java 1.8; compiled Java 17 classfiles require the JDK's sibling java binary.
```

> **Windows JDK note:** On this machine `java` on `PATH` is `1.8.0_251` while `javac` is `17.0.16`. Always run compiled JDK 17 classes with the `java.exe` beside JDK 17's `javac.exe`.

## Next Documents

- [COMMANDS.md](COMMANDS.md) — verified command examples and outputs
- [REFUSALS.md](REFUSALS.md) — what "refused" / "rejected" means, with real examples
- [LIMITATIONS.md](LIMITATIONS.md) — documented scope and known limits
- [JAVA_PYTHON.md](JAVA_PYTHON.md), [TS_PYTHON.md](TS_PYTHON.md), [CSHARP_JAVA.md](CSHARP_JAVA.md), [C_RUST.md](C_RUST.md), [RUST_C.md](RUST_C.md), [JAVA_CSHARP.md](JAVA_CSHARP.md) — compiler-backed route guides

> **Layout note (26 Dec 2026):** All source modules now live in packages (`universal_migrator/`, `compiler_pipeline/`, `adapter_catalogs/`, `repository_engine/`) with only `migrator.py` at the repository root, and all test modules live in `tests/`. Run tests with `python -m pytest` or `python -m unittest discover -s tests`.
