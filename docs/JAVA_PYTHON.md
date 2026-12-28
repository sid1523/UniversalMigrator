# Java to Python (`umig java-python`)

`umig java-python` is a compiler-backed migration route from Java 17 to Python 3.12+ driven by `javac`'s attributed AST (`JavaPythonTranslator.java`) and a zero-dependency Java semantics runtime (`compiler_pipeline/java_python/runtime/java_rt.py`).

## Use it

```sh
# Translate Java sources and bytecode-check the output (warm JVM worker enabled by default)
umig java-python src/ --main com.example.App --out out

# Disable persistent JVM worker for one-shot debugging
umig java-python src/ --main com.example.App --out out --no-daemon

# Translate and differentially compare JVM vs generated Python output
umig java-python src/ --main com.example.App --out out --compare "" --trusted

# With library sources or compile classpath
umig java-python src/main/java --library src/lib/java --classpath deps.jar --main App --out out
```

Requirements:
- JDK 17+ (`javac` on `PATH`; `umig` resolves `<jdk_home>/bin/java` directly so an older `java` binary on `PATH` does not break execution).
- Python 3.12+.

`--compare` executes both JVM bytecode and generated Python directly on the host and requires `--trusted`. Output directories must be new and empty.

## Persistent JVM Worker Daemon

`compiler_pipeline/routes/javac_toolchain.py` provides a thread-safe persistent worker pool (`PersistentJavaWorker`, `java_worker_request`, `shutdown_java_workers`) serving `JavaPythonTranslator --server` over newline-delimited JSON:
- Reuses one warm JVM process across sequential migrations (opt out with `use_daemon=False` or `--no-daemon`).
- Enforces per-request timeouts, bounded response sizes (4 MiB), stderr ring-buffer capture, hung-process kill + eviction, crash recovery on the next request, and `atexit` shutdown so no orphan `java` processes remain.
- Closes `StandardJavaFileManager` per request to avoid file-handle leaks across warm calls.
- Uses a fresh `Context` / `JavacTaskImpl` per request so no AST or symbol state leaks between migrations.

## What it handles

- **Compiler-attributed Java OOP:** classes, abstract classes, interfaces, inheritance, `super(...)`/`this(...)` constructor chaining, field initializers, `static` blocks, anonymous classes, enums (with constructors/fields/methods/`values()`/`valueOf()`/`ordinal()`/`name()`), records (generated accessors, `equals`, `toString`, canonical constructors), custom checked exceptions extending JDK exceptions (allocated via `cls.__new__(cls)` with `super().__init__(...)`), builtin-safe local naming (`len`, `str`, `id`, etc.), and deterministic overload mangling across hierarchies.
- **Exact Java arithmetic & conversions:** fixed-width `byte`/`short`/`int`/`long`/`char`/`float`, truncating integer `/` and `%` throwing `JArithmeticException` on zero divisor, masked shifts (`<<`, `>>`, `>>>`), saturating float/double → int/long casts, Java string concatenation (`+`), pre/post `++`/`--`, and compound assignments.
- **Control flow:** `if`/`else`, `while`, `do-while`, `for`, enhanced `for-each`, `switch` statements with fall-through, rule-style `switch` and `switch` expressions, labeled `break`/`continue`, `try`/`catch`/`finally`, `try-with-resources`, `throw`, `assert`, `instanceof` pattern binding, expression lambdas, and method references.
- **Core JDK runtime (`java_rt.py`):** `System.out`/`err`/`arraycopy`/`identityHashCode`/`nanoTime`/`currentTimeMillis`, UTF-16 `String` helpers, `StringBuilder`/`StringBuffer`, `Character`, `Math` (`round` ties toward +∞), `Integer`/`Long`/`Double`/`Float`/`Byte`/`Short`/`Boolean`, `Arrays`, `Collections`, `Objects`, `ArrayList`/`LinkedList`/`HashMap`/`LinkedHashMap`/`TreeMap`/`HashSet`/`LinkedHashSet`/`TreeSet`/`ArrayDeque`/`Stack`/`Optional`, `Stream`/`IntStream`/`Collectors` (`filter`, `map`, `mapToInt`, `flatMap`, `distinct`, `sorted`, `limit`, `skip`, `reduce`, `anyMatch`, `allMatch`, `noneMatch`, `findFirst`, `toList`, `collect`, `joining`, `groupingBy`, `counting`, `summingInt`), `ByteBuffer`/`ByteOrder` (BE & LE), `DataOutputStream`/`DataInputStream`, `MessageDigest` (MD5/SHA-1/SHA-256/SHA-512), `Base64` (standard & URL `withoutPadding`, strict alphabet/unit validation throwing `IllegalArgumentException`), `CRC32`/`Adler32` (`Checksum`), `java.time` (`LocalDate`, `Instant`, `Duration`), `Pattern`/`Matcher`, `ByteArrayOutputStream`/`ByteArrayInputStream`, `BigInteger`, `BigDecimal`/`RoundingMode`, and Java exception hierarchy.

## Contracts & Traps

- Java compile errors stop before publication (`status: "source_error"`, exit `2`).
- Unsupported syntax in user code is rejected with `file:line: reason` (`status: "rejected"`, exit `1`).
- Unmapped JDK methods/fields/constructors emit `java_rt._trap("pkg.Class#member")`, which exits with code `70` when reached, and are listed in `report.json["traps"]` (`schema: "java-python-v1"`, `proof: false`).

## Measured results

Windows 11, JDK 17.0.16, Python 3.13.14 (`tests/test_java_python_route.py`):
- **13 / 13 passed live** (`tested-only` differential JVM vs Python, plus worker reuse/timeout/crash recovery): OOP/overloads/inheritance/enums/records, semantic edge cases (`java_float`, `java_shift`, `java_round`, div-by-zero, switch fallthrough/expression), collections/strings/regex/`BigInteger`/`Arrays`, multi-file package & exceptions, Streams/Collectors/`IntStream`, `ByteBuffer` (LE) + `DataOutputStream`/`DataInputStream` + SHA-256 + Base64 + `CRC32`/`Adler32`, `java.time` + `BigDecimal` rounding modes, multi-file OOP codec library (`codec_oop`, 8 classes / 43 methods, 0 traps), exit-70 trap on `Runtime.availableProcessors()`, `source_error` refusal, warm worker PID reuse + shutdown, and hung/crashed worker eviction & recovery.
- **Warm daemon benchmark** (10 sequential migrations of `compiler_pipeline/java_python/fixtures/codec_oop`, 8 classes / 43 methods, JAR cache warm):
  - Cold (`use_daemon=False`): **15.70 s** (**1,570 ms/call**)
  - Warm (`use_daemon=True`): **6.79 s** (**679 ms/call**)
  - Speedup: **2.31×**
- **Flagship evidence labeling:** `benchmarks/real_codebases/flagship_verify.py --suite java-codec-oop` records `source_kind: "multi-file-library"` (distinguished from `"cleanroom-core"` and `"upstream-repo"`), signs an Ed25519 certificate, and replays `umig verify-cert` (`verify_cert_ok: true`).
- **Real unmodified upstream `apache/commons-codec` 1.17.1 (`source_kind: "upstream-repo"`):**
  - 25 unmodified upstream Java files across `org.apache.commons.codec`, `binary/`, and `digest/` (`PureJavaCrc32`, `PureJavaCrc32C`, `MurmurHash2`, `MurmurHash3`, `XXHash32`) — **32 classes, 268 methods** — translate with **`traps: {}`** and match OpenJDK 17 byte-for-byte on **220 / 220** cases (`Hex`: 47, `Base64`: 63, `Base32`: 48, `Base16`: 27, `MurmurHash3` 32+128: 24, `CRC32`/`CRC32C`: 8, `MurmurHash2`: 1, `XXHash32`: 1, `BinaryCodec`: 1; `status: "tested-only"`). Signed with an Ed25519 certificate verified via `umig verify-cert` (exit `0`).
  - Including `Resources.java` and `BaseNCodec*Stream` (34 files, 40 classes, 308 methods) compiles cleanly with only 6 honest JDK traps (`InputStream#read`, `OutputStream#{close,flush,write}`, `Class#getClassLoader`, `ClassLoader#getResourceAsStream`).
  - Upstream testing uncovered and fixed JVM-descriptor primitive overload tags (`Z` vs `B`, preventing `boolean`/`byte` constructor collisions), enum `_clinit()` ordering before class static initializers, `_jset_attr`/`_jset_idx`/`_jupd_attr`/`_jupd_idx` expression-position assignments, and JDK mappings for primitive `BYTES`, `Integer.{compareUnsigned,reverseBytes}`, `Long.{reverseBytes,rotateLeft,rotateRight}`, `CharSequence.{length,charAt}`, `Comparable.compareTo`, `Class.{getSimpleName,getName}`, `String.regionMatches`, `BigInteger.{bitLength,toByteArray}`, `java.nio.Buffer`/`ByteBuffer.hasArray`, `Charset.{defaultCharset,forName,name}`, and `OutOfMemoryError`.
