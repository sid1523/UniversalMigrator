# C11 to Python 3 (`umig c-python`)

`umig c-python` translates ISO C11 programs and multi-file C translation units into standalone Python 3 scripts by reusing the shared Universal IR + LIR engine rather than adding another C parser or emitter.

It runs on the shared `compiler_pipeline/routes/engine_route.py` harness (without altering its interface):

- **Source check:** `gcc -std=c11 -fsyntax-only -Werror=implicit-function-declaration` (no `clang` dependency; fails with `status: "source_error"` on invalid C).
- **Reused engine:** `universal_migrator/uir` (`c_cpp_fe.py`, `brace_base.py`, `c_rules.py`, `pointers.py`, `source_rules.py`, `closed.py`) and `compiler_pipeline/lir_emit/python_emit.py` with its fixed-width integer helpers (`_um_u8`, `_um_u16`, `_um_u32`, `_um_u64`, `_um_i32`, `_um_i64`, `_um_tdiv`, `_um_tmod`, `_um_c_printf_int`).
- **Reused `c_rust` helpers (read-only):** `compiler_pipeline.c_rust.project.Preprocessor` / `_PRELUDE`, `compiler_pipeline.c_rust.types`, and `compiler_pipeline.c_rust.lower.walk` for pair-specific UB, data-model, and unsupported-construct checks (`compiler_pipeline/c_python/checks.py`).
- **Differential check (`--compare --trusted`):** compiles the original C program with `gcc -std=c11 -O1 ... -lm`, runs both the native binary and the generated Python script in separate temporary directories, and compares **stdout** and **exit code** (plus **stderr** with `--check-stderr`, and custom `--arg` / `--stdin`).
- **Honest reporting:** schema `c-python-v1`, `status: "tested-only"` when differentially verified, `proof: false`, and explicit `sizeof(long)` assumption recorded in `report.json`'s `frontend` field.

## Data Model Assumptions

- **Default (`--data-model host`):** queries `gcc -dM -E -xc NUL` for `__SIZEOF_LONG__` (`4` / LLP64 on Windows x64, `8` / LP64 on Linux/macOS) and `__CHAR_UNSIGNED__`, passing `long_bytes` straight into `CCppFrontend`.
- **Explicit (`--data-model lp64|llp64`):** when the requested ABI disagrees with host `gcc`, uses of platform-dependent `long` / `unsigned long` / single-`l` integer literals are refused with a `file:line` reason instead of silently mismatching.
- **`long double`:** Always refused (`file:line`), since Python `float` is IEEE 754 binary64.
- Both assumed and host `sizeof(long)` plus host `char` signedness are recorded in `report.json`'s `frontend` string.

## Supported Pair-Specific Capabilities

- **Exact integer widths & wrapping:** `int8_t`/`uint8_t`, `int16_t`/`uint16_t`, `int32_t`/`uint32_t`, `int64_t`/`uint64_t`, host-matching `long`/`unsigned long`, usual arithmetic conversions, signed truncating `/` and `%`, unsigned wrapping, and shifts.
- **Structs & pointers:** value copies vs pointer mutation (`->` and `*p = val` field-by-field writes), nested struct braces, designated initializers (`.field = expr`), `bool`/`uint16_t` struct fields, and single-base pointer walks on both `list[T]` and `bytes`/`uint8_t *` arrays (`*p`, `*p++`, `p[k]`, `p < end`, `p - q`).
- **Buffers & `<string.h>`:** `char` buffers and `uint8_t` byte buffers with `strlen`, `strnlen`, `strcmp`, `strncmp`, `strcpy`, `strncpy`, `strcat`, `strncat`, `memset`, `memcpy`, `memmove`, and unsigned-byte `memcmp` (including `buf` vs `str`/`bytes` comparisons).
- **Dynamic memory:** `malloc` and `calloc` (with or without casts) for scalar, byte, and struct arrays, plus `free`.
- **Formatting & stdio:** `puts`, `putchar`, `fputs(s, stdout|stderr)`, `printf`/`fprintf` including `%d`/`%i`/`%u`/`%o`/`%x`/`%X`, `%+d`/`% d`, `%#x`/`%#X`/`%#o` (matching C's `077` octal and `0` zero rules), `%*d`/`%-*d`/`%0*d`, `%*s`/`%-*s`, `%hhd`/`%hhu`/`%hd`/`%hu`/`%ld`/`%lu`/`%lld`/`%llu`/`%zu`, `%f`/`%e`/`%E`/`%g`/`%G`/`%.*f`, `%c`, `%%`.
- **Control flow & function pointers:** `switch` with fallthrough, `enum`, `do..while`, 2D fixed arrays, `sizeof arr / sizeof arr[0]`, plus opt-in `allow_func_ptrs` supporting first-class function-pointer variables, parameters, and dispatch tables (`ops[i](a, b)`).

## Statically & Dynamically Detected UB / Unsupported Refusals

When `pycparser` parses the preprocessed C11 input, `compiler_pipeline/c_python/checks.py` refuses the following with `file:line: reason` before emission (with accurate per-unit attribution in multi-file builds):

- Division or modulo by constant zero, `INT_MIN / -1`, `INT_MIN % -1`, `LLONG_MIN / -1`, `LLONG_MIN % -1`, and unary negation of signed minimums.
- Constant shift counts `< 0` or `>=` promoted bit width (32 or 64), left shift of negative signed constants, and signed left-shift overflow.
- Signed constant integer overflow for `+`, `-`, `*`.
- Unsequenced modification or access of the same scalar variable within one full expression (respecting sequence points `&&`, `||`, `?:`, `,`).
- Dereference or subscript through `NULL` / null-initialized pointers.
- Use-after-free and double-free of local heap pointers in straight-line blocks.
- Constant out-of-bounds subscripts on fixed-size local or global arrays (allowing one-past-the-end `&a[N]`).
- Reads of obviously uninitialized local scalar/pointer variables in straight-line blocks.
- Returning the address of a local non-static variable.
- Casting non-zero integer constants to pointers or pointers to narrow integers (`i8`/`u8`/`i16`/`u16`/`i32`/`u32`).
- Negative `malloc`/`calloc` sizes and `calloc` 64-bit multiplication overflow.
- Direct-initialized function-pointer calls with wrong argument count.
- Unsupported constructs: `union`, `volatile`, `_Atomic`, struct bitfields, flexible array members, variadic functions (`...`), `setjmp`/`longjmp`, and `%p`/`%n` printf conversions.

At runtime, unless `--no-trap-ub` is passed, generated Python scripts also wrap `_um_tdiv` and `_um_tmod` to raise `OverflowError` on dynamic 64-bit `LLONG_MIN / -1` and `LLONG_MIN % -1`.

## Usage

```sh
# Translate, syntax-check with CPython, build original with gcc, and compare stdout + exit code
umig c-python app.c --out out_py --compare --trusted

# Multi-file C project with extra include dir, define, argv, stdin, and stderr check
umig c-python app.c helper.c -I include -D DEBUG=1 --arg foo --stdin "bar\n" --check-stderr --out out_py --compare --trusted

# Explicit ABI check
umig c-python app.c --data-model lp64 --out out_py --compare --trusted

# Library mode (no main())
umig c-python lib.c --library --out out_lib

# Seeded random differential check
umig c-python --random 0:10 --trusted
```

## Generated Artifacts

- `migrated.py`: standalone Python 3 script with UIR fixed-width integer helpers and C UB runtime trap shims (unless `--no-trap-ub`).
- `report.json`: schema `c-python-v1` report containing `status`, `frontend` (including assumed and host `sizeof(long)` and `char` signedness), `files`, `counts`, `comparison` (when `--compare` ran), `errors`, and `proof: false`.

## Strangler & Certificate Integration

- `umig strangle-plan --to python` and `umig strangle-run --to python` route C components to `umig c-python`.
- `compiler_pipeline/flagship_cert.py` (`manifest_from_route_report`) accepts `c-python-v1` reports for signing via `umig sign-cert` / `umig verify-cert`.
- `umig doctor` reports the `c_python` capability (`gcc` required, `pycparser` reported via `ub_checks_ready`).

## Notes & Known Limits

- **Indirect function-pointer coercion:** `usual_conversions` knows signatures only for direct calls; callers passing values through a function pointer to a function expecting a narrower/unsigned integer width should cast explicitly at the call site.
- **`antirez/smaz` (`2f625846a775501fb69456567409a8b12f10ea25`):** Tried both `smaz.c` + `smaz.h` (`--library`) and `smaz_api.c` + `smaz.c` + `smaz.h` (`--compare --trusted`). Both are cleanly refused with accurate per-unit attribution: `smaz.c:4: a text whose bytes are not UTF-8`, because `smaz.c`'s static compression codebook contains raw non-UTF-8 byte-escape strings.
