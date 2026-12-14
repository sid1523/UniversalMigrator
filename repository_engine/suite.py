"""Run declared upstream and migrated suites in separate offline containers."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import uuid

from migration_io import is_linked, json_bytes, write_new_file
from .inventory import read_manifest


_SCRIPT = r'''
mkdir /tmp/work || exit 125
cp -RP /checkout/. /tmp/work/ || exit 125
chmod -R u+w /tmp/work 2>/dev/null || true
cd /tmp/work || exit 125
limit=$1
shift
(
    ulimit -f 262144 || exit 125
    exec timeout --kill-after=3s "${limit}s" "$@"
) >/tmp/stdout 2>/tmp/stderr
status=$?
cat /tmp/stdout
cat /tmp/stderr >&2
exit "$status"
'''


def _command(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= 128 or any(
            not isinstance(arg, str) or '\0' in arg or len(arg) > 4096 for arg in value)
            or not value[0] or value[0].startswith('-')):
        raise ValueError('expected an explicit suite executable and argument list')
    return value


_CASE_ID_RE = re.compile(r'[A-Za-z0-9_.-]{1,80}')
_IMAGE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_./:@-]{0,255}')


def _manifest(config):
    if (not isinstance(config, dict) or set(config) != {'schema', 'cases'}
            or config['schema'] != 'repository-suite-v1' or not isinstance(config['cases'], list)
            or not 1 <= len(config['cases']) <= 32):
        raise ValueError('expected one to 32 repository-suite-v1 cases')
    seen = set()
    for case in config['cases']:
        if (not isinstance(case, dict) or not {'id', 'original', 'target'} <= case.keys()
                or case.keys() - {'id', 'original', 'target', 'output', 'timeout', 'expected_exit_code'}):
            raise ValueError('invalid suite case fields')
        name = case['id']
        if not isinstance(name, str) or not _CASE_ID_RE.fullmatch(name) or name in seen:
            raise ValueError('invalid or duplicate suite case id')
        seen.add(name)
        mode = case.get('output', 'exact')
        timeout = case.get('timeout', 60)
        expected_exit = case.get('expected_exit_code', 0)
        if (mode not in ('exact', 'exit-only') or type(timeout) is not int or not 1 <= timeout <= 300
                or type(expected_exit) is not int or not 0 <= expected_exit <= 123):
            raise ValueError('invalid suite comparison mode, timeout, or expected_exit_code')
        yield name, _command(case['original']), _command(case['target']), mode, timeout, expected_exit


def _run(root, image, argv, timeout, *, expected_exit=0):
    name = 'umig-suite-' + uuid.uuid4().hex
    command = [
        'docker', 'run', '--name', name, '--rm', '--pull', 'never', '--network', 'none',
        '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
        '--pids-limit', '128', '--memory', '2g', '--cpus', '2', '--user', '65534:65534',
        '--tmpfs', '/tmp:rw,exec,nosuid,nodev,mode=1777,size=1g',
        '--mount', f'type=bind,source={root},target=/checkout,readonly',
        '--env', 'HOME=/tmp', '--env', 'DOTNET_CLI_HOME=/tmp', '--env', 'LC_ALL=C.UTF-8',
        '--entrypoint', '/bin/sh', image, '-c', _SCRIPT, 'umig-suite', str(timeout), *argv,
    ]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            pass
        return {'status': 'timeout', 'exit_code': None}
    if result.returncode == 124:
        status = 'timeout'
    elif result.returncode == 125:
        status = 'error'
    elif result.returncode == expected_exit:
        status = 'passed'
    else:
        status = 'failed'
    report = {'status': status, 'exit_code': result.returncode}
    for key in ('stdout', 'stderr'):
        data = getattr(result, key)
        report[key] = {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
    if status != 'passed':
        report['diagnostic'] = (result.stderr or result.stdout)[:2000].decode(errors='replace')
    return report


def _validate_root(path):
    path = Path(path)
    if not path.is_dir() or is_linked(path.lstat()):
        raise ValueError('suite root must be a real directory')
    root = path.resolve()
    if ',' in str(root):
        raise ValueError('suite root cannot contain a comma')
    return root


def verify(original, target, image, config):
    if not isinstance(image, str) or not _IMAGE_RE.fullmatch(image):
        raise ValueError('expected a locally available Linux image reference')
    original_root, target_root = _validate_root(original), _validate_root(target)
    cases = list(_manifest(config))
    rows = []
    for name, original_argv, target_argv, mode, timeout, expected_exit in cases:
        left = _run(original_root, image, original_argv, timeout, expected_exit=expected_exit)
        right = _run(target_root, image, target_argv, timeout, expected_exit=expected_exit)
        matched = left['status'] == right['status'] == 'passed' and (
            mode == 'exit-only' or (left['stdout'], left['stderr']) == (right['stdout'], right['stderr']))
        rows.append({'id': name, 'comparison': mode, 'matched': matched, 'original': left, 'target': right})
    return {'schema': 'repository-suite-report-v1', 'image': image, 'matched': all(row['matched'] for row in rows),
            'cases': rows, 'proof': False}


def discover_suite_commands(root):
    """Inspect build manifests in root and suggest candidate upstream test commands."""
    root_path = _validate_root(root)
    candidates = []
    if (root_path / 'pyproject.toml').is_file() or (root_path / 'setup.cfg').is_file() or (root_path / 'pytest.ini').is_file():
        candidates.append({
            'id': 'python-pytest',
            'ecosystem': 'python',
            'manifest': next(m for m in ('pyproject.toml', 'setup.cfg', 'pytest.ini') if (root_path / m).is_file()),
            'command': ['python', '-m', 'pytest'],
        })
    if (root_path / 'Cargo.toml').is_file():
        candidates.append({
            'id': 'rust-cargo-test',
            'ecosystem': 'rust',
            'manifest': 'Cargo.toml',
            'command': ['cargo', 'test', '--offline'],
        })
    if (root_path / 'CMakeLists.txt').is_file():
        candidates.append({
            'id': 'cmake-ctest',
            'ecosystem': 'c-cpp',
            'manifest': 'CMakeLists.txt',
            'command': ['ctest', '--test-dir', 'build', '--output-on-failure'],
        })
    if (root_path / 'pom.xml').is_file():
        candidates.append({
            'id': 'java-maven-test',
            'ecosystem': 'java',
            'manifest': 'pom.xml',
            'command': ['mvn', '-o', 'test'],
        })
    if (root_path / 'build.gradle').is_file() or (root_path / 'build.gradle.kts').is_file():
        manifest = 'build.gradle.kts' if (root_path / 'build.gradle.kts').is_file() else 'build.gradle'
        candidates.append({
            'id': 'java-gradle-test',
            'ecosystem': 'java',
            'manifest': manifest,
            'command': ['gradle', '--offline', 'test'],
        })
    if any(root_path.glob('*.csproj')) or any(root_path.glob('*.sln')):
        manifest = next(
            (p.name for p in sorted(root_path.glob('*.sln'))),
            next(p.name for p in sorted(root_path.glob('*.csproj'))),
        )
        candidates.append({
            'id': 'dotnet-test',
            'ecosystem': 'csharp',
            'manifest': manifest,
            'command': ['dotnet', 'test', '--no-restore'],
        })
    return {
        'schema': 'repository-suite-discovery-v1',
        'root': str(root_path),
        'candidates': candidates,
    }


def discover_main(argv=None):
    parser = argparse.ArgumentParser(prog='umig repository discover-suite', description=discover_suite_commands.__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--json', action='store_true', help='Emit JSON discovery report')
    args = parser.parse_args(argv)
    try:
        report = discover_suite_commands(args.root)
    except (OSError, ValueError) as error:
        print(f'suite discovery rejected: {error}', file=sys.stderr)
        return 2
    if args.json:
        sys.stdout.write(json_bytes(report).decode('utf-8'))
    else:
        for item in report['candidates']:
            print(f"{item['id']} ({item['manifest']}): {' '.join(item['command'])}")
        if not report['candidates']:
            print('no recognized test manifests found')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='umig repository verify-suite', description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--image', required=True)
    args = parser.parse_args(argv)
    try:
        roots = []
        for path in (args.original, args.target):
            if not path.is_dir() or is_linked(path.lstat()):
                raise ValueError('suite root must be a real directory')
            root = path.resolve()
            if ',' in str(root) or args.output.resolve().is_relative_to(root):
                raise ValueError('suite root cannot contain a comma or the output path')
            roots.append(root)
        if args.output.exists() or args.output.is_symlink():
            raise ValueError('suite output must be new')
        config = read_manifest(args.manifest, 1024 * 1024)
        result = verify(*roots, args.image, config)
        write_new_file(args.output, json_bytes(result))
        return 0 if result['matched'] else 1
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'suite verification rejected: {error}', file=sys.stderr)
        return 2
