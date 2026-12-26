"""Regression tests for semantics-preserving UIR optimizations."""
import unittest

from universal_migrator.uir.nodes import (
    T_BOOL,
    T_I64,
    T_STR,
    Binary,
    Decl,
    If,
    Intrinsic,
    Lit,
    Return,
    UIRField,
    UIRModule,
    UIRStruct,
    Var,
)
from universal_migrator.uir.optimizer import optimize_uir


def integer(n):
    return Lit(T_I64, n)


def fold(expr):
    module = UIRModule("test", "python", main_body=[Return(expr)])
    return optimize_uir(module).main_body[0].value


class OptimizerTests(unittest.TestCase):
    def test_invalid_shift_is_not_erased_by_multiplication(self):
        for op in ("<<", ">>", ">>>", "**"):
            expr = Binary("*", integer(0), Binary(op, integer(0), integer(-1), T_I64), T_I64)
            self.assertIsInstance(fold(expr), Binary)

    def test_constant_branch_preserves_shadowed_binding(self):
        outer = Decl("x", T_I64, integer(1))
        inner = Decl("x", T_I64, integer(2))
        branch = If(Lit(T_BOOL, False), [], [inner])
        module = UIRModule("test", "cpp", main_body=[outer, branch, Return(Var("x", T_I64))])
        result = optimize_uir(module).main_body
        self.assertEqual(result[1], If(Lit(T_BOOL, True), [inner]))

    def test_empty_string_repeat_huge_integer(self):
        expr = Binary("*", Lit(T_STR, ""), integer(1 << 100), T_STR)
        self.assertIsInstance(fold(expr), Binary)

    def test_surrogate_byte_length_deferred(self):
        expr = Intrinsic("str_byte_len", [Lit(T_STR, "\ud800")], T_I64)
        self.assertIsInstance(fold(expr), Intrinsic)

    def test_safe_shifts_and_field_defaults(self):
        shift = Binary("<<", integer(3), integer(4), T_I64)
        field = UIRField("mask", T_I64, shift)
        optimize_uir(UIRModule("test", "cpp", structs=[UIRStruct("Flags", [field])]))
        self.assertEqual(field.default, integer(48))
        self.assertEqual(fold(Binary(">>", integer(15), integer(2), T_I64)), integer(3))
        for n, count in ((1, 63), (1, 64), (2, -1), (-3, 2)):
            self.assertIsInstance(fold(Binary("<<", integer(n), integer(count), T_I64)), Binary)
