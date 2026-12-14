# Translating a project with Universal IR

Use `umig universal` to produce a standalone target source file. This experimental route does not require a cloud service. The default `umig` command retains its strict translation policy.

## Select the source boundary

| Input | Command |
|---|---|
| One application and its local dependencies | `umig universal examples/uir_project --entry app.py --to rust -o invoice.rs --check --report invoice.json` |
| An exported function and its helpers | `umig universal examples/uir_project/pricing.py --library --export total --to typescript -o pricing.ts --check` |
| A single source file | `umig universal Main.java --to python -o result.py --check` |
| Several explicit translation units | `umig universal a.c b.c --from c --to python -o merged.py --include-dir include` |
| Independent files mirrored under a new root | `umig universal sources --repo-tree --from python --to cpp -o converted --report tree.json` |

The first command emits Rust source. Build it with `rustc --edition=2021 invoice.rs`. Running the resulting executable should print `3750` and `13500`. The second command emits a library. For a Node application calling that library, supply integers as `bigint`, for example `total(12n, 1250n)`.

Choose an explicit entry for a project. Without one, passing several files or a directory merges declarations and concatenates top-level bodies in file order. Tree mode translates each file separately and does not link imports. Repeat `--export` for several library symbols. For a Python entry, library extraction selects referenced definitions before lowering and excludes top-level execution. It assumes those definitions do not depend on import-time side effects.

## Project dependencies

Use a project-relative entry. The input language is inferred from the extension when unambiguous. Supply `--from` for directories without an entry and for ambiguous headers.

| Language | Entry-mode dependency support | Limits |
|---|---|---|
| `python` | Local modules and packages, explicit relative and named imports, import aliases, qualified references and simple package re-exports | Acyclic imports. Use the directory containing the top-level packages as root. Imported modules must be declarative. Selected built-ins and operations from math, typing and sys are recognized. |
| `javascript`, `typescript` | Relative named ES module imports and export declarations, aliases, .js specifiers referring to .ts, directory index modules | Synchronous functions, top-level arrows, simple constants, loops, arrays, string operations and console output. No npm dependency resolution, JSX, CommonJS, async functions, generics, classes or tsconfig processing. |
| `java`, `csharp` | Direct static calls to a class in a sibling file named for that class, within the same package or namespace | One utility class per file, without overloads or object state. No Maven, Gradle, NuGet or assembly resolution in this mode. |
| `rust` | External `mod helper;` declarations with calls such as `helper::twice(x)`, using helper.rs or helper/mod.rs | Direct function calls and constants. No Cargo feature resolution or general macro expansion. |
| `c`, `cpp` | One translation unit with local headers and defines. Entry mode searches the source folder, project-relative `--include-dir` values, root and include/ | This is a bounded preprocessor. It does not supply a system SDK or link separate object files. Pass additional translation units explicitly in merge mode. |

Each frontend lowers a subset of source constructs. Results can differ for dynamic typing, aliases, integer overflow, exceptions, Unicode slicing, platform libraries and calls with side effects. The C-family and Rust token parsers can still skip unfamiliar constructs. Review generated code and compare behavior with the source using representative tests before adopting any translation. Use the [repository engine](../REPOSITORY_ENGINE.md) for build discovery and isolated suite comparison.

### JavaScript and TypeScript

Input requires Node.js and the TypeScript compiler API. Install TypeScript with `npm install --global typescript` or set `UMIG_TYPESCRIPT` to the absolute path of a trusted `typescript/lib/typescript.js`. The parser reads source from stdin. No project configuration or source module is executed. Check availability with `umig doctor`.

JS/TS input uses an integer-oriented numeric model. Keep literals and intermediate integer values within the JavaScript safe-integer range. Fractional literals are rejected. The frontend does not perform full TypeScript type checking. Use consistent types and avoid implicit coercions. JavaScript output uses ES2020 modules. TypeScript output targets ES2020. When translating other languages into JS/TS, integer values are represented with BigInt and floating-point values with Number. String length distinguishes Python code points, UTF-8 byte counts and UTF-16 code units.

## Checks and artifacts

`--check` runs before publishing. A missing tool, timeout or compiler error rejects the requested output. Checks use a temporary directory and never execute the generated program. They are limited to the scopes below.

| Target | Check |
|---|---|
| Python | Python bytecode compilation |
| C, C++ | GCC or Clang syntax and type checks under C11 or C++17 |
| Java | javac with Java 17 and annotation processing disabled. Use Main.java as the output filename. |
| C# | Roslyn from the .NET 10 SDK |
| Rust | rustc edition 2021 metadata emission |
| JavaScript | Node syntax check in ES module mode |
| TypeScript | tsc with strict checking, ES2020 and no output |

Reports retain `fidelity: unverified`. A linked report records input digests, the entry, generated function names, optimization selection, output digest and requested check. A compiler check alone cannot find missing runtime dependencies or establish behavioral equivalence.

Outputs are protected by default. `--force` permits replacing regular files and reports. The CLI reserves paths, stages writes and rolls back replacements after an ordinary publication error. This is not a filesystem transaction across a crash or concurrent modification. On a failed tree conversion the CLI prints errors, returns 2 and leaves existing artifacts unchanged. The Python API returns per-file statuses including `withheld` for successful translations that were not published.

## Reproduce the smoke matrix

Run `python ci/uir_matrix.py -o matrix.json`. The script executes only the bundled addition fixture. It compares exit code, stdout and stderr to a native baseline for each distinct language pair, keeping unavailable tools separate. Use `--require-all` to require all 56 directions. This is a small regression test. It does not measure coverage of arbitrary applications.

For a larger function-level check, run `python benchmarks/real_codebases/check_roman_export.py` with the pinned Python corpus cached and Node.js installed. The script checks the source digest and compares the original Python `toRoman` function with its generated JavaScript export for every integer from 0 through 4999. Invalid inputs, exception types, the reverse converter and the original CLI are outside that comparison.
