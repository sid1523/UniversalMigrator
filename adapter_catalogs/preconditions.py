"""Typed compiler prerequisites for native library rule selection."""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Literal


_VALID_OPERATIONS = frozenset((
    'review', 'identity_hint', 'constant_abs', 'constant_popcount',
    'constant_clz', 'constant_ctz', 'constant_bswap',
))


@dataclass(frozen=True)
class LibraryRule:
    symbol: str
    languages: tuple[str,...]
    abis: tuple[str,...]
    arity: int | None
    operation: Literal['review','identity_hint','constant_abs','constant_popcount','constant_clz','constant_ctz','constant_bswap']
    effects: tuple[str,...]
    condition: str


def _load():
    payload = json.loads(Path(__file__).with_name('library_rules.json').read_text(encoding='utf-8'))
    if payload['schema'] != 1:
        raise ValueError('unsupported library rule schema')
    rules = {}
    for row in payload['rules']:
        rule = LibraryRule(row['symbol'],tuple(row['languages']),tuple(row['abis']),row['arity'],
                           row['operation'],tuple(row['effects']),row['condition'])
        if (rule.symbol in rules or rule.operation not in _VALID_OPERATIONS
                or set(rule.languages)-{'c','cpp','rust'} or set(rule.abis)-{'LP64','LLP64','ILP32'}):
            raise ValueError('duplicate or unsupported library rule')
        rules[rule.symbol] = rule
    return rules


RULES = _load()


def library_rules(language):
    """Select the rules whose preconditions can apply to the language."""
    return {symbol:rule for symbol,rule in RULES.items() if language in rule.languages}
