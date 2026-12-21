# Changelog

This file preserves the v0.6–v0.14 release history moved from `README.md`. See [docs/ROADMAP.md](docs/ROADMAP.md) for the v0.15 Phases A–E milestone ledger.

## v0.16.0 (working tree)

- Added an optimizer-on/off regression suite with 46 source observations and a native C++ bounds driver.
- Updated Python sequence, mutation and numeric lowering, Java arithmetic, Rust formatting, selected C print conversions and simple namespace calls.
- Made identifier corrections opt-in. Added transitive header evidence, compiler output limits and earlier rejections for unsupported constructs.
- Replaced two incompatible mapping templates for C++17 and Java 17. Catalog completeness now explicitly describes template presence.

See the [stability report](validation/V016.md) for test results, known coverage regressions and outstanding checks.

## v0.14

See [AUDIT_REMEDIATION.md](AUDIT_REMEDIATION.md) for the disposition of all 17 reported audit symptoms and outstanding release gates. This release restricts memory compatibility, hardens keyword and budget checks, adds deterministic ownership analysis and MIR derivation replay, corrects API inventory and corpus accounting, and introduces dependency-ordered SCC selection. It does not complete the original migration coverage targets. The audit source and fresh test evidence are in `validation/`.

## v0.13

See [CORPUS_PIPELINE.md](CORPUS_PIPELINE.md) for commands, measured coverage and the exact limitations. This release hardens scalar MIR validation, inventories compiler-resolved C/C++ API uses, scans six source languages, links observations to adapter catalogs, generates executable differential mapping tests, and adds opt-in automatic C/C++ retention and host memory/string compatibility lowering. The strict default is unchanged. No completed 1,200-repository corpus or five-project migration is claimed.

## v0.12

See [COMPILER_PIPELINE.md](COMPILER_PIPELINE.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for exact boundaries and the outstanding milestone inventory. New features are actual LLVM Alias Analysis, MemorySSA, ScalarEvolution and conditional libcall inspection through the LLVM C API; restricted local points-to and escape analysis; bounded typed e-graphs with SMT-gated extraction; explicit selected-function C/C++ migration retaining unselected C source; and Clang/LLD ThinLTO linking. The default strict path is unchanged. The mixed and ThinLTO paths require explicit trusted input and do not establish whole-program equivalence.

```sh
python migrator.py analyze llvm-analyses source.c analyses --trusted
python migrator.py mixed source.c mixed-output --functions f --trusted --compile
python migrator.py thinlto thin-output main.c helper.c --trusted
```

## v0.9

- Java local `var` declarations infer the shared typed-IR type from their initializer, matching the existing C# `var` path.
- Java `Math.abs` and `Long.signum`, plus C# `Math.Abs` and `Math.Sign`, map to checked signed-64-bit absolute value and integer sign helpers across typed targets.
- Java `String.contains`, `startsWith`, `endsWith`, `indexOf`/`lastIndexOf`, and `String.replace` map to ordinal C#, Python, Rust, and C/C++ helpers.
- Java and C# switches accept string variable selectors and distinct string literal cases alongside integer cases.
- Java `System.out.print` and C# `Console.Write` map to no-newline output; `new int[length]` / `new long[length]`, `Arrays.fill`/`Array.Fill`, `System.arraycopy`/`Array.Copy`, `Math.addExact`..`decrementExact`, `Math.floorDiv`/`floorMod`, `checked(...)`, and `Math.Clamp` map to checked helpers.

## v0.8

- Integer scalar mode maps `break` and `continue` between Python, C, C++, Java, Rust, and Python output; Python modes accept multiline expressions and `elif`.
- Typed Java and C# frontends accept `do ... while`, loop-scoped `break`/`continue`, `++`/`--`, ternary expressions, `Math.min`/`Math.max`, integer `switch`, basic `String` operations, 1D integer arrays, and enhanced `for`/`foreach`.
- Discovery uses one parsed source snapshot for entry selection, linking, and reporting; affine and finite-domain proofs and certificate replay were hardened.

## v0.7

- Added `--from csharp` and `--to csharp` console subset support on the checked signed-64-bit typed IR.
- Added counted and `range()` loops across Python, Java, C, C++, and Rust frontends, plus `elif` and lexing improvements.

## v0.6

- Added Python cross-function explicit `ValueError` exceptions, nominal graph references with cycle-collecting runtimes, narrow native scalar generics monomorphization, and automatic `--discover` workspace discovery.
