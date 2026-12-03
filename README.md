# Deterministic Migrator Lab v0.14 — audit remediation

An offline experimental source-to-source migrator. This release prioritizes rejecting unmodeled behavior over emitting plausible but incorrect code. **It is not a production-ready general migration engine.**

The [upstream repository benchmark index](benchmarks/real_codebases/README.md) summarizes trials on 64 pinned repositories across the six source languages, with separate results for unchanged source and manually adapted cores.

## Integrated repository workflow

Run a read-only inventory, select a declared Python console target from the
report, and generate its portable workspace for one of the six output languages.

```sh
python migrator.py repository ./checkout ./repository-report --to rust
python migrator.py repository generate ./checkout 'target:pyproject.toml#demo' ./generated --to rust --legacy-portable
cargo run --manifest-path ./generated/Cargo.toml --release --offline
```

The generator accepts console declarations from `pyproject.toml` and `setup.cfg`
with local modules in a conventional project root or `src` layout. It follows
supported imports and emits the selected zero-argument function as the executable
entry. Supported returns are `None` or a portable integer exit status from 0 to
255. The result includes build files, the input hashes, and a generation report.
Compilation and behavior checks are recorded independently. The Python portable
library also supports `sum` with an integer start value and `math.prod` for integer
lists within the checked signed 64-bit model. [Repository workflow](REPOSITORY_ENGINE.md) · [Integration inventory](validation/INTEGRATION.md)

`repository cxx-port` reconstructs selected CMake executables and libraries as
C++ projects. It also accepts Meson or Ninja observations paired with a
compilation database. Select C++20 with `--cxx-standard 20`. The C++ port supports
guarded recursive includes, leading `#pragma once`, and Clang macro projection
when a cast would change a stringified or pasted argument. [Native workflow](REPOSITORY_ENGINE.md) · [Real-world expansion results](validation/EXPANSION.md)

## Incremental migration and verification

```sh
python migrator.py strangle source.c ./mixed-out --to rust --compile --trusted
python migrator.py pyo3 generate source.py ./extension-out --functions selected
python migrator.py managed Original.java ./managed-out --from java --to csharp --trusted
python migrator.py analyze rust lib.rs ./rust-analysis --trusted
```

`strangle` preserves the original C entry points and processes connected
function groups in dependency order. The Rust bridge supports scalar aliases
and selected records with compiler-probed layouts. The PyO3 generator keeps
the original Python function available for inputs outside the Rust kernel's
supported domain. Its output includes build metadata for Maturin.

`analyze java`, `analyze csharp`, `analyze rust`, `analyze mlir`, and
`analyze llvm-export` expose compiler trees and intermediate representations.
`llvm-compare`, `wasm-compare`, `fuzz`, `cycle`, and `synthesize-rules` write
verification reports for their supported inputs. Each command reports the
checks it actually ran and the scope of its result.

## New in v0.14

See [AUDIT_REMEDIATION.md](AUDIT_REMEDIATION.md) for the disposition of all 17 reported audit symptoms and outstanding release gates. This release restricts memory compatibility, hardens keyword and budget checks, adds deterministic ownership analysis and MIR derivation replay, corrects API inventory and corpus accounting, and introduces dependency-ordered SCC selection. It does not complete the original migration coverage targets. The audit source and fresh test evidence are in `validation/`.

## New in v0.13

See [CORPUS_PIPELINE.md](CORPUS_PIPELINE.md) for commands, measured coverage and the exact limitations. This release hardens scalar MIR validation, inventories compiler-resolved C/C++ API uses, scans six source languages, links observations to adapter catalogs, generates executable differential mapping tests, and adds opt-in automatic C/C++ retention and host memory/string compatibility lowering. The strict default is unchanged. No completed 1,200-repository corpus or five-project migration is claimed.

## New in v0.12

See [COMPILER_PIPELINE.md](COMPILER_PIPELINE.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for exact boundaries and the outstanding milestone inventory. New features are actual LLVM Alias Analysis, MemorySSA, ScalarEvolution and conditional libcall inspection through the LLVM C API; restricted local points-to and escape analysis; bounded typed e-graphs with SMT-gated extraction; explicit selected-function C/C++ migration retaining unselected C source; and Clang/LLD ThinLTO linking. The default strict path is unchanged. The mixed and ThinLTO paths require explicit trusted input and do not establish whole-program equivalence.

```sh
python migrator.py analyze llvm-analyses source.c analyses --trusted
python migrator.py mixed source.c mixed-output --functions f --trusted --compile
python migrator.py thinlto thin-output main.c helper.c --trusted
```

The pinned upstream corpus and Rust/.NET/MLIR/Alive2 toolchains were not available. A successful selected-function migration is not a successful whole-repository migration. Fresh measured results are in `validation/`.

## Strict-by-default release policy

The default single-file CLI and `migrator.translate()` use javac's attributed tree for strict Java-to-Python translation. The supported subset covers a public entry class with one `main`, initialized `int`, `long` and `boolean` locals, scalar expressions and assignments, braced branches, bounded `while` loops, selected `java.lang` integer APIs, and scalar `System.out` output. Java binary numeric promotion, wrapping, compound-assignment narrowing and truncating division use the shared fixed-width evaluator. Translation requires JDK 17 or newer and rejects compiler errors, unsupported constructs and exceptional execution before publishing standalone Python. C# compiler inspection and Java/C# portable migration remain explicit through `analyze csharp` and `managed`, respectively, and require the .NET 10 SDK for C#.

```sh
python migrator.py Main.java migrated.py --from java --to python
python migrated.py
python migrator.py native --help
```

The selected-function C/C++/Rust native scalar and flow routes remain available under `native`; their stated domain, trust, ABI and compiler requirements apply. They do not establish whole-program equivalence.

**Breaking change:** the prior portable checked-64-bit engine (all six languages, including rich, advanced, scalar, workspace, discovery, project and specialized compatibility modes) is no longer used implicitly. To reproduce its old behavior, explicitly pass `--legacy-portable` or call `migrator.translate(..., legacy_portable=True)` / `migrator.translate_legacy(...)`. These routes can still change source behavior and must not be represented as equivalent. Existing compatibility test suites deliberately use that API; strict regressions exercise the actual default separately. No silent fallback from the strict path is permitted.

### Hash and certificate contract

Native scalar and flow reports now expose `semantic_digest`, `provenance_digest`, and `artifact_digest` (SHA-256, versioned domains). `ir_digest` is a compatibility alias for the new normalized semantic digest; it is not comparable to the previous path-bearing hash. The semantic digest excludes source spans, raw source digests and validation status, but retains typed operations, names, source profile, declared bounds and ordering. It is a normalized IR identity, **not** a decision procedure for semantic equivalence. Provenance includes original IR locations, source content digests, validation metadata and transformation records. Flow project provenance also includes recorded build contexts. Artifact identity hashes the sorted relative generated file paths and byte hashes, excluding the self-referential report. `code_digest` still hashes generated code bytes; `report_digest` still covers the report and may vary by machine. Project-level digests are also reported for selected scalar exports.

UBSan verification probes compiler linking and execution with the requested instrumentation; it selects Clang first and GCC/G++ if the probe fails. No requested sanitizer is silently removed. A missing working toolchain is recorded as `TOOL_UNAVAILABLE`, not as proof or equivalence. Compiler-backed AST extraction still needs Clang.

Current validation evidence is in [validation/README.md](validation/README.md). Historical results are clearly separated and are not evidence for this release. See [ARCHITECTURE.md](ARCHITECTURE.md) for remaining work.

## Legacy compatibility usage (not equivalence-verified)

Use Python 3.12 or later for the repository and full test suite (validated here on Python 3.13). Earlier versions are not certified. Compiler inventory requires POSIX resource limits. Choose a new output path and use `Main.java` when targeting Java.

```sh
python migrator.py input.py output.rs --legacy-portable --from python --to rust
python migrator.py Program.cs output.cpp --legacy-portable --from csharp --to cpp
python migrator.py input.c Main.java --legacy-portable --from c --to java
```

Use `python`, `c`, `cpp`, `java`, `rust`, or `csharp` with either language flag. With `--legacy-portable` and no mode flag, the migrator tries the typed frontend first and then the source language's advanced frontend when the typed subset cannot handle the input. `--rich` selects the typed subset directly. `--advanced` selects the advanced frontend for objects, references, or generics where supported. C# input uses its typed frontend in all single-file modes. `--scalar` selects the original integer-only frontend for the other five source languages. `--no-opt` disables scalar IR optimization.

The typed Python frontend supports a bounded command-line subset in legacy mode. It lowers `len(sys.argv)`, indexing of user arguments, integer exit codes from 0 to 255, and `os.path.getsize` on regular files. It also supports multi-argument `print`, procedures, and inference of a string parameter used as a file path. Numeric lowering supports bounded constant integer powers and integer true division by a positive power of two followed by checked truncation with `int()`. Access to `sys.argv[0]`, arbitrary standard-library calls, and Python-specific tracebacks are outside this subset. Native file and argument handling uses the target platform's path APIs. The unchanged `basic-python-cli` repository was compiled and run on five targets. [Engine recheck](benchmarks/real_codebases/PYTHON_PILOT.md#engine-recheck)

```sh
python migrator.py examples/graph_and_exceptions.py generated.c --legacy-portable --from python --to c --advanced
gcc -std=c11 -O2 generated.c -o program
./program
python migrator.py examples/graph_and_exceptions.py Main.java --legacy-portable --from python --to java --advanced
javac Main.java && java Main
python migrator.py examples/project generated --legacy-portable --from python --to cpp --discover
python migrator.py examples/csharp_project/project.json generated-dotnet --legacy-portable --from python --to csharp --project
dotnet run --project generated-dotnet/UniversalMigrator.csproj --configuration Release
python verify_program.py verify examples/finite-proof.json
```

Use `--workspace` for explicit multi-language scalar manifests, `--project` for Python manifests, or `--discover` for flat scalar projects. Select one mode at a time. `--entry` accepts a discovered module or filename. Generated C and C++ parallel code uses Windows threads on Windows and C11 threads on other platforms. Pass `-pthread` where required by the native toolchain.

## Historical compatibility conversion coverage

- All six targets can emit the supported advanced programs, including Python objects with cyclic references and explicit exceptions, restricted C and C++ references, Java scalar-field objects, Rust mutable borrows, and the supported generic specializations.
- Python supports simple f-strings with integer, boolean, and string expressions, conditional expressions, and scalar augmented assignments. Python string length counts Unicode code points on every target.
- Java supports declared or existing-variable counted loops, scoped block locals, single-statement loop bodies, and string expressions passed to console output. C# supports top-level console statements as well as one static entry class.
- Rust supports inferred scalar locals, bounded ranges, scalar augmented assignments, and simple `print!` and `println!` output. C and C++ support implicit `main` success and same-file scalar prototypes. C++ also supports single-value `std::cout` output and optional `std::endl`.
- Native binary64 division preserves IEEE behavior for signed zero, infinity, and NaN on the tested toolchains. Python division by zero still raises. Boolean console output follows the source language's casing.

The C# backend uses modern .NET behavior for ordinal searches with an empty search string. [Microsoft Learn](https://learn.microsoft.com/en-us/dotnet/core/compatibility/core-libraries/5.0/lastindexof-improved-handling-of-empty-values)

## v0.9 changes

- Java local `var` declarations now infer the shared typed-IR type from their initializer, matching the existing C# `var` path. Inference is limited to initialized values already supported by the typed subset.
- Java `Math.abs` and `Long.signum`, plus C# `Math.Abs` and `Math.Sign`, map to checked signed-64-bit absolute value and integer sign helpers across typed targets. `abs(Long.MIN_VALUE)` reports overflow consistently.
- Java `String.contains`, `startsWith`, and `endsWith` map to C# ordinal string matching, Python membership/prefix/suffix checks, Rust string methods, and C/C++ byte-sequence helpers. C# supports `Contains` directly and requires `StringComparison.Ordinal` for `StartsWith` and `EndsWith` so culture-sensitive comparisons are never silently changed.
- Java `indexOf`/`lastIndexOf` and C# `IndexOf`/`LastIndexOf` with `StringComparison.Ordinal` map across typed targets. Returned positions count UTF-16 code units, matching Java and .NET string indexing.
- Java `String.replace` and C# ordinal `string.Replace` map to Python, Rust, C, and C++ literal sequence replacement. To keep empty-pattern behavior portable, the search value must be a nonempty string literal; replacement text may be empty.
- Java and C# switches now accept string variable selectors and distinct string literal cases alongside integer cases. They lower to value-based string comparisons with direct case `break`, `return`, and optional `default`; fallthrough and case-local declarations remain unsupported.
- Java `System.out.print` and C# `Console.Write` now map to no-newline output on Python, Java, C#, Rust, C, and C++. Their existing `println`/`WriteLine` forms continue to add one line ending.
- Java and C# now accept zero-filled sized integer arrays (`new int[length]` / `new long[length]`) in addition to initializer lists. Length expressions are evaluated once, and negative or unrepresentable lengths fail through a target-specific runtime error path.
- Java `Arrays.fill(array, value)` (with `import java.util.Arrays`) and C# `Array.Fill(array, value)` lower to a single-evaluation loop over integer arrays. Array writes remain restricted to entry code, matching the existing mutation subset.
- Java `System.arraycopy` and the five-argument C# `Array.Copy` map to overlap-safe integer-array copies with range checks and left-to-right, single evaluation of all arguments across Python, C, C++, Java, Rust, and C# targets. Array copy remains restricted to entry code.
- Java `Math.addExact`, `subtractExact`, `multiplyExact`, `negateExact`, `incrementExact`, and `decrementExact` map to the checked integer operations already used by the typed IR. Java `Math.floorDiv`/`floorMod` keep floor semantics across targets; C# `checked(expression)` maps to the same checked integer domain, and `Math.Clamp` maps to a three-argument checked clamp helper.

## v0.8 changes

- The integer scalar mode maps `break` and `continue` between Python, C, C++, Java, Rust, and the Python output backend. Both statements are restricted to `while` loops; Python's `for` loops remain in the advanced range-loop mode.
- All Python modes accept multiline expressions, signatures and calls inside delimiters, explicit backslash continuations, and trailing positional commas. Integer mode accepts `elif`.
- The typed Java and C# frontends accept `do ... while` loops plus loop-scoped `break` and `continue`. Java `do` bodies must be braced. C# `for` loops now run the iterator on `continue`; Java accepts restricted `for (existing = initial; condition; update)` loops, with one variable and one update. The typed backends preserve first execution and continue behavior when targeting Python, C, C++, Java, Rust, or C#; use `--rich` for Java input outside the direct C# target path.
- Java statement updates now accept prefix/postfix `++` and `--`, plus `+=` and `-=`, matching the C# scalar statement subset. Java and C# also accept conditional expressions (`condition ? yes : no`) and map them to equivalent lazy expressions in all typed targets.
- Java `Math.min`/`Math.max` and C# `Math.Min`/`Math.Max` map as integer intrinsics across typed targets, including Python's `min`/`max`, Rust helpers, and C/C++ helpers. Floating-point overloads remain unsupported.
- Java and C# typed input accepts restricted integer `switch` statements with an `int` variable selector in Java or an `int`/`long` selector in C#, distinct integer literal cases, an optional default, and a direct `break` or `return` at the end of each arm. They lower to conditional branches for all typed targets. Case fallthrough, case-local declarations, and nested switch-break control are outside this subset.
- Java `String` and C# `string` values now share concatenation, UTF-16 length (`s.length()` / `s.Length`), emptiness checks (`s.isEmpty()` / `string.IsNullOrEmpty(s)`), and value equality (`a.equals(b)` / `a == b`) across typed targets for non-null strings. Java `==` reference identity and C# null-specific behavior are outside this subset.
- Java and C# typed input accepts one-dimensional `int[]`/`long[]` arrays initialized with `new ...[] { ... }`, element reads and writes in entry statements, postfix `++`/`--`, `+=`/`-=` element updates, and array length. Array elements are signed-64-bit integers; multidimensional arrays, other element types, and array mutation inside functions remain unsupported.
- Java enhanced `for (int item : values)` and C# `foreach (var item in values)` loops are supported for those integer arrays. The loop variable is scoped to the loop, and `continue` advances to the next element across typed targets.
- Java and C# `int`/`long` declarations use the migrator's checked signed-64-bit integer domain. This deliberately gives one portable integer model across targets; source-specific 32-bit wrapping is outside this subset.
- Typed native conditions compose comparisons with short-circuit operators and accept `else if`. The C and C++ advanced loop parsers distinguish contiguous increment and decrement operators from separate arithmetic operators. C# respects block scope, permits sibling blocks to reuse local names, and accepts decimal digit separators and regular Unicode string escapes.
- Discovery uses one parsed source snapshot for entry selection, linking and reporting. It selects the Python module with entry statements when there is exactly one and distinguishes same-file C/C++ forward declarations from imports. Project and workspace manifests reject duplicate JSON keys. Reports hash the original source bytes and generated output bytes. Migration preserves existing destinations and cleans up new output after handled write failures.
- Affine proofs handle singleton input intervals and show a concrete input on a mismatch. Finite-domain proofs accept function-only C, C++, Java and Rust inputs. The `prove` command accepts `--budget` for each execution and `--max-cases` for the input tuple limit. Use `--optimize-left` or `--optimize-right` to check either side with scalar optimization. Certificate replay checks the exact types of recorded claims. Bundled v1 certificates remain valid.

## v0.7 changes

### C# and .NET

`--from csharp` accepts a console class with static scalar methods and one `static void Main`. `--to csharp` emits a C# console program from the supported typed scalar frontends. The subset includes `int`, `long`, `double`, `bool`, and `string` values, arithmetic and comparisons, calls, `if`/`else`, `while`, restricted `for` loops, and integer `Console.WriteLine`. The typed IR normalizes `int` and `long` to its checked signed-64-bit integer domain. A `for` loop supports one scalar initializer, a required condition, and one assignment or increment/decrement update. `--project`, `--workspace`, and `--discover` create a `Program.cs` with a no-package .NET 10 project file.

### Counted and range loops

The advanced Python frontend translates `range(stop)`, `range(start, stop)`, and `range(start, stop, step)` with single, left-to-right bound evaluation, negative steps, `break`/`continue`, and Python's zero-step error. Explicit exception mode continues to reject the two- and three-argument forms. The Java scalar frontend supports basic `for` loops with a declaration or assignment initializer, optional condition/update clauses, one simple assignment update, and normal `break`/`continue` behavior; enhanced `for` and increment operators remain unsupported.

The C and C++ reference frontends support restricted scalar basic `for` loops with correct initializer scope, update timing, and nested `break`/`continue` behavior. C loop declarations are `int64_t`; C++ supports the scalar types already recognized by that frontend. Both require boolean conditions when present and reject comma-separated clauses. The Rust reference frontend supports only bounded signed-64-bit `for name in start..end` and `for [mut] name in start..=end` forms. It evaluates bounds once in order, scopes the binding to the loop, and handles inclusive `i64::MAX` without overflowing. General iterators, patterns, open-ended ranges, and other language-specific loop clauses remain outside these subsets.

These additions were checked against the [Python Language Reference](https://docs.python.org/3/reference/compound_stmts.html#the-for-statement) and [range type documentation](https://docs.python.org/3/library/stdtypes.html#ranges), [Oracle Java Language Specification §14.14](https://docs.oracle.com/javase/specs/jls/se17/html/jls-14.html), the [Microsoft C# statements specification](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/language-specification/statements) and [iteration statement reference](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/statements/iteration-statements), [WG14 N3220](https://www.open-std.org/jtc1/sc22/wg14/www/docs/n3220.pdf), the [WG21 basic `for` statement](https://eel.is/c++draft/stmt.for), and the [Rust Reference on range expressions](https://doc.rust-lang.org/reference/expressions/range-expr.html) and [operand evaluation order](https://doc.rust-lang.org/stable/reference/expressions.html#evaluation-order-of-operands).

### Grammar, correctness, and performance

Python `elif` now lowers to nested conditional branches. The scalar C/C++ reference frontends preserve defined short-circuit sequencing for direct effectful calls, while still rejecting unsequenced compound effects. Native comparison precedence and unsupported comparison chains are checked explicitly; the Rust lexer accepts nested block comments. Regression tests cover these cases and malformed workspace/proof keys.

Both Python lexers skip horizontal whitespace without invoking the token regex, and token objects use slots. On a synthetic 10,000-function typed input, a cProfile run fell from 3.60 to 3.20 seconds (about 1.13× overall); typed lexer self time fell from 0.92 to 0.77 seconds. This is a narrow parser workload and does not establish general speedups. It does not achieve or imply a 1,000× improvement.

## v0.6 changes

### Cross-function exceptions (Python input)

The advanced frontend now supports explicit `raise ValueError("literal")` and `try`/`except ValueError` across function calls, nested handlers, recursive calls, rethrowing via a new explicit raise, returns within try/except, and loop control. The lowering uses a pending exception channel and ordered guarded ANF operations, so later argument evaluation, side effects and return operations are skipped after a raise. C/C++ uses an original explicit pending channel, not `longjmp`. The generated function returns a placeholder while propagating the pending state; the caller never consumes the placeholder. Unhandled explicit exceptions terminate with a nonzero status and a ValueError/message marker; target exception class and traceback may differ. Explicit exceptions combined with parallel map are deliberately rejected. Implicit errors, exception bindings, bare rethrow, arbitrary exception hierarchies, `finally`, `else` on try, context managers, general async exceptions and definite-assignment merging for new try-local variables remain unsupported. Functions must satisfy the conservative ordinary-return analysis, even if they would always raise.

### Nominal graph references (Python input)

`from __future__ import annotations`, integer fields, class-reference fields, `Node | None` nullable annotations, `None`, `is None` / `is not None`, nested field reads, reference assignment and cycles are supported for restricted classes. Constructors still initialize fields directly from parameters; inherited constructors, overriding and closed-world dynamic dispatch are retained. Nominal graph mode is activated by the future-annotations import or a constructor with nominal reference parameters. Source programs must have valid Python annotations; self/forward references normally need the future import. The valid runtime domain excludes null dereferences. Optional receivers are not automatically narrowed for method calls. No nested assignment receivers, general polymorphic containers, object identity comparison except with None, user finalizers or multiple inheritance. Native Java object input remains integer-field only.

C/C++ records have separate integer and reference slots. The original iterative mark-and-sweep collector follows strong references from explicit root frames and reclaims unreachable cycles. Ordinary strings and lists retain their prior runtime representation. The collector's object lookup is linear, which limits its use with very large heaps. Python and Java use native managed references. Rust emits a safe-code, thread-local tracing arena with reusable slots and RAII root frames. A historical run with rustc reported nine successful Rust-target graph and exception cases in `test_managed_graph_exceptions.py`. Those results cover the tested cases.

### Native generics

`--advanced` recognizes C++ `template<typename T>` / `template<class T>`, Java `static <T>`, and Rust `fn name<T>` functions. This is a narrow monomorphization subset: one inferred type parameter, scalar argument instantiations, T/bool parameters, T result, and bodies returning a T parameter or selecting T parameters using a bool parameter. Arbitrary generic operators, overloads, explicit type arguments, bounds, traits, template metaprogramming, non-scalar identity semantics and generic classes are rejected. Generics cannot currently be combined with native pointers/classes in the same frontend. C++ and Java source execution tested; Rust source parsing/generation only.

### Automatic workspace discovery

`--discover` scans a directory tree deterministically, recognizes six source suffix families, identifies an entry, and emits a reproducible workspace manifest. Discovery requires regular source files, a directory tree free of source symlinks and junctions, and an output path outside the input directory. An explicit workspace manifest can specify mixed-language modules.

Python CLI discovery supports declarative `argparse` schemas with text options,
Boolean switches, grouped short flags, and default-value help formatting.
Use `--discover --legacy-portable` for this standalone route. The supported
schemas and their cross-language verification are documented in
[Portable semantic expansion](validation/PORTABLE_SEMANTICS.md).

- Python follows supported import dependencies from `--entry` or from a unique script with a top-level `if __name__ == '__main__'` guard. The portable scalar frontend supports `range(stop)`, `range(start, stop)`, and integer locals initialized to `None` and read under a matching identity check. Command-line support includes bounded ASCII decimal conversion, argument indexing, and string exit diagnostics. Argument zero uses the generated program's launch name, or `Main` for Java.
- Repeat `--unit` with the source files of a build target to scope discovery inside a mixed-language repository. C and C++ also accept ordered, project-relative `--include-dir` paths for quoted and angle-bracket headers. Header hashes and search paths are recorded. Portable preprocessing supports whole-header guards, integer and empty macros, and branches with literal conditions, locally tracked macro state, or `__cplusplus`.
- Java resolves explicit imports of local project classes and checks their visibility. With `--entry`, it follows local class dependencies within the entry's package source root. C# resolves class-qualified calls through supported namespaces and top-level `using` declarations for workspace namespaces. Workspace linking checks signatures and requires an acyclic call dependency graph.
- Rust resolves out-of-line `mod name;` declarations in `name.rs` or `name/mod.rs`. Workspace code can import scalar functions from explicit `self::` and `crate::` module paths, including aliases and grouped imports. With `--entry`, discovery follows the module graph.

For a Clang-checked C-to-C++ port of a selected build target, repeat `--unit` for the C translation units. The port emits a C++ file per unit, resolves project headers through the given search paths and records all input hashes. Use `--define NAME` or `--define NAME=integer` for build definitions supplied to both the source and the generated units.

```sh
python migrator.py path/to/project generated --from c --to cpp --legacy-portable --cxx-port --unit main.c --unit src/library.c --include-dir include
```

### Python scripts with the CPython runtime

`--cython-script` emits a C or C++ translation unit with an executable entry point. It compiles the supplied script without executing it during migration. Build and link the output against the same CPython ABI and provide the script's runtime dependencies. This mode is useful for scripts that use Python libraries such as `argparse`. It retains CPython and is opt-in under `--legacy-portable`.

```sh
python migrator.py path/to/script.py generated.c --from python --to c --legacy-portable --cython-script
```

Use `--console-entry` with `--cython-package` to emit a launcher for a package's declared console command.

```sh
python migrator.py path/to/package generated --from python --to cpp --legacy-portable --cython-package --console-entry package.cli:main
```

Build `console.cpp` as a separate executable linked against the same CPython ABI as the generated extensions. Make the built package and its dependencies importable by that interpreter. The launcher passes arguments to the declared function through `sys.argv` and propagates its exit status.

The [corpus feedback pipeline](CORPUS_PIPELINE.md#corpus-to-engine-feedback-pass) records this mode's results alongside the portable discovery results.

### Finite-domain exact verification

`verify_program.py` interprets the original checked-i64 scalar IR independently. It exhaustively compares pure integer-returning functions over every tuple in a declared finite integer domain, including conditionals, loops, calls and bounded recursion. A mismatch produces a counterexample; overflow, division by zero, recursion/step/domain budget limits reject the proof as inconclusive. Certificates include both original source texts, parameters, budgets, case count and an outcome hash; verification reconstructs the full computation instead of trusting the hash. This is an exact finite-domain proof of IR return equivalence, **not** proof of emitted native code, arbitrary programs, inputs outside the domain, or general termination. Existing affine-expression proofs remain available via `proof.py`.

```sh
python verify_program.py prove left.py right.c --left-lang python --right-lang c \
  --left-fn sum_to --right-fn sum_to --domains '{"n":[-10,100]}' --output certificate.json
python verify_program.py verify certificate.json
```

## Tests and results

For the native execution checks, put GCC and G++, a Java JDK, Rust, and the .NET 10 SDK on `PATH`. On Windows, the single-file C# tests can also use Visual Studio's Roslyn `csc.exe` via `CSC`. The differential suites accept `CC` and `CXX` as compiler executable names or paths. They probe for sanitizers before applying flags. The collector stress reports record which sanitizers and leak checks ran. Some standalone scripts write JSON reports alongside their source files.

```sh
python -m unittest discover
python -m unittest test_conversion_matrix
python test_migrator.py
python test_scalar.py
python test_properties.py
python test_advanced.py
python test_managed_graph_exceptions.py
python test_native_generics_references.py
python test_finite_domain_proofs.py
python test_python_grammar.py
python test_c_language_gaps.py
python test_cpp_language_gaps.py
python test_java_language_gaps.py
python test_c_for.py
python test_java_for.py
python test_csharp.py
python test_csharp_wide.py
```

Cyclic GC stress tests run 20,000 iterations per C/C++ target and validate that a retained cycle stays readable while unreachable cycles are reclaimed. The legacy compatibility compiler uses a checked signed-64-bit integer contract. Floating-point equivalence is scoped to tested cases.

## Remaining scope (not completed)

| Area | Current limit |
|---|---|
| Grammar and typing | Six restricted handwritten grammars; complete language standards, preprocessing, annotations, width/promotion/wrapping, dynamic Python and arbitrary precision remain incomplete. |
| Objects and collections | Restricted Python nominal cyclic graphs; Java scalar-field objects; arbitrary C++ object layout, generic containers, nested lists and full object semantics not implemented. |
| Pointers and ownership | Previous restricted nonescaping scalar pointers/references and direct mutable Rust borrows; no arbitrary pointer arithmetic, casts, unsafe semantics, lifetimes or general borrow inference. |
| Memory | C/C++ graph tracing tested; Rust graph arena compiled/run on the listed fixtures; no general runtime/finalizer/weak-reference implementation. |
| Generics | Narrow native scalar pass-through/selection plus previous Python generic specialization; not full language generic systems. |
| Exceptions | Explicit Python ValueError subset; no general exceptions, native exception frontends, implicit exceptions or finally. |
| Concurrency / async | Previous pure parallel map and direct coroutine calls only; no general scheduling, synchronization, cancellation or async I/O. |
| Standard library / ecosystem | Small existing mappings only; arbitrary third-party frameworks, dependencies, native APIs and build tools remain unsupported. |
| Repository migration | Flat scalar projects or explicit workspace manifests; not full arbitrary repositories or mixed-language FFI. |
| Verification | Scoped affine and exact finite-domain IR proofs, differential tests, sanitizers; no general whole-program equivalence. |
| Native compiler core | Python implementation remains; Rust rewrite/SIMD lexer not implemented. |

