"""Collect bounded C translation units, resolve calls and emit one safe Rust crate."""
import hashlib
import re
from pathlib import Path

from pycparser import c_ast as c
from pycparser import c_parser

from compiler_pipeline.routes.includes import project_include_dirs
from universal_migrator.io import read_regular
from universal_migrator.uir.artifacts import check_path
from universal_migrator.uir.frontends.c_preproc import CPreprocessor

from .program import Program, called, initializer, replace_nodes, walk
from .void_pointers import settle_void_pointers
from .types import (
    StructDef,
    StructField,
    Structs,
    arguments,
    cell,
    const_int,
    is_handle,
    is_struct,
    kind,
    prod,
    reject,
    row_dims,
    rust_ident,
    struct_name,
)

_RUNTIME = Path(__file__).with_name("runtime") / "c_rt.rs"

_RUST_INT_MAX = {
    "i8": (1 << 7) - 1,
    "i16": (1 << 15) - 1,
    "i32": (1 << 31) - 1,
    "i64": (1 << 63) - 1,
    "i128": (1 << 127) - 1,
    "isize": (1 << 31) - 1,
    "u8": (1 << 8) - 1,
    "u16": (1 << 16) - 1,
    "u32": (1 << 32) - 1,
    "u64": (1 << 64) - 1,
    "u128": (1 << 128) - 1,
    "usize": (1 << 32) - 1,
}

_RUST_LIT_CAST_RE = re.compile(r"(?<![A-Za-z0-9_!])\((\d+)(?:i32|i64)\s+as\s+(i8|i16|i32|i64|i128|isize|u8|u16|u32|u64|u128|usize)\)")
_RUST_RECV_PAREN_RE = re.compile(r"(?<![A-Za-z0-9_!])\(([A-Za-z_][A-Za-z0-9_]*)\)\.(wrapping_add|wrapping_sub|wrapping_mul)\(")
_RUST_DOUBLE_CAST_RE = re.compile(
    r"\(\(\s*([A-Za-z_][A-Za-z0-9_]*)\s+as\s+(i8|i16|i32|i64|i128|isize|u8|u16|u32|u64|u128|usize)\s*\)\s+as\s+\2\s*\)"
)


def _rust_code_segments(source):
    """Split Rust source into ``(is_code, text)`` segments preserving strings/comments."""
    out = []
    i, n, start = 0, len(source), 0
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            if i > start:
                out.append((True, source[start:i]))
            j = source.find("\n", i + 2)
            end = n if j < 0 else j
            out.append((False, source[i:end]))
            i = start = end
            continue
        if ch == "/" and nxt == "*":
            if i > start:
                out.append((True, source[start:i]))
            j = source.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append((False, source[i:end]))
            i = start = end
            continue
        if ch == '"':
            if i > start:
                out.append((True, source[start:i]))
            j = i + 1
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == '"':
                    j += 1
                    break
                j += 1
            out.append((False, source[i:j]))
            i = start = j
            continue
        if ch == "'":
            m_char = re.match(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^'\\])'", source[i:])
            if m_char:
                if i > start:
                    out.append((True, source[start:i]))
                end = i + m_char.end()
                out.append((False, source[i:end]))
                i = start = end
                continue
        i += 1
    if start < n:
        out.append((True, source[start:n]))
    return out


def _simplify_rust_code(source):
    """Apply provably safe Rust readability cleanups strictly on code segments."""
    def _clean_chunk(chunk):
        def _sub_lit_cast(m):
            val = int(m.group(1))
            ty = m.group(2)
            if val > _RUST_INT_MAX[ty]:
                return m.group(0)
            if m.start() > 0 and (chunk[m.start() - 1].isalnum() or chunk[m.start() - 1] in "_!"):
                return m.group(0)
            before = chunk[:m.start()].rstrip()
            if before and before[-1] in ("-", "!"):
                return m.group(0)
            after = chunk[m.end():].lstrip()
            if after.startswith("as "):
                return m.group(0)
            return f"{val}{ty}"

        chunk = _RUST_LIT_CAST_RE.sub(_sub_lit_cast, chunk)
        chunk = _RUST_RECV_PAREN_RE.sub(r"\1.\2(", chunk)
        chunk = _RUST_DOUBLE_CAST_RE.sub(r"(\1 as \2)", chunk)
        return chunk

    return "".join(_clean_chunk(txt) if is_code else txt for is_code, txt in _rust_code_segments(source))


def _use_imported_names(use_line):
    """Extract leaf identifier names brought into scope by a Rust ``use`` item."""
    m = re.match(r"^\s*use\s+([^;]+);", use_line)
    if not m:
        return set()
    body = m.group(1)
    if "{" in body:
        inner = body[body.find("{") + 1:body.rfind("}")]
        return {part.strip().split(" as ")[-1].strip() for part in inner.split(",") if part.strip()}
    return {body.strip().split(" as ")[-1].rsplit("::", 1)[-1].strip()}


def _tree_shake_c_rt(runtime_source, user_parts):
    """Emit only transitively reachable items inside ``pub mod c_rt { ... }``."""
    roots = set(re.findall(r"\bc_rt::([A-Za-z_][A-Za-z0-9_]*)\b", "\n".join(user_parts)))
    if not roots:
        return ""
    brace_open = runtime_source.find("{")
    brace_close = runtime_source.rfind("}")
    if brace_open < 0 or brace_close <= brace_open:
        return runtime_source
    header = runtime_source[:brace_open + 1]
    body = runtime_source[brace_open + 1:brace_close]

    # Split body into top-level items tracking brace depth and comments/strings.
    raw_lines = body.splitlines(keepends=True)
    doc_header = []
    use_items = []
    items = []  # dicts: text, kind, defs, impl_for, refs
    pending_docs = []
    buf = []
    depth = 0
    in_block_comment = False

    def _flush_item(lines_buf):
        text = "".join(lines_buf).rstrip("\n")
        if not text.strip():
            return
        stripped = text.lstrip()
        if stripped.startswith("use ") and stripped.endswith(";"):
            use_items.append((text, _use_imported_names(stripped)))
            return
        # Drop leading doc/attribute lines only for classification.
        code_lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith(("///", "#["))]
        first = code_lines[0].lstrip() if code_lines else stripped
        defs = set()
        impl_for = None
        if m := re.match(r"impl(?:<[^>]*>)?\s+(?:[A-Za-z_][A-Za-z0-9_]*(?:<[^>]*>)?\s+for\s+)?([A-Za-z_][A-Za-z0-9_]*)", first):
            impl_for = m.group(1)
            # Detect private helper methods defined inside specialized impl blocks (e.g. HeapBuf<u8>::filled).
            for fm in re.finditer(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\b", text):
                if fm.group(1) not in {"default", "null", "alloc", "at", "take", "resized", "free", "deref", "deref_mut", "new", "index", "index_mut"}:
                    defs.add(fm.group(1))
        elif m := re.match(r"(?:pub\s+)?(?:enum|struct|fn)\s+([A-Za-z_][A-Za-z0-9_]*)", first):
            defs.add(m.group(1))
        elif first.startswith("thread_local!"):
            for sm in re.finditer(r"\bstatic\s+([A-Za-z_][A-Za-z0-9_]*)\b", text):
                defs.add(sm.group(1))
        refs = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", text)) - defs
        items.append({"text": text, "defs": defs, "impl_for": impl_for, "refs": refs})

    for ln in raw_lines:
        stripped = ln.strip()
        if depth == 0 and not buf:
            if not stripped:
                continue
            if stripped.startswith("//!"):
                doc_header.append(ln.rstrip("\n"))
                continue
            if stripped.startswith("///"):
                pending_docs.append(ln)
                continue
        if pending_docs and not buf:
            buf.extend(pending_docs)
            pending_docs = []
        buf.append(ln)
        # Update brace depth ignoring string literals and line comments.
        j = 0
        while j < len(ln):
            ch = ln[j]
            nxt = ln[j + 1] if j + 1 < len(ln) else ""
            if in_block_comment:
                if ch == "*" and nxt == "/":
                    in_block_comment = False
                    j += 2
                    continue
                j += 1
                continue
            if ch == "/" and nxt == "/":
                break
            if ch == "/" and nxt == "*":
                in_block_comment = True
                j += 2
                continue
            if ch == '"':
                j += 1
                while j < len(ln):
                    if ln[j] == "\\":
                        j += 2
                        continue
                    if ln[j] == '"':
                        j += 1
                        break
                    j += 1
                continue
            if ch == "'":
                m_c = re.match(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^'\\])'", ln[j:])
                if m_c:
                    j += m_c.end()
                    continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            j += 1
        if depth == 0:
            if stripped.endswith(";") or stripped.endswith("}"):
                _flush_item(buf)
                buf = []
    if buf:
        _flush_item(buf)
    if not items:
        return runtime_source

    name_to_idx = {}
    impls_for = {}
    for idx, it in enumerate(items):
        for name in it["defs"]:
            name_to_idx.setdefault(name, set()).add(idx)
        # Specialized impl blocks (like `impl HeapBuf<u8>` defining private `filled`)
        # are pulled in by the private helper name they define, not eagerly with every HeapBuf user.
        if it["impl_for"] and not it["defs"]:
            impls_for.setdefault(it["impl_for"], set()).add(idx)

    kept = set()
    queue = sorted({idx for r in roots for idx in name_to_idx.get(r, ())})
    while queue:
        cur = queue.pop(0)
        if cur in kept:
            continue
        kept.add(cur)
        it = items[cur]
        nxt = set()
        for name in it["defs"]:
            nxt.update(impls_for.get(name, ()))
        if it["impl_for"]:
            nxt.update(name_to_idx.get(it["impl_for"], ()))
        for ref in it["refs"]:
            nxt.update(name_to_idx.get(ref, ()))
        queue.extend(sorted(nxt - kept))

    if not kept:
        return runtime_source

    kept_refs = set()
    for idx in kept:
        kept_refs.update(items[idx]["refs"])

    _TRAIT_METHODS = {"Write": {"write_all", "flush"}}
    out_lines = [header]
    out_lines.extend(doc_header)
    for use_text, names in use_items:
        needed = names & kept_refs
        if not needed:
            for nm in names:
                if _TRAIT_METHODS.get(nm, set()) & kept_refs:
                    needed = {nm}
                    break
        if needed:
            out_lines.append(use_text)
    for idx in sorted(kept):
        out_lines.append("")
        out_lines.append(items[idx]["text"])
    out_lines.append("}")
    return "\n".join(out_lines)

_PRELUDE = (
    "typedef unsigned long long size_t; typedef signed char int8_t; typedef unsigned char uint8_t; "
    "typedef short int16_t; typedef unsigned short uint16_t; typedef int int32_t; "
    "typedef unsigned int uint32_t; typedef long long int64_t; typedef unsigned long long uint64_t; "
    "typedef _Bool bool; typedef long long ptrdiff_t; typedef long long ssize_t; "
    "typedef long long intptr_t; typedef unsigned long long uintptr_t; "
    "typedef long long time_t; typedef long long clock_t; typedef long long off_t; typedef int pid_t; "
    "typedef unsigned int mode_t; typedef int sig_atomic_t; typedef struct __um_file FILE; typedef struct __um_va_list va_list;\n"
)
_HEADERS = {
    "assert.h", "ctype.h", "limits.h", "math.h", "stdalign.h", "stdbool.h",
    "stddef.h", "stdint.h", "stdio.h", "stdlib.h", "string.h",
    "errno.h", "fcntl.h", "float.h", "inttypes.h", "locale.h", "memory.h", "signal.h", "stdarg.h", "strings.h", "time.h", "unistd.h",
    "sys/stat.h", "sys/time.h", "sys/types.h",
}
_HEADER_MACROS = {
    "stdalign.h": {"alignas": "_Alignas", "alignof": "_Alignof", "__alignas_is_defined": "1", "__alignof_is_defined": "1"},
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
    "errno.h": {"EPERM": "1", "ENOENT": "2", "EINTR": "4", "EIO": "5", "E2BIG": "7", "EBADF": "9", "ENOMEM": "12", "EACCES": "13", "EFAULT": "14",
                "EBUSY": "16", "EEXIST": "17", "EINVAL": "22", "ENOSPC": "28", "EPIPE": "32", "EDOM": "33", "ERANGE": "34"},
    "float.h": {
        "FLT_RADIX": "2", "FLT_MANT_DIG": "24", "DBL_MANT_DIG": "53", "FLT_DIG": "6", "DBL_DIG": "15",
        "FLT_EPSILON": "1.1920928955078125e-07F", "DBL_EPSILON": "2.220446049250313e-16",
        "FLT_MAX": "3.4028234663852886e+38F", "DBL_MAX": "1.7976931348623157e+308",
        "FLT_MIN": "1.1754943508222875e-38F", "DBL_MIN": "2.2250738585072014e-308",
        "FLT_MAX_EXP": "128", "DBL_MAX_EXP": "1024", "FLT_MIN_EXP": "(-125)", "DBL_MIN_EXP": "(-1021)",
        "FLT_MAX_10_EXP": "38", "DBL_MAX_10_EXP": "308", "FLT_MIN_10_EXP": "(-37)", "DBL_MIN_10_EXP": "(-307)",
    },
    "inttypes.h": {f"PRI{c}{size}": f'"{length}{c}"' for size, length in ((8, "hh"), (16, "h"), (32, ""), (64, "ll"), ("MAX", "ll"), ("PTR", "ll")) for c in "dioux"}
    | {f"PRIX{size}": f'"{length}X"' for size, length in ((8, "hh"), (16, "h"), (32, ""), (64, "ll"), ("MAX", "ll"), ("PTR", "ll"))},
    "time.h": {"CLOCKS_PER_SEC": "1000000LL"},
    "stdlib.h": {"EXIT_SUCCESS": "0", "EXIT_FAILURE": "1"},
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
    "strdup", "exit", "fprintf", "fputs", "fputc", "stdout", "stderr", "NULL",
    "atoi", "atoll", "atof", "strtol", "strtoll", "strtoul", "strtoull", "errno", "qsort", "bsearch", "strcasecmp", "strncasecmp", "time", "clock",
}


class Preprocessor(CPreprocessor):
    def _handle_include(self, arg, current_file, depth):
        if arg.startswith("<"):
            if not arg.endswith(">") or arg[1:-1] not in _HEADERS:
                raise ValueError(f"unsupported system header {arg}")
            both = _HEADER_MACROS["stdint.h"] if arg == "<inttypes.h>" else {}   # it includes the other one
            for macro, body in {**both, **_HEADER_MACROS.get(arg[1:-1], {})}.items():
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
    names = {"typedefs": typedefs, "structs": structs, "enums": enums}
    ret = kind(decl.type.type, **names)
    params = []
    for param in arguments(decl, **names):
        ty = kind(param.type, **names)
        if ty == "text*":
            ty = "i8**"  # a parameter that is an array is a pointer
        elif ty.endswith("*") and is_struct(ty[:-1]) and struct_name(ty[:-1]) in structs.handles:
            ty = "h:" + struct_name(ty[:-1])
        params.append(ty)
    if ret.endswith("**") or "()" in params:
        reject(decl, "unsupported function signature")
    return ret, params


def _emit_struct_def(sdef, structs):
    name = rust_ident(sdef.name)
    fields, defaults = [], []
    for f in sdef.fields:
        fields.append(f"    pub {rust_ident(f.name)}: " + (f"[{f.rust}; {f.array_len}]," if f.array_len is not None else f"{f.rust},"))
        defaults.append(f"            {rust_ident(f.name)}: {f.default},")
    plain = structs.copies(f"struct:{sdef.name}")
    has_functions = any(f.ty.startswith("fn#") for f in sdef.fields)
    traits = "Debug" if not plain else "Clone, Copy, Debug" if has_functions else "Clone, Copy, Debug, PartialEq"
    return "\n".join([
        f"#[derive({traits})]",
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


def _register_struct(node, name, structs, typedefs, enums, enum_names, consts, parts):
    if node.decls is None or name in structs:
        return
    fields = []
    seen = set()
    for fdecl in node.decls:
        if not isinstance(fdecl, c.Decl) or not fdecl.name or fdecl.name in seen or fdecl.bitsize is not None:
            reject(fdecl, "invalid, unnamed or duplicate struct field")
        seen.add(fdecl.name)
        inner = fdecl.type
        while isinstance(inner, (c.ArrayDecl, c.PtrDecl)):
            inner = inner.type
        nested = getattr(inner, "type", None)
        if isinstance(nested, c.Struct) and nested.decls:
            _register_struct(nested, nested.name or f"{name}_{fdecl.name}", structs, typedefs, enums, enum_names, consts, parts)
            nested.name = nested.name or f"{name}_{fdecl.name}"
        fty = kind(fdecl.type, typedefs=typedefs, structs=structs, enums=enum_names)
        count, dims, own = None, (), None
        if fty == "()" or fty.endswith("**"):
            reject(fdecl, "multi-level pointer or void struct fields are not supported")
        if isinstance(fdecl.type, c.ArrayDecl):
            if fdecl.type.dim is None:
                reject(fdecl, "flexible array member is not supported")
            dims = row_dims(fdecl.type, enums, consts)
            count = const_int(fdecl.type.dim, enums, consts) * prod(dims)
            if count <= 0 or count > 65536:
                reject(fdecl, "struct array field length out of range")
            fty = fty[:-1]
        elif fty == "i8*" and "const" in fdecl.type.type.quals:
            fty = "text"
        elif fty.endswith("*"):
            fty = own = fty[:-1]
        fields.append(StructField(fdecl.name, fty, count, dims, own))
    structs[name] = StructDef(name, tuple(fields))
    parts.append(_emit_struct_def(structs[name], structs))


def _linked_structs(units):
    """Structs that a struct field points to: their nodes live in a heap of their own."""
    aliases, pointed = {}, set()
    for unit in units:
        for entry in unit.ext:
            inner = getattr(entry, "type", None)
            if isinstance(entry, c.Typedef) and isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Struct):
                aliases[entry.name] = inner.type.name or entry.name
    for unit in units:
        for node in walk(unit):
            if not isinstance(node, c.Struct):
                continue
            for field in node.decls or []:
                inner, pointer = getattr(field, "type", None), False
                while isinstance(inner, (c.ArrayDecl, c.PtrDecl)):
                    pointer |= isinstance(inner, c.PtrDecl)
                    inner = inner.type
                base = getattr(inner, "type", None)
                if pointer and isinstance(base, c.Struct):
                    pointed.add(base.name)
                elif pointer and isinstance(base, c.IdentifierType) and " ".join(base.names) in aliases:
                    pointed.add(aliases[" ".join(base.names)])
    return pointed - {None}


# What a C library may leave in errno after these differs between libraries.
_SETS_ERRNO = {"sqrt", "pow", "exp", "log", "log2", "log10", "fmod", "acos", "asin"}


def _errno_calls(units):
    """``errno`` is a call that reads it, and an assignment to it a call that sets it."""
    def change(node):
        if isinstance(node, c.Assignment) and called(node.lvalue) == "errno":
            if node.op != "=":
                reject(node, "unsupported assignment to errno")
            return c.FuncCall(c.ID("__um_set_errno", node.coord), c.ExprList([node.rvalue]), node.coord)
        if isinstance(node, c.ID) and node.name == "errno":
            return c.FuncCall(c.ID("errno", node.coord), None, node.coord)
        return node

    calls, reads = {}, {}
    for unit in units:
        for entry in unit.ext:
            if isinstance(entry, c.FuncDef):
                if any(isinstance(n, c.ID) and n.name == "errno" for n in walk(entry.body)):
                    entry.body = replace_nodes(entry.body, change)
                    if any(called(n) == "errno" for n in walk(entry.body)):
                        reads[entry.decl.name] = entry
                calls[entry.decl.name] = {n.name for n in walk(entry.body) if isinstance(n, c.ID)}
    for name, entry in reads.items():
        reached, todo = set(), [name]
        while todo:
            at = todo.pop()
            for other in calls.get(at, set()) - reached:
                reached.add(other)
                todo.append(other)
        if reached & _SETS_ERRNO:
            reject(entry, f"errno after {sorted(reached & _SETS_ERRNO)[0]} is not supported")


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


def table(decl, program):
    """A constant at file scope, or None when the variable is state."""
    names = program.names
    constant = "const" in decl.quals
    if not isinstance(decl.type, c.ArrayDecl):
        if not constant or decl.init is None or isinstance(decl.type, c.PtrDecl):
            return None
        ty = kind(decl.type, **names)
        if is_struct(ty) or is_handle(ty) or ty.startswith("fn#"):
            return None
        text = program.constant(decl.init, ty)
        program.consts[decl.name] = ty, None if ty in ("f32", "f64") else const_int(decl.init, program.enums, program.consts)
        return f"pub const {rust_ident(decl.name)}: {ty} = {text};"
    if decl.init is None:
        return None
    ty, count, dims, _ = program.shape(decl)
    if ty != "text" and not constant:
        return None
    if is_struct(ty) and (struct_name(ty) in program.structs.handles or not program.structs.copies(ty)):
        return None
    name = f"table_{decl.name}"
    program.tables[decl.name] = name, ty, dims, count
    text = initializer(decl.init, ty, count, dims, program.structs, program._constants(), constant=True)
    return f"pub static {name}: [{cell(ty)}; {count}] = {text};"


def translate(paths, tests=(), *, c_abi=False, frontend="auto", compile_commands=None, memory="typed", long_bytes=None):
    if long_bytes is not None and memory not in ("flat", "hybrid"):
        raise ValueError("--long-bytes needs --memory flat or hybrid")
    files = sources(paths)
    drivers = sources(tests) if tests else []
    if set(drivers).intersection(files):
        raise ValueError("test sources must be separate from library sources")
    roots = [*sorted({path.parent for path in files}), *project_include_dirs(files)]
    import shutil as _shutil
    if frontend == "auto":
        # Flat memory has only been checked with pycparser, so there clang must be asked for.
        active_frontend = "clang" if memory == "typed" and _shutil.which("clang") else "pycparser"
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

    if memory == "flat":
        from .flat import translate_flat
        return (*translate_flat(files, drivers, read, hashes, cc_flags, c_abi=c_abi, long_bytes=long_bytes, frontend=active_frontend), files, drivers)
    if memory == "hybrid":
        from .hybrid import translate_hybrid
        return (
            *translate_hybrid(
                files,
                drivers,
                read,
                hashes,
                cc_flags,
                c_abi=c_abi,
                long_bytes=long_bytes,
                frontend=active_frontend,
                translate_typed_fn=lambda: translate(
                    paths, tests, c_abi=c_abi, frontend=active_frontend, compile_commands=compile_commands, memory="typed"
                )[:2],
            ),
            files,
            drivers,
        )
    if memory != "typed":
        raise ValueError(f"unsupported memory {memory!r}; expected typed, flat, or hybrid")

    declarations, definitions = {}, {}
    typedefs, structs, enums, enum_names, consts = {}, Structs(), {}, set(), {}
    program = Program(structs, typedefs, enums, enum_names, consts)
    header = "#![forbid(unsafe_code)]\n#![allow(unused, non_snake_case, non_camel_case_types, non_upper_case_globals, unreachable_code, arithmetic_overflow, unconditional_panic)]"
    parts = [header]
    test_parts = [header, "use migrated::*;"]
    owners = {}
    expanded = 0
    units = []
    for path in files + drivers:
        if active_frontend == "clang":
            from .clang_frontend import parse_c_with_clang
            flags = cc_flags.get(path.resolve(), ())
            inc_dirs = [*roots, *(Path(f[2:]) for f in flags if f.startswith("-I"))]
            _seen_inc: set[Path] = set()
            _pending = [path.resolve()]
            while _pending:
                _cur = _pending.pop()
                if _cur in _seen_inc or not _cur.is_file():
                    continue
                _seen_inc.add(_cur)
                _text = read(_cur)
                for _m in re.finditer(r'^\s*#\s*include\s*"([^"]+)"', _text, re.MULTILINE):
                    _name = _m.group(1)
                    for _base in (_cur.parent, *inc_dirs):
                        _cand = (_base / _name).resolve()
                        if _cand.is_file():
                            _pending.append(_cand)
                            break
            unit = parse_c_with_clang(path, include_dirs=roots, extra_flags=flags)
        else:
            flags = cc_flags.get(path.resolve(), ())
            defines: dict[str, str] = {}
            for flag in flags:
                if flag.startswith("-D"):
                    name, equals, value = flag[2:].partition("=")
                    defines[name] = value if equals else "1"
            defines["_FORTIFY_SOURCE"] = "0"   # the headers of macOS turn memcpy into __builtin___memcpy_chk otherwise
            preprocessor = Preprocessor(include_dirs=[*roots, *(Path(f[2:]) for f in flags if f.startswith("-I"))], defines=defines, read_include=read)
            preprocessor.keep_lines = preprocessor.line_markers = True
            source = preprocessor.process(read(path), path)
            expanded += len(source.encode())
            if expanded > 16 * 1024 * 1024:
                raise ValueError("expanded project exceeds 16 MiB")
            try:
                unit = c_parser.CParser().parse(_PRELUDE + source, filename=path.name)
            except c_parser.ParseError as exc:
                raise ValueError(str(exc)) from exc
        units.append(unit)
    opaque = settle_void_pointers(units)
    _errno_calls(units)
    structs.handles = _linked_structs(units)
    deferred = []
    for path, unit in zip(files + drivers, units):
        target_parts = test_parts if path in drivers else parts
        for entry in unit.ext:
            if isinstance(entry, c.Typedef) and entry.coord.line == 1:
                continue
            if isinstance(entry, c.Typedef):
                inner = entry.type
                if isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Struct):
                    sname = inner.type.name or entry.name
                    _register_struct(inner.type, sname, structs, typedefs, enums, enum_names, consts, target_parts)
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
                    _register_struct(decl.type, sname, structs, typedefs, enums, enum_names, consts, target_parts)
                    continue
                if isinstance(decl.type, c.Enum):
                    _register_enum(decl.type, decl.type.name, enums, enum_names, consts, target_parts)
                    continue
            name = getattr(decl, "name", "")
            if name == "errno" and "extern" in getattr(decl, "storage", ()):
                continue
            if not name or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or name in _RESERVED:
                reject(entry, f"invalid or reserved name {name!r}")
            if not isinstance(decl.type, c.FuncDecl):
                if "extern" in decl.storage and decl.init is None:
                    continue
                if name in declarations or name in consts or any(d.name == name for d, _ in deferred):
                    reject(decl, f"duplicate symbol {name}")
                if "const" in decl.quals and not isinstance(decl.type, (c.ArrayDecl, c.PtrDecl)):
                    if text := table(decl, program):
                        target_parts.append(text)
                        continue
                inner = decl.type
                while isinstance(inner, (c.ArrayDecl, c.PtrDecl)):
                    inner = inner.type
                if isinstance(getattr(inner, "type", None), c.Struct) and inner.type.decls:
                    inner.type.name = inner.type.name or f"anonymous_{name}"
                    _register_struct(inner.type, inner.type.name, structs, typedefs, enums, enum_names, consts, target_parts)
                deferred.append((decl, target_parts))
                continue
            sig = signature(decl, typedefs=typedefs, structs=structs, enums=enum_names)
            if declarations.setdefault(name, sig) != sig or name in consts:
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

    program.definitions, program.signatures = definitions, signatures
    program.table_functions = {n.name for d, _ in deferred if d.init is not None for n in walk(d.init) if isinstance(n, c.ID)}
    for decl, target_parts in deferred:
        if text := table(decl, program):
            target_parts.append(text)
        else:
            program.add_global(decl.name, decl, decl.name)
    program.analyze()

    for name, defn in definitions.items():
        for node in walk(defn.body):
            if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID) and node.name.name in definitions:
                callee = node.name.name
                if owners[callee] != owners[name] and "static" in definitions[callee].decl.storage:
                    reject(node, f"static function {callee} belongs to a different C source")
                if owners[callee] in drivers and owners[name] not in drivers:
                    reject(node, "library calls test-only function")

    for name in definitions:
        if not program.related[name]:
            program.function(name)
    emitted = {name for name, _ in program.order}
    for name in definitions:
        if name not in emitted:  # nobody calls it with pointers into one buffer
            program.function(name)
    program.finish()
    for key in program.order:
        (test_parts if owners[key[0]] in drivers else parts).append(_simplify_rust_code(program.fill(program.done[key].text)))
    aliases = program.fn_aliases()
    parts[1:1] = aliases
    if any("c_rt::" in part for part in parts + test_parts):
        rt_shaken = _tree_shake_c_rt(_RUNTIME.read_text(encoding="utf-8").rstrip(), parts + test_parts)
        if rt_shaken:
            parts.append(rt_shaken)

    binary = "main" in signatures and not drivers
    if "main" in signatures:
        (parts if binary else test_parts).append("fn main() { std::process::exit(c_main()); }")
    functions = {
        name: {
            "return": ret,
            "parameters": params,
            "parameter_names": [getattr(p, "name", None) or "" for p in (definitions[name].decl.type.args.params if definitions[name].decl.type.args else [])],
            "writes": sorted(program.writes[name]),
            "single_params": sorted(program.single[name]),
            "state": sorted(set().union(*(program.needs[program.label(k)] for k in program.order if k[0] == name))),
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
        "tables": sorted(program.tables),
        "globals": sorted(program.globals),
        "structs": sorted(structs),
        "enums": sorted(enums),
        "c_abi": bool(c_abi),
        "frontend": active_frontend,
        "opaque_pointers": opaque,
        "unset_variables": [v for key in program.order for v in getattr(program.done[key], "unset_variables", ())],
        "proof": False,
    }
    result = {"src/main.rs" if binary else "src/lib.rs": "\n\n".join(parts) + "\n"}
    if drivers:
        result["tests/original.rs"] = "\n\n".join(test_parts) + "\n"
    if c_abi:
        if binary:
            raise ValueError("--c-abi is only supported for library crates")
        for name, info in functions.items():
            ret, params = signatures[name]
            types = [ret, *params, *(f.own and "*" or f.ty for s in structs.values() for f in s.fields)]
            if info["public"] and ((name, ()) not in program.done or info["state"] or ret.endswith("*") or program.owned[name] or program.static[name]
                                   or any(t == "*" or t.startswith(("h:", "fn#", "text")) or t.endswith("**") for t in types)):
                reject(definitions[name], f"--c-abi cannot expose {name}: it uses file-scope state, ownership or function pointers")
        from .ffi import generate_bridge
        result.update(generate_bridge(signatures, functions, structs))
    return result, report, files, drivers
