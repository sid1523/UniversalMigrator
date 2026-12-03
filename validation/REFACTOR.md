# Repository consolidation verification

The comparison uses the working tree at the start of the refactor, including
existing modified and untracked source. Python 3.12.14 on Windows ran both
snapshots. The preserved snapshots, test logs, and measurement scripts are in
`.venv/refactor-baseline`, `.venv/refactor-verified`, and
`.venv/refactor-checks`.

## Code size and architecture

| Measure | Baseline | Refactor |
| --- | ---: | ---: |
| Production lines | 23,605 | 23,507 |
| Nonblank production lines | 22,036 | 21,913 |
| Production source files | 115 | 115 |
| Python production modules | 113 | 113 |
| Python classes | 88 | 88 |
| Python function and method definitions | 1,028 | 1,034 |
| Third-party roots imported directly by production Python | 3 | 3 |
| Test files | 59 | 59 |
| Test lines | 8,366 | 8,418 |
| Documentation files | 30 | 31 |
| Documentation lines | 2,180 | 2,311 |

Production measures count first-party Python and Java source and exclude tests,
examples, benchmarks, archived evidence, vendored dependencies, and the three
generated adapter catalogs. The catalogs contain 6,972 additional lines in each
snapshot. The refactor removed 98 physical lines (0.42%) and 123 nonblank
lines (0.56%) through changes to the implementation.
The direct third-party imports are Pygments, llvmlite, and packaging. Optional
toolchain and runtime integrations use the existing dependencies.

- Three native adapter entry points share API binding and CLI handling.
  Cross-language operation lookup reads a single built-in rule directly.
  External adapters provide rules through their public catalog API.
- The typed Java and C# frontends share array fill, copy, iteration, and
  counted-loop lowering. Three regression tests cover loop updates, the
  external adapter catalog contract, and invalidation through old and new
  call edges.
- The CLI loads the selected command on demand. Scalar parsing reuses its
  operator tables. Rust extraction shares source-snapshot type checking and
  hashes source text once per parse.
- MIR call edges come from the validated SSA output of one CFG build per
  function. Invalidation uses reverse caller edges and a work list, with
  linear traversal in the size of the two input graphs.
- Repository commands share bounded manifest decoding. Framework emitters
  reuse eight project manifests and three web framework setup definitions.

The line reduction is well below the 50% target. The largest remaining
implementations encode source-specific parsing, language runtime behavior, or
compiler evidence policies. Further consolidation across those boundaries
requires a larger representation change and equivalence coverage for its
affected paths. See the [architecture boundaries](../ARCHITECTURE.md).

## Execution time and memory

The controls measure median wall time per call. Memory is peak Python
allocation for one warmed call as observed by `tracemalloc`. It excludes
native subprocess and generated-program memory. Short timings vary with host
load. Each control produced the same output hash in both snapshots.

| Control | Baseline ms | Refactor ms | Baseline peak bytes | Refactor peak bytes |
| --- | ---: | ---: | ---: | ---: |
| C-to-Rust adapter operation | 4.904 | 0.017 | 344,368 | 2,794 |
| Parse 160 Rust functions | 26.280 | 19.018 | 657,269 | 640,679 |
| Strict Java-to-Python translation | 0.168 | 0.125 | 4,040 | 4,040 |
| Scalar Python-to-Java translation | 0.507 | 0.336 | 25,747 | 25,747 |
| Typed Python-to-C++ translation | 0.824 | 0.461 | 46,823 | 46,823 |
| Advanced Python-to-C translation | 3.880 | 3.759 | 152,452 | 152,452 |
| Framework JSON translation | 0.032 | 0.034 | 8,307 | 8,616 |
| Repository inventory and planning | 4.229 | 3.925 | 2,120,552 | 2,120,552 |
| Invalidate a 300-function call chain | 19.360 | 0.359 | 90,592 | 82,384 |
| MIR summary of 100 functions | 17.386 | 15.539 | 438,676 | 411,224 |
| Root CLI help, fresh process | 302.631 | 234.513 | — | — |
| Repository CLI help, fresh process | 399.447 | 350.654 | — | — |

The repository's 500-function MIR reachability benchmark also produced
identical reports, with median time of 75.008 ms before and 71.500 ms after
over 11 runs.

## Build, tests, and static analysis

| Check | Baseline | Refactor |
| --- | ---: | ---: |
| Unittest cases across 59 modules | 429 | 432 |
| Passed | 351 | 354 |
| Skipped | 78 | 78 |
| Failures and errors | 0 | 0 |
| In-process Python line coverage | 70.63% | 71.23% |
| Executed / executable production Python lines | 12,929 / 18,304 | 12,939 / 18,164 |

The Windows runs used GCC/G++, a JDK, Rust, .NET 10, CMake, Ninja, and the
available optional Python dependencies. Skip reasons matched for every skipped
case. Most skips required Clang. The remaining cases required native libraries
including json-c, libcurl, zlib and Boost, or POSIX filename support. Coverage
records production Python code executed inside the unittest processes. Native
and Python subprocess execution is outside that measurement.

- Python bytecode compilation completed in both snapshots.
- Ruff 0.16.1 reported the same 35 diagnostics in both snapshots under the
  `E9,F` rule selection.
- The independent comparison matched 894 generated artifacts, diagnostics,
  CLI help responses, and Python API inventories.
- All 150 differential migrations and 13 rejection checks in
  `test_migrator.py` passed on both snapshots. The bounded property suite
  passed 7,460 checks and all 25 reproducibility probes.
- Fourteen of the fifteen standalone scripts passed on both snapshots.
  `test_managed_graph_exceptions.py` produced the same six `graph_return`
  failures on both snapshots. Its other 48 migrations, two cyclic collector
  checks, and six rejection checks passed.
