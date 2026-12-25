"""Opt-in C-ABI staticlib bridge crate keeping the core migrated crate #![forbid(unsafe_code)]."""
from __future__ import annotations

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
                    len_idx = idx + 1 if idx + 1 < len(params) and is_int(params[idx + 1]) else None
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
                            "place a length parameter immediately after it"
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
