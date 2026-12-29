"""Compiler-backed route driver for ``compiler_pipeline.py_direct``.

Conforms to ``compiler_pipeline.routes.contract`` (schema ``py-target-v1``,
``tier="direct-compiler"``), supporting JavaScript, TypeScript, Rust 2021
(``#![forbid(unsafe_code)]``), and C++17.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.cert_hooks import maybe_verify_and_sign
from compiler_pipeline.routes.conformance import find_tool, observe
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
)
from compiler_pipeline.routes.node_toolchain import find_typescript
from compiler_pipeline.routes.stdlib_bridge import AdapterRuleSet, merge_adapter_rules
from repository_engine.trusted_tools import run

from . import TARGETS, translate
from .types import Unsupported

_EXT = {
    "javascript": ".mjs",
    "typescript": ".ts",
    "rust": ".rs",
    "cpp": ".cpp",
}


def _check_python_syntax(path: Path, out_dir: Path | None = None, target: str = "") -> None:
    try:
        src = path.read_text(encoding="utf-8-sig")
        compile(src, str(path), "exec")
    except (OSError, SyntaxError) as exc:
        msg = f"Python syntax check failed for {path.name}: {exc}"
        if out_dir is not None and not out_dir.exists():
            rep = build_report(
                "py-target-v1",
                status="source_error",
                source_language="python",
                target_language=target,
                frontend="CPython ast + py_direct whole-program type inference",
                errors=[msg],
                extra={"tier": "direct-compiler"},
            )
            publish_outputs(out_dir, {}, rep)
        raise RouteError(msg) from exc


def _build_output(out_dir: Path, target: str, *, library: bool) -> tuple[str | None, Path | None]:
    if target == "javascript":
        node = find_tool("node")
        if node is None:
            raise RouteError("missing Node.js runtime (node)")
        return "node", out_dir / "migrated.mjs"
    if target == "typescript":
        node = find_tool("node")
        if node is None:
            raise RouteError("missing Node.js runtime (node)")
        tsc_cmd: list[str] | None = None
        try:
            tsc_js = find_typescript().with_name("tsc.js")
            if tsc_js.is_file():
                tsc_cmd = [node, str(tsc_js)]
        except ValueError:
            pass
        if tsc_cmd is None:
            tsc = find_tool("tsc")
            if tsc is not None:
                tsc_cmd = [tsc]
        if tsc_cmd is not None:
            empty_types = out_dir / "_empty_types"
            empty_types.mkdir(exist_ok=True)
            res = run(
                [*tsc_cmd, "--skipLibCheck", "--typeRoots", str(empty_types),
                 "--target", "ES2022", "--module", "ES2022", "--outDir", str(out_dir / "_js"),
                 str(out_dir / "migrated.ts")],
                cwd=out_dir,
                timeout=60,
            )
            if res.returncode != 0:
                msg = (res.stderr or res.stdout).decode("utf-8", "replace")[:4000]
                raise RouteError("tsc typecheck failed", [msg])
            js_file = out_dir / "_js" / "migrated.js"
            if js_file.is_file():
                return "tsc+node", js_file
        return "node", out_dir / "migrated.ts"
    if target == "rust":
        rustc = find_tool("rustc")
        if rustc is None:
            raise RouteError("missing Rust compiler (rustc)")
        src = out_dir / "src" / "main.rs" if not library else out_dir / "src" / "lib.rs"
        if library:
            cmd = [rustc, "--edition=2021", "-F", "unsafe-code", "--crate-type=lib", "--emit=metadata", "-o", str(out_dir / "libmigrated.rmeta"), str(src)]
            res = run(cmd, cwd=out_dir, env=msvc_rust_env(), timeout=120)
            if res.returncode != 0:
                raise RouteError("rustc build failed", [(res.stderr or res.stdout).decode("utf-8", "replace")[:4000]])
            return "rustc", out_dir / "libmigrated.rmeta"
        exe = out_dir / ("migrated.exe" if os.name == "nt" else "migrated")
        cmd = [rustc, "--edition=2021", "-F", "unsafe-code", "-O", "-o", str(exe), str(src)]
        res = run(cmd, cwd=out_dir, env=msvc_rust_env(), timeout=120)
        if res.returncode != 0:
            raise RouteError("rustc build failed", [(res.stderr or res.stdout).decode("utf-8", "replace")[:4000]])
        return "rustc", exe
    if target == "cpp":
        cxx = find_tool("g++", "clang++")
        if cxx is None:
            raise RouteError("missing C++ compiler (g++ or clang++)")
        src = out_dir / "src" / "migrated.cpp"
        if library:
            obj = out_dir / "migrated.o"
            cmd = [cxx, "-std=c++17", "-O1", "-c", str(src), "-o", str(obj)]
            res = run(cmd, cwd=out_dir, timeout=120)
            if res.returncode != 0:
                raise RouteError(f"{Path(cxx).stem} build failed", [(res.stderr or res.stdout).decode("utf-8", "replace")[:4000]])
            return Path(cxx).stem, obj
        exe = out_dir / ("migrated.exe" if os.name == "nt" else "migrated")
        cmd = [cxx, "-std=c++17", "-O1", str(src), "-o", str(exe)]
        res = run(cmd, cwd=out_dir, timeout=120)
        if res.returncode != 0:
            raise RouteError(f"{Path(cxx).stem} build failed", [(res.stderr or res.stdout).decode("utf-8", "replace")[:4000]])
        return Path(cxx).stem, exe
    raise RouteError(f"unsupported target for py_direct: {target!r}")


def _resolve_adapters(adapters: Path | str | AdapterRuleSet | None, adapter_packs: Sequence[str] | None) -> AdapterRuleSet | None:
    if adapters is None and not adapter_packs:
        return None
    if isinstance(adapters, AdapterRuleSet) and not adapter_packs:
        return adapters
    path = Path(adapters) if isinstance(adapters, (str, Path)) else None
    merged = merge_adapter_rules(path, tuple(adapter_packs or ()))
    if isinstance(adapters, AdapterRuleSet):
        combined = list(adapters.rules) + list(merged.rules)
        return AdapterRuleSet(rules=tuple(combined), source=merged.source)
    return merged if merged.rules else None


def migrate(
    sources: Sequence[Path | str],
    destination: Path | str,
    *,
    target: str,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    adapters: Path | str | AdapterRuleSet | None = None,
    adapter_packs: Sequence[str] | None = None,
    verify_functions: bool = False,
    sign_cert: bool = False,
    cert_key: Path | str | None = None,
    **_: object,
) -> dict[str, object]:
    """Translate Python source file(s) via ``py_direct`` and write outputs + report."""
    if target not in TARGETS:
        raise RouteError(f"unsupported py_direct target: {target!r} (expected one of {', '.join(TARGETS)})")
    if compare and not trusted:
        raise RouteError("pass --trusted (or trusted=True) to execute migrated code for --compare")
    if compare and library:
        raise RouteError("--compare requires an executable program, not --library")

    paths = [Path(s).resolve() for s in sources]
    if not paths:
        raise RouteError("no source files provided")
    if len(paths) != 1:
        raise RouteError("py_direct currently supports single-file Python input; pass --fallback uir for multi-file linking")
    entry = paths[0]
    if not entry.is_file():
        raise RouteError(f"source file not found: {entry}")
    out_dir = Path(destination)
    if out_dir.exists():
        raise RouteError(f"output directory already exists: {out_dir}")

    _check_python_syntax(entry, out_dir=out_dir, target=target)

    source_text = entry.read_text(encoding="utf-8-sig")
    if library:
        # Library modules compile without invoking main(); skip missing-entry errors gracefully.
        pass
    adapter_set = _resolve_adapters(adapters, adapter_packs)
    try:
        generated = translate(source_text, target, adapters=adapter_set)
    except Unsupported as exc:
        raise RouteError(f"py_direct refusal ({target}): {exc}") from exc

    files_map: dict[str, bytes] = {}
    if target == "javascript":
        files_map["migrated.mjs"] = generated.encode("utf-8")
    elif target == "typescript":
        files_map["migrated.ts"] = generated.encode("utf-8")
    elif target == "rust":
        rel = "src/lib.rs" if library else "src/main.rs"
        cargo_toml = (
            '[package]\nname = "migrated"\nversion = "0.1.0"\nedition = "2021"\n\n'
            '[profile.release]\npanic = "abort"\n'
        )
        files_map[rel] = generated.encode("utf-8")
        files_map["Cargo.toml"] = cargo_toml.encode("utf-8")
    elif target == "cpp":
        cmake = (
            "cmake_minimum_required(VERSION 3.16)\nproject(migrated LANGUAGES CXX)\n"
            "set(CMAKE_CXX_STANDARD 17)\nset(CMAKE_CXX_STANDARD_REQUIRED ON)\n"
            + ("add_library(migrated STATIC src/migrated.cpp)\n" if library else "add_executable(migrated src/migrated.cpp)\n")
        )
        files_map["src/migrated.cpp"] = generated.encode("utf-8")
        files_map["CMakeLists.txt"] = cmake.encode("utf-8")

    with TemporaryDirectory(prefix="umig-py-direct-") as tmp:
        stage = Path(tmp) / "out"
        stage.mkdir(parents=True, exist_ok=True)
        for rel, data in sorted(files_map.items()):
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        compiler_used: str | None = None
        artifact: Path | None = None
        status = "generated"
        comparison: dict[str, object] | None = None
        if build and compare:
            with ThreadPoolExecutor(max_workers=2) as pool:
                build_fut = pool.submit(_build_output, stage, target, library=library)
                base_fut = pool.submit(observe, [sys.executable, "-X", "utf8", str(entry)], entry.parent)
                compiler_used, artifact = build_fut.result()
                base_rc, base_out, _ = base_fut.result()
            status = "compiled"
        elif build:
            compiler_used, artifact = _build_output(stage, target, library=library)
            status = "compiled"

        if compare:
            if not build:
                base_rc, base_out, _ = observe([sys.executable, "-X", "utf8", str(entry)], cwd=entry.parent)
            if target in ("javascript", "typescript"):
                node = find_tool("node")
                assert node is not None and artifact is not None
                cmd = [node, str(artifact)]
            else:
                assert artifact is not None
                cmd = [str(artifact)]
            got_rc, got_out, _ = observe(cmd, cwd=stage)
            matched = base_rc == got_rc and base_out == got_out
            comparison = {
                "matched": matched,
                "baseline_exit": base_rc,
                "target_exit": got_rc,
                "source_stdout_sha256": sha256_bytes(base_out),
                "target_stdout_sha256": sha256_bytes(got_out),
            }
            if not matched:
                raise RouteError(
                    f"py_direct differential mismatch ({target})",
                    [
                        f"python exit={base_rc} stdout={base_out[:400]!r}",
                        f"{target} exit={got_rc} stdout={got_out[:400]!r}",
                    ],
                )
            status = "tested-only"

        report = build_report(
            "py-target-v1",
            status=status,
            source_language="python",
            target_language=target,
            frontend="CPython ast + py_direct whole-program type inference",
            files=sorted(files_map),
            traps={},
            errors=[],
            comparison=comparison,
            extra={
                "tier": "direct-compiler",
                "compiler": compiler_used,
                "source_sha256": sha256_bytes(entry.read_bytes()),
            },
        )
        publish_outputs(out_dir, files_map, report)

    if verify_functions or sign_cert:
        maybe_verify_and_sign(
            out_dir=out_dir,
            source_language="python",
            target_language=target,
            source_files=[entry],
            route_report=report,
            verify_functions=verify_functions,
            sign_cert=sign_cert,
            cert_key=Path(cert_key) if cert_key else None,
        )
    return report
