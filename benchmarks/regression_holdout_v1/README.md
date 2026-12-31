# Regression Holdout v1

> **No longer blind.** Its programs have been read and the routes fixed against them, so since v0.18 this is a regression suite. A good score here says nothing about unseen code. The rules below still apply: no special cases for these files.

> **STRICT GOVERNANCE RULE:**
> **DO NOT tune compiler, frontend, emitter, or runtime code to individual holdout files.**
> Always record **cold first-pass metrics** in `BASELINE.md` before attempting any general compiler fix.

## Purpose

Earlier benchmark suites (`benchmarks/unseen/`, `benchmarks/routes/`) became development targets over time and no longer measure true out-of-distribution generalization. This holdout suite exists solely to produce an honest, uncontaminated signal across all **8 frozen languages** and all **10 compiler-backed routes**.

## Governance Rules

1. **No overfitting:** Never add pattern matches, special cases, or helper shims keyed to a holdout program's name, structure, or sample inputs.
2. **No weakening:** Never simplify, rewrite, or delete a holdout program to make a route pass. If a program exposes a bug, keep it untouched and fix the underlying general compiler semantics on the relevant route track.
3. **Cold baseline first:** Whenever a new benchmark is added, run `python benchmarks/regression_holdout_v1/runner.py` and record the cold first-pass scorecard before modifying any translator code.
4. **Silent mismatch is P0:** A `clean_refusal` (fail-closed rejection) or `trap` (exit 70) is vastly safer than a `silent_mismatch` (wrong output with exit 0). Never hide or downgrade a `silent_mismatch`.
5. **Reproducible toolchains:** Every scorecard records the host toolchain availability and exact route invocation.

## Outcome Taxonomy

| Outcome | Meaning |
| --- | --- |
| `matched` | Source and target compiled, ran, and agreed on exit code and stdout (or both trapped on a trap case). |
| `clean_refusal` | Route cleanly refused the input at compile time (fail-closed). |
| `trap` | Source succeeded, target exited with `TRAP_EXIT_CODE` (`70`). |
| `build_error` | Target code was emitted, but failed to compile / pass syntax check. |
| `silent_mismatch` | **P0 bug:** Target ran without trapping and produced different stdout or exit code from source. |
| `migrator_crash` | Unexpected uncaught exception inside route code (not a clean refusal). |
| `timeout` | Compilation or execution exceeded the configured timeout. |
| `source_error` | Holdout source itself failed to compile/run on the host toolchain (harness defect). |

## Program Inventory (20 Idiomatic Programs, 8 Languages, 10 Routes)

| # | File | Source | Routes Tested | Features Exercised |
| ---: | --- | --- | --- | --- |
| 1 | `c/rle_codec.c` | C | `c-rust`, `c-python` | Pointer walking, byte escaping, structs, out-params |
| 2 | `c/ring_buffer.c` | C | `c-rust`, `c-python` | Fixed circular buffer, modular indexing, wraparound, stats |
| 3 | `c/crc32_fnv.c` | C | `c-rust`, `c-python` | IEEE CRC-32 table, FNV-1a 64-bit, unsigned wraparound |
| 4 | `cpp/ini_parser.cpp` | C++ | `cpp-csharp` | `std::map`, `std::string` trimming, sections, comments |
| 5 | `cpp/dijkstra.cpp` | C++ | `cpp-csharp` | Adjacency list, `std::priority_queue`, path relaxation |
| 6 | `java/CsvQuoteParser.java` | Java | `java-python` | RFC-4180 quotes, `""` escaping, `ArrayList`, state machine |
| 7 | `java/IntervalMerger.java` | Java | `java-python` | Sorting with comparator, merging overlaps, gap queries |
| 8 | `java/LruCache.java` | Java | `java-python` | `HashMap` + doubly-linked list, eviction, hit/miss stats |
| 9 | `csharp/CliFlagParser.cs` | C# | `csharp-java` | `--key=val`, `-abc` clusters, `--`, positional args |
| 10 | `csharp/DateArithmetic.cs` | C# | `csharp-java` | Leap years, day-of-year, Zeller/Sakamoto weekday, diffs |
| 11 | `csharp/StateMachine.cs` | C# | `csharp-java` | Expression lexer + precedence evaluator, enums, classes |
| 12 | `rust/json_tokenizer.rs` | Rust | `rust-c`, `rust-cpp`, `rust-java` | Enums with payloads, string escapes, numbers, lexer |
| 13 | `rust/siphash.rs` | Rust | `rust-c`, `rust-cpp`, `rust-java` | SipHash-2-4, `wrapping_add`, `rotate_left`, byte loads |
| 14 | `rust/huffman.rs` | Rust | `rust-c`, `rust-cpp`, `rust-java` | Frequency table, greedy tree build, code lengths, bit count |
| 15 | `python/bfs_maze.py` | Python | `py-migrate` (7 targets) | `collections.deque`, sets, tuples, grid BFS + path |
| 16 | `python/semver_matcher.py` | Python | `py-migrate` (7 targets) | Dataclasses, prerelease comparison, `^`/`~`/`>=` ranges |
| 17 | `python/base64_codec.py` | Python | `py-migrate` (7 targets) | Bit packing, RFC 4648 padding, strict decode validation |
| 18 | `typescript/event_scheduler.ts` | TypeScript | `ts-python` | Interfaces, generic-free heap/queue, recurring timers, cancel |
| 19 | `typescript/roman_numerals.ts` | TypeScript | `ts-python` | Canonical roundtrip, subtractive pairs, strict validation |
| 20 | `javascript/template_engine.mjs` | JavaScript | `ts-python` | Dot-path lookup, `{{#each}}`, `{{#if}}`, HTML escaping |

## Running

```powershell
python benchmarks/regression_holdout_v1/runner.py
python benchmarks/regression_holdout_v1/runner.py --json-out benchmarks/regression_holdout_v1/baseline_scorecard.json --md-out benchmarks/regression_holdout_v1/BASELINE.md
```
