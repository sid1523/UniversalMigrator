# Audit of the 85 previous skips

85 of 85 previously skipped tests passed in the configured rechecks.
The earlier reasons were missing compilers or libraries, optional framework dependencies, and one Windows filename restriction.
The passing environment is recorded for each test.

| Test | Previous classification | Specific reason | Passing environment |
| --- | --- | --- | --- |
| `test_audit_v14.AuditCompiler.test_a03_a04_reject` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_a05_unchanged_c_caller` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_a06_expansion_budget` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_a07_a08_a09_a10_inventory` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_a17_retry_callee` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_mir_derivation` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_audit_v14.AuditCompiler.test_scc_and_provenance` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_capability_expansion_round3.RoundThree.test_ownership_extraction` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_branch_join_and_dependency_invalidation` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_cfg_ssa_loops_and_dominance` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_library_builtin_and_external_rejection` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_mlir_preview_and_missing_tool` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_ownership_extraction_and_unknown` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_real_llvm_pipeline` | Compiler or toolchain | Clang required | Ubuntu 22.04 focused rerun |
| `test_compiler_pipeline.PipelineTests.test_relocation_of_analysis` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.PipelineTests.test_solver_gated_native_output` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_compiler_pipeline.SolverTests.test_equivalence_and_counterexample` | Optional dependency | Z3 shared library unavailable | Ubuntu 22.04 |
| `test_corpus_pipeline.MemoryCompatibilityTests.test_macro_rejected` | Compiler or toolchain | host Clang/libc required | Ubuntu 22.04 |
| `test_corpus_pipeline.MemoryCompatibilityTests.test_memory_compat_differential` | Compiler or toolchain | host Clang/libc required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_auto_mixed` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_c_catalog_link` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_cpp_call_inventory` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_expression_validation` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_generated_mapping_fixtures` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_corpus_pipeline.SSATests.test_invalid_graphs` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_keyword_binding_is_consistent_across_units_and_macro_arguments` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_keyword_rename_rejects_an_argument_also_stringified` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_pointer_conversions_and_character_width_match_c` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_project_ports_two_units_with_shared_angle_header` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_quoted_header_cannot_leave_source_tree` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_cxx_port.CxxPortTests.test_register_and_declared_enum_values_survive_porting` | Compiler or toolchain | requires clang and clang++ | Ubuntu 22.04 |
| `test_framework_migration.FrameworkMigrationTests.test_fastapi_json_c_differential` | Optional dependency | FastAPI, gcc and json-c required | Ubuntu 22.04 |
| `test_framework_migration.FrameworkMigrationTests.test_numpy_pandas_differential` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_migration.FrameworkMigrationTests.test_web_real_http_response` | Optional dependency | FastAPI test client required | Ubuntu 22.04 |
| `test_framework_migration.FrameworkMigrationTests.test_zlib_boost_differential` | Optional dependency | zlib and Boost compilers required | Ubuntu 22.04 |
| `test_framework_round5.FrameworkRound5Tests.test_count_native` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_round5.FrameworkRound5Tests.test_dynamic_http` | Optional dependency | FastAPI and HTTPX required | Ubuntu 22.04 |
| `test_framework_round5.FrameworkRound5Tests.test_http_status_native` | Optional dependency | libcurl required | Ubuntu 22.04 |
| `test_framework_round5.FrameworkRound5Tests.test_json_vector_native` | Optional dependency | FastAPI and json-c required | Ubuntu 22.04 |
| `test_framework_round6.FrameworkRound6Tests.test_extrema_native` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_round6.FrameworkRound6Tests.test_json_native` | Optional dependency | json-c required | Ubuntu 22.04 |
| `test_framework_round7.FrameworkRound7Tests.test_boolean_json` | Optional dependency | FastAPI and json-c required | Ubuntu 22.04 |
| `test_framework_round7.FrameworkRound7Tests.test_dot` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_round7.FrameworkRound7Tests.test_sort` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_round8.FrameworkRound8Tests.test_bool_decode_native` | Optional dependency | json-c required | Ubuntu 22.04 |
| `test_framework_round8.FrameworkRound8Tests.test_matrix_product` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_framework_round8.FrameworkRound8Tests.test_real_source_function` | Optional dependency | FastAPI and json-c required | Ubuntu 22.04 |
| `test_framework_round8.FrameworkRound8Tests.test_transpose_independence` | Optional dependency | NumPy and pandas required | Ubuntu 22.04 |
| `test_llvm_incremental.EGraphTests.test_congruence_and_solver_gate` | Optional dependency | Z3 unavailable | Ubuntu 22.04 |
| `test_llvm_incremental.InclusionTests.test_llvm_pointer_extraction` | Optional dependency | llvmlite unavailable | Ubuntu 22.04 |
| `test_llvm_incremental.MixedTests.test_actual_llvm_analyses` | Compiler or toolchain | Clang unavailable | Ubuntu 24.04 with LLVM 18 |
| `test_llvm_incremental.MixedTests.test_actual_thinlto_link` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_llvm_incremental.MixedTests.test_constant_macros_opt_in` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_llvm_incremental.MixedTests.test_full_link_and_run` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 focused rerun |
| `test_llvm_incremental.MixedTests.test_real_libcall_simplification_respects_nobuiltin` | Compiler or toolchain | Clang unavailable | Ubuntu 24.04 with LLVM 18 |
| `test_llvm_incremental.MixedTests.test_untrusted_and_unsupported_reject` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Extensions.test_native_atomic_and_float` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_flow_ownership.Extensions.test_native_record_layout` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_branch_return_and_scope` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_fail_closed` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_ffi_native_cpp` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_loop_local_and_nested_continue` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_multifile_and_db` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_native_both_directions` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_rust_native` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_flow_ownership.Flow.test_rust_preview` | Compiler or toolchain | Clang unavailable | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_abi_verification` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_branch_local` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_discarded_ub` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_helpers_all_widths` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_isolated_workdirs` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_reject_mutation_memory` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_selected_project` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_native_scalar_semantics.NativeScalarSemanticsTests.test_short_circuit` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_release_regressions.HashTests.test_flow_project_relocation` | Compiler or toolchain | Clang AST extraction unavailable | Ubuntu 22.04 |
| `test_release_regressions.HashTests.test_scalar_semantics_and_provenance_independent` | Compiler or toolchain | Clang AST extraction unavailable | Ubuntu 22.04 |
| `test_repository_engine.RepositoryTests.test_import_real_compiler_evidence_and_reject_stale_header` | Compiler or toolchain | bounded Clang inventory required | Ubuntu 22.04 |
| `test_repository_engine.RepositoryTests.test_native_handoff_multifile_compile_link_and_differential_execution` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_repository_engine_bugfix.BugFixTests.test_snapshot_rejects_unrepresentable_paths_at_capture` | Host limitation | colon is not a valid Windows filename | Ubuntu 22.04 |
| `test_repository_engine_pass2.RepositoryPass2.test_real_clang_cross_translation_unit_candidate` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_repository_engine_pass3.Pass3.test_auto_handoff_actual_multifile_migration` | Compiler or toolchain | Clang required | Ubuntu 22.04 |
| `test_semantic_core.SemanticTests.test_counterexample_certificate` | Compiler or toolchain | Clang not installed | Ubuntu 22.04 |
| `test_semantic_core.SemanticTests.test_frontend` | Compiler or toolchain | Clang not installed | Ubuntu 22.04 |
| `test_semantic_core.SemanticTests.test_native_c_to_rust` | Compiler or toolchain | Rust and Clang required | Ubuntu 22.04 |
| `test_semantic_core.SemanticTests.test_native_differential` | Compiler or toolchain | Clang not installed | Ubuntu 22.04 |
