"""Semantic model, multi-file module resolution, and lightweight type inference for Rust -> C/C++."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path

from .parser import (
    ConstDef,
    CrateFile,
    EnumDef,
    Expr,
    FnDef,
    ImplBlock,
    ModDef,
    Pattern,
    StructDef,
    TraitDef,
    TypeAlias,
    TypeRef,
    UseDef,
    parse_rust,
)

INT_SIGNED = ("i8", "i16", "i32", "i64", "isize")
INT_UNSIGNED = ("u8", "u16", "u32", "u64", "usize")
INT_TYPES = INT_SIGNED + INT_UNSIGNED
FLOAT_TYPES = ("f32", "f64")
SCALAR_TYPES = INT_TYPES + FLOAT_TYPES + ("bool", "char")


@dataclass(frozen=True)
class Ty:
    kind: str  # "i8".."usize","f32","f64","bool","char","unit","never","str","string","vec","option","result","map","set","tuple","array","struct","enum","unknown"
    name: str = ""
    args: tuple["Ty", ...] = ()
    length: int = 0

    def is_int(self) -> bool:
        return self.kind in INT_TYPES

    def is_signed(self) -> bool:
        return self.kind in INT_SIGNED

    def is_unsigned(self) -> bool:
        return self.kind in INT_UNSIGNED

    def is_float(self) -> bool:
        return self.kind in FLOAT_TYPES

    def is_str_like(self) -> bool:
        return self.kind in ("str", "string")

    def c_int_suffix(self) -> str:
        return self.kind if self.kind in INT_TYPES else "i64"


TY_I8 = Ty("i8")
TY_I16 = Ty("i16")
TY_I32 = Ty("i32")
TY_I64 = Ty("i64")
TY_ISIZE = Ty("isize")
TY_U8 = Ty("u8")
TY_U16 = Ty("u16")
TY_U32 = Ty("u32")
TY_U64 = Ty("u64")
TY_USIZE = Ty("usize")
TY_F32 = Ty("f32")
TY_F64 = Ty("f64")
TY_BOOL = Ty("bool")
TY_CHAR = Ty("char")
TY_UNIT = Ty("unit")
TY_NEVER = Ty("never")
TY_STR = Ty("str")
TY_STRING = Ty("string")
TY_UNKNOWN = Ty("unknown")


def resolve_type_ref(tref: TypeRef | None, aliases: dict[str, TypeRef], structs: dict[str, StructDef], enums: dict[str, EnumDef], depth: int = 0) -> Ty:
    if tref is None or depth > 12:
        return TY_UNKNOWN
    if tref.kind == "unit":
        return TY_UNIT
    if tref.kind == "never":
        return TY_NEVER
    if tref.kind == "infer":
        return TY_UNKNOWN
    if tref.kind == "ref":
        if tref.args:
            inner = tref.args[0]
            if inner.kind == "path" and inner.name == "str":
                return TY_STR
            if inner.kind == "slice":
                return Ty("vec", args=(resolve_type_ref(inner.args[0], aliases, structs, enums, depth + 1),))
            return resolve_type_ref(inner, aliases, structs, enums, depth + 1)
        return TY_UNKNOWN
    if tref.kind == "tuple":
        return Ty("tuple", args=tuple(resolve_type_ref(a, aliases, structs, enums, depth + 1) for a in tref.args))
    if tref.kind == "array":
        elem = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_UNKNOWN
        n = 0
        if isinstance(tref.length, Expr) and tref.length.kind == "int":
            n = int(tref.length.data["value"])
        return Ty("array", args=(elem,), length=n)
    if tref.kind == "slice":
        elem = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_UNKNOWN
        return Ty("vec", args=(elem,))
    if tref.kind == "path":
        raw = tref.name.split("::")[-1]
        if raw in aliases:
            return resolve_type_ref(aliases[raw], aliases, structs, enums, depth + 1)
        if raw in INT_TYPES or raw in FLOAT_TYPES or raw in ("bool", "char"):
            return Ty(raw)
        if raw == "i128":
            return TY_I64
        if raw == "u128":
            return TY_U64
        if raw == "str":
            return TY_STR
        if raw == "String":
            return TY_STRING
        if raw in ("ParseIntError", "ParseFloatError", "ParseBoolError"):
            return TY_STRING
        if raw == "VecDeque" and tref.args:
            return Ty("vec", args=(resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1),))
        if raw == "Vec":
            arg = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_I64
            return Ty("vec", args=(arg,))
        if raw == "Option":
            arg = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_I64
            return Ty("option", args=(arg,))
        if raw == "Formatter":
            return TY_STRING
        if raw == "Result" and not tref.args:   # fmt::Result
            return Ty("result", args=(TY_UNIT, TY_STRING))
        if raw == "Result":
            ok = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_I64
            err = resolve_type_ref(tref.args[1], aliases, structs, enums, depth + 1) if len(tref.args) > 1 else TY_STRING
            return Ty("result", args=(ok, err))
        if raw in ("HashMap", "BTreeMap"):
            k = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_STRING
            v = resolve_type_ref(tref.args[1], aliases, structs, enums, depth + 1) if len(tref.args) > 1 else TY_I64
            return Ty("map", name="sorted" if raw == "BTreeMap" else "", args=(k, v))
        if raw in ("HashSet", "BTreeSet"):
            k = resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_I64
            return Ty("set", args=(k,))
        if raw in ("Box", "Rc", "Arc", "RefCell", "Cell"):
            return resolve_type_ref(tref.args[0], aliases, structs, enums, depth + 1) if tref.args else TY_UNKNOWN
        if tref.name in structs or raw in structs:
            return Ty("struct", name=raw)
        if tref.name in enums or raw in enums:
            return Ty("enum", name=raw)
        return Ty("unknown", name=raw)
    return TY_UNKNOWN


@dataclass
class Program:
    source_files: list[str] = field(default_factory=list)
    structs: dict[str, StructDef] = field(default_factory=dict)
    enums: dict[str, EnumDef] = field(default_factory=dict)
    traits: dict[str, TraitDef] = field(default_factory=dict)
    aliases: dict[str, TypeRef] = field(default_factory=dict)
    consts: list[ConstDef] = field(default_factory=list)
    functions: dict[str, FnDef] = field(default_factory=dict)
    methods: dict[tuple[str, str], FnDef] = field(default_factory=dict)
    trait_impls: dict[str, list[str]] = field(default_factory=dict)
    uses: list[str] = field(default_factory=list)
    traps: dict[str, str] = field(default_factory=dict)

    def has_main(self) -> bool:
        return "main" in self.functions

    def resolve_ty(self, tref: TypeRef | None) -> Ty:
        return resolve_type_ref(tref, self.aliases, self.structs, self.enums)


def _flatten_items(crate: CrateFile, base_dir: Path | None, seen: set[Path], prog: Program, prefix: str = "") -> None:
    for item in crate.items:
        if isinstance(item, ModDef):
            sub_prefix = f"{prefix}{item.name}::"
            if item.items is not None:
                _flatten_items(CrateFile(crate.filename, item.items), base_dir, seen, prog, sub_prefix)
            elif base_dir is not None:
                cand1 = (base_dir / f"{item.name}.rs").resolve()
                cand2 = (base_dir / item.name / "mod.rs").resolve()
                target = cand1 if cand1.is_file() else (cand2 if cand2.is_file() else None)
                if target is not None and target not in seen:
                    seen.add(target)
                    prog.source_files.append(str(target))
                    sub = parse_rust(target.read_text(encoding="utf-8-sig"), str(target))
                    _flatten_items(sub, target.parent, seen, prog, sub_prefix)
        elif isinstance(item, UseDef):
            prog.uses.extend(item.paths)
            for path in item.paths:
                full, _, alias = path.partition(" as ")
                if alias and alias != "_":
                    prog.aliases[alias] = TypeRef("path", name=full)
        elif isinstance(item, StructDef):
            prog.structs[item.name] = item
        elif isinstance(item, EnumDef):
            prog.enums[item.name] = item
        elif isinstance(item, TraitDef):
            prog.traits[item.name] = item
        elif isinstance(item, TypeAlias):
            prog.aliases[item.name] = item.ty
        elif isinstance(item, ConstDef):
            prog.consts.append(item)
        elif isinstance(item, FnDef):
            key = item.name if not prefix or item.name not in prog.functions else f"{prefix}{item.name}"
            prog.functions[key] = item
            if prefix and item.name not in prog.functions:
                prog.functions[item.name] = item
            if prefix:
                prog.functions[f"{prefix}{item.name}"] = item
        elif isinstance(item, ImplBlock):
            tname = item.target.name.split("::")[-1]
            if item.trait_name:
                prog.trait_impls.setdefault(tname, []).append(item.trait_name.split("::")[-1])
            for m in item.methods:
                m_resolved = _subst_self_in_fn(m, tname)
                prog.methods[(tname, m_resolved.name)] = m_resolved


def _subst_self_ty(tref: TypeRef | None, tname: str) -> TypeRef | None:
    if tref is None:
        return None
    if tref.kind == "path" and tref.name == "Self":
        return replace(tref, name=tname, args=[_subst_self_ty(a, tname) for a in tref.args])
    if tref.args:
        return replace(tref, args=[_subst_self_ty(a, tname) for a in tref.args])
    return tref


def _name_self(node: object, tname: str) -> None:
    """Write the type's own name for ``Self`` everywhere in a body."""
    if isinstance(node, (list, tuple)):
        for x in node:
            _name_self(x, tname)
    elif isinstance(node, dict):
        for x in node.values():
            _name_self(x, tname)
    elif is_dataclass(node):
        if isinstance(node, Expr) and node.kind in ("path", "struct_lit"):
            holder, key = node.data, "name"
        elif isinstance(node, (TypeRef, Pattern)):
            holder, key = node.__dict__, "name"
        else:
            holder, key = {}, ""
        name = holder.get(key)
        if isinstance(name, str) and (name == "Self" or name.startswith("Self::")):
            holder[key] = tname + name[4:]
        for f in fields(node):
            _name_self(getattr(node, f.name), tname)


def _subst_self_in_fn(fn: FnDef, tname: str) -> FnDef:
    _name_self(fn.body, tname)
    new_params = [replace(p, ty=_subst_self_ty(p.ty, tname)) for p in fn.params]
    return replace(fn, params=new_params, ret_ty=_subst_self_ty(fn.ret_ty, tname))


def load_program(sources: list[Path]) -> Program:
    prog = Program()
    seen: set[Path] = set()
    for src in sources:
        p = Path(src).resolve()
        if p in seen:
            continue
        seen.add(p)
        prog.source_files.append(str(p))
        cf = parse_rust(p.read_text(encoding="utf-8-sig"), str(p))
        _flatten_items(cf, p.parent, seen, prog)
    for tname, traits in prog.trait_impls.items():   # what a type leaves to the trait
        for trait in traits:
            for m in getattr(prog.traits.get(trait), "methods", ()):
                if m.body is not None and (tname, m.name) not in prog.methods:
                    prog.methods[(tname, m.name)] = _subst_self_in_fn(deepcopy(m), tname)
    from .literals import settle_literals
    settle_literals(prog)
    return prog
