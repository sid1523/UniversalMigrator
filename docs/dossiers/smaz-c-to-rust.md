# Migration Dossier: `antirez/smaz` (Small C Library → Rust)

> **Inspection scope:** The upstream `antirez/smaz` source checkout (`benchmark-cache/`) is **not present** inside `<repo>`, and no downloads were performed. All facts below come strictly from readable files in `<repo>` (notably `benchmarks/real_codebases/native_cases/smaz_api.c`, `benchmarks/real_codebases/c_medium.py`, `benchmarks/real_codebases/c-medium.json`, `benchmarks/real_codebases/C_MEDIUM.md`, `validation/corpus-64.csv`, and `validation/v016-entries.json`). Anything requiring the upstream checkout is explicitly marked **`not inspected`**.

*(Note: `rxi/map` also has a readable API driver at `benchmarks/real_codebases/native_cases/map_api.c`; `antirez/smaz` was chosen here because its `smaz.c` already passed the v0.16 UIR entry syntax check with 4 counted declarations, and its API in `smaz_api.c` operates on caller-provided byte buffers rather than generic `void *` hash-table macros.)*

## Identification

- **Repository:** `antirez/smaz` (from `benchmarks/real_codebases/c-medium.json`)
- **Pinned commit:** `2f625846a775501fb69456567409a8b12f10ea25` (`c-medium.json`, `validation/corpus-64.csv`, `validation/v016-entries.json`)
- **Pinned archive SHA-256:** `40a37fdd1e24380f262efadbf9ecf2735fe6dd44f6f87682e7f4be9b9ea43104` (`c-medium.json`)
- **Selected benchmark entry:** `smaz.c` (`c-medium.json`)
- **Entry file SHA-256 (`validation/v016-entries.json`):** `bf293e4c530338069c451e76339560514ec8cd0ae3dca72aa0d9ffc5d26529f2`
- **Target route:** C → Rust (`umig universal ... --to rust` / native `umig` C-to-safe-Rust ownership pipeline per `docs/ROADMAP.md` line 59)

## Size

- **Files counted by UIR scan:** `3` C files in `validation/corpus-64.csv` (3 valid, 2 with counted code; `smaz.c` alone yielded `4` counted declarations in `validation/v016-entries.json`).
- **Lines of code / byte size of `smaz.c`, `smaz.h`, and tests:** **not inspected**.

## Licence

- **Upstream licence text / header notice:** **not inspected** (upstream archive not present in `<repo>`). Verify directly from the target checkout before redistributing any translated output.

## Language Features & API Surface (Verified vs Not Inspected)

Verified from `benchmarks/real_codebases/native_cases/smaz_api.c`, `c_medium.py` lines 337–392, `C_MEDIUM.md` line 18, and `validation/corpus-64.csv`:
- **Public API signatures observed in `smaz_api.c`:**
  - `int smaz_compress(char *in, int inlen, char *out, int outlen);` (note: called with `char *` and `int` lengths; when `outlen` is too small, returns a value `> outlen` per `smaz_api.c` line 30!)
  - `int smaz_decompress(char *in, int inlen, char *out, int outlen);` (returns decoded byte count, compared against input length in `smaz_api.c` lines 12–13; `c_medium.py` line 383 checks `decoded_len < 0` as error/overflow indicator!)
- **Signed `char` vs raw bytes (`0..255`):** `smaz_api.c` lines 21–24 fill `char binary[256]` via `(char)(unsigned char)i`, and `c_medium.py` line 385 casts `(unsigned char)decoded[i]`. Exact signed/unsigned byte conversion is essential.
- **Caller-supplied output buffers:** Fixed-size caller buffers (`compressed[2048]`, `restored[512]`, `small[1]`), returning length or overflow signal (`> outlen` / `< 0`) — no heap allocation observed in the API contract itself (whether `smaz.c` allocates internally is **not inspected**).
- **Compression dictionary & literal opcodes (`c_medium.py` lines 338–375, `C_MEDIUM.md` line 18):**
  - Static byte-string lookup table (first 8 entries exercised in `c_medium.py`: `' '`, `'the'`, `'e'`, `'t'`, `'a'`, `'of'`, `'o'`, `'and'`).
  - Two verbatim literal escape codes: `254` (1-byte literal) and `255` (run length `count = next_byte + 1`).
- **Preprocessor directive:** `smaz.c:1` has `#include <string.h>` (which blocked legacy portable discovery in `validation/corpus-64.csv`).
- **Internal pointer arithmetic, static tables, hash chains, and remaining implementation details of `smaz.c`:** **not inspected**.

## Library Calls Used (Verified vs Not Inspected)

Verified from readable repo files:
- **`<string.h>`** is included at `smaz.c:1` (`validation/corpus-64.csv`), and `smaz_api.c` uses `<assert.h>`, `<stdio.h>`, `<string.h>` (`memcmp`, `strlen`), while `c_medium.py`'s reference wrapper uses `memcpy`.
- **Exact standard-library functions called inside `smaz.c` itself (e.g., `memcpy`, `memcmp`, `strlen`, `memset`, or none):** **not inspected**.

## Test Setup

- **Upstream Makefile / test binary:** **not inspected**.
- **Readable local tests in `<repo>`:**
  - `benchmarks/real_codebases/native_cases/smaz_api.c`: round-trips empty string `""`, ASCII sentence `"the quick brown fox jumps over the lazy dog"`, 1-byte and 256-byte binary buffers (`0x00..0xFF`), and checks the buffer-too-small return condition (`smaz_compress(..., small, 1) > 1`).
  - `benchmarks/real_codebases/c_medium.py` lines 337–392: checks `smaz_decompress` on `19` short byte sequences covering `""`, codes `0..7`, multi-code sequences, `0xFE` single-byte literals, `0xFF` multi-byte literals, and mixed sequences. Matched across all 5 targets in the adapted legacy-scalar benchmark (`C_MEDIUM.md` line 28).
- **Note on `umig` Rust check:** `docs/UNIVERSAL.md` line 191 verifies Rust output with `rustc --edition=2021` metadata emission (`--check`).

## Likely Blockers (C → Rust)

1. **Raw pointer / slice semantics and aliasing:** C `char *in, char *out` permits arbitrary pointer arithmetic, overlapping buffers, and null pointers; safe Rust requires `&[u8]` and `&mut [u8]` (which forbid aliasing) and checked indexing. `docs/ROADMAP.md` line 59 notes **C → safe Rust** is last on the active roadmap, and `docs/UNIVERSAL.md` line 85 notes Rust refuses mutable-alias patterns requiring two names for one mutating value.
2. **Signed `char` vs Rust `u8` / `i8`:** C `char` signedness is platform-defined (signed on Windows/x86-64 GCC), while `smaz` deals with byte values `0..255`. Casting `i8` directly to `usize` or `i32` without `& 0xFF` / `u8` conversion sign-extends `>= 0x80` and corrupts opcodes `254`/`255` or array indices!
3. **Buffer bounds and overflow checks:** Caller-supplied `outlen` may be smaller than needed (`smaz_api.c` line 30) or `in` may contain truncated `0xFE`/`0xFF` sequences (`smaz_decompress` must check remaining bytes before reading without panicking if C returns an error code). Integer arithmetic around `inlen`/`outlen` must match C's signed `int` checks (avoiding Rust debug-mode panic vs C wrapping).
4. **Preprocessor & `<string.h>`:** `smaz.c:1` includes `<string.h>` (which blocked legacy portable discovery in `validation/corpus-64.csv`). `umig universal` has a bounded preprocessor with no system SDK (`docs/UNIVERSAL.md` line 73), and `adapter_catalogs/library_rules.json` marks `memcpy`/`memmove` as `review` (requiring valid ranges, non-overlap, alignment, and object model).
5. **What `v0.16` already passed vs did not test:** `validation/v016-entries.json` shows `smaz.c` passed the independent **Python** syntax check with `counted: 4` (not a C → Rust behavioral check!). Whether `smaz.c` passes `umig universal --to rust --check` or executes equivalently is **not inspected**.

## Suggested Migration Order

*(Order derived from readable repo artifacts; re-check after inspecting `smaz.c` and `smaz.h`.)*

1. **Inspect upstream checkout first:** Read `smaz.h`, `smaz.c`, any test file, and licence text; confirm exact internal `<string.h>` calls, pointer arithmetic, static lookup tables, and whether `smaz_compress`/`smaz_decompress` handle `inlen <= 0`, `outlen <= 0`, or truncated compressed input.
2. **Preserve byte-level semantics first:** Translate `smaz.h` constants/tables and `smaz_decompress` first (smaller, already probed in `c_medium.py`), using explicit `u8` byte slices (`&[u8]`, `&mut [u8]`) rather than signed `i8` or UTF-8 `str`.
3. **Add `smaz_compress`:** Verify hash/table indexing, unsigned shifts, and the `outlen`-exceeded return contract (`> outlen`, matching `smaz_api.c` line 30).
4. **Decide C-ABI vs safe-Rust API boundary:** Keep an explicit safe slice API (`&[u8]`, `&mut [u8]`) and, if C callers need linking, a thin `extern "C"` wrapper that checks null pointers and lengths before forming slices.
5. **Differential test gate:** Build the original C library with `gcc` and run both `smaz_api.c` scenarios (empty, ASCII, 1-byte and 256-byte binary, `small[1]` overflow) and `c_medium.py`'s 19 decompression vectors — plus truncated/malformed `0xFE`/`0xFF` inputs and `outlen == 0` — comparing C and Rust byte-for-byte.
