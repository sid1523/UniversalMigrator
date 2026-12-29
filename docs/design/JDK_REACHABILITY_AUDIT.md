# JDK Reachability Audit (`java-csharp`) — Ticket 2.5a

> **Audit target:** `benchmarks/regression_holdout_v1/java/IntervalMerger.java` (60 source lines)
> **Instrumentation:** `UMIG_BLAME=<path>` in `World.java` + `Translator.java` (zero impact on canonical `report.json` or generated `.cs` files when unset)
> **Reproduce:**
> ```powershell
> $env:UMIG_BLAME = "C:\path\to\blame.json"
> python -c "from pathlib import Path; from compiler_pipeline import java_csharp; java_csharp.migrate([Path('benchmarks/regression_holdout_v1/java/IntervalMerger.java')], Path('out'), main='IntervalMerger', use_daemon=False)"
> ```

---

## 1. Executive Summary & Measured Counts

A 60-line program that only sorts and merges integer intervals with `ArrayList`, `Arrays.asList`, `Comparator`, `Math.max`, and `System.out.println` pulls in **511 JDK files / 783 runtime types / 5,593 runtime methods / 67,790 JDK LOC** (plus `Program.cs` = 15 LOC → `runtime_lines = 67,805`).

| Metric | Value |
|---|---:|
| `IntervalMerger.java` source LOC | `60` |
| Emitted user types / methods / LOC | `2` / `5` / `74` |
| Emitted JDK files (`jdk/**/*.cs`) | `511` |
| Emitted distinct JDK packages | `60` |
| Emitted runtime types / methods | `783` / `5,593` |
| Emitted JDK LOC (`jdk/**/*.cs`) | `67,790` |
| Emitted total runtime LOC (`report.json` `runtime_lines`, incl. `Program.cs`) | `67,805` |
| Runtime-to-user LOC ratio | **`916×`** |

### First-Discovery Edge Kinds (`UMIG_BLAME` `edge_kind_counts`)

| Edge Kind | Count | Notes |
|---|---:|---|
| `method` | `3,392` | Direct calls / member references |
| `field` | `2,210` | Field reads/writes |
| `override` | `1,836` | Virtual dispatch (`callVirtual` / `reachImpl` / `interfaceRoot` / `Object` methods) |
| `static-init` | `1,150` | Static initializers triggered by static method/field/constructor use |
| `type` | `703` | Type references (`useType` / `instantiate`) |
| `serial` | `444` | Forced by `T:serializes` once `ObjectInputStream` becomes live |
| `native-section` | `390` | `uses` edges on `//@native` / `//@replace` headers |
| `super` | `160` | Superclass edges |
| `interface` | `40` | Implemented interface edges |
| `keep` | `17` | Entry points (`main`, `String`, override roots) |
| `reflect` | `3` | `listsFields`, `readsGenerics`, `serializes` (all triggered by **JDK code**, not user code!) |
| `enclosing` | `1` | Enclosing class edge |
| `generics` | `1` | `java.lang.Class#getTypeParameters()` from `T:readsGenerics` |

### Subtree Attribution (Reachable `C:` Class Nodes by Top Branch)

- `S:native umig.Program -> C:java.lang.System`: **1,650** reachable nodes
- `M:IntervalMerger#main(String[]) -> M:IntervalMerger#merge(List)`: **248** reachable nodes
- `S:native umig.Program -> S:native umig.Exceptions`: **67** reachable nodes
- `M:IntervalMerger#main(String[]) -> M:java.util.Arrays#asList(Object[])`: **10** reachable nodes

> **Key finding:** `IntervalMerger.java` uses **zero** reflection, **zero** serialization, **zero** formatting (`printf`/`format`), **zero** regex, **zero** `BigInteger`/`BigDecimal`, **zero** `java.time`, **zero** `Calendar`/`Locale`, **zero** `float`/`double`, and **zero** `System.in`. Yet **> 80%** of the emitted JDK enters through coarse class-level `//@native ... uses ...` headers in `lang.txt` and cascading reflection/serialization triggers inside JDK classes.

---

## 2. Top 15 Pulled JDK Packages (by Emitted LOC)

| # | Package | Files | Types | Methods | LOC | Share |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `java.util` | 71 | 189 | 1,544 | `18,082` | 26.7% |
| 2 | `java.lang` | 82 | 91 | 709 | `7,295` | 10.8% |
| 3 | `java.util.regex` | 9 | 63 | 304 | `5,266` | 7.8% |
| 4 | `java.math` | 5 | 8 | 241 | `4,368` | 6.4% |
| 5 | `java.time` | 19 | 19 | 417 | `4,172` | 6.2% |
| 6 | `java.io` | 50 | 54 | 246 | `3,532` | 5.2% |
| 7 | `java.time.chrono` | 26 | 26 | 363 | `3,353` | 4.9% |
| 8 | `java.util.concurrent` | 5 | 26 | 208 | `3,063` | 4.5% |
| 9 | `sun.util.calendar` | 12 | 19 | 246 | `2,818` | 4.2% |
| 10 | `jdk.internal.math` | 5 | 15 | 94 | `2,485` | 3.7% |
| 11 | `java.time.format` | 8 | 24 | 127 | `1,698` | 2.5% |
| 12 | `sun.util.locale` | 11 | 16 | 125 | `1,653` | 2.4% |
| 13 | `java.text` | 8 | 11 | 100 | `1,200` | 1.8% |
| 14 | `java.time.temporal` | 15 | 28 | 131 | `1,097` | 1.6% |
| 15 | `java.time.zone` | 7 | 8 | 79 | `959` | 1.4% |

*(Top 15 packages account for `59,041` / `67,790` LOC = **87.1%** of all JDK output.)*

### Aggregated Bloat Cluster Totals (Non-Overlapping Package Prefixes)

| Cluster | Files | Methods | LOC | Share | Needed by `IntervalMerger`? |
|---|---:|---:|---:|---:|---|
| `java.time.*` (`time`, `chrono`, `format`, `temporal`, `zone`) | 75 | 1,117 | `11,279` | 16.6% | No |
| `java.util.regex` | 9 | 304 | `5,266` | 7.8% | No |
| `java.math` | 5 | 241 | `4,368` | 6.4% | No |
| `java.util.concurrent*` | 12 | 261 | `3,248` | 4.8% | No |
| `sun.util.calendar` | 12 | 246 | `2,818` | 4.2% | No |
| `jdk.internal.math` | 5 | 94 | `2,485` | 3.7% | No |
| `sun.reflect.generics.*` | 41 | 218 | `1,765` | 2.6% | No |
| `sun.util.locale*` | 16 | 135 | `1,722` | 2.5% | No |
| `java.net` + `sun.net.*` | 14 | 90 | `1,435` | 2.1% | No |
| `java.text` | 9 | 100 | `1,212` | 1.8% | No |
| `java.util.stream` + `java.util.function` | 24 | 91 | `899` | 1.3% | Only `ToIntFunction` |
| `java.lang.reflect` | 17 | 20 | `381` | 0.6% | No |
| `java.nio.file` | 13 | 23 | `353` | 0.5% | No |

---

## 3. Top 15 Largest Emitted JDK Files

| # | File | LOC | Methods | Primary Bloat Cluster |
|---:|---|---:|---:|---|
| 1 | `jdk/java/util/regex/Pattern.cs` | `4,193` | 221 | `PrintStream` → `Formatter` |
| 2 | `jdk/java/util/concurrent/ConcurrentHashMap.cs` | `2,216` | 121 | `PrintStream` → `Formatter` → `Calendar` / `Locale` |
| 3 | `jdk/java/util/Formatter.cs` | `2,034` | 97 | `PrintStream` header `uses` |
| 4 | `jdk/java/lang/Character.cs` | `1,716` | 70 | `PrintStream` → `Formatter$FormatSpecifier` |
| 5 | `jdk/java/math/BigInteger.cs` | `1,635` | 86 | `PrintStream` → `Formatter` → `printInteger` |
| 6 | `jdk/java/lang/CharacterData00.cs` | `1,578` | 19 | `PrintStream` → `Formatter` → `Character.isUpperCase` |
| 7 | `jdk/java/math/BigDecimal.cs` | `1,501` | 91 | `PrintStream` → `Formatter` → `printFloat` |
| 8 | `jdk/java/util/HashMap.cs` | `1,407` | 96 | `PrintStream` → `Formatter` → `Locale.<clinit>` |
| 9 | `jdk/jdk/internal/math/FloatingDecimal.cs` | `1,366` | 47 | `PrintStream` header `uses` `Double.toString(double)` |
| 10 | `jdk/java/util/GregorianCalendar.cs` | `1,210` | 39 | `PrintStream` → `Formatter` → `Calendar.createCalendar` |
| 11 | `jdk/java/math/MutableBigInteger.cs` | `1,140` | 57 | `PrintStream` → `Formatter` → `BigInteger.toString(int)` |
| 12 | `jdk/java/util/Collections.cs` | `1,139` | 193 | `PrintStream` → `StandardCharsets` → `Charset` |
| 13 | `jdk/java/util/ImmutableCollections.cs` | `1,070` | 125 | `System` → `InputStream.read` → `Objects.checkFromIndexSize` → `Preconditions` → `List.of` |
| 14 | `jdk/java/util/JapaneseImperialCalendar.cs` | `988` | 28 | `PrintStream` → `Formatter` → `Calendar.createCalendar` |
| 15 | `jdk/java/time/format/DateTimeFormatterBuilder.cs` | `905` | 75 | `PrintStream` → `Formatter` → `Instant.toString` → `DateTimeFormatter.<clinit>` |

*(Ranks 16–20 for reference: `TreeMap.cs` 810, `Arrays.cs` 802, `FDBigInteger.cs` 766, `ArrayList.cs` 749, `Calendar.cs` 718.)*

---

## 4. Exact Shortest Blame Chains (from `UMIG_BLAME`)

### Cluster A — `PrintStream` Header Pulls Entire `Formatter` + `regex` + `math` + `time` + `Calendar` + `Locale` + `Character` Graph
`compiler_pipeline/java_csharp/runtime/lang.txt:201` declares a single class-level `//@native java.io.PrintStream uses ...` header containing `java.util.Formatter`, `java.util.Locale`, `java.nio.charset.StandardCharsets`, `java.lang.Double#toString(double)`, and `java.lang.Float#toString(float)`. Because `World.useClass()` calls `sections(nativeText(c))` unconditionally, merely referencing `System.out.println` pulls **all** of them:

```text
C:java.util.regex.Pattern <-[method]
  M:java.util.Formatter#parse(java.lang.String) <-[method]
  M:java.util.Formatter#format(java.util.Locale,java.lang.String,java.lang.Object[]) <-[native-section]
  S:native java.io.PrintStream <-[native-section]
  C:java.io.PrintStream <-[native-section]
  S:native java.lang.System <-[native-section]
  C:java.lang.System <-[native-section]
  S:native umig.Program <-[native-section]
  R:main:IntervalMerger
```

And from the exact same `M:java.util.Formatter#format(...)` edge:
- **`java.math.BigInteger` / `MutableBigInteger` / `BigDecimal`** via `Formatter$FormatSpecifier#printInteger` and `printFloat`
- **`java.util.Calendar` / `GregorianCalendar` / `JapaneseImperialCalendar` / `sun.util.calendar`** via `Formatter$FormatSpecifier#printDateTime` → `Calendar#getInstance(Locale)` → `Calendar#createCalendar`
- **`java.time.Instant` / `DateTimeFormatter` / `DateTimeFormatterBuilder`** via `Formatter$FormatSpecifier#print(TemporalAccessor, ...)` → `Instant#toString()` → `DateTimeFormatter#<clinit>`
- **`java.text.DecimalFormat`** via `Formatter$FormatSpecifier#localizedMagnitude`
- **`java.lang.Character` / `CharacterData00`** via `Formatter$FormatSpecifier#<init>(char)` → `Character#isUpperCase`
- **`java.util.HashMap` / `java.util.Locale` / `sun.util.locale*`** via `Formatter#<init>(Appendable)` → `Locale#<clinit>` → `Locale#createConstant` → `Locale#CONSTANT_LOCALES`

### Cluster B — Global Serialization (`T:serializes`) & `listsFields` Reflection Triggered by a Dead `TreeMap` Parameter
`TreeMap.buildFromSorted(int, Iterator, ObjectInputStream, Object)` mentions `ObjectInputStream` in a parameter type (called from `TreeMap.addAllForTreeSet` passing `null`, never deserializing). `World.useClass()` sees `STREAMS.contains("java.io.ObjectInputStream")` and globally sets `serializes = readsModifiers = readsInterfaces = true` — emitting **317 direct `T:serializes` targets / 444 `serial` edges**, and activating `S:native java.io.ObjectInputStream` → `java.io.Externalizable#readExternal`:

```text
T:listsFields <-[reflect]
  M:java.util.concurrent.CopyOnWriteArrayList#resetLock() <-[method]
  M:java.util.concurrent.CopyOnWriteArrayList#readObject(java.io.ObjectInputStream) <-[serial]
  C:java.util.concurrent.CopyOnWriteArrayList <-[method]
  M:java.time.zone.ZoneRulesProvider#registerProvider(java.time.zone.ZoneRulesProvider) <-[native-section]
  S:replace java.time.zone.ZoneRulesProvider#<clinit> <-[native-section]
  C:java.time.zone.ZoneRulesProvider#<clinit> <-[static-init]
  M:java.time.ZoneRegion#ofId(java.lang.String,boolean) <-[method]
  M:java.time.ZoneId#of(java.lang.String,boolean) <-[method]
  M:java.time.ZoneRegion#readExternal(java.io.DataInput) <-[method]
  M:java.time.Ser#readInternal(byte,java.io.ObjectInput) <-[method]
  M:java.time.Ser#readExternal(java.io.ObjectInput) <-[override]
  M:java.io.Externalizable#readExternal(java.io.ObjectInput) <-[native-section]
  S:native java.io.ObjectInputStream <-[native-section]
  C:java.io.ObjectInputStream <-[type]
  M:java.util.TreeMap#buildFromSorted(int,java.util.Iterator,java.io.ObjectInputStream,java.lang.Object) <-[method]
  M:java.util.TreeMap#addAllForTreeSet(java.util.SortedSet,java.lang.Object) <-[method]
  M:java.util.TreeSet#addAll(java.util.Collection) <-[override]
  M:java.util.Collection#addAll(java.util.Collection) <-[override]
  M:java.time.format.DateTimeTextProvider$LocaleStore#<init>(java.util.Map) <-[method]
```

And the exact same `ObjectInputStream` → `Externalizable#readExternal` chain also drags in `java.time.chrono.HijrahChronology#<clinit>`, which pulls **`java.util.stream.Stream`** (`registerCustomChrono()`) and **`java.nio.file.Path`**!

### Cluster C — Global Generic Reflection (`T:readsGenerics`) & Metadata Attributes on Every User Class
Because `IntervalMerger.cs` gets `[JavaModifiers(1)]`, `[JavaInterfaces()]`, `[JavaSignatures("")]`, and `[JavaFields(false)]` despite using zero reflection:

```text
T:readsGenerics <-[reflect]
  M:java.util.concurrent.ConcurrentHashMap#comparableClassFor(java.lang.Object) <-[method]
  M:java.util.concurrent.ConcurrentHashMap$TreeBin#putTreeVal(int,java.lang.Object,java.lang.Object) <-[method]
  M:java.util.concurrent.ConcurrentHashMap#putVal(java.lang.Object,java.lang.Object,boolean) <-[method]
  M:java.util.concurrent.ConcurrentHashMap#put(java.lang.Object,java.lang.Object) <-[override]
  M:java.util.Map#put(java.lang.Object,java.lang.Object) <-[method]
  M:java.util.Locale#createConstant(byte) <-[method]
  C:java.util.Locale#<clinit> <-[static-init]
  M:java.util.Formatter#<init>(java.lang.Appendable) <-[method]
  S:native java.io.PrintStream <-[native-section]
  ...
```

`readsGenerics` drags in all `41` files (`1,765` LOC) of `sun.reflect.generics.*` and flips on `readsInterfaces = readsModifiers = true` globally.

### Cluster D — `PrintStream` Header Pulls `StandardCharsets` → `Charset` → `TreeMap` + `Collections` & `FloatingDecimal`

```text
C:java.util.TreeMap <-[native-section]
  S:native java.nio.charset.Charset <-[native-section]
  C:java.nio.charset.Charset <-[native-section]
  S:native java.nio.charset.StandardCharsets <-[native-section]
  C:java.nio.charset.StandardCharsets <-[native-section]
  S:native java.io.PrintStream <-[native-section]
```

And `FloatingDecimal.cs` (`1,366` LOC) + `FDBigInteger.cs` (`766` LOC):

```text
C:jdk.internal.math.FDBigInteger <-[static-init]
  M:jdk.internal.math.FloatingDecimal$BinaryToASCIIBuffer#dtoa(int,long,int,boolean) <-[method]
  M:jdk.internal.math.FloatingDecimal#getBinaryToASCIIConverter(float) <-[method]
  M:jdk.internal.math.FloatingDecimal#toJavaFormatString(float) <-[method]
  M:java.lang.Float#toString(float) <-[native-section]
  S:native java.io.PrintStream <-[native-section]
```

### Cluster E — `Class` Header Pulls `ClassLoader` → `java.net.URL` + `sun.net.www.protocol.*`

```text
C:java.net.URL <-[native-section]
  S:native java.lang.ClassLoader <-[native-section]
  C:java.lang.ClassLoader <-[native-section]
  S:native java.lang.Class <-[native-section]
  C:java.lang.Class <-[keep]
  M:java.util.ArrayList#<init>(java.util.Collection) <-[method]
  M:IntervalMerger#merge(java.util.List) <-[method]
  M:IntervalMerger#main(java.lang.String[]) <-[keep]
  R:main:IntervalMerger
```

This pulls `1,435` LOC of URL/protocol handlers even though `IntervalMerger` never calls `Class.getResource` or `Class.getClassLoader`.

### Cluster F — `System` Header Pulls `InputStream.read(byte[],int,int)` → `ImmutableCollections`

```text
C:java.util.ImmutableCollections <-[static-init]
  M:java.util.List#of(java.lang.Object[]) <-[method]
  M:jdk.internal.util.Preconditions#outOfBounds(...) <-[method]
  M:jdk.internal.util.Preconditions#outOfBoundsCheckFromIndexSize(...) <-[method]
  M:jdk.internal.util.Preconditions#checkFromIndexSize(...) <-[method]
  M:java.util.Objects#checkFromIndexSize(int,int,int) <-[method]
  M:java.io.InputStream#read(byte[],int,int) <-[native-section]
  S:native java.lang.System <-[native-section]
```

---

## 5. Ranked Pruning Plan for Ticket 2.5b (Target: ≥ 50–70% JDK LOC Reduction, 0 Regressions)

| Priority | Change | Target Files | Estimated JDK LOC Saved | Risk / Guard |
|---:|---|---|---:|---|
| **P1** | **Per-method `uses` for `java.io.PrintStream`** — move `Formatter`, `Locale`, `StandardCharsets`, `Double.toString(double)`, and `Float.toString(float)` out of the class-level `//@native java.io.PrintStream uses ...` header into per-method `//@replace` / conditional `/*if ...*/` guards (only activate when `printf`/`format`, charset constructors, or `print(double)`/`print(float)` are actually called). | `runtime/lang.txt`, `World.java`, `Overrides.java` | **`~42,000–48,000` LOC** (`Formatter`, `regex`, `math`, `time.*`, `Calendar`, `Locale`, `ConcurrentHashMap`, `HashMap`, `Character`/`CharacterData00`, `FloatingDecimal`/`FDBigInteger`, `text`, `TreeMap`, `Collections`, plus cascades!) | **Low** — exact per-method reachability; `printf`/`format`/`double`/`float` programs still pull them normally. |
| **P2** | **Trigger `serializes` only on real object-stream entry points** — trigger `STREAMS` in `World.java` only when a stream class is instantiated (`instantiate`) or a stream read/write method is actually called (not merely because a method like `TreeMap#buildFromSorted` declares an `ObjectInputStream` parameter). Also gate `Externalizable#readExternal` behind real `readObject` calls. | `World.java`, `runtime/serialization.txt` | **`~15,000+` LOC** (overlaps P1; independently kills `T:serializes`, `HijrahChronology`, `ZoneRulesProvider`, `CopyOnWriteArrayList`, `T:listsFields`, `java.nio.file`, `java.util.stream` for non-serializing programs!) | **Low** — verify all serialization conformance tests (`Serial*.java`) remain green. |
| **P3** | **Per-method `uses` for `java.lang.Class` and `java.lang.ClassLoader`** — move `ClassLoader` (and `java.net.URL` / `sun.net.www.protocol.*`) out of `//@native java.lang.Class uses ...` into `getClassLoader()` / `getResource*()` / `forName` sites only. | `runtime/lang.txt`, `World.java` | **`~1,800–2,200` LOC** (`java.net`, `sun.net.*`, `java.lang.reflect` metadata) | **Low** — reflection conformance tests (`Reflect.java`, `Classes.java`) still call those methods directly. |
| **P4** | **Lazy `System.in` / `InputStream#read` in `java.lang.System`** — only activate `InputStream#read(byte[],int,int)` when `System.in` is actually referenced (and check `Objects.checkFromIndexSize` / `Preconditions` pulling `List.of` → `ImmutableCollections.cs`). | `runtime/lang.txt`, `World.java` | **`~1,200–1,600` LOC** (`ImmutableCollections.cs` = 1,070 LOC + `Preconditions`) | **Low** — any program reading `System.in` keeps `ConsoleIn` intact. |
| **P5** | **Scope `ConcurrentHashMap#comparableClassFor` reflection trigger** — avoid globally flipping `readsGenerics = readsInterfaces = readsModifiers = true` for all user classes when only `ConcurrentHashMap` asks for `getGenericInterfaces()`. | `World.java` | **`~1,765` LOC** (`sun.reflect.generics.*`, 41 files) + removes spurious `[JavaModifiers]`/`[JavaInterfaces]`/`[JavaSignatures]` attributes | **Medium** — must preserve `GenericsReflect.java` / Commons Lang reflection tests. |
| **P6** | **Prune dead virtual overrides & `<clinit>` for uninstantiated/abstract-only subclasses** — tighten `callVirtual` / `reachImpl` so interface methods like `Collection#addAll` don't pull unreachable `TreeSet`/`TreeMap` paths when only `ArrayList` is instantiated. | `World.java` | **`~2,000–5,000` LOC** (varies by program) | **Medium** — must keep full `test_java_csharp.py` conformance suite green. |

**Combined expected result for `IntervalMerger.java`:**
Implementing **P1 + P2 + P3 + P4** alone is projected to drop `IntervalMerger.java` from **`67,790` JDK LOC (`511` files)** to roughly **`~8,000–15,000` JDK LOC (`~78–88%` reduction)** — well past Ticket 2.5b's **≥ 50–70%** target with zero semantic regressions.
