# Phase 8 Review — `c-rust` Clang Flat, Per-Function Hybrid & 6 Hard C Libraries

- **Branch / Worktree:** `feat/v1.0` (`C:/Siddarth/umig-v1`, branched from `release/v0.18.0` at `84ac6bb`)
- **Commit range:** `e3e774b..5bbda17` (3 feature commits, executed sequentially without subagents)
  - `4eb4b2e` `feat(c-rust): enable Clang JSON AST and compile_commands.json in --memory flat`
  - `f1b3158` `feat(c-rust): add per-function --memory hybrid mode via analysis_bridge`
  - `5bbda17` `feat(c-rust): support C11 _Alignas in flat mode and nested unions/forward structs in hybrid mode`

## What Works

1. **Ticket 8.1 — Clang JSON AST + `compile_commands.json` in `--memory flat`** (`4eb4b2e`):
   - Removed the `frontend == "clang"` rejection in `compiler_pipeline/c_rust/project.py`.
   - Wired `frontend` through `flat.translate_flat(...)` and `flat._parse(...)`, calling `clang_frontend.parse_c_with_clang` with `include_dirs` and `compile_commands.json` flags (`-I`, `-D`) and recording `"frontend": frontend` in `report.json`.
   - Fixed variadic `FunctionDecl` conversion in `clang_frontend.py` to append `c.EllipsisParam` when `", ...)"` appears in the Clang signature.
   - Tested in `tests/test_c_rust_flat_clang.py` (uses a mocked Clang JSON AST fixture locally because `clang` is not installed on this Windows host; live `clang` run deferred to Linux CI).

2. **Ticket 8.2 — Per-Function Hybrid Mode (`--memory hybrid`)** (`f1b3158`, `5bbda17`):
   - Added `compiler_pipeline/c_rust/hybrid.py` and `--memory hybrid` in `cli.py` and `project.py`.
   - Uses `analysis_bridge.analyze_c_sources` (`points_to.py` + `intervals.py`) to partition every function into `"typed"` or `"flat"`:
     - `typed-only`: uses pure `typed` emission (with honest `flat-fallback` if `typed` refuses).
     - `mixed`: keeps sound `c_mem::Mem` lowering for the full crate and emits clean standalone scalar/slice functions in `pub mod typed { ... }` with safe `c_mem::Mem` bridge wrappers (`typed::bridge_*`), all under `#![forbid(unsafe_code)]`.
     - `flat-only`: runs `flat` cleanly when no function is eligible for `typed`.
   - Generalized `hybrid._collect_typed_subset` to skip forward/self-referential/flat-only struct declarations without aborting hybrid lowering (`cJSON`, `tiny-regex-c`).
   - Generalized `analysis_bridge.analyze_c_sources` with `_contains_union()` so structs containing anonymous/nested unions (e.g., `struct Node { union { ... } extra; }`) are accurately classified as requiring `flat`.

3. **Ticket 8.3 — C11 `_Alignas` + 6 Unmodified Upstream C Libraries** (`5bbda17`):
   - Implemented exact C11 `_Alignas` support on struct fields in `compiler_pipeline/c_rust/flat.py` (integer expressions and type names, power-of-two validation, `_Alignas(0)` ignored, accurate field offset and struct alignment).
   - Verified 6 unmodified upstream C libraries downloaded into gitignored `build/upstream/` (all compiled with `rustc --edition=2021 -F unsafe-code` and zero `unsafe`):

| Library | Archive SHA-256 | Mode | Driver / Check | Result |
| --- | --- | --- | --- | --- |
| `kokke/tiny-regex-c` | `908c50f85722cf5417ca1aebd368741e4be0d426597e1fa5590e757805997e13` | `flat` & `hybrid` | Upstream `tests/test1.c`, `tests/test_compile.c` | **PASS** (`tested-only`, 19 funcs; hybrid: 9 typed / 9 flat / 6 bridges) |
| `DaveGamble/cJSON` `v1.7.18` | `cc6d93cc3b659037c34193ecc7be5a874a18c2ac67b24efe82db6a759b486b5d` | `flat` & `hybrid` | Upstream `test.c` | **PASS** (`tested-only`, 115 funcs; hybrid: 3 typed / 109 flat / 2 bridges) |
| `kgabis/parson` | `b2f27228bfb192e24b478092b3ac724bd6921a260871b02faf8c1c517624e543` | `flat` | Differential JSON parse/query/dotget/serialize/equals driver | **PASS** (`tested-only`, 145 funcs) |
| `Cyan4973/xxHash` `v0.8.3` | `db2c12e6f05d45546d3581b6881b25090fd65ab5194891da0b2a1a9c49beda66` | `flat` | Differential `XXH32`/`XXH64`/`XXH3_64bits`/`XXH3_128bits` driver | **PASS** (`tested-only`, 178 funcs) |
| `nothings/stb` (`stb_sprintf.h`) | `066d481d3993c6bad3b6576cdfb361fd3f92bdf727432a3a256c0beb2fe08b40` | `flat` | Differential format/`stbsp_snprintf`/`%lld`/`%llu` driver | **PASS** (`tested-only`, 14 funcs) |
| `richgel999/miniz` `3.0.2` | `1b4fac7144a64d8d26c4642c25bd5b237599071eaf7c12fc6eaff294af31e931` | `flat` | Differential `mz_compress`/`mz_uncompress`/`mz_crc32`/`mz_adler32` driver | **PASS** (`tested-only`, 60 funcs) |

Combined with the 8 baseline unmodified C libraries (`smaz` + 5 `b-con` + `inih` + `tiny-AES-c`), that brings the total to **14 unmodified C libraries** (exit check: ≥ 12).

## Commands & Measured Output

- `python -m pytest -n 1 tests/test_c_rust_alignas_and_hybrid_structs.py tests/test_c_rust_hybrid.py tests/test_c_rust_flat_clang.py -v`
  -> `7 passed in 13.86s`
- `python -m pytest -n 2 tests/test_c_rust.py tests/test_c_rust_clang_frontend.py tests/test_c_rust_flat_c_abi_and_repos.py -v`
  -> `92 passed, 4 skipped in 190.14s (0:03:10)` (4 skips: `inih`/`tiny-AES-c` absent in this worktree, `clang` absent on host)
- `ruff check compiler_pipeline/c_rust/flat.py compiler_pipeline/c_rust/hybrid.py compiler_pipeline/c_rust/analysis_bridge.py tests/test_c_rust_alignas_and_hybrid_structs.py`
  -> `All checks passed!`
- `python ci/freeze_check.py`
  -> `P0 freeze check passed: 8 frozen languages, no new IR engines, no new suffixed modules.`
- `python ci/no_ai_guard.py`
  -> `No-AI / no-network guard passed: 364 core files scanned, 0 violations (3 allowlisted corpus file(s)).`

## Missed / Honest Gaps

1. **Live `clang` on `--memory flat`:** `clang` is not installed on this Windows host, so `tests/test_c_rust_flat_clang.py` validates the Clang-AST-to-`flat.py` pipeline with a JSON AST fixture + live `rustc` compile. Needs a Linux CI run with `clang` for live `-ast-dump=json` execution.
2. **Upstream driver caveats (all fail-closed, zero guessed semantics):**
   - `parson/tests.c:807`: calls `system("curl -s https://api.github.com/...")`; rightly refused (`unsupported call system`). Verified via a standalone differential JSON API driver instead.
   - `xxHash/tests/sanity_test.c`: includes `sanity_test_vectors.h` which exceeds the intentional 2 MiB single-file reader limit; verified via a differential `XXH32`/`XXH64`/`XXH3_64bits`/`XXH3_128bits` driver instead.
   - `tiny-regex-c/tests/test2.c`: uses a VLA sized by a `const int ntests = 10` local (`ntests is not a constant`). `test_rand.c` / `test_rand_neg.c` are CLI tools printing `argv[0]` usage when invoked without arguments. `test_print.c` calls internal `re_print`.
   - `miniz`: requires a generated `miniz_export.h` header (empty `#define MINIZ_EXPORT` stub placed in a temp directory alongside copied unmodified `miniz*.[ch]` files).
3. **`--c-abi` on the 6 new libraries:** All 6 cleanly refuse `--c-abi` because their public C headers expose unions (`regex_t.u`), raw pointer returns (`u64`), or function-pointer callbacks (`stbsp_vsprintfcb`).
4. **Full suite & `ci/determinism_check.py`:** Deferred until the `v0.18.0` session completes and `release/v0.18.0` is merged into `feat/v1.0`.
