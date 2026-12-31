# Handoff: the dynamic engine, 30 December 2026

Branch `feat/v1.0-complete`, commits `59c3b15` to `d3d5e52` and the one with this file. Nothing is pushed.
How it works and where it differs from the source languages: [docs/DYNAMIC_ENGINE.md](../../docs/DYNAMIC_ENGINE.md).

> Since then (31 December): the test programs have been compared in Rust, C and C++, and the full suite has been finished. The corpus
> numbers below still stand. See the [changelog](../../CHANGELOG.md).

## What there is

`compiler_pipeline/dynamic` translates JavaScript, TypeScript, Python and Java to every other language. It has its own routes
for `js-*`, `ts-*` and `java-{c,cpp,rust,javascript,typescript}`, and takes over when `py-*`, `python-java`, `ts-python`,
`java-python` or `java-csharp` refuse a program (`fallback_from` in the report).

## Corpus: 1,302 of the 1,378 targets run

| Source | Passed | Failed | Not run |
| --- | --- | --- | --- |
| Java | 329 | 11 | 10 |
| JavaScript | 333 | 9 | 8 |
| Python | 324 | 24 | 2 |
| TypeScript | 316 | 32 | 2 |
| C, C++, C#, Rust | - | - | 1,400 |

The whole corpus is 2,800 targets; the earlier code passed 83 of them. The four sources in the last row were not run with this
code. The engine has no front end for them, and an earlier run passed 10 of their targets.

What a pass means: 1,061 of the 1,302 were compiled and not run. The other 241 (Python and JavaScript output) also had one module
imported. No corpus program was compared with its source. Packages that a repository needs and the corpus lacks become
objects that stop the program (exit code 70) when used, so a program that builds can still stop there.
The engine changed while the run went on; targets were not all made by the same commit.

Behaviour was compared with the source program for these fixtures only:

| Fixture | Same output in |
| --- | --- |
| `Features.java` | JavaScript, Python, C# |
| `Tricky.java` | JavaScript, Python, C# |
| `Bank.java` | JavaScript, C, C++ |
| `More.java`, `Maps.java` | JavaScript |
| `features.js` | Java, C#, Python |
| `finally.js` | Java, C#, Python (tests) |
| `features.py` | JavaScript, Java, C# |
| `library.py` | JavaScript |

No program was compared in Rust.

## Failures left

- 47 build and then fail the import. Most of the ones looked at need an npm or Python package that is not installed.
- 8 build timeouts and 2 migration timeouts, seen while tests ran beside the corpus. Not retried on a quiet machine.
- 3 Java to TypeScript: `tsc` gets a command line that is too long. `pipeline/runner.py` now passes a response file; not re-run.
- `openscopeproject__InteractiveHtmlBom` to Java: a large literal makes a method that is too long for the JVM.
- `Yomguithereal__react-blessed`: Flow types. `jaredpalmer__the-platform`: only type declarations.

## Tests

- `tests/test_dynamic_engine.py`: 38 passed on the final code.
- Five files that pin routes: 120 passed, before the last three fixes to the engine.
- **The full suite was not finished.** It was stopped about 7% in, with one failure that has not been identified. It is most likely in
  `test_c_rust*`, `test_capability_expansion*`, `test_cert*` or `test_cli_tiers.py`; a second run of most of these lost a worker process ("node down").
  The Java, Python and TypeScript route files were started again and stopped before they finished.

## Next

1. Run the full suite with nothing beside it, and find that failure.
2. Finish the corpus: the 22 targets not run, then the timeouts and the `tsc` cases.
3. Run C, C++, C# and Rust sources with the current code. C# is the next front end to add, the way `java/JavaJs.java` does it, over Roslyn.
4. Compare more programs with their source, above all in Rust, and in C and C++.

Results are in `workspace/run4` (not in git): `manifest.jsonl`, each target's `manifest.json`, and the scripts `fin.py` (totals),
`an4.py` (failures) and `reset.py` (queue failures again). `workspace/run4-config.json` points the runner there; continuing from it has
not been tried:

```powershell
python pipeline/runner.py --config workspace/run4-config.json --jobs 7 --source-lang java
```

`pipeline/` is not in git either, so its response-file fix is only on this machine.
