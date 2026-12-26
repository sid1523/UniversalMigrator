"""Reconstruct a CMake executable and its selected local C archives as C++."""

import argparse
import hashlib
import os
import platform
import re
import shlex
import sys
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from compiler_pipeline.native.build_context import load as compile_context
from compiler_pipeline.native.cxx_port import (
    C_STANDARDS,
    UnitOptions,
    project_definitions,
    render_cxx_units,
)
from universal_migrator.io import json_bytes, write_new_directory
from universal_migrator.legacy.frontend import Unsupported

from .cmake_evidence import attach
from .inventory import Limits, inventory, read_manifest
from .model import Graph

_COMPILE_GROUP = re.compile(r'File API compile group (\d+)')
_CMAKE_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_.+-]*')
_SOURCE_PATH = re.compile(r'[A-Za-z0-9_./+ -]+\.c')
_COMPILE_FLAGS = {'-O0', '-O1', '-O2', '-O3', '-Os', '-g', '-DNDEBUG', '-fPIC', '-fPIE', '-fno-strict-aliasing'}
_C_WARNINGS = {'-Wall', '-Wextra', '-Wshadow', '-Wdeclaration-after-statement', '-Wno-unused-parameter', '-Wno-unused-variable', '-Wno-sign-compare'}
_LINK_FLAGS = {'-O0', '-O1', '-O2', '-O3', '-Os', '-g', '-DNDEBUG', '-rdynamic', '-Wl,--export-dynamic', '-Wl,--as-needed', '-Wl,--no-as-needed', '-pthread', '-pie'}
_SYSTEM_LIBRARIES = {'-lm': 'm', '-lpthread': 'pthread', '-ldl': 'dl', '-lz': 'z', '-lrt': 'rt'}
_LOCAL_LIBRARIES = {'static_library', 'shared_library', 'object_library'}


# CMake adds these to every Windows link line itself, in the generated project too.
_WINDOWS_DEFAULT_LIBRARIES = {'-l' + name for name in ('kernel32', 'user32', 'gdi32', 'winspool', 'shell32', 'ole32', 'oleaut32', 'uuid', 'comdlg32', 'advapi32')}
_MAC_DEFAULT_LINK_FLAGS = {'-Wl,-search_paths_first', '-Wl,-headerpad_max_install_names'}


def _without_host_defaults(tokens):
    """Leave out what CMake adds by itself for the machine it runs on."""
    result, position = [], 0
    while position < len(tokens):
        if sys.platform == 'darwin' and tokens[position:position + 2] == ['-arch', platform.machine()]:
            position += 2
            continue
        if not ((sys.platform == 'darwin' and tokens[position] in _MAC_DEFAULT_LINK_FLAGS)
                or (os.name == 'nt' and tokens[position] in _WINDOWS_DEFAULT_LIBRARIES)):
            result.append(tokens[position])
        position += 1
    return result


def _split_fragment(fragment):
    tokens = shlex.split(fragment, posix=os.name != 'nt')
    if os.name == 'nt':
        return _without_host_defaults([tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok for tok in tokens])
    return _without_host_defaults(tokens)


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
        for option in _split_fragment(fragment['fragment']):
            if option.startswith('-std=') and option[5:] in C_STANDARDS:
                standard = option[5:]
            elif option == '-DNDEBUG' and 'NDEBUG' not in defines:
                defines.append('NDEBUG')
            elif option in _COMPILE_FLAGS:
                if option != '-DNDEBUG':
                    flags.append(option)
            elif option not in _C_WARNINGS:
                raise Unsupported(f'unsupported CMake compile option {option!r}')
    if standard not in C_STANDARDS:
        raise Unsupported(f'unsupported CMake C standard {standard!r}')
    project_definitions(defines)
    return UnitOptions(tuple(directories), tuple(defines), standard, tuple(flags))


def port_cmake_target(root, index, name, output, *, configuration=None, cxx_standard=17):
    root, output = Path(root).resolve(), Path(output)
    if output.resolve().is_relative_to(root) or output.exists():
        raise Unsupported('CMake port requires a new output directory outside the source tree')
    graph = Graph()
    for _ in inventory(root, graph, Limits()):
        pass
    observation = attach(graph, root, index)
    targets = [key for key, node in graph.nodes.items() if node.get('observation') == observation
               and node['name'] == name and (configuration is None or node['configuration'] == configuration)]
    if len(targets) != 1 or graph.nodes[targets[0]]['target_type'] not in {'executable', *_LOCAL_LIBRARIES} or not _CMAKE_NAME.fullmatch(name):
        raise Unsupported('select one CMake executable or library and configuration')
    target, = targets
    closure = graph.closure(target, kinds={'links'})
    archives = sorted(closure - {target}, key=lambda key: graph.nodes[key]['name'])
    if any(graph.nodes[key]['target_type'] not in _LOCAL_LIBRARIES for key in archives):
        raise Unsupported('CMake port requires local library dependencies')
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
    target_type = graph.nodes[target]['target_type']
    if link is None and target_type in ('static_library','object_library'):
        link = {'language': 'C'}
    if not link or link.get('language') != 'C' or link.get('sysroot') or link.get('lto'):
        raise Unsupported('CMake port requires an ordinary C link command')
    libraries, flags = [], []
    for fragment in link.get('commandFragments', ()):
        for token in _split_fragment(fragment['fragment']):
            if fragment['role'] == 'libraries' and (token in archive_paths or token in _SYSTEM_LIBRARIES):
                libraries.append(archive_paths.get(token, _SYSTEM_LIBRARIES.get(token)))
            elif fragment['role'] == 'flags' and token in _LINK_FLAGS:
                flags.append(token)
            else:
                raise Unsupported(f'unsupported CMake link input {token!r}')
    archive_deps = {
        key: [names[edge.target] for edge in sorted(graph.edges)
              if edge.source == key and edge.kind == 'links' and edge.target in names and edge.target != key]
        for key in archives
    }
    if target_type in ('static_library','object_library'):
        direct_target_libs = [names[edge.target] for edge in sorted(graph.edges)
                              if edge.source == target and edge.kind == 'links' and edge.target in names and edge.target != target]
        for dep in direct_target_libs + sorted(set(archive_paths.values()) - set(direct_target_libs)):
            if dep not in libraries:
                libraries.append(dep)
    if not set(archive_paths.values()) <= set(libraries):
        raise Unsupported('CMake model does not identify every linked archive')

    artifacts, report = render_cxx_units(root, sources, cxx_standard=cxx_standard)
    for path, digest in report['inputs'].items():
        recorded = graph.nodes.get('file:' + path, {}).get('sha256')
        if recorded is None:
            disk_path = (root / path).resolve()
            if not disk_path.is_relative_to(root) or not disk_path.is_file():
                raise Unsupported(f'CMake source unavailable during generation: {path}')
            recorded = hashlib.sha256(disk_path.read_bytes()).hexdigest()
        if recorded != digest:
            raise Unsupported(f'CMake source changed during generation: {path}')
    lines = ['cmake_minimum_required(VERSION 3.15)', 'project(ported LANGUAGES CXX)', f'set(CMAKE_CXX_STANDARD {cxx_standard})',
             'set(CMAKE_CXX_STANDARD_REQUIRED YES)']
    for key in [*archives, target]:
        files = ' '.join(f'"{PurePosixPath(path).with_suffix(".cpp")}"' for path in units[key])
        kind = graph.nodes[key]['target_type']
        directive = (f'add_executable({names[key]}' if kind == 'executable'
                     else f'add_library({names[key]} {kind.removesuffix("_library").upper()}')
        lines.append(f'{directive} {files})')
    for key in archives:
        if archive_deps[key]:
            lines.append(f'target_link_libraries({names[key]} PRIVATE {" ".join(archive_deps[key])})')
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


def port_compilation_target(root, evidence, name, output, *, model, database=None,
                            build_dir=None, kind=None, link_libraries=(), cxx_standard=17):
    """Reconstruct a selected source closure using Meson/Ninja and compiler input evidence."""
    root, output = Path(root).resolve(), Path(output)
    if output.resolve().is_relative_to(root) or output.exists():
        raise Unsupported('port requires a new output directory outside the source tree')
    if model not in ('meson','ninja','compile-db') or not _CMAKE_NAME.fullmatch(name):
        raise Unsupported('unsupported build model or target name')
    graph = Graph()
    for _ in inventory(root, graph, Limits()):
        pass
    for diagnostic in graph.diagnostics:
        if diagnostic.code in ('FILE_LIMIT','BYTE_LIMIT','WALK_ERROR'):
            raise Unsupported(f'{diagnostic.code}: {diagnostic.detail}')
    payload = read_manifest(evidence, 32*1024*1024)
    source_paths = set()
    library_units = {}
    if model == 'compile-db':
        database = evidence
        for row in payload:
            path = (Path(row['directory']) / row['file']).resolve()
            if not path.is_relative_to(root) or path.suffix != '.c':
                raise Unsupported(f'compile database requires only local C units: {path}')
            source_paths.add(path.relative_to(root).as_posix())
    else:
        if model == 'meson':
            from .jvm_meson import meson_targets
            if build_dir is None:
                raise Unsupported('Meson introspection requires --build-dir')
            observation = meson_targets(graph,root,build_dir,payload)
        else:
            from .ninja_evidence import attach as attach_ninja
            observation = attach_ninja(graph,root,payload)
        matching = [ident for ident, node in graph.nodes.items()
                    if node.get('observation') == observation and node.get('name') == name]
        if len(matching) != 1:
            raise Unsupported('select exactly one observed target')
        selected, = matching
        observed_kind = graph.nodes[selected]['target_type']
        if observed_kind != 'ninja-output':
            if kind is not None and kind != observed_kind:
                raise Unsupported('target kind disagrees with Meson introspection')
            kind = observed_kind
        closure = graph.closure(selected,kinds={'depends'})
        for diagnostic in graph.diagnostics:
            if diagnostic.owner in closure and diagnostic.code not in (
                    'MESON_MODEL_UNATTESTED','NINJA_INPUTS_UNATTESTED','NINJA_MANIFEST_UNATTESTED'):
                raise Unsupported(f'{diagnostic.code}: {diagnostic.detail}')
        for target in sorted(closure):
            units = {graph.nodes[e.target]['path'] for e in graph.edges if e.source == target
                     and e.kind in ('source','source-candidate') and graph.nodes[e.target].get('language') in ('c','cpp')}
            if any(not path.endswith('.c') for path in units):
                raise Unsupported('mixed native source language in selected target')
            if target == selected or model == 'ninja':
                source_paths.update(units)
            else:
                target_kind = graph.nodes[target]['target_type']
                if target_kind not in _LOCAL_LIBRARIES or not units:
                    raise Unsupported('Meson dependencies require observed local library units')
                library_units[target] = (target_kind,units)
    if kind not in {'executable', *_LOCAL_LIBRARIES} or database is None or not source_paths:
        raise Unsupported('target kind, compile database and local C translation units required')
    sources = {}
    all_paths = source_paths.union(*(units for _,units in library_units.values()))
    for path in sorted(all_paths):
        if not _SOURCE_PATH.fullmatch(path):
            raise Unsupported(f'unsupported source path: {path}')
        if sum(path in files for _,files in library_units.values()) + (path in source_paths) > 1:
            raise Unsupported(f'shared translation unit requires separate compile settings: {path}')
        context = compile_context(root,path,database=str(Path(database).resolve()),external_database=True)
        if context.profile.language != 'c' or context.standard not in C_STANDARDS:
            raise Unsupported(f'unsupported C compile context: {path}')
        include_dirs = tuple(Path(include).relative_to(root).as_posix() for include in context.include_dirs)
        flags = context.flags + (('-fwrapv',) if context.profile.signed_wrap else ())
        if context.system_include_dirs:
            raise Unsupported('port requires system includes from the selected host toolchain')
        sources[path] = UnitOptions(include_dirs,context.defines,context.standard,flags)
    if any(lib not in _SYSTEM_LIBRARIES.values() for lib in link_libraries):
        raise Unsupported('unsupported external link library')
    artifacts,report = render_cxx_units(root,sources,cxx_standard=cxx_standard)
    for path,digest in report['inputs'].items():
        if graph.nodes.get('file:'+path,{}).get('sha256') != digest:
            raise Unsupported(f'source changed during generation: {path}')
    lines = ['cmake_minimum_required(VERSION 3.15)','project(ported LANGUAGES CXX)',
             f'set(CMAKE_CXX_STANDARD {cxx_standard})','set(CMAKE_CXX_STANDARD_REQUIRED YES)']
    names = {key: f'um_library_{i}' for i,key in enumerate(library_units,1)}
    if name in names.values():
        raise Unsupported('target name collides with a generated library')
    def add_target(target, target_kind, paths):
        files = ' '.join(f'"{PurePosixPath(path).with_suffix(".cpp")}"' for path in sorted(paths))
        declaration = f'add_executable({target}' if target_kind == 'executable' else (
            f'add_library({target} {target_kind.removesuffix("_library").upper()}')
        lines.append(f'{declaration} {files})')
    for key,(library_kind,units) in library_units.items():
        add_target(names[key],library_kind,units)
    add_target(name,kind,source_paths)
    if names:
        for key in library_units:
            required = [names[e.target] for e in sorted(graph.edges) if e.source == key and e.kind == 'depends']
            if required:
                lines.append(f'target_link_libraries({names[key]} PRIVATE {" ".join(required)})')
        link_libraries = tuple(names[e.target] for e in sorted(graph.edges)
                               if e.source == selected and e.kind == 'depends') + tuple(link_libraries)
    if link_libraries:
        lines.append(f'target_link_libraries({name} PRIVATE {" ".join(link_libraries)})')
    for path,options in sorted(sources.items()):
        if options.flags:
            lines.append(f'set_source_files_properties("{PurePosixPath(path).with_suffix(".cpp")}" '
                         f'PROPERTIES COMPILE_OPTIONS "{";".join(options.flags)}")')
    artifacts['CMakeLists.txt'] = ('\n'.join(lines) + '\n').encode()
    report.update(build_model=model,target=name,target_type=kind,verification='not executed')
    artifacts['migration.json'] = json_bytes(report)
    write_new_directory(output,artifacts)
    return report


def main(argv):
    parser = argparse.ArgumentParser(prog='migrator.py repository cxx-port', description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('index', type=Path)
    parser.add_argument('target')
    parser.add_argument('output', type=Path)
    parser.add_argument('--configuration')
    parser.add_argument('--cxx-standard', type=int, choices=(17,20), default=17)
    parser.add_argument('--model',choices=('cmake','meson','ninja','compile-db'),default='cmake')
    parser.add_argument('--compile-database',type=Path)
    parser.add_argument('--build-dir',type=Path)
    parser.add_argument('--kind',choices=('executable',*sorted(_LOCAL_LIBRARIES)))
    parser.add_argument('--link-library',action='append',default=[])
    parser.add_argument('--trusted', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        if args.model == 'cmake':
            port_cmake_target(args.root, args.index, args.target, args.output,
                              configuration=args.configuration, cxx_standard=args.cxx_standard)
        else:
            port_compilation_target(args.root,args.index,args.target,args.output,model=args.model,
                                    database=args.compile_database,build_dir=args.build_dir,kind=args.kind,
                                    link_libraries=args.link_library,cxx_standard=args.cxx_standard)
        return 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        print(f'CMake port rejected: {error}', file=sys.stderr)
        return 2
