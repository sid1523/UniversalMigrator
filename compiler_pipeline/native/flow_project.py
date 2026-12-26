"""Export a closed scalar call graph as a C, C++, or Rust library."""
from compiler_pipeline.native import build_context
from compiler_pipeline.scalar_ir import host_abi
from compiler_pipeline.native import flow_engine
import compiler_pipeline.native.project_migration as project
from compiler_pipeline.native import rust_flow
import compiler_pipeline.native.semantic_core as semantic


def migrate(root, config, destination, *, trusted=False, compile_target=False, allow_uncompiled_rust=False, smt_optimize=False, ruler_rules=None):
    root, destination = project.project_paths(root, destination, trusted=trusted)
    extra_rules = ()
    if ruler_rules is not None:
        if not smt_optimize:
            raise semantic.SemanticError('SMT_OPTIMIZE_REQUIRED', '--ruler-rules requires --smt-optimize')
        from pathlib import Path
        from compiler_pipeline.egraph import load_ruler_rules
        from repository_engine.inventory import read_manifest
        extra_rules = load_ruler_rules(read_manifest(Path(ruler_rules), 4 * 1024 * 1024))
    target, selections = project.configuration(config)
    functions = []
    contexts = []
    paths = [project.selection_path(root,entry,extras=('source_profile','compile_database','abi'),
                                    name_validator=flow_engine.selection_name) for entry in selections]
    linked_selectors = {name for entry in selections for name in entry['functions']}
    interfaces = {}
    for source,entry in zip(paths,selections):
        names = entry['functions']
        if ('compile_database' in entry) == ('source_profile' in entry):
            raise semantic.SemanticError('SELECTION_INVALID', 'choose source_profile or compile_database')
        options = {}
        if 'compile_database' in entry:
            context = build_context.load(root, entry['file'], database=entry['compile_database'],
                                         abi=entry.get('abi', host_abi()))
            source_profile = context.profile
            options = {'include_dirs': context.include_dirs, 'defines': context.defines,
                       'flags': context.flags, 'directory': context.directory,
                       'standard': context.standard, 'system_include_dirs': context.system_include_dirs}
            contexts.append({'file': source.relative_to(root).as_posix(),
                             'recorded_compiler': context.recorded_compiler, 'frontend': 'clang',
                             'compile_db_sha256': context.database_digest})
        else:
            if 'abi' in entry:
                raise semantic.SemanticError('SELECTION_INVALID', 'set abi inside source_profile')
            source_profile = project.profile(entry['source_profile'])

        if source_profile.language == 'rust':
            functions.extend(rust_flow.extract(source, source_profile, names, trusted=True,
                                               allow_uncompiled=allow_uncompiled_rust))
        else:
            functions.extend(flow_engine.extract(source,source_profile,names,trusted=True,
                              linked_selectors=linked_selectors,source_interfaces=interfaces,**options))

    program = flow_engine.Program(tuple(functions))
    report = flow_engine.lower(program, target, smt_optimize=smt_optimize, extra_rules=extra_rules)
    code = report.pop('code')
    report['build_contexts'] = contexts
    report['source_symbols'] = {name:{'qualified':value['symbol'],'mangled':value['mangled']}
                                for name,value in sorted(interfaces.items())}
    report['provenance_digest'] = semantic.provenance_digest(program, report['provenance'], context=contexts)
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
    from compiler_pipeline.native.native_cli import main as native_main

    return native_main(['flow', *(sys.argv[1:] if argv is None else argv)])


if __name__ == '__main__':
    raise SystemExit(main())
