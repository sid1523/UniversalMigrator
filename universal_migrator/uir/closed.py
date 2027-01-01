"""Nothing unresolved may reach an emitter.

Frontends keep going when they meet something they do not model. This pass runs
after type inference and rejects every program in which such a gap is still part
of the tree: a skipped expression, an unknown name, type or method, or a value
used as another kind of thing (a pointer as a number, a function as a variable).
"""
from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import fields, is_dataclass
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


def method_params(mod: N.UIRModule):
    """For a call of a method or constructor of the program: the parameters it fills, or None."""
    structs = {s.name: s for s in mod.structs}

    def of(node) -> list | None:
        if isinstance(node, N.MethodCall) and node.receiver.ty.name in structs:
            chain, wanted = _bases(mod, structs[node.receiver.ty.name]), node.method
        elif isinstance(node, N.StaticCall) and node.owner in structs:
            chain, wanted = [structs[node.owner]], node.method
        elif isinstance(node, N.NewStruct) and node.struct_name in structs:
            chain, wanted = [structs[node.struct_name]], None
        else:
            return None
        for s in chain:
            found = [m for m in (*s.methods, *s.static_methods) if (m.is_ctor if wanted is None else m.name == wanted)]
            if found:
                params = [p for p in found[0].params if p.name not in ("self", "this")]
                return params if len(found) == 1 and len(params) == len(node.args) else None
        return None

    return of


def _locals(func: N.UIRFunc | None, body: list) -> set[str]:
    names = {p.name for p in func.params} if func else set()
    for node in walk(body):
        if isinstance(node, N.Decl):
            names.add(node.name)
        elif isinstance(node, (N.ForRange, N.ForEach)):
            names |= {node.var, getattr(node, "index_var", None) or node.var}
        elif isinstance(node, N.TryCatch) and node.catch_var:
            names |= {node.catch_var, node.kind_var or node.catch_var}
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

            def change(node, member=member, local=local, shared=shared, this=this, method=method):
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
        if isinstance(node, N.Intrinsic) and node.name.startswith("wrap_") and node.args and node.args[0].ty.kind in ("u8", "u16", "i32", "u32", "i64"):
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

    def letter(ty) -> bool:
        return ty.kind == "i64" and ty.bits == N.T_LETTER.bits

    def is_char(e) -> bool:
        if getattr(e, "is_char", False):
            return True
        if isinstance(e, (N.Var, N.FieldAccess, N.Call, N.MethodCall)):
            name = next(getattr(e, f) for f in ("name", "field_name", "callee", "method") if hasattr(e, f))
            if mod.source_lang == "rust" and (letter(e.ty) or e.ty.kind != "i64"):   # its type says it
                return letter(e.ty)
            if name in mod.char_names and e.ty.kind in SCALARS:
                if not mod.char_names[name]:
                    raise ValueError(f"source uses constructs this engine does not model: {name} is declared both as a character and as another type")
                return True
        if isinstance(e, N.Ternary):
            return is_char(e.then_expr) and is_char(e.else_expr)
        if letter(e.ty) and not isinstance(e, (N.Binary, N.Unary, N.Cast)):
            return True
        return isinstance(e, N.Intrinsic) and (
            e.name in ("char_to_lower", "char_to_upper", "c_str_byte") or (e.name == "ord" and mod.source_lang != "python")) and e.ty.kind in SCALARS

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
            elif isinstance(node, N.Intrinsic) and (node.name == "str_concat" or (node.name == "list_push" and node.args[0].ty.kind == "str")):
                node.args = [spell(a) for a in node.args]


# The order in which a language's usual map gives its keys.
_KEY_ORDER = {"python": "insertion", "javascript": "insertion", "typescript": "insertion", "cpp": "sorted", "rust": "sorted"}
_TARGET_KEY_ORDER = {**_KEY_ORDER, "java": "insertion", "csharp": "insertion"}   # the emitters use LinkedHashMap, and a Dictionary nothing is removed from


def _of_a_key(n: N.UIRExpr) -> bool:
    """The text of a record that is a key: see rust_keys."""
    return isinstance(n, N.Call) and n.callee.startswith("_um_key_")


def _any_order(loop: N.ForEach, body: list, outer: list) -> bool:
    """Whether a loop only adds up whole numbers, so that it does not matter which entry comes first."""
    def adds(stmts) -> bool:
        return all(isinstance(s, (N.Assign, N.Decl)) or (isinstance(s, N.If) and adds(s.then_body) and adds(s.else_body))
                   or (isinstance(s, N.AugAssign) and s.op in ("+", "-", "|", "&", "^") and isinstance(s.target, N.Var) and s.value.ty.is_int) for s in stmts)
    if not adds(body) or any(isinstance(n, (N.Call, N.MethodCall, N.StaticCall)) and not _of_a_key(n) for n in walk(body)):
        return False
    sums = {n.target.name for n in walk(body) if isinstance(n, N.AugAssign)}
    own = {n.name if isinstance(n, N.Decl) else getattr(n.target, "name", None) for n in walk(body) if isinstance(n, (N.Assign, N.Decl))} | {loop.var}
    targets = {id(n.target) for n in walk(body) if isinstance(n, N.AugAssign)}
    inside = {id(n) for n in walk(body)}
    return (None not in own and not own & sums and not any(isinstance(n, N.Var) and n.name in sums and id(n) not in targets for n in walk(body))
            and not any(isinstance(n, N.Var) and n.name in own and id(n) not in inside for n in walk(outer)))


def _sorted_at_once(body: list) -> list:
    """Loops over a map that only fill a list which is sorted before anything reads it: any order gives the same list."""
    found = []
    for stmts in [body, *(v for n in walk(body) for v in vars(n).values() if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt))]:
        for i, loop in enumerate(stmts):
            if not isinstance(loop, N.ForEach) or loop.index_var is not None:
                continue
            pushes = [n for n in walk(loop.body) if isinstance(n, N.Intrinsic) and n.name == "list_push"]
            into = {getattr(p.args[0], "name", None) for p in pushes}
            inside = [n for n in walk(loop.body) if isinstance(n, N.UIRStmt)]
            if (len(into) != 1 or None in into or any(isinstance(n, (N.Call, N.MethodCall, N.StaticCall)) and not _of_a_key(n) for n in walk(loop.body))
                    or not all(isinstance(s, (N.Decl, N.If)) or (isinstance(s, N.ExprStmt) and s.expr in pushes) for s in inside)
                    or sum(isinstance(n, N.Var) and n.name in into for n in walk(loop.body)) != len(pushes)):
                continue
            name = into.pop()
            for st in stmts[i + 1:]:
                if isinstance(st, N.Decl) and isinstance(st.init, N.Var) and st.init.name == name:
                    name = st.name
                    continue
                if (isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Intrinsic) and st.expr.name == "list_sort" and getattr(st.expr.args[0], "name", None) == name
                        and st.expr.args[0].ty.params and (st.expr.args[0].ty.params[0].is_int or st.expr.args[0].ty.params[0] == N.T_STR)):
                    found.append(loop)
                elif isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Call) and st.expr.callee.startswith("_um_sort_") and getattr(st.expr.args[0], "name", None) == name:
                    found.append(loop)
                elif (parts := getattr(st, "decided_by", None)) and (by := next((s for s in stmts[i + 1:] if isinstance(s, N.ForEach)), None)) and getattr(by.iterable, "name", None) == name:
                    made = pushes[0].args[1] if len(pushes) == 1 else None
                    keyed = isinstance(made, N.NewStruct) and any(isinstance(a, N.Var) and a.name == loop.var and k in parts for k, a in enumerate(made.args))
                    if "all" in parts or keyed or (isinstance(made, N.NewStruct) and made.args and parts >= set(range(len(made.args)))):
                        found.append(loop)
                break
    return found


def settle_containers(mod: N.UIRModule, target: str) -> None:
    """Loops over a map's keys, ``pop`` and indexes from the end, once the types are known."""
    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    nodes = [node for part in parts for node in walk(part)]
    listed = [n for n in nodes if (isinstance(n, N.ForEach) and n.iterable.ty.kind == "dict") or (isinstance(n, N.Intrinsic) and n.name in ("dict_keys", "dict_values", "dict_items"))]
    free = {id(part) for body in [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in [*s.methods, *s.static_methods])]
            for loop in walk(body) if isinstance(loop, N.ForEach) and loop.index_var is None and _any_order(loop, loop.body, body) for part in (loop, loop.iterable)}
    free |= {id(a) for n in nodes if isinstance(n, N.Call) and n.callee.startswith(("_um_sorted_", "_um_list_sum_")) for a in n.args}   # any order gives the same
    if mod.source_lang == "rust":
        for body in [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in [*s.methods, *s.static_methods])]:
            free |= {id(part) for loop in _sorted_at_once(body) for part in (loop, loop.iterable)}
        free |= {id(a) for n in nodes if id(n) in free and isinstance(n, N.Call) and n.callee.startswith("_um_unkeys_") for a in n.args}
    if any(id(node) not in free for node in listed):
        order = mod.key_order or _KEY_ORDER.get(mod.source_lang)
        removes = target == "csharp" and any((isinstance(n, N.Intrinsic) and n.name == "dict_del") or (isinstance(n, N.MethodCall) and n.method in ("pop", "remove") and n.receiver.ty.kind == "dict") for n in nodes)
        if target != mod.source_lang and (order != _TARGET_KEY_ORDER.get(target) or removes):
            raise ValueError(f"source uses constructs this engine does not model: the order of a map's keys, which {target} does not keep as {mod.source_lang} does")
    for node in listed:
        if isinstance(node, N.ForEach):
            node.iterable = N.Intrinsic("dict_keys", [node.iterable], N.t_list(node.var_ty))

    def change(e):
        if isinstance(e, N.MethodCall) and e.method == "pop" and e.receiver.ty.kind == "list" and not e.args and mod.source_lang == "python":
            return N.Intrinsic("list_pop", [e.receiver], e.receiver.ty.params[0] if e.receiver.ty.params else N.T_ANY)
        if (isinstance(e, N.Index) and mod.source_lang == "python" and target in ("c", "java", "csharp", "rust") and isinstance(e.receiver, N.Var)
                and e.receiver.ty.kind == "list"):
            at = e.index
            back = -at.value if isinstance(at, N.Lit) else at.operand.value if isinstance(at, N.Unary) and at.op == "-" and isinstance(at.operand, N.Lit) else 0
            if isinstance(back, int) and back > 0:
                e.index = N.Binary("-", N.Intrinsic("list_len", [e.receiver], N.T_I64), N.Lit(N.T_I64, back), N.T_I64)
        return e

    for part in parts:
        _rewrite(part, change)
    # A Python name is declared once for its function, before anything says what it holds.
    for body in [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in [*s.methods, *s.static_methods])]:
        held: dict[str, list] = {}
        for node in walk(body):
            if isinstance(node, N.Assign) and isinstance(node.target, N.Var):
                held.setdefault(node.target.name, []).append(node.value.ty)
        for node in walk(body):
            if isinstance(node, N.Decl) and node.ty == N.T_ANY and node.init is None and (seen := held.get(node.name)) and all(t == seen[0] for t in seen):
                node.ty = seen[0]


def reading_methods(mod: N.UIRModule) -> set[str]:
    """The methods of the program that change nothing and give out nothing that could be changed."""
    methods: dict[str, list] = {}
    for s in mod.structs:
        for m in s.methods:
            methods.setdefault(m.name, []).append(m)

    def quiet(m, calm: set[str]) -> bool:
        if m.is_ctor or m.return_ty.kind in {*_SHARED, "bytes", "any", "tuple"}:
            return False
        for n in walk(m.body):
            if isinstance(n, (N.Assign, N.AugAssign)) and not (isinstance(n.target, N.Var) and n.target.ty.kind not in _SHARED):
                return False
            if (isinstance(n, N.Decl) and n.ty.kind in {*_SHARED, "bytes", "any"}) or (isinstance(n, N.ForEach) and n.var_ty.kind in _SHARED):
                return False
            if isinstance(n, N.Intrinsic) and (n.name.startswith(("list_", "dict_", "bytes_", "post_", "pre_")) and not n.name.endswith(("_len", "_has", "_get", "_contains", "_find"))):
                return False
            if isinstance(n, N.MethodCall) and (n.method not in calm or n.receiver.ty.kind != "struct"):
                return False
            if isinstance(n, (N.Call, N.StaticCall, N.NewStruct)) and any(a.ty.kind in {*_SHARED, "bytes", "any"} for a in n.args):
                return False
        return True

    calm = set(methods)
    while calm != (calm := {name for name in calm if all(quiet(m, calm) for m in methods[name])}):
        pass
    return calm


def _only_reads(func: N.UIRFunc, name: str, calm: set[str] = frozenset()) -> bool:
    """Whether a function neither changes, keeps nor hands on what it got under this name."""
    reads = {id(n.receiver) for n in walk(func.body) if isinstance(n, N.MethodCall) and n.receiver.ty.kind == "struct" and n.method in calm}
    written = {id(n.target) for n in walk(func.body) if isinstance(n, (N.Assign, N.AugAssign))}
    for node in walk(func.body):
        if isinstance(node, (N.Index, N.FieldAccess)) and id(node) not in written and node.ty.kind not in _SHARED:
            reads.add(id(node.receiver))
        elif isinstance(node, N.ForEach) and node.var_ty.kind not in _SHARED:
            reads.add(id(node.iterable))
        elif isinstance(node, N.Intrinsic) and node.name == "list_len":
            reads.add(id(node.args[0]))
    more = True
    while more:   # m[i][j] only reads m, since m[i] is only read
        inner = {id(n.receiver) for n in walk(func.body) if isinstance(n, (N.Index, N.FieldAccess)) and id(n) in reads}
        more = not inner <= reads
        reads |= inner
    return all(id(n) in reads for n in walk(func.body) if isinstance(n, N.Var) and n.name == name)


_SHARED = frozenset({"struct", "list", "dict"})


def _copying(mod: N.UIRModule):
    """For Rust: whether using a place copies it. It does for arrays and records that say so, and moves or borrows anything else."""
    if mod.source_lang != "rust":
        return None
    written = {n.target.receiver.ty.name for n in walk([mod.structs, mod.functions, mod.main_body]) if isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, (N.FieldAccess))}
    handed = {n.ty.name for n in walk([mod.structs, mod.functions, mod.main_body]) if getattr(n, "borrowed", "") == "mut"}
    records = {s.name for s in mod.structs if getattr(s, "copies", False) and (s.name in written | handed or any(f.ty.kind in _SHARED for f in s.fields))}
    bodies = [*((f, f.body) for f in mod.functions), *((m, m.body) for s in mod.structs for m in (*s.methods, *s.static_methods)), (None, mod.main_body)]
    giving = {f.name for f, _ in bodies if f and f.return_ty.bits and f.return_ty.kind in ("list", "bytes")}
    fields = {(s.name, f.name) for s in mod.structs for f in s.fields if f.ty.kind in ("list", "bytes") and f.ty.bits}
    fixed: set[int] = set()   # the places, by identity, since two functions may use one name

    def array(e, names) -> bool:
        if isinstance(e, N.Var):
            return e.name in names
        if isinstance(e, N.FieldAccess):
            return (e.receiver.ty.name, e.field_name) in fields
        if isinstance(e, N.Index):
            return e.ty.kind in ("list", "bytes") and (e.ty.bits > 0 or array(e.receiver, names))
        return bool(getattr(e, "fixed", False)) or (isinstance(e, N.Call) and e.callee in giving) or (isinstance(e, (N.MethodCall, N.StaticCall)) and e.method in giving)

    for func, body in bodies:
        names = {p.name for p in func.params if p.ty.kind in ("list", "bytes") and p.ty.bits} if func else set()
        for n in walk(body):
            if isinstance(n, N.Decl) and n.init is not None and n.ty.kind in ("list", "bytes") and not getattr(n.init, "borrowed", "") and (n.ty.bits or getattr(n, "fixed", False) or array(n.init, names)):
                names.add(n.name)
        fixed |= {id(n) for n in walk(body) if isinstance(n, (N.Var, N.FieldAccess, N.Index)) and n.ty.kind in ("list", "bytes") and array(n, names)}
    return lambda e: not getattr(e, "borrowed", "") and (e.ty.name in records if e.ty.kind == "struct" else id(e) in fixed)


def reject_copies(mod: N.UIRModule, target: str) -> None:
    """C and C++ copy a struct or vector on assignment, and C# a struct; a target that would share it instead gets no such program."""
    values = {s.name for s in mod.structs if s.is_value}   # C# has both kinds
    if (mod.source_lang not in ("c", "cpp", "rust") and not values) or target not in ("python", "java", "csharp", "javascript", "typescript", "c"):
        return
    from universal_migrator.uir.copies import Copier

    copier = Copier(mod, target)
    shared, copy, copying = copier.shared, copier.of, _copying(mod)
    methods = [m for s in mod.structs for m in [*s.methods, *s.static_methods]]
    calm = reading_methods(mod)
    called: dict[str, list[N.UIRFunc]] = {}
    for func in [*mod.functions, *methods]:
        called.setdefault(func.name, []).append(func)

    def copied(e) -> bool:
        if isinstance(e, N.Ternary):
            return any(copied(part) for part in vars(e).values() if isinstance(part, N.UIRExpr))
        return isinstance(e, (N.Var, N.FieldAccess, N.Index)) and (shared(e.ty) and (mod.source_lang != "csharp" or e.ty.name in values) if mod.source_lang != "rust" else copying(e) and (shared(e.ty) or e.ty.kind == "bytes"))

    def passed(name: str, args: list) -> bool:
        if name.startswith("um_copy_"):   # it makes the copy
            return False
        for i, arg in enumerate(args):
            if copied(arg) and any(i < len(f.params) and not f.params[i].is_ref and not _only_reads(f, f.params[i].name, calm) for f in called.get(name, ())):
                if (made := copy(arg)) is None:
                    return True
                args[i] = made
        return False

    def settled(holder, key) -> bool:
        """Whether the copy that stands there could not be written out."""
        value = holder[key] if isinstance(holder, list) else getattr(holder, key)
        if not copied(value):
            return False
        if (made := copy(value) if not isinstance(value, N.Ternary) else None) is None:
            return True
        if isinstance(holder, list):
            holder[key] = made
        else:
            setattr(holder, key, made)
        return False

    def all_settled(items: list, start: int = 0) -> bool:
        return any([settled(items, i) for i in range(start, len(items))])

    for func in [*(f for f in mod.functions if not f.name.startswith("um_copy_")), *methods, N.UIRFunc("", [], N.T_VOID, mod.main_body)]:
        own = {n.name for n in walk(func.body) if isinstance(n, N.Decl)} | {p.name for p in func.params if not p.is_ref}   # gone once it is returned
        for node in walk(func.body):
            if ((isinstance(node, N.Decl) and not getattr(node, "points", False) and settled(node, "init")) or (isinstance(node, N.Assign) and not getattr(node.value, "address", False) and settled(node, "value"))
                    or (isinstance(node, N.Return) and not (isinstance(node.value, N.Var) and node.value.name in own) and settled(node, "value"))
                    or (isinstance(node, N.Call) and passed(node.callee, node.args)) or (isinstance(node, (N.MethodCall, N.StaticCall)) and passed(node.method, node.args))
                    or (isinstance(node, N.Intrinsic) and node.name in ("list_push", "list_insert", "dict_set") and all_settled(node.args, 1))
                    or (isinstance(node, (N.ListLit, N.TupleLit)) and all_settled(node.items)) or (isinstance(node, N.NewStruct) and all_settled(node.args))):
                raise ValueError(f"source uses constructs this engine does not model: a copy of a struct or list, which {target} would share")
            if isinstance(node, N.ForEach) and shared(node.var_ty) and mod.source_lang != "rust" and mod.source_lang != "csharp" and not _only_reads(N.UIRFunc("", [], N.T_VOID, node.body), node.var, calm):
                raise ValueError(f"source uses constructs this engine does not model: a loop over structs that changes or keeps one, for {target}")


def drop_read_references(mod: N.UIRModule) -> None:
    """``const std::string& text`` is a value for a function that never writes it, as long as nothing else can write it meanwhile."""
    if mod.source_lang != "cpp":
        return
    functions = [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]
    named: dict[str, list[N.UIRFunc]] = {}
    for f in functions:
        named.setdefault(f.name, []).append(f)
    plain = SCALARS | {"str"}
    outside = {d.name: d.ty for d in (*mod.constants, *(n for n in mod.main_body if isinstance(n, N.Decl)))}
    written = {(id(f), n.target.name) for f in functions for n in walk(f.body) if isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var)}
    written |= {(id(f), n.args[0].name) for f in functions for n in walk(f.body)
                if isinstance(n, N.Intrinsic) and n.name.startswith(("pre_", "post_")) and n.args and isinstance(n.args[0], N.Var)}
    elsewhere = {outside[name] for f in functions for i, name in written if i == id(f) and name in outside}
    fields = {n.target.ty for f in functions for n in walk(f.body) if isinstance(n, (N.Assign, N.AugAssign)) and not isinstance(n.target, N.Var)}
    more = True
    while more:
        more = False
        for f in functions:
            for p in f.params:
                if not p.is_ref or p.ty.kind not in plain or (id(f), p.name) in written or p.ty in elsewhere or p.ty in fields:
                    continue
                if any(o is not p and o.is_ref and (o.ty == p.ty) and (id(f), o.name) in written for o in f.params):
                    continue
                handed = any(isinstance(a, N.Var) and a.name == p.name and i < len(g.params) and g.params[i].is_ref
                             for n in walk(f.body) if isinstance(n, (N.Call, N.MethodCall, N.StaticCall))
                             for g in named.get(n.callee if isinstance(n, N.Call) else n.method, ()) for i, a in enumerate(n.args))
                if not handed:
                    p.is_ref, more = False, True


def drop_idle_references(mod: N.UIRModule, target: str) -> None:
    """A list that a function takes by reference and only reads is passed as it is, where a target has no references."""
    if target not in ("c", "javascript", "typescript"):
        return
    for func in mod.functions:
        for param in func.params:
            if not param.is_ref or param.ty.kind != "list":
                continue
            replaced = any(isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var) and n.target.name == param.name for n in walk(func.body))
            if _only_reads(func, param.name) or (target != "c" and not replaced):   # JavaScript shares every list with its caller
                param.is_ref = False


_WIDTHS = {"i8": (-1 << 7, (1 << 7) - 1), "i16": (-1 << 15, (1 << 15) - 1), "i32": (-1 << 31, (1 << 31) - 1), "i64": (-1 << 63, (1 << 63) - 1),
           "u8": (0, (1 << 8) - 1), "u16": (0, (1 << 16) - 1), "u32": (0, (1 << 32) - 1), "u64": (0, (1 << 64) - 1)}


def _fit(e, ty: N.UIRType):
    if e is None or not e.ty.is_int or ty.kind not in _WIDTHS or e.ty == ty:
        return e
    if isinstance(e, N.Lit) and type(e.value) is int and _WIDTHS[ty.kind][0] <= e.value <= _WIDTHS[ty.kind][1]:
        return N.Lit(ty, e.value)
    return N.Cast(e, ty)


def _fit_list(e, ty: N.UIRType) -> None:
    """A list that is written out has the type of the place it goes to, also when it is empty or holds lists."""
    if ty.kind != "list" or not ty.params:
        return
    inner = ty.params[0]
    if isinstance(e, N.Intrinsic) and e.name == "list_fill" and len(e.args) == 2:
        if inner.kind == "list":
            if e.args[1].ty.kind != "list":
                return
            _fit_list(e.args[1], inner)
        elif inner.is_int:
            if not e.args[1].ty.is_int:
                return
            e.args[1] = _fit(e.args[1], inner)
        else:
            return
        e.ty = ty
        return
    if not isinstance(e, N.ListLit):
        return
    if inner.kind == "list":
        if any(i.ty.kind != "list" for i in e.items):
            return
        for item in e.items:
            _fit_list(item, inner)
    elif inner.is_int:
        if any(not i.ty.is_int for i in e.items):
            return
        e.items = [_fit(i, inner) for i in e.items]
    elif e.items:
        return
    e.elem_ty, e.ty = inner, ty


def settle_lists(mod: N.UIRModule) -> None:
    params = {f.name: [p.ty for p in f.params] for f in mod.functions}
    methods: dict[str, list] = {}
    struct_fields = {s.name: {f.name: f.ty for f in s.fields} for s in mod.structs}
    for s in mod.structs:
        for m in [*s.methods, *s.static_methods]:
            methods.setdefault(s.name if m.is_ctor else m.name, []).append([p.ty for p in m.params if p.name not in ("self", "this")])
        if s.fields and s.name not in methods:
            methods[s.name] = [[f.ty for f in s.fields]]
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        for node in walk(part):
            if isinstance(node, N.UIRFunc):
                for back in walk(node.body):
                    if isinstance(back, N.Return):
                        _fit_list(back.value, node.return_ty)
            elif isinstance(node, N.Decl):
                _fit_list(node.init, node.ty)
            elif isinstance(node, N.Assign):
                _fit_list(node.value, node.target.ty)
            elif isinstance(node, N.Intrinsic) and node.name in ("list_push", "list_set") and len(node.args) > 1 and node.args[0].ty.kind == "list" and node.args[0].ty.params:
                _fit_list(node.args[-1], node.args[0].ty.params[0])
            elif isinstance(node, (N.Call, N.MethodCall, N.StaticCall, N.NewStruct)):
                name = node.callee if isinstance(node, N.Call) else node.struct_name if isinstance(node, N.NewStruct) else node.method
                known = [params[name]] if isinstance(node, N.Call) and name in params else methods.get(name, [])
                known = [k for k in known if len(k) == len(node.args)]
                if known and all(k == known[0] for k in known):
                    for value, ty in zip(node.args, known[0]):
                        _fit_list(value, ty)
                if isinstance(node, N.NewStruct) and node.named_args and node.struct_name in struct_fields:
                    fmap = struct_fields[node.struct_name]
                    for fname, value in node.named_args.items():
                        if fname in fmap:
                            _fit_list(value, fmap[fname])


def settle_widths(mod: N.UIRModule, target: str) -> None:
    """Whole numbers get the width of the parameter, list or loop they go to, where the target does not convert by itself."""
    count = 0
    for loop in [node for part in (mod.structs, mod.functions, mod.main_body) for node in walk(part)]:
        if isinstance(loop, N.ForRange) and loop.var == "_" and target != "python":   # not a name in Java or Rust
            count += 1
            loop.var = f"_um_unused{count}"
        if isinstance(loop, N.Decl) and loop.init is None and mod.source_lang == "cpp" and target in ("javascript", "typescript") and loop.ty.kind == "list" and loop.ty.params:
            loop.init = N.ListLit(loop.ty.params[0], [])   # a C++ declaration makes the list
        if isinstance(loop, N.Decl) and loop.init is None and mod.source_lang == "cpp" and target in ("javascript", "typescript") and loop.ty.kind == "dict" and len(loop.ty.params) == 2:
            loop.init = N.DictLit(*loop.ty.params, [])
        if isinstance(loop, N.Decl) and loop.init is None and mod.source_lang in ("c", "cpp") and target in ("python", "javascript", "typescript") and loop.ty.kind == "struct":
            loop.init = N.NewStruct(loop.ty.name, [])   # a struct exists as soon as it is declared
    if target not in ("java", "csharp", "rust"):
        return

    fit = _fit

    params = {f.name: [p.ty for p in f.params] for f in mod.functions}
    params.update({s.name: [p.ty for p in m.params] for s in mod.structs for m in s.methods if m.is_ctor and sum(x.is_ctor for x in s.methods) == 1})
    params.update({s.name: [f.ty for f in s.fields] for s in mod.structs if mod.source_lang == "rust" and s.name not in params})
    filled = method_params(mod)
    for node in [node for part in (mod.constants, mod.structs, mod.functions, mod.main_body) for node in walk(part)]:
        if isinstance(node, (N.MethodCall, N.StaticCall)):
            node.args = [fit(a, p.ty) for a, p in zip(node.args, given)] if (given := filled(node)) else node.args
        elif isinstance(node, (N.Call, N.NewStruct)):
            wanted = params.get(node.callee if isinstance(node, N.Call) else node.struct_name, ())
            if len(node.args) == len(wanted):
                node.args = [fit(a, ty) for a, ty in zip(node.args, wanted)]
        elif isinstance(node, N.Intrinsic) and node.name in ("list_push", "list_contains", "list_find", "list_set", "list_fill") and len(node.args) > 1:
            of = node.ty if node.name == "list_fill" else node.args[0].ty
            if of.kind == "list" and of.params and of.params[0].is_int:
                node.args[-1] = fit(node.args[-1], of.params[0])
        elif isinstance(node, N.Assign):
            node.value = fit(node.value, node.target.ty)
        elif isinstance(node, N.Decl) and node.ty.is_int:
            node.init = fit(node.init, node.ty)
        elif isinstance(node, N.ForRange):
            node.start, node.stop = fit(node.start, node.var_ty), fit(node.stop, node.var_ty)
        elif isinstance(node, N.Decl) and isinstance(node.init, N.ListLit) and node.ty.kind == "list" and node.ty.params and node.ty.params[0].is_int:
            node.init.elem_ty, node.init.ty = node.ty.params[0], node.ty
            node.init.items = [fit(item, node.ty.params[0]) for item in node.init.items]


# How each language writes the truth values; the emitters all write "true" and "false" unless told otherwise.
_TRUTH = {"python": ("True", "False"), "csharp": ("True", "False"), "c": ("1", "0"), "cpp": ("1", "0")}


# Operations no target has as such, written once here and then compiled like the program's own functions.
_POWER = """
def _um_int_pow(base: int, exponent: int) -> int:
    if exponent < 0:
        raise ValueError("a negative power of an integer is not an integer")
    result: int = 1
    while exponent > 0:
        if exponent % 2 == 1:
            result = result * base
        exponent = exponent // 2
        if exponent > 0:
            base = base * base
    return result
"""
_LIST_REPEAT = """
def _um_list_repeat_{0}(items: list[{0}], times: int) -> list[{0}]:
    out: list[{0}] = []
    for i in range(times):
        for item in items:
            out.append(item)
    return out
"""
_LIST_JOIN = """
def _um_list_join_{0}(items: list[{0}], more: list[{0}]) -> list[{0}]:
    out: list[{0}] = []
    for item in items:
        out.append(item)
    for item in more:
        out.append(item)
    return out
"""
_TEXT_COUNT = """
def _um_text_count(text: str, part: str) -> int:
    size: int = len(part)
    if size == 0:
        return len(text) + 1
    found: int = 0
    at: int = 0
    while at + size <= len(text):
        if text[at:at + size] == part:
            found = found + 1
            at = at + size
        else:
            at = at + 1
    return found
"""
_TEXT_LEAST = """
def _um_text_{0}(a: str, b: str) -> str:
    return b if b {1} a else a
"""
_TEXT_EVERY = """
def _um_text_every(text: str, step: int) -> str:
    out: str = ""
    at: int = 0 if step > 0 else len(text) - 1
    while at >= 0 and at < len(text):
        out = out + text[at]
        at = at + step
    return out
"""
_LIST_EVERY = """
def _um_list_every_{0}(items: list[{0}], step: int) -> list[{0}]:
    out: list[{0}] = []
    at: int = 0 if step > 0 else len(items) - 1
    while at >= 0 and at < len(items):
        out.append(items[at])
        at = at + step
    return out
"""
_PYTHON_NAME = {"i64": "int", "f64": "float", "str": "str", "bool": "bool"}


def reject_references(mod: N.UIRModule, target: str) -> None:
    """``int& r = x;`` is another name for x. UIR has only the value, which is the same as long as neither is changed."""
    if mod.source_lang != "cpp":
        return

    calm = reading_methods(mod)

    def root(e) -> str | None:
        while isinstance(e, (N.Index, N.FieldAccess)):
            e = e.receiver
        return e.name if isinstance(e, N.Var) else None

    for body in [f.body for f in mod.functions] + [m.body for s in mod.structs for m in [*s.methods, *s.static_methods]] + [mod.main_body]:
        named = [n for n in walk(body) if getattr(n, "is_reference", False)]
        if not named:
            continue
        changed = set()
        for n in walk(body):
            if isinstance(n, (N.Assign, N.AugAssign)):
                changed.add(root(n.target))
            elif isinstance(n, N.MethodCall) and not (n.receiver.ty.kind == "struct" and n.method in calm):
                changed.add(root(n.receiver))
            elif isinstance(n, N.Intrinsic) and n.args and n.name in ("list_push", "list_pop", "list_clear", "list_sort", "list_reverse", "list_extend", "list_set", "dict_set", "dict_del", "post_inc", "post_dec", "pre_inc", "pre_dec"):
                changed.add(root(n.args[0]))
        changed.discard(None)
        for n in named:
            if (isinstance(n, N.Decl) and (n.name in changed or root(n.init) in changed)) or (isinstance(n, N.ForEach) and n.var in changed and (
                    n.var_ty.kind not in _SHARED or target in ("c", "cpp", "rust"))):
                raise ValueError(f"source uses constructs this engine does not model: {n.name if isinstance(n, N.Decl) else n.var} is another name for something that changes")


def _fill_records(mod: N.UIRModule, struct: N.UIRStruct) -> None:
    """A record that is made with all its values somewhere is made with all of them everywhere."""
    bare = any(isinstance(n, N.NewStruct) and n.struct_name == struct.name and not n.args and not n.named_args for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants]))
    for f in struct.fields:
        if bare and f.default is None:   # C and C++ leave a number that nothing has set to chance, so any will do
            if not (f.ty.is_numeric or f.ty == N.T_BOOL):
                raise ValueError(f"source uses constructs this engine does not model: {struct.name} has fields with and without first values")
            f.default = N.Lit(f.ty, False if f.ty == N.T_BOOL else 0.0 if f.ty == N.T_F64 else 0)
    for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants]):
        if isinstance(n, N.NewStruct) and n.struct_name == struct.name and not n.args and not n.named_args:
            n.args = [deepcopy(f.default) for f in struct.fields]
    for f in struct.fields:
        f.default = None


def settle_fields(mod: N.UIRModule, target: str) -> None:
    """A field's first value is set by the constructor for targets whose fields have none, and ``Box b;`` in C++ makes a Box."""
    for struct in mod.structs:
        if mod.source_lang in ("java", "csharp"):   # a number starts at zero there, also when nothing says so
            for f in struct.fields:
                if f.default is None and (f.ty.is_numeric or f.ty == N.T_BOOL):
                    f.default = N.Lit(f.ty, False if f.ty == N.T_BOOL else 0.0 if f.ty == N.T_F64 else 0)
        if mod.source_lang == "cpp" and target != "cpp":   # these exist, and are empty, as soon as the object does
            for f in struct.fields:
                if f.default is None and f.ty.kind == "list" and f.ty.params:
                    f.default = N.ListLit(f.ty.params[0], [])
                elif f.default is None and f.ty.kind == "dict" and len(f.ty.params) == 2:
                    f.default = N.DictLit(*f.ty.params, [])
                elif f.default is None and f.ty == N.T_STR:
                    f.default = N.Lit(N.T_STR, "")
        starts = [f for f in struct.fields if f.default is not None]
        made = next((m for m in struct.methods if m.is_ctor), None)
        if (target not in ("c", "rust") and (target != "python" or made is None)) or not starts:
            continue
        if made is None:
            if any(isinstance(n, N.NewStruct) and n.struct_name == struct.name and n.args and len(n.args) != len(struct.fields) for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants])):
                raise ValueError(f"source uses constructs this engine does not model: {struct.name} has fields with first values and is made from a list of values")
            if any(isinstance(n, N.NewStruct) and n.struct_name == struct.name and n.args for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants])):
                _fill_records(mod, struct)
                continue
            made = N.UIRFunc(struct.name, [], N.T_VOID, [], is_ctor=True)
            struct.methods.insert(0, made)
        this = N.Var("this", N.t_struct(struct.name))
        made.body[:0] = [N.Assign(N.FieldAccess(this, f.name, f.ty), f.default) for f in starts]
        for f in starts:
            f.default = None
    if mod.source_lang == "cpp" and target != "cpp":
        takes = {s.name: next((len(m.params) for m in s.methods if m.is_ctor), 0) for s in mod.structs}
        for node in walk([mod.structs, mod.functions, mod.main_body]):
            if isinstance(node, N.Decl) and node.init is None and takes.get(node.ty.name) == 0 and node.ty.kind == "struct":
                node.init = N.NewStruct(node.ty.name, [])


_INDEX = """
def _um_index(at: int) -> int:
    if at < 0:
        raise IndexError("index below zero")
    return at
"""


def settle_indexes(mod: N.UIRModule, target: str) -> None:
    """Python counts an index below zero from the end. In the other languages it is an error, and stays one."""
    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    if mod.source_lang == "python" and target not in ("python", *_ECMA):
        for node in walk(parts):   # xs[-1] counts from the end; the emitters stop at a variable that is below zero
            at = node.index if isinstance(node, N.Index) else None
            if (isinstance(at, N.Unary) and at.op == "-" and isinstance(at.operand, N.Lit) and node.receiver.ty.kind in ("list", "str") and isinstance(node.receiver, N.Var)):
                node.index = N.Binary("-", N.Intrinsic("str_len" if node.receiver.ty == N.T_STR else "list_len", [node.receiver], N.T_I64), at.operand, N.T_I64)
    if target != "python" or mod.source_lang == "python":
        return
    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    counted: dict[str, bool] = {}   # loop variables that start at zero or above and that nothing else sets
    for node in walk(parts):
        if isinstance(node, N.ForRange):
            fine = isinstance(node.start, N.Lit) and node.start.value >= 0 and (node.step is None or (isinstance(node.step, N.Lit) and node.step.value > 0))
            counted[node.var] = counted.get(node.var, True) and fine
        elif isinstance(node, (N.Decl, N.UIRParam)):
            counted[node.name] = False
        elif isinstance(node, (N.Assign, N.AugAssign)) and isinstance(node.target, N.Var):
            counted[node.target.name] = False
    used = False

    def checked(at, of):
        nonlocal used
        while isinstance(at, N.Cast) and at.ty.is_int:
            at = at.expr
        last = isinstance(at, N.Binary) and at.op == "-" and isinstance(at.right, N.Lit) and at.right.value == 1 and at.left == N.Intrinsic("list_len", [of], N.T_I64)
        if last or (isinstance(at, N.Lit) and at.value >= 0) or (isinstance(at, N.Var) and counted.get(at.name)) or at.ty.is_unsigned:
            return at
        used = True
        return N.Call("_um_index", [at], N.T_I64)

    for node in walk(parts):
        if isinstance(node, N.Index) and node.receiver.ty.kind in ("list", "str", "bytes"):
            node.index = checked(node.index, node.receiver)
        elif isinstance(node, N.Intrinsic) and node.name in ("list_get", "list_set", "str_char_at", "str_byte_at", "bytes_get", "bytes_set") and len(node.args) > 1:
            node.args[1] = checked(node.args[1], node.args[0])
    if used:
        from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
        from universal_migrator.uir.typecheck import infer_types

        mod.functions[:0] = infer_types(parse_python_to_uir(_INDEX)).functions


_ECMA = ("javascript", "typescript")
# What a position in a text counts: whole characters, UTF-16 units or bytes.
_UNITS = {"python": "characters", "rust": "characters", "cpp": "characters", "java": "utf16", "csharp": "utf16", "javascript": "utf16", "typescript": "utf16", "c": "bytes"}
_POSITIONS = frozenset({"str_char_at", "str_slice", "str_find", "str_rfind", "str_reverse", "str_to_chars", "ord"})
_READS_BYTES = ("c", "cpp", "rust")   # these targets read the bytes of a text as C does


def check_text(mod: N.UIRModule, target: str) -> None:
    """Refuse positions in text that has other than ASCII characters, where the two languages count differently."""
    if target in ("c", "cpp") and mod.source_lang != target and any(isinstance(n, N.Lit) and isinstance(n.value, str) and "\0" in n.value for n in walk((mod.constants, mod.structs, mod.functions, mod.main_body))):
        raise ValueError(f"source uses constructs this engine does not model: a zero character in text, which ends it in {target}")
    source = "bytes" if mod.source_lang == "cpp" else _UNITS.get(mod.source_lang, "bytes")
    counts = "characters" if mod.source_lang == "python" and target in _ECMA else _UNITS.get(target, "bytes")   # that emitter has its own for Python
    loops = mod.source_lang in _ECMA and target not in _ECMA and counts == "utf16"
    if mod.source_lang == target or (source == counts and not loops):
        return
    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    highest = max((ord(max(n.value)) for n in walk(parts) if isinstance(n, N.Lit) and isinstance(n.value, str) and n.value), default=0)
    if highest < 128 or (highest < 0x10000 and "bytes" not in (source, counts)):
        return
    if source == counts:
        parts = [n for n in walk(parts) if isinstance(n, N.ForEach) and n.iterable.ty == N.T_STR][:1]
    for node in walk(parts):
        if isinstance(node, N.ForEach) and mod.source_lang in _ECMA and counts == "characters":
            continue   # a loop over text goes by whole characters there
        if ((isinstance(node, N.Intrinsic) and (node.name in _POSITIONS or (node.name == "c_str_byte" and target not in _READS_BYTES))) or (isinstance(node, (N.Index, N.Slice)) and node.receiver.ty == N.T_STR)
                or (isinstance(node, N.ForEach) and node.iterable.ty == N.T_STR)):
            raise ValueError("source uses constructs this engine does not model: a position in text with other than ASCII characters, "
                             f"which {mod.source_lang} counts in {source} and {target} in {counts}")


def settle_operators(mod: N.UIRModule, target: str) -> None:
    """Powers of integers, repeated and joined lists, slices with a step, counts in and loops over a text, for the targets that lack them."""
    if target == "python":
        return
    helpers: dict[str, str] = {}

    def call(name: str, text: str, args: list, ty: N.UIRType):
        helpers[name] = text
        return N.Call(name, args, ty)

    def change(e):
        if isinstance(e, N.Slice) and e.step is not None and target in ("c", "java", "csharp", "rust"):   # their emitters have no step
            step = e.step.value if isinstance(e.step, N.Lit) else -e.step.operand.value if isinstance(e.step, N.Unary) and e.step.op == "-" and isinstance(e.step.operand, N.Lit) else 0
            bounded = e.start is not None or e.stop is not None
            item = _PYTHON_NAME.get(e.receiver.ty.params[0].kind) if e.receiver.ty.kind == "list" and e.receiver.ty.params else None
            if type(step) is int and step and not (step < 0 and bounded) and (item or e.receiver.ty == N.T_STR):
                of = N.Slice(e.receiver, e.start, e.stop, None, e.receiver.ty) if bounded else e.receiver
                name, text = (f"_um_list_every_{item}", _LIST_EVERY.format(item)) if item else ("_um_text_every", _TEXT_EVERY)
                return call(name, text, [of, N.Lit(N.T_I64, step)], e.receiver.ty)
            raise ValueError(f"source uses constructs this engine does not model: this slice with a step, for {target}")
        if isinstance(e, N.Intrinsic) and e.name in ("min", "max") and len(e.args) == 2 and all(a.ty == N.T_STR for a in e.args) and target not in ("cpp", "rust"):
            return call(f"_um_text_{e.name}", _TEXT_LEAST.format(e.name, "<" if e.name == "min" else ">"), e.args, N.T_STR)
        if isinstance(e, N.Binary) and e.op == "**" and e.left.ty == N.T_I64 and e.right.ty == N.T_I64:
            return call("_um_int_pow", _POWER, [e.left, e.right], N.T_I64)
        if isinstance(e, N.MethodCall) and e.method == "count" and mod.source_lang == "python" and e.receiver.ty == N.T_STR and [a.ty for a in e.args] == [N.T_STR]:
            return call("_um_text_count", _TEXT_COUNT, [e.receiver, *e.args], N.T_I64)
        if isinstance(e, N.Binary) and e.op in ("*", "+") and mod.source_lang == "python" and (target != "c" or e.op == "*") and target != "cpp" and e.left.ty.kind == "list":
            item = _PYTHON_NAME.get(e.left.ty.params[0].kind) if e.left.ty.params else None
            if item and e.op == "*" and e.right.ty == N.T_I64:
                return call(f"_um_list_repeat_{item}", _LIST_REPEAT.format(item), [e.left, e.right], e.left.ty)
            if item and e.op == "+" and e.right.ty == e.left.ty:
                return call(f"_um_list_join_{item}", _LIST_JOIN.format(item), [e.left, e.right], e.left.ty)
        return e

    structs = {s.name for s in mod.structs}

    def constructed(e):   # C++ writes Box(15) for what the others write as new Box(15)
        return N.NewStruct(e.callee, e.args) if isinstance(e, N.Call) and e.callee in structs else e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        if mod.source_lang == "cpp" and target != "cpp":
            _rewrite(part, constructed)
        _rewrite(part, change)
    if mod.source_lang in ("python", "javascript", "typescript"):
        bodies = [value for part in (mod.structs, mod.functions, [mod.main_body]) for node in walk(part)
                  for value in vars(node).values() if isinstance(value, list)] + [mod.main_body]
        count = 0
        for body in bodies:
            at = 0
            while at < len(body):
                loop = body[at]
                if isinstance(loop, N.ForEach) and loop.iterable.ty == N.T_STR and loop.index_var is None and not (mod.source_lang in _ECMA and target in _ECMA):
                    count += 1
                    text, i = N.Var(f"_um_text{count}", N.T_STR), N.Var(f"_um_at{count}", N.T_I64)
                    letter = N.Decl(loop.var, N.T_STR, N.Index(text, i, N.T_STR))
                    body[at:at + 1] = [N.Decl(text.name, N.T_STR, loop.iterable),
                                       N.ForRange(i.name, N.T_I64, N.Lit(N.T_I64, 0), N.Intrinsic("str_len", [text], N.T_I64), None, loop.body)]
                    loop.body.insert(0, letter)   # the same list, which may hold further loops
                    at += 1
                at += 1
    if helpers:
        from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
        from universal_migrator.uir.typecheck import infer_types

        made = parse_python_to_uir("".join(helpers.values()))
        infer_types(made)
        mod.functions[:0] = made.functions


def spell_values(mod: N.UIRModule, target: str) -> None:
    """Truth values and decimal numbers become the text the source language would write."""
    truth = _TRUTH.get(mod.source_lang, ("true", "false"))
    same_truth = truth == (("True", "False") if target == "python" else ("true", "false"))
    joined_truth = truth == ("True", "False") if target in ("python", "csharp") else same_truth   # C# prints through a helper, but joins text itself

    def spell(e, printed=False, joined=False):
        if e.ty == N.T_BOOL and not (joined_truth if joined else same_truth):
            return N.Ternary(e, N.Lit(N.T_STR, truth[0]), N.Lit(N.T_STR, truth[1]), N.T_STR)
        if e.ty == N.T_U64 and target == "java":
            return N.Intrinsic("str_from_uint", [e], N.T_STR)
        if e.ty == N.T_F64 and mod.source_lang != target and not (printed and (mod.source_lang, target) == ("java", "python")):   # that emitter prints as Java does
            if mod.source_lang in ("javascript", "typescript") and target == "python":
                return N.Intrinsic("str_from_js_number", [e], N.T_STR)
            if mod.source_lang == "rust" and target == "java":
                return N.Intrinsic("str_from_rust_float", [e], N.T_STR)
            if mod.source_lang == "rust" and any(f.name == "_um_show_float" for f in mod.functions):
                return N.Call("_um_show_float", [e, N.Lit(N.T_BOOL, False)], N.T_STR)
            if mod.source_lang != "python":
                raise ValueError("source uses constructs this engine does not model: "
                                 f"a decimal number turned into text, which {mod.source_lang} and {target} write differently")
            return N.Intrinsic("str_from_py_float", [e], N.T_STR)
        return e

    def change(e):
        if isinstance(e, N.Binary) and e.op == "+" and "str" in (e.left.ty.kind, e.right.ty.kind):
            e.left, e.right = spell(e.left, joined=True), spell(e.right, joined=True)
        elif isinstance(e, N.Intrinsic) and e.name in ("str_from_bool", "str_from_float") and len(e.args) == 1:
            return spelled if (spelled := spell(e.args[0])) is not e.args[0] else e
        elif isinstance(e, N.Intrinsic) and e.name == "str_concat":
            e.args = [spell(a, joined=True) for a in e.args]
        elif isinstance(e, N.Cast) and e.target_ty.kind == "str":
            return spelled if (spelled := spell(e.expr)) is not e.expr else e
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
        for node in walk(part):
            if isinstance(node, N.Print):
                node.args = [spell(a, True) for a in node.args]
            elif isinstance(node, N.AugAssign) and node.op == "+" and node.target.ty.kind == "str":
                node.value = spell(node.value, joined=True)


def _enum_values(mod: N.UIRModule):
    """A test for expressions that hold a Java or C# enum constant, which UIR keeps as a number."""
    enums, names = {e.name for e in mod.enums}, set()
    params = {f.name: [p.name for p in f.params] for f in mod.functions}

    def holds(e) -> bool:
        if isinstance(e, N.FieldAccess):
            return (isinstance(e.receiver, N.Var) and e.receiver.name in enums) or e.field_name in names
        if isinstance(e, N.Ternary):
            return holds(e.then_expr) or holds(e.else_expr)
        return (isinstance(e, N.Var) and e.name in names) or (isinstance(e, N.Call) and e.callee in names)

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


def _plain_finally(node: N.TryCatch) -> bool:
    """Whether running it after the body and after the handler is all that ``finally`` can mean here."""
    def quiet(body: list) -> bool:
        return all(isinstance(n, (N.Print, N.Assign, N.Decl, N.Var, N.Lit, N.ExprStmt, list)) or isinstance(n, N.UIRType) for st in body for n in walk(st))

    leaves = any(isinstance(n, (N.Return, N.Break, N.Continue)) for n in walk(node.try_body))
    return bool(node.catch_body) and not leaves and quiet(node.catch_body) and quiet(node.finally_body)


_WHOLE = {"list", "dict", "str", "struct"}


def _other_kinds(mod: N.UIRModule, functions: dict, structs: dict) -> list[str]:
    """Places of one kind that get a value of another. The compiler of Rust has checked the program, so a type here is wrong."""
    found: list[str] = []

    def check(where: str, want: N.UIRType, value: Any) -> None:
        got = getattr(value, "ty", N.T_ANY)
        kinds = {want.kind, got.kind}
        if kinds == {"list", "bytes"} and N.T_U8 in (*want.params, *got.params):   # one of bytes is written as a list
            return
        if want.kind == got.kind == "list" and want.params and got.params and not (isinstance(value, N.ListLit) and not value.items):
            kinds = {want.params[0].kind, got.params[0].kind}
        if len(kinds) == 2 and kinds & _WHOLE and not kinds & {"any", "void"} and not (isinstance(value, N.Lit) and value.value is None):
            found.append(f"{where}: a {got} where a {want} is expected")

    def body_of(where: str, body: list, gives: N.UIRType | None) -> None:
        for n in walk(body):
            if isinstance(n, N.Return) and n.value is not None and gives is not None:
                check(where, gives, n.value)
            elif isinstance(n, N.Decl) and n.init is not None:
                check(f"{where}.{n.name}", n.ty, n.init)
            elif isinstance(n, N.Assign):
                check(where, n.target.ty, n.value)
            elif isinstance(n, N.Intrinsic) and n.name == "list_push" and len(n.args) == 2 and n.args[0].ty.params:
                want, got = n.args[0].ty.params[0], n.args[1]
                check(where, want, got)
                if want.is_int and got.ty.is_int and want.kind != got.ty.kind and not isinstance(got, N.Lit):   # its sums would end elsewhere
                    found.append(f"{where}: a {got.ty} put into a list of {want}")
            elif isinstance(n, N.Call) and n.callee in functions and len(functions[n.callee].params) == len(n.args):
                for p, a in zip(functions[n.callee].params, n.args, strict=True):
                    check(f"{where}: {n.callee}", p.ty, a)
            elif isinstance(n, N.NewStruct) and n.struct_name in structs and len(structs[n.struct_name].fields) == len(n.args):
                for f, a in zip(structs[n.struct_name].fields, n.args, strict=True):
                    check(f"{where}: {n.struct_name}.{f.name}", f.ty, a)

    for f in mod.functions:
        body_of(f.name, f.body, f.return_ty)
    for s in mod.structs:
        for m in (*s.methods, *s.static_methods):
            body_of(f"{s.name}.{m.name}", m.body, m.return_ty)
    body_of("main", mod.main_body, None)
    return found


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
    allow_fp = mod.source_lang == "c" and target == "python" and bool(getattr(mod, "allow_func_ptrs", False))
    func_vars: dict[int, set[str]] = {}
    func_tables: dict[int, set[str]] = {}
    if allow_fp:
        scopes = [*(f for f in mod.functions), None]
        for sc in scopes:
            func_vars[id(sc)] = set()
            func_tables[id(sc)] = set()
        changed = True
        while changed:
            changed = False
            for sc in scopes:
                body = sc.body if sc is not None else mod.main_body
                fv = func_vars[id(sc)]
                ft = func_tables[id(sc)]
                for n in walk(body):
                    if isinstance(n, N.Decl) and isinstance(n.init, N.Var) and (n.init.name in functions or n.init.name in fv):
                        if n.name not in fv:
                            fv.add(n.name); changed = True
                    elif isinstance(n, N.Decl) and isinstance(n.init, N.ListLit) and n.init.items and all(
                        isinstance(it, N.Var) and (it.name in functions or it.name in fv) for it in n.init.items
                    ):
                        if n.name not in ft:
                            ft.add(n.name); changed = True
                    elif isinstance(n, N.Assign) and isinstance(n.target, N.Var) and isinstance(n.value, N.Var) and (n.value.name in functions or n.value.name in fv):
                        if n.target.name not in fv:
                            fv.add(n.target.name); changed = True
                    elif isinstance(n, N.Call) and n.callee in functions:
                        for arg, param in zip(n.args, functions[n.callee].params):
                            if isinstance(arg, N.Var) and (arg.name in functions or arg.name in fv):
                                pf = func_vars[id(functions[n.callee])]
                                if param.name not in pf:
                                    pf.add(param.name); changed = True
    for name in {n for n in functions if sum(f.name == n for f in mod.functions) > 1}:
        problems[f"{name}: overloaded function"] = None
    if mod.source_lang == "rust":
        for told in _other_kinds(mod, functions, structs):
            problems[told] = None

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
            if isinstance(node, N.Call) and node.callee in functions and len(node.args) < len(functions[node.callee].params):
                bad(f"{node.callee} called without all its arguments")
            if isinstance(node, N.TryCatch) and node.finally_body and not node.kind_var and not _plain_finally(node):   # ``classes`` settled the others
                bad("finally where an error or a jump could pass it by")
            if isinstance(node, N.Intrinsic) and node.name.startswith("unparsed:"):
                bad(f"not translated: {node.name[9:]}")
            elif same_language:
                continue
            elif isinstance(node, N.Intrinsic) and node.args and node.args[0].ty.kind == "struct" and node.name.startswith(("list_", "dict_", "str_", "bytes_")):
                bad(f"{node.name} of a {node.args[0].ty.name}")
            elif isinstance(node, N.Index) and node.receiver.ty.kind == "struct" and mod.source_lang != "python":
                bad(f"an element of a {node.receiver.ty.name}")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.name in structs and any(isinstance(a, N.ListLit) and p.ty.kind == "struct" for m in structs[node.receiver.ty.name].methods if m.name == node.method for a, p in zip(
                    node.args, [p for p in m.params if p.name not in ("self", "this")])):
                bad(f"braces given to {node.method} for a record")
            elif isinstance(node, N.MethodCall) and target in ("rust", "c") and node.receiver.ty.name in structs and node.method not in {
                    m.name for m in [*structs[node.receiver.ty.name].methods, *structs[node.receiver.ty.name].static_methods]} and node.method in {
                    m.name for s in _bases(mod, structs[node.receiver.ty.name]) for m in s.methods}:
                bad(f"method {node.method} is inherited by {node.receiver.ty.name}, and {target} has no inheritance")
            elif isinstance(node, N.MethodCall) and node.method == "call" and allow_fp and isinstance(node.receiver, N.Index) and isinstance(node.receiver.receiver, N.Var) and node.receiver.receiver.name in func_tables.get(id(func), ()):
                continue
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind in CONTAINERS | {"str", "bytes"} and (mod.source_lang != "python" or (target != "python" and node.method != "pop")):
                bad(f"method {node.method} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.Var) and node.name not in names:
                if allow_fp and node.name in functions:
                    continue
                bad(f"function {node.name} used as a value" if node.name in functions else f"unknown name {node.name}")
            elif isinstance(node, N.Call):
                if node.callee in names and node.callee not in structs and node.callee not in functions:
                    if allow_fp and node.callee in func_vars.get(id(func), ()):
                        continue
                    bad(f"call through the variable {node.callee}")
                elif node.callee in functions:
                    if any(a.ty.kind == "list" and p.ty.kind == "struct" for a, p in zip(node.args, functions[node.callee].params)):
                        bad(f"braces given to {node.callee} for a record")
                    for arg, param in zip(node.args, functions[node.callee].params):
                        if {arg.ty.kind in SCALARS, param.ty.kind in SCALARS} == {True, False} and (arg.ty.kind in CONTAINERS or param.ty.kind in CONTAINERS):
                            bad(f"{node.callee} takes the address of a variable")
                elif node.callee.isidentifier() and node.callee not in structs and node.callee not in names:
                    bad(f"unresolved function {node.callee}")
            elif isinstance(node, N.Binary) and "struct" in (node.left.ty.kind, node.right.ty.kind) and mod.source_lang != "python" and not any(isinstance(x, N.Lit) and x.value is None for x in (node.left, node.right)):
                bad(f"operator {node.op} of a {node.left.ty.name or node.right.ty.name}")
            elif isinstance(node, N.Binary) and node.op in ("==", "!=", "<", "<=", ">", ">=") and ((node.left.ty == N.T_STR and node.right.ty.kind in SCALARS) or (node.right.ty == N.T_STR and node.left.ty.kind in SCALARS)) and (
                    target not in ("python", "javascript") or mod.source_lang not in ("python", "javascript", "typescript")):
                bad(f"{node.op} of text and a {node.left.ty.kind if node.right.ty == N.T_STR else node.right.ty.kind}")
            elif isinstance(node, N.StaticCall) and node.owner not in structs and mod.source_lang != "python":
                bad(f"{node.owner}.{node.method}")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind == "any" and mod.source_lang != "python":
                bad(f"method {node.method} of something whose type is not known")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind in SCALARS:
                bad(f"method {node.method} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.FieldAccess) and node.receiver.ty.kind == "struct" and node.receiver.ty.name in structs and mod.source_lang != "python" and not any(
                    node.field_name in [x.name for x in (*s.fields, *s.constants, *s.methods, *s.static_methods)] for s in _bases(mod, structs[node.receiver.ty.name])):
                bad(f"type {node.receiver.ty.name} has no member {node.field_name}")
            elif isinstance(node, N.Index) and mod.source_lang == "python" and target == "java" and node.receiver.ty.kind in ("any", "tuple"):
                bad("indexing a tuple value" if node.receiver.ty.kind == "tuple" else "indexing a value whose type is not known")
            elif isinstance(node, N.FieldAccess) and node.receiver.ty.kind in SCALARS | CONTAINERS | {"str", "bytes"}:
                bad(f"member {node.field_name} of a {node.receiver.ty.kind}")
            elif isinstance(node, N.NewStruct) and node.args and node.struct_name in structs and not any(
                    m.is_ctor for s in _bases(mod, structs[node.struct_name]) for m in s.methods) and len(node.args) != len(structs[node.struct_name].fields):
                bad(f"{node.struct_name} has no matching constructor")
            elif isinstance(node, N.NewStruct) and mod.source_lang == "c" and node.struct_name in structs and any(
                    f.ty == N.T_STR and a.ty != N.T_STR for f, a in zip(structs[node.struct_name].fields, node.args)):
                bad(f"braces initialize a {node.struct_name} with something else where it has a text")
            elif isinstance(node, (N.Cast, N.Binary)) and node.ty.kind == "str" and any(
                    is_enum(getattr(node, f, None)) for f in ("expr", "value", "operand", "left", "right")):
                bad("an enum constant turned into text")
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind == "struct" and node.receiver.ty.name in structs:
                has = {m.name for s in _bases(mod, structs[node.receiver.ty.name]) for m in [*s.methods, *s.static_methods]}
                if node.method not in has:
                    bad(f"type {node.receiver.ty.name} has no method {node.method}")
            elif isinstance(node, N.Lit) and node.value is None and mod.source_lang != "python" and target in ("c", "cpp", "rust", "typescript") and mod.source_lang not in ("c", "cpp"):
                bad("null")
            elif isinstance(node, (N.Decl, N.Assign)):
                to = node.ty if isinstance(node, N.Decl) else node.target.ty
                value = node.init if isinstance(node, N.Decl) else node.value
                if value is not None and ((to.kind in SCALARS and value.ty.kind in CONTAINERS) or (to.kind in CONTAINERS and value.ty.kind in SCALARS)):
                    bad("a pointer used as a value, or a value as a pointer")
                if value is not None and to.kind == value.ty.kind == "struct" and to.name in structs and value.ty.name in structs and structs[to.name] not in _bases(mod, structs[value.ty.name]):
                    bad(f"a {value.ty.name} used as a {to.name}")
                if value is not None and to.kind == "struct" and isinstance(value, N.ListLit):
                    bad(f"braces initialize a {to.name}")
            elif isinstance(node, N.Print) and any(is_enum(a) for a in node.args):
                bad("printing an enum constant")
            elif isinstance(node, N.Print) and target != mod.source_lang:
                for arg in node.args:
                    if arg.ty.kind in CONTAINERS and (arg.ty.kind == "dict" or {target, mod.source_lang} & {"javascript", "typescript", "c", "cpp", "csharp"} or any(x.kind not in ("i32", "i64", "u8", "u16", "u32", "u64") for x in _leaves(arg.ty))):
                        bad(f"printing a whole {arg.ty.kind}, which {target} formats differently")
        if func and target not in _BY_REFERENCE:
            by_reference = {p.name for p in func.params if p.is_ref and p.ty.kind in SCALARS | {"str", "struct"}}
            for node in walk(body):
                if isinstance(node, (N.Assign, N.AugAssign)) and isinstance(node.target, N.Var) and node.target.name in by_reference:
                    bad(f"assigns to the caller's {node.target.name}, which {target} passes by value")

    if mod.source_lang in ("javascript", "typescript"):
        def untyped(where: str, items) -> None:
            for item in items:
                if any(x == N.T_ANY for x in (item.ty, *_leaves(item.ty))):
                    problems.setdefault(f"{where}: the type of {item.name} is not known, add an annotation")

        for owner in (None, *mod.structs):
            for func in mod.functions if owner is None else owner.methods:
                name = f"{owner.name}.{func.name}" if owner else func.name
                untyped(name, [*func.params, *(n for n in walk(func.body) if isinstance(n, N.Decl))])
                if func.return_ty == N.T_ANY:
                    problems.setdefault(f"{name}: the type of its result is not known, add an annotation")
            if owner:
                untyped(owner.name, owner.fields)
        untyped("main", [n for n in walk(mod.main_body) if isinstance(n, N.Decl)])
        makers = {s.name: m for s in mod.structs for m in s.methods if m.is_ctor}
        for loop in walk([mod.functions, mod.structs, mod.main_body]):
            called = (functions.get(loop.callee) if isinstance(loop, N.Call) else makers.get(loop.struct_name) if isinstance(loop, N.NewStruct)
                      else next((m for s in mod.structs if s.name == loop.receiver.ty.name for m in s.methods if m.name == loop.method), None) if isinstance(loop, N.MethodCall) else None)
            pairs = [(p.name, p.ty, a.ty) for p, a in zip(called.params, loop.args)] if called else []
            if called and len(called.params) != len(loop.args):
                problems.setdefault(f"{called.name} takes {len(called.params)} arguments and is given {len(loop.args)}")
            if isinstance(loop, N.ListLit):
                pairs = [("a list", loop.elem_ty, item.ty) for item in loop.items]
            elif isinstance(loop, (N.Index, N.Intrinsic)):
                of, at = (loop.receiver, loop.index) if isinstance(loop, N.Index) else ((loop.args or [None])[0], (loop.args or [None])[-1])
                if of is not None and of.ty.kind == "list" and (isinstance(loop, N.Index) or loop.name == "list_get") and isinstance(at, N.Unary) and at.op == "-" and isinstance(at.operand, N.Lit):
                    problems.setdefault("an index below zero, which gives undefined")
            if isinstance(loop, N.Assign):
                pairs = [(getattr(loop.target, "name", "") or getattr(loop.target, "field_name", "an element"), loop.target.ty, loop.value.ty)]
            for name, to, given in pairs:
                if to != given and N.T_ANY not in (to, given) and not (to.is_numeric and given.is_numeric):
                    problems.setdefault(f"{name} holds both {to.kind} and {given.kind} values")
            if isinstance(loop, N.ForEach) and loop.iterable.ty.kind == "dict":
                problems.setdefault("a loop over a map, which gives pairs")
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


__all__ = ["bind_implicit_this", "check_text", "drop_idle_references", "inherited_method_types", "character_names", "map_puts", "narrow_wrapping", "reject_copies", "reject_references", "settle_containers", "settle_fields", "settle_indexes", "settle_lists", "settle_operators", "settle_widths", "signed_bytes", "spell_characters", "spell_values", "validate_closed", "walk"]
