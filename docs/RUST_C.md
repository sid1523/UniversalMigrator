# Rust 2021 to C11 and C++17 (`umig rust-c` / `umig rust-cpp`)

`umig rust-c` and `umig rust-cpp` translate safe Rust 2021 programs and libraries into standalone ISO C11 or C++17 projects with compact header-only runtime libraries that preserve Rust's exact bit-width, overflow, formatting, and control-flow semantics.

Both commands share the `compiler_pipeline/rust_c/` package (with shared type inference, signature generation, operator/checked/wrapping/saturating/bitwise lowering, pattern matching, format parsing, and call/method dispatch consolidated in `emit_common.py`, and target-specific hooks in `emit_c.py` and `emit_cpp.py`) and follow the `compiler_pipeline/routes/` contract:

- Real `rustc --edition=2021 --emit=metadata` source validation gate (compiler errors produce `status: "source_error"`).
- Fail-closed parser rejections with `file:line: unsupported Rust construct: ...` (`status: "rejected"`).
- Explicit exit-70 runtime traps (`umig_trap`) for unmapped `std::*` calls and methods recorded in `report.json["traps"]`.
- Optional live differential execution (`--compare --trusted`) comparing `rustc --edition=2021 -C overflow-checks=yes` against the compiled C11 (`gcc`/`clang`) or C++17 (`g++`/`clang++`) binary in isolated temporary directories.
- Honest reporting: schemas `rust-c-v1` and `rust-cpp-v1`, `status: "tested-only"` when differentially verified, and `proof: false`.

## Usage

```sh
# Rust 2021 -> ISO C11
umig rust-c src/main.rs --out out_c --compare --trusted

# Rust 2021 -> C++17
umig rust-cpp src/main.rs --out out_cpp --compare --trusted

# Equivalent via unified flag
umig rust-c src/main.rs --target cpp --out out_cpp --compare --trusted

# Library crate (no fn main(); builds object check via CMake STATIC target)
umig rust-c src/lib.rs --out out_lib

# Seeded random differential suite
umig rust-c --target c --random 0:10 --trusted
umig rust-cpp --random 0:10 --trusted
```

Pass `--no-build` to skip invoking `gcc`/`g++` when only generating output files.

## Generated Artifacts

### C11 (`umig rust-c`, schema `rust-c-v1`)
- `include/migrated.h` — struct/enum typedefs, constants, and function/method prototypes.
- `src/migrated.c` — strict ISO C11 translation with statement-level lowering for expression blocks, `if`, and `match`.
- `include/umig_rust_rt.h` — standalone header-only C11 runtime (checked/wrapping/saturating arithmetic, exact-width bitwise intrinsics, Rust 1.45+ saturating float-to-int casts, `UmigStr`, `UMIG_VEC_DECL`, `UMIG_OPT_DECL`, `UMIG_RES_DECL`, `UMIG_MAP_DECL`, `umig_panic` exit `101`, `umig_trap` exit `70`).
- `CMakeLists.txt` — C11 build definition linking `m`.
- `report.json` — `rust-c-v1` provenance, counts, traps, and optional differential digest.

### C++17 (`umig rust-cpp`, schema `rust-cpp-v1`)
- `include/migrated.hpp` — structs, `enum class` / tagged-struct ADT enums, inline constants, and declarations.
- `src/migrated.cpp` — C++17 translation using immediately-invoked lambdas for expression blocks, `if`, `match`, and closures.
- `include/umig_rust_rt.hpp` — standalone header-only C++17 runtime in `namespace umig_rs` (templated checked/wrapping/saturating/checked-`Option` ops, width-exact bitwise templates, `float_to_int<Dst, Src>`, `Result<T, E>`, `std::optional` helpers, bounds-checked `std::vector`/slice helpers, string/parse/format helpers, `panic` exit `101`, `trap` exit `70`).
- `CMakeLists.txt` — C++17 build definition.
- `report.json` — `rust-cpp-v1` provenance, counts, traps, and optional differential digest.

## Supported Rust 2021 Subset

- **Types:** `i8`, `i16`, `i32`, `i64`, `isize`, `u8`, `u16`, `u32`, `u64`, `usize`, `f32`, `f64`, `bool`, `char`, `&str`, `String`, `Vec<T>`, `Option<T>`, `Result<T, E>` (incl. `ParseIntError`/`ParseFloatError`/`ParseBoolError` mapped to `String`), `HashMap`/`BTreeMap`, `HashSet`/`BTreeSet`, tuples, fixed arrays, type aliases, `struct` (named/tuple/unit), C-like and ADT `enum`s.
- **Semantics:** checked arithmetic panicking with exit `101` (matching `-C overflow-checks=yes`), `wrapping_*`, `saturating_*`, `checked_*`, exact bit-width intrinsics (`leading_zeros`, `trailing_zeros`, `count_ones`, `count_zeros`, `leading_ones`, `trailing_ones`, `rotate_left`, `rotate_right`, `swap_bytes`, `reverse_bits`), Rust 1.45+ saturating `float as int` casts, block-scoped variable shadowing (`x`, `x__1`, ...), and static method dispatch for inherent and `impl Trait for Type` blocks.
- **Control flow & patterns:** `if`/`else`/`if let`, `while`/`while let`, `loop`, `for` (ranges and collections), `match` (literals, ranges, OR, guards, tuples, `Option`, `Result`, C-like and ADT enums, struct patterns), `?` early-return propagation in `let x = expr?;`, and multi-file `mod helper;` resolution.
- **Macros:** `println!`, `print!`, `eprintln!`, `format!` (`{}`, `{:?}`, `{:x}`, `{:X}`, `{:o}`, `{:b}`, `{:.Nf}`, `{{`, `}}`, positional/captured args), `vec!`, `assert!`, `assert_eq!`, `assert_ne!`, `panic!`, `unreachable!`, `todo!`, `unimplemented!`, `matches!`.

## Refusals and Traps

- **Rejected at parse time (`status: "rejected"`, with `file:line`):** `unsafe`, `async`/`await`, `macro_rules!`, `extern`, `asm!`, `global_asm!`, `dyn Trait`.
- **Rejected by `rustc` (`status: "source_error"`):** invalid Rust 2021 source.
- **Runtime trap (`exit 70`, recorded in `report.json["traps"]`):** unmapped `std::*` calls (e.g., `std::env::var`, `std::fs::*`, `std::net::*`, `std::thread::*`, `std::process::*`) and unmapped methods/macros.
- **Case mapping (`exit 70`):** `to_uppercase` and `to_lowercase` of text that is not ASCII.

## Strangler Integration

`umig strangle-plan` and `umig strangle-run` recognize Cargo crates targeting `c` or `cpp`:

- `("rust", "c")` → `umig rust-c`
- `("rust", "cpp")` → `umig rust-cpp`

`compiler_pipeline/flagship_cert.py` (`manifest_from_route_report`) accepts both `rust-c-v1` and `rust-cpp-v1` reports for Ed25519 certificate manifests via `umig sign-cert` / `umig verify-cert`.
