# Changelog

This file preserves the v0.6–v0.14 release history moved from `README.md`. See [docs/ROADMAP.md](docs/ROADMAP.md) for the v0.15 Phases A–E milestone ledger.

## v0.16.0 (working tree)

- **Repository overhaul & full refactor (`refactor/compiler-backed-routes`):**
  - **Clean root & package layout:** moved all 112 root `test_*.py` modules into `tests/` (with `tests/conftest.py`), consolidated 61 loose root `.py` modules into structured packages (`universal_migrator/{cli,io,frameworks,bridges,legacy}`, `compiler_pipeline/native/`, `adapter_catalogs/`), and removed 4 obsolete compatibility shims (`brace.py`, `csharp.py`, `advanced.py`, `rich.py`). Only `migrator.py` remains in root as a thin CLI entry and compatibility facade (`umig = "universal_migrator.cli:main"`). `296/296` package modules import cleanly.
  - **Shared compiler-backed route toolchains:** extracted `compiler_pipeline/routes/roslyn_toolchain.py` and `compiler_pipeline/routes/node_toolchain.py` alongside `javac_toolchain.py`, eliminating duplicated `csc.exe`/Roslyn DLL and Node/TypeScript discovery across `java_csharp`, `csharp_java`, `ts_python`, `uir/frontends/ecma.py`, and `doctor.py`.
  - **Strangler & flagship completions:** refactored `universal_migrator/strangle_exec.py` to a `_ROUTE_HANDLERS` lookup table and wired compiler-backed `java -> python` directly to `umig java-python` (no `--trusted` required); added `manifest_from_route_report()` to `compiler_pipeline/flagship_cert.py` and unified `benchmarks/real_codebases/flagship_verify.py`.
  - **Expanded `--idiomatic` / `--idiomatic-bounded` C# rewrites:** `compiler_pipeline/java_csharp/idiomatic.py` now implements **7** ABI-preserving `proved` rewrites (`#6`, `#8`, `#10`, `#11` extended to `Double`/`Float`/`Character`/`Short`/`Byte` exact literals, `#13`, `#14` redundant double cast, and `#15` extended to brace-less & fall-through forms) plus **4** opt-in literal-guarded `bounded` rewrites (`#20`–`#23` via `--idiomatic-bounded`), verified live against OpenJDK 17 and Roslyn `csc`.
  - **Probe-backed route tests, `SQLException`, & `Proxies.java` promoted:** added `validation/probes/cases/` differential regression tests to `java-python`, `ts-python`, and `csharp-java` (fixing bare `ArrayInitializerExpression` in `CSharpJavaTranslator.cs`); allowed `java.sql.SQLException` + constant `DriverManager#getLogWriter() -> null` and promoted `Proxies.java` to `compiler_pipeline/java_csharp/conformance/` (**38/38** conformance programs pass call-by-call). Documented exact trap/refusal boundaries for the remaining 2 pending programs (`LocaleFormats`, `GenericsReflect`).
  - **Live flagship certificates & full 112-module verification:** verified `flagship_verify.py` live (`python-semver`: 255/255 C++ & 255/255 Rust; `commons-codec`: 334/334 Python; both Ed25519 certificates verified via `umig verify-cert`), `ci/uir_bounds.py` exit `0`, and verified all 112 test modules with `0` failures.
  - **Lint cleanup:** resolved 648 Ruff `I001`/`UP037`/`RUF021` diagnostics across packages while keeping `LEGACY_PORTABLE_FILES` strictly within the 3,535-line P0 freeze cap.

- **Universal engine, all routes:** variables and lists changed by reference, globals of C and C++, queues and stacks, Rust `Option`, `sorted`/`min`/`max` with `key=`, TypeScript interfaces as records, objects shown with `toString`, and Java `printf` for whole numbers and text. Fixed wrong results: Rust characters in lists, maps, options and enums printed as numbers, and C functions that write into a `char` buffer of their caller.
- **Universal engine compile fixes:** TypeScript modules containing structs now emit `export {};` so user class names (e.g. `Cache`) do not collide with DOM globals; `list_fill` elements now narrow from struct fields and constructor/call sites, and C++ `list_fill` uses the declared element type. Added TypeScript non-null `array.pop()!` lowering inside classes that declare their own `pop`, C `printf` dynamic-width `%*s`/`%-*s` support (`_um_c_pad_str`), and `deepcopy` on duplicated AST nodes in chained/expression assignments (`brace_base.py`). `benchmarks/unseen` now reaches **127/182 match**, 48 refused, 7 intentional exit-70 traps (`Expr.java`), **0 compile failures**, **0 wrong outputs**.
- **C to safe Rust (`umig c-rust`) expanded:** adds `bool`, `float`/`double`, `ptrdiff_t`/`ssize_t`/`intptr_t`/`uintptr_t`, `typedef`, `enum` with constant expressions, `struct` (scalar, nested, fixed-size array fields), single-level pointers to any scalar/struct type with call-graph fixed-point mutability and single-struct reference inference (supporting recursion and mutual recursion), scoped `malloc`/`calloc`/`free` → `Vec<T>` with use-after-free/double-free/escape checks, pre/post `++`/`--` and assignment/comma expressions with unsequenced modification rejection, grouped `switch` cases, and safe `<string.h>`/`<ctype.h>`/`<math.h>`/`<stdlib.h>`/`<stdio.h>` helpers. Adds opt-in `--c-abi` generating a separate `ffi/` `staticlib` bridge crate and `include/migrated.h` while keeping `src/lib.rs` `#![forbid(unsafe_code)]`, plus the `c-rust-v1` JSON schema and [docs/C_RUST.md](docs/C_RUST.md). Verified on 93/93 pinned `antirez/smaz` vectors and an end-to-end C-caller bridge link.
- **Windows MSVC linker auto-discovery for Rust:** `compiler_pipeline/native_tools.py` locates Visual Studio's MSVC `link.exe` (ignoring GNU coreutils `link.exe`) and Windows Kits 10 `LIB`/`INCLUDE` paths so `umig doctor`, `umig c-rust`, and the differential oracle link native Rust binaries without a Developer Command Prompt.
- **Java to C# checked `--idiomatic` rewrites:** opt-in `compiler_pipeline/java_csharp/idiomatic.py` applies four ABI-preserving `proved` rewrites (`#8`, `#11`, `#13`, `#15` from `docs/design/IDIOMATIC_CSHARP.md`) to generated user code while skipping strings and comments, verified live against OpenJDK 17 and Roslyn `csc`.
- **P2 differential oracle expanded:** `compiler_pipeline/oracle_data.py` now generates read-only list parameters, shared-object alias mutations, and order-independent map value sum loops. Live 8-direction `ci/oracle_nightly.py` run (`python-rust` 28/28, `python-cpp` 28/28, `python-java` 30/30, `python-csharp` 30/30, `rust-python` 30/30, `java-python` 30/30, `c-python` 15/15, `cpp-python` 30/30) generated 225 programs, accepted 221 (98.22%), and matched **221/221** with both `opt=False` and `opt=True` (100.00% reliability, 0 runtime mismatches, 0 opt divergences, 0 build failures, 0 timeouts).
- **Z3 SMT verification ready:** Installed `z3-solver` 5.5.0.0; all 15 SMT contract verification tests in `test_uir_verification.py` pass (`34 passed, 8 skipped, 0 failed` across `test_uir_verification.py`, `test_llvm_incremental.py`, and `test_roadmap_regressions.py`). `umig doctor` reports both `smt_proofs [ready]` and `certificates [ready]`, and `umig universal --contracts` on `examples/uir_project/pricing.py` exited 0.
- **Flagship corpus differential gates:** `benchmarks/real_codebases/semver_universal.py` checks 255/255 `python-semver` 3.2.0 cases across Python, C++17, and Rust via `umig universal`; `benchmarks/real_codebases/codec_python.py` checks 334/334 Apache Commons Codec 1.17.1 cases across all 13 suites (`Hex`, `Base16`, `Base64`, `Base32`, `Soundex`, `URLCodec`, `MurmurHash3`, `CRC32`/`32C`, `PercentCodec`, `QuotedPrintableCodec`, `Metaphone`, `DoubleMetaphone`, `DigestUtils`) across OpenJDK 17 and Python via `umig universal`.
- **Zero-declaration UIR rejection (closes P1 / P0.3):** `migrate_source()` now rejects non-empty, non-comment sources that produce zero lowered declarations or statements (closing the 4 zero-counted pinned corpus shells).
- **Flagship certificate pipeline (`compiler_pipeline/flagship_cert.py`):** builds, validates, and Ed25519-signs canonical evidence manifests from `c-rust` crates and flagship differential gate reports (`tested-only` / `unverified`, never unproved `proved`).
- **Multi-component strangler runner (`umig strangle-run`):** `universal_migrator/strangle_exec.py` (schema `strangle-execution-v1`) automates dependency-ordered execution across `c → rust` (CMake + `--c-abi` + `CMakeLists.strangle.cmake`), `java → csharp` (Maven + sibling `libraries` wiring), `python → rust` (`pyo3`), `c → cpp` (UIR + syntax check), and `java/csharp → python` (`managed_bridge`, `--trusted`), emitting per-step certificate manifests and blocking downstream dependents on upstream failures.

- **Java to C#: dynamic proxies.** `Proxy.newProxyInstance`, `getProxyClass`, `isProxyClass` and `InvocationHandler.invokeDefault` work for translated interfaces, checked by a conformance program.
- **Universal engine:** widths and fixed decimals in formats from C, Rust and Python; C enums, matrices, structs written with braces and local pointers to structs; Python properties, and `any`/`all` over nested loops.
- **Fixed wrong results in the universal engine:** changes to a row, a field or an array given to a function were lost in C++ and Rust; `%u` of a negative number; arrays with fewer values than their size; hex and octal escapes in C text; letters such as é in C# output that goes to a file; an overridden Python method that its base class calls, in C#; a cast of a large unsigned number to `long long`, in Python. Written-out lists take the type of the place they go to, so more programs compile.
- **Java to C#: charsets, buffer views and path hashes.** All 104 one-byte charsets of JDK 17 work, with tables read from your JDK. `asIntBuffer()` and similar views and `Path.hashCode` work.
- **Fixed in Java to C#:** a call could reach the wrong overload when a subclass has one that also fits; for example `Writer.write(int)` on an `OutputStreamWriter` wrote the number as text. `PrintStream` ignored its charset, and its flushing, closing and overridden `print` methods differed from Java. `Float.NaN` and `Double.NaN` had the wrong sign bit. `String` from bytes now checks its bounds as Java does.
- **Java to C#: Commons suites measured again.** Lang 4,329 of 4,369 (was 4,269), CLI 498 of 498 (was 497), Codec 971 of 973 and Text 1,220 of 1,224 as before.
- **Java to C#: fixed.** `--keep` failed for a class of a `--library`. `Constructor` had no `toString`, `equals` and `hashCode` of its own; the same check over all hand-written classes found four more without Java's `toString`, which now stop by name. New: the typed getters and setters of `Field`, `void.class` in a stream, a Greek sigma next to punctuation.
- **Java to C#: the contents of annotations.** `getAnnotation`, `getAnnotationsByType`, `getParameterAnnotations` and `getDefaultValue` work with inherited and repeated annotations. `getDeclaredFields` works for enums. Fixed: `Field.isSynthetic` was always false.
- **Java to C#: object streams.** `ObjectOutputStream` and `ObjectInputStream` give the same bytes as Java 17, checked by four conformance programs. Exceptions, `StringBuilder`, atomic classes and lambdas in a stream stop by name.
- **C to Rust (`umig c-rust`), first version:** functions over integers and byte buffers become a Cargo project without `unsafe`. `--compare` and `--tests` run the C original beside it. Everything else is refused by name.
- Repository planning reads and plans large projects with bounded memory, and the container suite limits output, swap and open files.
- `compiler_pipeline/lir.py` is split into adapters, passes and SSA construction. The `umig-lir-v1` format is unchanged.
- **Fixed: 45 more wrong results in the universal engine**, found by 50 small probe programs and now a test. Among them: arguments dropped from Python's `find`, `startswith`, `replace`, `split`, `encode` and `hex`, a missing text found at -1 by `index`, `isinstance(1.5, int)`, division of floats by zero, `divmod` of floats, ties in `round`, Java's and C#'s division by zero in C, C#'s `Math.Abs`, `leading_zeros` of a Rust `u8`, and lists compared by content instead of identity. Each now gives the source's result, stops, or is refused.
- **`float` of 32 bits is refused** instead of being computed with 64.
- **Java to C#: methods by reflection, method handles, `PropertyChangeSupport`, and other languages.** `Class.getMethod`, `getMethods` and `Method.invoke` work for your own classes, and generic types can be read. Numbers, money and dates are written as the JDK does in all of its locales, with the Buddhist and Japanese calendars.
- **Fixed in Java to C#:** a write to a `volatile` field could be overtaken by a later read, so two threads could each miss the other's write. `equalsIgnoreCase` and `regionMatches` missed the case of letters outside the basic plane, such as Deseret. `en_AU`, `en_CA` and `en_GB` used US number symbols, which is wrong for exponents in Australia. Every Java thread took 64 MB, so a program with many threads could fail or hang. `--compare` could hang when an exception escaped the tracer in a second thread.
- **Fixed wrong results in the universal engine:** `switch` fall-through, `finally` and `catch` order, names hidden by an inner block, C and C++ `unsigned` and narrow arithmetic, compound assignment between whole and decimal numbers, Java's division of the smallest number by -1, shift counts wider than the number from Java and C#, text lost when a C++ program stops on an error, and the exit code of a C program whose `main` ends without `return`.
- **Whole numbers that no longer fit stop the program** instead of wrapping: Python's in C, C++, Java, C# and Rust, and Rust's in every target.
- Rust `panic!`, `assert!`, `assert_eq!`, `unreachable!` and `todo!` translate. Java `==` on texts and functions that change a global variable are refused by name.
- **Java to C#: Apache Commons CLI, Text and Lang** translate with their own test suites. New in the runtime: dates, time zones, currencies, `Locale`, resource bundles, files, system properties, thread groups and uncaught exception handlers, fields and arrays by reflection. The JUnit gate runs nested and dynamic tests, passes options to the JVM, and stops a test that hangs.
- **Fixed wrong results in the universal engine**, found by running small programs in every target: slices with a step (`s[::-1]`) lost the step in C, Java, C# and Rust; integer powers went through floating point; copies of C, C++ and C# structs were shared in Python, Java and C# (now refused); truth values and decimal numbers in text were written the target's way.
- **The universal engine reads classes, maps and library calls by type.** Constructors, fields and methods of simple classes, lists, maps, text methods and text builders translate between the languages from one table per source language. JavaScript without type annotations gets its types from use. Python comprehensions, `any`, `all`, `zip`, `sorted`, `del`, f-string widths and the list, map and text methods translate to all targets that can keep their meaning. Anything outside the tables is refused by name.
- **Fixed: a list or object changed by a function stayed unchanged in C, C++ and Rust** when it came from a language that shares it. Such parameters now go by reference. A program that needs two names for one changing value is refused for these targets.
- **Fixed: errors that went unnoticed.** Reading outside a list or text, a missing map key, `pop` on an empty list and text that is not a number now stop the C, C++, JavaScript and TypeScript output too.
- **Fixed: calls that were guessed.** Python's `set(x)` was read as `x`, `dict(x)` as an empty map, `sort(reverse=True)` as `sort()`; field values and constructor bodies were lost in C; C++ `cout << a << f()` called `f` first.
- The oracle also generates programs over text, lists, maps and objects (`--data-per-direction` in `ci/oracle_nightly.py`).
- Functions that mix signed and unsigned numbers are no longer refused by the self-check.
- **Java to C# (`umig java-csharp`)**: whole programs and libraries, with the Java library code they use translated from your own JDK. Apache Commons Codec 1.17.1 migrates with its test suite: 971 of 973 results are identical, and the other two pass with fewer charsets. `--compare` checks every method call against the JVM; `--tests` uses the project's JUnit tests as the gate. See [docs/JAVA_CSHARP.md](docs/JAVA_CSHARP.md).
- **Fixed wrong results in the step shared by all LIR emitters**: conditions with three or more terms (`a and b and c`), nested conditional expressions, calls on the right of `and`/`or`, `while` with a compound condition, `do … while` to Python, and endless loops whose body starts with `if` were translated incorrectly.
- **The universal engine no longer guesses.** Lambdas, `goto`, labelled jumps, function pointers, output parameters, unknown names and other unmodelled source used to be replaced by `0` or `null`, or dropped. They are now rejected with a reason. Sources that migrated only because of this will stop migrating.
- C-style `for` loops that are not plain counting loops lost their step on `continue`, which could hang the result; loops whose end or counter changes in the body used the first value of the end. Both now behave as written.
- Plain Rust ranges (`for i in 1..7`) translate again, and Rust to Java is no longer refused when a sum could overflow.
- Characters stay characters: C++ `cout << '\n'`, Java `"" + c`, C# `$"{c}"` and Rust `println!("{}", c)` used to print the character's number.
- Rust `format!`, `(a..b).step_by(n)` and `(a..b).rev()`, C# `Console.WriteLine("{0}", x)`, and `sizeof` give the right result. `format!` and the C# form used to lose their arguments; `sizeof` was always 8.
- Casts to `byte`, `short`, `i8` and `i16` wrap as signed numbers, as do Java `byte[]` elements. Variables of these types are rejected. Casts to 32 bits and fewer wrap in JavaScript and TypeScript output.
- Java output no longer contains unreachable `break` statements, which javac rejects.
- The oracle's generator now nests conditions. It could not produce `a && b && c` before, which is why it had missed the first bug above.
- Strict Java to Python accepts sums of any length again (1,900 terms tested), and scalar lowering no longer builds its control-flow graph twice.
- Added a nightly Windows workflow for Java to C#. It has not run yet.
- `strangle-plan` handles mixed-language repositories, names the test suites that cover each component, and only proposes routes that exist. Sibling Maven modules are ordered by dependency.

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
