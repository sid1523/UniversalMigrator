# Review of Phase 7

29 December 2026. Reviewed: `84ac6bb..e3e774b` (10 commits), merged with `release/v0.18.0`. The author's own report is [PHASE_7.md](PHASE_7.md).

**Verdict: not finished, and not ready to be the default for `py-migrate`.** Tickets 7.1 to 7.3 are a good base. Of 7.4, `re` and `json.loads` are missing. 7.5 (`py-migrate` does not call `py_direct` yet) and 7.6 (`python-semver`) are open.

## Method

50 new Python programs, run on CPython 3.13 and on the JavaScript, Rust and C++ output. A refused line was removed and the rest of its program still tested. None of the problems below showed up in the holdout programs or in the random programs, because neither contains such code: the generators write no `continue`, no stored iterators and no class attributes.

## Wrong output that was found, now fixed or refused

| Problem | Targets | Now |
| --- | --- | --- |
| `continue` in `for i in range(n)` never ended | C++ | fixed |
| A class attribute that a subclass replaces was read from the parent | all | fixed |
| `cls.name()`, `cls()` and `cls.__name__` ignored the subclass | all | refused |
| `iter()` and other iterators started again, or were closed by `break` | JavaScript | fixed |
| A generator expression ran at once, not when it was read | all | fixed inside `next()`; otherwise refused unless it is read to the end at once |
| `functools.cache` did nothing: `fib(50)` did not end, side effects were repeated | all | fixed |
| `__init__` and `__str__` of an exception were ignored | Rust | refused |
| `sum()` of no floats gave `0.0`, or did not compile | C++, Rust | fixed |
| `repr()` of characters that cannot be printed | C++, Rust | fixed; exit 70 for characters outside the tables |
| `title()` of letters such as `ǆ` | Rust | exit 70 |
| `print(())` printed `None` | Rust | refused |
| `except RecursionError` | C++, Rust | refused |
| Text of the error for `5.5 % 0` | all | fixed |

An exception raised in a `finally` block ended the C++ program; it can now be caught. The Rust program runs with a stack that is large enough for Python's 1000 nested calls. The tests compared with CPython in the Windows code page and failed unless `PYTHONUTF8` was set; that is fixed too.

`tests/test_py_direct_review.py` holds a test for each row that is fixed, and for most of the refusals.

## Still to do before 7.5

1. The random programs need `continue`, `try`/`finally`, classes with inheritance, iterators and generator expressions. Until then their count says little. The report has 100 per compiled target; the goal is 200.
2. Common code that is still refused: an `int` where a `float` is declared (`deposit(100)`), `cls(...)` in a class method, `except SyntaxError`, `is` on lists, exceptions with attributes of their own (Rust), generators (Rust and C++).
3. C++: adding to or repeating a tuple in a variable (`t + (3,)`) does not compile.
4. `re`, `json.loads`, then `python-semver`.
