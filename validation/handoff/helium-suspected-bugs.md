# Suspected Engine Bugs & Tooling Observations

Recorded during `helium-handoff` work. Per handoff rules, engine code is **not** modified here.

## Minor Tooling / `doctor` Observations (Task 5)

1. **`umig doctor` reports `[missing] csc` when Visual Studio Roslyn `csc.exe` is installed off `PATH` (low severity / UX)**
   - **Command:** `python migrator.py doctor` (run in `<repo>`, Python `3.13.14`, Windows)
   - **Observed:** `Tools:` prints `[missing] csc` and `[missing] dotnet`.
   - **Fact on disk:** Roslyn `csc.exe` `5.0.0-2.25529.7 (68a9207c)` is installed at `C:\Program Files\Microsoft Visual Studio\18\Community\MSBuild\Current\Bin\Roslyn\csc.exe` (and `.NET Framework 4.8.10008` is installed).
   - **Note:** `docs/JAVA_CSHARP.md` states `UMIG_CSC` or Visual Studio Build Tools can supply `csc`, so `doctor` checking only `PATH` may mislead users checking readiness for `java-csharp` (note: `java-csharp` itself was not executed in this session).

2. **`umig doctor` does not display `typescript`/`tsc` in `Tools:` even though `javascript_typescript_input` cites it (low severity / UX)**
   - **Command:** `python migrator.py doctor`
   - **Observed:** `Capabilities:` reports `[ready] javascript_typescript_input (requires: node, typescript)`, while `Tools:` lists `node` but has no `tsc`/`typescript` line.
   - **Fact on disk:** `where.exe tsc` returned `<home>\AppData\Roaming\npm\tsc.cmd` (exit code `0`), so the capability status itself was accurate on this machine; it is only omitted from `Tools:` visibility.

3. **`umig assess` / `umig strangle-plan` on `examples/uir_project` reports `PYTHON_BINDINGS_UNRESOLVED` and `BUILD_MEMBERSHIP_UNVERIFIED` (unverified — likely expected policy, noted for engine agent)**
   - **Commands:** `python migrator.py assess examples/uir_project --to rust` and `python migrator.py strangle-plan examples/uir_project --to rust`
   - **Observed:** Both exit `0` and list `PYTHON_BINDINGS_UNRESOLVED (x2)` and `BUILD_MEMBERSHIP_UNVERIFIED (x1)` on the bundled two-file example `examples/uir_project` (`app.py` + `pricing.py`). `umig universal examples/uir_project --entry app.py --to rust --check` succeeded cleanly (`3750`, `13500`).
   - **Status:** Probably expected because `examples/uir_project` has no `pyproject.toml`, though confusing for new users trying `assess` on the example project. Not investigated further.
