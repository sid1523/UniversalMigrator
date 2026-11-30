# Corpus and API validation (updated v0.14)

## Priorities and implementation boundary

- **SSA:** validate reachable CFG, valid terminator kinds and arities, entry predecessor restrictions, phi edges and types, dominance, exact expression-use sets, variable binding, operation and return types, call slots, literals and typed expression contracts. Check closed-call signatures during whole-program analysis. This is a scalar model; it does not prove equivalence or validate all source-language semantics.
- **C/C++ API extraction:** `analyze api` records compiler declaration names, mangled names, signatures, source offsets, declaration files, macro expansion flags, member/operator calls, constructor-type candidates, indirect calls, allocation expressions, array accesses and catalog candidates. It is translation-unit based, not full C++ semantic extraction. Overloads/templates, implicit destructor calls, function pointers, dependent expressions and system/header build configurations are not fully resolved. The effect inventory is observational, not a sound interprocedural effect system.
- **Scanner:** Python AST; Pygments lexical inventory for C, C++, Rust, Java and C#. Compiler-backed C/C++ mode is opt-in, with explicit lexical fallback if compiler rejects. Comments and strings are excluded from lexical call candidates; declarations and macros can still be counted. No inferred language binding is treated as proof. `.h` is treated as C by default; use appropriate compiler build context for C++ headers.
- **Collection:** GitHub discovery of up to 200 per language by default; pins full commit SHA, optional bounded archive downloads and records SHA-256. Popularity-biased sample, API rate limits and missing licenses may constrain it. It does not run repository code. Archives must match recorded digests before scanning. Actual collection attempt failed for every language because DNS was unavailable. No upstream repository was collected in this release.
- **Ranking:** counts APIs and features by language and evidence mode, linking exact symbol spellings to C/C++/Rust adapter operations. Missing catalog spellings are review candidates, not proven unsupported APIs. The managed catalogs are not available in this index. Counts of lexical candidates are not semantic coverage metrics. Rankings record binding class, file/origin presence and denominators. Global file caps can still bias sampling.
- **Mapping differential tests:** generate C and C++ fixture source directly from 55 existing catalog operation templates. Test defined finite inputs, including ten memory/string templates and signed comparison normalization for `memcmp`/`strcmp`. They are not 55 new missing semantic operations or arbitrary behavior proofs. No new ranked top-50 semantic operation set has been implemented.
- **Memory compatibility:** explicit `memory-compat` maps ten direct C memory/string APIs to existing C++ catalog symbols when Clang identifies the host `/usr/include/string.h` declaration. Reject mapped macro expansion, redefinition, ambiguous binding or target syntax rejection. Uses native pointers/arrays and C++ libc calls; does not prove ranges, overlap, ownership, error semantics or equivalence. Does not change the default strict path. Host-specific; C linkage is requested for source definitions, preprocessor-dependent inputs and character literals are conservatively rejected. Other C/C++ semantic differences and ABI/build settings still require review.
- **Automatic retention:** explicit `mixed --auto` tries supported independent scalar functions and retains rejected functions in C. Dependency-ordered SCC selection with retries, not optimal; no general arbitrary ABI or Rust FFI fallback. Extraction and lowering are still repeated for candidate groups. Existing `--compile` checks relocatable link only. Unsupported retained code is not translated.
- **Remaining:** universal managed MIR, general C/C++ extraction, ownership/effect inference, general pointer/array/string semantics, ranked top-50 missing semantic operations, five verified full real-world migrations, complete 1,200-repo collection. Previous LLVM, SMT and legacy limitations remain.

## Reproduce

Python 3.12+ (release support policy) and Pygments (for lexical scanner); Clang/Clang++ for native semantic inventory, compatibility, and mapping fixtures. Compiler operations require trusted input; subprocess timeouts are not a sandbox. Use isolated environments for externally obtained projects.

```sh
python migrator.py corpus local.json --installed --max-files 1800
python migrator.py corpus local.json path/to/repo1 path/to/repo2
python migrator.py corpus native.json path/to/trusted/source --semantic --trusted
python migrator.py analyze api source.cpp api-output --language cpp --trusted --include-dir include
python migrator.py collect collection.json --count 200 --network --cache benchmark-cache
python migrator.py corpus corpus.json --manifest collection.json --cache benchmark-cache --max-files 100000
python -m compiler_pipeline.mapping_tests mappings.json --trusted
python migrator.py memory-compat source.c compat-output --trusted
python migrator.py mixed source.c mixed-output --auto --trusted --compile
python benchmarks/api_probes.py api-probes.json --trusted
python benchmarks/mixed_installed.py mixed-probes.json --trusted
python -m unittest discover -v
```

`collect` can read `GITHUB_TOKEN` from the environment to manage API rate limits; it is not written to reports. Collection without `--cache` pins metadata only. Resume pinned downloads with `collect resumed.json --resume collection.json --network --cache benchmark-cache`; checksum-bearing entries are preserved and unverified cached files are rejected. `corpus` refuses semantic compilation directly from ZIPs: unpack into a trusted build context separately. Output files/directories must be new. Scan reports include origin labels and relative paths; installed origins are distribution names, not Git repositories. Native analysis reports may contain absolute source/header paths for provenance. Scanning installed package data was a limited local sample, not representative of 1,200 repositories.
