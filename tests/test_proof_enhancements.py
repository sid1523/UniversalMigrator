"""Regression coverage for certificate validation and bounded proof replay."""

import contextlib
import copy
import io
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from universal_migrator.legacy.frontend import Unsupported
from compiler_pipeline.native import proof
from compiler_pipeline.native import verify_program


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
PYTHON = 'def f(x: int) -> int:\n    return x\n'


def spec(source=PYTHON, language='python', *, optimized=False):
    return {'source': source, 'language': language, 'function': 'f', 'optimized': optimized}


class AffineProofTests(unittest.TestCase):
    def test_equivalence_can_depend_on_singleton_intervals(self):
        for fixed, coefficient in product(range(-3, 4), (-3, -1, 1, 3)):
            with self.subTest(fixed=fixed, coefficient=coefficient):
                certificate = proof.certify(f'{coefficient} * x + y', f'{coefficient * fixed} + y',
                                            {'x': [fixed, fixed], 'y': [-20, 20]})
                self.assertTrue(proof.verify(certificate))
                self.assertNotEqual(certificate['left_proof']['coefficients'], certificate['right_proof']['coefficients'])

    def test_affine_counterexamples_cover_either_nonzero_extreme(self):
        for upper, slope in product(range(1, 8), (-5, -1, 1, 4)):
            expr = f'{slope} * x'
            with self.subTest(expr=expr, upper=upper), self.assertRaisesRegex(
                Unsupported, rf"\{{'x': {upper}\}}: {slope * upper} != 0"
            ):
                proof.certify(expr, '0', {'x': [0, upper]})

    def test_all_intermediates_must_be_in_range(self):
        with self.assertRaisesRegex(Unsupported, 'intermediates'):
            proof.certify('(x + 1) - 1', 'x', {'x': [proof.HI, proof.HI]})

    def test_replay_validates_nested_claim_types(self):
        for constant in range(-4, 5):
            certificate = proof.certify(f'x + ({constant})', f'({constant}) + x', {'x': [0, 2]})
            for value in (float(constant),) + ((bool(constant),) if constant in (0, 1) else ()):
                with self.subTest(constant=constant, value=value):
                    altered = copy.deepcopy(certificate)
                    altered['left_proof']['children'][1]['constant'] = value
                    self.assertFalse(proof.verify(altered))


class FiniteProofTests(unittest.TestCase):
    def test_native_functions_can_omit_program_entry(self):
        sources = (
            ('c', 'int64_t f(int64_t y) { return y; }'),
            ('cpp', 'int64_t f(int64_t y) { return y; }'),
            ('java', 'public class Main { static long f(long y) { return y; } }'),
            ('rust', 'fn f(y: i64) -> i64 { return y; }'),
        )
        for language, source in sources:
            with self.subTest(language=language):
                certificate = verify_program.certify(spec(), spec(source, language), {'x': [-2, 2]})
                self.assertEqual(5, certificate['cases'])
                self.assertTrue(verify_program.verify(certificate))

    def test_replay_validates_top_level_number_claim_types(self):
        certificate = verify_program.certify(spec(), spec(), {'x': [0, 0]})
        for value in (True, 1.0):
            with self.subTest(value=value):
                self.assertFalse(verify_program.verify(dict(certificate, cases=value)))

    def test_total_budget_is_shared_and_per_execution_budget_resets(self):
        with patch.object(verify_program, 'MAX_TOTAL_STEPS', 12):
            certificate = verify_program.certify(spec(), spec(), {'x': [4, 5]}, budget=3)
        self.assertEqual(12, certificate['total_steps'])
        with patch.object(verify_program, 'MAX_TOTAL_STEPS', 11):
            with self.assertRaisesRegex(Unsupported, r'right function f at input \(5,\): total step limit'):
                verify_program.certify(spec(), spec(), {'x': [4, 5]}, budget=3)
        with self.assertRaisesRegex(Unsupported, r'left function f at input \(4,\): execution step limit'):
            verify_program.certify(spec(), spec(), {'x': [4, 5]}, budget=2)

    def test_finite_cli_accepts_budgets_and_keeps_existing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / 'source.py'
            source.write_text(PYTHON, encoding='utf-8')
            output = directory / 'certificate.json'
            args = [
                'prove', str(source), str(source), '--left-lang', 'python', '--right-lang', 'python',
                '--left-fn', 'f', '--right-fn', 'f', '--optimize-left', '--budget', '3',
                '--max-cases', '1', '--domains', '{"x":[0,0]}', '--output', str(output),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, verify_program.main(args))
            original = output.read_bytes()
            certificate = json.loads(original)
            self.assertEqual(3, certificate['budget'])
            self.assertEqual(1, certificate['max_cases'])
            self.assertTrue(certificate['left']['optimized'])
            self.assertNotIn(b'\r\n', original)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                verify_program.main(args)
            self.assertEqual(2, err.exception.code)
            self.assertEqual(original, output.read_bytes())


class CertificateFormatTests(unittest.TestCase):
    def test_existing_v1_examples_replay(self):
        for module, filename in [(proof, 'affine-proof.json'), (verify_program, 'finite-proof.json')]:
            with self.subTest(filename=filename):
                self.assertTrue(module.verify(json.loads((EXAMPLES / filename).read_text(encoding='utf-8'))))

    def test_json_reader_rejects_nested_duplicates_and_nonfinite_constants(self):
        with self.assertRaisesRegex(Unsupported, 'duplicate JSON object key'):
            proof.read_proof_json('{"domains":{"x":[0,0],"x":[1,1]}}')
        with self.assertRaisesRegex(Unsupported, 'invalid JSON constant'):
            proof.read_proof_json('{"x":NaN}')


if __name__ == '__main__':
    unittest.main()
