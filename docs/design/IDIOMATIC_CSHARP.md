# Idiomatic C# Rewrites — Design Specification

Design note for post-translation rewrites on `umig java-csharp` output. Grounded in the current emitter (`compiler_pipeline/java_csharp/Emitter.java`), `docs/JAVA_CSHARP.md`, `docs/ROADMAP.md`, and the runtime-tested tables in `handoff/mappings/java_to_csharp.json` (OpenJDK `17.0.16` vs Roslyn `5.0.0` / .NET Framework `4.8.1`).

## Guiding Rules

1. **Preserve observable behavior first.** A rewrite applies only when its preconditions hold; otherwise leave the translated Java form untouched.
2. **Never invent certainty.** Each rewrite carries the highest verification level it can honestly earn (matching `docs/ROADMAP.md`):
   - **`proved`**: Semantics follow by sound static/SMT proof (or exact algebraic/compiler identity) for all inputs, including exceptions, nulls, overflow, and aliasing.
   - **`bounded`**: Semantics are checked over a finite/bounded domain, or proven under explicit static bounds/preconditions enforced by a verifier (for example, `x != int.MinValue` or fixed-length arrays).
   - **`tested-only`**: Static conditions are necessary but not fully decidable in general (or rely on runtime behavior such as library methods/reflection/finalizers), so confidence rests on differential comparison across test runs (`--compare` / `--tests`).
   - **`unverified`**: Rewrite changes API shape, uses an unverified heuristic, or relies on assumptions the engine cannot check.
3. **Separate ABI-preserving from ABI-changing rewrites.** Rewrites inside method bodies (e.g., `foreach`, `using`, `switch` expressions) keep method signatures intact. Rewrites that change public names or member kinds (getters → properties, `equals` → `Equals`, `static class`, `List<T>` in public signatures) change the C# API and reflection surface and must be opt-in (e.g., a future `--idiomatic` / `--api-style` flag) or restricted to non-public/non-reflected symbols.
4. **Distinguish compiler syntax from .NET Framework 4.8 BCL APIs.** `docs/JAVA_CSHARP.md` notes generated code targets `.NET Framework 4.8` using Roslyn `csc`. Modern C# syntax lowered by Roslyn (pattern matching `is T t`, `using var`, `switch` expressions, `??`) works on `.NET Framework 4.8`, whereas newer BCL APIs (`Dictionary.GetValueOrDefault`, `string.Contains(char)`, `Math.Clamp`, `HashSet.TryGetValue` note: check exact target framework version) do not exist in `4.8` unless polyfilled.
5. **Know current emitter traits (`Emitter.java`).** Today the emitter erases generics (`w.er(t)`), prefixes private non-static fields with `_`, maps `java.lang.String` → `string`, `java.lang.Object` → `object`, `byte` → `sbyte`, `java.lang.System` → `JavaSystem`, emits explicit `Integer.valueOf(...)` / `.intValue()`, and translates JDK collections from `src.zip`. Rewrites below match that output style.

## Summary Matrix

> **Implementation status (`compiler_pipeline/java_csharp/idiomatic.py`):** **7** ABI-preserving `proved` rewrites are enabled by `--idiomatic` (`#6` `indexed_array_foreach`, `#8` `pattern_match_is_cast`, `#10` `constant_switch_expression`, `#11` `redundant_boxing_unboxing` for exact `Integer`/`Long`/`Double`/`Float`/`Character`/`Short`/`Byte`/`Boolean` literals, `#13` `null_coalescing_ternary`, `#14` `redundant_double_cast`, `#15` `redundant_boolean_return` incl. brace-less & fall-through). **4** additional `bounded` rewrites are opt-in via `--idiomatic-bounded` (`#20` `ordinal_string_calls`, `#21` `nonempty_string_replace`, `#22` `nonnull_string_join`, `#23` `nonneg_zero_pad_format`, restricted to safe literals). The remaining 13 entries remain design specifications.

| # | Rewrite | ABI change? | Max earnable level |
| --- | --- | --- | --- |
| 1 | `getX()` / `isX()` → read-only property | Yes (unless internal/non-reflected) | `bounded` (or `unverified` if ABI changes) |
| 2 | `getX()` + `setX(v)` → read/write property | Yes | `bounded` |
| 3 | `final` field → `readonly` field | No (if private) / Yes (metadata) | `proved` |
| 4 | `equals`/`hashCode`/`toString` → `Equals`/`GetHashCode`/`ToString` | Yes | `tested-only` |
| 5 | Utility class → `static class` | Yes | `proved` (for closed assemblies) / `bounded` |
| 6 | Indexed array `for` loop → `foreach` | No | `proved` |
| 7 | `Iterator` loop → `foreach` | No | `bounded` (depends on target `IEnumerator`) |
| 8 | `if (x is T) { T t = (T)x; ... }` → `if (x is T t)` | No | `proved` |
| 9 | `try { ... } finally { r.close(); }` → `using` | No | `bounded` |
| 10 | Constant-returning `switch` / `if-else` → `switch` expression | No | `proved` |
| 11 | Redundant `Integer.valueOf(x).intValue()` elimination | No | `proved` |
| 12 | Local `StringBuilder` chain → interpolation / `+` | No | `bounded` |
| 13 | `x == null ? def : x` → `x ?? def` | No | `proved` |
| 14 | Redundant erased-type cast `(T)expr` → `expr` | No | `proved` |
| 15 | `if (cond) return true; else return false;` → `return cond;` | No | `proved` |
| 16 | Translated `ArrayList` → `List<T>` | Only if escaping signature | `bounded` |
| 17 | Translated `HashMap` → `Dictionary<K, V>` | Only if escaping signature | `bounded` |
| 18 | Translated `HashSet` → `HashSet<T>` | Only if escaping signature | `bounded` |
| 19 | `Collections.sort(xs)` → `xs.Sort()` | No | `tested-only` |
| 20 | `s.indexOf(sub)` / `startsWith` / `endsWith` → `Ordinal` native calls | No | `bounded` |
| 21 | `s.replace(old, rep)` → `s.Replace(old, rep)` | No | `bounded` |
| 22 | `String.join(sep, xs)` → `string.Join(sep, xs)` | No | `bounded` |
| 23 | `String.format(Locale.ROOT, "%0Nd", x)` → `x.ToString("DN", InvariantCulture)` | No | `bounded` |
| 24 | `Math.abs(int)` / `Math.ceil(double)` → `System.Math` | No | `bounded` (with guards; see `.NET Fx 4.8.1` note) |

---

## A. Members, Encapsulation & Types

### 1. Getter Method → Read-Only Property

**Before:**
```csharp
private int _count;
public int getCount() {
    return this._count;
}
// caller: int n = obj.getCount();
```

**After:**
```csharp
private int _count;
public int Count => this._count;
// caller: int n = obj.Count;
```

- **Exact conditions needed:**
  1. Zero-parameter non-generic instance (or static) method matching `get<Upper>...` or boolean `is<Upper>...`, returning non-`void`.
  2. Not overriding an interface/base method unless every declaration and override in the hierarchy converts together (and none comes from an external/untranslated type or JDK type).
  3. No reflection lookup of the method name (e.g., `Class.getMethod("getCount")`), no serialization contract (`Serializable` / `ObjectStreamClass`), and no method reference/delegate site expecting a method group that cannot bind cleanly (Wait: properties cannot be used as method groups `obj::getCount` → must rewrite lambda/delegate sites as `() => obj.Count`).
  4. Body has no observable side effects (just reads a field or computes a pure expression), and no field/nested-type/method name collision with `<Upper>...` in the class or subclasses (note `Emitter.java` avoids collisions with trailing `_`).
  5. No overload with the same stem or conflicting `set<Upper>` signature.
  6. Closed-world callers (or explicit opt-in for public API change).
- **Counterexample where it would be wrong:**
  - `obj.getClass()` or a JavaBean method discovered by `Class.getDeclaredMethod("getFoo")` fails because C# emits `get_Foo()` in metadata, not `getFoo()`.
  - A `getNext()` that increments a counter or performs I/O breaks C# property expectations (and debuggers may auto-evaluate properties!).
  - `interface A { int getX(); }` where a lambda or subclass implements `getX()` differently, or a class already has a field named `X`.
- **How a program could check the conditions:**
  - Resolve the full inheritance hierarchy and `World.live` method-override graph from javac symbols.
  - Scan all `MemberReferenceTree` sites, `Class.forName`/reflection calls, and `Serializable` classes; disable if any reflection method-name API is reachable on the declaring type (or mark `unverified` if unknown).
  - Run a purity check on the method body (single `return this._field;` or pure field reads with no writes/calls/throws except null deref).
  - Check member-name uniqueness across declaring type, supertypes, and subtypes.
- **Max level it could earn:** **`bounded`** (for closed-world, reflection-free programs with pure field-return bodies; **`unverified`** if public library API or reflection exists).

### 2. Getter + Setter Pair → Read/Write Property

**Before:**
```csharp
private string _name;
public string getName() { return this._name; }
public void setName(string name) { this._name = name; }
```

**After:**
```csharp
private string _name;
public string Name {
    get => this._name;
    set => this._name = value;
}
```

- **Exact conditions needed:**
  1. All conditions from Rewrite 1 for `getName()`.
  2. Matching single-parameter `setName(T)` with `void` return type and exact same parameter type `T` as getter return type (Java setters that return `this` for fluent chaining do **not** match C# property assignment semantics if callers use the return value in expressions other than simple statements — wait, C# `x.Name = v` evaluates to `v`, NOT `this`!).
  3. Same visibility (or C# supports restricted setter visibility like `private set`, provided no caller crosses the boundary), same `static`/`virtual`/`override` status.
  4. Setter body has no incompatible side effects and does not declare checked exceptions callers distinguish via method-specific stack frames.
  5. Parameter rename inside setter body handles any shadowing of `value` (rename local/parameter colliding with contextual keyword `value`).
- **Counterexample where it would be wrong:**
  - Fluent setter `public Builder setName(String s) { this.name = s; return this; }` called as `b.setName("a").build()` — converting to `b.Name = "a"` breaks chaining and evaluates to `"a"`, not `b`.
  - Setter taking `Object` or a supertype while getter returns a subtype (`getVal(): String`, `setVal(CharSequence)`).
  - Caller passes `obj::setName` as a `Consumer<String>`.
- **How a program could check the conditions:**
  - Match `(getX, setX)` pairs in the javac symbol table verifying `setX.returnType == VOID`, `setX.params.size() == 1`, `types.isSameType(getX.ret, setX.params[0])`, matching `static`/override flags, and absence of `value` identifier conflicts in `setX` body (or alpha-rename).
- **Max level it could earn:** **`bounded`** (closed-world, exact type/void match, no reflection).

### 3. `final` Field → `readonly` Field

**Before:**
```csharp
private int _id; // translated from Java `private final int id;`
public Item(int id) {
    this._id = id;
}
```

**After:**
```csharp
private readonly int _id;
public Item(int id) {
    this._id = id;
}
```

- **Exact conditions needed:**
  1. Field has `Flags.FINAL` in javac.
  2. Every write to the field occurs strictly in its initializer or a constructor of the declaring class (for `static final`, in static initializer / declaration).
  3. **No** reflective `Field.set(...)` / `setInt(...)` / `Unsafe` write targets this field (recall `compiler_pipeline/java_csharp/conformance/Reflect.java` tests `setTop` / `setName` on `static final` fields!).
  4. For `static final` compile-time constants (`int`, `long`, `string`, etc.), `const` requires exact constant-expression evaluation and no runtime identity/reflection mutation expectations (`readonly` is safer than `const`).
  5. Note: if a `final` field is read before initialization inside a constructor helper / virtual hook (e.g., `Objects_.java` `Base()` calling overridden `hook()`), `readonly` still permits the field's default zero/null value before assignment, matching Java!
- **Counterexample where it would be wrong:**
  - Java code using `Field f = Limits.class.getDeclaredField("NAME"); f.setAccessible(true); f.set(null, "z");` (tested in `Reflect.java` line 28) — `const` bakes the value at call sites, and `readonly` in newer .NET / strict reflection checks can refuse mutation.
  - Deserialization (`ObjectInputStream.defaultReadObject`) writing into `final` fields after constructor exit.
- **How a program could check the conditions:**
  - Check javac `Flags.FINAL`, confirm zero assignments outside constructors/`<clinit>` in lowered AST, and verify no reachable `Field.set*` or object-stream deserialization targets the declaring class.
- **Max level it could earn:** **`proved`** (when reflection `Field.set*` and deserialization are statically absent from the program).

### 4. `equals`/`hashCode`/`toString` → `Equals`/`GetHashCode`/`ToString` Overrides

**Before:**
```csharp
public bool equals(object o) { ... }
public int hashCode() { ... }
public string toString() { ... }
```

**After:**
```csharp
public override bool Equals(object o) => this.equals(o);
public override int GetHashCode() => this.hashCode();
public override string ToString() => this.toString();
```
*(Or direct rename if no caller calls lowercase methods and no JDK-translated class expects Java's `Object` contract.)*

- **Exact conditions needed:**
  1. Class overrides `java.lang.Object#equals(Object)`, `hashCode()`, or `toString()`.
  2. When keeping lowercase methods and emitting forwarding overrides, check that `Equals`/`GetHashCode`/`ToString` do not clash with existing members on the class or base classes.
  3. Beware of infinite recursion if `base.equals(o)` or `Objects.equals` loops back between Java `equals` and .NET `Equals`!
  4. Verify .NET callers (e.g., `Dictionary<K, V>`, `HashSet<T>`, `Console.WriteLine`) expect consistent `Equals`/`GetHashCode` semantics (reflexive, symmetric, transitive, equal objects ⇒ equal hash codes).
  5. Note: In Java, `s1.equals(s2)` on `String` and `Integer` uses Java's methods; forwarding must handle `object` being a C# `string`, boxed primitive, or Java-translated object without `InvalidCastException`.
- **Counterexample where it would be wrong:**
  - Java `toString()` throws a checked/runtime exception or mutates state; .NET debugger/logging calls `ToString()` implicitly.
  - Java `equals(Object)` assumes `this` is never compared with a non-Java C# struct or uses `getClass() == o.getClass()` where translated proxy/wrapper types differ.
  - A `HashMap` / `Dictionary` key whose `hashCode()` differs from `GetHashCode()` breaks lookup invariants if one method is overridden without the other.
- **How a program could check the conditions:**
  - Verify override signatures match `System.Object` (`public override bool Equals(object)`, `int GetHashCode()`, `string ToString()`), check for name collisions, and verify no `base`/`this` forwarding cycles in the call graph. Behavioral equivalence of `Equals`/`GetHashCode` for all inputs is generally undecidable.
- **Max level it could earn:** **`tested-only`** (forwarding wrappers can be checked for non-recursion structurally, but full contract parity with .NET collections requires differential testing).

### 5. All-Static Utility Class → `static class`

**Before:**
```csharp
public class MathHelpers {
    private MathHelpers() {}
    public static int twice(int x) { return x * 2; }
}
```

**After:**
```csharp
public static class MathHelpers {
    public static int twice(int x) { return x * 2; }
}
```

- **Exact conditions needed:**
  1. Class has no instance fields, no instance methods, no instance initializers, and extends only `java.lang.Object`, implementing zero interfaces.
  2. No constructor is `public`/`protected`/package-private, and the private constructor is never invoked anywhere (not even inside the class or via reflection).
  3. The class is never used as a type reference in a field, parameter, return type, local variable, array element, generic argument, `instanceof`/cast, or `Class` literal that expects `new` or non-static metadata (in C#, a `static class` cannot be used as a variable/parameter/return type or generic type argument!).
  4. No subclass extends this class.
- **Counterexample where it would be wrong:**
  - `Class<?> c = MathHelpers.class;` followed by `c.getDeclaredConstructor().newInstance()` (classic Java utility-class coverage test in Apache Commons!).
  - A field `private MathHelpers unused = null;` or method parameter `(MathHelpers h)` — illegal in C# if `MathHelpers` is `static class`.
  - Any `sealed`/`final` class omitted? Actually `static class` cannot be inherited; fine if zero subclasses exist.
- **How a program could check the conditions:**
  - Scan all javac AST nodes and `World.live` references: verify zero instance members, zero references to the class as a value/type position (except static member selection `MathHelpers.foo`), zero subclasses, zero constructor calls, and no reflection constructor lookup.
- **Max level it could earn:** **`proved`** (closed-world, no reflection); **`unverified`** for public library assemblies where external callers might name the type.

---

## B. Control Flow & Loops

### 6. Indexed Array `for` Loop → `foreach`

**Before:**
```csharp
for (int i = 0; i < arr.Length; i++) {
    int x = arr[i];
    sum += x;
}
```

**After:**
```csharp
foreach (int x in arr) {
    sum += x;
}
```

- **Exact conditions needed:**
  1. `arr` is a pure, non-null-mutated local or `readonly` array reference (evaluated once before the loop — wait: in `for (int i = 0; i < getArr().Length; i++)`, `getArr()` is re-evaluated on every iteration, whereas `foreach` evaluates the expression once!).
  2. Index variable `i` is not read for anything other than `arr[i]`, not mutated inside the body, not captured by a lambda/local function, and not read after the loop.
  3. Array elements `arr[i]` are **not** written inside the body (`arr[i] = ...`, `arr[i]++`, `ref arr[i]`), and `arr` is not reassigned or aliased by a call that might resize/replace `arr` (arrays can't resize in C#, but `arr` reference could be reassigned if it's a field or non-captured local, and element values *could* be mutated via an alias inside the loop!).
  4. Loop step is strictly `i++` (or `++i`, `i += 1`) starting at `0`, condition is strictly `i < arr.Length`, no `continue` skipping the increment (Wait: `for`'s increment always runs on `continue`, matching `foreach`!).
  5. Note on `null`: if `arr == null`, both `arr.Length` on first iteration and `foreach` throw `NullReferenceException` before entering the body.
  6. Note on element mutation via alias: in C#, `foreach` on a single-dimensional array lowers to indexed access (`for (int i = 0; i < tmp.Length; i++) { T x = tmp[i]; ... }`), so assigning `x = ...` isn't allowed, AND if the loop body mutates `arr[j]` through an alias for `j > i`, `foreach` sees the updated value too (Wait — that actually matches `for`!). Still, guarding against `arr[i]` direct assignment keeps code valid C#.
- **Counterexample where it would be wrong:**
  - `for (int i = 0; i < arr.Length; i++) { arr[i] = arr[i] + 1; }` — `foreach` iteration variable `x` is read-only and cannot write back to `arr[i]`.
  - `for (int i = 0; i < arr.Length; i++) { outList.Add(i + ":" + arr[i]); }` — `i` is used directly.
  - `for (int i = 0; i < obj.field.Length; i++) { obj.field = shorter; }` — `for` re-reads `obj.field.Length` every iteration; `foreach` caches the initial array reference.
- **How a program could check the conditions:**
  - Pattern-match the AST `for` header (`int i = 0; i < arr.Length; i++`).
  - Confirm `arr` is an immutable local (never reassigned, not captured, single-dimensional array type).
  - Dataflow check: every use of `i` in the body is the index of `arr[i]` in R-value position (not assignment target, not `ref`/`out`, not used outside loop, not captured).
- **Max level it could earn:** **`proved`** (C# guarantees single-dimensional array `foreach` compiles to the exact same indexed loop over a cached reference, with identical null/bounds/exception order).

### 7. `Iterator` Loop → `foreach`

**Before:**
```csharp
for (Iterator it = xs.iterator(); it.hasNext(); ) {
    string s = (string)it.next();
    use(s);
}
```

**After:**
```csharp
foreach (string s in xs) {
    use(s);
}
```

- **Exact conditions needed:**
  1. `xs` implements `IEnumerable<T>` (or non-generic `IEnumerable`) — applies typically after Rewrites 16–18 convert `ArrayList`/`HashMap`/`HashSet` to .NET collections!
  2. `it` is a fresh local never escaping the loop, never assigned, and `it.next()` is called **exactly once** per iteration in an unconditional path (at the top of the body, or once before any branch/break).
  3. `it.remove()` is **never** called (C# `foreach` forbids mutating the collection during enumeration!).
  4. Collection `xs` is not structurally modified inside the loop (note: Java throws `ConcurrentModificationException` on structural modification; .NET `List<T>`/`Dictionary<K,V>`/`HashSet<T>` throw `InvalidOperationException`, different exception type!).
  5. Note: `foreach` calls `Dispose()` on `IEnumerator<T>` in a `finally` block. Verify Java `it` has no observable behavior change from disposal (true for standard collection iterators, **not** true for custom closeable iterators or `Stream` iterators!).
  6. Note `it.hasNext()` is called once per iteration; if `xs` is a custom `Iterable` whose `hasNext()` is stateful or called differently, reject.
- **Counterexample where it would be wrong:**
  - `while (it.hasNext()) { if (bad(it.next())) it.remove(); }` — cannot use `foreach` because `it.remove()` mutates safely in Java.
  - `while (it.hasNext()) { use(it.next()); if (it.hasNext()) use(it.next()); }` — calls `next()` twice per `hasNext()`.
  - A custom `Iterator` that logs calls or whose `close()`/`Dispose()` has side effects.
- **How a program could check the conditions:**
  - Check exact static receiver type (`List<T>`, `HashSet<T>`, `Dictionary<K, V>`, etc., from a closed allowlist of known pure iterators).
  - Verify `it` has no escaping references, no `it.remove()` call, exactly one dominating `it.next()` call after `hasNext()`, and no structural mutation method reachable on `xs` inside the body (or alias analysis confirms no aliasing).
- **Max level it could earn:** **`bounded`** (for allowlisted standard collections when no structural mutation or `remove()` occurs; `ConcurrentModificationException` vs `InvalidOperationException` still differs if mutation slips past alias analysis).

### 8. Type Check + Cast → Pattern Matching `if (x is T t)`

**Before:**
```csharp
if (x is String) {
    String s = (String)x;
    return s.length();
}
```

**After:**
```csharp
if (x is string s) {
    return s.Length;
}
```

- **Exact conditions needed:**
  1. `x` is a local variable or parameter (or pure `readonly` field) **not** mutated between the `is` test and the cast (if `x` is a method call `getX()` or mutable field read, `x is T` and `(T)x` would evaluate it twice or race!).
  2. Cast target type `T` equals the tested type `T` (and is a definite reference type or non-null value type — note `null is T` is `false` in C# just as `null instanceof T` is `false` in Java).
  3. The fresh binding `s` does not shadow an in-scope variable used later, and is either never reassigned or the target C# version permits assigning to a pattern variable (C# 7+ allows assigning to `s` inside the `if` body).
  4. Careful with `if (!(x is T)) return; T s = (T)x;` — C# 9+ supports `if (x is not T) return;` or keep explicit form if Roslyn targets older LangVersion.
  5. Note Java `instanceof` on erased generics or `Object`-mapped types: `x is int` checks boxed `System.Int32`, matching `x instanceof Integer`, **not** `x instanceof Long` (ensure `Emitter.java` boxing rules match!).
- **Counterexample where it would be wrong:**
  - `if (getNext() is string) { string s = (string)getNext(); }` — double-evaluates `getNext()`, possibly getting a different object or throwing `InvalidCastException`.
  - `if (x is Base) { Sub s = (Sub)x; }` — narrowing to `Sub`, not `Base`!
  - `if (x is string && flag) { string s = (string)x; mutateFlag(); }` — valid only if `x` isn't mutated in `flag` or earlier in the condition.
- **How a program could check the conditions:**
  - Confirm `x` is an immutable-across-gap local/parameter symbol (no intervening write or volatile field read), `is` type symbol == cast type symbol, no shadowing conflict, and `s` is declared at the start of the `then` block before any other reference to `x` that relies on reassignment.
- **Max level it could earn:** **`proved`** (Roslyn lowers `if (x is T s)` to a single null/type check and temporary local, identical to testing and casting the same local value).

### 9. `try { ... } finally { r.close(); }` → `using` Statement

**Before:**
```csharp
Stream r = open();
try {
    use(r);
} finally {
    if (r != null) r.close();
}
```

**After:**
```csharp
using (Stream r = open()) {
    use(r);
}
```
*(Or `using var r = open();` when the scope ends exactly at the end of the enclosing block.)*

- **Exact conditions needed:**
  1. `r` implements `System.IDisposable`, and `r.Dispose()` has the **exact** same behavior as `r.close()` (idempotent if called twice, same exception behavior).
  2. **CRITICAL Java suppressed-exception difference:** Java's try-with-resources catches an exception thrown by `close()` when the body already threw, and **attaches it as a suppressed exception** (`primary.addSuppressed(secondary)`), keeping `primary`! C#'s `using` statement lets the exception thrown by `Dispose()` **overwrite and hide** the primary exception from the body! Therefore this rewrite is exact ONLY if `r.Dispose()` cannot throw (or callers cannot observe suppressed exceptions vs overwritten exceptions — note a `finally { r.close(); }` without `addSuppressed` already overwrites in C#, matching `using`!).
  3. `r` is not reassigned inside the `try` block (`using` variable is read-only).
  4. `r` is not used after the `try/finally` block (with `using (...) { ... }`, `r` is scoped to the block; with `using var`, disposal runs at the enclosing block exit, which may be *later* than `finally` if statements follow!).
  5. `open()` is outside the `try`, matching `using` initializer evaluation before entering the protected region.
- **Counterexample where it would be wrong:**
  - Java try-with-resources lowered with `addSuppressed` where both `use(r)` and `r.close()` throw: rewriting to `using` drops the primary exception and discards `getSuppressed()`.
  - `try { r = open2(); } finally { r.close(); }` — `r` is reassigned inside `try`, which C# `using` forbids.
  - Code after `try/finally` expects `r` to already be closed before subsequent statements run — blindly replacing with `using var` delays `Dispose()` until the outer method/block ends!
- **How a program could check the conditions:**
  - Confirm `r`'s static type implements `IDisposable` and its `Dispose()` delegates solely to `close()` (not `addSuppressed`-aware lowering).
  - Verify zero writes to `r` inside `try`, zero reads after `finally`, and that the `finally` block contains literally only `if (r != null) r.close();` (or `r?.Dispose();`).
  - Use braced `using (var r = ...) { ... }` (not `using var`) unless `try/finally` is the last statement of its block.
- **Max level it could earn:** **`bounded`** (exact when `finally` itself had no suppression logic and `Dispose()` == `close()`; **`tested-only`** if replacing custom Java try-with-resources suppression handling).

### 10. Constant-Returning `switch` / `if-else` → `switch` Expression

**Before:**
```csharp
string label;
switch (code) {
    case 1: label = "one"; break;
    case 2: label = "two"; break;
    default: label = "other"; break;
}
```

**After:**
```csharp
string label = code switch {
    1 => "one",
    2 => "two",
    _ => "other",
};
```

- **Exact conditions needed:**
  1. Target compiler supports C# 8+ (`Roslyn 5.0` does, even targeting `.NET Framework 4.8`).
  2. Every branch assigns the **exact same local variable** (with no other side effects, no fall-through between cases, no `goto`/`continue`/`return` inside cases).
  3. All case labels are compile-time constants compatible with C# constant patterns (no non-constant expressions, no duplicate values).
  4. **Exhaustiveness / `default`:** Include `_ => ...` when there is a `default` branch. Without `default`, a C# `switch` expression throws `SwitchExpressionException` on unmatched inputs (whereas a Java `switch` statement silently skips without assigning!).
  5. Common target type exists across all branch expressions (watch C# conditional/switch target-typing for `null`, `byte`/`sbyte`/`int` narrowing, and boxed vs primitive types).
- **Counterexample where it would be wrong:**
  - Case fall-through: `case 1: case 2: label = "small"; break;` (actually expressible as `1 or 2 => "small"` in C# 9+, but `case 1: x++; case 2: label = "two"; break;` cannot become a `switch` expression!).
  - Missing `default` branch where `code` can take other values and `label` already held a prior value.
  - One branch returns `"one"` (`string`) and another assigns `null` or `42` (`int` boxed to `object`): type inference can fail or change overload resolution if `label` uses `var`.
- **How a program could check the conditions:**
  - Verify AST structure: every `SwitchCase` ends in `break`, contains a single assignment to `label` (or a single `return expr;`), has constant non-overlapping labels, has a `default` (or exhaustiveness is proven over a closed enum without casts from invalid ints — note Java enums can technically hold `null`, C# enums can hold arbitrary integer values!).
  - Emit explicit target type `T label = ...` rather than `var`.
- **Max level it could earn:** **`proved`** (when every branch is a single pure assignment/return with explicit `default` arm and explicit target type `T`).

---

## C. Expressions, Literals & Boxing

### 11. Redundant Boxing/Unboxing Round-Trip Elimination

**Before:**
```csharp
int y = Integer.valueOf(x + 1).intValue();
```

**After:**
```csharp
int y = x + 1;
```

- **Exact conditions needed:**
  1. Direct call `Box.valueOf(expr).<prim>Value()` where `<prim>` matches the exact parameter type of `Box.valueOf` (`Integer`/`int`, `Long`/`long`, `Double`/`double`, `Boolean`/`bool`, `Short`/`short`, `Byte`/`sbyte`, `Character`/`char`, `Float`/`float`).
  2. `expr` cannot produce `null` (it's primitive, guaranteed non-null) and the intermediate boxed object does not escape and its identity (`==`) is never observed.
  3. Notice Java `Integer.valueOf` caches `[-128, 127]` and never throws `OutOfMemoryError` in that range, while larger values *theoretically* allocate; removing allocation cannot change normal return value or throw behavior (except omitting OOM on allocation pressure).
- **Counterexample where it would be wrong:**
  - `Double.valueOf(x).intValue()` — **different** primitive type (truncates `double` to `int`!).
  - `Integer obj = Integer.valueOf(x); int y = obj.intValue(); bool same = (obj == Integer.valueOf(x));` — the boxed object escapes and identity is observed!
  - `((Integer)maybeNull).intValue()` — NOT a `valueOf(...)` call; may throw `NullPointerException`.
- **How a program could check the conditions:**
  - Direct AST peephole match on `MethodCall(MethodCall(BoxClass, "valueOf", [e]), prim + "Value", [])` where `types.isSameType(unboxed(BoxClass), prim)` and `e.type == prim`.
- **Max level it could earn:** **`proved`** (exact identity up to heap allocation/OOM).

### 12. Local `StringBuilder` Append Chain → String Interpolation / Concatenation

**Before:**
```csharp
StringBuilder sb = new StringBuilder();
sb.append("user=");
sb.append(name);
sb.append(", id=");
sb.append(id);
return sb.toString();
```

**After:**
```csharp
return $"user={name ?? "null"}, id={id.ToString(CultureInfo.InvariantCulture)}";
```

- **Exact conditions needed:**
  1. `sb` is a fresh local `StringBuilder` that does not escape, is not passed to any other method, and is read only once via `sb.toString()`.
  2. **CRITICAL `null` difference:** Java `sb.append((String)null)` appends the 4 characters **`"null"`**! C# string interpolation `$"{name}"` formats `null` as **`""`** (empty string)!
  3. **CRITICAL locale/type formatting difference:** Java `sb.append(bool)` appends `"true"`/`"false"` (C# interpolation emits `"True"`/`"False"`!); Java `sb.append(double)` uses `Double.toString` (`"1.0"`, `"1.0E7"`, `"Infinity"`, `"-0.0"`) while C# interpolation uses current culture and `"G"`!
  4. Order of evaluation of arguments in `sb.append(a); sb.append(b);` must be preserved left-to-right (C# interpolation evaluates holes left-to-right, matching Java).
  5. No loops appending to `sb` (would change O(n) to quadratic unless kept as `StringBuilder`).
- **Counterexample where it would be wrong:**
  - `sb.append(maybeNullName)` rewritten to `$"{maybeNullName}"` turns `"user=null"` into `"user="`.
  - `sb.append(flag)` rewritten to `$"{flag}"` turns `"true"` into `"True"`.
  - `sb.append(3.5)` under a German `CurrentCulture` turns `"3.5"` into `"3,5"`.
  - `sb` passed to `helper(sb)` before `sb.toString()`.
- **How a program could check the conditions:**
  - Escape analysis confirming `sb` is created, only `.append(...)`ed in straight-line basic block order, and consumed solely by `.toString()`.
  - Only emit raw `{arg}` for guaranteed non-null `string` or `int`/`long` with `CultureInfo.InvariantCulture` (and wrap nullable strings as `arg ?? "null"`, booleans as `arg ? "true" : "false"`, or decline rewriting if `double`/`float`/`object`!).
- **Max level it could earn:** **`bounded`** (for straight-line chains with exact null/bool/culture wrappers on `string`/`int`/`long`/`bool`; **`unverified`** for arbitrary `object.toString()` or `double`).

### 13. Null Ternary → Null-Coalescing `??`

**Before:**
```csharp
string r = x == null ? fallback : x;
// or: string r = x != null ? x : fallback;
```

**After:**
```csharp
string r = x ?? fallback;
```

- **Exact conditions needed:**
  1. `x` is a reference type (or `Nullable<T>`) local variable or parameter with no side effects and no mutation between the test and the true/false branch.
  2. Test is strictly reference equality `x == null` (or `x != null`), **not** overloaded `operator ==` (in C#, `==` on some custom types can be overloaded, whereas `??` uses pure null check; Java's translated reference classes do not overload `==` unless a rewrite introduces one, and `string` equality returns the same result for `null`!).
  3. `fallback` is evaluated **only** when `x == null` (short-circuit evaluation matches both `? :` and `??`).
  4. Result type of `x ?? fallback` matches the ternary type (watch subtype/supertype differences if `x` is `Derived` and `fallback` is `Base` or `null`).
- **Counterexample where it would be wrong:**
  - `getObj() == null ? "d" : getObj()` — ternary calls `getObj()` twice (observable side effects or different return value on second call); `??` calls it once!
  - `x == null ? x : fallback` (inverted arms!).
  - A custom C# type with overloaded `operator ==` where `x == null` differs from `object.ReferenceEquals(x, null)`.
- **How a program could check the conditions:**
  - Verify `x` is a pure local/parameter reference (same SSA definition), no `operator ==` overload on `x`'s type, and exact AST match (`x == null ? e : x` or `x != null ? x : e`).
- **Max level it could earn:** **`proved`** (identical single evaluation and null check for non-overloaded reference types and `Nullable<T>`).

### 14. Redundant Erased-Type Cast Removal

**Before:**
```csharp
string s = (string)getName(); // emitted after generic erasure or safe widening
```

**After:**
```csharp
string s = getName();
```

- **Exact conditions needed:**
  1. Static C# type of `expr` is already identical to `T` (or implicitly reference-convertible to `T` **and** the cast is not used to select a different overload, resolve a ternary type, or prevent `null` ambiguity!).
  2. Wait: **never** drop numeric casts (`(int)longVal`, `(sbyte)intVal`, `(double)floatVal`) — those truncate, wrap, or change precision!
  3. **Never** drop `(T)expr` when it participates in overload resolution (`foo((object)s)` vs `foo((string)s)`), conditional operator typing (`flag ? (object)a : b`), or generic type inference.
  4. **Never** drop a cast that was inserted solely because Java's `javac` emitted a runtime `checkcast` (e.g., after reading an erased generic `Object` field or array).
- **Counterexample where it would be wrong:**
  - `pick((object)"a")` vs `pick("a")` — dropping `(object)` calls the `string` overload instead of the `object` overload! (Tested in `Corners.java` line 14!)
  - `byte b = (sbyte)x;` — dropping `(sbyte)` fails to truncate or fails to compile.
  - `(Sub)baseVar` — runtime downcast check can throw `InvalidCastException`.
- **How a program could check the conditions:**
  - Re-run Roslyn semantic model binding (`SemanticModel.GetTypeInfo` / `GetSymbolInfo`) after tentatively removing the cast: require identical target symbol resolution for enclosing calls/operators AND `exprType == castType` (exact same type, or strictly non-overload-affecting reference widening verified by Roslyn).
- **Max level it could earn:** **`proved`** (checked directly by Roslyn's semantic binder confirming identical type and overload target).

### 15. Redundant Boolean Branch → Direct `return`

**Before:**
```csharp
if (cond) {
    return true;
} else {
    return false;
}
```

**After:**
```csharp
return cond;
```
*(And `if (cond) return false; else return true;` → `return !cond;`.)*

- **Exact conditions needed:**
  1. `cond` has strict C# type `bool` (not nullable `bool?`, not implicit truthiness).
  2. Both branches are unconditional literal `return true;` / `return false;` (including the `if (cond) return true; return false;` fall-through form).
  3. No `try`/`finally` wraps only one branch differently.
- **Counterexample where it would be wrong:**
  - `if (flag) { log(); return true; } else { return false; }` — extra side effect `log()`.
  - `cond` is a custom type with overloaded `operator true`/`operator false` (rare, disallowed by strict `bool` check).
- **How a program could check the conditions:**
  - AST check: `IfStatement(cond, Return(true), Return(false))` (or followed immediately by `Return(false)`) with `cond.type == bool`.
- **Max level it could earn:** **`proved`** (Boolean algebra identity under strict `bool` evaluation).

---

## D. Collections & Generics

### 16. JDK-Translated `ArrayList` → `System.Collections.Generic.List<T>`

**Before:**
```csharp
java.util.ArrayList a = new java.util.ArrayList();
a.add("x");
string s = (string)a.get(0);
int n = a.size();
```

**After:**
```csharp
List<string> a = new List<string>();
a.Add("x");
string s = a[0];
int n = a.Count;
```

- **Exact conditions needed:**
  1. Exact runtime type is `java.util.ArrayList` (not an arbitrary `List` subclass, unmodifiable wrapper, `Arrays.asList` fixed-size list, or `subList` live view!).
  2. Every element added/inserted has a single unified C# type `T` (from javac generic type arguments, rejecting raw mixed-type lists).
  3. **No** caller observes `ArrayList.remove(int)` vs `remove(Object)` return-value mismatch unless rewritten explicitly (`var v = a[i]; a.RemoveAt(i);`).
  4. **No** caller relies on `subList(...)` live view semantics, `modCount`/`ConcurrentModificationException`, Java `equals`/`hashCode` structural list equality (C# `List<T>.Equals` is **reference equality**, whereas Java `ArrayList.equals` compares elements!), or `toString()` (`"[a, b]"` vs `"System.Collections.Generic.List\`1[System.String]"`!).
  5. **No** caller relies on Java `IndexOutOfBoundsException` vs C# `ArgumentOutOfRangeException` exception class names (checked in `catch`, `getClass()`, or tests).
  6. **No** `Collections.sort` / `List.sort` stability assumption (see Rewrite 19), and no `Object` serialization or reflection on the list object.
- **Counterexample where it would be wrong:**
  - `list1.equals(list2)` on two distinct `ArrayList`s holding `["a"]`: Java returns `true`; C# `List<string>.Equals` returns **`false`**!
  - `list.subList(1, 3).clear()` — must mutate `list`; C# `GetRange` returns a detached copy!
  - `catch (IndexOutOfBoundsException e)` expecting Java's exception class instead of `ArgumentOutOfRangeException`.
- **How a program could check the conditions:**
  - Escape analysis + method-usage allowlist on the `ArrayList` instance: allow only `new ArrayList()`, `add(v)`, `get(i)`, `set(i, v)`, `size()`, `isEmpty()`, `clear()`, `contains(v)` (exact type `T`), `indexOf(v)`, `remove(Object)` (exact type `T`), and non-mutating indexed/iterator reads.
  - Reject if `.equals`, `.hashCode`, `.toString`, `.subList`, `.clone`, `.listIterator`, serialization, reflection, or escaping to an unanalyzed method occurs.
- **Max level it could earn:** **`bounded`** (for non-escaping locals using only allowlisted operations, assuming exception-class names are not observed; **`tested-only`** if escaping or if `IndexOutOfBoundsException` is caught anywhere in the call graph).

### 17. JDK-Translated `HashMap` → `System.Collections.Generic.Dictionary<K, V>`

**Before:**
```csharp
java.util.HashMap m = new java.util.HashMap();
m.put("k", 1);
object v = m.get("k");
```

**After:**
```csharp
Dictionary<string, int> m = new Dictionary<string, int>();
m["k"] = 1;
int? v = m.TryGetValue("k", out int tmp) ? tmp : (int?)null;
```

- **Exact conditions needed:**
  1. Exact runtime type is `java.util.HashMap` (not `LinkedHashMap`, `TreeMap`, `IdentityHashMap`, or `ConcurrentHashMap`).
  2. **CRITICAL `null` key rule:** Proven by Task 2 (`j2cs.map.get`, `j2cs.map.put`, `j2cs.map.containsKey`): Java `HashMap` allows a `null` key; C# `Dictionary<K, V>` throws **`ArgumentNullException`**! Require key type `K` non-null (or non-nullable value type) at every `put`/`get`/`containsKey`/`remove` site.
  3. **CRITICAL key equality/hash:** `K` must have consistent C# `Equals`/`GetHashCode` matching Java's `equals`/`hashCode` (safe for `string`, `int`, `long`; **not** safe for arbitrary Java objects unless Rewrite 4 guarantees parity, and note `Double`/`Float` `-0.0` vs `+0.0` and `NaN` equality rules!).
  4. **CRITICAL iteration order:** `docs/JAVA_CSHARP.md` highlights that `HashMap` currently iterates in Java's order because it is translated from `src.zip`. Rewriting to `Dictionary<K, V>` **changes iteration order**! Allow only if the map is never iterated (or iteration is provably order-independent, e.g., integer sum or immediately sorted).
  5. No reliance on `put`/`remove` return value (unless captured before assignment/removal), `keySet()`/`values()`/`entrySet()` live mutation views, `Map.equals`/`hashCode`/`toString`, or `Dictionary.GetValueOrDefault` (absent on `.NET Framework 4.8`).
- **Counterexample where it would be wrong:**
  - `m.put(null, "missing")` — crashes with `ArgumentNullException` in `Dictionary<string, string>`.
  - `for (var k : m.keySet()) sb.append(k);` — emits keys in a different order than JDK `HashMap`!
  - `m1.equals(m2)` — Java compares entries; C# `Dictionary.Equals` compares references!
  - `m.get("absent")` on `Dictionary<string, int>` returns `0` if naively mapped to `default(int)`, confusing missing key with stored `0`.
- **How a program could check the conditions:**
  - Check non-escaping `HashMap` with primitive/string key type `K` (excluding `float`/`double` unless `-0.0`/`NaN` excluded), non-nullness flow proof on every key argument, method-usage allowlist (`put` discarded, `containsKey`, `get` via `TryGetValue`, `size`, `clear`), and zero iteration/view/`equals`/`hashCode`/`toString` calls.
- **Max level it could earn:** **`bounded`** (non-null keys, allowlisted `string`/`int`/`long` keys, no iteration/views); **`unverified`** for arbitrary object keys or observed iteration order.

### 18. JDK-Translated `HashSet` → `System.Collections.Generic.HashSet<T>`

**Before:**
```csharp
java.util.HashSet s = new java.util.HashSet();
s.add("a");
bool has = s.contains("a");
```

**After:**
```csharp
HashSet<string> s = new HashSet<string>();
s.Add("a");
bool has = s.Contains("a");
```

- **Exact conditions needed:**
  1. Exact type is `java.util.HashSet` (not `LinkedHashSet` or `TreeSet`).
  2. Element type `T` is uniform (`string`, `int`, `long`, or type with verified `Equals`/`GetHashCode` parity). Note Task 2 (`j2cs.set.add`, `j2cs.set.contains`) confirmed C# `HashSet<string>` **does** allow `null` (unlike `Dictionary` keys!).
  3. No observation of iteration order (`for`, `iterator()`, `toArray()`, `toString()`).
  4. Return value of `addAll`/`retainAll`/`removeAll` (`boolean`) is discarded when rewriting to `UnionWith`/`IntersectWith`/`ExceptWith` (`void`), or preserved explicitly via count/flag check (note Task 2 `j2cs.set.addAll` and `j2cs.set.retainAll`!).
  5. No reliance on `Set.equals`/`hashCode`/`toString` or `ConcurrentModificationException`.
- **Counterexample where it would be wrong:**
  - `if (s.addAll(other)) changed = true;` — `s.UnionWith(other)` returns `void`.
  - `s1.equals(s2)` — C# `HashSet<T>.Equals` is reference equality, not set equality (`SetEquals` is needed).
  - Iterating `s` and printing elements in order.
- **How a program could check the conditions:**
  - Same escape + allowlist analysis as Rewrite 17; verify `T` is in parity-safe types (`string`, `int`, `long`, `char`, `bool`), zero iteration/`equals`/`hashCode`/`toString` calls, and void-discarded bulk ops.
- **Max level it could earn:** **`bounded`** (non-escaping, allowlisted types, no iteration or set equality).

### 19. `Collections.sort(xs)` → `xs.Sort()`

**Before:**
```csharp
Collections.sort(xs);
```

**After:**
```csharp
xs.Sort();
```

- **Exact conditions needed:**
  1. `xs` is already a C# `List<T>` (e.g., from Rewrite 16).
  2. **CRITICAL stability difference:** Java `Collections.sort` uses **TimSort (stable)**; C# `List<T>.Sort` uses **IntroSort (unstable)**! Equal elements can change relative order. Safe only when element type `T` has no observable distinction between equal values (e.g., `int`, `long`, `string` with ordinal comparison — NOT arbitrary objects comparing only by a `.key` field!).
  3. **CRITICAL `null` difference:** Proven by Task 2 (`j2cs.list.sort`): Java throws `NullPointerException` on `null` elements; C# `List<string>.Sort()` places `null` first (`[null, "a", "b"]`). Require proven non-null elements!
  4. **CRITICAL string collation difference:** C# `Comparer<string>.Default` uses **`CurrentCulture`**, NOT Java's `String.compareTo` (UTF-16 code unit / `Ordinal` order)! So for `List<string>`, must emit `xs.Sort(StringComparer.Ordinal)` instead of bare `xs.Sort()`!
- **Counterexample where it would be wrong:**
  - `List<Pair>` sorted by `pair.priority` — equal-priority pairs reorder under `List.Sort()`, violating Java's stability contract.
  - `List<string>` containing `null` — Java throws `NullPointerException`, C# sorts `null` to index `0`.
  - `List<string>` under a non-invariant locale — `xs.Sort()` sorts `"a"` vs `"B"` differently from UTF-16 code-unit order!
- **How a program could check the conditions:**
  - Check `T` is a primitive integer type (`int`, `long`, `short`, `sbyte`, `char`) or non-null `string` (emitting `StringComparer.Ordinal`); reject `float`/`double` unless `-0.0`/`NaN` ordering verified, and reject user classes unless stability is proven irrelevant (e.g., total equality order where `compareTo == 0` implies indistinguishable).
- **Max level it could earn:** **`tested-only`** (for general `Comparable` types) or **`bounded`** (for non-null `int`/`long`/`string` with `StringComparer.Ordinal`, ignoring exception-type differences on null receivers).

---

## E. Strings, Formatting & Maths

### 20. Java String Search / Prefix / Suffix → `StringComparison.Ordinal` Native Calls

**Before:**
```csharp
int i = JavaString.indexOf(s, sub);
bool p = JavaString.startsWith(s, prefix);
bool q = JavaString.endsWith(s, suffix);
```

**After:**
```csharp
int i = s.IndexOf(sub, StringComparison.Ordinal);
bool p = s.StartsWith(prefix, StringComparison.Ordinal);
bool q = s.EndsWith(suffix, StringComparison.Ordinal);
```

- **Exact conditions needed:**
  1. All arguments are guaranteed non-null `string`s (Task 2 `j2cs.text.indexOf_ordinal`: Java throws `NullPointerException` on null `sub`, C# throws `ArgumentNullException`; and `null` receiver throws `NullPointerException` vs `NullReferenceException`).
  2. `StringComparison.Ordinal` is **always** passed explicitly — omitting it uses `CurrentCulture` (Task 2 `cs2j.text.indexOf_default` showed `"a\u00ADb".IndexOf("ab")` returns **`0`** on .NET Fx 4.8.1 vs **`-1`** in Java!).
  3. Empty `sub`/`prefix`/`suffix` return `0`/`true`/`true` in both.
- **Counterexample where it would be wrong:**
  - Omitting `StringComparison.Ordinal`: `"a\u00ADb".IndexOf("ab")` returns `0` instead of `-1`!
  - `catch (NullPointerException)` catching null `sub` — C# throws `ArgumentNullException`.
- **How a program could check the conditions:**
  - Verify argument types are exact `string` (not `CharSequence`), non-nullness proven on `sub`/`prefix`/`suffix`, and always emit explicit `StringComparison.Ordinal`.
- **Max level it could earn:** **`bounded`** (exact value parity on non-null `string`s; exception class differs on `null`).

### 21. `s.replace(old, rep)` → `s.Replace(old, rep)`

**Before:**
```csharp
string t = JavaString.replace(s, old, rep);
```

**After:**
```csharp
string t = s.Replace(old, rep);
```

- **Exact conditions needed:**
  1. `s`, `old`, and `rep` are non-null `string`s (not arbitrary `CharSequence`).
  2. **CRITICAL empty-search difference:** Proven by Task 2 (`j2cs.text.replace_str`): Java `"ab".replace("", "x")` returns **`"xaxbx"`**; C# `"ab".Replace("", "x")` throws **`ArgumentException`**! Require `old` statically proven non-empty (e.g., non-empty string literal or `old.Length > 0` dominating check).
- **Counterexample where it would be wrong:**
  - `userSep` is `""`: Java inserts `rep` between every UTF-16 code unit; C# crashes with `ArgumentException`.
- **How a program could check the conditions:**
  - Require exact `string` types, non-nullness, and non-emptiness proof on `old` (constant literal `!= ""`, or dominating `if (old.Length > 0)` / guard).
- **Max level it could earn:** **`bounded`** (exact for non-null `string`s and proven non-empty `old`).

### 22. `String.join(sep, xs)` → `string.Join(sep, xs)`

**Before:**
```csharp
string r = JavaString.join(sep, xs);
```

**After:**
```csharp
string r = string.Join(sep, xs);
```

- **Exact conditions needed:**
  1. Proven by Task 2 (`j2cs.fmt.join`):
     - `sep` is guaranteed non-null `string` (Java throws `NullPointerException` on `null` `sep`; C# `string.Join(null, ["a", "b"])` silently returns **`"ab"`**!).
     - Every element in `xs` is guaranteed non-null `string` (Java formats `null` element as **`"null"`**; C# formats `null` element as **`""`**!).
  2. `xs` is non-null `IEnumerable<string>` (or `string[]`).
- **Counterexample where it would be wrong:**
  - `String.join(",", Arrays.asList("a", null, "b"))` → Java `"a,null,b"` vs C# `"a,,b"`.
  - `String.join(null, Arrays.asList("a", "b"))` → Java throws `NullPointerException` vs C# `"ab"`.
- **How a program could check the conditions:**
  - Verify `sep` non-null (literal or non-null flow fact), `xs` non-null with element type `string` proven non-null (e.g., literal array of non-null string literals or non-null flow invariant on list builder).
- **Max level it could earn:** **`bounded`** (exact when `sep`, `xs`, and every element are proven non-null).

### 23. `String.format(Locale.ROOT, "%0Nd", x)` → `x.ToString("DN", CultureInfo.InvariantCulture)`

**Before:**
```csharp
string r = String.format(Locale.ROOT, "%05d", x);
```

**After:**
```csharp
string r = x.ToString("D5", CultureInfo.InvariantCulture);
```

- **Exact conditions needed:**
  1. Format string is a literal matching exact regex `^%0([1-9][0-9]*)d$` with `Locale.ROOT` (or `Locale.US`/`Locale.ENGLISH` since digits are ASCII without grouping).
  2. Argument `x` is exact primitive `int` or `long` (not `null` boxed `Integer`, not `BigInteger`).
  3. **CRITICAL negative-number difference:** Proven by Task 2 (`j2cs.fmt.pad_int`): for `-42`, Java `"%05d"` counts the `'-'` sign in total width 5 → **`"-0042"`**, while C# `"D5"` formats 5 digits plus sign → **`"-00042"`**! Require **`x >= 0`** proven statically (e.g., array length, unsigned mask `x & 0xFFFF`, non-negative literal, or dominating `if (x >= 0)`).
  4. Always pass `CultureInfo.InvariantCulture` explicitly.
- **Counterexample where it would be wrong:**
  - `x = -42`: Java `"%05d"` returns `"-0042"` (5 chars); C# `"D5"` returns `"-00042"` (6 chars).
  - Non-ROOT locale (e.g., `ar-EG`, see `handoff/java/LocaleFormats.expected.txt`): Java emits Arabic-Indic digits `\u0660–\u0669`.
- **How a program could check the conditions:**
  - Parse format literal statically, verify `Locale.ROOT`, verify exact type `int`/`long`, and prove `x >= 0` via interval analysis (`compiler_pipeline/intervals.py`) or dominating branch condition.
- **Max level it could earn:** **`bounded`** (exact under interval proof `x >= 0` and `Locale.ROOT`).

### 24. `Math.abs(int)` and `Math.ceil(double)` → `System.Math`

**Before:**
```csharp
int a = JavaMath.abs(x);
double c = JavaMath.ceil(y);
```

**After:**
```csharp
int a = Math.Abs(x);
double c = Math.Ceiling(y);
```

- **Exact conditions needed:**
  1. For `Math.abs(int)` → `Math.Abs(int)`: proven by Task 2 (`j2cs.math.abs_int`), Java `Math.abs(Integer.MIN_VALUE)` wraps to **`-2147483648`**, while C# `Math.Abs(int.MinValue)` throws **`OverflowException`**. Require interval proof **`x > int.MinValue`** (same rule for `long` with `x > long.MinValue`).
  2. For `Math.ceil(double)` → `Math.Ceiling(double)`: **CRITICAL .NET Framework 4.8.1 quirk** proven by Task 2 (`cs2j.math.ceiling`): on `.NET Framework 4.8.1`, `Math.Ceiling(-0.5)` returns **`+0.0` (sign bit 0)**, while JDK 17 `Math.ceil(-0.5)` returns **`-0.0` (sign bit 1)**! Safe only if either:
     - `y` is proven outside `(-1.0, -0.0]` (e.g., `y >= 0.0` or `y <= -1.0`), **or**
     - callers cannot observe the sign bit of zero (`Double.doubleToRawLongBits`, `1.0 / c`, `Double.toString(c)`), **or**
     - targeting a runtime verified to preserve `-0.0` (re-test on .NET 8/10 before relaxing).
  3. Similarly **do not** blindly rewrite `Math.pow(a, b)` → `Math.Pow(a, b)` (Task 2 `j2cs.math.pow` showed JDK 17 `Math.pow(1.0, +Infinity) == NaN` vs .NET Fx 4.8.1 `1.0`) or `Math.round(double)` → `(long)Math.Round(double)` (different midpoint rounding and `NaN` clamping!).
- **Counterexample where it would be wrong:**
  - `x = Integer.MIN_VALUE`: Java returns `-2147483648`; C# crashes with `OverflowException`.
  - `y = -0.5`: `1.0 / Math.ceil(-0.5)` is `-Infinity` in JDK 17 vs `+Infinity` on .NET Framework 4.8.1!
- **How a program could check the conditions:**
  - Use `compiler_pipeline/intervals.py` (or branch refinement) to prove `x != int.MinValue` for `Math.Abs`, and `y >= 0.0 || y <= -1.0` (plus non-negative-zero check) for `Math.Ceiling` on `.NET Framework 4.8`.
- **Max level it could earn:** **`bounded`** (with interval guards); **`unverified`** without guards on `.NET Framework 4.8`.

---

## Implementation Plan for the Engine Agent

1. **Add a pass interface** on the typed Java-derived representation (before string emission in `Emitter.java`, or as a Roslyn syntax/semantic rewriter on the generated C# AST paired with `World` metadata). A Roslyn rewriter paired with a JSON sidecar from `Emitter.java` (recording original Java `Flags.FINAL`, generic element types, reflection reachability, and `Serializable` types) lets Rewrite 14 check overload resolution directly with `SemanticModel`.
2. **Gate by flag and report per-function level:** Emit each applied rewrite and its earned level (`proved`, `bounded`, `tested-only`, `unverified`) into `report.json`, and refuse/skip any rewrite whose conditions are not verified rather than guessing.
3. **Verify every enabled rewrite** against the existing conformance suite (`compiler_pipeline/java_csharp/conformance/`), Task 1's programs (`handoff/java/`), and library test gates (`--tests` / `--compare`) before promoting any rewrite's default status.
