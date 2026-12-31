"""Clang JSON AST frontend for ``umig cpp-csharp`` with ``compile_commands.json`` support.

Invokes ``clang++ -std=c++17 -Xclang -ast-dump=json -fsyntax-only`` and converts
Clang's resolved C++17 AST (namespaces, ``using`` type aliases, functions, overloads,
structs/classes, methods, constructors/destructors, templates/instantiations, enums,
and typed expressions) directly into ``cpp_csharp.parser``'s ``N`` / ``Ty`` nodes so
the existing typed lowering (``lower.py``, ``expressions.py``, ``library.py``) runs
without the hand-rolled parser.

Semantic refusals (``Unsupported``) always propagate. Under ``--frontend auto`` this
parser gets the programs that the builtin one refuses.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from compiler_pipeline.routes.conformance import clang_target

from .parser import N, Ty, reject

CLANG_FRONTEND_LABEL = "clang++ -std=c++17 -Xclang -ast-dump=json -fsyntax-only"
BUILTIN_FRONTEND_LABEL = (
    "g++ -std=c++17 -fsyntax-only (no compiler syntax tree) + own C++ parser and typed lowering"
)

_BUILTIN_MAP = {
    "void": "void",
    "bool": "bool",
    "char": "char",
    "signed char": "schar",
    "unsigned char": "uchar",
    "short": "short",
    "short int": "short",
    "signed short": "short",
    "signed short int": "short",
    "unsigned short": "ushort",
    "unsigned short int": "ushort",
    "int": "int",
    "signed": "int",
    "signed int": "int",
    "unsigned": "uint",
    "unsigned int": "uint",
    "long": "long",
    "long int": "long",
    "signed long": "long",
    "signed long int": "long",
    "unsigned long": "ulong",
    "unsigned long int": "ulong",
    "long long": "llong",
    "long long int": "llong",
    "signed long long": "llong",
    "signed long long int": "llong",
    "unsigned long long": "ullong",
    "unsigned long long int": "ullong",
    "float": "float",
    "double": "double",
    "auto": "auto",
    "nullptr_t": "null",
    "std::nullptr_t": "null",
}

_STD_ALIASES = {
    "std::basic_string<char>": "string",
    "std::basic_string<char, std::char_traits<char>, std::allocator<char>>": "string",
    "std::basic_string_view<char>": "string_view",
    "std::basic_string_view<char, std::char_traits<char>>": "string_view",
    "std::basic_ostream<char>": "ostream",
    "std::basic_istream<char>": "istream",
    "std::basic_ostringstream<char>": "ostringstream",
    "std::basic_istringstream<char>": "istringstream",
    "std::basic_stringstream<char>": "stringstream",
    "std::size_t": "size_t",
    "std::ptrdiff_t": "ptrdiff_t",
    "size_t": "size_t",
    "ptrdiff_t": "ptrdiff_t",
}

_STD_FUNC_MAP = {
    "operator<<": "<<",
    "operator>>": ">>",
}


def _split_command(command: str, *, posix: bool | None = None) -> list[str]:
    if posix is None:
        posix = os.name != "nt"
    raw_tokens = shlex.split(command, posix=posix)
    return [
        t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ('"', "'") else t
        for t in raw_tokens
    ]


def load_compile_commands(path: Path) -> dict[Path, list[str]]:
    """Parse ``compile_commands.json`` and return per-file ``-I`` / ``-D`` / ``-U`` flags."""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, list):
        raise ValueError("compile_commands.json must contain a JSON array")
    result: dict[Path, list[str]] = {}
    for entry in raw:
        if not isinstance(entry, dict) or "file" not in entry:
            continue
        directory = Path(entry.get("directory") or Path(path).resolve().parent)
        file_path = Path(entry["file"])
        if not file_path.is_absolute():
            file_path = directory / file_path
        resolved = file_path.resolve()
        if "arguments" in entry and isinstance(entry["arguments"], list):
            tokens = [str(t) for t in entry["arguments"]]
        elif "command" in entry and isinstance(entry["command"], str):
            tokens = _split_command(entry["command"])
        else:
            continue
        flags: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("-I", "-isystem", "-D", "-U") and i + 1 < len(tokens):
                arg = tokens[i + 1].strip()
                if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in ('"', "'"):
                    arg = arg[1:-1]
                if tok in ("-I", "-isystem"):
                    p = Path(arg)
                    flags.append(f"-I{(p if p.is_absolute() else directory / p).resolve()}")
                else:
                    flags.append(f"{tok}{arg}")
                i += 2
                continue
            if tok.startswith("-I") and len(tok) > 2:
                arg = tok[2:].strip()
                if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in ('"', "'"):
                    arg = arg[1:-1]
                p = Path(arg)
                flags.append(f"-I{(p if p.is_absolute() else directory / p).resolve()}")
            elif tok.startswith(("-D", "-U")) and len(tok) > 2:
                flags.append(tok)
            i += 1
        result[resolved] = flags
    return result


def _extract_loc_dict(node: dict | None) -> dict:
    if not node:
        return {}
    loc = node.get("loc") or {}
    # Prefer expansionLoc for macro-expanded nodes so diagnostics point at the call site.
    exp = loc.get("expansionLoc")
    if isinstance(exp, dict) and (exp.get("file") or exp.get("line") is not None or exp.get("col") is not None):
        return exp
    if isinstance(loc.get("spellingLoc"), dict) and not loc.get("file") and loc.get("line") is None:
        return loc["spellingLoc"]
    if not loc:
        rng = (node.get("range") or {}).get("begin") or {}
        exp_r = rng.get("expansionLoc")
        if isinstance(exp_r, dict) and (exp_r.get("file") or exp_r.get("line") is not None or exp_r.get("col") is not None):
            return exp_r
        if isinstance(rng, dict):
            return rng
    return loc


def _at(node: dict | None, fallback_file: str) -> str:
    if not node:
        return f"{fallback_file}:1:1"
    loc = _extract_loc_dict(node)
    raw_file = loc.get("file") or fallback_file
    name = Path(raw_file).name if raw_file else fallback_file
    line = int(loc.get("line") or 1)
    col = int(loc.get("col") or 1)
    return f"{name}:{line}:{col}"


def _qual_type(node: dict, *, prefer_sugared: bool = True) -> str:
    t = node.get("type") or {}
    if prefer_sugared:
        qt = t.get("qualType") or t.get("desugaredQualType") or ""
    else:
        qt = t.get("desugaredQualType") or t.get("qualType") or ""
    return str(qt).strip()


def _split_top_level(s: str, sep: str = ",") -> list[str]:
    """Split ``s`` on ``sep`` outside ``<...>``, ``(...)``, and ``[...]``."""
    parts: list[str] = []
    depth_angle = depth_paren = depth_brack = 0
    start = 0
    for i, ch in enumerate(s):
        if ch == "<":
            depth_angle += 1
        elif ch == ">" and depth_angle > 0:
            depth_angle -= 1
        elif ch == "(":
            depth_paren += 1
        elif ch == ")" and depth_paren > 0:
            depth_paren -= 1
        elif ch == "[":
            depth_brack += 1
        elif ch == "]" and depth_brack > 0:
            depth_brack -= 1
        elif ch == sep and depth_angle == 0 and depth_paren == 0 and depth_brack == 0:
            parts.append(s[start:i].strip())
            start = i + 1
    tail = s[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_scope(s: str) -> list[str]:
    """Split ``a::b<c::d>::e`` on top-level ``::``."""
    parts: list[str] = []
    depth = 0
    i = 0
    start = 0
    while i < len(s):
        ch = s[i]
        if ch == "<":
            depth += 1
        elif ch == ">" and depth > 0:
            depth -= 1
        elif ch == ":" and i + 1 < len(s) and s[i + 1] == ":" and depth == 0:
            seg = s[start:i].strip()
            if seg:
                parts.append(seg)
            i += 2
            start = i
            continue
        i += 1
    tail = s[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _strip_outer_const(q: str) -> tuple[str, bool]:
    """Remove leading/trailing top-level ``const`` (not inside pointers/templates)."""
    q = q.strip()
    const = False
    while True:
        if q.startswith("const "):
            const = True
            q = q[len("const "):].strip()
        elif q.endswith(" const") and not q.endswith("* const"):
            const = True
            q = q[:-len(" const")].strip()
        else:
            break
    return q, const


def _strip_tag_prefix(q: str) -> str:
    for prefix in ("struct ", "class ", "enum ", "typename "):
        if q.startswith(prefix):
            return q[len(prefix):].strip()
    return q


def _parse_type_str(qual: str, at: str) -> Ty:
    """Convert a Clang C++17 ``qualType`` string into ``cpp_csharp.parser.Ty``."""
    q = re.sub(r"\s+", " ", qual.strip())
    if not q:
        return Ty("void")
    # Strip trailing/leading decay annotations produced by Clang in rare dumps.
    if q.endswith("&&"):
        return Ty("rref", (_parse_type_str(q[:-2], at),))
    if q.endswith("&"):
        return Ty("ref", (_parse_type_str(q[:-1], at),))
    # Handle volatile and unsupported primitive qualifiers up front.
    if re.search(r"\bvolatile\b", q):
        reject(at, "volatile is not supported")
    if re.search(r"\blong\s+double\b", q):
        reject(at, "long double is not supported")
    if re.search(r"\bwchar_t\b", q):
        reject(at, "wchar_t is not supported")
    if q.startswith("union "):
        reject(at, "unions are not supported")

    # Array type: e.g. "int [16]" or "const char [6]"
    # "int [2][8]" is 2 arrays of 8, and "int (*)[8]" is a pointer to an array of 8.
    arr_ptr = re.match(r"^(.*?)\s*\(\*\s*(const)?\)\s*((?:\[\d*\])+)$", q)
    if arr_ptr:
        return Ty("ptr", (_parse_type_str(f"{arr_ptr.group(1)} {arr_ptr.group(3)}", at),), bool(arr_ptr.group(2)))
    arr_m = re.match(r"^(.*?)\s*\[(\d*)\]((?:\[\d*\])*)$", q)
    if arr_m and not arr_m.group(1).endswith("("):
        elem = _parse_type_str(f"{arr_m.group(1)} {arr_m.group(3)}", at)
        size_s = arr_m.group(2)
        dim = int(size_s) if size_s else None
        return Ty("carray", (elem, dim))

    # Pointer type: e.g. "int *", "const char *", "int *const"
    if q.endswith("* const"):
        inner = _parse_type_str(q[:-len("* const")], at)
        return Ty("ptr", (inner,), True)
    if q.endswith("*"):
        inner = _parse_type_str(q[:-1], at)
        return Ty("ptr", (inner,), False)

    # Function type: e.g. "int (int, double)" or function pointer "int (*)(int, double)"
    fp_m = re.match(r"^(.*?)\s*\(\*\)\s*\((.*)\)$", q)
    if fp_m:
        ret = _parse_type_str(fp_m.group(1), at)
        arg_list = _split_top_level(fp_m.group(2)) if fp_m.group(2).strip() and fp_m.group(2).strip() != "void" else []
        return Ty("fn", (ret, *(_parse_type_str(a, at) for a in arg_list)))

    q, const = _strip_outer_const(q)
    q = _strip_tag_prefix(q)

    # Normalize standard library aliases (e.g. basic_string<char> -> string).
    if q in _STD_ALIASES:
        alias = _STD_ALIASES[q]
        return Ty("?", ((("std", None), (alias, None)), at), const)

    # Strip default allocator/comparator suffixes Clang prints on desugared STL types.
    q = re.sub(r",\s*std::allocator<[^>]*>", "", q)
    q = re.sub(r",\s*std::char_traits<char>", "", q)

    if q in _BUILTIN_MAP:
        return Ty(_BUILTIN_MAP[q], (), const)

    # Map libstdc++ internal iterator desugaring back to auto so lower.py deduces it.
    if q.startswith("__gnu_cxx::__normal_iterator<"):
        return Ty("auto", (), const)

    # Function-like std::function<R(A...)>
    fn_wrap = re.match(r"^std::function<(.+)>$", q)
    if fn_wrap:
        sig = fn_wrap.group(1).strip()
        paren = sig.find("(")
        if paren > 0 and sig.endswith(")"):
            ret_s = sig[:paren].strip()
            args_s = sig[paren + 1:-1].strip()
            ret = _parse_type_str(ret_s, at)
            params = _split_top_level(args_s) if args_s and args_s != "void" else []
            return Ty("fn", (ret, *(_parse_type_str(a, at) for a in params)), const)

    # Template-qualified or scoped name path.
    if q.startswith("::"):
        q = q[2:].strip()
    segs = _split_scope(q)
    path: list[tuple[str, tuple | None]] = []
    for seg in segs:
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*<(.*)>$", seg)
        if m:
            sname, arg_s = m.group(1), m.group(2).strip()
            raw_args = _split_top_level(arg_s) if arg_s else []
            parsed_args = []
            for ra in raw_args:
                if re.fullmatch(r"-?\d+(?:[uUlL]*)", ra):
                    parsed_args.append(N("num", at, text=ra))
                elif ra in ("true", "false"):
                    parsed_args.append(N("bool", at, value=(ra == "true")))
                else:
                    parsed_args.append(_parse_type_str(ra, at))
            # Rewrite Clang's basic_string<char> -> string
            if sname == "basic_string" and len(parsed_args) >= 1:
                path.append(("string", None))
            elif sname == "basic_string_view" and len(parsed_args) >= 1:
                path.append(("string_view", None))
            else:
                path.append((sname, tuple(parsed_args)))
        else:
            path.append((seg, None))
    # Map bare std::* aliases when Clang emits them without std:: prefix.
    if len(path) == 1 and path[0][0] in _BUILTIN_MAP:
        return Ty(_BUILTIN_MAP[path[0][0]], (), const)
    if len(path) == 1 and path[0][0] in ("size_t", "ptrdiff_t"):
        return Ty("?", ((("std", None), path[0]), at), const)
    return Ty("?", (tuple(path), at), const)


def _extract_method_ret_and_params(qual: str, at: str) -> tuple[Ty, list[Ty]]:
    """Parse ``R (A1, A2) const`` into ``(ret_ty, [param_tys])``."""
    q = qual.strip()
    depth = 0
    angle = 0
    open_idx = -1
    for i, ch in enumerate(q):
        if ch == "<" and depth == 0:
            angle += 1
        elif ch == ">" and depth == 0 and angle > 0:
            angle -= 1
        elif ch == "(" and angle == 0:
            if depth == 0:
                open_idx = i
            depth += 1
        elif ch == ")" and angle == 0:
            depth -= 1
            if depth == 0 and open_idx >= 0:
                ret_s = q[:open_idx].strip()
                args_s = q[open_idx + 1:i].strip()
                if args_s == "..." or args_s.endswith(", ..."):
                    reject(at, "variadic functions are not supported")
                arg_list = _split_top_level(args_s) if args_s and args_s != "void" else []
                return _parse_type_str(ret_s, at), [_parse_type_str(a, at) for a in arg_list]
    return _parse_type_str(q, at), []


def _node_flags(node: dict) -> set[str]:
    flags: set[str] = set()
    sc = node.get("storageClass")
    if sc in ("static", "extern", "inline", "mutable", "register", "thread_local"):
        flags.add(sc)
    if node.get("virtual"):
        flags.add("virtual")
    if node.get("constexpr"):
        flags.add("constexpr")
    if node.get("explicit"):
        flags.add("explicit")
    if node.get("inline"):
        flags.add("inline")
    for ch in node.get("inner") or []:
        ck = ch.get("kind")
        if ck == "OverrideAttr":
            flags.add("override")
        elif ck == "FinalAttr":
            flags.add("final")
    return flags


def _is_const_method(node: dict) -> bool:
    qt = _qual_type(node)
    return bool(re.search(r"\)\s*const\b", qt))


def _decode_str_literal(node: dict) -> str:
    raw = node.get("value", '""')
    if isinstance(raw, str):
        if raw.startswith('"') and raw.endswith('"'):
            try:
                text = json.loads(raw)
                return text.encode("utf-8").decode("latin-1")
            except (ValueError, json.JSONDecodeError):
                return raw[1:-1]
        return raw.encode("utf-8").decode("latin-1")
    return ""


def _int_suffix_for_type(qt: str) -> str:
    if "unsigned long long" in qt:
        return "ull"
    if "long long" in qt:
        return "ll"
    if "unsigned long" in qt:
        return "ul"
    if "long" in qt:
        return "l"
    if "unsigned" in qt:
        return "u"
    return ""


def _parse_scoped_name(raw: str, at: str) -> list[tuple[str, tuple | None]]:
    s = raw.strip()
    if s.startswith("::"):
        s = s[2:]
    out: list[tuple[str, tuple | None]] = []
    for seg in _split_scope(s):
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*<(.*)>$", seg)
        if m:
            ty = _parse_type_str(seg, at)
            if ty.name == "?":
                out.append(ty.args[0][-1])
            else:
                out.append((m.group(1), None))
        else:
            out.append((seg, None))
    return out


class _Converter:
    """Stateful converter from a Clang C++17 JSON AST into ``cpp_csharp.parser`` nodes."""

    def __init__(
        self,
        source_file: str,
        *,
        local_dirs: list[Path] | tuple[Path, ...] = (),
        seen_header_decls: set[tuple] | None = None,
    ):
        self.fallback = source_file
        self.namespaces: dict[str, list[str]] = {}
        self.decls_by_id: dict[str, dict] = {}
        self.decl_ns: dict[str, list[str]] = {}
        self.using_std = False
        self._cur_file: str = source_file
        self._cur_line: int = 1
        self._cur_col: int = 1
        self._local_dirs = [Path(d).resolve() for d in local_dirs]
        self._seen_header_decls = seen_header_decls if seen_header_decls is not None else set()

    def _at(self, node: dict | None, *, update: bool = True) -> str:
        if not node:
            name = Path(self._cur_file).name if self._cur_file else Path(self.fallback).name
            return f"{name}:{self._cur_line}:{self._cur_col}"
        loc = _extract_loc_dict(node)
        raw_file = loc.get("file")
        raw_line = loc.get("line")
        raw_col = loc.get("col")
        if raw_file:
            if update:
                self._cur_file = str(raw_file)
            file_val = str(raw_file)
        else:
            file_val = self._cur_file
        if raw_line is not None:
            line_val = int(raw_line)
            if update:
                self._cur_line = line_val
        else:
            line_val = self._cur_line
        if raw_col is not None:
            col_val = int(raw_col)
            if update:
                self._cur_col = col_val
        else:
            col_val = self._cur_col
        name = Path(file_val).name if file_val else Path(self.fallback).name
        return f"{name}:{line_val}:{col_val}"

    def _is_local_header(self, path: Path) -> bool:
        if not self._local_dirs:
            return False
        posix = path.as_posix()
        if posix.startswith(("/usr/include/", "/usr/lib/", "/usr/local/include/", "/lib/")):
            return False
        return any(path.is_relative_to(d) for d in self._local_dirs)

    def _index_decl(self, node: dict, ns: list[str]) -> None:
        nid = node.get("id")
        if nid:
            self.decls_by_id[nid] = node
            self.decl_ns[nid] = list(ns)
        kind = node.get("kind")
        if kind == "NamespaceDecl":
            name = node.get("name")
            skip_inline = bool(node.get("isInline")) and name == "__cxx11"
            sub = ns + ([name] if name and not skip_inline else [])
            for ch in node.get("inner") or []:
                self._index_decl(ch, sub)
        elif kind == "LinkageSpecDecl":
            for ch in node.get("inner") or []:
                self._index_decl(ch, ns)
        elif kind in ("CXXRecordDecl", "ClassTemplateDecl"):
            cls_name = node.get("name")
            enum_ns = ns + ([cls_name] if cls_name else [])
            for ch in node.get("inner") or []:
                ck = ch.get("kind")
                self._index_decl(ch, enum_ns if ck == "EnumDecl" else ns)
        elif kind == "EnumDecl":
            ename = node.get("name")
            sub = ns + ([ename] if ename and node.get("scopedEnumTag") else [])
            for ch in node.get("inner") or []:
                self._index_decl(ch, sub)

    def convert_tu(self, ast_json: dict) -> list[N]:
        if ast_json.get("kind") != "TranslationUnitDecl":
            raise ValueError(f"expected TranslationUnitDecl, got {ast_json.get('kind')!r}")
        for node in ast_json.get("inner") or []:
            self._index_decl(node, [])
        target_resolved = Path(self.fallback).resolve() if self.fallback and self.fallback != "<clang>" else None
        current_file: Path | None = target_resolved
        items: list[N] = []
        for node in ast_json.get("inner") or []:
            # Update delta-encoded location state even for skipped implicit/system nodes.
            loc = _extract_loc_dict(node)
            if loc.get("file"):
                fp = Path(loc["file"])
                current_file = fp.resolve() if fp.is_absolute() else (target_resolved.parent / fp).resolve() if target_resolved else fp
                self._cur_file = str(loc["file"])
            if loc.get("line") is not None:
                self._cur_line = int(loc["line"])
            if loc.get("col") is not None:
                self._cur_col = int(loc["col"])
            if node.get("isImplicit"):
                continue
            in_target = target_resolved is None or current_file is None or current_file == target_resolved
            in_local_hdr = (
                not in_target
                and current_file is not None
                and self._is_local_header(current_file)
            )
            if not in_target and not in_local_hdr:
                continue
            if not in_local_hdr and "includedFrom" in loc and target_resolved is not None:
                continue
            if in_local_hdr:
                key = (
                    str(current_file),
                    self._cur_line,
                    self._cur_col,
                    node.get("kind", ""),
                    node.get("name", ""),
                )
                if key in self._seen_header_decls:
                    continue
                self._seen_header_decls.add(key)
            items.extend(self.conv_top(node, in_class=None))
        return items

    # -- top-level & declarations ----------------------------------------------------------------------------------

    def conv_top(self, node: dict, *, in_class: str | None) -> list[N]:
        kind = node.get("kind", "")
        at = self._at(node)
        inner = node.get("inner") or []
        name = node.get("name")

        if node.get("isImplicit"):
            return []
        if kind == "EmptyDecl" or kind == "StaticAssertDecl" or kind == "AccessSpecDecl":
            return []
        if kind == "NamespaceDecl":
            path = [name] if name else []
            body: list[N] = []
            for ch in inner:
                body.extend(self.conv_top(ch, in_class=None))
            return [N("namespace", at, path=path, items=body)]
        if kind == "UsingDirectiveDecl":
            ns_name = node.get("nominatedNamespace", {}).get("name") or ""
            if ns_name == "std":
                self.using_std = True
            return [N("using", at, name=ns_name)] if ns_name else []
        if kind == "UsingDecl":
            raw = node.get("name") or ""
            qual = node.get("qualifier") or ""
            parts = _parse_scoped_name(f"{qual}{raw}" if qual else raw, at)
            return [N("usename", at, path=[p for p, _ in parts])] if parts else []
        if kind == "NamespaceAliasDecl":
            reject(at, "a namespace alias is not supported")
        if kind in ("TypeAliasDecl", "TypedefDecl"):
            if not name:
                return []
            ty = _parse_type_str(_qual_type(node, prefer_sugared=True), at)
            # Clang sometimes puts the underlying type in ``type`` directly.
            return [N("alias", at, name=name, type=ty)]
        if kind == "TypeAliasTemplateDecl":
            reject(at, "alias templates are not supported")
        if kind == "EnumDecl":
            return [self.conv_enum(node, at)]
        if kind == "ClassTemplateDecl":
            return self.conv_class_template(node, at)
        if kind == "ClassTemplateSpecializationDecl":
            reject(at, "template specialization is not supported")
        if kind == "ClassTemplatePartialSpecializationDecl":
            reject(at, "template specialization is not supported")
        if kind == "CXXRecordDecl":
            if node.get("tagUsed") == "union":
                reject(at, "unions are not supported")
            if not node.get("completeDefinition"):
                return []
            return [self.conv_class(node, at, template=None)]
        if kind == "FunctionTemplateDecl":
            return self.conv_func_template(node, at, in_class=in_class)
        if kind in ("FunctionDecl", "CXXMethodDecl", "CXXConstructorDecl", "CXXDestructorDecl", "CXXConversionDecl"):
            if kind == "CXXConversionDecl":
                reject(at, "conversion operators are not supported")
            return [self.conv_func(node, at, template=None, in_class=in_class)]
        if kind in ("VarDecl", "FieldDecl"):
            return [self.conv_var(node, at, is_global=(in_class is None), is_field=(kind == "FieldDecl"))]
        if kind == "FriendDecl":
            if any(c.get("kind") in ("FunctionDecl", "CXXMethodDecl") for c in inner):
                out = []
                for c in inner:
                    if c.get("kind") in ("FunctionDecl", "CXXMethodDecl"):
                        fn = self.conv_func(c, at, template=None, in_class=in_class)
                        fn.flags.add("friend")
                        out.append(fn)
                return out
            return []
        if kind == "LinkageSpecDecl":
            out = []
            for ch in inner:
                out.extend(self.conv_top(ch, in_class=in_class))
            return out
        return []

    def conv_enum(self, node: dict, at: str) -> N:
        name = node.get("name")
        scoped = bool(node.get("scopedEnumTag"))
        base_q = (node.get("fixedUnderlyingType") or {}).get("qualType")
        base = _parse_type_str(base_q, at) if base_q else None
        members: list[N] = []
        for ch in node.get("inner") or []:
            if ch.get("kind") == "EnumConstantDecl":
                einner = ch.get("inner") or []
                val_expr = self.conv_expr(einner[0]) if einner else None
                members.append(N("enumerator", self._at(ch), name=ch.get("name"), value=val_expr))
        return N("enum", at, name=name, scoped=scoped, base=base, members=members)

    def _conv_tparams(self, children: list[dict], at: str) -> list[N]:
        tparams: list[N] = []
        for ch in children:
            ck = ch.get("kind")
            if ck == "TemplateTypeParmDecl":
                if ch.get("isParameterPack"):
                    reject(self._at(ch), "variadic templates are not supported")
                default = None
                for sub in ch.get("inner") or []:
                    if sub.get("kind") == "TemplateArgument" and "type" in sub:
                        default = _parse_type_str(sub["type"]["qualType"], at)
                tparams.append(N("tparam", self._at(ch), name=ch.get("name"), value=False, default=default))
            elif ck == "NonTypeTemplateParmDecl":
                if ch.get("isParameterPack"):
                    reject(self._at(ch), "variadic templates are not supported")
                default = None
                for sub in ch.get("inner") or []:
                    if sub.get("kind") not in ("TemplateArgument",):
                        default = self.conv_expr(sub)
                        break
                tparams.append(N("tparam", self._at(ch), name=ch.get("name"), value=True, default=default))
        return tparams

    def conv_class_template(self, node: dict, at: str) -> list[N]:
        inner = node.get("inner") or []
        tparams = self._conv_tparams(inner, at)
        rec = next((c for c in inner if c.get("kind") == "CXXRecordDecl"), None)
        if rec is None:
            return []
        if rec.get("tagUsed") == "union":
            reject(at, "unions are not supported")
        if not rec.get("completeDefinition"):
            return []
        return [self.conv_class(rec, self._at(rec), template=tparams)]

    def conv_class(self, node: dict, at: str, *, template: list[N] | None) -> N:
        name = node.get("name") or ""
        bases: list[Ty] = []
        for b in node.get("bases") or []:
            if b.get("virtual"):
                reject(at, "virtual inheritance is not supported")
            bt = (b.get("type") or {}).get("qualType") or ""
            bases.append(_parse_type_str(bt, at))
        members: list[N] = []
        for ch in node.get("inner") or []:
            ck = ch.get("kind")
            if ch.get("isImplicit") and ck not in ("CXXConstructorDecl", "CXXDestructorDecl"):
                continue
            if ch.get("isImplicit"):
                continue
            members.extend(self.conv_top(ch, in_class=name))
        return N("class", at, name=name, template=template, bases=bases, members=members)

    def conv_func_template(self, node: dict, at: str, *, in_class: str | None) -> list[N]:
        inner = node.get("inner") or []
        tparams = self._conv_tparams(inner, at)
        fn = next(
            (c for c in inner if c.get("kind") in ("FunctionDecl", "CXXMethodDecl", "CXXConstructorDecl")),
            None,
        )
        if fn is None:
            return []
        return [self.conv_func(fn, self._at(fn), template=tparams, in_class=in_class)]

    def conv_func(self, node: dict, at: str, *, template: list[N] | None, in_class: str | None) -> N:
        kind = node.get("kind")
        raw_name = node.get("name") or ""
        flags = _node_flags(node)
        inner = node.get("inner") or []
        if node.get("isVariadic"):
            reject(at, "variadic functions are not supported")

        if kind == "CXXConstructorDecl":
            fname = "()"
            ret = None
        elif kind == "CXXDestructorDecl":
            fname = "~"
            ret = None
        else:
            fname = raw_name
            ret, _ = _extract_method_ret_and_params(_qual_type(node), at)

        params: list[N] = []
        inits: list[N] = []
        body: N | None = None
        for ch in inner:
            ck = ch.get("kind")
            if ck == "ParmVarDecl":
                pat = self._at(ch)
                pty = _parse_type_str(_qual_type(ch), pat)
                if pty.name == "carray":
                    pty = Ty("ptr", (pty.args[0],))
                pinner = ch.get("inner") or []
                default_expr = self.conv_expr(pinner[0]) if pinner and not pinner[0].get("kind", "").endswith("Attr") else None
                params.append(N("param", pat, name=ch.get("name"), type=pty, default=default_expr))
            elif ck == "CXXCtorInitializer":
                cinner = ch.get("inner") or []
                if len(cinner) == 1 and cinner[0].get("kind") == "CXXDefaultInitExpr" and not (cinner[0].get("inner") or []):
                    continue
                if len(cinner) == 1 and cinner[0].get("kind") == "CXXConstructExpr":
                    sub_args = cinner[0].get("inner") or []
                    if sub_args and all(a.get("kind") == "CXXDefaultInitExpr" and not (a.get("inner") or []) for a in sub_args):
                        continue
                mem_info = ch.get("memberDecl") or ch.get("anyInit") or {}
                mname = mem_info.get("name") or ch.get("baseInit", {}).get("qualType", "")
                if "::" in mname:
                    mname = mname.split("::")[-1]
                args: list[N] = []
                brace = False
                if len(cinner) == 1 and cinner[0].get("kind") in ("CXXConstructExpr", "InitListExpr"):
                    if cinner[0].get("kind") == "InitListExpr":
                        brace = True
                        args = [
                            self.conv_expr(a) for a in (cinner[0].get("inner") or [])
                            if a.get("kind") not in ("CXXDefaultInitExpr", "ImplicitValueInitExpr") or (a.get("inner") or [])
                        ]
                    else:
                        args = [
                            self.conv_expr(a) for a in (cinner[0].get("inner") or [])
                            if a.get("kind") != "CXXDefaultArgExpr"
                        ]
                else:
                    args = [self.conv_expr(a) for a in cinner]
                inits.append(N("meminit", self._at(ch), name=mname, targs=None, args=args, brace=brace))
            elif ck == "CompoundStmt":
                body = self.conv_stmt(ch)

        pure = bool(node.get("pure"))
        gone = "default" if node.get("explicitlyDefaulted") else ("delete" if node.get("explicitlyDeleted") else None)
        if body is None and gone == "default" and kind == "CXXConstructorDecl" and not params:
            pass
        scope: list[tuple[str, tuple | None]] = []
        if in_class is None and node.get("parentDeclContextId") and kind in ("CXXMethodDecl", "CXXConstructorDecl", "CXXDestructorDecl"):
            parent = self.decls_by_id.get(node["parentDeclContextId"])
            if parent and parent.get("name"):
                scope = [(parent["name"], None)]
        return N(
            "func", at, name=fname, ret=ret, params=params,
            const=_is_const_method(node), pure=pure, gone=gone,
            inits=inits, body=body, template=template, flags=flags, scope=scope,
        )

    def conv_var(self, node: dict, at: str, *, is_global: bool = False, is_field: bool = False) -> N:
        flags = _node_flags(node)
        ty = _parse_type_str(_qual_type(node), at)
        if "constexpr" in flags and not ty.const:
            ty = Ty(ty.name, ty.args, True)
        inner = [c for c in (node.get("inner") or []) if not c.get("kind", "").endswith("Attr")]
        if not inner:
            how, init = "default", None
        else:
            init_node = inner[0]
            if node.get("init") == "list" or init_node.get("kind") == "InitListExpr":
                how, init = "brace", self.conv_expr(init_node)
            elif node.get("init") == "call" and init_node.get("kind") == "CXXConstructExpr":
                how, init = "paren", [self.conv_expr(a) for a in (init_node.get("inner") or [])]
            else:
                how, init = "copy", self.conv_expr(init_node)
        static = is_global or ("static" in flags)
        return N(
            "var", at, name=node.get("name"), names=None, type=ty, init=init,
            how=how, static=static, flags=flags, scope=[], template=None,
        )

    # -- statements ------------------------------------------------------------------------------------------------

    def conv_stmt(self, node: dict | None) -> N:
        if node is None:
            return N("block", self._at(None), items=[])
        kind = node.get("kind", "")
        at = self._at(node)
        inner = node.get("inner") or []

        if kind == "NullStmt":
            return N("block", at, items=[])
        if kind == "CompoundStmt":
            return N("block", at, items=[self.conv_stmt(s) for s in inner if s])
        if kind == "DeclStmt":
            vars_out: list[N] = []
            locals_out: list[N] = []
            for d in inner:
                if d.get("kind") == "VarDecl":
                    vars_out.append(self.conv_var(d, self._at(d)))
                else:
                    locals_out.extend(self.conv_top(d, in_class="__local__"))
            if locals_out and not vars_out:
                return N("local", at, items=locals_out)
            if locals_out:
                return N("block", at, items=[N("local", at, items=locals_out), N("vars", at, vars=vars_out)])
            return N("vars", at, vars=vars_out)
        if kind == "ReturnStmt":
            return N("return", at, e=self.conv_expr(inner[0]) if inner else None)
        if kind == "BreakStmt":
            return N("break", at)
        if kind == "ContinueStmt":
            return N("continue", at)
        if kind == "GotoStmt":
            reject(at, "goto is not supported")
        if kind in ("GCCAsmStmt", "MSAsmStmt"):
            reject(at, "asm is not supported")
        if kind == "IfStmt":
            if node.get("isConstexpr"):
                reject(at, "if constexpr is not supported")
            idx = 0
            init = None
            if node.get("hasInit") and idx < len(inner):
                init = self.conv_stmt(inner[idx])
                idx += 1
            if node.get("hasVar") and idx < len(inner):
                cond = self.conv_stmt(inner[idx])
                idx += 1
            else:
                cond = self.conv_expr(inner[idx]) if idx < len(inner) else N("bool", at, value=False)
                idx += 1
            yes = self.conv_stmt(inner[idx]) if idx < len(inner) else N("block", at, items=[])
            idx += 1
            no = self.conv_stmt(inner[idx]) if idx < len(inner) and node.get("hasElse", idx < len(inner)) else None
            return N("if", at, init=init, cond=cond, yes=yes, no=no)
        if kind == "WhileStmt":
            idx = 0
            if node.get("hasVar") and idx < len(inner):
                cond = self.conv_stmt(inner[idx])
                idx += 1
            else:
                cond = self.conv_expr(inner[idx]) if idx < len(inner) else N("bool", at, value=False)
                idx += 1
            body = self.conv_stmt(inner[idx]) if idx < len(inner) else N("block", at, items=[])
            return N("while", at, cond=cond, body=body)
        if kind == "DoStmt":
            body = self.conv_stmt(inner[0]) if len(inner) > 0 else N("block", at, items=[])
            cond = self.conv_expr(inner[1]) if len(inner) > 1 else N("bool", at, value=False)
            return N("do", at, cond=cond, body=body)
        if kind == "ForStmt":
            # Clang JSON ForStmt inner: [init, condVar, cond, inc, body]
            def _slot(i: int) -> dict | None:
                return inner[i] if i < len(inner) and inner[i] else None
            init_n = _slot(0)
            init = self.conv_stmt(init_n) if init_n and init_n.get("kind") else None
            cond_n = _slot(2)
            cond = self.conv_expr(cond_n) if cond_n and cond_n.get("kind") else None
            step_n = _slot(3)
            step = self.conv_expr(step_n) if step_n and step_n.get("kind") else None
            body_n = _slot(4)
            body = self.conv_stmt(body_n) if body_n and body_n.get("kind") else N("block", at, items=[])
            return N("for", at, init=init, cond=cond, step=step, body=body)
        if kind == "CXXForRangeStmt":
            # Find range expression and loop variable.
            over = None
            var_decl = None
            body_n = None
            for ch in inner:
                ck = ch.get("kind")
                if ck == "DeclStmt" and over is None:
                    sub = (ch.get("inner") or [{}])[0]
                    if sub.get("name", "").startswith("__range"):
                        sinner = sub.get("inner") or []
                        over = self.conv_expr(sinner[0]) if sinner else None
                    elif var_decl is None:
                        var_decl = sub
                elif ck == "CompoundStmt" or (body_n is None and ck in ("ReturnStmt", "IfStmt", "ForStmt", "WhileStmt", "CallExpr")):
                    body_n = ch
            if var_decl is None:
                for ch in inner:
                    if ch.get("kind") == "DeclStmt":
                        sub = (ch.get("inner") or [{}])[0]
                        if not sub.get("name", "").startswith("__"):
                            var_decl = sub
            if var_decl is None or over is None:
                reject(at, "unsupported range-based for statement")
            vd = self.conv_var(var_decl, self._at(var_decl))
            vd.init = None
            vd.how = "default"
            return N("each", at, var=N("vars", at, vars=[vd]), over=over, body=self.conv_stmt(body_n))
        if kind == "SwitchStmt":
            idx = 0
            init = None
            if node.get("hasInit") and idx < len(inner):
                init = self.conv_stmt(inner[idx])
                idx += 1
            cond = self.conv_expr(inner[idx]) if idx < len(inner) else N("num", at, text="0")
            idx += 1
            sw_body = inner[idx] if idx < len(inner) else {"kind": "CompoundStmt", "inner": []}
            sections = self._conv_switch_sections(sw_body, at)
            return N("switch", at, init=init, cond=cond, sections=sections)
        if kind == "CXXTryStmt":
            body = self.conv_stmt(inner[0]) if inner else N("block", at, items=[])
            handlers: list[N] = []
            for ch in inner[1:]:
                if ch.get("kind") == "CXXCatchStmt":
                    cinner = ch.get("inner") or []
                    if len(cinner) >= 2 and cinner[0].get("kind") == "VarDecl":
                        vd = cinner[0]
                        ht = _parse_type_str(_qual_type(vd), self._at(vd))
                        hname = vd.get("name")
                        hbody = self.conv_stmt(cinner[1])
                    else:
                        ht = hname = None
                        hbody = self.conv_stmt(cinner[-1]) if cinner else N("block", at, items=[])
                    handlers.append(N("handler", self._at(ch), type=ht, name=hname, body=hbody))
            return N("try", at, body=body, handlers=handlers)
        return N("expr", at, e=self.conv_expr(node))

    def _conv_switch_sections(self, sw_body: dict, at: str) -> list[N]:
        sections: list[N] = []
        raw_stmts = sw_body.get("inner") or [] if sw_body.get("kind") == "CompoundStmt" else [sw_body]

        def _feed(stmt: dict) -> None:
            sk = stmt.get("kind")
            sat = self._at(stmt)
            sinner = stmt.get("inner") or []
            if sk == "CaseStmt":
                label = self.conv_expr(sinner[0]) if sinner else N("num", sat, text="0")
                if sections and not sections[-1].body:
                    sections[-1].labels.append(label)
                else:
                    sections.append(N("section", sat, labels=[label], body=[]))
                for tail in sinner[1:]:
                    if tail.get("kind") in ("CaseStmt", "DefaultStmt"):
                        _feed(tail)
                    else:
                        sections[-1].body.append(self.conv_stmt(tail))
            elif sk == "DefaultStmt":
                if sections and not sections[-1].body:
                    sections[-1].labels.append(None)
                else:
                    sections.append(N("section", sat, labels=[None], body=[]))
                for tail in sinner:
                    if tail.get("kind") in ("CaseStmt", "DefaultStmt"):
                        _feed(tail)
                    else:
                        sections[-1].body.append(self.conv_stmt(tail))
            elif sections:
                sections[-1].body.append(self.conv_stmt(stmt))
            else:
                reject(sat, "a statement before the first case is not supported")

        for s in raw_stmts:
            _feed(s)
        return sections

    # -- expressions -----------------------------------------------------------------------------------------------

    def _default_value_expr(self, node: dict, at: str) -> N:
        qt = _qual_type(node)
        ty = _parse_type_str(qt, at)
        if ty.name == "bool":
            return N("bool", at, value=False)
        if ty.name == "char":
            return N("chr", at, value=0)
        if ty.name == "float":
            return N("num", at, text="0.0f")
        if ty.name == "double":
            return N("num", at, text="0.0")
        if ty.name in ("schar", "uchar", "short", "ushort", "int", "uint", "long", "ulong", "llong", "ullong"):
            return N("num", at, text="0")
        if ty.name in ("ptr", "null"):
            return N("null", at)
        if ty.name == "carray":
            return N("list", at, items=[])
        return N("make", at, type=ty, brace=True, args=[])

    def conv_expr(self, node: dict | None) -> N:
        if node is None:
            return N("null", self._at(None))
        kind = node.get("kind", "")
        at = self._at(node)
        inner = node.get("inner") or []

        # Transparent wrapper expressions inserted by Clang's semantic analysis.
        if kind in (
            "ImplicitCastExpr", "ExprWithCleanups", "FullExpr",
            "MaterializeTemporaryExpr", "CXXBindTemporaryExpr", "ConstantExpr",
            "SubstNonTypeTemplateParmExpr", "PackExpansionExpr", "CXXDefaultArgExpr",
            "CXXDefaultInitExpr",
        ):
            if inner:
                return self.conv_expr(inner[0])
            if kind == "ConstantExpr" and "value" in node:
                return N("num", at, text=str(node["value"]))
            if kind == "CXXDefaultInitExpr":
                return self._default_value_expr(node, at)
            return N("null", at)
        if kind == "ImplicitValueInitExpr":
            return self._default_value_expr(node, at)
        if kind == "ParenExpr":
            return N("paren", at, e=self.conv_expr(inner[0]))
        if kind == "IntegerLiteral":
            qt = _qual_type(node)
            val = str(node.get("value", "0"))
            suf = _int_suffix_for_type(qt)
            return N("num", at, text=f"{val}{suf}")
        if kind == "FloatingLiteral":
            qt = _qual_type(node)
            val = str(node.get("value", "0.0"))
            if not val.lower().startswith("0x") and not any(ch in val for ch in ".eE"):
                val += ".0"
            if qt == "float" and not val.endswith(("f", "F")):
                val += "f"
            return N("num", at, text=val)
        if kind == "CXXBoolLiteralExpr":
            return N("bool", at, value=bool(node.get("value")))
        if kind == "CXXNullPtrLiteralExpr":
            return N("null", at)
        if kind == "CXXThisExpr":
            return N("this", at)
        if kind == "CharacterLiteral":
            return N("chr", at, value=int(node.get("value", 0)))
        if kind == "StringLiteral":
            return N("str", at, value=_decode_str_literal(node))
        if kind == "DeclRefExpr":
            return self._conv_decl_ref(node, at)
        if kind == "BinaryOperator":
            op = node.get("opcode", "+")
            if op == ",":
                return N("comma", at, parts=[self.conv_expr(inner[0]), self.conv_expr(inner[1])])
            if op == "=":
                return N("assign", at, op="=", a=self.conv_expr(inner[0]), b=self.conv_expr(inner[1]))
            return N("bin", at, op=op, a=self.conv_expr(inner[0]), b=self.conv_expr(inner[1]))
        if kind == "CompoundAssignOperator":
            return N("assign", at, op=node.get("opcode", "+="), a=self.conv_expr(inner[0]), b=self.conv_expr(inner[1]))
        if kind == "CXXOperatorCallExpr":
            return self._conv_cxx_operator_call(node, at, inner)
        if kind == "UnaryOperator":
            op = node.get("opcode", "+")
            if node.get("isPostfix"):
                return N("post", at, op=op, e=self.conv_expr(inner[0]))
            return N("un", at, op=op, e=self.conv_expr(inner[0]))
        if kind == "ConditionalOperator":
            return N("cond", at, c=self.conv_expr(inner[0]), a=self.conv_expr(inner[1]), b=self.conv_expr(inner[2]))
        if kind == "CXXMemberCallExpr":
            if (
                inner
                and inner[0].get("kind") == "MemberExpr"
                and str(inner[0].get("name") or "") in ("operator bool", "operator _Bool")
                and (inner[0].get("inner") or [])
                and len(inner) == 1
            ):
                return self.conv_expr(inner[0]["inner"][0])
            callee = self.conv_expr(inner[0])
            args = [self.conv_expr(a) for a in inner[1:] if a.get("kind") != "CXXDefaultArgExpr"]
            return N("call", at, f=callee, args=args)
        if kind == "CallExpr":
            callee = self.conv_expr(inner[0])
            args = [self.conv_expr(a) for a in inner[1:] if a.get("kind") != "CXXDefaultArgExpr"]
            return N("call", at, f=callee, args=args)
        if kind == "ArraySubscriptExpr":
            return N("idx", at, e=self.conv_expr(inner[0]), i=self.conv_expr(inner[1]))
        if kind == "MemberExpr":
            base = self.conv_expr(inner[0])
            mname = str(node.get("name") or "")
            arrow = bool(node.get("isArrow"))
            return N("mem", at, e=base, name=mname, arrow=arrow, targs=None)
        if kind in ("CStyleCastExpr", "CXXStaticCastExpr", "CXXDynamicCastExpr", "CXXConstCastExpr", "CXXReinterpretCastExpr", "CXXFunctionalCastExpr"):
            if kind == "CXXReinterpretCastExpr":
                reject(at, "reinterpret_cast is not supported")
            how_map = {
                "CStyleCastExpr": "c",
                "CXXFunctionalCastExpr": "c",
                "CXXStaticCastExpr": "static_cast",
                "CXXDynamicCastExpr": "dynamic_cast",
                "CXXConstCastExpr": "const_cast",
            }
            ty = _parse_type_str(_qual_type(node), at)
            return N("cast", at, how=how_map[kind], type=ty, e=self.conv_expr(inner[0]))
        if kind == "CXXConstructExpr":
            ty = _parse_type_str(_qual_type(node), at)
            if len(inner) == 1:
                cur = inner[0]
                while cur.get("kind") == "ImplicitCastExpr" and (cur.get("inner") or []):
                    if cur.get("castKind") == "DerivedToBase":
                        return self.conv_expr(cur)
                    cur = cur["inner"][0]
            args = [self.conv_expr(a) for a in inner if a.get("kind") != "CXXDefaultArgExpr"]
            if len(args) == 1 and ty.name == args[0].kind:
                return args[0]
            return N("make", at, type=ty, brace=False, args=args)
        if kind == "CXXTemporaryObjectExpr":
            ty = _parse_type_str(_qual_type(node), at)
            args = [self.conv_expr(a) for a in inner if a.get("kind") != "CXXDefaultArgExpr"]
            return N("make", at, type=ty, brace=bool(node.get("listInitialization")), args=args)
        if kind == "InitListExpr":
            filtered = [
                a for a in inner
                if not (a.get("kind") in ("ImplicitValueInitExpr", "CXXDefaultInitExpr") and not (a.get("inner") or []))
            ]
            return N("list", at, items=[self.conv_expr(a) for a in filtered])
        if kind == "CXXStdInitializerListExpr":
            return self.conv_expr(inner[0]) if inner else N("list", at, items=[])
        if kind == "CXXNewExpr":
            ty = _parse_type_str(_qual_type(node), at)
            if ty.name == "ptr":
                ty = ty.args[0]
            if node.get("isArray"):
                size = self.conv_expr(inner[0]) if inner else N("num", at, text="0")
                init = self.conv_expr(inner[1]) if len(inner) > 1 else None
                return N("newarray", at, type=ty, size=size, init=init)
            args = [self.conv_expr(a) for a in inner]
            return N("new", at, type=ty, args=args)
        if kind == "CXXDeleteExpr":
            return N("delete", at, e=self.conv_expr(inner[0]), many=bool(node.get("isArray")))
        if kind == "CXXThrowExpr":
            return N("throw", at, e=self.conv_expr(inner[0]) if inner else None)
        if kind == "UnaryExprOrTypeTraitExpr":
            if inner:
                return N("sizeof", at, e=self.conv_expr(inner[0]))
            arg_q = (node.get("argType") or {}).get("qualType") or "int"
            return N("sizeof", at, type=_parse_type_str(arg_q, at))
        if kind == "LambdaExpr":
            return self._conv_lambda(node, at, inner)
        if kind == "CXXDependentScopeMemberExpr":
            return N("mem", at, e=self.conv_expr(inner[0]), name=str(node.get("member") or ""), arrow=bool(node.get("isArrow")), targs=None)
        if kind == "CXXUnresolvedConstructExpr":
            ty = _parse_type_str(_qual_type(node), at)
            return N("make", at, type=ty, brace=False, args=[self.conv_expr(a) for a in inner])
        reject(at, f"unsupported Clang expression {kind}")

    def _conv_decl_ref(self, node: dict, at: str) -> N:
        ref = node.get("referencedDecl") or {}
        name = str(ref.get("name") or node.get("name") or "")
        rid = ref.get("id")
        path: list[tuple[str, tuple | None]] = []
        outermost = False
        if rid and rid in self.decl_ns and self.decl_ns[rid]:
            path = [(seg, None) for seg in self.decl_ns[rid]]
        elif node.get("qualifier"):
            path = _parse_scoped_name(str(node["qualifier"]), at)
        # Preserve template arguments on instantiated function references if Clang provides them.
        targs: tuple | None = None
        if ref.get("kind") == "FunctionDecl" and ref.get("templateArgs"):
            raw_targs = []
            for ta in ref["templateArgs"]:
                if "type" in ta:
                    raw_targs.append(_parse_type_str(ta["type"]["qualType"], at))
                elif "value" in ta:
                    raw_targs.append(N("num", at, text=str(ta["value"])))
            targs = tuple(raw_targs) if raw_targs else None
        path.append((name, targs))
        return N("name", at, path=path, outermost=outermost)

    def _conv_cxx_operator_call(self, node: dict, at: str, inner: list[dict]) -> N:
        if not inner:
            reject(at, "empty CXXOperatorCallExpr")
        op_node = inner[0]
        args = inner[1:]
        # Find the referenced operator symbol (e.g. "operator<<", "operator[]", "operator+").
        ref = op_node.get("referencedDecl") or {}
        if op_node.get("kind") in ("ImplicitCastExpr", "DeclRefExpr"):
            cur = op_node
            while cur.get("kind") == "ImplicitCastExpr" and cur.get("inner"):
                cur = cur["inner"][0]
            ref = cur.get("referencedDecl") or ref
        op_name = str(ref.get("name") or "")
        sym = op_name[len("operator"):].strip() if op_name.startswith("operator") else op_name
        if sym == "[]" and len(args) == 2:
            return N("idx", at, e=self.conv_expr(args[0]), i=self.conv_expr(args[1]))
        if sym == "=" and len(args) == 2:
            return N("assign", at, op="=", a=self.conv_expr(args[0]), b=self.conv_expr(args[1]))
        if sym in ("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=") and len(args) == 2:
            return N("assign", at, op=sym, a=self.conv_expr(args[0]), b=self.conv_expr(args[1]))
        if sym in ("+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>", "==", "!=", "<", ">", "<=", ">=", "&&", "||") and len(args) == 2:
            return N("bin", at, op=sym, a=self.conv_expr(args[0]), b=self.conv_expr(args[1]))
        if sym in ("!", "~", "-", "+", "*", "&", "++", "--") and len(args) == 1:
            return N("un", at, op=sym, e=self.conv_expr(args[0]))
        if sym in ("++", "--") and len(args) == 2:
            return N("post", at, op=sym, e=self.conv_expr(args[0]))
        if sym == "()" and len(args) >= 1:
            return N("call", at, f=self.conv_expr(args[0]), args=[self.conv_expr(a) for a in args[1:]])
        return N("call", at, f=self.conv_expr(op_node), args=[self.conv_expr(a) for a in args])

    def _conv_lambda(self, node: dict, at: str, inner: list[dict]) -> N:
        rec = next((c for c in inner if c.get("kind") == "CXXRecordDecl"), None)
        if rec is None:
            reject(at, "unsupported lambda expression")
        call_op = next(
            (m for m in (rec.get("inner") or []) if m.get("kind") == "CXXMethodDecl" and m.get("name") == "operator()"),
            None,
        )
        if call_op is None:
            reject(at, "unsupported lambda expression")
        fn = self.conv_func(call_op, at, template=None, in_class=rec.get("name"))
        default = None
        captures = []
        cd = node.get("captureDefault")
        if cd in ("=", "bycopy"):
            default = "="
        elif cd in ("&", "byref"):
            default = "&"
        return N(
            "lambda", at, default=default, captures=captures,
            params=fn.params, mutable=not fn.const, ret=fn.ret, body=fn.body,
        )


def clang_json_to_ast(
    ast_json: dict,
    source_file: str | None = None,
    *,
    local_dirs: list[Path] | tuple[Path, ...] = (),
    seen_header_decls: set[tuple] | None = None,
) -> list[N]:
    """Convert a Clang ``-ast-dump=json`` TranslationUnitDecl into ``cpp_csharp.parser`` nodes."""
    return _Converter(
        str(source_file or "<clang>"),
        local_dirs=local_dirs,
        seen_header_decls=seen_header_decls,
    ).convert_tu(ast_json)


def find_clangxx() -> str | None:
    """Locate ``clang++`` on PATH."""
    return shutil.which("clang++")


def parse_cpp_with_clang(
    paths: list[Path],
    include_dirs: list[Path] | tuple[Path, ...] = (),
    *,
    compile_commands: Path | None = None,
    defines: list[str] | tuple[str, ...] = (),
    extra_flags: list[str] | tuple[str, ...] = (),
    timeout: int = 60,
) -> list[N]:
    """Run ``clang++ -std=c++17 -Xclang -ast-dump=json -fsyntax-only`` on each unit and convert to ``N`` nodes."""
    clangxx = find_clangxx()
    if not clangxx:
        raise ValueError("clang++ is not installed on PATH")
    cc_flags = load_compile_commands(Path(compile_commands)) if compile_commands is not None else {}
    local_dirs = sorted({Path(p).resolve().parent for p in paths} | {Path(d).resolve() for d in include_dirs})
    seen_header_decls: set[tuple] = set()
    items: list[N] = []
    for raw_path in paths:
        src = Path(raw_path).resolve()
        cmd = [
            clangxx,
            *clang_target("g++"),
            "-std=c++17",
            "-fsyntax-only",
            "-Xclang", "-ast-dump=json",
        ]
        for d in include_dirs:
            cmd += ["-I", str(d)]
        for df in defines:
            cmd += [f"-D{df}"]
        cmd += cc_flags.get(src, [])
        cmd += list(extra_flags)
        cmd.append(str(src))
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode:
            raise ValueError(f"clang++ failed on {src.name}:\n{(proc.stderr or proc.stdout)[-3000:]}")
        data = json.loads(proc.stdout)
        items.extend(
            clang_json_to_ast(
                data,
                source_file=str(src),
                local_dirs=local_dirs,
                seen_header_decls=seen_header_decls,
            )
        )
    return items
