"""Static analysis bridge for `c_rust` wiring `points_to.py`, `intervals.py`, and `ownership_extract.py`.

Classifies each C function's pointer/allocation behavior into ``"typed"`` vs
``"flat"`` memory recommendations using Andersen inclusion constraints solved by
:func:`compiler_pipeline.points_to.solve`, computes conservative integer interval
bounds using :mod:`compiler_pipeline.intervals`, and optionally invokes
:func:`compiler_pipeline.native.ownership_extract.extract` on eligible closed
``void(void)`` allocation functions when ``clang`` and ``trusted=True`` are available.
"""
from __future__ import annotations

import shutil
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from pycparser import c_ast as c
from pycparser import c_parser

import compiler_pipeline.intervals as intervals
import compiler_pipeline.native.semantic_core as core
import compiler_pipeline.points_to as points_to
from compiler_pipeline.native.ownership_extract import extract as ownership_extract
from universal_migrator.io import read_regular

from .program import called, call_args, walk
from .project import _PRELUDE, Preprocessor
from .project import sources as collect_c_sources
from .types import _INT_TYPES, _TYPE, const_int

_C_CMP_TO_CORE = {
    "<": "lt",
    "<=": "le",
    ">": "gt",
    ">=": "ge",
    "==": "eq",
    "!=": "ne",
}
_C_ARITH_TO_CORE = {"+": "add", "-": "sub", "*": "mul"}
_ALLOC_FUNCS = frozenset({"malloc", "calloc", "realloc", "strdup"})
_SAFE_LIB_FUNCS = frozenset({
    "malloc", "calloc", "realloc", "free", "strdup",
    "memcpy", "memmove", "memset", "memcmp", "memchr",
    "strlen", "strnlen", "strcmp", "strncmp", "strcpy", "strncpy", "strcat", "strncat",
    "printf", "puts", "putchar", "snprintf", "sprintf", "abs", "llabs",
})


def _parse_c_files(
    files: list[Path],
    *,
    frontend: str = "auto",
) -> tuple[str, list[tuple[Path, c.FileAST]]]:
    if frontend == "auto":
        active = "clang" if shutil.which("clang") else "pycparser"
    elif frontend in ("clang", "pycparser"):
        active = frontend
    else:
        raise ValueError(f"unsupported frontend {frontend!r}; expected auto, clang, or pycparser")

    roots = sorted({p.parent for p in files})
    remaining = 16 * 1024 * 1024

    def read_fn(path: Path) -> str:
        nonlocal remaining
        data = read_regular(path, min(remaining, 2 * 1024 * 1024))
        remaining -= len(data)
        return data.decode("utf-8-sig")

    units: list[tuple[Path, c.FileAST]] = []
    for path in files:
        if active == "clang":
            from .clang_frontend import parse_c_with_clang

            unit = parse_c_with_clang(path, include_dirs=roots)
        else:
            pre = Preprocessor(include_dirs=roots, read_include=read_fn)
            pre.keep_lines = pre.line_markers = True
            src = pre.process(read_fn(path), path)
            try:
                unit = c_parser.CParser().parse(_PRELUDE + src, filename=path.name)
            except c_parser.ParseError as exc:
                raise ValueError(f"{path.name}: {exc}") from exc
        units.append((path, unit))
    return active, units


def _decl_info(node: c.Node, typedefs: dict[str, tuple[str, int]]) -> tuple[str, int, bool]:
    """Return ``(base_kind, ptr_depth, is_union)`` for a pycparser type node."""
    ptr_depth = 0
    cur = node
    while isinstance(cur, (c.PtrDecl, c.ArrayDecl)):
        if isinstance(cur, c.PtrDecl):
            ptr_depth += 1
        else:
            # An array decays to a pointer when referenced, track as depth 1 at outermost
            ptr_depth += 1
        cur = cur.type
    if isinstance(cur, c.TypeDecl):
        inner = cur.type
        if isinstance(inner, c.Union):
            return f"union:{inner.name or '<anon>'}", ptr_depth, True
        if isinstance(inner, c.Struct):
            return f"struct:{inner.name or '<anon>'}", ptr_depth, False
        if isinstance(inner, c.Enum):
            return "i32", ptr_depth, False
        if isinstance(inner, c.IdentifierType):
            raw = " ".join(inner.names)
            if raw in _TYPE:
                return _TYPE[raw], ptr_depth, False
            if raw in typedefs:
                t_base, t_ptr = typedefs[raw]
                return t_base, ptr_depth + t_ptr, t_base.startswith("union:")
            if raw in ("FILE", "va_list"):
                return raw, ptr_depth, False
            return raw, ptr_depth, False
    if isinstance(cur, c.FuncDecl):
        return "fn", ptr_depth, False
    return "unknown", ptr_depth, False


def _is_pointer_node(node: c.Node) -> bool:
    return isinstance(node, (c.PtrDecl, c.ArrayDecl))


def _is_int_type(base: str, ptr_depth: int) -> bool:
    return ptr_depth == 0 and base in _INT_TYPES


def _ptr_expr_var(node: c.Node | None) -> str | None:
    """Return pointer variable name if ``node`` is a direct pointer or offset expression."""
    while isinstance(node, c.Cast):
        node = node.expr
    if isinstance(node, c.ID):
        return node.name
    if isinstance(node, c.BinaryOp) and node.op in ("+", "-"):
        return _ptr_expr_var(node.left)
    if isinstance(node, c.UnaryOp) and node.op in ("p++", "p--", "++", "--"):
        return _ptr_expr_var(node.expr)
    return None


def _analyze_function_points_to(
    defn: c.FuncDef,
    typedefs: dict[str, tuple[str, int]],
    globals_info: dict[str, tuple[str, int]],
    defined_funcs: set[str],
    union_names: set[str],
) -> tuple[str, list[str], dict[str, object]]:
    """Build Andersen inclusion constraints, run ``points_to.solve``, and classify typed vs flat."""
    reasons: list[str] = []
    constraints: list[tuple[str, str, str]] = []
    escapes: list[str] = []
    var_types: dict[str, tuple[str, int]] = dict(globals_info)
    pointer_vars: set[str] = {k for k, (_, d) in globals_info.items() if d > 0}
    written_ptrs: set[str] = set()
    local_sites: set[str] = set()

    def add_reason(msg: str) -> None:
        if msg not in reasons:
            reasons.append(msg)

    # Check parameters
    fdecl = defn.decl.type
    params = fdecl.args.params if isinstance(fdecl, c.FuncDecl) and fdecl.args else []
    for p in params:
        if isinstance(p, c.EllipsisParam):
            add_reason("variadic_arguments")
            continue
        if not isinstance(p, c.Decl):
            continue
        base, depth, is_union = _decl_info(p.type, typedefs)
        if is_union or base in union_names:
            add_reason(f"union_type:{p.name or base}")
        if base in ("FILE", "va_list"):
            add_reason(f"unsupported_handle:{base}")
        if depth >= 2:
            add_reason(f"multi_level_pointer:{p.name or 'param'}")
        if base == "()" and depth >= 1:
            add_reason(f"void_pointer:{p.name or 'param'}")
        if p.name:
            var_types[p.name] = (base, depth)
            if depth >= 1:
                pointer_vars.add(p.name)
                site = f"param:{p.name}"
                constraints.append(("addr", p.name, site))
                if depth >= 2:
                    constraints.append(("addr", p.name, points_to.UNKNOWN))

    # Check return type
    if isinstance(fdecl, c.FuncDecl):
        rbase, rdepth, ris_union = _decl_info(fdecl.type, typedefs)
        if ris_union or rbase in union_names:
            add_reason("union_return_type")
        if rdepth >= 2:
            add_reason("multi_level_pointer_return")
        if rbase == "()" and rdepth >= 1:
            add_reason("void_pointer_return")

    # Seed globals used as pointers
    for gname, (_, gdepth) in globals_info.items():
        if gdepth >= 1:
            constraints.append(("addr", gname, f"global:{gname}"))

    line_counter = 0

    def emit_rhs_to(lhs_name: str, rhs: c.Node) -> None:
        nonlocal line_counter
        line_counter += 1
        coord_line = getattr(rhs.coord, "line", line_counter)
        inner = rhs
        # Detect pointer casts
        while isinstance(inner, c.Cast):
            cast_base, cast_depth, cast_union = _decl_info(inner.to_type.type, typedefs)
            if cast_union or cast_base in union_names:
                add_reason(f"union_cast@L{coord_line}")
            src_var = _ptr_expr_var(inner.expr)
            if cast_depth >= 1:
                if src_var and src_var in var_types:
                    s_base, s_depth = var_types[src_var]
                    if s_depth == 0:
                        add_reason(f"int_to_pointer_cast@L{coord_line}")
                        constraints.append(("addr", lhs_name, points_to.UNKNOWN))
                    elif s_base != cast_base or s_depth != cast_depth:
                        # Allow standard `(T *)malloc(...)` handled below; otherwise flag cast
                        if called(inner.expr) not in _ALLOC_FUNCS:
                            add_reason(f"incompatible_pointer_cast:{s_base}->{cast_base}@L{coord_line}")
                            constraints.append(("addr", lhs_name, points_to.UNKNOWN))
                elif called(inner.expr) not in _ALLOC_FUNCS and not (
                    isinstance(inner.expr, c.Constant) and inner.expr.value == "0"
                ):
                    add_reason(f"opaque_pointer_cast@L{coord_line}")
                    constraints.append(("addr", lhs_name, points_to.UNKNOWN))
            inner = inner.expr

        if isinstance(inner, c.UnaryOp) and inner.op == "&":
            target = inner.expr
            if isinstance(target, c.ID):
                site = f"local:{target.name}"
                local_sites.add(site)
                constraints.append(("addr", lhs_name, site))
                return
            if isinstance(target, (c.ArrayRef, c.StructRef)):
                root = _ptr_expr_var(target.name)
                if root and root in pointer_vars:
                    constraints.append(("copy", lhs_name, root))
                    return
                if root:
                    site = f"local:{root}"
                    local_sites.add(site)
                    constraints.append(("addr", lhs_name, site))
                    return
        if isinstance(inner, c.UnaryOp) and inner.op == "*":
            src = _ptr_expr_var(inner.expr)
            if src and src in pointer_vars:
                constraints.append(("load", lhs_name, src))
                return
        if isinstance(inner, c.ArrayRef):
            src = _ptr_expr_var(inner.name)
            if src and src in pointer_vars:
                constraints.append(("load", lhs_name, src))
                return
        if isinstance(inner, c.FuncCall):
            cname = called(inner)
            if cname in _ALLOC_FUNCS:
                site = f"heap:{cname}@L{coord_line}_{line_counter}"
                constraints.append(("addr", lhs_name, site))
                return
            constraints.append(("addr", lhs_name, points_to.UNKNOWN))
            return
        src_ptr = _ptr_expr_var(inner)
        if src_ptr and src_ptr in pointer_vars:
            constraints.append(("copy", lhs_name, src_ptr))

    for node in walk(defn.body):
        if isinstance(node, c.Union):
            add_reason(f"union_type:{node.name or '<anon>'}")
        elif isinstance(node, c.Decl) and node.name:
            base, depth, is_union = _decl_info(node.type, typedefs)
            if is_union or base in union_names:
                add_reason(f"union_type:{node.name}")
            if base in ("FILE", "va_list"):
                add_reason(f"unsupported_handle:{base}")
            if depth >= 2:
                add_reason(f"multi_level_pointer:{node.name}")
            if base == "()" and depth >= 1:
                add_reason(f"void_pointer:{node.name}")
            var_types[node.name] = (base, depth)
            if depth >= 1:
                pointer_vars.add(node.name)
                if isinstance(node.type, c.ArrayDecl):
                    site = f"local:{node.name}"
                    local_sites.add(site)
                    constraints.append(("addr", node.name, site))
                if node.init is not None:
                    emit_rhs_to(node.name, node.init)
        elif isinstance(node, c.Cast):
            cast_base, cast_depth, cast_union = _decl_info(node.to_type.type, typedefs)
            coord_line = getattr(node.coord, "line", 0)
            if cast_union or cast_base in union_names:
                add_reason(f"union_cast@L{coord_line}")
            src_var = _ptr_expr_var(node.expr)
            if cast_depth >= 1 and src_var and src_var in var_types:
                s_base, s_depth = var_types[src_var]
                if s_depth == 0:
                    add_reason(f"int_to_pointer_cast@L{coord_line}")
                elif (s_base != cast_base or s_depth != cast_depth) and called(node.expr) not in _ALLOC_FUNCS:
                    add_reason(f"incompatible_pointer_cast:{s_base}->{cast_base}@L{coord_line}")
            elif cast_depth == 0 and src_var and src_var in pointer_vars and cast_base in _INT_TYPES:
                add_reason(f"pointer_to_int_cast@L{coord_line}")
                escapes.append(src_var)
        elif isinstance(node, c.Assignment):
            lhs, rhs = node.lvalue, node.rvalue
            if isinstance(lhs, c.ID):
                if lhs.name in pointer_vars:
                    emit_rhs_to(lhs.name, rhs)
                if lhs.name in globals_info and lhs.name in pointer_vars:
                    escapes.append(lhs.name)
            elif isinstance(lhs, c.UnaryOp) and lhs.op == "*":
                ptr = _ptr_expr_var(lhs.expr)
                if ptr and ptr in pointer_vars:
                    written_ptrs.add(ptr)
                    rptr = _ptr_expr_var(rhs)
                    if rptr and rptr in pointer_vars:
                        constraints.append(("store", ptr, rptr))
            elif isinstance(lhs, c.ArrayRef):
                ptr = _ptr_expr_var(lhs.name)
                if ptr and ptr in pointer_vars:
                    written_ptrs.add(ptr)
                    rptr = _ptr_expr_var(rhs)
                    if rptr and rptr in pointer_vars:
                        constraints.append(("store", ptr, rptr))
        elif isinstance(node, c.Return) and node.expr is not None:
            rptr = _ptr_expr_var(node.expr)
            if rptr and rptr in pointer_vars:
                escapes.append(rptr)
            elif isinstance(node.expr, c.UnaryOp) and node.expr.op == "&" and isinstance(node.expr.expr, c.ID):
                tmp = f"__ret_{node.expr.expr.name}"
                site = f"local:{node.expr.expr.name}"
                local_sites.add(site)
                constraints.append(("addr", tmp, site))
                escapes.append(tmp)
        elif isinstance(node, c.FuncCall):
            cname = called(node)
            args = call_args(node)
            if cname is None:
                add_reason("indirect_function_call")
            elif cname not in defined_funcs and cname not in _SAFE_LIB_FUNCS:
                for a in args:
                    aptr = _ptr_expr_var(a)
                    if aptr and aptr in pointer_vars:
                        escapes.append(aptr)
                        constraints.append(("clobber", aptr, aptr))

    pt_report = points_to.solve(constraints, escapes=escapes)
    pts_map: dict[str, list[str]] = pt_report.get("points_to", {}) if pt_report.get("status") == "FIXPOINT" else {}
    escaping_sites: list[str] = pt_report.get("escaping_sites", []) if pt_report.get("status") == "FIXPOINT" else []

    # 1. Any pointer variable pointing to multiple distinct sites (aliasing across buffers)
    for var, sites in sorted(pts_map.items()):
        if len(sites) > 1:
            add_reason(f"pointer_aliasing:{var}->({','.join(sites)})")
        elif points_to.UNKNOWN in sites:
            add_reason(f"unknown_points_to:{var}")

    # 2. Local stack site escaping the function
    for site in escaping_sites:
        if site in local_sites or site.startswith("local:"):
            add_reason(f"pointer_escape:{site}")

    # 3. Two distinct pointer variables aliasing the same site while at least one writes through it
    site_to_vars: dict[str, list[str]] = defaultdict(list)
    for var, sites in sorted(pts_map.items()):
        for site in sites:
            if site != points_to.UNKNOWN:
                site_to_vars[site].append(var)
    for site, holders in sorted(site_to_vars.items()):
        if len(holders) > 1 and any(h in written_ptrs for h in holders):
            add_reason(f"mutable_site_aliasing:{site}<-({','.join(holders)})")

    recommendation = "flat" if reasons else "typed"
    pt_summary = {
        "status": pt_report.get("status", "UNKNOWN"),
        "iterations": pt_report.get("iterations", 0),
        "points_to": pts_map,
        "escaping_sites": escaping_sites,
        "constraint_count": len(constraints),
    }
    return recommendation, sorted(reasons), pt_summary


def _eval_c_const(node: c.Node | None) -> int | None:
    if node is None:
        return None
    try:
        return const_int(node)
    except ValueError:
        return None


def _extract_c_guards(cond: c.Node | None, truth: bool) -> list[tuple[str, str, int, bool]]:
    """Extract simple ``var <op> const`` guards from a C condition expression."""
    if cond is None:
        return []
    if isinstance(cond, c.UnaryOp) and cond.op == "!":
        return _extract_c_guards(cond.expr, not truth)
    if isinstance(cond, c.BinaryOp):
        if cond.op == "&&" and truth:
            return _extract_c_guards(cond.left, True) + _extract_c_guards(cond.right, True)
        if cond.op == "||" and not truth:
            return _extract_c_guards(cond.left, False) + _extract_c_guards(cond.right, False)
        if cond.op in _C_CMP_TO_CORE:
            op = _C_CMP_TO_CORE[cond.op]
            lval = _eval_c_const(cond.left)
            rval = _eval_c_const(cond.right)
            if isinstance(cond.left, c.ID) and rval is not None:
                return [(cond.left.name, op, rval, truth)]
            if isinstance(cond.right, c.ID) and lval is not None:
                return [(cond.right.name, intervals._SWAP_OP[op], lval, truth)]
    return []


def _collect_c_mutated_vars(node: c.Node | None) -> set[str]:
    mutated: set[str] = set()
    if node is None:
        return mutated
    for n in walk(node):
        if isinstance(n, c.Assignment) and isinstance(n.lvalue, c.ID):
            mutated.add(n.lvalue.name)
        elif isinstance(n, c.UnaryOp) and n.op in ("++", "--", "p++", "p--") and isinstance(n.expr, c.ID):
            mutated.add(n.expr.name)
        elif isinstance(n, c.UnaryOp) and n.op == "&" and isinstance(n.expr, c.ID):
            mutated.add(n.expr.name)
    return mutated


def _analyze_function_intervals(
    defn: c.FuncDef,
    typedefs: dict[str, tuple[str, int]],
) -> dict[str, object]:
    """Compute conservative integer intervals using ``intervals.py`` helpers."""
    var_ty: dict[str, str] = {}
    env: dict[str, tuple[int, int]] = {}
    arith_ops: list[dict[str, object]] = []

    # A variable whose address is taken can change through a pointer at any time, so it never gets a narrower range.
    exposed = {n.expr.name for n in walk(defn.body) if isinstance(n, c.UnaryOp) and n.op == "&" and isinstance(n.expr, c.ID)}

    fdecl = defn.decl.type
    params = fdecl.args.params if isinstance(fdecl, c.FuncDecl) and fdecl.args else []
    for p in params:
        if isinstance(p, c.Decl) and p.name:
            base, depth, _ = _decl_info(p.type, typedefs)
            if _is_int_type(base, depth):
                var_ty[p.name] = base
                env[p.name] = intervals.type_bounds(base)

    def common_int_ty(lt: str | None, rt: str | None) -> str | None:
        if lt is None or rt is None:
            return None
        order = ("i32", "u32", "i64", "u64")
        pl = "i32" if lt in ("i8", "u8", "i16", "u16") else lt
        pr = "i32" if rt in ("i8", "u8", "i16", "u16") else rt
        if pl not in order or pr not in order:
            return None
        return max(pl, pr, key=order.index)

    def eval_expr(node: c.Node | None, cur_env: dict[str, tuple[int, int]]) -> tuple[tuple[int, int] | None, str | None]:
        if node is None:
            return None, None
        if isinstance(node, c.Constant):
            val = _eval_c_const(node)
            if val is not None:
                raw = node.value.lower()
                if "ll" in raw:
                    ty = "u64" if "u" in raw else "i64"
                elif "u" in raw:
                    ty = "u32"
                else:
                    ty = "i32" if -2**31 <= val < 2**31 else "i64"
                return (val, val), ty
            return None, None
        if isinstance(node, c.ID):
            ty = var_ty.get(node.name)
            if ty is not None and node.name in exposed:
                return intervals.type_bounds(ty), ty
            return cur_env.get(node.name), ty
        if isinstance(node, c.UnaryOp):
            if node.op == "-":
                iv, ty = eval_expr(node.expr, cur_env)
                if iv is not None and ty in _INT_TYPES:
                    tlo, thi = intervals.type_bounds(ty)
                    lo, hi = -iv[1], -iv[0]
                    return ((lo, hi) if tlo <= lo <= hi <= thi else (tlo, thi)), ty
            elif node.op == "+":
                return eval_expr(node.expr, cur_env)
            elif node.op in ("++", "--", "p++", "p--") and isinstance(node.expr, c.ID):
                name = node.expr.name
                ty = var_ty.get(name)
                if ty:
                    cur_env[name] = intervals.type_bounds(ty)
                    return cur_env[name], ty
            return None, None
        if isinstance(node, c.Cast):
            iv, _ = eval_expr(node.expr, cur_env)
            base, depth, _ = _decl_info(node.to_type.type, typedefs)
            if _is_int_type(base, depth):
                tlo, thi = intervals.type_bounds(base)
                if iv is not None and tlo <= iv[0] <= iv[1] <= thi:
                    return iv, base
                return (tlo, thi), base
            return None, None
        if isinstance(node, c.BinaryOp):
            liv, lty = eval_expr(node.left, cur_env)
            riv, rty = eval_expr(node.right, cur_env)
            if node.op in _C_ARITH_TO_CORE:
                res_ty = common_int_ty(lty, rty)
                if res_ty is not None and liv is not None and riv is not None:
                    r_lo, r_hi = core._range(_C_ARITH_TO_CORE[node.op], liv, riv)
                    t_lo, t_hi = intervals.type_bounds(res_ty)
                    safe = t_lo <= r_lo <= r_hi <= t_hi
                    arith_ops.append(
                        {
                            "line": getattr(node.coord, "line", 0),
                            "op": node.op,
                            "type": res_ty,
                            "range": [r_lo, r_hi],
                            "type_bounds": [t_lo, t_hi],
                            "overflow_free": safe,
                        }
                    )
                    return ((r_lo, r_hi) if safe else (t_lo, t_hi)), res_ty
            return None, None
        if isinstance(node, c.Assignment):
            if isinstance(node.lvalue, c.ID) and node.lvalue.name in var_ty:
                name = node.lvalue.name
                ty = var_ty[name]
                if node.op == "=":
                    riv, _ = eval_expr(node.rvalue, cur_env)
                    tlo, thi = intervals.type_bounds(ty)
                    new_iv = riv if (riv is not None and tlo <= riv[0] <= riv[1] <= thi) else (tlo, thi)
                    cur_env[name] = new_iv
                    return new_iv, ty
                base_op = node.op[:-1]
                if base_op in _C_ARITH_TO_CORE:
                    liv = cur_env.get(name)
                    riv, _ = eval_expr(node.rvalue, cur_env)
                    if liv is not None and riv is not None:
                        r_lo, r_hi = core._range(_C_ARITH_TO_CORE[base_op], liv, riv)
                        t_lo, t_hi = intervals.type_bounds(ty)
                        safe = t_lo <= r_lo <= r_hi <= t_hi
                        arith_ops.append(
                            {
                                "line": getattr(node.coord, "line", 0),
                                "op": node.op,
                                "type": ty,
                                "range": [r_lo, r_hi],
                                "type_bounds": [t_lo, t_hi],
                                "overflow_free": safe,
                            }
                        )
                        cur_env[name] = (r_lo, r_hi) if safe else (t_lo, t_hi)
                        return cur_env[name], ty
                cur_env[name] = intervals.type_bounds(ty)
                return cur_env[name], ty
            eval_expr(node.rvalue, cur_env)
            return None, None
        for _, child in node.children():
            eval_expr(child, cur_env)
        return None, None

    def apply_guards(base_env: dict[str, tuple[int, int]], guards: list[tuple[str, str, int, bool]]) -> dict[str, tuple[int, int]]:
        refined = dict(base_env)
        for vname, op, val, truth in guards:
            if vname in refined:
                nxt = intervals._refined(refined[vname], op, val, truth)
                if nxt is not None:
                    refined[vname] = nxt
        return refined

    def join_envs(a: dict[str, tuple[int, int]], b: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        out: dict[str, tuple[int, int]] = {}
        for k in a.keys() & b.keys():
            out[k] = intervals.join([a[k], b[k]])
        return out

    def eval_stmt(stmt: c.Node | None, cur_env: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        if stmt is None:
            return cur_env
        if isinstance(stmt, c.Compound):
            for item in stmt.block_items or ():
                cur_env = eval_stmt(item, cur_env)
            return cur_env
        if isinstance(stmt, c.Decl):
            if stmt.name:
                base, depth, _ = _decl_info(stmt.type, typedefs)
                if _is_int_type(base, depth):
                    var_ty[stmt.name] = base
                    tlo, thi = intervals.type_bounds(base)
                    if stmt.init is not None:
                        iv, _ = eval_expr(stmt.init, cur_env)
                        cur_env[stmt.name] = iv if (iv is not None and tlo <= iv[0] <= iv[1] <= thi) else (tlo, thi)
                    else:
                        cur_env[stmt.name] = (tlo, thi)
            return cur_env
        if isinstance(stmt, c.If):
            eval_expr(stmt.cond, cur_env)
            t_env = apply_guards(cur_env, _extract_c_guards(stmt.cond, True))
            f_env = apply_guards(cur_env, _extract_c_guards(stmt.cond, False))
            t_out = eval_stmt(stmt.iftrue, t_env)
            f_out = eval_stmt(stmt.iffalse, f_env) if stmt.iffalse is not None else f_env
            return join_envs(t_out, f_out)
        if isinstance(stmt, c.For):
            loop_env = dict(cur_env)
            loop_var: str | None = None
            loop_lo: int | None = None
            loop_hi: int | None = None
            if isinstance(stmt.init, c.DeclList) and len(stmt.init.decls) == 1:
                d = stmt.init.decls[0]
                if isinstance(d, c.Decl) and d.name:
                    base, depth, _ = _decl_info(d.type, typedefs)
                    if _is_int_type(base, depth):
                        var_ty[d.name] = base
                        loop_var = d.name
                        loop_lo = _eval_c_const(d.init)
            elif isinstance(stmt.init, c.Assignment) and stmt.init.op == "=" and isinstance(stmt.init.lvalue, c.ID):
                loop_var = stmt.init.lvalue.name
                loop_lo = _eval_c_const(stmt.init.rvalue)

            # Check canonical bounded ascending loop: `i < C` or `i <= C` with `i++` / `++i` / `i += 1`
            step_ok = False
            if loop_var and stmt.next is not None:
                if isinstance(stmt.next, c.UnaryOp) and stmt.next.op in ("++", "p++") and isinstance(stmt.next.expr, c.ID) and stmt.next.expr.name == loop_var:
                    step_ok = True
                elif isinstance(stmt.next, c.Assignment) and stmt.next.op == "+=" and isinstance(stmt.next.lvalue, c.ID) and stmt.next.lvalue.name == loop_var and _eval_c_const(stmt.next.rvalue) == 1:
                    step_ok = True
            if loop_var and loop_lo is not None and step_ok and isinstance(stmt.cond, c.BinaryOp):
                if isinstance(stmt.cond.left, c.ID) and stmt.cond.left.name == loop_var:
                    bound_val = _eval_c_const(stmt.cond.right)
                    if bound_val is not None:
                        if stmt.cond.op == "<":
                            loop_hi = bound_val - 1
                        elif stmt.cond.op == "<=":
                            loop_hi = bound_val

            mutated = _collect_c_mutated_vars(stmt.stmt) | _collect_c_mutated_vars(stmt.cond)
            stepped = _collect_c_mutated_vars(stmt.next)
            mutated |= stepped - {loop_var} if step_ok else stepped
            if stmt.init is not None:
                mutated |= _collect_c_mutated_vars(stmt.init) - {loop_var}
            for v in mutated:
                if v in var_ty:
                    loop_env[v] = intervals.type_bounds(var_ty[v])
            if loop_var and loop_var in var_ty:
                if loop_lo is not None and loop_hi is not None and loop_lo <= loop_hi and loop_var not in mutated:
                    loop_env[loop_var] = (loop_lo, loop_hi)
                else:
                    loop_env[loop_var] = intervals.type_bounds(var_ty[loop_var])
            eval_stmt(stmt.stmt, loop_env)
            post_env = dict(cur_env)
            for v in mutated | ({loop_var} if loop_var else set()):
                if v in post_env and v in var_ty:
                    post_env[v] = intervals.type_bounds(var_ty[v])
            return post_env
        if isinstance(stmt, (c.While, c.DoWhile)):
            mutated = _collect_c_mutated_vars(stmt.stmt) | _collect_c_mutated_vars(stmt.cond)
            loop_env = dict(cur_env)
            for v in mutated:
                if v in var_ty:
                    loop_env[v] = intervals.type_bounds(var_ty[v])
            eval_expr(stmt.cond, loop_env)
            # The body of do-while runs once before the condition is tested.
            guards = [] if isinstance(stmt, c.DoWhile) else _extract_c_guards(stmt.cond, True)
            body_env = apply_guards(loop_env, guards)
            eval_stmt(stmt.stmt, body_env)
            return loop_env
        if isinstance(stmt, c.Return):
            eval_expr(stmt.expr, cur_env)
            return cur_env
        eval_expr(stmt, cur_env)
        return cur_env

    final_env = eval_stmt(defn.body, env)
    overflow_free = sum(1 for item in arith_ops if item["overflow_free"])
    return {
        "variable_bounds": {
            k: list(intervals.type_bounds(var_ty[k]) if k in exposed and k in var_ty else v)
            for k, v in sorted(final_env.items())
        },
        "arithmetic_ops": arith_ops,
        "overflow_free_count": overflow_free,
        "checked_required_count": len(arith_ops) - overflow_free,
    }


def _try_ownership_extract(path: Path, defn: c.FuncDef, *, trusted: bool) -> dict[str, object]:
    """Invoke ``ownership_extract.extract`` on eligible closed ``void(void)`` C functions."""
    fdecl = defn.decl.type
    if not isinstance(fdecl, c.FuncDecl):
        return {"status": "skipped", "reason": "not_function_decl"}
    ret_base, ret_depth, _ = _decl_info(fdecl.type, {})
    params = fdecl.args.params if fdecl.args else []
    is_void_void = (
        ret_base == "()"
        and ret_depth == 0
        and (
            not params
            or (len(params) == 1 and isinstance(params[0], c.Typename) and _decl_info(params[0].type, {})[:2] == ("()", 0))
        )
    )
    if not is_void_void:
        return {"status": "skipped", "reason": "requires_void_void_signature"}
    uses_alloc = any(called(n) in ("malloc", "free") for n in walk(defn.body))
    if not uses_alloc:
        return {"status": "skipped", "reason": "no_malloc_free_events"}
    if not trusted:
        return {"status": "skipped", "reason": "requires_trusted_flag"}
    if not shutil.which("clang"):
        return {"status": "skipped", "reason": "clang_unavailable"}
    try:
        rep = ownership_extract(path, defn.decl.name, trusted=True)
    except core.SemanticError as exc:
        return {"status": "skipped", "reason": f"{exc.code}:{exc.detail}"}
    return {
        "status": rep.get("status", "ANALYZED"),
        "compiler_checked": bool(rep.get("compiler_checked", False)),
        "emission_authorized": bool(rep.get("emission_authorized", False)),
        "source_digest": rep.get("source_digest", ""),
        "violations": rep.get("violations", []),
    }


def analyze_c_sources(
    sources: Sequence[str | Path],
    *,
    frontend: str = "auto",
    trusted: bool = False,
    units: list[tuple[Path, c.FileAST]] | None = None,
) -> dict[str, object]:
    """Analyze C sources with ``points_to.solve``, ``intervals``, and ``ownership_extract``.

    Returns a deterministic JSON-serializable summary classifying each function into
    ``memory_recommendation: "typed" | "flat"`` with explicit reasons and reporting
    conservative integer interval bounds and overflow-free arithmetic operations.
    ``units`` are the files as the caller already parsed them, with its own macros and flags.
    """
    if isinstance(sources, (str, Path)):
        raw_sources: Sequence[str | Path] = [sources]
    else:
        raw_sources = sources
    files = collect_c_sources(raw_sources)
    active_frontend, units = _parse_c_files(files, frontend=frontend) if units is None else (frontend, units)

    typedefs: dict[str, tuple[str, int]] = {}
    globals_info: dict[str, tuple[str, int]] = {}
    union_names: set[str] = set()
    func_defs: list[tuple[Path, c.FuncDef]] = []

    def _contains_union(node: c.Node) -> bool:
        return any(isinstance(sub, c.Union) for sub in walk(node))

    for path, unit in units:
        for entry in unit.ext:
            if isinstance(entry, c.Typedef):
                if getattr(entry.coord, "line", 0) == 1:
                    continue
                base, depth, is_union = _decl_info(entry.type, typedefs)
                typedefs[entry.name] = (base, depth)
                if is_union or base in union_names or _contains_union(entry.type):
                    union_names.add(entry.name)
                    if base.startswith(("struct:", "union:")):
                        union_names.add(base)
            elif isinstance(entry, c.FuncDef):
                func_defs.append((path, entry))
            elif isinstance(entry, c.Decl):
                if entry.name is None and isinstance(entry.type, c.Union) and entry.type.name:
                    union_names.add(f"union:{entry.type.name}")
                elif entry.name is None and isinstance(entry.type, c.Struct) and entry.type.name and _contains_union(entry.type):
                    union_names.add(f"struct:{entry.type.name}")
                elif entry.name and not isinstance(entry.type, c.FuncDecl):
                    base, depth, is_union = _decl_info(entry.type, typedefs)
                    globals_info[entry.name] = (base, depth)
                    if is_union or base in union_names:
                        union_names.add(base)

    defined_funcs = {defn.decl.name for _, defn in func_defs}
    functions_report: dict[str, dict[str, object]] = {}
    all_flat_reasons: list[str] = []
    total_overflow_free = 0
    total_checked_req = 0

    for path, defn in sorted(func_defs, key=lambda item: (item[1].decl.name, item[0].name)):
        fname = defn.decl.name
        rec, reasons, pt_summary = _analyze_function_points_to(
            defn, typedefs, globals_info, defined_funcs, union_names
        )
        iv_summary = _analyze_function_intervals(defn, typedefs)
        own_summary = _try_ownership_extract(path, defn, trusted=trusted)
        functions_report[fname] = {
            "source_file": path.name,
            "memory_recommendation": rec,
            "reasons": reasons,
            "points_to": pt_summary,
            "intervals": iv_summary,
            "ownership_extract": own_summary,
        }
        if rec == "flat":
            for r in reasons:
                tagged = f"{fname}:{r}"
                if tagged not in all_flat_reasons:
                    all_flat_reasons.append(tagged)
        total_overflow_free += int(iv_summary["overflow_free_count"])
        total_checked_req += int(iv_summary["checked_required_count"])

    flat_count = sum(1 for info in functions_report.values() if info["memory_recommendation"] == "flat")
    typed_count = len(functions_report) - flat_count
    project_recommendation = "flat" if flat_count > 0 else "typed"

    return {
        "schema": "c-rust-static-analysis-v1",
        "frontend": active_frontend,
        "memory_recommendation": project_recommendation,
        "flat_reasons": sorted(all_flat_reasons),
        "functions": functions_report,
        "summary": {
            "total_functions": len(functions_report),
            "typed_functions": typed_count,
            "flat_functions": flat_count,
            "overflow_free_ops": total_overflow_free,
            "checked_required_ops": total_checked_req,
        },
        "authorization": False,
    }


__all__ = ["analyze_c_sources"]
