"""Exhaustive equivalence certificates for original checked-i64 scalar IR.

An independent interpreter executes every integer tuple in the input box.
Both functions must return normally and agree on every tuple within the step
budget. The certificate describes scalar IR behavior on that domain.
"""

import argparse
import hashlib
import itertools
import json
import math
import operator
from pathlib import Path

from compiler_pipeline.native.proof import (
    certificates_match,
    domains_checked,
    read_proof_json,
    require,
    write_certificate,
)
from universal_migrator.legacy.frontend import Parser, Unsupported
from universal_migrator.legacy.optimizer import HI, LO, optimize
from universal_migrator.legacy.semantic import IR

LANGS = ('python', 'c', 'cpp', 'java', 'rust')
CERTIFICATE_FORMAT = 'migrator-finite-ir-v1'
DEFAULT_BUDGET = 20_000
DEFAULT_CASES = 10_000
MAX_EXECUTION_STEPS = 100_000
MAX_CASES = 100_000
MAX_TOTAL_STEPS = 20_000_000
MAX_RECURSION_DEPTH = 100
COMPARISONS = {
    '==': operator.eq, '!=': operator.ne, '<': operator.lt,
    '<=': operator.le, '>': operator.gt, '>=': operator.ge,
}


def checked(value):
    require(type(value) is int and LO <= value <= HI, 'arithmetic outside checked i64 domain')
    return value


class Eval:
    _BREAK = object()
    _CONTINUE = object()

    def __init__(self, ir, budget):
        self.functions = {name: (params, body) for name, params, body in ir.funcs}
        self.budget = budget
        self.step_limit = budget
        self.limit_diagnostic = 'execution step limit exceeded; proof inconclusive'
        self.depth = 0
        self.steps = 0

    def run(self, name, args, remaining_steps):
        self.steps = 0
        self.step_limit = min(self.budget, remaining_steps)
        self.limit_diagnostic = (
            'total step limit exceeded; proof inconclusive'
            if remaining_steps < self.budget else 'execution step limit exceeded; proof inconclusive'
        )
        return self.call(name, args)

    def tick(self):
        self.steps += 1
        require(self.steps <= self.step_limit, self.limit_diagnostic)

    def call(self, name, args):
        self.tick()
        require(self.depth < MAX_RECURSION_DEPTH, 'recursion bound exceeded; proof inconclusive')
        self.depth += 1
        try:
            params, body = self.functions[name]
            require(len(args) == len(params), 'argument count mismatch')
            result = self.block(body, dict(zip(params, args)))
            require(result is not self._BREAK and result is not self._CONTINUE, 'loop control outside loop')
            require(result is not None, 'function did not return')
            return result
        finally:
            self.depth -= 1

    def expr(self, expr, env):
        self.tick()
        kind = expr[0]
        if kind in ('lit', 'bool'):
            return expr[1]
        if kind == 'var':
            return env[expr[1]]
        if kind == 'call':
            return self.call(expr[1], [self.expr(arg, env) for arg in expr[2]])
        if kind == 'logic':
            left, right = expr[2]
            value = self.expr(left, env)
            if expr[1] == '&&':
                return value and self.expr(right, env)
            return value or self.expr(right, env)
        if kind == 'not':
            return not self.expr(expr[1], env)
        if kind == 'neg':
            return checked(-self.expr(expr[1], env))
        if kind == 'cmp':
            return COMPARISONS[expr[1]](self.expr(expr[2], env), self.expr(expr[3], env))

        left, right = self.expr(expr[1], env), self.expr(expr[2], env)
        if kind == 'add':
            return checked(left + right)
        if kind == 'sub':
            return checked(left - right)
        if kind == 'mul':
            return checked(left * right)
        require(right != 0, 'division by zero; proof inconclusive')
        if kind == 'div':
            return checked(left // right)
        if kind == 'mod':
            return checked(left % right)
        if kind in ('tdiv', 'tmod'):
            quotient = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                quotient = -quotient
            return checked(quotient if kind == 'tdiv' else left - quotient * right)
        raise Unsupported('unknown expression ' + kind)

    def block(self, body, env):
        for statement in body:
            self.tick()
            kind = statement[0]
            if kind == 'set':
                env[statement[1]] = self.expr(statement[2], env)
            elif kind == 'return':
                return self.expr(statement[1], env)
            elif kind == 'break':
                return self._BREAK
            elif kind == 'continue':
                return self._CONTINUE
            elif kind == 'if':
                branch = statement[2] if self.expr(statement[1], env) else statement[3]
                result = self.block(branch, env)
                if result is not None:
                    return result
            elif kind == 'while':
                while self.expr(statement[1], env):
                    self.tick()
                    result = self.block(statement[2], env)
                    if result is self._BREAK:
                        break
                    if result is self._CONTINUE:
                        continue
                    if result is not None:
                        return result
            else:
                raise Unsupported('effectful or unsupported function statement ' + kind)
        return None


def load(source, lang, function, *, optimized):
    require(
        type(lang) is str and lang in LANGS and type(source) is str and type(function) is str,
        'invalid source/language/function',
    )
    ir = IR(Parser(source, lang).program(require_entry=False))
    require(function in ir.sigs, 'unknown function ' + function)
    if optimized:
        optimize(ir)
    return ir, next(params for name, params, _ in ir.funcs if name == function)


def load_spec(spec):
    require(
        isinstance(spec, dict) and set(spec) == {'source', 'language', 'function', 'optimized'}
        and type(spec['optimized']) is bool,
        'invalid program specification',
    )
    return load(spec['source'], spec['language'], spec['function'], optimized=spec['optimized'])


def evaluate_case(evaluator, function, args, side, remaining_steps):
    try:
        return evaluator.run(function, args, remaining_steps)
    except Unsupported as err:
        raise Unsupported(f'{side} function {function} at input {args}: {err}') from err
    except RecursionError as err:
        raise Unsupported(
            f'{side} function {function} at input {args}: interpreter stack exhausted; proof inconclusive'
        ) from err


def certify(left, right, domains, *, budget=DEFAULT_BUDGET, max_cases=DEFAULT_CASES):
    require(type(budget) is int and 1 <= budget <= MAX_EXECUTION_STEPS, 'invalid per-execution budget')
    require(type(max_cases) is int and 1 <= max_cases <= MAX_CASES, 'invalid case limit')
    left_ir, left_params = load_spec(left)
    right_ir, right_params = load_spec(right)
    require(len(left_params) == len(right_params), 'function arity mismatch')
    domains = domains_checked(domains)
    require(set(left_params) == set(domains), 'input intervals must match left parameter names')

    count = math.prod(domains[name][1] - domains[name][0] + 1 for name in left_params)
    require(count <= max_cases, 'finite domain exceeds case limit; proof inconclusive')
    axes = (range(domains[name][0], domains[name][1] + 1) for name in left_params)
    left_eval, right_eval = Eval(left_ir, budget), Eval(right_ir, budget)
    left_function, right_function = left['function'], right['function']
    outcome = hashlib.sha256()
    steps = 0
    for args in itertools.product(*axes):
        x = evaluate_case(left_eval, left_function, args, 'left', MAX_TOTAL_STEPS - steps)
        steps += left_eval.steps
        y = evaluate_case(right_eval, right_function, args, 'right', MAX_TOTAL_STEPS - steps)
        steps += right_eval.steps
        require(x == y, f'counterexample {args}: {x} != {y}')
        outcome.update((json.dumps([args, x], separators=(',', ':')) + '\n').encode('utf-8'))
    return {
        'format': CERTIFICATE_FORMAT,
        'left': dict(left),
        'right': dict(right),
        'domains': domains,
        'budget': budget,
        'max_cases': max_cases,
        'cases': count,
        'total_steps': steps,
        'outcome_sha256': outcome.hexdigest(),
        'conclusion': (
            'equal normal returns for every tuple in this finite domain under checked-i64 scalar IR semantics; '
            'no code-generator or general-program proof'
        ),
    }


def verify(cert):
    if type(cert) is not dict or cert.get('format') != CERTIFICATE_FORMAT:
        return False
    try:
        expected = certify(
            cert['left'], cert['right'], cert['domains'], budget=cert['budget'], max_cases=cert['max_cases'],
        )
        return certificates_match(cert, expected)
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prove = commands.add_parser('prove')
    prove.add_argument('left', type=Path)
    prove.add_argument('right', type=Path)
    for side in ('left', 'right'):
        prove.add_argument(f'--{side}-lang', required=True, choices=LANGS)
        prove.add_argument(f'--{side}-fn', required=True)
        prove.add_argument(f'--optimize-{side}', action='store_true')
    prove.add_argument('--domains', required=True)
    prove.add_argument('--budget', type=int, default=DEFAULT_BUDGET, help='maximum steps per function execution')
    prove.add_argument('--max-cases', type=int, default=DEFAULT_CASES, help='maximum input tuples')
    prove.add_argument('--output', required=True, type=Path)
    verifier = commands.add_parser('verify')
    verifier.add_argument('certificate', type=Path)
    args = parser.parse_args(argv)

    try:
        from universal_migrator.io import read_bounded_bytes, read_bounded_text
        if args.command == 'verify':
            ok = verify(read_proof_json(read_bounded_text(args.certificate, 4 * 1024 * 1024)))
            print('valid' if ok else 'invalid')
            return 0 if ok else 2
        left = {
            'source': read_bounded_bytes(args.left, 4 * 1024 * 1024).decode('utf-8'), 'language': args.left_lang,
            'function': args.left_fn, 'optimized': args.optimize_left,
        }
        right = {
            'source': read_bounded_bytes(args.right, 4 * 1024 * 1024).decode('utf-8'), 'language': args.right_lang,
            'function': args.right_fn, 'optimized': args.optimize_right,
        }
        cert = certify(left, right, read_proof_json(args.domains), budget=args.budget, max_cases=args.max_cases)
        write_certificate(args.output, cert)
    except (ValueError, OSError, TypeError, RecursionError) as err:
        parser.exit(2, 'proof rejected: ' + str(err) + '\n')
    print(f"proved on {cert['cases']} input tuples")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
