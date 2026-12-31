"""CLI dispatcher and translation API for Universal Migrator (`umig`)."""
import argparse
import sys
from importlib import import_module as _import_module
from pathlib import Path

from universal_migrator.io import read_bounded_bytes, write_new_file
from universal_migrator.errors import Unsupported

__version__ = '1.0.0'
LANGS = ('python', 'c', 'cpp', 'java', 'rust', 'csharp')
UNIVERSAL_LANGS = (*LANGS, 'javascript', 'typescript')
_COMMAND_MODULES = {
    'repository': 'repository_engine.cli',
    'framework': 'universal_migrator.frameworks.migration',
    'memory-compat': 'compiler_pipeline.memory_compat',
    'collect': 'compiler_pipeline.collect',
    'corpus': 'compiler_pipeline.corpus',
    'thinlto': 'compiler_pipeline.thinlto',
    'mixed': 'compiler_pipeline.mixed',
    'llvm-compare': 'compiler_pipeline.llvm_compare',
    'synthesize-rules': 'compiler_pipeline.ruler',
    'wasm-compare': 'compiler_pipeline.wasm_compare',
    'fuzz': 'compiler_pipeline.fuzzing',
    'cycle': 'compiler_pipeline.polyglot_cycle',
    'pyo3': 'universal_migrator.bridges.pyo3_backend',
    'managed': 'universal_migrator.bridges.managed_bridge',
    'migrate': 'compiler_pipeline.routes.migrate_cli',
    'chained': 'compiler_pipeline.routes.chained',
    'c-cpp': 'compiler_pipeline.routes.c_cpp',
    'java-csharp': 'compiler_pipeline.java_csharp.cli',
    'java-python': 'compiler_pipeline.java_python.cli',
    'ts-python': 'compiler_pipeline.ts_python.cli',
    'csharp-java': 'compiler_pipeline.csharp_java.cli',
    'cpp-csharp': 'compiler_pipeline.cpp_csharp.cli',
    'c-rust': 'compiler_pipeline.c_rust.cli',
    'c-python': 'compiler_pipeline.c_python.cli',
    'rust-c': 'compiler_pipeline.rust_c.cli',
    'rust-cpp': 'compiler_pipeline.rust_c.cli_cpp',
    'rust-java': 'compiler_pipeline.rust_java.cli',
    'py-migrate': 'compiler_pipeline.py_target.cli',
    'python-java': 'compiler_pipeline.python_java.cli',
    'analyze': 'compiler_pipeline.cli',
    'verify-ir': 'compiler_pipeline.lir_cli',
    'verify-functions': 'compiler_pipeline.routes.verify_sidecar',
    'route-oracle': 'compiler_pipeline.routes.route_oracle',
    'native': 'compiler_pipeline.native.native_cli',
    'universal': 'universal_migrator.uir.pipeline',
    'doctor': 'universal_migrator.doctor',
    'explain': 'universal_migrator.explain',
    'render-report': 'universal_migrator.report_render',
    'assess': 'universal_migrator.assess',
    'schema': 'universal_migrator.schemas',
    'strangle-plan': 'universal_migrator.strangle_plan',
    'strangle-run': 'universal_migrator.strangle_exec',
    'polish': 'compiler_pipeline.routes.polish',
}
_CORE_COMMANDS = (
    'migrate', 'assess', 'doctor', 'explain', 'render-report',
    'strangle-plan', 'strangle-run', 'repository', 'verify-cert', 'sign-cert',
)
_DIRECT_ROUTE_COMMANDS = (
    'java-csharp', 'c-rust', 'c-cpp', 'java-python', 'ts-python',
    'csharp-java', 'cpp-csharp', 'rust-c', 'rust-cpp', 'py-migrate',
    'chained', 'polish', 'verify-functions',
)
_LAB_COMMANDS = (
    'universal', 'framework', 'memory-compat', 'collect', 'corpus',
    'thinlto', 'mixed', 'llvm-compare', 'synthesize-rules', 'wasm-compare',
    'fuzz', 'cycle', 'pyo3', 'managed', 'c-python', 'rust-java',
    'python-java', 'analyze', 'verify-ir', 'route-oracle', 'native',
    'schema', 'strangle', 'prove', 'verify-proof',
)
_SUBCOMMANDS = sorted({*_COMMAND_MODULES, 'sign-cert', 'verify-cert', 'strangle', 'prove', 'verify-proof', 'lab'})
_COMPAT_EXPORTS = {
    'Parser': 'universal_migrator.legacy.frontend',
    'IR': 'universal_migrator.legacy.semantic',
    'Emit': 'universal_migrator.legacy.backend',
    'PythonEmit': 'universal_migrator.legacy.backend',
    'optimize': 'universal_migrator.legacy.optimizer',
    'translate_modules': 'universal_migrator.portable',
    'migrate_project': 'universal_migrator.legacy.project',
    'translate_brace': 'universal_migrator.frontends.brace',
}
__all__ = [
    'LANGS', 'Path', 'UNIVERSAL_LANGS', 'Unsupported', '__version__', 'argparse',
    'main', 'sys', 'translate', 'translate_legacy', 'translate_universal',
    'write_new_file', *_COMPAT_EXPORTS,
]


def __getattr__(name):
    module = _COMPAT_EXPORTS.get(name)
    if module is None:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    value = getattr(_import_module(module), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(globals().keys() | _COMPAT_EXPORTS.keys())


def _translate_typed(source, source_lang, target, optimize_ir):
    if source_lang == 'csharp':
        from universal_migrator.frontends.csharp import translate_csharp
        return translate_csharp(source, target, optimize_ir=optimize_ir)
    if source_lang == 'python':
        from universal_migrator.portable import translate_modules
        return translate_modules({'entry': source}, 'entry', target, optimize_ir=optimize_ir)
    from universal_migrator.frontends.brace import translate_brace
    return translate_brace(source, source_lang, target, optimize_ir=optimize_ir)


def _translate_advanced(source, source_lang, target):
    from compiler_pipeline.native.native_generics import (
        contains_generics,
        translate_native_generics,
    )
    if contains_generics(source, source_lang):
        return translate_native_generics(source, source_lang, target)
    if source_lang in ('c', 'cpp', 'rust'):
        from compiler_pipeline.native.references import translate_references
        return translate_references(source, source_lang, target)
    if source_lang == 'java':
        from compiler_pipeline.native.java_objects import translate_java_objects
        return translate_java_objects(source, target)
    from universal_migrator.emit.advanced import translate_advanced
    return translate_advanced(source, target)


def translate_universal(source, source_lang, target, *, include_main=True,
                        module_name='module', optimize=True, use_cache=True, verify_lir=False):
    """Translate a supported source subset through the Unified IR (UIR)."""
    if source_lang not in UNIVERSAL_LANGS or target not in UNIVERSAL_LANGS:
        raise Unsupported('unknown language')
    from universal_migrator.uir.pipeline import migrate_source

    return migrate_source(
        source,
        source_lang,
        target,
        module_name=module_name,
        include_main=include_main,
        optimize=optimize,
        use_cache=use_cache,
        verify_lir=verify_lir,
    )


def _translate_legacy_uncached(source, source_lang, target, *, optimize_ir=True, rich=False, advanced=False, scalar=False, tasks=False):
    if tasks:
        if (source_lang, target) != ('csharp', 'python'):
            raise Unsupported('C# Task translation requires --from csharp --to python')
        from universal_migrator.bridges.csharp_tasks import translate_csharp_tasks
        return translate_csharp_tasks(source)
    if source_lang == 'csharp':
        if scalar or advanced:
            raise Unsupported('C# scalar and advanced modes are unsupported')
        return _translate_typed(source, source_lang, target, optimize_ir)
    if scalar:
        from universal_migrator.legacy.backend import Emit, PythonEmit
        from universal_migrator.legacy.frontend import Parser
        from universal_migrator.legacy.optimizer import optimize
        from universal_migrator.legacy.semantic import IR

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


def translate_legacy(source, source_lang, target, *, optimize_ir=True, rich=False, advanced=False, scalar=False, tasks=False, use_cache=True):
    """Deprecated compatibility API: portable checked-64 model; not source-equivalent."""
    import warnings
    warnings.warn("legacy portable translation is deprecated; use umig universal / LIR instead", DeprecationWarning, stacklevel=2)
    if source_lang not in LANGS or target not in LANGS:
        raise Unsupported('unknown language')
    if sum((rich, advanced, scalar, tasks)) > 1:
        raise Unsupported('select one translation mode')
    if not use_cache:
        return _translate_legacy_uncached(
            source, source_lang, target,
            optimize_ir=optimize_ir, rich=rich, advanced=advanced, scalar=scalar, tasks=tasks,
        )
    from universal_migrator.cache import TRANSLATION_CACHE, content_digest
    key = content_digest(
        source, 'legacy', source_lang, target,
        str(optimize_ir), str(rich), str(advanced), str(scalar), str(tasks),
    )
    return TRANSLATION_CACHE.get_or_compute(
        key,
        lambda: _translate_legacy_uncached(
            source, source_lang, target,
            optimize_ir=optimize_ir, rich=rich, advanced=advanced, scalar=scalar, tasks=tasks,
        ),
    )


def translate(source, source_lang, target, *, optimize_ir=True, rich=False,
              advanced=False, scalar=False, tasks=False, legacy_portable=False,
              universal=False):
    """Strict by default; unsupported semantic paths must be explicitly opted into."""
    if universal:
        if any((rich, advanced, scalar, tasks, legacy_portable)):
            raise Unsupported('select one translation mode')
        return translate_universal(source, source_lang, target, optimize=optimize_ir)
    if legacy_portable:
        return translate_legacy(source, source_lang, target, optimize_ir=optimize_ir,
                                rich=rich, advanced=advanced, scalar=scalar, tasks=tasks)
    if (source_lang, target) == ('java', 'python') and not any((rich, advanced, scalar, tasks)):
        from compiler_pipeline.java_scalar_frontend import (
            translate as translate_java_scalar,
        )
        return translate_java_scalar(source)
    if (source_lang, target) == ('csharp', 'python') and not any((rich, advanced, scalar, tasks)):
        from compiler_pipeline.csharp_scalar_frontend import (
            translate as translate_csharp_scalar,
        )
        return translate_csharp_scalar(source)
    raise Unsupported('SEMANTIC_PATH_UNAVAILABLE: no strict lowering for this mode; '
                      'use native scalar/flow for supported systems functions or explicitly '
                      'opt into --universal or --legacy-portable')


def _dispatch_lab(argv: list[str]) -> int:
    """Dispatch experimental/frozen commands under ``umig lab <cmd>``."""
    if not argv or argv[0] in ('-h', '--help'):
        print(
            'umig lab <command> [args...] — experimental, frozen, and compatibility commands\n\n'
            'Available lab commands:\n  ' + ', '.join(sorted(_LAB_COMMANDS)) + '\n\n'
            'Note: top-level aliases (e.g. `umig universal`, `umig fuzz`) remain supported.'
        )
        return 0
    sub = argv[0]
    rest = argv[1:]
    if sub not in _LAB_COMMANDS:
        print(f'unknown lab command: {sub}\nAvailable: {", ".join(sorted(_LAB_COMMANDS))}', file=sys.stderr)
        return 2
    if sub in ('prove', 'verify-proof'):
        from compiler_pipeline.native import verify_program
        return verify_program.main(['prove' if sub == 'prove' else 'verify', *rest])
    if sub == 'strangle':
        return _import_module('compiler_pipeline.mixed').main(rest, strangle=True)
    return _import_module(_COMMAND_MODULES[sub]).main(rest)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'lab':
        return _dispatch_lab(argv[1:])
    if argv and argv[0] in ('sign-cert', 'verify-cert'):
        from compiler_pipeline.certificate import main as certificate_main
        return certificate_main(argv[1:], verify_only=argv[0] == 'verify-cert')
    if argv and argv[0] in ('prove', 'verify-proof'):
        from compiler_pipeline.native import verify_program
        sub = 'prove' if argv[0] == 'prove' else 'verify'
        return verify_program.main([sub, *argv[1:]])
    if argv and argv[0] == 'strangle':
        return _import_module('compiler_pipeline.mixed').main(argv[1:], strangle=True)
    if argv and (module := _COMMAND_MODULES.get(argv[0])):
        return _import_module(module).main(argv[1:])
    p = argparse.ArgumentParser(
        prog='umig',
        description=(
            'Universal Migrator (`umig`) — compiler-backed source-to-source migration.\n\n'
            'Tier 1 — Core:\n'
            '  ' + ', '.join(_CORE_COMMANDS) + '\n'
            '  Quick start: umig migrate <sources...> --from <lang> --to <lang> -o <out>\n\n'
            'Tier 2 — Direct Routes:\n'
            '  ' + ', '.join(_DIRECT_ROUTE_COMMANDS) + '\n\n'
            'Tier 3 — Lab / Deprecated (via `umig lab <cmd>`):\n'
            '  ' + ', '.join(_LAB_COMMANDS) + '\n'
            '  All legacy top-level aliases remain functional for backward compatibility.'
        ),
        epilog=(
            'Run "umig <command> --help" or "umig lab --help" for command-specific options.\n'
            'Frozen / deprecated tiers: "umig universal" (UIR) and --legacy-portable are\n'
            'retained for compatibility only; prefer Tier 2 compiler-backed routes.'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    p.add_argument('source', type=Path, help='source file, manifest, or directory for --discover')
    p.add_argument('output', type=Path, help='new file or project directory')
    choices = UNIVERSAL_LANGS if '--universal' in argv else LANGS
    p.add_argument('--from', dest='source_lang', required=True, choices=choices)
    p.add_argument('--to', dest='target', required=True, choices=choices)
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
    modes.add_argument('--cython-script', action='store_true', help='compile a Python script to C/C++ using the CPython runtime')
    modes.add_argument('--csharp-tasks', action='store_true', help='lower sequential C# console Tasks to Python')
    p.add_argument('--universal', action='store_true',
                   help='(frozen/deprecated) Unified IR (UIR) engine; prefer compiler-backed routes (java-csharp, c-rust, java-python, ts-python, csharp-java, cpp-csharp, rust-c, rust-cpp)')
    p.add_argument('--legacy-portable', action='store_true',
                   help='(frozen/deprecated) explicitly opt into unverified legacy translation semantics; prefer compiler-backed routes')
    p.add_argument('--no-opt', action='store_true', help='disable scalar IR optimization')
    p.add_argument('--entry', help='entry module or relative source path for --discover')
    p.add_argument('--unit', action='append', default=[], help='project-relative source file in the discovered build target')
    p.add_argument('--include-dir', action='append', default=[], help='project-relative C/C++ header search directory for --discover')
    p.add_argument('--define', action='append', default=[], help='C++ project port definition, NAME or NAME=integer')
    p.add_argument('--cxx-standard', type=int, choices=(17, 20), help='C++ standard for --cxx-port')
    p.add_argument('--module-name', help='qualified module or package name for the Cython modes')
    p.add_argument('--console-entry', help='package console entry as module:function for --cython-package')
    a = p.parse_args(argv)
    try:
        if a.universal and a.legacy_portable:
            raise Unsupported('cannot combine --universal and --legacy-portable')
        if a.legacy_portable:
            print('warning: --legacy-portable is deprecated; source equivalence is not established', file=sys.stderr)
        elif a.universal:
            if any((a.scalar, a.rich, a.advanced, a.project, a.workspace, a.discover, a.csharp_tasks,
                    a.cxx_port, a.cython, a.cython_package, a.cython_script)):
                raise Unsupported('--universal cannot be combined with legacy sub-modes')
        elif any((a.scalar, a.rich, a.advanced, a.project, a.workspace, a.discover, a.csharp_tasks,
                  a.cxx_port, a.cython, a.cython_package, a.cython_script)):
            raise Unsupported('SEMANTIC_PATH_UNAVAILABLE: this mode requires --legacy-portable')
        if (a.advanced or a.cython or a.cython_package or a.cython_script or a.csharp_tasks) and a.no_opt:
            raise Unsupported('--no-opt applies to scalar modes')
        if a.entry is not None and not a.discover:
            raise Unsupported('--entry is only for discovery')
        if a.unit and not (a.discover or a.cxx_port):
            raise Unsupported('--unit requires discovery or C++ project porting')
        if a.include_dir and not ((a.discover and a.source_lang in ('c', 'cpp')) or (a.cxx_port and a.unit)):
            raise Unsupported('--include-dir requires a C/C++ workspace')
        if a.define and not (a.cxx_port and a.unit):
            raise Unsupported('--define requires a C++ project port with explicit units')
        if a.cxx_standard and not a.cxx_port:
            raise Unsupported('--cxx-standard requires --cxx-port')
        if a.module_name is not None and not (a.cython or a.cython_package or a.cython_script):
            raise Unsupported('--module-name requires a Cython mode')
        if a.console_entry is not None and not a.cython_package:
            raise Unsupported('--console-entry requires --cython-package')
        if a.cython or a.cython_package or a.cython_script:
            if a.source_lang != 'python':
                raise Unsupported('Cython modes require Python input')
            if a.cython_package:
                from universal_migrator.bridges.cython_backend import migrate_package
                migrate_package(a.source, a.output, a.target, module_name=a.module_name,
                                console_entry=a.console_entry)
            else:
                from universal_migrator.bridges.cython_backend import (
                    translate_extension,
                    translate_script,
                )
                compile_file = translate_script if a.cython_script else translate_extension
                code = compile_file(a.source, a.target, module_name=a.module_name)
                write_new_file(a.output, code)
        elif a.discover:
            from universal_migrator.legacy.discover import migrate_discovered
            migrate_discovered(a.source, a.output, a.target, a.source_lang, entry=a.entry, optimize_ir=not a.no_opt,
                               source_paths=a.unit, include_dirs=a.include_dir)
        elif a.workspace:
            from universal_migrator.legacy.workspace import migrate_workspace
            migrate_workspace(a.source, a.output, a.target, a.source_lang, optimize_ir=not a.no_opt)
        elif a.project:
            if a.source_lang != 'python':
                raise Unsupported('project linking supports Python only')
            from universal_migrator.legacy.project import migrate_project
            migrate_project(a.source, a.output, a.target, optimize_ir=not a.no_opt)
        elif a.cxx_port:
            if (a.source_lang, a.target) != ('c', 'cpp') or a.no_opt:
                raise Unsupported('--cxx-port requires --from c --to cpp and uses Clang validation')
            from compiler_pipeline.native.cxx_port import (
                migrate_cxx_workspace,
                translate_cxx,
            )
            if a.unit:
                migrate_cxx_workspace(a.source, a.output, a.unit, include_dirs=a.include_dir,
                                      defines=a.define, cxx_standard=a.cxx_standard or 17)
            else:
                write_new_file(a.output, translate_cxx(a.source, cxx_standard=a.cxx_standard or 17))
        else:
            source = read_bounded_bytes(a.source, 4 * 1024 * 1024).decode('utf-8-sig')
            code = translate(source, a.source_lang, a.target, rich=a.rich, advanced=a.advanced,
                             scalar=a.scalar, tasks=a.csharp_tasks, optimize_ir=not a.no_opt,
                             legacy_portable=a.legacy_portable, universal=a.universal)
            write_new_file(a.output, code.encode('utf-8'))
    except (OSError, ValueError, RecursionError) as error:
        p.exit(2, f'migration rejected: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
