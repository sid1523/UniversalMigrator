"""Opt-in Python to C-family compilation with the CPython extension ABI."""

import importlib.util
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from universal_migrator.io import json_bytes, read_bounded_bytes, write_new_directory
from universal_migrator.io import sha256_bytes as sha
from universal_migrator.errors import Unsupported

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MODULE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*')


def check_mode(target, module_name):
    if target not in ('c', 'cpp'):
        raise Unsupported('Cython extension mode targets C or C++')
    if not isinstance(module_name, str) or not MODULE.fullmatch(module_name):
        raise Unsupported('set --module-name to a qualified Python module identifier')
    if importlib.util.find_spec('Cython') is None:
        raise Unsupported('Cython extension mode requires Cython 3.x in this Python environment')


def compile_source(data, target, module_name, *, package_init=False, script=False):
    with TemporaryDirectory(prefix='universal-migrator-cython-') as directory:
        root = Path(directory)
        input_name = '__init__.py' if package_init else module_name.rsplit('.', 1)[-1] + '.py'
        output_name = 'generated.c' if target == 'c' else 'generated.cpp'
        (root / input_name).write_bytes(data)
        command = [
            sys.executable, '-m', 'cython', '-3', '--module-name', module_name,
            '-X', 'annotation_typing=False,emit_code_comments=False', '-o', output_name, input_name,
        ]
        if target == 'cpp':
            command.append('--cplus')
        if script:
            command.extend(('--embed', '--lenient'))
        try:
            result = subprocess.run(command, cwd=root, capture_output=True, encoding='utf-8',
                                    errors='replace', timeout=120)
        except subprocess.TimeoutExpired as error:
            raise Unsupported('Cython translation exceeded 120 seconds') from error
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise Unsupported('Cython could not translate the Python source:\n' + detail)
        artifact = root / output_name
        if not artifact.is_file() or artifact.stat().st_size == 0:
            raise Unsupported('Cython did not produce C-family source')
        return artifact.read_bytes()


def translate_extension(source, target, *, module_name=None):
    """Compile one Python file to Cython-generated CPython extension source."""
    source = Path(source)
    if source.suffix != '.py':
        raise Unsupported('Cython extension mode requires a .py source file')
    require_unlinked(source)
    if module_name is None:
        module_name = source.resolve().parent.name if source.stem == '__init__' else source.stem
    check_mode(target, module_name)
    with source.open('rb') as stream:
        data = stream.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise Unsupported('Cython source exceeds 4 MiB bound')
    return compile_source(data, target, module_name, package_init=source.stem == '__init__')


def translate_script(source, target, *, module_name=None):
    """Generate an executable translation unit that starts the CPython runtime."""
    source = Path(source)
    if source.suffix != '.py' or source.stem == '__init__':
        raise Unsupported('Cython script mode requires a Python script file')
    require_unlinked(source)
    module_name = source.stem if module_name is None else module_name
    check_mode(target, module_name)
    if '.' in module_name:
        raise Unsupported('Cython script mode requires an unqualified module name')
    if module_name == '__main__':
        # CPython has already installed its bootstrap __main__ by the time
        # Cython imports the embedded module. Use a distinct registration
        # name so Cython can run the source as __main__.
        module_name = 'um_embedded_main'
    return compile_source(read_bounded_bytes(source, MAX_SOURCE_BYTES, reject_links=True), target, module_name, script=True)


def require_unlinked(path):
    metadata = path.lstat()
    junction_tag = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', None)
    junction = junction_tag is not None and getattr(metadata, 'st_reparse_tag', None) == junction_tag
    if stat.S_ISLNK(metadata.st_mode) or junction:
        raise Unsupported(f'linked paths in the Cython package are unsupported: {path}')
    return metadata


def migrate_package(source, output, target, *, module_name=None, console_entry=None):
    """Generate extension source for all Python files in a package directory."""
    source, output = Path(source), Path(output)
    require_unlinked(source)
    if not source.is_dir() or not (source / '__init__.py').is_file():
        raise Unsupported('Cython package mode requires a directory containing __init__.py')
    source = source.resolve()
    if output.resolve().is_relative_to(source):
        raise Unsupported('Cython package output must be outside the package source')
    if output.exists():
        raise FileExistsError(f'Cython package output already exists: {output}')
    package = source.name if module_name is None else module_name
    check_mode(target, package)
    if console_entry is not None:
        entry_module, _, entry_function = console_entry.partition(':')
        if (not MODULE.fullmatch(entry_module) or not MODULE.fullmatch(entry_function)
                or '.' in entry_function
                or (entry_module != package and not entry_module.startswith(package + '.'))):
            raise Unsupported('console entry must name a function in the generated package as module:function')
    package_path = Path(*package.split('.'))
    files, modules, resources = {}, [], []

    def walk_error(error):
        raise error

    for directory, dirs, names in os.walk(source, followlinks=False, onerror=walk_error):
        directory = Path(directory)
        dirs[:] = sorted(name for name in dirs if name not in ('__pycache__', '.git'))
        for name in dirs:
            require_unlinked(directory / name)
        for name in sorted(names):
            path = directory / name
            mode = require_unlinked(path).st_mode
            if not stat.S_ISREG(mode):
                raise Unsupported(f'package entry must be a regular file: {path}')
            if path.suffix in ('.pyc', '.pyo'):
                continue
            relative = path.relative_to(source)
            artifact = package_path / relative
            data = read_bounded_bytes(path, MAX_SOURCE_BYTES, reject_links=True)
            if path.suffix == '.py':
                parts = relative.parts[:-1] if path.stem == '__init__' else relative.with_suffix('').parts
                module = '.'.join((package, *parts))
                if not MODULE.fullmatch(module):
                    raise Unsupported(f'Python source path is not an importable module: {relative}')
                artifact = artifact.with_suffix('.c' if target == 'c' else '.cpp')
                try:
                    generated = compile_source(data, target, module, package_init=path.stem == '__init__')
                except Unsupported as error:
                    raise Unsupported(f'{relative}: {error}') from error
                modules.append({
                    'module': module, 'source': relative.as_posix(), 'output': artifact.as_posix(),
                    'input_sha256': sha(data), 'output_sha256': sha(generated),
                })
                data = generated
            else:
                resources.append({'output': artifact.as_posix(), 'sha256': sha(data)})
            if artifact in files:
                raise Unsupported(f'package output path collision: {artifact}')
            files[artifact] = data

    report = {'format': 'cython-cpython-package-v1', 'package': package,
              'target': target, 'modules': modules, 'resources': resources,
              'verification': 'not built'}
    if console_entry is not None:
        if not any(item['module'] == entry_module for item in modules):
            raise Unsupported(f'console entry module is absent from the generated package: {entry_module}')
        launcher = Path('console.c' if target == 'c' else 'console.cpp')
        # Match the entry point protocol used by Python console script installers.
        script = ('import re\nimport sys\nfrom importlib import import_module\n'
                  f'entry = getattr(import_module({entry_module!r}), {entry_function!r})\n'
                  'sys.argv[0] = re.sub(r"(-script\\.pyw|\\.exe)?$", "", sys.argv[0])\n'
                  'sys.exit(entry())\n')
        files[launcher] = compile_source(script.encode('utf-8'), target, 'um_package_console', script=True)
        report['console'] = {'entry': console_entry, 'output': launcher.as_posix(),
                             'output_sha256': sha(files[launcher])}
    files[Path('migration.json')] = json_bytes(report)
    write_new_directory(output, files)
    return report
