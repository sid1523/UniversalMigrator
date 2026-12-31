"""Z3-validated e-graph expression simplifier for Stage-2 target polish.

Wires ``compiler_pipeline.egraph``, ``compiler_pipeline.ruler``,
``compiler_pipeline.rewrite``, and ``compiler_pipeline.smt`` into a sound,
fail-closed expression simplifier for generated target code.

Soundness contract:
- Never modifies expressions containing function calls, attribute/subscript
  accesses, assignments, volatile variables, division/modulo, or unknown/non-
  integer types.
- Every candidate simplification produced by ``EGraph.saturate()`` + cost-guided
  extraction is validated via ``compiler_pipeline.smt.verify(..., prove_defined=True)``
  under the exact integer width and overflow profile of the target language.
- If Z3 returns ``counterexample``, ``unknown``, ``unsupported``, or ``error``,
  the rewrite is rejected (fail-closed).
- If Z3 is unavailable (not installed), rewrites fail closed when
  ``require_smt=True``; otherwise only a minimal set of total algebraic
  identities from ``egraph.py`` (that cannot alter overflow or UB) is permitted.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import re
from typing import Any

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.egraph import EGraph, load_ruler_rules
from compiler_pipeline.java_csharp.idiomatic import _code_segments
from compiler_pipeline.rewrite import size as expr_size
from compiler_pipeline.smt import find_z3_library, verify as smt_verify

_MASK_TO_WIDTH: dict[int, int] = {
    0xFF: 8,
    0xFFFF: 16,
    0xFFFFFFFF: 32,
    0xFFFFFFFFFFFFFFFF: 64,
}
_HEX_MASK_VALUES: frozenset[int] = frozenset(_MASK_TO_WIDTH)

_PY_BINOP_KIND: dict[type[ast.operator], str] = {
    ast.Add: "add",
    ast.Sub: "sub",
    ast.Mult: "mul",
    ast.BitAnd: "and",
    ast.BitOr: "or",
    ast.BitXor: "xor",
}

_KIND_TO_OP: dict[str, str] = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "and": "&",
    "or": "|",
    "xor": "^",
}

_OP_PRECEDENCE: dict[str, int] = {
    "or": 1,
    "xor": 2,
    "and": 3,
    "add": 4,
    "sub": 4,
    "mul": 5,
    "cast": 6,
    "parameter": 7,
    "literal": 7,
}

_NON_INT_PY_TYPES: frozenset[str] = frozenset({
    "float",
    "str",
    "bytes",
    "bytearray",
    "bool",
    "list",
    "dict",
    "set",
    "frozenset",
    "tuple",
    "object",
    "Any",
    "None",
    "complex",
})

_BRACE_LANGS: frozenset[str] = frozenset({"c", "cpp", "rust", "csharp", "java"})


def _node_cost(node: Any) -> int:
    """Cost model preferring literals/parameters and simpler bitwise/additive ops."""
    if node.kind in ("literal", "parameter"):
        return 1
    if node.kind in ("add", "sub", "and", "or", "xor"):
        return 2
    if node.kind == "cast":
        return 2
    if node.kind == "mul":
        return 3
    return 4


def _expr_cost(expr: core.Expr) -> int:
    """Compute the same additive cost as ``_node_cost`` on a ``core.Expr`` tree."""
    return _node_cost(expr) + sum(_expr_cost(a) for a in expr.args)


def _builtin_mask_rules(typ: core.IntegerType) -> tuple[tuple[core.Expr, core.Expr], ...]:
    """Candidate mask/bitvector rules for ``EGraph.saturate`` (always SMT-verified)."""
    if typ.signed:
        return ()
    x = core.Expr("parameter", typ, value="_mx")
    all_ones = core.Expr("literal", typ, value=typ.hi)
    return (
        # x & ALL_ONES -> x (e.g., u32 & 0xFFFFFFFF -> u32)
        (core.Expr("and", typ, (x, all_ones)), x),
        # x | ALL_ONES -> ALL_ONES
        (core.Expr("or", typ, (x, all_ones)), all_ones),
        # (x ^ ALL_ONES) ^ ALL_ONES -> x  (double bitwise NOT)
        (core.Expr("xor", typ, (core.Expr("xor", typ, (x, all_ones)), all_ones)), x),
    )


def _builtin_signed_bitnot_rules(typ: core.IntegerType) -> tuple[tuple[core.Expr, core.Expr], ...]:
    """Candidate double bitwise-NOT rule ``(x ^ -1) ^ -1 -> x`` for signed types."""
    if not typ.signed:
        return ()
    x = core.Expr("parameter", typ, value="_sx")
    neg1 = core.Expr("literal", typ, value=-1)
    return (
        (core.Expr("xor", typ, (core.Expr("xor", typ, (x, neg1)), neg1)), x),
    )


def _builtin_double_cast_rules(typ: core.IntegerType) -> tuple[tuple[core.Expr, core.Expr], ...]:
    """Candidate idempotent cast rule ``cast<T>(cast<T>(x)) -> cast<T>(x)``."""
    x = core.Expr("parameter", typ, value="_cx")
    inner = core.Expr("cast", typ, (x,))
    return ((core.Expr("cast", typ, (inner,)), inner),)


def _is_sound_fallback_identity(before: core.Expr, after: core.Expr) -> bool:
    """Strictly conservative algebraic equivalence check used ONLY if Z3 is absent."""
    if before.type != after.type:
        return False
    if before == after:
        return True
    k = before.kind
    args = before.args
    if len(args) == 2:
        a, b = args
        # Additive/bitwise identities: x + 0, 0 + x, x - 0, x | 0, 0 | x, x ^ 0, 0 ^ x
        if k in ("add", "or", "xor") and a.kind == "literal" and a.value == 0 and after == b:
            return True
        if k in ("add", "sub", "or", "xor") and b.kind == "literal" and b.value == 0 and after == a:
            return True
        # Multiplicative identity: x * 1, 1 * x
        if k == "mul" and a.kind == "literal" and a.value == 1 and after == b:
            return True
        if k == "mul" and b.kind == "literal" and b.value == 1 and after == a:
            return True
        # Idempotence: x & x -> x, x | x -> x
        if k in ("and", "or") and a == b and after == a:
            return True
        # Self-cancellation: x - x -> 0, x ^ x -> 0
        if k in ("sub", "xor") and a == b and after.kind == "literal" and after.value == 0:
            return True
        # Zero absorption: x & 0 -> 0, 0 & x -> 0, x * 0 -> 0, 0 * x -> 0
        if k in ("and", "mul") and after.kind == "literal" and after.value == 0:
            if (a.kind == "literal" and a.value == 0) or (b.kind == "literal" and b.value == 0):
                return True
        # Redundant bitmask: (x & M) & M -> x & M
        if k == "and" and b.kind == "literal" and a.kind == "and" and len(a.args) == 2:
            if a.args[1] == b and after == a:
                return True
        # Full-width mask on unsigned: x & typ.hi -> x
        if k == "and" and not before.type.signed and b.kind == "literal" and b.value == before.type.hi and after == a:
            return True
        if k == "and" and not before.type.signed and a.kind == "literal" and a.value == before.type.hi and after == b:
            return True
        # Double bitwise NOT: (x ^ -1) ^ -1 -> x or (x ^ hi) ^ hi -> x
        all_ones = -1 if before.type.signed else before.type.hi
        if k == "xor" and b.kind == "literal" and b.value == all_ones:
            if a.kind == "xor" and len(a.args) == 2 and a.args[1].kind == "literal" and a.args[1].value == all_ones:
                if after == a.args[0]:
                    return True
    if k == "cast" and len(args) == 1 and args[0].kind == "cast" and args[0].type == before.type and after == args[0]:
        return True
    return False


def _classify_rewrite(before: core.Expr, after: core.Expr, *, used_ruler: bool) -> str:
    """Assign each accepted rewrite to a single disjoint reporting bucket."""
    if before.kind == "and":
        # Redundant mask: ((x & M) & M) -> x & M, or (x & hi) -> x
        if (
            (len(before.args) == 2 and before.args[1].kind == "literal" and before.args[1].value in _HEX_MASK_VALUES)
            or (len(before.args) == 2 and before.args[0].kind == "literal" and before.args[0].value in _HEX_MASK_VALUES)
        ):
            if after.kind in ("parameter", "and"):
                return "egraph_redundant_mask"
    if before.kind == "cast" and after.kind == "cast":
        return "egraph_double_op"
    if before.kind == "xor" and len(before.args) == 2 and before.args[0].kind == "xor":
        all_ones = -1 if before.type.signed else before.type.hi
        if (
            before.args[1].kind == "literal"
            and before.args[1].value == all_ones
            and before.args[0].args[1].kind == "literal"
            and before.args[0].args[1].value == all_ones
        ):
            return "egraph_double_op"
    if used_ruler and not _is_sound_fallback_identity(before, after):
        return "egraph_ruler"
    if _is_sound_fallback_identity(before, after):
        return "egraph_identity"
    return "egraph_ruler"


@dataclass
class _VerifyStats:
    smt_proved: int = 0
    fallback_proved: int = 0
    rejected: int = 0


def _saturate_and_verify(
    expr: core.Expr,
    params: tuple[core.Parameter, ...],
    profile: core.SemanticProfile,
    *,
    extra_rules: tuple[tuple[core.Expr, core.Expr], ...] = (),
    require_smt: bool = False,
    stats: _VerifyStats,
    budget: int = 48,
) -> tuple[core.Expr | None, str | None]:
    """Run ``EGraph.saturate()`` + cost-guided extraction + Z3 SMT validation.

    Returns ``(simplified_expr, category)`` if a strictly cheaper expression was
    proven equivalent, or ``(None, None)`` otherwise (fail-closed).
    """
    if expr_size(expr) <= 1 or expr_size(expr) > 128:
        return None, None

    # Validate IR up front; fail closed if expression violates the target profile contract.
    try:
        core.validate_ir(core.FunctionIR("egraph_cand", params, expr.type, expr, profile))
    except core.SemanticError:
        return None, None

    type_rules = (
        _builtin_mask_rules(expr.type)
        + _builtin_signed_bitnot_rules(expr.type)
        + _builtin_double_cast_rules(expr.type)
    )
    matching_ruler = tuple(
        pair for pair in extra_rules
        if pair[0].type == expr.type and pair[1].type == expr.type
    )
    all_rules = (*type_rules, *matching_ruler)

    graph = EGraph(expr)
    graph.saturate(extra_nodes=budget, rounds=16, extra_rules=all_rules)
    best = graph.extract(node_cost=_node_cost)

    if _expr_cost(best) >= _expr_cost(expr) or best == expr:
        return None, None

    evidence = smt_verify(expr, best, params, profile, prove_defined=True)
    status = evidence.get("status")
    if status == "equivalent":
        stats.smt_proved += 1
        return best, _classify_rewrite(expr, best, used_ruler=bool(matching_ruler))

    if status == "unavailable":
        if require_smt:
            stats.rejected += 1
            return None, None
        if _is_sound_fallback_identity(expr, best):
            stats.fallback_proved += 1
            return best, _classify_rewrite(expr, best, used_ruler=False)
        stats.rejected += 1
        return None, None

    # counterexample, unknown, unsupported, error -> fail closed!
    stats.rejected += 1
    return None, None


# ---------------------------------------------------------------------------
# Python AST Integer Type Analysis & Surgical Rewriting
# ---------------------------------------------------------------------------

def _is_int_constant(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int


def _annotation_name(ann: ast.AST | None) -> str | None:
    if ann is None:
        return None
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name):
        return ann.value.id
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        return ann.value.strip()
    return None


def _is_int_producing_expr(node: ast.AST, known_ints: set[str]) -> bool:
    """Return True if ``node`` is guaranteed to produce a Python ``int`` (not bool/float)."""
    if _is_int_constant(node):
        return True
    if isinstance(node, ast.Name):
        return node.id in known_ints
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Invert)):
        return _is_int_producing_expr(node.operand, known_ints)
    if isinstance(node, ast.BinOp) and type(node.op) in _PY_BINOP_KIND:
        # Bitwise AND with an integer mask on a pure Name produces an int if it succeeds.
        if isinstance(node.op, ast.BitAnd) and (
            (_is_int_constant(node.right) and node.right.value in _HEX_MASK_VALUES and isinstance(node.left, ast.Name))
            or (_is_int_constant(node.left) and node.left.value in _HEX_MASK_VALUES and isinstance(node.right, ast.Name))
        ):
            return True
        return _is_int_producing_expr(node.left, known_ints) and _is_int_producing_expr(node.right, known_ints)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("int", "len", "ord")
        and len(node.args) == 1
        and not node.keywords
    ):
        return True
    return False


def _collect_scope_int_vars(stmts: list[ast.stmt], seed_ints: set[str], poisoned: set[str]) -> set[str]:
    """Conservatively determine which local names in a scope are definitely ``int``.

    Any variable annotated with a non-int type or assigned a non-int/unknown
    expression anywhere in the scope is poisoned and excluded.
    """
    candidates: set[str] = set(seed_ints) - poisoned
    bad: set[str] = set(poisoned)

    def _walk_body(body: list[ast.stmt]) -> None:
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bad.add(st.name)
                continue
            if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                name = st.target.id
                ann = _annotation_name(st.annotation)
                if ann == "int":
                    if st.value is None or _is_int_producing_expr(st.value, candidates):
                        if name not in bad:
                            candidates.add(name)
                    else:
                        bad.add(name)
                        candidates.discard(name)
                else:
                    bad.add(name)
                    candidates.discard(name)
            elif isinstance(st, ast.Assign):
                for tgt in st.targets:
                    if isinstance(tgt, ast.Name):
                        name = tgt.id
                        if _is_int_producing_expr(st.value, candidates) and name not in bad:
                            candidates.add(name)
                        else:
                            bad.add(name)
                            candidates.discard(name)
                    else:
                        for sub in ast.walk(tgt):
                            if isinstance(sub, ast.Name):
                                bad.add(sub.id)
                                candidates.discard(sub.id)
            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                name = st.target.id
                if not (type(st.op) in _PY_BINOP_KIND and name in candidates and _is_int_producing_expr(st.value, candidates)):
                    bad.add(name)
                    candidates.discard(name)
            elif isinstance(st, ast.For):
                if (
                    isinstance(st.target, ast.Name)
                    and isinstance(st.iter, ast.Call)
                    and isinstance(st.iter.func, ast.Name)
                    and st.iter.func.id == "range"
                    and st.target.id not in bad
                ):
                    candidates.add(st.target.id)
                else:
                    for sub in ast.walk(st.target):
                        if isinstance(sub, ast.Name):
                            bad.add(sub.id)
                            candidates.discard(sub.id)
                _walk_body(st.body)
                _walk_body(st.orelse)
            elif isinstance(st, (ast.If, ast.While)):
                _walk_body(st.body)
                _walk_body(st.orelse)
            elif isinstance(st, ast.Try):
                _walk_body(st.body)
                _walk_body(st.orelse)
                _walk_body(st.finalbody)
                for h in st.handlers:
                    if h.name:
                        bad.add(h.name)
                        candidates.discard(h.name)
                    _walk_body(h.body)
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    if item.optional_vars is not None:
                        for sub in ast.walk(item.optional_vars):
                            if isinstance(sub, ast.Name):
                                bad.add(sub.id)
                                candidates.discard(sub.id)
                _walk_body(st.body)

    # Two fixed-point passes so later non-int assignments poison earlier ones.
    _walk_body(stmts)
    _walk_body(stmts)
    return candidates - bad


def _is_pure_py_expr(node: ast.AST) -> bool:
    """Reject any Python expression containing calls, attributes, subscripts, or control flow."""
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Call, ast.Attribute, ast.Subscript, ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr, ast.Lambda, ast.IfExp, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return False
    return True


def _safe_ir_param_name(name: str, used: dict[str, str], reverse: dict[str, str]) -> str:
    """Map an arbitrary source identifier to a valid ``scalar_ir.ident`` parameter name."""
    if name in used:
        return used[name]
    alias = f"v_{len(used)}"
    used[name] = alias
    reverse[alias] = name
    return alias


def _lift_py_masked_u(
    node: ast.AST,
    width: int,
    known_ints: set[str],
    name_map: dict[str, str],
    rev_map: dict[str, str],
    masked_names: set[str],
) -> core.Expr | None:
    """Lift a Python expression evaluated modulo ``2**width`` into unsigned ``core.Expr``."""
    typ = core.IntegerType(width, False)
    mask = (1 << width) - 1
    if _is_int_constant(node):
        val = node.value
        if 0 <= val <= mask:
            return core.Expr("literal", typ, value=val)
        # Negative literals or out-of-range constants inside modular ops wrap cleanly ONLY
        # when we stay strictly within [0, mask]; fail closed on ambiguous negative literals.
        return None
    if isinstance(node, ast.Name):
        # Allow bare variable inside an outer mask only if known int (not float/str/etc.).
        if node.id not in known_ints:
            return None
        alias = _safe_ir_param_name(node.id, name_map, rev_map)
        masked_names.add(alias)
        return core.Expr("parameter", typ, value=alias)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
        inner = _lift_py_masked_u(node.operand, width, known_ints, name_map, rev_map, masked_names)
        if inner is None:
            return None
        return core.Expr("xor", typ, (inner, core.Expr("literal", typ, value=mask)))
    if isinstance(node, ast.BinOp) and type(node.op) in _PY_BINOP_KIND:
        kind = _PY_BINOP_KIND[type(node.op)]
        # Recognize (x & mask) even if x is unannotated, as long as x is a pure Name!
        if kind == "and":
            if _is_int_constant(node.right) and node.right.value == mask and isinstance(node.left, ast.Name):
                alias = _safe_ir_param_name(node.left.id, name_map, rev_map)
                masked_names.add(alias)
                return core.Expr("parameter", typ, value=alias)
            if _is_int_constant(node.left) and node.left.value == mask and isinstance(node.right, ast.Name):
                alias = _safe_ir_param_name(node.right.id, name_map, rev_map)
                masked_names.add(alias)
                return core.Expr("parameter", typ, value=alias)
        lhs = _lift_py_masked_u(node.left, width, known_ints, name_map, rev_map, masked_names)
        rhs = _lift_py_masked_u(node.right, width, known_ints, name_map, rev_map, masked_names)
        if lhs is None or rhs is None:
            return None
        return core.Expr(kind, typ, (lhs, rhs))
    return None


def _lift_py_checked_int(
    node: ast.AST,
    typ: core.IntegerType,
    known_ints: set[str],
    name_map: dict[str, str],
    rev_map: dict[str, str],
) -> core.Expr | None:
    """Lift a pure known-``int`` Python expression into checked signed ``core.Expr``."""
    if _is_int_constant(node):
        val = node.value
        if typ.lo <= val <= typ.hi:
            return core.Expr("literal", typ, value=val)
        return None
    if isinstance(node, ast.Name):
        if node.id not in known_ints:
            return None
        alias = _safe_ir_param_name(node.id, name_map, rev_map)
        return core.Expr("parameter", typ, value=alias)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
        inner = _lift_py_checked_int(node.operand, typ, known_ints, name_map, rev_map)
        if inner is None:
            return None
        return core.Expr("xor", typ, (inner, core.Expr("literal", typ, value=-1)))
    if isinstance(node, ast.BinOp) and type(node.op) in _PY_BINOP_KIND:
        lhs = _lift_py_checked_int(node.left, typ, known_ints, name_map, rev_map)
        rhs = _lift_py_checked_int(node.right, typ, known_ints, name_map, rev_map)
        if lhs is None or rhs is None:
            return None
        return core.Expr(_PY_BINOP_KIND[type(node.op)], typ, (lhs, rhs))
    return None


def _format_int_literal(value: int, *, language: str, typ: core.IntegerType | None = None) -> str:
    if value in _HEX_MASK_VALUES:
        lit = f"0x{value:X}"
    else:
        lit = str(value)
    if language in ("c", "cpp") and typ is not None and not typ.signed:
        if typ.width == 64:
            return f"{lit}ULL"
        return f"{lit}U"
    return lit


def _stays_in_mask(expr: core.Expr) -> bool:
    """Whether the Python rendering of ``expr`` is already within the unsigned mask."""
    if expr.kind in ("literal", "parameter"):
        return True
    if expr.kind in ("and", "or", "xor") and len(expr.args) == 2:
        if expr.kind == "xor" and expr.args[1].kind == "literal" and expr.args[1].value == expr.type.hi:
            return False  # rendered as ``~x``, which is negative in Python
        within = [_stays_in_mask(a) for a in expr.args]
        return any(within) if expr.kind == "and" else all(within)
    return False


def _render_ir_expr(
    expr: core.Expr,
    rev_map: dict[str, str],
    *,
    language: str,
    masked_width: int | None = None,
    parent_prec: int = 0,
    is_right: bool = False,
) -> str:
    """Render a simplified ``core.Expr`` back to target language syntax."""
    if expr.kind == "literal":
        assert isinstance(expr.value, int)
        return _format_int_literal(expr.value, language=language, typ=expr.type)
    if expr.kind == "parameter":
        assert isinstance(expr.value, str)
        name = rev_map[expr.value]
        if masked_width is not None:
            mask_hex = f"0x{(1 << masked_width) - 1:X}"
            text = f"{name} & {mask_hex}"
            return f"({text})" if parent_prec > _OP_PRECEDENCE["and"] or (is_right and parent_prec == _OP_PRECEDENCE["and"]) else text
        return name
    if expr.kind == "xor" and len(expr.args) == 2 and expr.args[1].kind == "literal":
        all_ones = -1 if expr.type.signed else expr.type.hi
        if expr.args[1].value == all_ones:
            inner = _render_ir_expr(
                expr.args[0],
                rev_map,
                language=language,
                masked_width=masked_width,
                parent_prec=6,
            )
            op_not = "!" if language == "rust" else "~"
            if masked_width is not None and parent_prec == 0:
                return f"{op_not}{inner} & 0x{(1 << masked_width) - 1:X}"
            return f"{op_not}{inner}"
    if expr.kind in _KIND_TO_OP and len(expr.args) == 2:
        prec = _OP_PRECEDENCE[expr.kind]
        lhs = _render_ir_expr(
            expr.args[0],
            rev_map,
            language=language,
            masked_width=masked_width,
            parent_prec=prec,
            is_right=False,
        )
        rhs = _render_ir_expr(
            expr.args[1],
            rev_map,
            language=language,
            masked_width=masked_width,
            parent_prec=prec,
            is_right=True,
        )
        text = f"{lhs} {_KIND_TO_OP[expr.kind]} {rhs}"
        if masked_width is not None and parent_prec == 0:
            # Re-wrap whatever can leave the outer bitmask so Python semantics match u<W>.
            if not _stays_in_mask(expr):
                mask_hex = f"0x{(1 << masked_width) - 1:X}"
                return f"({text}) & {mask_hex}"
        if prec < parent_prec or (is_right and prec == parent_prec and expr.kind in ("sub",)):
            return f"({text})"
        return text
    raise ValueError(f"cannot render IR kind {expr.kind!r}")


def _build_line_offsets(source: str) -> tuple[list[str], list[int]]:
    lines = source.splitlines(keepends=True)
    starts: list[int] = []
    pos = 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln)
    return lines, starts


def _node_char_span(lines: list[str], starts: list[int], node: ast.AST) -> tuple[int, int] | None:
    lineno = getattr(node, "lineno", None)
    col = getattr(node, "col_offset", None)
    end_lineno = getattr(node, "end_lineno", None)
    end_col = getattr(node, "end_col_offset", None)
    if None in (lineno, col, end_lineno, end_col):
        return None
    if lineno < 1 or end_lineno < 1 or lineno > len(lines) or end_lineno > len(lines):
        return None
    s_char = len(lines[lineno - 1].encode("utf-8")[:col].decode("utf-8"))
    e_char = len(lines[end_lineno - 1].encode("utf-8")[:end_col].decode("utf-8"))
    return starts[lineno - 1] + s_char, starts[end_lineno - 1] + e_char


def _try_simplify_py_expr(
    node: ast.expr,
    known_ints: set[str],
    extra_rules: tuple[tuple[core.Expr, core.Expr], ...],
    *,
    require_smt: bool,
    stats: _VerifyStats,
) -> tuple[str | None, str | None]:
    """Attempt to simplify a single Python expression node with Z3 validation."""
    # 1. Double negation `-(-x)` on a known pure int.
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.UnaryOp)
        and isinstance(node.operand.op, ast.USub)
        and _is_pure_py_expr(node.operand.operand)
        and _is_int_producing_expr(node.operand.operand, known_ints)
    ):
        inner = node.operand.operand
        if isinstance(inner, ast.Name) and inner.id in known_ints:
            # Verify 0 - (0 - x) == x in wrapping u64 / arbitrary-precision integers.
            # Python ints have no fixed-width INT_MIN overflow, so `-(-x) == x` is total.
            u64 = core.IntegerType(64, False)
            p_wrap = core.SemanticProfile("rust", rust_overflow_checks=False, rust_panic="abort")
            px = core.Expr("parameter", u64, value="v_0")
            z = core.Expr("literal", u64, value=0)
            before_ir = core.Expr("sub", u64, (z, core.Expr("sub", u64, (z, px))))
            ev = smt_verify(before_ir, px, (core.Parameter("v_0", u64),), p_wrap, prove_defined=True)
            if ev["status"] == "equivalent":
                stats.smt_proved += 1
                return inner.id, "egraph_double_op"
            if ev["status"] == "unavailable" and not require_smt:
                stats.fallback_proved += 1
                return inner.id, "egraph_double_op"
            stats.rejected += 1
            return None, None

    # 2. Redundant double int() cast: `int(int(x))` on a pure known-int expression.
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "int"
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.Call)
        and isinstance(node.args[0].func, ast.Name)
        and node.args[0].func.id == "int"
        and len(node.args[0].args) == 1
        and not node.args[0].keywords
        and _is_pure_py_expr(node.args[0].args[0])
        and _is_int_producing_expr(node.args[0].args[0], known_ints)
    ):
        i64 = core.IntegerType(64, True)
        p_chk = core.SemanticProfile("rust", rust_overflow_checks=True, rust_panic="abort")
        px = core.Expr("parameter", i64, value="v_0")
        c1 = core.Expr("cast", i64, (px,))
        c2 = core.Expr("cast", i64, (c1,))
        ev = smt_verify(c2, c1, (core.Parameter("v_0", i64),), p_chk, prove_defined=True)
        if ev["status"] == "equivalent":
            stats.smt_proved += 1
            return ast.unparse(node.args[0]), "egraph_double_op"
        if ev["status"] == "unavailable" and not require_smt:
            stats.fallback_proved += 1
            return ast.unparse(node.args[0]), "egraph_double_op"
        stats.rejected += 1
        return None, None

    # All remaining e-graph simplifications require a completely pure expression (no calls/attrs/subscripts).
    if not _is_pure_py_expr(node):
        return None, None

    # 3. Masked fixed-width unsigned expression: `(<expr>) & 0xFFFFFFFF` (or 0xFF, 0xFFFF, 0xFFFFFFFFFFFFFFFF).
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
        mask_val: int | None = None
        inner_node: ast.expr | None = None
        if _is_int_constant(node.right) and node.right.value in _MASK_TO_WIDTH:
            mask_val = node.right.value
            inner_node = node.left
        elif _is_int_constant(node.left) and node.left.value in _MASK_TO_WIDTH:
            mask_val = node.left.value
            inner_node = node.right

        if mask_val is not None and inner_node is not None:
            width = _MASK_TO_WIDTH[mask_val]
            typ = core.IntegerType(width, False)
            name_map: dict[str, str] = {}
            rev_map: dict[str, str] = {}
            masked_names: set[str] = set()
            # Keep the outer `& mask` explicit inside the IR when the inner is already masked
            # so `((x & M) & M)` lifts as `and(v_0, M)` -> simplifies to `v_0` -> renders `x & M`!
            lifted_inner = _lift_py_masked_u(inner_node, width, known_ints, name_map, rev_map, masked_names)
            if lifted_inner is not None and name_map:
                # Special case: if inner_node is just `x` (a bare known int), then `x & M` is already minimal.
                if isinstance(inner_node, ast.Name):
                    return None, None
                outer_ir = core.Expr("and", typ, (lifted_inner, core.Expr("literal", typ, value=mask_val)))
                params = tuple(core.Parameter(alias, typ) for alias in sorted(rev_map))
                profile = core.SemanticProfile("rust", rust_overflow_checks=False, rust_panic="abort")
                best, cat = _saturate_and_verify(
                    outer_ir,
                    params,
                    profile,
                    extra_rules=extra_rules,
                    require_smt=require_smt,
                    stats=stats,
                )
                if best is not None and cat is not None:
                    rendered = _render_ir_expr(best, rev_map, language="python", masked_width=width)
                    # Only accept if the rendered Python expression is actually simpler/shorter.
                    if len(rendered) < len(ast.unparse(node)):
                        return rendered, cat

    # 4. General pure known-int Python expression (checked non-wrapping i64/i128 profile).
    # Note: Using checked overflow ensures wrap-around bitvector rules cannot corrupt unbounded Python ints!
    if isinstance(node, (ast.BinOp, ast.UnaryOp)):
        # Pick i64 unless a literal requires i128.
        needs_128 = any(
            _is_int_constant(sub) and not (-(1 << 63) <= sub.value <= (1 << 63) - 1)
            for sub in ast.walk(node)
        )
        typ = core.IntegerType(128 if needs_128 else 64, True)
        name_map = {}
        rev_map = {}
        lifted = _lift_py_checked_int(node, typ, known_ints, name_map, rev_map)
        if lifted is not None and expr_size(lifted) >= 3:
            params = tuple(core.Parameter(alias, typ) for alias in sorted(rev_map))
            profile = core.SemanticProfile("rust", rust_overflow_checks=True, rust_panic="abort")
            best, cat = _saturate_and_verify(
                lifted,
                params,
                profile,
                extra_rules=extra_rules,
                require_smt=require_smt,
                stats=stats,
            )
            if best is not None and cat is not None:
                rendered = _render_ir_expr(best, rev_map, language="python")
                return rendered, cat

    return None, None


def _polish_python_expressions(
    source: str,
    extra_rules: tuple[tuple[core.Expr, core.Expr], ...],
    *,
    require_smt: bool,
) -> tuple[str, dict[str, int], _VerifyStats]:
    counts: dict[str, int] = {
        "egraph_redundant_mask": 0,
        "egraph_identity": 0,
        "egraph_double_op": 0,
        "egraph_ruler": 0,
    }
    stats = _VerifyStats()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, counts, stats

    lines, starts = _build_line_offsets(source)
    replacements: list[tuple[int, int, str, str]] = []

    def _visit_expr(node: ast.expr, known_ints: set[str], parent: ast.AST | None) -> None:
        rendered, cat = _try_simplify_py_expr(
            node,
            known_ints,
            extra_rules,
            require_smt=require_smt,
            stats=stats,
        )
        if rendered is not None and cat is not None:
            span = _node_char_span(lines, starts, node)
            if span is not None:
                s_idx, e_idx = span
                rep = rendered
                # Preserve safe precedence if replacement is compound and inside an operator parent.
                if isinstance(parent, (ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.Attribute)):
                    if not (rep.isidentifier() or rep.isdigit() or (rep.startswith("0x") and all(c in "0123456789abcdefABCDEF" for c in rep[2:]))):
                        if not (rep.startswith("(") and rep.endswith(")")):
                            rep = f"({rep})"
                if rep != source[s_idx:e_idx]:
                    replacements.append((s_idx, e_idx, rep, cat))
                    return
        # Recurse into child expressions when outer expression was not replaced.
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                _visit_expr(child, known_ints, node)

    def _visit_block(stmts: list[ast.stmt], seed_ints: set[str], poisoned: set[str]) -> None:
        known_ints = _collect_scope_int_vars(stmts, seed_ints, poisoned)
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_ints: set[str] = set()
                fn_bad: set[str] = set()
                all_args = [
                    *st.args.posonlyargs,
                    *st.args.args,
                    *st.args.kwonlyargs,
                ]
                if st.args.vararg:
                    fn_bad.add(st.args.vararg.arg)
                if st.args.kwarg:
                    fn_bad.add(st.args.kwarg.arg)
                for arg in all_args:
                    ann = _annotation_name(arg.annotation)
                    if ann == "int":
                        fn_ints.add(arg.arg)
                    else:
                        fn_bad.add(arg.arg)
                _visit_block(st.body, fn_ints, fn_bad)
            elif isinstance(st, ast.ClassDef):
                _visit_block(st.body, set(), set())
            else:
                for field, value in ast.iter_fields(st):
                    if field in ("body", "orelse", "finalbody") and isinstance(value, list):
                        _visit_block(value, known_ints, poisoned)
                    elif field == "handlers" and isinstance(value, list):
                        for h in value:
                            h_bad = set(poisoned)
                            if h.name:
                                h_bad.add(h.name)
                            _visit_block(h.body, known_ints, h_bad)
                    elif isinstance(value, ast.expr):
                        # Never rewrite assignment targets.
                        if isinstance(st, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and field in ("target", "targets", "annotation"):
                            continue
                        _visit_expr(value, known_ints, st)
                    elif isinstance(value, list):
                        for item in value:
                            if isinstance(item, ast.expr):
                                if isinstance(st, ast.Assign) and field == "targets":
                                    continue
                                _visit_expr(item, known_ints, st)

    _visit_block(tree.body, set(), set())
    if not replacements:
        return source, counts, stats

    # Filter any accidental overlapping spans and apply from right to left.
    replacements.sort(key=lambda r: (r[0], -r[1]))
    non_overlapping: list[tuple[int, int, str, str]] = []
    last_end = -1
    for item in replacements:
        if item[0] >= last_end:
            non_overlapping.append(item)
            last_end = item[1]

    out = source
    for s_idx, e_idx, rep, _cat in reversed(non_overlapping):
        out = out[:s_idx] + rep + out[e_idx:]

    # Final fail-closed syntax gate.
    try:
        compile(out, "<egraph-polish>", "exec")
    except SyntaxError:
        return source, {k: 0 for k in counts}, stats

    for _s, _e, _r, cat in non_overlapping:
        counts[cat] = counts.get(cat, 0) + 1
    return out, counts, stats


# ---------------------------------------------------------------------------
# Brace-Language (C / C++ / Rust / C# / Java) Safe Integer Expression Simplifier
# ---------------------------------------------------------------------------

_C_INT_TYPES: dict[str, core.IntegerType] = {
    "uint32_t": core.IntegerType(32, False),
    "int32_t": core.IntegerType(32, True),
    "uint64_t": core.IntegerType(64, False),
    "int64_t": core.IntegerType(64, True),
    "unsigned int": core.IntegerType(32, False),
    "unsigned": core.IntegerType(32, False),
    "int": core.IntegerType(32, True),
    "unsigned long long": core.IntegerType(64, False),
    "long long": core.IntegerType(64, True),
}

_RUST_INT_TYPES: dict[str, core.IntegerType] = {
    "u8": core.IntegerType(8, False),
    "u16": core.IntegerType(16, False),
    "u32": core.IntegerType(32, False),
    "u64": core.IntegerType(64, False),
    "u128": core.IntegerType(128, False),
    "i8": core.IntegerType(8, True),
    "i16": core.IntegerType(16, True),
    "i32": core.IntegerType(32, True),
    "i64": core.IntegerType(64, True),
    "i128": core.IntegerType(128, True),
}

_CSHARP_INT_TYPES: dict[str, core.IntegerType] = {
    "int": core.IntegerType(32, True),
    "uint": core.IntegerType(32, False),
    "long": core.IntegerType(64, True),
    "ulong": core.IntegerType(64, False),
}

_JAVA_INT_TYPES: dict[str, core.IntegerType] = {
    "int": core.IntegerType(32, True),
    "long": core.IntegerType(64, True),
}

_TOKEN_RE = re.compile(
    r"\s*(?:"
    r"(?P<hex>0[xX][0-9a-fA-F]+(?:[uUlL]{1,3}|[iu](?:8|16|32|64|128))?)"
    r"|(?P<dec>[0-9]+(?:[uUlL]{1,3}|[iu](?:8|16|32|64|128))?)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<op2><<|>>|&&|\|\||==|!=|<=|>=|\+\+|--|->|::|\+=|-=|\*=|/=)"
    r"|(?P<op1>[+\-*&|^~()])"
    r"|(?P<bad>.)"
    r")"
)


def _brace_profile(language: str, source: str) -> core.SemanticProfile:
    if language == "c":
        return core.SemanticProfile("c", abi="LP64", signed_wrap=False)
    if language == "cpp":
        return core.SemanticProfile("cpp", abi="LP64", signed_wrap=False)
    if language == "rust":
        return core.SemanticProfile("rust", rust_overflow_checks=True, rust_panic="abort")
    if language == "csharp":
        checked = bool(re.search(r"\bchecked\b", source))
        return core.SemanticProfile("rust", rust_overflow_checks=checked, rust_panic="abort")
    # Java fixed-width signed arithmetic is wrapping.
    return core.SemanticProfile("rust", rust_overflow_checks=False, rust_panic="abort")


def _type_table(language: str) -> dict[str, core.IntegerType]:
    if language in ("c", "cpp"):
        return _C_INT_TYPES
    if language == "rust":
        return _RUST_INT_TYPES
    if language == "csharp":
        return _CSHARP_INT_TYPES
    return _JAVA_INT_TYPES


def _collect_brace_var_types(code_only: str, language: str) -> dict[str, core.IntegerType]:
    """Conservatively collect unambiguous, non-volatile local integer variable types."""
    table = _type_table(language)
    found: dict[str, core.IntegerType] = {}
    poisoned: set[str] = set()

    def record(name: str, typ: core.IntegerType | None) -> None:
        if typ is None:
            poisoned.add(name)
            found.pop(name, None)
            return
        if name in poisoned:
            return
        prev = found.get(name)
        if prev is not None and prev != typ:
            poisoned.add(name)
            found.pop(name, None)
        else:
            found[name] = typ

    if language == "rust":
        # `let [mut] x: u32 = ...` and `x: u32` parameters
        for m in re.finditer(r"\b(?:let\s+(?:mut\s+)?|mut\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(&?\s*(?:mut\s+)?)?([A-Za-z_][A-Za-z0-9_]*)\b", code_only):
            name, ref_part, raw_ty = m.group(1), m.group(2), m.group(3)
            if ref_part and "&" in ref_part:
                record(name, None)
            else:
                record(name, table.get(raw_ty))
    else:
        # Reject any volatile/pointer/array declarations explicitly.
        for m in re.finditer(r"\bvolatile\b[^;\){]*", code_only):
            for name in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", m.group(0)):
                record(name, None)
        # Match `<type> <ident>` in params and declarations, rejecting pointers/arrays (`*`, `[`).
        type_alt = "|".join(sorted((re.escape(k) for k in table), key=len, reverse=True))
        decl_re = re.compile(
            rf"(?<![A-Za-z0-9_])(?:const\s+)?(?P<vol>volatile\s+)?(?P<ty>{type_alt})\s+(?P<ptr>\*+)?\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?P<after>[=;,)\[])"
        )
        for m in decl_re.finditer(code_only):
            name = m.group("name")
            if m.group("vol") or m.group("ptr") or m.group("after") == "[":
                record(name, None)
            else:
                record(name, table.get(re.sub(r"\s+", " ", m.group("ty").strip())))
        # Poison non-int typed variables (float, double, bool, char, short, long, string, var, auto).
        for m in re.finditer(r"\b(?:float|double|bool|char|short|string|String|var|auto)\s+\*?\s*([A-Za-z_][A-Za-z0-9_]*)\b", code_only):
            record(m.group(1), None)

    return found


def _parse_int_tok(tok: str, typ: core.IntegerType) -> int | None:
    raw = re.sub(r"(?:[uUlL]{1,3}|[iu](?:8|16|32|64|128))$", "", tok)
    try:
        val = int(raw, 16) if raw.lower().startswith("0x") else int(raw, 10)
    except ValueError:
        return None
    if not (typ.lo <= val <= typ.hi):
        return None
    return val


class _BraceExprParser:
    """Strict recursive-descent parser for pure fixed-width integer expressions."""

    def __init__(
        self,
        tokens: list[tuple[str, str]],
        target_type: core.IntegerType,
        var_types: dict[str, core.IntegerType],
        name_map: dict[str, str],
        rev_map: dict[str, str],
        language: str,
    ) -> None:
        self.tokens = tokens
        self.pos = 0
        self.target_type = target_type
        self.var_types = var_types
        self.name_map = name_map
        self.rev_map = rev_map
        self.language = language

    def _peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self) -> tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> core.Expr | None:
        expr = self._parse_bitor()
        if expr is None or self.pos != len(self.tokens):
            return None
        return expr

    def _parse_bitor(self) -> core.Expr | None:
        lhs = self._parse_bitxor()
        while lhs is not None and self._peek() == ("op1", "|"):
            self._take()
            rhs = self._parse_bitxor()
            if rhs is None:
                return None
            lhs = core.Expr("or", self.target_type, (lhs, rhs))
        return lhs

    def _parse_bitxor(self) -> core.Expr | None:
        lhs = self._parse_bitand()
        while lhs is not None and self._peek() == ("op1", "^"):
            self._take()
            rhs = self._parse_bitand()
            if rhs is None:
                return None
            lhs = core.Expr("xor", self.target_type, (lhs, rhs))
        return lhs

    def _parse_bitand(self) -> core.Expr | None:
        lhs = self._parse_add()
        while lhs is not None and self._peek() == ("op1", "&"):
            self._take()
            rhs = self._parse_add()
            if rhs is None:
                return None
            lhs = core.Expr("and", self.target_type, (lhs, rhs))
        return lhs

    def _parse_add(self) -> core.Expr | None:
        lhs = self._parse_mul()
        while lhs is not None and self._peek() in (("op1", "+"), ("op1", "-")):
            _, op = self._take()
            rhs = self._parse_mul()
            if rhs is None:
                return None
            lhs = core.Expr("add" if op == "+" else "sub", self.target_type, (lhs, rhs))
        return lhs

    def _parse_mul(self) -> core.Expr | None:
        lhs = self._parse_unary()
        while lhs is not None and self._peek() == ("op1", "*"):
            self._take()
            rhs = self._parse_unary()
            if rhs is None:
                return None
            lhs = core.Expr("mul", self.target_type, (lhs, rhs))
        return lhs

    def _parse_unary(self) -> core.Expr | None:
        tok = self._peek()
        if tok is None:
            return None
        if tok == ("op1", "~"):
            self._take()
            inner = self._parse_unary()
            if inner is None:
                return None
            all_ones = -1 if self.target_type.signed else self.target_type.hi
            return core.Expr("xor", self.target_type, (inner, core.Expr("literal", self.target_type, value=all_ones)))
        return self._parse_primary()

    def _parse_primary(self) -> core.Expr | None:
        tok = self._peek()
        if tok is None:
            return None
        kind, text = tok
        if kind == "op1" and text == "(":
            self._take()
            inner = self._parse_bitor()
            if inner is None or self._peek() != ("op1", ")"):
                return None
            self._take()
            return inner
        if kind in ("hex", "dec"):
            self._take()
            val = _parse_int_tok(text, self.target_type)
            if val is None:
                return None
            return core.Expr("literal", self.target_type, value=val)
        if kind == "ident":
            self._take()
            # Reject function calls `ident(...)` immediately!
            if self._peek() == ("op1", "("):
                return None
            vtype = self.var_types.get(text)
            if vtype != self.target_type:
                return None
            alias = _safe_ir_param_name(text, self.name_map, self.rev_map)
            return core.Expr("parameter", self.target_type, value=alias)
        return None


def _tokenize_brace_expr(text: str) -> list[tuple[str, str]] | None:
    tokens: list[tuple[str, str]] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        if m is None:
            return None
        pos = m.end()
        kind = m.lastgroup
        if kind is None:
            continue
        if kind in ("bad", "op2"):
            return None
        tokens.append((kind, m.group(kind)))
    return tokens


_DOUBLE_CAST_RE = re.compile(
    r"\(\s*(uint8_t|uint16_t|uint32_t|uint64_t|int8_t|int16_t|int32_t|int64_t|int|uint|long|ulong)\s*\)\s*"
    r"\(\s*\1\s*\)\s*(\(\s*[A-Za-z_][A-Za-z0-9_]*\s*\)|[A-Za-z_][A-Za-z0-9_]*)(?!\s*\()"
)
_RUST_DOUBLE_CAST_RE = re.compile(
    r"\(\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s+as\s+(u8|u16|u32|u64|u128|i8|i16|i32|i64|i128)\s*\)\s+as\s+\2\s*\)"
)


def _safe_code_segments(text: str, language: str) -> list[tuple[bool, str]]:
    """Split source into ``(is_code, chunk)``, handling Rust lifetimes cleanly."""
    if language != "rust":
        return _code_segments(text)
    out: list[tuple[bool, str]] = []
    i, n = 0, len(text)
    start = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            if i > start:
                out.append((True, text[start:i]))
            j = text.find("\n", i + 2)
            end = n if j < 0 else j
            out.append((False, text[i:end]))
            i = start = end
            continue
        if ch == "/" and nxt == "*":
            if i > start:
                out.append((True, text[start:i]))
            j = text.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append((False, text[i:end]))
            i = start = end
            continue
        if ch == '"':
            if i > start:
                out.append((True, text[start:i]))
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    break
                j += 1
            out.append((False, text[i:j]))
            i = start = j
            continue
        if ch == "'":
            # Rust char literal (`'a'`, `'\n'`, `'\x7f'`, `'\u{1F600}'`) vs lifetime (`'a`).
            m_char = re.match(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^'\\])'", text[i:])
            if m_char:
                if i > start:
                    out.append((True, text[start:i]))
                end = i + m_char.end()
                out.append((False, text[i:end]))
                i = start = end
                continue
        i += 1
    if start < n:
        out.append((True, text[start:n]))
    return out


def _polish_brace_expressions(
    source: str,
    language: str,
    extra_rules: tuple[tuple[core.Expr, core.Expr], ...],
    *,
    require_smt: bool,
) -> tuple[str, dict[str, int], _VerifyStats]:
    counts: dict[str, int] = {
        "egraph_redundant_mask": 0,
        "egraph_identity": 0,
        "egraph_double_op": 0,
        "egraph_ruler": 0,
    }
    stats = _VerifyStats()
    segments = _safe_code_segments(source, language)
    code_only = "".join(chunk for is_code, chunk in segments if is_code)
    var_types = _collect_brace_var_types(code_only, language)
    profile = _brace_profile(language, code_only)
    table = _type_table(language)

    # Match RHS expressions of `= <expr>;` (excluding compound ops like +=) and `return <expr>;`.
    stmt_expr_re = re.compile(r"(?P<prefix>(?:return\s+|(?<![=!<>+\-*&|^/%])=\s*))(?P<expr>[^;{}\n]+?)(?P<suffix>\s*;)")

    def _simplify_code_chunk(chunk: str) -> str:
        # 1. Simplify identical scalar double casts `(uint32_t)(uint32_t)x` -> `(uint32_t)x`
        #    and Rust `((x as u32) as u32)` -> `(x as u32)`.
        if language == "rust":
            def _sub_rust_cast(m: re.Match[str]) -> str:
                ident_name, ty_name = m.group(1), m.group(2)
                typ = table.get(ty_name)
                src_ty = var_types.get(ident_name)
                if typ is None or src_ty is None:
                    return m.group(0)
                px = core.Expr("parameter", src_ty, value="v_0")
                c1 = core.Expr("cast", typ, (px,))
                c2 = core.Expr("cast", typ, (c1,))
                ev = smt_verify(c2, c1, (core.Parameter("v_0", src_ty),), profile, prove_defined=True)
                if ev["status"] == "equivalent":
                    stats.smt_proved += 1
                    counts["egraph_double_op"] += 1
                    return f"({ident_name} as {ty_name})"
                if ev["status"] == "unavailable" and not require_smt:
                    stats.fallback_proved += 1
                    counts["egraph_double_op"] += 1
                    return f"({ident_name} as {ty_name})"
                stats.rejected += 1
                return m.group(0)

            chunk = _RUST_DOUBLE_CAST_RE.sub(_sub_rust_cast, chunk)
        elif language in ("c", "cpp", "csharp", "java"):
            def _sub_cast(m: re.Match[str]) -> str:
                ty_name, operand = m.group(1), m.group(2)
                typ = table.get(ty_name)
                if typ is None:
                    return m.group(0)
                bare_ident = operand.strip("() \t")
                src_ty = var_types.get(bare_ident)
                if src_ty is None:
                    return m.group(0)
                px = core.Expr("parameter", src_ty, value="v_0")
                c1 = core.Expr("cast", typ, (px,))
                c2 = core.Expr("cast", typ, (c1,))
                ev = smt_verify(c2, c1, (core.Parameter("v_0", src_ty),), profile, prove_defined=True)
                if ev["status"] == "equivalent":
                    stats.smt_proved += 1
                    counts["egraph_double_op"] += 1
                    return f"({ty_name}){operand}"
                if ev["status"] == "unavailable" and not require_smt:
                    stats.fallback_proved += 1
                    counts["egraph_double_op"] += 1
                    return f"({ty_name}){operand}"
                stats.rejected += 1
                return m.group(0)

            chunk = _DOUBLE_CAST_RE.sub(_sub_cast, chunk)

        # 2. Simplify RHS integer expressions via EGraph + Z3 SMT validation.
        def _sub_expr(m: re.Match[str]) -> str:
            expr_text = m.group("expr").strip()
            if not expr_text:
                return m.group(0)
            # Quick bailout if no binary/unary operator is present.
            if not any(op in expr_text for op in "+-*&|^~"):
                return m.group(0)
            tokens = _tokenize_brace_expr(expr_text)
            if not tokens:
                return m.group(0)
            # Determine unanimous variable type in the expression.
            idents = [txt for kind, txt in tokens if kind == "ident"]
            if not idents:
                return m.group(0)
            types = {var_types.get(name) for name in idents}
            if None in types or len(types) != 1:
                return m.group(0)
            target_type = next(iter(types))
            assert target_type is not None
            name_map: dict[str, str] = {}
            rev_map: dict[str, str] = {}
            parser = _BraceExprParser(tokens, target_type, var_types, name_map, rev_map, language)
            lifted = parser.parse()
            if lifted is None or expr_size(lifted) < 3:
                return m.group(0)
            params = tuple(core.Parameter(alias, target_type) for alias in sorted(rev_map))
            best, cat = _saturate_and_verify(
                lifted,
                params,
                profile,
                extra_rules=extra_rules,
                require_smt=require_smt,
                stats=stats,
            )
            if best is None or cat is None:
                return m.group(0)
            rendered = _render_ir_expr(best, rev_map, language=language)
            counts[cat] = counts.get(cat, 0) + 1
            return f"{m.group('prefix')}{rendered}{m.group('suffix')}"

        return stmt_expr_re.sub(_sub_expr, chunk)

    rebuilt = [
        _simplify_code_chunk(chunk) if is_code else chunk
        for is_code, chunk in segments
    ]
    return "".join(rebuilt), counts, stats


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def polish_expressions_detailed(
    source: str,
    language: str,
    *,
    ruler_report: dict[str, Any] | None = None,
    require_smt: bool = False,
) -> tuple[str, dict[str, int], dict[str, Any]]:
    """Simplify pure integer expressions with Z3 verification and return detailed stats."""
    lang = language.strip().lower()
    extra_rules: tuple[tuple[core.Expr, core.Expr], ...] = ()
    if ruler_report is not None:
        extra_rules = load_ruler_rules(ruler_report)

    if lang == "python":
        updated, counts, stats = _polish_python_expressions(
            source,
            extra_rules,
            require_smt=require_smt,
        )
    elif lang in _BRACE_LANGS:
        updated, counts, stats = _polish_brace_expressions(
            source,
            lang,
            extra_rules,
            require_smt=require_smt,
        )
    else:
        return source, {}, {
            "smt_available": bool(find_z3_library()),
            "smt_proved": 0,
            "fallback_proved": 0,
            "rejected": 0,
            "ruler_rules_loaded": len(extra_rules),
        }

    meta = {
        "smt_available": bool(find_z3_library()),
        "smt_proved": stats.smt_proved,
        "fallback_proved": stats.fallback_proved,
        "rejected": stats.rejected,
        "ruler_rules_loaded": len(extra_rules),
    }
    return updated, counts, meta


def polish_expressions(
    source: str,
    language: str,
    *,
    ruler_report: dict[str, Any] | None = None,
    require_smt: bool = False,
) -> tuple[str, dict[str, int]]:
    """Simplify pure integer expressions using e-graph saturation + Z3 SMT validation.

    Returns ``(polished_source, rewrite_counts)`` where ``rewrite_counts`` maps
    disjoint rewrite categories to the number of proven simplifications applied.
    """
    updated, counts, _meta = polish_expressions_detailed(
        source,
        language,
        ruler_report=ruler_report,
        require_smt=require_smt,
    )
    return updated, counts


__all__ = [
    "polish_expressions",
    "polish_expressions_detailed",
]
