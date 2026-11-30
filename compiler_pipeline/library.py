"""Declarative registry. Only compiler intrinsics have executable rules.
Ordinary libc names are review candidates, never silently treated as builtins.
"""
from pathlib import Path
import json
import semantic_core as core


def load():
    payload = json.loads(Path(__file__).with_name('library_rules.json').read_text())
    if payload['schema'] != 1:
        raise ValueError('unsupported rule schema')
    rules = {}
    for rule in payload['rules']:
        name = rule['symbol']
        if name in rules or rule['operation'] not in ('review', 'identity_hint', 'constant_abs'):
            raise ValueError('duplicate or unsupported library rule')
        rules[name] = rule
    return rules


RULES = load()


def lookup(symbol, profile):
    rule = RULES.get(symbol)
    if rule and profile.language in rule['languages'] and profile.abi in rule['abis']:
        return rule
    return None


def rewrite(symbol, args, result, profile, span, *, compiler_builtin):
    rule = lookup(symbol, profile)
    if not rule or not compiler_builtin or rule['operation'] == 'review':
        return None
    if len(args) != rule['arity']:
        raise core.SemanticError('LIBRARY_CONTRACT_UNPROVEN', symbol)
    op = rule['operation']
    if op == 'identity_hint' and args[0].type == result and args[1].kind == 'literal':
        return args[0]
    if (op == 'constant_abs' and args[0].kind == 'literal' and
            args[0].type == result == core.IntegerType(32, True) and args[0].value != result.lo):
        return core.Expr('literal', result, value=abs(args[0].value), span=span)
    raise core.SemanticError('LIBRARY_CONTRACT_UNPROVEN', symbol + ': ' + rule['condition'])
