# C++17 to C# (`umig cpp-csharp`)

```powershell
umig cpp-csharp main.cpp --out out                        # translate and build (--frontend auto)
umig cpp-csharp main.cpp shape.cpp --out out              # several files, entry first
umig cpp-csharp main.cpp --out out --compare --trusted    # also run both programs and compare them
umig cpp-csharp shape.cpp --out out --library             # no main function
umig cpp-csharp main.cpp --out out --frontend clang --compile-commands build/compile_commands.json
```

Needs `g++` or `clang++`, and Roslyn `csc` (Visual Studio, or `UMIG_CSC`).

## How it works

1. `g++ -std=c++17 -fsyntax-only` (or `clang++`) has to accept the source.
2. `--frontend auto|clang|builtin` selects how the C++17 AST is obtained:
   - `clang` runs `clang++ -std=c++17 -Xclang -ast-dump=json -fsyntax-only` (with optional `--compile-commands` and `-I`/`--include-dir` flags) and converts Clang's resolved C++17 AST (namespaces, `using` type aliases, overloads, templates, structs/classes, methods, constructors/destructors, enums, macro-expanded expressions) into the lowering nodes (`compiler_pipeline/cpp_csharp/clang_frontend.py`).
   - `builtin` uses the route's own parser (`compiler_pipeline/cpp_csharp/parser.py`).
   - `auto` (the default) prefers Clang JSON AST when `clang++` is on `PATH`, and falls back to `builtin` **only** when `clang++` is absent. Semantic refusals and Clang errors never fall back silently.
   - `report.json["frontend"]` records accurately which frontend ran.
3. A typed lowering writes C#. Templates become one class or function per use. Anything it does not know is refused with `file:line:column`; there is no fallback that guesses.
4. `csc` builds the result. With `--compare`, exit code, stdout and stderr rules of the shared route contract decide.

The preprocessor, tokenizer, command line, reports and compiler lookup are shared with the other routes. The lowering is not the shared UIR engine: that one drops the types of sets, pairs, optionals, templates and lambdas in C++, and matched 3 of the 13 programs below.

## What C++ means and what the C# does

| C++ | C# |
| --- | --- |
| Copying an object or container | `Clone()`; assignment changes the target in place, so references to it stay right |
| `T&`, `const T&`, `T*` to an object | the same C# object |
| `int&` and other scalars | `ref`, `in`; a boxed variable when the address is kept |
| `std::move` | contents are taken, the source is left empty |
| Destructors with code | `try`/`finally` for locals, in C++ order; members and base classes after |
| Signed `+ - *` | checked, stops with exit code 70 on overflow |
| Unsigned arithmetic, narrowing | wraps |
| Index outside a container, empty `optional`, null pointer | exit code 70 |
| `std::sort`, `priority_queue` | the steps of libstdc++, so equal elements end in the same order |
| Printing a `double` | exact decimal rounding, as `printf` does |
| Uncaught exception | exit code of `abort`, no destructors run |

## Refused

Multiple inheritance, copying part of a derived object, pointer arithmetic over arrays of objects, `reinterpret_cast`, unions, `goto`, template specialization, variadic templates, `if constexpr`, conversion operators, hand-written move constructors, looping over unordered containers, containers or `shared_ptr` of classes whose destructor does something, temporaries of such classes, `weak_ptr`, `variant`, `list`, reverse iterators in loops, `long double`, threads, files, `<chrono>`, `<random>`.

## Known differences

- `sin`, `pow` and similar come from .NET and can differ from the C++ library in the last digit.
- Where C++ leaves the order of evaluation open (function arguments), C# goes left to right; `g++` may not.
- An algorithm's callback that takes `const int&` or `const std::string&` gets a copy; it does not see the element change while it runs.
- `long` has the size it has for the installed `g++`: 32 bits on Windows, 64 elsewhere.

## Evidence

- 10 programs written before the route existed (`benchmarks/cpp_csharp_new`): **0/10** through the shared engine, **10/10** now. The three older unseen programs: 3/3 before and after. These 13 guided the work, so they are not an unbiased score.
- Programs written afterwards to break it (`tests/fixtures/cpp_csharp`): all match `g++`. They first exposed three wrong answers, now fixed.
- Random integer expressions, about 5,000: all match.
- `tests/test_cpp_csharp_route.py` runs these and the refusals.
