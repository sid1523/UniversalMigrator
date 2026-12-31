"""Independent symbolic checker for signed-i64 affine expression equivalence.

Each certificate records the expressions, input intervals, and the polynomial
and interval bounds of every subexpression. Exact integer arithmetic checks
each intermediate and compares the expressions over the complete input box.
"""

import argparse
import json
from pathlib import Path
from typing import NoReturn

from universal_migrator.frontends.python import RichParser
from universal_migrator.io import write_new_file
from universal_migrator.errors import Unsupported

LO, HI = -(1 << 63), (1 << 63) - 1
CERTIFICATE_FORMAT = 'migrator-affine-v1'


def require(ok, message):
    if not ok:
        raise Unsupported(message)


def parse_expr(source):
    require(type(source) is str, 'expression must be a string')
    parser = RichParser(source + '\n')
    expr = parser.expr()
    parser.end()
    parser.need('<eof>')
    return expr


def affine_bounds(constant, coefficients, domains):
    lower = upper = constant
    for name, coefficient in coefficients.items():
        low, high = domains[name]
        lower += min(coefficient * low, coefficient * high)
        upper += max(coefficient * low, coefficient * high)
    return lower, upper


def canonical(constant, coefficients, domains):
    coefficients = {name: value for name, value in sorted(coefficients.items()) if value}
    lower, upper = affine_bounds(constant, coefficients, domains)
    require(LO <= lower <= upper <= HI, 'cannot prove all signed-64-bit intermediates in range')
    return {'constant': constant, 'coefficients': coefficients, 'bounds': [lower, upper]}


def domains_checked(domains):
    require(isinstance(domains, dict), 'intervals must be an object')
    require(all(type(name) is str for name in domains), 'invalid signed-i64 interval name')
    out = {}
    for name, interval in sorted(domains.items()):
        require(
            isinstance(interval, (tuple, list)) and len(interval) == 2
            and all(type(endpoint) is int for endpoint in interval)
            and LO <= interval[0] <= interval[1] <= HI,
            f'invalid signed-i64 interval for {name!r}',
        )
        out[name] = list(interval)
    return out


def combine_coefficients(left, right, sign):
    return {name: left.get(name, 0) + sign * right.get(name, 0) for name in left.keys() | right.keys()}


def derive(expr, domains):
    kind = expr[0]
    children = []
    rule = kind
    if kind == 'literal' and expr[1] == 'int':
        constant, coefficients = expr[2], {}
    elif kind == 'var':
        name = expr[1]
        require(name in domains, 'missing interval for ' + name)
        constant, coefficients = 0, {name: 1}
    elif kind == 'unary' and expr[1] == '-':
        child = derive(expr[2], domains)
        children = [child]
        rule = 'neg'
        constant = -child['constant']
        coefficients = {name: -value for name, value in child['coefficients'].items()}
    elif kind == 'binary' and expr[1] in ('+', '-', '*'):
        left, right = derive(expr[2], domains), derive(expr[3], domains)
        children = [left, right]
        rule = expr[1]
        a, b = left['coefficients'], right['coefficients']
        x, y = left['constant'], right['constant']
        if rule == '*':
            require(not (a and b), 'non-affine multiplication')
            constant = x * y
            terms, factor = (a, y) if a else (b, x)
            coefficients = {name: value * factor for name, value in terms.items()}
        else:
            sign = 1 if rule == '+' else -1
            constant = x + sign * y
            coefficients = combine_coefficients(a, b, sign)
    else:
        raise Unsupported('only affine integer expressions are supported')
    return {'rule': rule, **canonical(constant, coefficients, domains), 'children': children}


def certify(left, right, domains):
    domains = domains_checked(domains)
    a, b = derive(parse_expr(left), domains), derive(parse_expr(right), domains)
    difference = combine_coefficients(a['coefficients'], b['coefficients'], -1)
    lower, upper = affine_bounds(a['constant'] - b['constant'], difference, domains)
    if (lower, upper) != (0, 0):
        # A linear polynomial reaches both extrema at corners of the input box.
        direction = -1 if lower else 1
        point = {
            name: high if direction * difference.get(name, 0) > 0 else low
            for name, (low, high) in domains.items()
        }
        x = a['constant'] + sum(value * point[name] for name, value in a['coefficients'].items())
        y = b['constant'] + sum(value * point[name] for name, value in b['coefficients'].items())
        raise Unsupported(f'not symbolically equivalent: counterexample {point}: {x} != {y}')
    return {
        'format': CERTIFICATE_FORMAT,
        'left': left,
        'right': right,
        'domains': domains,
        'left_proof': a,
        'right_proof': b,
        'conclusion': 'equal for all integer inputs within specified intervals; every intermediate in i64 range',
    }


def certificates_match(actual, expected):
    """Compare claims as JSON values, with exact types at every level."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return (
            all(type(key) is str for key in actual)
            and actual.keys() == expected.keys()
            and all(certificates_match(actual[key], value) for key, value in expected.items())
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            certificates_match(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def read_proof_json(source):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f'duplicate JSON object key {key!r}')
            result[key] = value
        return result

    def reject_constant(value) -> NoReturn:
        raise Unsupported(f'invalid JSON constant {value}')

    return json.loads(source, object_pairs_hook=unique_object, parse_constant=reject_constant)


def write_certificate(path, certificate):
    payload = json.dumps(certificate, indent=2, sort_keys=True, allow_nan=False) + '\n'
    write_new_file(path, payload.encode('utf-8'))


def verify(cert):
    """Reconstruct the derivation from the source expressions and intervals."""
    if type(cert) is not dict or cert.get('format') != CERTIFICATE_FORMAT:
        return False
    try:
        expected = certify(cert['left'], cert['right'], cert['domains'])
        return certificates_match(cert, expected)
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prove = commands.add_parser('prove')
    prove.add_argument('left')
    prove.add_argument('right')
    prove.add_argument('--domains', required=True)
    prove.add_argument('--output', type=Path, required=True)
    verifier = commands.add_parser('verify')
    verifier.add_argument('certificate', type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == 'verify':
            from universal_migrator.io import read_bounded_text
            ok = verify(read_proof_json(read_bounded_text(args.certificate, 4 * 1024 * 1024)))
            print('valid' if ok else 'invalid')
            return 0 if ok else 2
        cert = certify(args.left, args.right, read_proof_json(args.domains))
        write_certificate(args.output, cert)
    except (ValueError, OSError, TypeError, RecursionError) as err:
        parser.exit(2, 'proof rejected: ' + str(err) + '\n')
    print('proved')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
