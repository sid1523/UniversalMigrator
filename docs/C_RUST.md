# C to Safe Rust (`umig c-rust`)

`umig c-rust` translates supported C11 libraries and programs into standalone Cargo projects whose core crate is compiled with `#![forbid(unsafe_code)]` and `-C overflow-checks=yes`. It uses `pycparser` and the repository's bounded C preprocessor — no model, no silent fallback, and deterministic output. Unsupported constructs are rejected by name with file and line before anything is published.

## Use it

```sh
# Migrate a C library directory to a safe Rust Cargo crate (compile-checked)
umig c-rust examples/c_rust --out out

# Migrate a library and compare against the original C library using a C test driver
umig c-rust examples/c_rust --tests examples/c_rust/tests/check.c --trusted --out out

# Migrate a standalone C program and compare stdout, stderr, and exit status
umig c-rust app.c --compare --trusted --out out

# Migrate a library and also emit an opt-in C-ABI strangler bridge (ffi/ + include/migrated.h)
umig c-rust examples/c_rust --c-abi --out out

# Generate and differentially compare seeded C kernels
umig c-rust --random 0:50 --trusted --out out

# Use Clang JSON AST frontend (auto-selected when clang is on PATH) and optional compile_commands.json
umig c-rust src/ --frontend clang --compile-commands build/compile_commands.json --out out
```

Requirements:
- Python extra: `python -m pip install '.[c-rust]'` (`pycparser>=3`).
- Optional Clang frontend (`--frontend auto|clang|pycparser`): uses `clang -std=c11 -fsigned-char -fsyntax-only -Xclang -ast-dump=json` when installed (`compile_commands.json` extracts `-I` and `-D` flags per translation unit), falling back to `pycparser` under `auto`. `report.json` records `"frontend": "clang" | "pycparser"`.
- Rust toolchain: `rustc` (and `cargo` to run `cargo test`). On Windows, `umig` automatically discovers Visual Studio's MSVC `link.exe` and Windows Kits `LIB` paths if they are not already on `PATH` (override with `UMIG_MSVC_LINK`).
- C compiler for `--compare` / `--tests`: `gcc` or `clang` (compiled with `-std=c11 -fsigned-char -Werror=implicit-function-declaration`).

`--compare` and `--tests` execute native code directly on the host and require `--trusted`. Output directories must be new and empty.

## Supported C Subset

- **Types:** `char` (`i8`), `signed char` (`i8`), `unsigned char` (`u8`), `short` (`i16`), `unsigned short` (`u16`), `int` (`i32`), `unsigned` (`u32`), `long long` (`i64`), `unsigned long long` (`u64`), `int8_t`..`uint64_t`, `size_t`, `ptrdiff_t`, `ssize_t`, `intptr_t`, `uintptr_t`, `bool`/`_Bool`, `float` (`f32`), `double` (`f64`), `void`, `typedef`, `enum`, and `struct` (scalar, nested struct, and fixed-size array fields).
- **Pointers & memory:**
  - Single-level pointers to any scalar or struct type become `&[T]` / `&mut [T]` slices, with interprocedural call-graph fixed-point inference determining read-only vs mutable parameters (including recursion and mutual recursion).
  - Struct pointer parameters that are never indexed, offset, or compared to `NULL` become `&T` / `&mut T`.
  - Local fixed-size arrays (up to 256 KiB total per function) and local structs (including brace and designated initializers).
  - Scoped `malloc` / `calloc` / `free` lower to owned `Vec<T>` buffers; escaping heap pointers, double-free, and use-after-free in the same block are rejected.
- **Control flow & expressions:**
  - `if`/`else`, `while`, `do ... while`, `for`, `break`, `continue`, structured forward `goto`, `switch` (constant integer, `char`, and enum cases, including grouped empty cases).
  - Unsigned arithmetic wraps (`.wrapping_add`, `.wrapping_sub`, `.wrapping_mul`, `.wrapping_neg`) to match C modulo semantics even with `overflow-checks = true`.
  - Pre/post `++`/`--`, assignment expressions (`while ((c = *p++) != 0)`), comma expressions, ternary operator, and `sizeof`.
  - Rejects unsequenced modifications such as `i++ + i++` by name.
- **Standard headers & helpers (safe Rust implementations):**
  - `<string.h>`: `strlen`, `strnlen`, `memcpy`, `memmove`, `memcmp`, `memset`, `memchr`, `strcmp`, `strncmp`, `strchr`, `strrchr`, `strcpy`, `strncpy`. (`memcmp`/`strcmp`/`strncmp` compare unsigned bytes per C.)
  - `<ctype.h>`: ASCII C-locale `isdigit`, `isxdigit`, `isalpha`, `isalnum`, `isspace`, `isupper`, `islower`, `isprint`, `iscntrl`, `ispunct`, `tolower`, `toupper`.
  - `<math.h>`: `fabs`/`fabsf`, `sqrt`/`sqrtf`, `floor`/`floorf`, `ceil`/`ceilf`, `round`/`roundf`, `trunc`/`truncf`, `sin`/`sinf`, `cos`/`cosf`, `tan`/`tanf`, `exp`/`expf`, `log`/`logf`, `log2`/`log2f`, `log10`/`log10f`, `pow`/`powf`, `fmin`/`fminf`, `fmax`/`fmaxf`, `isnan`, `isinf`, `isfinite`.
  - `<stdlib.h>`: `abs`, `llabs`, `malloc`, `calloc`, `free`.
  - `<stdio.h>`: `printf`, `puts`, `putchar`, `snprintf`.

## Opt-In C-ABI Strangler Bridge (`--c-abi`)

The core migrated crate (`src/lib.rs`) always enforces `#![forbid(unsafe_code)]`. When `--c-abi` is passed for a library crate, `umig c-rust` additionally generates:
- `ffi/Cargo.toml` and `ffi/src/lib.rs`: a separate `staticlib` boundary crate that wraps every public function as `#[no_mangle] pub extern "C" fn ...`, checks non-null pointers and non-negative `(ptr, len)` pairs, and delegates to the safe `migrated` crate. Structs crossing the boundary are marshaled through `#[repr(C)]` wrapper structs.
- `include/migrated.h`: a C/C++-compatible header declaring the exported symbols so unmigrated C code can link incrementally against the Rust static library.

## Refusals & Known Limits

- Bare `long` / `unsigned long` and `long double` are refused because their width is platform-dependent (LP64 vs LLP64).
- Multi-level pointers (`T**`), function pointers, `void*`, variadic functions, `volatile`/`_Atomic`, non-empty `switch` fallthrough, backward `goto`, and arbitrary incompatible pointer casts (other than `char*` ↔ `unsigned char*`) are refused by name.
- `malloc`/`calloc` pointers cannot escape via return values or struct fields.
- Pointer reassignment across unrelated buffer origins is refused.
- Verification status in `report.json` (schema `c-rust-v1`) is honest: `generated`, `compiled`, or `tested-only` when differentially matched against the C original (`proof: false`).

## Measured Results

Windows 11, `rustc 1.97.1` (`x86_64-pc-windows-msvc`), `gcc 12.1.0` (MSYS2):

- `antirez/smaz` (`2f625846`): **93 of 93** pinned compression/decompression/short-buffer vectors matched in C and safe Rust (`tested-only`), with zero `unsafe` in `src/lib.rs`.
- `test_c_rust.py`: covers Base64 encode/decode, CRC32, struct/enum INI scanner, floating-point stats kernel with `<math.h>` and `malloc`/`calloc`/`free`, recursive quicksort + binary search on `int*` slices, C-ABI strangler linking, seeded differential batches, and negative refusal gates.
