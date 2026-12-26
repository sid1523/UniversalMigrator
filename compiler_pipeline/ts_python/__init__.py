"""Compiler-backed TypeScript/JavaScript -> Python 3.12+ migration route.

Uses the real TypeScript compiler API (``ts.createProgram`` +
``program.getTypeChecker()``) running in Node.js to resolve modules, types,
classes, enums, generics, and async/await before emitting Python 3.12+.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_outputs
from compiler_pipeline.routes.contract import RouteError, build_report, publish_outputs
from universal_migrator.uir.artifacts import check_path
from universal_migrator.uir.frontends.ecma import typescript_path

HERE = Path(__file__).resolve().parent
COMPILER_CJS = HERE / "ts_compiler.cjs"
RUNTIME_PY = HERE / "runtime" / "js_rt.py"
SCHEMA = "ts-python-v1"
FRONTEND = "TypeScript ts.createProgram + TypeChecker"


def _ts_files(paths) -> list[Path]:
    found: list[Path] = []
    exts = {".ts", ".tsx", ".mts", ".cts", ".js", ".mjs", ".cjs"}
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise RouteError(f"no such file or directory: {p}")
        if p.is_file():
            found.append(p.resolve())
        else:
            for item in sorted(p.rglob("*")):
                if item.is_file() and item.suffix.lower() in exts and "node_modules" not in item.parts:
                    found.append(item.resolve())
    return list(dict.fromkeys(found))


def _resolve_node_and_ts() -> tuple[str, str]:
    node = shutil.which("node")
    if not node:
        raise RouteError("Node.js is required for ts-python (node is not on PATH)")
    try:
        ts_js = str(typescript_path())
    except ValueError as exc:
        raise RouteError(f"TypeScript compiler API not found: {exc}") from exc
    return node, ts_js


def _run_node_baseline(node: str, ts_js: str, entry: Path, work: Path, timeout: int) -> subprocess.CompletedProcess[bytes]:
    if entry.suffix.lower() in (".js", ".mjs", ".cjs"):
        return subprocess.run([node, str(entry)], capture_output=True, timeout=timeout, check=False)
    # Transpile entry project to runnable CommonJS in temp dir using tsc API.
    js_out = work / "node-out"
    js_out.mkdir(parents=True, exist_ok=True)
    driver = (
        f"const ts = require({json.dumps(ts_js)});\n"
        f"const fs = require('fs'); const path = require('path');\n"
        f"const entry = {json.dumps(str(entry))};\n"
        f"const outDir = {json.dumps(str(js_out))};\n"
        f"const rootDir = path.dirname(entry);\n"
        f"const opts = {{ allowJs: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, "
        f"moduleResolution: ts.ModuleResolutionKind.Node10, outDir, rootDir, esModuleInterop: true, skipLibCheck: true }};\n"
        f"const prog = ts.createProgram([entry], opts);\n"
        f"const emit = prog.emit();\n"
        f"if (emit.diagnostics && emit.diagnostics.some(d => d.category === ts.DiagnosticCategory.Error)) process.exit(2);\n"
    )
    tr = subprocess.run([node, "-e", driver], capture_output=True, text=True, timeout=timeout, check=False)
    if tr.returncode:
        raise RouteError("TypeScript baseline compilation failed", [(tr.stderr or tr.stdout)[-2000:]])
    out_entry = js_out / (entry.stem + ".js")
    if not out_entry.is_file():
        raise RouteError(f"TypeScript baseline did not emit {out_entry.name}")
    return subprocess.run([node, str(out_entry)], cwd=js_out, capture_output=True, timeout=timeout, check=False)


def migrate(
    sources,
    destination,
    *,
    entry: Path | None = None,
    compare: bool = False,
    trusted: bool = False,
    timeout: int = 120,
) -> dict[str, object]:
    """Translate TypeScript/JavaScript sources to Python 3.12+ using ``ts.createProgram``."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if compare and not trusted:
        raise RouteError("running Node and generated Python requires --trusted for trusted inputs")

    dest = check_path(Path(destination))
    if dest.exists():
        raise RouteError(f"output must be a new directory: {dest}")

    src_files = _ts_files(sources)
    if not src_files:
        raise RouteError("no TypeScript/JavaScript source files found")
    entry_file = Path(entry).resolve() if entry else src_files[0]
    src_lang = "javascript" if entry_file.suffix.lower() in (".js", ".mjs", ".cjs") else "typescript"

    node, ts_js = _resolve_node_and_ts()
    with TemporaryDirectory(prefix="umig-tsp-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "config.json"
        cfg.write_text(
            json.dumps({
                "typescript": ts_js,
                "sources": [str(p) for p in src_files],
                "entry": str(entry_file),
                "outDir": str(gen_dir),
            }),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [node, str(COMPILER_CJS), str(cfg)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        rep_file = gen_dir / "report.json"
        if not rep_file.is_file():
            raise RouteError(
                "ts_compiler.cjs exited without writing report.json",
                [(proc.stderr or proc.stdout)[-4000:]],
            )
        raw = json.loads(rep_file.read_text(encoding="utf-8"))
        if raw.get("status") != "translated":
            raise RouteError(
                f"ts-python {raw.get('status', 'rejected')}",
                raw.get("errors") or [(proc.stderr or proc.stdout)[-2000:]],
            )

        outputs: dict[str, bytes] = {"js_rt.py": RUNTIME_PY.read_bytes()}
        for rel in raw.get("files", []):
            outputs[rel] = (gen_dir / rel).read_bytes()
        for rel, data in outputs.items():
            if rel.endswith(".py"):
                compile(data.decode("utf-8"), rel, "exec")

        status = "compiled"
        comparison = None
        if compare:
            shutil.copyfile(RUNTIME_PY, gen_dir / "js_rt.py")
            node_res = _run_node_baseline(node, ts_js, entry_file, work, timeout)
            py_res = subprocess.run(
                [sys.executable, str(gen_dir / "migrated.py")],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            cmp_res = compare_outputs(
                (node_res.returncode, node_res.stdout, node_res.stderr),
                (py_res.returncode, py_res.stdout, py_res.stderr),
            )
            if not cmp_res["matched"]:
                raise RouteError(
                    "Node and Python outputs differ",
                    [f"diffs={cmp_res['differences']} expected={cmp_res['expected']} actual={cmp_res['actual']}"],
                )
            comparison = {"runs": 1, "matched": 1, "cases": [cmp_res]}
            status = "tested-only"

        report = build_report(
            SCHEMA,
            status=status,
            source_language=src_lang,
            target_language="python",
            frontend=FRONTEND,
            files=sorted(outputs.keys()),
            traps=raw.get("traps", {}),
            errors=raw.get("errors", []),
            counts=raw.get("counts", {}),
            comparison=comparison,
        )
        publish_outputs(dest, outputs, report)
        return report
