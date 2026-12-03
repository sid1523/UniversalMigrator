# Production repository migration checks, second set

Five pinned repositories were checked one at a time against the other five supported languages. The matrix separates whole-repository discovery from executable targets selected from the original source.

Seven of the 25 directions built and matched their tested workloads. Five cover a single Java command and two cover the Python package and CLI through CPython. Whole-repository portable discovery produced zero builds.

## C · Genann

[Pinned upstream](https://github.com/codeplea/genann/tree/8dcd1db031c53176cffcbe4a7530ce040bb59b1d)

GCC built the original upstream test suite and it exited successfully. Whole-repository discovery stopped at a standard-library header. Selecting the upstream test and library sources reached the unresolved `GENANN_RANDOM` configuration macro. The separate C++ port requires Clang. The Windows host lacked it and the Ubuntu WSL distribution failed to start, so this run has no C++ equivalence result.

## Java · JUnit 4

[Pinned upstream](https://github.com/junit-team/junit4/tree/890f3c972647de378f25e7271d8fbbd9d3456b79)

Javac built the original `junit.runner.Version` command. Python, C, C++, Rust, and C# builds generated from the unchanged Java source all matched the original for three argument lists. Python, C, C++, and C# matched byte for byte. Rust matched after normalizing Windows line endings. C# was compiled with Roslyn 4.8 against .NET Framework because the .NET 10 SDK was unavailable. These checks cover the production version command. Whole-repository discovery reached an unsupported Java inheritance declaration.

## Python · base58

[Pinned upstream](https://github.com/keis/base58/tree/6422b27034872fcb55202cfbf1d93b3cea84ad83)

Both production modules built as C extensions and as C++ extensions. The original package and each compiled package passed all 68 upstream tests. The standalone Cython launcher originally returned success without running `base58/__main__.py`. The tool now registers that embedded script under a private module name so CPython executes its main guard. The resulting C and C++ launchers each matched the original in 12 CLI cases, covering binary stdin, encoding, decoding, checksum validation, help, and failures. The comparator normalized only program labels in usage and error messages. The launchers and extensions use the CPython runtime.

Portable discovery rejected the `argparse.FileType` declaration in the CLI. Direct discovery of the package implementation rejected its bytes literals.

## C++ · fmt

[Pinned upstream](https://github.com/fmtlib/fmt/tree/eff23ba49edc3346823ceaecd4b1dde164371544)

G++ compiled the upstream `format.cc` and `os.cc` library sources with a probe that ran seven cases, including named arguments, escaped braces, numeric formatting, and an invalid format specifier. Whole-repository discovery encountered a Python support file. Selecting the two C++ library sources progressed to the unresolved `__SANITIZE_THREAD__` build macro in the headers. No target reached code generation.

## Rust · log

[Pinned upstream](https://github.com/rust-lang/log/tree/992cc4d999c612b30d64602d2cc7b816114bb1a0)

Rustc built the original crate test binary. The suite reported 21 passed and one ignored. Whole-repository discovery stopped at an attribute in a benchmark file. Selecting the crate root reproduced a lexer failure on an ordinary Rust string split across lines with a continuation escape.

The lexer now handles that continuation and preserves unescaped newlines in ordinary multiline Rust strings. The unchanged upstream error-message literal, placed in a small print driver, matched its Rust reference after compilation to Python, C, C++, and Java with line endings normalized. These are regression-probe results outside the migration score. The crate-root attempt advanced to an unsupported lifetime token and produced no target.

## Regression tests and cleanup

All 33 tests passed across the Rust language and range suites, Python frontend tests, and manifest validation. Each repository's archive, checkout, generated sources, and build outputs were removed before the next repository began. The final temporary benchmark directory was also removed.
