# Java to Python (`umig java-python`)

`umig java-python` is a compiler-backed migration route from Java 17 to Python 3.12+ driven by `javac`'s attributed AST (`JavaPythonTranslator.java`) and a zero-dependency Java semantics runtime (`compiler_pipeline/java_python/runtime/java_rt.py`).

## Use it

```sh
# Translate Java sources and bytecode-check the output
umig java-python src/ --main com.example.App --out out

# Translate and differentially compare JVM vs generated Python output
umig java-python src/ --main com.example.App --out out --compare "" --trusted

# With library sources or compile classpath
umig java-python src/main/java --library src/lib/java --classpath deps.jar --main App --out out
```

Requirements:
- JDK 17+ (`javac` on `PATH`; `umig` resolves `<jdk_home>/bin/java` directly so an older `java` binary on `PATH` does not break execution).
- Python 3.12+.

`--compare` executes both JVM bytecode and generated Python directly on the host and requires `--trusted`. Output directories must be new and empty.

## What it handles

- **Compiler-attributed Java OOP:** classes, abstract classes, interfaces, inheritance, `super(...)`/`this(...)` constructor chaining, field initializers, `static` blocks, anonymous classes, enums (with constructors/fields/methods/`values()`/`valueOf()`/`ordinal()`/`name()`), records (generated accessors, `equals`, `toString`, canonical constructors), and deterministic overload mangling across hierarchies.
- **Exact Java arithmetic & conversions:** fixed-width `byte`/`short`/`int`/`long`/`char`/`float`, truncating integer `/` and `%` throwing `JArithmeticException` on zero divisor, masked shifts (`<<`, `>>`, `>>>`), saturating float/double → int/long casts, Java string concatenation (`+`), pre/post `++`/`--`, and compound assignments.
- **Control flow:** `if`/`else`, `while`, `do-while`, `for`, enhanced `for-each`, `switch` statements with fall-through, rule-style `switch` and `switch` expressions, labeled `break`/`continue`, `try`/`catch`/`finally`, `try-with-resources`, `throw`, `assert`, `instanceof` pattern binding, expression lambdas, and method references.
- **Core JDK runtime (`java_rt.py`):** `System.out`/`err`/`arraycopy`/`identityHashCode`/`nanoTime`/`currentTimeMillis`, UTF-16 `String` helpers, `StringBuilder`/`StringBuffer`, `Character`, `Math` (`round` ties toward +∞), `Integer`/`Long`/`Double`/`Float`/`Byte`/`Short`/`Boolean`, `Arrays`, `Collections`, `Objects`, `ArrayList`/`LinkedList`/`HashMap`/`LinkedHashMap`/`TreeMap`/`HashSet`/`LinkedHashSet`/`TreeSet`/`ArrayDeque`/`Stack`/`Optional`, `Stream`/`IntStream`/`Collectors` (`filter`, `map`, `mapToInt`, `flatMap`, `distinct`, `sorted`, `limit`, `skip`, `reduce`, `anyMatch`, `allMatch`, `noneMatch`, `findFirst`, `toList`, `collect`, `joining`, `groupingBy`, `counting`, `summingInt`), `ByteBuffer`/`ByteOrder` (BE & LE), `DataOutputStream`/`DataInputStream`, `MessageDigest` (MD5/SHA-1/SHA-256/SHA-512), `Base64` (standard & URL `withoutPadding`), `CRC32`/`Adler32` (`Checksum`), `java.time` (`LocalDate`, `Instant`, `Duration`), `Pattern`/`Matcher`, `ByteArrayOutputStream`/`ByteArrayInputStream`, `BigInteger`, `BigDecimal`/`RoundingMode`, and Java exception hierarchy.

## Contracts & Traps

- Java compile errors stop before publication (`status: "source_error"`, exit `2`).
- Unsupported syntax in user code is rejected with `file:line: reason` (`status: "rejected"`, exit `1`).
- Unmapped JDK methods/fields/constructors emit `java_rt._trap("pkg.Class#member")`, which exits with code `70` when reached, and are listed in `report.json["traps"]` (`schema: "java-python-v1"`, `proof: false`).

## Measured results

Windows 11, JDK 17.0.16, Python 3.13.14 (`test_java_python_route.py`):
- **9 / 9 passed live** (`tested-only` differential JVM vs Python): OOP/overloads/inheritance/enums/records, semantic edge cases (`java_float`, `java_shift`, `java_round`, div-by-zero, switch fallthrough/expression), collections/strings/regex/`BigInteger`/`Arrays`, multi-file package & exceptions, Streams/Collectors/`IntStream`, `ByteBuffer` (LE) + `DataOutputStream`/`DataInputStream` + SHA-256 + Base64 + `CRC32`/`Adler32`, `java.time` + `BigDecimal` rounding modes, exit-70 trap on `Runtime.availableProcessors()`, and `source_error` refusal.
