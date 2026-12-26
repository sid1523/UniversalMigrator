"""Resolve unmodelled pure calls by signature and differential observation.

Only trusted runtime providers can supply candidates. No identifiers, values
or code from the input program are ever passed to a provider for execution.
"""
from __future__ import annotations

import inspect
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from .nodes import Intrinsic, UIRModule

# Distinguish direction, argument order, sign, and domain errors before
# validating surviving candidates on disjoint numerical boundary cases.
_SEARCH = (
    -7.25, -1.0, -0.25, -0.0, 0.0, 0.125, 0.5, 1.0, 2.75, math.pi, 91.5,
)
_CHECK = (
    math.inf, -math.inf, math.nan, 1e-300, -1e-18, math.ulp(0.0),
    math.nextafter(1.0, 2.0), -math.pi, 180.0, 1e4, sys.float_info.max,
)
_CASES = {
    1: tuple((x,) for x in _SEARCH + _CHECK),
    2: tuple(zip(_SEARCH, _SEARCH[3:] + _SEARCH[:3])) + (
        (-0.0, -1.0), (0.0, -0.0), (-2.0, 0.0), (9.0, 2.0), (3.5, -2.5),
        (math.inf, 0.5), (1.0, -math.inf), (math.nan, 3.0), (2.0, math.nan),
        (math.ulp(0.0), -2.0), (sys.float_info.max, 3.5),
    ),
}
_LOCK = Lock()


@dataclass(frozen=True)
class Candidate:
    symbol: str
    arity: int
    values: tuple[float, ...]


@lru_cache(maxsize=1)
def _python() -> tuple[Candidate, ...]:
    candidates = []
    for name, fn in inspect.getmembers(math, inspect.isbuiltin):
        if name.startswith("_") or fn.__module__ != "math":
            continue
        try:
            params = inspect.signature(fn).parameters.values()
            if len(params) not in _CASES or any(
                p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) or p.default is not p.empty
                for p in params
            ):
                continue
            values = tuple(fn(*args) for args in _CASES[len(params)])
        except (ArithmeticError, ValueError, TypeError):
            # Throwing on any sample disqualifies a candidate for this family.
            continue
        if all(type(v) is float for v in values):
            candidates.append(Candidate("math." + name, len(params), values))
    return tuple(candidates)


def jdk_key() -> tuple[str, int] | None:
    compiler = shutil.which("javac")
    if compiler:
        java = Path(compiler).resolve().with_name("java.exe" if os.name == "nt" else "java")
        if java.is_file():
            return str(java), java.stat().st_mtime_ns
    return None


@lru_cache(maxsize=4)
def _java(key: tuple[str, int]) -> tuple[Candidate, ...]:
    probe = Path(__file__).with_name("MathProbe.java").resolve()
    samples = "".join(" ".join(map(str, args)) + "\n" for batch in _CASES.values() for args in batch)
    samples = samples.replace("inf", "Infinity").replace("nan", "NaN")
    env = {k: v for k, v in os.environ.items() if k.upper() not in {
        "CLASSPATH", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS",
    }}
    with TemporaryDirectory() as cwd:
        try:
            run = subprocess.run(
                [key[0], "-cp", cwd, "--source", "17", str(probe)],
                input=samples, text=True, encoding="utf-8", errors="replace",
                cwd=cwd, env=env, capture_output=True, check=True, timeout=15,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("local Math discovery failed, check the JDK 17+ installation") from exc
    candidates = []
    for line in run.stdout.splitlines():
        name, n, *results = line.split()
        if not name.isascii() or not name.isidentifier() or n not in ("1", "2") or len(results) != len(_CASES[int(n)]):
            raise ValueError("invalid local Math probe result")
        candidates.append(Candidate("Math." + name, int(n), tuple(map(float, results))))
    return tuple(candidates)


def _equivalent(a: float, b: float) -> bool:
    if a == b:
        return a != 0 or math.copysign(1, a) == math.copysign(1, b)
    if not (math.isfinite(a) and math.isfinite(b)):
        return math.isnan(a) and math.isnan(b)
    return (a > 0) == (b > 0) and a != 0 and b != 0 and abs(a - b) <= 3 * min(math.ulp(a), math.ulp(b))


def match(source: Candidate, candidates: tuple[Candidate, ...]) -> Candidate:
    pool = [c for c in candidates if c.arity == source.arity]
    for phase in (slice(None, len(_SEARCH)), slice(len(_SEARCH), None)):
        pool = [c for c in pool if all(
            _equivalent(a, b) for a, b in zip(source.values[phase], c.values[phase], strict=True)
        )]
    if len(pool) != 1:
        raise ValueError(f"{source.symbol}: expected one behavioral match, found {len(pool)}")
    return pool[0]


def _contract(source_lang: str, src: Candidate, target: str, args: list[str]) -> tuple[str, str]:
    """Use a typed contract only for targets without an observation provider."""
    from universal_migrator.stdlib_registry import (
        REGISTRY,
        render_template,
        resolve_symbol,
    )

    eligible = []
    for key in resolve_symbol(source_lang, src.symbol):
        operation = REGISTRY[key]
        spec = operation.langs[target]
        if (key.startswith("math.f64.") and operation.returns == "f64"
                and len(operation.parameters) == src.arity
                and spec.effect == "pure" and spec.form == "expression"
                and all(spec.template.count("{" + p + "}") == 1 for p in operation.parameters)):
            eligible.append(operation)
    if len(eligible) != 1:
        raise ValueError(f"{src.symbol}: no unique pure double contract for {target}")
    operation = eligible[0]
    bound = dict(zip(operation.parameters, args, strict=True))
    return operation.op_id, render_template(operation.langs[target].template, bound)


def resolve(mod: UIRModule, target: str, external: list[Intrinsic]) -> dict[str, str]:
    """Build per-emission templates. Never change the global emitter tables."""
    calls = {}
    for node in external:
        if len(node.args) not in _CASES or any(not a.ty.is_numeric for a in node.args):
            raise ValueError(f"{node.name}: discovery requires one or two known numeric arguments")
        if calls.setdefault(node.name, len(node.args)) != len(node.args):
            raise ValueError(f"{node.name}: conflicting call arities")
    languages = {mod.source_lang, target}
    if mod.source_lang not in {"python", "java"} or target not in {"python", "java", "c", "cpp", "rust", "csharp"}:
        raise ValueError(f"no runtime discovery route for {mod.source_lang} to {target}: {sorted(calls)}")
    with _LOCK:
        providers = {"python": _python()} if "python" in languages else {}
        if "java" in languages:
            key = jdk_key()
            if not key:
                raise ValueError("local Math discovery requires JDK 17+ with javac on PATH")
            providers["java"] = _java(key)

    templates = {}
    records = []
    for name, n in sorted(calls.items()):
        src = next((c for c in providers[mod.source_lang] if c.symbol == name and c.arity == n), None)
        if src is None:
            raise ValueError(f"unsupported runtime signature or domain: {name}/{n}")
        args = ["{" + str(i) + "}" for i in range(n)]
        if target != "python":
            args = [f"(({a}) as f64)" if target == "rust" else f"((double)({a}))" for a in args]
        if target in providers:
            dst = src if target == mod.source_lang else match(src, providers[target])
            binding = dst.symbol
            method = "runtime_identity" if src is dst else "differential"
            prefix = "_um_" if target == "python" else "java.lang."
            templates[name] = f"{prefix}{binding}({', '.join(args)})"
        else:
            binding, templates[name] = _contract(mod.source_lang, src, target, args)
            method = "catalog_contract"
        records.append({
            "source": name, "target": binding, "arity": n, "method": method,
            "source_cases": len(src.values),
            "search_cases": len(_SEARCH) if method == "differential" else 0,
            "validation_cases": len(src.values) - len(_SEARCH) if method == "differential" else 0,
            "fidelity": "unverified",
        })
    mod.resolutions.extend(records)
    return templates
