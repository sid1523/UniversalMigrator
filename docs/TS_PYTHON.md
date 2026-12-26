# TypeScript / JavaScript to Python (`umig ts-python`)

`umig ts-python` is a compiler-backed migration route from TypeScript and ES-module JavaScript to Python 3.12+ using the real TypeScript compiler API (`ts.createProgram` + `program.getTypeChecker()`) and a zero-dependency JS runtime (`compiler_pipeline/ts_python/runtime/js_rt.py`).

## Use it

```sh
# Translate TypeScript or JavaScript ES modules to Python 3.12+
umig ts-python src/ --entry src/app.ts --out out

# Translate and differentially compare Node.js vs generated Python output
umig ts-python src/app.ts --out out --compare --trusted
```

Requirements:
- Node.js on `PATH`.
- TypeScript compiler API (`npm install --global typescript` or `UMIG_TYPESCRIPT=/path/to/typescript.js`).
- Python 3.12+.

`--compare` executes both Node.js and generated Python directly on the host and requires `--trusted`. Output directories must be new and empty.

## What it handles

- **Real `ts.createProgram` + `TypeChecker`:** resolves relative ES module imports/exports, erases interfaces/type aliases/generics/type assertions, and uses inferred types to distinguish numeric `+` from string concatenation.
- **Full IEEE-754 numeric model:** real floats and integers (no integer-only restriction), `NaN`/`Infinity`/`-0`, `Math.round` (ties toward +∞), `toFixed`, `parseInt`/`parseFloat`, 32-bit bitwise ops (`|`, `&`, `^`, `<<`, `>>`, `>>>`).
- **Modern TS/JS language features:** classes, constructors with parameter properties (`public`/`private`/`protected`/`readonly`), inheritance, getters/setters, static members, `#private` fields, numeric/string enums, destructuring (object/array, defaults, rest), spread, optional chaining (`?.`), nullish coalescing (`??`), logical assignment (`??=`), template literals, `switch` with fallthrough, `try`/`catch`/`finally`, and labeled `break`/`continue`.
- **Async/await & Promises:** `async`/`await`, `Promise.resolve`, `Promise.reject`, `Promise.all`, and `.then(...)` executed deterministically via a pure-Python coroutine driver (`_drive_coro`) without requiring OS socketpairs.
- **Core JS & Node.js runtime (`js_rt.py`):** `UNDEFINED` sentinel, `JSObj`, `JSArray` (including ES2022 `at`, `findLast`, `findLastIndex`, `toSorted`, `toReversed`, `reduceRight`), `JSMap`, `JSSet`, `JSRegExp`, `JSJSON`, `JSMath`, `JSObject`, `JSNumber` (`toString(radix)`, `toPrecision`, `toExponential`), `Date`/`Date.UTC`/`toISOString`, `URL`/`URLSearchParams`, `TextEncoder`/`TextDecoder`, `Buffer`/`Uint8Array` (hex/base64/BE/LE), `node:crypto` (`createHash`, `createHmac`), `node:path` (`path.posix.*`), `String.fromCharCode`/`fromCodePoint`/`codePointAt`/`normalize`/`at`, and `JSError` hierarchy. Mapping table stored in `validation/library_mappings/typescript_to_python.json` (26 rows).

## Contracts & Traps

- TypeScript syntactic errors stop before publication (`status: "source_error"`, exit `2`).
- Unsupported TS/JS constructs stop with `file:line: reason` (`status: "rejected"`, exit `1`).
- Unmapped Node.js globals (such as `process.*` or `require(...)`) emit `js_rt._trap("...")`, exiting with code `70` when reached, and are recorded in `report.json["traps"]` (`schema: "ts-python-v1"`, `proof: false`).

## Measured results

Windows 11, Node.js v22.16.0, TypeScript compiler API, Python 3.13.14 (`test_ts_python_route.py`):
- **9 / 9 passed live** (`tested-only` differential Node vs Python): floats/`Math.round`/`toFixed`/`parseInt`/`parseFloat`, multi-file TS modules/classes/enums/generics/`?.`/`??`/destructuring/`JSON.stringify`, `async`/`await` + `Promise.all` + `.then()`, `Map`/`Set`/`RegExp`/`switch` fallthrough/`try`-`catch`-`finally`, `Date` + `URL` + `URLSearchParams`, `TextEncoder`/`TextDecoder` + `Buffer` + `node:crypto` + `node:path`, ES2022 `Array`/`String`/`Number`, exit-70 trap on `process.version`, and `source_error` refusal.
