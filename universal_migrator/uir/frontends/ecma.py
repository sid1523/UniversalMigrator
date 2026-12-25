"""TypeScript compiler AST adapter for the integer-oriented JS/TS subset."""
from __future__ import annotations

from copy import deepcopy
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from universal_migrator.uir.classes import caught
from universal_migrator.uir import nodes as ir
from universal_migrator.uir.binding import recover_call
from universal_migrator.uir.closure import local_names, walk_ir
from universal_migrator.uir.frontends.brace_base import _bounds_are_fixed, _step_before_continue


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
    ir.MethodCall, ir.FieldAccess, ir.NewStruct, ir.Throw,
)}


def _type(name) -> ir.UIRType:
    if isinstance(name, list):
        return ir.t_list(_type(name[0])) if len(name) == 1 else ir.t_dict(*map(_type, name))
    return ir.t_struct(name[7:]) if name.startswith("struct:") else ir.UIRType(name)


_tries = itertools.count(1)


def _loop(start: list, cond, step: list, body: list):
    """A ``for`` loop: a range when nothing in the body changes it, or else its parts around a while loop."""
    if (len(start) == len(step) == 1 and isinstance(cond, ir.Binary) and cond.op in ("<", "<=") and isinstance(cond.left, ir.Var)
            and isinstance(step[0], ir.AugAssign) and step[0].op == "+" and cond.left == step[0].target == ir.Var(start[0].name)
            and _bounds_are_fixed(start[0].name, cond.right, step[0].value, body)):
        by = step[0].value
        return ir.ForRange(start[0].name, ir.T_I64, start[0].init, cond.right, None if by == ir.Lit(ir.T_I64, 1) else by, body, cond.op == "<=")
    used = {n.name for n in walk_ir(step) if isinstance(n, ir.Var)}
    if used & local_names(body, []):
        raise ValueError("a loop whose body hides a name that the loop's step uses")
    whole = ir.If(ir.Lit(ir.T_BOOL, True), [*start, ir.While(cond, [*_step_before_continue(body, step), *deepcopy(step)])], [])
    whole.is_loop = True   # only there to give the declarations a scope; _bind takes it away
    return whole


def _decode(record: dict):
    if "kind" not in record:
        return record
    kind, args = record["kind"], record["args"]
    if kind == "For":
        return _loop(*args)
    if kind == "DictLit":
        return ir.DictLit(_type(args[0]), _type(args[1]), [])
    if kind == "Method":
        return ir.UIRFunc(args[0], args[1], _type(args[2]), args[3], is_ctor=args[4] == "constructor",
                          abstract=args[4] == "abstract", getter=args[4] == "getter", virtual=True)
    if kind == "Class":
        return ir.UIRStruct(args[0], [ir.UIRField(name, _type(ty), start) for name, ty, start in args[1]], args[2], is_public=args[3],
                            bases=args[4], interface=args[5])
    if kind == "Try":
        return caught(args[0], [tuple(c) for c in args[1]], args[2], next(_tries))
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


def _bind(data: dict, imports: dict[str, str], prefix: str, mod: ir.UIRModule, functions: dict, location: str) -> dict[str, str]:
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
    for struct in data["structs"]:
        if struct.name in names or struct.name in names.values() or any(s.name == struct.name for s in mod.structs):
            raise ValueError(f"duplicate JS/TS binding: {struct.name}")
    functions.update((f.name, f) for f in data["functions"])
    classes = {s.name for s in data["structs"]}
    def bind_expr(expr, locals_):
        for item in walk_ir(expr):
            if isinstance(item, ir.Call) and item.callee == "super":
                continue
            if isinstance(item, ir.Call):
                if item.callee in ("_um_js_number", "_um_js_trunc", "_um_js_floor") and not {"Number", "Math"} & (names.keys() | locals_.keys()):
                    item.ty = ir.T_I64
                    continue
                if item.callee not in names and item.callee not in locals_:
                    item.callee = recover_call(item.callee, item.args, names, functions, locals_,
                                               mod.resolutions, location)
                if item.callee in locals_ or names.get(item.callee) not in functions:
                    raise ValueError(f"unresolved JS/TS function: {item.callee}")
                item.callee = names[item.callee]
            elif isinstance(item, ir.NewStruct):
                if item.struct_name in locals_:
                    raise ValueError(f"a local name hides the class {item.struct_name}")
            elif isinstance(item, ir.Var) and item.name not in ("this", "super"):
                resolved = locals_.get(item.name, names.get(item.name))
                if resolved is None:
                    raise ValueError(f"unresolved JS/TS name: {item.name}")
                item.name = resolved

    # Some targets have function scope only. Give every block binding its
    # own emitted name while resolving references in its lexical scope.
    globals_ = set(names.values()) | classes
    fixed = {c.name for c in data["constants"]}

    def fresh(key):
        candidate = key
        serial = len(used)
        while candidate in used or candidate in globals_:
            candidate = f"um_local_{serial}_{key}"
            serial += 1
        used.add(candidate)
        return candidate

    def block(body, outer, params=()):
        scope = outer.copy()
        declared = set()
        for param in params:
            if param.name in declared:
                raise ValueError(f"duplicate JS/TS parameter: {param.name}")
            declared.add(param.name)
            scope[param.name] = fresh(param.name)
            param.name = scope[param.name]
        # A let/const declaration hides outer names even before initialization.
        for stmt in body:
            if isinstance(stmt, ir.Decl):
                if stmt.name in declared or (body is data["main"] and stmt.name in names):
                    raise ValueError(f"duplicate JS/TS binding: {stmt.name}")
                declared.add(stmt.name)
                scope[stmt.name] = None
        for stmt in body:
            if isinstance(stmt, ir.Decl):
                bind_expr(stmt.init, scope)
                scope[stmt.name] = fresh(stmt.name)
                stmt.name = scope[stmt.name]
                if stmt.is_const:
                    fixed.add(stmt.name)
                    stmt.is_const = isinstance(stmt.init, ir.Lit)   # what a constant list holds may still change
            elif isinstance(stmt, (ir.If, ir.While)):
                bind_expr(stmt.cond, scope)
                if isinstance(stmt, ir.If):
                    block(stmt.then_body, scope)
                    block(stmt.else_body, scope)
                else:
                    block(stmt.body, scope)
            elif isinstance(stmt, ir.TryCatch):
                block(stmt.try_body, scope)
                kind = stmt.kind_var
                handler = {**scope, stmt.catch_var: fresh(stmt.catch_var), kind: fresh(kind)}
                stmt.catch_var, stmt.catch_type = handler[stmt.catch_var], f"um:{handler[kind]}"
                block(stmt.catch_body, handler)
                block(stmt.finally_body, scope)
            elif isinstance(stmt, (ir.ForEach, ir.ForRange)):
                loop = {**scope, stmt.var: None}
                if isinstance(stmt, ir.ForEach):
                    bind_expr(stmt.iterable, loop)
                else:
                    bind_expr(stmt.start, loop)
                    bind_expr(stmt.stop, loop)
                    bind_expr(stmt.step, loop)
                loop[stmt.var] = fresh(stmt.var)
                stmt.var = loop[stmt.var]
                block(stmt.body, loop)
            else:
                bind_expr(stmt, scope)
                if isinstance(stmt, (ir.Assign, ir.AugAssign)) and isinstance(stmt.target, ir.Var) and stmt.target.name in fixed:
                    raise ValueError(f"assignment to the constant {stmt.target.name}")
        for i in range(len(body) - 1, -1, -1):
            if getattr(body[i], "is_loop", False):
                body[i:i + 1] = body[i].then_body

    bind_expr(data["constants"], {})
    bind_expr([f.default for s in data["structs"] for f in s.fields if f.default is not None], {})
    bind_expr([p.default for f in [*data["functions"], *(m for s in data["structs"] for m in s.methods)] for p in f.params if p.default is not None], {})
    for body, params in [(f.body, f.params) for f in [*data["functions"], *(m for s in data["structs"] for m in s.methods)]] + [(data["main"], [])]:
        used = set()
        block(body, {}, params)
    return exports


def parse_ecma(source: str, lang: str, name: str) -> ir.UIRModule:
    data = _parse(source, name + (".ts" if lang == "typescript" else ".js"))
    if data["imports"]:
        raise ValueError("use --entry to resolve JS/TS imports")
    mod = ir.UIRModule(name, lang, constants=data["constants"], functions=data["functions"], main_body=data["main"])
    _bind(data, {}, "", mod, {}, name)
    mod.structs = data["structs"]
    return mod


def link_ecma(root: Path, entry: Path, read: Callable[[Path], str]) -> ir.UIRModule:
    lang = "typescript" if entry.suffix in (".ts", ".mts") else "javascript"
    mod = ir.UIRModule(entry.stem, lang)
    loaded: dict[Path, dict[str, str]] = {}
    functions = {}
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
        prefix = "" if path == entry else f"um_m{len(loaded)}_"
        exports = _bind(data, imports, prefix, mod, functions, path.relative_to(root).as_posix())
        if path != entry:
            for decl in [*data["functions"], *data["constants"]]:
                decl.is_public = False
        mod.functions.extend(data["functions"])
        mod.constants.extend(data["constants"])
        mod.structs.extend(data["structs"])
        mod.main_body.extend(data["main"])
        mod.source_files.append(path.as_posix())
        visiting.remove(path)
        loaded[path] = exports
        return exports

    load(entry)
    return mod
