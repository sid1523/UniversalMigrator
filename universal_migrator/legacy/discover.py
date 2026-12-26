"""Deterministic discovery of scalar workspaces without source execution."""

import ast
import os
import re
import stat
from collections import defaultdict
from pathlib import Path, PurePosixPath

from universal_migrator.ir.object_nodes import require
from universal_migrator.io import is_linked, source_path
from universal_migrator.legacy.project import MODULE_NAME
from repository_engine.engine import analyze
from repository_engine.inventory import SKIP as _INVENTORY_SKIP, Limits, read_regular, role, system
from repository_engine.sources import ParseCache
from universal_migrator.legacy.workspace import (SUFFIX, _migrate_workspace, native_include_dirs, package_initializers, python_imports,
                       read_unit, rust_module_files)

LANGUAGE_BY_SUFFIX = {suffix: lang for lang, suffixes in SUFFIX.items() for suffix in suffixes}
_DEFINE_INT_RE = re.compile(r'[+-]?(?:0|[1-9][0-9]*)')


def _source_root(root):
    path = Path(root)
    require(path.is_dir() and not is_linked(path.lstat()), 'discovery requires a non-linked directory')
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
    if not candidates:
        packages = [name for name, (_, unit) in units.items() if getattr(unit, 'package_metadata', None)]
        if len(packages) == 1:
            return packages[0]
    if not candidates and 'main' in units:
        return 'main'
    if len(units) == 1:
        return next(iter(units))
    require(False, 'ambiguous Python entry: provide --entry')


def _source_files(root):
    skip = _INVENTORY_SKIP | {'build', 'target'}
    for base, dirs, names in os.walk(root, onerror=_walk_error, followlinks=False):
        base = Path(base)
        kept = []
        for name in sorted(dirs):
            if name in skip:
                continue
            rel_dir = (base / name).relative_to(root)
            if is_linked((base / name).lstat()):
                if role(rel_dir / '_probe', system(rel_dir)) == 'production-candidate':
                    require(False, f'linked directory unsupported: {name}')
                continue
            kept.append(name)
        dirs[:] = kept
        for filename in sorted(names):
            path = base / filename
            language = LANGUAGE_BY_SUFFIX.get(path.suffix)
            if language is None:
                continue
            relative = path.relative_to(root)
            info = path.lstat()
            if is_linked(info) or not stat.S_ISREG(info.st_mode):
                if role(relative, system(relative)) == 'production-candidate':
                    require(False, f'source must be a regular non-linked file: {filename}')
                continue
            yield relative, language


class _ScopeCache(ParseCache):
    """Collect just the C/C++ facts used by the scope walk below."""

    def parse(self, lang, data):
        # C includes are deliberately not scope edges. Header files are never
        # entries, and source files without the main token cannot be entries.
        if lang in ('c-header', 'cpp-header') or (lang in ('c', 'cpp') and b'main' not in data):
            return dict(parser='entry-filter', entry=False, symbols=[], imports=[], calls=[], flags=[])
        return super().parse(lang, data)


def _scope_graph(root, paths, lang, explicit):
    """Only build the full dependency graph when a target could be selected."""
    if lang == 'python':
        return analyze(root)
    # Native entry patterns in lexical_facts all require this literal token.
    # Comments and strings containing it still go through the normal parser.
    token = b'Main' if lang == 'csharp' else b'main'
    limits = Limits()
    remaining = limits.total_bytes
    cache = _ScopeCache()
    for path, language in paths:
        if language != lang:
            continue
        if explicit is not None:
            if path.as_posix() != explicit:
                continue
        elif role(path, None) != 'production-candidate':
            continue
        try:
            data = read_regular(root / path, min(limits.file_bytes, remaining))
            remaining -= len(data)
            if token in data and cache.parse(lang, data)['entry']:
                break
        except (OSError, ValueError, SyntaxError, RecursionError, ImportError):
            # Inventory applies its own resource limits and diagnostics.
            break
    else:
        return None
    return analyze(root, cache=cache)


def _production_scope(root, paths, lang, entry):
    production = [(path, language) for path, language in paths
                  if role(path, system(path)) == 'production-candidate']
    files = {path.as_posix(): language for path, language in paths}
    explicit = None
    if entry is not None:
        require(isinstance(entry, str), 'entry must name a discovered module or filename')
        normalized = entry.replace('\\', '/')
        matches = []
        for path, language in paths:
            if language != lang:
                continue
            if path.as_posix() == normalized:
                matches = [path]
                break
            if (path.name == normalized or
                ((lang != 'python' or all(MODULE_NAME.fullmatch(part) for part in path.with_suffix('').parts))
                 and _module_name(path, lang) == normalized)):
                matches.append(path)
        if len(matches) == 1:
            explicit = matches[0].as_posix()

    graph = _scope_graph(root, paths, lang, explicit)
    target_sources = defaultdict(set)
    if graph is not None:
        for edge in graph.edges:
            if edge.kind in ('source', 'source-candidate') and graph.nodes[edge.source]['kind'] == 'target':
                path = graph.nodes[edge.target].get('path')
                if path in files:
                    target_sources[edge.source].add(path)
        adjacency = graph.adjacency({'links', 'depends', 'project-reference', 'source', 'source-candidate', 'module', 'imports'})
    scopes = set()
    for target, sources in sorted(target_sources.items()):
        if graph.nodes[target].get('target_type') == 'entry-candidate':
            continue
        entries = {path for path in sources if files[path] == lang and
                   graph.nodes.get('file:' + path, {}).get('entry_candidate')}
        if explicit is not None:
            selected = explicit in entries
        else:
            selected = any(role(PurePosixPath(path), None) == 'production-candidate' for path in entries)
        if selected:
            scope = frozenset(ident[5:] for ident in graph.closure(target, adjacency=adjacency)
                              if ident.startswith('file:') and ident[5:] in files)
            scopes.add(scope)
    if len(scopes) == 1:
        scope, = scopes
        require(all(files[path] == lang for path in scope),
                'mixed-language target requires explicit workspace manifest')
        return [(path, language) for path, language in paths if path.as_posix() in scope]
    require(len(scopes) <= 1, 'ambiguous production target: specify --entry or explicit sources')
    if explicit is not None and lang in ('python', 'rust', 'java'):
        return [(path, language) for path, language in paths if language == lang]
    if explicit is not None and explicit not in {path.as_posix() for path, _ in production}:
        production.append((PurePosixPath(explicit), lang))
    return production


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
        require(name in files, f'unresolved Python module {name}; module imports require a supported source file in {root.name}')
        relative = files[name]
        raw, unit = read_unit(root / relative, 'python', label=relative)
        require(not (set(getattr(unit,'runtime_imports',{}).values()) & files.keys()),
                'local module shadows a mapped runtime import')
        units[name] = raw, unit
        dependencies = {module for module, _ in python_imports(unit, name, relative).values()}
        dependencies.update(getattr(unit,'module_dependencies',()))
        dependencies.update(package_initializers(name, files))
        pending.extend(sorted(dependencies, reverse=True))
    return units


def _rust_dependencies(root, files, chosen):
    units = {}
    paths = {path: name for name, path in files.items()}
    pending = [chosen]
    while pending:
        name = pending.pop()
        if name in units:
            continue
        relative = files[name]
        raw, unit = read_unit(root / relative, 'rust', label=relative)
        units[name] = raw, unit
        children = rust_module_files(relative, name == chosen, unit.rust_children, paths)
        pending.extend(reversed(children.values()))
    return units


def _java_dependencies(root, files, chosen):
    """Follow local static calls and single-type imports from one Java source root."""
    paths = {path: name for name, path in files.items()}
    relative = PurePosixPath(files[chosen])
    raw, entry = read_unit(root / relative, 'java', label=relative)
    package = tuple(entry.namespace.split('.')) if entry.namespace else ()
    parent = relative.parent.parts
    require(not package or parent[-len(package):] == package,
            f'Java package path does not match its declaration: {relative}')
    source_root = PurePosixPath(*(parent[:-len(package)] if package else parent))
    pending = [chosen]
    loaded = {chosen: (raw, entry)}
    units = {}
    while pending:
        name = pending.pop()
        if name in units:
            continue
        relative = files[name]
        raw, unit = loaded.pop(name) if name in loaded else read_unit(root / relative, 'java', label=relative)
        units[name] = raw, unit
        dependencies = set(unit.java_imports.items())
        dependencies.update((owner, unit.java_imports.get(owner, unit.namespace))
                            for owner, _ in unit.static_calls.values())
        for owner, namespace in sorted(dependencies, reverse=True):
            path = source_root.joinpath(*namespace.split('.'), owner + '.java').as_posix()
            require(path in paths, f'unresolved Java class {namespace}.{owner} from {relative}')
            candidate = paths[path]
            if candidate not in units and candidate not in loaded:
                data, parsed = read_unit(root / path, 'java', label=path)
                require((parsed.namespace, parsed.class_name) == (namespace, owner),
                        f'Java declaration does not match {namespace}.{owner} in {path}')
                loaded[candidate] = data, parsed
            pending.append(candidate)
    return units


def _python_main_guard(path):
    try:
        from universal_migrator.io import read_bounded_bytes
        tree = ast.parse(read_bounded_bytes(path, 16 * 1024 * 1024, error_cls=ValueError))
    except (SyntaxError, ValueError, RecursionError, OSError):
        return False
    for statement in tree.body:
        if not isinstance(statement, ast.If) or not isinstance(statement.test, ast.Compare):
            continue
        test = statement.test
        if (isinstance(test.left, ast.Name) and test.left.id == '__name__'
                and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value == '__main__'):
            return True
    return False


def guarded_python_entries(root, paths):
    """Find importable script paths with a conventional top-level main guard."""
    return [path for path, language in paths if language == 'python' and path.name != '__init__.py'
            and all(MODULE_NAME.fullmatch(part) for part in path.with_suffix('').parts)
            and _python_main_guard(root / path)]


def _native_unit(root, relative, lang, headers, directories):
    from compiler_pipeline.native.build_context import load

    database = root / 'compile_commands.json'
    assumptions = set()
    macros = {}
    context = None
    if database.is_file():
        context = load(root, relative)
        require(context.profile.language == lang, f'{relative}: compile command language mismatch')
        directories = tuple(dict.fromkeys((*directories, *map(Path, context.include_dirs))))
        for define in context.defines:
            name, has_value, value = define.partition('=')
            value = value if has_value else '1'
            require(_DEFINE_INT_RE.fullmatch(value),
                    f'{relative}: unsupported portable build definition {define!r}')
            replacement = (value[0], value[1:]) if value.startswith(('-', '+')) else (value,)
            require(name not in macros or macros[name] == replacement,
                    f'{relative}: conflicting build definition {name!r}')
            macros[name] = replacement
    raw, unit = read_unit(root / relative, lang, label=relative, root=root, headers=headers,
                          include_dirs=directories, macros=macros, assumed_undefined=assumptions)
    if context or assumptions:
        unit.preprocessor_evidence = {'assumed_undefined': sorted(assumptions)}
        if context:
            unit.preprocessor_evidence.update(defines=list(context.defines), compile_db_sha256=context.database_digest)
    return raw, unit


def _discover_units(root, lang, entry, *, source_paths=(), include_dirs=()):
    require(lang in SUFFIX, 'unknown source language')
    require(not include_dirs or lang in ('c', 'cpp'), 'include directories require a C or C++ workspace')
    directories = native_include_dirs(root, include_dirs)
    if source_paths:
        seen = set()
        paths = [(source_path(root, name, SUFFIX[lang], seen).relative_to(root), lang) for name in source_paths]
        paths.sort()
    else:
        paths = _production_scope(root, list(_source_files(root)), lang, entry)
    automatic_python = False
    if lang == 'python' and entry is None:
        guards = guarded_python_entries(root, paths)
        if len(guards) == 1:
            entry = guards[0].as_posix()
            automatic_python = True
    files = {}
    python_entry = lang == 'python' and entry is not None
    scoped_entry = entry is not None and lang in ('python', 'rust', 'java')
    for relative, language in paths:
        if scoped_entry and language != lang:
            continue
        require(language == lang, f'mixed-language discovery requires explicit workspace manifest: {relative.as_posix()}')
        if python_entry and relative.as_posix() != entry:
            parts = relative.with_suffix('').parts
            if any(not MODULE_NAME.fullmatch(part) for part in parts):
                continue
        name = _module_name(relative, lang)
        require(name not in files, f'duplicate module name {name}: {files.get(name)} and {relative.as_posix()}')
        files[name] = relative.as_posix()
    require(files, 'no supported source files')
    chosen = _entry_name(files, entry) if entry is not None else None
    if python_entry:
        units = _python_dependencies(root, files, chosen)
        if automatic_python:
            require(units[chosen][1].guarded_main is not None, 'automatically selected Python guard disappeared')
    elif scoped_entry and lang == 'rust':
        units = _rust_dependencies(root, files, chosen)
    elif scoped_entry and lang == 'java':
        units = _java_dependencies(root, files, chosen)
    elif lang in ('c', 'cpp'):
        headers = {}
        units = {name: _native_unit(root, relative, lang, headers, directories)
                 for name, relative in files.items()}
    else:
        headers = {}
        units = {name: read_unit(root / relative, lang, label=relative, root=root, headers=headers, include_dirs=directories)
                 for name, relative in files.items()}
    return files, chosen, units


def _discovery_manifest(lang, files, chosen, units, *, include_dirs=()):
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
    manifest = {'entry': chosen, 'modules': modules}
    if include_dirs:
        manifest['include_dirs'] = list(include_dirs)
    return manifest


def _discover(root, lang, entry, *, source_paths=(), include_dirs=()):
    files, chosen, units = _discover_units(root, lang, entry, source_paths=source_paths, include_dirs=include_dirs)
    return _discovery_manifest(lang, files, chosen, units, include_dirs=include_dirs), units


def discover(root, lang, entry=None, *, source_paths=(), include_dirs=()):
    manifest, _ = _discover(_source_root(root), lang, entry, source_paths=source_paths, include_dirs=include_dirs)
    return manifest


def migrate_discovered(root, output, target, lang, *, entry=None, optimize_ir=True, source_paths=(), include_dirs=()):
    root, output = _source_root(root), Path(output)
    require(not output.resolve().is_relative_to(root), 'discovered output must be outside source tree')
    manifest, units = _discover(root, lang, entry, source_paths=source_paths, include_dirs=include_dirs)
    return _migrate_workspace(root, manifest, output, target, lang, optimize_ir, discovered_units=units)
