# Java to C# parts that are not connected yet

Nothing here is used by the engine. `compiler_pipeline/java_csharp/runtime/*.txt` is loaded by name, so these files stay out of it until they compile and pass.

- `runtime/` contains the pending annotation implementation. Gaps are listed in [the report](../handoff/pending-parts.md).
- `conformance/`: Java programs with the output of JDK 17 in `expected/`.

Object streams ship with the translator too, in
[serialization.txt](../../compiler_pipeline/java_csharp/runtime/serialization.txt).
The [dynamic proxy runtime](../../compiler_pipeline/java_csharp/runtime/proxy.txt)
and [conformance program](../../compiler_pipeline/java_csharp/conformance/DynamicProxies.java)
now ship with the translator. The recorded JDK output remains here for reference.
