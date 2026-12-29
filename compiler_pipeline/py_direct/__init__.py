"""Direct Python route: CPython ``ast``, whole-program type inference, one emitter per target."""
from __future__ import annotations

import ast
import sys

from .types import Unsupported
from .walker import Walker

TARGETS = ("javascript", "typescript", "rust", "cpp")


def translate(source: str, target: str) -> str:
    """The program in the target language, or :class:`Unsupported`."""
    program = Walker(ast.parse(source), target).build()
    if target in ("javascript", "typescript"):
        from .ecma import Ecma
        return Ecma(program, typed=target == "typescript").program()
    if target == "rust":
        from .rust import Rust
        return Rust(program).program()
    if target == "cpp":
        from .cpp import Cpp
        return Cpp(program).program()
    raise Unsupported(None, f"no direct route to {target}")


__all__ = ["TARGETS", "Unsupported", "translate"]
del sys
