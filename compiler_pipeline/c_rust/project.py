"""Collect bounded C translation units, resolve calls and emit one Rust crate."""
import hashlib
from pathlib import Path
import re

from pycparser import c_ast as c, c_parser

from migration_io import read_regular
from universal_migrator.uir.artifacts import check_path
from universal_migrator.uir.frontends.c_preproc import CPreprocessor

from .lower import Function, walk
from .types import arguments, byte_string, integer, kind, literal, magnitude, reject

_PRELUDE = ("typedef unsigned long long size_t; typedef signed char int8_t; typedef unsigned char uint8_t; "
            "typedef short int16_t; typedef unsigned short uint16_t; typedef int int32_t; "
            "typedef unsigned int uint32_t; typedef long long int64_t; typedef unsigned long long uint64_t;\n")
_HEADERS = {"assert.h", "stdio.h", "string.h", "stdint.h", "stddef.h", "limits.h", "stdlib.h"}
_RESERVED = {"self", "Self", "super", "crate", "_", "c_main", "memcpy", "memmove", "memcmp", "strlen", "printf", "puts"}


class Preprocessor(CPreprocessor):
    def _handle_include(self, arg, current_file, depth):
        if arg.startswith("<"):
            if arg[1:-1] not in _HEADERS or not arg.endswith(">"):
                raise ValueError(f"unsupported system header {arg}")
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


def signature(decl):
    ret = kind(decl.type.type)
    params = [kind(p.type) for p in arguments(decl)]
    if ret.endswith("*") or "()" in params:
        reject(decl, "unsupported function signature")
    return ret, params


def table(decl):
    if not (isinstance(decl.type, c.ArrayDecl) and isinstance(decl.init, c.InitList)
            and "static" in decl.storage):
        reject(decl, "only static lookup tables are supported at file scope")
    ty = kind(decl.type.type)
    if ty.endswith("*"):
        entries = [byte_string(literal(s)) for s in decl.init.exprs]
        rust_type = "&[u8]"
    else:
        if "const" not in decl.quals or any(not isinstance(v, c.Constant) for v in decl.init.exprs):
            reject(decl, "integer lookup tables require constant initializers and const storage")
        entries = [integer(v).cast(ty) for v in decl.init.exprs]
        rust_type = ty
    dim = decl.type.dim
    if dim and (not isinstance(dim, c.Constant) or magnitude(dim) != len(entries)):
        reject(decl, "table length does not match initializers")
    name = f"table_{decl.name}"
    text = f"static {name}: [{rust_type}; {len(entries)}] = [\n    " + ",\n    ".join(entries) + ",\n];"
    return (name, ty), text


def translate(paths, tests=()):
    files = sources(paths)
    drivers = sources(tests) if tests else []
    if set(drivers).intersection(files):
        raise ValueError("test sources must be separate from library sources")
    roots = sorted({path.parent for path in files})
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
    header = "#![forbid(unsafe_code)]\n#![allow(unused, non_snake_case, non_upper_case_globals, unreachable_code)]"
    parts = [header]
    test_parts = [header, "use migrated::*;"]
    owners = {}
    expanded = 0
    for path in files + drivers:
        source = Preprocessor(include_dirs=roots, read_include=read).process(read(path), path)
        expanded += len(source.encode())
        if expanded > 16 * 1024 * 1024:
            raise ValueError("expanded project exceeds 16 MiB")
        try:
            unit = c_parser.CParser().parse(_PRELUDE + source, filename=path.name)
        except c_parser.ParseError as exc:
            raise ValueError(str(exc)) from exc
        for entry in unit.ext:
            if isinstance(entry, c.Typedef) and entry.coord.line == 1:
                continue
            decl = entry.decl if isinstance(entry, c.FuncDef) else entry
            name = getattr(decl, "name", "")
            if not name or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or name in _RESERVED:
                reject(entry, f"invalid or reserved name {name!r}")
            if not isinstance(decl.type, c.FuncDecl):
                if name in tables or name in declarations:
                    reject(decl, f"duplicate symbol {name}")
                tables[name], text = table(decl)
                (test_parts if path in drivers else parts).append(text)
                continue
            sig = signature(decl)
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
    mutations, visiting = {}, set()

    def emit(name):
        if name in mutations or name in visiting:
            return
        visiting.add(name)
        definition = definitions[name]
        for node in walk(definition.body):
            if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID) and node.name.name in definitions:
                callee = node.name.name
                if owners[callee] != owners[name] and "static" in definitions[callee].decl.storage:
                    reject(node, f"static function {callee} belongs to a different C source")
                if owners[callee] in drivers and owners[name] not in drivers:
                    reject(node, "library calls test-only function")
                emit(node.name.name)
        output = test_parts if owners[name] in drivers else parts
        output.append(Function(definition, signatures, tables, mutations).emit())
        visiting.remove(name)

    for name in definitions:
        emit(name)
    binary = "main" in signatures and not drivers
    if "main" in signatures:
        (parts if binary else test_parts).append("fn main() { std::process::exit(c_main()); }")
    functions = {
        name: {"return": ret, "parameters": params, "writes": sorted(mutations[name]),
               "test": owners[name] in drivers,
               "public": owners[name] not in drivers and "static" not in definitions[name].decl.storage and name != "main"}
        for name, (ret, params) in signatures.items()
    }
    report = {"schema": "c-rust-v1", "kind": "binary" if binary else "library",
              "inputs": [{"file": path.name, "sha256": digest} for path, digest in hashes.items()],
              "functions": functions, "tables": sorted(tables), "proof": False}
    result = {"src/main.rs" if binary else "src/lib.rs": "\n\n".join(parts) + "\n"}
    if drivers:
        result["tests/original.rs"] = "\n\n".join(test_parts) + "\n"
    return result, report, files, drivers
