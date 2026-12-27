# Python 3 to Java 17 (`umig python-java`)

`umig python-java` is the dedicated compiler-backed route for translating Python 3 programs and multi-file projects to standalone Java 17 (`Main.java`).

It is a thin route on `compiler_pipeline/routes/engine_route.py` that reuses `compiler_pipeline/py_target/` (AST desugaring and UIR+LIR lowering), `universal_migrator/uir/`, and `compiler_pipeline/lir_emit/java_emit.py` (`JavaEmitter`), adding `compiler_pipeline/python_java/diagnostics.py` so refusals always carry an original `<file>:<line>:` location. `umig py-migrate --to java` runs through the exact same lowering and harness code (keeping its `py-target-v1` schema).

## Contract

- **Source gate:** CPython `ast.parse` + `compile(..., mode="exec")` (`status: "source_error"` with `<file>:<line>:<col>` on syntax errors).
- **Pre-pass & lowering:** `compiler_pipeline/py_target/desugar.py` followed by UIR + `umig-lir-v1` + `JavaEmitter` (`status: "rejected"` with `<file>:<line>:` reason for unsupported constructs).
- **Build gate:** `javac --release 17 -encoding UTF-8 -proc:none Main.java` using the resolved JDK 17+ `javac_binary()` (`status: "compiled"`).
- **Differential gate (`--compare --trusted`):** runs CPython and the compiled JVM class via `java_binary()` in isolated temporary directories and compares exit code, stdout, and stderr (`status: "tested-only"`).
- **Report schema:** `python-java-v1` with `proof: false`.

## Usage

```sh
# Translate, compile, and compare against CPython
umig python-java app.py --out out_java --compare --trusted

# Multi-file local import project (entry file first)
umig python-java app.py helper.py models.py --out out_java --compare --trusted

# Library mode (no main())
umig python-java mathmod.py --library --out out_lib

# Generate without invoking javac
umig python-java app.py --out out_java --no-build

# Seeded random differential suite
umig python-java --random 0:20 --trusted
```

## Generated Artifacts

- `Main.java` — standalone Java 17 source containing the compact runtime helpers, translated classes/functions, and `main`.
- `report.json` — `python-java-v1` status, frontend, counts, errors, and optional differential digest (`proof: false`).

## Supported Python 3 Subset & Runtime Semantics

- **Core language & control flow:** classes (reference-identity equality matching Python), `@dataclass` (trailing defaults, value-based `__eq__`, `@dataclass(order=True)` lexicographic comparisons), `Enum`/`IntEnum` `.value`, `match`/`case`, walrus `:=`, nested `def` and local `lambda` lifting, tuple returns (via synthesized `@dataclass`), `for`/`while`, comprehensions (list, dict, set, generator expressions in `sum`/`any`/`all`/`join`), `list(range(...))`, and `reversed(xs)` in loops and `list(reversed(xs))`.
- **Exceptions & `finally`:** typed `_UmError` dispatch for `ValueError`, `KeyError`, `IndexError`, `ZeroDivisionError`, and `OverflowError` across `int(s)`, `int(s, base)`, `float(s)`, `d[k]`, `xs[i]`, `xs.pop()`, `//`, and `%` (including `Long.MIN_VALUE // -1` overflow guard). `try ... finally` preserves evaluation order of `return expr` before running `finally`, and refuses `break`/`continue` jumping out of `try` with `file:line`.
- **Formatting & strings:** f-strings (width, alignment `<`/`>`/`^`, sign `+`/` `, `,` grouping, `:0Nd`, `:x`/`:X`/`:b`/`:o`, `:.Nf`, `Long.MIN_VALUE` safe formatting, `!s`, and debug `f"{x=}"` for literals and known scalar types), literal `str.format(...)` templates (`{}`, `{0}`, `{name}`, format specs, `{{`/`}}`), `center`, `ljust`, `rjust`, `swapcase` (ASCII-checked), `expandtabs`, `rindex`, `partition`, `rpartition`, `removeprefix`, `removesuffix`, `zfill`, `capitalize`, `title`, `splitlines`.
- **Builtins, collections, and math:** `bin`, `oct`, `hex`, `divmod`, `pow(a, b, mod)` (with 64-bit safe modulus check), `int.bit_length`, `int.bit_count`, `dict` (`get`, `setdefault`, `update`, `pop`, `copy`, `keys`, `values`, `items`), `set` operations lowered to `dict[K, bool]`, `sorted(..., key=..., reverse=...)`, `list.sort`, `bytes.hex(sep)`, and `math` helpers (`factorial`, `isclose`, `copysign`, `radians`, `degrees`, `trunc`, `prod`, `comb`, `perm`, `hypot`, `gcd`, `lcm`, `isqrt`).
- **Method-name disambiguation:** user class methods (e.g. `DSU.find`) are not hijacked into string intrinsics (`str_find`), while `str.find` continues to work in the same file.
- **Multi-file projects:** local imports and cross-module `@dataclass`/helper definitions (including `__init__` field type propagation for list comprehensions and `[0] * n`).

## Refusals (Fail-Closed with `file:line`)

Unsupported constructs are refused rather than guessed, including arbitrary `eval`/`exec`, unsupported format specifiers (e.g. `:#x`), indexing tuples or untyped `Any` values (e.g. `list[tuple[...]]`), `break`/`continue` exiting `try ... finally`, missing required dataclass constructor arguments, non-ASCII `swapcase`, and 64-bit-overflowing `factorial(>20)` or `pow_mod` moduli.

## Differential Verification Results

| Suite | First Run | Final Run | Notes |
| --- | --- | --- | --- |
| `benchmarks/unseen` (4 programs) | 4/4 | 4/4 | `ledger.py`, `lru.py`, `primes.py`, `stats.py` |
| `benchmarks/python_java_new` (10 programs) | 3/10 (4 rejected, 3 javac errors, 0 wrong output) | 10/10 | Fixed empty `{}` key type, `dict.copy`/`update`, dataclass defaults/`__eq__`, integer `+`/`,` format specs, `pow(a,b,mod)`, non-void bare return, typed `ValueError`/`KeyError`/`ZeroDivisionError` |
| `benchmarks/python_java_suite` (10 harder programs) | 4/10 (3 rejected, 3 javac errors, 0 wrong output) | 10/10 | Fixed `f"{x=}"`, `math.prod`, user `.find()` vs `str_find`, `list(range(n))`, `__init__` field inference, `@dataclass(order=True)`, definite-exit bare return omission, tuple indexing refusal, dead duplicate removal in `dijkstra_graph.py` |

## Integration

- `umig strangle-plan` reports `umig python-java / umig py-migrate --to java` for `("python", "java")`.
- `umig strangle-run` invokes `compiler_pipeline.python_java.migrate(..., build=True, library=True)` for Python-to-Java steps.
- `umig doctor` reports readiness under `capabilities.python_java` (requires Python >= 3.12 and JDK 17+).
- `compiler_pipeline/flagship_cert.py` accepts `python-java-v1` reports (`javac`, `java` toolchains) for Ed25519 certificate manifests via `umig sign-cert` / `umig verify-cert`.
