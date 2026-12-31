"""Static AST import guard: forbid LLM SDKs and network clients in the core engine.

Core migration, build, comparison, proof, and signing modules must remain 100%
offline and deterministic. Only explicitly allowlisted corpus fetchers (and
future opt-in Layer-3 providers) may import specific approved modules.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import json
from pathlib import Path
import sys

SCAN_TARGETS: tuple[str, ...] = (
    "compiler_pipeline",
    "universal_migrator",
    "repository_engine",
    "adapter_catalogs",
    "migrator.py",
)

SKIP_DIRS: frozenset[str] = frozenset({
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "build",
    "dist",
    ".venv",
    ".git",
})

FORBIDDEN_LLM_SDKS: frozenset[str] = frozenset({
    "openai",
    "anthropic",
    "google.genai",
    "google.generativeai",
    "litellm",
    "cohere",
    "mistralai",
    "groq",
    "ollama",
    "boto3",
    "botocore",
    "azure.ai",
    "huggingface_hub",
    "transformers",
    "langchain",
    "llama_index",
})

FORBIDDEN_NETWORK_CLIENTS: frozenset[str] = frozenset({
    "urllib.request",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "socket",
    "http.client",
    "websockets",
    "paramiko",
    "ftplib",
    "smtplib",
    "ssl",
})

FORBIDDEN_MODULES: frozenset[str] = FORBIDDEN_LLM_SDKS | FORBIDDEN_NETWORK_CLIENTS

# Explicit, minimal, per-file allowlist: relpath -> (allowed forbidden roots, reason).
# Only corpus fetchers and the opt-in Layer-3 provider module (never imported by
# Layer-1/2 migration, build, compare, proof, or signing) belong here.
ALLOWLIST: dict[str, tuple[frozenset[str], str]] = {
    "compiler_pipeline/collect.py": (
        frozenset({"urllib.request"}),
        "Opt-in GitHub corpus discovery CLI; pins commit SHAs, never executes repo code.",
    ),
    "compiler_pipeline/corpus_archives.py": (
        frozenset({"urllib.request"}),
        "Opt-in pinned GitHub archive downloader with SHA-256 verification; never invoked during migration.",
    ),
    "compiler_pipeline/routes/polish_providers.py": (
        frozenset({"urllib.request"}),
        "Opt-in Layer-3 polish provider module; never imported during Layer-1/2 migration, build, compare, proof, or signing.",
    ),
}


@dataclass(frozen=True)
class Violation:
    file: str
    line: int
    module: str
    rule: str
    statement: str

    def format(self) -> str:
        kind = "LLM SDK" if self.rule in FORBIDDEN_LLM_SDKS else "network client"
        return f"{self.file}:{self.line}: forbidden {kind} import '{self.module}' (matched '{self.rule}') via {self.statement}"

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "line": self.line,
            "module": self.module,
            "rule": self.rule,
            "kind": "llm_sdk" if self.rule in FORBIDDEN_LLM_SDKS else "network_client",
            "statement": self.statement,
        }


def _match_forbidden(name: str) -> str | None:
    if not name:
        return None
    for rule in FORBIDDEN_MODULES:
        if name == rule or name.startswith(rule + "."):
            return rule
    return None


def _iter_source_files(root: Path, targets: tuple[str, ...] = SCAN_TARGETS) -> list[Path]:
    found: list[Path] = []
    for rel in targets:
        target = root / rel
        if target.is_file() and target.suffix == ".py":
            found.append(target)
        elif target.is_dir():
            for py_file in sorted(target.rglob("*.py")):
                if any(part in SKIP_DIRS for part in py_file.relative_to(root).parts):
                    continue
                found.append(py_file)
    return found


def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _const_str_list(node: ast.AST | None) -> list[str]:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return []
    out: list[str] = []
    for elt in node.elts:
        val = _const_str(elt)
        if val is not None:
            out.append(val)
    return out


def _collect_importlib_aliases(nodes: list[ast.AST]) -> tuple[set[str], set[str]]:
    importlib_names: set[str] = {"importlib"}
    import_module_names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "importlib":
                    importlib_names.add(alias.asname or "importlib")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "importlib":
            for alias in node.names:
                if alias.name == "import_module":
                    import_module_names.add(alias.asname or "import_module")
    return importlib_names, import_module_names


def _is_dynamic_import_call(
    node: ast.Call,
    importlib_names: set[str],
    import_module_names: set[str],
) -> str | None:
    fn = node.func
    if isinstance(fn, ast.Name):
        if fn.id == "__import__":
            return "__import__"
        if fn.id in import_module_names:
            return "import_module"
    elif isinstance(fn, ast.Attribute) and fn.attr == "import_module":
        if isinstance(fn.value, ast.Name) and fn.value.id in importlib_names:
            return "importlib.import_module"
        # Also catch bare attribute access such as importlib_alias.import_module(...)
        return "import_module"
    return None


def scan_source(
    source: str,
    relpath: str,
    *,
    allowlist: dict[str, tuple[frozenset[str], str]] = ALLOWLIST,
) -> list[Violation]:
    """Scan a single Python source string for forbidden imports."""
    nodes = [node for node in ast.walk(ast.parse(source, filename=relpath)) if isinstance(node, (ast.Import, ast.ImportFrom, ast.Call))]
    allowed_rules = allowlist.get(relpath, (frozenset(), ""))[0]
    importlib_names, import_module_names = _collect_importlib_aliases(nodes)
    violations: list[Violation] = []

    def record(lineno: int, mod: str, statement: str) -> None:
        rule = _match_forbidden(mod)
        if rule is None or rule in allowed_rules:
            return
        violations.append(Violation(file=relpath, line=lineno, module=mod, rule=rule, statement=statement))

    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                record(node.lineno, alias.name, f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                continue
            mod = node.module or ""
            rule = _match_forbidden(mod)
            if rule is not None:
                record(node.lineno, mod, f"from {mod} import ...")
            else:
                for alias in node.names:
                    full = f"{mod}.{alias.name}" if mod else alias.name
                    record(node.lineno, full, f"from {mod} import {alias.name}")
        elif isinstance(node, ast.Call):
            kind = _is_dynamic_import_call(node, importlib_names, import_module_names)
            if kind is None:
                continue
            arg0 = _const_str(node.args[0]) if node.args else None
            if arg0 is None:
                for kw in node.keywords:
                    if kw.arg == "name":
                        arg0 = _const_str(kw.value)
                        break
            if arg0 is None:
                continue
            if _match_forbidden(arg0) is not None:
                record(node.lineno, arg0, f"{kind}({arg0!r})")
            elif kind == "__import__":
                fromlist_node = node.args[3] if len(node.args) >= 4 else None
                if fromlist_node is None:
                    for kw in node.keywords:
                        if kw.arg == "fromlist":
                            fromlist_node = kw.value
                            break
                for item in _const_str_list(fromlist_node):
                    full = f"{arg0}.{item}"
                    record(node.lineno, full, f"__import__({arg0!r}, fromlist=[{item!r}])")

    violations.sort(key=lambda v: (v.file, v.line, v.module, v.statement))
    return violations


def scan_repo(
    root: Path,
    *,
    targets: tuple[str, ...] = SCAN_TARGETS,
    allowlist: dict[str, tuple[frozenset[str], str]] = ALLOWLIST,
) -> tuple[int, list[Violation]]:
    """Scan all Python files under ``targets`` in ``root``. Returns (files_scanned, violations)."""
    root = Path(root)
    files = _iter_source_files(root, targets)
    violations: list[Violation] = []
    for py_file in files:
        rel = py_file.relative_to(root).as_posix()
        source = py_file.read_text(encoding="utf-8-sig")
        violations.extend(scan_source(source, rel, allowlist=allowlist))
    violations.sort(key=lambda v: (v.file, v.line, v.module, v.statement))
    return len(files), violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory to scan (default: repo root).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write JSON scan report.",
    )
    args = parser.parse_args(argv)
    files_scanned, violations = scan_repo(args.root)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "no-ai-guard-v1",
            "files_scanned": files_scanned,
            "allowlisted_files": {
                path: {"allowed_modules": sorted(mods), "reason": reason}
                for path, (mods, reason) in sorted(ALLOWLIST.items())
            },
            "violations": [v.to_dict() for v in violations],
            "ok": not violations,
        }
        args.json_out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if violations:
        print(f"NO-AI / NO-NETWORK GUARD FAILED ({len(violations)} violation(s) across {files_scanned} files):", file=sys.stderr)
        for v in violations:
            print(f"  {v.format()}", file=sys.stderr)
        return 1
    print(f"No-AI / no-network guard passed: {files_scanned} core files scanned, 0 violations ({len(ALLOWLIST)} allowlisted corpus file(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
