# Java to C#

`umig java-csharp` migrates whole Java programs and libraries to C#: classes, dispatch, generics, lambdas, inner classes, exceptions, enums, records, switch patterns, streams and the parts of the Java library they use. It uses no model and makes no guesses. The same input always gives the same output.

## Use it

```sh
# a program: C#, a Migrated.csproj and an executable
umig java-csharp src/main/java --main com.example.App --out out

# a library
umig java-csharp src/main/java --out out

# run on the JVM and as C#, and compare every method call
umig java-csharp src/main/java --main com.example.App --out out --compare "first arguments" --compare "other arguments" --trusted

# the project's own JUnit 5 or JUnit 4 tests as the gate
umig java-csharp src/main/java --tests src/test/java --resources src/main/resources --out out --trusted
```

Needs JDK 17 with `lib/src.zip` and either a cross-platform .NET 8/10 SDK (`dotnet`, override with `UMIG_DOTNET`) or, on Windows, a Roslyn `csc.exe` (Visual Studio or its build tools; override with `UMIG_CSC`). By default `--tfm auto` targets the highest installed `.NET` SDK (`net10.0` or `net8.0`) and falls back cleanly to `net48` when only Windows Framework/VS `csc.exe` is present.

```sh
# target a specific framework
umig java-csharp src/main/java --main com.example.App --out out --tfm net8.0
umig java-csharp src/main/java --main com.example.App --out out --tfm net10.0
umig java-csharp src/main/java --main com.example.App --out out --tfm net48
```

Use a dedicated output directory. These commands replace generated subdirectories.
`--compare` and `--tests` run code directly on the host, so they need `--trusted`.
Each JUnit process has a 64 MiB combined output limit. Supply regular resource
files with relative, slash-separated names.

| Option | Meaning |
| --- | --- |
| `--library DIR` | Java sources the program depends on; translated too, not reported as yours |
| `--classpath JAR` | needed only to compile the Java |
| `--resources DIR` | files that `getResource` finds |
| `--accept CLASS#MEMBER` | a Java runtime member you agree to lose; reaching it stops the program |
| `--keep CLASS#MEMBER` | a Java runtime member to translate although only reflection reaches it, such as `java.util.Date#<init>()` |
| `--encoding NAME` | encoding of the Java files, as for `javac` |
| `--tfm TFM` | target framework: `auto` (default: highest installed `.NET` SDK, else `net48` on Windows), `net8.0`, `net10.0`, or `net48` |
| `--idiomatic` | apply 7 checked ABI-preserving `proved` rewrites: `#8`, `#11`, `#13`, `#14`, `#15` in `Emitter.java` AST emission, plus `#6` and `#10` in post-emission `idiomatic.py` |
| `--idiomatic-bounded` | also apply opt-in literal-only `bounded` rewrites (`#12`, `#20`–`#25`) to generated user C# |
| `--compare ARGS` | writes `evidence.json` with a level for every method |
| `--tests DIR` | writes `tests.json` with both results for every test |
| `--trusted` | required with `--compare` and `--tests`: they run the program on your computer |
| `--test-dir DIR` | the directory the tests run in, usually that of the project |
| `--java-option OPTION` | an option for the JVM that runs the tests, such as the `--add-opens` of the library's own build |
| `--random A:B` | checks the engine itself on random programs with those seeds |

## How it works

1. `javac` parses and type-checks the sources. Java errors stop the migration.
2. Starting from `main` (or everything, for a library), the translator follows every call. When it reaches Java's own library it translates that code as well, from the `src.zip` of your JDK. `HashMap` therefore iterates in Java's order and `String.format` rounds as Java does, because it is the same algorithm.
3. Below that sits a small hand-written layer in [`runtime/`](../compiler_pipeline/java_csharp/runtime) for what Java implements natively: strings, arrays, threads, files, reflection on names.
4. Everything is written as C# and compiled.

## What it promises

- **Unsupported code of yours is an error.** Every reason is listed with file and line, and nothing is written.
- **A gap in the translated Java library is a trap.** The program stops with exit code 70 and the name of the missing member, even inside `catch (Throwable)`. `report.json` lists every trap in the output. There is no silent substitute.
- **Every method of yours has a level** after `--compare`: `tested-only` (it was called, and arguments, result and side effects agreed on every compared call), `mismatch`, or `unverified` (no run called it). Nothing is called `proved`.

## Measured results

Windows 11, JDK 17.0.16, .NET Framework 4.8. The conformance programs were run on 24 December 2026, the four Commons test suites too, the other rows on 22 December.

| Subject | Check | Result |
| --- | --- | --- |
| Apache Commons Codec 1.17.1 | its own JUnit tests, 973 results | 971 identical. The other 2 pass, but loop over 108 charsets instead of 173 |
| | every call, 228.5 million | 376 methods agree, 379 not called, 16 differ (explained below) |
| Apache Commons Lang 3.17.0 | its own JUnit tests, 4,369 results | 4,329 identical. 35 stop with the name of a member that is not translated: 29 are in reflection (6 of them only need more `--keep` options), 2 are exceptions in an object stream, and 4 are other library classes. 4 look for a method name in the stack trace of an exception that was never thrown. In 1 the JVM skipped cases in the long run; on its own it gives the same count as C# |
| Apache Commons Text 1.12.0 | its own JUnit tests, 1,224 results | 1,220 identical. 2 need a network address, 1 needs a script engine, and 1 that fills the memory was not run |
| Apache Commons CLI 1.9.0 | its own JUnit tests, 498 results | all identical |
| Jackson core 2.17.2 | 8,002 output lines | all identical |
| | every call, 1.37 million | 525 methods agree, 1,839 not called, 0 differ |
| ASM 9.6 | 4,002 output lines | all identical |
| | every call, 11.8 million | 254 methods agree, 257 not called, 0 differ |
| Conformance programs | 38 programs (incl. `Proxies.java` with `java.sql.SQLException` + `DriverManager#getLogWriter() -> null`), all identical call-by-call |
| Random programs | seeds 1400–1949 and 5000–5699 | 1,250 of 1,250 identical |
| Letter case | every code point from U+0000 to U+1FFFF | identical |

The 16 Codec differences: 12 methods of `Hex` run fewer times because 65 charsets of 173 are missing; `Hex.toString()` prints an identity hash; `BaseNCodec.isStrictDecoding` is off by one call in 12,061 because its tests draw random lengths without a seed; `BaseNCodec.createPositiveCapacity` depends on a test that first asks how much memory is free. `BaseNCodecInputStream.available` was called 9 times instead of 10 because Java's `InputStreamReader` asks its stream for `available()` between reads and the C# one does not.

Codec needed one `--accept`: `java.lang.System#getProperties()`, used only by a benchmark `main`. Seven of its tests use `commons-io`, for which the check used a small stand-in.

## Known differences

- **Text of JVM-made messages**, such as the one inside a `NullPointerException`, can differ. Identity hashes always do.
- **`Math.sin`, `exp`, `pow` and similar** come from .NET and can differ in the last digit.
- **`StackOverflowError`** cannot be caught; .NET ends the process.
- **Charsets:** UTF-8, UTF-16 (3 forms) and all of the JDK's one-byte charsets (104 in JDK 17), with tables read from your JDK. The others, such as Shift_JIS, are a trap.
- **Locales:** `Locale` itself is Java's. Numbers and money are formatted as your JDK does for every locale it has. So are dates, with the Buddhist and Japanese calendars where Java uses them. A locale the JDK does not list is a trap for dates. Turkish and Azeri letter case is supported; Lithuanian is a trap. A program starts in `en_US`.
- **Dates:** formats, time zones and their names come from tables taken from your JDK when the translator is built.
- **Dynamic proxies** now support translated interfaces and default method dispatch. Unmapped interface methods can still trap. The library results above were measured before this was added.
- **Object streams** write the bytes that Java writes, `serialVersionUID` included, and read them back. Enums, records, `Externalizable`, `writeReplace`, `readResolve` and subclasses of the streams work. A trap: exceptions, `StringBuilder`, the `java.util.concurrent.atomic` classes, lambdas and `ObjectInputFilter`. The library results above were measured before this was added.
- **Annotations** on your classes, fields, methods, constructors and parameters are read with their values and defaults, and behave as Java's own objects. A trap: annotations on hand-written library classes such as `String`, and annotations inside the JDK's own members. Annotations on types (`getAnnotatedReturnType`) and record components are refused. When several members with defaults share a place in Java's hash table, `toString()` lists them in source order; in Java that order can change between runs.
- **Traps:** charsets with more than one byte per character, except UTF-8 and UTF-16.
- **Stack traces:** an exception that was created but never thrown has no stack trace.
- **Threads** are real, but parallel streams run in order. Reads and writes of `volatile` fields keep Java's order.
- **Reflection** covers class names, interfaces, modifiers, constructors, arrays, generic types (including `Method#getGenericExceptionTypes()` for both method-level and class-level type variables), and the fields and methods of your own classes. A method handle can be made from such a method and turned into an interface with one method; other uses are a trap. What an access check might refuse is a trap.
- **Explicit reflection trap boundaries** (in `compiler_pipeline/java_csharp/runtime/lang.txt` and `annotations.txt`, relevant to Ticket 3.1 Commons Lang triage):
  - *Member/class metadata lookup:* `Class.forName` for an untranslated JDK/program class; `fields of <C> listed by reflection`, `methods of <C> listed by reflection`, `constructors of <C> listed by reflection`, `constructor of <C> looked up by reflection` (hidden when javac emits synthetic lambda/assert members or missing attribute metadata); `<C>#<init>(...)` / `<C>#<m>(...) called by reflection; --keep translates it` for reachable-by-reflection members not translated yet; `creating <C> by reflection`; `canonical name of <C>`, `interfaces of <C>`, `modifiers of <C>`, `generic types of <C>`, and `a type variable around the local class <C>`.
  - *Access checks:* `Field.get` / `Field.set of a non-public field` and `Method.invoke of a method that is not public` (when caller/owner packages or outermost classes differ and `setAccessible(true)` was not called).
  - *Annotations & invocation:* `annotations of a constructor or method`, `annotations of the parameters of a constructor of <C>`, `the annotations of <C>`, `the contents of the annotation ...`, `the default of ...`, `reflective constructor with primitive parameters`, `Field.get<Prim>`/`set<Prim> of another type`, `Field.set of a value of another type`, `a bridge method given another type`, and `Method.invoke on a <C>`.
  - *Refused before emission:* `Class#getRecordComponents()` and `Method#getAnnotatedReturnType()` (`AnnotatedType` / `TYPE_USE` annotations).
- **Pending conformance boundaries** (verified live on 29 Dec 2026 in [`validation/java_csharp_pending/`](../validation/java_csharp_pending/README.md)):
  - `LocaleFormats.java` (180 expected lines): compiles and builds; matches lines 1–14, then traps exit `70` on `java.util.Currency of a number format` (`DecimalFormatSymbols#getCurrency()`, with `java.util.Currency` listed in `//@trap` in `lang.txt`). Beyond currency metadata/display names (`*.cur.*`, 32 lines), `NumberFormat#getCompactNumberInstance` traps on `compact number formats` (`text.txt`, `*.compact.*`, 8 lines). Skipping those two blocks, **140 / 140** remaining lines match JDK 17 byte-identically across `de-DE`, `fr-FR`, `ja-JP`, and `ar-EG`.
  - `GenericsReflect.java` (27 expected lines): cleanly rejected before emission on `Class#getRecordComponents()` (line 212; cascading `unknown variable rcs` on line 213) and `Method#getAnnotatedReturnType()` (line 219). After adding `Method#getGenericExceptionTypes()`, skipping those two features matches **24 / 24** remaining lines against JDK 17 byte-identically.
  - Because closing either program faithfully requires full CLDR currency-display/compact-number tables or a `RecordComponent` + `AnnotatedType` reflection engine, both stay in `validation/java_csharp_pending/` and the conformance suite remains at 38 programs.
- **`line.separator`** is the one of the machine that runs the program.
- **JUnit:** the bundled stand-in covers assertions, assumptions, parameterized, nested and dynamic tests, lifecycle methods, and a test's locale and time zone. Of JUnit 4 it has `Assert`, `Assume`, lifecycle methods, `expected` and the common Hamcrest matchers; tests behind `@Rule` or `@RunWith` are listed as not run, and `timeout` is not measured. `assertTimeout` does not measure time. A test that stays silent for 3 minutes, or four times the longest wait on the JVM, is stopped and counted as different.
- **.NET Framework JIT:** it folds an inlined `x % 0` to `x` instead of throwing, so generated code tests for zero itself.

## Licence of translated Java library code

The repository holds none of the JDK's source. The output does contain a translation of the parts your program uses, made from your own JDK. OpenJDK is under GPLv2 with the Classpath Exception. Whether and how that affects distributing the output is a question for you and your counsel; this document does not answer it.
