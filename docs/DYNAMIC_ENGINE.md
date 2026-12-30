# The dynamic engine

`compiler_pipeline/dynamic` translates JavaScript, TypeScript, Python and Java programs by keeping the *source* language's
values and library, instead of finding a type in the target language for each expression. It is used directly for the
`js-*`, `ts-*` and `java-{c,cpp,rust,javascript,typescript}` routes, and takes over when a typed route (`py-*`,
`python-java`, `ts-python`, `java-python`, `java-csharp`) refuses a program. The report then has `fallback_from`.

There is no model in it: the same sources give the same bytes.

## How it works

1. **Front end.** Python (`pylower.py`, CPython `ast`) and Java (`java/JavaJs.java`, javac's attributed tree) become JavaScript
   modules over a runtime with that language's objects, operators and library (`pyrt.js`, `jrt.js`).
2. **Lowering.** TypeScript's compiler lowers JavaScript to ES5; `lower.cjs` makes a small statement tree of it.
3. **Back end.** `backends.cjs` prints Java, C#, Python, C, C++ or Rust. JavaScript's own library (`prelude*.js`) is compiled
   along with the program; `runtime/` holds the values and operators for each target.

The output is meant to run like the source. It is not idiomatic code in the target language.

## What is missing stops the program

A package that is not among the sources (`torch`, `android.view.View`, an npm module) becomes an object that ends the program
with exit code 70 and its name when it is *used*; the report lists it under `traps`. A program that builds can still stop there.

## Checks

`compare=True, trusted=True` runs both programs and fails unless exit code, standard output and standard error (without stack
frames) are equal. It is not available for TypeScript output.

## Known differences

- JavaScript: a `let` can be read before its declaration (it is `undefined`); `arguments` does not follow assignments to
  parameters; the text of "is not a function" errors names less of the expression.
- C and C++ output never frees memory. In Rust, local time needs `TZ=UTC`. In C, changing the case of rare alphabets traps.
- Python: `hash()` of a string and the order of sets are the engine's own, stable from run to run; frames in tracebacks are
  left out; `argparse` help and seeded random numbers trap.
- Java:
  - one thread: `Thread.start` traps, `synchronized` and locks only check for null, `ConcurrentHashMap` is a plain table;
  - files, sockets, dates and reflection are not there and trap; assertions are off, as in the JVM by default;
  - `Double.toString` gives the shortest digits, as JDK 19 does; JDK 17 sometimes prints one digit more;
  - a hash table bucket with more than eight entries keeps its order, where the JVM makes a tree of it;
  - sources that javac rejects for a missing package or name are accepted; ones that do not parse are refused.
