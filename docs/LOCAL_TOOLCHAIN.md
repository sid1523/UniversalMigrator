# Local Toolchain & CI-Only Policy (Ticket 0.4)

Recorded: 2026-12-31 (Windows host)

## Local Host Availability

| Tool | Status | Notes |
|---|---|---|
| `python` (3.13) | Installed | Core engine, tests, CLI |
| `pytest`, `ruff` | Installed | Unit/integration test runner and blocking lint gate |
| `git`, `gh` | Installed | Version control and GitHub Actions inspection |
| `java`, `javac` (JDK 17) | Installed | `java-python`, `java-csharp` translator frontend, `csharp-java` runtime compile |
| `gcc`, `g++` (MSYS2 MinGW64) | Installed | `c-rust`, `rust-c`, `rust-cpp`, C++ baselines |
| `rustc`, `cargo` | Installed | `c-rust`, `rust-c`, `rust-cpp` |
| `node` | Installed | `ts-python` |
| `clang`, `clang++` | Installed (23.1.7) | Clang frontends of `c-rust`, `cpp-csharp` and `c-cpp` |
| `dotnet` (.NET 8 SDK) | Installed (8.0.428) | `java-csharp --tfm net8.0`; the .NET 10 SDK is on CI only |
| `opt`, `llvm-as`, `lli`, `alive-tv`, `FileCheck`, `lit` | **Missing locally** | Optional Alive2 checks |
| Roslyn `csc` | Installed (VS, not on `PATH`) | Located automatically by `compiler_pipeline.routes.roslyn_toolchain.find_csc()` (`.NET Framework 4.8` target) |

## Policy

1. **Zero skipped checks hidden:** Tests skipped for a missing tool must never be reported as passed. Full verification of `java-csharp` C# compilation/execution, `cpp-csharp` C# execution, `csharp-java` Roslyn frontend execution, and Clang AST frontends runs on GitHub Actions CI (`ci.yml` enforces `--require-zero-tool-skips`).
2. **Optional local installation:** On another Windows machine, for the C# and Clang tests:
   - `.NET 10 SDK` (or `.NET 8 SDK`): `winget install Microsoft.DotNet.SDK.10`
   - `LLVM/Clang` (v22+ for MSVC header compatibility): `choco install llvm -y` or `winget install LLVM.LLVM`
3. **Temp & cache hygiene:**
   - Ephemeral test directories use `umig-*` under `%TEMP%` and should be cleared whenever stale.
   - `build/` holds local holdout/upstream probe artifacts and can be cleared when done with a run.
   - Enforce at most 1 concurrent JVM/CLR build on Windows dev hosts to keep RAM/disk headroom safe.
