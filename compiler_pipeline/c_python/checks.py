"""Pair-specific GCC gate, data-model checks, and static UB checks for ``umig c-python``.

Reuses ``compiler_pipeline.c_rust`` (read-only) for preprocessing header presets,
integer/type classification, constant evaluation, and AST traversal instead of
duplicating C parsing or type tables.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import NoReturn

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError
from repository_engine.trusted_tools import run

VALID_DATA_MODELS = ("host", "lp64", "llp64")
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
def _gcc_predefined_macros() -> str:
    gcc = shutil.which("gcc")
    if not gcc:
        return ""
    proc = subprocess.run(
        [gcc, "-dM", "-E", "-xc", os.devnull],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    return proc.stdout if proc.returncode == 0 else ""


def host_sizeof_long() -> int:
    """Query the installed ``gcc`` for ``__SIZEOF_LONG__`` (defaults to 8 if unavailable)."""
    if match := _LONG_MACRO_RE.search(_gcc_predefined_macros()):
        return int(match.group(1))
    return 8


def host_char_unsigned() -> bool:
    """Query the installed ``gcc`` for ``__CHAR_UNSIGNED__``."""
    return bool(_UNSIGNED_CHAR_RE.search(_gcc_predefined_macros()))


def resolve_long_bytes(data_model: str = "host") -> int:
    """Return assumed ``sizeof(long)`` in bytes for ``data_model`` (``host``, ``lp64``, or ``llp64``)."""
    dm = data_model.lower()
    if dm == "host":
        return host_sizeof_long()
    if dm == "lp64":
        return 8
    if dm == "llp64":
        return 4
    raise RouteError(f"unsupported data model: {data_model!r} (expected one of {', '.join(VALID_DATA_MODELS)})")


def format_frontend_label(data_model: str = "host") -> str:
    """Describe the C11 frontend and explicit data-model assumptions for ``report.json``."""
    assumed = resolve_long_bytes(data_model)
    host = host_sizeof_long()
    abi = "LP64" if assumed == 8 else "LLP64"
    char_sign = "unsigned" if host_char_unsigned() else "signed"
    return (
        f"gcc -std=c11 -fsyntax-only + UIR + umig-lir-v1 "
        f"(assumed sizeof(long)={assumed}, {abi}; host sizeof(long)={host}; char={char_sign})"
    )


def _gcc_flags(files: list[Path], include_dirs: Sequence[Path] = (), defines: Mapping[str, str] | None = None) -> list[str]:
    flags: list[str] = []
    for inc in dict.fromkeys([*(f.parent for f in files), *(Path(d) for d in include_dirs)]):
        flags.append(f"-I{inc}")
    for name, val in (defines or {}).items():
        flags.append(f"-D{name}" if val == "" else f"-D{name}={val}")
    return flags


def check_c_gcc(
    files: list[Path],
    *,
    include_dirs: Sequence[Path] = (),
    defines: Mapping[str, str] | None = None,
) -> tuple[bool, str]:
    """Validate C11 inputs with ``gcc -std=c11 -fsyntax-only`` (no clang dependency)."""
    gcc = shutil.which("gcc")
    if not gcc:
        raise RouteError("missing compiler: gcc (umig c-python requires gcc -std=c11)")
    if not include_dirs and not defines:
        return engine_route.check_c(files)
    units = [str(f) for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    if not units:
        raise RouteError("at least one implementation file is required")
    cmd = [gcc, "-std=c11", *_gcc_flags(files, include_dirs, defines), "-fsyntax-only", "-Werror=implicit-function-declaration", *units]
    proc = run(cmd, cwd=files[0].parent, timeout=120)
    return proc.returncode == 0, "" if proc.returncode == 0 else (proc.stderr or proc.stdout).decode(errors="replace")[:4000]


def build_c_binary(
    files: list[Path],
    work: Path,
    *,
    include_dirs: Sequence[Path] = (),
    defines: Mapping[str, str] | None = None,
) -> list[str]:
    """Compile the original C11 program with ``gcc -std=c11 -O1`` and return its run command."""
    gcc = shutil.which("gcc")
    if not gcc:
        raise RouteError("missing compiler: gcc (umig c-python requires gcc -std=c11)")
    units = [str(f) for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    if not units:
        raise RouteError("at least one implementation file is required")
    exe = work / ("original.exe" if os.name == "nt" else "original")
    cmd = [gcc, "-std=c11", "-O1", *_gcc_flags(files, include_dirs, defines), *units, "-lm", "-o", str(exe)]
    proc = run(cmd, cwd=work, timeout=120)
    if proc.returncode:
        raise RouteError("original program does not build", [(proc.stderr or proc.stdout).decode(errors="replace")[:4000]])
    return [str(exe)]


def _loc(node, fallback_file: str) -> str:
    coord = getattr(node, "coord", None)
    if coord is None:
        return f"{fallback_file}:1"
    raw_file = coord.file or fallback_file
    name = Path(raw_file).name if raw_file else fallback_file
    line = max(1, int(coord.line or 1))
    return f"{name}:{line}"


def _refuse(node, fallback_file: str, reason: str) -> NoReturn:
    raise ValueError(f"{_loc(node, fallback_file)}: {reason}")


def _is_null_expr(node, null_ptrs: set[str], c_ast) -> bool:
    while isinstance(node, c_ast.Cast):
        node = node.expr
    if isinstance(node, c_ast.Constant) and node.type.endswith("int"):
        return node.value.rstrip("uUlL") in ("0", "0x0", "0X0")
    if isinstance(node, c_ast.ID):
        return node.name == "NULL" or node.name in null_ptrs
    return False


def _long_kind(unsigned: bool, long_bytes: int) -> str:
    if long_bytes >= 8:
        return "u64" if unsigned else "i64"
    return "u32" if unsigned else "i32"


def _expr_int_type(
    node,
    env: dict[str, str],
    funcs: dict[str, str],
    enums: dict[str, int],
    long_bytes: int,
    c_ast,
    c_types,
) -> str | None:
    if isinstance(node, c_ast.Constant):
        if node.type == "char":
            return "i32"
        if not node.type.endswith("int"):   # also "long long int" and the like, for a suffix
            return None
        try:
            num = c_types.magnitude(node)
        except ValueError:
            return None
        suffix = node.value[len(node.value.rstrip("uUlL")):].lower()
        unsigned = "u" in suffix
        lcount = suffix.count("l")
        if lcount == 1:
            if long_bytes >= 8:
                return "u64" if unsigned or num >= (1 << 63) else "i64"
            return "u32" if unsigned or num >= (1 << 31) else ("u64" if num >= (1 << 32) else "i32")
        wide = lcount >= 2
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
            return _safe_kind(node.to_type.type, {}, {}, set(), long_bytes, c_ast, c_types)
        except ValueError:
            return None
    if isinstance(node, c_ast.UnaryOp):
        if node.op == "!":
            return "i32"
        if node.op in ("+", "-", "~"):
            inner = _expr_int_type(node.expr, env, funcs, enums, long_bytes, c_ast, c_types)
            return c_types.promote(inner) if inner and (c_types.is_int(inner) or inner == "bool") else None
        if node.op in ("++", "--", "p++", "p--"):
            return _expr_int_type(node.expr, env, funcs, enums, long_bytes, c_ast, c_types)
    if isinstance(node, c_ast.BinaryOp):
        if node.op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
            return "i32"
        lt = _expr_int_type(node.left, env, funcs, enums, long_bytes, c_ast, c_types)
        rt = _expr_int_type(node.right, env, funcs, enums, long_bytes, c_ast, c_types)
        if node.op in ("<<", ">>"):
            return c_types.promote(lt) if lt and (c_types.is_int(lt) or lt == "bool") else None
        if lt and rt and (c_types.is_int(lt) or lt == "bool") and (c_types.is_int(rt) or rt == "bool"):
            return c_types.common(lt, rt)
    if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID):
        ret = funcs.get(node.name.name)
        if ret and (c_types.is_int(ret) or ret == "bool"):
            return ret
    return None


def _safe_kind(type_node, typedefs, structs, enum_names, long_bytes: int, c_ast, c_types) -> str:
    """Resolve scalar/pointer C types using ``long_bytes`` (4 for LLP64, 8 for LP64)."""
    if isinstance(type_node, c_ast.TypeDecl) and isinstance(type_node.type, c_ast.IdentifierType):
        words = list(type_node.type.names)
        if "long" in words and words.count("long") == 1 and "double" not in words:
            return _long_kind("unsigned" in words, long_bytes)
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
    if isinstance(node, c_ast.UnaryOp) and node.op in ("&", "sizeof"):
        return
    if isinstance(node, c_ast.ID):
        reads.setdefault(node.name, []).append(node)
        return
    if isinstance(node, c_ast.FuncCall):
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
            if len(wnodes) == 1 and isinstance(wnodes[0], c_ast.Assignment) and isinstance(wnodes[0].lvalue, c_ast.ID) and wnodes[0].lvalue.name == name:
                if node is wnodes[0]:
                    continue
            _refuse(wnodes[0], fallback_file, f"unsequenced modification and access of '{name}' (undefined behaviour)")
    if isinstance(node, c_ast.FuncCall) and node.args:
        for arg in node.args.exprs:
            if isinstance(arg, (c_ast.BinaryOp, c_ast.TernaryOp, c_ast.ExprList)):
                _check_unsequenced_in_expr(arg, fallback_file, scalar_vars, c_ast)


def _check_constant_ub_expr(
    node,
    fallback_file: str,
    env: dict[str, str],
    funcs: dict[str, str],
    func_arities: dict[str, int],
    fp_targets: dict[str, str],
    arrays: dict[str, int],
    enums: dict[str, int],
    consts: dict[str, tuple[str, int]],
    null_ptrs: set[str],
    freed_ptrs: set[str],
    long_bytes: int,
    c_ast,
    c_types,
) -> None:
    if node is None:
        return
    if isinstance(node, c_ast.Cast):
        # Refuse casting non-zero integer constant to pointer or pointer to narrow integer.
        to_ty = node.to_type.type
        if isinstance(to_ty, c_ast.PtrDecl):
            ival = _eval_const(node.expr, enums, consts, c_ast, c_types)
            ity = _expr_int_type(node.expr, env, funcs, enums, long_bytes, c_ast, c_types)
            if ival is not None and ival != 0 and ity is not None:
                _refuse(node, fallback_file, f"cast of non-zero integer {ival} to pointer is not supported")
        else:
            try:
                target_kind = _safe_kind(to_ty, {}, {}, set(), long_bytes, c_ast, c_types)
            except ValueError:
                target_kind = ""
            if target_kind in ("i8", "u8", "i16", "u16", "i32", "u32") and isinstance(node.expr, c_ast.ID) and env.get(node.expr.name) == "ptr":
                _refuse(node, fallback_file, f"lossy cast of pointer '{node.expr.name}' to '{target_kind}'")
    if isinstance(node, c_ast.UnaryOp):
        if node.op == "sizeof":
            return
        if node.op == "&" and isinstance(node.expr, c_ast.ArrayRef):
            _check_constant_ub_expr(
                node.expr.subscript, fallback_file, env, funcs, func_arities, fp_targets,
                arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
            )
            return
        if node.op == "*":
            if _is_null_expr(node.expr, null_ptrs, c_ast):
                _refuse(node, fallback_file, "dereference of NULL pointer (undefined behaviour)")
            if isinstance(node.expr, c_ast.ID) and node.expr.name in freed_ptrs:
                _refuse(node, fallback_file, f"use after free of '{node.expr.name}' (undefined behaviour)")
        if node.op == "-":
            val = _eval_const(node.expr, enums, consts, c_ast, c_types)
            ty = _expr_int_type(node.expr, env, funcs, enums, long_bytes, c_ast, c_types)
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
            lty = _expr_int_type(left, env, funcs, enums, long_bytes, c_ast, c_types)
            rty = _expr_int_type(right, env, funcs, enums, long_bytes, c_ast, c_types)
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
    if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID):
        callee = node.name.name
        args = node.args.exprs if node.args else []
        if callee == "free" and len(args) == 1 and isinstance(args[0], c_ast.ID):
            if args[0].name in freed_ptrs:
                _refuse(node, fallback_file, f"double free of '{args[0].name}' (undefined behaviour)")
        elif callee in ("setjmp", "longjmp"):
            _refuse(node, fallback_file, f"non-local jump '{callee}' is not supported")
        elif callee == "malloc" and len(args) == 1:
            sz = _eval_const(args[0], enums, consts, c_ast, c_types)
            if sz is not None and sz < 0:
                _refuse(node, fallback_file, f"negative malloc size {sz} (undefined behaviour)")
        elif callee == "calloc" and len(args) == 2:
            cnt = _eval_const(args[0], enums, consts, c_ast, c_types)
            esz = _eval_const(args[1], enums, consts, c_ast, c_types)
            if (cnt is not None and cnt < 0) or (esz is not None and esz < 0):
                _refuse(node, fallback_file, "negative calloc argument (undefined behaviour)")
            if cnt is not None and esz is not None and cnt * esz >= (1 << 64):
                _refuse(node, fallback_file, "calloc size multiplication overflows 64-bit size_t")
        elif callee in ("printf", "fprintf"):
            fmt_idx = 1 if callee == "fprintf" else 0
            if len(args) > fmt_idx and isinstance(args[fmt_idx], c_ast.Constant) and args[fmt_idx].type == "string":
                fmt_text = args[fmt_idx].value
                if re.search(r"(?<!%)%[-+0 #]*(?:\*|\d*)(?:\.\d+)?(?:ll|hh|[hljzt])?[pn]", fmt_text):
                    _refuse(args[fmt_idx], fallback_file, "unsupported printf conversion (%p/%n)")
        elif callee in fp_targets and fp_targets[callee] in func_arities:
            expected_n = func_arities[fp_targets[callee]]
            if len(args) != expected_n:
                _refuse(node, fallback_file, f"function pointer '{callee}' called with {len(args)} argument(s), expected {expected_n}")
    for _, child in node.children():
        _check_constant_ub_expr(
            child, fallback_file, env, funcs, func_arities, fp_targets,
            arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
        )


def _check_unsupported_and_data_model(ast, fallback_file: str, assumed_long: int, host_long: int, c_ast, c_rust_walk) -> None:
    """Reject unsupported C11 features and ``long`` mismatches when explicit data model differs from host."""
    mismatch = assumed_long != host_long
    for node in c_rust_walk(ast):
        if isinstance(node, c_ast.Union) and node.decls is not None:
            _refuse(node, fallback_file, "union types are not supported (type punning requires memory layout)")
        elif isinstance(node, c_ast.Decl):
            quals = set(getattr(node, "quals", ()) or ())
            if quals & {"volatile", "_Atomic"}:
                _refuse(node, fallback_file, f"unsupported type qualifier {sorted(quals & {'volatile', '_Atomic'})[0]}")
            if getattr(node, "bitsize", None) is not None:
                _refuse(node, fallback_file, "struct bitfields are not supported")
        elif isinstance(node, c_ast.Struct) and node.decls:
            for field in node.decls:
                if isinstance(field, c_ast.Decl) and isinstance(field.type, c_ast.ArrayDecl) and field.type.dim is None:
                    _refuse(field, fallback_file, "flexible array member is not supported")
        elif isinstance(node, c_ast.EllipsisParam):
            _refuse(node, fallback_file, "variadic functions (...) are not supported")
        elif isinstance(node, c_ast.IdentifierType):
            words = list(node.names)
            if "long" in words and "double" in words:
                _refuse(node, fallback_file, "platform-dependent 'long double' is not supported")
            if mismatch and words.count("long") == 1:
                _refuse(
                    node,
                    fallback_file,
                    f"platform-dependent 'long' (host GCC sizeof(long)={host_long}, requested data model assumes {assumed_long})",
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
                    f"platform-dependent 'long' literal (host GCC sizeof(long)={host_long}, requested data model assumes {assumed_long})",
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
    func_arities: dict[str, int],
    fp_targets: dict[str, str],
    local_nonstatic: set[str],
    arrays: dict[str, int],
    typedefs: dict[str, str],
    structs: dict,
    enums: dict[str, int],
    enum_names: set[str],
    consts: dict[str, tuple[str, int]],
    null_ptrs: set[str],
    freed_ptrs: set[str],
    uninit: set[str],
    long_bytes: int,
    c_ast,
    c_types,
) -> None:
    for stmt in stmts or ():
        if isinstance(stmt, c_ast.Decl):
            name = stmt.name
            if stmt.init is not None:
                _check_uninit_reads(stmt.init, fallback_file, uninit, c_ast)
                _check_unsequenced_in_expr(stmt.init, fallback_file, set(env), c_ast)
                _check_constant_ub_expr(
                    stmt.init, fallback_file, env, funcs, func_arities, fp_targets,
                    arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
                )
                written_init: set[str] = set()
                _mark_written_names(stmt.init, c_ast, written_init)
                uninit -= written_init
            if name:
                if "static" not in (stmt.storage or ()):
                    local_nonstatic.add(name)
                if isinstance(stmt.type, c_ast.ArrayDecl):
                    size = _eval_const(stmt.type.dim, enums, consts, c_ast, c_types) if stmt.type.dim is not None else None
                    if size is None and isinstance(stmt.init, c_ast.InitList):
                        size = len(stmt.init.exprs)
                    if size is not None:
                        arrays[name] = size
                    env[name] = "ptr"
                elif isinstance(stmt.type, c_ast.PtrDecl):
                    env[name] = "ptr"
                    if isinstance(stmt.init, c_ast.ID) and stmt.init.name in func_arities:
                        fp_targets[name] = stmt.init.name
                    if stmt.init is not None and _is_null_expr(stmt.init, null_ptrs, c_ast):
                        null_ptrs.add(name)
                    elif stmt.init is not None:
                        null_ptrs.discard(name)
                    else:
                        uninit.add(name)
                else:
                    try:
                        ty = _safe_kind(stmt.type, typedefs, structs, enum_names, long_bytes, c_ast, c_types)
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
                dict(env), funcs, func_arities, dict(fp_targets), set(local_nonstatic),
                dict(arrays), typedefs, structs, enums, enum_names, consts,
                set(null_ptrs), set(freed_ptrs), set(uninit), long_bytes, c_ast, c_types,
            )
        elif isinstance(stmt, c_ast.If):
            _check_uninit_reads(stmt.cond, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt.cond, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(
                stmt.cond, fallback_file, env, funcs, func_arities, fp_targets,
                arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
            )
            _check_stmt_list(
                [stmt.iftrue], fallback_file, dict(env), funcs, func_arities, dict(fp_targets),
                set(local_nonstatic), dict(arrays), typedefs, structs, enums, enum_names, consts,
                set(null_ptrs), set(freed_ptrs), set(uninit), long_bytes, c_ast, c_types,
            )
            if stmt.iffalse is not None:
                _check_stmt_list(
                    [stmt.iffalse], fallback_file, dict(env), funcs, func_arities, dict(fp_targets),
                    set(local_nonstatic), dict(arrays), typedefs, structs, enums, enum_names, consts,
                    set(null_ptrs), set(freed_ptrs), set(uninit), long_bytes, c_ast, c_types,
                )
            written: set[str] = set()
            _mark_written_names(stmt.iftrue, c_ast, written)
            _mark_written_names(stmt.iffalse, c_ast, written)
            uninit -= written
            null_ptrs -= written
            freed_ptrs -= written
            for wn in written:
                fp_targets.pop(wn, None)
        elif isinstance(stmt, (c_ast.While, c_ast.DoWhile, c_ast.For, c_ast.Switch)):
            written = set()
            _mark_written_names(stmt, c_ast, written)
            for wn in written:
                fp_targets.pop(wn, None)
            if isinstance(stmt, c_ast.For) and stmt.init is not None:
                sub_items = stmt.init.decls if isinstance(stmt.init, c_ast.DeclList) else [stmt.init]
                sub_env, sub_arr, sub_fp = dict(env), dict(arrays), dict(fp_targets)
                sub_null, sub_freed, sub_uninit = set(null_ptrs), set(freed_ptrs), set(uninit)
                _check_stmt_list(
                    sub_items, fallback_file, sub_env, funcs, func_arities, sub_fp,
                    set(local_nonstatic), sub_arr, typedefs, structs, enums, enum_names, consts,
                    sub_null, sub_freed, sub_uninit, long_bytes, c_ast, c_types,
                )
                _check_unsequenced_in_expr(stmt.cond, fallback_file, set(sub_env), c_ast)
                _check_constant_ub_expr(
                    stmt.cond, fallback_file, sub_env, funcs, func_arities, sub_fp,
                    sub_arr, enums, consts, sub_null, sub_freed, long_bytes, c_ast, c_types,
                )
                _check_unsequenced_in_expr(stmt.next, fallback_file, set(sub_env), c_ast)
                _check_constant_ub_expr(
                    stmt.next, fallback_file, sub_env, funcs, func_arities, sub_fp,
                    sub_arr, enums, consts, sub_null, sub_freed, long_bytes, c_ast, c_types,
                )
                _check_stmt_list(
                    [stmt.stmt], fallback_file, sub_env, funcs, func_arities, sub_fp,
                    set(local_nonstatic), sub_arr, typedefs, structs, enums, enum_names, consts,
                    sub_null - written, sub_freed - written, sub_uninit - written, long_bytes, c_ast, c_types,
                )
            else:
                if getattr(stmt, "cond", None) is not None:
                    _check_uninit_reads(stmt.cond, fallback_file, uninit - written, c_ast)
                    _check_unsequenced_in_expr(stmt.cond, fallback_file, set(env), c_ast)
                    _check_constant_ub_expr(
                        stmt.cond, fallback_file, env, funcs, func_arities, fp_targets,
                        arrays, enums, consts, null_ptrs - written, freed_ptrs - written, long_bytes, c_ast, c_types,
                    )
                _check_stmt_list(
                    [stmt.stmt], fallback_file, dict(env), funcs, func_arities, dict(fp_targets),
                    set(local_nonstatic), dict(arrays), typedefs, structs, enums, enum_names, consts,
                    null_ptrs - written, freed_ptrs - written, uninit - written, long_bytes, c_ast, c_types,
                )
            uninit -= written
            null_ptrs -= written
            freed_ptrs -= written
        elif isinstance(stmt, c_ast.Assignment):
            if stmt.op != "=":
                _check_uninit_reads(stmt.lvalue, fallback_file, uninit, c_ast)
            _check_uninit_reads(stmt.rvalue, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(
                stmt, fallback_file, env, funcs, func_arities, fp_targets,
                arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
            )
            if isinstance(stmt.lvalue, c_ast.ID):
                name = stmt.lvalue.name
                uninit.discard(name)
                if isinstance(stmt.rvalue, c_ast.ID) and stmt.rvalue.name in func_arities:
                    fp_targets[name] = stmt.rvalue.name
                else:
                    fp_targets.pop(name, None)
                if env.get(name) == "ptr":
                    freed_ptrs.discard(name)
                    if _is_null_expr(stmt.rvalue, null_ptrs, c_ast):
                        null_ptrs.add(name)
                    else:
                        null_ptrs.discard(name)
        elif isinstance(stmt, c_ast.Return):
            if stmt.expr is not None:
                if isinstance(stmt.expr, c_ast.UnaryOp) and stmt.expr.op == "&" and isinstance(stmt.expr.expr, c_ast.ID) and stmt.expr.expr.name in local_nonstatic:
                    _refuse(stmt, fallback_file, f"returning address of local variable '{stmt.expr.expr.name}' (undefined behaviour)")
                _check_uninit_reads(stmt.expr, fallback_file, uninit, c_ast)
                _check_unsequenced_in_expr(stmt.expr, fallback_file, set(env), c_ast)
                _check_constant_ub_expr(
                    stmt.expr, fallback_file, env, funcs, func_arities, fp_targets,
                    arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
                )
        else:
            if isinstance(stmt, (c_ast.Case, c_ast.Default)):
                _check_stmt_list(
                    stmt.stmts, fallback_file, env, funcs, func_arities, fp_targets,
                    local_nonstatic, arrays, typedefs, structs, enums, enum_names, consts,
                    null_ptrs, freed_ptrs, uninit, long_bytes, c_ast, c_types,
                )
                continue
            if isinstance(stmt, c_ast.Label):
                _check_stmt_list(
                    [stmt.stmt], fallback_file, env, funcs, func_arities, fp_targets,
                    local_nonstatic, arrays, typedefs, structs, enums, enum_names, consts,
                    null_ptrs, freed_ptrs, uninit, long_bytes, c_ast, c_types,
                )
                continue
            _check_uninit_reads(stmt, fallback_file, uninit, c_ast)
            _check_unsequenced_in_expr(stmt, fallback_file, set(env), c_ast)
            _check_constant_ub_expr(
                stmt, fallback_file, env, funcs, func_arities, fp_targets,
                arrays, enums, consts, null_ptrs, freed_ptrs, long_bytes, c_ast, c_types,
            )
            if isinstance(stmt, c_ast.FuncCall) and isinstance(stmt.name, c_ast.ID) and stmt.name.name == "free":
                args = stmt.args.exprs if stmt.args else []
                if len(args) == 1 and isinstance(args[0], c_ast.ID):
                    freed_ptrs.add(args[0].name)
            written = set()
            _mark_written_names(stmt, c_ast, written)
            uninit -= written


def _parse_for_checks(
    path: Path,
    include_dirs: list[Path],
    defines: Mapping[str, str] | None = None,
    *,
    long_bytes: int = 8,
):
    """Preprocess with ``c_rust.project.Preprocessor`` and parse with ``pycparser``."""
    from pycparser import CParser, c_ast

    from compiler_pipeline.c_rust import types as c_types
    from compiler_pipeline.c_rust.lower import walk as c_rust_walk
    from compiler_pipeline.c_rust.project import Preprocessor, _PRELUDE

    raw = path.read_text(encoding="utf-8-sig")
    pp = Preprocessor(include_dirs=include_dirs, defines=dict(defines or {}), is_cpp=False, emit_includes=False)
    pp.obj_macros.setdefault("NULL", "0")
    if long_bytes >= 8:
        pp.obj_macros.setdefault("LONG_MAX", "9223372036854775807L")
        pp.obj_macros.setdefault("LONG_MIN", "(-9223372036854775807L-1)")
        pp.obj_macros.setdefault("ULONG_MAX", "18446744073709551615UL")
    else:
        pp.obj_macros.setdefault("LONG_MAX", "2147483647L")
        pp.obj_macros.setdefault("LONG_MIN", "(-2147483647L-1)")
        pp.obj_macros.setdefault("ULONG_MAX", "4294967295UL")
    try:
        expanded = pp.process(raw, current_file=path)
    except ValueError:
        return None, c_ast, c_types, c_rust_walk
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
    for node in c_rust_walk(ast):
        if node.coord is not None and node.coord.line is not None and node.coord.line > 1:
            node.coord.line -= 1
    return ast, c_ast, c_types, c_rust_walk


def check_source_file(
    path: Path,
    include_dirs: list[Path],
    *,
    defines: Mapping[str, str] | None = None,
    long_bytes: int | None = None,
    host_long_bytes: int | None = None,
) -> None:
    """Check one C translation unit for data-model mismatches, unsupported constructs, and UB."""
    host_long = host_sizeof_long() if host_long_bytes is None else host_long_bytes
    assumed_long = host_long if long_bytes is None else long_bytes
    ast, c_ast, c_types, c_rust_walk = _parse_for_checks(path, include_dirs, defines, long_bytes=assumed_long)
    if ast is None:
        return
    _check_unsupported_and_data_model(ast, path.name, assumed_long, host_long, c_ast, c_rust_walk)

    typedefs: dict[str, str] = {}
    structs: dict[str, object] = {}
    enums: dict[str, int] = {}
    enum_names: set[str] = set()
    consts: dict[str, tuple[str, int]] = {}
    funcs: dict[str, str] = {}
    func_arities: dict[str, int] = {}
    global_env: dict[str, str] = {}
    global_arrays: dict[str, int] = {}

    for ext in ast.ext:
        if isinstance(ext, c_ast.Typedef):
            try:
                typedefs[ext.name] = _safe_kind(ext.type, typedefs, structs, enum_names, assumed_long, c_ast, c_types)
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
                params = ext.type.args.params if ext.type.args else []
                if len(params) == 1 and isinstance(params[0], c_ast.Typename) and isinstance(params[0].type, c_ast.TypeDecl) and isinstance(params[0].type.type, c_ast.IdentifierType) and params[0].type.type.names == ["void"]:
                    func_arities[ext.name] = 0
                else:
                    func_arities[ext.name] = len(params)
                try:
                    funcs[ext.name] = _safe_kind(ext.type.type, typedefs, structs, enum_names, assumed_long, c_ast, c_types)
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
                        ty = _safe_kind(ext.type, typedefs, structs, enum_names, assumed_long, c_ast, c_types)
                    except ValueError:
                        ty = "unknown"
                    global_env[ext.name] = ty
                    if "const" in (ext.quals or ()) and ext.init is not None:
                        val = _eval_const(ext.init, enums, consts, c_ast, c_types)
                        if val is not None:
                            consts[ext.name] = (ty, val)
        elif isinstance(ext, c_ast.FuncDef):
            params = ext.decl.type.args.params if ext.decl.type.args else []
            if len(params) == 1 and isinstance(params[0], c_ast.Typename) and isinstance(params[0].type, c_ast.TypeDecl) and isinstance(params[0].type.type, c_ast.IdentifierType) and params[0].type.type.names == ["void"]:
                func_arities[ext.decl.name] = 0
                params = []
            else:
                func_arities[ext.decl.name] = len(params)
            try:
                funcs[ext.decl.name] = _safe_kind(ext.decl.type.type, typedefs, structs, enum_names, assumed_long, c_ast, c_types)
            except ValueError:
                pass
            env = dict(global_env)
            arrays = dict(global_arrays)
            for p in params:
                if isinstance(p, c_ast.Decl) and p.name:
                    if isinstance(p.type, (c_ast.PtrDecl, c_ast.ArrayDecl)):
                        env[p.name] = "ptr"
                    else:
                        try:
                            env[p.name] = _safe_kind(p.type, typedefs, structs, enum_names, assumed_long, c_ast, c_types)
                        except ValueError:
                            env[p.name] = "unknown"
            _check_stmt_list(
                ext.body.block_items if ext.body else (),
                path.name,
                env, funcs, func_arities, {}, set(), arrays, typedefs, structs, enums, enum_names, consts,
                set(), set(), set(), assumed_long, c_ast, c_types,
            )


def check_source_files(
    files: list[Path],
    *,
    include_dirs: Sequence[Path] = (),
    defines: Mapping[str, str] | None = None,
    long_bytes: int | None = None,
    host_long_bytes: int | None = None,
) -> None:
    """Run ``check_source_file`` on every implementation file in ``files``."""
    incs = list(dict.fromkeys([*(f.parent for f in files), *(Path(d) for d in include_dirs)]))
    host_long = host_sizeof_long() if host_long_bytes is None else host_long_bytes
    assumed_long = host_long if long_bytes is None else long_bytes
    for f in files:
        if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx"):
            check_source_file(f, incs, defines=defines, long_bytes=assumed_long, host_long_bytes=host_long)


_FILE_LINE_RE = re.compile(r"^[^:\r\n]+:\d+:\s")
_C_LINE_RE = re.compile(r"^c line (\d+)(?::\d+)?:\s*(.*)$")
_NEAR_LINE_RE = re.compile(r"\bnear line (\d+)\b")
_PTR_NAME_RE = re.compile(r"\bthe pointer ([A-Za-z_]\w*)")
_FUNC_PREFIX_RE = re.compile(r":\s*([A-Za-z_]\w*):\s")


def format_refusal(
    message: str,
    files: list[Path],
    *,
    include_dirs: Sequence[Path] = (),
    defines: Mapping[str, str] | None = None,
    long_bytes: int | None = None,
) -> str:
    """Ensure refusals from the shared engine carry an accurate ``file:line:`` prefix."""
    if _FILE_LINE_RE.match(message):
        return message
    entry = files[0]
    if match := _C_LINE_RE.match(message):
        return f"{entry.name}:{match.group(1)}: {match.group(2)}"
    near_line = int(m.group(1)) if (m := _NEAR_LINE_RE.search(message)) else None
    target_names: list[str] = []
    if match := _PTR_NAME_RE.search(message):
        target_names.append(match.group(1))
    if match := _FUNC_PREFIX_RE.search(message):
        target_names.append(match.group(1))
    if target_names:
        incs = list(dict.fromkeys([*(f.parent for f in files), *(Path(d) for d in include_dirs)]))
        assumed = resolve_long_bytes("host") if long_bytes is None else long_bytes
        parsed = [(f, *_parse_for_checks(f, incs, defines, long_bytes=assumed)) for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
        for f, ast, c_ast, _, c_rust_walk in parsed:   # the function itself, before a file that only declares it
            for node in c_rust_walk(ast) if ast is not None else ():
                if isinstance(node, c_ast.FuncDef) and node.decl.name in target_names and node.coord:
                    return f"{f.name}:{near_line if near_line is not None else node.coord.line}: {message}"
        for f, ast, c_ast, _, c_rust_walk in parsed:
            if ast is None:
                continue
            for node in c_rust_walk(ast):
                if isinstance(node, c_ast.Decl) and node.name in target_names and node.coord:
                    line = near_line if near_line is not None else node.coord.line
                    return f"{f.name}:{line}: {message}"
    if near_line is not None:
        return f"{entry.name}:{near_line}: {message}"
    return f"{entry.name}:1: {message}"
