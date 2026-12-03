# Java, C++, Rust, and C# repository migration batch

Forty pinned upstream repositories were tested, ten in each source language. Each repository was tried against the other five supported languages. The selection includes libraries with real package structure, generics, platform code, build tooling, or dependencies. [Exact Git revisions and archive hashes](four-medium.json)

## Unchanged source

| Source | Repositories | Whole-repository attempts | Selected-file attempts | Generated outputs |
| --- | ---: | ---: | ---: | ---: |
| Java | 10 | 50 | 190 | 0 |
| C++ | 10 | 50 | 190 | 0 |
| Rust | 10 | 50 | 190 | 0 |
| C# | 10 | 50 | 100 | 0 |
| Total | 40 | 200 | 670 | 0 |

All 870 attempts returned structured rejections. The selected-file runs cover strict and legacy default, plus applicable rich and advanced modes. C# uses its dedicated frontend, so its selected-file matrix has fewer modes. All four bundled compiler controls passed. [Raw unchanged results](../../benchmark-cache/four-medium/unchanged.json)

- Java discovery hit external imports, interfaces, and mixed-language helper scripts.
- C++ discovery hit preprocessor directives, external headers, and Python build or documentation tools.
- Rust discovery hit module imports, build scripts, crate attributes, lifetime syntax, or macros in benchmark files.
- C# discovery hit its single-file workspace limit or mixed-language support files.

These are first diagnostics for the shipped discovery and file commands. Separate native selected-function routes are outside this matrix.

## Adapted cores

The harness builds a finite upstream reference for each selected library behavior. It uses the pinned headers and Rust crate sources where the reference can build directly. Java and C# references compile selected upstream declarations with narrowly scoped fixture code when the original package has wider build requirements.

Each adapted core is expressed in its original source language using the migrator's legacy scalar subset. The runner builds the adaptation and compares its output with the compiled upstream reference before migrating it. Generated Python is syntax-checked, C and C++ are linked, Java is compiled with `javac`, Rust is linked, and C# is built with .NET. The runtime comparison includes a marker and output for each case.

All 40 upstream reference probes built. All 200 generated programs passed their target build or syntax check and matched the reference output in 8,440 scenario-target comparisons.

| Source | Adapted target programs | Scenarios | Matched comparisons | Examples of verified behavior |
| --- | ---: | ---: | ---: | --- |
| Java | 50 | 413 | 2,065 | Guava GCD, Commons Codec hex digits, Gson integer narrowing, JUnit common prefix and suffix |
| C++ | 50 | 615 | 3,075 | nlohmann/json MessagePack integer widths, RapidJSON UTF-8 encoding, glm clamp, range-v3 stride sums |
| Rust | 50 | 341 | 1,705 | memchr byte search, bitflags containment, byteorder signed reads, num-integer GCD |
| C# | 50 | 319 | 1,595 | Noda Time tick arithmetic, MoreLINQ padding, Math.NET signed modulus, command-line arity validation |
| Total | 200 | 1,688 | 8,440 | |

These results cover the selected behaviors and tested inputs. Whole repositories, package APIs, and dependency graphs remain outside the adapted runs. The Commons Codec and Guava Java references used small wrappers for exception construction and the imported `min` function, respectively. The final report points to the successful reruns and the artifacts for every target. [Verified results and artifact paths](../../benchmark-cache/four-medium/verified-results.json)

## Reproduce

Use GCC and G++, a matched JDK, Rust and its linker, and .NET 10. On Windows, MSVC-based Rust needs the Visual Studio C++ build environment. Run the commands from the workspace root with fresh output paths.

```powershell
python benchmarks/real_codebases/fetch.py benchmark-cache/four-medium/archives --corpus benchmarks/real_codebases/four-medium.json
python benchmarks/real_codebases/benchmark.py benchmark-cache/four-medium/archives benchmark-cache/four-medium/rerun-unchanged.json --corpus benchmarks/real_codebases/four-medium.json --keep-artifacts benchmark-cache/four-medium/rerun-source --jobs 7
python benchmarks/real_codebases/four_medium.py benchmark-cache/four-medium/rerun-unchanged.json benchmark-cache/four-medium/rerun-source benchmark-cache/four-medium/rerun-adapted --jobs 7
```
