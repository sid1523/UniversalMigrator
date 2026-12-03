"""Generate a selected console target using the portable workspace compiler."""

import argparse
import hashlib
from pathlib import Path, PurePosixPath
import sys

from discover import _discovery_manifest, _module_name, _python_dependencies, _source_root
from frontend import Unsupported
from project import EXT, MODULE_NAME
from workspace import _migrate_workspace
from .engine import analyze
from .inventory import read_regular


def generate_console(root, target_id, output, language, *, optimize_ir=True):
    root, output = _source_root(root), Path(output)
    if output.resolve().is_relative_to(root):
        raise Unsupported('generated output must be outside the repository')
    graph = analyze(root)
    target = graph.nodes.get(target_id, {})
    if target.get('entry_kind') != 'console':
        raise Unsupported('select a declared Python console target from the repository report')
    if 'import_root' not in target:
        raise Unsupported('console target requires one source module in the project root or src directory')

    import_root = PurePosixPath(target['import_root'])
    if any(d.owner == 'repository' and d.code in {'FILE_LIMIT', 'BYTE_LIMIT', 'WALK_ERROR'}
           for d in graph.diagnostics):
        raise Unsupported('incomplete repository inventory')
    chosen, _, function = target['entry'].partition(':')
    if not function.isidentifier():
        raise Unsupported('console target requires a directly declared function')

    files = {}
    for node in sorted(graph.nodes.values(), key=lambda item: item.get('path', '')):
        if node.get('language') != 'python' or node['kind'] != 'file' or node['build_system']:
            continue
        path = PurePosixPath(node['path'])
        if path.suffix != '.py' or not path.is_relative_to(import_root):
            continue
        relative = path.relative_to(import_root)
        if not all(MODULE_NAME.fullmatch(part) for part in relative.with_suffix('').parts):
            continue
        name = _module_name(relative, 'python')
        # Python resolves a package initializer before the same-named file.
        if name not in files or relative.name == '__init__.py':
            files[name] = relative.as_posix()

    declared_sources = [graph.nodes[e.target]['path'] for e in graph.edges
                        if e.source == target_id and e.kind == 'source']
    if chosen not in files or declared_sources != [(import_root / files[chosen]).as_posix()]:
        raise Unsupported('console source does not match the discovered module')
    units = _python_dependencies(root / import_root, files, chosen)
    for name, (raw, _) in units.items():
        path = (import_root / files[name]).as_posix()
        if hashlib.sha256(raw).hexdigest() != graph.nodes['file:' + path]['sha256']:
            raise Unsupported(f'console input changed during discovery: {path}')
    owner = next(e.source for e in graph.edges if e.target == target_id and e.kind == 'declares')
    manifest_path = graph.nodes[owner]['manifest']
    manifest_node = graph.nodes['file:' + manifest_path]
    raw_manifest = read_regular(root / manifest_path, manifest_node['size'])
    if hashlib.sha256(raw_manifest).hexdigest() != manifest_node['sha256']:
        raise Unsupported(f'console manifest changed during discovery: {manifest_path}')

    workspace = _discovery_manifest('python', files, chosen, units)
    workspace['console_function'] = function
    # Record repository-relative paths, even when imports resolve under src/.
    for spec in workspace['modules'].values():
        spec['path'] = (import_root / spec['path']).as_posix()
    return _migrate_workspace(root, workspace, output, language, 'python', optimize_ir,
                              discovered_units=units, repository_target=target_id)


def main(argv):
    parser = argparse.ArgumentParser(prog='migrator.py repository generate', description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('target_id')
    parser.add_argument('output', type=Path)
    parser.add_argument('--to', choices=EXT, required=True)
    parser.add_argument('--legacy-portable', action='store_true', required=True)
    parser.add_argument('--no-opt', action='store_true')
    args = parser.parse_args(argv)
    try:
        generate_console(args.root, args.target_id, args.output, args.to, optimize_ir=not args.no_opt)
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f'console generation rejected: {error}', file=sys.stderr)
        return 2
