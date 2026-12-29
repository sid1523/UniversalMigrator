# Roadmap

This is the only roadmap of the repository. Finished milestones are in [HISTORY.md](HISTORY.md), changes in the [changelog](../CHANGELOG.md).

## Rules that stay in force

- Eight languages: Python, C, C++, Java, Rust, C#, JavaScript and TypeScript. No others before v1.0.
- No new files named `*_roundN`, `*_vNN` or `*_passN`, and no new intermediate representations beside `scalar-mir-v1`, `scalar-mir-v2` and `umig-lir-v1`. `ci/freeze_check.py` enforces both.
- The engine is deterministic and contains no language model. Code it cannot translate is refused with a reason, or stops with exit 70 when it is reached.
- Wrong output without a warning is the most serious kind of bug. It stops feature work on its route until it is fixed and has a regression test.
- A goal that is missed is reported as missed.

## v0.18: status of its goals

| Goal | Status |
| --- | --- |
| No known silent mismatch; 200 matched random programs on each compiler-backed route | Partly met: six routes on Windows have 200 or more, `cpp-csharp` has 199; four more and the clang routes are not measured ([ROUTE_FUZZ.md](../validation/ROUTE_FUZZ.md)) |
| 35% fewer helper calls and casts in generated code | **Missed: 15%** ([gallery](READABILITY_GALLERY.md)) |
| `java-csharp` output at most half as large | Met: 81% fewer lines of runtime and JDK code |
| `node-semver` and Commons Codec 34 of 34 on their routes | Met |
| Blind holdout v2 collected and scored | **Not done.** The collector works; collecting downloads and runs third-party programs. The first holdout has been read and is now a regression suite |
| Commons Lang above 4,329 of 4,369 | **Not measured again.** Its tests need EasyMock and Hamcrest, which are not on the development machine |
| An unseen Java library, commons-csv | Cold run done: **no score.** Its tests do not compile without commons-io, JMH and other libraries ([details](design/UNSEEN_JAVA_LIBRARY_PREREG.md#6-cold-run)) |
| CI green on Linux, Windows and macOS | Open until the release branch has been pushed |

## v1.0

In this order. None of it has been started unless it says so.

1. **Close the open v0.18 goals:** the test dependencies for commons-csv and Commons Lang, holdout v2, and fewer helper calls where a value range proves them unnecessary.
2. **`py-migrate` on types inferred for the whole program**, with Rust and C++ output, and `python-semver` unmodified. A prototype exists outside the repository.
3. **`c-rust`:** Clang for `--memory flat`, a hybrid memory mode, and four to six harder C libraries.
4. **Rust sources through `rustc` and `syn`** instead of the hand-written parser, and `--tests` on every route.
5. **Existing projects:** native .NET types where the difference cannot be observed, adapter packs, a cache on disk, and a heat map in `umig assess`.
6. **100 repositories** measured automatically, and three step-by-step migrations of running applications.
7. **A third blind holdout**, fewer top-level commands, and the end of `universal_migrator/legacy/`.
