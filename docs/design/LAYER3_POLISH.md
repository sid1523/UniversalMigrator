# Optional Layer-3 Verified LLM Polish (`umig polish`)

Layer 3 is **strictly off by default** (`--provider none`). Layer-1/2 migration,
build, comparison, proof, and signing never import `polish_providers.py` and
never call a model or touch the network.

## Supported Providers (`compiler_pipeline/routes/polish_providers.py`)

| Spec | Locality | Notes |
| --- | --- | --- |
| `none` (default) | Local no-op | Zero model calls, zero network |
| `cmd:<command>` | Local subprocess | Reads JSON prompt on stdin, returns JSON `{"rewritten_source": ..., "rationale": ...}` on stdout |
| `ollama:<model>` or `http://127.0.0.1:<port>[/<model>]` | Local HTTP only | Strictly loopback-only (`localhost` / `127.0.0.1` / `::1`); redirects and non-loopback hosts are rejected |
| `env:openai[:<model>]` / `env:anthropic[:<model>]` | Hosted HTTPS | Uses `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` via stdlib `urllib.request` (no third-party SDKs) |

Before sending code to any non-local / hosted provider, `umig polish` displays
the exact provider name, endpoint host, and sorted list of file paths and
requires explicit interactive confirmation (`--yes` is required for scripted
non-interactive runs; non-TTY / EOF without `--yes` fails closed).

Every provider, and `--build-cmd`, `--test-cmd`, `--baseline-cmd` and
`--target-cmd`, run the project's code on your computer and need `--trusted`.

## Verification Gate & Automatic Revert

Layer-3 polish always writes to a separate `--out-polished <dir>` (never
modifying Layer-2 input) and gates each function rewrite independently:

1. **Coverage guard** (`min_coverage_inputs`, default `2`): refuses to polish
   functions not exercised by at least 2 distinct inputs or test paths.
2. **Diff-size guard** (`max_diff_lines` default `40`, `max_diff_ratio` default
   `0.8` unless shrinking cleanly).
3. **Comment preservation guard** when `preserve_comments = true`.
4. **Syntax, build, traps & static safety**: valid parse/`compile()`, signature
   and annotation stability, zero new `_trap` / `umig_trap` / `exit(70)` /
   `SystemExit(70)`, no new bare `except:` or exception swallows, and no new
   non-deterministic/side-effect/network imports or calls.
5. **Test suite** (`--test-cmd`, must exit `0`, never `70`).
6. **Differential oracle**: `--baseline-cmd` vs `--target-cmd` and/or
   per-function `probe_cases` with deterministic edge-case fuzzing (strict type
   equality, `NaN`, `-0.0`, signed `int32` bounds, Unicode `ß`/`i` cases).
7. **Z3 equivalence check** (`--verify-functions` via `verify_sidecar.FunctionCertifier`).

Failing functions are reverted individually to Layer 2 while accepted siblings
are kept, then the combined file is re-verified. `proof` is `True` only when
every accepted function rewrite is Z3-proved.

## Deterministic Patch Saving & Model-Free Replay

Every Layer-3 run emits:
- `polish.patch`: canonical LF unified diff (sorted paths, no timestamps)
- `polish.manifest.json`: SHA-256 digests (`base_sha256`, `patch_sha256`,
  `output_sha256`, per-file hashes)

Replay reproduces the exact Layer-3 output byte-identically with zero model
calls and zero network using a pure-Python unified patch applier:

```bash
python migrator.py polish out-clean/ --replay out-polished/polish.patch -o replayed/
```

Tampered patches (`patch_sha256` mismatch) and wrong base directories
(`base_sha256` mismatch) are rejected.

## Style Profile (`umig-style.toml`)

Optional TOML configuration loaded strictly via stdlib `tomllib` (unknown keys
and invalid types/ranges are rejected):

```toml
naming_convention = "snake_case"   # snake_case | camelCase | PascalCase | preserve
max_line_length = 100              # int in [40, 400]
indent_width = 4                   # 2 | 4 | 8
quote_style = "preserve"           # single | double | preserve
preserve_comments = true           # bool
preferred_idioms = ["early return"]
max_diff_lines = 40                # int in [1, 500]
max_diff_ratio = 0.8               # float in (0.0, 1.0]
min_coverage_inputs = 2            # int in [1, 1000]
```

## CI Import Guard

`ci/no_ai_guard.py` allowlists `compiler_pipeline/routes/polish_providers.py`
for `{"urllib.request"}` only. `polish.py` imports `polish_providers` lazily
only when `--provider` is not `none`.
