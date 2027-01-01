# Changelog

Release history from v0.6 on. See [docs/HISTORY.md](docs/HISTORY.md) for the v0.15 Phases A–E milestone ledger.

## Unreleased

- **Every one of the 56 pairs has a route.** The 20 that had none (`c`, `cpp`, `csharp` and `rust` to the rest) have the tier `composed`: the typed engine
  prints the target where it can, and otherwise the program goes over other registered routes. `--compare` runs the original program against the result.
  C++ goes over C# to Java: overloads that Java would merge get names of their own, and containers, streams, virtual classes and exceptions work.
- **The library that everyday programs use**, measured with 112 snippets (`benchmarks/everyday`) from Java and Python to JavaScript: 64 behaved the same before, 109 after.
  The other three (`Math.fma`, `SplittableRandom`, `zlib.compress`) stop with an error.
  - Java: `BigDecimal`, `java.time` (UTC and fixed offsets), digests, `ByteBuffer`, `BitSet`, executors, `CompletableFuture`, locks and more.
  - Python: `decimal`, `fractions`, `statistics`, `random`, `calendar`, `html` and others are CPython's own files, translated like the program; threads, complex numbers and `memoryview` work.
- Rust to the same languages: parts of text, bytes and lists that are read (`&s[a..b]`, counted in bytes, and stopping where Rust panics), `std::str::from_utf8(..).unwrap()`,
  `let n: i64 = text.parse().map_err(|_| ..)?`, byte literals that are brackets in a `match`, statements as arms, and `is_ascii_lowercase` and its kin.
  Tuples as values: in `Result`, `Option`, lists, fields, parameters and patterns. `keys()` and `values()` of a map are collected; from a `HashMap`, only into a list that is
  sorted before it is read, since Rust gives them in any order. `v[a..b].sort()`, `.reverse()` and `.sort_by_key(..)`; other changes to a part of a list are refused.
  Tuples, records with `derive`, lists and `Option` are compared, sorted (`sort_by`, `cmp`, `then`, `Reverse`), shown with `{:?}` and used as keys of maps and sets.
  `HashSet`, `BTreeSet`, `entry(..)` as a place, `retain`, everyday methods of lists, maps, text and `Option`, and chains of iterators with closures. What depends on the order of a `HashMap` is refused.
- **Fixed wrong output:** `v.len() + take(&mut v)` read the length after the call, in every typed translation; `while let Some((a, b)) = queue.pop_front()` took two items; Java sorted text with characters above U+FFFF by halves;
  a Rust statement whose first part was put before it could run twice; numbers as keys of a map had the wrong type in Java and C#; `break` in an arm of a Rust `match` left only the match and not the loop; the text of a failed `parse` for a number out of range; `Character.toString(int)` from Java
  to JavaScript gave the number. `parse` stopped with an overflow on valid positive numbers in JavaScript and Python, and some shared reads were printed without a declaration.
- Rust to the same languages: generic functions, and generic records that are used with one type; recursive data (`Option<Box<Node>>`, trees, expressions); `BinaryHeap` and `Reverse`; closures that are kept, given to
  functions or hold statements; `impl Iterator`, `impl Ord`, tuple structs, labels, `loop` as a value, `..base` in a struct, `#[derive(Default)]`, `split_at`, `a.cmp(&b)` as an `Ordering`, enums shown with `{:?}`, and the
  methods and constants of `f64` (`sqrt`, `floor`, `round`, `powf`, `PI` ...) with what Rust gives for halves, `-0.0`, infinity and NaN.
- **Fixed wrong output of Rust:** the fields of `P { b: 1, a: 2 }` were taken in the order in which they are written, not by name; `for i in 0..n` counted in an `i64` where `n` is a local variable of another type, so `i - 1` went below
  zero; `VecDeque::new()` held `i64` whatever was put into it; `{:?}` of an error of `parse` printed its message; a name for the rest of a `match` that hides another gave 0; `collect()` into a text or a set could
  give a list. `next()` on an iterator that is kept in a variable did not move on and is refused. In JavaScript `a & b` of two booleans gave a number. In Python a division of decimals by zero stopped instead of giving an infinity.
- **Fixed:** `a.min(x)` and `x.max(7)` in Rust, where one side is an `i32` and the type of the other was left open, gave Java and C# that did not compile.
- Rust to Java, C#, JavaScript, TypeScript and Python: `sort_by_key`, byte strings and byte patterns, `{:x}` of a `u64`, and `+=` on an element with a cast in its index.
- C and C++ output of the dynamic engine works out numbers without calling its runtime: a numeric test program went from about 5.4 seconds to under 1 (median of three runs).
- **Fixed:** `Math.Min` and `Math.Max` of `ulong` compared as signed numbers in Java output of `csharp-java`. More of `Array`, `Environment`, `Console` and `BitConverter` is mapped,
  lambda parameters that hide a name are renamed, and `f(x).Field += y` works.
- Routes of the dynamic engine now report the tier `dynamic`, also when they take over from a typed route.
- **Fixed:** an array inside a structure started empty in Java, C#, JavaScript, TypeScript and C++ output of the typed engine. `sizeof` of a fixed array is known in C.

## v1.0.0 (30 December 2026)

Phases 7–12 completed on branch `feat/v1.0-complete` across all eight frozen languages (Python, C, C++, Java, Rust, C#, JavaScript, TypeScript).

**`node-semver` from JavaScript to Java (1 January 2027)**

`node-semver` 7.6.3, unmodified, was translated to Java by the dynamic engine. 47 of its 50 test files were translated with it, over a small stand-in for the `tap` library: 8,365 of 8,365 assertions pass, and every line of output is that of Node.js. They take about 100 seconds in Java and 15 in Node.js, nearly all of it for texts of 500,000 characters. The tests of the command line and of its debug output (`test/bin/semver.js`, `test/internal/debug.js`) start programs, so they ran in Node.js and started the Java program: 46 of 46 and 6 of 6 assertions pass, and output and exit codes are the same in all 36 runs. `test/map.js` only looks at the names of the source files.

What this found, for all targets of the dynamic engine:

- Regular expressions on long texts: a pattern such as `(\s*)...` read a run of blanks again from each of its characters, so the texts above did not finish in 400 seconds.
- Regular expressions: a negative `lastIndex` counts as 0; an optional group that took nothing stays `undefined`; `replace`, `matchAll` and `split` with empty matches do not cut an emoji in half and do not stop at the end of the text.
- A class called without `new` throws the `TypeError` of JavaScript, and a class without a name has that of what it is assigned to.
- A function in an array literal prints its source text.

**Maths and letter case as in Node and Java (1 January 2027)**

- Dynamic engine: `Math.sin`, `pow` and the other functions of `Math` give the digits of V8 in C, C++, C#, Java, Rust and Python output. They called the C library of each system, which gives another last digit for up to a fifth of the values. The new code follows fdlibm, as V8 does; none of 860,484 results differ from Node's in Python, and none of 800,000 in each of the other languages. Programs in Python keep the C library, as CPython does. The digits are those of Node for x64; Node for ARM is built with fused multiply-add and gives others for `cos`, `tan`, `sinh`, `acosh`, `expm1` and `log`.
- Dynamic engine: C, C++ and C# output know the upper and lower case of every letter, including those with more than one (`ß`, `ŉ`) and the final sigma. C output stopped at letters of other alphabets.
- `ts-python`: the same digits, for `**` too. `asinh`, `cbrt`, `hypot`, `atan2` and others were missing, and `Math.exp(1000)`, `Math.sin(Infinity)` and `10 ** 400` stopped with a Python error.
- `java-csharp`: `Math.sinh`, `cosh`, `tanh`, `expm1`, `log1p` and most of `StrictMath` stopped the program; they and `asin`, `acos`, `atan` and `atan2` now give the digits of Java. `sin`, `cos`, `tan`, `exp`, `log`, `log10` and `pow` of `Math` still come from .NET: Java has its own machine code for them.

**Corpus programs compared with their source, and Linux (31 December 2026)**

Twelve library modules of the corpus, four each in JavaScript, Python and Java, were run with fixed inputs beside their translations by the dynamic engine to the other languages. 48 of 72 translations gave the same output, and 63 after these fixes:

- Python: a local variable named `m` hid the module in the output, so a function with one that also used a global stopped with a `NameError`.
- Python: `repr` and `isprintable` go by Python's own table (Unicode 15.1); spaces such as `\u3000` and characters without a meaning were shown as they are.
- Java: regular expressions match a character of two units as one, so `replaceAll("[^a-z]", "_")` gives one `_` for an emoji. `Character.toLowerCase` and `toUpperCase` know the letters whose case is two letters in a text (`İ`, `ᾀ`).

On Linux:

- `py-cpp` output did not compile where `int64_t` is `long`. C# output of the dynamic engine starts with a .NET newer than 8.
- `java-csharp` needs no `lib/tzmappings`, which only the JDK for Windows has. `c-cpp --compare` links the maths library.
- `java-csharp` has its own code for files and `java.nio.file.Path` with the JDK of Linux and macOS, which follows Java's rules for Unix. Before, programs stopped at a class that only the JDK for Windows has.
- `Math.cbrt` in Python output of `java-python` is computed as Java does it; the C library gave another last digit for about a third of the values, on Linux even for 27.
- CI fetches the crates of the Rust front end, so its tests run there.

On macOS and Windows:

- C output of the dynamic engine compiles where the C library has no `<uchar.h>`; `c-rust --frontend clang` reads the headers of macOS without their checked `memcpy`.
- `c-rust` on macOS: `rand` gives the numbers of its C library, and the functions of `<math.h>` leave `errno` alone. The original is compiled without fused multiply-add, which Clang uses on ARM.
- `csharp-java` follows .NET 11 when that is the newest installed: the message for an empty sequence, and the sign of numbers that round to zero. C# is read as version 13 at most.
- `ts-python --tests` no longer looks through the folder for temporary files, where other programs delete things meanwhile.
- Stopping a trusted tool on macOS no longer fails when its processes have ended.
- `c-rust --compare` names the first line that differs, and `ts-python --tests` says why pytest did not run.

**Type errors, large files and documentation (31 December 2026)**

- **Fixed, found by Pyright:**
  - `py-migrate --sign-cert` and `--verify-functions` stopped with a `TypeError` for one file to Rust, C++, JavaScript and TypeScript.
  - A rule set together with an adapter pack stopped `java-python`, `ts-python` and `py-migrate` when called from Python. The caller's own rules now win over a pack's rule of the same id.
  - `from universal_migrator.uir.frontends import *` failed.
- `py-migrate` dropped `--sign-cert`, `--cert-key`, `--verify-functions`, `--adapter-pack` and `--adapters` without a word for other targets and for several files. It now passes on `--adapters` and refuses the others.
- `c-rust --memory flat --frontend clang` knows the types of `<stdint.h>` and `<stddef.h>`.
- Pyright errors went from 3,734 to 3,404, and CI now fails when a file gains one (`ci/pyright_ratchet.py`, `ci/pyright_baseline.json`). Before, its result was ignored.
- `routes/polish.py`, `java_python/tests_gate.py`, `lir_adapters.py` and `oracle.py` are split into 13 modules; their definitions are unchanged.
- README, getting started, limitations, commands, toolchain and roadmap describe v1.0 and the dynamic engine.

**Fixes after an audit (31 December 2026)**

- `rust-c`, `rust-cpp`: `>>` of a negative `i8` or `i16` gave a positive number; products of 16-bit integers were undefined behaviour in C; the smallest literal of a signed type (`-128i8`) stopped the program.
- `verify-ir`, `verify-functions`: unsigned comparisons were read as signed, and arithmetic that stops on overflow as wrapping, so programs that differ could be `PROVED`. A mismatch of one function could be lost when a later one was looked at.
- `verify-cert` needs the function that a claim names in its LIR proof, both sources of an affine proof, and one set of language rules in an SMT proof. Older certificates without these are refused.
- `ts-python --tests` and `csharp-java --tests` refuse tests that they cannot translate or run. They counted some of them as passed.
- Rust programs of the dynamic engine that panic end with exit code 101, not 0. A translator process that hangs no longer blocks the time limit.
- `--sign-cert` without `--cert-key` no longer leaves the private key in the output folder: the new key signs once and is not kept. Delete `certificate.key.pem` from older outputs before you share them.
- **Changed:** `java-csharp --compare` and `--tests`, and `polish` with a command or a provider, need `--trusted`, as the other routes do, because they run the program on your computer.
- `strangle-plan` names only routes that `strangle-run` has. The cache notices changes of adapter packs and of the C runtime. The wheel has the `Cargo.lock` of the Rust front end.

**The dynamic engine compared in C, C++ and Rust (31 December 2026)**

New programs in JavaScript, Python and Java, aimed at what is written by hand for each language, give the same output, errors and exit code as their source in C, C++, Rust and C#. What they found, now fixed:

- C and Rust: a comparison of a BigInt with a number rounded it, so `2**53 + 1 > float(2**53)` was false; `&`, `|` and `^` of BigInts stopped the program. C: `Ϊ` and `Ϋ` kept their case, and a capital sigma stopped the program.
- C#: a program that caught a stack overflow crashed. `ΟΔΟΣ` in lower case ended with the wrong sigma.
- All targets: getters and setters through `super`, `process.nextTick` before promises, `toString(36)` of numbers over 2^53 and `toExponential` of the smallest ones; `10**23 == 1e23` in Python programs; `IntSummaryStatistics` as text and the bit operations of `BigInteger` in Java programs.
- `compare` works for JavaScript programs that end with an uncaught error, and names the first line that differs.
- C and C++ programs build in seconds instead of a minute and a half after the first time: the objects of the engine's own files are kept.

**The dynamic engine (30 December 2026)**

JavaScript, TypeScript, Python and Java to every other language with the source language's own values and library ([how](docs/DYNAMIC_ENGINE.md)). It has 17 new routes, and takes over programs that the typed Python, Java and TypeScript routes refuse. Of the 1,378 corpus targets run with it, 1,302 pass; 1,061 of those were compiled and not run. C, C++, C# and Rust sources were not run again ([details](validation/handoff/dynamic-engine-2026-12-30.md)). The 83 below is the count of the code before it.

- Fixed: with `JAVA_TOOL_OPTIONS` set, the Java routes took the JVM's first line for its version and refused to start.

**Run over 400 open-source repositories (30 December 2026)**

50 repositories of each language, each to the 7 other languages: 2,800 targets. 83 now give code that compiles and loads; the first run reported 62, of which 51 built, and some of those only because files or types had been dropped silently. JavaScript and TypeScript to Python make up 65 of the 83, mostly with traps. Compiling is not proof of equal behaviour.

- `java-csharp`: two of the Java projects, translated together with their own JUnit tests, pass all 332 tests in C# as in Java ([how](validation/project_tests/README.md)).
- `java-csharp --tests` runs JUnit 4 tests too, with the common Hamcrest matchers. Tests that need a rule or a runner are named in `tests.json` as not run. `--test-dir` sets the directory they run in.
- Fixed, output that was wrong or incomplete without a warning:
  - A Python library of several files kept only its entry file; the others were dropped. Files of the same name in two packages overwrote each other. `rust-java` dropped files that no module names.
  - `ts-python`: `this` in ordinary functions, `o.class = 1` read back as `undefined`, `Object.keys` of an array was empty, `0 in array` looked at the values, `await` of a plain value crashed. Globals and packages without a counterpart are now in `traps`.
  - The UIR engine read every C++ type of a library it did not have as a 64-bit integer, and could leave out the variable. It is refused now.
  - The `c-rust` cache did not notice an edited header.
- A run that is killed while it fills the cache no longer leaves its work folder there for good.
- Fixed, valid input that was refused:
  - C and C++: the header directories inside a project are found from its `#include` lines. A name with several different candidates is left to the compiler.
  - `c-cpp` found no standard header on Windows without Visual Studio.
  - `csharp-java`: `partial` types in several files, `<ImplicitUsings>`, `<Using>` and `<DefineConstants>` of the project file, explicit methods of the program's own interfaces.
  - `ts-python`: `delete`, comma and assignment expressions, tagged templates, `arguments`, constructor functions and prototypes, object-literal methods, `import()`, top-level `await`.
- Still weak:
  - Whole repositories rarely migrate. Most stop at a library that is not there or has no counterpart: `os`, `asyncio` and `logging` in Python, Maven and NuGet packages, headers of the operating system.
  - `csharp-java` now translates LINQ query syntax with joins and anonymous types, `yield`, classes that implement `IEnumerable<T>`, and `async`/`await` with `Task`, `ValueTask`, cancellation, `TaskCompletionSource` and `SemaphoreSlim`. It refuses `yield` inside `try`, `using` or `lock`, `async void`, `IAsyncEnumerable`, async methods of structs and collection expressions; `ContinueWith` and `Task.Status` trap.
  - Wrong answers fixed in `csharp-java`: collections compared by content where .NET compares by identity, and `x = map[k] = v` gave the previous value.
  - From the blind test: `csharp-java` writes every custom number format but exponents, and has `StartsWith(char)`, `EndsWith(char)` and `GetValueOrDefault` for dictionaries; `!text.Contains(c)` compiles. `ts-python` rounds `toFixed`, `toPrecision` and `toExponential` as JavaScript does (it gave `93.2` for `93.25.toFixed(1)`) and has `encodeURIComponent`, `encodeURI` and their inverses.
  - `csharp-java`: anonymous types beside `yield` or `async` in one file (they were refused), `string.Join` of loose arguments, `Enum.GetValues<T>()`, `map[k]++` and `list[i]--`, `ContinueWith`.
  - `rust-c`, C only: `Self` in bodies, vectors, options, results and tuples of any type, computed constants, errors that are not text, patterns in parameters, `let` and `for`, closures in iterator chains, sorting, `cmp`, `{:?}` and written `Display`, equality of structs and enums, default methods of traits, labelled loops, `VecDeque`, `HashSet`, `chunks`, `iter_mut`, `use ... as`. Arguments that act on each other keep their order; `break` with a label left the inner loop only, `{:?}` of an enum wrote a number, `{:.2}` was ignored and strings were padded on the wrong side.
  - `ts-python` refuses JSX, async generators and class expressions; `rust-*` refuses `dyn Trait` and `async`.
  - `ts-python` runs independent promises in another order than Node does.
  - Most JavaScript and TypeScript results contain traps: calls that stop the program with a message when they are reached.

**Hardening pass (night of 30 December 2026)**

Everyday programs that no test had seen were run through the routes and compared with the original.

- Fixed, output that was wrong without a warning:
  - The translation cache ignored the version of the engine, so an upgrade kept serving old output (five routes).
  - `csharp-java`: number formats of .NET 8, `Dictionary.Remove` as a value, the order of a `Dictionary` or `HashSet` after a removal, queries that ran once instead of at each enumeration, `{{` in interpolated strings, exception messages.
  - `java-python`: evaluation order, boxing, class initialization, inner classes, exact collections and numbers.
  - `java-csharp`: messages of index errors, catching `StackOverflowError`, the order of static initializers.
  - `ts-python`: `SyntaxError` was not an `Error`; `console.log` of nested objects; `const [a, b] = ` a `Map`, `Set` or generator gave `undefined`.
- Newly translated: in `csharp-java` records, patterns, tuples, structs, operators, indexers, delegates, exception filters, local functions, top-level statements, arrays of several dimensions, `checked` and most of LINQ; generators in `ts-python`.
- Fixed, valid programs that were refused: `1LL << 40` in `c-python`; programs with an equal nonzero exit in `c-rust`; a crash of `rust-c` on `iter().max()`.
- Both sides of a comparison are built and run at the same time.
- Still weak: a new C# program of ordinary style is more often refused than translated ([numbers](docs/CSHARP_JAVA.md)); `rust-*` and `cpp-csharp` refuse common library calls.

**Major Additions**

- **`py-migrate` v2 (`compiler_pipeline/py_direct/`):** Direct compiler-backed Python route emitting standalone Rust 2021 (`#![forbid(unsafe_code)]`), C++17, JavaScript, and TypeScript (UIR relegated to `--fallback uir`). Added deterministic backtracking `re` engine (`re.VERBOSE`, named capture groups), strict `json.loads`, `pathlib.Path`/`PurePosixPath`, `SyntaxError`, optional `pyright` hint extractor, and `stdlib_bridge` pre-trap hook.
  - **255/255** `python-semver` cases (`validation/corpus/python_semver/expected.json`) pass byte-for-byte on Rust 2021, C++17, and JavaScript.
  - **Holdout v1 Python:** **4/4 (100%)** match CPython across Rust 2021, C++17, and JavaScript (plus 36 complex fuzz runs).
  - Byte-identical determinism verified on `py-rust`, `py-cpp`, `py-javascript`, and `py-typescript`.
- **`c-rust` hybrid & `_Alignas`:** Pure `<ctype.h>` helpers stay in safe `typed` Rust; C11 variable-level `_Alignas(...)` supported in `flat`; `<stdalign.h>` added. All 4 upstream C libraries present locally (`tiny-regex-c`, `cJSON`, `parson`, `xxHash`) pass `#![forbid(unsafe_code)]` hybrid Rust (`stb` and `miniz` not checked out locally).
- **Offline `rustc + syn` frontend (`compiler_pipeline/rust_c/rust_ast_tool/`):** Zero-network Cargo AST tool behind `--frontend {auto,rustc-syn,builtin}` expanding `#[derive(...)]`, `vec![]`, `matches!()`, and stripping `#[cfg(test)]`.
- **Universal `--tests` differential gates:** Added `--tests` gates for `ts-python` (Node `assert`/Jest/Vitest/`tap` -> `pytest`) and `csharp-java` (xUnit/NUnit -> JUnit 5) alongside `java-python`.
- **`java-csharp --native-bcl` (opt-in):** uses the types of .NET only for `StandardCharsets`, so the output is hardly smaller. Nine more were withdrawn before the release: `ArrayList`, `StringBuilder`, `Math`, `Objects`, `Double`, `Float`, `Integer` and the two byte array streams could be told from those of Java (sorting, views, the text of numbers, digits of other scripts, exceptions), or did not compile with `StringBuffer`.
- **Ecosystem adapter packs & framework bootstrap:** 5 validated built-in packs under `adapter_catalogs/packs/` (`logging`, `json`, `http-client`, `web-api`, `testing`) wired into `java-python`, `ts-python`, and `strangle-run`. `frameworks_bridge.emit_framework_bootstrap` emits FastAPI, ASP.NET Core, and Spring Boot bootstraps.
- **Persistent `DiskIncrementalCache` (`UMIG_CACHE/incremental-v1`):** BLAKE2b-256 keys, SHA-256 integrity envelopes, atomic `os.replace` writes, 256 MiB LRU eviction, and `UMIG_NO_CACHE=1` bypass wired across `java-csharp`, `java-python`, `ts-python`, `c-rust`, and `csharp-java`.
- **`umig assess --heatmap report.html`:** Self-contained zero-CDN HTML migration-readiness heatmap integrating `frameworks_bridge` and `c_rust.analysis_bridge`.
- **P5 100-item stratified offline corpus (`ci/p5_corpus_runner.py`):** Executed offline across 100 SHA-256-pinned items (**18 real `upstream-repo`** + **82 in-repo `benchmark-module`**) -> **86/100 (86.0%) reached, 14 fail-closed refusals, 0 missing, 0 silent mismatches**, signed with Ed25519 certificate (`validation/p5_matrix_100.cert.json`).
- **3 Enterprise Strangler Showcases:** Runnable offline under `examples/strangler_showcases/{c_to_rust,java_to_csharp,ts_to_python}/` (3/3 pass including Ed25519 cert verification on `java_to_csharp`).
- **Holdout v3 (50 small programs such as gcd, Fibonacci and prime tests; not a measure of real code):** Cold single-pass run published untouched in `benchmarks/holdout_v3/COLD_BASELINE.md` -> **44/50 `tested-only` (100% on Python, C, C++, C#, Rust, JS, TS; the 6 Java programs were compiled but not compared with the JVM, and count as not matched)**.
- **3-Tier CLI Help & `umig lab <cmd>`:** Organized `umig --help` into *Core*, *Direct Routes*, and *Lab / Deprecated* while keeping all existing top-level aliases working.
- **Legacy Audit (`docs/LEGACY_AUDIT.md`):** Audited all 16 `universal_migrator/legacy/*.py` modules; all 16 retain active callers, so 0 were removed and `LEGACY_PORTABLE_MAX_LINES` remains frozen.

**Host Toolchain Verification Update**

- All previously missing host toolchains and upstream checkouts are now installed and verified locally: `clang`/`clang++ 23.1.7`, `.NET 8 SDK 8.0.428`, `pyright 1.1.414`, `cython 3.3.2`, `wasmtime 51.0.0`, `llvmlite 0.50.0`, `setuptools 84.2.1`, `wheel 0.48.0`, `build 1.6.1`, plus `nothings/stb` and `richgel999/miniz` (3.0.2).
- `tests/test_c_rust_upstream.py` now passes **6/6** (`tiny-regex-c`, `cJSON`, `parson`, `xxHash`, `stb`, `miniz`); `tests/test_c_rust_flat_clang.py` + `tests/test_py_direct_phase7.py` pass **23/23**; `java-csharp --tfm net8.0` matches JVM (`NET8_COMPARE: match`); offline wheel `universal_migrator-1.0.0-py3-none-any.whl` builds and smoke-tests cleanly in a fresh venv (`umig 1.0.0`, `umig lab --help`).
- Remaining optional tools not installed locally: `opt`/`llvm-as`/`lli`/`alive-tv`/`FileCheck`/`lit` (Alive2 translation validation only).

## v0.18.0 (29 December 2026)

A release about correctness: an audit and 1,950 random programs on seven routes looked for output that is wrong without a warning. What they found is fixed, and what could not be translated faithfully is now refused.

**New since v0.17**

- `ts-python`: programs of several CommonJS or ES modules. `node-semver` 7.6.3, unmodified, gives the same result as Node.js in 1,341 of 1,341 checks.
- `java-python`: 34 of 34 files of Commons Codec 1.17.1 without a trap. `--adapters FILE.json` on `java-python` and `ts-python`.
- `c-rust`: `--c-abi` with `--memory flat`, checked with `inih` and `tiny-AES-c`.
- `java-csharp`: only the part of the JDK that the program needs is translated. The output of the two benchmark programs shrank by about four fifths.
- Generated code has fewer parentheses, casts and unused imports. The goal of 35% fewer helper calls and casts was missed; it is 15% ([numbers](docs/READABILITY_GALLERY.md)). Earlier published numbers were too high, because the script that counts had changed in between.
- `--sign-cert` on `c-rust`, `java-python`, `rust-c` and `rust-cpp`, and `umig route-oracle` to compare random programs ([results](validation/ROUTE_FUZZ.md)).

**Fixed: output that was wrong without a warning**

- `ts-python`: text is counted in UTF-16 units; regular expressions mean the same as in JavaScript; `split`, `replace`, `localeCompare` and `JSON` in unusual cases.
- `csharp-java`: `byte`, `ushort`, `uint` and `ulong` arithmetic, casts, `++` and compound assignment; comparing, sorting, splitting and replacing text; formatting numbers; decimals with more than 28 places; types in nested namespaces.
- `rust-c`, `rust-cpp`: an integer literal gets the type that its later use gives it, so `let mut n = 0;` can be an `i64`; `trim` removes every Unicode space.
- `python-java` and the other Python routes: a `float` passed, returned or assigned under an `int` annotation is refused.
- Optimizer and polish: masks lost in `~`, `|` and `^`, deleted statements, an exception that a rewrite swallowed.
- `route-oracle` counted a wrong exit code as a difference in text, and certificates did not cover every Rust file.

**Changed behaviour that you may notice**

- `csharp-java` refuses `checked` expressions, arrays of more than one dimension, collections of `ulong`, `case` patterns, named arguments out of order, partial types over several files, and culture options it does not support.
- `rust-c` and `rust-cpp` stop with exit 70 at `to_uppercase` and `to_lowercase` of text that is not ASCII. They used to leave those letters unchanged.
- The first holdout has been read, so it is now `benchmarks/regression_holdout_v1`.

**Not done** ([roadmap](docs/ROADMAP.md)): holdout v2, a new Commons Lang measurement, and a score for commons-csv, whose tests need libraries that were not available.

## v0.17.0 (refactor/compiler-backed-routes)

- **Phase 1 — Adversarial P0 silent mismatch elimination across compiler-backed routes:**
  - `umig ts-python`: alpha-renamed block-scoped `let`/`const` shadowing, emitted arbitrary-precision Python `int` directly for `BigInt` (`js_bigint_{div,mod,shl,shr}`), added `JSObject.is_`/`JSMath.fround` + keyword-safe static built-in dispatch, and added `JSIterator` (`.next()`) for `Map`/`Set` iterators.
  - `umig java-python`: fixed `String.strip()`/`stripLeading()`/`stripTrailing()`/`isBlank()` against NBSP (`\u00A0`), matched Java scientific notation in `_jfloat_str` (`>= 1e7` or `< 1e-3`), fixed IEEE-754 total ordering in `JDouble.compare`, mapped `Integer.toUnsignedString`, `Math.rint`, and `String.codePointCount`, matched `java.util.Map$Entry`, and wrapped boxed `java.lang.Character` via `_chr(...)`.
  - `umig csharp-java`: added `.copy()` value-copy semantics on struct assignments/arguments/initializers, supported `ObjectInitializerExpression`, added 1:1 invariant casing (`"ß"` stays `"ß"`), mapped `System.MidpointRounding`, and mapped `double`/`float` `IsNaN`/`IsInfinity`/`IsPositiveInfinity`/`IsNegativeInfinity`/`IsFinite`.
  - `umig rust-c` / `umig rust-cpp`: added `umig_rs::trap_val<T>` so unmapped stdlib methods compile cleanly and trap with exit `70`, switched non-ASCII C escapes to 3-digit octal, substituted `Self` in `impl` method signatures, dispatched user struct/enum methods before container helpers, and handled early `return`/`break`/`continue` in `emit_c.py`'s `_emit_block`.
- **Phase 2 — 32-program blind holdout expansion:** expanded blind holdout suite to 32 programs / 68 `(program, route, target)` runs in [benchmarks/regression_holdout_v1/BASELINE.md](benchmarks/regression_holdout_v1/BASELINE.md). Cold first-pass metrics recorded prior to fixes (`30 matched`, `1 silent_mismatch`, `1 build_error`, `1 migrator_crash`), followed by general fixes bringing the suite to **`36 matched` (52.9% of all, 92.3% of accepted), `29 clean_refusal`, `3 trap`, `0 build_error`, `0 silent_mismatch`, `0 migrator_crash`**.
- **Phase 3 — Real unmodified upstream repositories verified on flagship routes:**
  - **Linux CI (`java-csharp`):** removed `--skip compiler_pipeline/java_csharp/` from `.github/workflows/ci.yml` so the strongest route runs continuously on Linux as well as Windows.
  - **`umig java-python` on unmodified `apache/commons-codec` 1.17.1:** 25 unmodified Java files (32 classes, 268 methods) across `codec/`, `binary/`, and `digest/` (`PureJavaCrc32`, `PureJavaCrc32C`, `MurmurHash2`, `MurmurHash3`, `XXHash32`) match OpenJDK 17 byte-for-byte on **220/220** cases with **`traps: {}`** (`tested-only`), signed with an Ed25519 `source_kind: "upstream-repo"` certificate verified via `umig verify-cert`. Including `Resources.java` and `BaseNCodec*Stream` (34 files, 40 classes, 308 methods) compiles cleanly with only 6 honest JDK traps. Uncovered and fixed JVM-descriptor overload tags (`Z` vs `B`), enum `_clinit()` ordering, expression-position `_jset_attr`/`_jset_idx`/`_jupd_attr`/`_jupd_idx`, and core JDK helpers (`BYTES`, `reverseBytes`, `rotateLeft`/`rotateRight`, `compareUnsigned`, `CharSequence`, `Comparable`, `Class.getSimpleName`, `String.regionMatches`, `BigInteger.{bitLength,toByteArray}`, `java.nio.Buffer`/`ByteBuffer.hasArray`, `Charset`, `OutOfMemoryError`).
  - **`umig c-rust` (`#![forbid(unsafe_code)]`) on 6 unmodified upstream C libraries:** `antirez/smaz` (93/93 pinned vectors + `--c-abi`) plus 5 libraries from `b-con/crypto-algorithms` (`sha256`, `md5`, `sha1`, `rot-13` with their unmodified upstream `*_test.c` drivers, and `arcfour` with a KAT driver since upstream `arcfour_test.c` omits `#include <string.h>`), all Ed25519 `source_kind: "upstream-repo"` certified. Honest fail-closed refusals recorded for `md2`, `cJSON`, `xxHash`, `parson`, `tiny-AES-c`, `tiny-regex-c`, and `inih`. Added `<memory.h>`, braced string array initializers, `_overlap` paren normalization, and sound read-only `Copy` field slice snapshotting.
  - **`umig ts-python` on unmodified upstream npm packages:** `visionmedia/bytes.js` 3.1.2 (**94/94** matched Node.js v22.16.0, `traps: {}`), `vercel/ms` 2.1.3 (**55/55** matched Node.js v22.16.0, `traps: {}`), and `npm/node-semver` 7.6.3 (`classes/semver.js` compiles with honest `require("../internal/...")` exit-70 traps). Added parenthesized `isNaN`/`isFinite` lambda precedence, JS `$1`/`$&`/`$$`/callable regex replacement expansion, hoisted `function` declarations, hoisted multi-statement inline arrows/function expressions, CommonJS `module.exports` prelude, and polymorphic `js_slice`/`js_includes`/`js_index_of`/`js_at`.
- **Phase 4 — Frozen-tier quarantine & test-gated polish pass (`umig polish`):**
  - Marked `umig universal` (UIR) and `--legacy-portable` clearly as frozen/deprecated in `umig --help`, `umig universal --help`, and `umig doctor`, directing users to the compiler-backed flagship routes (keeping the `warning: --legacy-portable is deprecated` stderr line and `doctor-report-v1` schema intact).
  - Added `compiler_pipeline/routes/polish.py` (`umig polish`, schema `polish-report-v1`, `proof: false`, `gate: "test-gated"`) for deterministic post-migration cleanups strictly gated by syntax/build checks, exit-70 trap non-regression, optional `--test-cmd`, and optional differential `--baseline-cmd`/`--target-cmd`, reverting untouched on failure.
- **Known cross-runtime note (`cs-float-edge-1`):** .NET Framework 4.8 (`csc.exe`) formats `16777216.0f` as `1.677722E+07`, modern .NET 8/10 formats it as `16777216`, and Java `Float.toString` (used by `CsRuntime.str(Float)`) formats it as `1.6777216E7`. Left unchanged pending cross-runtime formatting target preference.

## v0.16.0 (prior)

- **Complete 8×8 language mappings matrix & Rust → C11/C++17 routes (`refactor/compiler-backed-routes`):**
  - **8×8 `stdlib_registry.py`:** expanded from 6×6 to all 8 frozen languages (`python`, `c`, `cpp`, `java`, `rust`, `csharp`, `javascript`, `typescript`) with **166 operations** (`complete_8x8: True`, zero missing entries, added 5 bitwise/wrapping/saturating ops and full JS/TS specs).
  - **56/56 live-verified library mappings:** added `ci/generate_library_mappings.py`, generating 51 missing directed pairs in `validation/library_mappings/` (**2,016 total rows**: `1,646` exact, `331` differs, `39` none, `1,977` live-tested across all 8 real runtimes), plus `library_mapping_matrix_summary()` and `tests/test_library_mappings_matrix.py`.
  - **Compiler-backed Rust 2021 → C11 (`umig rust-c`, `rust-c-v1`) & C++17 (`umig rust-cpp`, `rust-cpp-v1`):** added `compiler_pipeline/rust_c/` with standalone header-only runtimes (`umig_rust_rt.h`, `umig_rust_rt.hpp`), Rust 2021 lexer/parser (fail-closed on `unsafe`, `async`/`await`, `macro_rules!`, `extern`, `asm!`, `dyn Trait`), multi-file `mod` resolution, exact bit-width/overflow/saturating-float semantics, block-scoped shadowing, structs/`impl`/`trait`/ADT `enum`s/`match`, `Vec`/`String`/`Option`/`Result`+`?`/`HashMap`, `rustc --edition=2021 --emit=metadata` source gate, exit-70 stdlib traps, `--compare --trusted` against `rustc`, `--random FIRST:LAST`, full CLI/schema/doctor/strangle/`flagship_cert`/`pyproject.toml` wiring, `tests/test_rust_c_route.py` (`43 passed, 14 subtests passed` with Commit 10 gate), and [docs/RUST_C.md](docs/RUST_C.md).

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
