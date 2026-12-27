# Rust 2021 to Java 17 (`umig rust-java`)

`umig rust-java` translates safe Rust 2021 programs and libraries into standalone Java 17 (`Main.java`) on the shared `compiler_pipeline/routes/engine_route.py` harness, using the UIR Rust frontend and `compiler_pipeline/lir_emit/java_emit.py`.

It reuses `compiler_pipeline/rust_c/` for:

- Real `rustc --edition=2021 --emit=metadata` source validation (`_check_rust_source`; compiler errors produce `status: "source_error"`).
- Multi-file `mod` discovery (`types.load_program`).
- Seeded random differential program generation (`cli._gen_random_rust`).
- Exact bit-width, overflow, and saturating cast semantics modeled after `compiler_pipeline/rust_c/runtime/umig_rust_rt.h`.

Differential comparison runs `rustc --edition=2021 -C overflow-checks=yes` against `javac --release 17` / `java` in isolated temporary directories and emits honest reports (`schema: "rust-java-v1"`, `status: "tested-only"`, `proof: false`).

## Usage

```sh
# Rust 2021 -> Java 17 with live rustc/JVM differential check
umig rust-java src/main.rs --out out_java --compare --trusted

# Library crate (no fn main(); compiles Main.java without running it)
umig rust-java src/lib.rs --out out_lib --library

# Emit Main.java without running javac
umig rust-java src/main.rs --out out_java --no-build

# Seeded random differential suite
umig rust-java --random 0:50 --trusted
```

## Generated Artifacts

- `Main.java` — standalone Java 17 class with inline runtime helpers and top-level `RuntimeException` handling that exits with Rust's panic status (`101`).
- `report.json` — `rust-java-v1` provenance, counts, errors, and optional differential digest (`stdout_sha256`, `stderr_sha256`, `exit`).

## Supported Rust 2021 Subset

- **Arithmetic and unsigned types:** `i8`/`i16`/`i32`/`i64`/`isize`, `u8`/`u16`/`u32`/`u64`/`usize` (unsigned division/remainder/comparisons/shifts and `u64` decimal formatting via `Long.toUnsignedString`), checked overflow matching `-C overflow-checks=yes`, `wrapping_*`, `saturating_*`, `checked_*` (returning `Option<T>`), `div_euclid`, `rem_euclid`, `abs_diff`, `signum`, `pow`, `is_power_of_two`, `next_power_of_two`, `ilog2`, `leading_zeros`, `trailing_zeros`, `count_ones`, `count_zeros`, `leading_ones`, `trailing_ones`, `rotate_left`, `rotate_right`, `swap_bytes`, `reverse_bits`.
- **Casts and float formatting:** widening/narrowing/sign-extending integer casts, `bool`/`char` casts, `u64 -> f64` exact unsigned conversion, Rust 1.45+ saturating `f64 -> int` casts (incl. `u64`, `NaN`, `INFINITY`, `NEG_INFINITY`), and shortest-round-trip `Display` formatting for `f64`.
- **Algebraic types, traits, and control flow:** unit/tuple/struct enums with data, `impl` inherent/static methods, traits with multiple implementing structs (disambiguating colliding static methods), `Display`, `match` (guards, OR, ranges, destructuring, expression position), `if let`, `while let`, `Option<T>`, `Result<T, E>` with `?`, strict `str::parse::<T>()`, `main() -> Result<(), E>` (exit `1` on `Err`).
- **Collections, copy/move, closures, and panics:** `Vec<T>`, `String`/`&str` (incl. `split` on non-empty literal separator, `split_whitespace`, `trim`, `replace`, `format!`), `HashMap<K, V>` / `BTreeMap<K, V>` (incl. `entry().or_insert()`, `remove`), `#[derive(Copy)]` struct and fixed-array deep copy on mutation, `.clone()`, iterator chains (`iter`/`map`/`filter`/`enumerate`/`fold`/`sum`/`count`/`any`/`all`/`collect`/`max`/`min`), `panic!`, `assert!`, `assert_eq!`, `assert_ne!` (exit `101`).

## Refusals

All unsupported constructs fail closed with `status: "rejected"` and a `file:line: ...` reason:

- Order-dependent `HashMap` iteration (`keys`, `values`, entries) is refused because Rust randomizes `HashMap` iteration order (order-independent integer reductions over values are permitted).
- Constructs outside the UIR Rust model (e.g. unmodeled generics, `dyn Trait`, `unsafe`, arbitrary closures outside supported iterator chains, non-literal `str::split` separators).
- Invalid Rust 2021 input is rejected by `rustc` with `status: "source_error"`.

## Integration

- CLI & route registry: `umig rust-java`, `compiler_pipeline/routes/__init__.py` (`("rust", "java")`).
- Schema & doctor: `rust-java-v1` in `universal_migrator/schemas.py`, `rust_java` capability in `universal_migrator/doctor.py`.
- Strangler & certificates: `("rust", "java")` in `universal_migrator/strangle_plan.py` and `universal_migrator/strangle_exec.py`; `rust-java-v1` in `compiler_pipeline/flagship_cert.py`.
