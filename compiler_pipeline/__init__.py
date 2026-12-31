"""Compiler pipeline package with lazy exports for LIR, verification, and analysis modules."""
from importlib import import_module as _import_module

_LAZY_SUBMODULES = frozenset(('lir', 'memory_model', 'ir_verify', 'mir', 'certificate', 'points_to'))

__all__ = sorted(_LAZY_SUBMODULES)


def __getattr__(name: str):
    if name in _LAZY_SUBMODULES:
        mod = _import_module(f'{__name__}.{name}')
        globals()[name] = mod
        return mod
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def __dir__():
    return sorted(globals().keys() | _LAZY_SUBMODULES)
