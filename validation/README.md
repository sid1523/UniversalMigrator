# Validation evidence

See [v0.16 stability](V016.md) for the working-tree results, [the 64-repository comparison](CORPUS_64.md) for the earlier full benchmark, and [the 14 Dec 2026 audit P0/P1 status table](../docs/audit-2026-12-14/STATUS.md) for remediation tracking.

## v0.14 evidence

`input-audit.md` is the supplied audit, not a claim of work performed by this release. `unittest.txt`, `focused-regressions.txt`, `release-summary.json` and `mapping-differential.json` record the v0.14 release measurements. Earlier archived release snapshots (`validation/historical/**`, `benchmarks/real_codebases/historical/**`) were removed from the working tree to keep the repository lean and remain accessible in git history (tag `evidence-archive-v0.14` on the last snapshot commit).

Later evidence is available in [the invariant proofs and counterexamples](invariants.md) and the [upstream repository benchmark index](../benchmarks/real_codebases/README.md). The index covers the 64-repository benchmark and records unchanged-source attempts and adapted-core results separately.

[Portable semantic expansion](PORTABLE_SEMANTICS.md) records the standalone
corpus, composition, and cross-language verification pass.
