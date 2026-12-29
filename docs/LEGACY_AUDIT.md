# Legacy Package Audit (`universal_migrator/legacy/`)

Date: 2026-12-30  
Scope: All 16 modules under `universal_migrator/legacy/` (excluding `__init__.py`).  
Policy: Remove only zero-caller modules; keep `LEGACY_PORTABLE_MAX_LINES <= 3535` frozen.

## Findings

All 16 modules have active callers in the repository. **Zero modules were removed.**

| Module | Callers | Representative Callers | Status |
|---|---:|---|---|
| `backend.py` | 3 | `universal_migrator/cli.py`, `universal_migrator/emit/advanced.py`, `universal_migrator/emit/portable.py` | Retained (active) |
| `discover.py` | 10 | `repository_engine/generate.py`, `tests/test_csharp_integration.py`, `tests/test_integration.py` | Retained (active) |
| `exception_contract.py` | 3 | `universal_migrator/emit/object_extensions.py`, `universal_migrator/frontends/advanced_python.py`, `universal_migrator/ir/object_nodes.py` | Retained (active) |
| `frontend.py` | 9 | `universal_migrator/cli.py`, `universal_migrator/frontends/advanced_python.py`, `tests/test_grammar_regressions.py` | Retained (active) |
| `optimizer.py` | 10 | `universal_migrator/cli.py`, `universal_migrator/portable.py`, `tests/test_properties.py` | Retained (active) |
| `portable_argparse.py` | 3 | `universal_migrator/emit/portable.py`, `universal_migrator/frontends/python.py`, `universal_migrator/ir/portable.py` | Retained (active) |
| `portable_cli_algorithms.py` | 1 | `universal_migrator/ir/portable.py` | Retained (active) |
| `portable_collections.py` | 4 | `universal_migrator/emit/portable.py`, `universal_migrator/frontends/python.py`, `universal_migrator/ir/portable.py`, `universal_migrator/legacy/portable_inference.py` | Retained (active) |
| `portable_files.py` | 1 | `universal_migrator/emit/portable.py` | Retained (active) |
| `portable_inference.py` | 2 | `universal_migrator/frontends/python.py`, `universal_migrator/ir/portable.py` | Retained (active) |
| `portable_library.py` | 3 | `universal_migrator/frontends/python.py`, `universal_migrator/ir/portable.py`, `universal_migrator/legacy/portable_inference.py` | Retained (active) |
| `portable_regex.py` | 4 | `universal_migrator/frontends/python.py`, `tests/test_stabilization.py` | Retained (active) |
| `project.py` | 14 | `repository_engine/generate.py`, `tests/test_manifest_validation.py`, `tests/test_native_generics_references.py` | Retained (active) |
| `python_runtime.py` | 1 | `universal_migrator/emit/portable.py` | Retained (active) |
| `semantic.py` | 2 | `universal_migrator/cli.py`, `compiler_pipeline/native/verify_program.py` | Retained (active) |
| `workspace.py` | 10 | `repository_engine/generate.py`, `tests/test_csharp_integration.py`, `tests/test_integration.py` | Retained (active) |

## Recommendation

Keep `universal_migrator/legacy/` frozen under `ci/freeze_check.py`. Any future removal should migrate `universal_migrator/emit/portable.py`, `universal_migrator/frontends/python.py`, `universal_migrator/ir/portable.py`, and `repository_engine/generate.py` off the legacy helpers first.
