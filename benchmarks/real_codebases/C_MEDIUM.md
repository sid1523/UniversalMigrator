# Medium C repository migration batch

Ten pinned C repositories were tested against Python, C++, Java, Rust and C#. The projects use combinations of preprocessor macros, heap allocation, pointers, platform headers, and language bindings. The adapted probes cover specific, bounded behaviors from each library. [Pinned revisions and archive checksums](c-medium.json)

## Unchanged source

The migrator rejected **50 of 50 whole-repository attempts** and **190 of 190 selected-file attempts** before generating code. All four bundled controls passed their compile checks. The matrix covers the strict single-file CLI and the applicable legacy default, rich, advanced, and discovery paths. The separate native selected-function routes are outside this matrix.

| Pinned repository | Inspected implementation | First discovery blocker | Adapted behavior |
| --- | --- | --- | --- |
| [TinyExpr](https://github.com/codeplea/tinyexpr/tree/ba2e32bbcc2d1e644a7e132d24c2f542821cabe0) | `tinyexpr.c` | `benchmark.c` imports `time.h` | Integer combinations and permutations through the original expression evaluator |
| [Genann](https://github.com/codeplea/genann/tree/8dcd1db031c53176cffcbe4a7530ce040bb59b1d) | `genann.c` | `example1.c` imports `stdlib.h` | A two-input, no-hidden-layer network with integer weights and threshold activation |
| [vec](https://github.com/rxi/vec/tree/20e84224ceb29a8f76d2b9d0ccfc547258a14ec5) | `src/vec.c` | Mixed-language discovery finds `test/build_test.py` | Length and capacity after push, pop, compact and push again |
| [map](https://github.com/rxi/map/tree/d6c355fcfb35e5bf71905c0c28ccee34694b4a95) | `src/map.c` | `src/map.c` imports `stdlib.h` | 32-bit hash values and bucket indices for ASCII keys and power-of-two bucket counts |
| [Optparse](https://github.com/skeeto/optparse/tree/a86877ed301d89a4eb64feb08f23af395aede2ed) | `optparse.h` | `test.c` defines `OPTPARSE_IMPLEMENTATION` | Short option clusters, unknown flags, lone dashes, and the double-dash terminator |
| [inih](https://github.com/benhoyt/inih/tree/18d8e283993c752731d31176241f9da136454789) | `ini.c` | Mixed-language discovery finds `cpp/INIReader.cpp` | ASCII delimiter scanning and whitespace-sensitive inline comments |
| [klib](https://github.com/attractivechaos/klib/tree/97a0fcb790b43b9e5da8994f4671021fec036f19) | `ksort.h` | Mixed-language discovery finds `test/ksort_test.cc` | Kth-smallest value for short byte lists, including ties |
| [Smaz](https://github.com/antirez/smaz/tree/2f625846a775501fb69456567409a8b12f10ea25) | `smaz.c` | `smaz.c` imports `string.h` | Exact decompressed bytes for the first eight dictionary codes and the two literal forms |
| [yyjson](https://github.com/ibireme/yyjson/tree/be9bd74bb3c96e00006c2075c330a6b8b90123dc) | `src/yyjson.c` | Mixed-language discovery finds `test/compile_ansi.cpp` | Line, column, and character numbering around UTF-8 sequences, newlines, a BOM, and out-of-range positions |
| [fastbase64](https://github.com/lemire/fastbase64/tree/a2e0967dfcb8f0129ea45b9b24cc410e4cac117f) | `src/scalarbase64.c` | Mixed-language discovery finds `src/neonbase64.cc` | Exact padded Base64 encoding for zero to six bytes using the upstream scalar encoder |

All ten isolated implementations also stopped at preprocessor directives in the legacy default mode. Those directives included local and standard-library headers, include guards and a compiler conditional. [Complete unchanged-run diagnostics](../../benchmark-cache/c-medium/unchanged.json)

## Adapted C cores

Each reference probe builds with GCC against the pinned source. The runner first verifies the manually constrained C version against that executable, then sends the C version through the migrator's legacy scalar frontend. The generated Python is syntax-checked, C++ and Rust are linked, Java is compiled with `javac`, and C# is built with .NET. Outputs are compared by scenario. Short byte inputs use integer encodings so they can cross the scalar frontend. For Smaz and fastbase64, the output encoding preserves all bytes and their length.

All ten upstream C reference probes built and ran. All 50 adapted programs passed their target build or syntax check and matched the reference output in 2,910 comparisons across 582 scenarios. In table order, the ten scenario counts are 100, 84, 108, 66, 18, 42, 46, 19, 61 and 38. [Verified run results and artifact paths](../../benchmark-cache/c-medium/verified-results.json)

On Windows, the klib probe supplies an aborting link stub for `drand48`, which the header references in its unrelated shuffle and sampling functions. Kth-smallest selection never calls that stub.

## Reproduce

Run from the workspace root with GCC, G++, a matched JDK, Rust and its linker, and .NET 10 on PATH. Use fresh report and work paths. On Windows, an MSVC-based Rust toolchain needs the Visual Studio C++ build environment.

```powershell
python benchmarks/real_codebases/fetch.py benchmark-cache/c-medium/archives --corpus benchmarks/real_codebases/c-medium.json
python benchmarks/real_codebases/benchmark.py benchmark-cache/c-medium/archives benchmark-cache/c-medium/recheck.json --corpus benchmarks/real_codebases/c-medium.json --keep-artifacts benchmark-cache/c-medium/recheck-source --jobs 4
python benchmarks/real_codebases/c_medium.py benchmark-cache/c-medium/recheck.json benchmark-cache/c-medium/recheck-source benchmark-cache/c-medium/recheck-adapted --jobs 4
```
