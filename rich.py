"""Compatibility API for callers of the original portable compiler module."""
from backend import C_RUNTIME, CSHARP_RUNTIME, JAVA_RUNTIME, PY_RUNTIME, RUST_RUNTIME
from universal_migrator.emit.portable import RichEmit
from universal_migrator.emit.runtime import C_EXTRA, C_TEXT_INT, CPP_EXTRA, CSHARP_EXTRA, JAVA_EXTRA, PY_EXTRA, RUST_EXTRA
from universal_migrator.frontends.python import (
    OPS, TYPES, RichParser, always_returns, falls_through, has_declaration, lex,
    lowercase_boolean, native_array_copy, native_array_fill, native_array_foreach,
    native_array_update, string, unshadowed_builtins, with_loop_update,
)
from universal_migrator.ir.portable import TypedIR
from universal_migrator.portable import translate_modules

__all__ = [
    'C_EXTRA', 'C_RUNTIME', 'C_TEXT_INT', 'CPP_EXTRA', 'CSHARP_EXTRA', 'CSHARP_RUNTIME',
    'JAVA_EXTRA', 'JAVA_RUNTIME', 'OPS', 'PY_EXTRA', 'PY_RUNTIME', 'RUST_EXTRA', 'RUST_RUNTIME',
    'RichEmit', 'RichParser', 'TYPES', 'TypedIR', 'always_returns', 'falls_through',
    'has_declaration', 'lex', 'lowercase_boolean', 'native_array_copy', 'native_array_fill',
    'native_array_foreach', 'native_array_update', 'string', 'translate_modules',
    'unshadowed_builtins', 'with_loop_update',
]
