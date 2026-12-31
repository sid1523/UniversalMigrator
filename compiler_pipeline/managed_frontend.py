"""Compiler tree extraction using javac and Roslyn."""
import atexit
import base64
import hashlib
import json
import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from universal_migrator.bridges.dotnet import TARGET_FRAMEWORK

_JAVA_CACHE = {}
_JAVA_SERVERS = {}
_JAVA_LOCK = threading.Lock()
_CSHARP_CACHE = {}
_CSHARP_LOCK = threading.Lock()


def _stop_java_servers():
    with _JAVA_LOCK:
        for proc in list(_JAVA_SERVERS.values()):
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        _JAVA_SERVERS.clear()


def _cleanup_caches():
    _stop_java_servers()
    for cache in (_JAVA_CACHE, _CSHARP_CACHE):
        for entry in list(cache.values()):
            directory = entry[0] if isinstance(entry, tuple) else entry
            shutil.rmtree(directory, ignore_errors=True)
        cache.clear()


atexit.register(_cleanup_caches)


_MAX_JAVA_AST_LINES = 2_000_000


def _java_ast_via_server(tool, compiled_dir, path_str, tmp_str, source_text, timeout=30):
    key = (tool, str(compiled_dir))
    with _JAVA_LOCK:
        proc = _JAVA_SERVERS.get(key)
        if proc is None or proc.poll() is not None:
            proc = subprocess.Popen(
                [tool, '-Xmx128m', '-Xss4m', '-cp', str(compiled_dir), 'JavaAst', '--server'],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # errors come back on stdout; an unread pipe would fill up and block
                text=True,
                encoding='utf-8',
            )
            _JAVA_SERVERS[key] = proc

        def _communicate(out_q):
            try:
                b_path = base64.b64encode(path_str.encode('utf-8')).decode('ascii')
                b_tmp = base64.b64encode(tmp_str.encode('utf-8')).decode('ascii')
                proc.stdin.write(f'{b_path}\t{b_tmp}\t{"1" if source_text else "0"}\n')
                proc.stdin.flush()
                header = proc.stdout.readline()
                if not header:
                    out_q.put(('ERR', OSError('JavaAst server closed')))
                    return
                status, _, payload = header.rstrip('\r\n').partition('\t')
                if status == 'ERR':
                    diag = base64.b64decode(payload).decode('utf-8', errors='replace')
                    out_q.put(('RES', (2, None, diag)))
                    return
                if status != 'OK':
                    out_q.put(('ERR', OSError(f'unexpected JavaAst header: {header!r}')))
                    return
                count = int(payload)
                if count < 0 or count > _MAX_JAVA_AST_LINES:
                    out_q.put(('ERR', OSError(f'invalid JavaAst line count: {count}')))
                    return
                lines = []
                for _ in range(count):
                    line = proc.stdout.readline()
                    if not line:
                        out_q.put(('ERR', OSError('JavaAst server truncated response')))
                        return
                    lines.append(line.rstrip('\r\n'))
                out_q.put(('RES', (0, lines, '')))
            except Exception as exc:
                out_q.put(('ERR', exc))

        try:
            done_q: queue.Queue = queue.Queue(maxsize=1)
            reader = threading.Thread(target=_communicate, args=(done_q,), daemon=True)
            reader.start()
            kind, value = done_q.get(timeout=max(0.05, float(timeout)))
            if kind == 'RES':
                return value
            raise value
        except Exception:
            _JAVA_SERVERS.pop(key, None)
            try:
                proc.kill()
                proc.wait(timeout=1)
            except Exception:
                pass
            return None, None, ''


def _compiled_java_helper(javac_path, timeout):
    helper = Path(__file__).with_name('JavaAst.java')
    digest = hashlib.sha256(helper.read_bytes()).hexdigest()
    key = (javac_path, digest)
    with _JAVA_LOCK:
        cached = _JAVA_CACHE.get(key)
        if cached and (cached / 'JavaAst.class').is_file():
            return cached
        directory = Path(tempfile.mkdtemp(prefix='umig-javaast-'))
        build = subprocess.run([javac_path, '-J-Xmx128m', '-encoding', 'UTF-8', '-d', str(directory), str(helper)],
                               capture_output=True, timeout=timeout)
        if build.returncode:
            shutil.rmtree(directory, ignore_errors=True)
            return None
        _JAVA_CACHE[key] = directory
        return directory


def jdk_launcher():
    """Run source helpers with the JDK selected by javac."""
    compiler = shutil.which('javac')
    if compiler:
        compiler = Path(compiler).resolve()
        launcher = compiler.with_name('java' + compiler.suffix)
        if launcher.is_file():
            return str(launcher)
    return None


def java_ast(path, *, trusted=False, timeout=30, source_text=False):
    if not trusted:
        raise ValueError('trusted source required')
    tool = jdk_launcher()
    if not tool:
        return {'status': 'UNAVAILABLE', 'reason': 'JDK required'}
    from universal_migrator.io import read_bounded_bytes
    raw_path = Path(path)
    data = read_bounded_bytes(raw_path, 4 * 1024 * 1024, reject_links=True, error_cls=ValueError)
    path = raw_path.resolve()
    javac = shutil.which('javac')
    compiled_dir = _compiled_java_helper(javac, timeout) if javac else None
    with tempfile.TemporaryDirectory() as tmp:
        rc = None
        out_lines = None
        diag_text = ''
        if compiled_dir is not None:
            rc, out_lines, diag_text = _java_ast_via_server(tool, compiled_dir, str(path), tmp, source_text, timeout=timeout)
        if rc is None:
            if compiled_dir is not None:
                command = [tool, '-Xmx256m', '-Xss8m', '-cp', str(compiled_dir), 'JavaAst', str(path), tmp]
            else:
                command = [tool, '-Xmx256m', '-Xss8m', str(Path(__file__).with_name('JavaAst.java')), str(path), tmp]
            if source_text:
                command.append('--source-text')
            run = subprocess.run(command, capture_output=True, timeout=timeout)
            rc = run.returncode
            if rc:
                diag_text = (run.stderr or run.stdout).decode(errors='replace')
            else:
                out_lines = run.stdout.decode().splitlines()
    if read_bounded_bytes(path, 4 * 1024 * 1024, error_cls=ValueError) != data:
        raise ValueError('source changed')
    if rc:
        return {'status': 'REJECTED', 'diagnostics': diag_text[:8000]}
    nodes = []
    nested = []
    roots = []
    def decode(field):
        return base64.b64decode(field, validate=True).decode()
    for line in out_lines:
        kind, start, end, typ, ident, parent, name, literal, binding, signature, selected_type, flags = line.split('\t')
        parent = int(parent)
        if int(ident) != len(nodes) or parent < -1 or parent >= len(nodes):
            raise ValueError('invalid javac tree order')
        modifiers = decode(flags).strip('[]')
        node = {'kind': kind, 'start_utf16': int(start), 'end_utf16': int(end), 'type': decode(typ),
                'name': decode(name), 'literal': decode(literal) if kind.endswith('_LITERAL') else None,
                'binding_kind': decode(binding), 'signature': decode(signature),
                'selected_type': decode(selected_type),
                'modifiers': modifiers.split(', ') if modifiers else []}
        nodes.append(node)
        tree = {**node, 'children': []}
        (roots if parent == -1 else nested[parent]['children']).append(tree)
        nested.append(tree)
    return {'status': 'JAVA_TYPED_AST', 'source_sha256': hashlib.sha256(data).hexdigest(),
            'nodes': nodes, 'tree': roots, 'migration_authorized': False}


def _csharp_helper(cache_key, compiler, refs, reference_dir, helper, sdk_version, timeout):
    """The folder of the built Roslyn helper, or the UNAVAILABLE result."""
    tool = cache_key[0]
    cached = _CSHARP_CACHE.get(cache_key)
    if cached and (cached / 'Analyzer.dll').is_file():
        return cached
    work = Path(tempfile.mkdtemp(prefix='umig-roslynast-'))
    references = sorted(reference_dir.glob('*.dll')) + [compiler/(name+'.dll') for name in refs]
    # A response file avoids Windows command-line length limits for SDK paths.
    options = ['/nostdlib+', '/target:exe', '/nullable:enable', '/deterministic+', '/out:Analyzer.dll']
    options.extend(f'/reference:"{reference}"' for reference in references)
    options.append(f'"{helper}"')
    (work/'compile.rsp').write_text('\n'.join(options), encoding='utf-8')
    run = subprocess.run([tool, str(compiler/'csc.dll'), '/noconfig', '/nologo', '@compile.rsp'],
                         cwd=work,capture_output=True,timeout=timeout)
    if run.returncode:
        shutil.rmtree(work, ignore_errors=True)
        return {'status':'UNAVAILABLE','reason':(run.stderr or run.stdout).decode(errors='replace')[:8000]}
    (work/'Analyzer.runtimeconfig.json').write_text(json.dumps({'runtimeOptions': {
        'tfm': TARGET_FRAMEWORK,
        'framework': {'name': 'Microsoft.NETCore.App', 'version': f'{sdk_version}.0.0'},
    }}), encoding='utf-8')
    for name in refs:
        shutil.copyfile(compiler/(name+'.dll'), work/(name+'.dll'))
    _CSHARP_CACHE[cache_key] = work
    return work


def csharp_ast(path, *, trusted=False, timeout=60, executable=False):
    if not trusted:
        raise ValueError('trusted source required')
    tool = shutil.which('dotnet')
    if not tool:
        return {'status':'UNAVAILABLE','reason':'.NET 10 SDK required'}
    listing = subprocess.run([tool,'--list-sdks'],capture_output=True,text=True,timeout=timeout)
    sdk_version = TARGET_FRAMEWORK.removeprefix('net').split('.')[0]
    candidates = []
    for line in listing.stdout.splitlines():
        version, separator, folder = line.partition(' [')
        if separator and folder.endswith(']') and version.startswith(sdk_version+'.') and version.replace('.','').isdigit():
            candidates.append((tuple(map(int,version.split('.'))),version,Path(folder[:-1])))
    if not candidates:
        return {'status':'UNAVAILABLE','reason':'.NET 10 SDK required'}
    _, version, sdk = max(candidates)
    compiler = sdk/version/'Roslyn'/'bincore'
    refs = ('Microsoft.CodeAnalysis','Microsoft.CodeAnalysis.CSharp')
    if not (compiler/'csc.dll').is_file() or any(not (compiler/(name+'.dll')).is_file() for name in refs):
        return {'status':'UNAVAILABLE','reason':'Roslyn assemblies unavailable in selected SDK'}
    packs = sdk.parent/'packs'/'Microsoft.NETCore.App.Ref'
    reference_dirs = [p/'ref'/TARGET_FRAMEWORK for p in packs.glob(sdk_version+'.*')
                      if p.name.replace('.', '').isdigit() and (p/'ref'/TARGET_FRAMEWORK).is_dir()]
    if not reference_dirs:
        return {'status': 'UNAVAILABLE', 'reason': 'selected SDK has no .NET reference assemblies'}
    reference_dir = max(reference_dirs, key=lambda p: tuple(map(int, p.parent.parent.name.split('.'))))
    from universal_migrator.io import read_bounded_bytes
    raw_path = Path(path)
    data = read_bounded_bytes(raw_path, 2 * 1024 * 1024, reject_links=True, error_cls=ValueError)
    path = raw_path.resolve()
    helper = Path(__file__).with_name('RoslynAst.cs')
    helper_digest = hashlib.sha256(helper.read_bytes()).hexdigest()
    cache_key = (tool, version, str(reference_dir), helper_digest)
    with _CSHARP_LOCK:   # one build per key, also when several threads ask at once
        work = _csharp_helper(cache_key, compiler, refs, reference_dir, helper, sdk_version, timeout)
    if isinstance(work, dict):
        return work
    args = [tool, str(work/'Analyzer.dll'), str(path)]
    if executable:
        args.append('--executable')
    run = subprocess.run(args, cwd=work, capture_output=True, timeout=timeout)
    if read_bounded_bytes(path, 2 * 1024 * 1024, error_cls=ValueError) != data:
        raise ValueError('source changed')
    if run.returncode:
        return {'status':'REJECTED','diagnostics':run.stderr.decode(errors='replace')[:8000]}
    return {'status':'CSHARP_TYPED_AST', 'source_sha256':hashlib.sha256(data).hexdigest(),
            'tree':json.loads(run.stdout), 'migration_authorized':False}
