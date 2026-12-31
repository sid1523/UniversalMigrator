# Migration Dossier: Apache Commons Codec (Java → Python)

> **Inspection scope:** The upstream `apache/commons-codec` source checkout (`benchmark-cache/`) is **not present** inside `<repo>`, and no downloads were performed. All facts below come strictly from readable files in `<repo>`. Anything requiring the upstream checkout is explicitly marked **`not inspected`**.

## Identification

- **Repository:** `apache/commons-codec` (from `benchmarks/real_codebases/four-medium.json`)
- **Pinned commit (benchmark manifest):** `86ba0b00528508cd214f5b422ee2829e5aaf7575` (`four-medium.json`, `validation/corpus-64.csv`)
- **Pinned archive SHA-256:** `6d40a3a9f3ef96e9d344f912132a78b1368b896e1786432ca31f13e36b001f0c` (`four-medium.json`)
- **Measured `umig java-csharp` version:** `Apache Commons Codec 1.17.1` (`docs/JAVA_CSHARP.md` — note: whether the `four-medium.json` pinned commit equals tag `1.17.1` is **not inspected**)
- **Selected benchmark entry:** `src/main/java/org/apache/commons/codec/binary/Hex.java` (`four-medium.json`)
- **Target route:** Java → Python (existing experimental route: `umig universal ... --to python`; note `umig` strict single-file Java → Python only covers a scalar console subset per `README.md`)

## Size

- **Repository file count counted by UIR scan:** `90` Java files in `validation/corpus-64.csv` (90 valid, 77 with counted code in that independent-file UIR scan).
- **Lines of code / byte size / total file count (including tests and resources):** **not inspected**.
- **Measured JUnit result count (from `docs/JAVA_CSHARP.md` for 1.17.1):** `973` test results; call trace recorded `228.5 million` calls across `376 + 379 + 16 = 771` methods (`docs/JAVA_CSHARP.md` lines 55–56).

## Licence

- **Upstream licence text / `LICENSE.txt` / `NOTICE.txt`:** **not inspected** (upstream archive not present in `<repo>`). Verify directly from the target checkout before redistributing any translated output.

## Language Features (Verified vs Not Inspected)

Verified from repository artifacts:
- **Interfaces:** `BinaryDecoder.java` line 23:8 triggered `expected class (at 'interface')` in portable discovery (`validation/corpus-64.csv`).
- **Checked exceptions & varargs:** `four_medium_probes.py` lines 397–403 wrap `Hex.toDigit(char, int)` with `DecoderException extends Exception` and varargs `Object... arguments` + `String.format`.
- **Characters / integer narrowing & exceptions:** `Hex.toDigit` maps ASCII digit/hex chars (`'0'–'9'`, `'A'–'F'`, `'a'–'f'`) and throws `DecoderException` on invalid input (`four_medium_probes.py` lines 387–404).
- **Reflection / identity hash / randomness / free memory checks (observed in 1.17.1 JUnit run, `docs/JAVA_CSHARP.md` line 68):**
  - `Hex.toString()` prints an identity hash.
  - `BaseNCodec.isStrictDecoding` tests draw unseeded random lengths.
  - `BaseNCodec.createPositiveCapacity` depends on a test querying free memory.
  - `BaseNCodecInputStream.available` interacted with `InputStreamReader.available()`.
- **Full class/generic/enum/annotation/stream/lambda inventory across all 90 files:** **not inspected**.

## Library Calls Used (Verified vs Not Inspected)

Verified from `docs/JAVA_CSHARP.md` and `benchmarks/real_codebases/four_medium_probes.py`:
- **`java.lang.System#getProperties()`** — required one `--accept` in Java → C#, used only by a benchmark `main` (`docs/JAVA_CSHARP.md` line 70).
- **`java.nio.charset.Charset` enumeration** — 2 of 973 JUnit tests iterate over available charsets (`173` on JDK 17 vs `6` in `umig java-csharp`: UTF-8, UTF-16 × 3, US-ASCII, ISO-8859-1; `docs/JAVA_CSHARP.md` lines 55, 68, 77).
- **`java.io.InputStreamReader` / `BaseNCodecInputStream.available()`** (`docs/JAVA_CSHARP.md` line 68).
- **`String.format(message, arguments)`** (`four_medium_probes.py` line 398, in the probe's `DecoderException` wrapper).
- **`commons-io`** — used by 7 of the JUnit tests (not production code), which required a small stand-in in the Java → C# check (`docs/JAVA_CSHARP.md` line 70).
- **Complete JDK / third-party import inventory (e.g., `MessageDigest`, `CRC32`, `Charset`, `ByteBuffer`, `Pattern`, collections):** **not inspected**.

## Test Setup

- **Build file (`pom.xml`), Maven plugins, Java source/target version, exact test dependencies:** **not inspected**.
- **What repository docs confirm:**
  - `docs/JAVA_CSHARP.md` ran Commons Codec `1.17.1`'s own JUnit 5 test suite (`973` results) using the bundled JUnit stand-in under `compiler_pipeline/java_csharp/junit/` (requires `--tests`, `--resources`, and a small stand-in for `commons-io` in 7 tests).
  - `benchmarks/real_codebases/four_medium.py` builds a standalone `javac` probe for `Hex.toDigit` only (`76` single-character cases: `40..111`, `0`, `127`, `160`, `255`), which matched across all 5 target languages in the adapted legacy-scalar benchmark (`FOUR_MEDIUM.md` line 34).
- **Python-side test harness:** Does **not** exist yet in `<repo>`. A Java → Python migration needs a Python test runner (e.g., `unittest`/`pytest` port or cross-runtime differential driver comparing JVM output against Python output).

## Likely Blockers (Java → Python)

1. **Multi-file Java project / Maven layout & OOP in `umig universal`:** Per `docs/UNIVERSAL.md` line 71, `umig universal` Java entry mode only supports direct static calls to a sibling utility class with no overloads, no object state, and no Maven resolution. Whole-library Java → Python requires either extending the `umig java-csharp` javac-backed graph translator with a Python emitter or expanding `umig universal` substantially.
2. **Checked/unchecked Java semantics and fixed-width integers:** Java `byte` (`-128..127`), `int` (32-bit wrapping), `long` (64-bit wrapping), `char` (unsigned 16-bit UTF-16 code unit), and unsigned shifts (`>>>`) do not match Python arbitrary-precision `int`. See `handoff/mappings/java_to_python.json` (`j2py.math.abs_int`, `j2py.math.floorDiv`, `j2py.math.round_double`, `j2py.math.pow`, `j2py.math.sqrt`, `j2py.math.min_double`).
3. **Strings, charsets, and regex:** UTF-16 code units vs Python Unicode code points (`j2py.text.length`, `charAt`, `substring`, `indexOf`); `trim()` vs `strip()` (`j2py.text.trim`); `173` JDK charsets vs Python codec names/error handlers/BOM handling; `String.format` rounding (`j2py.fmt.fixed_double`: HALF_UP vs ties-to-even).
4. **Collections & nulls:** `ArrayList.subList` live view (`j2py.list.subList_view`), `HashMap.putIfAbsent` vs `dict.setdefault` on `null`/`None` (`j2py.map.putIfAbsent`), `1 == True == 1.0` key aliasing (`j2py.map.get`), `String.join` on `null` (`j2py.fmt.join`), `List.add`/`Set.add` boolean return values vs `None`.
5. **Streaming & crypto/hash/charset JDK APIs:** Any production code using `java.io.InputStream`/`OutputStream`, `FilterInputStream`, `java.security.MessageDigest`, or `java.nio.charset.Charset` (full list **not inspected**) will need explicit Python runtime shims or refusal-by-name traps.
6. **Non-deterministic or JVM-coupled tests:** `Hex.toString()` identity hash, unseeded random lengths in `BaseNCodec.isStrictDecoding`, free-memory query in `BaseNCodec.createPositiveCapacity`, and `commons-io` dependency in 7 tests (`docs/JAVA_CSHARP.md` lines 68, 70).
7. **Historical portable discovery failure:** Failed immediately at `BinaryDecoder.java:23:8` (`expected class (at 'interface')`) in `validation/corpus-64.csv`.

## Suggested Migration Order

*(General order derived from the verified `umig` data; re-rank once the full Commons Codec source tree is inspected for exact package dependencies.)*

1. **Inspect upstream checkout first:** Inventory packages, LOC, `LICENSE.txt`, `pom.xml`, JDK imports, reflection sites, and `commons-io` test helpers.
2. **Reuse the javac-backed translator architecture:** Rather than stretching `umig universal`'s static-only Java frontend, consider emitting Python from the attributed `javac` model (as `compiler_pipeline/java_csharp/` already does for C#) with explicit 32/64-bit integer helpers and traps for unmodelled JDK members.
3. **Pure stateless helpers first:** Start with `Hex.toDigit` / `binary/Hex.java` (already exercised by `four_medium_probes.py`) and any leaf encoding/decoding tables and exception types.
4. **Core byte codecs:** Migrate base/codec classes, enforcing signed `byte` (`-128..127`) and unsigned `byte & 0xFF` semantics plus UTF-8/UTF-16/ISO-8859-1/US-ASCII byte conversions.
5. **Remaining packages (digests, phonetic/language encoders, CLI/net helpers):** Order by dependency depth after inspection; refuse or trap any unmapped JDK digest/charset/system call by name.
6. **Test gate:** Build a cross-runtime JUnit-to-Python differential gate mirroring `docs/JAVA_CSHARP.md`, isolating the 7 `commons-io` tests, unseeded random tests, identity-hash checks, and `System.getProperties()`.
