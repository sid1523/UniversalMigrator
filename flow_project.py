"""Export a closed scalar call graph as a C, C++, or Rust library."""
from pathlib import Path

import build_context
import flow_engine
import project_migration as project
import rust_flow
import semantic_core as semantic


def migrate(root, config, destination, *, trusted=False, compile_target=False, allow_uncompiled_rust=False, smt_optimize=False):
    if trusted is not True:
        raise semantic.SemanticError('TRUST_REQUIRED', 'compiler-backed project extraction requires trusted local sources')
    root = Path(root).resolve()
    destination = Path(destination).absolute()
    if not root.is_dir():
        raise semantic.SemanticError('PROJECT_NOT_FOUND', str(root))
    if destination.exists() or destination.is_symlink():
        raise semantic.SemanticError('DESTINATION_EXISTS', str(destination))

    target, selections = project.configuration(config)
    functions = []
    contexts = []
    for entry in selections:
        source = project.selection_path(root, entry, extras=('source_profile', 'compile_database', 'abi'))
        names = entry['functions']
        if ('compile_database' in entry) == ('source_profile' in entry):
            raise semantic.SemanticError('SELECTION_INVALID', 'choose source_profile or compile_database')
        options = {}
        if 'compile_database' in entry:
            context = build_context.load(root, entry['file'], database=entry['compile_database'],
                                         abi=entry.get('abi', 'LP64'))
            source_profile = context.profile
            options = {'include_dirs': context.include_dirs, 'defines': context.defines,
                       'flags': context.flags, 'directory': context.directory}
            contexts.append({'file': source.relative_to(root).as_posix(),
                             'compile_db_sha256': context.database_digest})
        else:
            if 'abi' in entry:
                raise semantic.SemanticError('SELECTION_INVALID', 'set abi inside source_profile')
            source_profile = project.profile(entry['source_profile'])

        if source_profile.language == 'rust':
            functions.extend(rust_flow.extract(source, source_profile, names, trusted=True,
                                               allow_uncompiled=allow_uncompiled_rust))
        else:
            functions.extend(flow_engine.extract(source, source_profile, names, trusted=True, **options))

    report = flow_engine.lower(flow_engine.Program(tuple(functions)), target, smt_optimize=smt_optimize)
    code = report.pop('code')
    report['build_contexts'] = contexts
    report['provenance_digest'] = semantic.provenance_digest(flow_engine.Program(tuple(functions)), report['provenance'], context=contexts)
    report['semantic_status'] = report['status']
    report['status'] = 'GENERATED_NOT_COMPILED'
    if target.language == 'rust':
        files = {'src/lib.rs': code, 'Cargo.toml': project.cargo_manifest(target)}
    else:
        extension = 'c' if target.language == 'c' else 'cpp'
        unit = f'src/migrated.{extension}'
        header = 'include/migrated.h' if target.language == 'c' else 'include/migrated.hpp'
        declarations = []
        for fn in functions:
            args = ', '.join(semantic._native_type(p.type, target.language) + ' ' + p.name
                             for p in fn.parameters)
            if not args and target.language == 'c':
                args = 'void'
            declarations.append(f'{semantic._native_type(fn.returns, target.language)} {fn.name}({args});')
        include = '#include <stdint.h>' if target.language == 'c' else '#include <cstdint>'
        files = {unit: code, header: '\n'.join(['#pragma once', include, *declarations, '']),
                 'CMakeLists.txt': project.cmake_manifest(target, [unit])}
    return project.publish(destination, files, report, target, compile_target=compile_target, link_check=True)


def main(argv=None):
    """Compatibility entry point for the standalone project script."""
    import sys
    from native_cli import main as native_main

    return native_main(['flow', *(sys.argv[1:] if argv is None else argv)])


if __name__ == '__main__':
    raise SystemExit(main())
