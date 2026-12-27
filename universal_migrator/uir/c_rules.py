"""C's arrays of records, heap arrays and character buffers, and the values that C and C++ write in braces."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk

_FAIL = "source uses constructs this engine does not model: "
_SIZES = {"i32": 4, "u32": 4, "i64": 8, "u64": 8, "f64": 8, "u8": 1, "bool": 1, "u16": 2}

_C_TEXT = """
def _um_c_text(codes: list[int]) -> str:
    out: str = ""
    for code in codes:
        if code == 0:
            return out
        if code < 0 or code > 127:
            raise ValueError("a character outside ASCII")
        out += chr(code)
    raise ValueError("a text without its end")
"""
_C_COPY = """
def _um_c_copy(to: list[int], start: int, text: str) -> None:
    at: int = 0
    while at < len(text):
        code: int = ord(text[at])
        if code > 127:
            raise ValueError("a character outside ASCII")
        to[start + at] = code
        at += 1
    to[start + at] = 0
"""


_C_CHAR = """
def _um_c_char(code: int) -> str:
    if code < 1 or code > 127:
        raise ValueError("a character outside ASCII")
    return chr(code)
"""
_C_STRNCMP = """
def _um_strncmp(a: str, b: str, n: int) -> int:
    i: int = 0
    while i < n:
        ca: int = ord(a[i]) if i < len(a) else 0
        cb: int = ord(b[i]) if i < len(b) else 0
        if ca != cb:
            return ca - cb
        if ca == 0:
            return 0
        i += 1
    return 0
"""
_C_STRNLEN = """
def _um_strnlen(s: str, n: int) -> int:
    lim: int = len(s) if len(s) < n else n
    return lim if lim > 0 else 0
"""
_C_STRNCPY = """
def _um_strncpy(to: list[int], text: str, n: int) -> None:
    i: int = 0
    tlen: int = len(text)
    while i < n:
        if i < tlen:
            code: int = ord(text[i])
            if code > 127:
                raise ValueError("a character outside ASCII")
            to[i] = code
        else:
            to[i] = 0
        i += 1
"""
_C_STRNCAT = """
def _um_strncat(to: list[int], start: int, text: str, n: int) -> None:
    i: int = 0
    tlen: int = len(text)
    while i < n and i < tlen:
        code: int = ord(text[i])
        if code > 127:
            raise ValueError("a character outside ASCII")
        to[start + i] = code
        i += 1
    to[start + i] = 0
"""
_C_MEMSET_BUF = """
def _um_memset_buf(to: list[int], val: int, n: int) -> None:
    b: int = val & 255
    s: int = (b ^ 128) - 128
    i: int = 0
    while i < n:
        to[i] = s
        i += 1
"""
_C_MEMSET_BYTES = """
def _um_memset_bytes(to: bytearray, val: int, n: int) -> None:
    b: int = val & 255
    i: int = 0
    while i < n:
        to[i] = b
        i += 1
"""
_C_MEMCPY_BUF = """
def _um_memcpy_buf(to: list[int], src: list[int], n: int) -> None:
    snap: list[int] = []
    i: int = 0
    while i < n:
        snap.append(src[i])
        i += 1
    i = 0
    while i < n:
        to[i] = snap[i]
        i += 1
"""
_C_MEMCPY_BYTES = """
def _um_memcpy_bytes(to: bytearray, src: bytearray, n: int) -> None:
    snap: bytearray = bytearray(n)
    i: int = 0
    while i < n:
        snap[i] = src[i]
        i += 1
    i = 0
    while i < n:
        to[i] = snap[i]
        i += 1
"""
_C_MEMCMP_BYTES = """
def _um_memcmp_bytes(a: bytearray, b: bytearray, n: int) -> int:
    i: int = 0
    while i < n:
        ba: int = a[i] & 255
        bb: int = b[i] & 255
        if ba != bb:
            return ba - bb
        i += 1
    return 0
"""
_C_MEMCMP_BUF = """
def _um_memcmp_buf(a: list[int], b: list[int], n: int) -> int:
    i: int = 0
    while i < n:
        ba: int = a[i] & 255
        bb: int = b[i] & 255
        if ba != bb:
            return ba - bb
        i += 1
    return 0
"""
_C_MEMCMP_BUF_BYTES = """
def _um_memcmp_buf_bytes(a: list[int], b: bytearray, n: int) -> int:
    i: int = 0
    while i < n:
        ba: int = a[i] & 255
        bb: int = b[i] & 255
        if ba != bb:
            return ba - bb
        i += 1
    return 0
"""
_C_HELPERS = {
    "_um_c_text": _C_TEXT,
    "_um_c_copy": _C_COPY,
    "_um_c_char": _C_CHAR,
    "_um_strncmp": _C_STRNCMP,
    "_um_strnlen": _C_STRNLEN,
    "_um_strncpy": _C_STRNCPY,
    "_um_strncat": _C_STRNCAT,
    "_um_memset_buf": _C_MEMSET_BUF,
    "_um_memset_bytes": _C_MEMSET_BYTES,
    "_um_memcpy_buf": _C_MEMCPY_BUF,
    "_um_memcpy_bytes": _C_MEMCPY_BYTES,
    "_um_memcmp_bytes": _C_MEMCMP_BYTES,
    "_um_memcmp_buf": _C_MEMCMP_BUF,
    "_um_memcmp_buf_bytes": _C_MEMCMP_BUF_BYTES,
}
_C_HELPER_REF0 = frozenset({
    "_um_c_copy", "_um_strncpy", "_um_strncat",
    "_um_memset_buf", "_um_memset_bytes",
    "_um_memcpy_buf", "_um_memcpy_bytes",
})


def _empty(ty: N.UIRType) -> N.ListLit:
    made = N.ListLit(ty.params[0], [])
    made.ty = ty
    return made


def settle_scopes(mod: N.UIRModule) -> None:
    """A variable that hides another one of C or C++ gets its own name; not every target has blocks that end a name."""
    if mod.source_lang not in ("c", "cpp"):
        return
    count = 0

    def use(e: Any, env: dict[str, str]) -> None:
        for n in walk(e):
            if isinstance(n, N.Var):
                n.name = env.get(n.name, n.name)
            elif isinstance(n, N.Call) and n.callee in env:
                n.callee = env[n.callee]

    def named(name: str, env: dict[str, str], own: set[str]) -> str:
        nonlocal count
        if name not in env or name in own:
            return env.get(name, name)
        count += 1
        return f"{name}_in{count}"

    def children(st: Any, env: dict[str, str]) -> None:
        env = dict(env)
        if isinstance(st, (N.ForRange, N.ForEach)):
            for key, value in vars(st).items():
                if isinstance(value, N.UIRExpr):
                    use(value, env)
            old, st.var = st.var, named(st.var, env, set())
            env[old] = st.var
        shared = (dict(env), set())   # the cases of a switch are one block
        for key, value in vars(st).items():
            if isinstance(value, N.UIRExpr):
                if not isinstance(st, (N.ForRange, N.ForEach)):
                    use(value, env)
            elif isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                block(value, env)
            elif isinstance(value, list) and value and isinstance(value[0], N.SwitchCase):
                for case in value:
                    use(case.values, env)
                    block(case.body, *shared, keep=True)
            elif isinstance(value, (list, tuple)) and not isinstance(st, (N.ForRange, N.ForEach)):
                use(value, env)

    def block(body: list, env: dict[str, str], own: set[str] | None = None, keep: bool = False) -> None:
        env, own = env if keep else dict(env), set() if own is None else own
        before: list[tuple[str, str | None]] = []
        for st in body:
            if isinstance(st, N.Decl):
                use(st.init, env)
                old = st.name
                if getattr(st, "of_loop", False):
                    before.append((old, env.get(old)))
                    st.name = env[old] = named(old, env, set())
                else:
                    st.name = env[old] = named(old, env, own)
                    own.add(old)
                continue
            children(st, env)
            if before and isinstance(st, N.While):
                for name, was in reversed(before):
                    env.pop(name)
                    if was is not None:
                        env[name] = was
                before = []

    outer = {c.name: c.name for c in mod.constants if hasattr(c, "name")}
    for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        env = dict(outer)
        for p in func.params:
            if p.name in outer:
                old, p.name = p.name, named(p.name, env, set())
                env[old] = p.name
            else:
                env[p.name] = p.name
        block(func.body, env)
    block(mod.main_body, outer)


def _functions(mod: N.UIRModule):
    return [*((f, f.body) for f in mod.functions), *((m, m.body) for s in mod.structs for m in (*s.methods, *s.static_methods)), (None, mod.main_body)]


def _blocks(body: list):
    yield body
    for st in body:
        for v in vars(st).values():
            if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt):
                yield from _blocks(v)
            elif isinstance(v, list):
                for case in v:
                    if isinstance(getattr(case, "body", None), list):
                        yield from _blocks(case.body)


class _Values:
    """The value that a declaration without one has, and what braces stand for where a type is expected."""

    def __init__(self, mod: N.UIRModule) -> None:
        self.structs = {s.name: s for s in mod.structs}

    def zero(self, ty: N.UIRType, field=None) -> N.UIRExpr:
        length = getattr(field, "length", None)
        if field is not None and field.default is not None:
            return deepcopy(field.default)
        if ty.kind == "list" and length is not None and ty.params and ty.params[0].is_numeric:
            return N.Intrinsic("list_zeros", [N.Lit(N.T_I64, length)], ty)
        if ty.is_numeric:
            return N.Lit(ty, 0.0 if ty == N.T_F64 else 0)
        if ty == N.T_BOOL:
            return N.Lit(ty, False)
        if ty.kind == "struct" and ty.name in self.structs:
            return self.record(self.structs[ty.name], [])
        if self.cpp and ty == N.T_STR:
            return N.Lit(ty, "")
        if self.cpp and ty.kind == "list" and ty.params:
            return _empty(ty)
        if self.cpp and ty.kind == "dict" and len(ty.params) == 2:
            return N.DictLit(*ty.params, [])
        raise ValueError(f"{_FAIL}{field.name if field is not None else ty} without a first value")

    cpp = False

    def record(self, struct: N.UIRStruct, items: list) -> N.UIRExpr:
        made = [m for m in struct.methods if m.is_ctor]
        if made:
            fits = [m for m in made if len(m.params) == len(items)]
            if items and len(fits) != 1:
                raise ValueError(f"{_FAIL}braces initialize a {struct.name}")
            return N.NewStruct(struct.name, [self.shaped(i, p.ty) for i, p in zip(items, fits[0].params)] if items else [])
        if len(items) > len(struct.fields) or struct.bases:
            raise ValueError(f"{_FAIL}braces initialize a {struct.name}")
        return N.NewStruct(struct.name, [self.shaped(items[i], f.ty) if i < len(items) else self.zero(f.ty, f) for i, f in enumerate(struct.fields)])

    def shaped(self, e, ty: N.UIRType):
        if isinstance(e, N.Lit) and e.ty.is_int and ty.is_numeric:
            return N.Lit(ty, float(e.value) if ty == N.T_F64 else e.value)
        of = getattr(e, "of", None)
        if not isinstance(e, N.ListLit):
            return e
        if of is not None:
            ty = N.t_struct(of)
        if ty.kind == "struct" and ty.name in self.structs:
            return self.record(self.structs[ty.name], e.items)
        if ty.kind == "list" and ty.params:
            e.items, e.elem_ty, e.ty = [self.shaped(i, ty.params[0]) for i in e.items], ty.params[0], ty
        elif ty.kind == "dict" and len(ty.params) == 2 and all(isinstance(i, N.ListLit) and len(i.items) == 2 for i in e.items):
            return N.DictLit(*ty.params, [tuple(self.shaped(x, t) for x, t in zip(i.items, ty.params)) for i in e.items])
        elif ty.kind in ("i32", "i64", "f64", "bool", "u32", "u64", "u8", "str") and len(e.items) == 1:
            return self.shaped(e.items[0], ty)
        return e


def settle_braces(mod: N.UIRModule) -> None:
    """``A{1, 2}`` and ``{1, 2}`` where a record is expected, in C++."""
    if mod.source_lang != "cpp":
        return
    values = _Values(mod)
    values.cpp = True
    functions = {f.name: f for f in mod.functions}
    for func, body in _functions(mod):
        known: dict[str, set] = {}
        for p in func.params if func else ():
            known.setdefault(p.name, set()).add(p.ty)
        for n in walk(body):
            if isinstance(n, N.Decl):
                known.setdefault(n.name, set()).add(n.ty)
        for n in list(walk(body)):
            if isinstance(n, N.Decl) and isinstance(n.init, N.ListLit):
                n.init = values.shaped(n.init, n.ty)
                if n.ty == N.T_ANY and isinstance(n.init, N.NewStruct):
                    n.ty = n.init.ty
            elif isinstance(n, N.Return) and func:
                n.value = values.shaped(n.value, func.return_ty)
            elif isinstance(n, N.Assign) and isinstance(n.target, N.Var) and len(known.get(n.target.name, ())) == 1:
                n.value = values.shaped(n.value, next(iter(known[n.target.name])))
            elif isinstance(n, N.Call) and n.callee in functions:
                n.args = [values.shaped(a, p.ty) if isinstance(a, N.ListLit) else a for a, p in zip(n.args, functions[n.callee].params)] + n.args[len(functions[n.callee].params):]
            elif isinstance(n, N.MethodCall) and any(isinstance(a, N.ListLit) for a in n.args) and len(own := [m for s in mod.structs for m in (*s.methods, *s.static_methods) if m.name == n.method and len(m.params) == len(n.args)]) == 1 and not (
                    isinstance(n.receiver, N.Var) and any(t.kind == "list" for t in known.get(n.receiver.name, ()))):
                n.args = [values.shaped(a, p.ty) if isinstance(a, N.ListLit) else a for a, p in zip(n.args, own[0].params)]
            elif isinstance(n, N.MethodCall) and n.method in ("push_back", "push", "push_front", "push_back") and len(n.args) == 1 and isinstance(n.receiver, N.Var) and len(ty := known.get(n.receiver.name, ())) == 1:
                ty = next(iter(ty))
                if ty.kind == "list" and ty.params and isinstance(n.args[0], N.ListLit):
                    n.args = [values.shaped(n.args[0], ty.params[0])]
        _rewrite(body, lambda e: values.shaped(e, N.T_ANY) if getattr(e, "of", None) else e)


def _count(call: N.Call, name: str, ty: N.UIRType) -> N.UIRExpr | None:
    """How many elements ``malloc(n * sizeof *p)`` or ``calloc(n, sizeof(T))`` makes room for."""
    def size(e) -> bool:
        while isinstance(e, N.Cast):
            e = e.expr
        if isinstance(e, N.Var) and e.name.startswith("sizeof "):
            return e.name[7:] in (f"*{name}", ty.name or "?", f"struct {ty.name or '?'}")
        return isinstance(e, N.Lit) and e.value == _SIZES.get(ty.kind)

    args = call.args
    if call.callee == "malloc" and len(args) == 1:
        e = args[0]
        while isinstance(e, N.Cast):
            e = e.expr
        args = [e.left, e.right] if isinstance(e, N.Binary) and e.op == "*" else [e, N.Lit(N.T_I64, 1)] if ty.kind == "u8" else []
    if len(args) != 2:
        return None
    count = args[0] if size(args[1]) else args[1] if size(args[0]) else None
    return count if count is None or isinstance(count, N.Lit) else N.Cast(count, N.T_I64)


def settle_c(mod: N.UIRModule) -> None:
    """Before the types are inferred: what a pointer stands for, and arrays of records."""
    if mod.source_lang != "c":
        return
    values, serial = _Values(mod), 0
    for func, body in _functions(mod):
        nodes = list(walk(body))
        indexed = {n.receiver.name for n in nodes if isinstance(n, N.Index) and isinstance(n.receiver, N.Var)}
        for p in func.params if func else ():
            if p.ty.kind == "struct" and p.is_ref and p.name in indexed:   # const struct entry *entries
                p.ty = N.t_list(p.ty)
        heap: set[str] = set()
        for d in nodes:
            call = d.init if isinstance(d, N.Decl) else None
            while isinstance(call, N.Cast):
                call = call.expr
            if not (isinstance(call, N.Call) and call.callee in ("malloc", "calloc")):
                continue
            item = d.ty.params[0] if d.ty.kind == "list" and d.ty.params else N.T_U8 if d.ty == N.T_BYTES else d.ty if d.ty == N.T_BOOL or (d.ty.kind == "struct" and d.name in indexed) else None
            count = _count(call, d.name, item) if item is not None else None
            if count is None:
                raise ValueError(f"{_FAIL}{call.callee} for {d.name}, whose number of elements is not plain")
            heap.add(d.name)
            d.ty = N.T_BYTES if item == N.T_U8 else N.t_list(item)
            d.init = N.Intrinsic("bytes_new", [count], N.T_BYTES) if item == N.T_U8 else N.Intrinsic("list_fill", [count, N.Lit(N.T_BOOL, False)], d.ty) if item == N.T_BOOL else N.Intrinsic(
                "list_zeros", [count], d.ty)
        for block in _blocks(body):
            block[:] = [st for st in block if not (isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Call) and st.expr.callee == "free" and len(st.expr.args) == 1
                                                   and isinstance(st.expr.args[0], N.Var) and st.expr.args[0].name in heap)]
            at = 0
            while at < len(block):
                d = block[at]
                at += 1
                if (isinstance(d, N.Decl) and isinstance(d.init, N.Intrinsic) and d.init.name == "list_zeros" and d.ty.kind == "list" and d.ty.params and d.ty.params[0].kind == "struct"
                        and d.ty.params[0].name in values.structs):   # each element is a record of its own
                    serial += 1
                    count, item = d.init.args[0], d.ty.params[0]
                    d.init = _empty(d.ty)
                    fill = N.ExprStmt(N.Intrinsic("list_push", [N.Var(d.name, d.ty), values.zero(item)], N.T_VOID))
                    block.insert(at, N.ForRange(f"um_new{serial}", N.T_I64, N.Lit(N.T_I64, 0), count, None, [fill]))
                    at += 1


def settle_char_buffers(mod: N.UIRModule) -> None:
    """``void trim(char *s) { s[i] = 0; }`` given ``char line[80]``: the same buffer, so its caller sees what is written."""
    if mod.source_lang not in ("c", "cpp"):
        return
    buffer = N.t_list(N.T_I32)
    functions = {f.name: f for f in mod.functions}
    calls = [(func, n) for func, body in _functions(mod) for n in walk(body) if isinstance(n, N.Call)]
    local = {id(func): {} for func, _ in _functions(mod)}
    for func, body in _functions(mod):
        for n in walk(body):
            if isinstance(n, N.Decl):
                local[id(func)].setdefault(n.name, set()).add(n.ty)
        for p in func.params if func else ():
            local[id(func)].setdefault(p.name, set()).add(p.ty)

    def written(func, name: str) -> bool:
        return any((isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == name)
                   or (isinstance(n, N.Call) and ((n.callee in ("strcpy", "strcat") and n.args and isinstance(n.args[0], N.Var) and n.args[0].name == name)
                                                 or (n.callee in functions and any(isinstance(a, N.Var) and a.name == name and p.ty == buffer and p.is_ref for a, p in zip(n.args, functions[n.callee].params)))))
                   for n in walk(func.body))

    changed = True
    while changed:
        changed = False
        for f in mod.functions:
            given = [(caller, c) for caller, c in calls if c.callee == f.name]
            for i, p in enumerate(f.params):
                if p.ty != N.T_STR or not given or local[id(f)][p.name] != {N.T_STR} or not written(f, p.name):
                    continue
                if any(isinstance(n, N.Return) and isinstance(n.value, N.Var) and n.value.name == p.name for n in walk(f.body)):
                    continue   # refused where it is called
                if not all(i < len(c.args) and isinstance(c.args[i], N.Var) and local[id(caller)].get(c.args[i].name) == {buffer} for caller, c in given):
                    continue
                p.ty, p.is_ref, changed = buffer, True, True
                local[id(f)][p.name] = {buffer}
                for n in walk(f.body):
                    if isinstance(n, N.Var) and n.name == p.name:
                        n.ty = buffer
                    elif isinstance(n, N.Index) and isinstance(n.receiver, N.Var) and n.receiver.name == p.name:
                        n.ty = N.T_I32
                    elif isinstance(n, N.AugAssign) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == p.name:
                        raise ValueError(f"{_FAIL}an operation on a letter of {p.name}")
                    elif isinstance(n, N.Assign) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == p.name and not (
                            isinstance(n.value, N.Lit) and type(n.value.value) is int and -128 <= n.value.value < 128):   # as a signed char
                        low = N.Binary("&", N.Cast(n.value, N.T_I32), N.Lit(N.T_I32, 255), N.T_I32)
                        n.value = N.Binary("-", N.Binary("^", low, N.Lit(N.T_I32, 128), N.T_I32), N.Lit(N.T_I32, 128), N.T_I32)


def settle_c_text(mod: N.UIRModule) -> None:
    """After the types are inferred: a buffer of characters where a text is expected, and ``strcpy`` into one."""
    if mod.source_lang not in ("c", "cpp"):
        return
    for n in walk([mod.functions, mod.structs, mod.main_body]):   # double d[2]; d[1] = 2;
        if isinstance(n, N.Assign) and isinstance(n.target, (N.Index, N.FieldAccess)) and n.target.ty == N.T_F64 and n.value.ty.is_int:
            n.value = N.Lit(N.T_F64, float(n.value.value)) if isinstance(n.value, N.Lit) else N.Cast(n.value, N.T_F64)
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types

    functions = {f.name: f for f in mod.functions}
    used: set[str] = set()

    def buffer(e) -> bool:
        return e.ty == N.t_list(N.T_I32)

    def text(e):
        if not buffer(e):
            return e
        used.add("_um_c_text")
        return N.Call("_um_c_text", [e], N.T_STR)

    def change(e):
        if isinstance(e, N.Intrinsic) and e.name == "printf_integer" and (spec := re.fullmatch(r"%(0?)([1-9]\d?)?([xX])", e.args[0].value)):
            value = N.Cast(N.Cast(e.args[1], N.T_U32), N.T_I64)
            return N.Call("_um_hex", [value, N.Lit(N.T_I64, int(spec[2] or 0)), N.Lit(N.T_STR, spec[1] or " "), N.Lit(N.T_BOOL, spec[3] == "X")], N.T_STR)
        if isinstance(e, N.Call) and e.callee == "_um_c_char":
            used.add("_um_c_char")
            e.args = [a if a.ty == N.T_I64 else N.Cast(a, N.T_I64) for a in e.args]
        elif isinstance(e, N.Cast) and e.target_ty == N.T_BYTES and e.expr.ty == N.T_STR:   # (const unsigned char *)text
            return N.Intrinsic("str_to_bytes", [e.expr], N.T_BYTES)
        elif isinstance(e, N.Call) and e.callee in functions:
            if any(p.is_ref and isinstance(a, N.Intrinsic) and a.name == "str_to_bytes" for a, p in zip(e.args, functions[e.callee].params)):
                raise ValueError(f"{_FAIL}{e.callee} gets the bytes of a text to change")
            if any((p.ty == N.T_BYTES and buffer(a)) or (p.ty == N.t_list(N.T_I32) and a.ty in (N.T_STR, N.T_BYTES)) for a, p in zip(e.args, functions[e.callee].params)):
                raise ValueError(f"{_FAIL}{e.callee} writes into the letters that it is given")
            e.args = [text(a) if p.ty == N.T_STR else a for a, p in zip(e.args, functions[e.callee].params)] + e.args[len(functions[e.callee].params):]
        elif isinstance(e, N.Call) and e.callee == "strcmp" and e.args:
            e.args[:2] = map(text, e.args[:2])
        elif isinstance(e, N.Call) and e.callee == "strncmp" and len(e.args) == 3:
            used.add("_um_strncmp")
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            return N.Call("_um_strncmp", [text(e.args[0]), text(e.args[1]), limit], N.T_I32)
        elif isinstance(e, N.Call) and e.callee == "strnlen" and len(e.args) == 2:
            used.add("_um_strnlen")
            limit = e.args[1] if e.args[1].ty == N.T_I64 else N.Cast(e.args[1], N.T_I64)
            return N.Call("_um_strnlen", [text(e.args[0]), limit], N.T_I64)
        elif isinstance(e, N.Call) and e.callee == "strncpy" and len(e.args) == 3 and buffer(e.args[0]):
            used.add("_um_strncpy")
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            return N.Call("_um_strncpy", [e.args[0], text(e.args[1]), limit], N.T_VOID)
        elif isinstance(e, N.Call) and e.callee == "strncat" and len(e.args) == 3 and buffer(e.args[0]):
            used.add("_um_strncat")
            start = N.Intrinsic("str_len", [text(deepcopy(e.args[0]))], N.T_I64)
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            return N.Call("_um_strncat", [e.args[0], start, text(e.args[1]), limit], N.T_VOID)
        elif isinstance(e, N.Call) and e.callee == "memset" and len(e.args) == 3:
            val = e.args[1] if e.args[1].ty == N.T_I64 else N.Cast(e.args[1], N.T_I64)
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            if e.args[0].ty == N.T_BYTES:
                used.add("_um_memset_bytes")
                return N.Call("_um_memset_bytes", [e.args[0], val, limit], N.T_VOID)
            if buffer(e.args[0]):
                used.add("_um_memset_buf")
                return N.Call("_um_memset_buf", [e.args[0], val, limit], N.T_VOID)
        elif isinstance(e, N.Call) and e.callee in ("memcpy", "memmove") and len(e.args) == 3:
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            if e.args[0].ty == N.T_BYTES and e.args[1].ty == N.T_BYTES:
                used.add("_um_memcpy_bytes")
                return N.Call("_um_memcpy_bytes", [e.args[0], e.args[1], limit], N.T_VOID)
            if e.args[0].ty == N.T_BYTES and e.args[1].ty == N.T_STR:
                used.add("_um_memcpy_bytes")
                return N.Call("_um_memcpy_bytes", [e.args[0], N.Intrinsic("str_to_bytes", [e.args[1]], N.T_BYTES), limit], N.T_VOID)
            if buffer(e.args[0]) and buffer(e.args[1]):
                used.add("_um_memcpy_buf")
                return N.Call("_um_memcpy_buf", [e.args[0], e.args[1], limit], N.T_VOID)
        elif isinstance(e, N.Call) and e.callee == "memcmp" and len(e.args) == 3:
            limit = e.args[2] if e.args[2].ty == N.T_I64 else N.Cast(e.args[2], N.T_I64)
            if e.args[0].ty == N.T_BYTES and e.args[1].ty == N.T_BYTES:
                used.add("_um_memcmp_bytes")
                return N.Call("_um_memcmp_bytes", [e.args[0], e.args[1], limit], N.T_I32)
            if e.args[0].ty == N.T_STR or e.args[1].ty == N.T_STR:
                a0 = N.Intrinsic("str_to_bytes", [e.args[0]], N.T_BYTES) if e.args[0].ty == N.T_STR else e.args[0]
                a1 = N.Intrinsic("str_to_bytes", [e.args[1]], N.T_BYTES) if e.args[1].ty == N.T_STR else e.args[1]
                if a0.ty == N.T_BYTES and a1.ty == N.T_BYTES:
                    used.add("_um_memcmp_bytes")
                    return N.Call("_um_memcmp_bytes", [a0, a1, limit], N.T_I32)
            if buffer(e.args[0]) and buffer(e.args[1]):
                used.add("_um_memcmp_buf")
                return N.Call("_um_memcmp_buf", [e.args[0], e.args[1], limit], N.T_I32)
            if buffer(e.args[0]) and e.args[1].ty in (N.T_BYTES, N.T_STR):
                used.add("_um_memcmp_buf_bytes")
                rhs = N.Intrinsic("str_to_bytes", [e.args[1]], N.T_BYTES) if e.args[1].ty == N.T_STR else e.args[1]
                return N.Call("_um_memcmp_buf_bytes", [e.args[0], rhs, limit], N.T_I32)
            if e.args[0].ty in (N.T_BYTES, N.T_STR) and buffer(e.args[1]):
                used.add("_um_memcmp_buf_bytes")
                lhs = N.Intrinsic("str_to_bytes", [e.args[0]], N.T_BYTES) if e.args[0].ty == N.T_STR else e.args[0]
                return N.Unary("-", N.Call("_um_memcmp_buf_bytes", [e.args[1], lhs, limit], N.T_I32), N.T_I32)
        elif isinstance(e, N.Call) and e.callee in ("strcpy", "strcat") and len(e.args) == 2 and buffer(e.args[0]):
            used.add("_um_c_copy")
            start = N.Intrinsic("str_len", [text(deepcopy(e.args[0]))], N.T_I64) if e.callee == "strcat" else N.Lit(N.T_I64, 0)
            return N.Call("_um_c_copy", [e.args[0], start, text(e.args[1])], N.T_VOID)
        elif isinstance(e, N.Intrinsic) and e.name == "str_len" and buffer(e.args[0]):
            e.args = [text(e.args[0])]
        elif isinstance(e, N.MethodCall) and e.method == "format to" and len(e.args) in (2, 3) and isinstance(e.args[1], N.Lit) and str(e.args[1].value).startswith("text") and buffer(e.receiver):
            return text(e.receiver) if not e.args[0].value else N.MethodCall(text(e.receiver), e.method, e.args, e.ty)
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
    # Lower ``*p = val`` on struct-pointer parameters into field-by-field writes so callers observe the mutation.
    structs_by_name = {s.name: s for s in mod.structs}
    serial = 0
    for func in mod.functions:
        ref_structs = {p.name: p.ty for p in func.params if p.is_ref and p.ty.kind == "struct" and p.ty.name in structs_by_name}
        if not ref_structs:
            continue
        for block in _blocks(func.body):
            at = 0
            while at < len(block):
                st = block[at]
                if (isinstance(st, N.Assign) and isinstance(st.target, N.Var) and getattr(st.target, "deref", False)
                        and st.target.name in ref_structs):
                    ty = ref_structs[st.target.name]
                    sdef = structs_by_name[ty.name]
                    if sdef.fields and not sdef.bases:
                        serial += 1
                        tmp = f"_um_assign_{serial}"
                        writes = [
                            N.Assign(
                                N.FieldAccess(N.Var(st.target.name, ty), f.name, f.ty),
                                N.FieldAccess(N.Var(tmp, ty), f.name, f.ty),
                            )
                            for f in sdef.fields
                        ]
                        block[at:at + 1] = [N.Decl(tmp, ty, st.value), *writes]
                        at += len(writes) + 1
                        continue
                at += 1
    for name in sorted(used):
        made = infer_types(parse_python_to_uir(_C_HELPERS[name])).functions
        for f in made:
            for pi, p in enumerate(f.params):
                if p.ty.kind == "list":
                    p.ty, p.is_ref = N.t_list(N.T_I32), (pi == 0 and name in _C_HELPER_REF0)
                elif p.ty == N.T_BYTES:
                    p.is_ref = pi == 0 and name in _C_HELPER_REF0
            for n in walk(f.body):
                if isinstance(n, N.Intrinsic) and n.name == "str_len":
                    n.name = "str_utf16_len"   # ASCII only, so any length is right
                if isinstance(n, N.Var) and n.ty.kind == "list":
                    n.ty = N.t_list(N.T_I32)
                elif isinstance(n, N.ForEach) and n.iterable.ty.kind == "list":
                    n.var_ty = N.T_I32
                elif isinstance(n, N.Assign) and isinstance(n.target, N.Index):
                    n.target.ty = N.T_I32
                    n.value = N.Lit(N.T_I32, n.value.value) if isinstance(n.value, N.Lit) else N.Cast(n.value, N.T_I32)
        mod.functions[:0] = made
