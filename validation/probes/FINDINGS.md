# Universal Migrator differential probes

Testing resumed after an earlier low-disk stop. The totals combine both runs and include only completed matrices.

Base commit 68a7bbe. Ran 117 distinct source programs against the other seven installed languages, for 819 source–target pairs. Each source ran first with compiler_pipeline.oracle.observe_program. Each migration used migrate_source with use_cache=False and default optimization. I reran the source and each reported failing direction twice, including migration and execution where possible. Counts exclude reruns.

| Source | Matched stdout | Both failed | ValueError | Wrong | Migrator crash | Build failure | Target crash | Harness error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| java | 56 | 5 | 33 | 11 | 0 | 0 | 0 | 0 |
| python | 211 | 28 | 116 | 125 | 14 | 17 | 28 | 0 |
| rust | 12 | 0 | 25 | 12 | 0 | 0 | 0 | 0 |
| csharp | 26 | 15 | 8 | 26 | 0 | 2 | 0 | 0 |
| javascript | 10 | 0 | 28 | 10 | 0 | 1 | 0 | 0 |
| Total | 315 | 48 | 210 | 184 | 14 | 20 | 28 | 0 |

By program, 43 had wrong output, 7 had only lower-priority failures among their discrepancies, 51 agreed on all accepted targets (including both failing), and 16 were refused everywhere.

Outputs use JSON string notation. A successful target when the source failed counts as wrong. Both failing counts as agreement for runtime failures. Target compilation errors are separate. Paths below omit the common prefixes universal_migrator/uir/ for frontends and compiler_pipeline/lir_emit/ for emitters. Locations are likely causes based on code inspection. Results apply to this Windows toolchain. Only reproducing sources are included.

## Ten highest-priority cases

Ranked by potential for silent data loss, changed control flow and affected targets. The numbered entries below give the source, observed outputs and likely code locations for all 40 causes.

1. [List mutation](cases/python_mutate.py) skips appended work on all seven targets.
2. [Rust block scope](cases/rust_shadow.rs) silently replaces the outer variable on all seven.
3. [Unpacking](cases/python_unpackvar.py) drops excess data on all seven.
4. [Byte validation](cases/python_bytecast.py) silently changes 256 to zero on all seven.
5. [Type test](cases/python_type.py) takes the wrong branch for a float on all seven.
6. [Missing substring](cases/python_index.py) returns a usable negative index on all seven.
7. [Square root](cases/python_math.py) lets NaN propagate after a domain error on all seven.
8. [C# single precision](cases/csharp_float.cs) changes arithmetic at the binary32 precision limit on six.
9. [Java narrowing](cases/java_float.java) corrupts an out-of-range integer on four.
10. [Array identity](cases/csharp_array.cs) becomes content equality on three targets for both C# and JavaScript sources.

## Silent wrong output

### 1. [java_float.java](cases/java_float.java)

Expected `"2147483647\n"`. python, javascript, typescript printed `"1661992960\n"`. csharp printed `"0\n"`.

Java saturates an out-of-range double-to-int conversion. The targets narrow an integer conversion instead. Inspect the Cast branches of expr in python_emit.py, csharp_emit.py and ecma_emit.py.

### 2. [java_shift.java](cases/java_shift.java)

Expected `"1\n"`. c, cpp, javascript, typescript printed `"0\n"`.

Java masks an int shift distance with 31. The generated shift uses 32 directly before narrowing. Inspect closed.py settle_widths and the binary branches of expr in c_emit.py, cpp_emit.py and ecma_emit.py.

### 3. [python_map.py](cases/python_map.py)

Expected `"2\n"`. cpp printed `"1\n"`.

The duplicate key must retain the last value. cpp_emit.py _coerce_to_type constructs a std::map from an initializer list. This build kept the first value. C# dictionary initialization calls Add twice and throws.

### 4. [java_error.java](cases/java_error.java)

Expected exit 1 with `""`. c, cpp printed `"0\n"`.

Java raises ArithmeticException. The native targets returned normally. Inspect integer division in c_emit.py and cpp_emit.py expr for an absent zero-divisor check. Native behavior may vary by compiler.

### 5. [python_index.py](cases/python_index.py)

Expected exit 1 with `""`. c, cpp, java, rust, csharp, javascript, typescript printed `"-1\n"`.

Python raises ValueError for a missing substring. frontends/python_fe.py _call maps index to str_find through _STR_METHOD_MAP, turning the exception into a sentinel.

### 6. [java_round.java](cases/java_round.java)

Expected `"-1\n"`. python printed `"-2.0\n"`.

Math.round rounds a half toward positive infinity and returns an integer. python_emit.py emit_intrinsic uses float(round(x)), which rounds ties to even. See also frontends/java_fe.py map_member_call for the result type.

### 7. [python_replace.py](cases/python_replace.py)

Expected `"ba\n"`. java, rust, csharp, javascript, typescript printed `"bb\n"`.

The replacement count disappears. frontends/python_fe.py _call accepts three arguments but java_emit.py emit_intrinsic and the other successful backends perform unlimited replacement. C and C++ pass an extra argument to a fixed-arity helper.

### 8. [python_maxsplit.py](cases/python_maxsplit.py)

Expected `"2\n"`. c, cpp, java, rust, csharp printed `"3\n"`.

The split helpers receive only the receiver and separator, losing maxsplit. See java_emit.py emit_intrinsic and its counterparts. ecma_emit.py passes a BigInt limit to split, causing a runtime or type error.

### 9. [python_find.py](cases/python_find.py)

Expected `"2\n"`. java, rust, csharp printed `"0\n"`.

The search starts at zero despite the explicit offset. java_emit.py emit_intrinsic formats str_find with only two operands, as do the Rust and C# mappings. Check argument types in ecma_emit.py and helper arity in c_emit.py.

Related case [python_starts.py](cases/python_starts.py) expected `"True\n"`. java, rust, csharp printed `"False\n"`. The prefix check ignores the starting position. See java_emit.py emit_intrinsic and the str_starts templates, which use only the receiver and prefix.

### 10. [python_int.py](cases/python_int.py)

Expected `"36893488147419103232\n"`. c, cpp printed `"0\n"`. java, rust, csharp printed `"2\n"`.

Python retains all shifted bits. closed.py settle_widths permits a fixed-width left shift. Several targets mask 65 to 1. The observed native result may vary with the compiler.

### 11. [python_split.py](cases/python_split.py)

Expected `"2\n"`. c, cpp, java printed `"1\n"`.

A nonbreaking space must delimit words. The _um_str_split_ws helpers in c_emit.py and cpp_runtime.py use byte whitespace tests. java_emit.py uses a regular expression without Unicode whitespace mode.

### 12. [python_upper.py](cases/python_upper.py)

Expected `"2\n"`. c, cpp, csharp printed `"1\n"`.

Uppercasing sharp S expands it to SS. The _um_str_upper helpers in c_emit.py and cpp_runtime.py map individual bytes. csharp_emit.py emit_intrinsic uses ToUpperInvariant, which also missed the expansion here.

### 13. [python_digit.py](cases/python_digit.py)

Expected `"True\n"`. c, cpp printed `"False\n"`.

The _um_str_is_digit helpers in c_emit.py and cpp_runtime.py test individual UTF-8 bytes using isdigit, which misses superscript two. The same byte classification issue affects isalpha on accented letters.

Related case [python_alpha.py](cases/python_alpha.py) expected `"True\n"`. c, cpp printed `"False\n"`. The _um_str_is_alpha helpers in c_emit.py and cpp_runtime.py classify bytes rather than whole characters.

### 14. [python_whitespace.py](cases/python_whitespace.py)

Expected `"True\n"`. c, cpp, java printed `"False\n"`.

Python strips a nonbreaking space. c_emit.py and cpp_runtime.py _um_str_strip use byte tests and java_emit.py _um_str_strip uses trim(), which leaves this character intact.

### 15. [python_nul.py](cases/python_nul.py)

Expected `"a\u0000b\n"`. c, cpp printed `"a\n"`.

A zero byte terminates the printed string early. Inspect the literal branches in c_emit.py and cpp_emit.py expr and their use of NUL-terminated strings.

### 16. [python_mutate.py](cases/python_mutate.py)

Expected `"1\n2\n3\n"`. c, cpp, java, rust, csharp, javascript, typescript printed `"1\n2\n"`.

compiler_pipeline/lir.py from_uir → lower_stmts records list_len before entering a ForEach loop. Python list iteration sees the appended element.

### 17. [python_type.py](cases/python_type.py)

Expected `"False\n"`. c, cpp, java, rust, csharp, javascript, typescript printed `"True\n"`.

frontends/python_fe.py _call folds isinstance for a float as true when the requested type is int. This changes branch selection before emission.

### 18. [python_bytecast.py](cases/python_bytecast.py)

Expected exit 1 with `""`. c, cpp, java, rust, csharp, javascript, typescript printed `"0\n"`.

frontends/python_fe.py _call converts list literal elements to unsigned bytes with Cast. Python validates each element and raises ValueError for 256.

### 19. [python_encode.py](cases/python_encode.py)

Expected `"1\n"`. c, cpp, java, rust, csharp printed `"2\n"`.

frontends/python_fe.py _call drops the encoding argument when it emits str_to_bytes. The migrated text uses two UTF-8 bytes instead of one Latin-1 byte.

### 20. [python_abs.py](cases/python_abs.py)

Expected `"9223372036854775808\n"`. c, cpp, java printed `"-9223372036854775808\n"`.

The positive magnitude of the minimum signed 64-bit integer exceeds the target type. See java_emit.py emit_intrinsic (Math.abs) and the abs mappings in c_emit.py and cpp_emit.py. Native overflow results may depend on the toolchain.

### 21. [python_chrrange.py](cases/python_chrrange.py)

Expected exit 1 with `""`. c printed `"\n"`. cpp printed `"\u0000\n"`.

Python rejects code points above U+10FFFF. c_emit.py _um_str_from_char and cpp_emit.py emit_intrinsic narrow the argument to a byte without checking the Unicode range.

### 22. [python_ordrange.py](cases/python_ordrange.py)

Expected exit 1 with `""`. c, java, rust, csharp printed `"97\n"`.

Python requires exactly one character. The ord mappings in emit_intrinsic (for example java_emit.py codePointAt(0)) read the first character without checking the length.

### 23. [python_min.py](cases/python_min.py)

Expected `"1.5\n"`. c, rust printed `"1\n"`.

frontends/python_fe.py _call gives min the first operand's type. The mixed-number paths in c_emit.py and rust_emit.py emit_intrinsic truncate the smaller float to an integer.

### 24. [python_zero.py](cases/python_zero.py)

Expected exit 1 with `""`. c, java, rust, csharp, javascript, typescript printed `"inf\n"`.

The binary division paths in expr (for example java_emit.py) emit floating-point division without Python's zero-divisor check. Infinity reaches the output formatter. This differs from the native integer division case above.

### 25. [python_byteshex.py](cases/python_byteshex.py)

Expected `"41-42\n"`. c, cpp, java, rust, csharp printed `"4142\n"`.

frontends/python_fe.py _call lowers hex to bytes_to_hex with only the receiver. The requested separator never reaches the emitters.

### 26. [python_math.py](cases/python_math.py)

Expected exit 1 with `""`. c, cpp, java, rust, csharp, javascript, typescript printed `"nan\n"`.

frontends/python_fe.py _math_call creates a sqrt intrinsic without preserving Python's domain error. The target math libraries return NaN and the program exits successfully.

### 27. [rust_leading.rs](cases/rust_leading.rs)

Expected `"7\n"`. python, c, cpp, java, csharp printed `"63\n"`.

frontends/rust_fe.py map_member_call selects clz64 for u8. The extra 56 high bits are counted as leading zeros.

### 28. [rust_shadow.rs](cases/rust_shadow.rs)

Expected `"2\n1\n"`. python, c, cpp, java, csharp, javascript, typescript printed `"2\n2\n"`.

frontends/rust_fe.py _parse_rust_block extends the enclosing list with the inner statements. The inner binding then survives the closing brace.

### 29. [csharp_min.cs](cases/csharp_min.cs)

Expected exit 3762504530 with `""`. python, c, javascript, typescript printed `"2147483648\n"`. cpp, java printed `"-2147483648\n"`.

Math.Abs(int.MinValue) throws OverflowException. frontends/csharp_fe.py map_member_call maps it to generic abs without preserving the required exception. Some targets widen the result and others overflow.

### 30. [csharp_char.cs](cases/csharp_char.cs)

Expected `"True\n"`. python, c, cpp, java, rust printed `"False\n"`.

base.py emit_c_style_char_intrinsic and the char_is_digit templates in python_emit.py and rust_emit.py compare only against 48–57. C# accepts the Arabic-Indic digit three.

### 31. [csharp_float.cs](cases/csharp_float.cs)

Expected `"16777216\n"`. python, c, cpp, java, rust, javascript printed `"16777217\n"`.

frontends/csharp_fe.py try_parse_type reads float and Single as T_F64. On the installed C# runtime, binary32 addition at 2^24 rounds back to the original value. The widened result retains the extra unit.

### 32. [csharp_round.cs](cases/csharp_round.cs)

Expected `"2\n"`. c, cpp, java, rust, javascript, typescript printed `"3\n"`.

frontends/csharp_fe.py map_member_call maps Math.Round to generic round. C# defaults to ties-to-even, but these emitters rounded 2.5 upward. Inspect the round intrinsic mappings in java_emit.py and ecma_emit.py.

### 33. [csharp_array.cs](cases/csharp_array.cs)

Expected `"False\n"`. python, cpp, rust printed `"True\n"`.

The binary equality branches of expr in python_emit.py, cpp_emit.py and rust_emit.py compare container contents. C# compares array references. Distinct arrays with identical elements therefore compare incorrectly.

Related case [javascript_list.mjs](cases/javascript_list.mjs) expected `"false\n"`. python, cpp, rust printed `"true\n"`. The same loss of array identity changes strict equality in JavaScript.

### 34. [javascript_negative.mjs](cases/javascript_negative.mjs)

Expected `"-0\n"`. python, c, cpp, java, rust, csharp, typescript printed `"0\n"`.

frontends/ecma.cjs expr models the operand as an integer literal with unary minus. That representation loses the sign of negative zero before console.log can display it.

### 35. [python_unpackvar.py](cases/python_unpackvar.py)

Expected exit 1 with `""`. c, cpp, java, rust, csharp, javascript, typescript printed `"1\n"`.

frontends/python_fe.py _bind_target expands a nonliteral sequence into indexed reads without validating its length. A surplus element disappears instead of raising ValueError.

### 36. [python_divmod.py](cases/python_divmod.py)

Expected `"1.5\n"`. cpp printed `"1\n"`.

frontends/python_fe.py _assign hardcodes T_I64 for both divmod outputs. C++ loses the fractional remainder, even with two floating-point operands.

### 37. [python_decode.py](cases/python_decode.py)

Expected exit 1 with `""`. c, cpp, java, csharp printed `"�\n"`.

Python raises UnicodeDecodeError on invalid UTF-8. The _um_bytes_to_str helpers in c_emit.py and cpp_runtime.py copy bytes without validation. The oracle decodes malformed stdout with replacement, so the observed replacement character does not establish the raw bytes. Java and C# use replacement decoding.

### 38. [python_replaceempty.py](cases/python_replaceempty.py)

Expected `"axa\n"`. c, cpp printed `"x\n"`.

The _um_str_replace helpers in c_emit.py and cpp_runtime.py skip an empty search string. Python inserts the replacement at both boundaries of the one-character input.

### 39. [python_splitkw.py](cases/python_splitkw.py)

Expected `"1\n"`. c, cpp, java, rust, csharp, javascript, typescript printed `"2\n"`.

frontends/python_fe.py _call builds args from node.args only and returns str_split without binding node.keywords. The keyword maxsplit=0 disappears before emission on every target. The earlier positional maxsplit example reaches the emitters with its limit intact.

### 40. [python_floatint.py](cases/python_floatint.py)

Expected `"1000000000000000019884624838656\n"`. c, cpp, java, rust printed `"9223372036854775807\n"`. csharp printed `"0\n"`.

Python converts a finite float to an arbitrary-precision integer. frontends/python_fe.py _call emits Cast to T_I64 for int(float). The fixed-width targets lose the magnitude. The native results may vary by compiler.

## Migrator crashes

- [python_default.py](cases/python_default.py) (c, cpp, java, rust, csharp, javascript, typescript) expected `"3\n"`. All seven migrations raised KeyError('arg:a') before emission. Inspect frontends/python_fe.py _bind_args handling of an omitted mutable default and compiler_pipeline/lir.py _finalize_cfg_to_ssa, which assigns arg:a. The exact failing lookup is unconfirmed.
- [python_global.py](cases/python_global.py) (c, cpp, java, rust, csharp, javascript, typescript) expected `"1\n"`. The same KeyError('arg:a') as python_default.py occurs with a variable as the default. See frontends/python_fe.py _bind_args.

## Target build failures

- [python_replace.py](cases/python_replace.py) (c, cpp) expected `"ba\n"`. Too many arguments to the native replacement helper.
- [python_maxsplit.py](cases/python_maxsplit.py) (typescript) expected `"2\n"`. The split limit has the wrong numeric type for JavaScript and TypeScript.
- [python_find.py](cases/python_find.py) (c, typescript) expected `"2\n"`. C passes too many helper arguments. Check BigInt offsets in the ECMAScript targets.
- [python_starts.py](cases/python_starts.py) (c, cpp, typescript) expected `"True\n"`. Native helpers receive too many arguments. Check BigInt offsets in the ECMAScript targets.
- [python_bytes.py](cases/python_bytes.py) (c, cpp, csharp) expected `"1\n"`. frontends/python_fe.py _call emits bytes_copy for a list variable here. The generated helpers expect byte storage and reject a list of wider integers.
- [python_bool.py](cases/python_bool.py) (cpp, java, csharp) expected `"True\n"`. The Cast branches of expr in cpp_emit.py, java_emit.py and csharp_emit.py emit invalid direct conversions from string to Boolean.
- [python_chrrange.py](cases/python_chrrange.py) (csharp) expected exit 1 with `""`. C# compiler error CS0221 converting 1114112 to char.
- [python_min.py](cases/python_min.py) (typescript) expected `"1.5\n"`. TypeScript rejected a number argument where a bigint was expected.
- [csharp_float.cs](cases/csharp_float.cs) (typescript) expected `"16777216\n"`. TypeScript rejected assignment of a bigint to a number.
- [csharp_array.cs](cases/csharp_array.cs) (c) expected `"False\n"`. C rejected == on two _um_vec_i64 values.
- [javascript_list.mjs](cases/javascript_list.mjs) (c) expected `"false\n"`. C rejected == on two _um_vec_i64 values.
- [python_divmod.py](cases/python_divmod.py) (typescript) expected `"1.5\n"`. TypeScript rejected a number assigned to a bigint.

## Target runtime failures

- [python_map.py](cases/python_map.py) (csharp) expected `"2\n"`. Duplicate-key insertion throws in Dictionary.Add.
- [python_maxsplit.py](cases/python_maxsplit.py) (javascript) expected `"2\n"`. The split limit has the wrong numeric type for JavaScript and TypeScript.
- [python_find.py](cases/python_find.py) (javascript) expected `"2\n"`. C passes too many helper arguments. Check BigInt offsets in the ECMAScript targets.
- [python_starts.py](cases/python_starts.py) (javascript) expected `"True\n"`. Native helpers receive too many arguments. Check BigInt offsets in the ECMAScript targets.
- [python_pow.py](cases/python_pow.py) (c, cpp, java, rust, csharp, javascript, typescript) expected `"0.5\n"`. closed.py settle_operators routes two integers to _um_int_pow, which raises on a negative exponent even though the Python result is a float.
- [python_parse.py](cases/python_parse.py) (c, cpp, java, rust, csharp, javascript, typescript) expected `"10\n"`. All targets rejected the valid underscore separator at runtime. frontends/python_fe.py _call maps int(text) to str_to_int. The target parsers, including c_emit.py _um_text_int, do not implement Python's separator syntax.
- [python_abs.py](cases/python_abs.py) (rust, csharp) expected `"9223372036854775808\n"`. Negating the minimum signed 64-bit integer overflowed at runtime.
- [python_float.py](cases/python_float.py) (c, cpp, java, rust, csharp, javascript, typescript) expected `"12.0\n"`. The str_to_float path in frontends/python_fe.py _call delegates Python numeric text to parsers such as Double.parseDouble in java_emit.py emit_intrinsic. They reject underscores, like the earlier integer case.
- [python_replaceempty.py](cases/python_replaceempty.py) (csharp) expected `"axa\n"`. C# rejected an empty search string at runtime.

## Harness errors

None.
