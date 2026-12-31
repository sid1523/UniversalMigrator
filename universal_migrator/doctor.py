"""Environment and toolchain readiness probe for Universal Migrator."""
from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from compiler_pipeline.native_tools import rust_linker_available

_TOOLS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("gcc", ("--version",)),
    ("g++", ("--version",)),
    ("clang", ("--version",)),
    ("clang++", ("--version",)),
    ("javac", ("-version",)),
    ("java", ("-version",)),
    ("dotnet", ("--version",)),
    ("csc", ("-version",)),
    ("rustc", ("--version",)),
    ("node", ("--version",)),
    ("cargo", ("--version",)),
    ("docker", ("--version",)),
    ("opt", ("--version",)),
    ("llvm-as", ("--version",)),
    ("lli", ("--version",)),
    ("alive-tv", ("--version",)),
    ("FileCheck", ("--version",)),
    ("lit", ("--version",)),
)

_PYTHON_PACKAGES: tuple[tuple[str, str], ...] = (
    ("pygments", "core"),
    ("pycparser", "c-rust"),
    ("pytest", "dev"),
    ("ruff", "dev"),
    ("pyright", "dev"),
    ("cryptography", "certificates"),
    ("packaging", "packaging"),
    ("llvmlite", "llvm"),
    ("z3", "smt"),
    ("wasmtime", "wasm"),
    ("Cython", "cython"),
)


def _probe_tool(name: str, version_args: tuple[str, ...]) -> dict[str, object]:
    path = shutil.which(name)
    if not path and name == "csc":   # Visual Studio does not put its compiler on PATH
        from compiler_pipeline.routes.roslyn_toolchain import find_csc
        path = next(iter(find_csc() or ()), None)
    if not path:
        return {"available": False, "path": None, "version": None}
    version = None
    try:
        proc = subprocess.run(
            [path, *version_args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip().splitlines()
        if raw:
            version = raw[0].strip()
    except (OSError, subprocess.SubprocessError):
        version = None
    return {"available": True, "path": path, "version": version}


def _probe_package(mod_name: str, extra: str) -> dict[str, object]:
    spec = importlib.util.find_spec(mod_name)
    return {"available": spec is not None, "extra": extra}


def collect_report() -> dict[str, object]:
    """Collect local toolchain, Python extra, and capability readiness."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {name: pool.submit(_probe_tool, name, args) for name, args in _TOOLS}
        tools = {name: fut.result() for name, fut in futs.items()}
    packages = {mod: _probe_package(mod, extra) for mod, extra in _PYTHON_PACKAGES}
    warnings: list[str] = []

    javac_ver = str(tools["javac"]["version"] or "")
    java_ver = str(tools["java"]["version"] or "")
    if tools["javac"]["available"] and tools["java"]["available"]:
        if "17" in javac_ver and "1.8" in java_ver:
            warnings.append(
                "PATH resolves javac 17 but java 1.8; compiled Java 17 classfiles require the JDK's sibling java binary."
            )

    rust_can_link = bool(tools["rustc"]["available"]) and rust_linker_available()
    if tools["rustc"]["available"] and not rust_can_link:
        warnings.append(
            "rustc is installed, but linking native Rust binaries failed (e.g., MSVC link.exe not on PATH); only --emit=metadata/--emit=mir typechecks will work."
        )

    has_c_compiler = bool(tools["clang"]["available"] or tools["gcc"]["available"])
    has_cpp_compiler = bool(tools["clang++"]["available"] or tools["g++"]["available"])
    from compiler_pipeline.routes.node_toolchain import find_typescript
    try:
        compiler = str(find_typescript())
    except ValueError:
        compiler = None
    tools["typescript"] = {"available": compiler is not None, "path": compiler, "version": None}
    from pathlib import Path

    from compiler_pipeline.java_csharp import JavaCSharpError, _jdk
    from compiler_pipeline.routes.roslyn_toolchain import find_csc
    try:
        jdk = bool(_jdk())
    except (JavaCSharpError, OSError, subprocess.SubprocessError):
        jdk = False
    from compiler_pipeline.routes.javac_toolchain import find_jdk17
    try:
        jdk17_ok = bool(find_jdk17())
    except (RuntimeError, OSError, subprocess.SubprocessError):
        jdk17_ok = False
    csc_cmd = find_csc()
    roslyn_dlls_ok = bool(
        csc_cmd and (Path(csc_cmd[0]).resolve().parent / "Microsoft.CodeAnalysis.CSharp.dll").is_file()
    )

    capabilities = {
        "c_rust": {
            "ready": bool(packages["pycparser"]["available"] and rust_can_link),
            "requires": ["pycparser>=3", "rustc with linker"],
            "comparison_ready": bool(packages["pycparser"]["available"] and rust_can_link and has_c_compiler),
        },
        "c_rust_clang": {
            "ready": bool(tools["clang"]["available"] and rust_can_link),
            "requires": ["clang", "rustc with linker"],
        },
        "c_python": {
            "ready": bool(tools["gcc"]["available"]),
            "requires": ["gcc (C11)", "python>=3.12"],
            "ub_checks_ready": bool(packages["pycparser"]["available"]),
        },
        "javascript_typescript_input": {
            "ready": bool(tools["node"]["available"] and compiler),
            "requires": ["node", "typescript"],
            "compiler": compiler,
        },
        "strict_java_to_python": {
            "ready": bool(tools["javac"]["available"]),
            "requires": ["javac>=17"],
        },
        "java_csharp": {
            "ready": jdk and csc_cmd is not None,
            "requires": ["JDK 17", "Roslyn csc (Visual Studio or UMIG_CSC)"],
        },
        "java_python": {
            "ready": jdk17_ok,
            "requires": ["JDK 17+"],
        },
        "ts_python": {
            "ready": bool(tools["node"]["available"] and compiler),
            "requires": ["node", "typescript"],
        },
        "csharp_java": {
            "ready": bool(roslyn_dlls_ok and jdk17_ok),
            "requires": ["Roslyn csc with Microsoft.CodeAnalysis.CSharp.dll", "JDK 17+"],
        },
        "rust_java": {
            "ready": bool(tools["rustc"]["available"] and jdk17_ok),
            "requires": ["rustc", "JDK 17+"],
            "comparison_ready": bool(rust_can_link and jdk17_ok),
        },
        "cpp_csharp": {
            "ready": bool(has_cpp_compiler and csc_cmd is not None),
            "requires": ["g++ or clang++", "Roslyn csc (Visual Studio or UMIG_CSC)"],
        },
        "rust_c": {
            "ready": bool(tools["rustc"]["available"] and has_c_compiler),
            "requires": ["rustc", "gcc or clang"],
            "comparison_ready": bool(rust_can_link and has_c_compiler),
        },
        "rust_cpp": {
            "ready": bool(tools["rustc"]["available"] and has_cpp_compiler),
            "requires": ["rustc", "g++ or clang++"],
            "comparison_ready": bool(rust_can_link and has_cpp_compiler),
        },
        "python_java": {
            "ready": jdk17_ok,
            "requires": ["python>=3.12", "JDK 17+"],
        },
        "py_migrate": {
            "ready": True,
            "requires": ["python>=3.12 (target compiler for --compare)"],
            "targets": {
                "c": has_c_compiler,
                "cpp": has_cpp_compiler,
                "java": jdk17_ok,
                "rust": rust_can_link,
                "csharp": bool(tools["dotnet"]["available"] or csc_cmd is not None),
                "javascript": bool(tools["node"]["available"]),
                "typescript": bool(tools["node"]["available"] and compiler),
            },
        },
        "strict_csharp_to_python": {
            "ready": bool(tools["dotnet"]["available"]),
            "requires": ["dotnet (.NET 10 SDK)"],
        },
        "native_clang_flow": {
            "ready": bool(tools["clang"]["available"]),
            "requires": ["clang"],
        },
        "native_c_cpp_compile": {
            "ready": has_c_compiler and has_cpp_compiler,
            "requires": ["clang/clang++ or gcc/g++"],
        },
        "rust_compile": {
            "ready": rust_can_link,
            "requires": ["rustc", "native linker"],
        },
        "llvm_analyses": {
            "ready": bool(packages["llvmlite"]["available"]),
            "requires": ["llvmlite"],
        },
        "smt_proofs": {
            "ready": bool(packages["z3"]["available"]),
            "requires": ["z3-solver"],
        },
        "wasm_compare": {
            "ready": bool(packages["wasmtime"]["available"]),
            "requires": ["wasmtime"],
        },
        "cython_backend": {
            "ready": bool(packages["Cython"]["available"]) and has_c_compiler,
            "requires": ["Cython", "clang or gcc"],
        },
        "certificates": {
            "ready": bool(packages["cryptography"]["available"]),
            "requires": ["cryptography"],
        },
        "repository_verify_suite": {
            "ready": bool(tools["docker"]["available"]),
            "requires": ["docker"],
        },
        "alive2_translation_validation": {
            "ready": bool(tools["alive-tv"]["available"] and tools["FileCheck"]["available"] and tools["lit"]["available"]),
            "requires": ["alive-tv", "FileCheck", "lit"],
        },
        "uir_experimental": {
            "ready": True,
            "tier": "frozen-deprecated",
            "requires": ["python>=3.12"],
            "note": (
                "Frozen/deprecated UIR engine. Prefer compiler-backed routes: "
                "java-csharp, c-rust, java-python, ts-python, csharp-java, "
                "cpp-csharp, rust-c, rust-cpp, or opt-in --chained."
            ),
        },
        "legacy_portable": {
            "ready": True,
            "tier": "frozen-deprecated",
            "requires": ["python>=3.12"],
            "note": (
                "Frozen/deprecated --legacy-portable compatibility tier; "
                "source equivalence is not established."
            ),
        },
        "unified_lir_verification": {
            "ready": True,
            "requires": ["python>=3.12"],
            "smt_escalation": bool(packages["z3"]["available"]),
        },
    }

    return {
        "schema": "doctor-report-v1",
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
            "platform": sys.platform,
        },
        "tools": tools,
        "packages": packages,
        "capabilities": capabilities,
        "warnings": warnings,
    }


def format_text(report: dict[str, object]) -> str:
    """Format a doctor report as human-readable text."""
    py = report["python"]
    lines = [
        f"Universal Migrator Doctor (Python {py['version']} on {py['platform']})",
        "",
        "Tools:",
    ]
    for name, info in report["tools"].items():
        if info["available"]:
            ver = f" ({info['version']})" if info["version"] else ""
            lines.append(f"  [ok]      {name}{ver}")
        else:
            lines.append(f"  [missing] {name}")
    lines.append("")
    lines.append("Python extras:")
    for mod, info in report["packages"].items():
        mark = "[ok]     " if info["available"] else "[missing]"
        lines.append(f"  {mark} {mod} (extra: {info['extra']})")
    lines.append("")
    lines.append("Capabilities:")
    for cap, info in report["capabilities"].items():
        tier = info.get("tier")
        if tier == "frozen-deprecated":
            mark = "[frozen] "
        else:
            mark = "[ready]  " if info["ready"] else "[blocked]"
        req = ", ".join(info["requires"])
        suffix = f" -- {info['note']}" if info.get("note") else ""
        lines.append(f"  {mark} {cap} (requires: {req}){suffix}")
    if report["warnings"]:
        lines.append("")
        lines.append("Warnings:")
        for w in report["warnings"]:
            lines.append(f"  - {w}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig doctor", description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")
    args = parser.parse_args(argv)
    report = collect_report()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(format_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
