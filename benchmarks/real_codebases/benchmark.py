"""Measure migration coverage on untouched, pinned upstream source snapshots."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path, PurePosixPath
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from fetch import COMMIT, CORPUS, REPOSITORY, archive_path, sha256


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
from universal_migrator.legacy.project import EXT
from universal_migrator.legacy.workspace import SUFFIX


CLI = ROOT / 'migrator.py'
SOURCE_SUFFIXES = set().union(*SUFFIX.values())
LANGUAGES = tuple(EXT)
TIMEOUT = 45
MANAGED_BUILD_TIMEOUT = 120


def materialize(archive_pathname, destination, *, max_files=100000, max_bytes=512*1024*1024):
    """Copy regular archive members byte-for-byte, then restore internal links."""
    destination = Path(destination).resolve()
    files, links = [], []
    with ZipFile(archive_pathname) as archive:
        infos = archive.infolist()
        if len(infos) > max_files or sum(i.file_size for i in infos) > max_bytes:
            raise ValueError('archive budget exceeded')
        roots = set()
        seen = set()
        dir_cases = {}
        total_written = 0
        for member in infos:
            if '\x00' in member.filename:
                raise ValueError(f'unsafe or non-portable archive member {member.filename!r}')
            name = member.filename.rstrip('/')
            pieces = name.split('/')
            if (any(part in ('', '.', '..') or part.endswith(('.', ' ')) for part in pieces)
                    or any(char in name for char in '\\:<>|?*')):
                raise ValueError(f'unsafe or non-portable archive member {name!r}')
            roots.add(pieces[0])
            if len(pieces) == 1:
                if not member.is_dir():
                    raise ValueError(f'file at archive root {name!r}')
                continue
            relative = PurePosixPath(*pieces[1:])
            prefix = ''
            for part in relative.parts[:-1]:
                prefix = f'{prefix}/{part}' if prefix else part
                folded = prefix.casefold()
                if folded in dir_cases and dir_cases[folded] != prefix:
                    raise ValueError(f'case-colliding archive directory {prefix!r}')
                dir_cases[folded] = prefix
            key = str(relative).casefold()
            if key in seen:
                raise ValueError(f'duplicate archive member {str(relative)!r}')
            seen.add(key)
            path = destination.joinpath(*relative.parts)
            mode = stat.S_IFMT(member.external_attr >> 16)
            if member.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            elif stat.S_ISLNK(mode):
                if member.file_size > 65536 or total_written + member.file_size > max_bytes:
                    raise ValueError('archive budget exceeded')
                with archive.open(member) as source:
                    data = source.read(min(65536, max_bytes - total_written) + 1)
                if len(data) > member.file_size or total_written + len(data) > max_bytes:
                    raise ValueError('archive budget exceeded')
                total_written += len(data)
                links.append((relative, data))
            else:
                if mode not in (0, stat.S_IFREG):
                    raise ValueError(f'nonregular archive member {name!r}')
                path.parent.mkdir(parents=True, exist_ok=True)
                entry_written = 0
                with archive.open(member) as source, path.open('xb') as output:
                    while chunk := source.read(65536):
                        entry_written += len(chunk)
                        total_written += len(chunk)
                        if entry_written > member.file_size or total_written > max_bytes:
                            raise ValueError('archive budget exceeded')
                        output.write(chunk)
                files.append(relative)
        if len(roots) != 1:
            raise ValueError('archive must have a single enclosing directory')

    link_text_files = []
    for relative, data in links:
        path = destination.joinpath(*relative.parts)
        link = data.decode('utf-8')
        targets = (path.parent / link).resolve()
        if Path(link).is_absolute() or not targets.is_relative_to(destination):
            raise ValueError(f'archive link points outside source tree: {str(relative)!r}')
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(link, target_is_directory=targets.is_dir())
        except OSError as error:
            if getattr(error, 'winerror', None) != 1314:
                raise
            # This is also the convention of Git checkouts with core.symlinks=false.
            path.write_bytes(data)
            link_text_files.append(str(relative))
    return files, link_text_files


def invoke(args, cwd, *, timeout=TIMEOUT, env=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, encoding='utf-8', errors='replace',
                          timeout=timeout, env=env)


def compile_generated(path, target):
    work = path.parent
    if target == 'python':
        try:
            compile(path.read_bytes(), str(path), 'exec')
        except (SyntaxError, ValueError) as error:
            return {'status': 'failed', 'diagnostic': str(error)}
        return {'status': 'passed'}

    commands = {
        'c': ['gcc', '-std=c11', '-fsyntax-only', path.name],
        'cpp': ['g++', '-std=c++17', '-fsyntax-only', path.name],
        'java': ['javac', '-proc:none', '-encoding', 'UTF-8', path.name],
        'rust': ['rustc', '--emit=metadata', '--crate-name', 'migrated', path.name],
        'csharp': ['dotnet', 'build', PROJECT_FILE, '--nologo', '--verbosity', 'quiet', '--disable-build-servers',
                   '-m:1', '-p:UseSharedCompilation=false', '-p:NuGetAudit=false',
                   '-p:RestoreConfigFile=offline.nuget.config'],
    }
    command = commands[target]
    if not shutil.which(command[0]):
        return {'status': 'tool missing', 'tool': command[0]}
    timeout, environment = TIMEOUT, None
    if target == 'csharp':
        project = work / PROJECT_FILE
        if not project.exists():
            project.write_text(PROJECT_TEXT, encoding='utf-8')
        (work / 'offline.nuget.config').write_text(
            '<configuration><packageSources><clear /></packageSources></configuration>\n', encoding='utf-8',
        )
        timeout = MANAGED_BUILD_TIMEOUT
        # The generated benchmark projects use the base SDK and offline reference packs.
        environment = {**os.environ, 'MSBuildEnableWorkloadResolver': 'false',
                       'DOTNET_PROCESSOR_COUNT': '2', 'MSBUILDDISABLENODEREUSE': '1'}
    try:
        result = invoke(command, work, timeout=timeout, env=environment)
    except subprocess.TimeoutExpired:
        return {'status': 'timeout'}
    if result.returncode:
        return {'status': 'failed', 'diagnostic': (result.stderr + result.stdout).strip()[:600]}
    return {'status': 'passed'}


def trial(source, lang, target, mode, output_dir):
    output_dir.mkdir(parents=True)
    is_project = mode in ('discover', 'project', 'workspace')
    source_file = output_dir / EXT[target]
    destination = output_dir / 'project' if is_project else source_file
    if is_project:
        source_file = destination / EXT[target]
    command = [sys.executable, str(CLI), str(source), str(destination), '--from', lang, '--to', target]
    # The historical corpus exercises the legacy portable subset. Strict mode
    # is reported separately and does not silently fall back.
    if mode != 'strict':
        command.append('--legacy-portable')
    if mode not in ('default', 'strict'):
        command.append('--' + mode)
    started = time.perf_counter()
    outcome = {'mode': mode, 'target': target, 'semantic_policy': 'strict' if mode == 'strict' else 'legacy-portable'}
    try:
        result = invoke(command, ROOT)
    except subprocess.TimeoutExpired:
        return {**outcome, 'status': 'timeout', 'translation_ms': round((time.perf_counter() - started) * 1_000, 2)}

    outcome.update(translation_ms=round((time.perf_counter() - started) * 1_000, 2), exit_code=result.returncode)
    if result.returncode == 0 and source_file.is_file() and source_file.stat().st_size:
        return {**outcome, 'status': 'generated', 'output_sha256': sha256(source_file),
                'compile': compile_generated(source_file, target)}
    diagnostic = result.stderr.strip() or result.stdout.strip()
    if diagnostic.startswith('warning: legacy portable'):
        diagnostic = diagnostic.partition('\n')[2].strip()
    if result.returncode == 2 and diagnostic.startswith('migration rejected: ') and not destination.exists():
        return {**outcome, 'status': 'rejected', 'diagnostic': diagnostic.removeprefix('migration rejected: ')}
    return {**outcome, 'status': 'unexpected', 'partial_output': destination.exists(), 'diagnostic': diagnostic[:600]}


def benchmark(record, cache, work):
    repo, lang = record['repo'], record['language']
    if not REPOSITORY.fullmatch(repo) or any(part in ('.', '..') for part in repo.split('/')):
        raise ValueError(f'invalid repository name {repo!r}')
    if not COMMIT.fullmatch(record['commit']):
        raise ValueError(f'invalid pinned commit for {repo}')
    archive = archive_path(cache, repo, record['commit'])
    if sha256(archive) != record['archive_sha256']:
        raise ValueError(f'archive checksum mismatch for {repo}')
    source = work / 'source'
    files, link_text_files = materialize(archive, source)
    entry = (source / record['entry']).resolve()
    if not entry.is_relative_to(source.resolve()) or not entry.is_file():
        raise ValueError(f'entry missing for {repo}')
    targets = tuple(target for target in LANGUAGES if lang != target)
    discovery = [trial(source, lang, target, 'discover', work / f'discover-{target}') for target in targets]
    modes = ('strict', 'default') if lang == 'csharp' else ('strict', 'default', 'rich', 'advanced')
    entry_trials = [trial(entry, lang, target, mode, work / f'{mode}-{target}')
                    for mode in modes for target in targets if (mode, target) != ('advanced', 'csharp')]
    inventory = {
        'regular_files': len(files),
        'recognized_source_files': sum(path.suffix in SOURCE_SUFFIXES for path in files),
        'selected_source_lines': len(entry.read_bytes().splitlines()),
        'selected_source_sha256': sha256(entry),
        'link_text_files': link_text_files,
        'declares_submodules': PurePosixPath('.gitmodules') in files,
    }
    print(f'{repo}: {sum(t["status"] == "generated" for t in discovery)}/{len(discovery)} discovery, '
          f'{sum(t["status"] == "generated" for t in entry_trials)}/{len(entry_trials)} file translations', flush=True)
    return {**record, **inventory, 'discovery': discovery, 'entry_trials': entry_trials}


def controls(work):
    cases = [
        ('examples/project', 'python', 'cpp', 'discover'),
        ('examples/workspace/project.json', 'c', 'python', 'workspace'),
        ('examples/graph_and_exceptions.py', 'python', 'rust', 'advanced'),
        ('examples/csharp_project/project.json', 'python', 'csharp', 'project'),
    ]
    return [{'source': name, 'language': lang, **trial(ROOT / name, lang, target, mode, work / target)}
            for name, lang, target, mode in cases]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('json_output', type=Path)
    parser.add_argument('--work-directory', type=Path, help='parent of the disposable extraction directories')
    parser.add_argument('--corpus', type=Path, default=CORPUS, help='manifest of pinned upstream repositories')
    parser.add_argument('--keep-artifacts', type=Path, help='new directory for snapshots and generated artifacts')
    parser.add_argument('--jobs', type=int, default=1, help='number of repositories to benchmark concurrently')
    args = parser.parse_args()
    if args.json_output.exists():
        parser.error('choose a new JSON output path')
    records = json.loads(args.corpus.read_text(encoding='utf-8'))
    if not records or len({record['repo'] for record in records}) != len(records):
        parser.error('expected a nonempty manifest of distinct upstream repositories')
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    if args.keep_artifacts is not None:
        args.keep_artifacts.mkdir(parents=True)

    def run(record):
        if args.keep_artifacts is not None:
            work = args.keep_artifacts.resolve().joinpath(*record['repo'].split('/'))
            return benchmark(record, args.cache, work)
        with tempfile.TemporaryDirectory(prefix='um-', dir=args.work_directory) as work:
            return benchmark(record, args.cache, Path(work).resolve())

    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = list(workers.map(run, records))
    with tempfile.TemporaryDirectory(prefix='um-', dir=args.work_directory) as work:
        positive = controls(Path(work).resolve())
    report = {
        'python': sys.version.split()[0],
        'platform': sys.platform,
        'timeout_seconds': TIMEOUT,
        'compiler_sha256': {path.name: sha256(path) for path in sorted(ROOT.glob('*.py'))
                            if not path.name.startswith('test_')},
        'upstream_programs_executed': 0,
        'repositories': results,
        'controls': positive,
    }
    with args.json_output.open('x', encoding='utf-8', newline='\n') as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write('\n')
    print(f'Wrote {args.json_output}', flush=True)
    complete = all(trial['status'] in ('generated', 'rejected')
                   for record in results for stage in ('discovery', 'entry_trials') for trial in record[stage])
    controls_passed = all(test.get('compile', {}).get('status') == 'passed' for test in positive)
    return 0 if complete and controls_passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
