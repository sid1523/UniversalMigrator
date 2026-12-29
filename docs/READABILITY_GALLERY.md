# Readability Gallery — Phase 2 Before vs After (Ticket 2.7)

Generated deterministically by `ci/readability_score.py --compare-baseline validation/readability_baseline.json` across 10 fixed benchmark programs (see [READABILITY_BASELINE.md](READABILITY_BASELINE.md) for the pre-Phase-2 Day-8 table).

> **Honest rollup:** Across all 10 fixed programs, runtime/JDK LOC dropped **`130,672 → 23,167` (`-82.3%`)**, total LOC dropped **`132,914 → 25,322` (`-80.9%`)**, unused imports dropped **`344 → 2` (`-99.4%`)**, and redundant parens dropped **`90 → 29` (`-67.8%`)**. On targeted routes, `java-python` helper calls dropped **`40 → 20` (`-50.0%`)** and `c-rust` casts dropped **`43 → 21` (`-51.2%`)**. Overall helper calls (`-3.0%`) and casts (`-6.7%`) remain dominated by `rust-c/siphash` (`491` helpers, `271` casts) and `csharp-java/StateMachine` (`11` helpers, `14` parens, `2` unused imports), which were not modified in Phase 2.

| Benchmark | Route | Source | Status | Helper Calls | Casts | Redundant Parens | Unused Imports | User LOC | Runtime/JDK LOC | Total LOC |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `java-csharp/IntervalMerger` | `java-csharp` | `benchmarks/regression_holdout_v1/java/IntervalMerger.java` | ok | 8 | 11 | 0 | 0 | 178 | 10205 | 10383 |
| `java-csharp/LruCache` | `java-csharp` | `benchmarks/regression_holdout_v1/java/LruCache.java` | ok | 6 | 5 | 0 | 0 | 203 | 9556 | 9759 |
| `java-python/IntervalMerger` | `java-python` | `benchmarks/regression_holdout_v1/java/IntervalMerger.java` | ok | 14 | 0 | 0 | 0 | 60 | 889 | 949 |
| `java-python/LruCache` | `java-python` | `benchmarks/regression_holdout_v1/java/LruCache.java` | ok | 6 | 0 | 0 | 0 | 84 | 666 | 750 |
| `ts-python/roman_numerals` | `ts-python` | `benchmarks/regression_holdout_v1/typescript/roman_numerals.ts` | ok | 37 | 0 | 0 | 0 | 45 | 473 | 518 |
| `ts-python/event_scheduler` | `ts-python` | `benchmarks/regression_holdout_v1/typescript/event_scheduler.ts` | ok | 63 | 0 | 0 | 0 | 59 | 441 | 500 |
| `c-rust/crc32_fnv` | `c-rust` | `benchmarks/regression_holdout_v1/c/crc32_fnv.c` | ok | 0 | 14 | 0 | 0 | 64 | 0 | 64 |
| `c-rust/ring_buffer` | `c-rust` | `benchmarks/regression_holdout_v1/c/ring_buffer.c` | ok | 0 | 7 | 0 | 0 | 88 | 0 | 88 |
| `rust-c/siphash` | `rust-c` | `benchmarks/regression_holdout_v1/rust/siphash.rs` | ok | 491 | 271 | 15 | 0 | 1252 | 0 | 1252 |
| `csharp-java/StateMachine` | `csharp-java` | `benchmarks/regression_holdout_v1/csharp/StateMachine.cs` | ok | 11 | 0 | 14 | 2 | 122 | 937 | 1059 |
| **TOTAL** | all | 10/10 ok | - | **636** | **308** | **29** | **2** | **2155** | **23167** | **25322** |

## Delta vs Baseline

| Benchmark | Helper Δ | Casts Δ | Parens Δ | Unused Imp Δ | User LOC Δ | Runtime LOC Δ | Total LOC Δ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `java-csharp/IntervalMerger` | +0 | +0 | +0 | +0 | -8 | -51292 | -51300 |
| `java-csharp/LruCache` | +0 | +0 | +0 | +0 | -8 | -51888 | -51896 |
| `java-python/IntervalMerger` | -13 | +0 | -20 | -109 | -22 | -1278 | -1300 |
| `java-python/LruCache` | -7 | +0 | -8 | -112 | -22 | -1501 | -1523 |
| `ts-python/roman_numerals` | +0 | +0 | -13 | -60 | -13 | -757 | -770 |
| `ts-python/event_scheduler` | +0 | +0 | -13 | -61 | -14 | -789 | -803 |
| `c-rust/crc32_fnv` | +0 | -12 | -3 | +0 | +0 | +0 | +0 |
| `c-rust/ring_buffer` | +0 | -10 | -4 | +0 | +0 | +0 | +0 |
| `rust-c/siphash` | +0 | +0 | +0 | +0 | +0 | +0 | +0 |
| `csharp-java/StateMachine` | +0 | +0 | +0 | +0 | +0 | +0 | +0 |
| **TOTAL Δ** | **-20** | **-22** | **-61** | **-342** | **-87** | **-107505** | **-107592** |

## Measurement Notes

- `helper_calls`, `casts`, `redundant_parens`, and `unused_imports` are counted strictly on **user code** (runtime/JDK files excluded from noise counts).
- `unused_imports` uses Python's `ast` module for `.py` outputs, whole-word checks for Java `.java` and Rust `.rs` explicit imports, and alias checks for C# `using Alias = ...;`.
- `c-rust` splits the embedded `pub mod c_rt { ... }` block out of `src/main.rs` / `src/lib.rs` into `runtime_loc`.
