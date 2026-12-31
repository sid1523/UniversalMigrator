# Third-Party Notices

Universal Migrator adapts algorithms, runtime semantics, and helper patterns from
the following permissively licensed open-source repositories. All adapted code
retains compatibility with this repository's MIT License.

Repositories with incompatible copyleft licenses were reviewed and **excluded**
from direct adaptation (for example, `paulirwin/JavaToCSharp` under GNU AGPL-3.0
and `mono/sharpen` under GPL-2.0).

## 1. NightOwl888/J2N (`Apache-2.0`)
- **Repository:** https://github.com/NightOwl888/J2N
- **License:** Apache License, Version 2.0 (also includes portions copyright 2010 by Apache Harmony, Apache-2.0)
- **Copyright:** Copyright (c) Shad Storhaug / Apache Harmony Contributors
- **Used in:** `compiler_pipeline/java_csharp/idiomatic.py`
  - Ordinal string comparison (`CompareOrdinal` / ASCII-guarded `OrdinalIgnoreCase`) and Java-vs-.NET math/rounding edge semantics informing bounded rewrites (`#24`, `#25`).

## 2. immunant/c2rust (`BSD-3-Clause`)
- **Repository:** https://github.com/immunant/c2rust
- **Source reference:** `c2rust-transpile/src/translator/builtins.rs`
- **License:** BSD 3-Clause License
- **Copyright:** Copyright 2017–2019 Galois, Inc., Immunant, Inc.
- **Used in:** `compiler_pipeline/c_rust/expressions.py`, `compiler_pipeline/c_rust/lower.py`
  - GCC/Clang builtin lowering (`__builtin_clz*`, `__builtin_ctz*`, `__builtin_popcount*`, `__builtin_ffs*`, `__builtin_bswap*`, `__builtin_expect`, `__builtin_*_overflow`, `__builtin_signbit*`, `__builtin_isnan`, `__builtin_isfinite`, `__builtin_fabs*`, `__builtin_inf*`, `__builtin_nan*`, `__builtin_mem*`/`__builtin_str*`) adapted to `#![forbid(unsafe_code)]` safe Rust, and structured `switch` fallthrough dispatch.

## 3. twiglet/cs2j (`Apache-2.0` for `CS2JLibrary`)
- **Repository:** https://github.com/twiglet/cs2j
- **Source reference:** `CS2JLibrary/src/CS2JNet/System/{StringSupport,EnumSupport,DateTimeSupport}.java`
- **License:** Apache License, Version 2.0
- **Copyright:** Copyright 2007–2010 Rustici Software, LLC; Copyright 2010–2011 Kevin Glynn (kevin.glynn@twigletsoftware.com)
- **Used in:** `compiler_pipeline/csharp_java/runtime/CsRuntime.java`
  - .NET Unicode whitespace trimming table (`wschars`), `PadLeft`/`PadRight`, `Trim`/`TrimStart`/`TrimEnd`, null-safe `String.Compare`, `String.Split` with `StringSplitOptions`, `Enum.Parse`/`IsDefined`/`GetNames`, and ISO/UTC `DateTime` formatting (`"s"`, `"u"`).

## 4. AeneasVerif/eurydice (`MIT` / `Apache-2.0`)
- **Repository:** https://github.com/AeneasVerif/eurydice
- **Source reference:** `include/eurydice_glue.h`
- **License:** MIT License / Apache License, Version 2.0
- **Copyright:** Copyright (c) 2024 Eurydice Contributors
- **Used in:** `compiler_pipeline/rust_c/runtime/umig_rust_rt.h`, `compiler_pipeline/rust_c/runtime/umig_rust_rt.hpp`
  - Compiler-intrinsic `count_ones` (`__builtin_popcount*` / `__popcnt`), UB-free branchless `rotate_left`/`rotate_right`, slice/vector resize and copy semantics, and endian helper layout.

## 5. FStarLang/karamel (`Apache-2.0` / `MIT`)
- **Repository:** https://github.com/FStarLang/karamel
- **Source reference:** `include/krml/lowstar_endianness.h`
- **License:** Apache License, Version 2.0 / MIT License
- **Copyright:** Copyright (c) 2015–2016 Jonathan Protzenko and Microsoft Research; Copyright (c) INRIA and Microsoft Corporation
- **Used in:** `compiler_pipeline/rust_c/runtime/umig_rust_rt.h`, `compiler_pipeline/rust_c/runtime/umig_rust_rt.hpp`
  - Portable `memcpy`-based unaligned endian loads/stores (`load{16,32,64}_{le,be}`, `store{16,32,64}_{le,be}`) and cross-platform byte-swap macros (`_byteswap_*`, `__builtin_bswap*`, portable fallback).
