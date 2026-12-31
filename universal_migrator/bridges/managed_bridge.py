"""Compiler-gated Java and C# migration for the supported portable program subset."""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.managed_frontend import csharp_ast, java_ast
from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
from universal_migrator.io import is_linked, json_bytes, write_new_directory


def migrate(source, destination, source_language, target_language, *, trusted=False):
    valid_pairs = {('java', 'csharp'), ('csharp', 'java'), ('java', 'python'), ('csharp', 'python')}
    if not trusted or (source_language, target_language) not in valid_pairs:
        raise ValueError('trusted source and supported Java/C# language pair required')
    from universal_migrator.cli import translate, translate_legacy

    analyzers = {'java':(java_ast,'JAVA_TYPED_AST'),'csharp':(csharp_ast,'CSHARP_TYPED_AST')}
    source = Path(source)
    if not source.is_file() or is_linked(source.lstat()):
        raise ValueError('managed migration requires a regular non-linked source file')
    source = source.resolve()
    with source.open('rb') as stream:
        snapshot = stream.read(4 * 1024 * 1024 + 1)
    if len(snapshot) > 4 * 1024 * 1024:
        raise ValueError('managed source exceeds 4 MiB bound')
    check,expected = analyzers[source_language]
    evidence = check(source,trusted=True)
    if evidence['status'] != expected:
        raise ValueError('source compiler: '+str(evidence.get('diagnostics',evidence.get('reason'))))
    if hashlib.sha256(snapshot).hexdigest() != evidence['source_sha256']:
        raise ValueError('source changed before compiler validation')
    text = snapshot.decode('utf-8-sig')
    if target_language == 'python':
        code = translate(text, source_language, 'python').encode('utf-8')
        report = {'status':'MANAGED_COMPILER_CHECKED','source_language':source_language,
                  'target_language':'python','source_sha256':evidence['source_sha256'],
                  'target_sha256':hashlib.sha256(code).hexdigest(),'source_compiler':expected,
                  'target_compiler':'STRICT_MANAGED_SCALAR','lowering':'compiler-backed managed scalar IR',
                  'behaviorally_verified':False,'whole_repository':False}
        write_new_directory(Path(destination), {'migrated.py': code, 'migration.json': json_bytes(report)})
        return report
    if source_language=='java':
        from universal_migrator.emit.portable import RichEmit
        from universal_migrator.ir.portable import TypedIR
        from universal_migrator.legacy.optimizer import optimize_typed
        from universal_migrator.legacy.workspace import UnitParser
        unit = UnitParser(text,'java').program()
        if not unit.has_main:
            raise ValueError('managed program requires a Java main entry point')
        ir = TypedIR({'entry':unit},'entry')
        optimize_typed(ir)
        code = RichEmit(target_language).render(ir).encode('utf-8')
    else:
        code = translate_legacy(text,source_language,target_language,rich=True).encode('utf-8')
    name = 'Main.java' if target_language=='java' else 'Program.cs'
    check,target_status = analyzers[target_language]
    with TemporaryDirectory() as temporary:
        candidate = Path(temporary)/name
        candidate.write_bytes(code)
        validation = check(candidate,trusted=True)
    if validation['status'] != target_status:
        raise ValueError('target compiler: '+str(validation.get('diagnostics',validation.get('reason'))))
    files = {name:code}
    if target_language=='csharp':
        files[PROJECT_FILE]=PROJECT_TEXT.encode()
    report = {'status':'MANAGED_COMPILER_CHECKED','source_language':source_language,
              'target_language':target_language,'source_sha256':evidence['source_sha256'],
              'target_sha256':validation['source_sha256'],'source_compiler':expected,
              'target_compiler':target_status,'lowering':'legacy portable typed program',
              'behaviorally_verified':False,'whole_repository':False}
    files['migration.json']=json_bytes(report)
    write_new_directory(Path(destination),files)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog='umig managed')
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--from',dest='source_language',choices=('java','csharp'),required=True)
    parser.add_argument('--to',dest='target_language',choices=('java','csharp','python'),required=True)
    parser.add_argument('--trusted',action='store_true',required=True)
    options = parser.parse_args(argv)
    try:
        migrate(options.source,options.output,options.source_language,options.target_language,trusted=True)
        return 0
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
        print(f'managed migration rejected: {error}',file=sys.stderr)
        return 2
