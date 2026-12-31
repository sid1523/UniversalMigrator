"""Gives every integer literal without a suffix the type that Rust infers for it.

``let mut total = 0;`` is an ``i64`` when an ``i64`` is added to it ten lines later. The emitters look at one
expression at a time and would make it an ``i32``, which overflows at another value. This pass unifies the types of a
whole function the way rustc does, and writes the result on the literal. A literal it cannot settle stays as it was.
"""
from __future__ import annotations

from typing import Any

from .parser import Block, Expr, FnDef, Pattern
from .types import INT_TYPES, Program, Ty

_LISTS = ("vec", "array")
_OPERAND = {"min", "max", "clamp", "abs_diff", "rem_euclid", "div_euclid"}
_KEEPS_TYPE = {"abs", "pow", "signum", "swap_bytes", "reverse_bits", "rotate_left", "rotate_right", "isqrt", "clone", "to_owned", "borrow", "borrow_mut",
               "as_ref", "as_mut", "iter", "iter_mut", "into_iter", "copied", "cloned", "rev", "skip", "take", "step_by", "filter", "skip_while",
               "take_while", "peekable", "to_vec", "as_slice", "by_ref", "chain", "inspect", "drain", "cycle", "collect", "get_mut_ref", "as_deref"}
_TAKES_ITEM = {"filter", "any", "all", "position", "skip_while", "take_while", "find", "for_each", "inspect", "retain", "filter_map", "flat_map", "map",
               "max_by_key", "min_by_key", "sort_by_key", "partition"}


class _Var:
    __slots__ = ("literal", "to")

    def __init__(self, literal: bool = False) -> None:
        self.to: Any = None
        self.literal = literal


class _T:
    __slots__ = ("args", "kind", "name")

    def __init__(self, kind: str, args: list[Any] | None = None, name: str = "") -> None:
        self.kind, self.args, self.name = kind, args or [], name


def _find(t: Any) -> Any:
    while isinstance(t, _Var) and t.to is not None:
        t = t.to
    return t


def _unify(a: Any, b: Any) -> None:
    a, b = _find(a), _find(b)
    if a is b:
        return
    if isinstance(b, _Var) and not isinstance(a, _Var):
        a, b = b, a
    if isinstance(a, _Var):
        if isinstance(b, _Var):
            b.literal = a.literal or b.literal
        elif a.literal and b.kind not in INT_TYPES:
            return
        a.to = b
    elif a.kind == b.kind or a.kind in _LISTS and b.kind in _LISTS:
        for x, y in zip(a.args, b.args):
            _unify(x, y)


class _Function:
    def __init__(self, prog: Program, literals: list[tuple[Expr, _Var]]) -> None:
        self.prog, self.literals = prog, literals
        self.scopes: list[dict[str, Any]] = [{}]
        self.result: Any = _Var()

    def term(self, ty: Ty, generics: dict[str, Any] | None = None) -> Any:
        if ty.kind == "unknown":
            return generics.setdefault(ty.name, _Var()) if generics is not None and ty.name else _Var()
        return _T(ty.kind, [self.term(a, generics) for a in ty.args], ty.name)

    def of(self, tref: Any, generics: dict[str, Any] | None = None) -> Any:
        return self.term(self.prog.resolve_ty(tref), generics)

    def lookup(self, name: str) -> Any:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        for const in self.prog.consts:
            if const.name == name.split("::")[-1]:
                return self.of(const.ty)
        parts = name.split("::")
        if len(parts) > 1 and parts[-2] in INT_TYPES:
            return _T(parts[-2])
        if len(parts) > 1 and parts[-2] in self.prog.enums:
            return _T("enum", name=parts[-2])
        return _T("option", [_Var()]) if name == "None" else _Var()

    # ---- patterns and blocks

    def bind(self, p: Pattern, t: Any) -> None:
        t = _find(t)
        if p.kind == "ident":
            self.scopes[-1][p.name] = t
        elif p.kind in ("ref", "or"):
            for sub in p.sub:
                self.bind(sub, t)
        elif p.kind == "tuple":
            if isinstance(t, _Var) and not p.rest:
                _unify(t, _T("tuple", [_Var() for _ in p.sub]))
                t = _find(t)
            known = isinstance(t, _T) and t.kind == "tuple" and len(t.args) == len(p.sub)
            for i, sub in enumerate(p.sub):
                self.bind(sub, t.args[i] if known else _Var())
        elif p.kind == "tuple_struct":
            for sub, part in zip(p.sub, self.parts(p.name, t, len(p.sub))):
                self.bind(sub, part)
        elif p.kind == "struct":
            types = self.fields(p.name)
            for name, sub in p.fields:
                self.bind(sub, types.get(name) or _Var())

    def parts(self, name: str, t: Any, count: int) -> list[Any]:
        """The types inside Some(..), Ok(..), a tuple struct or a variant."""
        t = _find(t)
        short = name.split("::")[-1]
        if short in ("Some", "Ok", "Err"):
            if isinstance(t, _Var):
                _unify(t, _T("option", [_Var()]) if short == "Some" else _T("result", [_Var(), _Var()]))
                t = _find(t)
            if isinstance(t, _T) and t.kind in ("option", "result") and t.args:
                return [t.args[-1] if short == "Err" else t.args[0]]
            return [_Var()]
        if short in self.prog.structs:
            return [self.of(f.ty) for f in self.prog.structs[short].fields]
        enum = self.prog.enums.get(name.split("::")[-2]) if "::" in name else None
        for variant in enum.variants if enum else []:
            if variant.name == short:
                return [self.of(x) for x in variant.tuple_types]
        return [_Var() for _ in range(count)]

    def fields(self, name: str) -> dict[str, Any]:
        parts, generics = name.split("::"), {}
        if parts[-1] in self.prog.structs:
            return {f.name: self.of(f.ty, generics) for f in self.prog.structs[parts[-1]].fields}
        enum = self.prog.enums.get(parts[-2]) if len(parts) > 1 else None
        for variant in enum.variants if enum else []:
            if variant.name == parts[-1]:
                return {f.name: self.of(f.ty, generics) for f in variant.struct_fields}
        return {}

    def block(self, b: Block | None) -> Any:
        if b is None:
            return _T("unit")
        self.scopes.append({})
        for st in b.stmts:
            d = st.data
            if st.kind == "let":
                declared = self.of(d["ty"]) if d["ty"] is not None else _Var()
                if d["init"] is not None:
                    _unify(declared, self.expr(d["init"]))
                if d.get("else"):
                    self.block(d["else"])
                self.bind(d["pattern"], declared)
            elif st.kind in ("expr", "semi"):
                self.expr(d["expr"])
        out = self.expr(b.tail) if b.tail is not None else _T("unit")
        self.scopes.pop()
        return out

    # ---- expressions

    def expr(self, e: Any) -> Any:
        if not isinstance(e, Expr):
            return _Var()
        handler = getattr(self, "_" + e.kind, None)
        if handler:
            return handler(e, e.data)
        for value in e.data.values():
            for child in value if isinstance(value, list) else [value]:
                self.expr(child) if isinstance(child, Expr) else self.block(child) if isinstance(child, Block) else None
        return _Var()

    def _int(self, e: Expr, d: dict) -> Any:
        if d.get("suffix"):
            return _T(d["suffix"])
        v = _Var(literal=True)
        self.literals.append((e, v))
        return v

    def _float(self, e: Expr, d: dict) -> Any:
        return _T(d["suffix"]) if d.get("suffix") else _T("f64")

    def _bool(self, e: Expr, d: dict) -> Any:
        return _T("bool")

    def _char(self, e: Expr, d: dict) -> Any:
        return _T("char")

    def _str(self, e: Expr, d: dict) -> Any:
        return _T("str")

    def _bytes(self, e: Expr, d: dict) -> Any:
        return _T("vec", [_T("u8")])

    def _path(self, e: Expr, d: dict) -> Any:
        return self.lookup(d["name"])

    def _ref(self, e: Expr, d: dict) -> Any:
        return self.expr(d["expr"])

    _deref = _ref

    def _cast(self, e: Expr, d: dict) -> Any:
        self.expr(d["expr"])
        return self.of(d["ty"])

    def _unop(self, e: Expr, d: dict) -> Any:
        return self.expr(d["expr"])

    def _binop(self, e: Expr, d: dict) -> Any:
        op, left, right = d["op"], self.expr(d["lhs"]), self.expr(d["rhs"])
        if op in ("&&", "||"):
            return _T("bool")
        if op in ("==", "!=", "<", "<=", ">", ">="):
            _unify(left, right)
            return _T("bool")
        if op not in ("<<", ">>"):
            for side in (_find(left), _find(right)):
                if isinstance(side, _T) and side.kind in ("struct", "enum"):   # an operator that the program defines
                    return _Var()
                if isinstance(side, _T) and side.kind in ("str", "string"):
                    return _T("string")
            _unify(left, right)
        return left

    def _assign(self, e: Expr, d: dict) -> Any:
        left, right = self.expr(d["lhs"]), self.expr(d["rhs"])
        if d["op"] not in ("<<=", ">>="):
            _unify(left, right)
        return _T("unit")

    def _field(self, e: Expr, d: dict) -> Any:
        t = _find(self.expr(d["obj"]))
        if isinstance(t, _T) and t.kind == "struct":
            return self.fields(t.name).get(d["name"]) or _Var()
        return _Var()

    def _tuple_field(self, e: Expr, d: dict) -> Any:
        t, i = _find(self.expr(d["obj"])), d["index"]
        if isinstance(t, _T) and t.kind == "tuple" and i < len(t.args):
            return t.args[i]
        if isinstance(t, _T) and t.kind == "struct" and i < len(self.prog.structs[t.name].fields):
            return self.of(self.prog.structs[t.name].fields[i].ty)
        return _Var()

    def _index(self, e: Expr, d: dict) -> Any:
        t, at = _find(self.expr(d["obj"])), self.expr(d["index"])
        if d["index"].kind == "range":
            _unify(at, _T("vec", [_T("usize")]))
            return t
        if isinstance(t, _T) and t.kind in _LISTS and t.args:
            _unify(at, _T("usize"))
            return t.args[0]
        if isinstance(t, _T) and t.kind == "map":
            _unify(at, t.args[0])
            return t.args[1]
        return _Var()

    def _tuple(self, e: Expr, d: dict) -> Any:
        return _T("tuple", [self.expr(x) for x in d["elems"]])

    def _array(self, e: Expr, d: dict) -> Any:
        item = _Var()
        for x in d["elems"]:
            _unify(item, self.expr(x))
        return _T("vec", [item])

    def _array_repeat(self, e: Expr, d: dict) -> Any:
        _unify(self.expr(d["count"]), _T("usize"))
        return _T("vec", [self.expr(d["value"])])

    def _range(self, e: Expr, d: dict) -> Any:
        item = _Var()
        for x in (d["start"], d["end"]):
            if x is not None:
                _unify(item, self.expr(x))
        return _T("vec", [item])

    def _struct_lit(self, e: Expr, d: dict) -> Any:
        types = self.fields(d["name"])
        for field in d["fields"]:
            value = self.expr(field[1])
            if field[0] in types:
                _unify(types[field[0]], value)
        if d.get("base") is not None:
            self.expr(d["base"])
        parts = d["name"].split("::")
        return _T("struct", name=parts[-1]) if parts[-1] in self.prog.structs else _T("enum", name=parts[-2]) if len(parts) > 1 else _Var()

    def _macro(self, e: Expr, d: dict) -> Any:
        name = d["name"]
        if name == "matches":
            self.expr(d["target"])
            return _T("bool")
        args = [self.expr(a) for a in d.get("args") or []]
        if name in ("vec", "vec_repeat"):
            item = _Var()
            for a in args[:1] if name == "vec_repeat" else args:
                _unify(item, a)
            if name == "vec_repeat":
                _unify(args[1], _T("usize"))
            return _T("vec", [item])
        if name in ("assert_eq", "assert_ne", "debug_assert_eq", "debug_assert_ne") and len(args) > 1:
            _unify(args[0], args[1])
        return _T("string") if name == "format" else _T("never") if name in ("panic", "unreachable", "todo", "unimplemented") else _T("unit")

    def called(self, fn: FnDef, args: list[Any]) -> Any:
        generics: dict[str, Any] = {}
        params = [p for p in fn.params if not p.is_self]
        for p, a in zip(params, args[len(args) - len(params):] if len(args) >= len(params) else args):
            _unify(self.of(p.ty, generics), a)
        return self.of(fn.ret_ty, generics) if fn.ret_ty is not None else _T("unit")

    def _call(self, e: Expr, d: dict) -> Any:
        args = [self.expr(a) for a in d["args"]]
        callee = d["callee"]
        if callee.kind != "path":
            self.expr(callee)
            return _Var()
        name = callee.data["name"]
        parts = name.split("::")
        short, owner = parts[-1], parts[-2] if len(parts) > 1 else ""
        if name == "Some" and args:
            return _T("option", args)
        if name in ("Ok", "Err") and args:
            return _T("result", [args[0], _Var()] if name == "Ok" else [_Var(), args[0]])
        if owner in ("Vec", "VecDeque") and short in ("new", "with_capacity"):
            for a in args:
                _unify(a, _T("usize"))
            return _T("vec", [_Var()])
        if owner in ("HashMap", "BTreeMap") and short == "new":
            return _T("map", [_Var(), _Var()])
        if owner in ("Box", "Rc", "Arc", "RefCell", "Cell") and short == "new" and args:
            return args[0]
        if owner in ("cmp", "mem") and short in ("max", "min", "swap", "replace") and len(args) == 2:
            _unify(args[0], args[1])
            return args[0]
        fn = self.prog.methods.get((owner, short)) if owner else None
        fn = fn or self.prog.functions.get(name) or (self.prog.functions.get(short) if not owner or owner not in self.prog.structs else None)
        if fn is not None:
            return self.called(fn, args)
        if short in self.prog.structs or owner in self.prog.enums:
            for a, part in zip(args, self.parts(name, _Var(), len(args))):
                _unify(part, a)
            return _T("struct", name=short) if short in self.prog.structs else _T("enum", name=owner)
        if owner in INT_TYPES and short in ("from", "pow", "max", "min"):
            return _T(owner)
        known = _find(self.lookup(name)) if not owner else None
        if isinstance(known, _T) and known.kind == "closure":
            for a, part in zip(args, known.args):
                _unify(part, a)
            return known.args[-1]
        return _Var()

    def _closure(self, e: Expr, d: dict, given: tuple[Any, ...] = ()) -> Any:
        self.scopes.append({})
        outer, self.result = self.result, self.of(d["ret_ty"]) if d["ret_ty"] is not None else _Var()
        params = []
        for i, p in enumerate(d["params"]):
            pattern, ty = (p.pattern, p.ty) if hasattr(p, "pattern") else p if isinstance(p, tuple) else (p, None)
            t = self.of(ty) if ty is not None else _Var()
            if i < len(given):
                _unify(t, given[i])
            params.append(t)
            self.bind(pattern, t)
        _unify(self.result, self.block(d["body"]) if isinstance(d["body"], Block) else self.expr(d["body"]))
        out, self.result = self.result, outer
        self.scopes.pop()
        return _T("closure", [*params, out])

    def _method(self, e: Expr, d: dict) -> Any:
        obj, name = _find(self.expr(d["obj"])), d["name"]
        kind = obj.kind if isinstance(obj, _T) else ""
        item = obj.args[0] if kind in (*_LISTS, "option", "set", "result") and obj.args else _T("tuple", list(obj.args)) if kind == "map" else _Var()
        args = []
        for a in d["args"]:
            if a.kind != "closure":
                args.append(self.expr(a))
            elif name == "fold" and args:
                made = self._closure(a, a.data, (args[0], item))
                _unify(args[0], made.args[-1])
                args.append(made)
            else:
                both = (item, item) if name.startswith("sort") or name in ("max_by", "min_by", "reduce") else (item,) if name in _TAKES_ITEM or kind in ("option", "result") else ()
                args.append(self._closure(a, a.data, both))
        if kind in ("struct", "enum") and (fn := self.prog.methods.get((obj.name, name))):
            return self.called(fn, args)
        integer = kind in INT_TYPES or isinstance(obj, _Var) and obj.literal
        if name in _OPERAND and args and integer or name.startswith(("wrapping_", "saturating_", "checked_", "overflowing_")):
            for a in args:
                _unify(a, _T("u32") if name.endswith(("_pow", "_shl", "_shr")) else obj)
            return _T("option", [obj]) if name.startswith("checked_") else _T("tuple", [obj, _T("bool")]) if name.startswith("overflowing_") else obj
        if name in ("pow", "rotate_left", "rotate_right") and args and integer:
            _unify(args[0], _T("u32"))
            return obj
        if name in ("len", "count", "capacity"):
            return _T("usize")
        if name in ("any", "all", "is_empty", "is_some", "is_none", "is_ok", "is_err", "starts_with", "ends_with"):
            return _T("bool")
        if name in ("chars", "bytes"):
            return _T("vec", [_T("char" if name == "chars" else "u8")])
        if name in ("skip", "take", "step_by") and args:
            _unify(args[0], _T("usize"))
            return obj
        if kind in _LISTS:
            return self.on_list(name, obj, item, args)
        if kind == "map":
            key, value = obj.args
            if name in ("insert", "get", "get_mut", "remove", "contains_key", "entry") and args:
                _unify(args[0], key)
            if name == "insert" and len(args) > 1:
                _unify(args[1], value)
            if name in ("insert", "get", "get_mut", "remove"):
                return _T("option", [value])
            if name in ("keys", "values", "into_values", "into_keys", "values_mut"):
                return _T("vec", [key if "keys" in name else value])
            if name == "entry":
                return _T("entry", [value])
            if name in ("iter", "into_iter", "iter_mut", "drain"):
                return _T("vec", [item])
            return obj if name in _KEEPS_TYPE else _Var()
        if kind == "entry":
            if name == "or_insert" and args:
                _unify(args[0], obj.args[0])
            return obj if name == "and_modify" else obj.args[0]
        if kind in ("option", "result"):
            if name in ("unwrap_or", "or_else_value") and args:
                _unify(args[0], item)
            if name in ("unwrap", "expect", "unwrap_or", "unwrap_or_default", "unwrap_or_else"):
                if name == "unwrap_or_else":
                    _unify(item, args[0].args[-1] if args and isinstance(args[0], _T) and args[0].args else item)
                return item
            if name in ("map", "and_then") and args and isinstance(args[0], _T) and args[0].kind == "closure":
                made = args[0].args[-1]
                return made if name == "and_then" else _T(kind, [made, *obj.args[1:]])
            if name in ("ok", "ok_or", "ok_or_else"):
                return _T("option", [item]) if name == "ok" else _T("result", [item, _Var()])
            return obj if name in (*_KEEPS_TYPE, "or", "filter", "map_err") else _Var()
        return obj if name in _KEEPS_TYPE and name != "collect" else _Var()

    def on_list(self, name: str, obj: Any, item: Any, args: list[Any]) -> Any:
        if name in ("push", "push_back", "push_front", "contains", "fill", "binary_search") and args:
            _unify(args[0], item)
            return _T("bool") if name == "contains" else _Var()
        if name == "insert" and len(args) > 1:
            _unify(args[0], _T("usize"))
            _unify(args[1], item)
            return _T("unit")
        if name in ("get", "get_mut", "remove", "swap_remove", "truncate", "nth", "split_at", "swap", "windows", "chunks") and args:
            for a in args:
                if not (isinstance(_find(a), _T) and _find(a).kind == "vec"):
                    _unify(a, _T("usize"))
            if name in ("windows", "chunks"):
                return _T("vec", [obj])
            return item if name in ("remove", "swap_remove") else _T("option", [item]) if name in ("get", "get_mut", "nth") else _Var()
        if name in ("extend", "extend_from_slice", "append", "chain") and args:
            _unify(args[0], obj)
            return obj
        if name in ("pop", "pop_front", "pop_back", "first", "last", "front", "back", "max", "min", "next", "find", "peek", "next_back", "max_by_key", "min_by_key", "max_by", "min_by"):
            return _T("option", [item])
        if name == "resize" and len(args) > 1:
            _unify(args[0], _T("usize"))
            _unify(args[1], item)
            return _T("unit")
        if name in ("sum", "product"):
            return item
        if name == "fold" and args:
            return args[0]
        if name == "position":
            return _T("option", [_T("usize")])
        if name == "enumerate":
            return _T("vec", [_T("tuple", [_T("usize"), item])])
        if name == "zip" and args:
            other = _find(args[0])
            return _T("vec", [_T("tuple", [item, other.args[0] if isinstance(other, _T) and other.kind in _LISTS else _Var()])])
        if name == "map" and args and isinstance(args[0], _T) and args[0].kind == "closure":
            return _T("vec", [args[0].args[-1]])
        return obj if name in _KEEPS_TYPE else _Var()

    def _try(self, e: Expr, d: dict) -> Any:
        t = _find(self.expr(d["expr"]))
        return t.args[0] if isinstance(t, _T) and t.kind in ("option", "result") and t.args else _Var()

    def _block(self, e: Expr, d: dict) -> Any:
        return self.block(d["block"])

    def joined(self, results: list[Any]) -> Any:
        out = _Var()
        for t in results:
            if not (isinstance(_find(t), _T) and _find(t).kind in ("unit", "never")):
                _unify(out, t)
        return out

    def _if(self, e: Expr, d: dict) -> Any:
        self.expr(d["cond"])
        return self.joined([self.block(d["then"]), self.expr(d["else"]) if d["else"] is not None else _T("unit")])

    def _if_let(self, e: Expr, d: dict) -> Any:
        self.scopes.append({})
        self.bind(d["pattern"], self.expr(d["scrut"]))
        then = self.block(d["then"])
        self.scopes.pop()
        return self.joined([then, self.expr(d["else"]) if d["else"] is not None else _T("unit")])

    def _match(self, e: Expr, d: dict) -> Any:
        scrut, results = self.expr(d["scrut"]), []
        for arm in d["arms"]:
            self.scopes.append({})
            self.bind(arm.pattern, scrut)
            if arm.guard is not None:
                self.expr(arm.guard)
            results.append(self.expr(arm.body))
            self.scopes.pop()
        return self.joined(results)

    def _while(self, e: Expr, d: dict) -> Any:
        self.expr(d["cond"])
        self.block(d["body"])
        return _T("unit")

    def _while_let(self, e: Expr, d: dict) -> Any:
        self.scopes.append({})
        self.bind(d["pattern"], self.expr(d["scrut"]))
        self.block(d["body"])
        self.scopes.pop()
        return _T("unit")

    def _loop(self, e: Expr, d: dict) -> Any:
        self.block(d["body"])
        return _Var()

    def _for(self, e: Expr, d: dict) -> Any:
        t = _find(self.expr(d["iter"]))
        self.scopes.append({})
        known = isinstance(t, _T)
        self.bind(d["pattern"], t.args[0] if known and t.kind in (*_LISTS, "set") and t.args else _T("tuple", list(t.args)) if known and t.kind == "map" else _Var())
        self.block(d["body"])
        self.scopes.pop()
        return _T("unit")

    def _return(self, e: Expr, d: dict) -> Any:
        if d["value"] is not None:
            _unify(self.result, self.expr(d["value"]))
        return _T("never")

    def _break(self, e: Expr, d: dict) -> Any:
        self.expr(d["value"])
        return _T("never")

    def _continue(self, e: Expr, d: dict) -> Any:
        return _T("never")


def settle_literals(prog: Program) -> None:
    """Writes the inferred type on every integer literal of the program."""
    done: set[int] = set()
    bodies = [(fn, "") for fn in prog.functions.values()] + [(fn, owner) for (owner, _), fn in prog.methods.items()]
    for fn, owner in bodies:
        if fn.body is None or id(fn.body) in done:
            continue
        done.add(id(fn.body))
        literals: list[tuple[Expr, _Var]] = []
        f = _Function(prog, literals)
        if owner:
            f.scopes[0]["self"] = _T("struct" if owner in prog.structs else "enum", name=owner)
        for p in fn.params:
            if not p.is_self:
                f.bind(p.pattern, f.of(p.ty))
        f.result = f.of(fn.ret_ty) if fn.ret_ty is not None else _T("unit")
        _unify(f.result, f.block(fn.body))
        _write(literals)
    for const in prog.consts:
        literals = []
        f = _Function(prog, literals)
        _unify(f.of(const.ty), f.expr(const.value))
        _write(literals)


def _write(literals: list[tuple[Expr, _Var]]) -> None:
    for e, v in literals:
        t = _find(v)
        if isinstance(t, _T) and t.kind in INT_TYPES:
            e.data["suffix"] = t.kind
