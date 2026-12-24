# Portable semantic expansion

This pass resumed the portable compiler in the root engine. The corpus uses
the opt-in `--legacy-portable` policy and declares the observations compared
for each pinned workload. Generated standalone programs use their target
runtime. The Python translator binds supported library operations to typed IR
and compiles shared helper bodies into the target program.

## Compiler and library changes

- The Python frontend resolves qualified `argparse.ArgumentParser` calls or
  a directly imported constructor. It binds literal argument schemas, string
  options, Boolean `store_true` and `store_false` actions, grouped short
  flags, required fields, long abbreviations and declarative default help.
  Nullable strings require a guard or a supported explicit conversion. Parser
  objects and untyped namespace values are rejected when they escape the
  supported scope.
- The in-progress inference work resolves monomorphic signatures through
  local assignments, cross-module calls and recursion. Incompatible constraints
  or unresolved types produce diagnostics. The Boolean CLI fields participate
  in these constraints and can be passed to inferred function parameters.
- C and C++ emission explicitly sequences computed arguments of typed calls
  and portable operations. The sequence stays inside the surrounding
  expression so a short-circuit, conditional branch or loop test governs
  execution. The regression calls procedures whose writes expose the actual
  order of evaluation.
- The shared CLI helpers carry CPython compatibility data for grouped short
  flags and the digit-limit diagnostic. The compiled and original programs
  run independently. The comparator checks exit status, full stdout, full
  stderr and the working trees for the declared composition cases. The
  workload allows newline normalization and comparison of the terminal
  traceback line where both programs report a traceback. [CPython 3.12 argparse implementation](https://github.com/python/cpython/blob/v3.12.12/Lib/argparse.py) · [CPython 3.11 integer conversion implementation](https://github.com/python/cpython/blob/v3.11.14/Objects/longobject.c)

## Validation and holdout

The unchanged `joaks1/python-argparse-demo` validation script advanced from
an unsupported formatter argument to the required `file_path` positional
with `nargs='+'`. It also requires parse-time integer and floating-point
conversions, list-of-string and namespace representations, and floating-point
display. It generated zero targets.

All four holdout archives matched their pinned SHA-256 values. The
whole-repository discovery route yielded zero artifacts. The implementation
was frozen before this holdout run.

| Holdout repository | First blocking source path and construct |
| --- | --- |
| `jaraco/inflect` | `docs/conf.py` uses a mapping literal in the Sphinx configuration |
| `jftuga/withpy` | `build.py` has executable module statements before `_is_internal_import` |
| `pypa/sampleproject` | `tests/test_simple.py` declares a class |
| `dtolnay/ryu` | `benches/bench.rs` imports outside the explicit local Rust module graph |

The raw corpus reports retain the rejected file or source scope, source and
target languages, pipeline stage, and diagnostic for every direction.
[The capability dependency graph](../universal_migrator/data/portable-capability-gaps.json) describes
additional downstream requirements observed by inspecting representative
unchanged sources. The capabilities still needed include scoped production
entry selection, resolved native and managed dependency graphs, portable
ownership and aliasing, dynamic type guards, positional and typed CLI actions,
bytes and binary streams, and typed exception propagation.

## Reproduction

Fetch the 64 archives from the same four manifests used by the corpus runner.
The downloader checks the pinned digests. Stage the engine's current source
files and use the offline Linux runner for unchanged upstream programs.

```sh
for manifest in python-pilot python-medium c-medium four-medium; do
    python3 benchmarks/real_codebases/fetch.py benchmark-cache/archives \
        --corpus "benchmarks/real_codebases/$manifest.json"
done
python3 benchmarks/real_codebases/fetch.py benchmark-cache/validation-archives \
    --corpus benchmarks/real_codebases/portable-validation.json
python3 benchmarks/real_codebases/fetch.py benchmark-cache/holdout-archives \
    --corpus benchmarks/real_codebases/portable-holdout.json
mkdir -p benchmark-cache/portable-final-engine
tar --exclude=__pycache__ --exclude=historical -cf - -- \
    *.py adapter_catalogs benchmarks compiler_pipeline examples repository_engine |
    tar -xf - -C benchmark-cache/portable-final-engine
runner=benchmarks/real_codebases/isolated_linux.sh
engine="$PWD/benchmark-cache/portable-final-engine"
sdk="$PWD/benchmark-cache/dotnet-linux"
sudo env UM_ISOLATED_DOTNET_SDK="$sdk" bash "$runner" "$engine" \
    "$PWD/benchmark-cache/archives" development > benchmark-cache/development-final.json
sudo env UM_ISOLATED_DOTNET_SDK="$sdk" bash "$runner" "$engine" \
    "$PWD/benchmark-cache/validation-archives" custom \
    --manifest /engine/benchmarks/real_codebases/portable-validation.json \
    --behavior /engine/benchmarks/real_codebases/portable-validation-workloads.json \
    > benchmark-cache/portable-validation-final.json
sudo env UM_ISOLATED_DOTNET_SDK="$sdk" bash "$runner" "$engine" \
    "$PWD/benchmark-cache/holdout-archives" custom \
    --manifest /engine/benchmarks/real_codebases/portable-holdout.json \
    > benchmark-cache/portable-holdout-final.json
PATH="$sdk:$PATH" python3 -B benchmarks/real_codebases/portable_composition.py \
    benchmark-cache/portable-capability-coverage.json \
    --development-report benchmark-cache/development-final.json
PATH="$sdk:$PATH" python3 -B benchmarks/real_codebases/workspace_matrix.py \
    benchmark-cache/portable-all-directions.json --jobs 2
python -B -m unittest discover -p 'test_*.py' -v
```

The Linux corpus and composition runs use Ubuntu 22.04, the system Python 3.10,
GCC and G++, Clang, JDK 17, Rust 1.75 and the SDK 10.0.404. The
`portable_pairs` and `selected_entry_pairs` arrays in the corpus reports cover
all 30 directions with attempted, generated, compiled, executed and verified
counts. The separate capability coverage report records the observed cases
and identifies when type checking and lowering are only evidenced together
by successful generation.

## Limits of the evidence

The runtime uses bounded integers and homogeneous integer lists. For CLI
integer inputs outside the checked signed-64-bit domain it reports an error.
General Python arbitrary-precision arithmetic, heterogeneous collection
types, cross-language dispatch, and transparent exception propagation remain
open. A passed differential result applies to the declared inputs and
observations for that workload.
