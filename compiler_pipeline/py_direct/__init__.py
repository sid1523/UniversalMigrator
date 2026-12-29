"""Direct Python route: CPython ``ast``, whole-program type inference, one emitter per target."""
from __future__ import annotations

import ast

from .types import Unsupported
from .walker import Walker

TARGETS = ("javascript", "typescript", "rust", "cpp")


def translate(source: str, target: str, *, adapters=None) -> str:
    """The program in the target language, or :class:`Unsupported`."""
    program = Walker(ast.parse(source), target, adapters=adapters).build()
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


def migrate(sources, destination, *, target: str, **options) -> dict[str, object]:
    """Run the compiler-backed direct Python route and write outputs + report."""
    from .route import migrate as _migrate
    return _migrate(sources, destination, target=target, **options)


__all__ = ["TARGETS", "Unsupported", "migrate", "translate"]
