# Java to C#

`umig java-csharp` migrates whole Java programs and libraries to C#: classes, dispatch, generics, lambdas, inner classes, exceptions, enums, records, switch patterns, streams and the parts of the Java library they use. It uses no model and makes no guesses. The same input always gives the same output.

## Use it

```sh
# a program: C#, a Migrated.csproj and an executable
umig java-csharp src/main/java --main com.example.App --out out

# a library
umig java-csharp src/main/java --out out

# run on the JVM and as C#, and compare every method call
umig java-csharp src/main/java --main com.example.App --out out --compare "first arguments" --compare "other arguments"

# the project's own JUnit 5 tests as the gate
umig java-csharp src/main/java --tests src/test/java --resources src/main/resources --out out
```

Needs Windows, JDK 17 with `lib/src.zip`, and a Roslyn `csc` (Visual Studio or its build tools; set `UMIG_CSC` to choose one). The generated code targets .NET Framework 4.8.

| Option | Meaning |
| --- | --- |
| `--library DIR` | Java sources the program depends on; translated too, not reported as yours |
| `--classpath JAR` | needed only to compile the Java |
| `--resources DIR` | files that `getResource` finds |
| `--accept CLASS#MEMBER` | a Java runtime member you agree to lose; reaching it stops the program |
| `--compare ARGS` | writes `evidence.json` with a level for every method |
| `--tests DIR` | writes `tests.json` with both results for every test |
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

22 December 2026, Windows 11, JDK 17.0.16, .NET Framework 4.8.

| Subject | Check | Result |
| --- | --- | --- |
| Apache Commons Codec 1.17.1 | its own JUnit tests, 973 results | 971 identical. The other 2 pass, but loop over 6 charsets instead of 173 |
| | every call, 228.5 million | 376 methods agree, 379 not called, 16 differ (explained below) |
| Jackson core 2.17.2 | 8,002 output lines | all identical |
| | every call, 1.37 million | 525 methods agree, 1,839 not called, 0 differ |
| ASM 9.6 | 4,002 output lines | all identical |
| | every call, 11.8 million | 254 methods agree, 257 not called, 0 differ |
| Conformance programs | 13 programs, 380 output lines | all identical |
| Random programs | seeds 1400–1949 and 5000–5699 | 1,250 of 1,250 identical |
| Letter case | every code point from U+0000 to U+1FFFF | identical |

The 16 Codec differences: 12 methods of `Hex` run fewer times because of the 6 charsets; `Hex.toString()` prints an identity hash; `BaseNCodec.isStrictDecoding` is off by one call in 12,061 because its tests draw random lengths without a seed; `BaseNCodec.createPositiveCapacity` depends on a test that first asks how much memory is free. `BaseNCodecInputStream.available` was called 9 times instead of 10 because Java's `InputStreamReader` asks its stream for `available()` between reads and the C# one does not.

Codec needed one `--accept`: `java.lang.System#getProperties()`, used only by a benchmark `main`. Seven of its tests use `commons-io`, for which the check used a small stand-in.

## Known differences

- **Text of JVM-made messages**, such as the one inside a `NullPointerException`, can differ. Identity hashes always do.
- **`Math.sin`, `exp`, `pow` and similar** come from .NET and can differ in the last digit.
- **`StackOverflowError`** cannot be caught; .NET ends the process.
- **Charsets:** UTF-8, UTF-16 (3 forms), US-ASCII and ISO-8859-1. Any other charset Java knows is a trap.
- **Locales:** formatting is English only. Turkish and Azeri letter case is supported; Lithuanian is a trap.
- **Traps:** date and time formats in `String.format`, time-zone data, `asIntBuffer()` and similar views, `Path.hashCode`.
- **Threads** are real, but parallel streams run in order, and `volatile long` and `double` are plain fields.
- **Reflection** covers class names, constructors and the fields of your own classes.
- **`line.separator`** is the one of the machine that runs the program.
- **JUnit:** the bundled stand-in covers assertions, assumptions, parameterized tests and lifecycle methods. `assertTimeout` does not measure time.
- **.NET Framework JIT:** it folds an inlined `x % 0` to `x` instead of throwing, so generated code tests for zero itself.

## Licence of translated Java library code

The repository holds none of the JDK's source. The output does contain a translation of the parts your program uses, made from your own JDK. OpenJDK is under GPLv2 with the Classpath Exception. Whether and how that affects distributing the output is a question for you and your counsel; this document does not answer it.
