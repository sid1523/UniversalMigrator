"""Collect bounded C translation units, resolve calls and emit one safe Rust crate."""
import hashlib
import re
from pathlib import Path

from pycparser import c_ast as c
from pycparser import c_parser

from universal_migrator.io import read_regular
from universal_migrator.uir.artifacts import check_path
from universal_migrator.uir.frontends.c_preproc import CPreprocessor

from .lower import Function, walk
from .types import (
    StructDef,
    StructField,
    arguments,
    byte_string,
    const_int,
    default_expr,
    floating,
    integer,
    is_float,
    is_struct,
    kind,
    literal,
    reject,
    rust_ident,
    rust_type,
    struct_name,
)

_PRELUDE = (
    "typedef unsigned long long size_t; typedef signed char int8_t; typedef unsigned char uint8_t; "
    "typedef short int16_t; typedef unsigned short uint16_t; typedef int int32_t; "
    "typedef unsigned int uint32_t; typedef long long int64_t; typedef unsigned long long uint64_t; "
    "typedef _Bool bool; typedef long long ptrdiff_t; typedef long long ssize_t; "
    "typedef long long intptr_t; typedef unsigned long long uintptr_t;\n"
)
_HEADERS = {
    "assert.h", "ctype.h", "limits.h", "math.h", "stdbool.h",
    "stddef.h", "stdint.h", "stdio.h", "stdlib.h", "string.h",
}
_HEADER_MACROS = {
    "stdbool.h": {"true": "1", "false": "0"},
    "stdio.h": {"EOF": "(-1)"},
    "limits.h": {
        "CHAR_BIT": "8",
        "INT_MAX": "2147483647", "INT_MIN": "(-2147483647-1)",
        "UINT_MAX": "4294967295U",
        "SHRT_MAX": "32767", "SHRT_MIN": "(-32768)", "USHRT_MAX": "65535U",
        "SCHAR_MAX": "127", "SCHAR_MIN": "(-128)", "UCHAR_MAX": "255U",
        "LLONG_MAX": "9223372036854775807LL", "LLONG_MIN": "(-9223372036854775807LL-1)",
        "ULLONG_MAX": "18446744073709551615ULL",
    },
    "stdint.h": {
        "INT8_MAX": "127", "INT8_MIN": "(-128)", "UINT8_MAX": "255U",
        "INT16_MAX": "32767", "INT16_MIN": "(-32768)", "UINT16_MAX": "65535U",
        "INT32_MAX": "2147483647", "INT32_MIN": "(-2147483647-1)", "UINT32_MAX": "4294967295U",
        "INT64_MAX": "9223372036854775807LL", "INT64_MIN": "(-9223372036854775807LL-1)",
        "UINT64_MAX": "18446744073709551615ULL", "SIZE_MAX": "18446744073709551615ULL",
    },
    "math.h": {
        "M_PI": "3.14159265358979323846",
        "M_E": "2.7182818284590452354",
        "M_SQRT2": "1.41421356237309504880",
        "M_LN2": "0.69314718055994530942",
        "M_LN10": "2.30258509299404568402",
    },
}
_RESERVED = {
    "self", "Self", "super", "crate", "_", "c_main",
    "memcpy", "memmove", "memcmp", "memset", "memchr",
    "strlen", "strnlen", "strcmp", "strncmp", "strchr", "strrchr",
    "strcpy", "strncpy", "strcat", "strncat", "strstr", "strspn", "strcspn", "strpbrk",
    "printf", "puts", "putchar", "snprintf", "sprintf",
    "malloc", "calloc", "realloc", "free", "abs", "llabs",
    "atoi", "atoll", "atof", "strtol", "strtoll", "strtoul", "strtoull",
}


class Preprocessor(CPreprocessor):
    def _handle_include(self, arg, current_file, depth):
        if arg.startswith("<"):
            if not arg.endswith(">") or arg[1:-1] not in _HEADERS:
                raise ValueError(f"unsupported system header {arg}")
            for macro, body in _HEADER_MACROS.get(arg[1:-1], {}).items():
                self.obj_macros.setdefault(macro, body)
            return ""
        if not arg.startswith('"'):
            raise ValueError("include paths must be literal")
        return super()._handle_include(arg, current_file, depth)


def sources(paths):
    found = {}
    for raw in paths:
        path = check_path(Path(raw))
        entries = path.glob("*.c") if path.is_dir() else [path]
        for entry in entries:
            if entry.suffix != ".c":
                raise ValueError(f"expected a C translation unit: {entry.name}")
            found[check_path(entry)] = None
            if len(found) > 128:
                raise ValueError("more than 128 C translation units")
    if not found:
        raise ValueError("no C sources found")
    return sorted(found)


def signature(decl, *, typedefs, structs, enums):
    ret = kind(decl.type.type, typedefs=typedefs, structs=structs, enums=enums)
    params = [kind(p.type, typedefs=typedefs, structs=structs, enums=enums) for p in arguments(
        decl, typedefs=typedefs, structs=structs, enums=enums
    )]
    if ret.endswith("*") or "()" in params:
        reject(decl, "unsupported function signature")
    return ret, params


def _emit_struct_def(sdef):
    fields = []
    defaults = []
    for f in sdef.fields:
        rty = "u8" if (f.array_len is not None and f.ty in ("i8", "u8")) else rust_type(f.ty)
        fname = rust_ident(f.name)
        if f.array_len is not None:
            fields.append(f"    pub {fname}: [{rty}; {f.array_len}],")
            defaults.append(f"            {fname}: [{default_expr(rty)}; {f.array_len}],")
        else:
            fields.append(f"    pub {fname}: {rty},")
            defaults.append(f"            {fname}: {default_expr(rty)},")
    name = rust_ident(sdef.name)
    return "\n".join([
        "#[derive(Clone, Copy, Debug, PartialEq)]",
        f"pub struct {name} {{",
        *fields,
        "}",
        f"impl Default for {name} {{",
        "    fn default() -> Self {",
        "        Self {",
        *defaults,
        "        }",
        "    }",
        "}",
    ])


def _register_struct(node, name, structs, typedefs, enums, enum_names, parts):
    if node.decls is None:
        return
    if name in structs:
        return
    fields = []
    seen = set()
    for fdecl in node.decls:
        if not isinstance(fdecl, c.Decl) or not fdecl.name or fdecl.name in seen:
            reject(fdecl, "invalid or duplicate struct field")
        seen.add(fdecl.name)
        if isinstance(fdecl.type, c.ArrayDecl):
            if fdecl.type.dim is None:
                reject(fdecl, "flexible array member is not supported")
            arr_len = const_int(fdecl.type.dim, enums)
            if arr_len <= 0 or arr_len > 65536:
                reject(fdecl, "struct array field length out of range")
            fty = kind(fdecl.type.type, typedefs=typedefs, structs=structs, enums=enum_names)
            if fty.endswith("*") or fty == "()":
                reject(fdecl, "pointer or void struct fields are not supported")
            fields.append(StructField(fdecl.name, fty, arr_len))
        else:
            fty = kind(fdecl.type, typedefs=typedefs, structs=structs, enums=enum_names)
            if fty.endswith("*") or fty == "()":
                reject(fdecl, "pointer or void struct fields are not supported")
            fields.append(StructField(fdecl.name, fty, None))
    sdef = StructDef(name, tuple(fields))
    structs[name] = sdef
    parts.append(_emit_struct_def(sdef))


def _register_enum(node, enum_name, enums, enum_names, consts, parts):
    if enum_name:
        enum_names.add(enum_name)
    if node.values is None:
        return
    next_val = 0
    for item in node.values.enumerators:
        if item.name in enums:
            reject(item, f"duplicate enum constant {item.name}")
        val = const_int(item.value, enums, consts) if item.value is not None else next_val
        enums[item.name] = val
        next_val = val + 1
        parts.append(f"pub const {rust_ident(item.name)}: i32 = {val};")


def _const_scalar_expr(node, ty, enums, consts):
    if isinstance(node, c.Constant) and node.type in ("float", "double"):
        return floating(node).cast(ty)
    if is_float(ty):
        if isinstance(node, c.UnaryOp) and node.op == "-" and isinstance(node.expr, c.Constant):
            inner = floating(node.expr) if node.expr.type in ("float", "double") else integer(node.expr)
            return f"(-{inner.cast(ty)})"
        return f"({const_int(node, enums, consts)} as {ty})"
    val = const_int(node, enums, consts)
    if ty == "bool":
        return "true" if val else "false"
    return f"({val}i64 as {ty})" if val < 0 and ty.startswith("u") else f"{val}{ty}"


def _const_struct_expr(node, sdef, structs, enums, consts):
    if not isinstance(node, c.InitList):
        reject(node, "struct table initializer requires braces")
    values = {}
    idx = 0
    for item in node.exprs:
        if isinstance(item, c.NamedInitializer):
            if len(item.name) != 1 or not isinstance(item.name[0], c.ID):
                reject(item, "unsupported nested designated initializer")
            fname = item.name[0].name
            f = sdef.field(fname)
            if f is None:
                reject(item, f"unknown field {fname} in {sdef.name}")
            expr = item.expr
        else:
            if idx >= len(sdef.fields):
                reject(item, f"excess initializer for struct {sdef.name}")
            f = sdef.fields[idx]
            idx += 1
            expr = item
        if f.array_len is not None:
            if isinstance(expr, c.Constant) and expr.type == "string" and f.ty in ("i8", "u8"):
                raw = literal(expr)
                if len(raw) > f.array_len:
                    reject(expr, "string initializer exceeds field length")
                arr = [f"{b}u8" for b in raw]
                arr.extend(["0u8"] * (f.array_len - len(arr)))
                values[f.name] = "[" + ", ".join(arr) + "]"
            elif isinstance(expr, c.InitList):
                rty = "u8" if f.ty in ("i8", "u8") else f.ty
                elems = [_const_scalar_expr(e, rty, enums, consts) for e in expr.exprs]
                if len(elems) > f.array_len:
                    reject(expr, "excess array field initializer")
                elems.extend([default_expr(rty)] * (f.array_len - len(elems)))
                values[f.name] = "[" + ", ".join(elems) + "]"
            else:
                reject(expr, "array field requires brace or string initializer")
        elif is_struct(f.ty):
            values[f.name] = _const_struct_expr(expr, structs[struct_name(f.ty)], structs, enums, consts)
        else:
            values[f.name] = _const_scalar_expr(expr, f.ty, enums, consts)
    parts = []
    for f in sdef.fields:
        fallback = default_expr(f.ty) if f.array_len is None else f"[{default_expr('u8' if f.ty in ('i8', 'u8') else f.ty)}; {f.array_len}]"
        parts.append(f"{rust_ident(f.name)}: {values.get(f.name, fallback)}")
    return f"{rust_ident(sdef.name)} {{ " + ", ".join(parts) + " }"


def table(decl, *, typedefs, structs, enums, enum_names, consts):
    # Static const scalar: `static const int N = 16;`
    if not isinstance(decl.type, c.ArrayDecl):
        if "static" in decl.storage and "const" in decl.quals and decl.init is not None:
            ty = kind(decl.type, typedefs=typedefs, structs=structs, enums=enum_names)
            if ty.endswith("*") or is_struct(ty) or ty == "()":
                reject(decl, "only static const scalar or lookup tables are supported at file scope")
            if is_float(ty):
                text = f"const {rust_ident(decl.name)}: {ty} = {_const_scalar_expr(decl.init, ty, enums, consts)};"
                return ("const", (ty, 0)), text
            val = const_int(decl.init, enums, consts)
            consts[decl.name] = (ty, val)
            rval = _const_scalar_expr(decl.init, ty, enums, consts)
            text = f"const {rust_ident(decl.name)}: {ty} = {rval};"
            return ("const", (ty, val)), text
        reject(decl, "only static lookup tables and static const scalars are supported at file scope")

    if "static" not in decl.storage or decl.init is None:
        reject(decl, "only static lookup tables are supported at file scope")
    # Static const char name[] = "...";
    if isinstance(decl.init, c.Constant) and decl.init.type == "string":
        ty = kind(decl.type.type, typedefs=typedefs, structs=structs, enums=enum_names)
        if ty not in ("i8", "u8"):
            reject(decl, "string table must have char element type")
        raw = literal(decl.init) + b"\0"
        dim = decl.type.dim
        size = const_int(dim, enums, consts) if dim else len(raw)
        if size < len(raw) - 1:
            reject(decl, "table length shorter than string initializer")
        padded = list(raw) + [0] * max(0, size - len(raw))
        padded = padded[:size]
        entries = [f"{b}u8" for b in padded]
        name = f"table_{decl.name}"
        text = f"static {name}: [u8; {len(entries)}] = [" + ", ".join(entries) + "];"
        return ("table", (name, ty + "*")), text

    if not isinstance(decl.init, c.InitList):
        reject(decl, "lookup table requires brace initializer")
    ty = kind(decl.type.type, typedefs=typedefs, structs=structs, enums=enum_names)
    if ty.endswith("*"):
        if ty[:-1] not in ("i8", "u8"):
            reject(decl, "only byte-string pointer lookup tables are supported")
        entries = [byte_string(literal(s)) for s in decl.init.exprs]
        rust_elem = "&[u8]"
    elif is_struct(ty):
        if "const" not in decl.quals:
            reject(decl, "struct lookup tables require const storage")
        sdef = structs[struct_name(ty)]
        entries = [_const_struct_expr(v, sdef, structs, enums, consts) for v in decl.init.exprs]
        rust_elem = rust_type(ty)
    else:
        if "const" not in decl.quals:
            reject(decl, "numeric lookup tables require const storage")
        entries = [_const_scalar_expr(v, ty, enums, consts) for v in decl.init.exprs]
        rust_elem = ty
    dim = decl.type.dim
    if dim:
        expected = const_int(dim, enums, consts)
        if expected < len(entries):
            reject(decl, "table length does not match initializers")
        if expected > len(entries):
            fill = default_expr(ty) if not ty.endswith("*") else 'b"\\0"'
            entries.extend([fill] * (expected - len(entries)))
    name = f"table_{decl.name}"
    text = f"static {name}: [{rust_elem}; {len(entries)}] = [\n    " + ",\n    ".join(entries) + ",\n];"
    return ("table", (name, ty)), text


_MUTATING_LIBC = {
    "memcpy": (0,), "memmove": (0,), "memset": (0,),
    "strcpy": (0,), "strncpy": (0,), "strcat": (0,), "strncat": (0,),
    "snprintf": (0,), "sprintf": (0,),
}


def _analyze_params(definitions, signatures, structs, typedefs, enums):
    """Fixed-point analysis for pointer parameter mutability and single-struct vs slice mode."""
    writes = {name: set() for name in definitions}
    indexed = {name: set() for name in definitions}
    param_info = {}
    for name, defn in definitions.items():
        _, types = signatures[name]
        args = arguments(defn.decl, typedefs=typedefs, structs=structs, enums=enums)
        param_info[name] = [(a.name, ty, "const" in a.quals) for a, ty in zip(args, types)]

    changed = True
    iters = 0
    limit = len(definitions) * 3 + 4
    while changed and iters < limit:
        changed = False
        iters += 1
        for name, defn in definitions.items():
            infos = param_info[name]
            ptrs = {pname: idx for idx, (pname, ty, _) in enumerate(infos) if ty.endswith("*")}
            if not ptrs:
                continue
            # Local alias tracking: local_ptr -> param_name
            origin = {pname: pname for pname in ptrs}
            for node in walk(defn.body):
                if isinstance(node, c.Decl) and node.init is not None and isinstance(node.init, c.ID):
                    if node.init.name in origin and isinstance(node.type, c.PtrDecl):
                        origin[node.name] = origin[node.init.name]
                elif isinstance(node, c.Assignment):
                    lv = node.lvalue
                    if isinstance(lv, c.ID) and lv.name in origin:
                        if node.op == "=" and isinstance(node.rvalue, c.ID) and node.rvalue.name in origin:
                            origin[lv.name] = origin[node.rvalue.name]
                        elif node.op in ("+=", "-="):
                            pidx = ptrs[origin[lv.name]]
                            if pidx not in indexed[name]:
                                indexed[name].add(pidx); changed = True
                    elif isinstance(lv, c.ArrayRef) and isinstance(lv.name, c.ID) and lv.name.name in origin:
                        pidx = ptrs[origin[lv.name.name]]
                        if pidx not in writes[name]:
                            writes[name].add(pidx); changed = True
                        if pidx not in indexed[name]:
                            indexed[name].add(pidx); changed = True
                    elif isinstance(lv, c.UnaryOp) and lv.op == "*":
                        inner = lv.expr
                        if isinstance(inner, c.UnaryOp) and inner.op in ("p++", "p--", "++", "--"):
                            inner = inner.expr
                        if isinstance(inner, c.ID) and inner.name in origin:
                            pidx = ptrs[origin[inner.name]]
                            if pidx not in writes[name]:
                                writes[name].add(pidx); changed = True
                        elif isinstance(inner, c.BinaryOp) and isinstance(inner.left, c.ID) and inner.left.name in origin:
                            pidx = ptrs[origin[inner.left.name]]
                            if pidx not in writes[name]:
                                writes[name].add(pidx); changed = True
                            if pidx not in indexed[name]:
                                indexed[name].add(pidx); changed = True
                    elif isinstance(lv, c.StructRef):
                        base = lv.name
                        while isinstance(base, (c.StructRef, c.ArrayRef)):
                            base = base.name
                        if isinstance(base, c.ID) and base.name in origin:
                            pidx = ptrs[origin[base.name]]
                            if pidx not in writes[name]:
                                writes[name].add(pidx); changed = True
                    elif isinstance(lv, c.ArrayRef):
                        base = lv.name
                        while isinstance(base, (c.StructRef, c.ArrayRef)):
                            base = base.name
                        if isinstance(base, c.ID) and base.name in origin:
                            pidx = ptrs[origin[base.name]]
                            if pidx not in writes[name]:
                                writes[name].add(pidx); changed = True
                elif isinstance(node, c.ArrayRef) and isinstance(node.name, c.ID) and node.name.name in origin:
                    pidx = ptrs[origin[node.name.name]]
                    if pidx not in indexed[name]:
                        indexed[name].add(pidx); changed = True
                elif isinstance(node, c.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
                    if isinstance(node.expr, c.ID) and node.expr.name in origin:
                        pidx = ptrs[origin[node.expr.name]]
                        if pidx not in indexed[name]:
                            indexed[name].add(pidx); changed = True
                    elif isinstance(node.expr, c.StructRef):
                        base = node.expr.name
                        while isinstance(base, (c.StructRef, c.ArrayRef)):
                            base = base.name
                        if isinstance(base, c.ID) and base.name in origin:
                            pidx = ptrs[origin[base.name]]
                            if pidx not in writes[name]:
                                writes[name].add(pidx); changed = True
                elif isinstance(node, c.BinaryOp) and node.op in ("+", "-", "==", "!="):
                    for side in (node.left, node.right):
                        if isinstance(side, c.ID) and side.name in origin:
                            pidx = ptrs[origin[side.name]]
                            if pidx not in indexed[name]:
                                indexed[name].add(pidx); changed = True
                elif isinstance(node, c.FuncCall) and isinstance(node.name, c.ID):
                    callee = node.name.name
                    cargs = node.args.exprs if node.args else []
                    if callee in _MUTATING_LIBC:
                        for cidx in _MUTATING_LIBC[callee]:
                            if cidx < len(cargs):
                                target = _root_id(cargs[cidx])
                                if target in origin:
                                    pidx = ptrs[origin[target]]
                                    if pidx not in writes[name]:
                                        writes[name].add(pidx); changed = True
                                    if pidx not in indexed[name]:
                                        indexed[name].add(pidx); changed = True
                    elif callee in definitions:
                        for cidx, carg in enumerate(cargs):
                            target = _root_id(carg)
                            if target in origin:
                                pidx = ptrs[origin[target]]
                                if cidx in writes[callee] and pidx not in writes[name]:
                                    writes[name].add(pidx); changed = True
                                if cidx in indexed[callee] and pidx not in indexed[name]:
                                    indexed[name].add(pidx); changed = True

    # Single-struct reference when a struct pointer param is never indexed/offset/NULL-compared.
    single_params = {}
    for name, infos in param_info.items():
        s = set()
        for idx, (_, ty, _) in enumerate(infos):
            if ty.endswith("*") and is_struct(ty[:-1]) and idx not in indexed[name]:
                s.add(idx)
        single_params[name] = s
    return writes, single_params


def _root_id(expr):
    if isinstance(expr, c.ID):
        return expr.name
    if isinstance(expr, c.Cast):
        return _root_id(expr.expr)
    if isinstance(expr, c.UnaryOp) and expr.op in ("&", "p++", "p--", "++", "--"):
        return _root_id(expr.expr)
    if isinstance(expr, c.BinaryOp) and expr.op in ("+", "-"):
        return _root_id(expr.left)
    if isinstance(expr, c.ArrayRef):
        return _root_id(expr.name)
    if isinstance(expr, c.StructRef):
        return _root_id(expr.name)
    return None


def translate(paths, tests=(), *, c_abi=False, frontend="auto", compile_commands=None):
    files = sources(paths)
    drivers = sources(tests) if tests else []
    if set(drivers).intersection(files):
        raise ValueError("test sources must be separate from library sources")
    roots = sorted({path.parent for path in files})
    import shutil as _shutil
    if frontend == "auto":
        active_frontend = "clang" if _shutil.which("clang") else "pycparser"
    elif frontend in ("clang", "pycparser"):
        active_frontend = frontend
    else:
        raise ValueError(f"unsupported frontend {frontend!r}; expected auto, clang, or pycparser")
    cc_flags = {}
    if compile_commands is not None:
        from .clang_frontend import load_compile_commands
        cc_flags = load_compile_commands(Path(compile_commands))
    hashes = {}
    remaining = 16 * 1024 * 1024

    def read(path):
        nonlocal remaining
        data = read_regular(path, min(remaining, 2 * 1024 * 1024))
        remaining -= len(data)
        digest = hashlib.sha256(data).hexdigest()
        if hashes.setdefault(path, digest) != digest:
            raise ValueError(f"input changed: {path.name}")
        return data.decode("utf-8-sig")

    declarations, definitions, tables = {}, {}, {}
    typedefs, structs, enums, enum_names, consts = {}, {}, {}, set(), {}
    header = "#![forbid(unsafe_code)]\n#![allow(unused, non_snake_case, non_upper_case_globals, unreachable_code)]"
    parts = [header]
    test_parts = [header, "use migrated::*;"]
    owners = {}
    expanded = 0
    for path in files + drivers:
        if active_frontend == "clang":
            from .clang_frontend import parse_c_with_clang
            read(path)
            unit = parse_c_with_clang(path, include_dirs=roots, extra_flags=cc_flags.get(path.resolve(), ()))
        else:
            source = Preprocessor(include_dirs=roots, read_include=read).process(read(path), path)
            expanded += len(source.encode())
            if expanded > 16 * 1024 * 1024:
                raise ValueError("expanded project exceeds 16 MiB")
            try:
                unit = c_parser.CParser().parse(_PRELUDE + source, filename=path.name)
            except c_parser.ParseError as exc:
                raise ValueError(str(exc)) from exc
        target_parts = test_parts if path in drivers else parts
        for entry in unit.ext:
            if isinstance(entry, c.Typedef) and entry.coord.line == 1:
                continue
            if isinstance(entry, c.Typedef):
                inner = entry.type
                if isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Struct):
                    sname = inner.type.name or entry.name
                    _register_struct(inner.type, sname, structs, typedefs, enums, enum_names, target_parts)
                    typedefs[entry.name] = f"struct:{sname}"
                elif isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Enum):
                    _register_enum(inner.type, inner.type.name or entry.name, enums, enum_names, consts, target_parts)
                    typedefs[entry.name] = "i32"
                else:
                    typedefs[entry.name] = kind(inner, typedefs=typedefs, structs=structs, enums=enum_names)
                continue
            decl = entry.decl if isinstance(entry, c.FuncDef) else entry
            if isinstance(decl, c.Decl) and decl.name is None:
                if isinstance(decl.type, c.Struct):
                    sname = decl.type.name
                    if not sname:
                        reject(decl, "anonymous top-level struct without typedef")
                    _register_struct(decl.type, sname, structs, typedefs, enums, enum_names, target_parts)
                    continue
                if isinstance(decl.type, c.Enum):
                    _register_enum(decl.type, decl.type.name, enums, enum_names, consts, target_parts)
                    continue
            name = getattr(decl, "name", "")
            if not name or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or name in _RESERVED:
                reject(entry, f"invalid or reserved name {name!r}")
            if not isinstance(decl.type, c.FuncDecl):
                if name in tables or name in declarations or name in consts:
                    reject(decl, f"duplicate symbol {name}")
                (tag, payload), text = table(decl, typedefs=typedefs, structs=structs, enums=enums, enum_names=enum_names, consts=consts)
                if tag == "table":
                    tables[name] = payload
                target_parts.append(text)
                continue
            sig = signature(decl, typedefs=typedefs, structs=structs, enums=enum_names)
            if declarations.setdefault(name, sig) != sig or name in tables:
                reject(decl, f"incompatible declaration of {name}")
            if isinstance(entry, c.FuncDef):
                if name in definitions:
                    reject(decl, f"duplicate function {name}")
                definitions[name] = entry
                owners[name] = path
    if not definitions:
        raise ValueError("no C function definitions")
    signatures = {name: declarations[name] for name in definitions}
    if "main" in signatures and signatures["main"] != ("i32", []):
        raise ValueError("expected int main(void)")
    if drivers and owners.get("main") not in drivers:
        raise ValueError("test driver must define main and the library must not")

    mutations, single_params = _analyze_params(definitions, signatures, structs, typedefs, enum_names)

    for name, defn in definitions.items():
        for node in walk(defn.body):
            if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID) and node.name.name in definitions:
                callee = node.name.name
                if owners[callee] != owners[name] and "static" in definitions[callee].decl.storage:
                    reject(node, f"static function {callee} belongs to a different C source")
                if owners[callee] in drivers and owners[name] not in drivers:
                    reject(node, "library calls test-only function")

    # Emit functions cleanly (all mutation/single info is already known!).
    ctx = {
        "signatures": signatures, "tables": tables, "mutations": mutations,
        "single_params": single_params, "structs": structs, "typedefs": typedefs,
        "enums": enums, "enum_names": enum_names, "consts": consts,
    }
    for name, defn in definitions.items():
        output = test_parts if owners[name] in drivers else parts
        output.append(Function(defn, **ctx).emit())

    binary = "main" in signatures and not drivers
    if "main" in signatures:
        (parts if binary else test_parts).append("fn main() { std::process::exit(c_main()); }")
    functions = {
        name: {
            "return": ret,
            "parameters": params,
            "writes": sorted(mutations[name]),
            "single_params": sorted(single_params[name]),
            "test": owners[name] in drivers,
            "public": owners[name] not in drivers and "static" not in definitions[name].decl.storage and name != "main",
        }
        for name, (ret, params) in signatures.items()
    }
    report = {
        "schema": "c-rust-v1",
        "kind": "binary" if binary else "library",
        "inputs": [{"file": path.name, "sha256": digest} for path, digest in hashes.items()],
        "functions": functions,
        "tables": sorted(tables),
        "structs": sorted(structs),
        "enums": sorted(enums),
        "c_abi": bool(c_abi),
        "frontend": active_frontend,
        "proof": False,
    }
    result = {"src/main.rs" if binary else "src/lib.rs": "\n\n".join(parts) + "\n"}
    if drivers:
        result["tests/original.rs"] = "\n\n".join(test_parts) + "\n"
    if c_abi:
        if binary:
            raise ValueError("--c-abi is only supported for library crates")
        from .ffi import generate_bridge
        result.update(generate_bridge(signatures, functions, structs))
    return result, report, files, drivers
