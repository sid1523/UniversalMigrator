# Upstream repository benchmarks

The latest four batches cover 64 pinned upstream repositories across all six source languages. Each repository was tried against the other five languages.

The [corpus engineering pass](../../validation/CORPUS_ENGINE_PASS.md) reports the verified reruns, repository-ranked blockers, and results for six additional holdout repositories.

| Batch | Repositories | Whole-repository attempts | Selected-file attempts | Adapted targets that ran and matched | Matched scenario-target comparisons |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Python pilot](PYTHON_PILOT.md) | 4 | 20 | 76 | 20 | 785 |
| [Medium Python](PYTHON_MEDIUM.md) | 10 | 50 | 190 | 50 | 2,750 |
| [Medium C](C_MEDIUM.md) | 10 | 50 | 190 | 50 | 2,910 |
| [Medium Java, C++, Rust, and C#](FOUR_MEDIUM.md) | 40 | 200 | 670 | 200 | 8,440 |
| **Total** | **64** | **320** | **1,126** | **320** | **14,885** |

The unchanged-source attempts in these baseline runs all returned structured rejections before code generation. The successful baseline runs use manually bounded adaptations and test selected upstream behavior. Each report links to its pinned manifest, reproduction commands, and local results. Downloaded archives, generated programs, binaries, and raw run results live under the Git-ignored `benchmark-cache/` directory.

## Engine recheck on the 64 pinned repositories

The current `--legacy-portable --discover` rerun generated and compiled 10 programs from unchanged upstream source. `basic-python-cli` and `python-script-best-practice` each built and ran in C, C++, Java, Rust, and C#. The run matched 125 exact command-line comparisons and 20 more diagnostic cases after accounting for the generated program name. The other 310 discovery attempts still returned structured rejections. [Python pilot recheck](PYTHON_PILOT.md#engine-recheck) · [Raw rerun](../../benchmark-cache/all-engine-recheck-final/results.json)

The portable engine also gained quoted C and C++ headers, same-package or same-namespace Java and C# static linking, and out-of-line Rust module linking. Five native source fixtures built and matched the expected output in their other five target languages, for 25 additional fixture checks. Larger pinned repositories still hit unsupported build layouts, preprocessing, external dependencies, and language constructs. [Native fixture results](../../benchmark-cache/native-links-recheck/results.json)

## Historical v0.8 benchmark on 20 upstream codebases

Universal Migrator produced **zero upstream translations across 20 codebases**. Every whole-repository discovery attempt and every selected-file attempt returned a structured rejection. All four bundled controls generated code and passed the target compile check.

| Difficulty | Repositories | Whole-repository attempts that emitted code | Selected-file attempts that emitted code |
|---|---:|---:|---:|
| Easy | 6 | 0 / 30 | 0 / 75 |
| Medium | 7 | 0 / 35 | 0 / 89 |
| Difficult | 7 | 0 / 35 | 0 / 89 |
| **Total** | **20** | **0 / 100** | **0 / 253** |

The first discovery blocker was a nested source tree in **12 repositories**. In the other **8**, the parser failed on a root-level source file. Direct translation bypassed the layout check. Even the 43-line strip-tags CLI and the one-file Tail app then stopped on ordinary source syntax, a Python decorator and a C# interpolated string respectively.

## Rejection latency

| Probe | Median | 95th percentile | Maximum |
|---|---:|---:|---:|
| Whole-repository discovery | 391 ms | 415 ms | 551 ms |
| Selected file | 367 ms | 389 ms | 402 ms |

These are end-to-end CLI rejection times from one Windows run with Python 3.13.14. The clock runs from process launch to exit and includes file reads. Zero upstream outputs meant zero behavioral comparisons or migrated-program runtime measurements.

## First failure by repository

Each repository link identifies the exact input revision. The source count covers regular files with a discovery-recognized suffix across the snapshot. Selected files are entry points or representative core implementation files. The last column gives the first blocker in advanced mode or the dedicated C# mode.

| Tier | Repository | Recognized source files | Selected file | Discovery blocker | Selected-file blocker |
|---|---|---:|---|---|---|
| Easy | [strip-tags](https://github.com/simonw/strip-tags/tree/868072957a9502a741b1ca947a992a988f58dc2e) | 6 | `strip_tags/cli.py` | `setup.py` token `{` | Decorator |
| Easy | [linenoise](https://github.com/antirez/linenoise/tree/a473823d74b93eab2ba83480df16ed37617493f2) | 3 | `linenoise.c` | Preprocessor directive in `example.c` | `<termios.h>` include |
| Easy | [argh](https://github.com/adishavit/argh/tree/c3f0d8c8a6dacb00df626b409248a34e3bcd15f5) | 5 | `argh.h` | Preprocessor directive in `argh_tests.cpp` | `#pragma once` |
| Easy | [jfiglet](https://github.com/lalyos/jfiglet/tree/b2b5abbdfdf4bda77a1f06bd790d52e231e817d7) | 9 | `FigletFont.java` | Nested source | Character literal |
| Easy | [bytecount](https://github.com/llogiq/bytecount/tree/f06647f90a45ab302d9423dbe85019d595abf8c2) | 11 | `src/lib.rs` | Nested source | Crate attribute |
| Easy | [Tail](https://github.com/djgene01/Tail/tree/e26a99f24aa9e7bb863ea08a3d488276ea8f15c0) | 1 | `Program.cs` | Interpolated string | Interpolated string |
| Medium | [Pyperclip](https://github.com/asweigart/pyperclip/tree/f5326bfd7c5448b40051dd261a7304657977b838) | 4 | `src/pyperclip/__init__.py` | Nested source | Triple-quoted string |
| Medium | [jello](https://github.com/kellyjonbrazil/jello/tree/b43c9b24605ce2fca7bb303cdd845f8e814c15fa) | 12 | `jello/cli.py` | `setup.py` token `{` | String literal quoting |
| Medium | [TinyExpr](https://github.com/codeplea/tinyexpr/tree/ba2e32bbcc2d1e644a7e132d24c2f542821cabe0) | 7 | `tinyexpr.c` | Preprocessor directive in `benchmark.c` | Local header include |
| Medium | [fmt](https://github.com/fmtlib/fmt/tree/7d2fdbb331bcb416a9954f07ad50e5941946a83a) | 54 | `src/format.cc` | Nested source | Local header include |
| Medium | [picocli](https://github.com/remkop/picocli/tree/10509c0af89aa3254ca14ba90d9b3b7168e57994) | 418 | `CommandLine.java` | Nested source | Ternary operator |
| Medium | [hexyl](https://github.com/sharkdp/hexyl/tree/6ecc29b9c8c84d08a7e860f7f69c22b113b480ea) | 7 | `src/main.rs` | Nested source | `#[cfg(test)]` attribute |
| Medium | [CliWrap](https://github.com/Tyrrrz/CliWrap/tree/b0087c46febffe6fca017181312f665e466d6837) | 67 | `CliWrap/Cli.cs` | Nested source | File-scoped namespace |
| Difficult | [Flask](https://github.com/pallets/flask/tree/49943b5a94413a530761350f04e896f76e8d620e) | 83 | `src/flask/app.py` | Nested source | Triple-quoted docstring |
| Difficult | [jq](https://github.com/jqlang/jq/tree/5c001b18d7237cce1fdba63608732163f978dd23) | 53 | `src/main.c` | Nested source | `<assert.h>` include |
| Difficult | [SQLite](https://github.com/sqlite/sqlite/tree/df59a8503f45c3d64fd133e844f18fe3ee0109f8) | 380 | `src/main.c` | Nested source | Local header include |
| Difficult | [JSON for Modern C++](https://github.com/nlohmann/json/tree/322063822f66533bb81ef8e938fd07e5f6394917) | 554 | `single_include/nlohmann/json.hpp` | Nested source | Include guard |
| Difficult | [Gson](https://github.com/google/gson/tree/2bc8b5ea5b4a229e07f7823325434c91219633ac) | 270 | `Gson.java` | Nested source | Annotation |
| Difficult | [ripgrep](https://github.com/BurntSushi/ripgrep/tree/3e85c6c148fdce38a99ceeb9d2780dc7b03b4a4f) | 105 | `crates/core/main.rs` | Unsupported character in `build.rs` | `#[macro_use]` attribute |
| Difficult | [Spectre.Console](https://github.com/spectreconsole/spectre.console/tree/04b5dac6398dce0838c48cc3a3b6d1cc8a7f1747) | 476 | `src/Spectre.Console/AnsiConsole.cs` | Directive marker in `build.cs` | Nullable reference marker |

## Method and reproduction

These historical results were not rerun for the strict release. The archive cache is not included. The harness now records the explicit legacy-portable policy; no upstream behavioral equivalence is claimed.

The corpus covers Python, C, C++, Java, Rust and C#. Difficulty labels reflect packaging, dependencies and project structure. They are qualitative. The benchmark checks each source snapshot with `--discover` against the five other target languages. It also passes one unedited entry or core file to the default, rich and advanced modes wherever the CLI supports the pairing. C# input uses the dedicated scalar mode, and advanced output to C# is excluded. The first error in a trial can hide further blockers.

Snapshots preserve regular file contents and directory structure. The Windows sandbox represented two symlinks as link-text files, matching Git’s `core.symlinks=false` convention. One is a jq docs link and the other is ripgrep’s `HomebrewFormula` directory link, which would independently block discovery if created as a symlink. GitHub source archives omit external submodule contents. The selected source files were used byte-for-byte as archived. The run uses the shipped discovery mode without authoring per-repository dependency mappings.

The four controls cover Python project discovery to C++, a C workspace to Python, advanced Python to Rust, and a Python manifest to C#. The benchmark compile-checks generated outputs and records process status, the first diagnostic, timing, and source and compiler hashes in [the raw results](historical/results.json). Exact commits, archive checksums, and selected paths are in [the pinned corpus](corpus.json).

Use Python 3.11 or later for the benchmark, and put `g++`, `rustc` and the .NET 10 SDK on `PATH` to reproduce the relevant control compile checks. Run from the Universal Migrator directory with a fresh output path.

```sh
python benchmarks/real_codebases/fetch.py benchmark-cache
python benchmarks/real_codebases/benchmark.py benchmark-cache benchmark-rerun.json --work-directory .
```
