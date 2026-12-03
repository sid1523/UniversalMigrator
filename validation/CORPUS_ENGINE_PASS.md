# Corpus engineering pass

The development corpus contains 64 pinned repositories. A second manifest pins six repositories selected before engine changes, one per source language. All 70 archives matched their recorded SHA-256. The benchmark extracted regular source files byte for byte and recorded any Windows symlink representations in its JSON reports. The workload file declares inputs and expected observations. The engine contains no repository-specific migrations.

## Bidirectional follow-up

The scalar differential suite passed all 150 comparisons across the 30 directed pairs and produced deterministic output in every comparison. The multi-file workspace suite passed all 30 directed pairs. It built each original with its own toolchain and compared its exit status and output against every other language. It exercised local imports, angle-header search, conditional preprocessing, negative values, zero, and the signed 64-bit upper bound.

The unchanged JUnit `Version` CLI passed all five Java-source directions over three invocations each. Discovery followed the selected Java entry in the pinned repository. The build still targets that CLI, while whole-repository JUnit discovery exposes further unsupported Java constructs. The corpus now builds and runs declared originals from all six source languages, including TinyExpr, fast_float, JUnit, `log`, and NodaTime. Original execution is recorded independently of migration success.

The Clang-backed C++ route translated, built and ran the unchanged TinyExpr example and library. Its output and exit status matched the original exactly. The same route matched the unchanged Parson test program and library in the holdout, with its declared `TESTS_MAIN` build definition. TinyExpr uses C compound literals accepted by the Clang compatibility route. GCC rejected those compound literals in the generated C++.

| Follow-up path | Frontend accepted | Generated | Built | Executed | Matched every declared case |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development whole-repository portable discovery | 2/64 | 10/320 | 10/320 | 10/320 | 10/320 |
| Development declared-entry portable discovery | 1/4 | 5/20 | 5/20 | 5/20 | 5/20 |
| Development C-to-C++ project port | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |
| Holdout whole-repository portable discovery | 0/6 | 0/30 | 0/30 | 0/30 | 0/30 |
| Holdout C-to-C++ project port | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |

All ten whole-repository portable output hashes matched the preceding pass. The final ranking still includes mixed-language project layout in 15 repositories, native preprocessing and header resolution in 14, and package or library imports in 14. The full suite passed with 59 skips out of 233 tests. All 11 targeted C++ port and grammar tests passed with the optional Clang frontend enabled.

Use `python test_migrator.py --report scalar-pairs.json` and `python benchmarks/real_codebases/workspace_matrix.py workspace-pairs.json`. Local evidence is in `six-language-scalar.json`, `six-language-workspaces.json`, `bidirectional-complete.json`, and `bidirectional-holdout-complete.json` under `benchmark-cache/corpus-feedback/`.

## Stage results

| Corpus and engine path | Frontend accepted | Generated | Built | Ran declared cases | Matched every declared case |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development, portable baseline | 2/64 | 10/320 | 10/320 | 10/320 | 10/320 |
| Development, portable final | 2/64 | 10/320 | 10/320 | 10/320 | 10/320 |
| Development, C/C++ with CPython | 4/14 Python repositories | 8/28 | 8/28 | 4/28 | 4/28 |
| Holdout, portable final | 0/6 | 0/30 | 0/30 | 0/30 | 0/30 |
| Holdout, C/C++ with CPython | 1/1 Python repositories | 2/2 | 2/2 | 2/2 | 2/2 |

Portable frontend counts refer to the source scope selected for discovery. The CPython path counts uniquely guarded script entries and links the generated executable against CPython. `base58` and `python-semver` contributed four embedded builds without declared execution workloads.

- The two existing portable successes matched 70 byte-exact comparisons and 40 comparisons with declared line-ending or launch-name normalization. The portable results stayed at 10 successful targets across two repositories.
- The new C and C++ builds of the unchanged `FizzBuzz` CLI matched 30 comparisons. Twenty-six were byte exact and four matched after comparing exception type and message with traceback frames removed. The workload covers zero, negative, and underscored values, argument aliases, repeated options, help, and invalid inputs. `basic-python-cli` contributed another 14 exact embedded comparisons, overlapping its existing portable coverage.
- The unseen `speedtest-cli` built in C and C++. Both outputs matched help, version, and unknown-option cases byte for byte when given the original invocation name. These cases exercise the offline CLI path.

## Engine work

1. Python discovery identifies a unique guarded script and follows supported imports from that entry. Differential checks compare original and migrated output and verify that unresolved dependencies still reject migration.
2. The native frontend recognizes conventional whole-header C and C++ include guards. Differential checks build the originals with GCC and G++, exercise nested and repeated includes, and check rejection of a guard with an alternate branch.
3. `--cython-script` emits C/C++ with a CPython entry point. The compiler preserves runtime name lookup for unknown Python names. Tests cover deterministic output, help, missing and invalid options, and runtime name errors. The final corpus used Cython 3.3.2 and CPython 3.13.14.

## Portable blockers by repository count

| First observed capability gap | Repositories |
| --- | ---: |
| Package and library imports | 19 |
| Mixed-language project layout | 15 |
| Native preprocessing and header resolution | 14 |
| Rust attributes and macros | 3 |

Each count is the number of independent repositories whose first diagnostic fell into that category. A repository can have additional blockers after the first one is resolved. The discovery, translation, build, execution, and equivalence results are recorded independently.

## Source inventory highlights

Counts measure repository presence within the pinned corpus. The scanner inspected 15,043 files and collected inventory from 15,040. Three files failed scanning due to Python 2 syntax or non-UTF-8 text. Eight larger than the 512 KB scanner limit were omitted. Native call, type and construct names are lexical candidates. The raw report includes occurrence counts, file evidence and scan failures.

| Inventory | Frequent examples by repository presence |
| --- | --- |
| Libraries and imports | C `<stdlib.h>` and `<string.h>` each 10/10. C++ `<vector>`, `<string>` and `<utility>` each 10/10. Python `sys` 12/14 and `os` 9/14. Java `java.util.List` and `java.io.IOException` each 10/10. Rust `std` and `core` each 10/10. C# `System.Collections.Generic` and `System.Linq` each 9/10. |
| Standard-library calls | Python `len` and `int` each 12/14, `range` and `isinstance` each 11/14. C `strlen` 9/10, `memcpy`, `malloc`, `free` and `printf` each 8/10. |
| Data structures | Python list and tuple syntax each 11/14, dictionaries 9/14. C++ `std::vector` and `std::string` each 10/10. Rust `Vec` 9/10 and `Option` and `Result` each 8/10. C# `List` and `Dictionary` each 10/10. |
| Constructs | Python conditionals and subscripting 14/14, `for` loops 13/14 and list comprehensions 9/14. C preprocessing and array syntax 10/10. C++ template spellings 10/10. Rust trait spellings 9/10. |
| Catalog-backed operation candidates | C-string length 14 repositories, memory copy 12, C-string comparison 11, heap allocation and freeing nine each. |

## Evidence and reproduction

Use the [feedback runner](../benchmarks/real_codebases/feedback.py) with the [pinned holdout](../benchmarks/real_codebases/holdout.json) and [CLI workloads](../benchmarks/real_codebases/discovery-workloads.json). Commands and normalization rules are documented in the [corpus pipeline](../CORPUS_PIPELINE.md#corpus-to-engine-feedback-pass).

Local raw reports are in `benchmark-cache/corpus-feedback/`. `inventory-complete.json` includes the full Guava rescan. `baseline-verified.json` captures the portable baseline. `final-stages.json` and `holdout-stages.json` contain the final runs, with per-target and per-case outcomes. All ten portable output hashes matched the baseline.

The full suite reported 229 tests with 58 skips. A focused rerun after the final harness changes reported 26 tests with eight skips. The original-versus-migrated include-guard, guarded-entry and embedded-script checks passed.
