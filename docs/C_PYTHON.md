# C11 to Python 3 (`umig c-python`)

`umig c-python` translates ISO C11 programs and multi-file C translation units into standalone Python 3 scripts by reusing the shared Universal IR + LIR engine rather than adding another C parser or emitter.

It runs on the shared `compiler_pipeline/routes/engine_route.py` harness:

- **Source check:** `gcc -std=c11 -fsyntax-only -Werror=implicit-function-declaration` (no `clang` dependency; fails with `status: "source_error"` on invalid C).
- **Reused engine:** `universal_migrator/uir` (`c_cpp_fe.py`, `c_rules.py`, `pointers.py`, `source_rules.py`) and `compiler_pipeline/lir_emit/python_emit.py` with its fixed-width integer helpers (`_um_u8`, `_um_u16`, `_um_u32`, `_um_u64`, `_um_i32`, `_um_i64`, `_um_tdiv`, `_um_tmod`).
- **Reused `c_rust` helpers (read-only):** `compiler_pipeline.c_rust.project.Preprocessor` / `_PRELUDE`, `compiler_pipeline.c_rust.types`, and `compiler_pipeline.c_rust.lower.walk` for pair-specific UB and data-model checks (`compiler_pipeline/c_python/checks.py`).
- **Differential check (`--compare --trusted`):** compiles the original C program with `gcc -std=c11 -O1 ... -lm`, runs both the native binary and the generated Python script in separate temporary directories, and compares **stdout** and **exit code**.
- **Honest reporting:** schema `c-python-v1`, `status: "tested-only"` when differentially verified, `proof: false`, and explicit `sizeof(long)` assumption recorded in `report.json`'s `frontend` field.

## Data Model Assumptions

- **Assumed `sizeof(long)`:** `8` bytes (LP64, matching `universal_migrator/uir/frontends/c_cpp_fe.py`).
- **LLP64 hosts (e.g., Windows x64 GCC where `sizeof(long) == 4`):** `host_sizeof_long()` queries `gcc -dM -E -xc NUL` for `__SIZEOF_LONG__`. Both the assumed size and host size are recorded in `report.json`'s `frontend` string. When `host_sizeof_long() != 8`, uses of platform-dependent `long` / `unsigned long` / single-`l` integer literals are refused with a `file:line` reason instead of silently widening to 64 bits.
- **`long double`:** Always refused (`file:line`), since Python `float` is IEEE 754 binary64.
- **`char` signedness:** Host `char` signedness (`__CHAR_UNSIGNED__`) is also recorded in `frontend`.

## Statically Detected Undefined Behaviour Refusals

When `pycparser` parses the preprocessed C11 input, `compiler_pipeline/c_python/checks.py` refuses the following with `file:line: reason` before emission:

- Division or modulo by constant zero (`/`, `%`, `/=`, `%=`).
- Signed `INT_MIN / -1`, `INT_MIN % -1`, `LLONG_MIN / -1`, `LLONG_MIN % -1`, and unary negation of `INT_MIN` / `LLONG_MIN` on constant operands.
- Constant shift counts `< 0` or `>=` promoted bit width (32 or 64), left shift of negative signed constants, and signed left-shift overflow.
- Signed constant integer overflow for `+`, `-`, `*`.
- Unsequenced modification or access of the same scalar variable within one full expression (respecting sequence points `&&`, `||`, `?:`, `,`).
- Dereference or subscript through `NULL` / null-initialized pointers.
- Use-after-free and double-free of local heap pointers in straight-line blocks.
- Constant out-of-bounds subscripts on fixed-size local or global arrays (allowing one-past-the-end `&a[N]`).
- Reads of obviously uninitialized local scalar/pointer variables in straight-line blocks.

Constructs outside the engine's model (such as unsupported `printf` specifiers, unmodelled pointer aliasing, or function pointers if not supported) are also refused with `status: "rejected"` rather than emitting wrong output.

## Usage

```sh
# Translate, syntax-check with CPython, build original with gcc, and compare stdout + exit code
umig c-python app.c --out out_py --compare --trusted

# Multi-file C project (entry file first)
umig c-python app.c helper.c helper.h --out out_py --compare --trusted

# Library mode (no main())
umig c-python lib.c --library --out out_lib

# Skip target syntax check
umig c-python app.c --no-build --out out_py

# Seeded random differential check
umig c-python --random 0:10 --trusted
```

## Generated Artifacts

- `migrated.py`: standalone Python 3 script with UIR fixed-width integer helpers.
- `report.json`: schema `c-python-v1` report containing `status`, `frontend` (including assumed and host `sizeof(long)`), `files`, `counts`, `comparison` (when `--compare` ran), `errors`, and `proof: false`.

## Strangler & Certificate Integration

- `umig strangle-plan --to python` and `umig strangle-run --to python` route C components to `umig c-python`.
- `compiler_pipeline/flagship_cert.py` (`manifest_from_route_report`) accepts `c-python-v1` reports for signing via `umig sign-cert` / `umig verify-cert`.
- `umig doctor` reports the `c_python` capability (`gcc` required, `pycparser` reported via `ub_checks_ready`).

## Notes & Known Limits

- **Function pointers:** First-class function-pointer values and calls through local variables/parameters tracked by `validate_closed` are enabled via opt-in `allow_func_ptrs` on `umig c-python` (leaving `umig universal`'s existing refusal contract unchanged). Because `usual_conversions` knows signatures only for direct calls, callers passing values through a function pointer to a function expecting a narrower/unsigned integer width should cast explicitly at the call site.
- **`antirez/smaz` (`2f625846a775501fb69456567409a8b12f10ea25`):** Tried both `smaz.c` + `smaz.h` (`--library`) and `smaz_api.c` + `smaz.c` + `smaz.h` (`--compare --trusted`). Both are cleanly refused (`smaz.c:4: a text whose bytes are not UTF-8`) because `smaz.c`'s static compression codebook contains raw non-UTF-8 byte-escape strings. In multi-file mode, UIR currently reports `c line 4:` without the filename, so the prefix names the entry unit (`smaz_api.c:4`).

