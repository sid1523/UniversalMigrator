# Readability Baseline (Phase 2 — Ticket 2.1)

Generated deterministically by `ci/readability_score.py` across 10 fixed benchmark programs.

| Benchmark | Route | Source | Status | Helper Calls | Casts | Redundant Parens | Unused Imports | User LOC | Runtime/JDK LOC | Total LOC |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `java-csharp/IntervalMerger` | `java-csharp` | `benchmarks/regression_holdout_v1/java/IntervalMerger.java` | ok | 8 | 11 | 0 | 0 | 186 | 61497 | 61683 |
| `java-csharp/LruCache` | `java-csharp` | `benchmarks/regression_holdout_v1/java/LruCache.java` | ok | 6 | 5 | 0 | 0 | 211 | 61444 | 61655 |
| `java-python/IntervalMerger` | `java-python` | `benchmarks/regression_holdout_v1/java/IntervalMerger.java` | ok | 27 | 0 | 20 | 109 | 82 | 2167 | 2249 |
| `java-python/LruCache` | `java-python` | `benchmarks/regression_holdout_v1/java/LruCache.java` | ok | 13 | 0 | 8 | 112 | 106 | 2167 | 2273 |
| `ts-python/roman_numerals` | `ts-python` | `benchmarks/regression_holdout_v1/typescript/roman_numerals.ts` | ok | 37 | 0 | 13 | 60 | 58 | 1230 | 1288 |
| `ts-python/event_scheduler` | `ts-python` | `benchmarks/regression_holdout_v1/typescript/event_scheduler.ts` | ok | 63 | 0 | 13 | 61 | 73 | 1230 | 1303 |
| `c-rust/crc32_fnv` | `c-rust` | `benchmarks/regression_holdout_v1/c/crc32_fnv.c` | ok | 0 | 26 | 3 | 0 | 64 | 0 | 64 |
| `c-rust/ring_buffer` | `c-rust` | `benchmarks/regression_holdout_v1/c/ring_buffer.c` | ok | 0 | 17 | 4 | 0 | 88 | 0 | 88 |
| `rust-c/siphash` | `rust-c` | `benchmarks/regression_holdout_v1/rust/siphash.rs` | ok | 491 | 271 | 15 | 0 | 1252 | 0 | 1252 |
| `csharp-java/StateMachine` | `csharp-java` | `benchmarks/regression_holdout_v1/csharp/StateMachine.cs` | ok | 11 | 0 | 14 | 2 | 122 | 937 | 1059 |
| **TOTAL** | all | 10/10 ok | - | **656** | **330** | **90** | **344** | **2242** | **130672** | **132914** |

## Measurement Notes

- `helper_calls`, `casts`, `redundant_parens`, and `unused_imports` are counted strictly on **user code** (runtime/JDK files excluded from noise counts).
- `unused_imports` uses Python's `ast` module for `.py` outputs, whole-word checks for Java `.java` and Rust `.rs` explicit imports, and alias checks for C# `using Alias = ...;`.
- `c-rust` splits the embedded `pub mod c_rt { ... }` block out of `src/main.rs` / `src/lib.rs` into `runtime_loc`.
