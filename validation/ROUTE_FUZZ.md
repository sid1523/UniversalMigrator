# Random programs per route

Run on 29 December 2026 for v0.18.0: Windows 11, JDK 17.0.16, Node.js 22, Python 3.13, GCC, rustc, and `csc` with .NET Framework 4.8. Every program is generated, run in its own language, migrated, run again, and compared: standard output, exit code and error text.

| Route | Programs | Matched | Only the text of a crash differs | Refused | Stopped with exit 70 | Source does not compile | Wrong or broken |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `java-python` | 250 | 218 | 32 | 0 | 0 | 0 | 0 |
| `ts-python` | 210 | 207 | 0 | 3 | 0 | 0 | 0 |
| `csharp-java` | 210 | 206 | 0 | 0 | 0 | 4 | 0 |
| `c-rust` | 200 | 200 | 0 | 0 | 0 | 0 | 0 |
| `cpp-csharp` | 200 | 199 | 0 | 0 | 0 | 0 | 1 |
| `rust-c` | 440 | 249 | 25 | 112 | 54 | 0 | 0 |
| `rust-cpp` | 440 | 249 | 25 | 112 | 54 | 0 | 0 |

- **Wrong or broken** adds up wrong output, wrong exit codes, output that does not compile, and crashes of the migrator. The target is 0.
- Both generators were used in turn: arithmetic and control flow for odd seeds, text and collections for even ones, with extreme values (`--adversarial`). C and C++ programs avoid undefined behaviour, which would leave nothing to compare with.
- The one `cpp-csharp` difference is a flaw of the generator, not of the migration: its program called several functions with side effects in one expression, and C++ leaves the order of those calls open. The generator no longer does that; the row was not run again.
- **Not measured for this release:** `rust-java`, `python-java`, `java-csharp` and `c-python` (their runs were stopped before they finished), and `c-cpp` and `cpp-c` (they need clang, which this machine does not have). The test suite compares 250 random `java-csharp` programs of its own.
- `rust-c` and `rust-cpp` stop at `to_uppercase` and `to_lowercase` of text that is not ASCII.
- The first run for this release found real bugs on `ts-python`, `csharp-java`, `rust-c` and `rust-cpp`. They are fixed and listed in the [changelog](../CHANGELOG.md); the table shows the runs after that.

Repeat a row with:

```sh
umig route-oracle --route rust-c --seeds 1:200 --trusted --adversarial -j 4
```
