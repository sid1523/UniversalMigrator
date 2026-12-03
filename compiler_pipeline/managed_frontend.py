"""Compiler tree extraction using javac and Roslyn."""
from pathlib import Path
import base64
import shutil
import subprocess
import tempfile
import hashlib
import json
from xml.sax.saxutils import escape

from dotnet import TARGET_FRAMEWORK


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
    path = Path(path).resolve()
    data = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        command = [tool, '-Xss8m', str(Path(__file__).with_name('JavaAst.java')), str(path), tmp]
        if source_text:
            command.append('--source-text')
        run = subprocess.run(command, capture_output=True, timeout=timeout)
    if path.read_bytes() != data:
        raise ValueError('source changed')
    if run.returncode:
        return {'status': 'REJECTED', 'diagnostics': run.stderr.decode(errors='replace')[:8000]}
    nodes = []
    nested = []
    roots = []
    def decode(field):
        return base64.b64decode(field, validate=True).decode()
    for line in run.stdout.decode().splitlines():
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


def csharp_ast(path, *, trusted=False, timeout=30):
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
    if any(not (compiler/(name+'.dll')).is_file() for name in refs):
        return {'status':'UNAVAILABLE','reason':'Roslyn assemblies unavailable in selected SDK'}
    path = Path(path).resolve()
    data = path.read_bytes()
    if len(data) > 2*1024*1024:
        raise ValueError('C# source byte budget exceeded')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        project = work/'Analyzer.csproj'
        references = ''.join(f'<Reference Include="{name}"><HintPath>{escape(str(compiler/(name+".dll")))}</HintPath></Reference>' for name in refs)
        project.write_text(f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                           f'<TargetFramework>{TARGET_FRAMEWORK}</TargetFramework><Nullable>enable</Nullable>'
                           f'<NuGetAudit>false</NuGetAudit></PropertyGroup><ItemGroup>{references}</ItemGroup></Project>',encoding='utf-8')
        (work/'global.json').write_text(json.dumps({'sdk':{'version':version,'rollForward':'disable'}}),encoding='utf-8')
        (work/'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>',encoding='utf-8')
        shutil.copyfile(Path(__file__).with_name('RoslynAst.cs'),work/'RoslynAst.cs')
        run = subprocess.run([tool,'build',str(project),'--nologo','-v:q'],cwd=work,capture_output=True,timeout=timeout)
        if run.returncode:
            return {'status':'UNAVAILABLE','reason':(run.stderr or run.stdout).decode(errors='replace')[:8000]}
        run = subprocess.run([tool,str(work/'bin'/'Debug'/TARGET_FRAMEWORK/'Analyzer.dll'),str(path)],
                             cwd=work,capture_output=True,timeout=timeout)
    if path.read_bytes() != data:
        raise ValueError('source changed')
    if run.returncode:
        return {'status':'REJECTED','diagnostics':run.stderr.decode(errors='replace')[:8000]}
    return {'status':'CSHARP_TYPED_AST', 'source_sha256':hashlib.sha256(data).hexdigest(),
            'tree':json.loads(run.stdout), 'migration_authorized':False}
