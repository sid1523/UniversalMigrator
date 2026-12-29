"""Compiler-backed Java 17 -> Python 3.12+ migration route."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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
from compiler_pipeline.routes.javac_toolchain import (
    DEFAULT_JVM_FLAGS,
    JAVAC_EXPORTS,
    compile_helper_jar,
    find_jdk17,
    java_binary,
    java_worker_request,
    javac_binary,
    route_cache_root,
    run_java,
)
from compiler_pipeline.routes.stdlib_bridge import (
    AdapterRuleSet,
    AdapterValidationError,
    merge_adapter_rules,
)
from universal_migrator.cache import INCREMENTAL_CACHE, hash_source_files

from .cleanup import cleanup_python, referenced_runtime_names, treeshake_runtime
from .tests_gate import (
    generate_pytest_files,
    run_and_compare_tests,
    summarize_unexecuted_tests,
)

HERE = Path(__file__).resolve().parent
RUNTIME_PY = HERE / "runtime" / "java_rt.py"
SCHEMA = "java-python-v1"
FRONTEND = "javac 17 attributed AST"


def _java_files(paths) -> list[Path]:
    return [p for p in source_files(paths, frozenset({".java"})) if p.name not in ("module-info.java", "package-info.java")]


def _translator_jar(jdk_home: Path) -> Path:
    sources = sorted(HERE.glob("*.java"))
    if not sources:
        raise RouteError("JavaPythonTranslator.java is missing")
    return compile_helper_jar(
        jdk_home,
        sources,
        route_cache_root("java-python"),
        jar_name="java-python-translator.jar",
    )


_CRASH = re.compile(rb'^Exception in thread "main" (?P<name>[\w.$]+)(?:: (?P<text>[^\r\n]*))?', re.M)


def _plain_crash(run: subprocess.CompletedProcess[bytes]) -> tuple[int, bytes, bytes]:
    """The result of a run, with the stack trace of an uncaught exception left out: its frames name another language's code.

    The exception, its message and all that was printed before it still count. The one message left out is the text the
    JVM makes up for a null dereference, which describes the bytecode.
    """
    crash = _CRASH.search(run.stderr or b"") if run.returncode == 1 else None
    if crash is None:
        return run.returncode, run.stdout, run.stderr
    text = crash["text"] or b""
    if crash["name"] == b"java.lang.NullPointerException" and text.startswith(b"Cannot "):
        text = b""
    return 1, run.stdout, run.stderr[:crash.start()] + b"uncaught " + crash["name"] + b": " + text


def _compare_runs_parallel(runs, original, translated, *, label: str) -> dict[str, object]:
    """Run original and translated programs concurrently per case with exact compare_runs semantics."""
    cases = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for spec in runs:
            args = spec.get("args", ()) if isinstance(spec, dict) else list(spec)
            stdin = spec.get("stdin", b"") if isinstance(spec, dict) else b""
            want_fut = pool.submit(original, args, stdin)
            got_fut = pool.submit(translated, args, stdin)
            want = want_fut.result()
            got = got_fut.result()
            cases.append({
                "args": list(args),
                **compare_outputs(
                    _plain_crash(want),
                    _plain_crash(got),
                ),
            })
    failed = [c for c in cases if not c["matched"]]
    matched = len(cases) - len(failed)
    if failed:
        first = failed[0]
        raise RouteError(
            f"{label} differ ({matched}/{len(cases)} matched)",
            [f"diffs={first['differences']} expected={first['expected']} actual={first['actual']}"],
        )
    return {"runs": len(cases), "matched": matched, "cases": cases}


def _compile_jvm(jdk_home: Path, sources: list[Path], libraries: list[Path], classpath: list[str], out_dir: Path, timeout: int) -> Path:
    classes = out_dir / "jvm-classes"
    classes.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(javac_binary(jdk_home)),
        "-encoding", "UTF-8",
        "-proc:none",
        "-d", str(classes),
    ]
    if classpath:
        cmd += ["-cp", ":".join(classpath) if sys.platform != "win32" else ";".join(classpath)]
    cmd += [str(p) for p in [*sources, *libraries]]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode:
        raise RouteError("javac compilation of original Java failed", [(proc.stderr or proc.stdout)[-4000:]])
    return classes


def _resolve_adapters(
    adapters: str | Path | AdapterRuleSet | None,
    adapter_packs: tuple[str, ...] | list[str] = (),
) -> AdapterRuleSet | None:
    if adapter_packs:
        if isinstance(adapters, AdapterRuleSet):
            try:
                pack_set = merge_adapter_rules(None, list(adapter_packs))
            except AdapterValidationError as exc:
                raise RouteError(f"invalid --adapter-pack: {exc}") from exc
            return AdapterRuleSet(rules=(*adapters.rules, *pack_set.rules), metadata_map=dict(pack_set.metadata_map))
        try:
            return merge_adapter_rules(adapters, list(adapter_packs))
        except AdapterValidationError as exc:
            raise RouteError(f"invalid --adapters/--adapter-pack: {exc}") from exc
    if adapters is None:
        return None
    if isinstance(adapters, AdapterRuleSet):
        return adapters
    try:
        return AdapterRuleSet.from_file(adapters)
    except AdapterValidationError as exc:
        raise RouteError(f"invalid --adapters file: {exc}") from exc


def _write_adapter_directives(rule_set: AdapterRuleSet, path: Path) -> int:
    """Serialize java->python override rules as simple JSON-lines for JavaPythonTranslator."""
    rules = rule_set.rules_for_pair("java", "python")
    lines: list[str] = []
    for rule in rules:
        if rule.target_template is None or rule.review_required:
            continue
        lines.append(
            json.dumps(
                {
                    "id": rule.rule_id,
                    "symbol": rule.source_symbol,
                    "template": rule.target_template,
                    "params": list(rule.parameters),
                    "positional": rule.positional,
                    "imports": list(rule.imports),
                    "arity": rule.arity,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return len(lines)


def migrate(
    sources,
    destination,
    *,
    main: str | None = None,
    libraries=(),
    classpath=(),
    compare_runs=(),
    tests=(),
    trusted: bool = False,
    timeout: int = 180,
    use_daemon: bool = True,
    clean: bool = True,
    adapters: str | Path | AdapterRuleSet | None = None,
    adapter_packs: tuple[str, ...] | list[str] = (),
) -> dict[str, object]:
    """Translate Java sources to Python 3.12+ using ``javac 17``'s attributed AST."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if isinstance(tests, (str, Path)):
        test_inputs = (tests,)
    else:
        test_inputs = tuple(tests or ())
    if compare_runs and not trusted:
        raise RouteError("running JVM and generated Python requires --trusted for trusted inputs")
    if compare_runs and not main:
        raise RouteError("--compare requires --main")

    dest = new_destination(destination)

    src_files = _java_files(sources)
    lib_files = _java_files(libraries)
    if not src_files:
        raise RouteError("no Java source files found")

    adapter_set = _resolve_adapters(adapters, adapter_packs)

    cache_key: str | None = None
    if not compare_runs and not test_inputs:
        adapter_fp = [r.rule_id for r in adapter_set.rules_for_pair("java", "python")] if adapter_set else []
        tool_fp = f"{RUNTIME_PY.stat().st_size}:{len(list(HERE.glob('*.java')))}"
        cache_key = INCREMENTAL_CACHE.key_for(
            "java-python",
            tool_fp,
            {
                "main": main,
                "clean": bool(clean),
                "classpath": list(map(str, classpath)),
                "adapters": adapter_fp,
                "adapter_packs": list(adapter_packs),
            },
            hash_source_files([*src_files, *lib_files]),
        )
        hit = INCREMENTAL_CACHE.get_artifacts(cache_key)
        if hit is not None:
            cached_files, cached_report = hit
            publish_outputs(dest, cached_files, cached_report)
            return cached_report

    jdk_home, _ = find_jdk17()
    jar = _translator_jar(jdk_home)
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)

    with TemporaryDirectory(prefix="umig-jp-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "args.txt"
        classes_dir = work / "jvm-classes"
        lines = [f"out {gen_dir}"]
        if main:
            lines.append(f"main {main}")
        if cp_str:
            lines.append(f"classpath {cp_str}")
        if compare_runs and use_daemon:
            lines.append(f"emitClasses {classes_dir}")
        adapters_jsonl: Path | None = None
        if adapter_set is not None:
            adapters_jsonl = work / "adapters.jsonl"
            _write_adapter_directives(adapter_set, adapters_jsonl)
            lines.append(f"adapters {adapters_jsonl}")
        for p in src_files:
            lines.append(f"source {p}")
        for p in lib_files:
            lines.append(f"library {p}")
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        if use_daemon:
            server_cmd = [
                str(java_binary(jdk_home)),
                "-Dfile.encoding=UTF-8",
                *DEFAULT_JVM_FLAGS,
                *JAVAC_EXPORTS,
                "-cp",
                str(jar),
                "JavaPythonTranslator",
                "--server",
            ]
            resp = java_worker_request(server_cmd, {"config": str(cfg)}, timeout=timeout)
            rc = int(resp.get("rc", 0 if resp.get("ok") else 1))
            err = str(resp.get("error") or "")
            proc = subprocess.CompletedProcess(server_cmd, rc, stdout=b"", stderr=err.encode("utf-8"))
        else:
            proc = run_java(
                jdk_home,
                jar,
                "JavaPythonTranslator",
                [str(cfg)],
                timeout=timeout,
                extra_jvm_flags=(*DEFAULT_JVM_FLAGS, *JAVAC_EXPORTS),
            )
        raw, files = read_translation(gen_dir, proc, route="java-python", tool="JavaPythonTranslator")
        rt_source = RUNTIME_PY.read_text(encoding="utf-8")
        used_rt_names: set[str] = set()
        if clean:
            prod_files: dict[str, bytes] = {}
            for rel, data in sorted(files.items()):
                if rel.endswith(".py"):
                    cleaned_src, _ = cleanup_python(data.decode("utf-8"))
                    used_rt_names.update(referenced_runtime_names(cleaned_src))
                    prod_files[rel] = cleaned_src.encode("utf-8")
                else:
                    prod_files[rel] = data
        else:
            prod_files = dict(files)

        test_outputs: dict[str, bytes] = {}
        parsed_tests = []
        canonical_id_map: dict[str, list[str]] = {}
        if test_inputs:
            test_outputs, parsed_tests, canonical_id_map, test_rt_names = generate_pytest_files(
                jdk_home,
                jar,
                src_files,
                lib_files,
                test_inputs,
                prod_files["migrated.py"].decode("utf-8"),
                list(classpath),
                adapters_jsonl,
                use_daemon=use_daemon,
                timeout=timeout,
            )
            used_rt_names.update(test_rt_names)

        if clean:
            rt_out = treeshake_runtime(rt_source, used_rt_names).encode("utf-8")
            outputs = {"java_rt.py": rt_out, **prod_files, **test_outputs}
        else:
            outputs = {"java_rt.py": rt_source.encode("utf-8"), **prod_files, **test_outputs}

        # Bytecode compile check for all emitted Python files.
        for rel, data in outputs.items():
            if rel.endswith(".py"):
                compile(data.decode("utf-8"), rel, "exec")

        status = "compiled"
        comparison = None
        tests_gate = None
        if compare_runs or (test_inputs and trusted):
            for rel, data in outputs.items():
                target = gen_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        if compare_runs:
            if raw.get("classes_emitted") and classes_dir.is_dir() and any(classes_dir.rglob("*.class")):
                classes = classes_dir
            else:
                classes = _compile_jvm(jdk_home, src_files, lib_files, list(classpath), work, timeout)
            full_cp = str(classes) + (sep + cp_str if cp_str else "")
            compare_jvm_flags = ("-Xshare:auto", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1")
            comparison = _compare_runs_parallel(
                compare_runs,
                lambda args, stdin: run_java(
                    jdk_home,
                    full_cp,
                    main,
                    args,
                    stdin=stdin,
                    timeout=timeout,
                    extra_jvm_flags=compare_jvm_flags,
                ),
                lambda args, stdin: subprocess.run(
                    [sys.executable, str(gen_dir / "migrated.py"), *args],
                    env=utf8_env(),
                    input=stdin,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                ),
                label="JVM and Python",
            )
            status = "tested-only"

        if test_inputs:
            test_rel_files = sorted(test_outputs.keys())
            if trusted:
                tests_gate = run_and_compare_tests(
                    jdk_home,
                    src_files,
                    lib_files,
                    parsed_tests,
                    list(classpath),
                    gen_dir,
                    canonical_id_map,
                    test_rel_files,
                    timeout=timeout,
                )
                status = "tested-only"
            else:
                tests_gate = summarize_unexecuted_tests(parsed_tests, test_rel_files)

        report = build_report(
            SCHEMA,
            status=status,
            source_language="java",
            target_language="python",
            frontend=FRONTEND,
            files=sorted(outputs.keys()),
            traps=raw.get("traps", {}),
            errors=raw.get("errors", []),
            counts=raw.get("counts", {}),
            comparison=comparison,
        )
        if tests_gate is not None:
            report["tests_gate"] = tests_gate
        if adapter_set is not None:
            report["adapters"] = {
                **adapter_set.metadata("java", "python"),
                "applied_rule_ids": raw.get("applied_adapters", []),
            }
        if adapter_packs:
            report["adapter_packs"] = list(adapter_packs)
        publish_outputs(dest, outputs, report)
        if cache_key is not None:
            INCREMENTAL_CACHE.put_artifacts(cache_key, outputs, report)
        return report
