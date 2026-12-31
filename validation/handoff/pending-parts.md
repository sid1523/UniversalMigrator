# Pending Parts Handoff

Branch: `pending-parts` (worktree at `<repo>`, cut from `java-csharp-flagship` at `b9b7960`).

All changes are **new files only** under `pending_parts/` plus this `HANDOFF.md`. Zero existing files were modified, and nothing is auto-loaded by `compiler_pipeline/java_csharp/__init__.py` (`runtime/*.txt` glob) or `test_java_csharp.py` (`conformance/*.java` glob, which asserts 21 existing conformance files).

Nothing was pushed or merged. The main repository working tree (`<repo>`) was never edited, built, or run.

## Commits (local only)

1. `69e6c9b` — `pending(java-csharp): add runtime specs for object streams, annotations, and proxies`
2. `3386d77` — `pending(java-csharp): add JDK 17 conformance programs and expected outputs`
3. `62c9f1b` — `pending(corpus): add Commons Codec 1.17.1 Java-to-Python expected results`
4. `0441991` — `pending(corpus): add antirez/smaz C-to-Rust expected results`
5. `f3692b8` — `pending(corpus): add python-semver C++/Rust expected results`
6. (next commit) — `docs: add HANDOFF.md for pending-parts`

---

## Inventory of New Files and Where to Connect Them

### 1. Java → C# Runtime Sections (`runtime/*.txt` format)

| File | What it does | Where to connect |
| --- | --- | --- |
| `pending_parts/runtime/serialization.txt` | `//@allow`, `//@native umig.Serialization`, `ObjectStreamField`, `ObjectStreamClass`, `ObjectOutputStream` (with `PutField`), `ObjectInputStream` (with `GetField` and `ObjectInputValidation`), and `JavaProxyAttribute`. Implements JDK 17 Object Serialization Stream Protocol (`0xACED` / `0x0005`), Modified UTF-8, `TC_STRING`/`TC_LONGSTRING`, `TC_BLOCKDATA`/`TC_BLOCKDATALONG`, handle table & cycles, `reset()`, `writeUnshared`/`readUnshared`, `Externalizable` (protocol v1 and v2), `writeObject`/`readObject`/`readObjectNoData`/`writeReplace`/`readResolve`, `serialPersistentFields`, non-serializable superclass no-arg constructor invocation via `FormatterServices.GetUninitializedObject`, and `InvalidClassException` / `NotSerializableException` / `NotActiveException` / `InvalidObjectException` / `StreamCorruptedException`. | 1. Move to `compiler_pipeline/java_csharp/runtime/serialization.txt`.<br>2. In `runtime/lang.txt` line 10, remove `java.io.ObjectInputStream`, `java.io.ObjectOutputStream`, `java.io.ObjectStreamField`, and `java.io.ObjectStreamClass` from `//@trap`.<br>3. In `World.java`, when `ObjectOutputStream` or `ObjectInputStream` is reached, emit `JavaFieldsAttribute`, `JavaMethodsAttribute`, `JavaInterfacesAttribute`, and `JavaConstructorsAttribute` for reachable `Serializable`/`Externalizable` classes (and keep `serialVersionUID`, `serialPersistentFields`, and hook methods `writeObject`/`readObject`/`readObjectNoData`/`writeReplace`/`readResolve`).<br>4. Move `JavaProxyAttribute` into `runtime/JRT.cs` if `serialization.txt` and `proxy.txt` are loaded independently.<br>5. Wire `ObjectInputStream.resolveProxyClass` to `Proxy.getProxyClass` once `proxy.txt` is connected (currently traps loudly). |
| `pending_parts/runtime/annotations.txt` | `//@allow` for core `java.lang.annotation` types and `AnnotatedElement`, `//@native umig.Annotations` (`JRT_Annotations`), and `//@replace` blocks for `Class`, `AccessibleObject`, `Method`, `Field`, and `Constructor`. Uses a self-delimiting LL(1) encoding (`Z`/`B`/`S`/`C`/`I`/`J`/`F`/`D`/`T`/`L`/`E`/`A`/`[`), bit-exact `float`/`double` serialization, `System.Reflection.Emit` dynamic annotation proxy synthesis, defensive cloning of arrays, `@Inherited` class-only lookup (declared before inherited, matching JDK 17), `@Repeatable` container unwrapping (including empty container fallback to inherited), `Method.getDefaultValue()`, `Method`/`Constructor.getParameterAnnotations()`, and JDK 17 `equals`/`hashCode`/`toString` (including single-member `value` omission). | 1. Move to `compiler_pipeline/java_csharp/runtime/annotations.txt`.<br>2. Add `JavaAnnotationsAttribute`, `JavaAnnotationDefaultsAttribute`, and `JavaParameterAnnotationsAttribute` (exact shapes documented at the top of `annotations.txt`) to `compiler_pipeline/java_csharp/runtime/JRT.cs`.<br>3. Update `Emitter.java` (currently `kept(Symbol)` at lines 1492–1496 only emits annotation class names) to emit full encoded runtime annotation values, member defaults, `@Repeatable` container name, and parameter annotations.<br>4. Replace the `/*gap java.lang.reflect.AnnotatedElement#...*/` traps in `runtime/lang.txt` (lines 203–206, 1194–1198, 1252, 1341) with the `//@replace` blocks in `annotations.txt`.<br>5. In `World.java`, retain annotation interface types, their members, and any enum/class referenced in runtime annotation values when annotation reflection is reached. |
| `pending_parts/runtime/proxy.txt` | `//@allow java.lang.reflect.InvocationHandler`, trap replacement for `InvocationHandler.invokeDefault`, and `//@native java.lang.reflect.Proxy`. Implements interface validation (null, non-interface, repeated, >65,535 limit), caching keyed by `(ClassLoader, ordered interfaces)`, `isProxyClass`, `getInvocationHandler`, `newProxyInstance`, `getProxyClass`, `System.Reflection.Emit` sealed `Proxy` subclasses with `[JavaProxy]`, `[JavaName]`, `[JavaModifiers]`, `[JavaInterfaces]`, and `[JavaConstructors]`, `Object` method dispatch (`hashCode`, `equals`, `toString`), first-interface precedence, covariant return narrowing, incompatible return rejection, checked exception intersection with `UndeclaredThrowableException` wrapping, `args == null` for zero-arg methods, exact-wrapper primitive unboxing, and `JavaMethodsAttribute`-based C# method-name matching. | 1. Move to `compiler_pipeline/java_csharp/runtime/proxy.txt`.<br>2. Ensure `JavaProxyAttribute` is available (in `JRT.cs` or via `serialization.txt`).<br>3. In `World.java`, when `Proxy.newProxyInstance` or `Proxy.getProxyClass` is reached, keep interface methods and `JavaMethodsAttribute` / `JavaInterfacesAttribute` / `JavaModifiersAttribute` (similar to `MethodHandleProxies.asInterfaceInstance`).<br>4. If `java.lang.Class.isSealed()` is added later, enforce JDK 17 sealed-interface rejection in `ValidateInterfaces`. |

### 2. JDK 17 Conformance Programs and Recorded Outputs

| Files | What they cover | Where to connect |
| --- | --- | --- |
| `pending_parts/conformance/Serialization.java`<br>`pending_parts/conformance/expected/Serialization.txt` | 33 lines of deterministic output: stream magic/version, bad header, Modified UTF-8 (NUL, BMP, surrogate pair), `TC_LONGSTRING` (>65 KiB), all 8 primitive types (including `-0.0f` and `NaN` raw bits), `transient`/`static`, `ObjectStreamClass` field order/offsets/SUIDs (`String`, `enum`, arrays + wire SUID `4dba602676eab2a5`, `Proxy` = `-2222568056686623797`, non-serializable lookup), non-serializable superclass constructor (present & missing), `NotSerializableException`, cyclic object graphs, `String` identity preservation, primitive & 2D arrays, enums & `Class` objects, top-down hierarchy `writeObject`/`readObject`, `writeReplace`/`readResolve` singleton identity, `PutField`/`GetField` + `serialPersistentFields` (including `defaulted("nonexistent")` throwing `IllegalArgumentException`), `Externalizable` (v1 & v2 & non-public ctor), `ObjectInputValidation` ordering (priority desc, LIFO ties), `reset()`, `writeUnshared`/`readUnshared`, >1024-byte block data, SUID mismatch, inactive `defaultWriteObject`/`defaultReadObject`, and `ObjectStreamField` sorting. | Copy `.java` to `compiler_pipeline/java_csharp/conformance/`, add `case "Serialization"` to `Runner.java`, and update the conformance count in `test_java_csharp.py` line 50 once `serialization.txt` is connected. |
| `pending_parts/conformance/Annotations.java`<br>`pending_parts/conformance/expected/Annotations.txt` | 37 lines of deterministic output: `SOURCE`/`CLASS`/`RUNTIME` retention, marker/single-value/non-annotation/null queries, all 6 JLS §9.6.1 member types + arrays + defaults, `toString`/`hashCode`/`annotationType`, defensive array cloning (instance getter and `Method.getDefaultValue()`), `equals`/`hashCode` for `NaN` and `-0.0` vs `+0.0`, manual annotation implementation equality, declared vs `@Inherited` on class/interface/method, `@Repeatable` (direct container, inherited, declared, empty container fallback, subclass single override, mixed direct + container), field/method/constructor/parameter annotations, and meta-annotations. | Copy `.java` to `compiler_pipeline/java_csharp/conformance/`, add `case "Annotations"` to `Runner.java`, and update `test_java_csharp.py` once `annotations.txt` is connected. |
| `pending_parts/conformance/Proxies.java`<br>`pending_parts/conformance/expected/Proxies.txt` | 37 lines of deterministic output: validation errors (null handler/interfaces/entry, non-interface, primitive, repeated, incompatible return types), empty interface list, caching & interface-order sensitivity, `isProxyClass(null)` / `getInvocationHandler(null)` / non-proxy, first-interface wins, handler identity, all 8 primitives + `void`, default method dispatch, `args == null` for 0-arg methods, static methods not proxied, `Object` method dispatch, return-type errors (`null` for `int`, `null` for `void`, `Short` for `int`, `Integer` for `String`), checked exception intersection (`IOException`, `FileNotFoundException`, `SQLException` → `UndeclaredThrowableException`, `IllegalStateException`, `AssertionError`), covariant return types, redeclared `Object` methods, `proxy` self argument, `InvocationHandler.invokeDefault`, non-public interface package/modifiers, and proxy serialization round-trip. | Copy `.java` to `compiler_pipeline/java_csharp/conformance/`, add `case "Proxies"` to `Runner.java`, and update `test_java_csharp.py` once `proxy.txt` is connected. |

### 3. Corpus Test Inputs and Expected Outputs (from running original upstream code)

| Files | Source & pinned revision | Cases | Where to connect |
| --- | --- | --- | --- |
| `pending_parts/corpus/commons_codec/CodecOracle.java`<br>`pending_parts/corpus/commons_codec/expected.json` | Local Maven cache `org.apache.commons:commons-codec:1.17.1` (`commons-codec-1.17.1.jar`, SHA-256 `f9f6cb103f2ddc3c99a9d80ada2ae7bf0685111fd6bffccb72033d1da4e6ff23`), no download | 334 cases across 13 suites (`Hex`: 47, `Base64`: 63, `Base32`: 48, `Base16`: 27, `DigestUtils`: 30, `MurmurHash3`: 24, `CRC`: 8, `Soundex`: 15, `Metaphone`: 13, `DoubleMetaphone`: 26, `URLCodec`: 13, `PercentCodec`: 10, `QuotedPrintableCodec`: 10; 7 intentional `DecoderException` cases) | Use as the Java → Python flagship equivalence gate (binary payloads encoded as lowercase hex). |
| `pending_parts/corpus/smaz/smaz_oracle.c`<br>`pending_parts/corpus/smaz/expected.json` | Approved download of `antirez/smaz` commit `2f625846a775501fb69456567409a8b12f10ea25` (archive SHA-256 `40a37fdd1e24380f262efadbf9ecf2735fe6dd44f6f87682e7f4be9b9ea43104` verified via `benchmarks/real_codebases/fetch.py`; archive and build artifacts deleted after run) | 93 cases (`compress`: 19, `decompress`: 20, `decompress_exact_buf`: 18, `decompress_short_buf`: 18, `compress_short_buf`: 18; 0 errors) | Use as the C → Rust flagship equivalence gate alongside `benchmarks/real_codebases/native_cases/smaz_api.c`. |
| `pending_parts/corpus/python_semver/semver_oracle.py`<br>`pending_parts/corpus/python_semver/expected.json` | Approved download of `python-semver/python-semver` v3.2.0 commit `5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a` (archive SHA-256 `d9513b9a98b1ea6f227ee66f8cbfae8c5fd86523ddaff488f9cd6c54b77e73bf` verified via `fetch.py`; archive and extracted sources deleted after run) | 255 cases (`is_valid`, `parse`, `parse_str`, `parse_dict`, `parse_optional`, `compare`, `compare_rev`, `eq`, `lt`, `bump_*`, `finalize_version`, `next_version_*`, `match`, `replace_*`, `ctor_*`; 52 intentional `ValueError` cases) | Use as the Python → C++ and Python → Rust flagship equivalence gates. |

---

## Commands Run and Results

Note: `java` on `PATH` on this machine is JDK 1.8.0_251, so every Java compile and run explicitly invoked `C:\Program Files\Eclipse Adoptium\jdk-17.0.16.8-hotspot\bin\{javac,java}.exe` one JVM at a time with `-J-Xmx128m` / `-Xmx64m -XX:+UseSerialGC -XX:TieredStopAtLevel=1`.

1. **Conformance programs on JDK 17.0.16**
   - `Serialization.java` → exit 0, 33 lines written to `pending_parts/conformance/expected/Serialization.txt`.
     - Caught two real JDK 17 behaviors during authoring: `GetField.defaulted("nonexistent")` throws `IllegalArgumentException: no such field nonexistent with type null` (fixed in both `Serialization.java` and `serialization.txt`), and `ObjectStreamClass.lookup(int[].class).getSerialVersionUID()` is `5600894804908749477` (wire bytes `4dba602676eab2a5`), `String[].class` is `-5921575005990323385`, and `Proxy.class` is `-2222568056686623797` (all updated in `serialization.txt`).
   - `Annotations.java` → exit 0, 37 lines written to `pending_parts/conformance/expected/Annotations.txt`.
     - Caught four real JDK 17 behaviors: single `value` member omits `value=` in `toString()`, `getAnnotations()` lists declared before inherited, empty `@Tags({})` falls back to inherited `@Tag` in `getAnnotationsByType(Tag.class)`, and package-private `enum Level` fails module access from JDK's proxy module (changed to `public enum Level`).
   - `Proxies.java` → exit 0, 37 lines written to `pending_parts/conformance/expected/Proxies.txt`.
     - Verified `isProxyClass(null)` and `getInvocationHandler(null)` throw `NullPointerException`, `args == null` for 0-arg calls, exact-wrapper primitive unboxing, `UndeclaredThrowableException` wrapping, `invokeDefault`, and non-public interface proxy placement (`samePkg=true isPublic=false isFinal=true`).
2. **Runtime directive & `uses` signature verification (JDK 17.0.16)**
   - Python directive parser matching `Overrides.java`: `Directives OK.`
   - Throwaway JDK 17 reflection verifier (`CheckUses`, compiled/run in `%TEMP%` and deleted) over all `//@allow`, `//@native`, `//@replace`, `//@add`, and `uses` entries in all 3 runtime files:
     - First run caught 3 missing declared methods (`Method#getAnnotations()`, `Field#getAnnotations()`, `Constructor#getAnnotations()` are inherited from `AccessibleObject`). Fixed `annotations.txt` to replace `AccessibleObject#getAnnotations()`.
     - Re-run: `Checked 168 specs, missing=0` (exit 0).
3. **Commons Codec 1.17.1 oracle (JDK 17.0.16)**
   - Ran `CodecOracle.java` against `<home>\.m2\repository\commons-codec\commons-codec\1.17.1\commons-codec-1.17.1.jar`.
   - Result: `Valid JSON! count= 334 actual= 334` (exit 0, 7 intentional `DecoderException` cases).
4. **antirez/smaz oracle (GCC 12.1.0, MSYS2)**
   - Compiled with `gcc -O2 -Wall` against pinned `smaz.c` with zero warnings and ran against `expected.json`.
   - Result: `smaz OK: 93` (exit 0, 0 errors; `dict_codes_0_to_7` decodes to `" theetaofoand"`).
5. **python-semver 3.2.0 oracle (Python 3.13.14)**
   - Ran `semver_oracle.py` against pinned `src/`.
   - Result: `Wrote 255 python-semver 3.2.0 cases` (exit 0, 52 intentional `ValueError` cases).
6. **Freeze check**
   - `python <repo>\ci\freeze_check.py --root <repo>`
   - Result: `P0 freeze check passed: 8 frozen languages, no new IR engines, no new suffixed modules.` (exit 0).
7. **Temp cleanup**
   - Removed all temporary class/build/download directories created in `%TEMP%` (`umig-conf-classes`, `umig-check-uses`, `umig-codec-oracle`, `umig-oracle-dl`).

---

## Untested, Partial, or Uncertain Items

1. **C# runtime files are NOT compiled or executed yet.**
   - Roslyn `csc.exe` is present on this machine (`C:\Program Files\Microsoft Visual Studio\18\Community\MSBuild\Current\Bin\Roslyn\csc.exe`), but `serialization.txt`, `annotations.txt`, and `proxy.txt` are standalone specs not yet wired into `JRT.cs`, `Emitter.java`, `World.java`, or `lang.txt`. Expect minor C# compile fixes (namespace qualifiers, `internal`/`public` overrides, `OptionalDataException` field visibility, or missing `uses` entries for transitive JDK code) when wiring them in.
2. **`serialization.txt` known gaps (all trap loudly by name unless noted):**
   - Computed SHA-1 `serialVersionUID` is **not** implemented for ordinary classes without an explicit `serialVersionUID` (traps with `JRT.Trap(...)` rather than guessing from partial metadata). Only `String` (`-6849794470754667710L`), `Enum`/enums (`0L`), `Proxy` (`-2222568056686623797L`), `int[]` (`5600894804908749477L`), and `string[]` (`-5921575005990323385L`) have built-in SUIDs. Other array types trap by name; add JDK 17 array SUIDs or compute the real SHA-1 once full class metadata is available.
   - `ObjectInputStream.resolveProxyClass` traps until connected to `runtime/proxy.txt`.
   - `ObjectInputStream.readLine()` traps (deprecated).
   - `ObjectInputFilter` (`setObjectInputFilter`/`getObjectInputFilter`) is not implemented (note: when wiring, ensure any JDK caller hits a loud trap rather than silently ignoring a filter).
   - `TC_EXCEPTION` writing on top-level `writeObject` abort is not implemented; reading `TC_EXCEPTION` is implemented.
   - `ObjectOutputStream.WriteOrdinaryObject` and `ObjectInputStream.ReadOrdinaryObject` assume `FieldInfo.SetValue` can write `readonly` instance fields on .NET Framework 4.8 (true on CLR net48 reflection, but verify with Roslyn/net48 once wired).
   - `ObjectOutputStream.WriteClass` / `ReadClass` for primitive `Class` objects (e.g. `int.class`) and `ObjectStreamClass.lookup(Serializable.class)` have not been exercised in `Serialization.java`.
3. **`annotations.txt` known gaps:**
   - `Annotation.toString()` iterates members in declaration order, whereas JDK 17's `AnnotationInvocationHandler` iterates `HashMap` bucket order (so `Rich.toString()` and `Inner.toString()` strings differ in member order from JDK 17, though every `name=value` pair and formatting rule matches). `conformance/Annotations.java` compares raw `toString()` output, so either sort/normalize member order in the test or match JDK 17 map order if exact string parity is required.
   - `Package` annotations (`package-info.java`) and Java 8+ type-use annotations (`AnnotatedType`) are not covered.
   - Non-public annotation interfaces trap loudly (`System.Reflection.Emit` dynamic assembly cannot directly implement non-public types without `InternalsVisibleTo` / `IgnoresAccessChecksTo`).
   - `Method` / `Field` / `Constructor` `getAnnotationsByType` and `getDeclaredAnnotationsByType` rely on `AnnotatedElement` default methods being translated cleanly from JDK 17 `src.zip`.
   - `Emitter.java` change to emit `JavaAnnotationsAttribute`, `JavaAnnotationDefaultsAttribute`, and `JavaParameterAnnotationsAttribute` is specified in comments, not implemented yet.
4. **`proxy.txt` known gaps:**
   - Non-public interfaces trap loudly because `Emitter.java` emits interfaces as `public` and JDK 17 places non-public proxies in the interface's own package with package-private visibility.
   - Sealed interfaces are not checked (`java.lang.Class` in `lang.txt` does not expose `isSealed()` yet).
   - `InvocationHandler.invokeDefault` traps loudly by name.
   - `FindClrInterfaceMethod` matches `JavaMethodsAttribute` `p[3]` + parameter types; verify explicitly with overloaded `MAPPED` interface parameters (e.g. `Object` vs `CharSequence` vs `Comparable`).
   - `BuildProxyType` does not yet emit `JavaMethodsAttribute` on the generated `$ProxyN` class, so calling `proxy.getClass().getMethods()` will trap unless added during wiring.
5. **Corpus oracle notes:**
   - `smaz_decompress` in upstream `antirez/smaz` does **not** bounds-check truncated verbatim inputs (`*out = *(c+1)`), so `smaz/expected.json` intentionally excludes malformed/truncated compressed streams to avoid UB. A safe Rust target should reject truncated inputs explicitly.
   - `python_semver/expected.json` covers `Version` in `src/semver/version.py` (v3.2.0); it does not cover `cli.py` or `_deprecated.py` wrapper functions.
   - `commons_codec/expected.json` was generated from the local Maven cache `commons-codec-1.17.1.jar` (exact SHA-256 recorded above). It covers 13 core classes; phonetic/network edge cases with custom charsets or invalid padding beyond the included cases can be added later.
