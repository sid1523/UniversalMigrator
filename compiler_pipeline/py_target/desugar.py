"""AST-to-AST Python desugarer for `umig py-migrate`.

Normalizes modern Python constructs into the strictly typed subset consumed by
``universal_migrator.uir`` + ``compiler_pipeline.lir_emit`` so all 7 targets
(C11, C++17, Java 17, Rust, C#, JS, TS) share one verified lowering pipeline.
"""
from __future__ import annotations

import ast
import copy
from dataclasses import dataclass, field


@dataclass
class DesugarState:
    counter: int = 0
    helpers: dict[str, str] = field(default_factory=dict)
    extra_defs: list[ast.stmt] = field(default_factory=list)
    enums: dict[str, dict[str, ast.expr]] = field(default_factory=dict)
    tuple_fns: dict[str, tuple[str, list[ast.expr]]] = field(default_factory=dict)
    set_vars: set[str] = field(default_factory=set)

    def fresh(self, prefix: str = "t") -> str:
        self.counter += 1
        return f"_um_{prefix}_{self.counter}"


_HELPER_SRCS: dict[str, str] = {
    "str_removeprefix": """
def _um_str_removeprefix(s: str, prefix: str) -> str:
    if len(prefix) > 0 and s.startswith(prefix):
        return s[len(prefix):]
    return s
""",
    "str_removesuffix": """
def _um_str_removesuffix(s: str, suffix: str) -> str:
    if len(suffix) > 0 and s.endswith(suffix):
        return s[:len(s) - len(suffix)]
    return s
""",
    "str_zfill": """
def _um_str_zfill(s: str, width: int) -> str:
    if len(s) >= width:
        return s
    sign: str = ""
    body: str = s
    if len(s) > 0 and (s[0] == "-" or s[0] == "+"):
        sign = s[0]
        body = s[1:]
    pad: int = width - len(sign) - len(body)
    zeros: str = ""
    i: int = 0
    while i < pad:
        zeros = zeros + "0"
        i += 1
    return sign + zeros + body
""",
    "str_capitalize": """
def _um_str_capitalize(s: str) -> str:
    if len(s) == 0:
        return s
    return s[0].upper() + s[1:].lower()
""",
    "str_title": """
def _um_str_title(s: str) -> str:
    out: str = ""
    new_word: bool = True
    i: int = 0
    while i < len(s):
        ch: str = s[i]
        if ch.lower() != ch.upper():
            if new_word:
                out = out + ch.upper()
                new_word = False
            else:
                out = out + ch.lower()
        else:
            out = out + ch
            new_word = True
        i += 1
    return out
""",
    "str_splitlines": """
def _um_str_splitlines(s: str) -> list[str]:
    if len(s) == 0:
        return []
    out: list[str] = []
    start: int = 0
    i: int = 0
    while i < len(s):
        if s[i] == "\\r":
            out.append(s[start:i])
            if i + 1 < len(s) and s[i + 1] == "\\n":
                i += 1
            start = i + 1
        elif s[i] == "\\n":
            out.append(s[start:i])
            start = i + 1
        i += 1
    if start < len(s):
        out.append(s[start:])
    return out
""",
    "pow_mod": """
def _um_pow_mod(base: int, exp: int, mod: int) -> int:
    if mod == 0:
        raise ValueError("pow() 3rd argument cannot be 0")
    if exp < 0:
        raise ValueError("negative exponent in 3-arg pow() is unsupported")
    result: int = 1 % mod
    b: int = base % mod
    e: int = exp
    while e > 0:
        if e % 2 == 1:
            result = (result * b) % mod
        b = (b * b) % mod
        e = e // 2
    return result
""",
    "math_comb": """
def _um_math_comb(n: int, k: int) -> int:
    if n < 0 or k < 0:
        raise ValueError("comb arguments must be non-negative")
    if k > n:
        return 0
    r: int = k if k <= n - k else n - k
    acc: int = 1
    i: int = 1
    while i <= r:
        acc = (acc * (n - r + i)) // i
        i += 1
    return acc
""",
    "math_perm": """
def _um_math_perm(n: int, k: int) -> int:
    if n < 0 or k < 0:
        raise ValueError("perm arguments must be non-negative")
    if k > n:
        return 0
    acc: int = 1
    i: int = 0
    while i < k:
        acc = acc * (n - i)
        i += 1
    return acc
""",
    "math_hypot": """
def _um_math_hypot(x: float, y: float) -> float:
    return (x * x + y * y) ** 0.5
""",
    "bytes_hex_sep": """
def _um_bytes_hex_sep(h: str, sep: str) -> str:
    out: str = ""
    i: int = 0
    while i < len(h):
        if i > 0:
            out = out + sep
        out = out + h[i:i + 2]
        i += 2
    return out
""",
    "json_dumps_i64_list": """
def _um_json_dumps_i64_list(items: list[int]) -> str:
    out: str = "["
    i: int = 0
    while i < len(items):
        if i > 0:
            out = out + ", "
        out = out + str(items[i])
        i += 1
    return out + "]"
""",
    "json_dumps_str_list": """
def _um_json_dumps_str_list(items: list[str]) -> str:
    out: str = "["
    i: int = 0
    while i < len(items):
        if i > 0:
            out = out + ", "
        out = out + '"' + items[i].replace("\\\\", "\\\\\\\\").replace('"', '\\\\"') + '"'
        i += 1
    return out + "]"
""",
    "json_dumps_str": """
def _um_json_dumps_str(s: str) -> str:
    return '"' + s.replace("\\\\", "\\\\\\\\").replace('"', '\\\\"') + '"'
""",
    "json_dumps_i64": """
def _um_json_dumps_i64(x: int) -> str:
    return str(x)
""",
    "json_dumps_bool": """
def _um_json_dumps_bool(x: bool) -> str:
    return "true" if x else "false"
""",
    "set_union_i64": """
def _um_set_union_i64(a: dict[int, bool], b: dict[int, bool]) -> dict[int, bool]:
    out: dict[int, bool] = {}
    for k in a:
        out[k] = True
    for k in b:
        out[k] = True
    return out
""",
    "set_inter_i64": """
def _um_set_inter_i64(a: dict[int, bool], b: dict[int, bool]) -> dict[int, bool]:
    out: dict[int, bool] = {}
    for k in a:
        if k in b:
            out[k] = True
    return out
""",
    "set_diff_i64": """
def _um_set_diff_i64(a: dict[int, bool], b: dict[int, bool]) -> dict[int, bool]:
    out: dict[int, bool] = {}
    for k in a:
        if k not in b:
            out[k] = True
    return out
""",
    "set_issubset_i64": """
def _um_set_issubset_i64(a: dict[int, bool], b: dict[int, bool]) -> bool:
    for k in a:
        if k not in b:
            return False
    return True
""",
    "set_union_str": """
def _um_set_union_str(a: dict[str, bool], b: dict[str, bool]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for k in a:
        out[k] = True
    for k in b:
        out[k] = True
    return out
""",
    "set_inter_str": """
def _um_set_inter_str(a: dict[str, bool], b: dict[str, bool]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for k in a:
        if k in b:
            out[k] = True
    return out
""",
    "set_diff_str": """
def _um_set_diff_str(a: dict[str, bool], b: dict[str, bool]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for k in a:
        if k not in b:
            out[k] = True
    return out
""",
    "set_issubset_str": """
def _um_set_issubset_str(a: dict[str, bool], b: dict[str, bool]) -> bool:
    for k in a:
        if k not in b:
            return False
    return True
""",
}


def _need_helper(state: DesugarState, key: str) -> str:
    if key not in state.helpers:
        state.helpers[key] = _HELPER_SRCS[key]
    return f"_um_{key}"


def _name(expr: str) -> ast.Name:
    return ast.Name(id=expr, ctx=ast.Load())


def _call_name(fn: str, args: list[ast.expr]) -> ast.Call:
    return ast.Call(func=_name(fn), args=args, keywords=[])


# ---------------------------------------------------------------------------
# Pass 1: Enum / IntEnum
# ---------------------------------------------------------------------------

def _is_enum_base(base: ast.expr) -> bool:
    if isinstance(base, ast.Name) and base.id in ("Enum", "IntEnum", "StrEnum"):
        return True
    if isinstance(base, ast.Attribute) and base.attr in ("Enum", "IntEnum", "StrEnum"):
        return True
    return False


class _EnumLower(ast.NodeTransformer):
    def __init__(self, state: DesugarState) -> None:
        self.state = state

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        if any(_is_enum_base(b) for b in node.bases):
            members: dict[str, ast.expr] = {}
            new_body: list[ast.stmt] = []
            for st in node.body:
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    members[st.targets[0].id] = st.value
                    new_body.append(st)
                elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                    continue
                else:
                    new_body.append(st)
            self.state.enums[node.name] = members
            node.bases = []
            node.body = new_body or [ast.Pass()]
            return node
        return self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        if (
            node.attr == "value"
            and isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id in self.state.enums
        ):
            return node.value
        return node


# ---------------------------------------------------------------------------
# Pass 2: try ... finally (without except)
# ---------------------------------------------------------------------------

class _TryFinallyLower(ast.NodeTransformer):
    def visit_Try(self, node: ast.Try) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        if not node.finalbody:
            return node
        if node.handlers:
            # Keep handlers, append finally to each handler + normal tail
            fin_copy = copy.deepcopy(node.finalbody)
            new_handlers = []
            for h in node.handlers:
                h.body = [*h.body, *copy.deepcopy(node.finalbody)]
                new_handlers.append(h)
            return [
                ast.Try(body=[*node.body, *node.orelse], handlers=new_handlers, orelse=[], finalbody=[]),
                *fin_copy,
            ]
        # Pure try ... finally -> try ... except Exception: <finally>; raise ; <finally>
        exc_handler = ast.ExceptHandler(
            type=_name("Exception"),
            name=None,
            body=[*copy.deepcopy(node.finalbody), ast.Raise()],
        )
        return [
            ast.Try(body=[*node.body, *node.orelse], handlers=[exc_handler], orelse=[], finalbody=[]),
            *node.finalbody,
        ]


# ---------------------------------------------------------------------------
# Pass 3: Walrus operator (NamedExpr)
# ---------------------------------------------------------------------------

class _ExtractWalrus(ast.NodeTransformer):
    def __init__(self) -> None:
        self.hoisted: list[ast.stmt] = []

    def visit_NamedExpr(self, node: ast.NamedExpr) -> ast.AST:
        val = self.visit(node.value)
        self.hoisted.append(ast.Assign(targets=[ast.Name(id=node.target.id, ctx=ast.Store())], value=val))
        return ast.Name(id=node.target.id, ctx=ast.Load())


def _has_walrus(node: ast.AST) -> bool:
    return any(isinstance(n, ast.NamedExpr) for n in ast.walk(node))


def _lower_walrus_block(stmts: list[ast.stmt]) -> list[ast.stmt]:
    out: list[ast.stmt] = []
    for st in stmts:
        if isinstance(st, ast.If):
            ex = _ExtractWalrus()
            st.test = ex.visit(st.test)
            st.body = _lower_walrus_block(st.body)
            st.orelse = _lower_walrus_block(st.orelse)
            out.extend(ex.hoisted)
            out.append(st)
        elif isinstance(st, ast.While) and _has_walrus(st.test):
            ex = _ExtractWalrus()
            new_test = ex.visit(st.test)
            body = _lower_walrus_block(st.body)
            out.append(
                ast.While(
                    test=ast.Constant(value=True),
                    body=[
                        *ex.hoisted,
                        ast.If(test=ast.UnaryOp(op=ast.Not(), operand=new_test), body=[ast.Break()], orelse=[]),
                        *body,
                    ],
                    orelse=_lower_walrus_block(st.orelse),
                )
            )
        elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.For, ast.While, ast.With, ast.Try)):
            for attr in ("body", "orelse", "finalbody"):
                if hasattr(st, attr):
                    setattr(st, attr, _lower_walrus_block(getattr(st, attr)))
            if isinstance(st, ast.Try):
                for h in st.handlers:
                    h.body = _lower_walrus_block(h.body)
            out.append(st)
        elif _has_walrus(st):
            ex = _ExtractWalrus()
            new_st = ex.visit(st)
            out.extend(ex.hoisted)
            out.append(new_st)
        else:
            out.append(st)
    return out


# ---------------------------------------------------------------------------
# Pass 4: Match / Case -> if / elif / else
# ---------------------------------------------------------------------------

def _compile_pattern(subj: str, pat: ast.pattern) -> tuple[ast.expr, list[ast.stmt]]:
    if isinstance(pat, ast.MatchAs):
        if pat.pattern is None:
            cond: ast.expr = ast.Constant(value=True)
            binds: list[ast.stmt] = []
        else:
            cond, binds = _compile_pattern(subj, pat.pattern)
        if pat.name:
            binds = [*binds, ast.Assign(targets=[ast.Name(id=pat.name, ctx=ast.Store())], value=_name(subj))]
        return cond, binds
    if isinstance(pat, ast.MatchValue):
        return ast.Compare(left=_name(subj), ops=[ast.Eq()], comparators=[pat.value]), []
    if isinstance(pat, ast.MatchSingleton):
        return ast.Compare(left=_name(subj), ops=[ast.Eq()], comparators=[ast.Constant(value=pat.value)]), []
    if isinstance(pat, ast.MatchOr):
        sub_conds: list[ast.expr] = []
        binds = []
        for sp in pat.patterns:
            sc, sb = _compile_pattern(subj, sp)
            sub_conds.append(sc)
            if not binds:
                binds = sb
        return ast.BoolOp(op=ast.Or(), values=sub_conds), binds
    if isinstance(pat, ast.MatchSequence):
        conds: list[ast.expr] = [
            ast.Compare(left=_call_name("len", [_name(subj)]), ops=[ast.Eq()], comparators=[ast.Constant(value=len(pat.patterns))])
        ]
        binds = []
        for idx, sp in enumerate(pat.patterns):
            elem_name = f"__mseq_{idx}"
            item_expr = ast.Subscript(value=_name(subj), slice=ast.Constant(value=idx), ctx=ast.Load())
            if isinstance(sp, ast.MatchAs) and sp.pattern is None:
                if sp.name:
                    binds.append(ast.Assign(targets=[ast.Name(id=sp.name, ctx=ast.Store())], value=item_expr))
            elif isinstance(sp, ast.MatchValue):
                conds.append(ast.Compare(left=item_expr, ops=[ast.Eq()], comparators=[sp.value]))
            else:
                sc, sb = _compile_pattern(elem_name, sp)
                conds.append(sc)
                binds.extend(sb)
        return (ast.BoolOp(op=ast.And(), values=conds) if len(conds) > 1 else conds[0]), binds
    return ast.Constant(value=True), []


class _MatchLower(ast.NodeTransformer):
    def __init__(self, state: DesugarState) -> None:
        self.state = state

    def visit_Match(self, node: ast.Match) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        tmp = self.state.fresh("ms")
        prelude: list[ast.stmt] = [
            ast.Assign(targets=[ast.Name(id=tmp, ctx=ast.Store())], value=node.subject)
        ]
        chain: list[ast.stmt] = []
        for case in reversed(node.cases):
            cond, binds = _compile_pattern(tmp, case.pattern)
            if case.guard is not None:
                if binds:
                    # Guard can reference bound vars; execute inside nested if
                    inner = ast.If(test=case.guard, body=case.body, orelse=chain)
                    chain = [ast.If(test=cond, body=[*binds, inner], orelse=chain)]
                    continue
                cond = ast.BoolOp(op=ast.And(), values=[cond, case.guard])
            if isinstance(cond, ast.Constant) and cond.value is True and not chain:
                chain = [*binds, *case.body]
            else:
                chain = [ast.If(test=cond, body=[*binds, *case.body], orelse=chain)]
        return [*prelude, *chain]


# ---------------------------------------------------------------------------
# Pass 5: Sets -> dict[K, bool]
# ---------------------------------------------------------------------------

def _is_set_expr(expr: ast.expr, set_vars: set[str]) -> bool:
    if isinstance(expr, (ast.Set, ast.SetComp)):
        return True
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "set":
        return True
    if isinstance(expr, ast.Name) and expr.id in set_vars:
        return True
    return False


def _set_elem_kind(expr: ast.expr, set_elem: dict[str, str]) -> str:
    if isinstance(expr, ast.Name) and expr.id in set_elem:
        return set_elem[expr.id]
    if isinstance(expr, ast.Set) and expr.elts:
        first = expr.elts[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return "str"
    return "i64"


class _SetLower(ast.NodeTransformer):
    def __init__(self, state: DesugarState) -> None:
        self.state = state
        self.set_vars: set[str] = set()
        self.set_elem: dict[str, str] = {}

    def _convert_ann(self, ann: ast.expr) -> ast.expr:
        if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name) and ann.value.id in ("set", "Set"):
            return ast.Subscript(
                value=_name("dict"),
                slice=ast.Tuple(elts=[ann.slice, _name("bool")], ctx=ast.Load()),
                ctx=ast.Load(),
            )
        return ann

    def _is_str_ann(self, ann: ast.expr) -> bool:
        return (
            isinstance(ann, ast.Subscript)
            and isinstance(ann.value, ast.Name)
            and ann.value.id in ("set", "Set")
            and isinstance(ann.slice, ast.Name)
            and ann.slice.id == "str"
        )

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        if isinstance(node.target, ast.Name) and isinstance(node.annotation, ast.Subscript) and isinstance(node.annotation.value, ast.Name) and node.annotation.value.id in ("set", "Set"):
            self.set_vars.add(node.target.id)
            self.set_elem[node.target.id] = "str" if self._is_str_ann(node.annotation) else "i64"
            node.annotation = self._convert_ann(node.annotation)
        return self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and _is_set_expr(node.value, self.set_vars):
            tname = node.targets[0].id
            self.set_vars.add(tname)
            self.set_elem[tname] = _set_elem_kind(node.value, self.set_elem)
        return self.generic_visit(node)

    def visit_Set(self, node: ast.Set) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        return ast.Dict(keys=node.elts, values=[ast.Constant(value=True) for _ in node.elts])

    def visit_SetComp(self, node: ast.SetComp) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        return ast.DictComp(key=node.elt, value=ast.Constant(value=True), generators=node.generators)

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        is_set_pair = _is_set_expr(node.left, self.set_vars) or _is_set_expr(node.right, self.set_vars)
        if is_set_pair and isinstance(node.op, (ast.BitOr, ast.BitAnd, ast.Sub)):
            kind = _set_elem_kind(node.left, self.set_elem)
            node = self.generic_visit(node)  # type: ignore[assignment]
            op_key = {ast.BitOr: "union", ast.BitAnd: "inter", ast.Sub: "diff"}[type(node.op)]
            return _call_name(_need_helper(self.state, f"set_{op_key}_{kind}"), [node.left, node.right])
        return self.generic_visit(node)

    def visit_Expr(self, node: ast.Expr) -> ast.AST:
        if (
            isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id in self.set_vars
            and node.value.func.attr == "add"
            and len(node.value.args) == 1
        ):
            recv = node.value.func.value
            arg = self.visit(node.value.args[0])
            return ast.Assign(
                targets=[ast.Subscript(value=recv, slice=arg, ctx=ast.Store())],
                value=ast.Constant(value=True),
            )
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        if isinstance(node.func, ast.Name) and node.func.id == "set":
            if not node.args:
                return ast.Dict(keys=[], values=[])
            it = self.visit(node.args[0])
            iv = self.state.fresh("sx")
            return ast.DictComp(
                key=_name(iv),
                value=ast.Constant(value=True),
                generators=[ast.comprehension(target=ast.Name(id=iv, ctx=ast.Store()), iter=it, ifs=[], is_async=0)],
            )
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in self.set_vars:
            recv = node.func.value
            attr = node.func.attr
            kind = self.set_elem.get(recv.id, "i64")
            args = [self.visit(a) for a in node.args]
            if attr == "discard" and len(args) == 1:
                return ast.Call(func=ast.Attribute(value=recv, attr="pop", ctx=ast.Load()), args=[args[0], ast.Constant(value=False)], keywords=[])
            if attr == "remove" and len(args) == 1:
                return ast.Call(func=ast.Attribute(value=recv, attr="pop", ctx=ast.Load()), args=[args[0]], keywords=[])
            if attr == "union" and len(args) == 1:
                return _call_name(_need_helper(self.state, f"set_union_{kind}"), [recv, args[0]])
            if attr == "intersection" and len(args) == 1:
                return _call_name(_need_helper(self.state, f"set_inter_{kind}"), [recv, args[0]])
            if attr == "difference" and len(args) == 1:
                return _call_name(_need_helper(self.state, f"set_diff_{kind}"), [recv, args[0]])
            if attr == "issubset" and len(args) == 1:
                return _call_name(_need_helper(self.state, f"set_issubset_{kind}"), [recv, args[0]])
        return self.generic_visit(node)


# ---------------------------------------------------------------------------
# Pass 6: Lift nested def & local lambda assignments
# ---------------------------------------------------------------------------

def _free_vars(fn_body: ast.AST, bound: set[str], outer_locals: set[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for n in ast.walk(fn_body):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if n.id in outer_locals and n.id not in bound and n.id not in seen:
                seen.add(n.id)
                found.append(n.id)
    return found


def _lift_nested(tree: ast.Module, state: DesugarState) -> None:
    lifted: list[ast.FunctionDef] = []

    class _RewriteCalls(ast.NodeTransformer):
        def __init__(self, mapping: dict[str, tuple[str, list[str]]]) -> None:
            self.mapping = mapping

        def visit_Call(self, node: ast.Call) -> ast.AST:
            node = self.generic_visit(node)  # type: ignore[assignment]
            if isinstance(node.func, ast.Name) and node.func.id in self.mapping:
                new_name, captures = self.mapping[node.func.id]
                node.func = _name(new_name)
                node.args = [*node.args, *[_name(c) for c in captures]]
            return node

    def _rewrite_calls(stmts: list[ast.stmt], mapping: dict[str, tuple[str, list[str]]]) -> list[ast.stmt]:
        rw = _RewriteCalls(mapping)
        return [rw.visit(s) for s in stmts]

    # Process top-level functions (lift nested defs + local lambdas inside them)
    new_body: list[ast.stmt] = []
    mod_lambdas: dict[str, tuple[str, list[str]]] = {}
    for st in tree.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name) and isinstance(st.value, ast.Lambda):
            fname = st.targets[0].id
            lam = st.value
            new_name = state.fresh(f"lam_{fname}")
            args_list = [ast.arg(arg=a.arg, annotation=a.annotation or _name("int")) for a in lam.args.args]
            lifted.append(
                ast.FunctionDef(
                    name=new_name,
                    args=ast.arguments(posonlyargs=[], args=args_list, kwonlyargs=[], kw_defaults=[], defaults=[]),
                    body=[ast.Return(value=lam.body)],
                    decorator_list=[],
                    returns=_name("int"),
                )
            )
            mod_lambdas[fname] = (new_name, [])
            continue
        if isinstance(st, ast.FunctionDef):
            outer_locals: set[str] = {a.arg for a in st.args.args}
            var_types: dict[str, ast.expr] = {a.arg: a.annotation for a in st.args.args if a.annotation}
            for node in ast.walk(st):
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    outer_locals.add(node.target.id)
                    var_types[node.target.id] = node.annotation
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            outer_locals.add(t.id)
            mapping: dict[str, tuple[str, list[str]]] = {}
            fn_body: list[ast.stmt] = []
            for inner in st.body:
                if isinstance(inner, ast.FunctionDef):
                    orig_name = inner.name
                    pnames = {a.arg for a in inner.args.args}
                    caps = _free_vars(ast.Module(body=inner.body, type_ignores=[]), pnames, outer_locals)
                    new_name = state.fresh(f"fn_{orig_name}")
                    extra_args = [
                        ast.arg(arg=c, annotation=copy.deepcopy(var_types.get(c, _name("int"))))
                        for c in caps
                    ]
                    inner.name = new_name
                    inner.args.args = [*inner.args.args, *extra_args]
                    lifted.append(inner)
                    mapping[orig_name] = (new_name, caps)
                    continue
                if isinstance(inner, ast.Assign) and len(inner.targets) == 1 and isinstance(inner.targets[0], ast.Name) and isinstance(inner.value, ast.Lambda):
                    fname = inner.targets[0].id
                    lam = inner.value
                    pnames = {a.arg for a in lam.args.args}
                    caps = _free_vars(lam.body, pnames, outer_locals)
                    new_name = state.fresh(f"lam_{fname}")
                    args_list = [
                        ast.arg(arg=a.arg, annotation=a.annotation or _name("int"))
                        for a in lam.args.args
                    ] + [
                        ast.arg(arg=c, annotation=copy.deepcopy(var_types.get(c, _name("int"))))
                        for c in caps
                    ]
                    lifted.append(
                        ast.FunctionDef(
                            name=new_name,
                            args=ast.arguments(posonlyargs=[], args=args_list, kwonlyargs=[], kw_defaults=[], defaults=[]),
                            body=[ast.Return(value=lam.body)],
                            decorator_list=[],
                            returns=_name("int"),
                        )
                    )
                    mapping[fname] = (new_name, caps)
                    continue
                fn_body.append(inner)
            if mapping:
                fn_body = _rewrite_calls(fn_body, mapping)
            st.body = fn_body
        new_body.append(st)
    if mod_lambdas:
        new_body = _rewrite_calls(new_body, mod_lambdas)
    # Insert lifted definitions right after imports
    insert_at = 0
    while insert_at < len(new_body) and isinstance(new_body[insert_at], (ast.Import, ast.ImportFrom)):
        insert_at += 1
    tree.body = [*new_body[:insert_at], *lifted, *new_body[insert_at:]]


# ---------------------------------------------------------------------------
# Pass 7: Tuple-returning functions -> @dataclass on C / Java / C#
# ---------------------------------------------------------------------------

def _is_tuple_ann(ann: ast.expr | None) -> list[ast.expr] | None:
    if (
        isinstance(ann, ast.Subscript)
        and isinstance(ann.value, ast.Name)
        and ann.value.id in ("tuple", "Tuple")
        and isinstance(ann.slice, ast.Tuple)
        and len(ann.slice.elts) >= 2
    ):
        return list(ann.slice.elts)
    return None


def _lower_tuple_returns(tree: ast.Module, state: DesugarState) -> None:
    need_dataclass_import = False
    new_body: list[ast.stmt] = []
    for st in tree.body:
        if isinstance(st, ast.FunctionDef):
            elts = _is_tuple_ann(st.returns)
            if elts:
                cls_name = f"_UmTup_{st.name}"
                state.tuple_fns[st.name] = (cls_name, elts)
                fields = [
                    ast.AnnAssign(target=ast.Name(id=f"_{i}", ctx=ast.Store()), annotation=copy.deepcopy(t), value=None, simple=1)
                    for i, t in enumerate(elts)
                ]
                cls_def = ast.ClassDef(
                    name=cls_name,
                    bases=[],
                    keywords=[],
                    body=fields,
                    decorator_list=[_name("dataclass")],
                )
                new_body.append(cls_def)
                st.returns = _name(cls_name)
                for node in ast.walk(st):
                    if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
                        node.value = _call_name(cls_name, list(node.value.elts))
                need_dataclass_import = True
        new_body.append(st)

    if not state.tuple_fns:
        return

    def _rewrite_stmts(stmts: list[ast.stmt]) -> list[ast.stmt]:
        out: list[ast.stmt] = []
        for st in stmts:
            if (
                isinstance(st, ast.Assign)
                and len(st.targets) == 1
                and isinstance(st.targets[0], ast.Tuple)
                and isinstance(st.value, ast.Call)
                and isinstance(st.value.func, ast.Name)
                and st.value.func.id in state.tuple_fns
            ):
                tmp = state.fresh("tp")
                out.append(ast.Assign(targets=[ast.Name(id=tmp, ctx=ast.Store())], value=st.value))
                for i, t in enumerate(st.targets[0].elts):
                    out.append(
                        ast.Assign(
                            targets=[t],
                            value=ast.Attribute(value=_name(tmp), attr=f"_{i}", ctx=ast.Load()),
                        )
                    )
                continue
            for attr in ("body", "orelse", "finalbody"):
                if hasattr(st, attr) and isinstance(getattr(st, attr), list):
                    setattr(st, attr, _rewrite_stmts(getattr(st, attr)))
            out.append(st)
        return out

    new_body = _rewrite_stmts(new_body)
    has_dc_import = any(
        isinstance(s, ast.ImportFrom) and s.module == "dataclasses" for s in new_body
    )
    if need_dataclass_import and not has_dc_import:
        imp = ast.ImportFrom(module="dataclasses", names=[ast.alias(name="dataclass")], level=0)
        new_body = [imp, *new_body]
    tree.body = new_body


# ---------------------------------------------------------------------------
# Pass 8: Pure-Python stdlib helpers (str/math/json/bytes.hex(sep))
# ---------------------------------------------------------------------------

class _StdlibHelpers(ast.NodeTransformer):
    def __init__(self, state: DesugarState) -> None:
        self.state = state
        self.used_json = False

    def visit_Call(self, node: ast.Call) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        if isinstance(node.func, ast.Name) and node.func.id == "pow" and len(node.args) == 3 and not node.keywords:
            return _call_name(_need_helper(self.state, "pow_mod"), list(node.args))
        if isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            recv = node.func.value
            args = node.args
            if attr == "removeprefix" and len(args) == 1:
                return _call_name(_need_helper(self.state, "str_removeprefix"), [recv, args[0]])
            if attr == "removesuffix" and len(args) == 1:
                return _call_name(_need_helper(self.state, "str_removesuffix"), [recv, args[0]])
            if attr == "zfill" and len(args) == 1:
                return _call_name(_need_helper(self.state, "str_zfill"), [recv, args[0]])
            if attr == "capitalize" and not args:
                return _call_name(_need_helper(self.state, "str_capitalize"), [recv])
            if attr == "title" and not args:
                return _call_name(_need_helper(self.state, "str_title"), [recv])
            if attr == "splitlines" and not args:
                return _call_name(_need_helper(self.state, "str_splitlines"), [recv])
            if attr == "hex" and len(args) == 1:
                raw = ast.Call(func=ast.Attribute(value=recv, attr="hex", ctx=ast.Load()), args=[], keywords=[])
                return _call_name(_need_helper(self.state, "bytes_hex_sep"), [raw, args[0]])
            if isinstance(recv, ast.Name) and recv.id == "math":
                if attr == "comb" and len(args) == 2:
                    return _call_name(_need_helper(self.state, "math_comb"), args)
                if attr == "perm" and len(args) == 2:
                    return _call_name(_need_helper(self.state, "math_perm"), args)
                if attr == "hypot" and len(args) == 2:
                    return _call_name(_need_helper(self.state, "math_hypot"), args)
            if isinstance(recv, ast.Name) and recv.id == "json" and attr == "dumps" and len(args) == 1:
                self.used_json = True
                arg = args[0]
                if isinstance(arg, ast.List):
                    if arg.elts and isinstance(arg.elts[0], ast.Constant) and isinstance(arg.elts[0].value, str):
                        return _call_name(_need_helper(self.state, "json_dumps_str_list"), [arg])
                    return _call_name(_need_helper(self.state, "json_dumps_i64_list"), [arg])
                if isinstance(arg, ast.Constant):
                    if isinstance(arg.value, bool):
                        return _call_name(_need_helper(self.state, "json_dumps_bool"), [arg])
                    if isinstance(arg.value, int):
                        return _call_name(_need_helper(self.state, "json_dumps_i64"), [arg])
                    if isinstance(arg.value, str):
                        return _call_name(_need_helper(self.state, "json_dumps_str"), [arg])
        return node


def desugar_python(source: str, *, target: str) -> str:
    """Desugar modern Python 3 into UIR+LIR-ready typed Python for ``target``."""
    tree = ast.parse(source)
    state = DesugarState()

    tree = _EnumLower(state).visit(tree)
    tree = _TryFinallyLower().visit(tree)
    tree.body = _lower_walrus_block(tree.body)
    tree = _MatchLower(state).visit(tree)
    tree = _SetLower(state).visit(tree)
    _lift_nested(tree, state)
    if target in ("c", "java", "csharp"):
        _lower_tuple_returns(tree, state)
    stdlib_pass = _StdlibHelpers(state)
    tree = stdlib_pass.visit(tree)
    if stdlib_pass.used_json:
        tree.body = [
            s for s in tree.body
            if not (isinstance(s, ast.Import) and all(a.name == "json" for a in s.names))
        ]
    # Strip `from enum import ...` if no longer referenced
    if state.enums:
        tree.body = [
            s for s in tree.body
            if not (isinstance(s, ast.ImportFrom) and s.module == "enum")
        ]

    if state.helpers:
        helper_stmts: list[ast.stmt] = []
        for hsrc in state.helpers.values():
            helper_stmts.extend(ast.parse(hsrc).body)
        insert_at = 0
        while insert_at < len(tree.body) and isinstance(tree.body[insert_at], (ast.Import, ast.ImportFrom)):
            insert_at += 1
        tree.body = [*tree.body[:insert_at], *helper_stmts, *tree.body[insert_at:]]

    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"
