# Python 3 to All 7 Targets (`umig py-migrate`)

`umig py-migrate` translates Python 3 programs and multi-file projects into all seven other frozen languages — **ISO C11**, **C++17**, **Java 17**, **Rust 2021**, **C#**, **JavaScript (ES modules)**, and **TypeScript (strict)** — by **reusing and extending** the existing Universal IR (`universal_migrator/uir/`) and Unified LIR (`compiler_pipeline/lir_emit/`) stack rather than duplicating emitters.

It follows the `compiler_pipeline/routes/` contract:

- Real CPython `ast.parse` + `compile(..., mode="exec")` source validation gate (`status: "source_error"` on syntax error).
- Modern Python AST desugaring pass (`compiler_pipeline/py_target/desugar.py`) that lowers modern constructs into the strictly typed UIR+LIR subset while preserving UIR's own fail-closed negative tests.
- Real target compiler/typechecker build gate (incl. Roslyn `csc.exe` fallback when `dotnet` is absent).
- Optional live differential execution (`--compare --trusted`) comparing CPython against the compiled target binary/script in isolated temp directories.
- Honest reporting: schema `py-target-v1`, `status: "tested-only"` when differentially verified, and `proof: false`.

## Usage

```sh
# Python -> any of: c, cpp, java, rust, csharp, javascript, typescript
umig py-migrate app.py --to cpp --out out_cpp --compare --trusted
umig py-migrate app.py --to rust --out out_rs --compare --trusted
umig py-migrate app.py --to java --out out_java --compare --trusted
umig py-migrate app.py --to csharp --out out_cs --compare --trusted
umig py-migrate app.py --to javascript --out out_js --compare --trusted
umig py-migrate app.py --to typescript --out out_ts --compare --trusted
umig py-migrate app.py --to c --out out_c --compare --trusted

# Multi-file local import project
umig py-migrate app.py helper.py --to cpp --out out_cpp --compare --trusted

# Library mode (no main())
umig py-migrate mathmod.py --to rust --library --out out_lib

# Seeded random differential suite
umig py-migrate --to cpp --random 0:10 --trusted
```

`--sign-cert`, `--cert-key`, `--verify-functions` and `--adapter-pack` work for one file to Rust, C++, JavaScript or TypeScript. With other targets, several files or `--fallback uir` they are an error.

Pass `--no-build` to skip invoking the target compiler when only generating output files.

## Generated Artifacts

- `c`: `migrated.c`, `CMakeLists.txt`, `report.json`
- `cpp`: `migrated.cpp`, `CMakeLists.txt`, `report.json`
- `java`: `Main.java`, `report.json`
- `rust`: `src/main.rs` (or `src/lib.rs`), `Cargo.toml`, `report.json`
- `csharp`: `Program.cs`, `Migrated.csproj`, `report.json`
- `javascript`: `migrated.mjs`, `package.json`, `report.json`
- `typescript`: `migrated.ts`, `package.json`, `tsconfig.json`, `report.json`

## What `desugar.py` & Shared UIR Upgrades Add

Building on top of `universal_migrator/uir/python_library.py` and `compiler_pipeline/lir_emit/`:

- **Shared UIR/LIR upgrades (`universal_migrator/uir/`, `compiler_pipeline/lir_emit/`):**
  - `dict.setdefault(k, default)`, `dict.update(other)`, and `dict.copy()` across all 7 targets.
  - Integer f-string format specifiers `:x`, `:X`, `:b`, `:o` (with width and zero-padding) via `_um_int_base`.
  - JS/TS `bytes_new`, `bytes_copy`, `bytes_from_list`, `bytes_to_str`, `bytes_hex`, `list_push`/`bytes_push` on `Uint8Array`, `gcd`, `lcm`, and `isqrt`.
  - Roslyn `csc.exe` fallback in `universal_migrator/uir/check.py` when `dotnet` is unavailable.
- **AST desugaring (`compiler_pipeline/py_target/desugar.py`):**
  - `match`/`case` (`MatchValue`, `MatchSingleton`, `MatchOr`, `MatchAs`, guards, `MatchSequence`).
  - Walrus operator `:=` (`if (n := expr) ...`, `while (n := expr) ...`, and statement hoisting).
  - `set` literals, `set` comprehensions, `set(...)`, `.add`/`.discard`/`.remove`/`.union`/`.intersection`/`.difference`/`.issubset`, and `|`/`&`/`-` lowered to typed `dict[K, bool]`.
  - `try ... finally` (with or without `except`).
  - Local `f = lambda ...` and nested `def inner(...)` lifted to typed top-level functions with explicit capture parameters.
  - `Enum` / `IntEnum` `.value` normalization.
  - Tuple-returning functions (`-> tuple[T0, T1, ...]`) and unpacking on `c`, `java`, and `csharp` via synthesized `@dataclass class _UmTup_<fn>`.
  - On-demand pure-Python stdlib helpers: `str.removeprefix`, `str.removesuffix`, `str.zfill`, `str.capitalize`, `str.title`, `str.splitlines`, `math.comb`, `math.perm`, `math.hypot`, `bytes.hex(sep)`, and scalar/list `json.dumps`.

## Strangler & Certificate Integration

- `umig strangle-plan` and `umig strangle-run` route `("python", target)` to `umig py-migrate --to <target>` for `c`, `cpp`, `java`, `csharp`, `javascript`, and `typescript` (`("python", "rust")` keeps `umig pyo3` for native Python extension crates).
- `compiler_pipeline/flagship_cert.py` (`manifest_from_route_report`) accepts `py-target-v1` reports for Ed25519 signing via `umig sign-cert` / `umig verify-cert`.
