"""Deterministic Layer-2 AST & interval cleanup for `java-python` output.

Passes (all strictly semantics-preserving and deterministic):
1. Trivial idempotent / literal folding (`_jstr("x")`, `_jstr(_jstr(x))`,
   `_jstr(str_expr + str_expr)`, fixed-width integer literal/nested folds).
2. Range-proved `_i32(...)` / `_i64(...)` de-wrapping backed directly by
   ``compiler_pipeline.mir.build`` and ``compiler_pipeline.intervals.analyze``.
3. Sound counting ``while`` -> ``for i in range(start, stop):`` lowering.
4. Selective sorted imports from ``java_rt`` (removing unused imports).
5. Redundant outer parentheses stripping (token-safe standalone helper and
   minimal precedence-exact unparsing for the full cleanup pipeline).
6. Transitive-dependency tree-shaking of the emitted ``java_rt.py`` runtime.
"""
from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
import io
import tokenize

import compiler_pipeline.intervals as intervals
import compiler_pipeline.mir as mir
import compiler_pipeline.native.flow_engine as fe
import compiler_pipeline.native.semantic_core as core

_I8_LO, _I8_HI = intervals.type_bounds("i8")
_I16_LO, _I16_HI = intervals.type_bounds("i16")
_I32_LO, _I32_HI = intervals.type_bounds("i32")
_I64_LO, _I64_HI = intervals.type_bounds("i64")
_U16_LO, _U16_HI = intervals.type_bounds("u16")
_CARRIER = core.IntegerType(128, True)
_CARRIER_LO, _CARRIER_HI = _CARRIER.lo, _CARRIER.hi
_SPAN = core.Span("java_python", 0, 1)
_PROFILE = core.SemanticProfile("c")
_U128 = core.IntegerType(128, False)
_I8_T = core.IntegerType(8, True)
_I16_T = core.IntegerType(16, True)
_I32_T = core.IntegerType(32, True)
_I64_T = core.IntegerType(64, True)
_U16_T = core.IntegerType(16, False)

_INT_HELPERS = {
    "_i8": (_I8_LO, _I8_HI, _I8_T),
    "_i16": (_I16_LO, _I16_HI, _I16_T),
    "_i32": (_I32_LO, _I32_HI, _I32_T),
    "_i64": (_I64_LO, _I64_HI, _I64_T),
    "_u16": (_U16_LO, _U16_HI, _U16_T),
}
_INT_RETURNING_HELPERS = frozenset({
    "_i8", "_i16", "_i32", "_i64", "_u16", "_f2i", "_f2l",
    "_idiv", "_irem", "_ldiv", "_lrem",
    "_ishl", "_ishr", "_iushr", "_lshl", "_lshr", "_lushr",
    "_jstr_len", "_jstr_char_at", "_jstr_index_of", "_jstr_last_index_of",
    "_jstr_code_point_count", "_jcs_len", "_jcs_char_at",
    "_jstr_cmp", "_jstr_cmp_ic", "len",
})
_STR_RETURNING_HELPERS = frozenset({
    "_chr", "_jstr", "_jstr_substring", "_jstr_trim", "_jstr_strip",
    "_jstr_strip_leading", "_jstr_strip_trailing", "_jstr_replace",
    "_jstr_format", "_jstr_from_bytes", "_jstr_from_chars",
})
_I32_RETURNING_HELPERS = frozenset({
    "_i32", "_f2i", "_idiv", "_irem", "_ishl", "_ishr", "_iushr",
})
_I64_RETURNING_HELPERS = frozenset({
    "_i64", "_f2l", "_ldiv", "_lrem", "_lshl", "_lshr", "_lushr",
})
_I8_RETURNING_HELPERS = frozenset({"_i8"})
_I16_RETURNING_HELPERS = frozenset({"_i16"})
_U16_RETURNING_HELPERS = frozenset({"_u16"})

_FIXED_BOUNDS = {
    "_i8": (_I8_LO, _I8_HI),
    "_i16": (_I16_LO, _I16_HI),
    "_i32": (_I32_LO, _I32_HI),
    "_i64": (_I64_LO, _I64_HI),
    "_u16": (_U16_LO, _U16_HI),
}
_CMP_OPS = {
    ast.Lt: "lt",
    ast.LtE: "le",
    ast.Gt: "gt",
    ast.GtE: "ge",
    ast.Eq: "eq",
    ast.NotEq: "ne",
}
_BIN_OPS = {
    ast.Add: "add",
    ast.Sub: "sub",
    ast.Mult: "mul",
}


@dataclass(frozen=True)
class CleanupStats:
    jstr_folded: int = 0
    int_wraps_folded: int = 0
    int_wraps_proved: int = 0
    loops_lowered: int = 0
    imports_before: int = 0
    imports_after: int = 0


def _int_literal_value(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) is int
    ):
        return -node.operand.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.UAdd)
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) is int
    ):
        return node.operand.value
    return None


def _is_int_call_expr(node: ast.AST, int_vars: set[str] | frozenset[str]) -> bool:
    """Return True only if ``node`` is provably an exact Python ``int`` (not bool/float/str)."""
    if _int_literal_value(node) is not None:
        return True
    if isinstance(node, ast.Name):
        return node.id in int_vars
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in _INT_RETURNING_HELPERS
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Invert)):
        return _is_int_call_expr(node.operand, int_vars)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, (ast.BitAnd, ast.BitOr, ast.BitXor)):
            # In Python, bitwise ops between ints always yield int (and never succeed on float/str).
            return True
        if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod)):
            return _is_int_call_expr(node.left, int_vars) and _is_int_call_expr(node.right, int_vars)
    return False


def _is_definitely_str(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in _STR_RETURNING_HELPERS
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_definitely_str(node.left) and _is_definitely_str(node.right)
    return False


def _helper_bounds(func_name: str) -> tuple[int, int] | None:
    if func_name in _I8_RETURNING_HELPERS:
        return (_I8_LO, _I8_HI)
    if func_name in _I16_RETURNING_HELPERS:
        return (_I16_LO, _I16_HI)
    if func_name in _U16_RETURNING_HELPERS:
        return (_U16_LO, _U16_HI)
    if func_name in _I32_RETURNING_HELPERS:
        return (_I32_LO, _I32_HI)
    if func_name in _I64_RETURNING_HELPERS:
        return (_I64_LO, _I64_HI)
    return None


def _in_bounds(val: int, lo: int, hi: int) -> bool:
    return lo <= val <= hi


# ---- Pass 1: trivial idempotent & literal folds -------------------------------------------

class _LiteralAndIdempotentFolder(ast.NodeTransformer):
    def __init__(self) -> None:
        self.jstr_folded = 0
        self.int_wraps_folded = 0

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if not isinstance(node.func, ast.Name) or node.keywords or len(node.args) != 1:
            return node
        name = node.func.id
        arg = node.args[0]

        if name == "_jstr":
            if _is_definitely_str(arg):
                self.jstr_folded += 1
                return arg
            return node

        if name in _FIXED_BOUNDS:
            lo, hi = _FIXED_BOUNDS[name]
            lit = _int_literal_value(arg)
            if lit is not None and _in_bounds(lit, lo, hi):
                self.int_wraps_folded += 1
                return arg
            if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id in _FIXED_BOUNDS:
                inner_bounds = _FIXED_BOUNDS[arg.func.id]
                if lo <= inner_bounds[0] and inner_bounds[1] <= hi:
                    self.int_wraps_folded += 1
                    return arg
        return node


# ---- Pass 2: MIR + compiler_pipeline.intervals range-proved de-wrapping -------------------

def _collect_globals_and_nonlocals(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            out.update(node.names)
    return out


def _collect_assigned_names(stmts: list[ast.stmt]) -> set[str]:
    names: set[str] = set()
    for stmt in stmts:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                names.add(node.id)
            elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names.add(node.name)
    return names


def _collect_int_annotated_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    out: set[str] = set()
    for arg in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs):
        ann = arg.annotation
        if isinstance(ann, ast.Name) and ann.id == "int":
            out.add(arg.arg)
    return out


def _node_has_walrus(node: ast.AST) -> bool:
    return any(isinstance(n, ast.NamedExpr) for n in ast.walk(node))


class _MirFunctionBuilder:
    """Conservatively lower a Python function AST to ``compiler_pipeline.mir``."""

    def __init__(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.fn = fn
        self.forbidden = _collect_globals_and_nonlocals(fn)
        self.int_params = _collect_int_annotated_params(fn) - self.forbidden
        self.params: dict[str, core.Parameter] = {}
        self.locals: set[str] = set()
        self.int_vars: set[str] = set(self.int_params)
        self.call_counter = 0
        self.probe_counter = 0
        self.probes: list[tuple[str, ast.Call, str]] = []  # (mir_var, call_node, wrap_name)
        self.unsupported = False
        for name in sorted(self.int_params):
            self.params[name] = core.Parameter(name, _CARRIER)

    def _fresh_slot(self) -> str:
        self.call_counter += 1
        return f"_c{self.call_counter}"

    def _fresh_probe(self) -> str:
        self.probe_counter += 1
        return f"__umig_probe_{self.probe_counter}"

    def _opaque_val(self, typ: core.IntegerType = _CARRIER) -> fe.Value:
        slot = self._fresh_slot()
        tname = f"{'i' if typ.signed else 'u'}{typ.width}"
        call = fe.Call(slot=slot, symbol="opaque", signature=f"() -> {tname}", args=(), type=typ)
        return fe.Value(core.Expr("parameter", typ, value=slot), (call,))

    def _ensure_local(self, name: str) -> bool:
        if not name or name.startswith("v4") or name in self.forbidden:
            return False
        if name in self.params or name in self.locals:
            return True
        if len(name) > 64 or not name.replace("_", "a").isalnum():
            return False
        self.locals.add(name)
        return True

    def _emit_let_or_assign(self, name: str, val: fe.Value) -> fe.Statement | None:
        if name in self.params:
            return fe.Statement("assign", _SPAN, name=name, type=_CARRIER, value=val)
        if name in self.locals:
            return fe.Statement("assign", _SPAN, name=name, type=_CARRIER, value=val)
        if not self._ensure_local(name):
            return None
        return fe.Statement("let", _SPAN, name=name, type=_CARRIER, value=val)

    def _to_mir_value(self, node: ast.AST) -> fe.Value | None:
        """Convert ``node`` into a conservative ``fe.Value`` of type ``_CARRIER``."""
        lit = _int_literal_value(node)
        if lit is not None and _CARRIER_LO < lit < _CARRIER_HI:
            return fe.Value(core.Expr("literal", _CARRIER, value=lit))
        if isinstance(node, ast.Name):
            if node.id in self.int_vars and (node.id in self.params or node.id in self.locals):
                return fe.Value(core.Expr("parameter", _CARRIER, value=node.id))
            return self._opaque_val(_CARRIER)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return self._to_mir_value(node.operand)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            rhs = self._to_mir_value(node.operand)
            if rhs is None:
                return None
            zero = core.Expr("literal", _CARRIER, value=0)
            return fe.Value(core.Expr("sub", _CARRIER, (zero, rhs.core)), rhs.calls)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.BitAnd):
                mask = _int_literal_value(node.right)
                if mask is not None and 0 <= mask < (1 << 64):
                    lhs = self._to_mir_value(node.left)
                    if lhs is None:
                        return None
                    lhs_u = core.Expr("cast", _U128, (lhs.core,))
                    mask_u = core.Expr("literal", _U128, value=mask)
                    anded = core.Expr("and", _U128, (lhs_u, mask_u))
                    return fe.Value(core.Expr("cast", _CARRIER, (anded,)), lhs.calls)
                mask = _int_literal_value(node.left)
                if mask is not None and 0 <= mask < (1 << 64):
                    rhs = self._to_mir_value(node.right)
                    if rhs is None:
                        return None
                    rhs_u = core.Expr("cast", _U128, (rhs.core,))
                    mask_u = core.Expr("literal", _U128, value=mask)
                    anded = core.Expr("and", _U128, (rhs_u, mask_u))
                    return fe.Value(core.Expr("cast", _CARRIER, (anded,)), rhs.calls)
                return self._opaque_val(_CARRIER)
            op = _BIN_OPS.get(type(node.op))
            if op is not None:
                if not (_is_int_call_expr(node.left, self.int_vars) and _is_int_call_expr(node.right, self.int_vars)):
                    return self._opaque_val(_CARRIER)
                lv = self._to_mir_value(node.left)
                rv = self._to_mir_value(node.right)
                if lv is None or rv is None:
                    return None
                return fe.Value(core.Expr(op, _CARRIER, (lv.core, rv.core)), lv.calls + rv.calls)
            return self._opaque_val(_CARRIER)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            fname = node.func.id
            if fname in _INT_HELPERS and len(node.args) == 1:
                _, _, narrow_t = _INT_HELPERS[fname]
                arg = self._to_mir_value(node.args[0])
                if arg is None:
                    return None
                cast_inner = core.Expr("cast", narrow_t, (arg.core,))
                return fe.Value(core.Expr("cast", _CARRIER, (cast_inner,)), arg.calls)
            b = _helper_bounds(fname)
            if b is not None:
                _, _, narrow_t = _INT_HELPERS[
                    "_i8" if b == (_I8_LO, _I8_HI)
                    else "_i16" if b == (_I16_LO, _I16_HI)
                    else "_u16" if b == (_U16_LO, _U16_HI)
                    else "_i32" if b == (_I32_LO, _I32_HI)
                    else "_i64"
                ]
                return self._casted_opaque(narrow_t)
        return self._opaque_val(_CARRIER)

    def _casted_opaque(self, typ: core.IntegerType) -> fe.Value:
        slot = self._fresh_slot()
        tname = f"{'i' if typ.signed else 'u'}{typ.width}"
        call = fe.Call(slot=slot, symbol="opaque", signature=f"() -> {tname}", args=(), type=typ)
        inner = core.Expr("parameter", typ, value=slot)
        return fe.Value(core.Expr("cast", _CARRIER, (inner,)), (call,))

    def _to_mir_cond(self, node: ast.AST) -> fe.Value | None:
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            op = _CMP_OPS.get(type(node.ops[0]))
            if op is not None:
                lhs, rhs = node.left, node.comparators[0]
                if (
                    isinstance(lhs, ast.Name)
                    and lhs.id in self.int_vars
                    and lhs.id in (self.params.keys() | self.locals)
                    and _int_literal_value(rhs) is not None
                ):
                    rv = _int_literal_value(rhs)
                    if rv is not None and _CARRIER_LO < rv < _CARRIER_HI:
                        return fe.Value(
                            core.Expr(
                                op,
                                _I32_T,
                                (
                                    core.Expr("parameter", _CARRIER, value=lhs.id),
                                    core.Expr("literal", _CARRIER, value=rv),
                                ),
                            )
                        )
                if (
                    isinstance(rhs, ast.Name)
                    and rhs.id in self.int_vars
                    and rhs.id in (self.params.keys() | self.locals)
                    and _int_literal_value(lhs) is not None
                ):
                    lv = _int_literal_value(lhs)
                    if lv is not None and _CARRIER_LO < lv < _CARRIER_HI:
                        return fe.Value(
                            core.Expr(
                                op,
                                _I32_T,
                                (
                                    core.Expr("literal", _CARRIER, value=lv),
                                    core.Expr("parameter", _CARRIER, value=rhs.id),
                                ),
                            )
                        )
        return None

    def _probe_expr(self, expr: ast.AST, out: list[fe.Statement]) -> None:
        """Emit MIR probe lets for every candidate ``_i32(...)`` / ``_i64(...)`` in ``expr``."""
        if _node_has_walrus(expr):
            return
        if isinstance(expr, ast.BoolOp) or isinstance(expr, ast.IfExp) or isinstance(expr, ast.Lambda):
            return
        if isinstance(expr, ast.ListComp) or isinstance(expr, ast.SetComp) or isinstance(expr, ast.DictComp) or isinstance(expr, ast.GeneratorExp):
            return
        for child in ast.iter_child_nodes(expr):
            self._probe_expr(child, out)
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id in ("_i32", "_i64")
            and len(expr.args) == 1
            and not expr.keywords
        ):
            arg = expr.args[0]
            if not _is_int_call_expr(arg, self.int_vars):
                return
            val = self._to_mir_value(arg)
            if val is None:
                return
            probe_name = self._fresh_probe()
            self.locals.add(probe_name)
            out.append(fe.Statement("let", _SPAN, name=probe_name, type=_CARRIER, value=val))
            self.probes.append((probe_name, expr, expr.func.id))

    def _invalidate_names(self, names: set[str], out: list[fe.Statement]) -> None:
        for name in sorted(names):
            if name in self.forbidden:
                continue
            self.int_vars.discard(name)
            st = self._emit_let_or_assign(name, self._opaque_val(_CARRIER))
            if st is not None:
                out.append(st)

    def _opaque_stmt(self, stmt: ast.stmt, out: list[fe.Statement], *, in_loop: bool) -> None:
        """Model a statement whose inside is not analysed: it may assign its names and leave the loop."""
        self._invalidate_names(_collect_assigned_names([stmt]), out)
        if in_loop:
            for kind, node_type in (("break", ast.Break), ("continue", ast.Continue)):
                if _has_direct_jump([stmt], node_type):
                    jump = (fe.Statement(kind, _SPAN),)
                    out.append(fe.Statement("if", _SPAN, value=self._opaque_val(_I32_T), body=jump, otherwise=()))

    def _lower_if(self, cond: ast.AST, body: list[ast.stmt], orelse: list[ast.stmt], *, in_loop: bool) -> list[fe.Statement]:
        # Desugar `if a and b: body` (when no orelse) into nested ifs so intervals.py
        # applies both branch guards!
        if (
            not orelse
            and isinstance(cond, ast.BoolOp)
            and isinstance(cond.op, ast.And)
            and len(cond.values) >= 2
            and not _node_has_walrus(cond)
        ):
            inner = body
            for part in reversed(cond.values):
                inner = [ast.If(test=part, body=inner, orelse=[])]
            return self._lower_stmts(inner, in_loop=in_loop)

        # Check if an opaque branch needs an _I32_T condition
        mir_cond = self._to_mir_cond(cond)
        if mir_cond is None:
            # Cannot refine branch guard: emit opaque branch so both arms join safely.
            yes_s = self._lower_stmts(body, in_loop=in_loop)
            no_s = self._lower_stmts(orelse, in_loop=in_loop) if orelse else []
            return [fe.Statement("if", _SPAN, value=self._opaque_val(_I32_T), body=tuple(yes_s), otherwise=tuple(no_s))]
        yes_s = self._lower_stmts(body, in_loop=in_loop)
        no_s = self._lower_stmts(orelse, in_loop=in_loop) if orelse else []
        return [fe.Statement("if", _SPAN, value=mir_cond, body=tuple(yes_s), otherwise=tuple(no_s))]

    def _lower_stmts(self, stmts: list[ast.stmt], *, in_loop: bool) -> list[fe.Statement]:
        out: list[fe.Statement] = []
        for stmt in stmts:
            if isinstance(stmt, ast.Assign):
                if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    tname = stmt.targets[0].id
                    if tname in self.forbidden:
                        continue
                    self._probe_expr(stmt.value, out)
                    if _node_has_walrus(stmt.value):
                        self._invalidate_names(_collect_assigned_names([stmt]), out)
                        continue
                    is_int = _is_int_call_expr(stmt.value, self.int_vars)
                    val = self._to_mir_value(stmt.value)
                    if val is None:
                        self._invalidate_names({tname}, out)
                        continue
                    if is_int:
                        self.int_vars.add(tname)
                    else:
                        self.int_vars.discard(tname)
                    st = self._emit_let_or_assign(tname, val)
                    if st is not None:
                        out.append(st)
                else:
                    if not any(_node_has_walrus(t) for t in stmt.targets) and not _node_has_walrus(stmt.value):
                        for t in stmt.targets:
                            if isinstance(t, ast.Subscript):
                                self._probe_expr(t.slice, out)
                        self._probe_expr(stmt.value, out)
                    self._invalidate_names(_collect_assigned_names([stmt]), out)
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                tname = stmt.target.id
                if tname in self.forbidden:
                    continue
                self._probe_expr(stmt.value, out)
                op = _BIN_OPS.get(type(stmt.op))
                if op is not None and tname in self.int_vars and _is_int_call_expr(stmt.value, self.int_vars):
                    lv = fe.Value(core.Expr("parameter", _CARRIER, value=tname))
                    rv = self._to_mir_value(stmt.value)
                    if rv is not None:
                        val = fe.Value(core.Expr(op, _CARRIER, (lv.core, rv.core)), rv.calls)
                        st = self._emit_let_or_assign(tname, val)
                        if st is not None:
                            out.append(st)
                            continue
                self._invalidate_names({tname}, out)
            elif isinstance(stmt, ast.Return):
                if stmt.value is not None:
                    self._probe_expr(stmt.value, out)
                out.append(fe.Statement("return", _SPAN, value=fe.Value(core.Expr("literal", _CARRIER, value=0))))
                break
            elif isinstance(stmt, ast.Raise):
                out.append(fe.Statement("return", _SPAN, value=fe.Value(core.Expr("literal", _CARRIER, value=0))))
                break
            elif isinstance(stmt, ast.If):
                self._probe_expr(stmt.test, out)
                out.extend(self._lower_if(stmt.test, stmt.body, stmt.orelse, in_loop=in_loop))
            elif isinstance(stmt, ast.While):
                if stmt.orelse or _node_has_walrus(stmt.test):
                    self._opaque_stmt(stmt, out, in_loop=in_loop)
                    continue
                cond_val = self._to_mir_cond(stmt.test) or self._opaque_val(_I32_T)
                # Invalidate variables reassigned with unknown types inside loop body before
                # running the fixed point if we don't have full precision on them.
                assigned = _collect_assigned_names(stmt.body)
                # Only keep `int_vars` for variables initialized as int outside and assigned
                # exclusively int expressions inside; otherwise conservatively drop them.
                non_int_assigned = {n for n in assigned if n in self.int_vars}
                if non_int_assigned and any(
                    not (
                        isinstance(s, ast.Assign)
                        and len(s.targets) == 1
                        and isinstance(s.targets[0], ast.Name)
                        and _is_int_call_expr(s.value, self.int_vars)
                    )
                    and not (
                        isinstance(s, ast.AugAssign)
                        and isinstance(s.target, ast.Name)
                        and _is_int_call_expr(s.value, self.int_vars)
                    )
                    for s in stmt.body
                ):
                    # Probe safely inside loop only for expressions whose operands are proven
                    # by enclosing/direct checks (e.g. bitwise masks).
                    body_s = self._lower_stmts(stmt.body, in_loop=True)
                    out.append(fe.Statement("while", _SPAN, value=cond_val, body=tuple(body_s)))
                    continue
                body_s = self._lower_stmts(stmt.body, in_loop=True)
                out.append(fe.Statement("while", _SPAN, value=cond_val, body=tuple(body_s)))
            elif isinstance(stmt, ast.Break) and in_loop:
                out.append(fe.Statement("break", _SPAN))
                break
            elif isinstance(stmt, ast.Continue) and in_loop:
                out.append(fe.Statement("continue", _SPAN))
                break
            elif isinstance(stmt, ast.Expr):
                self._probe_expr(stmt.value, out)
                if _node_has_walrus(stmt.value):
                    self._invalidate_names(_collect_assigned_names([stmt]), out)
            elif isinstance(stmt, ast.Try):
                # Handlers and ``finally`` can start after any part of the body, so no range
                # from the end of the body holds in them.
                self._opaque_stmt(stmt, out, in_loop=in_loop)
            elif isinstance(stmt, ast.Pass):
                continue
            elif isinstance(stmt, ast.For):
                # Lower target as opaque, probe body conservatively.
                self._invalidate_names(_collect_assigned_names([stmt.target]), out)
                self._opaque_stmt(stmt, out, in_loop=in_loop)
            else:
                self._opaque_stmt(stmt, out, in_loop=in_loop)
        return out

    def build_and_analyze(self) -> set[int]:
        """Return ``id(call_node)`` for every ``_i32``/``_i64`` call proved redundant."""
        # Collect locals that will be referenced inside branches/loops so mir.build sees
        # every variable dominated by entry (conservative: unknown locals start as opaque).
        all_assigned = _collect_assigned_names(self.fn.body) - self.forbidden
        pre_lets: list[fe.Statement] = []
        for name in sorted(all_assigned):
            if name in self.params or not self._ensure_local(name):
                continue
            pre_lets.append(fe.Statement("let", _SPAN, name=name, type=_CARRIER, value=self._opaque_val(_CARRIER)))

        body_stmts = self._lower_stmts(self.fn.body, in_loop=False)
        if not self.probes:
            return set()
        # Ensure mir.build sees every probe variable initialized in entry too (Wait: if a probe
        # is only inside a branch, `let` inside the branch dominates only that branch, which is
        # valid SSA!).
        mir_body = tuple(pre_lets + body_stmts + [fe.Statement("return", _SPAN, value=fe.Value(core.Expr("literal", _CARRIER, value=0)))])
        mir_fn = fe.Function(
            name=self.fn.name if self.fn.name.isidentifier() else "fn",
            signature="",
            parameters=tuple(self.params[k] for k in sorted(self.params)),
            returns=_CARRIER,
            body=mir_body,
            source=_PROFILE,
            span=_SPAN,
            source_digest="",
        )
        try:
            graph = mir.build(mir_fn)
            analysis = intervals.analyze(graph)
        except Exception:
            return set()
        if analysis.get("status") != "FIXPOINT":
            return set()
        ranges = analysis.get("ranges", {})

        # Map base probe name -> SSA ranges produced by mir.build (there may be a single
        # SSA definition per unique __umig_probe_K name).
        proved_ids: set[int] = set()
        for probe_name, call_node, wrap_name in self.probes:
            tlo, thi = (_I32_LO, _I32_HI) if wrap_name == "_i32" else (_I64_LO, _I64_HI)
            matched = [v for k, v in ranges.items() if k == probe_name or k.endswith(":" + probe_name)]
            if not matched:
                continue
            lo = min(r[0] for r in matched)
            hi = max(r[1] for r in matched)
            if lo <= _CARRIER_LO or hi >= _CARRIER_HI:
                continue
            if tlo <= lo <= hi <= thi:
                proved_ids.add(id(call_node))
        return proved_ids


class _IntervalDewrapper(ast.NodeTransformer):
    def __init__(self) -> None:
        self.proved_count = 0
        self._active_ids: set[int] = set()

    def _process_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.AST:
        # Process nested functions independently first.
        saved = self._active_ids
        self._active_ids = set()
        for i, stmt in enumerate(node.body):
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                node.body[i] = self.visit(stmt)  # type: ignore[assignment]
        builder = _MirFunctionBuilder(node)
        self._active_ids = builder.build_and_analyze()
        new_body: list[ast.stmt] = []
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                new_body.append(stmt)
            else:
                res = self.visit(stmt)
                if isinstance(res, ast.stmt):
                    new_body.append(res)
        node.body = new_body
        self._active_ids = saved
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        return self._process_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        return self._process_function(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        if id(node) in self._active_ids and len(node.args) == 1:
            self.proved_count += 1
            return self.visit(node.args[0])
        return self.generic_visit(node)


# ---- Pass 3: sound counting while -> for range lowering -----------------------------------

def _match_step(stmt: ast.stmt, idx_name: str) -> str | None:
    """Return step kind ('plain', '_i32', '_i64') if ``stmt`` increments ``idx_name`` by 1."""
    if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == idx_name:
        if isinstance(stmt.op, ast.Add) and _int_literal_value(stmt.value) == 1:
            return "plain"
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
        if stmt.targets[0].id != idx_name:
            return None
        val = stmt.value
        wrap = "plain"
        if isinstance(val, ast.Call) and isinstance(val.func, ast.Name) and val.func.id in ("_i32", "_i64") and len(val.args) == 1 and not val.keywords:
            wrap = val.func.id
            val = val.args[0]
        if isinstance(val, ast.BinOp) and isinstance(val.op, ast.Add):
            if isinstance(val.left, ast.Name) and val.left.id == idx_name and _int_literal_value(val.right) == 1:
                return wrap
            if isinstance(val.right, ast.Name) and val.right.id == idx_name and _int_literal_value(val.left) == 1:
                return wrap
    return None


def _names_mutated_in_stmts(stmts: list[ast.stmt]) -> set[str]:
    out: set[str] = set()
    for stmt in stmts:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                out.add(node.id)
            elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
                out.add(node.target.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                out.add(node.name)
    return out


def _names_loaded(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def _has_direct_jump(stmts: list[ast.stmt], kind: type[ast.stmt]) -> bool:
    """Whether ``stmts`` hold a ``break`` or ``continue`` of the loop around them."""
    for stmt in stmts:
        if isinstance(stmt, kind):
            return True
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            if _has_direct_jump(stmt.orelse, kind):
                return True
            continue
        if isinstance(stmt, ast.Match) and any(_has_direct_jump(case.body, kind) for case in stmt.cases):
            return True
        for child_field in ("body", "orelse", "finalbody"):
            sub = getattr(stmt, child_field, None)
            if isinstance(sub, list) and _has_direct_jump(sub, kind):
                return True
        handlers = getattr(stmt, "handlers", None)
        if isinstance(handlers, list):
            for h in handlers:
                if _has_direct_jump(h.body, kind):
                    return True
    return False


def _strip_step_before_continue(stmts: list[ast.stmt], idx_name: str, wrap: str) -> bool:
    """Drop the step the translator repeats before each ``continue``, which ``for`` takes itself.

    Returns False when some ``continue`` of this loop has no step before it. Changes ``stmts``.
    """
    for i, stmt in enumerate(stmts):
        if isinstance(stmt, ast.Continue):
            if i == 0 or _match_step(stmts[i - 1], idx_name) != wrap:
                return False
            del stmts[i - 1]
            return True  # what follows a continue never runs
        if isinstance(stmt, ast.If):
            if not all(_strip_step_before_continue(part, idx_name, wrap) for part in (stmt.body, stmt.orelse)):
                return False
        elif _has_direct_jump([stmt], ast.Continue):
            return False
    return True


def _strip_brk_flag_from_body(stmts: list[ast.stmt], brk_name: str) -> tuple[list[ast.stmt], bool]:
    """Remove ``<brk_name> = True`` immediately before ``break``; return (new_stmts, ok)."""
    new_stmts: list[ast.stmt] = []
    i = 0
    while i < len(stmts):
        stmt = stmts[i]
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == brk_name
            and isinstance(stmt.value, ast.Constant)
            and stmt.value.value is True
        ):
            if i + 1 < len(stmts) and isinstance(stmts[i + 1], ast.Break):
                i += 1
                continue
            return stmts, False
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if brk_name in _names_loaded(stmt) or brk_name in _names_mutated_in_stmts([stmt]):
                return stmts, False
            new_stmts.append(stmt)
            i += 1
            continue
        if isinstance(stmt, ast.If):
            b, ok1 = _strip_brk_flag_from_body(stmt.body, brk_name)
            o, ok2 = _strip_brk_flag_from_body(stmt.orelse, brk_name)
            if not (ok1 and ok2):
                return stmts, False
            new_stmts.append(ast.If(test=stmt.test, body=b, orelse=o))
            i += 1
            continue
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            b, ok1 = _strip_brk_flag_from_body(stmt.body, brk_name)
            o, ok2 = _strip_brk_flag_from_body(stmt.orelse, brk_name)
            if not (ok1 and ok2):
                return stmts, False
            stmt_copy = stmt
            stmt_copy.body = b
            stmt_copy.orelse = o
            new_stmts.append(stmt_copy)
            i += 1
            continue
        if isinstance(stmt, ast.Try):
            b, ok1 = _strip_brk_flag_from_body(stmt.body, brk_name)
            o, ok2 = _strip_brk_flag_from_body(stmt.orelse, brk_name)
            f, ok3 = _strip_brk_flag_from_body(stmt.finalbody, brk_name)
            if not (ok1 and ok2 and ok3):
                return stmts, False
            new_handlers = []
            for h in stmt.handlers:
                hb, okh = _strip_brk_flag_from_body(h.body, brk_name)
                if not okh:
                    return stmts, False
                h.body = hb
                new_handlers.append(h)
            stmt.body, stmt.orelse, stmt.finalbody, stmt.handlers = b, o, f, new_handlers
            new_stmts.append(stmt)
            i += 1
            continue
        # Any remaining reference to brk_name rejects lowering.
        if brk_name in _names_loaded(stmt) or brk_name in _names_mutated_in_stmts([stmt]):
            return stmts, False
        new_stmts.append(stmt)
        i += 1
    return new_stmts, True


def _is_len_target_safe(arr_name: str, body: list[ast.stmt]) -> bool:
    """Ensure ``arr_name`` cannot change length inside ``body``."""
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and node.id == arr_name:
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    return False
        # Check every use of arr_name is strictly `arr_name[...]` read or `len(arr_name)`.
        for parent in ast.walk(stmt):
            if isinstance(parent, ast.Attribute) and isinstance(parent.value, ast.Name) and parent.value.id == arr_name:
                return False
            if isinstance(parent, ast.Call):
                if isinstance(parent.func, ast.Name) and parent.func.id == "len" and len(parent.args) == 1:
                    continue
                for a in (*parent.args, *(kw.value for kw in parent.keywords)):
                    if isinstance(a, ast.Name) and a.id == arr_name:
                        return False
    return True


def _unconditional_redef_kills(stmt: ast.stmt, var_name: str) -> bool:
    """Return True if ``stmt`` unconditionally overwrites ``var_name`` without reading it."""
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
        return stmt.targets[0].id == var_name and var_name not in _names_loaded(stmt.value)
    return False


def _may_read_after(var_name: str, tail_stack: list[list[ast.stmt]]) -> bool:
    """Return True if ``var_name`` may be read in any reachable statement in ``tail_stack``."""
    for tail in tail_stack:
        killed = False
        for stmt in tail:
            if _unconditional_redef_kills(stmt, var_name):
                killed = True
                break
            if var_name in _names_loaded(stmt):
                return True
        if killed:
            return False
    return False


def _stop_fits_wrap(
    stop: ast.AST,
    wrap: str,
    known_i32_vars: set[str],
    known_i64_vars: set[str],
    fixed_len_vars: set[str],
) -> bool:
    if wrap == "plain":
        return True
    lo_t, hi_t = (_I32_LO, _I32_HI) if wrap == "_i32" else (_I64_LO, _I64_HI)
    lit = _int_literal_value(stop)
    if lit is not None:
        return lo_t <= lit <= hi_t
    if isinstance(stop, ast.Name):
        return stop.id in (known_i32_vars if wrap == "_i32" else (known_i32_vars | known_i64_vars))
    if isinstance(stop, ast.Call) and isinstance(stop.func, ast.Name) and stop.func.id == "len" and len(stop.args) == 1:
        arg = stop.args[0]
        if isinstance(arg, ast.Name) and arg.id in fixed_len_vars:
            return True
    return False


def _is_fixed_array_init(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("JArray", "_new_array")
    )


def _collect_local_type_facts(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[set[str], set[str], set[str], set[str]]:
    """Collect (int_vars, i32_vars, i64_vars, fixed_array_vars) soundly assigned once."""
    int_vars = _collect_int_annotated_params(fn)
    assigns: dict[str, list[ast.AST]] = {}
    for stmt in fn.body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                assigns.setdefault(node.targets[0].id, []).append(node.value)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                assigns.setdefault(node.target.id, []).append(node)
    i32_vars: set[str] = set()
    i64_vars: set[str] = set()
    fixed_arrays: set[str] = set()
    forbidden = _collect_globals_and_nonlocals(fn)
    for name, vals in assigns.items():
        if name in forbidden or len(vals) != 1:
            continue
        v = vals[0]
        if _is_fixed_array_init(v):
            fixed_arrays.add(name)
        lit = _int_literal_value(v)
        if lit is not None:
            int_vars.add(name)
            if _I32_LO <= lit <= _I32_HI:
                i32_vars.add(name)
            if _I64_LO <= lit <= _I64_HI:
                i64_vars.add(name)
        elif isinstance(v, ast.Call) and isinstance(v.func, ast.Name):
            if v.func.id in _I32_RETURNING_HELPERS or v.func.id in _I8_RETURNING_HELPERS or v.func.id in _I16_RETURNING_HELPERS or v.func.id in _U16_RETURNING_HELPERS:
                int_vars.add(name)
                i32_vars.add(name)
                i64_vars.add(name)
            elif v.func.id in _I64_RETURNING_HELPERS:
                int_vars.add(name)
                i64_vars.add(name)
            elif v.func.id in _INT_RETURNING_HELPERS:
                int_vars.add(name)
    return int_vars, i32_vars, i64_vars, fixed_arrays


class _WhileToForLowerer(ast.NodeTransformer):
    def __init__(self) -> None:
        self.loops_lowered = 0
        self._int_vars: set[str] = set()
        self._i32_vars: set[str] = set()
        self._i64_vars: set[str] = set()
        self._fixed_arrays: set[str] = set()
        self._forbidden: set[str] = set()
        # names that the handlers and ``finally`` blocks around the current statement read
        self._handler_reads: list[set[str]] = []

    def _process_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.AST:
        saved = (self._int_vars, self._i32_vars, self._i64_vars, self._fixed_arrays, self._forbidden)
        self._int_vars, self._i32_vars, self._i64_vars, self._fixed_arrays = _collect_local_type_facts(node)
        self._forbidden = _collect_globals_and_nonlocals(node)
        saved_reads, self._handler_reads = self._handler_reads, []
        node.body = self._lower_block(node.body, tail_stack=[], inside_loop=False)
        self._handler_reads = saved_reads
        self._int_vars, self._i32_vars, self._i64_vars, self._fixed_arrays, self._forbidden = saved
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        return self._process_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        return self._process_function(node)

    def _try_lower_pair(
        self,
        init_stmt: ast.stmt,
        while_stmt: ast.stmt,
        tail_stack: list[list[ast.stmt]],
        *,
        inside_loop: bool,
    ) -> ast.For | None:
        if inside_loop:
            # Conservative: inside an outer loop, only lower if index is unreferenced anywhere
            # in the outer loop tail (handled via tail_stack check; reject if inside_loop).
            return None
        if not (isinstance(init_stmt, ast.Assign) and len(init_stmt.targets) == 1 and isinstance(init_stmt.targets[0], ast.Name)):
            return None
        if not isinstance(while_stmt, ast.While) or while_stmt.orelse:
            return None
        idx_name = init_stmt.targets[0].id
        if idx_name in self._forbidden:
            return None
        start = init_stmt.value
        if idx_name in _names_loaded(start):
            return None
        if not _is_int_call_expr(start, self._int_vars):
            return None

        test = while_stmt.test
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Lt) and len(test.comparators) == 1):
            return None
        if not (isinstance(test.left, ast.Name) and test.left.id == idx_name):
            return None
        stop = test.comparators[0]

        # Validate stop is pure int literal, non-mutated known-int local, or safe len(arr).
        stop_dep_names: set[str] = set()
        if _int_literal_value(stop) is not None:
            pass
        elif isinstance(stop, ast.Name):
            if stop.id == idx_name or stop.id in self._forbidden or stop.id not in self._int_vars:
                return None
            stop_dep_names.add(stop.id)
        elif (
            isinstance(stop, ast.Call)
            and isinstance(stop.func, ast.Name)
            and stop.func.id == "len"
            and len(stop.args) == 1
            and not stop.keywords
            and isinstance(stop.args[0], ast.Name)
            and stop.args[0].id != idx_name
            and stop.args[0].id not in self._forbidden
        ):
            arr_name = stop.args[0].id
            stop_dep_names.add(arr_name)
        else:
            return None

        # Check body shape: either translator's `_brk_N` try/finally or plain `while`.
        body = while_stmt.body
        new_body: list[ast.stmt]
        wrap: str | None = None
        if (
            len(body) == 2
            and isinstance(body[0], ast.Assign)
            and len(body[0].targets) == 1
            and isinstance(body[0].targets[0], ast.Name)
            and isinstance(body[0].value, ast.Constant)
            and body[0].value.value is False
            and isinstance(body[1], ast.Try)
            and not body[1].handlers
            and not body[1].orelse
            and len(body[1].finalbody) == 1
            and isinstance(body[1].finalbody[0], ast.If)
            and not body[1].finalbody[0].orelse
            and isinstance(body[1].finalbody[0].test, ast.UnaryOp)
            and isinstance(body[1].finalbody[0].test.op, ast.Not)
            and isinstance(body[1].finalbody[0].test.operand, ast.Name)
            and body[1].finalbody[0].test.operand.id == body[0].targets[0].id
            and len(body[1].finalbody[0].body) == 1
        ):
            brk_name = body[0].targets[0].id
            wrap = _match_step(body[1].finalbody[0].body[0], idx_name)
            if wrap is None:
                return None
            if _may_read_after(brk_name, tail_stack):
                return None
            # a copy, as the loop has to stay as it was when a later check refuses it
            stripped, ok = _strip_brk_flag_from_body(copy.deepcopy(body[1].body), brk_name)
            if not ok:
                return None
            new_body = stripped
        elif len(body) >= 1:
            wrap = _match_step(body[-1], idx_name)
            if wrap is None:
                return None
            new_body = copy.deepcopy(body[:-1])
            if not _strip_step_before_continue(new_body, idx_name, wrap):
                return None
        else:
            return None

        # Check index and stop dependencies are not mutated inside the body.
        mutated = _names_mutated_in_stmts(new_body)
        if idx_name in mutated:
            return None
        if stop_dep_names & mutated:
            return None
        if (
            isinstance(stop, ast.Call)
            and isinstance(stop.func, ast.Name)
            and stop.func.id == "len"
            and isinstance(stop.args[0], ast.Name)
        ):
            arr_name = stop.args[0].id
            if arr_name not in self._fixed_arrays and not _is_len_target_safe(arr_name, new_body):
                return None

        # Check step wrap cannot overflow at stop boundary.
        if not _stop_fits_wrap(stop, wrap, self._i32_vars, self._i64_vars, self._fixed_arrays):
            return None

        # Check `start` fits in wrap if wrapped (`_i32`/`_i64`).
        if wrap != "plain":
            s_lit = _int_literal_value(start)
            lo_t, hi_t = (_I32_LO, _I32_HI) if wrap == "_i32" else (_I64_LO, _I64_HI)
            if s_lit is None or not (lo_t <= s_lit <= hi_t):
                return None

        # Post-loop read check: `i` must not be read after the loop before unconditional redef.
        if _may_read_after(idx_name, tail_stack) or any(idx_name in reads for reads in self._handler_reads):
            return None

        if not new_body:
            new_body = [ast.Pass()]

        self.loops_lowered += 1
        return ast.For(
            target=ast.Name(id=idx_name, ctx=ast.Store()),
            iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]),
            body=new_body,
            orelse=[],
        )

    def _lower_block(self, stmts: list[ast.stmt], *, tail_stack: list[list[ast.stmt]], inside_loop: bool) -> list[ast.stmt]:
        out: list[ast.stmt] = []
        i = 0
        while i < len(stmts):
            if i + 1 < len(stmts):
                rem = stmts[i + 2:]
                lowered = self._try_lower_pair(stmts[i], stmts[i + 1], [rem, *tail_stack], inside_loop=inside_loop)
                if lowered is not None:
                    # Recursively lower nested statements inside the new for loop body.
                    lowered.body = self._lower_block(lowered.body, tail_stack=[], inside_loop=True)
                    out.append(lowered)
                    i += 2
                    continue
            stmt = stmts[i]
            rem_after = [stmts[i + 1:], *tail_stack]
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                stmt = self._process_function(stmt)  # type: ignore[assignment]
            elif isinstance(stmt, ast.ClassDef):
                stmt.body = [
                    self._process_function(s) if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) else s  # type: ignore[misc]
                    for s in stmt.body
                ]
            elif isinstance(stmt, ast.If):
                stmt.body = self._lower_block(stmt.body, tail_stack=rem_after, inside_loop=inside_loop)
                stmt.orelse = self._lower_block(stmt.orelse, tail_stack=rem_after, inside_loop=inside_loop)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                stmt.body = self._lower_block(stmt.body, tail_stack=[], inside_loop=True)
                stmt.orelse = self._lower_block(stmt.orelse, tail_stack=rem_after, inside_loop=inside_loop)
            elif isinstance(stmt, ast.Try):
                late = [*stmt.handlers, *stmt.finalbody]
                self._handler_reads.append(set().union(*(_names_loaded(s) for s in late)))
                stmt.body = self._lower_block(stmt.body, tail_stack=[stmt.finalbody, *rem_after], inside_loop=inside_loop)
                self._handler_reads.pop()
                for h in stmt.handlers:
                    h.body = self._lower_block(h.body, tail_stack=[stmt.finalbody, *rem_after], inside_loop=inside_loop)
                stmt.orelse = self._lower_block(stmt.orelse, tail_stack=[stmt.finalbody, *rem_after], inside_loop=inside_loop)
                stmt.finalbody = self._lower_block(stmt.finalbody, tail_stack=rem_after, inside_loop=inside_loop)
            out.append(stmt)
            i += 1
        return out


# ---- Pass 4: selective sorted imports -----------------------------------------------------

def _rewrite_selective_imports(tree: ast.Module) -> tuple[int, int]:
    """Prune unused ``java_rt`` and stdlib imports and sort imported names deterministically."""
    used_names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                used_names.add(sub.id)
            elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                # Do not treat arbitrary strings as imports; `from __future__ import annotations`
                # keeps annotation names stringified only in the AST as Name nodes.
                continue

    imports_before = 0
    imports_after = 0
    new_body: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "java_rt":
            imports_before += len(node.names)
            kept = sorted(
                {alias.name: alias for alias in node.names if (alias.asname or alias.name) in used_names}.items(),
                key=lambda kv: kv[0],
            )
            if kept:
                node.names = [alias for _, alias in kept]
                imports_after += len(node.names)
                new_body.append(node)
        elif isinstance(node, ast.Import):
            imports_before += len(node.names)
            kept_aliases = sorted(
                [a for a in node.names if (a.asname or a.name.split(".")[0]) in used_names],
                key=lambda a: a.name,
            )
            if kept_aliases:
                node.names = kept_aliases
                imports_after += len(node.names)
                new_body.append(node)
        else:
            new_body.append(node)
    tree.body = new_body
    return imports_before, imports_after


# ---- Pass 5: token-safe redundant outer parentheses stripping -----------------------------

def strip_redundant_parens(source: str) -> str:
    """Safely remove redundant outer parentheses while preserving comments and strings.

    Verifies AST equality after stripping each candidate pair so precedence and
    semantics can never change.
    """
    baseline_dump = ast.dump(ast.parse(source))
    current = source
    while True:
        tokens = list(tokenize.generate_tokens(io.StringIO(current).readline))
        stack: list[tuple[int, int]] = []
        pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for idx, tok in enumerate(tokens):
            if tok.type == tokenize.OP and tok.string == "(":
                stack.append((idx, tok.start[0]))
            elif tok.type == tokenize.OP and tok.string == ")" and stack:
                open_idx, _ = stack.pop()
                pairs.append(((open_idx, tok.start[0]), (idx, tok.end[0])))

        # Find outermost/redundant pairs in deterministic order by source offset.
        lines = current.splitlines(keepends=True)
        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line))

        removed = False
        for (open_idx, _), (close_idx, _) in sorted(pairs, key=lambda p: p[0][0], reverse=True):
            open_tok = tokens[open_idx]
            close_tok = tokens[close_idx]
            # Never strip empty `()` or multi-line grouping parens that might join lines.
            if close_idx == open_idx + 1:
                continue
            if open_tok.start[0] != close_tok.end[0]:
                continue
            # Skip function calls: token immediately before `(` is NAME/RPAR/RSQB/attribute.
            if open_idx > 0:
                prev = tokens[open_idx - 1]
                if prev.type == tokenize.NAME and prev.string not in (
                    "if", "elif", "while", "return", "yield", "assert", "and", "or",
                    "not", "in", "is", "for", "else", "lambda", "raise", "except",
                ):
                    continue
                if prev.type == tokenize.OP and prev.string in (")", "]"):
                    continue
            # Skip tuples: any top-level comma inside this paren pair.
            depth = 0
            has_comma = False
            has_yield = False
            for k in range(open_idx + 1, close_idx):
                tk = tokens[k]
                if tk.type == tokenize.OP and tk.string in ("(", "[", "{"):
                    depth += 1
                elif tk.type == tokenize.OP and tk.string in (")", "]", "}"):
                    depth -= 1
                elif depth == 0 and tk.type == tokenize.OP and tk.string == ",":
                    has_comma = True
                    break
                elif depth == 0 and tk.type == tokenize.NAME and tk.string in ("yield", "for"):
                    has_yield = True
                    break
            if has_comma or has_yield:
                continue

            o_start = offsets[open_tok.start[0] - 1] + open_tok.start[1]
            o_end = offsets[open_tok.end[0] - 1] + open_tok.end[1]
            c_start = offsets[close_tok.start[0] - 1] + close_tok.start[1]
            c_end = offsets[close_tok.end[0] - 1] + close_tok.end[1]
            # Ensure keyword separation (e.g. `return(x)` -> `return x`, `if(x)` -> `if x`).
            repl_open = ""
            if o_start > 0 and (current[o_start - 1].isalnum() or current[o_start - 1] == "_"):
                repl_open = " "
            candidate = current[:o_start] + repl_open + current[o_end:c_start] + current[c_end:]
            try:
                if ast.dump(ast.parse(candidate)) == baseline_dump:
                    current = candidate
                    removed = True
                    break
            except SyntaxError:
                continue
        if not removed:
            break
    return current


# ---- Pass 6: transitive-dependency tree-shaking of java_rt.py -----------------------------

def referenced_runtime_names(py_source: str, runtime_module: str = "java_rt") -> set[str]:
    """Return all symbol names imported from ``runtime_module`` and actually referenced."""
    tree = ast.parse(py_source)
    refs: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == runtime_module:
            for alias in node.names:
                refs.add(alias.name)
    return refs


def treeshake_runtime(runtime_source: str, root_names: set[str] | frozenset[str]) -> str:
    """Emit a self-contained, deterministic slice of ``java_rt.py`` for ``root_names``.

    Preserves original source order and transitive dependencies (including top-level
    class attribute assignments such as ``JBigInteger.ZERO = JBigInteger(0)``).
    """
    tree = ast.parse(runtime_source)
    src_lines = runtime_source.splitlines(keepends=True)

    defs: dict[str, tuple[int, ast.stmt]] = {}
    attached: dict[str, list[tuple[int, ast.stmt]]] = {}
    imports: list[tuple[int, ast.stmt, set[str]]] = []
    docstring_node: ast.stmt | None = None

    for idx, node in enumerate(tree.body):
        if idx == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            docstring_node = node
        elif isinstance(node, ast.ImportFrom) and node.module == "__future__":
            imports.append((idx, node, set()))  # Always keep __future__ import.
        elif isinstance(node, ast.Import):
            bound = {a.asname or a.name.split(".")[0] for a in node.names}
            imports.append((idx, node, bound))
        elif isinstance(node, ast.ImportFrom):
            bound = {a.asname or a.name for a in node.names}
            imports.append((idx, node, bound))
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defs[node.name] = (idx, node)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    defs[t.id] = (idx, node)
                elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
                    attached.setdefault(t.value.id, []).append((idx, node))
                else:
                    return runtime_source
        else:
            return runtime_source  # a statement this pass does not know may matter

    def load_names(node: ast.AST) -> set[str]:
        return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}

    kept_idx: set[int] = set()
    needed_names: set[str] = set()
    seen: set[str] = set()
    stack = sorted(root_names)
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        entry = defs.get(name)
        if entry is not None:
            idx, node = entry
            kept_idx.add(idx)
            refs = load_names(node)
            needed_names.update(refs)
            for ref in sorted(refs):
                if ref not in seen:
                    stack.append(ref)
        for idx, node in attached.get(name, ()):
            kept_idx.add(idx)
            refs = load_names(node)
            needed_names.update(refs)
            for ref in sorted(refs):
                if ref not in seen:
                    stack.append(ref)

    def node_source(node: ast.stmt) -> str:
        start = node.lineno - 1
        end = node.end_lineno if node.end_lineno is not None else node.lineno
        return "".join(src_lines[start:end]).rstrip("\r\n")

    parts: list[str] = []
    if docstring_node is not None:
        parts.append(node_source(docstring_node))

    future_lines: list[str] = []
    other_imports: list[str] = []
    for _, node, bound in imports:
        if not bound:
            future_lines.append(node_source(node))
        elif bound & needed_names:
            if isinstance(node, ast.ImportFrom):
                kept_aliases = sorted(
                    [a for a in node.names if (a.asname or a.name) in needed_names],
                    key=lambda a: a.name,
                )
                if kept_aliases:
                    names_str = ", ".join(
                        f"{a.name} as {a.asname}" if a.asname else a.name for a in kept_aliases
                    )
                    other_imports.append(f"from {node.module} import {names_str}")
            else:
                other_imports.append(node_source(node))
    if future_lines:
        parts.append("\n".join(future_lines))
    if other_imports:
        parts.append("\n".join(other_imports))

    for idx in sorted(kept_idx):
        parts.append(node_source(tree.body[idx]))

    return "\n\n\n".join(parts[:1] + parts[1:]).replace("\n\n\nfrom __future__", "\nfrom __future__") + "\n"


# ---- Top-level driver ---------------------------------------------------------------------

def _leading_comments(source: str) -> list[str]:
    comments: list[str] = []
    for line in source.splitlines():
        if line.startswith("#"):
            comments.append(line)
        elif not line.strip():
            continue
        else:
            break
    return comments


def cleanup_python(source: str) -> tuple[str, CleanupStats]:
    """Run all Layer-2 deterministic cleanup passes on generated Python source."""
    header = _leading_comments(source)
    tree = ast.parse(source)

    # Pass 1: fold literal & idempotent _jstr / fixed-width int wrappers.
    folder1 = _LiteralAndIdempotentFolder()
    tree = folder1.visit(tree)

    # Pass 2: interval-proved _i32 / _i64 de-wrapping via compiler_pipeline.intervals.
    dewrapper = _IntervalDewrapper()
    tree = dewrapper.visit(tree)

    # Pass 3: sound counting while -> for range(...) lowering.
    lowerer = _WhileToForLowerer()
    tree = lowerer.visit(tree)

    # Pass 1b: catch any newly exposed trivial folds after de-wrapping/lowering.
    folder2 = _LiteralAndIdempotentFolder()
    tree = folder2.visit(tree)

    # Pass 4: selective sorted imports (pruning unused imports).
    imports_before, imports_after = _rewrite_selective_imports(tree)

    ast.fix_missing_locations(tree)
    # Pass 5: minimal precedence-exact unparsing strips redundant outer parens deterministically.
    body = ast.unparse(tree)
    out = ("\n".join(header) + "\n" + body + "\n") if header else (body + "\n")
    # Confirm generated code parses cleanly.
    compile(out, "<java-python-cleanup>", "exec")
    stats = CleanupStats(
        jstr_folded=folder1.jstr_folded + folder2.jstr_folded,
        int_wraps_folded=folder1.int_wraps_folded + folder2.int_wraps_folded,
        int_wraps_proved=dewrapper.proved_count,
        loops_lowered=lowerer.loops_lowered,
        imports_before=imports_before,
        imports_after=imports_after,
    )
    return out, stats
