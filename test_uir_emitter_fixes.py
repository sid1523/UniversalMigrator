"""Execution regressions for generated Python expressions."""
import math
import unittest

from universal_migrator.uir.emitters.python_emit import PY_RUNTIME, PythonEmitter
from universal_migrator.uir.nodes import (
    AugAssign, Binary, Call, Intrinsic, Lit, T_F64, T_I32, T_I64, Var,
)


class PythonEmitterTests(unittest.TestCase):
    def setUp(self):
        self.emitter = PythonEmitter()
        self.env = {}
        exec(PY_RUNTIME, self.env)

    def run_expr(self, node):
        return eval(self.emitter.expr(node), self.env)

    def test_coalescing_is_lazy_and_evaluates_once(self):
        values = iter([0, None])
        self.env.update(read=lambda: next(values), fallback=self.fail)
        node = Binary("??", Call("read", []), Call("fallback", []))
        self.assertEqual(self.run_expr(node), 0)
        self.env["fallback"] = lambda: 12
        self.assertEqual(self.run_expr(node), 12)

    def test_list_find_preserves_evaluation_order(self):
        calls = []
        self.env.update(items=lambda: calls.append("items") or [2, 3],
                        key=lambda: calls.append("key") or 3)
        node = Intrinsic("list_find", [Call("items", []), Call("key", [])])
        self.assertEqual(self.run_expr(node), 1)
        self.assertEqual(calls, ["items", "key"])
        self.env["key"] = lambda: 4
        self.assertEqual(self.run_expr(node), -1)

    def test_float_special_values(self):
        for x in (math.inf, -math.inf):
            self.assertEqual(self.run_expr(Lit(T_F64, x)), x)
        self.assertTrue(math.isnan(self.run_expr(Lit(T_F64, math.nan))))

    def test_managed_shift_counts(self):
        for lang in ("java", "csharp"):
            self.emitter.source_lang = lang
            for ty, width in ((T_I32, 32), (T_I64, 64)):
                for op, n, expected in ((">>>", width, -1), (">>>", -1, 1),
                                        ("<<", width + 1, -2), (">>", -1, -1)):
                    self.env["x"] = -1
                    x, count = Var("x", ty), Lit(T_I32, n)
                    self.assertEqual(self.run_expr(Binary(op, x, count, ty)), expected)
                    code = self.emitter.stmts([AugAssign(x, op, count)], indent=0)
                    exec("\n".join(code), self.env)
                    self.assertEqual(self.env["x"], expected)
