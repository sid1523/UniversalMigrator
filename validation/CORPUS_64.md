# Migration results for the 64 pinned repositories

Windows, 17 December 2026. All archive hashes matched the manifests. All 23,857 extracted files matched the archived bytes with no extra files. The [per-repository table](corpus-64.csv) records revisions, outcomes, timings and the remaining entry and discovery errors.

## Universal IR file migration

The immediate baseline is the engine at the start of this benchmark request. Both runs used the same 7,360 paths. Every previously passing file passed again. Of 586 additional passes, 332 contain at least one counted declaration or main statement.

| Metric | Before | Final |
| --- | ---: | ---: |
| Files emitted | 6,395 | 6,977 |
| Passed target validation | 6,391 | 6,977 |
| Passed with counted code | 5,752 | 6,084 |
| Passed with zero counted code | 639 | 893 |
| Suspicious zero-count outputs | 110 | 208 |
| Emitted but invalid | 4 | 0 |
| Rejected before emission | 965 | 383 |
| Selected entry passed | 44/64 | 53/64 |
| Every selected file passed | 20/64 | 25/64 |

| Source | Target | Files | Passed before | Passed final | Final with counted code |
| --- | --- | ---: | ---: | ---: | ---: |
| C | Python | 96 | 92 | 96 | 75 |
| C++ | Python | 779 | 124 | 667 | 377 |
| C# | Python | 3,484 | 3,406 | 3,407 | 3,328 |
| Java | Python | 2,703 | 2,583 | 2,619 | 2,147 |
| Python | C++ | 132 | 27 | 29 | 26 |
| Rust | Python | 166 | 159 | 159 | 131 |

The [December 14 audit](../docs/audit-2026-12-14/README.md) used a separate historical aggregate for 60 medium repositories. Its 7,355 paths match the medium subset here exactly. The four pilot repositories have blank historical counts in the CSV.

| Same 60 repositories | Historical aggregate | Immediate baseline | Final |
| --- | ---: | ---: | ---: |
| Passed validation | 7,132 | 6,389 | 6,973 |
| Passed with counted code | 6,179 | 5,750 | 6,080 |
| Invalid outputs | 34 | 2 | 0 |
| Entries passed | 53 | 43 | 50 |
| Every selected file passed | 24 | 19 | 22 |

The current engine still trails the historical syntax count by 159 files. It rejected 162 historical passes and gained three. Rejections include 66 active GLM experimental-extension errors, checked Java arithmetic and Python constructs without a faithful lowering. The remaining 11 entry failures are Guava's checked arithmetic and ten Python entries. The engine did not enable experimental extensions or remove overflow checks to raise the pass count.

## Behavioral comparisons

The portable benchmark attempts five target languages per repository. Only three repositories reached generation. All 15 translations built, ran and matched every declared case. The remaining 61 repositories stopped during discovery or parsing, leaving 305 directions untested for behavior.

| Portable comparison | Before | Final |
| --- | ---: | ---: |
| Directions matching all cases | 12/320 | 15/320 |
| Byte-exact cases | 114 | 129 |
| Cases matching under existing normalization | 56 | 56 |
| Mismatches | 15 | 0 |

The 15 corrected cases were FizzBuzz help and diagnostic output in Java, C# and Rust on Windows. The runtime now uses native line endings for CLI messages. The benchmark rules were unchanged. The [older Linux report](CORPUS_ENGINE_PASS.md) had 10/320 portable matches. Its five JUnit declared-entry matches belong to a different comparison.

Separate UIR checks compiled the C++ translations of `smallest_factor.py` and `size.py`. All 22 cases matched exactly with the same launch name on both sides. A C++ driver for `primes-python` compared `add(n, 3)`, `is_prime(n)` and `primes_up_to(n)` with the Python original for every integer from −5 through 250. All 256 rows matched. These checks are separate from the portable totals.

## Timing

| Scope | Before | After |
| --- | ---: | ---: |
| Complete UIR repository migrations, median of three runs | 22.39 s | 20.53 s |
| Portable discovery and generation, summed over 64 repositories | 469.99 s | 252.11 s |
| Full UIR benchmark wall time including validation | 299.55 s | 308.10 s |

The paired timing used the 20 repositories where every selected file passed before the fixes. Each run migrated all 267 files with `migrate_repository`, including output and JSON report publication in fresh directories, with external validation disabled. The order was before, after, after, before, before, after. Times were 21.47, 24.02 and 22.39 seconds before and 18.92, 21.97 and 20.53 seconds after. Median elapsed time fell 8.3%. Outputs were identical for 266 files. The file-size CLI changed to use the existing file-size operation.

Portable discovery time includes rejected inputs and excludes builds and execution. Its largest improvements came from skipping unnecessary graph and header analysis. The full UIR benchmark took 2.9% longer while validating 585 more outputs. Both full scans shared the machine with other work. These single-run observations are sensitive to contention. CSV worker times sum migration calls in milliseconds across workers and exclude validation.

## Method and limits

- Use the three medium manifests plus `python-pilot.json` under [real_codebases](../benchmarks/real_codebases/). Verify archives with the manifest SHA-256 values and use clean checkouts.
- Select production files, targets, output mappings and include paths with [migrate_60_medium.py](../benchmarks/real_codebases/migrate_60_medium.py). Run four persistent subprocess workers across repositories with a 25-second per-file limit. Validate each temporary output before discarding it. Python uses AST parsing, bytecode compilation and the raw IR leak check. C++ uses G++ in C++17 syntax-only mode.
- Count constants, enums, structs, functions and main statements. Flag zero-count outputs when the source contains at least 20 code lines and a declaration hint. Headers may legitimately contain only macros. Even a nonzero count gives no guarantee of completeness or equivalent behavior.
- Run [stages.measure](../benchmarks/real_codebases/stages.py) without a selected entry. For the three discovered scripts use the original commands and cases from [discovery-workloads.json](../benchmarks/real_codebases/discovery-workloads.json). Check exit status, stdout, stderr and working-tree changes.
- The final UIR counts include a recheck of all 3,484 C# files after correcting tuple-array allocation and length handling. This removed an integer-indexing warning in MoreLINQ and recovered one additional BenchmarkDotNet file. The full scan timings precede this recheck. Array allocation preserves the size, while generic tuple defaults and library behavior remain unverified. The portable timings include a targeted rerun of the 20 C and C++ repositories after narrowing header analysis. All 64 portable parse outcomes and diagnostics stayed unchanged.
- File results measure independent translations. Repository publication withholds outputs on partial failure. No claim of full upstream builds or application equivalence follows from file validation.
