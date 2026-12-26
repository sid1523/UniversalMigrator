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

The remaining two pending conformance programs hit explicit by-design traps or refusals (verified live on 26 Dec 2026):

| Program | Live result | Exact boundary |
| --- | --- | --- |
| `LocaleFormats.java` | Compiled; matched lines 1–14, then trapped exit `70` | `java.util.Currency` of a number format (`DecimalFormatSymbols.getCurrency()`) |
| `GenericsReflect.java` | Rejected cleanly before emission | `Method#getGenericExceptionTypes()`, `Class#getRecordComponents()`, and `AnnotatedType` |

The recorded JDK 17 outputs remain in `expected/` for reference.
