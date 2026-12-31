# Enterprise Strangler Showcase 1: C -> Safe Rust

Demonstrates strangling a C library inside a CMake project into `#![forbid(unsafe_code)]` Rust with `--c-abi` staticlib bridge, `CMakeLists.strangle.cmake`, and an unchanged C caller test driver.

## Verify Offline

```bash
python examples/strangler_showcases/c_to_rust/verify.py
```
