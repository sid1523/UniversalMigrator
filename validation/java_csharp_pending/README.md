# Java to C# check programs that are not connected yet

Nothing here is used by the engine. `compiler_pipeline/java_csharp/runtime/*.txt` is loaded by name, so these files stay out of it until they compile and pass.

- [The report](../handoff/pending-parts.md) describes the drafts for streams, annotations and proxies as they were before they were connected or replaced.
- `conformance/`: Java programs with the output of JDK 17 in `expected/`.

Object streams and annotations ship with the translator too, in
[serialization.txt](../../compiler_pipeline/java_csharp/runtime/serialization.txt)
and [annotations.txt](../../compiler_pipeline/java_csharp/runtime/annotations.txt).
The [dynamic proxy runtime](../../compiler_pipeline/java_csharp/runtime/proxy.txt)
and [conformance program](../../compiler_pipeline/java_csharp/conformance/DynamicProxies.java)
now ship with the translator. The recorded JDK output remains here for reference.
