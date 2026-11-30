"""Deterministic discovery of scalar workspaces without source execution."""

import os
import stat
from collections import defaultdict
from pathlib import Path, PurePosixPath

from advanced import require
from project import MODULE_NAME
from workspace import SUFFIX, _migrate_workspace, package_initializers, python_imports, read_unit

LANGUAGE_BY_SUFFIX = {suffix: lang for lang, suffixes in SUFFIX.items() for suffix in suffixes}


def _linked(path):
    metadata = path.lstat()
    return stat.S_ISLNK(metadata.st_mode) or (
        getattr(metadata, 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)
    )


def _source_root(root):
    path = Path(root)
    require(path.is_dir() and not _linked(path), 'discovery requires a non-linked directory')
    return path.resolve()


def _walk_error(error):
    raise error


def _entry_name(files, entry):
    require(isinstance(entry, str), 'entry must name a discovered module or filename')
    if entry in files:
        return entry
    normalized = entry.replace('\\', '/')
    matches = [name for name, path in files.items() if path == normalized]
    if not matches and '/' not in normalized:
        matches = [name for name, path in files.items() if PurePosixPath(path).name == normalized]
    require(matches, 'entry must name a discovered module or filename')
    require(len(matches) == 1, f'ambiguous entry {entry!r}: specify a relative source path')
    return matches[0]


def _find_entry(units, lang):
    if lang != 'python':
        candidates = [name for name, (_, unit) in units.items() if unit.has_main]
        require(len(candidates) == 1, 'exactly one native main required')
        return candidates[0]
    candidates = [name for name, (_, unit) in units.items()
                  if getattr(unit, 'guarded_main', None) is not None or unit.main]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates and 'main' in units:
        return 'main'
    if len(units) == 1:
        return next(iter(units))
    require(False, 'ambiguous Python entry: provide --entry')


def _source_files(root):
    for base, dirs, names in os.walk(root, onerror=_walk_error, followlinks=False):
        base = Path(base)
        dirs[:] = sorted(name for name in dirs if name not in {'.git', '__pycache__'})
        for name in dirs:
            require(not _linked(base / name), f'linked directory unsupported: {name}')
        for filename in sorted(names):
            path = base / filename
            language = LANGUAGE_BY_SUFFIX.get(path.suffix)
            if language is None:
                continue
            require(not _linked(path) and path.is_file(), f'source must be a regular non-linked file: {filename}')
            yield path.relative_to(root), language


def _module_name(path, lang):
    parts = path.with_suffix('').parts
    if lang == 'python' and len(parts) > 1 and parts[-1] == '__init__':
        parts = parts[:-1]
    if lang == 'python':
        require(all(MODULE_NAME.fullmatch(part) for part in parts), f'invalid Python module path {path.as_posix()}')
    else:
        marker = '_um_path_'
        parts = tuple(part if MODULE_NAME.fullmatch(part) and not part.startswith(marker)
                      else marker + part.encode('utf-8').hex() for part in parts)
    return '.'.join(parts)


def _python_dependencies(root, files, chosen):
    units = {}
    pending = [chosen]
    while pending:
        name = pending.pop()
        if name in units:
            continue
        require(name in files, f'unresolved Python module {name}; expected a supported source file in {root.name}')
        relative = files[name]
        raw, unit = read_unit(root / relative, 'python', label=relative)
        units[name] = raw, unit
        dependencies = {module for module, _ in python_imports(unit, name, relative).values()}
        dependencies.update(package_initializers(name, files))
        pending.extend(sorted(dependencies, reverse=True))
    return units


def _discover(root, lang, entry):
    require(lang in SUFFIX, 'unknown source language')
    files = {}
    python_entry = lang == 'python' and entry is not None
    for relative, language in _source_files(root):
        if python_entry and language != lang:
            continue
        require(language == lang, f'mixed-language discovery requires explicit workspace manifest: {relative.as_posix()}')
        name = _module_name(relative, lang)
        require(name not in files, f'duplicate module name {name}: {files.get(name)} and {relative.as_posix()}')
        files[name] = relative.as_posix()
    require(files, 'no supported source files')
    require(lang != 'csharp' or len(files) == 1, 'C# workspaces currently support one source file')
    chosen = _entry_name(files, entry) if entry is not None else None
    if python_entry:
        units = _python_dependencies(root, files, chosen)
    else:
        units = {name: read_unit(root / relative, lang, label=relative) for name, relative in files.items()}
    if chosen is None:
        chosen = _find_entry(units, lang)
    elif lang != 'python':
        require(units[chosen][1].has_main, 'entry must define native main')

    exports = defaultdict(list)
    if lang in ('c', 'cpp'):
        for module, (_, unit) in units.items():
            for function, params, result, _ in unit.funcs:
                if function not in unit.private:
                    signature = (tuple(ty for _, ty in params), result)
                    exports[function, signature].append(module)

    modules = {}
    for name, (_, unit) in sorted(units.items()):
        spec = {'path': files[name], 'language': lang}
        imports = {}
        for function, signature in sorted(getattr(unit, 'protos', {}).items()):
            matches = exports[function, signature]
            require(len(matches) == 1, f'missing or ambiguous imported definition {name}.{function}')
            imports[function] = f'{matches[0]}.{function}'
        if imports:
            spec['imports'] = imports
        modules[name] = spec
    return {'entry': chosen, 'modules': modules}, units


def discover(root, lang, entry=None):
    manifest, _ = _discover(_source_root(root), lang, entry)
    return manifest


def migrate_discovered(root, output, target, lang, *, entry=None, optimize_ir=True):
    root, output = _source_root(root), Path(output)
    require(not output.resolve().is_relative_to(root), 'discovered output must be outside source tree')
    manifest, units = _discover(root, lang, entry)
    return _migrate_workspace(root, manifest, output, target, lang, optimize_ir, discovered_units=units)
