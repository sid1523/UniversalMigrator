"""Registry of real compiler-backed migration routes.

These routes follow the ``java-csharp`` blueprint: a real compiler frontend
with full symbol/type resolution, a closed-world or fail-closed refusal model,
a direct target emitter with a compact runtime shim layer, and honest
differential evidence reports (``tested-only``, ``proof: false``).
"""
from __future__ import annotations

from dataclasses import dataclass

from .contract import (
    TRAP_EXIT_CODE,
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
    sha256_file,
)


@dataclass(frozen=True)
class CompilerRoute:
    name: str
    source: str
    target: str
    command: str
    frontend: str
    status: str  # "flagship" | "compiler-backed"
    schema: str
    module: str
    description: str


COMPILER_ROUTES: tuple[CompilerRoute, ...] = (
    CompilerRoute(
        name="java-csharp",
        source="java",
        target="csharp",
        command="umig java-csharp",
        frontend="javac 17 attributed AST + JDK src.zip",
        status="flagship",
        schema="java-csharp-v1",
        module="compiler_pipeline.java_csharp",
        description="Whole-program Java to C# (.NET Framework 4.8) with translated JDK reachability and JUnit differential gate.",
    ),
    CompilerRoute(
        name="c-rust",
        source="c",
        target="rust",
        command="umig c-rust",
        frontend="clang JSON AST / pycparser + rustc",
        status="flagship",
        schema="c-rust-v1",
        module="compiler_pipeline.c_rust",
        description="C11 to safe Rust (#![forbid(unsafe_code)]) Cargo crate with optional --c-abi strangler bridge.",
    ),
    CompilerRoute(
        name="c-python",
        source="c",
        target="python",
        command="umig c-python",
        frontend="gcc -std=c11 -fsyntax-only + UIR + umig-lir-v1 (assumed sizeof(long)=8, LP64)",
        status="compiler-backed",
        schema="c-python-v1",
        module="compiler_pipeline.c_python",
        description="C11 to standalone Python 3 via GCC syntax check, UIR/LIR fixed-width helpers, and UB/data-model refusals.",
    ),
    CompilerRoute(
        name="java-python",
        source="java",
        target="python",
        command="umig java-python",
        frontend="javac 17 attributed AST",
        status="compiler-backed",
        schema="java-python-v1",
        module="compiler_pipeline.java_python",
        description="Java to Python 3.12+ using javac symbol/overload resolution, faithful Java arithmetic runtime, and JVM differential gate.",
    ),
    CompilerRoute(
        name="ts-python",
        source="typescript",
        target="python",
        command="umig ts-python",
        frontend="TypeScript ts.createProgram + TypeChecker",
        status="compiler-backed",
        schema="ts-python-v1",
        module="compiler_pipeline.ts_python",
        description="TypeScript/JavaScript to Python 3.12+ with real floats, ES modules, async/await, classes, and Node differential gate.",
    ),
    CompilerRoute(
        name="ts-python-js",
        source="javascript",
        target="python",
        command="umig ts-python",
        frontend="TypeScript ts.createProgram + TypeChecker (allowJs)",
        status="compiler-backed",
        schema="ts-python-v1",
        module="compiler_pipeline.ts_python",
        description="JavaScript (ES modules) to Python 3.12+ via TypeScript's allowJs program and TypeChecker.",
    ),
    CompilerRoute(
        name="csharp-java",
        source="csharp",
        target="java",
        command="umig csharp-java",
        frontend="Roslyn CSharpCompilation + SemanticModel",
        status="compiler-backed",
        schema="csharp-java-v1",
        module="compiler_pipeline.csharp_java",
        description="C# to Java 17 using Roslyn semantic analysis (via Visual Studio csc.exe), LINQ/value-type runtime, and CLR differential gate.",
    ),
    CompilerRoute(
        name="cpp-csharp",
        source="cpp",
        target="csharp",
        command="umig cpp-csharp",
        frontend="g++ -std=c++17 -fsyntax-only (no compiler syntax tree) + own C++ parser and typed lowering",
        status="compiler-backed",
        schema="cpp-csharp-v1",
        module="compiler_pipeline.cpp_csharp",
        description="C++17 to C# with C++ value semantics, monomorphized templates, a checked runtime, and a g++/csc differential gate.",
    ),
    CompilerRoute(
        name="rust-c",
        source="rust",
        target="c",
        command="umig rust-c",
        frontend="rustc --edition=2021 metadata + umig Rust 2021 AST",
        status="compiler-backed",
        schema="rust-c-v1",
        module="compiler_pipeline.rust_c",
        description="Safe Rust 2021 to standalone ISO C11 with checked/wrapping/exact-width runtime and rustc differential gate.",
    ),
    CompilerRoute(
        name="rust-cpp",
        source="rust",
        target="cpp",
        command="umig rust-cpp",
        frontend="rustc --edition=2021 metadata + umig Rust 2021 AST",
        status="compiler-backed",
        schema="rust-cpp-v1",
        module="compiler_pipeline.rust_c",
        description="Safe Rust 2021 to standalone C++17 with checked/wrapping/exact-width runtime and rustc differential gate.",
    ),
    CompilerRoute(
        name="rust-java",
        source="rust",
        target="java",
        command="umig rust-java",
        frontend="rustc --edition=2021 metadata + UIR + umig-lir-v1",
        status="compiler-backed",
        schema="rust-java-v1",
        module="compiler_pipeline.rust_java",
        description="Safe Rust 2021 to standalone Java 17 via UIR+LIR with rustc validation and JVM differential gate.",
    ),
    *(
        CompilerRoute(
            name=f"py-{t}",
            source="python",
            target=t,
            command=f"umig py-migrate --to {t}",
            frontend="CPython ast + py_target desugar + UIR + umig-lir-v1",
            status="compiler-backed",
            schema="py-target-v1",
            module="compiler_pipeline.py_target",
            description=f"Python 3 to {label} via shared UIR+LIR pipeline with modern Python desugaring and CPython differential gate.",
        )
        for t, label in (
            ("c", "ISO C11"),
            ("cpp", "C++17"),
            ("java", "Java 17"),
            ("rust", "Rust 2021"),
            ("csharp", "C#"),
            ("javascript", "JavaScript (ES modules)"),
            ("typescript", "TypeScript (strict)"),
        )
    ),
    CompilerRoute(
        name="python-java",
        source="python",
        target="java",
        command="umig python-java",
        frontend="CPython ast + py_target desugar + UIR + umig-lir-v1",
        status="compiler-backed",
        schema="python-java-v1",
        module="compiler_pipeline.python_java",
        description="Python 3 to Java 17 on the shared engine harness with modern Python desugaring and CPython differential gate.",
    ),
)

_BY_PAIR: dict[tuple[str, str], CompilerRoute] = {
    (route.source, route.target): route for route in COMPILER_ROUTES
}


def get_route(source: str, target: str) -> CompilerRoute | None:
    """Return the registered compiler-backed route for ``(source, target)``, if any."""
    return _BY_PAIR.get((source.lower(), target.lower()))


def list_routes() -> tuple[CompilerRoute, ...]:
    """Return all registered compiler-backed routes."""
    return COMPILER_ROUTES


def prefer_compiler_route(source: str, target: str) -> str | None:
    """Return the preferred CLI command for ``(source, target)`` when a compiler-backed route exists."""
    route = get_route(source, target)
    return route.command if route is not None else None


__all__ = [
    "COMPILER_ROUTES",
    "CompilerRoute",
    "RouteError",
    "TRAP_EXIT_CODE",
    "build_report",
    "get_route",
    "list_routes",
    "prefer_compiler_route",
    "publish_outputs",
    "sha256_bytes",
    "sha256_file",
]
