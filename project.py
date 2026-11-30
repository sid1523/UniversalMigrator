"""Explicit Python project manifests and deterministic project output."""

import hashlib
import re
from pathlib import Path

from dotnet import PROJECT_FILE, PROJECT_TEXT
from frontend import Unsupported
from migration_io import json_bytes, load_manifest, source_path, write_new_directory
from rich import translate_modules

EXT = {'python': 'main.py', 'c': 'main.c', 'cpp': 'main.cpp', 'java': 'Main.java',
       'rust': 'main.rs', 'csharp': 'Program.cs'}
BUILD = {
    'python': 'python main.py',
    'c': 'gcc -std=c11 -O2 main.c -o program',
    'cpp': 'g++ -std=c++17 -O2 main.cpp -o program',
    'java': 'javac -encoding UTF-8 Main.java && java Main',
    'rust': 'rustc -C overflow-checks=yes main.rs -o program',
    'csharp': 'dotnet run --project UniversalMigrator.csproj --configuration Release',
}
MODULE_NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
MODULE_PATH = re.compile(r'[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_modules(data, *, qualified=False):
    if not isinstance(data, dict) or set(data) != {'entry', 'modules'} or not isinstance(data['modules'], dict):
        raise Unsupported('manifest requires entry and an object of modules')
    entry, modules = data['entry'], data['modules']
    pattern = MODULE_PATH if qualified else MODULE_NAME
    if not all(isinstance(name, str) and pattern.fullmatch(name) for name in modules):
        raise Unsupported('invalid module name')
    if not isinstance(entry, str) or entry not in modules:
        raise Unsupported('entry must name a module in the manifest')
    return entry, modules


def write_project_output(output, target, code, metadata, sources, *, discovered=None):
    report = {
        **metadata,
        'target': target,
        'inputs': {name: sha(raw) for name, raw in sorted(sources.items())},
        'output': EXT[target],
        'sha256': sha(code),
        'verification': 'not executed',
        'build': BUILD[target],
    }
    files = {EXT[target]: code, 'BUILD.txt': (BUILD[target] + '\n').encode('utf-8')}
    if target == 'csharp':
        files[PROJECT_FILE] = PROJECT_TEXT.encode('utf-8')
    if discovered is not None:
        files['discovered-workspace.json'] = json_bytes(discovered)
    files['migration.json'] = json_bytes(report)
    write_new_directory(output, files)
    return report


def migrate_project(manifest, output, target, *, optimize_ir=True):
    if target not in EXT:
        raise Unsupported('unknown target')
    manifest = Path(manifest)
    entry, modules = manifest_modules(load_manifest(manifest))
    root = manifest.parent.resolve()
    sources = {}
    paths = set()
    for name, relative in sorted(modules.items()):
        path = source_path(root, relative, {'.py'}, paths)
        sources[name] = path.read_bytes()
    code = translate_modules({n: raw.decode('utf-8-sig') for n, raw in sources.items()}, entry, target,
                             optimize_ir=optimize_ir).encode('utf-8')
    return write_project_output(Path(output), target, code, {'source': 'python', 'entry': entry}, sources)
