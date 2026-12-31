# Limitations

What does not work, by route. The page of each route has the details.

## General Policy & Coverage

- Each route supports a **subset** of its source language. A successful translation or compiler check does **not** establish equivalent behavior (`README.md`).
- Eight languages, and no others ([roadmap](ROADMAP.md)): `python`, `c`, `cpp`, `java`, `rust`, `csharp`, `javascript`, `typescript`.
- 5 of the 56 pairs have no route at all: C++ to Python, C, Rust, JavaScript and TypeScript.
- In the [64-repository Windows recheck](../validation/CORPUS_64.md) cited by `README.md`, the portable benchmark matched 15 of 320 whole-repository directions across three repositories.
- `umig universal`: On 26 small programs in eight languages (`benchmarks/unseen`) it matches 127 of 182 translations, refuses 48, 0 fail to compile, 7 stop with an error and none prints something else. The engine was improved with these programs in view, so expect less on yours: when first tried, the two halves matched 7 and 21 of 91, and the second half had 3 wrong results, since fixed. Not supported yet: JavaScript numbers that are not whole, `foreach` over C# pairs with inferred types, LINQ, `int?`, C# and Java formats with decimals, and Rust tuple patterns.

## The dynamic engine ([DYNAMIC_ENGINE.md](DYNAMIC_ENGINE.md))

- It reads Python, Java, JavaScript and TypeScript. It has no front end for C, C++, C# or Rust.
- Its output keeps the source language's values and library, so it is not idiomatic code of the target language. C and C++ output never frees memory.
- Packages that are not among the sources become objects that stop the program (exit code 70) when used. A program that builds can still stop there.
- Of 1,378 corpus targets, 1,302 got through; 1,061 of these were only compiled, 241 also had one module imported, and none was compared with its source. Behaviour was compared for the test programs only.
- `--compare` is not available for TypeScript output.
- Known differences from each source language are listed in [DYNAMIC_ENGINE.md](DYNAMIC_ENGINE.md#known-differences).

## Strict Default Path (`README.md`)

- Default `umig` covers strict Java-to-Python (JDK 17+) and C#-to-Python (.NET 10 SDK) fixed-width scalar subsets.
- Mutable objects and exception handling remain open on that strict path (`README.md`).

## `umig universal` (Experimental, `docs/UNIVERSAL.md` & `validation/V016.md`)

- **Experimental status:** Keep Universal IR experimental; outputs always report `fidelity: unverified`.
- **Single-file / bounded project scope:**
  - Java and C#: sibling utility classes only (direct static calls, no overloads, no object state, no Maven/Gradle/NuGet/assembly resolution).
  - JS/TS: synchronous subset, integer-oriented safe-integer range, rejects fractional literals, no npm resolution, JSX, CommonJS, async, generics, inheritance, or `tsconfig`. Requires Node.js and TypeScript compiler API.
  - Python: acyclic local imports, declarative imported modules; sets, `sort(key=...)`, decimal places in f-strings, and comprehensions inside conditional expressions or after `and`/`or` are refused.
  - Rust: direct calls and constants in external `mod helper;`; no Cargo feature resolution or general macro expansion.
  - C/C++: bounded preprocessor, no system SDK, no automatic linking of separate object files outside explicit merge mode.
- **Data/numeric/runtime semantics:**
  - Integers are 64-bit; Python integers that exceed signed 64-bit stop C, C++, Java, C# and Rust output.
  - Maps/loops: loops over maps are refused for targets with different key order (C, C++, Rust) unless only summing integers.
  - Mutability/aliasing: mutating a copy of a C/C++/C# struct is refused for Python/Java/C#; mutating container arguments requiring two names for one mutable value is refused for C/C++/Rust.
  - Strings: positions in text are refused when non-ASCII characters are present and source/target count positions differently.
  - Errors: an error stops the program in every target, but the message and exit code are the target's own.
  - Decimal numbers as text are supported from Python everywhere, from Java/JS/TS to Python, and refused otherwise.
- **Verification limits (`--verify-uir` / `--contracts`):**
  - Requires optional `.[smt]` (`z3-solver`).
  - Only pure acyclic scalar/read-only-list functions (no loops, recursion, mutation, external calls, I/O, floating point, or reference parameters).
  - Limits: 32 call levels, 10,000 steps per root per pass, 3 s per solver query, 30 s module budget.
  - Trusts UIR parsing, type inference, symbolic translation, and Z3; does not verify source lowering, target arithmetic differences, runtime libraries, or machine code.
- **`--check` scope:** Syntax/front-end compiler checks only; never executes generated code and cannot prove behavioral equivalence or find missing runtime dependencies.
- **Publication safety:** Staging/rollback handles ordinary publication errors; it is not a crash-safe or concurrency-safe filesystem transaction (`docs/UNIVERSAL.md`).

## `umig java-csharp` (`docs/JAVA_CSHARP.md`)

- **Platform:** Cross-platform via JDK 17 (with `lib/src.zip`) and `.NET 8`/`10` SDK (`--tfm auto|net8.0|net10.0|net48`), plus Roslyn `csc` targeting `.NET Framework 4.8` on Windows.
- **Style:** Output is correct on tested programs but reads like translated Java (`README.md`, `docs/ROADMAP.md`).
- **Measured gaps / traps (exit code `70`):** Object streams of exceptions, `StringBuilder`, atomic classes and lambdas, annotations of hand-written library classes, a `super` call that C# would give to another overload (refused when translating), and reflection calls that access checks might refuse.
- **Charsets:** UTF-8, UTF-16 (3 forms) and the JDK's one-byte charsets; the others, such as Shift_JIS, are a trap.
- **Locales:** Numbers, dates, and currencies are formatted in English only (other languages trap). Turkish and Azeri letter case are supported; Lithuanian traps. Programs start in `en_US`.
- **Numeric / JVM differences:**
  - Text of JVM-made exception messages and identity hashes can differ.
  - `Math.sin`, `exp`, `pow`, and similar come from .NET and can differ in the last digit.
  - `StackOverflowError` cannot be caught (.NET terminates the process).
  - Exceptions created but never thrown have no stack trace.
  - `volatile long` and `double` are plain fields; parallel streams run in order.
  - `line.separator` uses the host machine's value.
  - `assertTimeout` in the bundled JUnit stand-in does not measure time.
- **Licence note (`docs/JAVA_CSHARP.md`):** Generated output contains translations of the parts of your own JDK's `src.zip` your program uses (OpenJDK is under GPLv2 with the Classpath Exception). Distribution impact is a question for you and your counsel.

## Python as a source (`docs/PY_MIGRATE.md`, `docs/PYTHON_JAVA.md`)

- Python does not enforce annotations, but typed targets do. A `float` that is passed, returned or assigned under an `int` annotation is refused.
- An `int` under a `float` annotation becomes a float. Its value is the same, but it prints as `5.0` where Python prints `5`. Write `5.0` in the source to make both print the same.

## C → Safe Rust, C → C++, and C++ → C# (`docs/C_RUST.md`, `docs/CPP_CSHARP.md`)

- `umig cpp-csharp` defaults to `--frontend auto`, using Clang JSON AST (`clang++ -Xclang -ast-dump=json`) when `clang++` is installed and falling back to its builtin C++17 parser only when `clang++` is absent; it refuses what [CPP_CSHARP.md](CPP_CSHARP.md) lists (multiple inheritance, object slicing, template specialization, unordered iteration, and more).
- `umig c-cpp` requires `clang` and `clang++` on `PATH` for Clang JSON AST analysis and C++17/20 compatibility lowering (`c-cpp-v1`, `proof: false`); when `clang` is absent it fails closed via `RouteError` rather than silently rewriting C as C++.
- `umig c-rust` offers `#![forbid(unsafe_code)]` memory modes (`--memory typed|flat|hybrid`; `hybrid` chooses between the first two per function):
  - `--memory typed` (default) turns pointers into slices, references, and owned blocks (`HeapBuf<T>` / `Heap<T>`), covering scalar and struct slices, `struct`/`enum`/`typedef`, file-scope and `static` variables (passed as parameters), function pointers with known targets, `switch` fallthrough, recursion, standard `<string.h>`/`<ctype.h>`/`<math.h>`/`<stdlib.h>`/`<stdio.h>` helpers (including `qsort` and `bsearch` with a named comparison function; equal elements keep their order), and `void*` (unified to one pointee type when all connected uses agree, or kept as bytes and reported under `opaque_pointers` when only passed around; conflicting types are refused by name).
  - `--memory flat` keeps C memory as one byte array (`c_mem::Mem`) and pointers as byte addresses, adding arbitrary pointer depth, unions, anonymous members, bit fields, pointer casts, custom allocators/pools, variadic functions, any `goto`/`switch` (including Duff's device), `long` (host gcc layout, `long_bytes` in `report.json`), and `FILE*` stdio helpers. Null pointers, out-of-range addresses, invalid frees, mismatched function pointers, signed overflow, division by zero, and stacks over 16 MiB exit with code `101`; cross-object bounds and use-after-free are not caught in `flat` mode. Both parsers and `--c-abi` work with it.
- Opt-in `--c-abi` places `extern "C"` wrappers in a separate `ffi/` `staticlib` crate and generates `include/migrated.h`; ambiguous unbounded mutable pointer parameters without a following length parameter are refused.
- In `--memory typed`, bare `long`/`unsigned long`, `long double`, multi-level pointers beyond `const char **cursor` parameters, conflicting `void*` types (or `void**`), `FILE*`, unions, variadics, `volatile`/`_Atomic`, blocks with two owners, backward `goto`, and arbitrary incompatible pointer casts (other than `char*` ↔ `unsigned char*`) are refused by name. `--memory flat` accepts most of them, though `long double`, atomics, threads, sockets, SIMD, `setjmp`, signals, and non-C locales remain unsupported.
- Reports (`c-rust-v1`) record `generated`, `compiled`, or `tested-only` (`proof: false`).
- Where C leaves argument evaluation order open, the Rust program evaluates left to right and gcc may not; `--compare` shows the difference.
- Escaping pointers and general lifetimes remain open on the separate native scalar MIR path (`README.md`).

## Unified Front Door (`umig migrate`) & Opt-In Chained Pivots (`compiler_pipeline/routes/chained.py`)

- `umig migrate` dispatches to registered direct routes by default; when no direct route exists it fails closed unless the caller explicitly passes `--chained` (or `--pivot` / `--auto-pivot`) or `--fallback uir` (`tier: "uir-fallback"`, experimental/unverified).
- Chained pivots (`source -> pivot -> target`) are strictly opt-in; direct routes remain the default whenever registered, and `report.json` records `direct_route_available` when a caller bypasses one.
- Chaining **compounds** the subset limits of both hops (and any unmapped stdlib/runtime helper from hop 1 can cause hop 2 to refuse or exit with trap code `70`, e.g., `c-rust`'s `std::process::exit(c_main())` wrapper trapping under `rust-cpp` on full programs while library targets compile cleanly).
- Reports always record `chained: true`, `pivot: <lang>`, and `proof: false` (`tested-only` only when `--compare --trusted` matches every run vector).
