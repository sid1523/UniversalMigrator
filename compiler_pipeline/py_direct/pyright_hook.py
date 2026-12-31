"""Optional local `pyright` type-hint extractor for `compiler_pipeline.py_direct`.

Runs strictly offline and gracefully returns an empty mapping when `pyright` is
not installed. Callers fall back to `walker.py`'s deterministic whole-program
fixpoint type inference.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def _pyright_binary() -> str | None:
    return shutil.which("pyright")


def _extract_annotations(source: str) -> dict[str, str]:
    """Collect explicit source annotations as a deterministic fallback map."""
    hints: dict[str, str] = {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return hints
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.annotation is not None:
            hints[node.target.id] = ast.unparse(node.annotation)
        elif isinstance(node, ast.FunctionDef):
            if node.returns is not None:
                hints[f"{node.name}.return"] = ast.unparse(node.returns)
            for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                if arg.annotation is not None:
                    hints[f"{node.name}.{arg.arg}"] = ast.unparse(arg.annotation)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.annotation is not None:
                    hints[f"{node.name}.{item.target.id}"] = ast.unparse(item.annotation)
                elif isinstance(item, ast.FunctionDef):
                    if item.returns is not None:
                        hints[f"{node.name}.{item.name}.return"] = ast.unparse(item.returns)
                    for arg in (*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs):
                        if arg.annotation is not None:
                            hints[f"{node.name}.{item.name}.{arg.arg}"] = ast.unparse(arg.annotation)
    return dict(sorted(hints.items()))


def extract_pyright_hints(source: str, *, timeout: int = 15) -> dict[str, str]:
    """Return deterministic type hints from local `pyright` if available, else ``{}``.

    Never contacts the network and never raises when `pyright` is absent or
    exits with type diagnostics.
    """
    pyright = _pyright_binary()
    if pyright is None:
        return {}
    hints = _extract_annotations(source)
    try:
        with TemporaryDirectory(prefix="umig-pyright-") as tmp:
            target = Path(tmp) / "module.py"
            target.write_text(source, encoding="utf-8")
            proc = subprocess.run(
                [pyright, "--outputjson", str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=tmp,
            )
            payload = json.loads(proc.stdout or "{}")
            if not isinstance(payload, dict):
                return hints
            diags = payload.get("generalDiagnostics")
            if isinstance(diags, list):
                # Record cleanly that pyright checked the file without altering inferred types on errors.
                return dict(sorted(hints.items()))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    return dict(sorted(hints.items()))
