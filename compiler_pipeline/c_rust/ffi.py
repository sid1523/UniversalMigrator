"""Opt-in C-ABI staticlib bridge crate keeping the core migrated crate #![forbid(unsafe_code)]."""
from __future__ import annotations

import re

from .types import function_name, is_int, is_struct, rust_ident, rust_type, struct_name

_FFI_MANIFEST = """[package]
name = "migrated-ffi"
version = "0.1.0"
edition = "2021"

[lib]
name = "migrated_ffi"
crate-type = ["staticlib"]

[dependencies]
migrated = { path = ".." }

[profile.release]
overflow-checks = true
"""

_C_TYPES = {
    "bool": "bool",
    "i8": "signed char",
    "u8": "unsigned char",
    "i16": "short",
    "u16": "unsigned short",
    "i32": "int",
    "u32": "unsigned int",
    "i64": "long long",
    "u64": "unsigned long long",
    "f32": "float",
    "f64": "double",
    "()": "void",
}


# The bridge copies as many elements as this parameter says, so an integer that merely follows a pointer
# (``fill(int *p, int value, int n)``) must not be taken for a length.
_LENGTH_NAME = re.compile(r"(?i)^(n|cb|nmemb|sz)$|^(n|num)_?(elem|item|val|byte|entr|pair|point)|(len|length|size|count|cnt|bytes|cap|capacity|_sz|_n)$|^(len|length|size|count|cap)(_|$)")


def _c_type(ty):
    if ty.endswith("*"):
        inner = ty[:-1]
        return f"{_c_type(inner)}*"
    if is_struct(ty):
        return f"struct {struct_name(ty)}"
    return _C_TYPES[ty]


def _ffi_scalar(ty):
    return ty if ty != "()" else "()"


def _emit_repr_c_struct(sdef):
    fields = []
    to_mig = []
    from_mig = []
    cname = f"C_{sdef.name}"
    rname = rust_ident(sdef.name)
    for f in sdef.fields:
        fname = rust_ident(f.name)
        if is_struct(f.ty):
            if f.array_len is not None:
                cfty = f"[C_{struct_name(f.ty)}; {f.array_len}]"
                to_mig.append(f"        {fname}: core::array::from_fn(|i| v.{fname}[i].to_migrated()),")
                from_mig.append(f"        {fname}: core::array::from_fn(|i| C_{struct_name(f.ty)}::from_migrated(v.{fname}[i])),")
            else:
                cfty = f"C_{struct_name(f.ty)}"
                to_mig.append(f"        {fname}: v.{fname}.to_migrated(),")
                from_mig.append(f"        {fname}: C_{struct_name(f.ty)}::from_migrated(v.{fname}),")
        elif f.array_len is not None:
            rty = "u8" if f.ty in ("i8", "u8") else rust_type(f.ty)
            cfty = f"[{rty}; {f.array_len}]"
            to_mig.append(f"        {fname}: v.{fname},")
            from_mig.append(f"        {fname}: v.{fname},")
        else:
            cfty = rust_type(f.ty)
            to_mig.append(f"        {fname}: v.{fname},")
            from_mig.append(f"        {fname}: v.{fname},")
        fields.append(f"    pub {fname}: {cfty},")
    return "\n".join([
        "#[repr(C)]",
        "#[derive(Clone, Copy)]",
        f"pub struct {cname} {{",
        *fields,
        "}",
        f"impl {cname} {{",
        f"    fn to_migrated(self) -> migrated::{rname} {{",
        "        let v = self;",
        f"        migrated::{rname} {{",
        *to_mig,
        "        }",
        "    }",
        f"    fn from_migrated(v: migrated::{rname}) -> Self {{",
        "        Self {",
        *from_mig,
        "        }",
        "    }",
        "}",
    ])


def _emit_c_struct_header(sdef):
    lines = [f"struct {sdef.name} {{"]
    for f in sdef.fields:
        cty = _c_type(f.ty)
        if f.array_len is not None:
            lines.append(f"    {cty} {f.name}[{f.array_len}];")
        else:
            lines.append(f"    {cty} {f.name};")
    lines.append("};")
    return "\n".join(lines)


def _collect_struct_deps(root_names, structs):
    order = []
    seen = set()

    def visit(name):
        if name in seen or name not in structs:
            return
        seen.add(name)
        sdef = structs[name]
        for f in sdef.fields:
            if is_struct(f.ty):
                visit(struct_name(f.ty))
        order.append(name)

    for r in sorted(root_names):
        visit(r)
    return order


def generate_bridge(signatures, functions, structs):
    """Generate ``ffi/Cargo.toml``, ``ffi/src/lib.rs``, and ``include/migrated.h``."""
    public_names = [name for name, info in functions.items() if info["public"]]
    if not public_names:
        raise ValueError("--c-abi requires at least one public library function")

    used_structs = set()
    for name in public_names:
        ret, params = signatures[name]
        if is_struct(ret):
            used_structs.add(struct_name(ret))
        for ty in params:
            base = ty[:-1] if ty.endswith("*") else ty
            if is_struct(base):
                used_structs.add(struct_name(base))
    struct_order = _collect_struct_deps(used_structs, structs)

    rs_lines = [
        "//! C-ABI strangler boundary wrapping the safe `#![forbid(unsafe_code)]` migrated crate.",
        "#![allow(non_camel_case_types, non_snake_case, unused_unsafe)]",
        "",
        "use std::ffi::CStr;",
        "use std::slice;",
        "",
    ]
    h_lines = [
        "#ifndef UMIG_MIGRATED_H",
        "#define UMIG_MIGRATED_H",
        "#include <stdbool.h>",
        "#include <stdint.h>",
        "#include <stddef.h>",
        "",
        "#ifdef __cplusplus",
        'extern "C" {',
        "#endif",
        "",
    ]

    for sname in struct_order:
        rs_lines.append(_emit_repr_c_struct(structs[sname]))
        rs_lines.append("")
        h_lines.append(_emit_c_struct_header(structs[sname]))
        h_lines.append("")

    for name in public_names:
        ret, params = signatures[name]
        info = functions[name]
        writes = set(info["writes"])
        singles = set(info.get("single_params", ()))
        c_params = []
        rs_params = []
        pre = []
        call_args = []
        post = []
        for idx, ty in enumerate(params):
            pname = f"p{idx}"
            if ty.endswith("*"):
                item = ty[:-1]
                mutable = idx in writes
                qual = "" if mutable else "const "
                elem_rust = "u8" if item in ("i8", "u8") else (f"C_{struct_name(item)}" if is_struct(item) else rust_type(item))
                c_params.append(f"{qual}{_c_type(item)}* {pname}")
                rs_params.append(f"{pname}: *{'mut' if mutable else 'const'} {elem_rust}")
                if idx in singles and is_struct(item):
                    cname = f"C_{struct_name(item)}"
                    pre.append(f"    assert!(!{pname}.is_null(), \"null pointer argument {pname} in {name}\");")
                    if mutable:
                        pre.append(f"    let mut local_{idx} = unsafe {{ (*{pname}).to_migrated() }};")
                        call_args.append(f"&mut local_{idx}")
                        post.append(f"    unsafe {{ *{pname} = {cname}::from_migrated(local_{idx}); }}")
                    else:
                        pre.append(f"    let local_{idx} = unsafe {{ (*{pname}).to_migrated() }};")
                        call_args.append(f"&local_{idx}")
                else:
                    # Slice pointer: pair with immediately following integer length when present.
                    len_idx = idx + 1 if idx + 1 < len(params) and is_int(params[idx + 1]) and _LENGTH_NAME.search(info["parameter_names"][idx + 1]) else None
                    if len_idx is not None:
                        lparam = f"p{len_idx}"
                        pre.append(f"    let len_{idx}: usize = {lparam}.try_into().expect(\"negative length in {name}\");")
                        pre.append(f"    assert!(len_{idx} == 0 || !{pname}.is_null(), \"null pointer with nonzero length in {name}\");")
                        if is_struct(item):
                            cname = f"C_{struct_name(item)}"
                            pre.append(
                                f"    let mut local_{idx}: Vec<migrated::{rust_ident(struct_name(item))}> = "
                                f"if len_{idx} == 0 {{ Vec::new() }} else {{ "
                                f"unsafe {{ slice::from_raw_parts({pname}, len_{idx}) }}.iter().map(|x| x.to_migrated()).collect() }};"
                            )
                            call_args.append(f"&mut local_{idx}" if mutable else f"&local_{idx}")
                            if mutable:
                                post.append(
                                    f"    if len_{idx} > 0 {{ let out = unsafe {{ slice::from_raw_parts_mut({pname}, len_{idx}) }}; "
                                    f"for (dst, src) in out.iter_mut().zip(local_{idx}.iter()) {{ *dst = {cname}::from_migrated(*src); }} }}"
                                )
                        else:
                            if mutable:
                                pre.append(
                                    f"    let slice_{idx} = if len_{idx} == 0 {{ &mut [] }} else {{ "
                                    f"unsafe {{ slice::from_raw_parts_mut({pname}, len_{idx}) }} }};"
                                )
                                call_args.append(f"slice_{idx}")
                            else:
                                pre.append(
                                    f"    let slice_{idx} = if len_{idx} == 0 {{ &[] }} else {{ "
                                    f"unsafe {{ slice::from_raw_parts({pname}, len_{idx}) }} }};"
                                )
                                call_args.append(f"slice_{idx}")
                    elif not mutable and item in ("i8", "u8"):
                        pre.append(f"    assert!(!{pname}.is_null(), \"null string pointer in {name}\");")
                        pre.append(f"    let slice_{idx} = unsafe {{ CStr::from_ptr({pname} as *const std::ffi::c_char) }}.to_bytes_with_nul();")
                        call_args.append(f"slice_{idx}")
                    else:
                        raise ValueError(
                            f"--c-abi cannot wrap unbounded pointer parameter {idx} of {name} ({ty}); "
                            "place its length immediately after it, in a parameter named like a length (n, len, size, count, ...)"
                        )
            elif is_struct(ty):
                cname = f"C_{struct_name(ty)}"
                c_params.append(f"{_c_type(ty)} {pname}")
                rs_params.append(f"{pname}: {cname}")
                call_args.append(f"{pname}.to_migrated()")
            else:
                c_params.append(f"{_c_type(ty)} {pname}")
                rs_params.append(f"{pname}: {_ffi_scalar(ty)}")
                call_args.append(pname)

        h_lines.append(f"{_c_type(ret)} {name}({', '.join(c_params) or 'void'});")
        if is_struct(ret):
            rs_ret = f"C_{struct_name(ret)}"
            ret_expr = f"{rs_ret}::from_migrated(result)"
        else:
            rs_ret = _ffi_scalar(ret)
            ret_expr = "result"
        rs_lines.append("#[no_mangle]")
        rs_lines.append(f'pub extern "C" fn {name}({", ".join(rs_params)}) -> {rs_ret} {{')
        rs_lines.extend(pre)
        call_stmt = f"migrated::{function_name(name)}({', '.join(call_args)})"
        if post:
            rs_lines.append(f"    let result = {call_stmt};")
            rs_lines.extend(post)
            rs_lines.append(f"    {ret_expr}")
        else:
            if ret == "()":
                rs_lines.append(f"    {call_stmt};")
            else:
                rs_lines.append(f"    let result = {call_stmt};")
                rs_lines.append(f"    {ret_expr}")
        rs_lines.append("}")
        rs_lines.append("")

    h_lines.extend([
        "",
        "#ifdef __cplusplus",
        "}",
        "#endif",
        "#endif",
        "",
    ])
    return {
        "ffi/Cargo.toml": _FFI_MANIFEST,
        "ffi/src/lib.rs": "\n".join(rs_lines),
        "include/migrated.h": "\n".join(h_lines),
    }


def _flat_c_num_type(num, *, as_field=False):
    if num.boolean and not as_field:
        return "bool"
    return _C_TYPES[num.rust]


def _flat_rs_num_type(num, *, as_field=False):
    if num.boolean and not as_field:
        return "bool"
    return num.rust


def _flat_mem_read(num, addr_expr):
    how = {
        "i8": "r8", "u8": "ru8", "i16": "r16", "u16": "ru16",
        "i32": "r32", "u32": "ru32", "i64": "r64", "u64": "ru64",
        "f32": "rf32", "f64": "rf64",
    }[num.rust]
    return f"m.{how}({addr_expr})"


def _flat_mem_write(num, addr_expr, val_expr):
    how = {
        "i8": "w8", "u8": "wu8", "i16": "w16", "u16": "wu16",
        "i32": "w32", "u32": "wu32", "i64": "w64", "u64": "wu64",
        "f32": "wf32", "f64": "wf64",
    }[num.rust]
    return f"m.{how}({addr_expr}, {val_expr});"


def generate_flat_bridge(public_entries, rec_names):
    """Generate ``ffi/Cargo.toml``, ``ffi/src/lib.rs``, and ``include/migrated.h`` for flat memory.

    Wraps the safe ``#![forbid(unsafe_code)]`` ``c_mem::Mem``-backed ``migrated`` crate with
    ``#[repr(C)]`` structs matching C layout and safe element/field marshaling across the FFI
    boundary. Returns ``(files_dict, exported_struct_names)``.
    """
    from .flat import Arr, Bits, Fn, Num, Ptr, Rec, Void

    if not public_entries:
        raise ValueError("--c-abi requires at least one public library function")

    # Validate and order reachable structs (dependencies before dependents).
    struct_by_id = {}
    name_to_id = {}
    order = []
    visiting = set()

    def _check_rec(rec, context):
        rid = id(rec)
        if rid in struct_by_id:
            return struct_by_id[rid]
        if rid in visiting:
            raise ValueError(f"--c-abi cannot expose recursive struct in {context}")
        if rec.union:
            raise ValueError(f"--c-abi cannot expose union type in {context}")
        if not rec.complete:
            raise ValueError(f"--c-abi cannot expose incomplete struct in {context}")
        name = rec_names.get(rid) or rec.name
        if not name or not name.isidentifier():
            raise ValueError(f"--c-abi cannot expose anonymous struct without typedef in {context}")
        if name in name_to_id and name_to_id[name] != rid:
            raise ValueError(f"--c-abi encountered conflicting struct name {name!r}")
        visiting.add(rid)
        named_members = []
        for offset, mty, mnames in rec.members:
            if len(mnames) != 1:
                raise ValueError(f"--c-abi cannot expose anonymous struct member in {name}")
            fname = next(iter(mnames))
            _check_field_type(mty, f"{name}.{fname}")
            named_members.append((offset, mty, fname))
        if len(named_members) != len(rec.fields):
            raise ValueError(f"--c-abi cannot expose flattened struct layout for {name}")
        visiting.remove(rid)
        struct_by_id[rid] = name
        name_to_id[name] = rid
        order.append((rid, name, rec, named_members))
        return name

    def _check_field_type(ty, context):
        if isinstance(ty, Num):
            return
        if isinstance(ty, Rec):
            _check_rec(ty, context)
            return
        if isinstance(ty, Arr):
            if ty.count is None or ty.count <= 0:
                raise ValueError(f"--c-abi cannot expose unsized array field in {context}")
            _check_field_type(ty.of, context)
            return
        if isinstance(ty, Bits):
            raise ValueError(f"--c-abi cannot expose bit-field in {context}")
        raise ValueError(f"--c-abi cannot expose pointer or non-value field in {context}")

    def _arr_unwrap(ty):
        dims = []
        cur = ty
        while isinstance(cur, Arr):
            dims.append(cur.count)
            cur = cur.of
        return cur, dims

    def _rs_field_type(ty):
        if isinstance(ty, Num):
            return _flat_rs_num_type(ty, as_field=True)
        if isinstance(ty, Rec):
            return f"C_{struct_by_id[id(ty)]}"
        base, dims = _arr_unwrap(ty)
        out = _rs_field_type(base)
        for d in reversed(dims):
            out = f"[{out}; {d}]"
        return out

    def _c_field_decl(ty, fname):
        if isinstance(ty, Num):
            return f"{_flat_c_num_type(ty, as_field=True)} {fname}"
        if isinstance(ty, Rec):
            return f"struct {struct_by_id[id(ty)]} {fname}"
        base, dims = _arr_unwrap(ty)
        dim_str = "".join(f"[{d}]" for d in dims)
        base_str = _flat_c_num_type(base, as_field=True) if isinstance(base, Num) else f"struct {struct_by_id[id(base)]}"
        return f"{base_str} {fname}{dim_str}"

    def _emit_field_write(mty, base_expr, offset, val_expr, depth=0):
        addr = f"({base_expr}).wrapping_add({offset}u64)" if offset else base_expr
        if isinstance(mty, Num):
            return [_flat_mem_write(mty, addr, val_expr)]
        if isinstance(mty, Rec):
            cname = f"C_{struct_by_id[id(mty)]}"
            return [f"{cname}::write_mem(&({val_expr}), m, {addr});"]
        base, dims = _arr_unwrap(mty)
        lines = []
        cur_addr = addr
        cur_val = val_expr
        stride = mty.size
        for d in dims:
            iv = f"i{depth}"
            depth += 1
            stride //= d
            lines.append(f"for {iv} in 0..{d}usize {{")
            cur_addr = f"({cur_addr}).wrapping_add(({iv} as u64) * {stride}u64)"
            cur_val = f"{cur_val}[{iv}]"
        inner = _emit_field_write(base, cur_addr, 0, cur_val, depth)
        lines.extend(f"    {ln}" for ln in inner)
        for _ in dims:
            lines.append("}")
        return lines

    def _emit_field_read(mty, base_expr, offset, dst_expr, depth=0):
        addr = f"({base_expr}).wrapping_add({offset}u64)" if offset else base_expr
        if isinstance(mty, Num):
            return [f"{dst_expr} = {_flat_mem_read(mty, addr)};"]
        if isinstance(mty, Rec):
            cname = f"C_{struct_by_id[id(mty)]}"
            return [f"{dst_expr} = {cname}::read_mem(m, {addr});"]
        base, dims = _arr_unwrap(mty)
        lines = []
        cur_addr = addr
        cur_dst = dst_expr
        stride = mty.size
        for d in dims:
            iv = f"i{depth}"
            depth += 1
            stride //= d
            lines.append(f"for {iv} in 0..{d}usize {{")
            cur_addr = f"({cur_addr}).wrapping_add(({iv} as u64) * {stride}u64)"
            cur_dst = f"{cur_dst}[{iv}]"
        inner = _emit_field_read(base, cur_addr, 0, cur_dst, depth)
        lines.extend(f"    {ln}" for ln in inner)
        for _ in dims:
            lines.append("}")
        return lines

    def _emit_zero_init(ty):
        if isinstance(ty, Num):
            return "0.0" if ty.real else "0"
        if isinstance(ty, Rec):
            return f"C_{struct_by_id[id(ty)]}::zeroed()"
        base, dims = _arr_unwrap(ty)
        out = _emit_zero_init(base)
        for d in reversed(dims):
            out = f"[{out}; {d}]"
        return out

    # Pre-validate all public entries and collect reachable structs.
    for entry in public_entries:
        fname = entry["name"]
        if entry["variadic"]:
            raise ValueError(f"--c-abi cannot expose variadic function {fname}")
        ret = entry["ret"]
        if isinstance(ret, Rec):
            _check_rec(ret, f"return type of {fname}")
        elif not isinstance(ret, (Void, Num)):
            raise ValueError(f"--c-abi cannot expose {fname}: unsupported return type {ret.rust}")
        params = entry["params"]
        for idx, pty in enumerate(params):
            if isinstance(pty, Rec):
                _check_rec(pty, f"parameter {idx} of {fname}")
            elif isinstance(pty, Ptr):
                if isinstance(pty.to, Fn):
                    raise ValueError(f"--c-abi cannot expose {fname}: function pointer parameter {idx}")
                if isinstance(pty.to, Ptr):
                    raise ValueError(f"--c-abi cannot expose {fname}: multi-level pointer parameter {idx}")
                if isinstance(pty.to, Rec):
                    _check_rec(pty.to, f"parameter {idx} of {fname}")
                elif not isinstance(pty.to, (Num, Void)):
                    raise ValueError(f"--c-abi cannot expose {fname}: unsupported pointer parameter {idx}")
            elif not isinstance(pty, Num):
                raise ValueError(f"--c-abi cannot expose {fname}: unsupported parameter {idx}")

    rs_lines = [
        "//! C-ABI strangler boundary wrapping the safe `#![forbid(unsafe_code)]` flat-memory migrated crate.",
        "#![allow(non_camel_case_types, non_snake_case, unused_unsafe, unused_imports)]",
        "",
        "use std::cell::RefCell;",
        "use std::ffi::CStr;",
        "use std::slice;",
        "",
        "thread_local! {",
        "    static STATE: RefCell<Option<migrated::Mem>> = RefCell::new(None);",
        "}",
        "",
        "fn with_mem<R>(f: impl FnOnce(&mut migrated::Mem) -> R) -> R {",
        "    STATE.with(|cell| {",
        "        let mut borrow = cell.borrow_mut();",
        "        let m = borrow.get_or_insert_with(migrated::start);",
        "        f(m)",
        "    })",
        "}",
        "",
    ]
    h_lines = [
        "#ifndef UMIG_MIGRATED_H",
        "#define UMIG_MIGRATED_H",
        "#include <stdbool.h>",
        "#include <stdint.h>",
        "#include <stddef.h>",
        "",
        "#ifdef __cplusplus",
        'extern "C" {',
        "#endif",
        "",
    ]

    for _, sname, rec, named_members in order:
        cname = f"C_{sname}"
        rs_lines.append("#[repr(C)]")
        rs_lines.append("#[derive(Clone, Copy)]")
        rs_lines.append(f"pub struct {cname} {{")
        h_lines.append(f"struct {sname} {{")
        zero_fields = []
        write_lines = []
        read_lines = []
        for offset, mty, mname in named_members:
            rfield = rust_ident(mname)
            rs_lines.append(f"    pub {rfield}: {_rs_field_type(mty)},")
            h_lines.append(f"    {_c_field_decl(mty, mname)};")
            zero_fields.append(f"            {rfield}: {_emit_zero_init(mty)},")
            write_lines.extend(f"        {ln}" for ln in _emit_field_write(mty, "addr", offset, f"self.{rfield}"))
            read_lines.extend(f"        {ln}" for ln in _emit_field_read(mty, "addr", offset, f"out.{rfield}"))
        rs_lines.append("}")
        rs_lines.append(f"impl {cname} {{")
        rs_lines.append("    fn zeroed() -> Self {")
        rs_lines.append("        Self {")
        rs_lines.extend(zero_fields)
        rs_lines.append("        }")
        rs_lines.append("    }")
        rs_lines.append("    fn write_mem(&self, m: &mut migrated::Mem, addr: u64) {")
        if rec.size > 0:
            rs_lines.append(f"        m.memset(addr, 0, {rec.size}u64);")
        rs_lines.extend(write_lines)
        rs_lines.append("    }")
        rs_lines.append("    fn read_mem(m: &migrated::Mem, addr: u64) -> Self {")
        rs_lines.append("        let mut out = Self::zeroed();")
        rs_lines.extend(read_lines)
        rs_lines.append("        out")
        rs_lines.append("    }")
        rs_lines.append("}")
        rs_lines.append("")
        h_lines.append("};")
        h_lines.append("")

    for entry in public_entries:
        name = entry["name"]
        rust_fn = entry["rust"]
        ret = entry["ret"]
        params = entry["params"]
        const_params = entry["const_params"]
        single_params = entry["single_params"]

        c_params = []
        rs_params = []
        pre = []
        in_mem = []
        call_args = []
        out_mem = []
        frees = []

        for idx, pty in enumerate(params):
            pname = f"p{idx}"
            if isinstance(pty, Ptr):
                item = pty.to
                mutable = idx not in const_params
                qual = "" if mutable else "const "
                if isinstance(item, Void):
                    c_elem = "void"
                    rs_elem = "u8"
                elif isinstance(item, Rec):
                    c_elem = f"struct {struct_by_id[id(item)]}"
                    rs_elem = f"C_{struct_by_id[id(item)]}"
                else:
                    c_elem = _flat_c_num_type(item, as_field=True)
                    rs_elem = _flat_rs_num_type(item, as_field=True)
                c_params.append(f"{qual}{c_elem}* {pname}")
                rs_params.append(f"{pname}: *{'mut' if mutable else 'const'} {rs_elem}")

                if isinstance(item, Rec) and idx in single_params:
                    pre.append(f'    assert!(!{pname}.is_null(), "null pointer argument {pname} in {name}");')
                    pre.append(f"    let val_{idx} = unsafe {{ *{pname} }};")
                    in_mem.append(f"        let addr_{idx} = m.malloc({item.size}u64);")
                    in_mem.append(f'        assert!(addr_{idx} != 0, "out of memory in {name}");')
                    in_mem.append(f"        val_{idx}.write_mem(m, addr_{idx});")
                    call_args.append(f"addr_{idx}")
                    if mutable:
                        out_mem.append(f"        let out_{idx} = {rs_elem}::read_mem(m, addr_{idx});")
                        out_mem.append(f"        unsafe {{ *{pname} = out_{idx}; }}")
                    frees.append(f"        m.free(addr_{idx});")
                else:
                    next_ty = params[idx + 1] if idx + 1 < len(params) else None
                    next_name = entry["param_names"][idx + 1] if next_ty is not None else ""
                    has_len = isinstance(next_ty, Num) and not next_ty.real and not next_ty.boolean and bool(_LENGTH_NAME.search(next_name))
                    if has_len:
                        lparam = f"p{idx + 1}"
                        elem_size = 1 if isinstance(item, Void) else item.size
                        pre.append(f'    let len_{idx}: usize = {lparam}.try_into().expect("negative length in {name}");')
                        pre.append(f'    assert!(len_{idx} == 0 || !{pname}.is_null(), "null pointer with nonzero length in {name}");')
                        pre.append(f'    let bytes_{idx} = (len_{idx} as u64).checked_mul({elem_size}u64).expect("buffer size overflow in {name}");')
                        in_mem.append(f"        let addr_{idx} = m.malloc(bytes_{idx});")
                        in_mem.append(f'        assert!(addr_{idx} != 0, "out of memory in {name}");')
                        if isinstance(item, Void):
                            pre.append(
                                f"    let slice_{idx} = if len_{idx} == 0 {{ &[] }} else {{ "
                                f"unsafe {{ slice::from_raw_parts({pname} as *const u8, len_{idx}) }} }};"
                            )
                            in_mem.append(f"        m.store(addr_{idx}, slice_{idx});")
                            if mutable:
                                out_mem.append(
                                    f"        if len_{idx} > 0 {{ let out = unsafe {{ slice::from_raw_parts_mut({pname} as *mut u8, len_{idx}) }}; "
                                    f"out.copy_from_slice(m.bytes(addr_{idx}, bytes_{idx})); }}"
                                )
                        elif isinstance(item, Rec):
                            in_mem.append(f"        if len_{idx} > 0 {{")
                            in_mem.append(f"            let src = unsafe {{ slice::from_raw_parts({pname}, len_{idx}) }};")
                            in_mem.append(f"            for (i, item) in src.iter().enumerate() {{ item.write_mem(m, addr_{idx}.wrapping_add((i as u64) * {elem_size}u64)); }}")
                            in_mem.append("        }")
                            if mutable:
                                out_mem.append(f"        if len_{idx} > 0 {{")
                                out_mem.append(f"            let dst = unsafe {{ slice::from_raw_parts_mut({pname}, len_{idx}) }};")
                                out_mem.append(f"            for (i, item) in dst.iter_mut().enumerate() {{ *item = {rs_elem}::read_mem(m, addr_{idx}.wrapping_add((i as u64) * {elem_size}u64)); }}")
                                out_mem.append("        }")
                        else:
                            in_mem.append(f"        if len_{idx} > 0 {{")
                            in_mem.append(f"            let src = unsafe {{ slice::from_raw_parts({pname}, len_{idx}) }};")
                            in_mem.append(f"            for (i, &item) in src.iter().enumerate() {{ {_flat_mem_write(item, f'addr_{idx}.wrapping_add((i as u64) * {elem_size}u64)', 'item')} }}")
                            in_mem.append("        }")
                            if mutable:
                                out_mem.append(f"        if len_{idx} > 0 {{")
                                out_mem.append(f"            let dst = unsafe {{ slice::from_raw_parts_mut({pname}, len_{idx}) }};")
                                out_mem.append(f"            for (i, item) in dst.iter_mut().enumerate() {{ *item = {_flat_mem_read(item, f'addr_{idx}.wrapping_add((i as u64) * {elem_size}u64)')}; }}")
                                out_mem.append("        }")
                        call_args.append(f"addr_{idx}")
                        frees.append(f"        m.free(addr_{idx});")
                    elif not mutable and isinstance(item, Num) and item.rust == "i8":
                        pre.append(f'    assert!(!{pname}.is_null(), "null string pointer in {name}");')
                        pre.append(f"    let bytes_{idx} = unsafe {{ CStr::from_ptr({pname} as *const std::ffi::c_char) }}.to_bytes_with_nul();")
                        in_mem.append(f"        let addr_{idx} = m.malloc(bytes_{idx}.len() as u64);")
                        in_mem.append(f'        assert!(addr_{idx} != 0, "out of memory in {name}");')
                        in_mem.append(f"        m.store(addr_{idx}, bytes_{idx});")
                        call_args.append(f"addr_{idx}")
                        frees.append(f"        m.free(addr_{idx});")
                    else:
                        raise ValueError(
                            f"--c-abi cannot wrap unbounded pointer parameter {idx} of {name} ({c_elem}*); "
                            "place its length immediately after it, in a parameter named like a length (n, len, size, count, ...)"
                        )
            elif isinstance(pty, Rec):
                sname = struct_by_id[id(pty)]
                cname = f"C_{sname}"
                c_params.append(f"struct {sname} {pname}")
                rs_params.append(f"{pname}: {cname}")
                in_mem.append(f"        let addr_{idx} = m.malloc({pty.size}u64);")
                in_mem.append(f'        assert!(addr_{idx} != 0, "out of memory in {name}");')
                in_mem.append(f"        {pname}.write_mem(m, addr_{idx});")
                call_args.append(f"addr_{idx}")
                frees.append(f"        m.free(addr_{idx});")
            else:
                c_params.append(f"{_flat_c_num_type(pty)} {pname}")
                rs_params.append(f"{pname}: {_flat_rs_num_type(pty)}")
                call_args.append(f"({pname} as u8)" if pty.boolean else pname)

        if isinstance(ret, Rec):
            rsname = struct_by_id[id(ret)]
            c_ret = f"struct {rsname}"
            rs_ret = f"C_{rsname}"
        elif isinstance(ret, Void):
            c_ret = "void"
            rs_ret = "()"
        else:
            c_ret = _flat_c_num_type(ret)
            rs_ret = _flat_rs_num_type(ret)

        h_lines.append(f"{c_ret} {name}({', '.join(c_params) or 'void'});")
        rs_lines.append("#[no_mangle]")
        rs_lines.append(f'pub extern "C" fn {name}({", ".join(rs_params)}) -> {rs_ret} {{')
        rs_lines.extend(pre)
        rs_lines.append("    with_mem(|m| {")
        rs_lines.extend(in_mem)
        if isinstance(ret, Rec):
            rs_lines.append(f"        let ret_addr = m.malloc({ret.size}u64);")
            rs_lines.append(f'        assert!(ret_addr != 0, "out of memory in {name}");')
            rs_lines.append(f"        migrated::{rust_fn}({', '.join(['m', 'ret_addr', *call_args])});")
            rs_lines.append(f"        let result = {rs_ret}::read_mem(m, ret_addr);")
            rs_lines.append("        m.free(ret_addr);")
            rs_lines.extend(out_mem)
            rs_lines.extend(reversed(frees))
            rs_lines.append("        result")
        elif isinstance(ret, Void):
            rs_lines.append(f"        migrated::{rust_fn}({', '.join(['m', *call_args])});")
            rs_lines.extend(out_mem)
            rs_lines.extend(reversed(frees))
        else:
            call_expr = f"migrated::{rust_fn}({', '.join(['m', *call_args])})"
            if ret.boolean:
                call_expr = f"{call_expr} != 0"
            rs_lines.append(f"        let result = {call_expr};")
            rs_lines.extend(out_mem)
            rs_lines.extend(reversed(frees))
            rs_lines.append("        result")
        rs_lines.append("    })")
        rs_lines.append("}")
        rs_lines.append("")

    h_lines.extend([
        "",
        "#ifdef __cplusplus",
        "}",
        "#endif",
        "#endif",
        "",
    ])
    return (
        {
            "ffi/Cargo.toml": _FFI_MANIFEST,
            "ffi/src/lib.rs": "\n".join(rs_lines),
            "include/migrated.h": "\n".join(h_lines),
        },
        sorted(name_to_id),
    )
