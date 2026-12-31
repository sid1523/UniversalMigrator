"""Clang JSON AST frontend for ``umig c-rust`` with ``compile_commands.json`` support.

Converts Clang's attributed ``-ast-dump=json`` tree into ``pycparser.c_ast`` nodes
so the existing safe-Rust lowering pipeline (``lower.py``, ``expressions.py``,
``project.py``, ``ffi.py``) works unchanged while unlocking full C11 preprocessing,
macros, system headers, and real build-database flags.
"""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from pycparser import c_ast as c
from pycparser.c_parser import Coord

from compiler_pipeline.routes.conformance import clang_target

_TYPE_TOKEN_RE = re.compile(r"\s+|\*|const\b|volatile\b|restrict\b|_Atomic\b|\[[^\]]*\]|[A-Za-z_][A-Za-z0-9_]*")
_LOCAL_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.MULTILINE)
_SYSTEM_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*<([^>]+)>', re.MULTILINE)

_C_TYPE_KEYWORDS = frozenset({
    "void", "char", "signed", "unsigned", "short", "int", "long", "float", "double",
    "bool", "_Bool", "const", "volatile", "restrict", "_Atomic", "struct", "enum", "union",
})
_PORTABLE_TYPES = frozenset({
    "int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t", "uint32_t",
    "int64_t", "uint64_t", "size_t", "ssize_t", "ptrdiff_t", "intptr_t", "uintptr_t",
    "time_t", "clock_t", "off_t", "pid_t", "mode_t", "sig_atomic_t",
    "bool", "_Bool", "FILE", "va_list",
})
_ASSERT_CALLEES = frozenset({"__assert_fail", "__assert_rtn", "__assert", "__assert_func", "_assert"})
_ERRNO_CALLEES = frozenset({"__errno_location", "__error", "_errno"})
_TRANSPARENT_EXPRS = frozenset({
    "ImplicitCastExpr",
    "ExprWithCleanups",
    "FullExpr",
    "MaterializeTemporaryExpr",
    "ConstantExpr",
})
_QUAL_KEYWORDS = frozenset({"const", "volatile", "restrict"})


def load_compile_commands(path: Path) -> dict[Path, list[str]]:
    """Parse ``compile_commands.json`` and return per-file ``-I`` / ``-D`` flags."""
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
            tokens = shlex.split(entry["command"], posix=True)
        else:
            continue
        flags: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("-I", "-isystem", "-D", "-U") and i + 1 < len(tokens):
                arg = tokens[i + 1]
                if tok in ("-I", "-isystem"):
                    p = Path(arg)
                    flags.append(f"-I{(p if p.is_absolute() else directory / p).resolve()}")
                else:
                    flags.append(f"{tok}{arg}")
                i += 2
                continue
            if tok.startswith("-I") and len(tok) > 2:
                p = Path(tok[2:])
                flags.append(f"-I{(p if p.is_absolute() else directory / p).resolve()}")
            elif tok.startswith(("-D", "-U")) and len(tok) > 2:
                flags.append(tok)
            i += 1
        result[resolved] = flags
    return result


def _strip_comments_for_includes(text: str) -> str:
    """Blank out block and line comments before scanning ``#include`` lines."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            if end < 0:
                break
            out.append(" " * (end + 2 - i))
            i = end + 2
            continue
        if ch == "/" and nxt == "/":
            end = text.find("\n", i + 2)
            if end < 0:
                break
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _validate_local_includes(src: Path, allowed_roots: list[Path]) -> None:
    """Reject local ``#include "..."`` directives that resolve outside ``allowed_roots``."""
    visited: set[Path] = set()
    roots = [r.resolve() for r in allowed_roots]

    def _is_within_roots(candidate: Path) -> bool:
        return any(candidate == r or candidate.is_relative_to(r) for r in roots)

    def _scan(file_path: Path) -> None:
        resolved = file_path.resolve()
        if resolved in visited:
            return
        visited.add(resolved)
        try:
            text = _strip_comments_for_includes(resolved.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            return
        for match in _LOCAL_INCLUDE_RE.finditer(text):
            raw = match.group(1)
            raw_path = Path(raw)
            if raw_path.is_absolute():
                if not _is_within_roots(raw_path.resolve()):
                    raise ValueError(f"{resolved.name}: include escapes allowed directories: {raw}")
                _scan(raw_path.resolve())
                continue
            search_dirs = [resolved.parent, *roots]
            found: Path | None = None
            for base in search_dirs:
                cand = (base / raw_path).resolve()
                if cand.is_file():
                    found = cand
                    break
            if found is None:
                cand = (resolved.parent / raw_path).resolve()
                if ".." in raw_path.parts and not _is_within_roots(cand):
                    raise ValueError(f"{resolved.name}: include escapes allowed directories: {raw}")
                continue
            if not _is_within_roots(found):
                raise ValueError(f"{resolved.name}: include escapes allowed directories: {raw}")
            _scan(found)

    _scan(src)


def _c_string_lit(raw: str) -> str:
    """Format a Python string as a C narrow string literal supported by ``c_rust.types.literal``."""
    parts: list[str] = []
    for ch in raw:
        code = ord(ch)
        if ch == '"':
            parts.append('\\"')
        elif ch == "\\":
            parts.append("\\\\")
        elif ch == "\n":
            parts.append("\\n")
        elif ch == "\r":
            parts.append("\\r")
        elif ch == "\t":
            parts.append("\\t")
        elif ch == "\a":
            parts.append("\\a")
        elif ch == "\b":
            parts.append("\\b")
        elif ch == "\f":
            parts.append("\\f")
        elif ch == "\v":
            parts.append("\\v")
        elif 32 <= code < 127:
            parts.append(ch)
        else:
            # Use fixed-width 3-digit octal so c_rust.types.literal() does not
            # greedily consume following hex digits (e.g. "\xffab").
            parts.append(f"\\{code & 0xFF:03o}")
    return '"' + "".join(parts) + '"'


def _extract_loc_dict(node: dict) -> dict:
    loc = node.get("loc") or {}
    exp = loc.get("expansionLoc")
    if isinstance(exp, dict) and (exp.get("file") or exp.get("line") is not None or exp.get("col") is not None):
        return exp
    if not loc:
        rng = (node.get("range") or {}).get("begin") or {}
        exp_r = rng.get("expansionLoc")
        if isinstance(exp_r, dict) and (exp_r.get("file") or exp_r.get("line") is not None or exp_r.get("col") is not None):
            return exp_r
        if isinstance(rng, dict):
            return rng
    return loc


def _is_portable_qual_type(qual: str) -> bool:
    """True when ``qual`` uses only C keywords and portable fixed-width/POSIX typedefs."""
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", qual)
    if not tokens:
        return False
    prev_was_tag = False
    for tok in tokens:
        if prev_was_tag:
            prev_was_tag = False
            continue
        if tok in ("struct", "enum", "union"):
            prev_was_tag = True
            continue
        if tok not in _C_TYPE_KEYWORDS and tok not in _PORTABLE_TYPES:
            return False
    return True


def _qual_type(node: dict, known_typedefs: set[str] | None = None) -> str:
    t = node.get("type") or {}
    sugared = str(t.get("qualType") or "").strip()
    desugared = str(t.get("desugaredQualType") or "").strip()
    if sugared and _is_portable_qual_type(sugared):
        return sugared
    if sugared and ("(unnamed" in desugared or "(anonymous" in desugared):
        return sugared
    if sugared and known_typedefs:
        ident_tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sugared)
        if any(tok in known_typedefs for tok in ident_tokens):
            return sugared
    if desugared:
        return desugared
    return sugared or "int"


def _strip_outer_quals(q: str) -> tuple[str, list[str]]:
    """Strip top-level ``const`` / ``volatile`` / ``restrict`` from a non-pointer type string."""
    quals: list[str] = []
    cur = q.strip()
    for kw in ("const", "volatile", "restrict"):
        if re.search(rf"\b{kw}\b", cur):
            quals.append(kw)
            cur = re.sub(rf"\b{kw}\b", " ", cur)
    cur = re.sub(r"\s+", " ", cur).strip()
    return cur, quals


def _split_top_level_commas(s: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(s[start:i].strip())
            start = i + 1
    tail = s[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_type(qual: str, name: str | None, coord: Coord) -> tuple[object, list[str]]:
    """Convert a Clang C type string into a ``pycparser`` type node tree.

    Returns ``(type_node, decl_quals)`` where ``decl_quals`` are the qualifiers
    belonging on the enclosing ``c.Decl`` (e.g. ``["const"]`` for ``const uint8_t[16]``
    or ``uint8_t * const``).
    """
    q = re.sub(r"\s+", " ", qual.strip())
    if not q:
        q = "int"

    # Function pointer type: e.g. "int (*)(int, double)"
    fp_match = re.match(r"^(.*?)\s*\(\s*\*\s*((?:const|volatile|restrict|\s)*)\)\s*\((.*)\)$", q)
    if fp_match:
        ret_q = fp_match.group(1).strip()
        ptr_quals = [tok for tok in fp_match.group(2).split() if tok in _QUAL_KEYWORDS]
        args_s = fp_match.group(3).strip()
        ret_node, _ = _parse_type(ret_q, name, coord)
        params = []
        if args_s and args_s != "void":
            for arg_q in _split_top_level_commas(args_s):
                if arg_q == "...":
                    params.append(c.EllipsisParam(coord))
                else:
                    aty, aquals = _parse_type(arg_q, None, coord)
                    params.append(c.Typename(None, aquals, None, aty, coord))
        plist = c.ParamList(params, coord) if params else None
        return c.PtrDecl(ptr_quals, c.FuncDecl(plist, ret_node, coord), coord), ptr_quals

    # Array type: e.g. "int [16]", "unsigned char [2][8]", "const unsigned char []"
    # "int [2][8]" is 2 arrays of 8, and "int (*)[8]" (how a parameter `int a[][8]` prints) is a pointer to 8.
    arr_ptr = re.match(r"^(.*?)\s*\(\s*\*\s*((?:const|volatile|restrict|\s)*)\)\s*((?:\[\d*\])+)$", q)
    if arr_ptr:
        ptr_quals = [tok for tok in arr_ptr.group(2).split() if tok in _QUAL_KEYWORDS]
        inner, _ = _parse_type(f"{arr_ptr.group(1)} {arr_ptr.group(3)}", name, coord)
        return c.PtrDecl(ptr_quals, inner, coord), ptr_quals
    arr_match = re.match(r"^(.*?)\s*\[(\d*)\]((?:\[\d*\])*)$", q)
    if arr_match:
        elem_q, size_s = f"{arr_match.group(1)} {arr_match.group(3)}".strip(), arr_match.group(2)
        inner, elem_quals = _parse_type(elem_q, name, coord)
        dim = c.Constant("int", size_s, coord) if size_s else None
        return c.ArrayDecl(inner, dim, [], coord), elem_quals

    # Pointer type: qualifiers AFTER '*' apply to the pointer itself;
    # qualifiers BEFORE '*' apply to the pointee.
    ptr_match = re.match(r"^(.*)\*\s*((?:const|volatile|restrict|\s)*)$", q)
    if ptr_match:
        base_q = ptr_match.group(1).strip()
        ptr_quals = [tok for tok in ptr_match.group(2).split() if tok in _QUAL_KEYWORDS]
        inner, _ = _parse_type(base_q, name, coord)
        return c.PtrDecl(ptr_quals, inner, coord), ptr_quals

    base, quals = _strip_outer_quals(q)

    # Struct / Enum
    if base.startswith("struct "):
        sname = base[len("struct "):].strip()
        return c.TypeDecl(name, quals, None, c.Struct(sname, None, coord), coord), quals
    if base.startswith("union "):
        return c.TypeDecl(name, quals, None, c.Union(base[len("union "):].strip(), None, coord), coord), quals
    if base.startswith("enum "):
        ename = base[len("enum "):].strip()
        return c.TypeDecl(name, quals, None, c.Enum(ename, None, coord), coord), quals

    parts = [p for p in base.split() if p]
    if not parts:
        parts = ["int"]
    return c.TypeDecl(name, quals, None, c.IdentifierType(parts, coord), coord), quals


def _unwrap_transparent_dict(node: dict | None) -> dict | None:
    cur = node
    while isinstance(cur, dict) and cur.get("kind") in (
        "ImplicitCastExpr", "ExprWithCleanups", "FullExpr",
        "MaterializeTemporaryExpr", "ConstantExpr", "ParenExpr",
    ):
        inner = cur.get("inner") or []
        if not inner:
            break
        cur = inner[0]
    return cur


def _is_void_zero(node: dict | None) -> bool:
    cur = node
    saw_void = False
    while isinstance(cur, dict):
        kind = cur.get("kind")
        if kind in ("CStyleCastExpr", "ImplicitCastExpr", "ParenExpr"):
            qt = str((cur.get("type") or {}).get("qualType") or "")
            if qt == "void":
                saw_void = True
            inner = cur.get("inner") or []
            cur = inner[0] if inner else None
            continue
        if kind == "IntegerLiteral" and str(cur.get("value", "")) == "0" and saw_void:
            return True
        break
    return False


def _callee_name(node: dict | None) -> str | None:
    cur = _unwrap_transparent_dict(node)
    if not isinstance(cur, dict) or cur.get("kind") != "CallExpr":
        return None
    inner = cur.get("inner") or []
    if not inner:
        return None
    callee = _unwrap_transparent_dict(inner[0])
    if isinstance(callee, dict) and callee.get("kind") == "DeclRefExpr":
        ref = callee.get("referencedDecl") or {}
        return str(ref.get("name") or callee.get("name") or "")
    return None


def _is_assert_fail_call(node: dict | None) -> bool:
    return _callee_name(node) in _ASSERT_CALLEES


class _CConverter:
    """Stateful converter from a Clang C11 JSON AST to ``pycparser.c_ast.FileAST``."""

    def __init__(self, source_file: str):
        self.fallback = source_file
        self._cur_file = source_file
        self._cur_line = 2
        self._cur_col = 1
        self.tag_decls_by_id: dict[str, dict] = {}
        self.labels_by_id: dict[str, str] = {}
        self.typedef_names: set[str] = set()

    def _coord(self, node: dict | None, *, update: bool = True) -> Coord:
        if node:
            loc = _extract_loc_dict(node)
            if loc.get("file"):
                fval = str(loc["file"])
                if update:
                    self._cur_file = fval
            else:
                fval = self._cur_file
            if loc.get("line") is not None:
                lval = int(loc["line"])
                if update:
                    self._cur_line = lval
            else:
                lval = self._cur_line
            if loc.get("col") is not None:
                cval = int(loc["col"])
                if update:
                    self._cur_col = cval
            else:
                cval = self._cur_col
        else:
            fval, lval, cval = self._cur_file, self._cur_line, self._cur_col
        if lval == 1:
            lval = 2  # line 1 is reserved for _PRELUDE typedef skip in project.py
        return Coord(fval, lval, cval)

    def _index_nodes(self, node: dict | None) -> None:
        if not isinstance(node, dict):
            return
        nid = node.get("id")
        kind = node.get("kind")
        if nid and kind in ("RecordDecl", "EnumDecl"):
            self.tag_decls_by_id[str(nid)] = node
        if nid and kind == "LabelDecl" and node.get("name"):
            self.labels_by_id[str(nid)] = str(node["name"])
        if kind == "LabelStmt" and node.get("name"):
            for key in ("declId", "labelDeclId"):
                if node.get(key):
                    self.labels_by_id[str(node[key])] = str(node["name"])
        if kind == "TypedefDecl" and node.get("name"):
            self.typedef_names.add(str(node["name"]))
        for ch in node.get("inner") or []:
            self._index_nodes(ch)

    def _build_struct_node(self, rec_node: dict, name: str | None, coord: Coord) -> c.Struct:
        fields = []
        for part in [rec_node, *(f for f in rec_node.get("inner") or [] if f.get("kind") == "FieldDecl")]:
            for attr in part.get("inner") or []:
                if attr.get("kind") in ("AlignedAttr", "PackedAttr", "MaxFieldAlignmentAttr", "MSStructAttr"):
                    raise ValueError(f"{coord}: {attr['kind']} changes the layout of {name or 'a struct'}, which the clang frontend does not support; use --frontend pycparser")
        for f in rec_node.get("inner") or []:
            if f.get("kind") == "FieldDecl":
                fc = self._coord(f)
                fty, fquals = _parse_type(_qual_type(f, self.typedef_names), f.get("name"), fc)
                width = self._conv_expr(f["inner"][0]) if f.get("isBitfield") and f.get("inner") else None
                fields.append(c.Decl(f.get("name"), fquals, [], [], [], fty, None, width, fc))
        return (c.Union if rec_node.get("tagUsed") == "union" else c.Struct)(name, fields or None, coord)

    def _build_enum_node(self, enum_node: dict, name: str | None, coord: Coord) -> c.Enum:
        vals = []
        for ev in enum_node.get("inner") or []:
            if ev.get("kind") == "EnumConstantDecl":
                ec = self._coord(ev)
                einner = ev.get("inner") or []
                eval_expr = self._conv_expr(einner[0]) if einner else None
                vals.append(c.Enumerator(ev.get("name"), eval_expr, ec))
        return c.Enum(name, c.EnumeratorList(vals, coord), coord)

    def _zero_expr(self, qt: str, coord: Coord):
        base, _ = _strip_outer_quals(qt)
        if "[" in base or base.startswith(("struct ", "union ")):
            return c.InitList([], coord)
        if base in ("float",):
            return c.Constant("float", "0.0f", coord)
        if base in ("double",):
            return c.Constant("double", "0.0", coord)
        if base in ("char", "signed char", "unsigned char"):
            return c.Constant("int", "0", coord)
        if base.endswith("*"):
            return c.Constant("int", "0", coord)
        return c.Constant("int", "0", coord)

    def _strip_bool_cast(self, expr):
        if isinstance(expr, c.Cast) and isinstance(expr.to_type, c.Typename):
            inner_t = expr.to_type.type
            if isinstance(inner_t, c.TypeDecl) and isinstance(inner_t.type, c.IdentifierType):
                if " ".join(inner_t.type.names) in ("_Bool", "bool"):
                    return expr.expr
        return expr

    def _conv_expr(self, node: dict | None):
        if node is None:
            return None
        kind = node.get("kind", "")
        coord = self._coord(node)
        inner = node.get("inner") or []

        if kind in _TRANSPARENT_EXPRS:
            if inner:
                return self._conv_expr(inner[0])
            if kind == "ConstantExpr" and "value" in node:
                return c.Constant("int", str(node["value"]), coord)
            return None
        if kind == "ParenExpr":
            return self._conv_expr(inner[0]) if inner else None
        if kind == "PredefinedExpr":
            if inner:
                return self._conv_expr(inner[0])
            return c.Constant("string", _c_string_lit(str(node.get("name") or "__func__")), coord)
        if kind == "ImplicitValueInitExpr":
            return self._zero_expr(_qual_type(node, self.typedef_names), coord)
        if kind == "DesignatedInitExpr":
            designators = []
            for d in node.get("designators") or []:
                if "field" in d and isinstance(d["field"], dict) and d["field"].get("name"):
                    designators.append(c.ID(str(d["field"]["name"]), coord))
                elif "fieldName" in d:
                    designators.append(c.ID(str(d["fieldName"]), coord))
                elif "index" in d:
                    designators.append(c.Constant("int", str(d["index"]), coord))
            if not designators:
                for ch in inner[:-1]:
                    if ch.get("kind") == "ConstantExpr" or ch.get("kind") == "IntegerLiteral":
                        designators.append(self._conv_expr(ch))
            val_expr = self._conv_expr(inner[-1]) if inner else None
            return c.NamedInitializer(designators, val_expr, coord)
        if kind == "IntegerLiteral":
            val = str(node.get("value", "0"))
            qt = _qual_type(node, self.typedef_names)
            if "unsigned long long" in qt or "uint64_t" in qt or "size_t" in qt or "uintptr_t" in qt:
                val += "ULL"
            elif "long long" in qt or "int64_t" in qt or "ssize_t" in qt or "ptrdiff_t" in qt or "intptr_t" in qt:
                val += "LL"
            elif "unsigned long" in qt:
                val += "ULL"
            elif qt == "long":
                val += "LL"
            elif "unsigned" in qt or "uint32_t" in qt:
                val += "u"
            return c.Constant("int", val, coord)
        if kind == "FloatingLiteral":
            val = str(node.get("value", "0.0"))
            qt = _qual_type(node, self.typedef_names)
            if qt == "float" and not val.endswith(("f", "F")):
                val += "f"
            return c.Constant("float" if qt == "float" else "double", val, coord)
        if kind == "CharacterLiteral":
            ch_code = int(node.get("value", 0))
            if 32 <= ch_code < 127 and ch_code not in (39, 92):
                lit = f"'{chr(ch_code)}'"
            else:
                lit = f"'\\x{ch_code & 0xFF:02x}'"
            return c.Constant("char", lit, coord)
        if kind == "StringLiteral":
            raw = node.get("value", "")
            if isinstance(raw, str):
                if raw.startswith('"') and raw.endswith('"'):
                    return c.Constant("string", raw, coord)
                return c.Constant("string", _c_string_lit(raw), coord)
            return c.Constant("string", '""', coord)
        if kind == "DeclRefExpr":
            ref = node.get("referencedDecl") or {}
            return c.ID(str(ref.get("name", "")), coord)
        if kind == "BinaryOperator":
            op = node.get("opcode", "+")
            if op == "||" and len(inner) == 2 and self._contains_assert_fail(inner[1]):
                cond_expr = self._strip_bool_cast(self._conv_expr(inner[0]))
                return c.FuncCall(c.ID("assert", coord), c.ExprList([cond_expr], coord), coord)
            if op == "=":
                return c.Assignment("=", self._conv_expr(inner[0]), self._conv_expr(inner[1]), coord)
            if op == ",":
                return c.ExprList([self._conv_expr(inner[0]), self._conv_expr(inner[1])], coord)
            return c.BinaryOp(op, self._conv_expr(inner[0]), self._conv_expr(inner[1]), coord)
        if kind == "CompoundAssignOperator":
            op = node.get("opcode", "+=")
            return c.Assignment(op, self._conv_expr(inner[0]), self._conv_expr(inner[1]), coord)
        if kind == "UnaryOperator":
            op = node.get("opcode", "+")
            if op == "*" and not node.get("isPostfix") and inner and _callee_name(inner[0]) in _ERRNO_CALLEES:
                return c.ID("errno", coord)
            if node.get("isPostfix"):
                op = f"p{op}"
            return c.UnaryOp(op, self._conv_expr(inner[0]), coord)
        if kind == "ConditionalOperator":
            if len(inner) == 3:
                if _is_void_zero(inner[1]) and _is_assert_fail_call(inner[2]):
                    cond_expr = self._strip_bool_cast(self._conv_expr(inner[0]))
                    return c.FuncCall(c.ID("assert", coord), c.ExprList([cond_expr], coord), coord)
                if _is_assert_fail_call(inner[1]) and _is_void_zero(inner[2]):
                    raw_cond = _unwrap_transparent_dict(inner[0])
                    if isinstance(raw_cond, dict) and raw_cond.get("kind") == "CallExpr" and _callee_name(raw_cond) == "__builtin_expect":
                        cargs = raw_cond.get("inner") or []
                        if len(cargs) >= 2:
                            raw_cond = _unwrap_transparent_dict(cargs[1])
                    if isinstance(raw_cond, dict) and raw_cond.get("kind") == "UnaryOperator" and raw_cond.get("opcode") == "!":
                        cond_expr = self._strip_bool_cast(self._conv_expr((raw_cond.get("inner") or [None])[0]))
                        return c.FuncCall(c.ID("assert", coord), c.ExprList([cond_expr], coord), coord)
            return c.TernaryOp(
                self._conv_expr(inner[0]),
                self._conv_expr(inner[1]),
                self._conv_expr(inner[2]),
                coord,
            )
        if kind == "CallExpr":
            callee = self._conv_expr(inner[0])
            args = [self._conv_expr(a) for a in inner[1:]]
            return c.FuncCall(callee, c.ExprList(args, coord) if args else None, coord)
        if kind == "ArraySubscriptExpr":
            return c.ArrayRef(self._conv_expr(inner[0]), self._conv_expr(inner[1]), coord)
        if kind == "MemberExpr":
            op = "->" if node.get("isArrow") else "."
            return c.StructRef(self._conv_expr(inner[0]), op, c.ID(str(node.get("name", "")), coord), coord)
        if kind == "CStyleCastExpr":
            ty_node, ty_quals = _parse_type(_qual_type(node, self.typedef_names), None, coord)
            typename = c.Typename(None, ty_quals, None, ty_node, coord)
            return c.Cast(typename, self._conv_expr(inner[0]), coord)
        if kind == "InitListExpr":
            return c.InitList([self._conv_expr(e) for e in inner], coord)
        if kind == "UnaryExprOrTypeTraitExpr":
            op = str(node.get("name", "sizeof"))
            if inner:
                arg = self._conv_expr(inner[0])
            else:
                arg_t = node.get("argType") or {}
                fake = {"type": arg_t}
                arg_q = _qual_type(fake, self.typedef_names)
                ty_node, ty_quals = _parse_type(arg_q, None, coord)
                arg = c.Typename(None, ty_quals, None, ty_node, coord)
            return c.UnaryOp(op, arg, coord)
        raise ValueError(f"{coord}: unsupported Clang expression {kind}")

    def _contains_assert_fail(self, node: dict | None) -> bool:
        if not isinstance(node, dict):
            return False
        if _is_assert_fail_call(node):
            return True
        return any(self._contains_assert_fail(ch) for ch in node.get("inner") or [])

    def _conv_decl_stmt_list(self, node: dict) -> list:
        decls = []
        inner = node.get("inner") or []
        owned_ids: set[str] = set()
        pending_anon: dict | None = None
        for d in inner:
            if d.get("kind") == "TypedefDecl":
                owned = d.get("ownedTagDecl") or {}
                if isinstance(owned, dict) and owned.get("id"):
                    owned_ids.add(str(owned["id"]))
        for d in inner:
            dk = d.get("kind")
            if dk in ("RecordDecl", "EnumDecl") and not d.get("name"):
                if str(d.get("id", "")) in owned_ids:
                    continue
                pending_anon = d
                continue
            if dk == "TypedefDecl":
                owned = d.get("ownedTagDecl") or {}
                tag = None
                if isinstance(owned, dict) and owned.get("id") in self.tag_decls_by_id:
                    tag = self.tag_decls_by_id[str(owned["id"])]
                elif pending_anon is not None:
                    desugared = str((d.get("type") or {}).get("desugaredQualType") or "")
                    if "(unnamed" in desugared or "(anonymous" in desugared:
                        tag = pending_anon
                        pending_anon = None
                conv = self._conv_decl(d, owned_tag=tag)
                if conv is not None:
                    decls.append(conv)
                continue
            if pending_anon is not None:
                conv_p = self._conv_decl(pending_anon)
                if conv_p is not None:
                    decls.append(conv_p)
                pending_anon = None
            conv = self._conv_decl(d)
            if conv is not None:
                decls.append(conv)
        if pending_anon is not None:
            conv_p = self._conv_decl(pending_anon)
            if conv_p is not None:
                decls.append(conv_p)
        return decls

    def _conv_stmt(self, node: dict | None):
        if node is None:
            return None
        kind = node.get("kind", "")
        coord = self._coord(node)
        inner = node.get("inner") or []

        if kind == "NullStmt":
            return c.EmptyStatement(coord)
        if kind == "CompoundStmt":
            items = []
            for s in inner:
                if not s:
                    continue
                if s.get("kind") == "DeclStmt":
                    items.extend(self._conv_decl_stmt_list(s))
                else:
                    items.append(self._conv_stmt(s))
            return c.Compound(items, coord)
        if kind == "DeclStmt":
            decls = self._conv_decl_stmt_list(node)
            if len(decls) == 1:
                return decls[0]
            return c.Compound(decls, coord)
        if kind == "ReturnStmt":
            return c.Return(self._conv_expr(inner[0]) if inner else None, coord)
        if kind == "IfStmt":
            cond = self._conv_expr(inner[0]) if len(inner) > 0 else None
            then_s = self._conv_stmt(inner[1]) if len(inner) > 1 else c.EmptyStatement(coord)
            else_s = self._conv_stmt(inner[2]) if len(inner) > 2 and inner[2] else None
            return c.If(cond, then_s, else_s, coord)
        if kind == "WhileStmt":
            return c.While(self._conv_expr(inner[0]), self._conv_stmt(inner[1]), coord)
        if kind == "DoStmt":
            return c.DoWhile(self._conv_expr(inner[1]), self._conv_stmt(inner[0]), coord)
        if kind == "ForStmt":
            init_node = inner[0] if len(inner) > 0 and inner[0] else None
            if init_node and init_node.get("kind") == "DeclStmt":
                decls = self._conv_decl_stmt_list(init_node)
                init = decls[0] if len(decls) == 1 else (c.DeclList(decls, self._coord(init_node)) if decls else None)
            else:
                init = self._conv_stmt(init_node) if init_node else None
            cond = self._conv_expr(inner[2]) if len(inner) > 2 and inner[2] else None
            inc = self._conv_expr(inner[3]) if len(inner) > 3 and inner[3] else None
            body = self._conv_stmt(inner[4]) if len(inner) > 4 and inner[4] else c.EmptyStatement(coord)
            return c.For(init, cond, inc, body, coord)
        if kind == "SwitchStmt":
            return c.Switch(self._conv_expr(inner[0]), self._conv_stmt(inner[1]), coord)
        if kind == "CaseStmt":
            expr = self._conv_expr(inner[0])
            stmts = [self._conv_stmt(s) for s in inner[1:]]
            return c.Case(expr, stmts, coord)
        if kind == "DefaultStmt":
            stmts = [self._conv_stmt(s) for s in inner]
            return c.Default(stmts, coord)
        if kind == "BreakStmt":
            return c.Break(coord)
        if kind == "ContinueStmt":
            return c.Continue(coord)
        if kind == "GotoStmt":
            target = str(node.get("targetLabelDeclName") or "")
            label_id = node.get("targetLabelDeclId") or node.get("labelDeclId")
            if not target and label_id:
                target = self.labels_by_id.get(str(label_id), "")
            return c.Goto(target, coord)
        if kind == "LabelStmt":
            return c.Label(str(node.get("name", "")), self._conv_stmt(inner[0]) if inner else c.EmptyStatement(coord), coord)
        return self._conv_expr(node)

    def _conv_decl(self, node: dict, *, owned_tag: dict | None = None):
        kind = node.get("kind", "")
        coord = self._coord(node)
        inner = node.get("inner") or []
        name = node.get("name")

        if kind == "VarDecl":
            storage = [str(node["storageClass"])] if node.get("storageClass") else []
            ty_node, decl_quals = _parse_type(_qual_type(node, self.typedef_names), name, coord)
            init_nodes = [ch for ch in inner if not str(ch.get("kind", "")).endswith("Attr")]
            init = self._conv_expr(init_nodes[0]) if init_nodes else None
            return c.Decl(name, decl_quals, [], storage, [], ty_node, init, None, coord)
        if kind == "ParmVarDecl":
            ty_node, decl_quals = _parse_type(_qual_type(node, self.typedef_names), name, coord)
            return c.Decl(name, decl_quals, [], [], [], ty_node, None, None, coord)
        if kind == "RecordDecl" and node.get("tagUsed") in ("struct", "union"):
            return c.Decl(None, [], [], [], [], self._build_struct_node(node, name, coord), None, None, coord)
        if kind == "EnumDecl":
            return c.Decl(None, [], [], [], [], self._build_enum_node(node, name, coord), None, None, coord)
        if kind == "TypedefDecl":
            if owned_tag is not None:
                tag_kind = owned_tag.get("kind")
                tag_name = owned_tag.get("name") or None
                if tag_kind == "RecordDecl" and owned_tag.get("tagUsed") in ("struct", "union"):
                    s_node = self._build_struct_node(owned_tag, tag_name, coord)
                    return c.Typedef(name, [], [], c.TypeDecl(name, [], None, s_node, coord), coord)
                if tag_kind == "EnumDecl":
                    e_node = self._build_enum_node(owned_tag, tag_name, coord)
                    return c.Typedef(name, [], [], c.TypeDecl(name, [], None, e_node, coord), coord)
            ty_node, decl_quals = _parse_type(_qual_type(node, self.typedef_names), name, coord)
            return c.Typedef(name, decl_quals, [], ty_node, coord)
        if kind == "FunctionDecl":
            qt = _qual_type(node, self.typedef_names)
            ret_q = qt.split("(", 1)[0].strip() if "(" in qt else qt
            ret_node, _ = _parse_type(ret_q, name, coord)
            params = [self._conv_decl(p) for p in inner if p.get("kind") == "ParmVarDecl"]
            if re.search(r",\s*\.\.\.\s*\)", qt):
                params.append(c.EllipsisParam(coord))
            plist = c.ParamList(params, coord) if params else None
            fdecl = c.FuncDecl(plist, ret_node, coord)
            storage = [str(node["storageClass"])] if node.get("storageClass") else []
            decl = c.Decl(name, [], [], storage, [], fdecl, None, None, coord)
            body_node = next((x for x in inner if x.get("kind") == "CompoundStmt"), None)
            if body_node is not None:
                return c.FuncDef(decl, None, self._conv_stmt(body_node), coord)
            return decl
        return None

    def convert_tu(self, ast_json: dict) -> c.FileAST:
        if ast_json.get("kind") != "TranslationUnitDecl":
            raise ValueError(f"expected TranslationUnitDecl, got {ast_json.get('kind')!r}")
        top_nodes = ast_json.get("inner") or []
        for n in top_nodes:
            self._index_nodes(n)

        target_resolved = Path(self.fallback).resolve() if self.fallback and self.fallback != "<clang>" else None
        current_file: Path | None = target_resolved

        # Filter to target translation unit while preserving delta-encoded file/line/col state.
        kept: list[dict] = []
        for node in top_nodes:
            loc = _extract_loc_dict(node)
            if loc.get("file"):
                fp = Path(loc["file"])
                current_file = (
                    fp.resolve()
                    if fp.is_absolute() or target_resolved is None
                    else (target_resolved.parent / fp).resolve()
                )
                self._cur_file = str(loc["file"])
            if loc.get("line") is not None:
                self._cur_line = int(loc["line"])
            if loc.get("col") is not None:
                self._cur_col = int(loc["col"])
            if node.get("isImplicit"):
                continue
            if target_resolved is not None and current_file is not None and current_file != target_resolved:
                continue
            if "includedFrom" in loc:
                continue
            kept.append(node)

        # Detect anonymous top-level RecordDecl/EnumDecl owned by a TypedefDecl.
        owned_tag_ids: set[str] = set()
        for node in kept:
            if node.get("kind") == "TypedefDecl":
                owned = node.get("ownedTagDecl") or {}
                if isinstance(owned, dict) and owned.get("id"):
                    owned_tag_ids.add(str(owned["id"]))

        ext = []
        pending_anon: dict | None = None
        for node in kept:
            nk = node.get("kind")
            if nk in ("RecordDecl", "EnumDecl") and not node.get("name"):
                nid = str(node.get("id", ""))
                if nid and nid in owned_tag_ids:
                    continue
                if pending_anon is not None:
                    conv_p = self._conv_decl(pending_anon)
                    if conv_p is not None:
                        ext.append(conv_p)
                pending_anon = node
                continue
            if nk == "TypedefDecl":
                owned = node.get("ownedTagDecl") or {}
                tag = None
                if isinstance(owned, dict) and owned.get("id") in self.tag_decls_by_id:
                    tag = self.tag_decls_by_id[str(owned["id"])]
                elif pending_anon is not None:
                    tinfo = node.get("type") or {}
                    qt = str(tinfo.get("qualType") or "")
                    desugared = str(tinfo.get("desugaredQualType") or "")
                    tname = str(node.get("name") or "")
                    tag_used = str(pending_anon.get("tagUsed") or "struct")
                    if (
                        "(unnamed" in qt
                        or "(anonymous" in qt
                        or "(unnamed" in desugared
                        or "(anonymous" in desugared
                        or not desugared
                        or desugared in (f"{tag_used} {tname}", tname)
                        or qt in (f"{tag_used} {tname}", tname)
                    ):
                        tag = pending_anon
                        pending_anon = None
                if pending_anon is not None and tag is pending_anon:
                    pending_anon = None
                conv = self._conv_decl(node, owned_tag=tag)
                if conv is not None:
                    ext.append(conv)
                continue
            if pending_anon is not None:
                conv_p = self._conv_decl(pending_anon)
                if conv_p is not None:
                    ext.append(conv_p)
                pending_anon = None
            converted = self._conv_decl(node)
            if converted is not None:
                ext.append(converted)
        if pending_anon is not None:
            conv_p = self._conv_decl(pending_anon)
            if conv_p is not None:
                ext.append(conv_p)
        return c.FileAST(ext)


def clang_json_to_pycparser(ast_json: dict, source_file: str | None = None) -> c.FileAST:
    """Convert a Clang ``-ast-dump=json`` TranslationUnitDecl into a ``pycparser.c_ast.FileAST``."""
    return _CConverter(str(source_file or "<clang>")).convert_tu(ast_json)


def _format_clang_error(src: Path, raw_msg: str) -> str:
    """Prefix well-known Clang diagnostics with concise semantic categories while preserving full output."""
    tail = raw_msg[-3000:]
    prefix = ""
    if m := re.search(r"fatal error:\s*'([^']+)'\s*file not found", tail):
        header = m.group(1)
        try:
            src_text = src.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            src_text = ""
        if any(hm.group(1) == header for hm in _SYSTEM_INCLUDE_RE.finditer(src_text)):
            prefix = f"unsupported system header <{header}>: "
        else:
            prefix = f"missing include {header}: "
    elif m := re.search(r"error:\s*call to undeclared (?:library )?function '([^']+)'", tail):
        prefix = f"unsupported call {m.group(1)}: "
    elif m := re.search(r"error:\s*redefinition of '([^']+)'", tail):
        prefix = f"duplicate function {m.group(1)}: "
    elif m := re.search(r"error:\s*conflicting types for '([^']+)'", tail):
        prefix = f"incompatible declaration of {m.group(1)}: "
    elif "[-Wreturn-type]" in tail or "non-void function" in tail:
        prefix = "incompatible return type: "
    return f"{prefix}clang failed on {src.name}:\n{tail}"


def parse_c_with_clang(
    path: Path,
    *,
    include_dirs: list[Path] | tuple[Path, ...] = (),
    defines: list[str] | tuple[str, ...] = (),
    extra_flags: list[str] | tuple[str, ...] = (),
    timeout: int = 60,
) -> c.FileAST:
    """Run ``clang -ast-dump=json`` on ``path`` and convert to ``pycparser.c_ast.FileAST``."""
    clang = shutil.which("clang")
    if not clang:
        raise ValueError("clang is not installed on PATH")
    src = Path(path).resolve()
    extra_inc_dirs: list[Path] = []
    ef = list(extra_flags)
    i = 0
    while i < len(ef):
        tok = ef[i]
        if tok in ("-I", "-isystem") and i + 1 < len(ef):
            extra_inc_dirs.append(Path(ef[i + 1]))
            i += 2
            continue
        if tok.startswith("-I") and len(tok) > 2:
            extra_inc_dirs.append(Path(tok[2:]))
        i += 1
    _validate_local_includes(src, [src.parent, *include_dirs, *extra_inc_dirs])
    with TemporaryDirectory(prefix="umig-clang-inc-") as stub_dir:
        # Provide a minimal C11 <ctype.h> so glibc's macro expansions (__ctype_b_loc) do not leak into the AST.
        (Path(stub_dir) / "ctype.h").write_text(
            "#ifndef _UMIG_CTYPE_H\n#define _UMIG_CTYPE_H\n"
            "int isalnum(int);\nint isalpha(int);\nint isblank(int);\nint iscntrl(int);\n"
            "int isdigit(int);\nint isgraph(int);\nint islower(int);\nint isprint(int);\n"
            "int ispunct(int);\nint isspace(int);\nint isupper(int);\nint isxdigit(int);\n"
            "int tolower(int);\nint toupper(int);\n"
            "#endif\n",
            encoding="utf-8",
        )
        cmd = [
            clang,
            *clang_target("gcc"),
            "-x", "c",
            "-std=c11",
            "-D_GNU_SOURCE",
            "-D_USE_MATH_DEFINES",
            "-U_FORTIFY_SOURCE", "-D_FORTIFY_SOURCE=0",   # the headers of macOS turn memcpy into __builtin___memcpy_chk otherwise
            "-fsigned-char",
            "-fsyntax-only",
            "-isystem", stub_dir,
            "-Xclang", "-ast-dump=json",
        ]
        for d in include_dirs:
            cmd += ["-I", str(d)]
        for df in defines:
            cmd += [f"-D{df}"]
        cmd += ef
        cmd.append(str(src))
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if proc.returncode:
        raise ValueError(_format_clang_error(src, proc.stderr or proc.stdout))
    data = json.loads(proc.stdout)
    return clang_json_to_pycparser(data, source_file=str(src))
