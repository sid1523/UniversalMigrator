# Local Toolchain & CI-Only Policy (Ticket 0.4)

Recorded: 2026-12-29 (Windows host)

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
| `clang`, `clang++` | **Missing locally** | **CI-only** (covered by Linux Docker, Windows, and macOS jobs in `.github/workflows/ci.yml`) |
| `dotnet` (.NET 8/10 SDK) | **Missing locally** | **CI-only** (covered by `.github/workflows/ci.yml` on all 3 OSes) |
| Roslyn `csc` | Installed (VS, not on `PATH`) | Located automatically by `compiler_pipeline.routes.roslyn_toolchain.find_csc()` (`.NET Framework 4.8` target) |

## Policy

1. **Zero skipped checks hidden:** Locally skipped tests for missing `clang`, `dotnet`, or Roslyn `csc` must never be reported as passed. Full verification of `java-csharp` C# compilation/execution, `cpp-csharp` C# execution, `csharp-java` Roslyn frontend execution, and Clang AST frontends runs on GitHub Actions CI (`ci.yml` enforces `--require-zero-tool-skips`).
2. **Optional local installation:** If you want to run C# and Clang tests locally on Windows:
   - `.NET 10 SDK` (or `.NET 8 SDK`): `winget install Microsoft.DotNet.SDK.10`
   - `LLVM/Clang` (v22+ for MSVC header compatibility): `choco install llvm -y` or `winget install LLVM.LLVM`
3. **Temp & cache hygiene:**
   - Ephemeral test directories use `umig-*` under `%TEMP%` and should be cleared whenever stale.
   - `build/` holds local holdout/upstream probe artifacts and can be cleared when done with a run.
   - Enforce at most 1 concurrent JVM/CLR build on Windows dev hosts to keep RAM/disk headroom safe.
