"""TypeScript compiler AST adapter for the integer-oriented JS/TS subset."""
from __future__ import annotations

from dataclasses import fields, is_dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from universal_migrator.uir import nodes as ir


def typescript_path() -> Path:
    """Only trust an explicit compiler or the installation providing tsc on PATH."""
    configured = os.environ.get("UMIG_TYPESCRIPT")
    if configured:
        path = Path(configured)
        if path.is_absolute() and path.is_file():
            return path
        raise ValueError("UMIG_TYPESCRIPT must be an absolute path to typescript.js")
    tsc = shutil.which("tsc")
    if tsc:
        bindir = Path(tsc).resolve().parent
        for path in (bindir.parent / "lib/typescript.js", bindir / "node_modules/typescript/lib/typescript.js",
                     bindir.parent / "typescript/lib/typescript.js"):
            if path.is_file():
                return path
    raise ValueError("JS/TS input requires TypeScript on PATH or UMIG_TYPESCRIPT pointing to typescript.js")


_TYPE_ARGS = {"UIRFunc": 2, "UIRParam": 1, "UIRConst": 1, "Decl": 1,
              "ForEach": 1, "ForRange": 1, "Cast": 1, "ListLit": 0, "Lit": 0, "Intrinsic": 2}
_NODES = {cls.__name__: cls for cls in (
    ir.UIRFunc, ir.UIRParam, ir.UIRConst, ir.Decl, ir.ForEach, ir.ForRange, ir.Cast, ir.ListLit, ir.Lit,
    ir.Intrinsic, ir.Var, ir.Call, ir.Unary, ir.Binary, ir.Index, ir.Ternary, ir.Return, ir.If, ir.While,
    ir.Break, ir.Continue, ir.Print, ir.ExprStmt, ir.Assign, ir.AugAssign,
)}


def _type(name) -> ir.UIRType:
    return ir.t_list(_type(name[0])) if isinstance(name, list) else ir.UIRType(name)


def _decode(record: dict):
    if "kind" not in record:
        return record
    kind, args = record["kind"], record["args"]
    if kind in _TYPE_ARGS:
        i = _TYPE_ARGS[kind]
        args[i] = _type(args[i])
    return _NODES[kind](*args)


def _parse(source: str, filename: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise ValueError("JS/TS input requires Node.js")
    try:
        result = subprocess.run(
            [node, "--max-old-space-size=384", str(Path(__file__).with_suffix(".cjs")), str(typescript_path())],
            input=json.dumps({"name": filename, "source": source}).encode(),
            capture_output=True, timeout=30, env={k: v for k, v in os.environ.items() if k.upper() != "NODE_OPTIONS"},
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"JS/TS parser timed out for {filename}") from exc
    if result.returncode:
        raise ValueError(result.stderr[:2000].decode("utf-8", errors="replace").strip())
    return json.loads(result.stdout, object_hook=_decode)


def _walk(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif is_dataclass(node) and not isinstance(node, ir.UIRType):
        yield node
        for field in fields(node):
            yield from _walk(getattr(node, field.name))


def _bind(data: dict, imports: dict[str, str], prefix: str) -> dict[str, str]:
    """Qualify private globals and statically bind direct references and calls."""
    names = dict(imports)
    exports = {}
    for decl in [*data["functions"], *data["constants"]]:
        if decl.name in names:
            raise ValueError(f"duplicate JS/TS binding: {decl.name}")
        names[decl.name] = prefix + decl.name
        if decl.is_public:
            exports[decl.name] = names[decl.name]
        decl.name = names[decl.name]
    for body, params in [(f.body, f.params) for f in data["functions"]] + [(data["main"], []), (data["constants"], [])]:
        locals_ = {p.name for p in params}
        for item in _walk(body):
            if isinstance(item, (ir.Decl, ir.ForEach, ir.ForRange)):
                local = item.name if isinstance(item, ir.Decl) else item.var
                if local in names or local in locals_:
                    raise ValueError(f"unsupported shadowed JS/TS binding: {local}")
                locals_.add(local)
            elif isinstance(item, ir.Call):
                if item.callee not in names or item.callee in locals_:
                    raise ValueError(f"unresolved JS/TS function: {item.callee}")
                item.callee = names[item.callee]
            elif isinstance(item, ir.Var) and item.name not in locals_:
                if item.name not in names:
                    raise ValueError(f"unresolved JS/TS name: {item.name}")
                item.name = names[item.name]
    return exports


def parse_ecma(source: str, lang: str, name: str) -> ir.UIRModule:
    data = _parse(source, name + (".ts" if lang == "typescript" else ".js"))
    if data["imports"]:
        raise ValueError("use --entry to resolve JS/TS imports")
    _bind(data, {}, "")
    return ir.UIRModule(name, lang, constants=data["constants"], functions=data["functions"], main_body=data["main"])


def link_ecma(root: Path, entry: Path, read: Callable[[Path], str]) -> ir.UIRModule:
    lang = "typescript" if entry.suffix in (".ts", ".mts") else "javascript"
    mod = ir.UIRModule(entry.stem, lang)
    loaded: dict[Path, dict[str, str]] = {}
    visiting: set[Path] = set()

    def load(path: Path) -> dict[str, str]:
        if path in loaded:
            return loaded[path]
        if path in visiting:
            raise ValueError(f"cyclic JS/TS import: {path}")
        if len(visiting) >= 128:
            raise ValueError("import depth exceeds 128")
        visiting.add(path)
        data = _parse(read(path), path.relative_to(root).as_posix())
        imports = {}
        for specifier, bindings in data["imports"]:
            if not specifier.startswith(("./", "../")) or "\\" in specifier or ":" in specifier:
                raise ValueError(f"expected relative JS/TS import: {specifier}")
            base = Path(os.path.abspath(path.parent / specifier))
            if not base.is_relative_to(root):
                raise ValueError(f"import outside project: {specifier}")
            candidates = [base]
            if not base.suffix:
                candidates = [p.with_suffix(ext) for p in (base, base / "index") for ext in (".ts", ".js", ".mts", ".mjs")]
            elif lang == "typescript" and base.suffix in (".js", ".mjs") and not base.is_file():
                candidates = [base.with_suffix(".ts" if base.suffix == ".js" else ".mts")]
            matches = [p for p in candidates if p.suffix in (".js", ".ts", ".mjs", ".mts") and p.is_file()]
            if len(matches) != 1:
                raise ValueError(f"missing or ambiguous JS/TS module: {specifier}")
            available = load(matches[0])
            for symbol, alias in bindings:
                if symbol not in available or alias in imports:
                    raise ValueError(f"missing or conflicting import: {symbol} from {specifier}")
                imports[alias] = available[symbol]
        if path != entry and data["main"]:
            raise ValueError(f"unsupported import-time statements in {path}")
        exports = _bind(data, imports, "" if path == entry else f"um_m{len(loaded)}_")
        if path != entry:
            for decl in [*data["functions"], *data["constants"]]:
                decl.is_public = False
        mod.functions.extend(data["functions"])
        mod.constants.extend(data["constants"])
        mod.main_body.extend(data["main"])
        mod.source_files.append(path.as_posix())
        visiting.remove(path)
        loaded[path] = exports
        return exports

    load(entry)
    return mod
