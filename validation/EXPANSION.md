# Real-world migration expansion

The comparison uses the current root engine and its 293-file pre-change
checkpoint. Both runs used the same pinned development archives and installed
Linux toolchain. Upstream sources were extracted byte for byte. The original
builds and generated executables ran in an offline WSL namespace with read-only
inputs, an unprivileged UID, no Linux capabilities, and time and resource limits.

## Verified migration results

| Scope | Pre-change | Final |
| --- | --- | --- |
| Pinned development, standalone portable | 10 generated, 8 built and matched | 10 generated, 8 built and matched |
| Pinned development, selected C-to-C++ workloads | 9/10 generated, built and matched | 10/10 generated, compiled, linked and matched |
| Pinned development, selected Java CLI | 5 generated, 4 built and matched | 5 generated, 4 built and matched |
| Added development, evaluated CMake executable | Route unavailable | MD4C built and matched 5/5 cases |
| Separate validation | Unmeasured in the comparable baseline | branchless-utf8 built and matched its upstream test program |
| Fresh holdout, C-to-C++ | jsmn original built, port rejected during macro rewriting | jsmn built and matched its unchanged upstream test program |
| Existing six-repository holdout | Inherited report used a more limited toolchain | Parson built and matched its upstream test program in the native route. Zero standalone portable outputs |

The eight standalone portable matches are the `alfredodeza/basic-python-cli`
and `joaks1/python-script-best-practice` scripts, each translated from Python to
C, C++, Java and Rust. The four selected-entry matches are the unchanged JUnit
`Version` CLI, translated from Java to Python, C, C++ and Rust. C# generation
succeeded for those three inputs and Linux build verification lacked .NET.

The verified C-to-C++ development scopes were smaz, klib's kstring workload,
inih, genann, TinyExpr, yyjson, fastbase64, rxi/map, rxi/vec and optparse. All
10 linked successfully and matched 16 declared cases in total, including one
declared duration normalization. Some workloads are selected executables or
library API drivers. Their results apply to those units and inputs. The new
MD4C scope covers `md2html`, the Markdown parser and HTML renderer archives,
empty and Unicode input, help, and an invalid option. The previous
interpreter-assisted measurements are in [the integration report](INTEGRATION.md).

## Blockers and fixes

- The baseline rejected yyjson and jsmn at casts inside macro arguments with
  token pasting or stringification. The native port now asks Clang to project
  active project code, verifies that repeating C preprocessing preserves the
  projected text, then applies the existing typed AST rewrites. C Boolean and
  null pointer conversions lower explicitly. All selected units use the same
  projection when one requires it, so declaration linkage stays consistent
  across the reconstructed target. Both unchanged upstream workloads passed.
- Project header lowering handles leading `#pragma once`, conventional guarded
  cycles, and comments on include directives. Clang decides whether references
  to unavailable headers in conditional branches are active. An active
  unguarded recursion still rejects.
- The CMake importer now feeds the existing native port with evaluated source
  groups, per-unit flags, definitions, project-local include paths and the
  selected archive link order. The generated project builds the executable
  and its static archives independently of the original repository. External
  link inputs, mixed-language units inside the selected closure, and generated
  sources remain outside this route.
- Portable Python workspaces resolve unaliased qualified imports, including
  multiple submodules under one package name and supported re-exports. The
  linker still requires each accessed module path to have been imported.
- Corpus reports now identify the migration mode, stages reached, and first
  blocker for every attempted target. The explicit native route records object
  compilation and linking separately. The harness can compare independent
  UTF-8 inputs over standard input and retains stdout, stderr, exit and
  applicable filesystem comparisons.

The first blockers in whole-repository portable discovery were mixed-language
layout (15 repositories), preprocessing and headers (14), package or library
imports (9), and Rust attributes or macros (3). These are first-failure counts.
The improvements in the native route did not increase the portable matrix's
repository count. General dependency binding and managed, Rust and C++
library translation remain open.

## Regression and performance evidence

All 417 distinct tests have a passing observation across Windows, Ubuntu 22.04,
focused reruns, and the two LLVM 18 checks on Ubuntu 24.04. Windows discovery ran
416 tests with 327 passes and 89 skips. The initial Ubuntu discovery ran 417
tests with 407 passes, five skipped methods and five failing methods. One failed
method contained two failing subtests. The focused reruns passed those methods
after fixes for relocatable CPython, llvmlite's tuning API, the C++20 test build,
and the junction fixture, plus the Ninja 1.13 tool upgrade. Three Ubuntu skips
passed on Windows with .NET. The two LLVM C API skips passed with LLVM 18. All
85 prior skips are accounted for in [the per-test audit](EXPANSION_SKIPS.md).

TinyExpr's two generated sources had identical SHA-256 digests across builds
and versions. The reverse-order profile, after the full suites finished, measured
939 ms before and 950 ms after, each the median of six warm samples. The earlier
concurrent run measured 915 ms and 1,116 ms. These timings describe only the
selected TinyExpr generation workload.

## Reproduce

From Linux or WSL, use the following commands with staged source-only copies of
the engine and the named archive caches. The runner uses root only for namespace
setup. Clang, GCC, CMake, Ninja, JDK 17 and Rust were installed in Ubuntu 22.04.

```sh
sudo bash benchmarks/real_codebases/isolated_linux.sh benchmark-cache/expansion-before benchmark-cache/corpus-feedback/archives development > baseline.json
sudo bash benchmarks/real_codebases/isolated_linux.sh benchmark-cache/expansion-engine benchmark-cache/corpus-feedback/archives development > final.json
sudo bash benchmarks/real_codebases/isolated_linux.sh benchmark-cache/expansion-engine benchmark-cache/corpus-feedback/native-unseen-archives custom --manifest /engine/benchmarks/real_codebases/expansion-development.json --manifest /engine/benchmarks/real_codebases/expansion-validation.json --behavior /engine/benchmarks/real_codebases/expansion-workloads.json > validation.json
sudo bash benchmarks/real_codebases/isolated_linux.sh benchmark-cache/expansion-engine benchmark-cache/expansion-holdout-archives custom --manifest /engine/benchmarks/real_codebases/expansion-holdout.json --behavior /engine/benchmarks/real_codebases/expansion-workloads.json > holdout.json
python -m unittest discover -p 'test_*.py' -v
```

The comparable reports are `expansion-development-before.json` and
`expansion-development-after.json`. The original holdout and separate validation
reports are `expansion-existing-holdout-after.json`,
`expansion-development-validation-after.json`, and
`expansion-fresh-holdout-{before,after}.json`. Raw evidence is under
`benchmark-cache/`. The original holdout records are unchanged. The added
development, validation and fresh holdout manifests contain full archive hashes.
