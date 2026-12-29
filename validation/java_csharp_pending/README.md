# Java to C# check programs that are not connected yet

Nothing here is used by the engine. `compiler_pipeline/java_csharp/runtime/*.txt` is loaded by name, so these files stay out of it until they compile and pass.

- [The report](../handoff/pending-parts.md) describes the drafts for streams, annotations and proxies as they were before they were connected or replaced.
- `conformance/`: Java programs with the output of JDK 17 in `expected/`.

## Status of each file

Object streams and annotations ship with the translator in
[serialization.txt](../../compiler_pipeline/java_csharp/runtime/serialization.txt)
and [annotations.txt](../../compiler_pipeline/java_csharp/runtime/annotations.txt).
The [dynamic proxy runtime](../../compiler_pipeline/java_csharp/runtime/proxy.txt)
and conformance programs
[DynamicProxies.java](../../compiler_pipeline/java_csharp/conformance/DynamicProxies.java)
and [Proxies.java](../../compiler_pipeline/java_csharp/conformance/Proxies.java)
(unblocked by allowing `java.sql.SQLException` + constant `DriverManager#getLogWriter() -> null`;
all 39 lines agree with JDK 17 when omitting helpful NPE/CCE message text) now ship with the translator.

The remaining two pending conformance programs hit explicit by-design traps or refusals (verified live on 29 Dec 2026 against JDK 17.0.16 + Roslyn `csc.exe`, `use_daemon=False`):

| Program | Live result | Exact boundary | Line-by-line status (vs `expected/*.txt`) |
| --- | --- | --- | --- |
| `LocaleFormats.java` | Compiled and built; matched lines 1–14, then trapped exit `70` | `java.util.Currency of a number format` (`DecimalFormatSymbols#getCurrency()`, `//@trap java.util.Currency` in `lang.txt`); later `compact number formats` (`NumberFormat#getInstance` in `text.txt`) | **180 expected lines:** lines 1–14 match unmodified before trapping on line 15 (`de-DE.cur.meta`). Skipping the `*.cur.*` (32 lines) and `*.compact.*` (8 lines) blocks, **140 / 140** remaining lines match JDK 17 byte-identically (0 mismatches, exit `0`), covering `DecimalFormatSymbols`, `NumberFormat` (number/integer/percent), `DateFormat`, `SimpleDateFormat`, `java.time` `DateTimeFormatter`, `String.format`, `MessageFormat`, and `WeekFields` across `de-DE`, `fr-FR`, `ja-JP`, and `ar-EG`. |
| `GenericsReflect.java` | Rejected cleanly before emission | `Class#getRecordComponents()` (line 212; plus cascading `unknown variable rcs` on line 213) and `Method#getAnnotatedReturnType()` (line 219) | **27 expected lines:** `Method#getGenericExceptionTypes()` (`compute.throws`, line 194) is now supported in `lang.txt` and `Emitter.java`. Skipping the `record.*` (2 lines) and `annotatedRet` (1 line) calls, **24 / 24** remaining lines match JDK 17 byte-identically (0 mismatches, exit `0`). |

Both remain in `validation/java_csharp_pending/` rather than `compiler_pipeline/java_csharp/conformance/` because closing them faithfully requires:

- `LocaleFormats.java`: full `java.util.Currency` plus localized currency display-name tables (`Currency#getDisplayName(Locale)`) and CLDR `CompactNumberFormat` pattern tables/plural rules across all JDK locales.
- `GenericsReflect.java`: `java.lang.reflect.RecordComponent` metadata/runtime support and a full `AnnotatedType` (`AnnotatedParameterizedType`, `AnnotatedWildcardType`, `TYPE_USE` type-path) reflection engine.

The recorded JDK 17 outputs remain in `expected/` for reference.
