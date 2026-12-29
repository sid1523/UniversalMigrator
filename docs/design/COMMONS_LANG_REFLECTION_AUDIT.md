# Apache Commons Lang 3.17.0 Reflection Gap Design Audit — Ticket 3.1

> **Status:** Read-only design audit (no runtime edits, no builds run)
> **Base commit:** `fe1ebb2` (2026-12-29) · **Roadmap ticket:** Phase 3 **3.1** (`3.1a`, `3.1b`, `3.1c`) ([two_month_roadmap.md](file:///c:/Siddarth/Universal%20Migrator/two_month_roadmap.md))
> **Target:** Push Apache Commons Lang 3.17.0 from **`4,329 / 4,369`** (99.1%) → **`4,355+ / 4,369`** (99.7%+) with zero regressions on Codec, CLI, Text, or conformance tests.

> [!WARNING]
> **Local Cache Limitation (Honest Disclosure):** Apache Commons Lang 3.17.0 source is **not** cached locally on disk. `build/upstream/` contains only `apache__commons-codec` for Java (other entries are C/JS repos). Exact per-test closure verification—matching each of the 29 reflection traps to its exact Commons Lang test name and stack frame—**requires fetching Commons Lang 3.17.0 (pinned SHA from [four-medium.json](file:///c:/Siddarth/Universal%20Migrator/benchmarks/real_codebases/four-medium.json) or tag `rel/commons-lang-3.17.0`) or running on CI**. This audit maps the three roadmap reflection sub-tickets strictly to the verified `compiler_pipeline/java_csharp/` implementation as it exists today.

---

## 1. Measured Commons Lang 3.17.0 Baseline

From [JAVA_CSHARP.md](file:///c:/Siddarth/Universal%20Migrator/docs/JAVA_CSHARP.md#L73-L73) (Windows 11, JDK 17.0.16, .NET Framework 4.8, measured 24 December 2026):

| Outcome Bucket | Count | In Scope for Ticket 3.1? |
|---|---:|---|
| Identical JVM vs C# | **`4,329`** | Baseline |
| Reflection traps | **`29`** (incl. **`6`** needing only more `--keep` options) | **Yes — 3.1a / 3.1b / 3.1c** |
| Object-stream exception traps | `2` | No (`serialization.txt` `Never`/exception handling; tracked separately) |
| Other library-class traps | `4` | No (outside reflection surface) |
| Stack trace of unthrown exception | `4` | No (known difference documented in `JAVA_CSHARP.md`) |
| JVM skipped in long run (passes solo) | `1` | No (harness/JVM scheduling) |
| **Total** | **`4,369`** | Target: **`4,355+`** (**+26** of the 29 reflection traps) |

> **Note on `serialization.txt`:** Inspected [serialization.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/serialization.txt). Its `Never` array (line 22) excludes reflection handles (`Method`, `Field`, `Constructor`, `Executable`, `AccessibleObject`) and `IsSerializable` (line 20) traps on hand-written classes lacking `[JavaModifiers]` (such as exceptions). The 2 object-stream exception traps in Lang are separate from Ticket 3.1 (`3.1a`–`3.1c`).

---

## 2. Sub-Ticket `3.1a` — Member Lookup on Runtime / JDK Classes

**Scope:** `Class#getMethod`, `Class#getDeclaredMethod`, `Class#getMethods`, `Class#getDeclaredMethods`, `Class#getField`, `Class#getDeclaredField`, `Class#getFields`, `Class#getDeclaredFields`, `Class#getConstructor`, `Class#getDeclaredConstructor`, `Class#getConstructors`, `Class#getDeclaredConstructors`, `Class#newInstance`.

### 2.1 Current Implementation & Exact Trap / Refusal Locations

| File & Lines | Current Implementation | Exact Trap / Refusal Text |
|---|---|---|
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L356-L363) (`getFields`, `getDeclaredFields`) | Checks `[JavaFields]` attribute on `type`; returns empty array only for `object`, primitives, and arrays. | `JRT.Trap("fields of " + getName() + " listed by reflection")` (line 362) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L366-L370) (`getField`) | Walks `open(n)` using `getDeclaredFields()` → superinterfaces → superclass. Throws `NoSuchFieldException` when absent, **but** traps if any visited class lacks `[JavaFields]` or has `Hidden == true`. | Inherits line 362 trap when walking JDK/runtime classes. |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L427-L427) (`getDeclaredField`) | Loops over `getDeclaredFields()`. | Inherits line 362 trap. |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L403-L413) (`getMethods`, `getDeclaredMethods`, `getMethod`, `getDeclaredMethod`, `own`) | `object` uses hardcoded `Method.ofObject` (line 1399). `string` redirects to `typeof(java.lang.String)`. All other types require `[JavaMethods]`; `getDeclaredMethods` passes `listed = true`, which **traps whenever `a.Hidden == true`**. | `JRT.Trap("methods of " + getName() + " listed by reflection")` (line 411) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L432-L445) (`getDeclaredConstructor`, `getConstructor`, `getDeclaredConstructors`, `getConstructors`, `listConstructors`) | Requires `[JavaConstructors]`; rejects `a == null \|\| a.Hidden`; rejects any constructor entry where `x[1] != 'r'` (not translated/reached). | `JRT.Trap("constructors of " + getName() + " listed by reflection")` (line 439)<br>`JRT.Trap(getName() + "#<init>(" + x.Substring(2) + ") listed by reflection; --keep translates it")` (line 442) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L447-L456) (`findConstructor`) | Looks up parameter signature in `[JavaConstructors]`, checks `Hidden` and `found[1] != 'r'`, then resolves CLR `ConstructorInfo`. | `JRT.Trap("constructor of " + getName() + " looked up by reflection")` (lines 452, 455)<br>`JRT.Trap(getName() + "#<init>(" + want + ") looked up by reflection; --keep translates it")` (line 453) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L457-L463) (`newInstance`) | Special-cases `string`, `object`, and `StringBuilder` (if `<init>()` reached). Otherwise requires `[JavaConstructors]` with `found[1] == 'r'` and non-abstract, non-hidden class. | `JRT.Trap("creating " + getName() + " by reflection")` (line 461) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1422-L1431) (`Method#target`) | Resolves CLR `MethodInfo` from `p[3]`/`p[8]`. Traps if `p[1] != "r"` (untranslated). | `JRT.Trap(getDeclaringClass().getName() + "#" + p[2] + "(" + p[5] + ") called by reflection; --keep translates it")` (line 1423)<br>`JRT.Trap(getDeclaringClass().getName() + "#" + p[2] + "(" + p[5] + ") called by reflection")` (line 1430) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L322-L335) (`Class.forName`, `forNameQuietly`) | Resolves translated classes; traps on unknown names that `absent(n)` classifies as potentially valid JDK/user classes. | `JRT.Trap("Class.forName(\"" + n + "\")")` (lines 326, 329)<br>`JRT.Trap("the class " + n + ", named by a method")` (line 333) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L376-L390) (`getInterfaces`, `getEnclosingClass`, `getModifiers`) | Require `[JavaInterfaces]` / `[JavaModifiers]` attributes (absent on hand-written/native classes unless added). | `JRT.Trap("interfaces of " + getName())` (line 378)<br>`JRT.Trap("the class around " + s)` (line 383)<br>`JRT.Trap("modifiers of " + getName())` (line 389) |
| [World.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/World.java#L324-L386) | Reachability flags `listsFields`, `listsMethods`, `findsConstructors`, `readsModifiers`, `readsInterfaces`. **Important gap:** `keepFields` (line 378), `keepMethods` (line 359), and `keepConstructor` (line 354) only auto-keep members on **user** (`unnamedModule`) classes or literal no-arg public constructors (`literals`), **not** JDK/runtime classes looked up by `getMethod` / `getField` / `getConstructor`. | Leads directly to `p[1] != "r"` / `found[1] != 'r'` `--keep` traps. |
| [Emitter.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1647-L1692), [L1807-L1814](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1807-L1814) | Only emits `[JavaFields]`, `[JavaMethods]`, `[JavaConstructors]` on **translated** classes (`classType`), never on `//@native` classes. Sets `Hidden = true` when a class has captures/asserts (`JavaFields`, lines 1658–1659), lambdas/method refs (`JavaMethods`, lines 1685–1686), or is enum/local/capturing (`JavaConstructors`, line 1808). | Triggers the `a == null \|\| a.Hidden` traps above at runtime. |

### 2.2 Scope of Work for `3.1a`
1. **Emit metadata on `//@native` runtime classes** (or add explicit reflection descriptor support in `runtime/` + `Emitter.java`): cover core JDK classes commonly queried by Commons Lang (`String`, `StringBuilder`, `StringBuffer`, `System`, `Thread`, `Throwable`, `Class`, `Runtime`, `Math`, wrappers), so `getMethod` / `getDeclaredMethod` / `getField` / `getDeclaredField` / `getConstructor` / `getDeclaredConstructor` do not fail on `a == null`.
2. **Distinguish `getMethod`/`getField`/`getConstructor` lookup from full listing when `Hidden == true`:** Currently `getDeclaredField` / `getField` / `findConstructor` reject the entire class when `Hidden == true` even for a non-synthetic, explicitly named member. Only synthetic/hidden-member ambiguity needs to trap; known declared members can return cleanly.
3. **Resolve the 6 `--keep`-only reflection traps** documented in `JAVA_CSHARP.md`: confirm exact member signatures after fetching Lang 3.17.0, and check whether general reachability (e.g., constant string literal arguments to `Class#getMethod` / `getConstructor`) or updated `--keep` test config eliminates them cleanly without repo-specific hacks.
4. **Avoid triggering `JDK_REACHABILITY_AUDIT` bloat:** Do **not** blindly expand `World.java` `keepMethods`/`keepFields` to all JDK classes (see [JDK_REACHABILITY_AUDIT.md](file:///c:/Siddarth/Universal%20Migrator/docs/design/JDK_REACHABILITY_AUDIT.md#L40-L40), where `listsFields` / `readsGenerics` already cascade heavily). Keep lookup metadata separate from forcing body translation, trapping cleanly only if an untranslated member is actually *invoked*.

---

## 3. Sub-Ticket `3.1b` — Reflection Access Checks

**Scope:** `AccessibleObject#setAccessible`, `AccessibleObject#isAccessible`, missing `canAccess(Object)` and `trySetAccessible()`, `IllegalAccessException` rules, `static final` field writes, private/package-private cross-class access, and `Constructor#newInstance` access checks.

### 3.1 Current Implementation & Exact Trap / Refusal Locations

| File & Lines | Current Implementation | Exact Trap / Refusal Text |
|---|---|---|
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1342-L1347) (`AccessibleObject`) | Stores `protected bool open`. `setAccessible(bool)` unconditionally sets `open = b` (no `InaccessibleObjectException` on JDK module boundaries). `isAccessible()` returns `open`. **Missing:** `canAccess(Object)` (Java 9+), `trySetAccessible()` (Java 9+). | Calling `canAccess` / `trySetAccessible` hits unimplemented / `isTrap` refusal or trap. |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1446-L1452) (`Method#Reachable`, `Method#invoke`) | Checks `open \|\| ((m & 1) != 0 && (c.getModifiers() & 1) != 0)`. For non-public methods, checks `from != null && from.Namespace == owner.Namespace` and for `private` (`m & 2`), `outermost(from) == outermost(owner)`. **Traps instead of throwing `IllegalAccessException`** when denied! Also ignores `protected` subclass access (`m & 4`). | `JRT.Trap(what + " a method that is not public")` (line 1448) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1549-L1550) (`Field#store`, `Field#refused`) | If non-public and `!open`, **traps** instead of throwing `IllegalAccessException`. If `final` (`mods & 16`) and (`static` (`mods & 8`) or `!open`), **does** throw `IllegalAccessException(refused(value))`. | `JRT.Trap("Field.set of a non-public field")` (line 1549)<br>Throws `IllegalAccessException` only for `final` when `static \|\| !open` (matching `Reflect.java` `TOP`/`NAME` checks). |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1555-L1557) (`Field#get`) | If non-public and `!open`, **traps** instead of throwing `IllegalAccessException`. | `JRT.Trap("Field.get of a non-public field")` (line 1555) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1546-L1547) (`Field#set`) | Strict type check without widening conversions; mismatches trap instead of throwing `IllegalArgumentException("Can not set ...")`. | `JRT.Trap("Field.set of a value of another type")` (lines 1546, 1547) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1361-L1365) (`Constructor#newInstance`) | **No access check at all** (does not check `open`, `mods`, or caller class). Also **traps** on any constructor with a primitive parameter! | `JRT.Trap("reflective constructor with primitive parameters")` (line 1363) |
| [Emitter.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1050-L1050) (caller injection) | Injects `typeof(ctx.cls)` as first arg **only** for `MethodHandles.lookup`, `Method.invoke`, and `InvocationHandler.invokeDefault`. Does **NOT** inject caller type for `Field.get`/`Field.set`/`Field.get*`/`Field.set*`, `Constructor.newInstance`, or `AccessibleObject.canAccess`. | Makes `from == null` for any future caller-aware check on `Field`, `Constructor`, or `canAccess`. |

### 3.2 Scope of Work for `3.1b`
1. **Extend `Emitter.java` line 1050 caller-type injection** to `Field.{get,set}*`, `Constructor.newInstance`, and `AccessibleObject.canAccess(Object)` (keeping zero-arg/no-caller compatibility overloads for reflective callers like `MethodHandleProxies`).
2. **Implement unified Java 17 access predicate** in `AccessibleObject` (reused by `canAccess(Object)`, `Method#Reachable`, `Field#get`/`store`, and `Constructor#newInstance`):
   - Public member in public class → allowed.
   - Same package (`Namespace`) for package-private / protected.
   - Same nest (`outermost(from) == outermost(owner)`) for `private` (preserving `Handles.java` private `Hidden.own` and package-private `Hidden.twice` behavior!).
   - Protected cross-package subclass check (`from` is subclass of `owner`, receiver check for instance members).
   - Otherwise return `false` / throw `IllegalAccessException` (exact JDK message format) instead of trapping — keeping `JRT.Trap` only when `from == null` (unknown caller) or module-boundary `InaccessibleObjectException` is actually unmodeled.
3. **Add `AccessibleObject#canAccess(Object)` and `AccessibleObject#trySetAccessible()`** (Java 9+ APIs heavily used in Commons Lang 3.17.0 `MemberUtils` / `FieldUtils` / `MethodUtils`).
4. **Support `Constructor#newInstance` with primitive parameters** (line 1363): reuse `Method#fit` unboxing/widening logic (lines 1433–1444) so reflective constructors with `int`/`boolean`/etc. do not trap.
5. **Preserve `static final` write refusal:** Keep line 1549's exact `IllegalAccessException` behavior for `static final` fields even after `setAccessible(true)`, and verify against [Reflect.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/conformance/Reflect.java#L29-L31).
6. **Optional follow-on (low risk):** Convert `Field#set` type mismatches (lines 1546–1547) from `JRT.Trap` to `IllegalArgumentException` where Java mandates it, matching `Method#fit`.

---

## 4. Sub-Ticket `3.1c` — Type-Level Annotations & Related Metadata

**Scope:** `getAnnotatedReturnType` / `AnnotatedType` family (`AnnotatedParameterizedType`, `AnnotatedWildcardType`, `AnnotatedArrayType`, `AnnotatedTypeVariable`), `Class#getRecordComponents` / `RecordComponent`, `Executable#getGenericExceptionTypes`, and constructor generic metadata (`Constructor#getTypeParameters` / `getGenericParameterTypes`).

### 4.1 Current Implementation & Exact Trap / Refusal Locations

| File & Lines | Current Implementation | Exact Trap / Refusal Text |
|---|---|---|
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1-L3), [annotations.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/annotations.txt#L1-L82) | **Not implemented.** Zero occurrences of `AnnotatedType`, `getAnnotated*`, `RecordComponent`, `getRecordComponents`, or `getGenericExceptionTypes` across `compiler_pipeline/java_csharp/runtime/*.txt`, `World.java`, or `Emitter.java`. | Treated as un-allowlisted JDK types (`World.isTrap(c) == true`) → compile refusal or `JRT.Trap("<class>#<member>: outside the translated runtime")` (`Emitter.java` lines 1511, 1576, 1596). |
| [JAVA_CSHARP.md](file:///c:/Siddarth/Universal%20Migrator/docs/JAVA_CSHARP.md#L97-L97) | Explicitly documents: *"Annotations on types (`getAnnotatedReturnType`) and record components are refused."* | — |
| [annotations.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/annotations.txt#L8-L9) (`JRT_Annotations.Raw`) | Requires `[JavaAnnotations]` attribute; absent on native/hand-written classes (e.g., `String`). | `JRT.Trap("the annotations of " + JRT.javaName(k))` (line 9) |
| [annotations.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/annotations.txt#L14-L14) (`Get`), [L39-L39](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/annotations.txt#L39-L39) (`Default`) | Traps when an annotation value references an untranslated/trapped class (`"?"`). | `JRT.Trap("the contents of the annotation " + p[1] + " in " + JRT.javaName(t))` (line 14)<br>`JRT.Trap("the default of " + JRT.javaName(t) + "." + member)` (line 39) |
| [annotations.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/annotations.txt#L33-L36) (`OfParameters`) | Traps when constructor has marker `c:(...)#|?|?` emitted for enums or local classes ([Emitter.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1749-L1749)). | `JRT.Trap("the annotations of the parameters of a constructor of " + JRT.javaName(t))` (line 34) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1343-L1346) (`AccessibleObject`) | Base class stubs trap if subclass does not override `noted()` or `isAnnotationPresent(Class)`. | `JRT.Trap("annotations by reflection")` (line 1343)<br>`JRT.Trap("annotations of a constructor or method")` (line 1346) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1352-L1352) (`Executable#typeParameters`) | Overridden only by `Method` (line 1415), **not** by `Constructor`. | `JRT.Trap("the type parameters of a constructor")` (line 1352) |
| [lang.txt](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/runtime/lang.txt#L1411-L1418) (`Method`) | Implements `getExceptionTypes()`, `getTypeParameters()`, `getGenericReturnType()`, `getGenericParameterTypes()`. **Missing:** `getGenericExceptionTypes()`, `getAnnotatedReturnType()`, `getAnnotatedParameterTypes()`, `getAnnotatedExceptionTypes()`. | Missing members hit `isTrap` / refusal. |
| [World.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/World.java#L330-L330), [L382-L386](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/World.java#L382-L386) | Line 330 regex `getTypeParameters\|getGeneric(Superclass\|Interfaces\|Type\|ReturnType\|ParameterTypes)` **omits `getGenericExceptionTypes`**. Line 383 skips `isNative(c) \|\| isTrap(c)` in `keepAnnotations`, and line 386 only walks declaration annotations (`getDeclarationAttributes()`), **not** type-use annotations (`getTypeAttributes()` / `TypeAnnotation`). | `readsGenerics` / `readsAnnotations` do not trigger on `getGenericExceptionTypes` or `getAnnotated*`; type-use annotation types aren't kept live. |
| [Emitter.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1701-L1702), [L1742-L1761](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/Emitter.java#L1742-L1761) | `listSignatures` skips constructors (line 1702: `!m.isConstructor()`). `listAnnotations` skips `RECORD_COMPONENT` metadata and `TYPE_USE` type-path annotations. | No runtime table for `AnnotatedType` or `RecordComponent` exists yet. |

### 4.2 Scope of Work for `3.1c`
1. **`Executable#getGenericExceptionTypes()` (small, low risk):**
   - Add `getGenericExceptionTypes` to `World.java` line 330 regex.
   - Expose `getGenericExceptionTypes()` in `lang.txt` (`Executable` / `Method` / `Constructor`) using existing `MethodRepository` / `ConstructorRepository#getExceptionTypes()`, falling back to `getExceptionTypes()` when no generic signature exists.
   - Emit constructor signatures in `Emitter.java` line 1702 (`listSignatures`) when `w.findsConstructors && w.readsGenerics`, and override `Constructor#typeParameters()` / `getGenericParameterTypes()` so line 1352 no longer traps.
2. **Minimal `AnnotatedType` & `getAnnotated*` support (bounded, separate sub-PR):**
   - Allow `java.lang.reflect.AnnotatedType` (and subtypes if needed) in `lang.txt` / `annotations.txt` + `World.java` reachability regex.
   - Emit `TYPE_USE` runtime annotation entries (`TypeCompound` / `TargetType`) in `Emitter.java` `listAnnotations`, or return truthful `AnnotatedType` wrappers with `getType()` + `getAnnotations()` / `getDeclaredAnnotations()` when no type-use annotations exist on the member, trapping only on unmodeled JDK-internal type-use annotations.
3. **Minimal `Class#getRecordComponents()` / `RecordComponent` (optional if Commons Lang 3.17.0 tests hit it):**
   - Only emit `RecordComponent` metadata on `Flags.RECORD` classes; return `null` on non-record classes per Javadoc (`Class#getRecordComponents()` returns `null` for non-records).
4. **Native-class empty/known annotation handling (`annotations.txt` line 9):**
   - Verify whether any Lang trap asks for annotations on `String` or `Object` vs user/translated JDK classes; do not silently return empty if JDK actually has runtime annotations on that class (keep `JRT.Trap` where metadata is genuinely unknown).

---

## 5. Effort Budget, Execution Order & Target (`4,329 → 4,355+ / 4,369`)

Recommended sequence (respecting `two_month_roadmap.md` §2: **1 ticket per failure class**, `~300 LOC` soft cap, **dual-review sign-off** required for shared runtime files `lang.txt` / `annotations.txt`):

| Order | Sub-Ticket | Primary Files | Est. Scope | Expected Lang Gain (Est.) |
|---:|---|---|---:|---|
| 0 | Confirm exact 29 traps | Fetch pinned Lang 3.17.0 / CI run | Verification only | Locks exact per-test checklist (incl. 6 `--keep` tests) |
| 1 | `3.1a` | `runtime/lang.txt`, `World.java`, `Emitter.java` | ~200–300 LOC (split if larger) | High (member lookup + 6 `--keep` items) |
| 2 | `3.1b` | `runtime/lang.txt`, `Emitter.java` | ~180–250 LOC | Medium–High (access checks, `canAccess`, `trySetAccessible`, primitive ctor) |
| 3 | `3.1c` | `runtime/lang.txt`, `runtime/annotations.txt`, `World.java`, `Emitter.java` | ~200–300 LOC (split `getGenericExceptionTypes` vs `AnnotatedType`) | Remaining reflection traps |
| **Total** | | | | **`4,329 → 4,355+ / 4,369` (≥ +26 of 29 reflection traps)** |

> *Because Commons Lang 3.17.0 is not cached locally, exact trap counts per sub-ticket (`3.1a` vs `3.1b` vs `3.1c`) must be confirmed in Step 0 before locking final PR boundaries.*

---

## 6. Risk & Regression Guards

Every sub-ticket touching `runtime/lang.txt`, `runtime/annotations.txt`, `World.java`, or `Emitter.java` must satisfy:

| Guard | What It Protects Against | Source File |
|---|---|---|
| `Reflect.java` | Array reflection (`Array.get`/`set` widening/errors), `Class.forName` descriptors, `Field.get`/`set` wrong-receiver errors, `static final` `IllegalAccessException` refusal (`TOP`/`NAME`), `Object.class.getDeclaredFields()`. | [Reflect.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/conformance/Reflect.java) |
| `AnnotationsReflect.java` | Retention policies (`SOURCE`/`CLASS`/`RUNTIME`), `@Inherited`, `@Repeatable`, defaults & equality, field/ctor/method/parameter annotations, record-component target propagation, `getAnnotation(null)` NPE. | [AnnotationsReflect.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/conformance/AnnotationsReflect.java) |
| `Generics.java` | `ParameterizedType`, `TypeVariable`, `WildcardType`, `GenericArrayType`, `ClassScope.computeEnclosingScope`, anonymous/local class generic supers & interfaces, `equals`/`hashCode` stability. | [Generics.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/conformance/Generics.java) |
| `Handles.java` | `MethodHandles.lookup().unreflect(...)`, `MethodHandleProxies.asInterfaceInstance(...)`, caller-type injection for private `Hidden.own` and package-private `Hidden.twice`, varargs gathering, `UndeclaredThrowableException`. | [Handles.java](file:///c:/Siddarth/Universal%20Migrator/compiler_pipeline/java_csharp/conformance/Handles.java) |
| Existing Commons Suites | Zero regressions on Codec (`971/973+`), CLI (`498/498`), Text (`1,220/1,224+`), and existing `4,329` passing Lang tests. | [JAVA_CSHARP.md](file:///c:/Siddarth/Universal%20Migrator/docs/JAVA_CSHARP.md) |
| No-Guessing & Determinism | Never silently substitute empty arrays/nulls for missing JDK metadata where Java would return real members/annotations; keep `JavaMethods`/`JavaFields`/`JavaConstructors`/`JavaAnnotations` emission order deterministic; check `JDK_REACHABILITY_AUDIT` so `IntervalMerger.java` does not regress in JDK LOC. | [two_month_roadmap.md](file:///c:/Siddarth/Universal%20Migrator/two_month_roadmap.md) |
| Dual-Review Rule | Both frontier reviewers sign off on any change to shared runtime files (`runtime/lang.txt`, `runtime/annotations.txt`). | [two_month_roadmap.md](file:///c:/Siddarth/Universal%20Migrator/two_month_roadmap.md) |
