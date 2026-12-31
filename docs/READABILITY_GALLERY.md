# Readability of the generated code

Ten fixed programs, migrated by the engine from before the cleanup work (`41ee1c4^`) and by v0.18, scored by the same script. Reproduce the right-hand numbers with `python ci/readability_score.py --compare-baseline validation/readability_baseline.json`; add `--keep DIR` to look at the programs.

| | Before | v0.18 | Change | v0.18 goal |
| --- | ---: | ---: | ---: | --- |
| Helper calls and casts | 286 | 244 | -15% | −35%: **missed** |
| Extra parentheses | 90 | 29 | -68% | none set |
| Unused imports | 344 | 3 | -99% | none set |
| Lines of migrated user code | 832 | 735 | -12% | none set |
| Lines of runtime and JDK code | 132082 | 25170 | -81% | −50% for `java-csharp`: met |

Earlier versions of this page reported larger drops in helper calls and user lines. Part of that was a change in how the scorer separates runtime code from user code, not better output. Both columns now use the same scorer.

`rust-c` and `csharp-java` have not improved. Most remaining helper calls are there because the target language behaves differently (`_i32` wraps like a Java `int`), so removing them needs a proof, not a cleanup.

## Before and after

`java-python`, `IntervalMerger.merge`:

```diff
-    def merge(input):
-        sorted_ = JList(input)
-        sorted_.sort(JComparator.comparingInt((lambda iv_1: iv_1.start)).thenComparingInt((lambda iv: iv.end)))
+    def merge(input_):
+        sorted_ = JList(input_)
+        sorted_.sort(_invoke(JComparator.comparingInt(lambda iv_1: iv_1.start), 'thenComparingInt', lambda iv: iv.end))
         out = JList()
         for cur in sorted_:
-            if ((out.isEmpty() or (out.get(_i32((out.size() - 1))).end < cur.start))):
+            if out.isEmpty() or out.get(_i32(out.size() - 1)).end < cur.start:
                 out.add_val(cur)
             else:
-                prev = out.get(_i32((out.size() - 1)))
-                out.set(_i32((out.size() - 1)), IntervalMerger_Interval._new(prev.start, JMath.max(prev.end, cur.end)))
+                prev = out.get(_i32(out.size() - 1))
+                out.set(_i32(out.size() - 1), IntervalMerger_Interval._new(prev.start, JMath.max(prev.end, cur.end)))
         return out
```

`ts-python`, `fromRoman`:

```diff
-        while js_truthy((rem >= val)):
+        while js_truthy(rem >= val):
             out = js_add(out, sym)
             rem = (js_num(rem) - js_num(val))
     return out
 
-def fromRoman(raw=UNDEFINED):
+def fromRoman(raw=UNDEFINED, *_js_extra):
     s = js_str(js_str(raw).strip()).upper()
     values = JSObj({"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000})
     total = 0
     i = 0
-    while js_truthy((i < js_get(s, 'length'))):
-        _brk_4 = False
-        try:
-            cur = js_get(values, js_get(s, i))
-            next = (js_get(values, js_get(s, (i + 1))) if js_truthy(((i + 1) < js_get(s, 'length'))) else 0)
-            if js_truthy((not js_truthy(cur))):
-                raise JSError(("invalid symbol: " + js_str(js_get(s, i))))
-            total = js_add(total, ((-js_num(cur)) if js_truthy((cur < next)) else cur))
-        finally:
-            if not _brk_4:
-                i = (js_num(i) + 1)
-    if js_truthy((not js_strict_eq(toRoman(total), s))):
-        raise JSError(("non-canonical roman: " + js_str(raw)))
+    while js_truthy(i < js_get(s, 'length')):
+        cur = js_get(values, js_get(s, i))
+        next = (js_get(values, js_get(s, (i + 1))) if js_truthy((i + 1) < js_get(s, 'length')) else 0)
+        if js_truthy(not js_truthy(cur)):
+            raise JSError("invalid symbol: " + js_str(js_get(s, i)))
+        total = js_add(total, ((-js_num(cur)) if js_truthy(cur < next) else cur))
+        i = (js_num(i) + 1)
+    if js_truthy(not js_strict_eq(toRoman(total), s)):
+        raise JSError("non-canonical roman: " + js_str(raw))
```

`c-rust`, the CRC table:

```diff
     let mut v_table: [u32; 256] = [0u32; 256];
     {
-        let mut v_i: u32 = (0i32 as u32);
-        'loop_0: while (v_i < 256u32) {
+        let mut v_i: u32 = 0u32;
+        'loop_0: while v_i < 256u32 {
             'step_0: {
                 let mut v_c: u32 = v_i;
                 {
                     let mut v_b: i32 = 0i32;
-                    'loop_1: while (v_b < 8i32) {
+                    'loop_1: while v_b < 8i32 {
                         'step_1: {
                             v_c = (if ((v_c & 1u32) != 0) { (3988292384u32 ^ (v_c >> 1i32)) } else { (v_c >> 1i32) });
                 v_table[((v_i as isize) as usize)] = v_c;
             }
-            v_i = (v_i).wrapping_add((1i32 as u32));
+            v_i = v_i.wrapping_add(1u32);
         }
     }
```

## Per program

| Program | Helper calls | Casts | Extra parentheses | Unused imports | User lines | Runtime lines |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `java-csharp/IntervalMerger` | 5 → 5 | 8 → 6 | 0 → 0 | 0 → 1 | 67 → 59 | 61616 → 10324 |
| `java-csharp/LruCache` | 3 → 3 | 2 → 2 | 0 → 0 | 0 → 0 | 92 → 84 | 61563 → 9675 |
| `java-python/IntervalMerger` | 27 → 14 | 0 → 0 | 20 → 0 | 109 → 0 | 82 → 56 | 2167 → 1054 |
| `java-python/LruCache` | 13 → 6 | 0 → 0 | 8 → 0 | 112 → 0 | 106 → 84 | 2167 → 822 |
| `ts-python/roman_numerals` | 37 → 37 | 0 → 0 | 13 → 0 | 60 → 0 | 58 → 41 | 1230 → 517 |
| `ts-python/event_scheduler` | 63 → 65 | 0 → 0 | 13 → 0 | 61 → 0 | 73 → 57 | 1230 → 481 |
| `c-rust/crc32_fnv` | 0 → 0 | 26 → 14 | 3 → 0 | 0 → 0 | 64 → 64 | 0 → 0 |
| `c-rust/ring_buffer` | 0 → 0 | 17 → 7 | 4 → 0 | 0 → 0 | 88 → 88 | 0 → 0 |
| `rust-c/siphash` | 26 → 26 | 48 → 48 | 15 → 15 | 0 → 0 | 80 → 80 | 1172 → 1201 |
| `csharp-java/StateMachine` | 11 → 11 | 0 → 0 | 14 → 14 | 2 → 2 | 122 → 122 | 937 → 946 |
| **Total** | **185 → 167** | **101 → 77** | **90 → 29** | **344 → 3** | **832 → 735** | **132082 → 25020** |

Helper calls, casts, parentheses and imports are counted in user code only.
