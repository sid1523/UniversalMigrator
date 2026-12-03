"""Declarative registry. Only compiler intrinsics have executable rules.
Ordinary libc names are review candidates, never silently treated as builtins.
"""
from adapter_catalogs.preconditions import RULES
import semantic_core as core


def catalog_bindings(source, target, categories):
    """Index unambiguous, catalogued source bindings with a target contract."""
    from adapter_catalogs import c, cpp, rust

    catalogs = {'c':c.OPERATIONS,'cpp':cpp.OPERATIONS,'rust':rust.OPERATIONS}
    source_operations,target_operations = catalogs[source],catalogs[target]
    pairs = {}
    ambiguous = set()
    for operation, rule in source_operations.items():
        if operation not in target_operations or not any(operation.startswith(category+'.') for category in categories):
            continue
        for symbol in rule['symbols']:
            if symbol in pairs:
                ambiguous.add(symbol)
            pairs[symbol] = operation,rule,target_operations[operation]
    return {symbol:binding for symbol,binding in pairs.items() if symbol not in ambiguous}


def lookup(symbol, profile):
    rule = RULES.get(symbol)
    if rule and profile.language in rule.languages and profile.abi in rule.abis:
        return rule
    return None


def rewrite(symbol, args, result, profile, span, *, compiler_builtin):
    rule = lookup(symbol, profile)
    if not rule or not compiler_builtin or rule.operation == 'review':
        return None
    if len(args) != rule.arity:
        raise core.SemanticError('LIBRARY_CONTRACT_UNPROVEN', symbol)
    op = rule.operation
    if op == 'identity_hint' and args[0].type == result and args[1].kind == 'literal':
        return args[0]
    if (op == 'constant_abs' and args[0].kind == 'literal' and
            args[0].type == result == core.IntegerType(32, True) and args[0].value != result.lo):
        return core.Expr('literal', result, value=abs(args[0].value), span=span)
    raise core.SemanticError('LIBRARY_CONTRACT_UNPROVEN', symbol + ': ' + rule.condition)
