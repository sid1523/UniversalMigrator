"""Regression coverage for JS/TS lexical bindings across target scopes."""
import subprocess
import sys
import unittest

from migrator import translate_universal
from test_uir_projects import NODE, TSC
from universal_migrator.uir.frontends.ecma import parse_ecma


@unittest.skipUnless(NODE and TSC, "requires Node and TypeScript")
class EcmaScopeTests(unittest.TestCase):
    def test_repeated_loop_variables_and_branch_shadowing(self):
        source = """
        function calc(x: number): number {
            let total = 0;
            for (let i = 0; i < 3; i++) total += i;
            for (let i = 0; i < 2; i++) total += i;
            if (x > 0) {
                const x = 8;
                total += x;
            } else {
                const x = 9;
                total += x;
            }
            return total + x;
        }
        console.log(calc(30));
        console.log(calc(-1));
        """
        code = translate_universal(source, "typescript", "python")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                                text=True, check=True, timeout=10)
        self.assertEqual(result.stdout.splitlines(), ["42", "12"])

    def test_unrepresentable_loop_bindings(self):
        for source in (
            "for (var i = 0; i < 2; i++) {}",
            "for (const i = 0; i < 2; i++) {}",
            "for (var item of [1, 2]) {}",
        ):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "loop binding"):
                parse_ecma(source, "javascript", "scope")

    def test_invalid_references_fail_before_emission(self):
        for source in (
            "if (true) { let hidden = 1; } console.log(hidden);",
            "for (let i = 0; i < 3; i++) {} console.log(i);",
            "const x = 2; function f() { let x = x; return x; }",
            "function f(x, x) { return x; }",
            "const n = 1; console.log(n());",
        ):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "unresolved|duplicate"):
                parse_ecma(source, "javascript", "scope")

    def test_array_pop_non_null_inside_class_defining_pop(self):
        source = """
        class Stack {
            private items: number[] = [];
            push(n: number): void { this.items.push(n); }
            pop(): number {
                if (this.items.length === 0) throw new Error("empty");
                return this.items.pop()!;
            }
        }
        const s = new Stack();
        s.push(7);
        s.push(9);
        console.log(s.pop() + s.pop());
        """
        code = translate_universal(source, "typescript", "python")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                                text=True, check=True, timeout=10)
        self.assertEqual(result.stdout.splitlines(), ["16"])
