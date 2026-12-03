"""JDK semantic tree inspection for trusted Java; no C# compiler impersonation."""
from pathlib import Path
import base64
import shutil
import subprocess
import tempfile
import hashlib


def jdk_launcher():
    """Run source helpers with the JDK selected by javac."""
    compiler = shutil.which('javac')
    if compiler:
        compiler = Path(compiler).resolve()
        launcher = compiler.with_name('java' + compiler.suffix)
        if launcher.is_file():
            return str(launcher)
    return None


def java_ast(path, *, trusted=False, timeout=30):
    if not trusted:
        raise ValueError('trusted source required')
    tool = jdk_launcher()
    if not tool:
        return {'status': 'UNAVAILABLE', 'reason': 'JDK required'}
    path = Path(path).resolve()
    data = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        run = subprocess.run([tool, str(Path(__file__).with_name('JavaAst.java')), str(path), tmp],
                             capture_output=True, timeout=timeout)
    if path.read_bytes() != data:
        raise ValueError('source changed')
    if run.returncode:
        return {'status': 'REJECTED', 'diagnostics': run.stderr.decode(errors='replace')[:8000]}
    nodes = []
    for line in run.stdout.decode().splitlines():
        kind, start, end, typ = line.split('\t')
        nodes.append({'kind': kind, 'start_utf16': int(start), 'end_utf16': int(end),
                      'type': base64.b64decode(typ).decode()})
    return {'status': 'JAVA_TYPED_AST', 'source_sha256': hashlib.sha256(data).hexdigest(),
            'nodes': nodes, 'migration_authorized': False}
