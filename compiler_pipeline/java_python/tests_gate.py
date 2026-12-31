"""JUnit 5 -> pytest translator and JVM vs pytest side-by-side differential gate."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from compiler_pipeline.java_python.junit_parse import (
    _TYPE_TAG,
    ParsedTestFile,
    _safe_py_id,
    _snake_case,
    parse_junit_files,
)
from compiler_pipeline.java_python.junit_sources import (
    _ASSERTION_RUNTIME_NAMES,
    _ASSERTIONS_JVM_JAVA,
    _ASSERTIONS_STUB_JAVA,
    _PY_ASSERTIONS_RUNTIME,
    _PYTEST_HOOK_PY,
    _SHIM_ANNOTATIONS,
    _UMIG_JUNIT_RUNNER_JAVA,
)
from compiler_pipeline.routes.conformance import utf8_env
from compiler_pipeline.routes.contract import RouteError, read_translation, source_files
from compiler_pipeline.routes.javac_toolchain import (
    DEFAULT_JVM_FLAGS,
    JAVAC_EXPORTS,
    java_binary,
    java_worker_request,
    javac_binary,
    run_java,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# ---- Java tokenizer ------------------------------------------------------------------------


# ---- JUnit 5 pure-Java shim & runner (zero external jars) ----------------------------------


def _write_junit_shim(shim_dir: Path, *, for_jvm: bool) -> list[Path]:
    files: list[Path] = []
    for rel, content in sorted(_SHIM_ANNOTATIONS.items()):
        target = shim_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        files.append(target)
    assertions_target = shim_dir / "org/junit/jupiter/api/Assertions.java"
    assertions_target.parent.mkdir(parents=True, exist_ok=True)
    assertions_target.write_text(_ASSERTIONS_JVM_JAVA if for_jvm else _ASSERTIONS_STUB_JAVA, encoding="utf-8")
    files.append(assertions_target)
    if for_jvm:
        runner_target = shim_dir / "UmigJunitRunner.java"
        runner_target.write_text(_UMIG_JUNIT_RUNNER_JAVA, encoding="utf-8")
        files.append(runner_target)
    return files


# ---- Python assertion runtime embedded cleanly in emitted test_*.py ------------------------


# ---- Python test file emission -------------------------------------------------------------

def _extract_top_level_names(py_source: str) -> set[str]:
    tree = ast.parse(py_source)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _referenced_names(nodes: Sequence[ast.AST]) -> set[str]:
    refs: set[str] = set()
    for root in nodes:
        for node in ast.walk(root):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                refs.add(node.id)
    return refs


def _split_translated_test_module(
    test_py_source: str,
    prod_names: set[str],
) -> tuple[list[str], list[ast.stmt], dict[str, ast.ClassDef], set[str]]:
    """Separate extra imports, test-side statements, class ASTs, and imported runtime names."""
    tree = ast.parse(test_py_source)
    extra_imports: list[str] = []
    rt_names: set[str] = set()
    kept_stmts: list[ast.stmt] = []
    kept_classes: dict[str, ast.ClassDef] = {}
    kept_names: set[str] = set()

    # Pass 1: collect all kept definition names (excluding prod and org_junit_*).
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if node.name in prod_names or node.name.startswith("org_junit_"):
                continue
            kept_names.add(node.name)
            kept_classes[node.name] = node
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in prod_names:
                continue
            kept_names.add(node.name)

    # Pass 2: collect imports and kept statements in original order.
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "java_rt":
            for alias in node.names:
                rt_names.add(alias.name)
            continue
        if isinstance(node, ast.Import):
            mod_names = {a.name for a in node.names}
            if mod_names <= {"sys", "java_rt"}:
                continue
            extra_imports.append(ast.unparse(node))
            continue
        if isinstance(node, ast.ImportFrom):
            extra_imports.append(ast.unparse(node))
            continue
        if isinstance(node, ast.If):
            # Drop `if __name__ == '__main__':`
            if (
                isinstance(node.test, ast.Compare)
                and isinstance(node.test.left, ast.Name)
                and node.test.left.id == "__name__"
            ):
                continue
        if isinstance(node, ast.ClassDef):
            if node.name in kept_names:
                kept_stmts.append(node)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in kept_names:
                kept_stmts.append(node)
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            # Keep _java_name(Cls, ...) only for kept classes.
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "_java_name"
                and call.args
                and isinstance(call.args[0], ast.Name)
            ):
                if call.args[0].id in kept_names:
                    kept_stmts.append(node)
                continue
            # Keep Cls._clinit() only for kept classes.
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr == "_clinit"
                and isinstance(call.func.value, ast.Name)
            ):
                if call.func.value.id in kept_names:
                    kept_stmts.append(node)
                continue
            continue
        if isinstance(node, ast.Assign):
            if all(isinstance(t, ast.Name) and t.id not in prod_names for t in node.targets):
                kept_stmts.append(node)

    return extra_imports, kept_stmts, kept_classes, rt_names


def _find_py_method(cls_node: ast.ClassDef, java_name: str, *, param_type: str | None = None) -> str:
    """Resolve the exact translated Python method name (handling overload mangling)."""
    methods = [n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)]
    if param_type is None:
        if java_name in methods:
            return java_name
        overloaded_zero = f"{java_name}__"
        if overloaded_zero in methods:
            return overloaded_zero
    else:
        tag = _TYPE_TAG.get(param_type, param_type.replace(".", "_"))
        mangled = f"{java_name}__{tag}_"
        if mangled in methods:
            return mangled
        if java_name in methods:
            return java_name
        # Fallback: single matching prefix with 1 parameter
        prefix = f"{java_name}__"
        cands = [m for m in methods if m.startswith(prefix)]
        if len(cands) == 1:
            return cands[0]
    raise RouteError(f"translated method '{java_name}' not found in generated class '{cls_node.name}'")


def _find_py_ctor_factory(cls_node: ast.ClassDef) -> str:
    methods = [n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)]
    if "_new" in methods:
        return "_new"
    if "_new__" in methods:
        return "_new__"
    raise RouteError(f"no zero-arg constructor factory found for test class '{cls_node.name}'")


def _py_literal(val: Any) -> str:
    if isinstance(val, float):
        import math
        if math.isnan(val):
            return "float('nan')"
        if math.isinf(val):
            return "float('inf')" if val > 0 else "float('-inf')"
    return repr(val)


def _assign_test_filenames(parsed_files: Sequence[ParsedTestFile]) -> dict[Path, str]:
    with_tests = [pf for pf in parsed_files if pf.test_classes]
    stems = [_snake_case(pf.file_path.stem) for pf in with_tests]
    counts: dict[str, int] = {}
    for s in stems:
        counts[s] = counts.get(s, 0) + 1
    out: dict[Path, str] = {}
    used: set[str] = set()
    for pf, stem in zip(with_tests, stems):
        base = stem
        if counts[stem] > 1 and pf.package:
            base = f"{_snake_case(pf.package.replace('.', '_'))}_{stem}"
        if not base.startswith("test_"):
            base = f"test_{base}"
        candidate = base
        idx = 2
        while candidate in used:
            candidate = f"{base}_{idx}"
            idx += 1
        used.add(candidate)
        out[pf.file_path] = f"tests/{candidate}.py"
    return out


def _translate_tests_with_javac(
    jdk_home: Path,
    jar: Path,
    src_files: list[Path],
    lib_files: list[Path],
    test_files: list[Path],
    classpath: list[str],
    adapters_jsonl: Path | None,
    *,
    use_daemon: bool,
    timeout: int,
) -> str:
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)
    with TemporaryDirectory(prefix="umig-jp-tests-") as tmp:
        work = Path(tmp)
        shim_dir = work / "shim"
        stub_files = _write_junit_shim(shim_dir, for_jvm=False)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "args.txt"
        lines = [f"out {gen_dir}"]
        if cp_str:
            lines.append(f"classpath {cp_str}")
        if adapters_jsonl is not None and adapters_jsonl.is_file():
            lines.append(f"adapters {adapters_jsonl}")
        for p in test_files:
            lines.append(f"source {p}")
        for p in [*src_files, *lib_files, *stub_files]:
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
        _, files = read_translation(gen_dir, proc, route="java-python tests", tool="JavaPythonTranslator")
        return files["migrated.py"].decode("utf-8")


def generate_pytest_files(
    jdk_home: Path,
    jar: Path,
    src_files: list[Path],
    lib_files: list[Path],
    test_paths,
    prod_migrated_src: str,
    classpath: list[str],
    adapters_jsonl: Path | None,
    *,
    use_daemon: bool = True,
    timeout: int = 180,
) -> tuple[dict[str, bytes], list[ParsedTestFile], dict[str, list[str]], set[str]]:
    """Parse JUnit 5 tests and emit clean, deterministic `tests/test_*.py` files.

    Returns ``(test_outputs, parsed_files, canonical_id_map, required_rt_names)``.
    ``canonical_id_map`` maps ``"<rel_path>::<pytest_fn_name>"`` -> ordered list of canonical
    Java test case IDs (length 1 for ``@Test``, length N for ``@ParameterizedTest``).
    """
    test_files = [
        p for p in source_files(test_paths, frozenset({".java"}))
        if p.name not in ("module-info.java", "package-info.java")
    ]
    if not test_files:
        raise RouteError("no Java test files found in --tests inputs")

    parsed_files = parse_junit_files(test_files)
    test_py_src = _translate_tests_with_javac(
        jdk_home,
        jar,
        src_files,
        lib_files,
        test_files,
        classpath,
        adapters_jsonl,
        use_daemon=use_daemon,
        timeout=timeout,
    )

    prod_names = _extract_top_level_names(prod_migrated_src)
    extra_imports, kept_stmts, kept_classes, test_rt_names = _split_translated_test_module(test_py_src, prod_names)
    needed_rt_names = set(test_rt_names) | _ASSERTION_RUNTIME_NAMES
    rt_import_list = ", ".join(sorted(needed_rt_names))

    # Determine which production symbols are referenced by test-side code.
    test_refs = _referenced_names(kept_stmts)
    imported_prod = sorted(n for n in prod_names if n in test_refs)

    # Render test-side implementation once per file; if multiple test files exist, include
    # all kept test-side helpers (deterministic, handles cross-file test helpers cleanly).
    rel_map = _assign_test_filenames(parsed_files)
    outputs: dict[str, bytes] = {}
    canonical_id_map: dict[str, list[str]] = {}

    for pf in parsed_files:
        if not pf.test_classes:
            continue
        rel = rel_map[pf.file_path]
        # Keep statements belonging to this test file's classes or shared helpers/anon classes.
        other_test_cls_names = {
            tc.py_class_name
            for other in parsed_files
            if other.file_path != pf.file_path
            for tc in other.test_classes
        }
        file_stmts: list[ast.stmt] = []
        for stmt in kept_stmts:
            if isinstance(stmt, ast.ClassDef) and stmt.name in other_test_cls_names:
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "_java_name"
                and stmt.value.args
                and isinstance(stmt.value.args[0], ast.Name)
                and stmt.value.args[0].id in other_test_cls_names
            ):
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "_clinit"
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id in other_test_cls_names
            ):
                continue
            file_stmts.append(stmt)

        lines: list[str] = [
            f"# Generated by umig java-python --tests from {pf.file_path.name}",
            "from __future__ import annotations",
            "from pathlib import Path",
            "import sys",
            "import pytest",
            "",
            "_UMIG_ROOT = str(Path(__file__).resolve().parent.parent)",
            "if _UMIG_ROOT not in sys.path:",
            "    sys.path.insert(0, _UMIG_ROOT)",
            "",
            "import java_rt as _rt",
            f"from java_rt import ({rt_import_list})",
            "import migrated as _migrated",
        ]
        for mod_imp in extra_imports:
            lines.append(mod_imp)
        for name in imported_prod:
            lines.append(f"{name} = _migrated.{name}")
        lines.append("")
        lines.append(_PY_ASSERTIONS_RUNTIME.rstrip())
        lines.append("")

        for stmt in file_stmts:
            lines.append(ast.unparse(stmt))
            lines.append("")

        for tc in pf.test_classes:
            lines.append(f"{tc.py_class_name}.__test__ = False")
        lines.append("")

        multi_cls = len(pf.test_classes) > 1
        used_fn_names: set[str] = set()
        for tc in pf.test_classes:
            cls_node = kept_classes.get(tc.py_class_name)
            if cls_node is None:
                raise RouteError(f"translated test class '{tc.py_class_name}' missing from translator output")
            factory = _find_py_ctor_factory(cls_node)
            before_names = [_find_py_method(cls_node, b) for b in tc.before_each]
            after_names = [_find_py_method(cls_node, a) for a in tc.after_each]

            for tm in sorted(tc.tests, key=lambda item: item.name):
                py_method = _find_py_method(cls_node, tm.name, param_type=tm.param_type)
                base_fn = f"{_snake_case(tc.class_name)}_{_snake_case(tm.name)}" if multi_cls else _snake_case(tm.name)
                if not base_fn.startswith("test_"):
                    base_fn = f"test_{base_fn}"
                fn_name = base_fn
                suffix = 2
                while fn_name in used_fn_names:
                    fn_name = f"{base_fn}_{suffix}"
                    suffix += 1
                used_fn_names.add(fn_name)

                base_id = f"{tc.fqcn}.{tm.name}"
                if tm.is_parameterized:
                    canonical_id_map[f"{rel}::{fn_name}"] = [
                        f"{base_id}[{idx}]" for idx in range(len(tm.value_source_values))
                    ]
                else:
                    canonical_id_map[f"{rel}::{fn_name}"] = [base_id]

                reason = tm.disabled_reason if tm.disabled_reason is not None else tc.disabled_reason
                if reason is not None:
                    lines.append(f"@pytest.mark.skip(reason={reason!r})")
                if tm.is_parameterized:
                    p_name = _safe_py_id(tm.param_name or "value")
                    vals_lit = ", ".join(_py_literal(v) for v in tm.value_source_values)
                    lines.append(f"@pytest.mark.parametrize({p_name!r}, [{vals_lit}])")
                    lines.append(f"def {fn_name}({p_name}):")
                    call_args = p_name
                else:
                    lines.append(f"def {fn_name}():")
                    call_args = ""

                lines.append(f"    _inst = {tc.py_class_name}.{factory}()")
                if before_names or after_names:
                    lines.append("    _err = None")
                    lines.append("    try:")
                    for bn in before_names:
                        lines.append(f"        _inst.{bn}()")
                    lines.append(f"        _inst.{py_method}({call_args})")
                    lines.append("    except BaseException as _exc:")
                    lines.append("        _err = _exc")
                    lines.append("        raise")
                    if after_names:
                        lines.append("    finally:")
                        lines.append("        _after_err = None")
                        for an in after_names:
                            lines.append("        try:")
                            lines.append(f"            _inst.{an}()")
                            lines.append("        except BaseException as _ae:")
                            lines.append("            if _after_err is None:")
                            lines.append("                _after_err = _ae")
                        lines.append("        if _err is None and _after_err is not None:")
                        lines.append("            raise _after_err")
                else:
                    lines.append(f"    _inst.{py_method}({call_args})")
                lines.append("")

        src_text = "\n".join(lines).rstrip() + "\n"
        compile(src_text, rel, "exec")
        outputs[rel] = src_text.encode("utf-8")

    return outputs, parsed_files, canonical_id_map, needed_rt_names


# ---- Side-by-side JVM vs pytest execution & comparison -------------------------------------


def compare_test_outcomes(
    jvm_outcomes: Mapping[str, Mapping[str, Any]],
    pytest_outcomes: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare per-test JVM and pytest outcomes side by side.

    Each mapping maps canonical test case ID -> ``{"status": "passed"|"failed"|"skipped", "error": str|None}``.
    """
    all_ids = sorted(set(jvm_outcomes) | set(pytest_outcomes))
    mismatches: list[str] = []
    failures: list[str] = []
    passed = 0
    skipped = 0
    failed = 0

    for tid in all_ids:
        jv = jvm_outcomes.get(tid)
        py = pytest_outcomes.get(tid)
        if jv is None:
            mismatches.append(f"{tid}: missing on JVM (pytest={py['status'] if py else None})")
            continue
        if py is None:
            mismatches.append(f"{tid}: missing in pytest (jvm={jv['status']})")
            continue
        if jv["status"] != py["status"]:
            mismatches.append(
                f"{tid}: JVM={jv['status']} ({jv.get('error')}) vs pytest={py['status']} ({py.get('error')})"
            )
        st = py["status"]
        if st == "passed":
            passed += 1
        elif st == "skipped":
            skipped += 1
        else:
            failed += 1
        if jv["status"] == "failed" or py["status"] == "failed":
            failures.append(f"{tid}: jvm={jv['status']} pytest={py['status']} err={py.get('error') or jv.get('error')}")

    return {
        "total": len(all_ids),
        "passed": passed,
        "skipped": skipped,
        "failed": failed,
        "jvm_matched": len(mismatches) == 0 and len(all_ids) > 0,
        "mismatches": mismatches,
        "failures": failures,
    }


def _map_pytest_results(
    raw_results: list[dict[str, Any]],
    canonical_id_map: Mapping[str, list[str]],
) -> dict[str, dict[str, Any]]:
    """Map pytest nodeids onto canonical Java test case IDs."""
    # Group parametrized items by "<rel>::<fn_name>" preserving pytest collection order.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in raw_results:
        nodeid = item["nodeid"].replace("\\", "/")
        base = nodeid.split("[", 1)[0]
        grouped.setdefault(base, []).append(item)

    mapped: dict[str, dict[str, Any]] = {}
    for base, items in grouped.items():
        ids = canonical_id_map.get(base)
        if ids is None:
            # Try suffix match if pytest prepended a directory component.
            for key, cand_ids in canonical_id_map.items():
                if base.endswith(key):
                    ids = cand_ids
                    break
        if ids is None:
            raise RouteError(f"unexpected pytest test nodeid not mapped to Java test: {base}")
        if len(items) != len(ids):
            raise RouteError(f"test case count mismatch for {base}: pytest ran {len(items)}, expected {len(ids)}")
        for tid, item in zip(ids, items):
            mapped[tid] = {"status": item["status"], "error": item.get("error")}
    return mapped


def run_and_compare_tests(
    jdk_home: Path,
    src_files: list[Path],
    lib_files: list[Path],
    parsed_files: list[ParsedTestFile],
    classpath: list[str],
    run_root: Path,
    canonical_id_map: Mapping[str, list[str]],
    test_rel_files: list[str],
    *,
    timeout: int = 180,
) -> dict[str, Any]:
    """Run original JUnit 5 suite on JVM and generated pytest suite side by side."""
    test_files = [pf.file_path for pf in parsed_files]
    test_fqcns = [tc.fqcn for pf in parsed_files for tc in pf.test_classes]
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)

    with TemporaryDirectory(prefix="umig-jp-junit-run-") as tmp:
        work = Path(tmp)
        shim_dir = work / "shim"
        shim_files = _write_junit_shim(shim_dir, for_jvm=True)
        classes_dir = work / "classes"
        classes_dir.mkdir()

        cmd = [
            str(javac_binary(jdk_home)),
            "-encoding", "UTF-8",
            "-proc:none",
            "-d", str(classes_dir),
        ]
        if cp_str:
            cmd += ["-cp", cp_str]
        cmd += [str(p) for p in [*src_files, *lib_files, *test_files, *shim_files]]
        comp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if comp.returncode:
            raise RouteError(
                "javac compilation of JUnit 5 tests failed",
                [(comp.stderr or comp.stdout)[-4000:]],
            )

        jvm_jsonl = work / "jvm_results.jsonl"
        full_cp = str(classes_dir) + (sep + cp_str if cp_str else "")
        jvm_proc = run_java(
            jdk_home,
            full_cp,
            "UmigJunitRunner",
            [str(jvm_jsonl), *test_fqcns],
            timeout=timeout,
            extra_jvm_flags=("-Xshare:auto", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1"),
        )
        if jvm_proc.returncode != 0 or not jvm_jsonl.is_file():
            err = (jvm_proc.stderr or jvm_proc.stdout).decode("utf-8", "replace")
            raise RouteError("JVM JUnit 5 test runner failed", [err[-4000:]])

        jvm_outcomes: dict[str, dict[str, Any]] = {}
        for line in jvm_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            jvm_outcomes[row["id"]] = {"status": row["status"], "error": row.get("error")}

        hook_dir = work / "pytest_hook"
        hook_dir.mkdir()
        (hook_dir / "_umig_pytest_hook.py").write_text(_PYTEST_HOOK_PY, encoding="utf-8")
        pytest_json = work / "pytest_results.json"

        env = utf8_env()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(hook_dir) + (os.pathsep + existing_pp if existing_pp else "")
        env["UMIG_PYTEST_RESULTS"] = str(pytest_json)

        pytest_targets = [str(run_root / rel) for rel in test_rel_files]
        py_proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                *pytest_targets,
                "-q",
                "-o", "addopts=",
                f"--rootdir={run_root}",
                "--cache-clear",
                "-p", "_umig_pytest_hook",
                "-p", "no:xdist",
            ],
            cwd=str(run_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if not pytest_json.is_file():
            raise RouteError(
                "pytest execution failed without producing results",
                [(py_proc.stderr or py_proc.stdout)[-4000:]],
            )
        raw_pytest = json.loads(pytest_json.read_text(encoding="utf-8"))
        pytest_outcomes = _map_pytest_results(raw_pytest, canonical_id_map)

    summary = compare_test_outcomes(jvm_outcomes, pytest_outcomes)
    summary["files"] = sorted(test_rel_files)
    if summary["mismatches"]:
        raise RouteError(
            f"JVM and pytest test outcomes differ ({len(summary['mismatches'])} mismatch(es))",
            summary["mismatches"][:20],
        )
    if summary["failures"]:
        raise RouteError(
            f"JUnit 5 / pytest test suite had {len(summary['failures'])} failing test(s)",
            summary["failures"][:20],
        )
    return {
        "total": summary["total"],
        "passed": summary["passed"],
        "skipped": summary["skipped"],
        "failed": summary["failed"],
        "jvm_matched": summary["jvm_matched"],
        "files": summary["files"],
    }


def summarize_unexecuted_tests(parsed_files: Sequence[ParsedTestFile], test_rel_files: list[str]) -> dict[str, Any]:
    """Summarize emitted pytest files when `--tests` is used without `--trusted`."""
    total = 0
    skipped = 0
    for pf in parsed_files:
        for tc in pf.test_classes:
            for tm in tc.tests:
                count = tm.case_count()
                total += count
                if tm.disabled_reason is not None or tc.disabled_reason is not None:
                    skipped += count
    return {
        "total": total,
        "passed": 0,
        "skipped": skipped,
        "failed": 0,
        "jvm_matched": False,
        "files": sorted(test_rel_files),
    }
