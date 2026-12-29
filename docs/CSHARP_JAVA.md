# C# to Java (`umig csharp-java`)

`umig csharp-java` is a compiler-backed migration route from C# to Java 17 driven by Roslyn (`CSharpCompilation` + `SemanticModel`), supporting both cross-platform .NET 8/10 SDKs (`dotnet` + `Roslyn/bincore/csc.dll`) and Visual Studio's `csc.exe` targeting .NET Framework 4.8 on Windows.

## Use it

```sh
# Translate C# sources and compile generated Java 17
umig csharp-java Program.cs --out out

# Translate and differentially compare .NET Framework vs JDK 17 output
umig csharp-java Program.cs --out out --compare "" --trusted

# Emit Java without compiling
umig csharp-java src/ --out out --no-build
```

Requirements:
- Either a cross-platform .NET 8/10 SDK (`dotnet` with `Roslyn/bincore/csc.dll` and `Microsoft.CodeAnalysis.CSharp.dll`; override host with `UMIG_DOTNET`) or, on Windows, Visual Studio Build Tools (`csc.exe` alongside `Microsoft.CodeAnalysis.dll` and `Microsoft.CodeAnalysis.CSharp.dll`; override with `UMIG_CSC`).
- JDK 17+ (`javac` on `PATH`; `umig` resolves `<jdk_home>/bin/java` directly).

`--compare` executes both the original C# binary and generated Java directly on the host and requires `--trusted`. Output directories must be new and empty.

## What it handles

- **Roslyn `SemanticModel`:** resolves types (`var`), overloads, constructors (`: base(...)` / `: this(...)`), virtual/override inheritance, enums, auto/full properties (`get_`/`set_`), extension methods (`ReducedFrom`), and static members.
- **Value-type structs:** emits `.copy()` helpers so struct assignment preserves C# copy semantics rather than Java reference aliasing.
- **Modern C# features:** nullable value types (`int?`, `.HasValue`, `.Value`), `??`, `?.`, interpolated strings (`$"..."` including `{x:F2}`/`{x:D4}`/`{x:X}` format specs), `ref`/`out` parameters (`CsRef<T>`), `is` pattern checks, `as`, `switch` expressions, `foreach` over arrays/`List`/`Dictionary`/`string`, and lambdas.
- **LINQ & BCL runtime (`CsRuntime.java`):** `Where`, `Select`, `SelectMany`, `GroupBy`, `ToDictionary`, `Zip`, `Concat`, `Union`, `Intersect`, `Except`, `OrderBy`, `OrderByDescending`, `Distinct`, `Take`, `Skip`, `TakeWhile`, `SkipWhile`, `ToList`, `Count`, `Any`, `All`, `First`, `FirstOrDefault`, `Last`, `LastOrDefault`, `Single`, `SingleOrDefault`, `ElementAt`, `Average`, `Aggregate`, `Sum`, `Min`, `Max`, `Range`, `Repeat`, `Reverse`; `Console`, `String`, `StringBuilder`, `Char`, `Regex`/`Match`/`Groups`, `Convert` (`ToBase64String`/`FromBase64String`/numeric), `Encoding.UTF8`/`ASCII`/`Latin1`, `BitConverter` (LE), `DateTime`/`TimeSpan`/`Guid`, `System.IO.Path`, `System.Numerics.BigInteger`, `List<T>`, `Dictionary<K,V>`, `SortedDictionary<K,V>`, `HashSet<T>`, `SortedSet<T>`, `Queue<T>`, `Stack<T>`, `Array`; `Math.Round` (**ties-to-even** matching C#'s default `MidpointRounding.ToEven`), `Math.Abs` (throwing `CsOverflowException` on `int.MinValue`/`long.MinValue`), and C# exception hierarchy.

## Contracts & Traps

- C# compile errors stop before publication (`status: "source_error"`, exit `2`).
- Unsupported C# syntax stops with location and reason (`status: "rejected"`, exit `1`).
- Unmapped .NET BCL methods, properties, and fields emit `CsRuntime.trap("Namespace.Type#Member")`, exiting with code `70` when reached, and are recorded in `report.json["traps"]` (`schema: "csharp-java-v1"`, `proof: false`).

## Numbers and text

The target is what modern .NET prints under the invariant culture. .NET Framework 4.8 differs in a few places: it prints
15 digits of a `double`, writes `Infinity` in the form of the machine's culture, and groups digits by the machine's locale.

- **Integers:** `byte` and `ushort` are kept in a Java `int`, `uint` in a `long`, and every result is cut to its C# width.
  `ulong` is kept in a `long`; division, comparison, right shift, text and conversion to `double` or `decimal` treat it as unsigned.
- **Text comparison:** `CompareOrdinal`, `StringComparison.Ordinal` and `OrdinalIgnoreCase` compare UTF-16 units. `Compare`,
  `CompareTo`, `Sort`, `OrderBy` and the sorted collections use the culture order (lower case before upper case).
- **Formats:** `D`, `E`, `F`, `G`, `N`, `P`, `R`, `X` and custom patterns like `0.00` and `#,##0.0`. Any other format stops with exit 70.
- **Refused:** `checked` expressions, arrays of more than one dimension, floating point to `ulong`, collections of `ulong`,
  the other `StringComparison` values, `StringSplitOptions.TrimEntries`, named arguments out of order, `case` patterns, and types split over several files.
- **`AppendLine`** and `Console.WriteLine` end a line as .NET does on Linux.
- **Crashes:** an uncaught exception counts as the same when its type, its message and everything printed before it agree.
  Exit codes and stack traces always differ between the two platforms.

## Measured results

Windows 11, Roslyn `csc` 5.0 (.NET Framework 4.8), JDK 17.0.16 (`test_csharp_java_route.py`):
- **7 / 7 passed live** (`tested-only` differential CLR vs JVM): classes/structs (value-copy)/properties/enums/inheritance, LINQ + `List` + nullable `int?` + `??` + string interpolation, `Math.Round` ties-to-even + `Math.Abs(int.MinValue)` overflow + `Dictionary`/`foreach`, extended LINQ (`GroupBy`/`Union`/`Intersect`/`Except`/`Repeat`/`Aggregate`) + `Regex`/`Match`/`Groups` + `Convert`/Base64/`Encoding.UTF8`/`BitConverter` + `DateTime`/`TimeSpan`/`Path`, `SortedDictionary` + `BigInteger`, exit-70 trap on `Environment.MachineName`, and `source_error` refusal.
