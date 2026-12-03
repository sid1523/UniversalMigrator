# Production repository migration checks

Each repository is pinned to a Git commit and its downloaded archive is checked against the existing benchmark corpus hash. Five source repositories and six supported languages give 25 cross-language directions and five original reference builds.

All five original workloads built and ran. The portable migration path produced zero of 25 repository targets and zero outputs across 95 selected-file attempts. Specialized routes produced three builds with parity on their measured workloads. Two use the CPython ABI and one is a C++ port. Full-repository parity remains unverified for all five projects.

## Python · python-semver

[Pinned upstream](https://github.com/python-semver/python-semver/tree/5e3598e1663ddb153633fa8aa9f6ecd50b2ddc3a)

Portable repository discovery generated zero of five targets. The first failure was the dotted standard-library import in the package entry. The selected implementation also exceeded the portable frontend's import and control-flow support.

The Cython route compiled all seven production modules as C and as C++. The original passed 574 upstream tests with one skip. Each compiled package passed 553 upstream tests with two skips. The suite collected fewer tests with extension modules, so these are separate coverage counts. The test runner shortened overlong pytest IDs to fit the Windows environment variable limit and materialized internal test-fixture symlinks as files.

Both generated console launchers matched the original `semver.cli:main` for 12 of 12 scenarios. The comparison checked exit code, stdout, and stderr, with differing executable labels normalized in usage messages. The launchers link against CPython and call the compiled package through its Python API. CPython's `python -m semver` still requires a code object for `semver.__main__`.

## C · yyjson

[Pinned upstream](https://github.com/ibireme/yyjson/tree/be9bd74bb3c96e00006c2075c330a6b8b90123dc)

Portable repository discovery generated zero of five targets. The selected source closure stopped at the build configuration for `YYJSON_DISABLE_READER`.

The native C++ port compiled the original library source and upstream smoke-test source with Clang. The smoke test matched the original's exit status, stdout, and stderr. A separately compiled C client initially failed to link to the generated library. After the linkage fix, it linked and matched the original for 24 of 24 read/write cases, including invalid JSON, Unicode strings, and integer boundaries. All comparisons included stderr and exit code. This covers the tested default build and does not exercise every upstream build configuration or public symbol.

## C++ · fast_float

[Pinned upstream](https://github.com/fastfloat/fast_float/tree/7506226a2b32fe540e9c2a439ddea9663d30e325)

G++ compiled the original upstream example. It ran successfully and exercised decimal parsing, underflow, overflow, and integer parsing. Portable repository discovery generated zero of five targets. Selecting the same example and following its application headers stopped at the `<cfloat>` system header in `float_common.h`. The checked-in public header also failed every attempted single-file mode.

## Java · Apache Commons Codec

[Pinned upstream](https://github.com/apache/commons-codec/tree/86ba0b00528508cd214f5b422ee2829e5aaf7575)

Javac compiled all 90 production Java sources. The original Hex API probe verified byte encoding, a decode round trip, and the invalid-digit exception. Portable repository discovery generated zero of five targets after rejecting the `BinaryDecoder` interface. The legacy single-file frontend rejected `Hex.java` at the `java.nio` imports. Strict single-file lowering also rejected the implementation.

## Rust · memchr

[Pinned upstream](https://github.com/BurntSushi/memchr/tree/bd6068c30e9074a90c285e47912fa0b047d07597)

Rustc compiled the original crate with `std` and `alloc`, and a linked `memchr2` probe completed 30 cases. Portable repository discovery generated zero of five targets and stopped at an external import in the benchmark tree. Direct translation of the production crate root rejected its opening `#![deny(missing_docs)]` attribute in the legacy frontend. Strict single-file lowering was unavailable for the attempted directions.

## Tool changes and checks

- Cython package generation accepts a declared `--console-entry module:function` and emits a C or C++ launcher. The package build and console checks exercised the change against python-semver.
- The C-to-C++ port emits C linkage for externally linked functions and compiles independent benchmark API clients as C before linking them to the generated library. The yyjson probe and a dedicated regression exercised that path.
- The C++ port suite passed 10 tests with one skip. Python frontend, manifest validation, and repository verification passed 28 tests with one skip.

The downloaded archives, checkouts, generated sources, and build products were removed before starting the next project. This report retains the checked revisions and results.
