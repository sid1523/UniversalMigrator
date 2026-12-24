# 14 Dec 2026 Audit — P0 & P1 Status Table

Baseline audit: [README.md](README.md) (14 December 2026, base commit `46394ed0d4fbe6d3942a78fce6694ce570b8af2e`).  
Updated for: `v0.16.0` (P0: Lock the ground).

---

## P0 Release-Blocking Defects (§3 and §5)

| ID | Defect | Status | Resolution / Remaining Work | Verification |
|---|---|---|---|---|
| **P0.1** | Shared catalog implementation missing (`adapter_catalogs/shared.py`) | **Closed** | Restored 26 KB `adapter_catalogs/shared.py`. All 6 language catalogs (`c`, `cpp`, `rust`, `java`, `csharp`, `python`) and `compiler_pipeline.library` import cleanly. All 31 top-level CLI `--help`/`--version` paths and 15 `repository` subcommands exit 0. 237/238 packaged modules import cleanly without optional `z3` (238/238 with `.[smt]`). | `test_audit_m1_m2.py::test_p0_1_shared_catalog_and_packaged_gap_data` |
| **P0.2** | Output collisions and accidental replacement (`universal_migrator/uir/pipeline.py`, `artifacts.py`) | **Closed** | `_map_repo_output_paths()` rejects case-folded output collisions. `artifacts.reserve()` and `artifacts.publish()` reject source/output/report overlap, default `overwrite=False` in both CLI and API, stage atomically, and roll back on error. | `test_audit_m1_m2.py::test_p0_2_output_collisions_overwrite_and_report_protection`, `test_uir_stability.py::test_prepublication_rejection` |
| **P0.3** | Successful generation can omit source behavior (`python_fe.py`, `c_preproc.py`, `rust_fe.py`) | **Partially closed (carried over to P1.4)** | **Closed in v0.16:** Python loop `else` is lowered explicitly; `try/else`, multi-except, unsupported `raise`, and unknown Python statements reject via `_reject()`; `c_preproc.py` raises `ValueError` on include depth limit, unsupported `#include`, and invalid `#if`; zero-declaration entries reject in project/CLI modes; identifier recovery requires explicit `--allow-corrections`. **Closed on 22 December 2026:** `universal_migrator/uir/closed.py` runs before every emitter and rejects skipped expressions, unresolved names, functions, types and methods, and pointer or enum misuse, each with a reason; unknown Rust macro calls reject too. **Still open:** 4/37 passing pinned corpus entries still report zero counted declarations/statements; universal per-node disposition ledger (`lowered` / `retained` / `rejected` / `approximated`) lands in P1.4. | `test_uir_stability.py`, `test_uir_preprocessor_fixes.py`, `test_uir_python_fixes.py` |
| **P0.4** | Cache collisions on C preprocessor defines & `--no-opt` propagation (`pipeline.py`, `migrator.py`) | **Closed** | Cache keys serialize a canonical JSON payload (`uir-pipeline-v5`) containing `sorted(defines.items())`, `allow_corrections`, `jdk_key`, `include_main`, and `optimize`, hashed via `content_digest`. `use_cache=False` bypasses the cache completely. `--universal --no-opt` propagates `optimize=False` end to end. | `test_audit_m1_m2.py::test_p0_4_cache_key_boundary_and_flags_parity`, `test_uir_stability.py::test_correction_opt_in_is_cache_isolated` |
| **§5 P0 (Verification)** | Suite runner timeout / exit 124 conflation (`repository_engine/suite.py`) | **Closed** | `_manifest()` restricts `expected_exit_code` to `0..123`. `_run()` maps exit `124` to `status='timeout'` and `125` to `status='error'` before checking `expected_exit`, so two timeouts never produce `matched=True`. | `test_audit_m1_m2.py::test_suite_timeout_124_never_matches` |
| **§5 P0 (Claims)** | Certificate replay & prose-only `proved` (`compiler_pipeline/certificate.py`) | **Closed** | `_validate_evidence()` requires a verifiable proof payload (`finite_proof`, `affine_proof`, `native_finite_proof`, `smt_proof`, or `lir_equivalence_proof`) for `status='proved'`. `_replay_finite_proofs()` always recomputes `semantic_digest` by deserializing `FunctionIR` and rejects `ir: null` or stale internal digests. | `test_audit_m1_m2.py::test_certificate_replay_rejects_null_ir_and_unproved_claims` |

---

## §5 P1 Integration & Verification Tracking

| Item | Area | Status | Notes / Verification |
|---|---|---|---|
| **P1.1** | Closure pruning (`universal_migrator/uir/closure.py`) | **Closed** | Seeds reachability from `main` references and rejects missing exports. Verified by `test_audit_m1_m2.py::test_closure_pruning_keeps_main_refs_and_rejects_missing`. |
| **P1.2** | Plan routing (`universal_migrator/strangle_plan.py`) | **Closed on 22 December 2026** (end-to-end strangler flow stays in P4) | Suites are bound per component: direct, through a dependent, or none, each named in the plan (`test_strangle_plan.py`). `csproj`/managed routing and missing-suite gate (`verification-unavailable`) fixed and verified by `test_audit_m1_m2.py::test_strangle_plan_csproj_routing_and_missing_suite_gate`. |
| **P1.3** | Schema registry (`universal_migrator/schemas.py`) | **Closed** | Aligned `scalar-mir-v1`/`v2` (`functions` as object), `migration-certificate-v1`, nested `doctor-report-v1`, and added `uir-repo-report-v1` and Phase F schemas. Verified by `test_audit_m1_m2.py::test_schemas_nested_and_aligned_with_producers`. |
| **P1.4** | Javac server timeout (`compiler_pipeline/managed_frontend.py`) | **Closed** | `_java_ast_via_server()` uses a bounded reader thread + queue deadline, kills hung processes, and evicts them from `_JAVA_SERVERS`. Verified by `test_audit_m1_m2.py::test_java_ast_server_timeout_kills_hung_process`. |
| **P1.5** | `assess.py` packaged gap data (`universal_migrator/assess.py`, `pyproject.toml`) | **Closed** | Gap descriptions shipped via `universal_migrator/data/portable-capability-gaps.json` and loaded through `importlib.resources`. Verified by `test_audit_m1_m2.py::test_p0_1_shared_catalog_and_packaged_gap_data` and wheel install smoke check. |
