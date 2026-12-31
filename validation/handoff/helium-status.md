# Handoff Status (`helium-handoff`)

Base commit: `68a7bbe` (branch `helium-handoff`, worktree `<repo>`).
Status: **ALL 5 TASKS COMPLETE** — ready for handoff on branch `helium-handoff`.

Environment observed:
- OS: Windows
- JDK 17: `17.0.16` (`C:\Program Files\Eclipse Adoptium\jdk-17.0.16.8-hotspot\bin\javac.exe` and `java.exe`)
- Python: `3.13.14` (`<home>\AppData\Local\Programs\Python\Python313\python.exe`)
- Roslyn `csc.exe`: `5.0.0-2.25529.7 (68a9207c)` (`C:\Program Files\Microsoft Visual Studio\18\Community\MSBuild\Current\Bin\Roslyn\csc.exe`), .NET Framework `4.8.10008` (Release `534296`)
- Other tools found on PATH: `rustc`, `cargo`, `gcc` (not invoked)
- Temp/cache dirs used: `<repo>\.tmp` and `<repo>\.umig_cache` (both removed after stopping)

## Disk History

- Before Task 1: `6.32 GB` free; after Task 1: `6.31 GB` free.
- During Task 2 attempt 1: `6.35 GB` free -> dropped externally to `0.83 GB` (`0.84 GB` after cleanup); stopped per the 3 GB rule.
- Resumed after user freed space: Task 2 ran at `5.12 GB` → `4.10 GB` (run 1), then `4.57 GB` → `4.58 GB` (final verified run).
- Task 3: `4.60 GB` free.
- Task 4: `4.64 GB` free.
- Task 5: `4.64 GB` free before and after CLI runs (`.tmp` and `.umig_cache` deleted).

## Progress

| Task | Status | Commit |
| --- | --- | --- |
| 1. Java test programs (`handoff/java/`) | **Done** | `40236a8` |
| 2. Library mapping tables (`handoff/mappings/`) | **Done** | `dfb3846` |
| 3. Idiomatic C# rewrites (`handoff/design/IDIOMATIC_CSHARP.md`) | **Done** | `5e307ca` |
| 4. Migration dossiers (`handoff/dossiers/`) | **Done** | `87ff388` |
| 5. Draft user docs (`handoff/docs/`) | **Done** | Pending commit (this task) |

## Files

### Completed — Task 1 (`handoff/java/`)

All 5 programs were compiled with JDK `17.0.16` `javac -encoding UTF-8 -Xlint:all` and executed twice sequentially with JDK `17.0.16` `java -Xmx300m -Dfile.encoding=UTF-8`. Both runs produced byte-for-byte identical stdout and empty stderr for every program. Line endings in `.expected.txt` are LF (matching `.gitattributes`). None have been run through `umig java-csharp` yet.

| File | Purpose | Done | Verification | Open questions / notes |
| --- | --- | --- | --- | --- |
| `handoff/java/ObjectStreams.java` + `.expected.txt` | Tests `Serializable`, primitives/String/arrays, `transient`, `static`, `serialVersionUID` lookup and mismatch (`InvalidClassException`), custom `writeObject`/`readObject` + validation (`InvalidObjectException`), `serialPersistentFields` (`PutField`/`GetField`), `readResolve`, `writeReplace`, `Externalizable`, non-`Serializable` superclass ctor invocation, `NotSerializableException`, shared diamond and top-level references, self and 2-node cycles, `reset()`, `writeUnshared`/`readUnshared`, enum identity, `LinkedHashMap` round-trip, `null`, `EOFException`. | Yes | `javac` 1 expected warning (`AutoVersion` intentionally omits `serialVersionUID`); 2 runs identical, 29 lines, 1172 bytes. | `ObjectInputFilter` and `readObjectNoData` not included. `InvalidClassException` message depends on flipping last byte of `serialVersionUID` (`3003` -> `3002`). |
| `handoff/java/LocaleFormats.java` + `.expected.txt` | Tests `DecimalFormatSymbols`, `NumberFormat` (general, integer, percent, currency, compact short/long), `DateFormat` (FULL/LONG/MEDIUM/SHORT), `SimpleDateFormat`, `DateTimeFormatter`, `Month`/`DayOfWeek` display names, `String.format`, `MessageFormat`, and `WeekFields` for `de-DE`, `fr-FR`, `ja-JP`, and `ar-EG`, plus parse round-trips and `ParseException`. Non-ASCII and control code units are escaped as `\uXXXX` so U+00A0, U+202F, U+200F, U+061C, and scripts stay exact and console-encoding independent. | Yes | `javac` 0 warnings; 2 runs identical, 180 lines, 10509 bytes. | Output reflects JDK `17.0.16` default CLDR provider; notable details observed: `ar-EG` `DateFormat` emits Arabic-Indic digits while `DateTimeFormatter.ofLocalizedDate` emits ASCII digits; `de-DE.compact.long` outputs `2 Million`; `fr-FR` uses U+202F grouping and U+00A0 before `%`/`€`; `ja-JP.cur.3` rounds `-12.5` to `-\uFFE512`. |
| `handoff/java/AnnotationsReflect.java` + `.expected.txt` | Tests `SOURCE`/`CLASS`/`RUNTIME` retention, `isAnnotation()`, `getAnnotations()` vs `getDeclaredAnnotations()` (sorted deterministically), `@Inherited` on class vs interface, `@Repeatable` (`getAnnotation`, container, `getAnnotationsByType`), rich element types and defaults, `Method.getDefaultValue()`, equality/hashCode/`annotationType()`, reflective element invocation, field/ctor/parameter/`TYPE_USE` annotations, record component propagation, and `getAnnotation(null)`. | Yes | `javac` 0 warnings; 2 runs identical, 37 lines, 1182 bytes. | Package-level annotations (`package-info.java`) cannot fit in a single self-contained class file and were omitted. |
| `handoff/java/GenericsReflect.java` + `.expected.txt` | Tests `TypeVariable` (single, multi-bound, recursive with cycle guard), `ParameterizedType` (including `getOwnerType()` on `Outer.Inner`), `WildcardType` (`extends`, `super`, unbounded), `GenericArrayType`, raw vs parameterized `getGenericSuperclass()`/`getGenericInterfaces()`, method type params/return/params/throws, bridge/synthetic method (sorted deterministically), runtime erasure vs anonymous `TypeRef` token, record component generic types, and `AnnotatedType`. | Yes | `javac` 1 expected warning (`RawBox` intentionally extends raw `Box`); 2 runs identical, 27 lines, 3309 bytes. | `AnnotatedArrayType` and `AnnotatedTypeVariable` were not separately exercised. |
| `handoff/java/DynamicProxies.java` + `.expected.txt` | Tests `Proxy.newProxyInstance` (single/multi-interface), `isProxyClass`, superclass/interfaces, `getInvocationHandler` (and non-proxy error), `instanceof`, normal/null-args/static/default (`InvocationHandler.invokeDefault`) calls, `Object` methods routed to handler, `Method.invoke` on proxy, declared checked vs undeclared checked (`UndeclaredThrowableException`) vs unchecked vs `Error`, `null` return for primitive vs reference, wrong return type (`ClassCastException`), overlapping covariant return types, erased generic interface, invalid `newProxyInstance` arguments, and nested proxies. | Yes | `javac` 0 warnings; 2 runs identical, 33 lines, 1875 bytes. | Lines 22, 24, 31 contain JDK 17 helpful `NullPointerException`/`ClassCastException` messages, which `docs/JAVA_CSHARP.md` notes may differ on C#. |

### Completed — Task 2 (`handoff/mappings/`)

All 4 tables cover `text`, `lists`, `maps`, `sets`, `maths`, `parsing`, and `formatting`. Every non-`none` row was executed on **both** runtimes sequentially (OpenJDK `17.0.16` with `-Xmx300m`, Roslyn `5.0.0` / .NET Framework `4.8.1`, CPython `3.13.14`): **371 Java**, **203 C#**, and **168 Python** case checks, exit code `0`, zero relation mismatches. Each row records `source`, `target`, `relation` (`exact`/`differs`/`none`), `differences` (`null`, `empty`, `negative_index`, `overflow`, `unicode`, `ordering`, `exceptions`, `mutation`, plus `other`), `tests`, `verification` (`tested` only when both sides ran; `untested` only for `none` rows), and raw `test_evidence`.

| File | Purpose | Done | Verification | Notable observed runtime findings |
| --- | --- | --- | --- | --- |
| `handoff/mappings/java_to_csharp.json` | 49 rows (9 `exact`, 37 `differs`, 3 `none`; 46 `tested`, 3 `untested`). | Yes | Both sides ran cleanly. | `Math.pow(1.0, +Infinity)` is `NaN` in JDK 17 vs `1.0` in .NET Fx 4.8.1; `(long)Math.Round(NaN)` is `-9223372036854775808` vs `0`; `(-0.0).ToString("F2")` drops sign (`"0.00"`) while `0.125`/`0.375` matched `HALF_UP`; `Convert.ToInt32(null, 16)` returns `0`; `string.Join(null, ...)` treats null sep as `""`; `Integer.parseInt("\u0663")` returns `3` vs `FormatException`; `double.Parse("1,000", InvariantCulture)` returns `1000`. |
| `handoff/mappings/csharp_to_java.json` | 35 rows (6 `exact`, 25 `differs`, 4 `none`; 31 `tested`, 4 `untested`). | Yes | Both sides ran cleanly. | `Math.Ceiling(-0.5)` returns `+0.0` (sign bit 0) on .NET Fx 4.8.1 vs `-0.0` (sign bit 1) on JDK 17; `"a\u00ADb".IndexOf("ab")` returns `0` in C# culture-sensitive search vs `-1` in Java; `string.IsNullOrWhiteSpace("\u00A0")` is `true` vs `false` in JDK 17 `isBlank()`; `Math.Round(-0.5)` and `Math.rint(-0.5)` both returned `-0.0`. |
| `handoff/mappings/java_to_python.json` | 38 rows (6 `exact`, 30 `differs`, 2 `none`; 36 `tested`, 2 `untested`). | Yes | Both sides ran cleanly. | `min(1.0, nan)` returns `1.0` and `min(0.0, -0.0)` returns `0.0` in Python vs `NaN` and `-0.0` in Java; `math.pow(1.0, inf)` returns `1.0` vs `NaN`; `putIfAbsent` overwrites `null` while `setdefault` keeps `None`; `Integer.parseInt` and `int()` both accept `"\u0663"`. |
| `handoff/mappings/python_to_java.json` | 32 rows (8 `exact`, 22 `differs`, 2 `none`; 30 `tested`, 2 `untested`). | Yes | Both sides ran cleanly. | `len(s)` matches `s.codePointCount(0, s.length())` including emoji; `s.strip()` differs on U+00A0; `a % b` matches `Math.floorMod(a, b)` for negative operands and `Long.MIN_VALUE % -1 == 0`; `1 == True` aliasing affects `dict`/`set`. |

### Completed — Task 3 (`handoff/design/`)

| File | Purpose | Done | Verification | Notes |
| --- | --- | --- | --- | --- |
| `handoff/design/IDIOMATIC_CSHARP.md` | 24 idiomatic C# rewrites grounded in `compiler_pipeline/java_csharp/Emitter.java`, `docs/JAVA_CSHARP.md`, `docs/ROADMAP.md`, and Task 2's live-tested `java_to_csharp.json` / `csharp_to_java.json` findings. Each gives Before, After, exact preconditions, counterexample, checker design, and max earnable level (`proved`/`bounded`/`tested-only`/`unverified`). | Yes | Static design review; all cited repo paths (`Emitter.java`, `intervals.py`, `Reflect.java`, `Corners.java`, `Objects_.java`) verified present. | Separates ABI-preserving body rewrites from ABI-changing member rewrites and notes Roslyn 5.0 syntax vs missing `.NET Framework 4.8` BCL APIs. |

### Completed — Task 4 (`handoff/dossiers/`)

Upstream source checkouts (`benchmark-cache/`) are **not** present in `<repo>`, and no downloads were performed. Every dossier uses only files readable in `<repo>` and explicitly marks uninspected upstream items (LOC, licence text, full import/feature inventories, build configs) as **`not inspected`**.

| File | Purpose | Done | Verification | Notes |
| --- | --- | --- | --- | --- |
| `handoff/dossiers/commons-codec-java-to-python.md` | Pinned `apache/commons-codec` (`86ba0b00...`) Java → Python dossier grounded in `four-medium.json`, `docs/JAVA_CSHARP.md`, `four_medium_probes.py`, `corpus-64.csv`, and Task 2 `java_to_python.json`. | Yes | Cross-checked all hashes, counts (`90` files, `973` JUnit results, `771` methods, `76` `Hex.toDigit` cases), and blockers. | Upstream `LICENSE.txt`, `pom.xml`, LOC, and full JDK import inventory marked `not inspected`. |
| `handoff/dossiers/python-semver-to-cpp-and-rust.md` | Pinned `python-semver/python-semver` (`5e3598e1...`) Python → C++/Rust dossier grounded in `python-medium.json`, `PYTHON_MEDIUM.md`, `python_medium.py`, `corpus-64.csv`, `v016-entries.json`, `CORPUS_ENGINE_PASS.md`, and `docs/UNIVERSAL.md`. | Yes | Cross-checked hashes, counts (`7` files, `49` `compare` cases), and entry error `version:52:5`. | Upstream `LICENSE`, `pyproject.toml`, LOC, and line 52 syntax marked `not inspected`. |
| `handoff/dossiers/smaz-c-to-rust.md` | Pinned `antirez/smaz` (`2f625846...`) small C library → Rust dossier grounded in `c-medium.json`, `C_MEDIUM.md`, `native_cases/smaz_api.c`, `c_medium.py`, `corpus-64.csv`, and `v016-entries.json`. | Yes | Cross-checked hashes, counts (`3` files, `4` counted decls in v0.16 Python check, `19` decompress cases), and API signatures. | Upstream `LICENSE`, LOC, and internal `smaz.c` `<string.h>`/pointer code marked `not inspected`. |

### Completed — Task 5 (`handoff/docs/`)

Every command block shown in `handoff/docs/` was executed verbatim from `<repo>` via `python migrator.py` (with `PYTHONDONTWRITEBYTECODE=1`, `TMP`/`TEMP` inside `.tmp`, and `UMIG_CACHE` inside `.umig_cache`; both removed afterwards). No packages were installed and no claims exceed existing docs (`README.md`, `docs/JAVA_CSHARP.md`, `docs/UNIVERSAL.md`, `docs/ROADMAP.md`, `validation/V016.md`).

| File | Purpose | Done | Verification | Notes |
| --- | --- | --- | --- | --- |
| `handoff/docs/GETTING_STARTED.md` | Prerequisites, 3 migration routes, JDK 17 vs Java 8 warning, `--version`, and full `doctor` output. | Yes | Ran `migrator.py --version` (`umig 0.16.0`, RC 0) and `migrator.py doctor` (RC 0). | Notes `python migrator.py` invocation because `umig` is not on `PATH` without installing. |
| `handoff/docs/COMMANDS.md` | `--help` (30 subcommands), `schema --list` (13 schemas), `explain`, `assess`, `strangle-plan`, `universal` project Python→Python and Python→Rust (`--check`, `--report`, compile/run printing `3750` / `13500`), `--library --export`, and `java-csharp --help`. | Yes | All 13 commands executed cleanly (RC 0). | `java-csharp` execution itself was not run (only `--help`). |
| `handoff/docs/REFUSALS.md` | Strict default, `universal` (construct, typo, `--check`, contracts), and `java-csharp` (compile errors + trap exit code `70`) refusal rules plus verification labels. | Yes | Executed 3 real exit-code-2 refusals (`refuse_set`, `refuse_typo`, `SEMANTIC_PATH_UNAVAILABLE`). | Verbatim stderr quoted. |
| `handoff/docs/LIMITATIONS.md` | Consolidated limitations from existing repo docs (`README.md`, `docs/UNIVERSAL.md`, `docs/JAVA_CSHARP.md`, `docs/ROADMAP.md`, `validation/V016.md`). | Yes | Cross-checked against cited docs. | Zero claims beyond existing docs. |

### Other Handoff Files

| File | Purpose | Done | Verification | Notes |
| --- | --- | --- | --- | --- |
| `handoff/STATUS.md` | Complete handoff index, environment, verification summaries, disk history, and open questions. | Yes | Reviewed | Final summary updated for Task 5 commit. |
| `handoff/SUSPECTED_BUGS.md` | Recorded tooling / `doctor` / `assess` observations found during Task 5. | Yes | Reviewed | 3 minor/UX observations (none modified in engine code). |

## Summary & Open Questions for Engine Agent

All 5 requested tasks are complete on branch `helium-handoff` (commits: Task 1 `40236a8`, disk-block note `8158863`, Task 2 `dfb3846`, Task 3 `5e307ca`, Task 4 `87ff388`, Task 5 pending commit below):

1. **Task 1:** 5 JDK `17.0.16` conformance programs + `.expected.txt` (each run twice identically) — ready to test against `umig java-csharp` as object streams, non-English locales, reflection annotations, generic reflection, and dynamic proxies land.
2. **Task 2:** 4 mapping tables (`154` rows total: `143` live-tested on both sides across `371` Java + `203` C# + `168` Python checks, `11` `none`/untested; zero relation mismatches). Re-test C# rows on .NET 8/10 before generalizing beyond `.NET Framework 4.8.1`.
3. **Task 3:** `IDIOMATIC_CSHARP.md` — 24 checked rewrite specs with preconditions, counterexamples, checker outlines, and max earnable levels.
4. **Task 4:** 3 dossiers (`commons-codec`, `python-semver`, `smaz`) built strictly from readable files in `<repo>`, with uninspected upstream items explicitly marked `not inspected`.
5. **Task 5:** 4 draft user docs under `handoff/docs/` with every shown command executed verbatim.

### Open Questions / Unsure Items

- **Upstream source trees absent:** `benchmark-cache/` is not present in `<repo>`, so Task 4 could not inspect upstream `LICENSE`, LOC, build files, full import lists, or `src/semver/version.py:52`.
- **`umig java-csharp` was not executed:** Only `java-csharp --help` was run in Task 5 (to keep disk/time bounded and because `doctor` does not resolve VS 18 `csc.exe` off `PATH`).
- **Task 2 C# runtime version:** Roslyn `5.0.0` / `.NET Framework 4.8.1` exhibits pre-.NET Core 3.0 behaviors (`Math.Ceiling(-0.5) == +0.0`, `Math.Pow(1.0, +Infinity) == 1.0`, `(-0.0).ToString("F2") == "0.00"`, `double.ToString("R")` dropping `-` on `-0.0`). Verify separately if targeting .NET 8/10.
- **Task 1 CLDR sensitivity:** `LocaleFormats.expected.txt` captures JDK `17.0.16` CLDR output; minor CLDR updates across JDK versions may differ.
- **Minor `doctor`/`assess` observations:** See `handoff/SUSPECTED_BUGS.md` (3 low-severity items; engine code untouched).
