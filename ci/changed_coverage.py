"""Gate added and modified executable product lines using coverage.py's JSON."""
import argparse
import json
from pathlib import Path
import re
import subprocess


def git(*args):
    return subprocess.check_output(['git', *args]).decode('utf-8')


def changed_lines(base):
    paths = git('diff', '--name-only', '-z', '--diff-filter=AM', '--no-renames', f'{base}...HEAD').split('\0')
    for path in paths:
        if (not path.endswith('.py') or Path(path).name.startswith('test_')
                or path.startswith(('tests/', 'ci/', 'benchmarks/', 'examples/', 'validation/'))):
            continue
        patch = git('diff', '--no-color', '--no-ext-diff', '--no-renames', '--unified=0', f'{base}...HEAD', '--', path)
        lines = set()
        for start, count in re.findall(r'^@@ .*? \+([0-9]+)(?:,([0-9]+))? @@', patch, re.M):
            first = int(start)
            lines.update(range(first, first + (int(count) if count else 1)))
        if lines:
            yield path, lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('base')
    parser.add_argument('--minimum', type=int, default=80)
    parser.add_argument('--only', default='', help='count only paths that start with this')
    parser.add_argument('--skip', action='append', default=[], help='leave out paths that start with this: another job measures them, or they never run as Python')
    options = parser.parse_args()
    if not 0 <= options.minimum <= 100:
        parser.error('--minimum must be between 0 and 100')
    if not options.report.is_file():
        print(f'Coverage report missing: {options.report}')
        return 1
    # coverage.py writes a path as the system does, git always with /
    files = {path.replace('\\', '/'): data for path, data in json.loads(options.report.read_text(encoding='utf-8'))['files'].items()}
    covered = total = 0
    unmeasured, gaps = [], []
    for path, lines in changed_lines(options.base):
        if not path.startswith(options.only) or path.startswith(tuple(options.skip)):
            continue
        if path not in files:
            unmeasured.append(path)
            continue
        executed = lines.intersection(files[path]['executed_lines'])
        missing = lines.intersection(files[path]['missing_lines'])
        covered += len(executed)
        total += len(executed | missing)
        gaps.append((len(missing), len(executed | missing), path))
    percent = 100 * covered / total if total else 100
    print(f'Changed product line coverage: **{percent:.1f}%** ({covered}/{total} executable lines).')
    if percent < options.minimum:
        print('\nMost uncovered changed lines:\n')
        for lost, lines, path in sorted(gaps, reverse=True)[:25]:
            print(f'- {path}: {lost} of {lines}')
    if unmeasured:
        print('Missing coverage data for: ' + ', '.join(unmeasured))
    return int(bool(unmeasured) or percent < options.minimum)


if __name__ == '__main__':
    raise SystemExit(main())
