"""Pair-specific GCC gate, data-model checks, and static UB checks for ``umig c-python``.

Reuses ``compiler_pipeline.c_rust`` (read-only) for preprocessing header presets,
integer/type classification, constant evaluation, and AST traversal instead of
duplicating C parsing or type tables.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError

# Matches universal_migrator/uir/frontends/c_cpp_fe.py (LP64: long is 64-bit).
ASSUMED_LONG_BYTES = 8
_LONG_MACRO_RE = re.compile(r"^#define\s+__SIZEOF_LONG__\s+(\d+)\s*$", re.MULTILINE)
_UNSIGNED_CHAR_RE = re.compile(r"^#define\s+__CHAR_UNSIGNED__\s+", re.MULTILINE)
_STD_INCLUDE_RE = re.compile(r"^\s*#\s*include\s*<([^>]+)>", re.MULTILINE)
_SYSTEM_STUBS = {
    "stdint.h": "",
    "stddef.h": "",
    "stdbool.h": "",
    "limits.h": "",
    "stdio.h": "typedef int FILE; extern FILE *stdout; extern FILE *stderr; extern FILE *stdin;",
    "stdlib.h": "",
    "string.h": "",
    "ctype.h": "",
    "math.h": "",
    "assert.h": "",
    "errno.h": "",
}
_INT_BOUNDS = {
    "bool": (0, 1),
    "i8": (-128, 127),
    "u8": (0, 255),
    "i16": (-32768, 32767),
    "u16": (0, 65535),
    "i32": (-(1 << 31), (1 << 31) - 1),
    "u32": (0, (1 << 32) - 1),
    "i64": (-(1 << 63), (1 << 63) - 1),
    "u64": (0, (1 << 64) - 1),
}
_INT_BITS = {
    "bool": 32,  # integer-promoted width for arithmetic/shifts
    "i8": 32,
    "u8": 32,
    "i16": 32,
    "u16": 32,
    "i32": 32,
    "u32": 32,
    "i64": 64,
    "u64": 64,
}


@lru_cache(maxsize=1)
def host_sizeof_long() -> int:
    """Query the installed ``gcc`` for ``__SIZEOF_LONG__`` (defaults to 8 if unavailable)."""
    gcc = shutil.which("gcc")
    if not gcc:
        return ASSUMED_LONG_BYTES
    proc = subprocess.run(
        [gcc, "-dM", "-E", "-xc", os.devnull],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode == 0:
        if match := _LONG_MACRO_RE.search(proc.stdout):
            return int(match.group(1))
    return ASSUMED_LONG_BYTES


@lru_cache(maxsize=1)
def host_char_unsigned() -> bool:
    """Query the installed ``gcc`` for ``__CHAR_UNSIGNED__``."""
    gcc = shutil.which("gcc")
    if not gcc:
        return False
    proc = subprocess.run(
        [gcc, "-dM", "-E", "-xc", os.devnull],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    return proc.returncode == 0 and bool(_UNSIGNED_CHAR_RE.search(proc.stdout))


def format_frontend_label() -> str:
    """Describe the C11 frontend and explicit data-model assumptions for ``report.json``."""
    char_sign = "unsigned" if host_char_unsigned() else "signed"
    return (
        f"gcc -std=c11 -fsyntax-only + UIR + umig-lir-v1 "
        f"(assumed sizeof(long)={ASSUMED_LONG_BYTES}, LP64; host sizeof(long)={host_sizeof_long()}; char={char_sign})"
    )


def check_c_gcc(files: list[Path]) -> tuple[bool, str]:
    """Validate C11 inputs with ``gcc -std=c11 -fsyntax-only`` (no clang dependency)."""
    if not shutil.which("gcc"):
        raise RouteError("missing compiler: gcc (umig c-python requires gcc -std=c11)")
    return engine_route.check_c(files)


def _loc(node, fallback_file: str) -> str:
    coord = getattr(node, "coord", None)
    if coord is None:
        return f"{fallback_file}:1"
    raw_file = coord.file or fallback_file
    name = Path(raw_file).name if raw_file else fallback_file
    line = max(1, int(coord.line or 1))
    return f"{name}:{line}"


def _refuse(node, fallback_file: str, reason: str) -> None:
    raise ValueError(f"{_loc(node, fallback_file)}: {reason}")


def _unwrap_parens(node):
    return node


def _is_null_expr(node, null_ptrs: set[str], c_ast) -> bool:
    while isinstance(node, c_ast.Cast):
        node = node.expr
    if isinstance(node, c_ast.Constant) and node.type == "int":
        return node.value.rstrip("uUlL") in ("0", "0x0", "0X0")
    if isinstance(node, c_ast.ID):
        return node.name == "NULL" or node.name in null_ptrs
    return False


def _expr_int_type(node, env: dict[str, str], funcs: dict[str, str], enums: dict[str, int], c_ast, c_types) -> str | None:
    if isinstance(node, c_ast.Constant):
        if node.type == "char":
            return "i32"
        if node.type != "int":
            return None
        try:
            num = c_types.magnitude(node)
        except ValueError:
            return None
        suffix = node.value[len(node.value.rstrip("uUlL")):].lower()
        unsigned = "u" in suffix
        wide = "ll" in suffix or "l" in suffix
        if not wide and not unsigned and num < (1 << 31):
            return "i32"
        if not wide and (unsigned or node.value.startswith("0")) and num < (1 << 32):
            return "u32"
        if not unsigned and num < (1 << 63):
            return "i64"
        return "u64"
    if isinstance(node, c_ast.ID):
        if node.name in enums:
            return "i32"
        ty = env.get(node.name)
        if ty and c_types.is_int(ty):
            return ty
        if ty == "bool":
            return "bool"
        return None
    if isinstance(node, c_ast.Cast):
        try:
            return _safe_kind(node.to_type.type, {}, {}, set(), c_ast, c_types)
        except ValueError:
            return None
    if isinstance(node, c_ast.UnaryOp):
        if node.op == "!":
            return "i32"
        if node.op in ("+", "-", "~"):
            inner = _expr_int_type(node.expr, env, funcs, enums, c_ast, c_types)
            return c_types.promote(inner) if inner and (c_types.is_int(inner) or inner == "bool") else None
        if node.op in ("++", "--", "p++", "p--"):
            return _expr_int_type(node.expr, env, funcs, enums, c_ast, c_types)
    if isinstance(node, c_ast.BinaryOp):
        if node.op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
            return "i32"
        lt = _expr_int_type(node.left, env, funcs, enums, c_ast, c_types)
        rt = _expr_int_type(node.right, env, funcs, enums, c_ast, c_types)
        if node.op in ("<<", ">>"):
            return c_types.promote(lt) if lt and (c_types.is_int(lt) or lt == "bool") else None
        if lt and rt and (c_types.is_int(lt) or lt == "bool") and (c_types.is_int(rt) or rt == "bool"):
            return c_types.common(lt, rt)
    if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID):
        ret = funcs.get(node.name.name)
        if ret and (c_types.is_int(ret) or ret == "bool"):
            return ret
    return None


def _safe_kind(type_node, typedefs, structs, enum_names, c_ast, c_types) -> str:
    """Resolve scalar/pointer C types, treating ``long`` as LP64 (8 bytes) matching UIR."""
    if isinstance(type_node, c_ast.TypeDecl) and isinstance(type_node.type, c_ast.IdentifierType):
        words = list(type_node.type.names)
        if "long" in words and words.count("long") == 1 and "double" not in words:
            return "u64" if "unsigned" in words else "i64"
    return c_types.kind(type_node, typedefs=typedefs, structs=structs, enums=enum_names)


def _eval_const(node, enums: dict[str, int], consts: dict[str, tuple[str, int]], c_ast, c_types) -> int | None:
    try:
        return c_types.const_int(node, enums, consts)
    except (ValueError, TypeError, ZeroDivisionError):
        return None


def _collect_seq_effects(node, c_ast, reads: dict[str, list], writes: dict[str, list]) -> None:
    """Collect scalar reads and writes within one sequenced sub-expression."""
    if node is None:
        return
    if isinstance(node, c_ast.BinaryOp) and node.op in ("&&", "||"):
        # Sequence point between LHS and RHS; check each side independently elsewhere.
        return
    if isinstance(node, c_ast.TernaryOp):
        return
    if isinstance(node, c_ast.ExprList):
        return
    if isinstance(node, c_ast.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
        if isinstance(node.expr, c_ast.ID):
            writes.setdefault(node.expr.name, []).append(node)
        return
    if isinstance(node, c_ast.Assignment):
        if isinstance(node.lvalue, c_ast.ID):
            writes.setdefault(node.lvalue.name, []).append(node)
            if node.op != "=":
                reads.setdefault(node.lvalue.name, []).append(node.lvalue)
        else:
            _collect_seq_effects(node.lvalue, c_ast, reads, writes)
        _collect_seq_effects(node.rvalue, c_ast, reads, writes)
        return
    if isinstance(node, c_ast.UnaryOp) and node.op == "&":
        # Taking address does not read the object's value.
        return
    if isinstance(node, c_ast.UnaryOp) and node.op == "sizeof":
        return
    if isinstance(node, c_ast.ID):
        reads.setdefault(node.name, []).append(node)
        return
    if isinstance(node, c_ast.FuncCall):
        # Argument evaluations are unsequenced relative to each other.
        if node.args:
            for arg in node.args.exprs:
                _collect_seq_effects(arg, c_ast, reads, writes)
        return
    if isinstance(node, c_ast.StructRef):
        _collect_seq_effects(node.name, c_ast, reads, writes)
        return
    for _, child in node.children():
        _collect_seq_effects(child, c_ast, reads, writes)


def _check_unsequenced_in_expr(node, fallback_file: str, scalar_vars: set[str], c_ast) -> None:
    if node is None:
        return
    # Recurse into sequence-pointed sub-expressions independently.
    if isinstance(node, c_ast.BinaryOp) and node.op in ("&&", "||"):
        _check_unsequenced_in_expr(node.left, fallback_file, scalar_vars, c_ast)
        _check_unsequenced_in_expr(node.right, fallback_file, scalar_vars, c_ast)
        return
    if isinstance(node, c_ast.TernaryOp):
        _check_unsequenced_in_expr(node.cond, fallback_file, scalar_vars, c_ast)
        _check_unsequenced_in_expr(node.iftrue, fallback_file, scalar_vars, c_ast)
        _check_unsequenced_in_expr(node.iffalse, fallback_file, scalar_vars, c_ast)
        return
    if isinstance(node, c_ast.ExprList):
        for item in node.exprs:
            _check_unsequenced_in_expr(item, fallback_file, scalar_vars, c_ast)
        return

    reads: dict[str, list] = {}
    writes: dict[str, list] = {}
    _collect_seq_effects(node, c_ast, reads, writes)
    for name, wnodes in writes.items():
        if name not in scalar_vars:
            continue
        if len(wnodes) > 1:
            _refuse(wnodes[1], fallback_file, f"unsequenced modification of '{name}' (undefined behaviour)")
        if name in reads:
            # Allow simple `x = x + 1` or `x += y` (where the sole write is Assignment to `x` and all reads are in RHS/self-compound).
            if len(wnodes) == 1 and isinstance(wnodes[0], c_ast.Assignment) and isinstance(wnodes[0].lvalue, c_ast.ID) and wnodes[0].lvalue.name == name:
                # If `node` is NOT that assignment itself (e.g. `a[i] = (i = 2)` or `i + (i = 2)`), it's unsequenced.
                if node is wnodes[0]:
                    continue
            _refuse(wnodes[0], fallback_file, f"unsequenced modification and access of '{name}' (undefined behaviour)")
    # Also check inside nested sequence points within children (e.g. `f(a && b)`).
    if isinstance(node, c_ast.FuncCall) and node.args:
        for arg in node.args.exprs:
            if isinstance(arg, (c_ast.BinaryOp, c_ast.TernaryOp, c_ast.ExprList)):
                _check_unsequenced_in_expr(arg, fallback_file, scalar_vars, c_ast)


def _check_constant_ub_expr(
    node,
    fallback_file: str,
    env: dict[str, str],
    funcs: dict[str, str],
    arrays: dict[str, int],
    enums: dict[str, int],
    consts: dict[str, tuple[str, int]],
    null_ptrs: set[str],
    freed_ptrs: set[str],
    c_ast,
    c_types,
) -> None:
    if node is None:
        return
    if isinstance(node, c_ast.UnaryOp):
        if node.op == "sizeof":
            return
        if node.op == "&" and isinstance(node.expr, c_ast.ArrayRef):
            # One-past-the-end address `&a[N]` is defined in C11; still check subscript expr.
            _check_constant_ub_expr(node.expr.subscript, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
            return
        if node.op == "*":
            if _is_null_expr(node.expr, null_ptrs, c_ast):
                _refuse(node, fallback_file, "dereference of NULL pointer (undefined behaviour)")
            if isinstance(node.expr, c_ast.ID) and node.expr.name in freed_ptrs:
                _refuse(node, fallback_file, f"use after free of '{node.expr.name}' (undefined behaviour)")
        if node.op == "-":
            val = _eval_const(node.expr, enums, consts, c_ast, c_types)
            ty = _expr_int_type(node.expr, env, funcs, enums, c_ast, c_types)
            if val is not None and ty in ("i32", "i64") and val == _INT_BOUNDS[ty][0]:
                _refuse(node, fallback_file, f"signed negation overflow on {ty} minimum (undefined behaviour)")
    if isinstance(node, c_ast.ArrayRef):
        if isinstance(node.name, c_ast.ID):
            if node.name.name in freed_ptrs:
                _refuse(node, fallback_file, f"use after free of '{node.name.name}' (undefined behaviour)")
            if node.name.name in null_ptrs:
                _refuse(node, fallback_file, f"subscript through NULL pointer '{node.name.name}' (undefined behaviour)")
            if node.name.name in arrays:
                idx = _eval_const(node.subscript, enums, consts, c_ast, c_types)
                size = arrays[node.name.name]
                if idx is not None and (idx < 0 or idx >= size):
                    _refuse(node, fallback_file, f"array index {idx} out of bounds for '{node.name.name}[{size}]' (undefined behaviour)")
    if isinstance(node, c_ast.StructRef) and node.type == "->":
        if _is_null_expr(node.name, null_ptrs, c_ast):
            _refuse(node, fallback_file, "member access through NULL pointer (undefined behaviour)")
        if isinstance(node.name, c_ast.ID) and node.name.name in freed_ptrs:
            _refuse(node, fallback_file, f"use after free of '{node.name.name}' (undefined behaviour)")
    if isinstance(node, (c_ast.BinaryOp, c_ast.Assignment)):
        op = node.op[:-1] if isinstance(node, c_ast.Assignment) and node.op != "=" else node.op
        left = node.lvalue if isinstance(node, c_ast.Assignment) else node.left
        right = node.rvalue if isinstance(node, c_ast.Assignment) else node.right
        if op in ("/", "%", "<<", ">>", "+", "-", "*"):
            lval = _eval_const(left, enums, consts, c_ast, c_types)
            rval = _eval_const(right, enums, consts, c_ast, c_types)
            lty = _expr_int_type(left, env, funcs, enums, c_ast, c_types)
            rty = _expr_int_type(right, env, funcs, enums, c_ast, c_types)
            res_ty = (
                c_types.promote(lty) if op in ("<<", ">>") and lty
                else c_types.common(lty, rty) if lty and rty
                else lty or rty
            )
            if op in ("/", "%"):
                if rval == 0 and (lty is None or c_types.is_int(lty) or lty == "bool"):
                    _refuse(node, fallback_file, f"{'division' if op == '/' else 'modulo'} by zero (undefined behaviour)")
                if rval == -1 and lval is not None and res_ty in ("i32", "i64") and lval == _INT_BOUNDS[res_ty][0]:
                    _refuse(node, fallback_file, f"signed {'division' if op == '/' else 'modulo'} overflow on {res_ty} minimum / -1 (undefined behaviour)")
            elif op in ("<<", ">>"):
                bits = _INT_BITS.get(res_ty or "i32", 32)
                if rval is not None and (rval < 0 or rval >= bits):
                    _refuse(node, fallback_file, f"shift count {rval} out of range for {bits}-bit type (undefined behaviour)")
                if op == "<<" and lval is not None and rval is not None and res_ty in ("i32", "i64"):
                    if lval < 0:
                        _refuse(node, fallback_file, "left shift of negative signed integer (undefined behaviour)")
                    if lval > (_INT_BOUNDS[res_ty][1] >> rval):
                        _refuse(node, fallback_file, f"signed left shift overflow in {res_ty} (undefined behaviour)")
            elif op in ("+", "-", "*") and lval is not None and rval is not None and res_ty in ("i32", "i64"):
                if not isinstance(node, c_ast.Assignment):
                    res = lval + rval if op == "+" else lval - rval if op == "-" else lval * rval
                    lo, hi = _INT_BOUNDS[res_ty]
                    if res < lo or res > hi:
                        _refuse(node, fallback_file, f"signed integer overflow in {res_ty} constant expression (undefined behaviour)")
    if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID) and node.name.name == "free":
        args = node.args.exprs if node.args else []
        if len(args) == 1 and isinstance(args[0], c_ast.ID):
            if args[0].name in freed_ptrs:
                _refuse(node, fallback_file, f"double free of '{args[0].name}' (undefined behaviour)")
    for _, child in node.children():
        _check_constant_ub_expr(child, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)


def _check_long_and_ldouble(ast, fallback_file: str, host_long_bytes: int, c_ast, c_rust_walk) -> None:
    """Reject ``long double`` always, and ``long`` (non-``long long``) when host differs from LP64."""
    mismatch = host_long_bytes != ASSUMED_LONG_BYTES
    for node in c_rust_walk(ast):
        if isinstance(node, c_ast.IdentifierType):
            words = list(node.names)
            if "long" in words and "double" in words:
                _refuse(node, fallback_file, "platform-dependent 'long double' is not supported")
            if mismatch and words.count("long") == 1:
                _refuse(
                    node,
                    fallback_file,
                    f"platform-dependent 'long' (host GCC sizeof(long)={host_long_bytes}, engine assumes {ASSUMED_LONG_BYTES} LP64)",
                )
        elif isinstance(node, c_ast.Constant):
            raw = node.value
            suffix = raw[len(raw.rstrip("uUlLfF")):].lower()
            if node.type in ("float", "double") and "l" in suffix:
                _refuse(node, fallback_file, "platform-dependent 'long double' literal is not supported")
            if mismatch and node.type == "int" and suffix.count("l") == 1:
                _refuse(
                    node,
                    fallback_file,
                    f"platform-dependent 'long' literal (host GCC sizeof(long)={host_long_bytes}, engine assumes {ASSUMED_LONG_BYTES} LP64)",
                )


def _mark_written_names(node, c_ast, out: set[str]) -> None:
    if node is None:
        return
    if isinstance(node, c_ast.Assignment) and isinstance(node.lvalue, c_ast.ID):
        out.add(node.lvalue.name)
    elif isinstance(node, c_ast.UnaryOp) and node.op in ("&", "++", "--", "p++", "p--") and isinstance(node.expr, c_ast.ID):
        out.add(node.expr.name)
    for _, child in node.children():
        _mark_written_names(child, c_ast, out)


def _check_uninit_reads(node, fallback_file: str, uninit: set[str], c_ast) -> None:
    if node is None or not uninit:
        return
    if isinstance(node, c_ast.UnaryOp) and node.op in ("&", "sizeof"):
        return
    if isinstance(node, c_ast.ID) and node.name in uninit:
        _refuse(node, fallback_file, f"read of uninitialized variable '{node.name}' (undefined behaviour)")
    for _, child in node.children():
        _check_uninit_reads(child, fallback_file, uninit, c_ast)


def _check_stmt_list(
    stmts,
    fallback_file: str,
    env: dict[str, str],
    funcs: dict[str, str],
    arrays: dict[str, int],
    typedefs: dict[str, str],
    structs: dict,
    enums: dict[str, int],
    enum_names: set[str],
    consts: dict[str, tuple[str, int]],
    null_ptrs: set[str],
    freed_ptrs: set[str],
    uninit: set[str],
    c_ast,
    c_types,
) -> None:
    for stmt in stmts or ():
        if isinstance(stmt, c_ast.Decl):
            name = stmt.name
            if stmt.init is not None:
                _check_uninit_reads(stmt.init, fallback_file, uninit, c_ast)
                _check_unsequenced_in_expr(stmt.init, fallback_file, set(env), c_ast)
                _check_constant_ub_expr(stmt.init, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
                written_init: set[str] = set()
                _mark_written_names(stmt.init, c_ast, written_init)
                uninit -= written_init
            if name:
                if isinstance(stmt.type, c_ast.ArrayDecl):
                    size = _eval_const(stmt.type.dim, enums, consts, c_ast, c_types) if stmt.type.dim is not None else None
                    if size is None and isinstance(stmt.init, c_ast.InitList):
                        size = len(stmt.init.exprs)
                    if size is not None:
                        arrays[name] = size
                    env[name] = "ptr"
                elif isinstance(stmt.type, c_ast.PtrDecl):
                    env[name] = "ptr"
                    if stmt.init is not None and _is_null_expr(stmt.init, null_ptrs, c_ast):
                        null_ptrs.add(name)
                    elif stmt.init is not None:
                        null_ptrs.discard(name)
                    else:
                        uninit.add(name)
                else:
                    try:
                        ty = _safe_kind(stmt.type, typedefs, structs, enum_names, c_ast, c_types)
                    except ValueError:
                        ty = "unknown"
                    env[name] = ty
                    if stmt.init is None and (c_types.is_int(ty) or c_types.is_float(ty) or ty == "bool") and "static" not in (stmt.storage or ()):
                        uninit.add(name)
                    else:
                        uninit.discard(name)
        elif isinstance(stmt, c_ast.Compound):
            _check_stmt_list(
                stmt.block_items, fallback_file,
                dict(env), funcs, dict(arrays), typedefs, structs, enums, enum_names, consts,
                set(null_ptrs), set(freed_ptrs), set(uninit), c_ast, c_types,
            )
        elif isinstance(stmt, c_ast.If):
            _check_uninit_reads(stmt.cond, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt.cond, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(stmt.cond, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
            t_null, t_freed, t_uninit = set(null_ptrs), set(freed_ptrs), set(uninit)
            _check_stmt_list([stmt.iftrue], fallback_file, dict(env), funcs, dict(arrays), typedefs, structs, enums, enum_names, consts, t_null, t_freed, t_uninit, c_ast, c_types)
            f_null, f_freed, f_uninit = set(null_ptrs), set(freed_ptrs), set(uninit)
            if stmt.iffalse is not None:
                _check_stmt_list([stmt.iffalse], fallback_file, dict(env), funcs, dict(arrays), typedefs, structs, enums, enum_names, consts, f_null, f_freed, f_uninit, c_ast, c_types)
            # Conservative join: drop uninit/null/freed if either branch could have initialized or reassigned.
            written: set[str] = set()
            _mark_written_names(stmt.iftrue, c_ast, written)
            _mark_written_names(stmt.iffalse, c_ast, written)
            uninit -= written
            null_ptrs -= written
            freed_ptrs -= written
        elif isinstance(stmt, (c_ast.While, c_ast.DoWhile, c_ast.For, c_ast.Switch)):
            written: set[str] = set()
            _mark_written_names(stmt, c_ast, written)
            if isinstance(stmt, c_ast.For) and stmt.init is not None:
                sub_items = stmt.init.decls if isinstance(stmt.init, c_ast.DeclList) else [stmt.init]
                sub_env, sub_arr = dict(env), dict(arrays)
                sub_null, sub_freed, sub_uninit = set(null_ptrs), set(freed_ptrs), set(uninit)
                _check_stmt_list(sub_items, fallback_file, sub_env, funcs, sub_arr, typedefs, structs, enums, enum_names, consts, sub_null, sub_freed, sub_uninit, c_ast, c_types)
                _check_unsequenced_in_expr(stmt.cond, fallback_file, set(sub_env), c_ast)
                _check_constant_ub_expr(stmt.cond, fallback_file, sub_env, funcs, sub_arr, enums, consts, sub_null, sub_freed, c_ast, c_types)
                _check_unsequenced_in_expr(stmt.next, fallback_file, set(sub_env), c_ast)
                _check_constant_ub_expr(stmt.next, fallback_file, sub_env, funcs, sub_arr, enums, consts, sub_null, sub_freed, c_ast, c_types)
                _check_stmt_list([stmt.stmt], fallback_file, sub_env, funcs, sub_arr, typedefs, structs, enums, enum_names, consts, sub_null - written, sub_freed - written, sub_uninit - written, c_ast, c_types)
            else:
                if getattr(stmt, "cond", None) is not None:
                    _check_uninit_reads(stmt.cond, fallback_file, uninit - written, c_ast)
                    _check_unsequenced_in_expr(stmt.cond, fallback_file, set(env), c_ast)
                    _check_constant_ub_expr(stmt.cond, fallback_file, env, funcs, arrays, enums, consts, null_ptrs - written, freed_ptrs - written, c_ast, c_types)
                _check_stmt_list([stmt.stmt], fallback_file, dict(env), funcs, dict(arrays), typedefs, structs, enums, enum_names, consts, null_ptrs - written, freed_ptrs - written, uninit - written, c_ast, c_types)
            uninit -= written
            null_ptrs -= written
            freed_ptrs -= written
        elif isinstance(stmt, c_ast.Assignment):
            if stmt.op != "=":
                _check_uninit_reads(stmt.lvalue, fallback_file, uninit, c_ast)
            _check_uninit_reads(stmt.rvalue, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(stmt, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
            if isinstance(stmt.lvalue, c_ast.ID):
                name = stmt.lvalue.name
                uninit.discard(name)
                if env.get(name) == "ptr":
                    freed_ptrs.discard(name)
                    if _is_null_expr(stmt.rvalue, null_ptrs, c_ast):
                        null_ptrs.add(name)
                    else:
                        null_ptrs.discard(name)
        elif isinstance(stmt, c_ast.Return):
            if stmt.expr is not None:
                _check_uninit_reads(stmt.expr, fallback_file, uninit, c_ast)
                _check_unsequenced_in_expr(stmt.expr, fallback_file, set(env), c_ast)
                _check_constant_ub_expr(stmt.expr, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
        else:
            if isinstance(stmt, (c_ast.Case, c_ast.Default)):
                _check_stmt_list(stmt.stmts, fallback_file, env, funcs, arrays, typedefs, structs, enums, enum_names, consts, null_ptrs, freed_ptrs, uninit, c_ast, c_types)
                continue
            if isinstance(stmt, c_ast.Label):
                _check_stmt_list([stmt.stmt], fallback_file, env, funcs, arrays, typedefs, structs, enums, enum_names, consts, null_ptrs, freed_ptrs, uninit, c_ast, c_types)
                continue
            _check_uninit_reads(stmt, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(stmt, fallback_file, env, funcs, arrays, enums, consts, null_ptrs, freed_ptrs, c_ast, c_types)
            if isinstance(stmt, c_ast.FuncCall) and isinstance(stmt.name, c_ast.ID) and stmt.name.name == "free":
                args = stmt.args.exprs if stmt.args else []
                if len(args) == 1 and isinstance(args[0], c_ast.ID):
                    freed_ptrs.add(args[0].name)
            # Passing &x to a function may initialize x.
            written = set()
            _mark_written_names(stmt, c_ast, written)
            uninit -= written


def _parse_for_checks(path: Path, include_dirs: list[Path]):
    """Preprocess with ``c_rust.project.Preprocessor`` and parse with ``pycparser``."""
    from pycparser import CParser, c_ast

    from compiler_pipeline.c_rust import types as c_types
    from compiler_pipeline.c_rust.lower import walk as c_rust_walk
    from compiler_pipeline.c_rust.project import Preprocessor, _PRELUDE

    raw = path.read_text(encoding="utf-8-sig")
    pp = Preprocessor(include_dirs=include_dirs, is_cpp=False, emit_includes=False)
    pp.obj_macros.setdefault("NULL", "0")
    try:
        expanded = pp.process(raw, current_file=path)
    except ValueError:
        return None, c_ast, c_types, c_rust_walk
    # Provide minimal system typedef stubs (e.g., FILE) if the source included <stdio.h>.
    stubs = []
    seen: set[str] = set()
    for header in _STD_INCLUDE_RE.findall(raw):
        stub = _SYSTEM_STUBS.get(header, "")
        if stub and stub not in seen:
            seen.add(stub)
            stubs.append(stub)
    prefix = _PRELUDE.rstrip("\n") + (" " + " ".join(stubs) if stubs else "") + "\n"
    try:
        ast = CParser().parse(prefix + expanded, filename=path.name)
    except Exception:
        return None, c_ast, c_types, c_rust_walk
    # Adjust line numbers back by the single prelude line.
    for node in c_rust_walk(ast):
        if node.coord is not None and node.coord.line is not None and node.coord.line > 1:
            node.coord.line -= 1
    return ast, c_ast, c_types, c_rust_walk


def check_source_file(path: Path, include_dirs: list[Path], *, host_long_bytes: int | None = None) -> None:
    """Check one C translation unit for LP64/LLP64 ``long`` mismatches and detectable UB."""
    ast, c_ast, c_types, c_rust_walk = _parse_for_checks(path, include_dirs)
    if ast is None:
        return
    long_bytes = host_sizeof_long() if host_long_bytes is None else host_long_bytes
    _check_long_and_ldouble(ast, path.name, long_bytes, c_ast, c_rust_walk)

    typedefs: dict[str, str] = {}
    structs: dict[str, object] = {}
    enums: dict[str, int] = {}
    enum_names: set[str] = set()
    consts: dict[str, tuple[str, int]] = {}
    funcs: dict[str, str] = {}
    global_env: dict[str, str] = {}
    global_arrays: dict[str, int] = {}

    for ext in ast.ext:
        if isinstance(ext, c_ast.Typedef):
            try:
                typedefs[ext.name] = _safe_kind(ext.type, typedefs, structs, enum_names, c_ast, c_types)
            except ValueError:
                pass
            if isinstance(ext.type, c_ast.TypeDecl) and isinstance(ext.type.type, c_ast.Struct) and ext.type.type.decls is not None:
                structs[ext.name] = True
            if isinstance(ext.type, c_ast.TypeDecl) and isinstance(ext.type.type, c_ast.Enum):
                enum_names.add(ext.name)
                if ext.type.type.values is not None:
                    nxt = 0
                    for ev in ext.type.type.values.enumerators:
                        val = _eval_const(ev.value, enums, consts, c_ast, c_types) if ev.value is not None else nxt
                        if val is not None:
                            enums[ev.name] = val
                            nxt = val + 1
        elif isinstance(ext, c_ast.Decl):
            if isinstance(ext.type, c_ast.Struct) and ext.type.name and ext.type.decls is not None:
                structs[ext.type.name] = True
            elif isinstance(ext.type, c_ast.Enum):
                if ext.type.name:
                    enum_names.add(ext.type.name)
                if ext.type.values is not None:
                    nxt = 0
                    for ev in ext.type.values.enumerators:
                        val = _eval_const(ev.value, enums, consts, c_ast, c_types) if ev.value is not None else nxt
                        if val is not None:
                            enums[ev.name] = val
                            nxt = val + 1
            elif ext.name and isinstance(ext.type, c_ast.FuncDecl):
                try:
                    funcs[ext.name] = _safe_kind(ext.type.type, typedefs, structs, enum_names, c_ast, c_types)
                except ValueError:
                    pass
            elif ext.name:
                if isinstance(ext.type, c_ast.ArrayDecl):
                    size = _eval_const(ext.type.dim, enums, consts, c_ast, c_types) if ext.type.dim is not None else None
                    if size is None and isinstance(ext.init, c_ast.InitList):
                        size = len(ext.init.exprs)
                    if size is not None:
                        global_arrays[ext.name] = size
                    global_env[ext.name] = "ptr"
                elif isinstance(ext.type, c_ast.PtrDecl):
                    global_env[ext.name] = "ptr"
                else:
                    try:
                        ty = _safe_kind(ext.type, typedefs, structs, enum_names, c_ast, c_types)
                    except ValueError:
                        ty = "unknown"
                    global_env[ext.name] = ty
                    if "const" in (ext.quals or ()) and ext.init is not None:
                        val = _eval_const(ext.init, enums, consts, c_ast, c_types)
                        if val is not None:
                            consts[ext.name] = (ty, val)
        elif isinstance(ext, c_ast.FuncDef):
            try:
                funcs[ext.decl.name] = _safe_kind(ext.decl.type.type, typedefs, structs, enum_names, c_ast, c_types)
            except ValueError:
                pass
            env = dict(global_env)
            arrays = dict(global_arrays)
            params = ext.decl.type.args.params if ext.decl.type.args else ()
            for p in params:
                if isinstance(p, c_ast.Decl) and p.name:
                    if isinstance(p.type, (c_ast.PtrDecl, c_ast.ArrayDecl)):
                        env[p.name] = "ptr"
                    else:
                        try:
                            env[p.name] = _safe_kind(p.type, typedefs, structs, enum_names, c_ast, c_types)
                        except ValueError:
                            env[p.name] = "unknown"
            _check_stmt_list(
                ext.body.block_items if ext.body else (),
                path.name,
                env, funcs, arrays, typedefs, structs, enums, enum_names, consts,
                set(), set(), set(), c_ast, c_types,
            )


def check_source_files(files: list[Path], *, host_long_bytes: int | None = None) -> None:
    """Run ``check_source_file`` on every implementation file in ``files``."""
    include_dirs = list(dict.fromkeys(f.parent for f in files))
    long_bytes = host_sizeof_long() if host_long_bytes is None else host_long_bytes
    for f in files:
        if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx"):
            check_source_file(f, include_dirs, host_long_bytes=long_bytes)


_FILE_LINE_RE = re.compile(r"^[^:\r\n]+:\d+:\s")
_C_LINE_RE = re.compile(r"^c line (\d+):\s*(.*)$")
_NEAR_LINE_RE = re.compile(r"\bnear line (\d+)\b")
_PTR_NAME_RE = re.compile(r"\bthe pointer ([A-Za-z_]\w*)")
_FUNC_PREFIX_RE = re.compile(r":\s*([A-Za-z_]\w*):\s")


def format_refusal(message: str, files: list[Path]) -> str:
    """Ensure refusals from the shared engine carry an accurate ``file:line:`` prefix."""
    if _FILE_LINE_RE.match(message):
        return message
    entry = files[0]
    if match := _C_LINE_RE.match(message):
        return f"{entry.name}:{match.group(1)}: {match.group(2)}"
    if match := _NEAR_LINE_RE.search(message):
        return f"{entry.name}:{match.group(1)}: {message}"
    target_names: list[str] = []
    if match := _PTR_NAME_RE.search(message):
        target_names.append(match.group(1))
    if match := _FUNC_PREFIX_RE.search(message):
        target_names.append(match.group(1))
    if target_names:
        include_dirs = list(dict.fromkeys(f.parent for f in files))
        for f in files:
            if f.suffix.lower() in (".h", ".hh", ".hpp", ".hxx"):
                continue
            ast, c_ast, _, c_rust_walk = _parse_for_checks(f, include_dirs)
            if ast is None:
                continue
            for node in c_rust_walk(ast):
                if isinstance(node, c_ast.FuncDef) and node.decl.name in target_names and node.coord:
                    return f"{f.name}:{node.coord.line}: {message}"
                if isinstance(node, c_ast.Decl) and node.name in target_names and node.coord:
                    return f"{f.name}:{node.coord.line}: {message}"
    return f"{entry.name}:1: {message}"
