# v0.14 — targeted audit remediation

Scope: the 17 symptoms in `validation/input-audit.md`. Tests in `test_audit_v14.py` use independent, small reproductions of the described symptoms, not the auditor's original scripts (which were not included). This is not an exhaustive audit or proof of absence of defects.

| ID | Disposition | Change / boundary |
|---|---|---|
| A01 | Tested fix | Java reserved words, literals and restricted identifiers rejected. No mandatory JDK parse of all strict inputs. |
| A02 | Tested fix | Canonical deduplicated states and successor traversal before limits; eight hash seeds tested. |
| A03 | Tested rejection | C character literals rejected in memory compatibility rather than silently changing width. Other C/C++ differences are not universally modeled. |
| A04 | Tested rejection | Only initial allowlisted standard includes permitted; conditional directives and source-sensitive constructs rejected. |
| A05 | Tested fix, limited ABI | C linkage requested for original definitions; unchanged C caller compiled, linked and executed. Not arbitrary ABI certification. |
| A06 | Mitigated, not closed architecturally | Expanded expression budget 2,048 nodes; emitted size and provenance work bounded. Repeated fragment searches cached. The reported ten-doubling input rejects early. Scalar DAG/SSA emission remains outstanding. |
| A07 | Tested fix | AST occurrence identity and spelling offsets preserve two macro calls at one expansion location. |
| A08 | Tested fix | Nested callable bodies not traversed in outer callable; lambda fixture counted once per call. |
| A09 | Tested fix | Semantic parent context and previous declaration resolve out-of-line member name. |
| A10 | Tested fix | Namespace/global variable initializer inventory. Full static/local/implicit lifetime accounting remains pending. |
| A11 | Tested fix, lexical | Balanced Rust turbofish path segments recognized; not a Rust parser or semantic resolver. |
| A12 | Tested fix | Python tokenize.detect_encoding, original byte hash retained. |
| A13 | Tested fix | Whitespace-independent C# arrow token candidate. |
| A14 | Tested fix | Reject duplicate normalized ZIP paths and duplicate pinned manifest identities; aggregate uncompressed size bound. |
| A15 | Tested fix | islice bounds iterator before fetching the next entry; iterator failures recorded without discarding previous scan records. |
| A16 | Tested fix | Missing directory or walk failure is reported; failed or partial CLI exits 2. |
| A17 | Tested fix, restricted | Dependency groups selected callee-first, SCCs atomic, retries for blocked groups; tests cover caller/callee and mutual recursion. Full repeated extraction remains. |

## Additional audit gates

- MIR `validate_derivation(graph, function)` replays derivation against an independently authenticated structured function. Analysis report records HIR digest. Ordinary structural SSA validation remains intentionally distinct. No certificate signature or source authenticity guarantee.
- API inventory runs Clang with POSIX address-space and output file limits, timeouts, source/AST/node/depth/dependency limits; records compiler identity/version, arguments and dependency SHA-256. JSON parsing is bounded by input byte cap, not a streaming parser; post-compile hashes are not an atomic snapshot. Trusted compiler invocations are not a sandbox. Other frontends may have different limits.
- Corpus report records file and origin prevalence and separate binding classes. Global file limits still permit biased sampling; full stratified 1,200-repository collection remains unimplemented/unverified.
- Collection supports resuming a checksum-bearing manifest with `--resume`. Tested against locally fabricated pinned ZIP, not a live network request. Archive scanning limits aggregate declared uncompressed size and member count; total wall-clock and full corpus resource isolation are not yet guaranteed.
- The mapping runner still covers 55 existing C/C++ templates; no Rust execution or generalized failure/errno/FP/ownership proof. No top-50 new semantic operation claim.
- Supported release Python version is 3.12+; actual tests here use 3.13. Earlier versions are not certified. POSIX resource limits are required for API inventory.
- Prior 1,200-repository collection, five whole-project migrations, universal managed MIR, broad pointer/ownership semantics, full C/C++ semantic extraction, and production-scale performance goals remain outstanding. No new upstream corpus was available or collected for this repair release.

## Reproduce

```
python -m unittest test_audit_v14 -v
python -m unittest discover -v
python -m compiler_pipeline.mapping_tests mappings.json --trusted
```

Historical v0.13 evidence is under `validation/historical/v0.13/`; do not use its counts as fresh v0.14 measurements.
