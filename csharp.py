"""Compatibility shim for universal_migrator.frontends.csharp."""
from universal_migrator.frontends.csharp import (
    CSharpEmit as CSharpEmit,
    CSharpParser as CSharpParser,
    _CLASS_MODIFIERS as _CLASS_MODIFIERS,
    _INTEGER as _INTEGER,
    _STRING_START as _STRING_START,
    _decode_string_segment as _decode_string_segment,
    _scan_string as _scan_string,
    lex_csharp as lex_csharp,
    translate_csharp as translate_csharp,
)
