# Blind Holdout Cold Baseline Scorecard

> Cold first-pass metrics recorded **before** any compiler fix. Do NOT tune route code to individual holdout files.

- **Timestamp (UTC):** 2026-12-28T14:53:14.162288+00:00
- **Schema:** `umig-holdout-scorecard-v1`
- **Holdout Programs:** 20
- **Total (program, route, target) Runs:** 47
- **Elapsed:** 74.407s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

## Aggregate Outcomes

| Metric | Count | Share |
| --- | ---: | ---: |
| `matched` | 9 | 19.1% of all (45.0% of accepted) |
| `clean_refusal` | 27 | 57.4% |
| `trap` (exit 70) | 3 | 6.4% |
| `build_error` | 5 | 10.6% |
| **`silent_mismatch` (P0)** | **2** | 4.3% |
| `migrator_crash` | 1 | 2.1% |
| `timeout` | 0 | 0.0% |
| `source_error` | 0 | 0.0% |

## Per-Route Breakdown

| Route | matched | clean_refusal | trap | build_error | silent_mismatch | migrator_crash | timeout | source_error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `c-python` | 0 | 2 | 0 | 0 | 1 | 0 | 0 | 0 |
| `c-rust` | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `cpp-csharp` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `csharp-java` | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `java-python` | 1 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| `py-migrate` | 0 | 21 | 0 | 0 | 0 | 0 | 0 | 0 |
| `rust-c` | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 0 |
| `rust-cpp` | 0 | 0 | 0 | 2 | 1 | 0 | 0 | 0 |
| `rust-java` | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| `ts-python` | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 |

## Detailed Results

| Program | Route | Target | Outcome | Time (s) | Notes |
| --- | --- | --- | --- | ---: | --- |
| `c/crc32_fnv.c` | `c-rust` | `rust` | `matched` | 1.92 |  |
| `c/crc32_fnv.c` | `c-python` | `python` | `clean_refusal` | 1.15 | crc32_fnv.c:24: source uses constructs this engine does not model: main: unknown name sizeof binary |
| `c/ring_buffer.c` | `c-rust` | `rust` | `matched` | 2.10 |  |
| `c/ring_buffer.c` | `c-python` | `python` | `silent_mismatch` | 1.29 | rc 0->1 stdout expected='count=8 overwrites=3\n40 50 60 70 80 90 100 110 \nsum=600 empty_pop=0\nnext=-42 remain=1\n' actual='' stderr='Index |
| `c/rle_codec.c` | `c-rust` | `rust` | `matched` | 2.03 |  |
| `c/rle_codec.c` | `c-python` | `python` | `clean_refusal` | 0.98 | rle_codec.c:53: source uses constructs this engine does not model: main: unknown name sizeof sample; main: unknown name sizeof enc; main: un |
| `cpp/dijkstra.cpp` | `cpp-csharp` | `csharp` | `matched` | 4.00 |  |
| `cpp/ini_parser.cpp` | `cpp-csharp` | `csharp` | `matched` | 3.82 |  |
| `csharp/CliFlagParser.cs` | `csharp-java` | `java` | `matched` | 5.38 |  |
| `csharp/DateArithmetic.cs` | `csharp-java` | `java` | `trap` | 6.08 | target trapped with exit 70: TRAP: unmapped .NET BCL member: int#ToString(1)  |
| `csharp/StateMachine.cs` | `csharp-java` | `java` | `matched` | 5.26 |  |
| `java/CsvQuoteParser.java` | `java-python` | `python` | `trap` | 2.99 | target trapped with exit 70: TRAP: unmapped Java runtime member: java.lang.AbstractStringBuilder#setLength(1)  |
| `java/IntervalMerger.java` | `java-python` | `python` | `trap` | 3.21 | target trapped with exit 70: TRAP: unmapped Java runtime member: java.util.Comparator#thenComparingInt(1)  |
| `java/LruCache.java` | `java-python` | `python` | `matched` | 3.08 |  |
| `javascript/template_engine.mjs` | `ts-python` | `python` | `clean_refusal` | 2.14 | ts-python rejected:   template_engine.mjs:20: multi-statement inline arrow/function expression not yet supported   template_engine.mjs:28: m |
| `python/base64_codec.py` | `py-migrate` | `c` | `clean_refusal` | 0.19 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `cpp` | `clean_refusal` | 0.18 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `java` | `clean_refusal` | 0.21 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `rust` | `clean_refusal` | 0.24 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `csharp` | `clean_refusal` | 0.21 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `javascript` | `clean_refusal` | 0.21 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/base64_codec.py` | `py-migrate` | `typescript` | `clean_refusal` | 0.24 | base64_codec:44:18: unsupported Python Call encoding other than UTF-8 and strict |
| `python/bfs_maze.py` | `py-migrate` | `c` | `clean_refusal` | 0.35 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/bfs_maze.py` | `py-migrate` | `cpp` | `clean_refusal` | 0.26 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/bfs_maze.py` | `py-migrate` | `java` | `clean_refusal` | 0.20 | source uses constructs this engine does not model: solve_maze: unresolved function deque; solve_maze: indexing a value whose type is not kno |
| `python/bfs_maze.py` | `py-migrate` | `rust` | `clean_refusal` | 0.20 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/bfs_maze.py` | `py-migrate` | `csharp` | `clean_refusal` | 0.23 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/bfs_maze.py` | `py-migrate` | `javascript` | `clean_refusal` | 0.22 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/bfs_maze.py` | `py-migrate` | `typescript` | `clean_refusal` | 0.20 | source uses constructs this engine does not model: solve_maze: unresolved function deque |
| `python/semver_matcher.py` | `py-migrate` | `c` | `clean_refusal` | 0.33 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `python/semver_matcher.py` | `py-migrate` | `cpp` | `clean_refusal` | 0.38 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `python/semver_matcher.py` | `py-migrate` | `java` | `clean_refusal` | 0.31 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip; compare_p |
| `python/semver_matcher.py` | `py-migrate` | `rust` | `clean_refusal` | 0.34 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `python/semver_matcher.py` | `py-migrate` | `csharp` | `clean_refusal` | 0.37 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `python/semver_matcher.py` | `py-migrate` | `javascript` | `clean_refusal` | 0.36 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `python/semver_matcher.py` | `py-migrate` | `typescript` | `clean_refusal` | 0.32 | source uses constructs this engine does not model: parse_version: unresolved function tuple; compare_pre: unresolved function zip |
| `rust/huffman.rs` | `rust-c` | `c` | `build_error` | 1.18 | src/migrated.c: In function 'compute_depths': src/migrated.c:4:15: error: invalid initializer     4 \|     HNode n = UmigVecI64_get(nodes, ( |
| `rust/huffman.rs` | `rust-cpp` | `cpp` | `build_error` | 2.67 | src/migrated.cpp: In function 'uint64_t huffman_bits(std::vector<unsigned char>)': src/migrated.cpp:20:83: error: 'b' was not declared in th |
| `rust/huffman.rs` | `rust-java` | `java` | `clean_refusal` | 1.16 | C:\Users\sidda\AppData\Local\Temp\umig-oracle-rust-java-foxuf3_r\huffman.rs:41: source uses constructs this engine does not model: huffman_b |
| `rust/json_tokenizer.rs` | `rust-c` | `c` | `build_error` | 1.48 | src/migrated.c: In function 'tokenize': src/migrated.c:8:27: error: request for member 'len' in something not a structure or union     8 \|  |
| `rust/json_tokenizer.rs` | `rust-cpp` | `cpp` | `build_error` | 3.07 | src/migrated.cpp: In function 'umig_rs::Result<std::vector<JsonTok>, std::__cxx11::basic_string<char> > tokenize(std::string)': src/migrated |
| `rust/json_tokenizer.rs` | `rust-java` | `java` | `clean_refusal` | 0.94 | C:\Users\sidda\AppData\Local\Temp\umig-oracle-rust-java-02o27rsi\json_tokenizer.rs:1: source uses constructs this engine does not model: the |
| `rust/siphash.rs` | `rust-c` | `c` | `build_error` | 1.06 | src/migrated.c: In function 'main': src/migrated.c:70:42: error: lvalue required as left operand of assignment    70 \|         (UmigVecU8_g |
| `rust/siphash.rs` | `rust-cpp` | `cpp` | `silent_mismatch` | 3.03 | rc 0->0 stdout expected='sip0=726fdb47dd0e0e31 sip15=a129ca6149be45e5\n' actual='sip0=1088776009278692853 sip15=1088776009278692853\n' |
| `rust/siphash.rs` | `rust-java` | `java` | `clean_refusal` | 0.92 | C:\Users\sidda\AppData\Local\Temp\umig-oracle-rust-java-ienippx1\siphash.rs:35: source uses constructs this engine does not model: siphash24 |
| `typescript/event_scheduler.ts` | `ts-python` | `python` | `migrator_crash` | 3.67 | SyntaxError: cannot use assignment expressions with function call (migrated.py, line 30) |
| `typescript/roman_numerals.ts` | `ts-python` | `python` | `matched` | 3.82 |  |

## Silent Mismatches (P0 — Action Required on Route Tracks)

### `c/ring_buffer.c` via `c-python` -> `python`

- **Detail:** `rc 0->1 stdout expected='count=8 overwrites=3\n40 50 60 70 80 90 100 110 \nsum=600 empty_pop=0\nnext=-42 remain=1\n' actual='' stderr='IndexError: list assignment index out of range'`
- **Expected (exit 0):** `'count=8 overwrites=3\n40 50 60 70 80 90 100 110 \nsum=600 empty_pop=0\nnext=-42 remain=1\n'`
- **Actual (exit 1):** `''`

### `rust/siphash.rs` via `rust-cpp` -> `cpp`

- **Detail:** `rc 0->0 stdout expected='sip0=726fdb47dd0e0e31 sip15=a129ca6149be45e5\n' actual='sip0=1088776009278692853 sip15=1088776009278692853\n'`
- **Expected (exit 0):** `'sip0=726fdb47dd0e0e31 sip15=a129ca6149be45e5\n'`
- **Actual (exit 0):** `'sip0=1088776009278692853 sip15=1088776009278692853\n'`


---

## Post-Fix Run (v0.17)

- **Timestamp (UTC):** 2026-12-28T16:15:34.800943+00:00
- **Command:** `python benchmarks/regression_holdout_v1/runner.py --fail-on-silent` (exit 0)
- **Holdout Programs:** 20 (47 runs)
- **Elapsed:** 82.785s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

### Before vs. After Aggregate Comparison

| Metric | Cold Baseline | Post-Fix (v0.17) | Delta |
| --- | ---: | ---: | ---: |
| `matched` | 9 (19.1% of all, 45.0% of accepted) | **18** (38.3% of all, **90.0%** of accepted) | **+9** |
| `clean_refusal` | 27 (57.4%) | 27 (57.4%) | 0 |
| `trap` (exit 70) | 3 (6.4%) | 2 (4.3%) | -1 |
| `build_error` | 5 (10.6%) | **0** (0.0%) | **-5** |
| **`silent_mismatch` (P0)** | **2** (4.3%) | **0** (0.0%) | **-2** |
| `migrator_crash` | 1 (2.1%) | **0** (0.0%) | **-1** |
| `timeout` | 0 (0.0%) | 0 (0.0%) | 0 |
| `source_error` | 0 (0.0%) | 0 (0.0%) | 0 |

### Per-Route Breakdown (v0.17)

| Route | matched | clean_refusal | trap | build_error | silent_mismatch | migrator_crash | timeout | source_error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `c-python` | 1 (+1) | 2 | 0 | 0 | 0 (-1) | 0 | 0 | 0 |
| `c-rust` | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `cpp-csharp` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `csharp-java` | 3 (+1) | 0 | 0 (-1) | 0 | 0 | 0 | 0 | 0 |
| `java-python` | 3 (+2) | 0 | 0 (-2) | 0 | 0 | 0 | 0 | 0 |
| `py-migrate` | 0 | 21 | 0 | 0 | 0 | 0 | 0 | 0 |
| `rust-c` | 1 (+1) | 0 | 2 (+2) | 0 (-3) | 0 | 0 | 0 | 0 |
| `rust-cpp` | 3 (+3) | 0 | 0 | 0 (-2) | 0 (-1) | 0 | 0 | 0 |
| `rust-java` | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| `ts-python` | 2 (+1) | 1 | 0 | 0 | 0 | 0 (-1) | 0 | 0 |

### Remaining Traps / Refusals

- `rust/huffman.rs` via `rust-c` -> `c`: clean exit-70 trap (`unmapped method .sort_by_key()`).
- `rust/json_tokenizer.rs` via `rust-c` -> `c`: clean exit-70 trap (`unmapped slice indexing`).
- `c-python`: `sizeof` expressions on arrays/types still cleanly refused.
- `ts-python`: multi-statement inline arrow/function expressions cleanly refused.
- `py-migrate` / `rust-java`: unmodeled Python/Rust stdlib calls cleanly refused.

---

## Cold 32-Program Expansion Scorecard (Pre-Fix for 12 New Unseen Programs)

- **Timestamp (UTC):** 2026-12-28T19:35:33.916109+00:00
- **Command:** `python benchmarks/regression_holdout_v1/runner.py --fail-on-silent --json-out build/holdout_32_scorecard.json --md-out build/holdout_32_scorecard.md` (exit 1 due to 1 new P0 `silent_mismatch`)
- **Holdout Programs:** 32 (original 20 + 12 newly salvaged unseen programs)
- **Total (program, route, target) Runs:** 68
- **Elapsed:** 105.835s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

### Aggregate Outcomes (All 32 Programs vs. 12 New Unseen Programs)

| Metric | All 32 Programs (68 runs) | 12 New Unseen Only (21 runs) |
| --- | ---: | ---: |
| `matched` | **30** (44.1% of all, 81.1% of accepted) | **12** (57.1% of all, 70.6% of accepted) |
| `clean_refusal` | 31 (45.6%) | 4 (19.0%) |
| `trap` (exit 70) | 4 (5.9%) | 2 (9.5%) |
| `build_error` | 1 (1.5%) | 1 (4.8%) |
| **`silent_mismatch` (P0)** | **1** (1.5%) | **1** (4.8%) |
| `migrator_crash` | 1 (1.5%) | 1 (4.8%) |
| `timeout` | 0 (0.0%) | 0 (0.0%) |
| `source_error` | 0 (0.0%) | 0 (0.0%) |

### Cold Per-Route Breakdown (All 32 Programs)

| Route | matched | clean_refusal | trap | build_error | silent_mismatch | migrator_crash | timeout | source_error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `c-python` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `c-rust` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `cpp-csharp` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `csharp-java` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `java-python` | 3 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `py-migrate` | 4 | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| `rust-c` | 1 | 0 | 2 | 1 | 0 | 0 | 0 | 0 |
| `rust-cpp` | 3 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| `rust-java` | 1 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| `ts-python` | 4 | 2 | 1 | 0 | 1 | 0 | 0 | 0 |

### Cold Results for the 12 Newly Salvaged Unseen Programs

| Program | Route | Target | Outcome | Notes |
| --- | --- | --- | --- | --- |
| `c/varint_codec.c` | `c-rust` | `rust` | `matched` |  |
| `c/varint_codec.c` | `c-python` | `python` | `matched` |  |
| `cpp/fenwick_tree.cpp` | `cpp-csharp` | `csharp` | `matched` |  |
| `cpp/rpn_calc.cpp` | `cpp-csharp` | `csharp` | `matched` |  |
| `csharp/GlobMatcher.cs` | `csharp-java` | `java` | `matched` |  |
| `java/TriePrefix.java` | `java-python` | `python` | `trap` | `java.util.Map$Entry#getKey(0)` (javac flatname uses `$`) |
| `javascript/lru_ttl.mjs` | `ts-python` | `python` | `silent_mismatch` | `AttributeError: 'JSArray' object has no attribute 'next'` (`Map.keys().next()`) |
| `javascript/markdown_table.mjs` | `ts-python` | `python` | `clean_refusal` | multi-statement inline arrow/function expression |
| `javascript/url_query_parser.mjs` | `ts-python` | `python` | `trap` | `process.argv` |
| `python/diff_lcs.py` | `py-migrate` | `java`/`csharp`/`javascript`/`typescript` | `matched` | 4/7 matched; `c`/`cpp`/`rust` cleanly refused (aliasing mutation) |
| `rust/bloom_filter.rs` | `rust-c` | `c` | `build_error` | `Self` return type in `impl` lowered as `int64_t` + early `return` in loop lowered as `0;` |
| `rust/bloom_filter.rs` | `rust-cpp` | `cpp` | `migrator_crash` | `IndexError` in `_emit_method` (stdlib `insert` checked before user method dispatch) |
| `rust/bloom_filter.rs` | `rust-java` | `java` | `matched` |  |
| `typescript/cron_parser.ts` | `ts-python` | `python` | `matched` |  |
| `typescript/union_find.ts` | `ts-python` | `python` | `matched` |  |

---

## Post-Fix 32-Program Scorecard

- **Timestamp (UTC):** 2026-12-28T19:43:35.367250+00:00
- **Command:** `python benchmarks/regression_holdout_v1/runner.py --fail-on-silent --json-out build/holdout_32_postfix.json --md-out build/holdout_32_postfix.md` (exit 0)
- **Holdout Programs:** 32 (68 runs)
- **Elapsed:** 108.338s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

### Before vs. After Aggregate Comparison (32 Programs)

| Metric | Cold 32-Program | Post-Fix 32-Program | Delta |
| --- | ---: | ---: | ---: |
| `matched` | 30 (44.1% of all, 81.1% of accepted) | **34** (50.0% of all, **91.9%** of accepted) | **+4** |
| `clean_refusal` | 31 (45.6%) | 31 (45.6%) | 0 |
| `trap` (exit 70) | 4 (5.9%) | 3 (4.4%) | -1 |
| `build_error` | 1 (1.5%) | **0** (0.0%) | **-1** |
| **`silent_mismatch` (P0)** | **1** (1.5%) | **0** (0.0%) | **-1** |
| `migrator_crash` | 1 (1.5%) | **0** (0.0%) | **-1** |
| `timeout` | 0 (0.0%) | 0 (0.0%) | 0 |
| `source_error` | 0 (0.0%) | 0 (0.0%) | 0 |

### Per-Route Breakdown (Post-Fix, 32 Programs)

| Route | matched | clean_refusal | trap | build_error | silent_mismatch | migrator_crash | timeout | source_error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `c-python` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `c-rust` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `cpp-csharp` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `csharp-java` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `java-python` | 4 (+1) | 0 | 0 (-1) | 0 | 0 | 0 | 0 | 0 |
| `py-migrate` | 4 | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| `rust-c` | 2 (+1) | 0 | 2 | 0 (-1) | 0 | 0 | 0 | 0 |
| `rust-cpp` | 4 (+1) | 0 | 0 | 0 | 0 | 0 (-1) | 0 | 0 |
| `rust-java` | 1 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| `ts-python` | 5 (+1) | 2 | 1 | 0 | 0 (-1) | 0 | 0 | 0 |

### General Fixes Applied Between Cold & Post-Fix 32-Program Runs

- `ts-python`: added `JSIterator(JSArray)` with `.next()` returning `{ value, done }` for `Map.keys()`/`values()`/`entries()` and `Set.values()`.
- `java-python`: matched `java.util.Map$Entry` alongside `java.util.Map.Entry`, and wrapped boxed `java.lang.Character` with `_chr(...)` in `StringBuilder.append`, `String +`, `String.valueOf`, `PrintStream.print/println`, and `String` coercions.
- `rust-c` / `rust-cpp`: substituted `Self` in `impl` method signatures, dispatched user-defined struct/enum methods before container helpers, and handled early `return`/`break`/`continue` in `emit_c.py`'s `_emit_block`.

---

## Phase 3 Re-Verification Scorecard (32 Programs)

- **Timestamp (UTC):** 2026-12-28T20:12:00.957158+00:00
- **Command:** `python benchmarks/regression_holdout_v1/runner.py --fail-on-silent --json-out build/holdout_32_phase3_final.json --md-out build/holdout_32_phase3_final.md` (exit 0)
- **Holdout Programs:** 32 (68 runs)
- **Elapsed:** 114.271s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

| Metric | Post-Fix 32-Program | Phase 3 Final | Delta |
| --- | ---: | ---: | ---: |
| `matched` | 34 (50.0% of all, 91.9% of accepted) | **36** (52.9% of all, **92.3%** of accepted) | **+2** |
| `clean_refusal` | 31 (45.6%) | **29** (42.6%) | **-2** |
| `trap` (exit 70) | 3 (4.4%) | 3 (4.4%) | 0 |
| `build_error` | 0 (0.0%) | **0** (0.0%) | 0 |
| **`silent_mismatch` (P0)** | **0** (0.0%) | **0** (0.0%) | 0 |
| `migrator_crash` | 0 (0.0%) | **0** (0.0%) | 0 |
| `timeout` | 0 (0.0%) | 0 (0.0%) | 0 |
| `source_error` | 0 (0.0%) | 0 (0.0%) | 0 |

Both `javascript/template_engine.mjs` and `javascript/markdown_table.mjs` moved from `clean_refusal` to `matched` on `ts-python` (now **7 matched, 1 clean `process.argv` exit-70 trap, 0 refusals**) after adding general hoisted multi-statement inline arrow/function expressions and polymorphic `js_slice`/`js_includes`/`js_index_of`/`js_at` dispatch for untyped JS. All other routes held steady with **0** `build_error`, **0** `silent_mismatch`, and **0** `migrator_crash`.
