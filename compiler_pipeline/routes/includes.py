"""Find the header directories of a C or C++ project from its own ``#include`` lines.

A build system passes ``-I`` flags; someone who hands over a few source files has none. Every header that an
``#include`` names and that exists exactly once below the project root gives the directory it is looked up from.
A name with several different candidates is left alone, so that the compiler reports it instead of a guess.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
import os
from pathlib import Path
import re

_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^>"\n]+)[>"]', re.MULTILINE)
_MARKERS = (".git", "CMakeLists.txt", "Makefile", "configure", "configure.ac", "meson.build", "LICENSE", "LICENSE.txt", "LICENSE.md",
            "COPYING", "README", "README.md", "README.rst")
_SKIP = frozenset({".git", ".svn", ".hg", "node_modules", "build", "out", "cmake-build-debug", "cmake-build-release"})
_MAX_FILES = 20_000


def _marked(directory: Path) -> bool:
    return any((directory / name).exists() for name in _MARKERS)


def project_root(files: Sequence[Path]) -> Path:
    """The outermost of the adjoining directories above ``files`` that look like the top of a project."""
    start = Path(os.path.commonpath([str(f.parent) for f in files]))
    for directory in (start, *start.parents):
        if _marked(directory):
            while not (directory / ".git").exists() and directory.parent != directory and _marked(directory.parent):
                directory = directory.parent
            return directory
    return start


def _index(root: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    count = 0
    for directory, folders, names in os.walk(root):
        folders[:] = sorted(d for d in folders if d not in _SKIP)
        for name in sorted(names):
            count += 1
            if count > _MAX_FILES:
                return {}
            found.setdefault(name, []).append(Path(directory, name))
    return found


def _choose(candidates: list[Path], root: Path) -> Path | None:
    if len(candidates) > 1:
        public = [c for c in candidates if c.relative_to(root).parts[0] in ("include", "single_include")]
        candidates = public if len(public) == 1 else candidates
    if len({c.read_bytes() for c in candidates}) != 1:
        return None
    return candidates[0]


def project_include_dirs(sources: Iterable[str | Path], known: Iterable[str | Path] = ()) -> list[Path]:
    """The directories inside the project that ``sources`` and the headers they reach need as ``-I``."""
    return _resolve(sources, known)[0]


def project_headers(sources: Iterable[str | Path]) -> list[Path]:
    """The project's own headers that ``sources`` reach, without the sources themselves."""
    return _resolve(sources, ())[1]


def _resolve(sources: Iterable[str | Path], known: Iterable[str | Path]) -> tuple[list[Path], list[Path]]:
    files = [Path(s).resolve() for s in sources]
    files = [f for f in files if f.is_file()]
    if not files:
        return [], []
    root = project_root(files)
    search = list(dict.fromkeys([*(f.parent for f in files), *(Path(k).resolve() for k in known)]))
    given = len(search)
    index: dict[str, list[Path]] | None = None
    todo, seen = list(files), set(files)
    while todo:
        path = todo.pop(0)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in _INCLUDE.findall(text):
            wanted = Path(name)
            if wanted.is_absolute():
                continue
            if ".." in wanted.parts:
                header = (path.parent / wanted).resolve()
                if not header.is_file() or not header.is_relative_to(root):
                    continue
                if not any(header.is_relative_to(d) for d in search):
                    search.append(header.parent)
                if header not in seen:
                    seen.add(header)
                    todo.append(header)
                continue
            header = next((d / wanted for d in (path.parent, *search) if (d / wanted).is_file()), None)
            if header is None:
                if index is None:
                    index = _index(root)
                header = _choose([c for c in index.get(wanted.name, ()) if c.parts[-len(wanted.parts):] == wanted.parts], root)
                if header is None:
                    continue
                search.append(header.parents[len(wanted.parts) - 1])
            header = header.resolve()
            if header not in seen:
                seen.add(header)
                todo.append(header)
    return search[given:], sorted(seen.difference(files))


__all__ = ["project_headers", "project_include_dirs", "project_root"]
