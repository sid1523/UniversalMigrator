# P5 100-Item Stratified Offline Corpus Matrix

> Generated offline by `ci/p5_corpus_runner.py`. No item is labeled `proved` or `tested-only` without an actual executed proof/test gate.

## Summary

| Metric | Value |
|---|---:|
| Total items | 100 |
| Real upstream-repo items | 18 |
| In-repo benchmark-module items | 82 |
| Reached (`generated`/`compiled`/`translated`/`tested-only`) | 86 (86.0%) |
| Refused (fail-closed) | 14 |
| Missing / No route | 0 |
| Silent mismatches | 0 |

## By Source Language

| Language | Total | Upstream | Benchmark | Reached | Refused | Reach % |
|---|---:|---:|---:|---:|---:|---:|
| `c` | 13 | 7 | 6 | 12 | 1 | 92.3% |
| `cpp` | 13 | 0 | 13 | 13 | 0 | 100.0% |
| `csharp` | 12 | 0 | 12 | 10 | 2 | 83.3% |
| `java` | 13 | 6 | 7 | 9 | 4 | 69.2% |
| `javascript` | 12 | 5 | 7 | 12 | 0 | 100.0% |
| `python` | 13 | 0 | 13 | 8 | 5 | 61.5% |
| `rust` | 12 | 0 | 12 | 11 | 1 | 91.7% |
| `typescript` | 12 | 0 | 12 | 11 | 1 | 91.7% |

## Results Sample (All 100 Items)

| ID | Kind | Route | LOC | Status | Traps | Time (ms) |
|---|---|---|---:|---|---:|---:|
| `python_01_base64_codec` | `benchmark-module` | `python->rust` | 51 | `generated` | 0 | 596.8 |
| `python_02_bfs_maze` | `benchmark-module` | `python->rust` | 45 | `generated` | 0 | 595.3 |
| `python_03_diff_lcs` | `benchmark-module` | `python->rust` | 49 | `generated` | 0 | 162.9 |
| `python_04_semver_matcher` | `benchmark-module` | `python->rust` | 71 | `generated` | 0 | 162.5 |
| `python_05_ledger` | `benchmark-module` | `python->rust` | 34 | `generated` | 0 | 109.7 |
| `python_06_lru` | `benchmark-module` | `python->rust` | 44 | `generated` | 0 | 113.6 |
| `python_07_primes` | `benchmark-module` | `python->rust` | 37 | `generated` | 0 | 118.7 |
| `python_08_stats` | `benchmark-module` | `python->rust` | 39 | `generated` | 0 | 120.0 |
| `python_09_collect` | `benchmark-module` | `python->rust` | 153 | `refused` | 0 | 35.1 |
| `python_10_api_probes` | `benchmark-module` | `python->rust` | 37 | `refused` | 0 | 34.3 |
| `python_11_capability_expansion` | `benchmark-module` | `python->rust` | 104 | `refused` | 0 | 57.3 |
| `python_12_capability_expansion_round2` | `benchmark-module` | `python->rust` | 36 | `refused` | 0 | 57.4 |
| `python_13_capability_expansion_round3` | `benchmark-module` | `python->rust` | 35 | `refused` | 0 | 52.6 |
| `c_01_smaz` | `upstream-repo` | `c->rust` | 194 | `generated` | 0 | 320.3 |
| `c_02_ini` | `upstream-repo` | `c->rust` | 304 | `generated` | 0 | 328.1 |
| `c_03_re` | `upstream-repo` | `c->rust` | 528 | `generated` | 0 | 416.2 |
| `c_04_aes` | `upstream-repo` | `c->rust` | 572 | `generated` | 0 | 416.7 |
| `c_05_cJSON` | `upstream-repo` | `c->rust` | 3143 | `generated` | 0 | 1944.0 |
| `c_06_parson` | `upstream-repo` | `c->rust` | 2494 | `generated` | 0 | 1953.7 |
| `c_07_xsum_bench` | `upstream-repo` | `c->rust` | 448 | `refused` | 0 | 161.2 |
| `c_08_01_int_wrap` | `benchmark-module` | `c->rust` | 41 | `generated` | 0 | 105.7 |
| `c_09_02_div_shifts` | `benchmark-module` | `c->rust` | 39 | `generated` | 0 | 139.2 |
| `c_10_03_structs_copy_vs_ptr` | `benchmark-module` | `c->rust` | 44 | `generated` | 0 | 149.0 |
| `c_11_04_arrays_ptr_walk` | `benchmark-module` | `c->rust` | 42 | `generated` | 0 | 152.4 |
| `c_12_05_char_buffers` | `benchmark-module` | `c->rust` | 39 | `generated` | 0 | 157.6 |
| `c_13_06_malloc_free` | `benchmark-module` | `c->rust` | 53 | `generated` | 0 | 183.3 |
| `cpp_01_bank` | `benchmark-module` | `cpp->csharp` | 71 | `compiled` | 0 | 2024.5 |
| `cpp_02_hashing` | `benchmark-module` | `cpp->csharp` | 44 | `compiled` | 0 | 1673.7 |
| `cpp_03_lambdas` | `benchmark-module` | `cpp->csharp` | 39 | `compiled` | 0 | 1831.3 |
| `cpp_04_matrix_ops` | `benchmark-module` | `cpp->csharp` | 52 | `compiled` | 0 | 1514.7 |
| `cpp_05_raii` | `benchmark-module` | `cpp->csharp` | 47 | `compiled` | 0 | 1492.8 |
| `cpp_06_shapes` | `benchmark-module` | `cpp->csharp` | 50 | `compiled` | 0 | 1865.7 |
| `cpp_07_shared_graph` | `benchmark-module` | `cpp->csharp` | 56 | `compiled` | 0 | 1950.5 |
| `cpp_08_templates` | `benchmark-module` | `cpp->csharp` | 49 | `compiled` | 0 | 1659.9 |
| `cpp_09_value_copy` | `benchmark-module` | `cpp->csharp` | 56 | `compiled` | 0 | 1731.3 |
| `cpp_10_word_count` | `benchmark-module` | `cpp->csharp` | 41 | `compiled` | 0 | 2140.1 |
| `cpp_11_dijkstra` | `benchmark-module` | `cpp->csharp` | 62 | `compiled` | 0 | 1654.3 |
| `cpp_12_fenwick_tree` | `benchmark-module` | `cpp->csharp` | 57 | `compiled` | 0 | 1542.7 |
| `cpp_13_ini_parser` | `benchmark-module` | `cpp->csharp` | 83 | `compiled` | 0 | 1668.7 |
| `java_01_Base16` | `upstream-repo` | `java->csharp` | 249 | `refused` | 0 | 9998.9 |
| `java_02_Base16InputStream` | `upstream-repo` | `java->csharp` | 81 | `refused` | 0 | 14432.2 |
| `java_03_Constants` | `upstream-repo` | `java->csharp` | 90 | `generated` | 0 | 19095.6 |
| `java_04_CSVException` | `upstream-repo` | `java->csharp` | 46 | `generated` | 13 | 40549.7 |
| `java_05_AnnotationUtils` | `upstream-repo` | `java->csharp` | 358 | `refused` | 0 | 23132.5 |
| `java_06_AppendableJoiner` | `upstream-repo` | `java->csharp` | 313 | `refused` | 0 | 4356.4 |
| `java_07_CsvQuoteParser` | `benchmark-module` | `java->csharp` | 66 | `generated` | 0 | 7723.6 |
| `java_08_IntervalMerger` | `benchmark-module` | `java->csharp` | 60 | `generated` | 0 | 14147.7 |
| `java_09_LruCache` | `benchmark-module` | `java->csharp` | 89 | `generated` | 0 | 12282.2 |
| `java_10_TriePrefix` | `benchmark-module` | `java->csharp` | 75 | `generated` | 0 | 12583.4 |
| `java_11_Main` | `benchmark-module` | `java->csharp` | 7 | `generated` | 0 | 13332.8 |
| `csharp_01_CliFlagParser` | `benchmark-module` | `csharp->java` | 68 | `generated` | 0 | 1061.8 |
| `csharp_02_DateArithmetic` | `benchmark-module` | `csharp->java` | 91 | `generated` | 0 | 216.0 |
| `csharp_03_GlobMatcher` | `benchmark-module` | `csharp->java` | 83 | `generated` | 0 | 334.3 |
| `csharp_04_StateMachine` | `benchmark-module` | `csharp->java` | 116 | `generated` | 0 | 241.0 |
| `csharp_05_bank` | `benchmark-module` | `csharp->java` | 52 | `generated` | 0 | 214.9 |
| `csharp_06_calc` | `benchmark-module` | `csharp->java` | 62 | `generated` | 0 | 169.9 |
| `csharp_07_numbers` | `benchmark-module` | `csharp->java` | 41 | `refused` | 0 | 71.3 |
| `csharp_08_shapes` | `benchmark-module` | `csharp->java` | 37 | `generated` | 0 | 215.8 |
| `csharp_09_words` | `benchmark-module` | `csharp->java` | 30 | `refused` | 0 | 74.3 |
| `csharp_10_Bank` | `benchmark-module` | `csharp->java` | 44 | `generated` | 0 | 258.8 |
| `csharp_11_Shapes` | `benchmark-module` | `csharp->java` | 32 | `generated` | 0 | 237.6 |
| `csharp_12_Temps` | `benchmark-module` | `csharp->java` | 30 | `generated` | 0 | 162.7 |
| `rust_01_bloom_filter` | `benchmark-module` | `rust->c` | 82 | `generated` | 0 | 483.7 |
| `rust_02_huffman` | `benchmark-module` | `rust->c` | 67 | `generated` | 1 | 353.7 |
| `rust_03_json_tokenizer` | `benchmark-module` | `rust->c` | 95 | `generated` | 3 | 365.6 |
| `rust_04_siphash` | `benchmark-module` | `rust->c` | 73 | `generated` | 0 | 369.9 |
| `rust_05_bank` | `benchmark-module` | `rust->c` | 60 | `generated` | 1 | 349.6 |
| `rust_06_calc` | `benchmark-module` | `rust->c` | 55 | `generated` | 2 | 324.5 |
| `rust_07_numbers` | `benchmark-module` | `rust->c` | 40 | `generated` | 2 | 355.2 |
| `rust_08_shapes` | `benchmark-module` | `rust->c` | 35 | `refused` | 0 | 71.4 |
| `rust_09_words` | `benchmark-module` | `rust->c` | 20 | `generated` | 6 | 355.4 |
| `rust_10_01_arith_checked` | `benchmark-module` | `rust->c` | 38 | `generated` | 0 | 352.3 |
| `rust_11_02_unsigned_bits` | `benchmark-module` | `rust->c` | 37 | `generated` | 0 | 328.6 |
| `rust_12_03_casts_saturating` | `benchmark-module` | `rust->c` | 42 | `generated` | 0 | 328.6 |
| `javascript_01_index` | `upstream-repo` | `javascript->python` | 162 | `compiled` | 0 | 2225.2 |
| `javascript_02_index` | `upstream-repo` | `javascript->python` | 170 | `compiled` | 0 | 2178.5 |
| `javascript_03_.commitlintrc` | `upstream-repo` | `javascript->python` | 11 | `compiled` | 0 | 619.6 |
| `javascript_04_.eslintrc` | `upstream-repo` | `javascript->python` | 20 | `compiled` | 1 | 626.9 |
| `javascript_05_.eslintrc.local` | `upstream-repo` | `javascript->python` | 18 | `compiled` | 0 | 671.4 |
| `javascript_06_lru_ttl` | `benchmark-module` | `javascript->python` | 48 | `compiled` | 0 | 677.2 |
| `javascript_07_markdown_table` | `benchmark-module` | `javascript->python` | 56 | `compiled` | 0 | 794.7 |
| `javascript_08_template_engine` | `benchmark-module` | `javascript->python` | 44 | `compiled` | 0 | 794.4 |
| `javascript_09_url_query_parser` | `benchmark-module` | `javascript->python` | 36 | `compiled` | 1 | 716.6 |
| `javascript_10_grid` | `benchmark-module` | `javascript->python` | 25 | `compiled` | 0 | 712.0 |
| `javascript_11_text` | `benchmark-module` | `javascript->python` | 32 | `compiled` | 0 | 764.4 |
| `javascript_12_bank` | `benchmark-module` | `javascript->python` | 38 | `compiled` | 0 | 776.4 |
| `typescript_01_cron_parser` | `benchmark-module` | `typescript->python` | 68 | `compiled` | 0 | 758.8 |
| `typescript_02_event_scheduler` | `benchmark-module` | `typescript->python` | 75 | `compiled` | 0 | 753.1 |
| `typescript_03_roman_numerals` | `benchmark-module` | `typescript->python` | 43 | `compiled` | 0 | 823.0 |
| `typescript_04_union_find` | `benchmark-module` | `typescript->python` | 74 | `compiled` | 0 | 842.4 |
| `typescript_05_bank` | `benchmark-module` | `typescript->python` | 42 | `compiled` | 0 | 890.4 |
| `typescript_06_calc` | `benchmark-module` | `typescript->python` | 48 | `compiled` | 0 | 888.1 |
| `typescript_07_numbers` | `benchmark-module` | `typescript->python` | 22 | `compiled` | 0 | 836.0 |
| `typescript_08_shapes` | `benchmark-module` | `typescript->python` | 21 | `compiled` | 0 | 845.1 |
| `typescript_09_words` | `benchmark-module` | `typescript->python` | 17 | `compiled` | 0 | 816.7 |
| `typescript_10_events` | `benchmark-module` | `typescript->python` | 34 | `compiled` | 0 | 813.1 |
| `typescript_11_stack` | `benchmark-module` | `typescript->python` | 23 | `compiled` | 0 | 676.7 |
| `java_12_AnnotationPlaces` | `benchmark-module` | `java->csharp` | 28 | `generated` | 13 | 26001.4 |
| `java_13_Annotations` | `benchmark-module` | `java->csharp` | 251 | `generated` | 13 | 36019.2 |
| `typescript_12_py_rt` | `benchmark-module` | `typescript->python` | 1254 | `refused` | 0 | 1033.9 |
