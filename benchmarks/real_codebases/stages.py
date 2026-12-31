"""Measure the portable discovery pipeline and compare declared CLI workloads."""

from copy import deepcopy
from pathlib import Path
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
from xml.sax.saxutils import quoteattr

from benchmark import EXT, LANGUAGES, compile_generated, invoke
from compiler_pipeline.corpus_archives import sha256
from compiler_pipeline.native.cxx_port import migrate_cxx_workspace, project_definitions
from universal_migrator.bridges.cython_backend import translate_script
from universal_migrator.legacy.discover import _discover_units, _discovery_manifest, _source_files, guarded_python_entries
from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
from universal_migrator.io import source_path
from repository_engine.verification import tree_snapshot
from universal_migrator.legacy.workspace import SUFFIX, _migrate_workspace, native_include_dirs

MINCTEST_DURATION = re.compile(rb'(?m)^([ \t][^\r\n]*\bpass: *[0-9]+ +fail: *[0-9]+) +[0-9]+ms(?=\r?$)')


def failure(error):
    return {'status': 'failed', 'diagnostic': str(error)[:600]}


def compiler_result(args, work):
    if not shutil.which(args[0]):
        return {'status': 'tool missing', 'tool': args[0]}
    try:
        result = invoke(args, work)
    except subprocess.TimeoutExpired:
        return {'status': 'timeout'}
    if result.returncode:
        return {'status': 'failed', 'diagnostic': (result.stderr + result.stdout).strip()[:600]}
    return {'status': 'passed'}


def java_command(javac, classes, name):
    suffix = 'java.exe' if sys.platform == 'win32' else 'java'
    java = str(Path(javac).resolve().with_name(suffix)) if javac else 'java'
    return [java, '-cp', str(classes), name]


def build(path, target):
    if target in ('c', 'cpp', 'rust'):
        commands = {'c': ['gcc', '-std=c11'], 'cpp': ['g++', '-std=c++17'],
                    'rust': ['rustc', '--edition=2021', '--crate-name', 'migrated']}
        command = commands[target]
        executable = path.parent / 'migrated.exe'
        args = [*command, path.name, '-o', executable.name]
        if target in ('c', 'cpp'):
            args.append('-lm')
        result = compiler_result(args, path.parent)
        return result, [str(executable)] if result['status'] == 'passed' else None
    result = compile_generated(path, target)
    javac = shutil.which('javac')
    commands = {'python': [sys.executable, '-X', 'utf8', '-I', '-B', str(path)],
                'java': java_command(javac, path.parent, 'Main'),
                'csharp': ['dotnet', str(path.parent / 'bin' / 'Debug' / 'net10.0' / Path(PROJECT_FILE).with_suffix('.dll'))]}
    return result, commands[target] if result['status'] == 'passed' else None


def api_driver(workload):
    path = workload.get('api_driver')
    if path is None:
        return None
    if not workload.get('cxx_port'):
        raise ValueError('API drivers require a C-to-C++ port workload')
    root = Path(__file__).resolve().with_name('native_cases')
    return source_path(root, path, {'.c'}, set())


def python_api_driver(workload):
    root = Path(__file__).resolve().with_name('native_cases')
    return source_path(root, workload['python_api_driver'], {'.py'}, set())


def build_original(source, language, work, workload):
    """Build a trusted workload from the original archive files, leaving them intact."""
    if 'cmake' in workload:
        spec = workload['cmake']
        target = spec['target']
        options = spec.get('options', [])
        if (language != 'c' or not re.fullmatch(r'[A-Za-z_][\w.+-]*', target)
                or not all(re.fullmatch(r'-D[A-Za-z_][\w]*=(?:ON|OFF|[0-9]+)', option) for option in options)):
            raise ValueError('unsupported CMake workload selection')
        query = work / '.cmake/api/v1/query/codemodel-v2'
        query.parent.mkdir(parents=True)
        query.touch()
        state = compiler_result(['cmake', '-G', 'Ninja', '-S', str(source), '-B', str(work), *options], work)
        if state['status'] == 'passed':
            state = compiler_result(['cmake', '--build', str(work), '--target', target], work)
        binary = Path(spec['executable'])
        if binary.is_absolute() or '..' in binary.parts:
            raise ValueError('CMake workload executable must be inside the build tree')
        return state, [str(work / binary)]
    paths = [workload['entry'], *workload.get('additional_sources', [])]
    seen = set()
    files = [str(source_path(source, path, SUFFIX[language], seen)) for path in paths]
    if language == 'python':
        if len(files) != 1:
            raise ValueError('Python workloads use one script entry')
        result = compile_generated(Path(files[0]), 'python')
        if 'python_api_driver' in workload:
            package = Path(files[0])
            if package.name != '__init__.py':
                raise ValueError('Python API workload requires a package initializer')
            driver = python_api_driver(workload)
            return result, [sys.executable, '-X', 'utf8', '-I', '-B', '-c',
                            'import sys, runpy; sys.path.insert(0, sys.argv[1]); runpy.run_path(sys.argv[2])',
                            str(package.parent.parent), str(driver)]
        return result, [sys.executable, '-X', 'utf8', '-E', '-s', '-B', files[0]]
    work.mkdir()
    executable = work / 'original.exe'
    launch = [str(executable)]
    if language in ('c', 'cpp'):
        choices = ('gcc', 'clang') if language == 'c' else ('g++', 'clang++')
        compiler = workload.get('original_compiler', choices[0])
        if compiler not in choices:
            raise ValueError('original compiler must match the workload language')
        args = [shutil.which(compiler) or compiler, '-std=c11' if language == 'c' else '-std=c++17']
        args.extend(f'-D{name}={value}' for name, value in project_definitions(workload.get('defines', ())).items())
        for directory in native_include_dirs(source, workload.get('include_dirs', ())):
            args.extend(('-I', str(directory)))
        # Match the project-relative source labels emitted by the port's #line directives.
        relative = [Path(file).relative_to(source).as_posix() for file in files]
        args.extend(f'./{file}' if file.startswith(('-', '@')) else file for file in relative)
        driver = api_driver(workload)
        if driver:
            args.append(str(driver))
        args.extend(('-o', str(executable), '-lm'))
        return compiler_result(args, source), launch
    elif language == 'java':
        main = workload.get('main_class', Path(files[0]).stem)
        if not re.fullmatch(r'[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*', main):
            raise ValueError('invalid Java workload main class')
        args = ['javac', '-proc:none', '-encoding', 'UTF-8', '-d', str(work), *files]
        launch = java_command(shutil.which('javac'), work, main)
    elif language == 'rust':
        if len(files) != 1:
            raise ValueError('Rust workloads use one crate root')
        args = ['rustc', '--edition=2021', '--crate-name', 'original']
        if workload.get('rust_tests'):
            args.append('--test')
        args.extend((files[0], '-o', str(executable)))
    else:
        items = '\n'.join('    <Compile Include=' + quoteattr(file) + ' />' for file in files)
        (work / PROJECT_FILE).write_text(PROJECT_TEXT.replace('    <Compile Include="Program.cs" />', items), encoding='utf-8')
        result = compile_generated(work / 'Program.cs', 'csharp')
        return result, ['dotnet', str(work / 'bin' / 'Debug' / 'net10.0' / Path(PROJECT_FILE).with_suffix('.dll'))]
    return compiler_result(args, work), launch


def workload_args(directory, workload, args):
    """Give each process its own file inputs and identical relative arguments."""
    sizes = workload.get('file_sizes', {})
    fixtures = {}
    for arg in args:
        name = arg.removeprefix('file:')
        if name == arg or name not in sizes or arg in fixtures:
            continue
        size = sizes[name]
        relative = Path('fixtures') / name
        if (relative.parent != Path('fixtures') or relative.name != name
                or '\\' in name or ':' in name or type(size) is not int or not 0 <= size <= 10_000_000):
            raise ValueError('invalid CLI workload fixture')
        path = directory / relative
        path.parent.mkdir(exist_ok=True)
        with path.open('xb') as stream:
            stream.truncate(size)
        fixtures[arg] = relative.as_posix()
    return [fixtures.get(arg, arg) for arg in args]


def runtime_directory(source, directory, workload):
    """Seed an independent working directory with declared archive files."""
    directory.mkdir(parents=False, exist_ok=False)
    if 'runtime_assets' not in workload:
        return directory
    assets = workload['runtime_assets']
    if not isinstance(assets, dict):
        raise ValueError('runtime_assets must map working paths to archive paths')
    source = Path(source).resolve()
    for destination, archived in sorted(assets.items()):
        relative = Path(destination)
        original = Path(archived)
        if (not relative.parts or relative.anchor or '..' in relative.parts or original.anchor
                or '..' in original.parts):
            raise ValueError('runtime asset paths must be relative and contained')
        original = (source / original).resolve()
        if not original.is_relative_to(source) or not original.is_file():
            raise ValueError(f'missing or outside runtime asset: {archived}')
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as output:
            with original.open('rb') as input_file:
                shutil.copyfileobj(input_file, output)
    return directory


def case_stdin(workload, index):
    inputs = workload.get('stdin_text')
    if inputs is None:
        return {'stdin': subprocess.DEVNULL}
    if len(inputs) != len(workload['cases']) or not all(isinstance(value, str) for value in inputs):
        raise ValueError('stdin_text requires one text input per declared case')
    return {'input': inputs[index].encode('utf-8')}


def run_original(source, language, work, workload):
    build_status, command = build_original(source, language, work / 'original', workload)
    original = {'compile': build_status, 'execution': {'status': 'skipped'}}
    if build_status['status'] != 'passed':
        return original, None
    rows = []
    for i, args in enumerate(workload['cases']):
        cwd = runtime_directory(source, work / f'original-run-{i}', workload)
        actual_args = workload_args(cwd, workload, args)
        try:
            result = subprocess.run([*command, *actual_args], cwd=cwd,
                                    **case_stdin(workload, i), capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as error:
            rows.append({'args': args, **failure(error)})
        else:
            rows.append({'args': args, 'status': 'failed' if crashed(result) else 'passed',
                         'exit': result.returncode, 'stdout': result.stdout[:400].decode('utf-8', errors='backslashreplace'),
                         'stderr': result.stderr[:400].decode('utf-8', errors='backslashreplace')})
    original['execution'] = {'status': 'passed' if rows and all(row['status'] == 'passed' for row in rows) else 'failed',
                             'cases': rows}
    return original, command if original['execution']['status'] == 'passed' else None


def crashed(result):
    return result.returncode < 0 or (sys.platform == 'win32' and result.returncode >= 0xc0000000)


def diagnostics(result, program_name):
    prefix = program_name.encode('utf-8') + b': '
    return result.stderr.removeprefix(prefix) if result.stderr.startswith(prefix) else result.stderr


def normalize_cli_program(text, command):
    name = Path(command[-1]).name.encode('utf-8')
    return re.sub(rb'(?m)^(usage: )?' + re.escape(name) + rb'(?=[: ])', rb'\g<1><program>', text)


def run_cases(source, output, target, original, migrated, workload, *, embedded=False, native_argv0=False):
    rows = []
    environment = os.environ.copy()
    if embedded:
        environment.pop('PYTHONPATH', None)
        environment['PYTHONHOME'] = sys.base_prefix
        environment['COLUMNS'] = '80'
        if sys.platform == 'win32':
            environment['PATH'] = sys.base_prefix + os.pathsep + environment['PATH']
    same_argv0 = embedded or native_argv0
    for i, args in enumerate(workload['cases']):
        stdin = case_stdin(workload, i)
        original_cwd = runtime_directory(source, output / f'original-run-{i}', workload)
        migrated_cwd = runtime_directory(source, output / f'migrated-run-{i}', workload)
        original_args = workload_args(original_cwd, workload, args)
        migrated_args = workload_args(migrated_cwd, workload, args)
        try:
            want = subprocess.run([*original, *original_args], cwd=original_cwd, env=environment,
                                  **stdin, capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as error:
            rows.append({'args': args, 'status': 'original failed to run', 'diagnostic': str(error)})
            continue
        try:
            # Embedded builds expose the native argv directly. Compare the same launch name
            # on both sides so argparse can make identical width and alignment decisions.
            command = [original[-1], *migrated_args] if same_argv0 else [*migrated, *migrated_args]
            got = subprocess.run(command, executable=migrated[0] if same_argv0 else None,
                                 cwd=migrated_cwd, env=environment, **stdin,
                                 capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as error:
            rows.append({'args': args, 'status': 'migrated failed to run', 'diagnostic': str(error)})
            continue
        terminated = [side for side, result in (('original', want), ('migrated', got)) if crashed(result)]
        if terminated:
            rows.append({'args': args, 'status': 'process terminated abnormally', 'processes': terminated,
                         'original_status_code': want.returncode, 'migrated_status_code': got.returncode})
            continue
        exact = (want.returncode, want.stdout, want.stderr) == (got.returncode, got.stdout, got.stderr)
        want_out, got_out, want_error, got_error = want.stdout, got.stdout, want.stderr, got.stderr
        if workload.get('normalize_newlines'):
            want_out, got_out, want_error, got_error = (part.replace(b'\r\n', b'\n') for part in
                                                       (want_out, got_out, want_error, got_error))
        if workload.get('normalize_argv0'):
            argv0 = original[-1] if same_argv0 else 'Main' if target == 'java' else migrated[-1]
            expected, actual = diagnostics(want, original[-1]), diagnostics(got, argv0)
            if expected != want.stderr and actual != got.stderr:
                want_error, got_error = expected, actual
                if workload.get('normalize_newlines'):
                    want_error, got_error = (part.replace(b'\r\n', b'\n') for part in (expected, actual))
        if workload.get('normalize_usage_program'):
            want_out, want_error = (normalize_cli_program(part, original) for part in (want_out, want_error))
            got_out, got_error = (normalize_cli_program(part, original if same_argv0 else migrated)
                                  for part in (got_out, got_error))
        if (workload.get('normalize_traceback') and want.returncode and got.returncode
                and all(part.startswith(b'Traceback (most recent call last):') for part in (want_error, got_error))):
            want_error, got_error = (part.splitlines()[-1] for part in (want_error, got_error))
        if workload.get('normalize_minctest_duration'):
            want_out, got_out = (MINCTEST_DURATION.sub(rb'\1 <duration>', part) for part in (want_out, got_out))
        normalized = (want.returncode, want_out, want_error) == (got.returncode, got_out, got_error)
        row = {'args': args, 'status': 'exact' if exact else 'normalized' if normalized else 'mismatch',
               'original_exit': want.returncode, 'migrated_exit': got.returncode}
        try:
            expected_tree = tree_snapshot(original_cwd)
            actual_tree = tree_snapshot(migrated_cwd)
        except (OSError, ValueError) as error:
            row.update(status='filesystem observation incomplete', diagnostic=str(error))
        else:
            differences = sorted(path for path in expected_tree.keys() | actual_tree.keys()
                                 if expected_tree.get(path) != actual_tree.get(path))
            row['working_tree_matches'] = not differences
            if differences:
                row.update(status='mismatch', differing_paths=differences)
        if not (exact or normalized):
            for name, result in (('original', want), ('migrated', got)):
                row[name + '_stdout'] = result.stdout[:500].decode('utf-8', errors='backslashreplace')
                row[name + '_stderr'] = result.stderr[:500].decode('utf-8', errors='backslashreplace')
        rows.append(row)
    return rows


def behavior_stages(cases):
    if not cases:
        return ({'status': 'skipped', 'completed': 0, 'requested': 0},
                {'status': 'incomplete', 'cases': []})
    completed = sum('migrated_exit' in case for case in cases)
    execution = {'status': 'passed' if completed == len(cases) else 'failed',
                 'completed': completed, 'requested': len(cases)}
    statuses = {case['status'] for case in cases}
    status = ('passed' if statuses <= {'exact', 'normalized'} else
              'failed' if 'mismatch' in statuses else 'incomplete')
    return execution, {'status': status, 'cases': cases}


def build_embedded(path, target):
    tool = 'gcc' if target == 'c' else 'g++'
    if not shutil.which(tool):
        return {'status': 'tool missing', 'tool': tool}, None
    executable = path.with_name(path.stem + ('.exe' if sys.platform == 'win32' else ''))
    args = [tool, '-I', sysconfig.get_path('include'), path.name, '-o', executable.name]
    if sys.platform == 'win32':
        lib = Path(sys.base_prefix) / 'libs' / ('python' + sysconfig.get_config_var('py_version_nodot') + '.lib')
        args += ['-municode', str(lib)]
    else:
        directory = sysconfig.get_config_var('LIBDIR')
        if not directory:
            return {'status': 'tool missing', 'tool': 'CPython development library'}, None
        args += ['-L', directory, '-Wl,-rpath,' + directory, '-lpython' + sysconfig.get_python_version()]
        for key in ('LIBS', 'SYSLIBS'):
            args += shlex.split(sysconfig.get_config_var(key) or '')
    try:
        result = invoke(args, path.parent)
    except subprocess.TimeoutExpired:
        return {'status': 'timeout'}, None
    if result.returncode:
        return {'status': 'failed', 'diagnostic': (result.stderr + result.stdout).strip()[:600]}, None
    return {'status': 'passed'}, [str(executable)]


def measure_embedded(source, work, workload=None):
    """Compile a uniquely guarded Python entry to C/C++ using the CPython ABI."""
    source = source.resolve()
    stages = {'parse': {'status': 'skipped'}, 'targets': [], 'workload_argv0': 'original script label'}
    layers = ('translation', 'compile', 'execution', 'equivalence')
    for target in ('c', 'cpp'):
        stages['targets'].append({'target': target, **{layer: {'status': 'skipped'} for layer in layers}})
    try:
        entries = guarded_python_entries(source, _source_files(source))
    except (OSError, ValueError, RecursionError) as error:
        stages['parse'] = failure(error)
        return stages
    if len(entries) != 1:
        stages['parse'] = {'status': 'skipped', 'diagnostic': 'requires exactly one guarded Python entry'}
        return stages
    entry, = entries
    stages['parse'] = {'status': 'passed', 'entry': entry.as_posix()}
    original = [sys.executable, '-I', '-B', str(source / entry)]
    for row in stages['targets']:
        target = row['target']
        output = work / ('embedded-' + target)
        output.mkdir()
        path = output / (entry.stem + ('.c' if target == 'c' else '.cpp'))
        try:
            path.write_bytes(translate_script(source / entry, target))
        except (OSError, ValueError, RecursionError) as error:
            row['translation'] = failure(error)
            continue
        row['translation'] = {'status': 'passed', 'output_sha256': sha256(path)}
        row['compile'], command = build_embedded(path, target)
        if command and workload and workload['entry'] == entry.as_posix() and workload['cases']:
            row['execution'], row['equivalence'] = behavior_stages(
                run_cases(source, output, target, original, command, workload, embedded=True))
    return stages


def measure_cxx_port(source, work, workload, original):
    row = {'target': 'cpp', **{stage: {'status': 'skipped'} for stage in ('translation', 'compile', 'execution', 'equivalence')}}
    stages = {'parse': {'status': 'skipped'}, 'targets': [row]}
    output = work / 'cxx-port'
    if 'cmake' in workload:
        return measure_cmake_port(source, work, workload, original, output, stages, row)
    try:
        report = migrate_cxx_workspace(source, output, [workload['entry'], *workload.get('additional_sources', [])],
                                       include_dirs=workload.get('include_dirs', ()), defines=workload.get('defines', ()))
    except (OSError, ValueError, RecursionError) as error:
        row['translation'] = failure(error)
        return stages
    stages['parse'] = {'status': 'passed', 'units': len(report['outputs'])}
    row['translation'] = {'status': 'passed', 'output_sha256': report['outputs']}
    executable = output / 'ported.exe'
    clangxx = shutil.which('clang++') or 'clang++'
    options = ['-std=c++17']
    sources = list(report['outputs'])
    driver = api_driver(workload)
    if driver:
        stages['api_driver'] = {'path': workload['api_driver'], 'sha256': sha256(driver)}
    else:
        stages['entry'] = workload['entry']
    objects = []
    row['link'] = {'status': 'skipped'}
    for i, path in enumerate(sources):
        obj = output / f'unit-{i}.o'
        row['compile'] = compiler_result([clangxx, *options, '-c', str(output / path), '-o', str(obj)], output)
        if row['compile']['status'] != 'passed':
            return stages
        objects.append(str(obj))
    if driver:
        obj = output / 'api-driver.o'
        compiler = shutil.which('clang') or 'clang'
        include_args = [arg for path in native_include_dirs(source, workload.get('include_dirs', ()))
                        for arg in ('-I', str(path))]
        defines = [f'-D{name}={value}' for name, value in project_definitions(workload.get('defines', ())).items()]
        row['compile'] = compiler_result(
            [compiler, '-std=c11', *defines, *include_args, '-c', str(driver), '-o', str(obj)], output)
        if row['compile']['status'] != 'passed':
            return stages
        objects.append(str(obj))
    row['link'] = compiler_result([clangxx, *objects, '-o', str(executable), '-lm'], output)
    if original and row['link']['status'] == 'passed':
        cases = run_cases(source, output, 'cpp', original, [str(executable)], workload,
                          native_argv0=workload.get('same_argv0', False))
        row['execution'], row['equivalence'] = behavior_stages(cases)
    return stages


def measure_cmake_port(source, work, workload, original, output, stages, row):
    from repository_engine.cxx_target import port_cmake_target

    index = sorted((work / 'original/.cmake/api/v1/reply').glob('index-*.json'))
    if len(index) != 1:
        row['translation'] = {'status': 'failed', 'diagnostic': 'CMake File API model unavailable'}
        return stages
    name = workload['cmake']['target']
    try:
        report = port_cmake_target(source, index[0], name, output)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        row['translation'] = failure(error)
        return stages
    stages.update(parse={'status': 'passed', 'units': len(report['outputs'])}, cmake_target=name,
                  archives=report['archives'])
    row['translation'] = {'status': 'passed', 'output_sha256': report['outputs']}
    build = output / 'build'
    row['compile'] = compiler_result(['cmake', '-G', 'Ninja', '-S', str(output), '-B', str(build),
                                      '-DCMAKE_CXX_COMPILER=clang++'], output)
    if row['compile']['status'] == 'passed':
        row['compile'] = compiler_result(['cmake', '--build', str(build)], output)
    if original and row['compile']['status'] == 'passed':
        executable = build / (name + ('.exe' if sys.platform == 'win32' else ''))
        cases = run_cases(source, output, 'cpp', original, [str(executable)], workload,
                          native_argv0=workload.get('same_argv0', False))
        row['execution'], row['equivalence'] = behavior_stages(cases)
    return stages


def measure(source, language, work, workload=None, *, original=None, entry=None, generation_only=False):
    """Reuse the target-independent parse across each of the five emitters."""
    source = source.resolve()
    stages = {'parse': {'status': 'skipped'}, 'link': {'status': 'skipped'}, 'targets': [],
              'scope': {'kind': 'repository-discovery' if entry is None else 'selected-entry',
                        'entry_path': entry}}
    for target in LANGUAGES:
        if target != language:
            stages['targets'].append({'target': target, **{name: {'status': 'skipped'} for name in
                                     ('translation', 'compile', 'execution', 'equivalence')}})
    native = entry is not None and language in ('c', 'cpp')
    include_dirs = workload.get('include_dirs', ()) if native else ()
    explicit_sources = entry is not None and language in ('c', 'cpp', 'csharp')
    source_paths = (entry, *workload.get('additional_sources', ())) if explicit_sources else ()
    try:
        files, chosen, units = _discover_units(source, language, entry, source_paths=source_paths,
                                               include_dirs=include_dirs)
    except (OSError, ValueError, RecursionError) as error:
        stages['parse'] = failure(error)
        return stages
    stages['parse'] = {'status': 'passed', 'units': len(units)}
    try:
        manifest = _discovery_manifest(language, files, chosen, units, include_dirs=include_dirs)
    except (OSError, ValueError, RecursionError) as error:
        stages['link'] = failure(error)
        return stages
    stages['link'] = {'status': 'passed', 'entry': manifest['entry'], 'scope': 'discovery manifest'}
    stages['scope']['entry_path'] = files[manifest['entry']]
    if workload and (files[manifest['entry']] != workload['entry'] or workload.get('rust_tests')):
        original = None
    elif workload and 'python_api_driver' in workload:
        # Bind the test client only after automatic discovery has selected a package.
        # No source, entry override or implementation comes from the workload.
        from universal_migrator.legacy.workspace import read_unit
        package = units[manifest['entry']][1]
        path = python_api_driver(workload)
        _, client = read_unit(path, 'python')
        exports = getattr(package, 'package_metadata', {}).get('__all__', [])
        owner = Path(workload['entry']).parent.name
        if (language != 'python' or not exports or client.funcs or not client.main or client.guarded_main
                or client.imports != {name: (owner, name) for name in exports}):
            stages['link'] = failure('API driver must import the complete discovered package interface')
            return stages
        package.main = client.main
        stages['scope']['api_driver_sha256'] = sha256(path)
    for row in stages['targets']:
        target = row['target']
        output = work / target
        try:
            _migrate_workspace(source, manifest, output, target, language, True, discovered_units=deepcopy(units))
        except (OSError, ValueError, RecursionError) as error:
            row['translation'] = failure(error)
            continue
        path = output / EXT[target]
        row['translation'] = {'status': 'passed', 'output_sha256': sha256(path)}
        if generation_only:
            continue
        row['compile'], migrated = build(path, target)
        if migrated is None or original is None:
            continue
        cases = run_cases(source, output, target, original, migrated, workload)
        row['execution'], row['equivalence'] = behavior_stages(cases)
    return stages
