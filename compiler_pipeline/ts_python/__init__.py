"""Compiler-backed TypeScript/JavaScript -> Python 3.12+ migration route.

Uses the real TypeScript compiler API (``ts.createProgram`` +
``program.getTypeChecker()``) running in Node.js to resolve modules, types,
classes, enums, generics, and async/await before emitting Python 3.12+.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_outputs, utf8_env
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    new_destination,
    publish_outputs,
    read_translation,
    source_files,
)
from compiler_pipeline.routes.node_toolchain import find_node_and_typescript, node_worker_request
from compiler_pipeline.routes.stdlib_bridge import AdapterRuleSet, AdapterValidationError, merge_adapter_rules
from universal_migrator.cache import INCREMENTAL_CACHE, hash_source_files
from .cleanup import clean_python_layer2
from .tests_gate import run_ts_python_tests_gate

HERE = Path(__file__).resolve().parent
COMPILER_CJS = HERE / "ts_compiler.cjs"
RUNTIME_PY = HERE / "runtime" / "js_rt.py"
MATHS_PY = HERE.parent / "dynamic" / "runtime" / "js_math.py"
# What JSMath takes from js_math.py; a use of Math as a value may be any of them.
_V8_MATHS = re.compile(r"\bJSMath\b(?!\.)|\bJSMath\.(?:a?(?:sin|cos|tan)h?|atan2|exp|expm1|log|log2|log10|log1p|cbrt|pow)\b")
SCHEMA = "ts-python-v1"
FRONTEND = "TypeScript ts.createProgram + TypeChecker"
SUFFIXES = frozenset({".ts", ".tsx", ".mts", ".cts", ".js", ".mjs", ".cjs"})


def _run_node_baseline(
    node: str,
    ts_js: str,
    entry: Path,
    work: Path,
    timeout: int,
    *,
    pre_emitted: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    if entry.suffix.lower() in (".js", ".mjs", ".cjs"):
        return subprocess.run([node, str(entry)], capture_output=True, timeout=timeout, check=False)
    js_out = work / "node-out"
    out_entry = js_out / (entry.stem + ".js")
    if not (pre_emitted and out_entry.is_file()):
        # Transpile entry project to runnable CommonJS in temp dir using tsc API.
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
        if not out_entry.is_file():
            raise RouteError(f"TypeScript baseline did not emit {out_entry.name}")
    return subprocess.run([node, str(out_entry)], cwd=js_out, capture_output=True, timeout=timeout, check=False)


def _resolve_adapter_set(
    adapters: AdapterRuleSet | str | Path | None,
    adapter_packs: tuple[str, ...] | list[str] = (),
) -> AdapterRuleSet | None:
    if adapter_packs:
        try:
            return merge_adapter_rules(adapters, list(adapter_packs))
        except AdapterValidationError as exc:
            raise RouteError(f"invalid adapter rules: {exc}") from exc
    if adapters is None:
        return None
    if isinstance(adapters, AdapterRuleSet):
        return adapters
    try:
        return AdapterRuleSet.from_file(adapters)
    except AdapterValidationError as exc:
        raise RouteError(f"invalid adapter rules: {exc}") from exc


def _serialize_adapter_rules(adapter_set: AdapterRuleSet | None, src_lang: str) -> list[dict[str, object]]:
    if adapter_set is None:
        return []
    out: list[dict[str, object]] = []
    for rule in adapter_set.rules_for_pair(src_lang, "python"):
        if rule.review_required or not rule.target_template:
            continue
        out.append({
            "rule_id": rule.rule_id,
            "source_symbol": rule.source_symbol,
            "op_id": rule.op_id,
            "target_template": rule.target_template,
            "parameters": list(rule.parameters),
            "positional": bool(rule.positional),
            "imports": list(rule.imports),
        })
    return out


def migrate(
    sources,
    destination,
    *,
    entry: Path | None = None,
    compare: bool = False,
    trusted: bool = False,
    timeout: int = 120,
    use_daemon: bool = True,
    clean: bool = False,
    require_smt: bool = False,
    adapters: AdapterRuleSet | str | Path | None = None,
    adapter_packs: tuple[str, ...] | list[str] = (),
    tests: tuple[Path | str, ...] | list[Path | str] = (),
) -> dict[str, object]:
    """Translate TypeScript/JavaScript sources to Python 3.12+ using ``ts.createProgram``."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if (compare or tests) and not trusted:
        raise RouteError("running Node and generated Python requires --trusted for trusted inputs")

    dest = new_destination(destination)
    adapter_set = _resolve_adapter_set(adapters, adapter_packs)

    src_files = source_files(sources, SUFFIXES, skip_dirs=("node_modules",))
    if not src_files:
        raise RouteError("no TypeScript/JavaScript source files found")
    entry_file = Path(entry).resolve() if entry else src_files[0]
    src_lang = "javascript" if entry_file.suffix.lower() in (".js", ".mjs", ".cjs") else "typescript"
    adapter_rules = _serialize_adapter_rules(adapter_set, src_lang)

    cache_key: str | None = None
    if not compare and not tests:
        tool_fp = f"{COMPILER_CJS.stat().st_size}:{RUNTIME_PY.stat().st_size}:{MATHS_PY.stat().st_size}"
        cache_key = INCREMENTAL_CACHE.key_for(
            "ts-python",
            tool_fp,
            {
                "entry": entry_file.as_posix(),
                "clean": bool(clean),
                "require_smt": bool(require_smt),
                "adapters": adapter_rules,
                "adapter_packs": list(adapter_packs),
            },
            hash_source_files(src_files),
        )
        hit = INCREMENTAL_CACHE.get_artifacts(cache_key)
        if hit is not None:
            cached_files, cached_report = hit
            publish_outputs(dest, cached_files, cached_report)
            return cached_report

    node, ts_js = find_node_and_typescript()
    with TemporaryDirectory(prefix="umig-tsp-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "config.json"
        is_ts_entry = entry_file.suffix.lower() in (".ts", ".tsx", ".mts", ".cts")
        cfg_data: dict[str, object] = {
            "typescript": ts_js,
            "sources": [str(p) for p in src_files],
            "entry": str(entry_file),
            "outDir": str(gen_dir),
        }
        if adapter_rules:
            cfg_data["adapterRules"] = adapter_rules
        if compare and use_daemon and is_ts_entry:
            cfg_data["emitBaselineDir"] = str(work / "node-out")
        cfg.write_text(json.dumps(cfg_data), encoding="utf-8")
        if use_daemon:
            server_cmd = [node, str(COMPILER_CJS), "--server", ts_js]
            resp = node_worker_request(server_cmd, {"config": str(cfg)}, timeout=timeout)
            rc = int(resp.get("rc", 0 if resp.get("ok") else 1))
            err = str(resp.get("error") or "")
            proc = subprocess.CompletedProcess(server_cmd, rc, stdout="", stderr=err)
        else:
            proc = subprocess.run(
                [node, str(COMPILER_CJS), str(cfg)],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        raw, files = read_translation(gen_dir, proc, route="ts-python", tool="ts_compiler.cjs")
        outputs = {"js_rt.py": RUNTIME_PY.read_bytes(), **files}
        for rel, data in outputs.items():
            if rel.endswith(".py"):
                compile(data.decode("utf-8"), rel, "exec")
        outputs, _clean_stats = clean_python_layer2(
            outputs,
            use_egraph=clean,
            require_smt=require_smt,
        )
        bodies = (re.sub(r"(?m)^from js_rt import .*$", "", d.decode("utf-8")) for r, d in outputs.items() if r.endswith(".py") and r != "js_rt.py")
        if any(_V8_MATHS.search(body) for body in bodies):
            outputs["js_math.py"] = MATHS_PY.read_bytes()
        for rel, data in outputs.items():
            if rel.endswith(".py"):
                compile(data.decode("utf-8"), rel, "exec")

        status = "compiled"
        comparison = None
        if compare:
            if raw.get("baseline_error"):
                raise RouteError("TypeScript baseline compilation failed", [str(raw["baseline_error"])[-2000:]])
            for rel, data in outputs.items():
                target_path = gen_dir / rel
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(data)
            pre_emitted = bool(raw.get("baseline_emitted"))
            with ThreadPoolExecutor(max_workers=2) as pool:
                node_fut = pool.submit(
                    _run_node_baseline,
                    node,
                    ts_js,
                    entry_file,
                    work,
                    timeout,
                    pre_emitted=pre_emitted,
                )
                py_fut = pool.submit(
                    subprocess.run,
                    [sys.executable, str(gen_dir / "migrated.py")],
                    env=utf8_env(),
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
                node_res = node_fut.result()
                py_res = py_fut.result()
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

        extra: dict[str, object] = {}
        if tests:
            test_files = source_files(tests, SUFFIXES, skip_dirs=("node_modules",))
            if not test_files:
                raise RouteError("no JS/TS test files found for --tests")
            for rel, data in outputs.items():
                target_path = gen_dir / rel
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(data)
            gate_res = run_ts_python_tests_gate(src_files, test_files, gen_dir)
            extra["tests_gate"] = gate_res
            for rel_test in gate_res.get("generated_tests", ()):
                tp = gen_dir / str(rel_test)
                if tp.is_file():
                    outputs[str(rel_test)] = tp.read_bytes()
            if gate_res["untranslated"]:
                raise RouteError("the test gate cannot translate every line of these tests", list(gate_res["untranslated"]))
            if not gate_res["tests"]:
                raise RouteError("the test files hold no tests that the gate can run")
            not_run = gate_res.get("not_run")
            if gate_res.get("different"):
                raise RouteError(
                    "Node and Python test outcomes differ",
                    [f"different={gate_res['different']}", *map(str, not_run if isinstance(not_run, list) else [])],
                )
            status = "tested-only"
        if adapter_set is not None:
            extra["adapters"] = adapter_set.metadata(src_lang, "python")
            extra["adapters_applied"] = list(raw.get("adapters_applied", []))
        elif raw.get("adapters_applied"):
            extra["adapters_applied"] = list(raw.get("adapters_applied", []))
        if adapter_packs:
            extra["adapter_packs"] = list(adapter_packs)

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
            extra=extra or None,
        )
        publish_outputs(dest, outputs, report)
        if cache_key is not None:
            INCREMENTAL_CACHE.put_artifacts(cache_key, outputs, report)
        return report
