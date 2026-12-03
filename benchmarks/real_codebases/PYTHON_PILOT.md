# Python repository migration pilot

Four pinned upstream Python repositories were tried against C, C++, Java, Rust and C#. The scope is the first source-language batch. The archive checksums and full Git revisions are in [the pilot manifest](python-pilot.json).

## Unchanged source

The shipped discovery command rejected all 20 whole-repository attempts before generating target source. Another 76 attempts on unchanged entry or implementation files also rejected before generation. Those covered strict mode and the legacy default, rich and advanced modes where supported. Strict mode has no Python-source lowering.

| Pinned repository | Entry or core | First discovery blocker | What the source does |
| --- | --- | --- | --- |
| [FizzBuzz](https://github.com/santhoshse7en/FizzBuzz/tree/84a0216ec84493fdadd343e6a7b129acdc08736a) | `main.py`, 34 lines | `argparse` import | Prints labels or numbers for `range(int(args.range))`. It starts at zero, so an upper bound of 1 prints `FizzBuzz`. |
| [python-script-best-practice](https://github.com/joaks1/python-script-best-practice/tree/b2027c812633ffdaa888ec24d886b8e98635595d) | `smallest_factor.py`, 22 lines | `sys` import | Reads one positive argument and prints its first divisor starting at 2, or the input itself when the search finds none. |
| [primes-python](https://github.com/ManiAm/primes-python/tree/0a61a3e63f49e49a28bb8348ac043cff9fe0b6f2) | `src/primes/core.py`, 46 lines | Discovery reaches a Sphinx configuration import. The isolated core also rejects `isinstance(..., int)` in rich mode and `math.isqrt` import in advanced mode. | Exposes integer addition, trial-division primality testing and a list of primes through an inclusive limit. The original package passed its 23 upstream tests. |
| [basic-python-cli](https://github.com/alfredodeza/basic-python-cli/tree/d0379bbc9dae1a5de9b0fd306c2542e0392e493a) | `size.py`, 17 lines | `os` import | Reads a file size and truncates to whole units of 1,048,576 bytes, then prints the number followed by `MB`. |

## Manually adapted cores

The pilot runner adapts each Python core to the legacy rich subset and uses the migrator to generate all five target implementations. It checks the adapted Python against the original before translating, then builds the generated sources and compares the executables' output line by line. Every scenario has a marker so an unexpected empty result cannot shift into the next scenario unnoticed.

All 20 adapted programs built, ran and matched the upstream-derived output over 785 scenario-target comparisons. The generated sources, expected outputs and individual outcomes are in [the local run](../../benchmark-cache/python-pilot/run-02/python-pilot-results.json).

| Repository | Input scenarios per target | What was adapted |
| --- | ---: | --- |
| FizzBuzz | 7 | Split the divisibility rule from the printing loop and supplied the range directly. Argument parsing, help and malformed arguments were outside the adapted scope. |
| Smallest factor | 15 | Moved the divisor search into a typed function accepting positive integers and replaced the missing-result sentinel with a direct return. The original CLI's validation and exit messages were outside scope. |
| Primes | 127 | Kept addition and primality, replacing `isqrt` with the equivalent division bound on positive integers. The driver checks the emitted prime sequence against the returned upstream list. Dynamic type errors and the list-returning API were outside scope. |
| File size | 8 | Compared the numeric portion of the original CLI output using real files from zero bytes through just over 5 MiB. Targets calculated the number from a supplied byte count. Filesystem operations and CLI formatting were outside scope. |

## Engine recheck

After the pilot, the legacy typed frontend gained command-line argument access, process exit, and regular-file size lookups. It also gained the procedure, print, and numeric lowering needed by the pinned `basic-python-cli` source. The same discovery command now generates C, C++, Java, Rust, and C# from the unchanged repository.

All five targets compiled and matched the original program's exit status, stdout, and stderr in six scenarios each. These cover help, size boundaries, paths containing spaces, and selecting the last of multiple arguments. Each target also rejected a missing file. The targets report runtime file errors through their own diagnostics. [Engine recheck results and artifact paths](../../benchmark-cache/python-pilot/file-cli-engine/final-results.json)

A later engine change added unit-step `range` loops, optional integer locals, signed decimal argument parsing, and string exit diagnostics. With these changes the pinned `python-script-best-practice` repository also migrated unchanged to all five targets. All five executables matched upstream on 18 positive integer inputs each. Four diagnostic cases per target matched the exit status and message after accounting for the generated program's name. The preceding 14-repository run is retained alongside the later 64-repository rerun. [Earlier Python results](../../benchmark-cache/python-engine-recheck/results.json) · [Current discovery results](../../benchmark-cache/all-engine-recheck-final/results.json)

## Reproduce

Run from the repository root with GCC, G++, a matched JDK, Rust with a working linker, and the .NET 10 SDK on PATH. The observed Windows toolchain used GCC and G++ 12.1.0, JDK 17.0.16, Rust 1.97.1 with the MSVC linker, and the portable .NET SDK 10.0.404.

```powershell
python benchmarks/real_codebases/fetch.py benchmark-cache/python-pilot/archives --corpus benchmarks/real_codebases/python-pilot.json
python benchmarks/real_codebases/python_pilot.py benchmark-cache/python-pilot/archives benchmark-cache/python-pilot/rerun
```

The new work directory contains the unchanged inputs, generated sources, expected outputs, build artifacts and raw JSON results. On Windows, make the Visual Studio C++ build environment available when using the MSVC Rust toolchain.
