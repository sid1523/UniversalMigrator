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

from pycparser import c_ast as c
from pycparser.c_parser import Coord

_TYPE_TOKEN_RE = re.compile(r"\s+|\*|const\b|volatile\b|restrict\b|_Atomic\b|\[[^\]]*\]|[A-Za-z_][A-Za-z0-9_]*")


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


def _coord(node: dict, fallback_file: str) -> Coord:
    loc = node.get("loc") or {}
    file_name = loc.get("file") or fallback_file
    line = int(loc.get("line") or 2)
    if line == 1:
        line = 2  # line 1 is reserved for _PRELUDE typedef skip in project.py
    col = int(loc.get("col") or 1)
    return Coord(file_name, line, col)


def _qual_type(node: dict) -> str:
    t = node.get("type") or {}
    return str(t.get("desugaredQualType") or t.get("qualType") or "int").strip()


def _parse_type(qual: str, name: str | None, coord: Coord) -> tuple[object, list[str]]:
    """Convert a Clang C type string into a ``pycparser`` type node tree."""
    q = qual.strip()
    quals: list[str] = []
    for kw in ("const", "volatile", "restrict"):
        if re.search(rf"\b{kw}\b", q):
            quals.append(kw)
            q = re.sub(rf"\b{kw}\b", " ", q).strip()
    q = re.sub(r"\s+", " ", q).strip()

    # Array type: e.g. "int [16]" or "unsigned char[4]"
    arr_match = re.match(r"^(.*?)\s*\[(\d*)\]$", q)
    if arr_match:
        elem_q, size_s = arr_match.group(1).strip(), arr_match.group(2)
        inner, _ = _parse_type(elem_q, name, coord)
        dim = c.Constant("int", size_s, coord) if size_s else None
        return c.ArrayDecl(inner, dim, [], coord), quals

    # Pointer type: e.g. "int *" or "const char **"
    if q.endswith("*"):
        base_q = q[:-1].strip()
        inner, inner_quals = _parse_type(base_q, name, coord)
        return c.PtrDecl(quals, inner, coord), inner_quals

    # Struct / Enum
    if q.startswith("struct "):
        sname = q[len("struct "):].strip()
        return c.TypeDecl(name, quals, None, c.Struct(sname, None, coord), coord), quals
    if q.startswith("enum "):
        ename = q[len("enum "):].strip()
        return c.TypeDecl(name, quals, None, c.Enum(ename, None, coord), coord), quals

    parts = [p for p in q.split() if p]
    if not parts:
        parts = ["int"]
    return c.TypeDecl(name, quals, None, c.IdentifierType(parts, coord), coord), quals


def _conv_expr(node: dict | None, fallback_file: str):
    if node is None:
        return None
    kind = node.get("kind", "")
    coord = _coord(node, fallback_file)
    inner = node.get("inner") or []

    if kind in ("ImplicitCastExpr", "ExprWithCleanups", "FullExpr", "MaterializeTemporaryExpr"):
        return _conv_expr(inner[0], fallback_file) if inner else None
    if kind == "ParenExpr":
        return _conv_expr(inner[0], fallback_file) if inner else None
    if kind == "IntegerLiteral":
        val = str(node.get("value", "0"))
        qt = _qual_type(node)
        if "unsigned long long" in qt:
            val += "ULL"
        elif "long long" in qt:
            val += "LL"
        elif "unsigned" in qt:
            val += "u"
        return c.Constant("int", val, coord)
    if kind == "FloatingLiteral":
        val = str(node.get("value", "0.0"))
        qt = _qual_type(node)
        if qt == "float" and not val.endswith(("f", "F")):
            val += "f"
        return c.Constant("float" if qt == "float" else "double", val, coord)
    if kind == "CharacterLiteral":
        ch_code = int(node.get("value", 0))
        if 32 <= ch_code < 127 and ch_code not in (39, 92):
            lit = f"'{chr(ch_code)}'"
        else:
            lit = f"'\\x{ch_code:02x}'"
        return c.Constant("char", lit, coord)
    if kind == "StringLiteral":
        raw = str(node.get("value", '""'))
        if not raw.startswith('"'):
            raw = json.dumps(raw)
        return c.Constant("string", raw, coord)
    if kind == "DeclRefExpr":
        ref = node.get("referencedDecl") or {}
        return c.ID(str(ref.get("name", "")), coord)
    if kind == "BinaryOperator":
        op = node.get("opcode", "+")
        return c.BinaryOp(op, _conv_expr(inner[0], fallback_file), _conv_expr(inner[1], fallback_file), coord)
    if kind == "CompoundAssignOperator":
        op = node.get("opcode", "+=")
        return c.Assignment(op, _conv_expr(inner[0], fallback_file), _conv_expr(inner[1], fallback_file), coord)
    if kind == "UnaryOperator":
        op = node.get("opcode", "+")
        if node.get("isPostfix"):
            op = f"p{op}"
        return c.UnaryOp(op, _conv_expr(inner[0], fallback_file), coord)
    if kind == "ConditionalOperator":
        return c.TernaryOp(
            _conv_expr(inner[0], fallback_file),
            _conv_expr(inner[1], fallback_file),
            _conv_expr(inner[2], fallback_file),
            coord,
        )
    if kind == "CallExpr":
        callee = _conv_expr(inner[0], fallback_file)
        args = [_conv_expr(a, fallback_file) for a in inner[1:]]
        return c.FuncCall(callee, c.ExprList(args, coord) if args else None, coord)
    if kind == "ArraySubscriptExpr":
        return c.ArrayRef(_conv_expr(inner[0], fallback_file), _conv_expr(inner[1], fallback_file), coord)
    if kind == "MemberExpr":
        op = "->" if node.get("isArrow") else "."
        return c.StructRef(_conv_expr(inner[0], fallback_file), op, c.ID(str(node.get("name", "")), coord), coord)
    if kind == "CStyleCastExpr":
        ty_node, _ = _parse_type(_qual_type(node), None, coord)
        typename = c.Typename(None, [], None, ty_node, coord)
        return c.Cast(typename, _conv_expr(inner[0], fallback_file), coord)
    if kind == "InitListExpr":
        return c.InitList([_conv_expr(e, fallback_file) for e in inner], coord)
    if kind == "UnaryExprOrTypeTraitExpr":
        op = str(node.get("name", "sizeof"))
        if inner:
            arg = _conv_expr(inner[0], fallback_file)
        else:
            arg_q = str(node.get("argType", {}).get("desugaredQualType") or node.get("argType", {}).get("qualType") or "int")
            ty_node, _ = _parse_type(arg_q, None, coord)
            arg = c.Typename(None, [], None, ty_node, coord)
        return c.UnaryOp(op, arg, coord)
    raise ValueError(f"{coord}: unsupported Clang expression {kind}")


def _conv_stmt(node: dict | None, fallback_file: str):
    if node is None:
        return None
    kind = node.get("kind", "")
    coord = _coord(node, fallback_file)
    inner = node.get("inner") or []

    if kind == "NullStmt":
        return c.EmptyStatement(coord)
    if kind == "CompoundStmt":
        return c.Compound([_conv_stmt(s, fallback_file) for s in inner if s], coord)
    if kind == "DeclStmt":
        decls = [_conv_decl(d, fallback_file) for d in inner]
        decls = [d for d in decls if d is not None]
        if len(decls) == 1:
            return decls[0]
        return c.Compound(decls, coord)
    if kind == "ReturnStmt":
        return c.Return(_conv_expr(inner[0], fallback_file) if inner else None, coord)
    if kind == "IfStmt":
        # Clang omits NullStmt for missing else; inner can be [cond, then] or [cond, then, else]
        cond = _conv_expr(inner[0], fallback_file) if len(inner) > 0 else None
        then_s = _conv_stmt(inner[1], fallback_file) if len(inner) > 1 else c.EmptyStatement(coord)
        else_s = _conv_stmt(inner[2], fallback_file) if len(inner) > 2 else None
        return c.If(cond, then_s, else_s, coord)
    if kind == "WhileStmt":
        return c.While(_conv_expr(inner[0], fallback_file), _conv_stmt(inner[1], fallback_file), coord)
    if kind == "DoStmt":
        return c.DoWhile(_conv_expr(inner[1], fallback_file), _conv_stmt(inner[0], fallback_file), coord)
    if kind == "ForStmt":
        # Clang JSON ForStmt children: [init, condVar, cond, inc, body]
        init = _conv_stmt(inner[0], fallback_file) if len(inner) > 0 and inner[0] else None
        cond = _conv_expr(inner[2], fallback_file) if len(inner) > 2 and inner[2] else None
        inc = _conv_expr(inner[3], fallback_file) if len(inner) > 3 and inner[3] else None
        body = _conv_stmt(inner[4], fallback_file) if len(inner) > 4 and inner[4] else c.EmptyStatement(coord)
        return c.For(init, cond, inc, body, coord)
    if kind == "SwitchStmt":
        return c.Switch(_conv_expr(inner[0], fallback_file), _conv_stmt(inner[1], fallback_file), coord)
    if kind == "CaseStmt":
        expr = _conv_expr(inner[0], fallback_file)
        stmts = [_conv_stmt(s, fallback_file) for s in inner[1:]]
        return c.Case(expr, stmts, coord)
    if kind == "DefaultStmt":
        stmts = [_conv_stmt(s, fallback_file) for s in inner]
        return c.Default(stmts, coord)
    if kind == "BreakStmt":
        return c.Break(coord)
    if kind == "ContinueStmt":
        return c.Continue(coord)
    if kind == "GotoStmt":
        return c.Goto(str(node.get("targetLabelDeclName", "")), coord)
    if kind == "LabelStmt":
        return c.Label(str(node.get("name", "")), _conv_stmt(inner[0], fallback_file) if inner else c.EmptyStatement(coord), coord)
    if kind == "BinaryOperator" and node.get("opcode") == "=":
        return c.Assignment("=", _conv_expr(inner[0], fallback_file), _conv_expr(inner[1], fallback_file), coord)
    return _conv_expr(node, fallback_file)


def _conv_decl(node: dict, fallback_file: str):
    kind = node.get("kind", "")
    coord = _coord(node, fallback_file)
    inner = node.get("inner") or []
    name = node.get("name")

    if kind == "VarDecl":
        storage = [str(node["storageClass"])] if node.get("storageClass") else []
        ty_node, _ = _parse_type(_qual_type(node), name, coord)
        init = _conv_expr(inner[0], fallback_file) if inner else None
        return c.Decl(name, [], [], storage, [], ty_node, init, None, coord)
    if kind == "ParmVarDecl":
        ty_node, _ = _parse_type(_qual_type(node), name, coord)
        return c.Decl(name, [], [], [], [], ty_node, None, None, coord)
    if kind == "RecordDecl" and node.get("tagUsed") == "struct":
        fields = []
        for f in inner:
            if f.get("kind") == "FieldDecl":
                fc = _coord(f, fallback_file)
                fty, _ = _parse_type(_qual_type(f), f.get("name"), fc)
                fields.append(c.Decl(f.get("name"), [], [], [], [], fty, None, None, fc))
        return c.Decl(None, [], [], [], [], c.Struct(name, fields or None, coord), None, None, coord)
    if kind == "EnumDecl":
        vals = []
        for ev in inner:
            if ev.get("kind") == "EnumConstantDecl":
                ec = _coord(ev, fallback_file)
                einner = ev.get("inner") or []
                eval_expr = _conv_expr(einner[0], fallback_file) if einner else None
                vals.append(c.Enumerator(ev.get("name"), eval_expr, ec))
        return c.Decl(None, [], [], [], [], c.Enum(name, c.EnumeratorList(vals, coord), coord), None, None, coord)
    if kind == "TypedefDecl":
        ty_node, _ = _parse_type(_qual_type(node), name, coord)
        return c.Typedef(name, [], [], ty_node, coord)
    if kind == "FunctionDecl":
        qt = _qual_type(node)
        ret_q = qt.split("(", 1)[0].strip() if "(" in qt else qt
        ret_node, _ = _parse_type(ret_q, name, coord)
        params = [_conv_decl(p, fallback_file) for p in inner if p.get("kind") == "ParmVarDecl"]
        plist = c.ParamList(params, coord) if params else None
        fdecl = c.FuncDecl(plist, ret_node, coord)
        storage = [str(node["storageClass"])] if node.get("storageClass") else []
        decl = c.Decl(name, [], [], storage, [], fdecl, None, None, coord)
        body_node = next((x for x in inner if x.get("kind") == "CompoundStmt"), None)
        if body_node is not None:
            return c.FuncDef(decl, None, _conv_stmt(body_node, fallback_file), coord)
        return decl
    return None


def clang_json_to_pycparser(ast_json: dict, source_file: str | None = None) -> c.FileAST:
    """Convert a Clang ``-ast-dump=json`` TranslationUnitDecl into a ``pycparser.c_ast.FileAST``."""
    if ast_json.get("kind") != "TranslationUnitDecl":
        raise ValueError(f"expected TranslationUnitDecl, got {ast_json.get('kind')!r}")
    fallback = str(source_file or "<clang>")
    target_resolved = Path(source_file).resolve() if source_file else None
    current_file: Path | None = target_resolved
    ext = []
    for node in ast_json.get("inner") or []:
        if node.get("isImplicit"):
            continue
        loc = node.get("loc") or {}
        if "file" in loc:
            current_file = Path(loc["file"]).resolve()
        if target_resolved is not None and current_file is not None and current_file != target_resolved:
            continue
        if "includedFrom" in loc:
            continue
        converted = _conv_decl(node, fallback)
        if converted is not None:
            ext.append(converted)
    return c.FileAST(ext)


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
    cmd = [
        clang,
        "-x", "c",
        "-std=c11",
        "-fsigned-char",
        "-fsyntax-only",
        "-Xclang", "-ast-dump=json",
    ]
    for d in include_dirs:
        cmd += ["-I", str(d)]
    for df in defines:
        cmd += [f"-D{df}"]
    cmd += list(extra_flags)
    cmd.append(str(src))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode:
        raise ValueError(f"clang failed on {src.name}:\n{(proc.stderr or proc.stdout)[-3000:]}")
    data = json.loads(proc.stdout)
    return clang_json_to_pycparser(data, source_file=str(src))
