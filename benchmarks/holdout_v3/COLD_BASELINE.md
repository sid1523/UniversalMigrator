# Holdout v3 — Cold Single-Pass Baseline (50 Fresh Programs)

> Published untouched from `benchmarks/holdout_v3/runner.py`. All 50 programs are MIT-licensed and SHA-256 pinned in `manifest.json`.

## Summary

- **Total programs:** 50
- **Matched (byte-identical vs native toolchain):** 44 (88.0%)
- **Refused (fail-closed):** 0
- **Silent mismatches:** 0

## By Language

| Language | Total | Matched | Refused | Mismatches | Match % |
|---|---:|---:|---:|---:|---:|
| `c` | 7 | 7 | 0 | 0 | 100.0% |
| `cpp` | 6 | 6 | 0 | 0 | 100.0% |
| `csharp` | 6 | 6 | 0 | 0 | 100.0% |
| `java` | 6 | 0 | 6 | 0 | 0.0% |
| `javascript` | 6 | 6 | 0 | 0 | 100.0% |
| `python` | 7 | 7 | 0 | 0 | 100.0% |
| `rust` | 6 | 6 | 0 | 0 | 100.0% |
| `typescript` | 6 | 6 | 0 | 0 | 100.0% |

## Per-Program Results

| ID | Route | Status | Time (ms) |
|---|---|---|---:|
| `py_01_collatz` | `python->rust` | `tested-only` | 4179.6 |
| `py_02_kadane` | `python->rust` | `tested-only` | 4180.1 |
| `py_03_sieve` | `python->rust` | `tested-only` | 3257.4 |
| `py_04_modpow` | `python->rust` | `tested-only` | 3057.1 |
| `py_05_rle` | `python->rust` | `tested-only` | 3086.1 |
| `py_06_gcd_lcm` | `python->rust` | `tested-only` | 2989.7 |
| `py_07_edit_dist` | `python->rust` | `tested-only` | 3604.7 |
| `c_01_popcount` | `c->rust` | `tested-only` | 1059.0 |
| `c_02_digital_root` | `c->rust` | `tested-only` | 837.6 |
| `c_03_bsearch` | `c->rust` | `tested-only` | 863.7 |
| `c_04_fib_iter` | `c->rust` | `tested-only` | 807.7 |
| `c_05_is_palin` | `c->rust` | `tested-only` | 876.0 |
| `c_06_fnv1a` | `c->rust` | `tested-only` | 878.1 |
| `c_07_tri_num` | `c->rust` | `tested-only` | 828.5 |
| `cpp_01_gcd` | `cpp->csharp` | `tested-only` | 3186.0 |
| `cpp_02_power` | `cpp->csharp` | `tested-only` | 3015.6 |
| `cpp_03_sum_sq` | `cpp->csharp` | `tested-only` | 3076.9 |
| `cpp_04_factorial` | `cpp->csharp` | `tested-only` | 3085.0 |
| `cpp_05_is_prime` | `cpp->csharp` | `tested-only` | 3168.6 |
| `cpp_06_collatz` | `cpp->csharp` | `tested-only` | 3077.7 |
| `Java01Gcd` | `java->csharp` | `compiled` | 22093.2 |
| `Java02Fib` | `java->csharp` | `compiled` | 31225.4 |
| `Java03DigitSum` | `java->csharp` | `compiled` | 17486.2 |
| `Java04Primes` | `java->csharp` | `compiled` | 14989.3 |
| `Java05Reverse` | `java->csharp` | `compiled` | 14103.3 |
| `Java06ModPow` | `java->csharp` | `compiled` | 13605.9 |
| `Cs01Sum` | `csharp->java` | `tested-only` | 2324.8 |
| `Cs02Gcd` | `csharp->java` | `tested-only` | 1393.9 |
| `Cs03Fib` | `csharp->java` | `tested-only` | 1461.8 |
| `Cs04Collatz` | `csharp->java` | `tested-only` | 1533.1 |
| `Cs05Fact` | `csharp->java` | `tested-only` | 1475.8 |
| `Cs06Squares` | `csharp->java` | `tested-only` | 1467.2 |
| `rs_01_gcd` | `rust->c` | `tested-only` | 1220.9 |
| `rs_02_fib` | `rust->c` | `tested-only` | 1107.7 |
| `rs_03_collatz` | `rust->c` | `tested-only` | 1038.7 |
| `rs_04_fact` | `rust->c` | `tested-only` | 1078.9 |
| `rs_05_sumsq` | `rust->c` | `tested-only` | 1072.8 |
| `rs_06_is_prime` | `rust->c` | `tested-only` | 1076.3 |
| `js_01_gcd` | `javascript->python` | `tested-only` | 1990.8 |
| `js_02_fib` | `javascript->python` | `tested-only` | 2247.8 |
| `js_03_collatz` | `javascript->python` | `tested-only` | 648.2 |
| `js_04_sum_even` | `javascript->python` | `tested-only` | 615.9 |
| `js_05_digit_sum` | `javascript->python` | `tested-only` | 621.7 |
| `js_06_is_prime` | `javascript->python` | `tested-only` | 694.0 |
| `ts_01_gcd` | `typescript->python` | `tested-only` | 741.2 |
| `ts_02_fib` | `typescript->python` | `tested-only` | 764.0 |
| `ts_03_sum_sq` | `typescript->python` | `tested-only` | 765.1 |
| `ts_04_fact` | `typescript->python` | `tested-only` | 748.1 |
| `ts_05_tri` | `typescript->python` | `tested-only` | 760.9 |
| `ts_06_is_prime` | `typescript->python` | `tested-only` | 704.2 |
