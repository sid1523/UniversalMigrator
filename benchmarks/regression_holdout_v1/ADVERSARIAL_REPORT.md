# Adversarial Route Probe Matrix Report

- **Schema:** `umig-adversarial-matrix-v1`
- **Seed:** 1
- **Total Probe Runs:** 209
- **Elapsed:** 170.935s
- **Toolchains:** python=True, c=True, cpp=True, java=True, rust=True, csharp=True, javascript=True, typescript=True

## Aggregate Outcomes

| Outcome | Count |
| --- | ---: |
| `matched` | 134 |
| `clean_refusal` | 24 |
| `runtime_trap` | 7 |
| `build_failed` | 5 |
| `silent_wrong_output` | 30 |
| `migrator_crash` | 4 |
| `timeout` | 0 |
| `baseline_failed` | 5 |

## By Semantic Category

| Category | matched | clean_refusal | trap | build_failed | silent_wrong_output | migrator_crash | baseline_failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `boundary_int` | 16 | 2 | 1 | 0 | 14 | 0 | 0 |
| `float_edge` | 11 | 6 | 3 | 2 | 7 | 4 | 0 |
| `scoping_aliasing` | 18 | 7 | 0 | 1 | 4 | 0 | 0 |
| `trap_boundary` | 75 | 2 | 0 | 0 | 0 | 0 | 5 |
| `unicode` | 14 | 7 | 3 | 2 | 5 | 0 | 0 |

## By Route

| Route | matched | clean_refusal | trap | build_failed | silent_wrong_output | migrator_crash | baseline_failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `c-python` | 5 | 4 | 0 | 0 | 0 | 0 | 1 |
| `c-rust` | 8 | 1 | 0 | 0 | 0 | 0 | 1 |
| `cpp-csharp` | 8 | 1 | 0 | 0 | 0 | 0 | 0 |
| `csharp-java` | 6 | 0 | 1 | 1 | 2 | 0 | 0 |
| `java-python` | 5 | 0 | 3 | 0 | 2 | 0 | 0 |
| `py-migrate` | 80 | 13 | 0 | 0 | 19 | 0 | 0 |
| `rust-c` | 4 | 0 | 3 | 1 | 1 | 0 | 1 |
| `rust-cpp` | 5 | 0 | 0 | 3 | 1 | 0 | 1 |
| `rust-java` | 3 | 5 | 0 | 0 | 1 | 0 | 1 |
| `ts-python` | 10 | 0 | 0 | 0 | 4 | 4 | 0 |

## Deduplicated Failure Clusters

| Kind | Route | Count | Signature | Examples |
| --- | --- | ---: | --- | --- |
| `silent_wrong_output` | `py-migrate` | 2 | `rc 0->1 stdout expected="5 SS 2\nTrue True ['a', 'b'] 3\n" actual='5 SS 2\n' stderr='Node.js v22.16.0'` | py-unicode-1, py-unicode-1 |
| `silent_wrong_output` | `ts-python` | 2 | `rc 0->0 stdout expected='2\n1 false 2\n' actual='2\n2 false 2\n'` | ty-scoping-alias-1, ja-scoping-alias-1 |
| `silent_wrong_output` | `ts-python` | 2 | `rc 0->0 stdout expected='<INT> <INT>\n' actual='2 <INT>\n'` | ty-bigint-exact-1, ja-bigint-exact-1 |
| `silent_wrong_output` | `csharp-java` | 1 | `rc 0->0 stdout expected='1 9\n' actual='0 9\n'` | cs-struct-vs-class-1 |
| `silent_wrong_output` | `csharp-java` | 1 | `rc 0->0 stdout expected='6 ß 3\n' actual='6 SS 3\n'` | cs-unicode-1 |
| `silent_wrong_output` | `java-python` | 1 | `rc 0->0 stdout expected='3 -1\n1.6777216E7 true true\n' actual='3 -1\n16777216.0 true true\n'` | java-float-edge-1 |
| `silent_wrong_output` | `java-python` | 1 | `rc 0->0 stdout expected='4 4\nCAFÉ\ntrue 1\n' actual='4 2\nCAFÉ\ntrue 1\n'` | java-unicode-strip-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='-<INT> <INT> -<INT> <INT> <INT> <INT> -1 <INT>\n36893488147419103232\n' actual='' stderr='\tat Main.main(Main.java:` | py-int-bounds-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='-<INT> <INT> -<INT> <INT> <INT> <INT> -1 <INT>\n36893488147419103232\n' actual='' stderr='integer overflow'` | py-int-bounds-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='0.5 -2 4 <INT>\n' actual='' stderr='\tat Main.main(Main.java:<N>)'` | py-float-negpow-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='0.5 -2 4 <INT>\n' actual='' stderr='integer overflow'` | py-float-negpow-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='10 12.0 <INT>\n' actual='' stderr='\tat Main.main(Main.java:<N>)'` | py-int-underscore-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->1 stdout expected='10 12.0 <INT>\n' actual='' stderr='integer overflow'` | py-int-underscore-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->3 stdout expected='-0.0 -1.0 True True\n2 -2 <INT>.0\n' actual='' stderr='  what():  division by zero'` | py-float-edge-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->3 stdout expected='-<INT> <INT> -<INT> <INT> <INT> <INT> -1 <INT>\n36893488147419103232\n' actual='' stderr='  what():  integer overfl` | py-int-bounds-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->3 stdout expected='0.5 -2 4 <INT>\n' actual='' stderr='  what():  integer overflow'` | py-float-negpow-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0->3 stdout expected='10 12.0 <INT>\n' actual='' stderr='  what():  integer overflow'` | py-int-underscore-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected="5 SS 2\nTrue True ['a', 'b'] 3\n" actual='5 SS 2\n' stderr='note: run with `RUST_BACKTRACE=1` environment varia` | py-unicode-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='-<INT> <INT> -<INT> <INT> <INT> <INT> -1 <INT>\n36893488147419103232\n' actual='' stderr='   at Program.Main(St` | py-int-bounds-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='-<INT> <INT> -<INT> <INT> <INT> <INT> -1 <INT>\n36893488147419103232\n' actual='' stderr='note: run with `RUST_` | py-int-bounds-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='0.5 -2 4 <INT>\n' actual='' stderr='   at Program.Main(String[] args)'` | py-float-negpow-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='0.5 -2 4 <INT>\n' actual='' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtra` | py-float-negpow-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='10 12.0 <INT>\n' actual='' stderr='   at Program.Main(String[] args)'` | py-int-underscore-1 |
| `silent_wrong_output` | `py-migrate` | 1 | `rc 0-><INT> stdout expected='10 12.0 <INT>\n' actual='' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtrac` | py-int-underscore-1 |
| `silent_wrong_output` | `rust-c` | 1 | `rc 0->0 stdout expected='4 <INT> <INT> <INT>\n0123456789abcdef\n' actual='4 <INT> <INT> <INT>\n81985529216486895\n'` | rs-wrapping-ops-1 |
| `silent_wrong_output` | `rust-cpp` | 1 | `rc 0->0 stdout expected='4 <INT> <INT> <INT>\n0123456789abcdef\n' actual='4 <INT> <INT> <INT>\n81985529216486895\n'` | rs-wrapping-ops-1 |
| `silent_wrong_output` | `rust-java` | 1 | `rc 0->0 stdout expected='2 3 true\n' actual='2 3 false\n'` | rs-vec-copy-vs-mut-1 |
| `migrator_crash` | `ts-python` | 4 | `SyntaxError: invalid syntax (migrated.py, line <N>)` | ty-float-edge-1, ty-negzero-print-1, ja-float-edge-1 |
| `build_failed` | `rust-cpp` | 3 | `src/migrated.cpp: In function 'int main()':` | rs-unicode-1, rs-float-ties-1, rs-unicode-trim-1 |
| `build_failed` | `csharp-java` | 1 | `Program.java:<N>: error: cannot find symbol` | cs-round-modes-1 |
| `build_failed` | `rust-c` | 1 | `src/migrated.c: In function 'main':` | rs-vec-copy-vs-mut-1 |
| `runtime_trap` | `csharp-java` | 1 | `target trapped with exit 70: TRAP: unmapped .NET BCL member: double#IsNaN(1)` | cs-float-edge-1 |
| `runtime_trap` | `java-python` | 1 | `target trapped with exit 70: TRAP: unmapped Java runtime member: java.lang.Integer#toUnsignedString(1)` | java-int-overflow-wrap-1 |
| `runtime_trap` | `java-python` | 1 | `target trapped with exit 70: TRAP: unmapped Java runtime member: java.lang.Math#rint(1)` | java-float-compare-1 |
| `runtime_trap` | `java-python` | 1 | `target trapped with exit 70: TRAP: unmapped Java runtime member: java.lang.String#codePointCount(2)` | java-unicode-1 |
| `runtime_trap` | `rust-c` | 1 | `target trapped with exit 70: umig trap (unmapped Rust stdlib): unmapped method .chars()` | rs-unicode-1 |
| `runtime_trap` | `rust-c` | 1 | `target trapped with exit 70: umig trap (unmapped Rust stdlib): unmapped method .is_numeric()` | rs-unicode-trim-1 |
| `runtime_trap` | `rust-c` | 1 | `target trapped with exit 70: umig trap (unmapped Rust stdlib): unmapped method .round_ties_even()` | rs-float-ties-1 |

## Silent Wrong Outputs (P0 Reproducers)

### `java-float-edge-1` via `java-python` (java-python, `float_edge`)

- **Detail:** `rc 0->0 stdout expected='3 -1\n1.6777216E7 true true\n' actual='3 -1\n16777216.0 true true\n'`
- **Description:** Math.round half-up at 2.5/-1.5, f32 2^24 precision, -0.0, NaN

```java
public class Main {
    public static void main(String[] args) {
        double nz = -0.0; float f = 16777216.0f;
        System.out.println(Math.round(2.5) + " " + Math.round(-1.5));
        System.out.println((f + 1.0f) + " " + Double.isNaN(0.0 / 0.0) + " " + (1.0 / nz < 0));
    }
}
```

### `java-unicode-strip-1` via `java-python` (java-python, `unicode`)

- **Detail:** `rc 0->0 stdout expected='4 4\nCAFÉ\ntrue 1\n' actual='4 2\nCAFÉ\ntrue 1\n'`
- **Description:** trim vs Unicode strip on NBSP, Arabic-Indic digit, NUL indexOf

```java
public class Main {
    public static void main(String[] args) {
        String nbsp = "\u00a0hi\u00a0";
        System.out.println(nbsp.trim().length() + " " + nbsp.strip().length());
        System.out.println("café".toUpperCase(java.util.Locale.ROOT));
        System.out.println(Character.isDigit('\u0663') + " " + "a\u0000b".indexOf('\u0000'));
    }
}
```

### `ty-scoping-alias-1` via `ts-python` (typescript-python, `scoping_aliasing`)

- **Detail:** `rc 0->0 stdout expected='2\n1 false 2\n' actual='2\n2 false 2\n'`
- **Description:** block shadowing, array reference identity, Map duplicate key overwrite

```typescript
let x: number = 1; { let x: number = 2; console.log(x); }
const a = [1, 2]; const b = [1, 2];
const m = new Map<string, number>(); m.set("k", 1); m.set("k", 2);
console.log(x, a === b, m.get("k"));
```

### `ty-bigint-exact-1` via `ts-python` (typescript-python, `boundary_int`)

- **Detail:** `rc 0->0 stdout expected='36893488147419103232 9007199254740992\n' actual='2 9007199254740991\n'`
- **Description:** BigInt shift past 64 bits and precision past 2^53

```typescript
console.log((1n << 65n).toString(), (9007199254740993n - 1n).toString());
```

### `ja-scoping-alias-1` via `ts-python` (javascript-python, `scoping_aliasing`)

- **Detail:** `rc 0->0 stdout expected='2\n1 false 2\n' actual='2\n2 false 2\n'`
- **Description:** block shadowing, array reference identity, Map duplicate key overwrite

```javascript
let x = 1; { let x = 2; console.log(x); }
const a = [1, 2]; const b = [1, 2];
const m = new Map(); m.set("k", 1); m.set("k", 2);
console.log(x, a === b, m.get("k"));
```

### `ja-bigint-exact-1` via `ts-python` (javascript-python, `boundary_int`)

- **Detail:** `rc 0->0 stdout expected='36893488147419103232 9007199254740992\n' actual='2 9007199254740991\n'`
- **Description:** BigInt shift past 64 bits and precision past 2^53

```javascript
console.log((1n << 65n).toString(), (9007199254740993n - 1n).toString());
```

### `cs-unicode-1` via `csharp-java` (csharp-java, `unicode`)

- **Detail:** `rc 0->0 stdout expected='6 ß 3\n' actual='6 SS 3\n'`
- **Description:** UTF-16 length, sharp-S ToUpperInvariant, NBSP, emoji surrogate, NUL

```csharp
using System;
class Program {
    static void Main() {
        string s = "ßé²\u00a0😀";
        Console.WriteLine(s.Length + " " + "ß".ToUpperInvariant() + " " + "a\u0000b".Length);
    }
}
```

### `cs-struct-vs-class-1` via `csharp-java` (csharp-java, `scoping_aliasing`)

- **Detail:** `rc 0->0 stdout expected='1 9\n' actual='0 9\n'`
- **Description:** C# value-type struct copy vs reference-type class aliasing

```csharp
using System;
struct Pt { public int X; }
class Box { public int X; }
class Program {
    static void Main() {
        Pt p1 = new Pt { X = 1 }; Pt p2 = p1; p2.X = 9;
        Box b1 = new Box { X = 1 }; Box b2 = b1; b2.X = 9;
        Console.WriteLine(p1.X + " " + b1.X);
    }
}
```

### `rs-wrapping-ops-1` via `rust-c` (rust-c, `boundary_int`)

- **Detail:** `rc 0->0 stdout expected='4 255 128 3855\n0123456789abcdef\n' actual='4 255 128 3855\n81985529216486895\n'`
- **Description:** wrapping/saturating arithmetic, rotate_left, swap_bytes, {:016x} formatting

```rust
fn main() {
    let x: u8 = 250; let y: u8 = 10;
    println!("{} {} {} {}", x.wrapping_add(y), x.saturating_add(y), 1u8.rotate_left(7), 0x0f0fu16.swap_bytes());
    println!("{:016x}", 0x0123456789abcdefu64);
}
```

### `rs-wrapping-ops-1` via `rust-cpp` (rust-cpp, `boundary_int`)

- **Detail:** `rc 0->0 stdout expected='4 255 128 3855\n0123456789abcdef\n' actual='4 255 128 3855\n81985529216486895\n'`
- **Description:** wrapping/saturating arithmetic, rotate_left, swap_bytes, {:016x} formatting

```rust
fn main() {
    let x: u8 = 250; let y: u8 = 10;
    println!("{} {} {} {}", x.wrapping_add(y), x.saturating_add(y), 1u8.rotate_left(7), 0x0f0fu16.swap_bytes());
    println!("{:016x}", 0x0123456789abcdefu64);
}
```

### `rs-vec-copy-vs-mut-1` via `rust-java` (rust-java, `scoping_aliasing`)

- **Detail:** `rc 0->0 stdout expected='2 3 true\n' actual='2 3 false\n'`
- **Description:** Vec clone independence and structural equality

```rust
fn main() {
    let a = vec![1, 2]; let mut b = a.clone(); b.push(3);
    println!("{} {} {}", a.len(), b.len(), a == vec![1, 2]);
}
```

### `py-int-bounds-1` via `py-migrate` (python-c, `boundary_int`)

- **Detail:** `rc 0->1 stdout expected='-2147483648 2147483647 -9223372036854775808 9223372036854775807 2147483648 4294967296 -1 9223372036854775808\n36893488147419103232\n' actual='' stderr='integer overflow'`
- **Description:** i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift

```python
a = -2147483648
b = 2147483647
c = -9223372036854775808
d = 9223372036854775807
print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))
print((1 << 65))
```

### `py-int-underscore-1` via `py-migrate` (python-c, `boundary_int`)

- **Detail:** `rc 0->1 stdout expected='10 12.0 9223372036854775808\n' actual='' stderr='integer overflow'`
- **Description:** numeric underscore parsing and arbitrary-precision abs(INT64_MIN)

```python
print(int('1_0'), float('1_2.0'), abs(-9223372036854775808))
```

### `py-float-negpow-1` via `py-migrate` (python-c, `float_edge`)

- **Detail:** `rc 0->1 stdout expected='0.5 -2 4 1000000000000000019884624838656\n' actual='' stderr='integer overflow'`
- **Description:** negative integer power -> float, banker rounding, bigint from float

```python
print(2 ** -1, round(-2.5), round(3.5), int(1e30))
```

### `py-int-bounds-1` via `py-migrate` (python-cpp, `boundary_int`)

- **Detail:** `rc 0->3 stdout expected='-2147483648 2147483647 -9223372036854775808 9223372036854775807 2147483648 4294967296 -1 9223372036854775808\n36893488147419103232\n' actual='' stderr='  what():  integer overflow'`
- **Description:** i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift

```python
a = -2147483648
b = 2147483647
c = -9223372036854775808
d = 9223372036854775807
print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))
print((1 << 65))
```

### `py-float-edge-1` via `py-migrate` (python-cpp, `float_edge`)

- **Detail:** `rc 0->3 stdout expected='-0.0 -1.0 True True\n2 -2 16777217.0\n' actual='' stderr='  what():  division by zero'`
- **Description:** -0.0 sign, Inf/NaN, ties-to-even rounding at 2.5/-1.5, 2^24 float

```python
import math
nz = -0.0
inf = float('inf')
nan = float('nan')
print(nz, math.copysign(1.0, nz), inf > 1e300, math.isnan(nan))
print(round(2.5), round(-1.5), float(16777216) + 1.0)
```

### `py-int-underscore-1` via `py-migrate` (python-cpp, `boundary_int`)

- **Detail:** `rc 0->3 stdout expected='10 12.0 9223372036854775808\n' actual='' stderr='  what():  integer overflow'`
- **Description:** numeric underscore parsing and arbitrary-precision abs(INT64_MIN)

```python
print(int('1_0'), float('1_2.0'), abs(-9223372036854775808))
```

### `py-float-negpow-1` via `py-migrate` (python-cpp, `float_edge`)

- **Detail:** `rc 0->3 stdout expected='0.5 -2 4 1000000000000000019884624838656\n' actual='' stderr='  what():  integer overflow'`
- **Description:** negative integer power -> float, banker rounding, bigint from float

```python
print(2 ** -1, round(-2.5), round(3.5), int(1e30))
```

### `py-int-bounds-1` via `py-migrate` (python-java, `boundary_int`)

- **Detail:** `rc 0->1 stdout expected='-2147483648 2147483647 -9223372036854775808 9223372036854775807 2147483648 4294967296 -1 9223372036854775808\n36893488147419103232\n' actual='' stderr='\tat Main.main(Main.java:186)'`
- **Description:** i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift

```python
a = -2147483648
b = 2147483647
c = -9223372036854775808
d = 9223372036854775807
print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))
print((1 << 65))
```

### `py-int-underscore-1` via `py-migrate` (python-java, `boundary_int`)

- **Detail:** `rc 0->1 stdout expected='10 12.0 9223372036854775808\n' actual='' stderr='\tat Main.main(Main.java:167)'`
- **Description:** numeric underscore parsing and arbitrary-precision abs(INT64_MIN)

```python
print(int('1_0'), float('1_2.0'), abs(-9223372036854775808))
```

### `py-float-negpow-1` via `py-migrate` (python-java, `float_edge`)

- **Detail:** `rc 0->1 stdout expected='0.5 -2 4 1000000000000000019884624838656\n' actual='' stderr='\tat Main.main(Main.java:183)'`
- **Description:** negative integer power -> float, banker rounding, bigint from float

```python
print(2 ** -1, round(-2.5), round(3.5), int(1e30))
```

### `py-int-bounds-1` via `py-migrate` (python-rust, `boundary_int`)

- **Detail:** `rc 0->101 stdout expected='-2147483648 2147483647 -9223372036854775808 9223372036854775807 2147483648 4294967296 -1 9223372036854775808\n36893488147419103232\n' actual='' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace'`
- **Description:** i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift

```python
a = -2147483648
b = 2147483647
c = -9223372036854775808
d = 9223372036854775807
print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))
print((1 << 65))
```

### `py-unicode-1` via `py-migrate` (python-rust, `unicode`)

- **Detail:** `rc 0->101 stdout expected="5 SS 2\nTrue True ['a', 'b'] 3\n" actual='5 SS 2\n' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace'`
- **Description:** non-ASCII case expansion, Unicode digit/alpha, NBSP split, embedded NUL

```python
s = 'ßé²\u00a0😀'
print(len(s), 'ß'.upper(), len('ß'.upper()))
print('²'.isdigit(), 'é'.isalpha(), 'a\u00a0b'.split(), len('a\x00b'))
```

### `py-int-underscore-1` via `py-migrate` (python-rust, `boundary_int`)

- **Detail:** `rc 0->101 stdout expected='10 12.0 9223372036854775808\n' actual='' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace'`
- **Description:** numeric underscore parsing and arbitrary-precision abs(INT64_MIN)

```python
print(int('1_0'), float('1_2.0'), abs(-9223372036854775808))
```

### `py-float-negpow-1` via `py-migrate` (python-rust, `float_edge`)

- **Detail:** `rc 0->101 stdout expected='0.5 -2 4 1000000000000000019884624838656\n' actual='' stderr='note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace'`
- **Description:** negative integer power -> float, banker rounding, bigint from float

```python
print(2 ** -1, round(-2.5), round(3.5), int(1e30))
```

### `py-int-bounds-1` via `py-migrate` (python-csharp, `boundary_int`)

- **Detail:** `rc 0->3762504530 stdout expected='-2147483648 2147483647 -9223372036854775808 9223372036854775807 2147483648 4294967296 -1 9223372036854775808\n36893488147419103232\n' actual='' stderr='   at Program.Main(String[] args)'`
- **Description:** i32/i64 MIN/MAX, shift-by-width, and arbitrary-precision shift

```python
a = -2147483648
b = 2147483647
c = -9223372036854775808
d = 9223372036854775807
print(a, b, c, d, 1 << 31, 1 << 32, (c >> 63), abs(c))
print((1 << 65))
```

### `py-int-underscore-1` via `py-migrate` (python-csharp, `boundary_int`)

- **Detail:** `rc 0->3762504530 stdout expected='10 12.0 9223372036854775808\n' actual='' stderr='   at Program.Main(String[] args)'`
- **Description:** numeric underscore parsing and arbitrary-precision abs(INT64_MIN)

```python
print(int('1_0'), float('1_2.0'), abs(-9223372036854775808))
```

### `py-float-negpow-1` via `py-migrate` (python-csharp, `float_edge`)

- **Detail:** `rc 0->3762504530 stdout expected='0.5 -2 4 1000000000000000019884624838656\n' actual='' stderr='   at Program.Main(String[] args)'`
- **Description:** negative integer power -> float, banker rounding, bigint from float

```python
print(2 ** -1, round(-2.5), round(3.5), int(1e30))
```

### `py-unicode-1` via `py-migrate` (python-javascript, `unicode`)

- **Detail:** `rc 0->1 stdout expected="5 SS 2\nTrue True ['a', 'b'] 3\n" actual='5 SS 2\n' stderr='Node.js v22.16.0'`
- **Description:** non-ASCII case expansion, Unicode digit/alpha, NBSP split, embedded NUL

```python
s = 'ßé²\u00a0😀'
print(len(s), 'ß'.upper(), len('ß'.upper()))
print('²'.isdigit(), 'é'.isalpha(), 'a\u00a0b'.split(), len('a\x00b'))
```

### `py-unicode-1` via `py-migrate` (python-typescript, `unicode`)

- **Detail:** `rc 0->1 stdout expected="5 SS 2\nTrue True ['a', 'b'] 3\n" actual='5 SS 2\n' stderr='Node.js v22.16.0'`
- **Description:** non-ASCII case expansion, Unicode digit/alpha, NBSP split, embedded NUL

```python
s = 'ßé²\u00a0😀'
print(len(s), 'ß'.upper(), len('ß'.upper()))
print('²'.isdigit(), 'é'.isalpha(), 'a\u00a0b'.split(), len('a\x00b'))
```

