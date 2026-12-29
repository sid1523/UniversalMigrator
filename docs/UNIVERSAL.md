# Translating a project with Universal IR

Use `umig universal` to produce a standalone target source file. This experimental route does not require a cloud service. The default `umig` command retains its strict translation policy.

## Select the source boundary

| Input | Command |
|---|---|
| One application and its local dependencies | `umig universal examples/uir_project --entry app.py --to rust -o invoice.rs --check --report invoice.json` |
| An exported function and its helpers | `umig universal examples/uir_project/pricing.py --library --export total --to typescript -o pricing.ts --check` |
| A single source file | `umig universal Main.java --to python -o result.py --check` |
| Several explicit translation units | `umig universal a.c b.c --from c --to python -o merged.py --include-dir include` |
| Independent files mirrored under a new root | `umig universal sources --repo-tree --from python --to cpp -o converted --report tree.json` |

The first command emits Rust source. Build it with `rustc --edition=2021 invoice.rs`. Running the resulting executable should print `3750` and `13500`. The second command emits a library. For a Node application calling that library, supply integers as `bigint`, for example `total(12n, 1250n)`.

Choose an explicit entry for a project. Without one, passing several files or a directory merges declarations and concatenates top-level bodies in file order. Tree mode translates each file separately and does not link imports. Repeat `--export` for several library symbols. For a Python entry, library extraction selects referenced definitions before lowering and excludes top-level execution. It assumes those definitions do not depend on import-time side effects.

## Verify function contracts

The universal route borrows the idea of checking function contracts at the intermediate representation from [Anthropic's Rattle](https://github.com/anthropics/rattle/blob/main/rattle/README.md). It uses the existing optional Z3 solver. Source files and generated signatures stay unchanged.

Try the [invoice contract](../examples/uir_project/pricing.contracts.json) on the [pricing function](../examples/uir_project/pricing.py).

```sh
python -m pip install -e ".[smt]"
umig universal examples/uir_project/pricing.py --library --export total --to rust -o pricing.rs --contracts examples/uir_project/pricing.contracts.json --check --report pricing.json
```

The contract covers quantities from 0 to 1,000 and prices from 0 to 10,000 cents. It checks the full price below ten units and a 10% discount rounded down to whole cents otherwise. Change the price bound to allow arbitrary positive 64-bit inputs and the solver can find an overflowing subtotal.

Choose one verification mode.

| Option | Functions checked |
|---|---|
| `--verify-uir` | All top-level UIR functions with their full inferred input domains. Tree mode applies this to each file. An empty set or unsupported function fails the check. |
| `--contracts FILE` | Each named function in a linked or merged module, under its own preconditions. Use UIR names after linking or export selection, including `Class.method` for static methods. |

Both modes follow direct calls within checked functions. Each caller must establish its callee's preconditions. The checker examines the callee body even without a contract. Other callers, instance methods and top-level execution are outside the proof. To check a caller without extra assumptions, include it with an empty object.

```json
{
  "inc": {
    "requires": ["x < 9223372036854775807"],
    "ensures": ["result == x + 1"]
  },
  "caller": {}
}
```

Each list of predicates is a conjunction. Names refer to original parameter values. Postconditions can also use `result`. Predicates allow integer and boolean literals, comparisons including chains, `+`, `-`, `*`, `and`, `or`, `not`, parentheses and `len(xs)` on read-only lists. Arithmetic in predicates uses mathematical integers. The checker parses a restricted expression tree without running Python code. Use a nonempty JSON object up to 64 KiB and ASCII predicates up to 1,024 characters. Unknown names, duplicate keys and contradictory assumptions fail the check.

### What the solver checks

- Every reachable path must return a scalar. Integer values must fit their UIR types, including intermediate arithmetic, conversions and returns. Overflow fails even for languages with wrapping arithmetic. Integer divisors must be nonzero. Python floor division and native truncating division have separate models.
- Branches, short-circuit conditions, scalar local assignments and acyclic calls are supported. A read from an integer list requires `0 <= i < len(xs)`. Lists are read-only. The checker rejects unsupported constructs such as mutation of a list, loops, recursion, external calls, I/O, floating point, reference parameters and guessed identifiers.
- The checker repeats the obligations after optimization and compares each selected return value with the original under the same inputs. `--no-opt` checks only the original. A counterexample, unsupported operation, solver timeout or inconclusive answer stops publication. Limits include 32 call levels, 10,000 steps per root per pass, three seconds per solver query and a 30-second module budget checked between steps.

The report's `verification` section records types, assumptions, callees, check counts and solver version. The surrounding report includes input and output digests and a contract digest when supplied. This is a record of the solver run. Re-run the command to recheck. The model trusts UIR parsing, type inference, the symbolic translation and Z3. It cannot catch source constructs lost during parsing, target arithmetic differences, runtime library bugs or machine-code errors. `fidelity` stays `unverified`. Add `--check` for a separate target compiler check.

The Python pipeline accepts `contracts={}` for automatic checks or a contract mapping for named functions. Omitting `contracts` keeps verification disabled. Verified requests bypass the translation cache. APIs that return a module expose the report as `mod.verification`.

## Project dependencies

Use a project-relative entry. The input language is inferred from the extension when unambiguous. Supply `--from` for directories without an entry and for ambiguous headers.

| Language | Entry-mode dependency support | Limits |
|---|---|---|
| `python` | Local modules and packages, explicit relative and named imports, import aliases, qualified references and simple package re-exports | Acyclic imports. Use the directory containing the top-level packages as root. Imported modules must be declarative. Selected built-ins and operations from math, typing and sys are recognized. |
| `javascript`, `typescript` | Relative named ES module imports and export declarations, aliases, .js specifiers referring to .ts, directory index modules | Synchronous functions, top-level arrows, simple constants, loops, arrays, string operations and console output. No npm dependency resolution, JSX, CommonJS, async functions, generics, inheritance or tsconfig processing. |
| `java`, `csharp` | Direct static calls to a class in a sibling file named for that class, within the same package or namespace | One utility class per file, without overloads or object state. No Maven, Gradle, NuGet or assembly resolution in this mode. |
| `rust` | External `mod helper;` declarations with calls such as `helper::twice(x)`, using helper.rs or helper/mod.rs | Direct function calls and constants. No Cargo feature resolution or general macro expansion. |
| `c`, `cpp` | One translation unit with local headers and defines. Entry mode searches the source folder, project-relative `--include-dir` values, root and include/ | This is a bounded preprocessor. It does not supply a system SDK or link separate object files. Pass additional translation units explicitly in merge mode. |

Each frontend lowers a subset of source constructs. Results can differ for dynamic typing, aliases, integer overflow, exceptions, Unicode slicing, platform libraries and calls with side effects. The C-family and Rust token parsers can still skip unfamiliar constructs. Review generated code and compare behavior with the source using representative tests before adopting any translation. Use the [repository engine](../REPOSITORY_ENGINE.md) for build discovery and isolated suite comparison.

### Supported source patterns

- Python supports starred unpacking such as `first, *middle, last = [1, 2, 3]` on literal lists and tuples. For dynamic sequences, put the starred target last. Two-name `enumerate` loops accept a signed 64-bit integer literal as the second argument or as `start=`. Chained assignments to simple names evaluate the right-hand side once.
- C and C++ support macro-expanded header names within the configured include roots, plus `#elifdef` and `#elifndef`. C++ conditionals recognize boolean literals and alternative operators such as `and`, `or` and `not`.
- Programs in seven of the languages are run in all eight targets by `test_uir_programs.py`, which also lists what each target refuses.
- Truth values and decimal numbers in text follow the source language: `print(True)` prints `True` in Java too. Decimal numbers as text are supported from Python everywhere, from Java, JavaScript and TypeScript to Python, and are refused otherwise.
- A loop over a map is refused for a target that keeps its keys in another order (C, C++ and Rust), unless it only adds up whole numbers.
- A copy of a C, C++ or C# struct that the program then changes is refused for Python, Java and C#, which would share it.
- A function that changes a list, map or object it is given changes the caller's in every target. For C, C++ and Rust, which copy, a program is refused when it needs two names for one value that changes. The message names both.
- Library calls are translated from a table for each source language once their types are known. A call that is not in the table is refused by name.
- Python comprehensions become loops. One inside a conditional expression or after `and`/`or` is refused, as are sets and `sort(key=...)`. `any` and `all` may run over nested loops.
- Widths and fixed decimals in formats work from C (`%6d`, `%-5s`, `%10.3f`), Rust (`{:>6}`, `{:.2}`) and Python (`{x:8.2f}`), rounded exactly as the source does. Zero-filled numbers from C to C++ and Rust, and other conversions, are refused.
- C enums, matrices, structs written with braces and `sizeof a / sizeof a[0]` work. A local pointer to a struct must always point to the same one; others are refused.
- Python `@property` works for reading. A property with a setter, and a base class whose constructor takes arguments, are refused.
- An error stops the program in every target, but the message and exit code are the target's own.
- Positions in text are refused when the program has characters outside ASCII and the two languages count them differently.
- Integers are 64-bit. A Python integer that outgrows them stops the C, C++, Java, C# and Rust output. Rust source that overflows stops every target, as a debug build does.
- C and C++ arithmetic follows their own conversions: `unsigned` wraps at 32 bits, `short` and `signed char` are widened first, and a mix of signed and unsigned is unsigned.
- `switch` with fall-through, `finally`, and `catch` run in the order the source gives. A form that cannot be kept is refused.
- A name that hides another one in an inner block gets a name of its own. A global variable that a function changes is refused.
- Java `==` on two texts or two boxed numbers compares identity, and is refused. So is `==` on two lists, arrays or maps of Java, C#, JavaScript and TypeScript, for a target that compares what is in them.
- Rounding follows the source: half to even in Python and C#, up in Java and JavaScript, away from zero in C, C++ and Rust.
- What Python checks, every target checks: division by zero also of floats, the domain of `math` functions, bytes from 0 to 255, valid UTF-8, the number of values unpacked. `min` or `max` of a whole number and a float is refused where its kind would show, and so is a loop over a list that grows or shrinks inside it.
- Division by zero stops C and C++ output for Java, C# and Rust source. `Math.Abs(int.MinValue)` stops as in C#.
- `float` of 32 bits (`float` in C, C++, Java and C#, `f32` in Rust) is refused. It used to be computed with 64 bits.
- Letters and digits other than ASCII stop C and C++ output when the program asks what kind they are or changes their case, and so do Java's and C#'s `char` tests in every other target.
- [`test_uir_probes.py`](../tests/test_uir_probes.py) runs 56 small programs that once came out wrong.
- JavaScript and TypeScript preserve block-local names across branches and repeated loops. Use `let` for an incrementing loop counter and `let` or `const` in a `for...of` loop. The frontend rejects function-scoped `var` loop declarations.

### JavaScript and TypeScript

Input requires Node.js and the TypeScript compiler API. Install TypeScript with `npm install --global typescript` or set `UMIG_TYPESCRIPT` to the absolute path of a trusted `typescript/lib/typescript.js`. The parser reads source from stdin. No project configuration or source module is executed. Check availability with `umig doctor`.

JS/TS input uses an integer-oriented numeric model. Keep literals and intermediate integer values within the JavaScript safe-integer range. Fractional literals are rejected. The frontend does not perform full TypeScript type checking. Use consistent types and avoid implicit coercions. JavaScript output uses ES2020 modules. TypeScript output targets ES2020. When translating other languages into JS/TS, integer values are represented with BigInt and floating-point values with Number. String length distinguishes Python code points, UTF-8 byte counts and UTF-16 code units.

## How the engine chooses a call

### Identifier corrections

The universal engine first looks for an exact binding. From v0.16, the default
is to stop and suggest a correction when a unique plausible spelling is found.
Use `umig universal ... --allow-corrections --report report.json` to opt in,
or pass `allow_corrections=True` to the UIR pipeline functions. This setting
is part of the translation cache key. For an unresolved direct call, recovery
can correct one missing, extra, substituted or transposed character.
Both spellings must be ASCII identifiers of 4 to 80 characters, excluding names
beginning with `__`. Only one candidate in the visible scope may fit the
argument count, defaults and available type evidence. If nearby names are
ambiguous or incompatible, migration stops with a diagnostic.

For example, given `def multiply(amount, scale=2)`, the engine can bind
`mutliply(21)` to `multiply(21)` and `multiply(21, scael=2)` to
`multiply(21, scale=2)`. It rejects `multiply(21, amount=7)` because the
same argument would be passed twice.

* Python supports direct calls, local reads, named arguments and a limited set
  of math calls. When several Python files are merged without linking, function
  and local name recovery is disabled because a later file can define the exact
  spelling.
* JS and TS resolve direct calls in the current module and its explicit imports.
  For Java, C#, Rust, C and C++, direct call recovery runs in linked entry mode.
  Module paths and requested export names must be exact.
* Inspect `resolutions` in the migration report for `identifier_correction`
  entries. Each records the original spelling, chosen name, kind and location.
  Source files stay unchanged. Corrections are unverified guesses about intent.
  Compare the generated behavior with your expected results before adopting it.

### Type inference and library calls

Type inference follows dependencies between callers, callees and constants. It
propagates argument types forward and return types back until signatures stop
changing. Recursive groups can use a concrete base case. The engine checks
that assumption against the resolved recursive calls before emitting code.
Conflicting call sites can leave a dynamic type, which some targets cannot express.

For a small example, save this as `angles.py`.

```python
from math import degrees as angle

def convert(value):
    return angle(value)

print(convert(3.141592653589793))
```

Run `umig universal angles.py --to java -o Main.java --check --report angles.json`.
The generated program calls `java.lang.Math.toDegrees`. Look in the report's
`resolutions` array to see how the engine chose that method.

* Built-in IR operations keep their existing lowering rules. They do not need a runtime probe.
* For an unfamiliar numeric call in Python's `math` or Java's `Math`, the engine
  inspects the local Python built-ins or reflects over public static JDK methods.
  It considers fixed arities of one or two with double-precision results. Java
  discovery requires a JDK 17+ with `javac` on PATH, including for Java input.
* A `differential` match compares candidates on 11 search cases and 11 separate
  validation cases. These include negative zero, infinities, NaN and domain
  boundaries. Finite results must agree within three units in the last place.
  An exception, missing signature, or ambiguous match stops discovery. For
  example, Python can raise a domain error where Java returns NaN.
* A `catalog_contract` uses a unique pure floating-point expression from the
  shared catalog for C, C++, Rust or C#. Its validation count is zero. A
  `runtime_identity` keeps a supported call in the same runtime.

Discovery uses fixed samples and trusted local tools. It never imports a project
module or runs the input program. The JDK probe runs once per cached toolchain
in a process. Observations cannot prove equivalence for every input. Test the
generated application with real data, especially floating-point boundary cases.
Stateful operations, I/O and checked arithmetic need explicit semantics.

## v0.16 behavior and limits

* Python to C++17 supports checked list indexing, signed slice steps on lists and strings, code-point indexing on UTF-8 text, and selected mutations of container arguments passed through direct functions. Unsupported dynamic operations, unresolved external symbols and ambiguous mutation with rebinding can prevent emission. Python integers are limited to signed 64 bits on this route. The generated runtime checks selected addition, subtraction and multiplication operations. It does not implement arbitrary precision.
* JavaScript and TypeScript outputs preserve negative list indices and support stepped Python string and sequence slices. The JS/TS and C++ emitters handle selected Python floating floor division, remainder and single-argument ties-to-even rounding. Library calls, exceptions, invalid encodings and mixed dynamic types still need independent testing.
* Java to Python uses 32-bit unsuffixed integer literals and 64-bit long literals, with specific handling for floating division by zero, square root domain errors and nonfinite console output. Rust printing supports literal text, simple captured identifiers, empty fields and escaped braces. C to Python supports a bounded subset of integer print formats.
* C and C++ reports record the local headers actually read, including transitive includes. These hashes do not describe a system SDK or prove that a build configuration was complete. The entry, merge and tree modes have different include and linking scopes.

## Checks and artifacts

`--check` runs before publishing. A missing tool, timeout or compiler error rejects the requested output. Checks use a temporary directory and never execute the generated program. They are limited to the scopes below.

| Target | Check |
|---|---|
| Python | Python bytecode compilation |
| C, C++ | GCC or Clang syntax and type checks under C11 or C++17 |
| Java | javac with Java 17 and annotation processing disabled. Use Main.java as the output filename. |
| C# | Roslyn from the .NET 10 SDK |
| Rust | rustc edition 2021 metadata emission |
| JavaScript | Node syntax check in ES module mode |
| TypeScript | tsc with strict checking, ES2020 and no output |

Reports retain `fidelity: unverified`. A linked report records input digests, the entry, generated function names, optimization selection, output digest and requested check. A compiler check alone cannot find missing runtime dependencies or establish behavioral equivalence.

Outputs are protected by default. `--force` permits replacing regular files and reports. The CLI reserves paths, stages writes and rolls back replacements after an ordinary publication error. This is not a filesystem transaction across a crash or concurrent modification. On a failed tree conversion the CLI prints errors, returns 2 and leaves existing artifacts unchanged. The Python API returns per-file statuses including `withheld` for successful translations that were not published.

## Reproduce the smoke matrix

Run `python ci/uir_matrix.py -o matrix.json`. The script executes only the bundled addition fixture. It compares exit code, stdout and stderr to a native baseline for each distinct language pair, keeping unavailable tools separate. Use `--require-all` to require all 56 directions. This is a small regression test. It does not measure coverage of arbitrary applications.

For a larger function-level check, run `python benchmarks/real_codebases/check_roman_export.py` with the pinned Python corpus cached and Node.js installed. The script checks the source digest and compares the original Python `toRoman` function with its generated JavaScript export for every integer from 0 through 4999. Invalid inputs, exception types, the reverse converter and the original CLI are outside that comparison.
