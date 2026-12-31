# TypeScript / JavaScript to Python (`umig ts-python`)

`umig ts-python` is a compiler-backed migration route from TypeScript and ES-module JavaScript to Python 3.12+ using the real TypeScript compiler API (`ts.createProgram` + `program.getTypeChecker()`) and a zero-dependency JS runtime (`compiler_pipeline/ts_python/runtime/js_rt.py`).

## Use it

```sh
# Translate TypeScript or JavaScript ES modules to Python 3.12+ (warm Node worker enabled by default)
umig ts-python src/ --entry src/app.ts --out out

# Disable persistent Node.js worker for one-shot debugging
umig ts-python src/ --entry src/app.ts --out out --no-daemon

# Translate and differentially compare Node.js vs generated Python output
umig ts-python src/app.ts --out out --compare --trusted
```

Requirements:
- Node.js on `PATH`.
- TypeScript compiler API (`npm install --global typescript` or `UMIG_TYPESCRIPT=/path/to/typescript.js`).
- Python 3.12+.

`--compare` executes both Node.js and generated Python directly on the host and requires `--trusted`. Output directories must be new and empty.

## Persistent Node.js Worker Daemon

`compiler_pipeline/routes/node_toolchain.py` provides a thread-safe persistent worker pool (`PersistentNodeWorker`, `node_worker_request`, `shutdown_node_workers`) running `ts_compiler.cjs --server <typescript.js>` over newline-delimited JSON:
- Loads `typescript.js` once per warm Node.js process and reuses it across sequential migrations (opt out with `use_daemon=False` or `--no-daemon`).
- Enforces per-request timeouts, bounded response sizes (4 MiB), stderr ring-buffer capture, hung-process kill + eviction, crash recovery on the next request, and `atexit` shutdown so no orphan `node` processes remain.

## What it handles

- **Real `ts.createProgram` + `TypeChecker`:** resolves relative ES module imports/exports, erases interfaces/type aliases/generics/type assertions, and uses inferred types to distinguish numeric `+` from string concatenation.
- **Full IEEE-754 numeric model:** real floats and integers (no integer-only restriction), `NaN`/`Infinity`/`-0`, `Math.round` (ties toward +∞), `toFixed`, `parseInt`/`parseFloat`, 32-bit bitwise ops (`|`, `&`, `^`, `<<`, `>>`, `>>>`).
- **Modern TS/JS language features:** classes, constructors with parameter properties (`public`/`private`/`protected`/`readonly`), inheritance with `super(...)` → `super().__init__(...)`, field declarations initialized before constructor bodies, compound/update assignments on object properties via `js_set`, getters/setters, static members, `#private` fields, numeric/string enums, `String(...)`/`Number(...)`/`Boolean(...)` coercions, destructuring (object/array, defaults, rest), spread, optional chaining (`?.`), nullish coalescing (`??`), logical assignment (`??=`), template literals, `switch` with fallthrough, `try`/`catch`/`finally`, and labeled `break`/`continue`.
- **Generators:** `function*`, generator methods, `*[Symbol.iterator]`, `yield*` and `next(value)`. A `yield` inside a larger expression, a returned value and async generators are refused.
- **`console.log`** writes nested arrays, objects, `Map`, `Set` and class instances the way Node.js does (line breaks, columns, `[Object]` below the third level). An object that contains itself stops with exit 70.
- **Async/await & Promises:** `async`/`await`, `Promise.resolve`, `Promise.reject`, `Promise.all`, and `.then(...)` executed deterministically via a pure-Python coroutine driver (`_drive_coro`) without requiring OS socketpairs.
- **Core JS & Node.js runtime (`js_rt.py`):** `UNDEFINED` sentinel, `JSObj`, `JSArray` (including ES2022 `at`, `findLast`, `findLastIndex`, `toSorted`, `toReversed`, `reduceRight`), `JSMap`, `JSSet`, `JSRegExp`, `JSJSON`, `JSMath`, `JSObject`, `JSNumber` (`toString(radix)`, `toPrecision`, `toExponential`), `Date`/`Date.UTC`/`toISOString`, `URL`/`URLSearchParams`, `TextEncoder`/`TextDecoder`, `Buffer`/`Uint8Array` (hex/base64/base64url/BE/LE), `node:crypto` (`createHash`, `createHmac`), `node:path` (`path.posix.*`), `String.fromCharCode`/`fromCodePoint`/`codePointAt`/`normalize`/`at`, and `JSError` hierarchy. Mapping table stored in `validation/library_mappings/typescript_to_python.json` (26 rows).

## Contracts & Traps

- TypeScript syntactic errors stop before publication (`status: "source_error"`, exit `2`).
- Unsupported TS/JS constructs stop with `file:line: reason` (`status: "rejected"`, exit `1`).
- Unmapped Node.js globals (such as `process.*` or `require(...)`) emit `js_rt._trap("...")`, exiting with code `70` when reached, and are recorded in `report.json["traps"]` (`schema: "ts-python-v1"`, `proof: false`).

## Text and regular expressions

- Strings are counted in UTF-16 units, as in JavaScript: `"😀".length` is 2 and `slice` can cut a surrogate pair.
- Regular expressions are rewritten for Python's `re`: `\d`, `\w` and `\b` stay ASCII, `$` matches only at the very end, named groups and the
  sticky and Unicode flags are supported; a replacement with a sticky expression stops with exit 70. In 4,000 random patterns, 4 differ from Node.js, all with `\B` between the halves of a surrogate pair.
- `localeCompare` orders printable ASCII text. Other text, a locale or options stop with exit 70.

## Measured results

Windows 11, Node.js v22.16.0, TypeScript compiler API, Python 3.13.14 (`tests/test_ts_python_route.py`):
- **13 / 13 passed live** (`tested-only` differential Node vs Python, plus worker reuse/timeout/crash recovery): floats/`Math.round`/`toFixed`/`parseInt`/`parseFloat`, multi-file TS modules/classes/enums/generics/`?.`/`??`/destructuring/`JSON.stringify`, `async`/`await` + `Promise.all` + `.then()`, `Map`/`Set`/`RegExp`/`switch` fallthrough/`try`-`catch`-`finally`, `Date` + `URL` + `URLSearchParams`, `TextEncoder`/`TextDecoder` + `Buffer` + `node:crypto` + `node:path`, ES2022 `Array`/`String`/`Number`, multi-file OOP library (`codec_lib`, 6 files / 7 classes, 0 traps), exit-70 trap on `process.version`, `source_error` refusal, warm worker PID reuse + shutdown, and hung/crashed worker eviction & recovery.
- **Warm daemon benchmark** (10 sequential migrations of `compiler_pipeline/ts_python/fixtures/codec_lib`, 6 files / 7 classes):
  - Cold (`use_daemon=False`): **21.07 s** (**2,107 ms/call**)
  - Warm (`use_daemon=True`): **9.18 s** (**918 ms/call**)
  - Speedup: **2.29×**
- **Flagship evidence labeling:** `benchmarks/real_codebases/flagship_verify.py --suite ts-codec-lib` records `source_kind: "multi-file-library"` (distinguished from `"cleanroom-core"` and `"upstream-repo"`), signs an Ed25519 certificate, and replays `umig verify-cert` (`verify_cert_ok: true`).
- **Real unmodified upstream npm packages (differentially checked vs. Node.js v22.16.0):**
  - `visionmedia/bytes.js` 3.1.2 (`index.js`): `status: "compiled"`, `traps: {}`, **94 / 94** cases matched Node.js.
  - `vercel/ms` 2.1.3 (`index.js`): `status: "compiled"`, `traps: {}`, **55 / 55** cases matched Node.js.
  - `npm/node-semver` 7.6.3 (`classes/semver.js`): `status: "compiled"` with honest exit-70 traps for CommonJS `require("../internal/...")`.
  - General compiler/runtime fixes added: parenthesized `(lambda _x: math.isnan/isfinite(...))` precedence, JS replacement pattern expansion (`$$`, `$&`, `` $` ``, `$'`, `$1`–`$99`, callable replacers), hoisted `function` declarations, hoisted multi-statement inline arrows/function expressions, CommonJS `module = JSObj({'exports': JSObj()})` prelude when `module` is referenced unbound, and polymorphic `js_slice`/`js_includes`/`js_index_of`/`js_at` dispatch for untyped JS.
