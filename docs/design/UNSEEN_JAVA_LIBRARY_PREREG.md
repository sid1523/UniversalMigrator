# Pre-Registration: Unseen Java Library Challenge (`apache/commons-csv`) — Ticket 3.3

> **Status:** Cold run done on 29 December 2026, without a score ([section 6](#6-cold-run))
> **Base commit:** `fe1ebb2` (2026-12-29) · **Roadmap ticket:** Phase 3 **3.3** ([ROADMAP.md](../ROADMAP.md))
> **Pre-registration integrity rule:** Target selection, pinning procedure, cold-scoring protocol, and reporting schema are locked **before** fetching `apache/commons-csv` or testing whether it compiles or passes under `umig java-csharp`.

---

## 1. Selected Target Library

| Field | Value |
|---|---|
| **Repository** | [`https://github.com/apache/commons-csv`](https://github.com/apache/commons-csv) |
| **License** | `Apache-2.0` (permissive) |
| **Build / Test Framework** | Maven, JUnit 5 (`org.junit.jupiter`) |
| **Pinned release tag** | `rel/commons-csv-1.14.1` |
| **Pinned commit SHA** | `e14ef86d34211f9d1b9b6040c5f6dbafc93ba907` |
| **Source archive SHA-256** | `96315e4b1117c037ce4d93c862708a522d685ae4d5c73ceb52106493a8e2f763` (`37,097,190` bytes, fetched 2026-12-29) |
| **Cached locally?** | Fetched 2026-12-29 (not yet run before cold scoring below) |

### Verification of Non-Overlap

Checked prior to pre-registration (read-only):
- [four-medium.json](../../benchmarks/real_codebases/four-medium.json) Java entries (10 repos): `apache/commons-codec`, `apache/commons-lang`, `FasterXML/jackson-core`, `google/gson`, `google/guava`, `JCTools/JCTools`, `jhy/jsoup`, `JOML-CI/JOML`, `junit-team/junit4`, `RoaringBitmap/RoaringBitmap`. **`apache/commons-csv` is absent.**
- `build/upstream/` Java entries (1 repo): `apache__commons-codec`. **`apache/commons-csv` is absent.**
- Measured test suites in [JAVA_CSHARP.md](../../docs/JAVA_CSHARP.md) (4 suites): Apache Commons Codec 1.17.1, Apache Commons Lang 3.17.0, Apache Commons Text 1.12.0, Apache Commons CLI 1.9.0. **`apache/commons-csv` is absent.**

---

## 2. Selection Rationale

`apache/commons-csv` is a small, self-contained, zero-network core parsing/formatting library with a JUnit 5 suite. Compared to the four Commons libraries already evaluated in [JAVA_CSHARP.md](../../docs/JAVA_CSHARP.md):

| Already-Evaluated Library | Primary JDK Surface Exercised |
|---|---|
| `apache/commons-codec` 1.17.1 | Byte arrays, bit manipulation, charsets, digest/encoding tables |
| `apache/commons-cli` 1.9.0 | Command-line option parsing, collections, string formatting |
| `apache/commons-text` 1.12.0 | String substitution/interpolation, similarity algorithms, lookup maps |
| `apache/commons-lang` 3.17.0 | Broad utilities, reflection, serialization, locales, concurrency helpers |

**New / complementary JDK surface stressed by `apache/commons-csv`:**
- Stateful character-stream parsing and printing (`Reader` / `Writer`, `BufferedReader`, `StringReader` / `StringWriter`, `PushbackReader`-style lookahead / `ExtendedBufferedReader`, line-ending handling).
- `Appendable` contracts (`CSVPrinter` targeting `Appendable` / `Flushable` / `Closeable`).
- Enums and nested predefined formats (`QuoteMode`, `DuplicateHeaderMode`, `CSVFormat.Predefined`).
- `Serializable` value/configuration classes (`CSVFormat`, `CSVRecord`) and builder patterns.
- `Iterable` / `Iterator` / `Closeable` parser lifecycle (`CSVParser` implementing `Iterable<CSVRecord>` and `Closeable`), plus `Stream` conversion where exposed.
- Zero network dependencies in core parsing and printing.

---

## 3. Cold-Scoring Protocol (Strict)

> [!IMPORTANT]
> Fetching `apache/commons-csv` and executing the cold run **require network access and explicit user approval** (Phase 3 follow-up / CI execution). Neither has been performed during pre-registration.

### Step 1 — Pin & Verify (No Engine Execution)
1. Select the latest stable `rel/commons-csv-*` tag on `https://github.com/apache/commons-csv`.
2. Record the exact tag, 40-char commit SHA, and source archive SHA-256 checksum into this document (replacing `<PIN_AT_FETCH_TIME>` above) **before** unpacking or running anything.
3. Verify the downloaded archive's SHA-256 matches the recorded value.
4. Record the exact `universal-migrator` commit SHA used for the cold run, plus JDK version, .NET SDK / Roslyn `csc` version, and OS.

### Step 2 — Zero Pre-Runs, Zero Engine Edits
- **Zero** trial migrations or cherry-picked file tests before the official cold run.
- **Zero** edits to `compiler_pipeline/java_csharp/` (Java translator, `World.java`, `Emitter.java`, or `runtime/*.txt`) before the cold result is recorded.
- Run with **zero** `--accept` and **zero** `--keep` flags on the initial cold pass so true out-of-the-box behavior is captured. If upstream `src/test/java` requires compile-only test JARs (e.g., `commons-io`, Mockito, or Hamcrest declared in `pom.xml`), record them verbatim and report whether each failure is a missing test-scope dependency (`harness_error`) vs an engine gap.

### Step 3 — Exact Cold Command
Using the CLI interface defined in [cli.py](../../compiler_pipeline/java_csharp/cli.py):

```sh
umig java-csharp \
  <commons-csv>/src/main/java \
  --tests <commons-csv>/src/test/java \
  --resources <commons-csv>/src/test/resources \
  --out <out-dir>/commons-csv-cold
```

*(If `src/main/resources` exists and contains non-Java files, include an additional `--resources <commons-csv>/src/main/resources`. Do not modify any other default flags.)*

### Step 4 — Preserve Cold Evidence
Archive immutably (never overwrite during post-fix iterations):
- `<out-dir>/commons-csv-cold/tests.json`
- `<out-dir>/commons-csv-cold/csharp/report.json` (if emitted)
- Full stdout/stderr log and exit code of the cold command
- Engine commit SHA, target framework (`--tfm`), JDK version, and OS

---

## 4. Success Metrics & Reporting Format

Results will be published in `benchmarks/unseen/commons-csv/` (or appended here in a clearly separated post-run section, never deleting the cold baseline) using the exact fields emitted by `run_suite` (`tests.json`) and `report.json`:

### 4.1 Headline Metrics Table

| Metric | Cold Baseline | Post-Fix | Delta | Notes |
|---|---:|---:|---:|---|
| Engine commit SHA | `<sha>` | `<sha>` | — | |
| Target framework (`--tfm`) | `<tfm>` | `<tfm>` | — | |
| Total JUnit tests discovered (`tests`) | `—` | `—` | `—` | |
| Identical JVM vs C# (`same`) | `—` | `—` | `—` | |
| Passing on JVM (`passed_on_jvm`) | `—` | `—` | `—` | |
| Differing (`len(different)`) | `—` | `—` | `—` | |
| Traps hit (exit code `70`) | `—` | `—` | `—` | Unique member count & test count |
| Silent mismatches (P0) | `—` | `—` | `—` | Any non-zero freezes feature work |

### 4.2 Traps Grouped by Exact Member Name
Every runtime trap reached (exit code `70` / `JRT.FirstTrap`) must be tabulated verbatim:

| Exact `JRT.Trap(...)` / Missing Member Name | Test Count | Classification (`jdk-gap` / `reflection` / `serial` / `charset` / `io` / `other`) | Follow-Up Ticket |
|---|---:|---|---|
| `<exact member string>` | `—` | `—` | `—` |

### 4.3 Errors Grouped by Exact Category
Every non-identical test or failed build must be assigned to **exactly one** category (never dropped, hidden, or conflated):

| Category | Definition | Cold Count | Post-Fix Count |
|---|---|---:|---:|
| `compile_refusal` | `umig java-csharp` refused unsupported Java syntax/semantics with file & line | `—` | `—` |
| `csc_error` | Generated C# failed Roslyn / `dotnet build` compilation | `—` | `—` |
| `trap` | Reached untranslated library member at runtime (exit code `70`) | `—` | `—` |
| `assertion_diff` | Both JVM and C# ran without trap, but JUnit pass/fail/exception differed | `—` | `—` |
| `timeout` | C# test exceeded silence limit (3 min or 4× JVM wait) | `—` | `—` |
| `harness_error` | Missing test-scope dependency / JUnit stand-in gap / environment issue | `—` | `—` |

### 4.4 Post-Fix Delta & Regression Table
For every fix landed after the cold baseline, record:
- Exact general engine/runtime change and PR/ticket reference
- New minimal conformance test added to `compiler_pipeline/java_csharp/conformance/`
- Cold → post-fix delta on `apache/commons-csv`
- Confirmation of **zero regressions** on Codec (971/973+), CLI (498/498), Text (1,220/1,224+), and Lang (`4,329+` / `4,369`).

---

## 5. Non-Negotiable Integrity & Generality Rules

1. **No repo-specific hacks.** Zero special-casing of `org.apache.commons.csv.*` package/class/method names, test names, or expected outputs anywhere in the translator, runtime, or JUnit stand-in.
2. **Only general engine/runtime fixes may follow cold scoring.** Every fix must address a general Java language or JDK library contract and ship with a standalone conformance or unit test that does not depend on `commons-csv`.
3. **Never alter the cold baseline.** Cold numbers remain permanently recorded verbatim alongside post-fix numbers.
4. **No silent mismatches.** Any test where C# silently returns a wrong result (instead of refusing at compile time or trapping with exit code `70`) triggers the roadmap P0 stop rule: freeze feature work on `java-csharp` until fixed with a permanent regression test.
5. **External approval gate.** No network fetch of `https://github.com/apache/commons-csv`, no Maven download, and no JVM/CLR build runs until explicitly approved by the project owner.

---

## 6. Cold run

29 December 2026, engine commit `6837c5d`, JDK 17.0.16, `csc` with .NET Framework 4.8 (`--tfm auto`), Windows 11. The archive had the SHA-256 recorded in section 1. The command was the one of section 3, unchanged.

| Metric | Cold result |
|---|---|
| Result | Stopped before translation: `javac` reports 293 errors in the Java sources |
| Tests discovered, identical, differing, traps | Not measured |
| Category | `harness_error` for the whole run |

The sources need libraries that Maven would download: `commons-io` and the SpotBugs annotations for the library itself, and JMH, Mockito, H2, `commons-lang3`, `commons-codec`, OpenCSV and SuperCSV for its tests. JUnit's `@TempDir` is missing from the stand-in for JUnit, which is a gap of the engine.

This says nothing about how well the engine translates commons-csv. The next run needs those jars (`--classpath`, `--library`) and is no longer the cold run; report it beside this one.
