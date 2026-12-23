# What "Refused" Means (Draft)

Universal Migrator follows one core rule (`README.md`, `docs/JAVA_CSHARP.md`, `docs/UNIVERSAL.md`): **if equivalent behavior is not certain, it refuses by name or stops loudly instead of guessing.** A refusal is an intentional stop, not a crash or silent fallback.

## Three Ways a Migration Can Stop

### 1. Strict default CLI rejects unmodelled routes or constructs

When run without `--universal` or `--legacy-portable`, the default CLI refuses any language pair or construct outside the strict compiler-backed scalar subset and writes no output.

Verified command (exit code `2`):

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py examples/uir_project/pricing.py .tmp/docs_demo/strict_out.rs --from python --to rust
```

Verbatim stderr:

```text
migration rejected: SEMANTIC_PATH_UNAVAILABLE: no strict lowering for this mode; use native scalar/flow for supported systems functions or explicitly opt into --universal or --legacy-portable
```

You can inspect any diagnostic code with `explain` (see [COMMANDS.md](COMMANDS.md#explain-a-diagnostic-code)).

### 2. `umig universal` refuses unsupported syntax, semantics, or ambiguous names

Before emitting code, `umig universal` stops with exit code `2` and leaves existing outputs unchanged when it hits constructs it does not model (`docs/UNIVERSAL.md`). Examples include sets, `sort(key=...)`, decimal places in f-strings, unmapped library calls, mutable aliasing required by C/C++/Rust, integer overflow on 64-bit C++/Rust, or non-ASCII text indexing when source and target count positions differently.

**Verified refusal — unsupported language construct** (`refuse_set.py` containing `s = {1, 2}\nprint(len(s))\n`):

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py universal .tmp/docs_demo/refuse_set.py --to rust -o .tmp/docs_demo/refuse_set.rs
```

Exit code `2`, verbatim stderr:

```text
universal migration rejected: refuse_set:1:5: unsupported Python Set
```

**Verified refusal — misspelled identifier without `--allow-corrections`** (`refuse_typo.py` calling `mutliply(21)` when `multiply` is defined):

```powershell
<home>\AppData\Local\Programs\Python\Python313\python.exe migrator.py universal .tmp/docs_demo/refuse_typo.py --to rust -o .tmp/docs_demo/refuse_typo.rs
```

Exit code `2`, verbatim stderr:

```text
universal migration rejected: refuse_typo:4 unresolved function 'mutliply', did you mean 'multiply'? Use --allow-corrections to opt in
```

*(From `docs/UNIVERSAL.md`: from v0.16, identifier corrections are off by default. Passing `--allow-corrections --report report.json` opts in and records each `identifier_correction` entry under `resolutions`. Corrections are unverified guesses about intent.)*

**Pre-publication `--check` refusal (`docs/UNIVERSAL.md`):** If `--check` is passed and the target compiler is missing, times out, or reports an error, the output is withheld and not published. Outputs are also protected against overwriting by default (`--force` permits replacing regular files and reports).

**Contract / verification refusal (`docs/UNIVERSAL.md`):** With `--verify-uir` or `--contracts FILE` (requires `.[smt]`), a counterexample, unsupported operation, solver timeout, or inconclusive answer stops publication.

### 3. `umig java-csharp` compile-time refusal and runtime traps (`docs/JAVA_CSHARP.md`)

- **Unsupported user code is a compile-time error:** Every reason is listed with file and line, and nothing is written.
- **Unimplemented Java library members are runtime traps:** The generated C# program stops with **exit code `70`** and prints the name of the missing member, even inside `catch (Throwable)`. `report.json` lists every trap in the output. There is no silent substitute.
- **Explicit opt-in flags (`docs/JAVA_CSHARP.md`):**
  - `--accept CLASS#MEMBER` marks a Java runtime member you agree to lose; reaching it still stops the program.
  - `--keep CLASS#MEMBER` forces translating a Java runtime member reached only by reflection.

## What Verification Labels Mean

- **`fidelity: unverified`:** Always retained in `umig universal` reports, even when `--check` or `--verify-uir` passes (`docs/UNIVERSAL.md`).
- **`tested-only`, `mismatch`, `unverified` (`umig java-csharp --compare`):** Every method of yours gets one of those labels; nothing is called `proved` (`docs/JAVA_CSHARP.md`).
