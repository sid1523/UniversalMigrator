"""Source frontends for UIR."""
from __future__ import annotations

import pathlib

from universal_migrator.uir.frontends.c_cpp_fe import CCppFrontend
from universal_migrator.uir.frontends.csharp_fe import parse_csharp_to_uir
from universal_migrator.uir.frontends.java_fe import JavaFrontend, parse_java_to_uir
from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
from universal_migrator.uir.nodes import UIRModule


def parse_to_uir(
    source: str,
    source_lang: str,
    module_name: str = "module",
    *,
    include_dirs: list[pathlib.Path] | None = None,
    defines: dict[str, str] | None = None,
    current_file: pathlib.Path | None = None,
    read_include=None,
) -> UIRModule:
    if source_lang in ("javascript", "typescript"):
        from universal_migrator.uir.frontends.ecma import parse_ecma
        return parse_ecma(source, source_lang, module_name)
    if source_lang == "python":
        return parse_python_to_uir(source, module_name)
    if source_lang in ("c", "cpp"):
        return CCppFrontend(source, source_lang, module_name, include_dirs, defines, current_file,
                            read_include=read_include).parse()
    if source_lang == "java":
        if current_file and "Math" in source and current_file.with_name("Math.java").is_file():
            return JavaFrontend(source, module_name, sibling_math=True).parse()
        return parse_java_to_uir(source, module_name)
    if source_lang == "rust":
        return parse_rust_to_uir(source, module_name)
    if source_lang == "csharp":
        return parse_csharp_to_uir(source, module_name)
    raise ValueError(f"Unsupported source language: {source_lang}")


__all__ = [
    "parse_to_uir", "parse_python_to_uir", "parse_c_to_uir", "parse_cpp_to_uir",
    "parse_java_to_uir", "parse_rust_to_uir", "parse_csharp_to_uir",
]
