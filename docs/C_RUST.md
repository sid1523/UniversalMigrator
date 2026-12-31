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

# Keep C's memory as it is: unions, T** fields, one void* for several types, FILE*, varargs, goto
umig c-rust lib.c --memory flat --tests check.c --trusted --out out

# Use Clang JSON AST frontend (auto-selected when clang is on PATH) and optional compile_commands.json
umig c-rust src/ --frontend clang --compile-commands build/compile_commands.json --out out
```

Requirements:
- Python extra: `python -m pip install '.[c-rust]'` (`pycparser>=3`).
- Optional Clang frontend (`--frontend auto|clang|pycparser`): uses `clang -std=c11 -fsigned-char -fsyntax-only -Xclang -ast-dump=json` when installed (`compile_commands.json` extracts `-I` and `-D` flags per translation unit), falling back to `pycparser` under `auto`. `report.json` records `"frontend": "clang" | "pycparser"`.
- Rust toolchain: `rustc` (and `cargo` to run `cargo test`). On Windows, `umig` automatically discovers Visual Studio's MSVC `link.exe` and Windows Kits `LIB` paths if they are not already on `PATH` (override with `UMIG_MSVC_LINK`).
- C compiler for `--compare` / `--tests`: `gcc` or `clang` (compiled with `-std=c11 -fsigned-char -Werror=implicit-function-declaration`).

`--compare` and `--tests` execute native code directly on the host and require `--trusted`. Output directories must be new and empty.

## Kinds of memory (`--memory typed|flat|hybrid`)

`typed` (the default) turns pointers into slices, references and owned blocks. The Rust reads like Rust, but every pointer needs one type and one owner, and code that does not have that is refused.

`flat` keeps the memory of the C program as one array of bytes (`c_mem::Mem`) and a pointer as an address in it. It is still `#![forbid(unsafe_code)]`, but the result reads like C: `m.w32(v_p.wrapping_add(8), 1i32)`. Use it for code that `typed` refuses, and as a start for rewriting by hand.

`hybrid` decides for each function which of the two it gets.

- **What it adds:** pointers of any depth, unions, anonymous members, bit fields, pointer casts, custom allocators and pools, variadic functions, library functions as values, any `goto` and `switch` (Duff's device too), `long`, and files: `fopen`, `fclose`, `fgets`, `fgetc`, `ungetc`, `fread`, `fwrite`, `fseek`, `ftell`, `fprintf`, `fscanf`, `sscanf`, `feof`, `ferror`, `remove`, `stdin`.
- **What stops the program (exit 101):** a null pointer, an address outside the memory, freeing what is not a live block, a function pointer of another type, signed overflow, division by zero, a stack of more than 16 MiB.
- **What it does not notice:** an access past the end of one object that lands in another one, and use after free. They read and write the wrong bytes, as in C, but never outside the array. `typed` does notice them.
- **Layout** is that of gcc for the system the translator runs on, so `long` has 4 bytes on Windows and 8 elsewhere (`long_bytes` in `report.json`). `--long-bytes 4` or `8` chooses it instead. Packed and aligned structs, and bit fields that compilers place differently, are refused.
- **Not supported:** `long double`, atomics, threads, sockets, SIMD, `setjmp`, signals, and locales other than C.
- Math functions come from Rust's library; the last digit can differ from the C library (`pow(10, -23)` in mingw).

## Supported C Subset (`--memory typed`)

- **Types:** `char` (`i8`), `signed char` (`i8`), `unsigned char` (`u8`), `short` (`i16`), `unsigned short` (`u16`), `int` (`i32`), `unsigned` (`u32`), `long long` (`i64`), `unsigned long long` (`u64`), `int8_t`..`uint64_t`, `size_t`, `ptrdiff_t`, `ssize_t`, `intptr_t`, `uintptr_t`, `bool`/`_Bool`, `float` (`f32`), `double` (`f64`), `void`, `typedef`, `enum`, and `struct` (scalar, nested struct, array, pointer, string and function pointer fields).
- **Pointers & memory:**
  - Single-level pointers to any scalar or struct type become `&[T]` / `&mut [T]` slices, with interprocedural call-graph fixed-point inference determining read-only vs mutable parameters (including recursion and mutual recursion).
  - Struct pointer parameters that are never indexed, offset, or compared to `NULL` become `&T` / `&mut T`.
  - Local fixed-size arrays (up to 256 KiB total per function) and local structs (including brace and designated initializers).
  - `malloc` / `calloc` / `realloc` / `strdup` blocks have one owner: a local, a struct field, a file-scope variable or the caller they are returned to (`c_rt::HeapBuf<T>`). Moving a block to another owner empties the old one, and using that one afterwards stops the program. Visible double-free and use-after-free are rejected.
  - Structs that point to each other (lists, trees, hash chains) live in a `c_rt::Heap<T>`; a pointer is a slot number. Slots are not reused, so a stale pointer is noticed.
  - Pointers into a parameter or a global can be returned (`return &s->items[i]`). `const char **cursor` parameters work when the caller passes the address of a pointer that has a buffer.
  - Two arguments that point into the same buffer (`swap(&v[i], &v[j])`, `find(begin, end)`) get a variant of the function that takes the buffer once.
  - Multi-dimensional arrays, strings in `const char *` variables, fields and tables, compound literals of structs.
- **`void *`:** gets the type of what it points to. All `void *` that flow into each other through casts, assignments, calls, returns, callbacks and `memcpy` form one group; a group with one type becomes a pointer to that type (`char` and `unsigned char` count as one), and a group with two is refused with both names. One that is only passed around becomes bytes and is listed in `report.json` as `opaque_pointers`; in a library, a test driver that uses it decides the type.
- **Variables set later:** a forward definite-assignment pass in `lower.py` (`_may_be_read_uninitialized`) analyzes every local declaration before code emission and gives a deterministic default initializer (`0` / `false` / `0.0` / `-1isize` for borrowed pointers / `&[]` for views) to any variable that may be read along some path before guaranteed assignment (including conditional `if`/`else`, non-simple `switch`, loops, and `&x`). Generated crates compile on the **first `rustc` pass** with zero `[E0381]` retries (`"rustc_e0381_retries": 0` in `report.json`), and those variables are listed in `report.json` as `unset_variables`. A well-defined C program never reads that value.
- **File-scope and `static` variables:** passed as `&mut` parameters to every function that uses them, itself or through a call. `main` owns them. There is no `static mut`.
- **Function pointers:** `Option<fn(..)>` with typedefs, tables, fields and parameters, for functions that do not return a pointer or keep one.
- **Control flow & expressions:**
  - `if`/`else`, `while`, `do ... while`, `for`, `break`, `continue`, structured forward `goto`, `switch` (constant integer, `char`, and enum cases, with fallthrough).
  - Unsigned arithmetic wraps (`.wrapping_add`, `.wrapping_sub`, `.wrapping_mul`, `.wrapping_neg`) to match C modulo semantics even with `overflow-checks = true`.
  - Pre/post `++`/`--`, assignment expressions (`while ((c = *p++) != 0)`), comma expressions, ternary operator, and `sizeof`.
  - Rejects unsequenced modifications such as `i++ + i++` by name, and any function where the emitted code would run a side effect twice.
  - Where C leaves the order of argument evaluation open, Rust evaluates left to right; gcc often goes right to left.
- **Standard headers & helpers (safe Rust implementations):**
  - `<string.h>`: `strlen`, `strnlen`, `memcpy`, `memmove`, `memcmp`, `memset`, `memchr`, `strcmp`, `strncmp`, `strchr`, `strrchr`, `strcpy`, `strncpy`. (`memcmp`/`strcmp`/`strncmp` compare unsigned bytes per C.)
  - `<ctype.h>`: ASCII C-locale `isdigit`, `isxdigit`, `isalpha`, `isalnum`, `isspace`, `isupper`, `islower`, `isprint`, `iscntrl`, `ispunct`, `tolower`, `toupper`.
  - `<math.h>`: `fabs`/`fabsf`, `sqrt`/`sqrtf`, `floor`/`floorf`, `ceil`/`ceilf`, `round`/`roundf`, `trunc`/`truncf`, `sin`/`sinf`, `cos`/`cosf`, `tan`/`tanf`, `exp`/`expf`, `log`/`logf`, `log2`/`log2f`, `log10`/`log10f`, `pow`/`powf`, `fmin`/`fminf`, `fmax`/`fmaxf`, `isnan`, `isinf`, `isfinite`.
  - `<stdlib.h>`: `abs`, `llabs`, `malloc`, `calloc`, `realloc`, `free`, `exit`, `atoi`, `strtol` family with an end pointer, `qsort` and `bsearch` with a comparison function named in the call (equal elements keep their order, which C leaves open). `strtol`/`strtoul` stop the program where the result depends on the size of `long`.
  - `<errno.h>`: reading and setting `errno`; `strtoll`/`strtoull` set `ERANGE`. Reading it after a math function is refused, because C libraries differ there.
  - `<float.h>`, `<inttypes.h>` (`PRId64` and the like), `<strings.h>` (`strcasecmp`, `strncasecmp`), `<time.h>` (`time(NULL)`, `clock`).
  - `<fcntl.h>`, `<locale.h>`, `<signal.h>`, `<stdarg.h>`, `<unistd.h>`, `<sys/stat.h>`, `<sys/time.h>`, `<sys/types.h>` can be included, but using a function from them, `FILE *` or `va_list` is refused by name.
  - `<stdio.h>`: `printf`, `fprintf`, `puts`, `fputs`, `putchar`, `fputc` (to `stdout` and `stderr`), `sprintf`, `snprintf`, with every flag, width, precision and `*` for `d i u o x X c s f e g`.

## Opt-In C-ABI Strangler Bridge (`--c-abi`)

The core migrated crate (`src/lib.rs`) always enforces `#![forbid(unsafe_code)]`. When `--c-abi` is passed for a library crate, `umig c-rust` additionally generates:
- `ffi/Cargo.toml` and `ffi/src/lib.rs`: a separate `staticlib` boundary crate that wraps every public function as `#[no_mangle] pub extern "C" fn ...`, checks non-null pointers and non-negative `(ptr, len)` pairs, and delegates to the safe `migrated` crate. Structs crossing the boundary are marshaled through `#[repr(C)]` wrapper structs.
- `include/migrated.h`: a C/C++-compatible header declaring the exported symbols so unmigrated C code can link incrementally against the Rust static library.

## Refusals & Known Limits

- Bare `long` / `unsigned long` and `long double` are refused because their width is platform-dependent (LP64 vs LLP64).
- Multi-level pointers beyond a cursor parameter (`node **link`, `*out = malloc(..)`), a `void*` with two types or to another `void*`, `FILE *`, unions, variadic functions, `volatile`/`_Atomic`, backward `goto`, and arbitrary incompatible pointer casts (other than `char*` ↔ `unsigned char*`) are refused by name. `--memory flat` accepts most of them.
- A block with two owners is refused: copying a struct that owns one, or keeping a pointer into a block that is replaced.
- `--c-abi` refuses public functions that use file-scope state, linked structs, ownership transfer or function pointers.
- Memory is never handed back to linked structs' slots, so a program that allocates and frees nodes forever grows.
- Pointer reassignment across unrelated buffer origins is refused.
- Verification status in `report.json` (schema `c-rust-v1`) is honest: `generated`, `compiled`, or `tested-only` when differentially matched against the C original (`proof: false`).

## Measured Results

Windows 11, `rustc 1.97.1` (`x86_64-pc-windows-msvc`), `gcc 12.1.0` (MSYS2):

- Ten new C programs (`benchmarks/c_rust_new`), written before the translator was widened: **0 of 10** matched on the first run, **10 of 10** match gcc now. The four in `benchmarks/unseen` went from 1 to 4.
- Fourteen further programs written afterwards to break it (`tests/fixtures/c_rust`) match, among them 500 random `printf` formats.
- Real repositories, 36 library and tool files from 9 C projects (2026-12-27). With `--memory typed` **5 compile**. With `--memory flat` **25 compile**; the other 11 need SIMD, zlib, sockets, threads, curl or `drand48`.
- Of those 25, the output was compared with gcc's for **23**, by the project's own tests where it has some and otherwise by a small driver, and is the same for 21: smaz, map, vec, inih, genann (460,000 checks), 3 files of yyjson (JSON Patch, pointers, 300 random doubles), 10 of klib and 3 of fastbase64. The header-only optparse matches with its own test too. The other two are tinyexpr and its test program: 1 of 10,125 checks differs, because mingw's `pow` is a digit off there and Rust's is not. The two command line tools `repl.c` and `jsoninfo.c` were only compiled.
- A loop over 2 million numbers takes 0.17 s with `gcc -O2`, 0.15 s with `typed` and 0.23 s with `flat`.
- `test_c_rust.py`: covers Base64 encode/decode, CRC32, struct/enum INI scanner, floating-point stats kernel with `<math.h>` and `malloc`/`calloc`/`free`, recursive quicksort + binary search on `int*` slices, C-ABI strangler linking, seeded differential batches, braced string array initializers, read-only `Copy` field slice snapshots, and negative refusal gates.
- **Phase 3 upstream library verification (`#![forbid(unsafe_code)]`, Ed25519 `source_kind: "upstream-repo"` certificates verified):**
  - `antirez/smaz`: **93 / 93** pinned vectors matched (`tested-only`, 3 functions) + `--c-abi` strangler crate (`ffi/src/lib.rs`, `include/migrated.h`).
  - `b-con/crypto-algorithms`: **5 / 5** matched (`tested-only`) — `sha256` (6 funcs), `md5` (6 funcs), `sha1` (6 funcs), and `rot-13` (3 funcs) against their **unmodified upstream `*_test.c` drivers**; `arcfour` (3 funcs) against a KAT driver (upstream `arcfour_test.c` omits `#include <string.h>`).
  - Honest fail-closed refusals on external C libraries (without weakening `#![forbid(unsafe_code)]`):
    - `md2.c`: `md2.c:101:2: two arguments point into the same value and one of them is written`
    - `cJSON` (1.7.18): multi-type `void*` (`char *` and `struct cJSON *`)
    - `xxHash` (0.8.2): `unsupported system header <stdalign.h>`
    - `parson`: multi-type `void*`
    - `tiny-AES-c`: `aes.c:244:9: pointer has no known buffer origin`
    - `tiny-regex-c`: `re.h:46:25: unknown struct regex_t`
    - `inih` (r58): multi-type `void*` (`struct __um_file *` and `struct ini_parse_string_ctx *`)
