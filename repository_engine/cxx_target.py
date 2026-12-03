"""Reconstruct a CMake executable and its selected local C archives as C++."""

import argparse
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path, PurePosixPath
import re
import shlex
import sys

from cxx_port import C_STANDARDS, UnitOptions, project_definitions, render_cxx_units
from frontend import Unsupported
from migration_io import json_bytes, write_new_directory
from .cmake_evidence import attach
from .inventory import Limits, inventory
from .model import Graph


_COMPILE_GROUP = re.compile(r'File API compile group (\d+)')
_CMAKE_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_.+-]*')
_SOURCE_PATH = re.compile(r'[A-Za-z0-9_./+ -]+\.c')
_COMPILE_FLAGS = {'-O0', '-O1', '-O2', '-O3', '-Os', '-g', '-DNDEBUG'}
_C_WARNINGS = {'-Wall', '-Wextra', '-Wshadow', '-Wdeclaration-after-statement'}
_LINK_FLAGS = {'-O0', '-O1', '-O2', '-O3', '-Os', '-g', '-DNDEBUG', '-rdynamic', '-Wl,--export-dynamic'}


def _unit_options(root, group):
    if group['language'] != 'C' or group.get('precompileHeaders') or group.get('sysroot') or group.get('frameworks'):
        raise Unsupported('CMake port requires ordinary C compile groups')
    directories, flags = [], []
    for item in group.get('includes', ()):
        path = Path(item['path'])
        if not path.is_absolute() or item.get('isSystem') or not path.resolve().is_relative_to(root):
            raise Unsupported('CMake include path requires unsupported external or system lookup')
        directories.append(path.resolve().relative_to(root).as_posix())
    defines = [item['define'] for item in group.get('defines', ())]
    declared = group.get('languageStandard', {}).get('standard')
    standard = f'c{declared}' if declared else 'gnu17'
    for fragment in group.get('compileCommandFragments', ()):
        for option in shlex.split(fragment['fragment']):
            if option.startswith('-std=') and option[5:] in C_STANDARDS:
                standard = option[5:]
            elif option == '-DNDEBUG' and 'NDEBUG' not in defines:
                defines.append('NDEBUG')
            elif option in _COMPILE_FLAGS:
                if option != '-DNDEBUG':
                    flags.append(option)
            elif option not in _C_WARNINGS:
                raise Unsupported(f'unsupported CMake compile option {option!r}')
    project_definitions(defines)
    return UnitOptions(tuple(directories), tuple(defines), standard, tuple(flags))


def port_cmake_target(root, index, name, output, *, configuration=None):
    root, output = Path(root).resolve(), Path(output)
    if output.resolve().is_relative_to(root) or output.exists():
        raise Unsupported('CMake port requires a new output directory outside the source tree')
    graph = Graph()
    for _ in inventory(root, graph, Limits()):
        pass
    observation = attach(graph, root, index)
    targets = [key for key, node in graph.nodes.items() if node.get('observation') == observation
               and node['name'] == name and (configuration is None or node['configuration'] == configuration)]
    if len(targets) != 1 or graph.nodes[targets[0]]['target_type'] != 'executable' or not _CMAKE_NAME.fullmatch(name):
        raise Unsupported('select one CMake executable and configuration')
    target, = targets
    closure = graph.closure(target, kinds={'links'})
    archives = sorted(closure - {target}, key=lambda key: graph.nodes[key]['name'])
    if any(graph.nodes[key]['target_type'] != 'static_library' for key in archives):
        raise Unsupported('CMake port requires local static library dependencies')
    for diagnostic in sorted(graph.diagnostics):
        if ((diagnostic.owner in closure and diagnostic.code != 'CMAKE_OBSERVATION_UNVERIFIED')
                or (diagnostic.owner == 'repository' and diagnostic.code in {'FILE_LIMIT', 'BYTE_LIMIT', 'WALK_ERROR'})):
            raise Unsupported(f'{diagnostic.code}: {diagnostic.detail}')

    sources, units = {}, defaultdict(list)
    for edge in sorted(graph.edges):
        if edge.source not in closure or edge.kind != 'source' or not (group := _COMPILE_GROUP.fullmatch(edge.evidence)):
            continue
        path = graph.nodes[edge.target]['path']
        if not _SOURCE_PATH.fullmatch(path) or path in sources:
            raise Unsupported(f'unsupported or shared CMake translation unit: {path}')
        sources[path] = _unit_options(root, graph.nodes[edge.source]['compile_groups'][int(group[1])])
        units[edge.source].append(path)
    if any(not units[key] for key in closure):
        raise Unsupported('CMake target has no supported translation units')

    names = {key: f'um_archive_{i}' for i, key in enumerate(archives, 1)}
    if name in names.values():
        raise Unsupported('CMake executable name conflicts with an emitted archive')
    names[target] = name
    archive_paths = {}
    for key in archives:
        paths = graph.nodes[key]['artifacts']
        if len(paths) != 1 or paths[0]['path'] in archive_paths:
            raise Unsupported('ambiguous CMake archive artifact')
        archive_paths[paths[0]['path']] = names[key]
    link = graph.nodes[target]['link']
    if not link or link.get('language') != 'C' or link.get('sysroot') or link.get('lto'):
        raise Unsupported('CMake port requires an ordinary C link command')
    libraries, flags = [], []
    for fragment in link.get('commandFragments', ()):
        for token in shlex.split(fragment['fragment']):
            if fragment['role'] == 'libraries' and (token in archive_paths or token == '-lm'):
                libraries.append(archive_paths.get(token, 'm'))
            elif fragment['role'] == 'flags' and token in _LINK_FLAGS:
                flags.append(token)
            else:
                raise Unsupported(f'unsupported CMake link input {token!r}')
    if not set(archive_paths.values()) <= set(libraries):
        raise Unsupported('CMake model does not identify every linked archive')

    artifacts, report = render_cxx_units(root, sources)
    for path, digest in report['inputs'].items():
        if graph.nodes.get('file:' + path, {}).get('sha256') != digest:
            raise Unsupported(f'CMake source changed during generation: {path}')
    lines = ['cmake_minimum_required(VERSION 3.15)', 'project(ported LANGUAGES CXX)', 'set(CMAKE_CXX_STANDARD 17)',
             'set(CMAKE_CXX_STANDARD_REQUIRED YES)']
    for key in [*archives, target]:
        files = ' '.join(f'"{PurePosixPath(path).with_suffix(".cpp")}"' for path in units[key])
        directive = f'add_executable({name}' if key == target else f'add_library({names[key]} STATIC'
        lines.append(f'{directive} {files})')
    for path, options in sorted(sources.items()):
        if options.flags:
            lines.append(f'set_source_files_properties("{PurePosixPath(path).with_suffix(".cpp")}" '
                         f'PROPERTIES COMPILE_OPTIONS "{";".join(options.flags)}")')
    if libraries:
        lines.append(f'target_link_libraries({name} PRIVATE {" ".join(libraries)})')
    if flags:
        lines.append(f'target_link_options({name} PRIVATE {" ".join(flags)})')
    artifacts['CMakeLists.txt'] = ('\n'.join(lines) + '\n').encode('utf-8')
    report.update(cmake_target=name, configuration=graph.nodes[target]['configuration'],
                  unit_options={path: asdict(value) for path, value in sorted(sources.items())},
                  archives=[graph.nodes[key]['name'] for key in archives], verification='not executed')
    artifacts['migration.json'] = json_bytes(report)
    write_new_directory(output, artifacts)
    return report


def main(argv):
    parser = argparse.ArgumentParser(prog='migrator.py repository cxx-port', description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('index', type=Path)
    parser.add_argument('target')
    parser.add_argument('output', type=Path)
    parser.add_argument('--configuration')
    parser.add_argument('--trusted', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        port_cmake_target(args.root, args.index, args.target, args.output, configuration=args.configuration)
        return 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        print(f'CMake port rejected: {error}', file=sys.stderr)
        return 2
