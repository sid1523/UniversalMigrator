"""Running a function before and after polish: probe values, coverage and the Z3 check."""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

    from compiler_pipeline.routes.polish_functions import _FunctionSpan

TRAP_EXIT_CODE = 70


def _encode_probe_value(val: Any) -> Any:
    if val is None or isinstance(val, bool):
        return val
    if type(val) is int:
        return {"__type__": "int", "v": str(val)}
    if type(val) is float:
        import math
        if math.isnan(val):
            return {"__type__": "float", "v": "nan"}
        if math.isinf(val):
            return {"__type__": "float", "v": "inf" if val > 0 else "-inf"}
        if val == 0.0:
            return {"__type__": "float", "v": "-0.0" if math.copysign(1.0, val) < 0 else "0.0"}
        return {"__type__": "float", "v": repr(val)}
    if type(val) is str:
        return val
    if type(val) is bytes:
        return {"__type__": "bytes", "v": val.hex()}
    if type(val) is tuple:
        return {"__type__": "tuple", "v": [_encode_probe_value(x) for x in val]}
    if type(val) is list:
        return [_encode_probe_value(x) for x in val]
    if type(val) is dict:
        return {"__type__": "dict", "v": [[_encode_probe_value(k), _encode_probe_value(v)] for k, v in val.items()]}
    if type(val) is set:
        return {"__type__": "set", "v": [_encode_probe_value(x) for x in val]}
    raise ValueError(f"unsupported probe value type: {type(val).__name__}")


_INT_FUZZ = (-2147483649, -2147483648, -100, -1, 0, 1, 2, 3, 5, 7, 13, 42, 100, 127, 128, 255, 256, 2147483647, 2147483648, 4294967295, 4294967296)
_FLOAT_FUZZ = (0.0, -0.0, 1.0, -1.0, 0.5, -0.5, float("inf"), float("-inf"), float("nan"), 1e-12, 1e12)
_STR_FUZZ = ("", "a", "A", "ß", "Straße", "i", "I", "İ", "ı", "İstanbul", "café", "cafe\u0301", "hello", "123", "   ")


def _fuzz_candidates_for(val: Any) -> tuple[Any, ...]:
    if type(val) is bool:
        return (False, True)
    if type(val) is int:
        return _INT_FUZZ
    if type(val) is float:
        return _FLOAT_FUZZ
    if type(val) is str:
        return _STR_FUZZ
    return ()


def _expand_probe_cases(probe_cases: Sequence[tuple[Any, ...]], *, auto_fuzz: bool = True) -> list[tuple[Any, ...]]:
    cases = [tuple(c) for c in probe_cases]
    if not auto_fuzz or not cases:
        return cases
    base = cases[0]
    seen_keys: set[str] = set()
    expanded: list[tuple[Any, ...]] = []

    def _add(tup: tuple[Any, ...]) -> None:
        key = json.dumps(_encode_probe_value(tup), sort_keys=True)
        if key not in seen_keys:
            seen_keys.add(key)
            expanded.append(tup)

    for c in cases:
        _add(c)
    arity = len(base)
    if arity == 0:
        return expanded
    # Sweep each parameter independently across deterministic edge values.
    for idx in range(arity):
        edge_vals = _fuzz_candidates_for(base[idx])
        for ev in edge_vals:
            cand = list(base)
            cand[idx] = ev
            _add(tuple(cand))
    # For binary same-type float/int functions, also test critical diagonals (NaN, -0.0, overflow).
    if arity == 2 and type(base[0]) is type(base[1]):
        if type(base[0]) is float:
            for a, b in (
                (float("nan"), 1.0),
                (1.0, float("nan")),
                (float("nan"), float("nan")),
                (-0.0, 0.0),
                (0.0, -0.0),
                (-0.0, -0.0),
                (float("-inf"), float("inf")),
            ):
                _add((a, b))
        elif type(base[0]) is int:
            for a, b in (
                (2147483647, 1),
                (-2147483648, -1),
                (0, 0),
                (-1, 1),
                (100, 100),
            ):
                _add((a, b))
    return expanded


_PROBE_RUNNER_SCRIPT = r'''
import json, math, sys

def decode(obj):
    if isinstance(obj, dict) and "__type__" in obj and len(obj) == 2:
        t = obj["__type__"]
        v = obj["v"]
        if t == "int":
            return int(v)
        if t == "float":
            if v == "nan":
                return float("nan")
            if v == "inf":
                return float("inf")
            if v == "-inf":
                return float("-inf")
            if v == "-0.0":
                return -0.0
            if v == "0.0":
                return 0.0
            return float(v)
        if t == "bytes":
            return bytes.fromhex(v)
        if t == "tuple":
            return tuple(decode(x) for x in v)
        if t == "dict":
            return {decode(k): decode(val) for k, val in v}
        if t == "set":
            return {decode(x) for x in v}
    if isinstance(obj, list):
        return [decode(x) for x in obj]
    return obj

def sem_eq(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        if a == 0.0 and b == 0.0:
            return math.copysign(1.0, a) == math.copysign(1.0, b)
        return a == b
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(sem_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(sem_eq(a[k], b[k]) for k in a)
    if isinstance(a, set):
        return a == b
    return a == b

def load_fn(path, qualname):
    ns = {"__name__": "__umig_probe__"}
    code = open(path, "r", encoding="utf-8").read()
    exec(compile(code, path, "exec"), ns)
    obj = ns
    parts = qualname.split(".")
    cur = ns[parts[0]]
    for part in parts[1:]:
        cur = getattr(cur, part)
    return cur

def main():
    spec = json.loads(sys.stdin.read())
    sys.path[:0] = spec["import_dirs"]
    orig_fn = load_fn(spec["orig_path"], spec["qualname"])
    cand_fn = load_fn(spec["cand_path"], spec["qualname"])
    cases = [decode(c) for c in spec["cases"]]
    for idx, args in enumerate(cases):
        o_exc = None
        c_exc = None
        o_val = None
        c_val = None
        try:
            o_val = orig_fn(*args)
        except BaseException as exc:
            o_exc = (type(exc).__name__, getattr(exc, "code", None))
        try:
            c_val = cand_fn(*args)
        except BaseException as exc:
            c_exc = (type(exc).__name__, getattr(exc, "code", None))
        if c_exc is not None and c_exc[0] == "SystemExit" and c_exc[1] == 70:
            print(json.dumps({"ok": False, "gate": "traps_static", "reason": f"probe #{idx} trapped with exit 70"}))
            return
        if (o_exc is None) != (c_exc is None):
            print(json.dumps({
                "ok": False,
                "gate": "differential",
                "reason": f"probe #{idx} exception mismatch for args={args!r}: orig_exc={o_exc} cand_exc={c_exc}",
            }))
            return
        if o_exc is not None and c_exc is not None:
            if o_exc[0] != c_exc[0]:
                print(json.dumps({
                    "ok": False,
                    "gate": "differential",
                    "reason": f"probe #{idx} exception type mismatch: {o_exc[0]} vs {c_exc[0]}",
                }))
                return
            continue
        if not sem_eq(o_val, c_val):
            print(json.dumps({
                "ok": False,
                "gate": "differential",
                "reason": f"probe #{idx} output mismatch for args={args!r}: orig={o_val!r} ({type(o_val).__name__}) vs cand={c_val!r} ({type(c_val).__name__})",
            }))
            return
    print(json.dumps({"ok": True, "checked": len(cases)}))

if __name__ == "__main__":
    main()
'''


def _run_python_differential_probes(
    orig_file_src: str,
    cand_file_src: str,
    qualname: str,
    probe_cases: Sequence[tuple[Any, ...]],
    *,
    timeout: int = 30,
    auto_fuzz: bool = True,
    import_dirs: Sequence[Path] = (),
) -> tuple[bool, str, str, int]:
    cases = _expand_probe_cases(probe_cases, auto_fuzz=auto_fuzz)
    with TemporaryDirectory(prefix="umig-probe-") as tmp:
        tdir = Path(tmp)
        orig_p = tdir / "orig.py"
        cand_p = tdir / "cand.py"
        runner_p = tdir / "runner.py"
        orig_p.write_text(orig_file_src, encoding="utf-8", newline="\n")
        cand_p.write_text(cand_file_src, encoding="utf-8", newline="\n")
        runner_p.write_text(_PROBE_RUNNER_SCRIPT, encoding="utf-8", newline="\n")
        payload = json.dumps({
            "orig_path": str(orig_p),
            "cand_path": str(cand_p),
            "qualname": qualname,
            "import_dirs": [str(p) for p in import_dirs],
            "cases": [_encode_probe_value(c) for c in cases],
        })
        try:
            proc = subprocess.run(
                [sys.executable, str(runner_p)],
                input=payload.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False, "differential", f"probe timeout after {timeout}s", 0
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).decode("utf-8", "replace")[:300]
            gate = "traps_static" if proc.returncode == TRAP_EXIT_CODE else "differential"
            return False, gate, f"probe runner exited {proc.returncode}: {detail}", 0
        try:
            res = json.loads(proc.stdout.decode("utf-8"))
        except ValueError:
            return False, "differential", "invalid JSON from probe runner", 0
        if not res.get("ok"):
            return False, str(res.get("gate") or "differential"), str(res.get("reason") or "probe mismatch"), 0
        return True, "", "", int(res.get("checked", len(cases)))


_COVERAGE_WRAPPER_SCRIPT = r'''
import json, os, runpy, sys

TARGET_ROOT = os.path.abspath(sys.argv[1])
OUT_PATH = sys.argv[2]
MODE = sys.argv[3]
CMD_ARGS = sys.argv[4:]

seen = {}

def _safe_repr(val):
    try:
        if isinstance(val, float):
            import math
            if math.isnan(val):
                return "float:nan"
            if val == 0.0:
                return "float:-0.0" if math.copysign(1.0, val) < 0 else "float:0.0"
        return f"{type(val).__name__}:{val!r}"[:120]
    except Exception:
        return type(val).__name__

def tracer(frame, event, arg):
    if event != "call":
        return None
    code = frame.f_code
    filename = os.path.abspath(code.co_filename)
    if not os.path.normcase(filename).startswith(os.path.normcase(TARGET_ROOT) + os.sep):
        return None
    rel = os.path.relpath(filename, TARGET_ROOT).replace(os.sep, "/")
    name = code.co_name
    if name.startswith("<"):
        return None
    args_sig = tuple(_safe_repr(frame.f_locals.get(v)) for v in code.co_varnames[: code.co_argcount])
    key = f"{rel}::{name}"
    seen.setdefault(key, set()).add(json.dumps(args_sig))
    seen.setdefault(name, set()).add(json.dumps(args_sig))
    return None

sys.path.insert(0, TARGET_ROOT)
sys.settrace(tracer)
rc = 0
try:
    if MODE == "module":
        sys.argv = CMD_ARGS
        runpy.run_module(CMD_ARGS[0], run_name="__main__", alter_sys=True)
    else:
        sys.argv = CMD_ARGS
        runpy.run_path(CMD_ARGS[0], run_name="__main__")
except SystemExit as exc:
    rc = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
finally:
    sys.settrace(None)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump({k: len(v) for k, v in seen.items()}, fh, sort_keys=True)
raise SystemExit(rc)
'''


def measure_python_coverage(project_dir: Path, test_cmd: str, *, timeout: int = 60) -> dict[str, int]:
    """Measure distinct argument-signature coverage per Python function via ``sys.settrace``."""
    argv = shlex.split(test_cmd, posix=(sys.platform != "win32"))
    if sys.platform == "win32":
        argv = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            for tok in argv
        ]
    if len(argv) < 2:
        return {}
    exe_name = Path(argv[0]).name.lower()
    if not exe_name.startswith("python"):
        return {}
    if argv[1] == "-m" and len(argv) >= 3:
        mode = "module"
        cmd_args = argv[2:]
    elif not argv[1].startswith("-"):
        mode = "script"
        cmd_args = argv[1:]
    else:
        return {}
    with TemporaryDirectory(prefix="umig-cov-") as tmp:
        tdir = Path(tmp)
        wrapper = tdir / "cov_wrap.py"
        out_json = tdir / "cov.json"
        wrapper.write_text(_COVERAGE_WRAPPER_SCRIPT, encoding="utf-8", newline="\n")
        try:
            subprocess.run(
                [sys.executable, str(wrapper), str(Path(project_dir).resolve()), str(out_json), mode, *cmd_args],
                cwd=project_dir,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            if out_json.is_file():
                data = json.loads(out_json.read_text(encoding="utf-8"))
                return {str(k): int(v) for k, v in data.items() if isinstance(v, int)}
        except (OSError, ValueError, subprocess.SubprocessError):
            return {}
    return {}


def _resolve_coverage_count(
    rel_posix: str,
    span: _FunctionSpan,
    coverage_map: dict[str, int],
    probe_cases: Sequence[tuple[Any, ...]] | None,
) -> int:
    keys = (f"{rel_posix}::{span.qualname}", f"{rel_posix}::{span.name}", span.qualname, span.name)
    best = 0
    for key in keys:
        val = coverage_map.get(key)
        if val is not None and val > best:
            best = val
    if probe_cases:
        distinct = len({json.dumps(_encode_probe_value(tuple(c)), sort_keys=True) for c in probe_cases})
        if distinct > best:
            best = distinct
    return best


def _normalize_coverage_map(raw: dict[str, Any] | None) -> dict[str, int]:
    if not raw:
        return {}
    out: dict[str, int] = {}
    for key, val in raw.items():
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            out[str(key)] = max(0, val)
        elif isinstance(val, (list, tuple, set)):
            distinct = len({json.dumps(x, sort_keys=True, default=str) for x in val})
            out[str(key)] = distinct
    return out


def _resolve_probe_cases(
    rel_posix: str,
    span: _FunctionSpan,
    probe_map: dict[str, list[tuple[Any, ...]]] | None,
) -> list[tuple[Any, ...]] | None:
    if not probe_map:
        return None
    for key in (f"{rel_posix}::{span.qualname}", f"{rel_posix}::{span.name}", span.qualname, span.name):
        if key in probe_map:
            return [tuple(c) for c in probe_map[key]]
    return None


def _verify_function_z3(
    orig_file_src: str,
    cand_file_src: str,
    lang: str,
    fn_name: str,
) -> tuple[str, str]:
    """Run optional Z3 equivalence check via ``verify_sidecar.FunctionCertifier``."""
    if lang not in ("c", "rust", "python"):
        return "skipped", f"language {lang!r} not supported by Z3 sidecar"
    try:
        from compiler_pipeline.routes.verify_sidecar import FunctionCertifier
    except ImportError as exc:
        return "skipped", f"verify_sidecar unavailable: {exc}"
    try:
        certifier = FunctionCertifier(source_lang=lang, target_lang=lang, use_smt=True)
        res = certifier.verify_sources(orig_file_src, cand_file_src, functions=[fn_name])
    except Exception as exc:
        return "skipped", f"Z3 sidecar error: {exc}"
    if fn_name in res.get("failed_functions", {}):
        entry = res["failed_functions"][fn_name]
        return "failed", f"{entry.get('status', 'MISMATCH')}: {entry.get('reason', 'Z3 mismatch')}"
    if fn_name in res.get("verified_functions", {}):
        entry = res["verified_functions"][fn_name]
        return "proved", str(entry.get("evidence") or "Z3 proved equivalence")
    reason = res.get("skipped_functions", {}).get(fn_name, "not eligible for scalar LIR proof")
    return "skipped", str(reason)
