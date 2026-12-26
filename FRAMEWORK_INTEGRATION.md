# Third-party framework integration — initial pass

This is a deliberately contract-based integration layer, not an arbitrary framework-to-framework translator. The existing strict translator is unchanged. No LLM, external model or dependency download is needed by the migration engine. Generated programs require their respective framework dependencies to build or run.

## Selected scope

Five mainstream libraries/frameworks per language were selected using ecosystem surveys, package adoption and engineering coverage; these are not claimed to be an exact popularity ranking. See the machine-readable `framework list` output for individual IDs, language, operations and web-source/target availability. Selection references: https://survey.stackoverflow.co/2026/technology/data ; https://blog.jetbrains.com/go/2026/10/13/python-vs-go/ ; https://lp.jetbrains.com/the-state-of-cpp-2025/ ; https://lp.jetbrains.com/the-state-of-java-2025/ ; https://www.nuget.org/stats ; https://gitranks.com/packages/crates/dependents/1 .

## CLI

Run from repository root using Python 3.12+ (the inventory parser uses `tomllib`):

```sh
python migrator.py framework list
python migrator.py framework inventory /path/to/repository
python migrator.py framework lower examples/frameworks/fastapi-json.txt output-json --source-framework fastapi --target-framework json-c --type i32 --accept-contract
python migrator.py framework web examples/frameworks/fastapi-app.py output-web --source-framework fastapi --target-framework spring --accept-contract
python -m unittest discover -s tests -p test_framework_migration.py
```

Output directories must not exist. The CLI requires explicit acceptance of the restricted semantic contract and unverified per-invocation target build. It does not install dependencies or run source/target programs. `migration-report.json` describes the accepted contract. Inventory is literal dependency evidence only; it does not resolve transitive dependencies, evaluate build conditions or prove APIs are used. Direct declarations are read from requirements.txt, pyproject.toml, Cargo.toml, pom.xml, .csproj and selected single-line CMake declarations. Gradle, Conan, vcpkg, workspace inheritance and other build-system forms are not implemented. Native CMake dependency evidence does not prove source language.

## Implemented operations

* JSON scalar: eight frameworks, signed 32-bit integer, boolean and printable ASCII string without NUL. Compare parsed JSON scalar values, not serialized bytes. Source symbols and argument types must already be canonically bound by caller; the json-c source accepts a typed json_object with default serializer. Generated C output owns a heap string (free by caller) or returns NULL on allocation/input failure. No custom serializer, null, nested generic object or exception equivalence for this fragment operation.
* Integer vector sum: NumPy, pandas, Eigen. Dense one-dimensional signed int32 input, at most one million values, exact signed int64 result; widening is explicit. No nullable, floating, missing values, dynamic axes, dataframe or broadcasting semantics.
* CRC-32/ISO-HDLC: zlib, Boost, Guava, exact unsigned 32-bit result for up to one million readable bytes. Source pointer and length must be valid. No streaming state or alternate polynomial.
* Static JSON web routes: Python FastAPI, Flask and Django source modules with canonical imports and initialization, literal static paths and synchronous single-return handlers. Output native framework projects for FastAPI, Flask, Django, Spring Boot, Axum and ASP.NET Core. Successful GET on exact declared path, status 200, JSON content type and equal parsed JSON only. Static response objects and arrays may be nested within bounds. Middleware, authentication, deployment, dynamic routes, handlers with parameters, other methods, unknown routes, redirects, OpenAPI differences, headers, settings and content negotiation are outside contract. Django target requires DJANGO_SECRET_KEY in the environment. Target build manifests include selected dependency versions, not verified lockfiles.

The fragment mode accepts canonical expressions (Python AST matching, exact trimmed expression for other languages), not arbitrary source functions; source binding and input contracts are caller assertions, not compiler-proven. Use `universal_migrator.frameworks.migration.OPERATIONS` to inspect canonical forms. The web frontend recognizes a whole narrowly constrained Python module. General framework applications must still be rejected, not silently rewritten.

## Validation and counts

All 30 catalog IDs detected from synthetic direct manifests. 14 source+target fragment frameworks; three additional web target frameworks (17 with generation; 13 discovery only). 210 typed fragment generation routes and 18 static web routes, including self-routes. Excluding self-routes: 195 routes. Cross-language routes: 169 (160 fragment, 9 web). This is deterministic generation coverage, not proof for all routes or real-world repository coverage.

Original 257-test regression suite: 248 passed, 9 skipped, 0 failures (153.299 seconds). New framework suite: 9 passed, 0 failures. Tests were run separately; the original regression run was started before the new test file was created. The original translator's only change is CLI dispatch. See validation logs.

Actual native tests: FastAPI/json-c scalar serialization (including int32 edges, ASCII escaping, bool and C ownership), NumPy/pandas signed integer vector sums, zlib/Boost CRC-32 against Python zlib (104 byte sequences), FastAPI HTTP test client for static JSON routes. Flask/Django round-trip source recognition was tested without running those frameworks. All other routes generation-only; missing Rust and C# compilers, Maven and framework dependencies prevent native validation. No external repository corpus measured. The first focused run exposed a C warning and Django AST assignment issue; both corrected before final successful focused run.

Remaining work: real library-version resolution; compiler-backed symbol/type resolution; general HTTP routing and middleware, request validation, database/ORM, networking, testing, GUI, computer vision, CLI, async runtime, OpenSSL and additional operations; native builds of every target; independent cross-framework differential corpus. No production-ready or whole-repository equivalence claim.
