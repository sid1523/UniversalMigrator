# Medium Python repository migration batch

Ten additional upstream repositories were pinned and tested against C, C++, Java, Rust and C#. The selection covers packaged Python libraries with tests, multiple APIs, and features beyond the first batch's small entry scripts. The difficulty label describes the repository, while each adapted test targets a specific behavior. [Pinned revisions and archive checksums](python-medium.json)

## Unchanged source

The migrator rejected **50 of 50 whole-repository attempts** and **190 of 190 selected-file attempts** before producing target source. All four bundled controls passed their compiler checks. Strict mode has no Python-source lowering. The selected-file matrix also used the explicitly enabled legacy default, rich, and supported advanced modes.

| Repository and inspected file | First discovery blocker | Representative behavior selected for adaptation |
| --- | --- | --- |
| [python-semver](https://github.com/python-semver/python-semver/tree/5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a), `src/semver/version.py` | Invalid Python module path `tests/test_max-min.py` | Release precedence over three integer components |
| [humanize](https://github.com/python-humanize/humanize/tree/74f1c4ab64388a8e3449b7004f2b4c9b30f61e6d), `src/humanize/number.py` | Set literal in `src/humanize/__init__.py` | English integer ordinals, including negatives and the teen exceptions |
| [more-itertools](https://github.com/more-itertools/more-itertools/tree/aa9977698a5e6ae15d3fdfac08a5fc5621c4e179), `more_itertools/recipes.py` | Import in Sphinx configuration `docs/conf.py` | Lexicographic combination indexing over `range(n)`, including negative indexes |
| [boltons](https://github.com/mahmoud/boltons/tree/d31d821d56c8f7756af9c30a864077f2e5855321), `boltons/mathutils.py` | Import in `boltons/cacheutils.py` | Ceiling and floor lookup over sorted integer option lists |
| [base58](https://github.com/keis/base58/tree/6422b27034872fcb55202cfbf1d93b3cea84ad83), `base58/__init__.py` | Top-level call in `setup.py` | Integer decoding of valid Bitcoin-alphabet bytes within signed 64-bit range |
| [textdistance](https://github.com/life4/textdistance/tree/d6a68d61088a40eef5c88191ccf79323dbf34850), `textdistance/algorithms/edit_based.py` | Dictionary literal in `setup.py` | Hamming distance for two integer lists, including truncated and empty inputs |
| [cachetools](https://github.com/tkem/cachetools/tree/f281fbf9b3d403586327ef559dba546b114bda2d), `src/cachetools/__init__.py` | Invalid Python module path `.github/copilot-bench.py` | Bounded LRU traces with reads, misses, overwrites, and eviction |
| [roman](https://github.com/zopefoundation/roman/tree/6c0a134c091df4b63fc60c7e720fe1fb645f521d), `src/roman/__init__.py` | Top-level call in `setup.py` | Forward Roman numeral conversion, including the special zero representation |
| [filetype.py](https://github.com/h2non/filetype.py/tree/3eae5cedad2dc65076a501a9374abafb1d700602), `filetype/types/image.py` | Import in `setup.py` | JPEG, PNG, GIF and WebP signature detection on valid, truncated and mutated byte sequences |
| [tqdm](https://github.com/tqdm/tqdm/tree/9cf5a12b1f955468a17f0ba3c59092b23e4258ac), `tqdm/std.py` | Invalid Python module path `examples/7zx.py` | Signed integer-second formatting across minute, hour and day boundaries |

Discovery walks the repository tree, which includes support files such as tests, examples, packaging scripts and documentation. The isolated implementation files also failed, with reasons including unsupported imports, bytes literals, classes' surrounding syntax and exception handling. [Complete unchanged-run diagnostics](../../benchmark-cache/python-medium/unchanged.json)

## Adapted cores

The adapted Python sources supply typed inputs and explicit replacements for unsupported features. The runner first checks each adaptation against the pinned upstream library, then translates it with the legacy rich frontend. The C, C++ and Rust checks link executables. Java compiles with `javac`, and C# builds with the .NET SDK. All runtime comparisons use stdout with a marker per scenario, including scenarios that otherwise print nothing. The humanize oracle supplies the release-generated version metadata in memory so the snapshot's actual ordinal code can be imported.

All **50 adapted programs** built and ran successfully. Their outputs matched upstream for **550 scenarios per target**, or **2,750 scenario-target comparisons**. The ten scenario counts in table order are 49, 64, 24, 86, 62, 98, 18, 54, 72 and 23. The results record each program's source digest, compile result, runtime result and artifact directory. [Verified run results](../../benchmark-cache/python-medium/verified-results.json)

The initial Hamming adaptation exposed a special case in the pinned source. If exactly one sequence is empty, `Hamming(truncate=True)` returns the longer sequence's length through its early-return path. The corrected adaptation was rebuilt and compared on all five targets.

The scope is the behavior listed in the table. The adapted harnesses use fixed scenarios and leave the original package APIs, generalized inputs, packaging and integrations outside the tested scope.

## Reproduce

Run from the workspace root with GCC, G++, a matched JDK, Rust and its linker, and .NET 10 on PATH. Use fresh report and work paths. On Windows, an MSVC-based Rust toolchain needs the Visual Studio C++ build environment.

```powershell
python benchmarks/real_codebases/fetch.py benchmark-cache/python-medium/archives --corpus benchmarks/real_codebases/python-medium.json
python benchmarks/real_codebases/benchmark.py benchmark-cache/python-medium/archives benchmark-cache/python-medium/recheck.json --corpus benchmarks/real_codebases/python-medium.json --keep-artifacts benchmark-cache/python-medium/recheck-source --jobs 4
python benchmarks/real_codebases/python_medium.py benchmark-cache/python-medium/recheck.json benchmark-cache/python-medium/recheck-source benchmark-cache/python-medium/recheck-adapted --jobs 4
```
