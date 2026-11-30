# Current validation evidence

This directory separates release validation from historical artifacts. `unittest.txt` records the full `python -m unittest discover -v` execution on the delivered implementation. `bundled-controls.json` records a new run of four bundled compatibility controls. `legacy-properties.json`, if present, records the explicitly legacy finite-domain optimizer and process-reproducibility checks; it does not validate the strict path.

The original baseline was 148 discovered tests, four errors (two Rust parser call-site errors, two tests trying to launch absent rustc), and seven skip records. The new suite retains the original test coverage under the explicit legacy API and adds nine strict/release regressions. The release regressions include actual `javac`/`java` vs Python subprocess execution, signed 32-/64-bit boundary arithmetic, rejection before output, relocation-independent flow/project hashing, Rust function selection, and mocked missing UBSan runtime with GCC fallback. The native Rust compiler-backed selection test remains gated on rustc, but the equivalent uncompiled extraction test runs.

The current environment has Python, GCC/G++, Clang/Clang++, and a Java JDK. Rust and .NET toolchains are absent. No skipped compilation is counted as a pass. The UBSan fallback is tested with an injected failed Clang probe; this environment has a working Clang UBSan runtime. This is not evidence of equivalence for arbitrary programs.

The four fresh bundled controls generated outputs; C++ syntax compilation and Python compilation passed, while Rust and C# could not be compiled because `rustc` and `dotnet` were missing. These are not upstream projects. No new upstream migration, execution, runtime, memory or safety-percentage measurement was obtained: the archive does not include pinned source snapshots, and the attempted GitHub archive fetch failed with DNS resolution error. Historical corpus numbers are stored under `benchmarks/real_codebases/historical/` and must not be attributed to the current release.

The adapter consolidation was checked by serializing all three original and new catalogs as canonical JSON and comparing their bytes; all were identical. This verifies catalog data preservation, not every possible fragment lowering.

## Reproduction

```sh
python -m unittest discover -v
python test_properties.py --report new-properties.json
python benchmarks/real_codebases/fetch.py benchmark-cache
python benchmarks/real_codebases/benchmark.py benchmark-cache new-upstream-results.json
```

The upstream harness labels explicit legacy-portable trials separately from the new strict trials. Its historical test counts are therefore not directly comparable to the expanded current harness. Compiler-backed tests execute only trusted local fixtures; subprocess timeouts are not a sandbox.
