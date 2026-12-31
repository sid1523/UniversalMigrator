"""Declarative registry. Only compiler intrinsics have executable rules.
Ordinary libc names are review candidates, never silently treated as builtins.
"""
from copy import deepcopy
from functools import lru_cache

import compiler_pipeline.native.semantic_core as core
from adapter_catalogs.preconditions import RULES
from universal_migrator.stdlib_registry import render_template, template_fields

_CATALOG_CACHE: dict[str, dict[str, dict]] = {}


def _load_language_operations(language: str) -> dict[str, dict]:
    cached = _CATALOG_CACHE.get(language)
    if cached is not None:
        return cached
    from adapter_catalogs import c, cpp, csharp, java, python, rust
    from universal_migrator.stdlib_registry import as_adapter_operations

    native = {
        'c': c.OPERATIONS,
        'cpp': cpp.OPERATIONS,
        'rust': rust.OPERATIONS,
        'python': python.OPERATIONS,
        'java': java.OPERATIONS,
        'csharp': csharp.OPERATIONS,
    }
    if language not in native:
        raise core.SemanticError('CATALOG_LANGUAGE_UNSUPPORTED', str(language))
    # Native catalog entries take precedence over unified stdlib defaults so
    # strict native contracts (e.g. C/C++/Rust FFI & ABI rules) stay untouched.
    merged = native[language]
    if language in ('c', 'cpp', 'rust'):
        merged = {**as_adapter_operations(language), **merged}
    _CATALOG_CACHE[language] = merged
    return merged


@lru_cache(maxsize=256)
def _catalog_bindings_cached(source, target, categories):
    source_operations = _load_language_operations(source)
    target_operations = _load_language_operations(target)
    prefixes = tuple(category + '.' for category in categories)
    pairs = {}
    ambiguous = set()
    for operation, rule in source_operations.items():
        if operation not in target_operations or not operation.startswith(prefixes):
            continue
        target_rule = target_operations[operation]
        for symbol in rule['symbols']:
            if symbol in pairs:
                ambiguous.add(symbol)
            pairs[symbol] = operation, rule, target_rule
    if ambiguous:
        return {symbol: binding for symbol, binding in pairs.items() if symbol not in ambiguous}
    return pairs


def catalog_bindings(source, target, categories):
    """Index unambiguous, catalogued source bindings with a target contract across all 6 languages."""
    return deepcopy(_catalog_bindings_cached(source, target, tuple(categories)))


def lookup(symbol, profile):
    rule = RULES.get(symbol)
    if rule and profile.language in rule.languages and profile.abi in rule.abis:
        return rule
    return None


def catalog_lower_operation(source, target, symbol, arguments, *, categories=('integer', 'compare', 'bool', 'math.f64', 'c_memory')):
    """Lower a single unambiguous catalogued source call to its target template."""
    bindings = _catalog_bindings_cached(source, target, tuple(categories))
    if symbol not in bindings:
        raise core.SemanticError('CATALOG_OPERATION_UNRESOLVED', f'{source}->{target}: {symbol}')
    operation, _src_rule, dst_rule = bindings[symbol]
    expected_params, expected_set = template_fields(dst_rule['template'])
    if not isinstance(arguments, dict) or arguments.keys() != expected_set:
        raise core.SemanticError('CATALOG_ARGUMENTS_MISMATCH', f'{operation}: expected {list(expected_params)}')
    try:
        rendered = render_template(dst_rule['template'], arguments)
    except ValueError as exc:
        raise core.SemanticError('CATALOG_ARGUMENTS_MISMATCH', f'{operation}: {exc}') from exc
    return {
        'operation': operation,
        'source_symbol': symbol,
        'target_expression': rendered,
        'target_headers': list(dst_rule.get('imports', dst_rule.get('headers', ()))),
        'preconditions': list(dst_rule.get('requirements', dst_rule.get('preconditions', ()))),
    }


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
            args[0].type == result and result.signed and args[0].value != result.lo):
        return core.Expr('literal', result, value=abs(args[0].value), span=span)
    if op == 'constant_popcount' and args[0].kind == 'literal' and not args[0].type.signed and args[0].type.width == 32:
        return core.Expr('literal', result, value=args[0].value.bit_count(), span=span)
    if op == 'constant_clz' and args[0].kind == 'literal' and not args[0].type.signed and args[0].type.width == 32 and args[0].value != 0:
        return core.Expr('literal', result, value=32 - args[0].value.bit_length(), span=span)
    if op == 'constant_ctz' and args[0].kind == 'literal' and not args[0].type.signed and args[0].type.width == 32 and args[0].value != 0:
        low = args[0].value & -args[0].value
        return core.Expr('literal', result, value=low.bit_length() - 1, span=span)
    if op == 'constant_bswap' and args[0].kind == 'literal' and not args[0].type.signed and args[0].type == result and result.width in (16, 32, 64):
        nbytes = result.width // 8
        swapped = int.from_bytes(args[0].value.to_bytes(nbytes, 'big'), 'little')
        return core.Expr('literal', result, value=swapped, span=span)
    raise core.SemanticError('LIBRARY_CONTRACT_UNPROVEN', symbol + ': ' + rule.condition)
