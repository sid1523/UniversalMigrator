"""Offline source-to-source migration. Built-in modes use the standard library."""
import argparse
import sys
from pathlib import Path
from frontend import Parser, Unsupported
from semantic import IR
from backend import Emit, PythonEmit
from optimizer import optimize
from rich import translate_modules
from project import migrate_project
from brace import translate_brace
from migration_io import write_new_file
LANGS=('python','c','cpp','java','rust','csharp')


def _translate_typed(source, source_lang, target, optimize_ir):
    if source_lang == 'csharp':
        from csharp import translate_csharp
        return translate_csharp(source, target, optimize_ir=optimize_ir)
    if source_lang == 'python':
        return translate_modules({'entry': source}, 'entry', target, optimize_ir=optimize_ir)
    return translate_brace(source, source_lang, target, optimize_ir=optimize_ir)


def _translate_advanced(source, source_lang, target):
    from native_generics import contains_generics, translate_native_generics
    if contains_generics(source, source_lang):
        return translate_native_generics(source, source_lang, target)
    if source_lang in ('c', 'cpp', 'rust'):
        from references import translate_references
        return translate_references(source, source_lang, target)
    if source_lang == 'java':
        from java_objects import translate_java_objects
        return translate_java_objects(source, target)
    from advanced import translate_advanced
    return translate_advanced(source, target)


def translate_legacy(source, source_lang, target, *, optimize_ir=True, rich=False, advanced=False, scalar=False, tasks=False):
    """Explicit compatibility API: portable checked-64 model; not source-equivalent."""
    if source_lang not in LANGS or target not in LANGS:
        raise Unsupported('unknown language')
    if sum((rich, advanced, scalar, tasks)) > 1:
        raise Unsupported('select one translation mode')
    if tasks:
        if (source_lang, target) != ('csharp', 'python'):
            raise Unsupported('C# Task translation requires --from csharp --to python')
        from csharp_tasks import translate_csharp_tasks
        return translate_csharp_tasks(source)
    if source_lang == 'csharp':
        return _translate_typed(source, source_lang, target, optimize_ir)
    if scalar:
        ir = IR(Parser(source, source_lang).program())
        if optimize_ir:
            optimize(ir)
        return (PythonEmit() if target == 'python' else Emit(target)).render(ir)
    if rich:
        return _translate_typed(source, source_lang, target, optimize_ir)
    if advanced:
        return _translate_advanced(source, source_lang, target)
    try:
        return _translate_typed(source, source_lang, target, optimize_ir)
    except Unsupported as typed_error:
        try:
            return _translate_advanced(source, source_lang, target)
        except Unsupported as advanced_error:
            if str(advanced_error) in str(typed_error):
                raise typed_error from None
            raise Unsupported(f'{typed_error}\nadvanced frontend: {advanced_error}') from None


def translate(source, source_lang, target, *, optimize_ir=True, rich=False,
              advanced=False, scalar=False, tasks=False, legacy_portable=False):
    """Strict by default; unsupported semantic paths must be explicitly opted into."""
    if legacy_portable:
        return translate_legacy(source, source_lang, target, optimize_ir=optimize_ir,
                                rich=rich, advanced=advanced, scalar=scalar, tasks=tasks)
    if (source_lang, target) == ('java', 'python') and not any((rich, advanced, scalar, tasks)):
        from java_scalar import translate as translate_java_scalar
        return translate_java_scalar(source)
    raise Unsupported('SEMANTIC_PATH_UNAVAILABLE: no strict lowering for this mode; '
                      'use native scalar/flow for supported systems functions or explicitly '
                      'opt into the legacy portable model')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'memory-compat':
        from compiler_pipeline.memory_compat import main as memory_compat_main
        return memory_compat_main(argv[1:])
    if argv and argv[0] == 'collect':
        from compiler_pipeline.collect import main as collect_main
        return collect_main(argv[1:])
    if argv and argv[0] == 'corpus':
        from compiler_pipeline.corpus import main as corpus_main
        return corpus_main(argv[1:])
    if argv and argv[0] == 'thinlto':
        from compiler_pipeline.thinlto import main as thinlto_main
        return thinlto_main(argv[1:])
    if argv and argv[0] == 'mixed':
        from compiler_pipeline.mixed import main as mixed_main
        return mixed_main(argv[1:])
    if argv and argv[0] == 'analyze':
        from compiler_pipeline.cli import main as analyze_main
        return analyze_main(argv[1:])
    if argv and argv[0] == 'native':
        from native_cli import main as native_main
        return native_main(argv[1:])
    p = argparse.ArgumentParser(description=__doc__,
                                epilog='Use "%(prog)s native --help" for compiler-backed systems migration.')
    p.add_argument('source', type=Path, help='source file, manifest, or directory for --discover')
    p.add_argument('output', type=Path, help='new file or project directory')
    p.add_argument('--from', dest='source_lang', required=True, choices=LANGS)
    p.add_argument('--to', dest='target', required=True, choices=LANGS)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--scalar', action='store_true', help='use the original integer-only subset')
    modes.add_argument('--rich', action='store_true', help='use the typed scalar subset')
    modes.add_argument('--advanced', action='store_true', help='use the advanced frontend for the source language')
    modes.add_argument('--project', action='store_true', help='link an explicit Python project manifest')
    modes.add_argument('--workspace', action='store_true', help='link an explicit scalar workspace manifest')
    modes.add_argument('--discover', action='store_true', help='discover and link a scalar workspace')
    modes.add_argument('--cxx-port', action='store_true', help='port a C translation unit to Clang-checked C++17')
    modes.add_argument('--cython', action='store_true', help='compile Python to C or C++ extension source using Cython')
    modes.add_argument('--cython-package', action='store_true', help='compile an explicit Python package tree using Cython')
    modes.add_argument('--csharp-tasks', action='store_true', help='lower sequential C# console Tasks to Python')
    p.add_argument('--legacy-portable', action='store_true',
                   help='explicitly opt into unverified legacy translation semantics')
    p.add_argument('--no-opt', action='store_true', help='disable scalar IR optimization')
    p.add_argument('--entry', help='entry module or relative source path for --discover')
    p.add_argument('--module-name', help='qualified module or package name for the Cython modes')
    a = p.parse_args(argv)
    try:
        if a.legacy_portable:
            print('warning: legacy portable semantics; source equivalence is not established', file=sys.stderr)
        elif any((a.scalar, a.rich, a.advanced, a.project, a.workspace, a.discover,
                  a.cxx_port, a.cython, a.cython_package, a.csharp_tasks)):
            raise Unsupported('SEMANTIC_PATH_UNAVAILABLE: this mode requires --legacy-portable')
        if (a.advanced or a.cython or a.cython_package or a.csharp_tasks) and a.no_opt:
            raise Unsupported('--no-opt applies to scalar modes')
        if a.entry is not None and not a.discover:
            raise Unsupported('--entry is only for discovery')
        if a.module_name is not None and not (a.cython or a.cython_package):
            raise Unsupported('--module-name requires a Cython mode')
        if a.cython or a.cython_package:
            if a.source_lang != 'python':
                raise Unsupported('Cython extension mode requires Python input')
            if a.cython_package:
                from cython_backend import migrate_package
                migrate_package(a.source, a.output, a.target, module_name=a.module_name)
            else:
                from cython_backend import translate_extension
                code = translate_extension(a.source, a.target, module_name=a.module_name)
                write_new_file(a.output, code)
        elif a.discover:
            from discover import migrate_discovered
            migrate_discovered(a.source, a.output, a.target, a.source_lang, entry=a.entry, optimize_ir=not a.no_opt)
        elif a.workspace:
            from workspace import migrate_workspace
            migrate_workspace(a.source, a.output, a.target, a.source_lang, optimize_ir=not a.no_opt)
        elif a.project:
            if a.source_lang != 'python':
                raise Unsupported('project linking supports Python only')
            migrate_project(a.source, a.output, a.target, optimize_ir=not a.no_opt)
        elif a.cxx_port:
            if (a.source_lang, a.target) != ('c', 'cpp') or a.no_opt:
                raise Unsupported('--cxx-port requires --from c --to cpp and uses Clang validation')
            from cxx_port import translate_cxx
            write_new_file(a.output, translate_cxx(a.source))
        else:
            source = a.source.read_bytes().decode('utf-8-sig')
            code = translate(source, a.source_lang, a.target, rich=a.rich, advanced=a.advanced,
                             scalar=a.scalar, tasks=a.csharp_tasks, optimize_ir=not a.no_opt,
                             legacy_portable=a.legacy_portable)
            write_new_file(a.output, code.encode('utf-8'))
    except (OSError, ValueError, RecursionError) as error:
        p.exit(2, f'migration rejected: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
