# Python 3 to Java 17 (`umig python-java`)

`umig python-java` is the dedicated compiler-backed route for translating Python 3 programs and multi-file projects to standalone Java 17 (`Main.java`).

It is a thin route on `compiler_pipeline/routes/engine_route.py` that reuses `compiler_pipeline/py_target/` (AST desugaring and UIR+LIR lowering), `universal_migrator/uir/`, and `compiler_pipeline/lir_emit/java_emit.py` (`JavaEmitter`). `umig py-migrate --to java` runs through the exact same lowering and harness code (keeping its `py-target-v1` schema).

## Contract

- **Source gate:** CPython `ast.parse` + `compile(..., mode="exec")` (`status: "source_error"` on syntax errors).
- **Pre-pass & lowering:** `compiler_pipeline/py_target/desugar.py` followed by UIR + `umig-lir-v1` + `JavaEmitter` (`status: "rejected"` with a `file:line` reason for unsupported constructs).
- **Build gate:** `javac --release 17 -encoding UTF-8 -proc:none Main.java` using the resolved JDK 17+ `javac_binary()` (`status: "compiled"`).
- **Differential gate (`--compare --trusted`):** runs CPython and the compiled JVM class via `java_binary()` in isolated temporary directories and compares exit code, stdout, and stderr (`status: "tested-only"`).
- **Report schema:** `python-java-v1` with `proof: false`.

## Usage

```sh
# Translate, compile, and compare against CPython
umig python-java app.py --out out_java --compare --trusted

# Multi-file local import project (entry file first)
umig python-java app.py helper.py --out out_java --compare --trusted

# Library mode (no main())
umig python-java mathmod.py --library --out out_lib

# Generate without invoking javac
umig python-java app.py --out out_java --no-build

# Seeded random differential suite
umig python-java --random 0:10 --trusted
```

## Generated Artifacts

- `Main.java` — standalone Java 17 source containing the compact runtime helpers, translated classes/functions, and `main`.
- `report.json` — `python-java-v1` status, frontend, counts, errors, and optional differential digest (`proof: false`).

## Supported Python 3 Subset & Refusals

The route reuses `py_target`'s desugarer (`match`/`case`, walrus `:=`, `set` operations lowered to `dict[K, bool]`, `try`/`finally`, nested `def`/local `lambda`, `Enum`/`IntEnum` `.value`, tuple returns via synthesized `@dataclass`, and pure-Python `str`/`math`/`bytes.hex(sep)`/`json.dumps` helpers) plus UIR's typed Python subset (classes, dataclasses, lists, dicts, sorting, comprehensions, exceptions, f-strings, recursion, integer/float arithmetic).

Unsupported dynamic constructs (e.g. arbitrary runtime `eval`/`exec`, unmodeled stdlib imports, untyped dynamic patterns) are refused at translation time rather than guessed, and reported as `status: "rejected"`.

## Integration

- `umig strangle-plan` reports `umig python-java / umig py-migrate --to java` for `("python", "java")`.
- `umig strangle-run` invokes `compiler_pipeline.python_java.migrate(..., build=True, library=True)` for Python-to-Java steps.
- `umig doctor` reports readiness under `capabilities.python_java` (requires Python >= 3.12 and JDK 17+).
- `compiler_pipeline/flagship_cert.py` accepts `python-java-v1` reports (`javac`, `java` toolchains) for Ed25519 certificate manifests via `umig sign-cert` / `umig verify-cert`.
