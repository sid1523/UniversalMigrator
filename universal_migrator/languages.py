"""The eight frozen languages, their names and their file suffixes."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePath

SOURCE_SUFFIXES: dict[str, tuple[str, ...]] = {
    "c": (".c",),
    "cpp": (".cpp", ".cc", ".cxx"),
    "java": (".java",),
    "csharp": (".cs",),
    "python": (".py",),
    "rust": (".rs",),
    "javascript": (".js", ".mjs", ".cjs"),
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
}
HEADER_SUFFIXES: dict[str, tuple[str, ...]] = {"c": (".h",), "cpp": (".h", ".hh", ".hpp", ".hxx")}
ALL_SUFFIXES: dict[str, tuple[str, ...]] = {
    lang: (*suffixes, *HEADER_SUFFIXES.get(lang, ())) for lang, suffixes in SOURCE_SUFFIXES.items()
}
LANGUAGES = frozenset(SOURCE_SUFFIXES)

_ALIASES = {
    "py": "python", "python3": "python",
    "c++": "cpp", "cxx": "cpp", "cplusplus": "cpp",
    "rs": "rust",
    "cs": "csharp", "c#": "csharp",
    "js": "javascript",
    "ts": "typescript",
}


def normalize_language(name: str) -> str:
    """The frozen name of a language, or the lower-case input when it is not one of them."""
    low = name.strip().lower()
    return _ALIASES.get(low, low)


def has_suffix(path: PurePath, suffixes: Iterable[str]) -> bool:
    """Match a file suffix in any case. ``.C`` alone means C++, as every C++ compiler driver reads it."""
    if path.suffix == ".C":
        return ".cpp" in suffixes
    return path.suffix.lower() in suffixes
