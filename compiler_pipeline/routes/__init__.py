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
    status: str  # "flagship" | "compiler-backed" | "composed"
    schema: str
    module: str
    description: str
    tier: str = "direct-compiler"  # "direct-compiler" | "uir-engine" | "dynamic" | "composed"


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
        description="Whole-program Java to C# (cross-platform .NET 8/10 and .NET Framework 4.8) with translated JDK reachability and JUnit differential gate.",
        tier="direct-compiler",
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
        tier="direct-compiler",
    ),
    CompilerRoute(
        name="c-cpp",
        source="c",
        target="cpp",
        command="umig c-cpp",
        frontend="clang JSON AST + clang++ C++17/20 compatibility lowering",
        status="compiler-backed",
        schema="c-cpp-v1",
        module="compiler_pipeline.routes.c_cpp",
        description='C11 to Clang-checked C++17/20 with extern "C" linkage preservation, macro projection, keyword renaming, and optional differential gate.',
        tier="direct-compiler",
    ),
    CompilerRoute(
        name="c-python",
        source="c",
        target="python",
        command="umig c-python",
        frontend="gcc -std=c11 -fsyntax-only + UIR + umig-lir-v1 (data_model=host: LLP64 on Windows x64, LP64 on Linux/macOS)",
        status="compiler-backed",
        schema="c-python-v1",
        module="compiler_pipeline.c_python",
        description="C11 to standalone Python 3 via GCC syntax check, UIR/LIR fixed-width helpers, and UB/data-model refusals.",
        tier="uir-engine",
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
        tier="direct-compiler",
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
        tier="direct-compiler",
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
        tier="direct-compiler",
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
        tier="direct-compiler",
    ),
    CompilerRoute(
        name="cpp-csharp",
        source="cpp",
        target="csharp",
        command="umig cpp-csharp",
        frontend="clang++ -Xclang -ast-dump=json (--frontend auto) with builtin C++17 parser fallback + g++ syntax gate",
        status="compiler-backed",
        schema="cpp-csharp-v1",
        module="compiler_pipeline.cpp_csharp",
        description="C++17 to C# via Clang JSON AST (--frontend auto, with builtin parser fallback), C++ value semantics, monomorphized templates, a checked runtime, and a g++/csc differential gate.",
        tier="direct-compiler",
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
        tier="direct-compiler",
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
        tier="direct-compiler",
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
        tier="uir-engine",
    ),
    *(
        CompilerRoute(
            name=f"py-{t}",
            source="python",
            target=t,
            command=f"umig py-migrate --to {t}",
            frontend=(
                "CPython ast + py_direct whole-program type inference"
                if t in ("cpp", "rust", "javascript", "typescript")
                else "CPython ast + py_target desugar + UIR + umig-lir-v1"
            ),
            status="compiler-backed",
            schema="py-target-v1",
            module="compiler_pipeline.py_target",
            description=(
                f"Python 3 to {label} via direct whole-program type inference (opt-in --fallback uir)."
                if t in ("cpp", "rust", "javascript", "typescript")
                else f"Python 3 to {label} via shared UIR+LIR pipeline with modern Python desugaring and CPython differential gate."
            ),
            tier="direct-compiler" if t in ("cpp", "rust", "javascript", "typescript") else "uir-engine",
        )
        for t, label in (
            ("c", "ISO C11"),
            ("cpp", "C++17"),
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
        tier="uir-engine",
    ),
    *(
        CompilerRoute(
            name=f"java-{t}",
            source="java",
            target=t,
            command=f"umig migrate --from java --to {t}",
            frontend="javac 17 attributed AST + umig statement tree + compiled Java library",
            status="compiler-backed",
            schema="dynamic-v1",
            module="compiler_pipeline.dynamic",
            description=f"Java 17 to {label} with Java's own values, objects and library in the target's runtime.",
            tier="dynamic",
        )
        for t, label in (("c", "C11"), ("cpp", "C++17"), ("rust", "safe Rust 2021"), ("javascript", "JavaScript"), ("typescript", "TypeScript"))
    ),
    *(
        CompilerRoute(
            name=f"{short}-{t}",
            source=source,
            target=t,
            command=f"umig migrate --from {source} --to {t}",
            frontend=(
                "TypeScript ts.createProgram"
                if t in ("javascript", "typescript")
                else "TypeScript transpileModule (ES5) + umig statement tree + compiled JavaScript library"
            ),
            status="compiler-backed",
            schema="dynamic-v1",
            module="compiler_pipeline.dynamic",
            description=text,
            tier="dynamic",
        )
        for source, short, label in (("javascript", "js", "JavaScript"), ("typescript", "ts", "TypeScript"))
        for t, text in (
            ("c", f"{label} to C11 with JavaScript's own values, objects and event loop in a C runtime."),
            ("cpp", f"{label} to C++17 with JavaScript's own values, objects and event loop in a C++ runtime."),
            ("java", f"{label} to Java 17 with JavaScript's own values, objects and event loop in a Java runtime."),
            ("csharp", f"{label} to C# (.NET 8) with JavaScript's own values, objects and event loop in a C# runtime."),
            ("rust", f"{label} to safe Rust 2021 with JavaScript's own values, objects and event loop in a Rust runtime."),
            ("typescript", "JavaScript to TypeScript that tsc accepts and that erases to the same program.")
            if source == "javascript"
            else ("javascript", "TypeScript to JavaScript modules with the types erased and the module names resolved."),
        )
    ),
    *(
        CompilerRoute(
            name=f"{source}-{target}",
            source=source,
            target=target,
            command=f"umig migrate --from {source} --to {target}",
            frontend=f"the registered {source} front end, then a path of registered routes",
            status="composed",
            schema="composed-v1",
            module="compiler_pipeline.composed",
            description=f"{source} to {target} over other registered routes; what comes out is compared with the original program.",
            tier="composed",
        )
        for source, targets in (
            ("c", ("csharp", "java", "javascript", "typescript")),
            ("cpp", ("c", "java", "javascript", "python", "rust", "typescript")),
            ("csharp", ("c", "cpp", "javascript", "python", "rust", "typescript")),
            ("rust", ("csharp", "javascript", "python", "typescript")),
        )
        for target in targets
    ),
)


def _index_routes(routes: tuple[CompilerRoute, ...]) -> dict[tuple[str, str], CompilerRoute]:
    by_pair: dict[tuple[str, str], CompilerRoute] = {}
    for route in routes:
        key = (route.source.lower(), route.target.lower())
        if key in by_pair:
            raise ValueError(
                f"duplicate compiler route registration for {key!r}: "
                f"{by_pair[key].name!r} vs {route.name!r}"
            )
        by_pair[key] = route
    return by_pair


_BY_PAIR: dict[tuple[str, str], CompilerRoute] = _index_routes(COMPILER_ROUTES)


def get_route(source: str, target: str) -> CompilerRoute | None:
    """Return the registered compiler-backed route for ``(source, target)``, if any."""
    return _BY_PAIR.get((source.lower(), target.lower()))


def list_routes() -> tuple[CompilerRoute, ...]:
    """Return all registered compiler-backed routes."""
    return COMPILER_ROUTES


FROZEN_LANGUAGES: tuple[str, ...] = (
    "python",
    "c",
    "cpp",
    "java",
    "rust",
    "csharp",
    "javascript",
    "typescript",
)


def prefer_compiler_route(source: str, target: str) -> str | None:
    """Return the preferred CLI command for ``(source, target)`` when a compiler-backed route exists."""
    route = get_route(source, target)
    return route.command if route is not None else None


def find_pivot_candidates(source: str, target: str) -> list[str]:
    """Return valid registered 2-hop pivot languages for ``source -> pivot -> target``.

    Results are ranked deterministically: flagship routes first, then
    ``python`` as a universal hub pivot, then lexicographically.
    """
    src = source.strip().lower()
    dst = target.strip().lower()
    if not src or not dst or src == dst:
        return []
    candidates: list[tuple[int, int, str]] = []
    for pivot in FROZEN_LANGUAGES:
        if pivot in (src, dst):
            continue
        r1 = get_route(src, pivot)
        r2 = get_route(pivot, dst)
        if r1 is None or r2 is None or "composed" in (r1.tier, r2.tier):
            continue
        flagship_score = -sum(1 for r in (r1, r2) if r.status == "flagship")
        hub_score = 0 if pivot == "python" else 1
        candidates.append((flagship_score, hub_score, pivot))
    candidates.sort()
    return [pivot for _fs, _hs, pivot in candidates]


def describe_route(source: str, target: str) -> dict[str, object]:
    """Return structured routing info: direct route (if any) and ranked 2-hop pivots."""
    src = source.strip().lower()
    dst = target.strip().lower()
    direct = get_route(src, dst)
    pivots = find_pivot_candidates(src, dst)
    return {
        "source": src,
        "target": dst,
        "direct_available": direct is not None,
        "direct": (
            {
                "name": direct.name,
                "command": direct.command,
                "status": direct.status,
                "tier": direct.tier,
                "schema": direct.schema,
                "frontend": direct.frontend,
            }
            if direct is not None
            else None
        ),
        "pivot_candidates": pivots,
    }


def route_matrix(languages: tuple[str, ...] = FROZEN_LANGUAGES) -> dict[str, object]:
    """Summarize direct and 2-hop chained coverage across all ordered ``(source, target)`` pairs."""
    direct_pairs: list[str] = []
    chained_pairs: dict[str, list[str]] = {}
    unreachable_pairs: list[str] = []
    for src in languages:
        for dst in languages:
            if src == dst:
                continue
            label = f"{src}->{dst}"
            if get_route(src, dst) is not None:
                direct_pairs.append(label)
            else:
                pivots = find_pivot_candidates(src, dst)
                if pivots:
                    chained_pairs[label] = pivots
                else:
                    unreachable_pairs.append(label)
    total = len(direct_pairs) + len(chained_pairs) + len(unreachable_pairs)
    return {
        "languages": list(languages),
        "total_directed_pairs": total,
        "direct_count": len(direct_pairs),
        "chained_count": len(chained_pairs),
        "unreachable_count": len(unreachable_pairs),
        "direct": direct_pairs,
        "chained_only": chained_pairs,
        "unreachable": unreachable_pairs,
    }


__all__ = [
    "COMPILER_ROUTES",
    "CompilerRoute",
    "FROZEN_LANGUAGES",
    "RouteError",
    "TRAP_EXIT_CODE",
    "build_report",
    "describe_route",
    "find_pivot_candidates",
    "get_route",
    "list_routes",
    "prefer_compiler_route",
    "publish_outputs",
    "route_matrix",
    "sha256_bytes",
    "sha256_file",
]
