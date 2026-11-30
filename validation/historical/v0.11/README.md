# v0.11 validation evidence

- `unittest.txt`: fresh full suite, including the 12 new compiler-pipeline regressions.
- `scalar-pipeline-controls.json`: ten synthetic selected-function C-to-C++ controls, actual UBSan compiler runs and exact process-output/exit-status comparisons across 150 input cases. No native equivalence proof is claimed. The null performance/peak-memory/Rust metrics are unmeasured or inapplicable, not zero.
- `installed-source-probes.json`: ten actual selected-function attempts against five installed upstream distributions, with source hashes, package versions and rejection diagnostics. Zero generated functions; no whole-repository success. Installed sources are not redistributed here.
- `release-summary.json`: fresh aggregate and tooling boundary.
- `historical/v0.10/`: earlier release results; not current validation.

The pinned 20-repository corpus was not supplied. These installed-distribution probes are a different corpus and must not be compared directly to the old 253 selected-file attempts. No real-world execution, throughput or >10,000-line migration is certified. Rust, .NET, mlir-opt and Alive2 were absent. LLVM inspection used Clang 17 and llvmlite LLVM 20; Z3 was called via its shared library. Compiler/solver tests skip when prerequisites are unavailable. The optional MLIR preview was not parsed by MLIR in this environment.

Reproduce from the repository root:

```sh
python -m unittest discover -v
python benchmarks/scalar_pipeline.py fresh-controls.json --trusted
python benchmarks/installed_sources.py fresh-probes.json --trusted
```

The latter needs matching installed package versions and development headers. All compiler invocations are for trusted local files, not a sandbox. No external package was installed or upstream repository downloaded in this release.
