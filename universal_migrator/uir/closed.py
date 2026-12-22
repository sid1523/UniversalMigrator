"""Nothing unresolved may reach an emitter.

Frontends keep going when they meet something they do not model. This pass runs
after type inference and rejects every program in which such a gap is still part
of the tree: a skipped expression, an unknown name, type or method, or a value
used as another kind of thing (a pointer as a number, a function as a variable).
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass
import re
from typing import Any, Iterator

from universal_migrator.uir import nodes as N

SCALARS = frozenset({"i32", "i64", "u8", "u16", "u32", "u64", "f64", "bool"})
CONTAINERS = frozenset({"list", "dict", "tuple"})
_IMPLICIT_THIS = frozenset({"java", "csharp", "cpp"})
_BY_REFERENCE = frozenset({"c", "cpp", "rust"})


def walk(node: Any) -> Iterator[Any]:
    """Every UIR node below ``node``, itself included."""
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            stack.extend(reversed(list(item.values())))
        elif is_dataclass(item) and not isinstance(item, N.UIRType):
            yield item
            stack.extend(getattr(item, f.name) for f in reversed(fields(item)))


def _rewrite(node: Any, change) -> Any:
    """Apply ``change`` to every expression, children first, in place."""
    if isinstance(node, list):
        node[:] = [_rewrite(x, change) for x in node]
        return node
    if isinstance(node, tuple):
        return tuple(_rewrite(x, change) for x in node)
    if isinstance(node, dict):
        for key in node:
            node[key] = _rewrite(node[key], change)
        return node
    if is_dataclass(node) and not isinstance(node, N.UIRType):
        for f in fields(node):
            old = getattr(node, f.name)
            if isinstance(old, (list, dict, tuple)) or is_dataclass(old):
                new = _rewrite(old, change)
                if new is not old:
                    setattr(node, f.name, new)
        return change(node) if isinstance(node, N.UIRExpr) else node
    return node


def _bases(mod: N.UIRModule, struct: N.UIRStruct) -> list[N.UIRStruct]:
    known, chain = {s.name: s for s in mod.structs}, []
    while struct is not None and struct not in chain:
        chain.append(struct)
        struct = known.get(struct.base or "")
    return chain


def _locals(func: N.UIRFunc | None, body: list) -> set[str]:
    names = {p.name for p in func.params} if func else set()
    for node in walk(body):
        if isinstance(node, N.Decl):
            names.add(node.name)
        elif isinstance(node, (N.ForRange, N.ForEach)):
            names |= {node.var, getattr(node, "index_var", None) or node.var}
        elif isinstance(node, N.TryCatch) and node.catch_var:
            names.add(node.catch_var)
    return names


def bind_implicit_this(mod: N.UIRModule) -> None:
    """Java, C# and C++ may name a member of the current object without ``this``."""
    if mod.source_lang not in _IMPLICIT_THIS:
        return
    functions = {f.name for f in mod.functions}
    for struct in mod.structs:
        chain = _bases(mod, struct)
        member = {f.name: f.ty for s in reversed(chain) for f in s.fields}
        method = {m.name: m.return_ty for s in reversed(chain) for m in s.methods if not m.is_ctor}
        shared = {c.name for s in chain for c in s.constants}
        for func in struct.methods:
            local = _locals(func, func.body)
            this = N.t_struct(struct.name)

            def change(node):
                if isinstance(node, N.Var) and node.name in member and node.name not in local | shared:
                    return N.FieldAccess(N.Var("this", this), node.name, member[node.name])
                if isinstance(node, N.Call) and node.callee in method and node.callee not in functions:
                    return N.MethodCall(N.Var("this", this), node.callee, node.args, method[node.callee])
                return node

            _rewrite(func.body, change)


def inherited_method_types(mod: N.UIRModule) -> None:
    """A call to a method that only a base class defines has that method's type."""
    structs = {s.name: s for s in mod.structs}
    for node in walk([mod.structs, mod.functions, mod.main_body]):
        if isinstance(node, N.MethodCall) and node.ty == N.T_ANY and node.receiver.ty.name in structs:
            for struct in _bases(mod, structs[node.receiver.ty.name]):
                found = next((m for m in struct.methods if m.name == node.method), None)
                if found:
                    node.ty = found.return_ty
                    break


def narrow_wrapping(mod: N.UIRModule) -> None:
    """``wrapping_add`` and friends wrap at the width of their operand, not at 64 bits."""
    if mod.source_lang != "rust":
        return

    def change(node):
        if isinstance(node, N.Intrinsic) and node.name.startswith("wrap_") and node.args and node.args[0].ty.kind in ("u8", "u16", "i32", "i64"):
            return N.Cast(node, node.args[0].ty)
        return node

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)


def signed_bytes(mod: N.UIRModule) -> None:
    """An element read from a Java ``byte[]`` is signed; UIR bytes are not."""
    if mod.source_lang != "java":
        return
    from universal_migrator.uir.frontends.brace_base import sign_extend

    read: dict[int, N.Index] = {}

    def change(node):
        if isinstance(node, N.Index) and node.receiver.ty.kind == "bytes":
            node.ty = N.T_U8
            new = sign_extend(node, 8)
            read[id(new)] = node
            return new
        return node

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
        for node in walk(part):
            if isinstance(node, N.Assign) and id(node.target) in read:
                node.target = read[id(node.target)]


def map_puts(mod: N.UIRModule) -> None:
    """``m.put(k, v);`` as a statement is ``m[k] = v`` in every other language."""
    if mod.source_lang != "java":
        return

    def visit(stmts: list) -> None:
        for i, st in enumerate(stmts):
            call = st.expr if isinstance(st, N.ExprStmt) else None
            if isinstance(call, N.MethodCall) and call.method == "put" and len(call.args) == 2 and call.receiver.ty.kind == "dict":
                stmts[i] = N.Assign(N.Index(call.receiver, call.args[0], call.receiver.ty.params[1]), call.args[1])

    for func in [*mod.functions, *(m for s in mod.structs for m in [*s.methods, *s.static_methods])]:
        for part in [func.body, *(v for n in walk(func.body) for v in vars(n).values() if isinstance(v, list))]:
            visit(part)
    for part in [mod.main_body, *(v for n in walk(mod.main_body) for v in vars(n).values() if isinstance(v, list))]:
        visit(part)


_COMMENTS_AND_TEXT = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\\\.|[^\"\\\\\n])*\"", re.S)
_WORDS_BEFORE_NAMES = frozenset({"return", "else", "new", "throw", "case", "goto", "in", "as", "is", "let", "mut", "const", "static", "final", "ref", "out", "using", "import", "package", "struct", "class", "enum"})


def character_names(source: str, lang: str) -> dict[str, bool]:
    """Names declared as a character; ``False`` when the file also declares the name as something else."""
    text = _COMMENTS_AND_TEXT.sub(" ", source)
    if lang == "rust":
        declared = [(n, t) for n, t in re.findall(r"\b(\w+)\s*:\s*&?\s*(?:mut\s+)?(\w+)", text)]
        declared += [(n, "char" if v else "") for n, v in re.findall(r"\blet\s+(?:mut\s+)?(\w+)\s*=\s*('(?:\\\\.|[^'\\\\])')?", text)]
        declared += re.findall(r"\bfn\s+(\w+)\s*\([^)]*\)\s*->\s*(\w+)", text)
    else:
        declared = [(n, t) for t, n in re.findall(r"\b(\w+)\s+(\w+)\s*(?=[=;,):({])", text) if t not in _WORDS_BEFORE_NAMES]
    kinds: dict[str, set[bool]] = {}
    for name, type_name in declared:
        kinds.setdefault(name, set()).add(type_name in ("char", "Character"))
    return {name: kind == {True} for name, kind in kinds.items() if True in kind}


def spell_characters(mod: N.UIRModule) -> None:
    """Where a character becomes text, UIR's number for it has to become a letter."""
    if not mod.char_names and mod.source_lang not in ("cpp", "java", "csharp", "rust"):
        return

    def is_char(e) -> bool:
        if getattr(e, "is_char", False):
            return True
        if isinstance(e, (N.Var, N.FieldAccess, N.Call, N.MethodCall)):
            name = next(getattr(e, f) for f in ("name", "field_name", "callee", "method") if hasattr(e, f))
            if name in mod.char_names and e.ty.kind in SCALARS:
                if not mod.char_names[name]:
                    raise ValueError(f"source uses constructs this engine does not model: {name} is declared both as a character and as another type")
                return True
        if isinstance(e, N.Ternary):
            return is_char(e.then_expr) and is_char(e.else_expr)
        return isinstance(e, N.Intrinsic) and (
            e.name in ("char_to_lower", "char_to_upper", "c_str_byte") or e.name == "ord" and mod.source_lang != "python") and e.ty.kind in SCALARS

    def spell(e):
        if not is_char(e):
            return e
        return N.Lit(N.T_STR, chr(e.value)) if isinstance(e, N.Lit) else N.Intrinsic("chr", [e], N.T_STR)

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        for node in walk(part):
            if isinstance(node, N.Print):
                node.args = [spell(a) for a in node.args]
            elif isinstance(node, N.Binary) and node.op == "+" and "str" in (node.left.ty.kind, node.right.ty.kind):
                node.left, node.right = spell(node.left), spell(node.right)
            elif isinstance(node, N.AugAssign) and node.op == "+" and node.target.ty.kind == "str":
                node.value = spell(node.value)
            elif isinstance(node, N.Cast) and node.target_ty.kind == "str":
                node.expr = spell(node.expr)
            elif isinstance(node, N.Intrinsic) and (node.name == "str_concat" or node.name == "list_push" and node.args[0].ty.kind == "str"):
                node.args = [spell(a) for a in node.args]


def _enum_values(mod: N.UIRModule):
    """A test for expressions that hold a Java or C# enum constant, which UIR keeps as a number."""
    enums, names = {e.name for e in mod.enums}, set()
    params = {f.name: [p.name for p in f.params] for f in mod.functions}

    def holds(e) -> bool:
        if isinstance(e, N.FieldAccess):
            return isinstance(e.receiver, N.Var) and e.receiver.name in enums or e.field_name in names
        if isinstance(e, N.Ternary):
            return holds(e.then_expr) or holds(e.else_expr)
        return isinstance(e, N.Var) and e.name in names or isinstance(e, N.Call) and e.callee in names

    if enums and mod.source_lang in ("java", "csharp"):
        size = -1
        while size != len(names):
            size = len(names)
            for func in [*mod.functions, *(m for s in mod.structs for m in [*s.methods, *s.static_methods]), N.UIRFunc("", [], N.T_VOID, mod.main_body)]:
                for node in walk(func.body):
                    if isinstance(node, N.Decl) and node.init is not None and holds(node.init):
                        names.add(node.name)
                    elif isinstance(node, N.Assign) and holds(node.value):
                        names.add(getattr(node.target, "name", None) or getattr(node.target, "field_name", ""))
                    elif isinstance(node, N.Return) and node.value is not None and holds(node.value):
                        names.add(func.name)
                    elif isinstance(node, N.Call):
                        names |= {p for a, p in zip(node.args, params.get(node.callee, ())) if holds(a)}
    return holds


def _types(node: Any) -> Iterator[N.UIRType]:
    for f in fields(node):
        value = getattr(node, f.name)
        if isinstance(value, N.UIRType):
            stack = [value]
            while stack:
                ty = stack.pop()
                yield ty
                stack.extend(ty.params)


def _leaves(ty: N.UIRType) -> Iterator[N.UIRType]:
    if ty.params:
        for part in ty.params:
            yield from _leaves(part)
    else:
        yield ty


def validate_closed(mod: N.UIRModule, target: str) -> None:
    """Raise ``ValueError`` naming everything in the module that no emitter could know."""
    problems: dict[str, None] = {}
    same_language = target == mod.source_lang  # names the file does not define still mean the same thing
    structs = {s.name: s for s in mod.structs}
    enums = {e.name for e in mod.enums}
    functions = {f.name: f for f in mod.functions}
    constants = {c.name for c in mod.constants}
    shared = {n.name for n in mod.main_body if isinstance(n, N.Decl)}
    is_enum = _enum_values(mod)
    for name in {n for n in functions if sum(f.name == n for f in mod.functions) > 1}:
        problems[f"{name}: overloaded function"] = None

    def scope(where: str, func: N.UIRFunc | None, body: list, owner: N.UIRStruct | None) -> None:
        chain = _bases(mod, owner) if owner else []
        names = _locals(func, body) | constants | enums | structs.keys() | shared | {c.name for s in chain for c in s.constants}
        if owner:
            names |= {"this", "self", "cls", "super", "base"}

        def bad(text: str) -> None:
            problems.setdefault(f"{where}: {text}")

        for node in walk([func.params if func else [], body]):
            for ty in () if same_language else _types(node):
                if ty.kind in ("struct", "enum") and ty.name and ty.name not in structs and ty.name not in enums:
                    bad(f"type {ty.name} is not part of the program")
            if isinstance(node, N.Intrinsic) and node.name.startswith("unparsed:"):
                bad(f"not translated: {node.name[9:]}")
            elif same_language:
                continue
            elif isinstance(node, N.Intrinsic) and node.args and node.args[0].ty.kind == "struct" and node.name.startswith(("list_", "dict_", "str_", "bytes_")):
                bad(f"{node.name} of a {node.args[0].ty.name}")
            elif isinstance(node, N.Index) and node.receiver.ty.kind == "struct" and mod.source_lang != "python":
                bad(f"an element of a {node.receiver.ty.name}")
            elif isinstance(node, N.MethodCall) and target in ("rust", "c") and node.receiver.ty.name in structs and node.method not in {
                    m.name for m in [*structs[node.receiver.ty.name].methods, *structs[node.receiver.ty.name].static_methods]} and node.method in {
                    m.name for s in _bases(mod, structs[node.receiver.ty.name]) for m in s.methods}:
                bad(f"method {node.method} is inherited by {node.receiver.ty.name}, and {target} has no inheritance")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind in CONTAINERS | {"str", "bytes"} and mod.source_lang != "python":
                bad(f"method {node.method} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.Var) and node.name not in names:
                bad(f"function {node.name} used as a value" if node.name in functions else f"unknown name {node.name}")
            elif isinstance(node, N.Call):
                if node.callee in names and node.callee not in structs and node.callee not in functions:
                    bad(f"call through the variable {node.callee}")
                elif node.callee in functions:
                    for arg, param in zip(node.args, functions[node.callee].params):
                        if {arg.ty.kind in SCALARS, param.ty.kind in SCALARS} == {True, False} and (arg.ty.kind in CONTAINERS or param.ty.kind in CONTAINERS):
                            bad(f"{node.callee} takes the address of a variable")
                elif node.callee.isidentifier() and node.callee not in structs and node.callee not in names:
                    bad(f"unresolved function {node.callee}")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind in SCALARS:
                bad(f"method {node.method} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.FieldAccess) and node.receiver.ty.kind in SCALARS | CONTAINERS | {"str", "bytes"}:
                bad(f"member {node.field_name} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.NewStruct) and node.args and node.struct_name in structs and not any(
                    m.is_ctor for s in _bases(mod, structs[node.struct_name]) for m in s.methods) and len(node.args) != len(structs[node.struct_name].fields):
                bad(f"{node.struct_name} has no matching constructor")
            elif isinstance(node, (N.Cast, N.Binary)) and node.ty.kind == "str" and any(
                    is_enum(getattr(node, f, None)) for f in ("expr", "value", "operand", "left", "right")):
                bad("an enum constant turned into text")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind == "struct" and node.receiver.ty.name in structs:
                has = {m.name for s in _bases(mod, structs[node.receiver.ty.name]) for m in [*s.methods, *s.static_methods]}
                if node.method not in has:
                    bad(f"type {node.receiver.ty.name} has no method {node.method}")
            elif isinstance(node, (N.Decl, N.Assign)):
                to = node.ty if isinstance(node, N.Decl) else node.target.ty
                value = node.init if isinstance(node, N.Decl) else node.value
                if value is not None and (to.kind in SCALARS and value.ty.kind in CONTAINERS or to.kind in CONTAINERS and value.ty.kind in SCALARS):
                    bad("a pointer used as a value, or a value as a pointer")
                if value is not None and to.kind == value.ty.kind == "struct" and to.name in structs and value.ty.name in structs and structs[to.name] not in _bases(mod, structs[value.ty.name]):
                    bad(f"a {value.ty.name} used as a {to.name}")
                if value is not None and to.kind == "struct" and isinstance(value, N.ListLit):
                    bad(f"braces initialize a {to.name}")
            elif isinstance(node, N.Print) and any(is_enum(a) for a in node.args):
                bad("printing an enum constant")
            elif isinstance(node, N.Print) and target != mod.source_lang:
                for arg in node.args:
                    if arg.ty.kind in CONTAINERS and (target in ("javascript", "typescript", "c") or any(x.kind not in ("i32", "i64", "u8", "u16", "u32", "u64") for x in _leaves(arg.ty))):
                        bad(f"printing a whole {arg.ty.kind}, which {target} formats differently")
        if func and target not in _BY_REFERENCE:
            by_reference = {p.name for p in func.params if p.is_ref and p.ty.kind in SCALARS | {"str"}}
            for node in walk(body):
                if isinstance(node, (N.Assign, N.AugAssign)) and isinstance(node.target, N.Var) and node.target.name in by_reference:
                    bad(f"assigns to the caller's {node.target.name}, which {target} passes by value")

    for func in mod.functions:
        scope(func.name, func, func.body, None)
    for struct in mod.structs:
        for func in [*struct.methods, *struct.static_methods]:
            scope(f"{struct.name}.{func.name}", func, func.body, struct)
    scope("main", None, mod.main_body, None)
    if problems:
        shown = list(problems)
        more = f"; and {len(shown) - 12} more" if len(shown) > 12 else ""
        raise ValueError("source uses constructs this engine does not model: " + "; ".join(shown[:12]) + more)


__all__ = ["bind_implicit_this", "inherited_method_types", "character_names", "map_puts", "narrow_wrapping", "signed_bytes", "spell_characters", "validate_closed", "walk"]
