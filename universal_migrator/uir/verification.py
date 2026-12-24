"""Opt-in symbolic checking of typed UIR. Never evaluates user code or contracts."""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
import operator
import time

import z3

from . import nodes as ir
from .optimizer import optimize_uir
from .whole_numbers import RANGES


@dataclass(frozen=True)
class _List:
    ty: ir.UIRType
    length: z3.ArithRef
    data: z3.ArrayRef


def _int(x):
    if not z3.is_int(x):
        raise ValueError("expected an integer")
    return x


def _bool(x):
    if not z3.is_bool(x):
        raise ValueError("expected a boolean")
    return x


def _bounds(x, ty):
    bits = ty.bit_width - int(not ty.is_unsigned)
    return z3.And(x >= (0 if ty.is_unsigned else -(1 << bits)), x < 1 << bits)


def _length(x):
    if not isinstance(x, _List):
        raise ValueError("expected a read-only list parameter")
    return x.length


_ARITH = {"+": operator.add, "-": operator.sub, "*": operator.mul}
_CMP = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
        "==": operator.eq, "!=": operator.ne}
_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Lt: "<", ast.LtE: "<=",
        ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}


def _binary(op, a, b):
    if op in ("==", "!=") and z3.is_bool(a):
        return _CMP[op](a, _bool(b))
    if op in _CMP:
        return _CMP[op](_int(a), _int(b))
    if op in _ARITH:
        return _ARITH[op](_int(a), _int(b))
    raise ValueError(f"unsupported operator {op}")


def _literal(value):
    if type(value) is bool:
        return z3.BoolVal(value)
    if type(value) is int and value.bit_length() <= 128:
        return z3.IntVal(value)
    raise ValueError("expected a boolean or small integer literal")


def _predicate(node, env):
    """Translate a closed, total subset of expressions to math over Z3 integers."""
    if isinstance(node, ast.Name) and node.id in env:
        return env[node.id]
    if isinstance(node, ast.Constant):
        return _literal(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len":
        if len(node.args) == 1 and not node.keywords:
            return _length(_predicate(node.args[0], env))
    if isinstance(node, ast.UnaryOp):
        value = _predicate(node.operand, env)
        if isinstance(node.op, ast.Not):
            return z3.Not(_bool(value))
        if isinstance(node.op, ast.USub):
            return -_int(value)
    if isinstance(node, ast.BoolOp):
        combine = z3.And if isinstance(node.op, ast.And) else z3.Or
        return combine(*(_bool(_predicate(v, env)) for v in node.values))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _binary(_OPS[type(node.op)], _predicate(node.left, env), _predicate(node.right, env))
    if isinstance(node, ast.Compare):
        left = _predicate(node.left, env)
        parts = []
        for op, other in zip(node.ops, node.comparators):
            right = _predicate(other, env)
            parts.append(_binary(_OPS.get(type(op), type(op).__name__), left, right))
            left = right
        return z3.And(*parts)
    raise ValueError(f"unsupported contract expression or unknown name: {ast.unparse(node)}")


def _parse(spec):
    if not isinstance(spec, dict):
        raise ValueError("expected a contract mapping")
    parsed = {}
    for name, clauses in spec.items():
        if not isinstance(name, str) or not isinstance(clauses, dict) or clauses.keys() - {"requires", "ensures"}:
            raise ValueError(f"invalid contract for {name!r}, expected requires and/or ensures")
        parsed[name] = {}
        for key, predicates in clauses.items():
            if not isinstance(predicates, list) or not all(isinstance(p, str) for p in predicates):
                raise ValueError(f"{name}.{key} must be an array of strings")
            parsed[name][key] = []
            for p in predicates:
                if len(p) > 1024 or not p.isascii() or "#" in p:
                    raise ValueError(f"{name}.{key}: expected a short ASCII expression without comments")
                try:
                    tree = ast.parse(p, mode="eval").body
                except SyntaxError as exc:
                    raise ValueError(f"{name}.{key}: invalid predicate {p!r}") from exc
                parsed[name][key].append((p, tree))
    return parsed


def _parameter(p):
    ty = p.ty
    if ty == ir.T_BOOL:
        return z3.Bool(p.name), True
    if ty.is_int:
        x = z3.Int(p.name)
        return x, _bounds(x, ty)
    if ty.kind == "list" and ty.params[0].is_int:
        n = z3.Int(f"len({p.name})")
        data = z3.Array(p.name, z3.IntSort(), z3.BitVecSort(ty.params[0].bit_width))
        return _List(ty, n, data), z3.And(n >= 0, n < 1 << 63)
    raise ValueError(f"unsupported input {p.name}: {ty}")


def _functions(mod):
    result = {}
    for fn in mod.functions:
        if fn.name in result:
            raise ValueError(f"ambiguous function {fn.name}")
        result[fn.name] = fn
    for struct in mod.structs:
        for fn in struct.static_methods:
            name = f"{struct.name}.{fn.name}"
            if name in result:
                raise ValueError(f"ambiguous function {name}")
            result[name] = fn
    return result


class _Checker:
    """One solver per root. Keep assumptions separate from obligations."""

    def __init__(self, functions, spec, deadline, source_lang):
        self.functions = functions
        self.source_lang = source_lang
        self.spec = spec
        self.deadline = deadline
        self.solver = z3.Solver()
        self.inputs = {}
        self.reads = []
        self.stack = []
        self.checks = Counter()
        self.calls = set()
        self.steps = 0

    def _step(self):
        self.steps += 1
        if self.steps > 10000 or time.monotonic() > self.deadline:
            raise ValueError("UIR verification budget exceeded")

    def _solve(self):
        self._step()
        self.solver.set(timeout=max(1, min(3000, int((self.deadline - time.monotonic()) * 1000))))
        status = self.solver.check()
        if status == z3.unknown:
            raise ValueError(f"inconclusive solver result: {self.solver.reason_unknown()}")
        return status

    def prove(self, guard, goal, label):
        self.checks[label] += 1
        violation = z3.simplify(z3.And(guard, z3.Not(goal)))
        if z3.is_false(violation):
            return
        self.solver.push()
        try:
            self.solver.add(violation)
            if self._solve() == z3.sat:
                model = self.solver.model()
                values = []
                for name, x in self.inputs.items():
                    if isinstance(x, _List):
                        name, x = f"len({name})", x.length
                    values.append(f"{name}={model.eval(x, model_completion=True)}")
                for data, i, value, active in self.reads:
                    if z3.is_true(model.eval(active, model_completion=True)):
                        index = model.eval(i, model_completion=True)
                        values.append(f"{data}[{index}]={model.eval(value, model_completion=True)}")
                raise ValueError(f"{' -> '.join(self.stack)} failed {label}, counterexample ({', '.join(values)})")
        finally:
            self.solver.pop()

    def checked(self, value, ty, guard):
        if ty.is_int:
            self.prove(guard, _bounds(_int(value), ty), f"{ty} range")
        elif ty == ir.T_BOOL:
            _bool(value)
        elif not isinstance(value, _List) or value.ty != ty:
            raise ValueError(f"unsupported type or conversion to {ty}")
        return value

    def run(self, name):
        fn = self.functions[name]
        for param in fn.params:
            value, domain = _parameter(param)
            self.inputs[param.name] = value
            self.solver.add(domain)
        for _, predicate in self.spec.get(name, {}).get("requires", []):
            self.solver.add(_bool(_predicate(predicate, self.inputs)))
        if self._solve() != z3.sat:
            raise ValueError("unsatisfiable preconditions")
        return self.call(name, list(self.inputs.values()), z3.BoolVal(True))

    def call(self, name, args, guard):
        if name not in self.functions:
            raise ValueError(f"unverified external call {name}")
        if name in self.stack or len(self.stack) >= 32:
            raise ValueError(f"recursive or excessively deep call to {name}")
        fn = self.functions[name]
        if len(args) != len(fn.params) or not (fn.return_ty.is_int or fn.return_ty == ir.T_BOOL):
            raise ValueError(f"unsupported signature for {name}")
        env = {}
        for p, arg in zip(fn.params, args):
            if p.is_ref or p.default is not None or p.name in env or p.name == "result":
                raise ValueError(f"unsupported parameter {name}.{p.name}")
            env[p.name] = self.checked(arg, p.ty, guard)
        clauses = self.spec.get(name, {})
        if self.stack:
            self.calls.add(name)
            for text, pred in clauses.get("requires", []):
                self.prove(guard, _bool(_predicate(pred, env)), f"{name} requires {text}")
        self.stack.append(name)
        returns = []
        remaining = self.block(fn.body, env.copy(), guard, returns)
        self.prove(remaining, False, "all paths return")
        if not returns:
            raise ValueError(f"missing return in {name}")
        result = returns[-1][1]
        for condition, value in reversed(returns[:-1]):
            result = z3.If(condition, value, result)
        for text, pred in clauses.get("ensures", []):
            goal = _bool(_predicate(pred, {**env, "result": result}))
            self.prove(guard, goal, f"ensures {text}")
        self.stack.pop()
        return result

    def block(self, body, env, guard, returns):
        for st in body:
            self._step()
            if isinstance(st, ir.Return) and st.value is not None:
                value = self.expr(st.value, env, guard)
                ty = self.functions[self.stack[-1]].return_ty
                returns.append((guard, self.checked(value, ty, guard)))
                return z3.BoolVal(False)
            if isinstance(st, ir.If):
                cond = _bool(self.expr(st.cond, env, guard))
                yes, no = env.copy(), env.copy()
                a = self.block(st.then_body, yes, z3.And(guard, cond), returns)
                b = self.block(st.else_body, no, z3.And(guard, z3.Not(cond)), returns)
                for key in env:
                    if yes[key] is not no[key]:
                        env[key] = z3.If(cond, yes[key], no[key])
                guard = z3.simplify(z3.Or(a, b))
            elif isinstance(st, ir.Decl) and st.init is not None:
                if st.name in env or not (st.ty.is_int or st.ty == ir.T_BOOL):
                    raise ValueError(f"unsupported shadowing or non-scalar local {st.name}")
                env[st.name] = self.checked(self.expr(st.init, env, guard), st.ty, guard)
            elif isinstance(st, (ir.Assign, ir.AugAssign)) and isinstance(st.target, ir.Var):
                var = st.target
                if var.name not in env or isinstance(env[var.name], _List):
                    raise ValueError(f"unsupported assignment to {var.name}")
                if isinstance(st, ir.AugAssign) and st.op == "/" and self.source_lang in (
                    "python", "javascript", "typescript"
                ):
                    raise ValueError("unsupported floating division assignment")
                rhs = st.value if isinstance(st, ir.Assign) else ir.Binary(st.op, var, st.value, var.ty)
                env[var.name] = self.checked(self.expr(rhs, env, guard), var.ty, guard)
            elif isinstance(st, ir.Throw):
                self.prove(guard, False, "no error raised")
                return z3.BoolVal(False)
            else:
                raise ValueError(f"unsupported statement {type(st).__name__} in {self.stack[-1]}")
        return guard

    def expr(self, e, env, guard):
        self._step()
        if isinstance(e, ir.Var) and e.name in env:
            return env[e.name]
        if isinstance(e, ir.Lit):
            value = _literal(e.value)
        elif isinstance(e, ir.Cast):
            value = self.expr(e.expr, env, guard)
        elif isinstance(e, ir.Unary) and e.op in ("!", "-", "+"):
            a = self.expr(e.operand, env, guard)
            value = z3.Not(_bool(a)) if e.op == "!" else (-_int(a) if e.op == "-" else _int(a))
        elif isinstance(e, ir.Ternary):
            cond = _bool(self.expr(e.cond, env, guard))
            a = self.expr(e.then_expr, env, z3.And(guard, cond))
            b = self.expr(e.else_expr, env, z3.And(guard, z3.Not(cond)))
            if isinstance(a, _List) or isinstance(b, _List):
                raise ValueError("unsupported list selection")
            value = z3.If(cond, a, b)
        elif isinstance(e, (ir.Call, ir.StaticCall)):
            name = e.callee if isinstance(e, ir.Call) else f"{e.owner}.{e.method}"
            args = [self.expr(arg, env, guard) for arg in e.args]
            if name == "_um_fit":   # the check that Rust's sums fit their type, made by whole_numbers.py
                least, most = (arg.value for arg in e.args[1:])
                kind = next((k for k, limits in RANGES.items() if limits == (least, most)), "integer")
                self.prove(guard, z3.And(least <= _int(args[0]), args[0] <= most), f"{kind} range")
                value = args[0]
            elif name in ("_um_divisor", "_um_divisor_of"):   # made by source_checks.py
                value = _int(args[-2] if name == "_um_divisor_of" else args[0])
                self.prove(guard, value != 0, "nonzero divisor")
                if name == "_um_divisor_of":
                    self.prove(guard, z3.Or(value != -1, args[0] != args[2]), "quotient range")
            else:
                value = self.call(name, args, guard)
        elif isinstance(e, ir.Index):
            xs = self.expr(e.receiver, env, guard)
            i = _int(self.expr(e.index, env, guard))
            self.prove(guard, z3.And(0 <= i, i < _length(xs)), "index in bounds")
            value = z3.BV2Int(xs.data[i], is_signed=not xs.ty.params[0].is_unsigned)
            self.reads.append((xs.data, i, value, guard))
        elif isinstance(e, ir.Intrinsic) and e.name == "list_len":
            value = _length(self.expr(e.args[0], env, guard))
        elif isinstance(e, ir.Intrinsic) and e.name == "abs":
            value = z3.Abs(_int(self.expr(e.args[0], env, guard)))
        elif isinstance(e, ir.Intrinsic) and e.name in ("min", "max"):
            a, b = (_int(self.expr(x, env, guard)) for x in e.args)
            value = z3.If(a < b if e.name == "min" else a > b, a, b)
        elif isinstance(e, ir.Intrinsic) and e.name in ("fdiv", "fmod_py"):
            a, b = (_int(self.expr(x, env, guard)) for x in e.args)
            self.prove(guard, b != 0, "nonzero divisor")
            q = z3.If(b > 0, a / b, (-a) / (-b))
            value = q if e.name == "fdiv" else a - b * q
        elif isinstance(e, ir.Binary):
            a = self.expr(e.left, env, guard)
            if e.op in ("&&", "||"):
                is_and = e.op == "&&"
                active = _bool(a) if is_and else z3.Not(_bool(a))
                b = _bool(self.expr(e.right, env, z3.And(guard, active)))
                value = z3.And(a, b) if is_and else z3.Or(a, b)
            else:
                b = self.expr(e.right, env, guard)
                if e.op == "//":
                    self.prove(guard, _int(b) != 0, "nonzero divisor")
                    value = z3.If(b > 0, _int(a) / b, (-a) / (-b))
                elif e.op in ("/", "%"):
                    self.prove(guard, _int(b) != 0, "nonzero divisor")
                    magnitude = z3.Abs(_int(a)) / z3.Abs(b)
                    q = z3.If((a < 0) == (b < 0), magnitude, -magnitude)
                    self.checked(q, e.ty, guard)
                    value = q if e.op == "/" else a - b * q
                else:
                    value = _binary(e.op, a, b)
        else:
            raise ValueError(f"unsupported expression {type(e).__name__} in {self.stack[-1]}")
        return self.checked(value, e.ty, guard)


def verify_uir(mod: ir.UIRModule, contracts: dict, *, optimize: bool = False) -> dict:
    """Check named roots on inferred UIR, optionally optimizing in place and rechecking."""
    spec = _parse(contracts)
    functions = _functions(mod)
    roots = sorted(spec or {fn.name for fn in mod.functions if not fn.name.startswith("_um_")})   # the checks the pipeline adds are proved where they are called
    if not roots:
        raise ValueError("no top-level functions to verify")
    if missing := set(roots) - functions.keys():
        raise ValueError("unknown contract function: " + ", ".join(sorted(missing)))
    if any(r["method"] == "identifier_correction" for r in mod.resolutions):
        raise ValueError("UIR verification rejects guessed identifiers")

    deadline = time.monotonic() + 30
    rows = {}
    original = {}
    for stage in (["before", "after"] if optimize else ["before"]):
        if stage == "after":
            optimize_uir(mod)
            functions = _functions(mod)
        for name in roots:
            try:
                if name not in functions:
                    raise ValueError("optimizer removed function")
                fn = functions[name]
                signature = ([(p.name, p.ty) for p in fn.params], fn.return_ty)
                checker = _Checker(functions, spec, deadline, mod.source_lang)
                result = checker.run(name)
                if stage == "before":
                    original[name] = signature, result
                    rows[name] = {
                        "parameters": {p.name: str(p.ty) for p in fn.params},
                        "returns": str(fn.return_ty),
                        "read_only": [p.name for p in fn.params if p.ty.kind == "list"],
                        "contracts": contracts.get(name, {}),
                    }
                else:
                    old_signature, old_result = original[name]
                    if old_signature != signature:
                        raise ValueError("optimizer changed signature")
                    checker.prove(True, result == old_result, "optimizer preserves result")
                rows[name][stage] = {"proved": dict(checker.checks), "callees": sorted(checker.calls)}
            except (ValueError, z3.Z3Exception) as exc:
                raise ValueError(f"UIR verification {name} ({stage} optimization): {exc}") from exc
    return {
        "schema": "uir-verification-v1", "solver": f"Z3 {z3.get_version_string()}",
        "scope": "typed UIR only, excludes source lowering, main body and target emission",
        "optimizer_checked": optimize, "functions": rows,
        "other_functions": sorted(functions.keys() - set(roots)),
    }
