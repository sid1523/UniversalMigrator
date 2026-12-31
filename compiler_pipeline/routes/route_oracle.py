"""Route-agnostic differential oracle fuzzer and delta-shrinker for compiler-backed routes.

Unifies ``compiler_pipeline.oracle``, ``compiler_pipeline.oracle_data``,
``compiler_pipeline.fuzzing``, and optional ``compiler_pipeline.llvm_compare``
behind a single ``RouteOracle`` interface covering every route registered in
``compiler_pipeline.routes.list_routes()``.

Every seed is classified into one of ten canonical outcomes:
- ``matched``         — migrated & built cleanly (and matched source output when ``trusted=True``)
- ``clean_refusal``   — fail-closed route rejection (no silent miscompilation)
- ``trap``            — target exited with ``TRAP_EXIT_CODE`` (70) while source succeeded
- ``build_error``     — emitted target code failed syntax check or compilation
- ``wrong_stdout``    — mismatch: exit codes matched (0) and normalized stdout differed
- ``wrong_exit_code`` — mismatch: source and target exit codes differed (non-trap)
- ``error_text_diff`` — exit codes agreed (equal, or both an uncaught error) and only stderr/error text differed
- ``harness_error``   — source baseline, tooling, env, timeout, or missing-tool failure
- ``silent_mismatch`` — mismatch: route compare gate raised a generic mismatch/differ without separated rc/stdout breakdown
- ``migrator_crash``  — unexpected internal exception inside route implementation

``zero_silent_mismatch`` is ``True`` only when ``silent_mismatch``, ``wrong_stdout``,
and ``wrong_exit_code`` are all zero. On any mismatch or ``build_error``, delta-shrinking
automatically produces a minimal reproducer.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback
from typing import Any

from compiler_pipeline import fuzzing as _fuzzing  # noqa: F401
from compiler_pipeline import llvm_compare, oracle, oracle_data
from compiler_pipeline.c_rust import CRustError
from compiler_pipeline.oracle_tools import observe_directory, observe_program
from compiler_pipeline.routes import CompilerRoute, TRAP_EXIT_CODE, list_routes
from compiler_pipeline.routes.contract import RouteError

OUTCOMES: tuple[str, ...] = (
    "matched",
    "clean_refusal",
    "trap",
    "build_error",
    "wrong_stdout",
    "wrong_exit_code",
    "error_text_diff",
    "harness_error",
    "silent_mismatch",
    "migrator_crash",
)

_SILENT_MISMATCH_BUCKETS = frozenset({"silent_mismatch", "wrong_stdout", "wrong_exit_code"})
_SHRINKABLE_BUCKETS = frozenset({"silent_mismatch", "wrong_stdout", "wrong_exit_code", "build_error"})
_REPRODUCER_BUCKETS = frozenset({"silent_mismatch", "wrong_stdout", "wrong_exit_code", "build_error", "migrator_crash"})
_MISSING_TOOL_TOKENS = (
    "missing compiler",
    "missing javac",
    "missing java",
    "missing node",
    "missing rustc",
    "missing c# compiler",
)
_DIFF_LIST_RE = re.compile(r"diffs=\[([^\]]*)\]")
_QUOTED_TOKEN_RE = re.compile(r"['\"]([a-z_]+)['\"]")
_DIFFER_RE = re.compile(r"\b(?:differ|mismatch)\b", re.IGNORECASE)
_DIFFER_IN_RE = re.compile(r"\bdiffer in ([a-z, ]+)$")
_FIELD_LINE_RE = re.compile(r"^\s*(exit|stdout|stderr): ", re.MULTILINE)
# ``actual={'exit': 70`` (compare_outputs) or ``exit: rust=0 target=70`` (native and engine routes).
_TARGET_TRAP_RE = re.compile(rf"actual=\{{['\"]exit['\"]: {TRAP_EXIT_CODE}\b|^\s*exit: \S+ \S+={TRAP_EXIT_CODE}\s*$", re.MULTILINE)

_NATIVE_LLVM_LANGS = frozenset({"c", "cpp", "rust"})
_HELPER_FUNC_RE = re.compile(r"\b(?:int64_t|fn)\s+(fn\d+|f\d+)\s*\(")


def resolve_compiler_route(route_name: str) -> CompilerRoute:
    """Resolve ``route_name`` against ``compiler_pipeline.routes.list_routes()``."""
    raw = route_name.strip().lower()
    routes = list_routes()
    by_name = {r.name.lower(): r for r in routes}
    if raw in by_name:
        return by_name[raw]
    # Support aliases like "py-migrate" (defaults to py-c) or "py-migrate:rust" or "python-rust".
    if raw == "py-migrate":
        return by_name["py-c"]
    if raw.startswith("py-migrate:"):
        target = raw.split(":", 1)[1].strip()
        cand = f"py-{target}"
        if cand in by_name:
            return by_name[cand]
    for route in routes:
        if f"{route.source.lower()}-{route.target.lower()}" == raw:
            return route
    available = ", ".join(r.name for r in routes)
    raise ValueError(f"unknown route {route_name!r}; available routes: {available}")


def parse_seed_spec(spec: str) -> list[int]:
    """Parse a CLI seed specification like ``1:10``, ``1:10:2``, ``1,2,5``, or ``7``."""
    spec = spec.strip()
    if not spec:
        raise ValueError("empty seed specification")
    seeds: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            pieces = [p.strip() for p in part.split(":")]
            if len(pieces) not in (2, 3):
                raise ValueError(f"invalid seed range: {part!r}")
            start = int(pieces[0])
            end = int(pieces[1])
            step = int(pieces[2]) if len(pieces) == 3 else 1
            if step <= 0:
                raise ValueError(f"seed range step must be positive: {part!r}")
            if end < start:
                raise ValueError(f"seed range end < start: {part!r}")
            seeds.extend(range(start, end + 1, step))
        else:
            seeds.append(int(part))
    if not seeds:
        raise ValueError(f"seed specification produced no seeds: {spec!r}")
    return seeds


def _source_filename(lang: str) -> str:
    return {
        "python": "prog.py",
        "c": "prog.c",
        "cpp": "prog.cpp",
        "java": "Main.java",
        "rust": "main.rs",
        "csharp": "Program.cs",
        "javascript": "app.mjs",
        "typescript": "app.ts",
    }[lang]


def _normalize_text(text: str | bytes) -> str:
    """Decode bytes as UTF-8 (replacing invalid sequences) and normalize line endings to LF."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


# How each runtime ends a program on an uncaught error: Python and Java 1, Rust 101, .NET 0xE0434352.
_UNCAUGHT_ERROR_CODES = frozenset({1, 101, 0xE0434352, 0xE0434352 - 2**32})


def _compare_observations(
    base_rc: int,
    base_out: str | bytes,
    base_err: str | bytes,
    act_rc: int,
    act_out: str | bytes,
    act_err: str | bytes,
) -> tuple[str, str]:
    """Compare source and target execution results into honest canonical buckets.

    Returns ``(status, detail)`` where ``status`` is one of ``matched``, ``trap``,
    ``wrong_stdout``, ``wrong_exit_code``, or ``error_text_diff``.
    """
    exp_out = _normalize_text(base_out)
    got_out = _normalize_text(act_out)
    exp_err = _normalize_text(base_err)
    got_err = _normalize_text(act_err)

    if base_rc != TRAP_EXIT_CODE and act_rc == TRAP_EXIT_CODE:
        return "trap", f"target trapped with exit {TRAP_EXIT_CODE}: {got_err[:400]}"
    if base_rc != act_rc:
        if base_rc != 0 and act_rc != 0:
            if exp_out != got_out:
                return (
                    "wrong_stdout",
                    f"rc {base_rc}->{act_rc} stdout expected={exp_out[:180]!r} actual={got_out[:180]!r}",
                )
            if exp_err != got_err and base_rc in _UNCAUGHT_ERROR_CODES and act_rc in _UNCAUGHT_ERROR_CODES:
                return (
                    "error_text_diff",
                    f"both failed (rc {base_rc}->{act_rc}), stderr differs: expected={exp_err[:140]!r} actual={got_err[:140]!r}",
                )
        return (
            "wrong_exit_code",
            f"rc {base_rc}->{act_rc} stdout expected={exp_out[:180]!r} actual={got_out[:180]!r}",
        )
    if exp_out != got_out:
        return (
            "wrong_stdout",
            f"rc {base_rc}->{act_rc} stdout expected={exp_out[:180]!r} actual={got_out[:180]!r}",
        )
    if exp_err != got_err:
        prefix = "rc=0 stdout matched" if base_rc == 0 else f"both failed (rc={base_rc})"
        return (
            "error_text_diff",
            f"{prefix}, stderr differs: expected={exp_err[:140]!r} actual={got_err[:140]!r}",
        )
    if base_rc != 0:
        return "matched", f"both failed identically (rc={base_rc})"
    return "matched", ""


def _diff_fields(text: str) -> set[str]:
    """Names of the observations a route's compare gate reported as different."""
    m = _DIFF_LIST_RE.search(text)
    if m:
        return set(_QUOTED_TOKEN_RE.findall(m.group(1)))
    headline, _, rest = text.partition("\n")
    m = _DIFFER_IN_RE.search(headline)
    if m:
        return set(re.findall(r"exit|stdout|stderr", m.group(1)))
    return set(_FIELD_LINE_RE.findall(rest))


def _classify_diff_exception(text: str) -> str:
    """Classify a differential comparison failure from its structure, never from program output."""
    fields = _diff_fields(text)
    if _TARGET_TRAP_RE.search(text):
        return "trap"
    if not fields:
        low = text.lower()
        if any(tok in low for tok in ("exit 70", "exit_code=70", f"status {TRAP_EXIT_CODE}", "trapped")):
            return "trap"
        return "silent_mismatch"
    if "exit" in fields:
        return "wrong_exit_code"
    if "stdout" in fields:
        return "wrong_stdout"
    return "error_text_diff"


def _is_accidental(exc: Exception) -> bool:
    """A ValueError that no ``raise`` in the engine made, such as ``int("x")``, is a bug and not a refusal."""
    if type(exc) not in (ValueError, UnicodeDecodeError, UnicodeEncodeError):
        return False
    frames = traceback.extract_tb(exc.__traceback__)
    return bool(frames) and not (frames[-1].line or "raise").startswith("raise")


def _classify_route_exception(route: CompilerRoute, exc: Exception) -> str:
    """Distinguish harness error, clean refusal, target build error, trap, error-text diff, and mismatch."""
    if isinstance(exc, (FileNotFoundError, subprocess.TimeoutExpired)):
        return "harness_error"

    msg = str(exc)
    details = getattr(exc, "details", ()) or ()
    full = msg + "\n" + "\n".join(str(d) for d in details)
    full_low = full.lower()

    # Differential comparison failure raised by a route's compare gate. The headline decides:
    # the details quote program output, which may contain any word, "timeout" included.
    if _DIFFER_RE.search(msg.partition("\n")[0]):
        return _classify_diff_exception(full)

    # Source baseline, missing tool, or harness timeout failures.
    source_failed = any(
        tok in full_low
        for tok in (
            "of original",
            "original java failed",
            "original c#",
            "original c ",
            "baseline compilation failed",
            "source_error",
            "source compiler",
            "source syntax",
            "timed out",
            "timeout",
            *_MISSING_TOOL_TOKENS,
        )
    )
    if source_failed:
        return "harness_error"

    # Target compiler / syntax check failure.
    target_build_failed = any(
        tok in full_low
        for tok in (
            "rustc compilation failed",
            "javac compilation of generated",
            "generated java failed",
            "generated c# failed",
            "target compilation failed",
            "target build failed",
            "syntaxerror",
            "g++ compilation failed",
            "gcc compilation failed",
            "csc compilation failed",
        )
    )
    if target_build_failed:
        return "build_error"
    if route.name == "c-rust" and "compilation failed" in full_low:
        return "build_error"

    return "clean_refusal"


def _invoke_route(
    route: CompilerRoute,
    src_path: Path,
    out_dir: Path,
    *,
    trusted: bool,
    timeout: int,
) -> tuple[dict[str, Any] | None, str | None]:
    """Invoke a registered compiler-backed route in compare+trusted or build-only mode."""
    name = route.name
    if name == "c-rust":
        from compiler_pipeline.c_rust import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, "src/main.rs"
    if name in ("ts-python", "ts-python-js"):
        from compiler_pipeline.ts_python import migrate
        report = migrate([src_path], out_dir, entry=src_path, compare=trusted, trusted=trusted, timeout=timeout)
        return report, "migrated.py"
    if name == "java-python":
        from compiler_pipeline.java_python import migrate
        report = migrate(
            [src_path],
            out_dir,
            main=src_path.stem,
            compare_runs=((),) if trusted else (),
            trusted=trusted,
            timeout=timeout,
        )
        return report, "migrated.py"
    if name == "csharp-java":
        from compiler_pipeline.csharp_java import migrate
        report = migrate(
            [src_path],
            out_dir,
            build=True,
            compare_runs=((),) if trusted else (),
            trusted=trusted,
            timeout=timeout,
        )
        entry_cls = report.get("entry_class") if isinstance(report, dict) else None
        return report, (str(entry_cls) if entry_cls else None)
    if name in ("rust-c", "rust-cpp"):
        from compiler_pipeline.rust_c import migrate
        report = migrate([src_path], out_dir, target=route.target, build=True, compare=trusted, trusted=trusted)
        return report, f"src/migrated.{route.target}"
    if name == "c-python":
        from compiler_pipeline.c_python import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, "migrated.py"
    if name == "c-cpp":
        from compiler_pipeline.routes.c_cpp import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, None
    if name == "cpp-csharp":
        from compiler_pipeline.cpp_csharp import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, None
    if name == "rust-java":
        from compiler_pipeline.rust_java import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, "Main"
    if name == "python-java":
        from compiler_pipeline.python_java import migrate
        report = migrate([src_path], out_dir, build=True, compare=trusted, trusted=trusted)
        return report, "Main"
    if name.startswith("py-"):
        from compiler_pipeline.py_target import migrate
        report = migrate([src_path], out_dir, target=route.target, build=True, compare=trusted, trusted=trusted)
        return report, None
    if name == "java-csharp":
        from compiler_pipeline.java_csharp import migrate
        mig = migrate([src_path], out_dir, main=src_path.stem, timeout=timeout)
        report = mig.report if hasattr(mig, "report") else {}
        return report, None
    raise ValueError(f"no invoker configured for route {name!r}")


def _maybe_compare_llvm(
    route: CompilerRoute,
    src_path: Path,
    out_dir: Path,
    source_text: str,
    timeout: int,
) -> dict[str, Any]:
    """Optional canonical LLVM IR comparison for C/C++/Rust routes."""
    if route.source not in _NATIVE_LLVM_LANGS or route.target not in _NATIVE_LLVM_LANGS:
        return {"status": "SKIPPED", "reason": "non-native route"}
    m = _HELPER_FUNC_RE.search(source_text)
    if not m:
        return {"status": "SKIPPED", "reason": "no scalar helper symbol"}
    sym = m.group(1)
    ext_map = {"c": "*.c", "cpp": "*.cpp", "rust": "*.rs"}
    target_files = sorted(out_dir.rglob(ext_map[route.target]))
    if not target_files:
        return {"status": "SKIPPED", "reason": "no target source file"}
    try:
        with TemporaryDirectory(prefix="umig-llvm-cmp-") as tmp:
            before_ll = llvm_compare._compile(src_path, route.source, Path(tmp), "source", min(30, timeout))
            after_ll = llvm_compare._compile(target_files[0], route.target, Path(tmp), "migrated", min(30, timeout))
        return llvm_compare.compare_ir(before_ll, after_ll, (sym, sym))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return {"status": "UNAVAILABLE", "reason": str(exc)[:300]}


def shrink_source_lines(
    source: str,
    predicate: Callable[[str], bool],
    *,
    max_steps: int = 120,
) -> tuple[str, int]:
    """Generic ddmin line-based delta shrinker for arbitrary source strings."""
    lines = source.splitlines(keepends=True)
    steps = 0
    if len(lines) <= 1:
        return source, 0

    n = 2
    while len(lines) >= 2 and steps < max_steps:
        chunk_size = max(1, len(lines) // n)
        reduced = False
        i = 0
        while i < len(lines) and steps < max_steps:
            cand_lines = lines[:i] + lines[i + chunk_size:]
            if cand_lines:
                steps += 1
                cand_src = "".join(cand_lines)
                try:
                    if predicate(cand_src):
                        lines = cand_lines
                        n = max(2, n - 1)
                        reduced = True
                        break
                except Exception:
                    pass
            i += chunk_size
        if not reduced:
            if n >= len(lines):
                break
            n = min(len(lines), n * 2)
    return "".join(lines), steps


@dataclass
class GeneratedCase:
    seed: int
    generator: str  # "scalar" | "data"
    language: str
    program: Any  # OracleProgram | DataProgram
    source: str


class RouteOracle:
    """Route-agnostic seeded fuzzer, outcome classifier, and delta-shrinker."""

    def __init__(
        self,
        route_name: str,
        *,
        work_dir: Path | None = None,
        shrink: bool = True,
        trusted: bool = False,
        compare_llvm: bool = False,
        generator: str = "auto",
        complexity: int = 2,
        adversarial: bool = False,
        timeout: int = 45,
        max_shrink_steps: int = 120,
        jobs: int = 1,
    ) -> None:
        if generator not in ("auto", "scalar", "data"):
            raise ValueError(f"invalid generator mode {generator!r}; expected 'auto', 'scalar', or 'data'")
        self.route: CompilerRoute = resolve_compiler_route(route_name)
        self.work_dir: Path | None = Path(work_dir).resolve() if work_dir is not None else None
        self.shrink_enabled: bool = bool(shrink)
        self.trusted: bool = bool(trusted)
        self.compare_llvm: bool = bool(compare_llvm)
        self.generator: str = generator
        self.complexity: int = complexity
        self.adversarial: bool = adversarial
        self.timeout: int = timeout
        self.max_shrink_steps: int = max_shrink_steps
        self.jobs: int = max(1, int(jobs))

    def generate(self, seed: int) -> GeneratedCase:
        """Generate a deterministic seeded source program for this route's source language."""
        src = self.route.source
        use_data = (
            src in oracle_data.SOURCES
            and (
                self.generator == "data"
                or (self.generator == "auto" and seed % 2 == 0)
            )
        )
        if use_data:
            prog = oracle_data.generate(seed, src, size=4, adversarial=self.adversarial)
            code = oracle_data.render(prog)
            return GeneratedCase(seed=seed, generator="data", language=src, program=prog, source=code)
        # Division by zero, overflow and wide shifts are undefined in C and C++: there would be no right answer to compare with.
        prog = oracle.generate_program(seed, src, complexity=self.complexity, adversarial=self.adversarial and src not in ("c", "cpp"))
        code = oracle.render_program(prog, src)
        return GeneratedCase(seed=seed, generator="scalar", language=src, program=prog, source=code)

    def render(self, prog: Any) -> str:
        if isinstance(prog, str):
            return prog
        if isinstance(prog, oracle_data.DataProgram):
            return oracle_data.render(prog)
        if isinstance(prog, oracle.OracleProgram):
            return oracle.render_program(prog, self.route.source)
        raise TypeError(f"unsupported program object: {type(prog)!r}")

    def shrink(
        self,
        program_or_source: Any,
        predicate: Callable[[str], bool],
        *,
        max_steps: int | None = None,
    ) -> tuple[str, int]:
        """Delta-shrink a failing ``OracleProgram``, ``DataProgram``, or raw source string."""
        budget = self.max_shrink_steps if max_steps is None else max_steps
        if isinstance(program_or_source, oracle.OracleProgram):
            shrunk, steps = oracle.shrink_program(
                program_or_source,
                self.route.source,
                lambda cand: predicate(oracle.render_program(cand, self.route.source)),
                max_steps=budget,
            )
            return oracle.render_program(shrunk, self.route.source), steps
        if isinstance(program_or_source, oracle_data.DataProgram):
            steps = 0

            def _counted(cand: oracle_data.DataProgram) -> bool:
                nonlocal steps
                steps += 1
                return predicate(oracle_data.render(cand))

            shrunk = oracle_data.shrink(program_or_source, _counted, max_steps=budget)
            return oracle_data.render(shrunk), steps
        if isinstance(program_or_source, str):
            return shrink_source_lines(program_or_source, predicate, max_steps=budget)
        raise TypeError(f"unsupported shrink target: {type(program_or_source)!r}")

    def run_source(self, source: str, *, seed: int = 0, run_dir: Path | None = None) -> dict[str, Any]:
        """Run one source program through the route and classify the outcome."""
        from compiler_pipeline.java_csharp import JavaCSharpError

        src_lang = self.route.source
        dst_lang = self.route.target
        tmp_ctx: TemporaryDirectory[str] | None = None
        if run_dir is None:
            tmp_ctx = TemporaryDirectory(prefix=f"umig-roracle-{self.route.name}-s{seed}-")
            base_dir = Path(tmp_ctx.name)
        else:
            base_dir = run_dir
            base_dir.mkdir(parents=True, exist_ok=True)

        try:
            src_path = base_dir / _source_filename(src_lang)
            src_path.write_text(source, encoding="utf-8-sig" if src_lang == "csharp" else "utf-8")
            out_dir = base_dir / "out"
            if out_dir.exists():
                shutil.rmtree(out_dir)

            try:
                report, entry_hint = _invoke_route(
                    self.route,
                    src_path,
                    out_dir,
                    trusted=self.trusted,
                    timeout=self.timeout,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                return {
                    "seed": seed,
                    "route": self.route.name,
                    "status": "harness_error",
                    "detail": f"{type(exc).__name__}: {str(exc)[:500]}",
                }
            except (RouteError, CRustError, JavaCSharpError, ValueError) as exc:
                if _is_accidental(exc):
                    return {
                        "seed": seed,
                        "route": self.route.name,
                        "status": "migrator_crash",
                        "detail": f"{type(exc).__name__}: {str(exc)[:500]}",
                    }
                status = _classify_route_exception(self.route, exc)
                # For c-rust differential failures, disambiguate exit-70 trap vs silent_mismatch.
                if status in _SILENT_MISMATCH_BUCKETS and self.trusted and self.route.name == "c-rust":
                    disamb = self._disambiguate_trap(source, src_path, base_dir / "probe_out")
                    if disamb is not None:
                        status = disamb
                return {
                    "seed": seed,
                    "route": self.route.name,
                    "status": status,
                    "detail": str(exc)[:600],
                }
            except Exception as exc:
                return {
                    "seed": seed,
                    "route": self.route.name,
                    "status": "migrator_crash",
                    "detail": f"{type(exc).__name__}: {str(exc)[:500]}",
                }

            # java-csharp's migrate() compiles C# without running --compare; observe when trusted=True.
            if self.route.name == "java-csharp" and self.trusted:
                try:
                    base_rc, base_out, base_err = observe_program(source, src_lang, timeout=self.timeout)
                except Exception as exc:
                    return {
                        "seed": seed,
                        "route": self.route.name,
                        "status": "harness_error",
                        "detail": f"source baseline failed: {str(exc)[:400]}",
                    }
                stage, act_rc, act_out, act_err = observe_directory(out_dir, dst_lang, entry=entry_hint, timeout=self.timeout)
                if stage == "build_failed":
                    err_low = act_err.lower()
                    if any(tok in err_low for tok in _MISSING_TOOL_TOKENS):
                        return {"seed": seed, "route": self.route.name, "status": "harness_error", "detail": act_err[:600]}
                    return {"seed": seed, "route": self.route.name, "status": "build_error", "detail": act_err[:600]}
                if stage == "timeout":
                    return {"seed": seed, "route": self.route.name, "status": "harness_error", "detail": act_err[:400]}
                cmp_status, cmp_detail = _compare_observations(base_rc, base_out, base_err, act_rc, act_out, act_err)
                if cmp_status != "matched":
                    return {
                        "seed": seed,
                        "route": self.route.name,
                        "status": cmp_status,
                        "detail": cmp_detail,
                    }

            result: dict[str, Any] = {
                "seed": seed,
                "route": self.route.name,
                "status": "matched",
                "mode": "compare-trusted" if self.trusted else "build-only",
                "report_status": (report or {}).get("status") if isinstance(report, dict) else None,
            }
            if self.compare_llvm and self.trusted:
                result["llvm_compare"] = _maybe_compare_llvm(self.route, src_path, out_dir, source, self.timeout)
            return result
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    def _disambiguate_trap(self, source: str, src_path: Path, probe_out: Path) -> str | None:
        """Re-run build-only + observe_directory to distinguish exit-70 trap from silent mismatch."""
        try:
            if probe_out.exists():
                shutil.rmtree(probe_out)
            _report, entry_hint = _invoke_route(self.route, src_path, probe_out, trusted=False, timeout=self.timeout)
            stage, act_rc, _act_out, _act_err = observe_directory(
                probe_out, self.route.target, entry=entry_hint, timeout=self.timeout
            )
            if stage == "ok" and act_rc == TRAP_EXIT_CODE:
                return "trap"
        except Exception:
            return None
        return None

    def run_seed(self, seed: int, *, seed_dir: Path | None = None) -> dict[str, Any]:
        """Generate, run, classify, and optionally shrink one seed."""
        case = self.generate(seed)
        target_dir = seed_dir if seed_dir is not None else ((self.work_dir / f"seed_{seed}") if self.work_dir is not None else None)
        res = self.run_source(case.source, seed=seed, run_dir=target_dir)
        res["generator"] = case.generator
        res["source_lines"] = len(case.source.splitlines())

        if self.shrink_enabled and res["status"] in _SHRINKABLE_BUCKETS:
            target_status = res["status"]

            def _still_fails(cand_src: str) -> bool:
                r = self.run_source(cand_src, seed=seed)
                return r["status"] == target_status

            minimized, steps = self.shrink(case.program, _still_fails)
            res["shrunk_source"] = minimized
            res["shrunk_lines"] = len(minimized.splitlines())
            res["shrink_steps"] = steps
            if target_dir is not None:
                (target_dir / "minimized_reproducer.txt").write_text(minimized, encoding="utf-8")
        return res

    def run_seeds(self, seeds: Sequence[int], *, jobs: int | None = None) -> dict[str, Any]:
        """Run the oracle over all ``seeds`` and return an aggregated structured report."""
        t0 = time.monotonic()
        seed_list = [int(s) for s in seeds]
        effective_jobs = self.jobs if jobs is None else max(1, int(jobs))
        counts: dict[str, int] = {k: 0 for k in OUTCOMES}
        reproducers: list[dict[str, Any]] = []

        if effective_jobs <= 1 or len(seed_list) <= 1:
            results = [self.run_seed(seed) for seed in seed_list]
        else:
            seen_seeds: dict[int, int] = {}
            seed_dir_overrides: list[Path | None] = []
            for idx, seed in enumerate(seed_list):
                seen_seeds[seed] = seen_seeds.get(seed, 0) + 1
                if self.work_dir is not None and seen_seeds[seed] > 1:
                    seed_dir_overrides.append(self.work_dir / f"seed_{seed}_idx_{idx}")
                else:
                    seed_dir_overrides.append(None)

            ordered_results: list[dict[str, Any] | None] = [None] * len(seed_list)
            with ThreadPoolExecutor(max_workers=min(effective_jobs, len(seed_list))) as pool:
                future_to_idx = {}
                for idx, (seed, override_dir) in enumerate(zip(seed_list, seed_dir_overrides)):
                    if override_dir is not None:
                        fut = pool.submit(self.run_seed, seed, seed_dir=override_dir)
                    else:
                        fut = pool.submit(self.run_seed, seed)
                    future_to_idx[fut] = idx
                for fut in as_completed(future_to_idx):
                    idx = future_to_idx[fut]
                    ordered_results[idx] = fut.result()
            results = [row for row in ordered_results if row is not None]

        for row in results:
            st = row["status"]
            counts[st] = counts.get(st, 0) + 1
            if st in _REPRODUCER_BUCKETS:
                reproducers.append({
                    "seed": row["seed"],
                    "status": st,
                    "detail": row.get("detail", ""),
                    "shrunk_source": row.get("shrunk_source"),
                    "shrink_steps": row.get("shrink_steps", 0),
                })

        elapsed = round(max(1e-6, time.monotonic() - t0), 3)
        return {
            "schema": "route-oracle-v1",
            "route": self.route.name,
            "source_language": self.route.source,
            "target_language": self.route.target,
            "trusted": self.trusted,
            "mode": "compare-trusted" if self.trusted else "build-only",
            "generator": self.generator,
            "shrink": self.shrink_enabled,
            "compare_llvm": self.compare_llvm,
            "total_seeds": len(results),
            "counts": counts,
            "zero_silent_mismatch": all(counts[k] == 0 for k in _SILENT_MISMATCH_BUCKETS),
            "elapsed_s": elapsed,
            "reproducers": reproducers,
            "results": results,
        }


def fuzz_route(
    route_name: str,
    seeds: Sequence[int],
    *,
    work_dir: Path | None = None,
    shrink: bool = True,
    trusted: bool = False,
    compare_llvm: bool = False,
    generator: str = "auto",
    complexity: int = 2,
    adversarial: bool = False,
    timeout: int = 45,
    max_shrink_steps: int = 120,
    jobs: int = 1,
) -> dict[str, Any]:
    """Run ``RouteOracle`` over ``seeds`` for any registered compiler-backed route."""
    oracle_runner = RouteOracle(
        route_name,
        work_dir=work_dir,
        shrink=shrink,
        trusted=trusted,
        compare_llvm=compare_llvm,
        generator=generator,
        complexity=complexity,
        adversarial=adversarial,
        timeout=timeout,
        max_shrink_steps=max_shrink_steps,
        jobs=jobs,
    )
    return oracle_runner.run_seeds(seeds)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m compiler_pipeline.routes.route_oracle",
        description="Route-agnostic differential fuzzer & delta-shrinker for compiler-backed routes.",
    )
    parser.add_argument("--route", required=True, help="Registered route name (e.g. c-rust, ts-python, java-python, rust-cpp)")
    parser.add_argument("--seeds", required=True, help="Seed spec (e.g. 1:10, 1,2,3, or 42)")
    parser.add_argument("--trusted", action="store_true", help="Enable --compare --trusted live differential execution")
    parser.add_argument("--no-shrink", action="store_true", help="Disable delta-shrinking on failures")
    parser.add_argument("--compare-llvm", action="store_true", help="Optionally compare canonical LLVM IR on native routes")
    parser.add_argument("--generator", choices=("auto", "scalar", "data"), default="auto")
    parser.add_argument("--complexity", type=int, default=2)
    parser.add_argument("--adversarial", action="store_true", help="Inject boundary/adversarial values into generated programs")
    parser.add_argument("--work-dir", type=Path, default=None, help="Optional directory to persist per-seed artifacts")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--jobs", "-j", type=int, default=1, help="Number of parallel worker threads for independent seeds")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output report path")
    args = parser.parse_args(argv)

    try:
        seeds = parse_seed_spec(args.seeds)
        report = fuzz_route(
            args.route,
            seeds,
            work_dir=args.work_dir,
            shrink=not args.no_shrink,
            trusted=args.trusted,
            compare_llvm=args.compare_llvm,
            generator=args.generator,
            complexity=args.complexity,
            adversarial=args.adversarial,
            timeout=args.timeout,
            jobs=args.jobs,
        )
    except (OSError, ValueError) as exc:
        print(f"route_oracle rejected: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(report, indent=2) + "\n"
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")

    c = report["counts"]
    return 0 if (report["zero_silent_mismatch"] and c["migrator_crash"] == 0) else 1


__all__ = [
    "GeneratedCase",
    "OUTCOMES",
    "RouteOracle",
    "fuzz_route",
    "main",
    "parse_seed_spec",
    "resolve_compiler_route",
    "shrink_source_lines",
]

if __name__ == "__main__":
    raise SystemExit(main())
