"""Conservative interval-based overflow-check elision analysis for `umig rust-c` / `umig rust-cpp`.

Grounds all integer bounds in :func:`compiler_pipeline.intervals.type_bounds` and
interval arithmetic in :func:`compiler_pipeline.native.semantic_core._range`.

Soundness invariants:
- Only integer ``+``, ``-``, ``*`` binary expressions (and ``+=``, ``-=``, ``*=``
  assignments to non-indexed local integer variables) are eligible for elision.
- Division/remainder (``/``, ``%``), shifts (``<<``, ``>>``), wrapping/saturating/
  checked methods, and operations with unknown or ambiguous operand types are NEVER
  elided.
- Every expression marked non-overflowing has a conservatively proven mathematical
  result interval ``[lo, hi]`` contained strictly within ``type_bounds(ty)``.
- Variables mutated inside unbounded loops (``while``, ``loop``) or non-additive
  ``for`` loops are conservatively widened to ``type_bounds(ty)`` before evaluating
  the loop body.
"""
from __future__ import annotations

import compiler_pipeline.intervals as intervals
import compiler_pipeline.native.semantic_core as core

from .parser import Block, Expr, FnDef, MatchArm, Pattern, Stmt
from .types import (
    INT_TYPES,
    TY_I32,
    TY_I64,
    TY_UNKNOWN,
    Program,
    Ty,
)

_ARITH_TO_CORE = {"+": "add", "-": "sub", "*": "mul"}
_CMP_TO_CORE = {
    "<": "lt",
    "<=": "le",
    ">": "gt",
    ">=": "ge",
    "==": "eq",
    "!=": "ne",
}


def rust_type_bounds(ty_kind: str) -> tuple[int, int] | None:
    """Return every value a Rust integer type can hold, on a 32-bit or a 64-bit target."""
    if ty_kind in ("i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"):
        return intervals.type_bounds(ty_kind)
    if ty_kind in ("isize", "usize"):
        return intervals.type_bounds("i64" if ty_kind == "isize" else "u64")
    return None


def _fits(ty_kind: str, lo: int, hi: int) -> bool:
    """Whether a result cannot overflow, also where ``usize`` and ``isize`` have 32 bits."""
    bounds = intervals.type_bounds({"isize": "i32", "usize": "u32"}.get(ty_kind, ty_kind))
    return bounds[0] <= lo <= hi <= bounds[1]


def _const_int_expr(e: Expr | None, const_env: dict[str, tuple[Ty, tuple[int, int]]]) -> int | None:
    """Evaluate a compile-time constant integer literal or unary negated literal."""
    if e is None:
        return None
    if e.kind == "int":
        return int(e.data["value"])
    if e.kind == "unop" and e.data["op"] == "-":
        inner = _const_int_expr(e.data["expr"], const_env)
        return -inner if inner is not None else None
    if e.kind == "path":
        nm = e.data["name"].split("::")[-1]
        if nm in const_env:
            lo, hi = const_env[nm][1]
            if lo == hi:
                return lo
    return None


def _extract_guards(
    cond: Expr | None,
    truth: bool,
    const_env: dict[str, tuple[Ty, tuple[int, int]]],
) -> list[tuple[str, str, int, bool]]:
    """Extract conjunctive ``ident <cmp> const`` guards from a Rust boolean condition."""
    if cond is None:
        return []
    if cond.kind == "unop" and cond.data["op"] == "!":
        return _extract_guards(cond.data["expr"], not truth, const_env)
    if cond.kind == "binop":
        op = cond.data["op"]
        lhs, rhs = cond.data["lhs"], cond.data["rhs"]
        if op == "&&" and truth:
            return _extract_guards(lhs, True, const_env) + _extract_guards(rhs, True, const_env)
        if op == "||" and not truth:
            return _extract_guards(lhs, False, const_env) + _extract_guards(rhs, False, const_env)
        if op in _CMP_TO_CORE:
            core_op = _CMP_TO_CORE[op]
            l_const = _const_int_expr(lhs, const_env)
            r_const = _const_int_expr(rhs, const_env)
            if lhs.kind == "path" and "::" not in lhs.data["name"] and r_const is not None:
                return [(lhs.data["name"], core_op, r_const, truth)]
            if rhs.kind == "path" and "::" not in rhs.data["name"] and l_const is not None:
                return [(rhs.data["name"], intervals._SWAP_OP[core_op], l_const, truth)]
    return []


def _block_always_exits(blk: Block) -> bool:
    """Return True if a block unconditionally terminates via return/break/continue/panic."""
    def _expr_exits(e: Expr | None) -> bool:
        if e is None:
            return False
        if e.kind in ("return", "break", "continue"):
            return True
        if e.kind == "macro" and e.data.get("name") in ("panic", "unreachable", "todo", "unimplemented"):
            return True
        if e.kind == "block":
            return _block_always_exits(e.data["block"])
        if e.kind == "if" and e.data.get("else") is not None:
            el = e.data["else"]
            el_exits = _block_always_exits(el.data["block"]) if el.kind == "block" else _expr_exits(el)
            return _block_always_exits(e.data["then"]) and el_exits
        return False

    for st in blk.stmts:
        if st.kind in ("expr", "semi") and _expr_exits(st.data.get("expr")):
            return True
    return _expr_exits(blk.tail)


def _collect_mutated_in_expr(
    e: Expr | None,
    out: set[str],
    mut_refs: set[str],
    assigns: list[Expr],
    nested_loop_mutated: set[str] | None = None,
    in_nested_loop: bool = False,
) -> None:
    if e is None:
        return
    k, d = e.kind, e.data
    if k == "assign":
        assigns.append(e)
        lhs = d["lhs"]
        if lhs.kind == "path" and "::" not in lhs.data["name"]:
            out.add(lhs.data["name"])
            if in_nested_loop and nested_loop_mutated is not None:
                nested_loop_mutated.add(lhs.data["name"])
        elif lhs.kind == "deref" and lhs.data["expr"].kind == "path":
            nm = lhs.data["expr"].data["name"]
            out.add(nm)
            mut_refs.add(nm)
            if in_nested_loop and nested_loop_mutated is not None:
                nested_loop_mutated.add(nm)
        _collect_mutated_in_expr(d["lhs"], out, mut_refs, assigns, nested_loop_mutated, in_nested_loop)
        _collect_mutated_in_expr(d["rhs"], out, mut_refs, assigns, nested_loop_mutated, in_nested_loop)
        return
    if k == "ref" and d.get("mutable"):
        inner = d["expr"]
        if inner.kind == "path" and "::" not in inner.data["name"]:
            out.add(inner.data["name"])
            mut_refs.add(inner.data["name"])
            if in_nested_loop and nested_loop_mutated is not None:
                nested_loop_mutated.add(inner.data["name"])
    child_nested = in_nested_loop or k in ("for", "while", "while_let", "loop")
    for key in ("expr", "lhs", "rhs", "obj", "cond", "scrut", "iter", "index", "value", "start", "end", "count"):
        v = d.get(key)
        if isinstance(v, Expr):
            _collect_mutated_in_expr(v, out, mut_refs, assigns, nested_loop_mutated, child_nested)
    for key in ("args", "elems"):
        for item in d.get(key) or ():
            if isinstance(item, Expr):
                _collect_mutated_in_expr(item, out, mut_refs, assigns, nested_loop_mutated, child_nested)
    for key in ("then", "body"):
        sub = d.get(key)
        if isinstance(sub, Block):
            _collect_mutated_in_block(sub, out, mut_refs, assigns, nested_loop_mutated, child_nested)
    el = d.get("else")
    if isinstance(el, Expr):
        _collect_mutated_in_expr(el, out, mut_refs, assigns, nested_loop_mutated, child_nested)
    elif isinstance(el, Block):
        _collect_mutated_in_block(el, out, mut_refs, assigns, nested_loop_mutated, child_nested)
    for arm in d.get("arms") or ():
        if isinstance(arm, MatchArm):
            _collect_mutated_in_expr(arm.guard, out, mut_refs, assigns, nested_loop_mutated, child_nested)
            _collect_mutated_in_expr(arm.body, out, mut_refs, assigns, nested_loop_mutated, child_nested)


def _collect_mutated_in_block(
    blk: Block,
    out: set[str],
    mut_refs: set[str],
    assigns: list[Expr],
    nested_loop_mutated: set[str] | None = None,
    in_nested_loop: bool = False,
) -> None:
    for st in blk.stmts:
        if st.kind == "let":
            _collect_mutated_in_expr(st.data.get("init"), out, mut_refs, assigns, nested_loop_mutated, in_nested_loop)
        elif st.kind in ("expr", "semi"):
            _collect_mutated_in_expr(st.data.get("expr"), out, mut_refs, assigns, nested_loop_mutated, in_nested_loop)
    _collect_mutated_in_expr(blk.tail, out, mut_refs, assigns, nested_loop_mutated, in_nested_loop)


def _expr_reads_any(e: Expr | None, names: set[str]) -> bool:
    if e is None:
        return False
    if e.kind == "path" and "::" not in e.data["name"]:
        return e.data["name"] in names
    d = e.data
    for key in ("expr", "lhs", "rhs", "obj", "cond", "scrut", "iter", "index", "value", "start", "end", "count"):
        v = d.get(key)
        if isinstance(v, Expr) and _expr_reads_any(v, names):
            return True
    for key in ("args", "elems"):
        for item in d.get(key) or ():
            if isinstance(item, Expr) and _expr_reads_any(item, names):
                return True
    return False


class _Env:
    """Lexically scoped map of ``var_name -> (Ty, (lo, hi) | None)``."""

    def __init__(self, scopes: list[dict[str, tuple[Ty, tuple[int, int] | None]]] | None = None):
        self.scopes: list[dict[str, tuple[Ty, tuple[int, int] | None]]] = (
            [dict(s) for s in scopes] if scopes is not None else [{}]
        )

    def clone(self) -> "_Env":
        return _Env(self.scopes)

    def push(self) -> None:
        self.scopes.append({})

    def pop(self) -> None:
        self.scopes.pop()

    def bind(self, name: str, ty: Ty, iv: tuple[int, int] | None) -> None:
        self.scopes[-1][name] = (ty, iv)

    def lookup(self, name: str) -> tuple[Ty, tuple[int, int] | None] | None:
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def update(self, name: str, iv: tuple[int, int] | None) -> None:
        for sc in reversed(self.scopes):
            if name in sc:
                ty, _ = sc[name]
                sc[name] = (ty, iv)
                return

    def widen_var(self, name: str) -> None:
        for sc in reversed(self.scopes):
            if name in sc:
                ty, _ = sc[name]
                sc[name] = (ty, rust_type_bounds(ty.kind) if ty.is_int() else None)
                return

    def refine(self, guards: list[tuple[str, str, int, bool]]) -> bool:
        """Apply guard refinements in place. Returns False if proven unreachable."""
        for vname, op, val, truth in guards:
            entry = self.lookup(vname)
            if entry is None:
                continue
            ty, iv = entry
            if not ty.is_int():
                continue
            cur = iv if iv is not None else rust_type_bounds(ty.kind)
            if cur is None:
                continue
            nxt = intervals._refined(cur, op, val, truth)
            if nxt is None:
                return False
            self.update(vname, nxt)
        return True

    @staticmethod
    def join(a: "_Env", b: "_Env") -> "_Env":
        depth = min(len(a.scopes), len(b.scopes))
        merged: list[dict[str, tuple[Ty, tuple[int, int] | None]]] = []
        for idx in range(depth):
            sc_a, sc_b = a.scopes[idx], b.scopes[idx]
            out: dict[str, tuple[Ty, tuple[int, int] | None]] = {}
            for name in sc_a.keys() & sc_b.keys():
                ty_a, iv_a = sc_a[name]
                ty_b, iv_b = sc_b[name]
                if ty_a == ty_b and iv_a is not None and iv_b is not None:
                    out[name] = (ty_a, intervals.join([iv_a, iv_b]))
                elif ty_a == ty_b and ty_a.is_int():
                    out[name] = (ty_a, rust_type_bounds(ty_a.kind))
                else:
                    out[name] = (ty_a, None)
            merged.append(out)
        return _Env(merged)


class _FnIntervalAnalyzer:
    def __init__(self, prog: Program, const_env: dict[str, tuple[Ty, tuple[int, int]]]):
        self.prog = prog
        self.const_env = const_env
        self.proved: set[int] = set()
        self.disproved: set[int] = set()
        self._fn_rets: dict[str, Ty] = {}
        for fname, fn in prog.functions.items():
            self._fn_rets[fname] = prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNKNOWN
        for (tname, mname), fn in prog.methods.items():
            self._fn_rets[f"{tname}::{mname}"] = prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNKNOWN

    def _record_verdict(self, expr_id: int, safe: bool) -> None:
        if safe:
            if expr_id not in self.disproved:
                self.proved.add(expr_id)
        else:
            self.disproved.add(expr_id)
            self.proved.discard(expr_id)

    def _infer_ty(self, e: Expr, env: _Env) -> Ty:
        k, d = e.kind, e.data
        if k == "int":
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                return Ty(suf)
            v = int(d["value"])
            return TY_I64 if (v > 2147483647 or v < -2147483648) else TY_I32
        if k == "path":
            nm = d["name"]
            if found := env.lookup(nm):
                return found[0]
            short = nm.split("::")[-1]
            if short in self.const_env:
                return self.const_env[short][0]
            parts = nm.split("::")
            if len(parts) >= 2 and parts[-1] in ("MIN", "MAX") and parts[-2] in INT_TYPES:
                return Ty(parts[-2])
            return TY_UNKNOWN
        if k in ("ref", "deref"):
            return self._infer_ty(d["expr"], env)
        if k == "cast":
            return self.prog.resolve_ty(d["ty"])
        if k == "unop":
            return self._infer_ty(d["expr"], env)
        if k == "binop":
            if d["op"] in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
                return Ty("bool")
            lt, rt = self._infer_ty(d["lhs"], env), self._infer_ty(d["rhs"], env)
            if lt.is_int():
                return lt
            if rt.is_int():
                return rt
            return TY_UNKNOWN
        if k == "call":
            c = d["callee"]
            if c.kind == "path":
                nm = c.data["name"]
                if nm in self._fn_rets:
                    return self._fn_rets[nm]
                short = nm.split("::")[-1]
                if short in self._fn_rets:
                    return self._fn_rets[short]
        if k == "block":
            return self._infer_ty(d["block"].tail, env) if d["block"].tail else TY_UNKNOWN
        if k == "if":
            return self._infer_ty(d["then"].tail, env) if d["then"].tail else TY_UNKNOWN
        return TY_UNKNOWN

    def _resolve_int_eff(self, lhs: Expr, rhs: Expr, expected: Ty | None, env: _Env) -> Ty:
        lt, rt = self._infer_ty(lhs, env), self._infer_ty(rhs, env)
        if lt.is_int() and rhs.kind == "int" and not rhs.data.get("suffix"):
            return lt
        if rt.is_int() and lhs.kind == "int" and not lhs.data.get("suffix"):
            return rt
        if expected and expected.is_int():
            return expected
        return lt if lt.kind != "unknown" else rt

    def analyze_fn(self, fn: FnDef) -> set[int]:
        if fn.body is None:
            return set()
        env = _Env()
        for p in fn.params:
            if p.is_self:
                continue
            pty = self.prog.resolve_ty(p.ty)
            if p.pattern.kind == "ident" and p.pattern.name and p.pattern.name != "_":
                iv = rust_type_bounds(pty.kind) if pty.is_int() else None
                env.bind(p.pattern.name, pty, iv)
        ret_ty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else None
        self._eval_block(fn.body, env, expected=ret_ty)
        return set(self.proved)

    def _eval_block(
        self,
        blk: Block,
        env: _Env,
        *,
        expected: Ty | None = None,
    ) -> tuple[tuple[int, int] | None, Ty]:
        env.push()
        for st in blk.stmts:
            self._eval_stmt(st, env)
        res_iv: tuple[int, int] | None = None
        res_ty: Ty = TY_UNKNOWN
        if blk.tail is not None:
            res_iv, res_ty = self._eval_expr(blk.tail, env, expected=expected)
        env.pop()
        return res_iv, res_ty

    def _eval_stmt(self, st: Stmt, env: _Env) -> None:
        if st.kind == "let":
            pat: Pattern = st.data["pattern"]
            tref, init = st.data["ty"], st.data["init"]
            ann_ty = self.prog.resolve_ty(tref) if tref is not None else TY_UNKNOWN
            iv: tuple[int, int] | None = None
            inf_ty = TY_UNKNOWN
            if init is not None:
                iv, inf_ty = self._eval_expr(init, env, expected=ann_ty if ann_ty.kind != "unknown" else None)
            eff_ty = ann_ty if ann_ty.kind != "unknown" else inf_ty
            if pat.kind == "ident" and pat.name and pat.name != "_":
                if eff_ty.is_int():
                    tb = rust_type_bounds(eff_ty.kind)
                    if iv is not None and tb is not None and tb[0] <= iv[0] <= iv[1] <= tb[1]:
                        bound_iv: tuple[int, int] | None = iv
                    else:
                        bound_iv = tb
                else:
                    bound_iv = None
                env.bind(pat.name, eff_ty, bound_iv)
        elif st.kind in ("expr", "semi"):
            e = st.data.get("expr")
            if isinstance(e, Expr):
                self._eval_expr(e, env)

    def _eval_expr(
        self,
        e: Expr,
        env: _Env,
        *,
        expected: Ty | None = None,
        record: bool = True,
    ) -> tuple[tuple[int, int] | None, Ty]:
        k, d = e.kind, e.data
        if k == "int":
            val = int(d["value"])
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                ty = Ty(suf)
            elif expected and expected.is_int():
                ty = expected
            else:
                ty = TY_I64 if (val > 2147483647 or val < -2147483648) else TY_I32
            return (val, val), ty

        if k == "path":
            nm = d["name"]
            if found := env.lookup(nm):
                return found[1], found[0]
            short = nm.split("::")[-1]
            if short in self.const_env:
                cty, civ = self.const_env[short]
                return civ, cty
            parts = nm.split("::")
            if len(parts) >= 2 and parts[-1] in ("MIN", "MAX") and parts[-2] in INT_TYPES:
                tb = rust_type_bounds(parts[-2])
                if tb is not None:
                    if parts[-2] in ("isize", "usize"):
                        return tb, Ty(parts[-2])  # its value depends on the target
                    v = tb[0] if parts[-1] == "MIN" else tb[1]
                    return (v, v), Ty(parts[-2])
            return None, TY_UNKNOWN

        if k == "ref":
            inner = d["expr"]
            res = self._eval_expr(inner, env, expected=expected, record=record)
            if d.get("mutable") and inner.kind == "path" and "::" not in inner.data["name"]:
                env.widen_var(inner.data["name"])
            return res

        if k == "deref":
            return self._eval_expr(d["expr"], env, expected=expected, record=record)

        if k == "cast":
            dst = self.prog.resolve_ty(d["ty"])
            iv, _ = self._eval_expr(d["expr"], env, expected=dst if d["expr"].kind == "int" else None, record=record)
            if dst.is_int():
                tb = rust_type_bounds(dst.kind)
                if tb is not None and iv is not None and tb[0] <= iv[0] <= iv[1] <= tb[1]:
                    return iv, dst
                return tb, dst
            return None, dst

        if k == "unop":
            op = d["op"]
            inner_e = d["expr"]
            iv, it = self._eval_expr(inner_e, env, expected=expected if op == "-" else None, record=record)
            eff = expected if (op == "-" and expected and expected.is_int()) else it
            if op == "-" and eff.is_int():
                tb = rust_type_bounds(eff.kind)
                if tb is not None and iv is not None:
                    lo, hi = -iv[1], -iv[0]
                    if tb[0] <= lo <= hi <= tb[1]:
                        return (lo, hi), eff
                return tb, eff
            return None, eff

        if k == "binop":
            op = d["op"]
            eff = self._resolve_int_eff(d["lhs"], d["rhs"], expected, env)
            arg_exp = eff if (eff.is_int() and op in ("+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None
            liv, _ = self._eval_expr(d["lhs"], env, expected=arg_exp, record=record)
            riv, _ = self._eval_expr(d["rhs"], env, expected=arg_exp, record=record)
            if op in _ARITH_TO_CORE and eff.is_int():
                tb = rust_type_bounds(eff.kind)
                if tb is not None and liv is not None and riv is not None:
                    r_lo, r_hi = core._range(_ARITH_TO_CORE[op], liv, riv)
                    safe = _fits(eff.kind, r_lo, r_hi)
                    if record:
                        self._record_verdict(id(e), safe)
                    return ((r_lo, r_hi) if safe else tb), eff
                if record:
                    self._record_verdict(id(e), False)
                return tb, eff
            if eff.is_int() and op in ("/", "%", "<<", ">>", "&", "|", "^"):
                return rust_type_bounds(eff.kind), eff
            return None, Ty("bool") if op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||") else TY_UNKNOWN

        if k == "assign":
            op = d["op"]
            lhs, rhs = d["lhs"], d["rhs"]
            if lhs.kind == "path" and "::" not in lhs.data["name"]:
                vname = lhs.data["name"]
                entry = env.lookup(vname)
                lty = entry[0] if entry is not None else TY_UNKNOWN
                liv = entry[1] if entry is not None else None
                riv, _ = self._eval_expr(rhs, env, expected=lty if lty.is_int() else None, record=record)
                if op == "=":
                    if lty.is_int():
                        tb = rust_type_bounds(lty.kind)
                        new_iv = riv if (riv is not None and tb is not None and tb[0] <= riv[0] <= riv[1] <= tb[1]) else tb
                        env.update(vname, new_iv)
                        return new_iv, lty
                    return None, lty
                base_op = op[:-1]
                if base_op in _ARITH_TO_CORE and lty.is_int():
                    tb = rust_type_bounds(lty.kind)
                    if tb is not None and liv is not None and riv is not None:
                        r_lo, r_hi = core._range(_ARITH_TO_CORE[base_op], liv, riv)
                        safe = _fits(lty.kind, r_lo, r_hi)
                        if record:
                            self._record_verdict(id(e), safe)
                        new_iv = (r_lo, r_hi) if safe else tb
                        env.update(vname, new_iv)
                        return new_iv, lty
                    if record:
                        self._record_verdict(id(e), False)
                    env.widen_var(vname)
                    return tb, lty
                env.widen_var(vname)
                return None, lty
            # Indexed or field assignment: evaluate subexpressions conservatively.
            self._eval_expr(lhs, env, record=record)
            self._eval_expr(rhs, env, record=record)
            return None, TY_UNKNOWN

        if k == "if":
            cond = d["cond"]
            self._eval_expr(cond, env, record=record)
            then_env = env.clone()
            else_env = env.clone()
            then_reach = then_env.refine(_extract_guards(cond, True, self.const_env))
            else_reach = else_env.refine(_extract_guards(cond, False, self.const_env))
            # Even if a branch looks dead, do not falsely prove ops inside unreachable code;
            # evaluate with pre-if env if refinement collapsed to empty.
            if not then_reach:
                then_env = env.clone()
            if not else_reach:
                else_env = env.clone()
            t_iv, t_ty = self._eval_block(d["then"], then_env, expected=expected)
            el = d["else"]
            if el is not None:
                if el.kind == "block":
                    e_iv, e_ty = self._eval_block(el.data["block"], else_env, expected=expected)
                else:
                    e_iv, e_ty = self._eval_expr(el, else_env, expected=expected, record=record)
                merged = _Env.join(then_env, else_env)
                env.scopes = merged.scopes
                if t_ty.is_int() and t_iv is not None and e_iv is not None:
                    return intervals.join([t_iv, e_iv]), t_ty
                return (rust_type_bounds(t_ty.kind) if t_ty.is_int() else None), t_ty
            # No else branch: if `then` unconditionally exits, post-if inherits `else_env`.
            if _block_always_exits(d["then"]) and else_reach:
                env.scopes = else_env.scopes
            else:
                merged = _Env.join(then_env, else_env)
                env.scopes = merged.scopes
            return None, TY_UNKNOWN

        if k == "for":
            return self._eval_for(e, env, record=record)

        if k == "while":
            mutated: set[str] = set()
            mut_refs: set[str] = set()
            assigns: list[Expr] = []
            _collect_mutated_in_block(d["body"], mutated, mut_refs, assigns)
            for v in mutated:
                env.widen_var(v)
            self._eval_expr(d["cond"], env, record=record)
            body_env = env.clone()
            if not body_env.refine(_extract_guards(d["cond"], True, self.const_env)):
                body_env = env.clone()
            self._eval_block(d["body"], body_env)
            for v in mutated:
                env.widen_var(v)
            return None, TY_UNKNOWN

        if k in ("while_let", "loop"):
            mutated = set()
            mut_refs = set()
            assigns = []
            _collect_mutated_in_block(d["body"], mutated, mut_refs, assigns)
            for v in mutated:
                env.widen_var(v)
            if k == "while_let":
                self._eval_expr(d["scrut"], env, record=record)
            self._eval_block(d["body"], env.clone())
            for v in mutated:
                env.widen_var(v)
            return None, TY_UNKNOWN

        if k == "if_let":
            self._eval_expr(d["scrut"], env, record=record)
            then_env = env.clone()
            self._eval_block(d["then"], then_env)
            else_env = env.clone()
            if d["else"] is not None:
                el = d["else"]
                if el.kind == "block":
                    self._eval_block(el.data["block"], else_env)
                else:
                    self._eval_expr(el, else_env, record=record)
            env.scopes = _Env.join(then_env, else_env).scopes
            return None, TY_UNKNOWN

        if k == "match":
            scrut = d["scrut"]
            self._eval_expr(scrut, env, record=record)
            scrut_var = scrut.data["name"] if (scrut.kind == "path" and "::" not in scrut.data["name"]) else None
            arm_envs: list[_Env] = []
            arm_ivs: list[tuple[int, int] | None] = []
            arm_ty: Ty = TY_UNKNOWN
            for arm in d["arms"]:
                aenv = env.clone()
                if scrut_var is not None:
                    self._refine_match_pattern(scrut_var, arm.pattern, aenv)
                if arm.guard is not None:
                    self._eval_expr(arm.guard, aenv, record=record)
                    aenv.refine(_extract_guards(arm.guard, True, self.const_env))
                if arm.body.kind == "block":
                    aiv, aty = self._eval_block(arm.body.data["block"], aenv, expected=expected)
                else:
                    aiv, aty = self._eval_expr(arm.body, aenv, expected=expected, record=record)
                arm_envs.append(aenv)
                arm_ivs.append(aiv)
                if aty.is_int():
                    arm_ty = aty
            if arm_envs:
                merged = arm_envs[0]
                for other in arm_envs[1:]:
                    merged = _Env.join(merged, other)
                env.scopes = merged.scopes
            if arm_ty.is_int() and arm_ivs and all(iv is not None for iv in arm_ivs):
                return intervals.join([iv for iv in arm_ivs if iv is not None]), arm_ty
            return (rust_type_bounds(arm_ty.kind) if arm_ty.is_int() else None), arm_ty

        if k == "block":
            return self._eval_block(d["block"], env, expected=expected)

        if k == "return":
            if d.get("value") is not None:
                self._eval_expr(d["value"], env, record=record)
            return None, TY_UNKNOWN

        if k == "call":
            for a in d.get("args") or ():
                self._eval_expr(a, env, record=record)
            ret_ty = self._infer_ty(e, env)
            return (rust_type_bounds(ret_ty.kind) if ret_ty.is_int() else None), ret_ty

        if k == "method":
            # Wrapping/saturating/checked methods are method calls, never binops -> never elided.
            self._eval_expr(d["obj"], env, record=record)
            for a in d.get("args") or ():
                self._eval_expr(a, env, record=record)
            return None, TY_UNKNOWN

        if k == "macro":
            for a in d.get("args") or ():
                if isinstance(a, Expr):
                    self._eval_expr(a, env, record=record)
            return None, TY_UNKNOWN

        # Generic traversal for remaining expression kinds (index, field, array, struct_lit, etc.)
        for key in ("expr", "obj", "index", "value", "count", "base"):
            v = d.get(key)
            if isinstance(v, Expr):
                self._eval_expr(v, env, record=record)
        for key in ("args", "elems"):
            for item in d.get(key) or ():
                if isinstance(item, Expr):
                    self._eval_expr(item, env, record=record)
        if k == "struct_lit":
            for _, fv in d.get("fields") or ():
                if isinstance(fv, Expr):
                    self._eval_expr(fv, env, record=record)
        return None, TY_UNKNOWN

    def _refine_match_pattern(self, var_name: str, pat: Pattern, env: _Env) -> None:
        entry = env.lookup(var_name)
        if entry is None or not entry[0].is_int():
            return
        if pat.kind == "lit" and isinstance(pat.value, int) and not isinstance(pat.value, bool):
            env.update(var_name, (pat.value, pat.value))
        elif pat.kind == "range" and isinstance(pat.value, int) and isinstance(pat.end, int):
            hi = pat.end if pat.inclusive else pat.end - 1
            if pat.value <= hi:
                env.update(var_name, (pat.value, hi))
        elif pat.kind == "or" and pat.sub:
            ivs: list[tuple[int, int]] = []
            for sub in pat.sub:
                if sub.kind == "lit" and isinstance(sub.value, int) and not isinstance(sub.value, bool):
                    ivs.append((sub.value, sub.value))
                elif sub.kind == "range" and isinstance(sub.value, int) and isinstance(sub.end, int):
                    hi = sub.end if sub.inclusive else sub.end - 1
                    if sub.value <= hi:
                        ivs.append((sub.value, hi))
                else:
                    return
            if ivs:
                env.update(var_name, intervals.join(ivs))

    def _eval_for(self, e: Expr, env: _Env, *, record: bool) -> tuple[tuple[int, int] | None, Ty]:
        d = e.data
        it: Expr = d["iter"]
        pat: Pattern = d["pattern"]
        body: Block = d["body"]

        mutated: set[str] = set()
        mut_refs: set[str] = set()
        assigns: list[Expr] = []
        nested_loop_mutated: set[str] = set()
        _collect_mutated_in_block(body, mutated, mut_refs, assigns, nested_loop_mutated)

        loop_var = pat.name if (pat.kind == "ident" and pat.name and pat.name != "_") else None
        loop_iv: tuple[int, int] | None = None
        loop_ty = TY_I64
        max_trips: int | None = None

        if it.kind == "range":
            start_e, end_e = it.data.get("start"), it.data.get("end")
            s_iv, s_ty = self._eval_expr(start_e, env, expected=TY_I64, record=record) if start_e else ((0, 0), TY_I64)
            e_iv, e_ty = self._eval_expr(end_e, env, expected=TY_I64, record=record) if end_e else (None, TY_I64)
            for bound, ty in ((end_e, e_ty), (start_e, s_ty)):  # the same rule as the emitters' _range_ty
                if bound is not None and not (bound.kind == "int" and not bound.data.get("suffix")):
                    loop_ty = ty
                    break
            if s_iv is not None and e_iv is not None:
                hi = e_iv[1] if it.data.get("inclusive") else e_iv[1] - 1
                if s_iv[0] <= hi:
                    loop_iv = (s_iv[0], hi)
                    max_trips = hi - s_iv[0] + 1
                else:
                    max_trips = 0
        else:
            self._eval_expr(it, env, record=record)

        # Build sound loop-invariant environment for body evaluation.
        body_env = env.clone()
        body_env.push()
        if loop_var is not None:
            if it.kind == "range":
                if not loop_ty.is_int():
                    body_env.bind(loop_var, TY_UNKNOWN, None)
                elif loop_iv is not None and loop_var not in mutated:
                    body_env.bind(loop_var, loop_ty, loop_iv)
                else:
                    body_env.bind(loop_var, loop_ty, rust_type_bounds(loop_ty.kind))
            else:
                body_env.bind(loop_var, TY_UNKNOWN, None)

        # Compute sound symbolic bounds for simple additive loop accumulators when
        # max_trips is finite and known; widen all other mutated variables to top.
        post_bounds: dict[str, tuple[int, int]] = {}
        assigns_by_var: dict[str, list[Expr]] = {}
        for a in assigns:
            lhs = a.data["lhs"]
            if lhs.kind == "path" and "::" not in lhs.data["name"]:
                assigns_by_var.setdefault(lhs.data["name"], []).append(a)

        for v in mutated:
            if v == loop_var:
                continue
            entry = env.lookup(v)
            if entry is None or not entry[0].is_int():
                body_env.widen_var(v)
                continue
            v_ty, pre_iv = entry
            tb = rust_type_bounds(v_ty.kind)
            v_assigns = assigns_by_var.get(v, [])
            if (
                max_trips is not None
                and max_trips >= 0
                and pre_iv is not None
                and tb is not None
                and v not in mut_refs
                and v not in nested_loop_mutated
                and len(v_assigns) == 1
                and v_assigns[0].data["op"] in ("+=", "-=")
            ):
                upd = v_assigns[0]
                rhs = upd.data["rhs"]
                if not _expr_reads_any(rhs, mutated):
                    # Probe rhs range without recording verdicts yet.
                    probe_env = body_env.clone()
                    for mv in mutated:
                        probe_env.widen_var(mv)
                    d_iv, _ = self._eval_expr(rhs, probe_env, expected=v_ty, record=False)
                    if d_iv is not None:
                        step_lo, step_hi = (d_iv[0], d_iv[1]) if upd.data["op"] == "+=" else (-d_iv[1], -d_iv[0])
                        # Sound bound across 0..=max_trips iterations before and after the update.
                        inv_lo = pre_iv[0] + min(0, step_lo * max_trips)
                        inv_hi = pre_iv[1] + max(0, step_hi * max_trips)
                        if _fits(v_ty.kind, inv_lo, inv_hi):
                            body_env.update(v, (inv_lo, inv_hi))
                            post_bounds[v] = (inv_lo, inv_hi)
                            continue
            body_env.widen_var(v)

        self._eval_block(body, body_env)
        body_env.pop()

        for v in mutated:
            if v in post_bounds:
                env.update(v, post_bounds[v])
            else:
                env.widen_var(v)
        return None, TY_UNKNOWN


def analyze_rust_intervals(program: Program) -> dict[str, set[int]]:
    """Return ``{fn_key: set_of_expr_ids}`` of provably non-overflowing integer ops."""
    const_env: dict[str, tuple[Ty, tuple[int, int]]] = {}
    for c in program.consts:
        cty = program.resolve_ty(c.ty)
        if cty.is_int():
            val = _const_int_expr(c.value, const_env)
            if val is not None:
                const_env[c.name] = (cty, (val, val))

    result: dict[str, set[int]] = {}
    for fname, fn in program.functions.items():
        if "::" not in fname and fn.body is not None:
            analyzer = _FnIntervalAnalyzer(program, const_env)
            result[fname] = analyzer.analyze_fn(fn)
    for (tname, mname), fn in program.methods.items():
        if fn.body is not None:
            analyzer = _FnIntervalAnalyzer(program, const_env)
            result[f"{tname}::{mname}"] = analyzer.analyze_fn(fn)
    return result


__all__ = ["analyze_rust_intervals", "rust_type_bounds"]
