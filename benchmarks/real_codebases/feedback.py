"""Build a deterministic engineering worklist from pinned, unchanged repositories.

Scanning never executes upstream code. --compile-discovery invokes the existing
translator and target compile checks; use only in an isolated trusted environment.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from heapq import nsmallest
import json
from pathlib import Path
import re
import tempfile
import zipfile

from benchmark import LANGUAGES, materialize
from compiler_pipeline.corpus import scan_entries
from compiler_pipeline.corpus_archives import archive_entries, download, identity, sha256
from stages import measure, measure_cxx_port, measure_embedded, run_original

HERE = Path(__file__).resolve().parent
DEFAULTS = tuple(HERE / name for name in ('python-pilot.json', 'python-medium.json', 'c-medium.json', 'four-medium.json'))


def load_records(paths):
    records = []
    seen = set()
    for path in paths:
        for row in json.loads(Path(path).read_text(encoding='utf-8')):
            name, revision = identity(row)
            if name.casefold() in seen or row['language'] not in LANGUAGES:
                raise ValueError('duplicate repository or invalid language: ' + name)
            checksum = row.get('archive_sha256')
            if not isinstance(checksum, str) or not re.fullmatch(r'[a-f0-9]{64}', checksum):
                raise ValueError('missing or invalid pinned checksum: ' + name)
            seen.add(name.casefold())
            records.append(row)
    return sorted(records, key=lambda r: (r['language'], r['repo'].casefold()))


def _call_ranks(results):
    groups = defaultdict(list)
    for result in results:
        for row in result.get('scan', {}).get('api_rank', []):
            if row['language'] != result['language']:
                continue
            key = (row['language'], row['mode'], row['binding'], row['symbol'])
            groups[key].append((result['repo'], row))
    ranks = []
    for (language, mode, binding, symbol), rows in groups.items():
        sample = rows[0][1]
        ranks.append({'language': language, 'mode': mode, 'binding': binding,
                      'symbol': symbol, 'repositories': sorted(repo for repo, _ in rows),
                      'repository_count': len(rows), 'call_count': sum(r['count'] for _, r in rows),
                      'catalog_candidates': sample['catalog_candidates'],
                      'review_status': 'CATALOG_CONTRACT_REVIEW' if sample['catalog_candidates'] else 'BINDING_AND_SUPPORT_REVIEW',
                      'evidence': [{'repo': repo, 'files': row.get('examples', [])} for repo, row in rows]})
    return ranks


def _call_rank_key(row):
    return (-row['repository_count'], -row['call_count'], row['language'],
            row['mode'], row['binding'], row['symbol'])


def worklist(results):
    return sorted(_call_ranks(results), key=_call_rank_key)


def _top_calls_by_language(ranks):
    by_language = defaultdict(list)
    for row in ranks:
        by_language[row['language']].append(row)
    return {language: nsmallest(50, by_language[language], key=_call_rank_key)
            for language in LANGUAGES}


def feature_worklist(results):
    groups = defaultdict(list)
    for result in results:
        for row in result.get('scan', {}).get('feature_rank', []):
            if row['language'] != result['language']:
                continue
            groups[row['language'], row['mode'], row['feature']].append((result['repo'], row['count']))
    rows = [{'language': lang, 'mode': mode, 'feature': feature,
             'repository_count': len(items), 'count': sum(n for _, n in items),
             'repositories': sorted(repo for repo, _ in items)}
            for (lang, mode, feature), items in groups.items()]
    return sorted(rows, key=lambda r: (-r['repository_count'], -r['count'], r['language'], r['mode'], r['feature']))


def operation_worklist(ranks):
    operations = defaultdict(list)
    for row in ranks:
        for match in row['catalog_candidates']:
            operations[match['operation']].append(row)
    rows = []
    for operation, matches in operations.items():
        repos = sorted({repo for row in matches for repo in row['repositories']})
        rows.append({'operation': operation, 'repository_count': len(repos),
                     'call_candidate_count': sum(row['call_count'] for row in matches), 'repositories': repos})
    return sorted(rows, key=lambda row: (-row['repository_count'], -row['call_candidate_count'], row['operation']))


BLOCKER_CLASSES = {
    'mixed-language project layout': 'mixed-language discovery',
    'native preprocessing and header resolution': r'preprocessor directive|local header|unsupported C# character .#.',
    'package and library imports': r'unsupported Java (?:project )?import|expected java |using namespace|(?:outside.+require|unresolved).+dependency|module imports require|expected fn \(at .use.|unresolved (?:Java class|Rust import)',
    'source layout and entry selection': r'invalid Python module path|ambiguous Python entry|exactly one native main|unreachable modules',
    'Rust attributes and macros': r'Rust attribute|Rust cfg|Rust crate attribute|unsupported character .\$.',
}


def _attempt_diagnostic(stage, attempt):
    if isinstance(attempt.get('diagnostic'), str) and attempt['diagnostic']:
        return attempt['diagnostic']
    status = attempt.get('status', 'failed')
    if status == 'tool missing':
        return f"tool missing: {attempt.get('tool', stage)}"
    if status == 'timeout':
        return f'{stage} timed out'
    if stage == 'execution':
        return f"execution incomplete ({attempt.get('completed', 0)}/{attempt.get('requested', 0)} cases)"
    if stage == 'equivalence':
        failing = [
            f"{case.get('status', 'failed')}: {case.get('diagnostic', case.get('differing_paths', ''))}".strip(': ')
            for case in attempt.get('cases', ())
            if case.get('status') not in ('exact', 'normalized')
        ]
        return failing[0] if failing else f'equivalence {status}'
    return f'{stage} {status}'


def blocker_worklist(results, field='discovery'):
    groups = defaultdict(dict)
    failing_statuses = {'failed', 'tool missing', 'timeout', 'incomplete'}
    for result in results:
        discovery = result.get(field, {})
        attempts = [(stage, discovery.get(stage, {})) for stage in ('parse', 'link')]
        for row in discovery.get('targets', []):
            attempts.append(('translation', row.get('translation', {})))
            attempts.append(('compile', row.get('compile', {})))
            if 'link' in row:
                attempts.append(('target_link', row['link']))
            attempts.append(('execution', row.get('execution', {})))
            attempts.append(('equivalence', row.get('equivalence', {})))
        for stage, attempt in attempts:
            if attempt.get('status') not in failing_statuses:
                continue
            diagnostic = _attempt_diagnostic(stage, attempt)
            category = next((label for label, pattern in BLOCKER_CLASSES.items() if re.search(pattern, diagnostic)),
                            re.sub(r'^.*?(?:line \d+(?::\d+)?: )', '', diagnostic))
            groups[stage, category].setdefault(result['repo'], diagnostic)
    rows = [{'stage': stage, 'blocker': category, 'repository_count': len(repos),
             'repositories': sorted(repos), 'evidence': repos} for (stage, category), repos in groups.items()]
    return sorted(rows, key=lambda row: (-row['repository_count'], row['stage'], row['blocker']))


def stage_totals(results, field='discovery'):
    reports = [result.get(field, {}) for result in results]
    target_rows = [row for discovery in reports for row in discovery.get('targets', [])]
    repo_stages = {stage: dict(Counter(report[stage]['status'] for report in reports if stage in report))
                   for stage in ('parse', 'link')}
    target_stages = {stage: dict(Counter(row[stage]['status'] for row in target_rows))
                     for stage in ('translation', 'compile', 'execution', 'equivalence')}
    if any('link' in row for row in target_rows):
        target_stages['link'] = dict(Counter(row.get('link', {}).get('status', 'not_measured') for row in target_rows))
    cases = Counter(case['status'] for row in target_rows for case in row['equivalence'].get('cases', []))
    return {'repository_stages': repo_stages, 'target_stages': target_stages, 'cases': dict(cases)}


def portable_pair_totals(results, field):
    rows = {(source, target): Counter() for source in LANGUAGES for target in LANGUAGES if source != target}
    stages = ('translation', 'compile', 'execution', 'equivalence')
    for result in results:
        for target in result.get(field, {}).get('targets', ()):
            counts = rows[result['language'], target['target']]
            counts['attempted'] += 1
            for stage in stages:
                counts[stage] += target[stage]['status'] == 'passed'
    return [
        {'source': source, 'target': target, **{stage: counts[stage] for stage in ('attempted', *stages)}}
        for (source, target), counts in rows.items()
    ]


def record_target_stages(result):
    """Explain stored observations without implying unmeasured build stages passed."""
    modes = {'discovery': 'standalone-portable', 'entry_discovery': 'selected-entry',
             'cxx_port': 'native-cxx', 'embedded_python': 'cpython-assisted'}
    for route, mode in modes.items():
        evidence = result.get(route, {})
        for target in evidence.get('targets', ()):
            parsed = evidence.get('parse', {'status': 'skipped'})
            linked = evidence.get('link', {'status': 'skipped'})
            emitted = target['translation']
            provenance = target['compile']
            link_step = target.get('link', {'status': 'not_measured'})
            generated = emitted['status'] == 'passed'
            target['migration_mode'] = mode
            target['pipeline'] = {
                'discovery': 'attempted',
                'build_graph': 'selected' if evidence.get('cmake_target') else 'not_measured',
                'dependency_resolution': linked['status'] if 'link' in evidence else 'not_measured',
                'parsing': parsed['status'],
                'symbol_type_resolution': 'included_in_generation' if generated else 'not_measured',
                'semantic_lowering': 'included_in_generation' if generated else 'not_measured',
                'code_generation': emitted['status'],
                'compilation': provenance['status'],
                'linking': (link_step['status'] if 'link' in target else 'included_in_build'
                            if provenance['status'] == 'passed' and target['target'] != 'python' else 'not_measured'),
                'execution': target['execution']['status'],
                'behavior': target['equivalence']['status'],
            }
            attempts = [('parsing', parsed), ('dependency_resolution', linked), ('code_generation', emitted),
                        ('compilation', provenance), ('linking', link_step), ('execution', target['execution']),
                        ('behavior', target['equivalence'])]
            for stage, observation in attempts:
                if observation['status'] in ('failed', 'tool missing', 'timeout', 'incomplete'):
                    target['first_blocker'] = {'stage': stage, **{
                        key: observation[key] for key in ('status', 'tool', 'diagnostic') if key in observation}}
                    break


def run(records, cache, *, network=False, compile_discovery=False, max_files=2000, jobs=1, workloads=None,
        scan_inventory=True, progress=False, embedded_python=False, generate_discovery=False, work_directory=None):
    cache = cache.resolve()
    def one(record):
        name, rev = identity(record)
        result = {'repo': name, 'commit': rev, 'language': record['language'], 'archive_verified': False}
        try:
            archive = cache / name / (rev + '.zip')
            if network:
                archive, _ = download(record, cache)
            if not archive.is_file() or sha256(archive) != record['archive_sha256']:
                raise ValueError('missing or checksum-mismatched pinned archive')
            result['archive_verified'] = True
            with tempfile.TemporaryDirectory(prefix='um-feedback-', dir=work_directory) as td:
                work = Path(td)
                result['status'] = 'VERIFIED'
                if scan_inventory:
                    manifest = work / 'manifest.json'
                    manifest.write_text(json.dumps({'entries': [record]}), encoding='utf-8')
                    scan = scan_entries(archive_entries(manifest, cache, in_memory=True), max_files=max_files)
                    result['scan'] = scan
                    result['status'] = 'SCANNED_PARTIAL' if scan['failed'] else 'SCANNED_BOUNDED' if scan['attempted'] >= max_files else 'SCANNED'
                if compile_discovery or generate_discovery:
                    source = work / 'source'
                    _, result['link_text_files'] = materialize(archive, source)
                    workload = (workloads or {}).get(name)
                    if workload and workload['commit'] != rev:
                        raise ValueError('behavior workload commit differs from pinned revision')
                    if workload and 'capability_cases' in workload:
                        result['capability_cases'] = workload['capability_cases']
                    command = None
                    if workload and compile_discovery:
                        result['original'], command = run_original(source, record['language'], work, workload)
                    result['discovery'] = measure(source, record['language'], work, workload, original=command,
                                                  generation_only=not compile_discovery)
                    if workload and workload.get('entry_discovery'):
                        selected = work / 'entry-discovery'
                        selected.mkdir()
                        result['entry_discovery'] = measure(source, record['language'], selected, workload,
                                                            original=command, entry=workload['entry'],
                                                            generation_only=not compile_discovery)
                    if compile_discovery and workload and workload.get('cxx_port') and record['language'] == 'c':
                        result['cxx_port'] = measure_cxx_port(source, work, workload, command)
                    if embedded_python and record['language'] == 'python':
                        result['embedded_python'] = measure_embedded(source, work, workload)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
            result['status'] = 'FAILED'
            result['error'] = str(error)
        record_target_stages(result)
        if progress:
            print(f"{name} {result['status']}", flush=True)
        return result

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(one, records))
    ranks = _call_ranks(results)
    return {'schema': 2, 'repositories_requested': len(records),
            'archives_verified': sum(r['archive_verified'] for r in results),
            'repositories_scanned': sum(bool(r.get('scan', {}).get('scanned')) for r in results),
            'repositories': results, 'top_50_per_language': _top_calls_by_language(ranks),
            'feature_worklist': feature_worklist(results), 'operation_worklist': operation_worklist(ranks),
            'discovery_blockers': blocker_worklist(results),
            'stages': stage_totals(results),
            'entry_discovery_stages': stage_totals(results, 'entry_discovery'),
            'portable_pairs': portable_pair_totals(results, 'discovery'),
            'selected_entry_pairs': portable_pair_totals(results, 'entry_discovery'),
            'entry_discovery_blockers': blocker_worklist(results, 'entry_discovery'),
            'cxx_port_stages': stage_totals(results, 'cxx_port'),
            'cxx_port_blockers': blocker_worklist(results, 'cxx_port'),
            'original_stages': {stage: dict(Counter(row['original'][stage]['status'] for row in results if 'original' in row))
                                for stage in ('compile', 'execution')},
            **({'embedded_python_stages': stage_totals(results, 'embedded_python')} if embedded_python else {}),
            'limitations': ['Rankings are candidates, not proven API bindings or support gaps.',
                            'Call inventory may include local functions and declarations; verify binding before implementing.',
                            'Equivalence results apply only to declared CLI inputs and observations.',
                            'Archive scanning is bounded and may omit large source files.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('cache', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--manifest', type=Path, action='append')
    p.add_argument('--network', action='store_true')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--compile-discovery', action='store_true')
    mode.add_argument('--fetch-only', action='store_true',
                      help='download or verify pinned archives without unpacking or running them')
    mode.add_argument('--generate-discovery', action='store_true',
                      help='generate portable targets without starting compilers or running sources')
    p.add_argument('--embedded-python', action='store_true', help='also try C/C++ scripts using the CPython runtime')
    p.add_argument('--stages-only', action='store_true', help='rerun discovery without recomputing the source inventory')
    p.add_argument('--behavior', type=Path, help='pinned workload definitions for entry selection and optional execution')
    p.add_argument('--max-files-per-repo', type=int, default=2000)
    p.add_argument('--jobs', type=int, default=1)
    p.add_argument('--work-directory', type=Path, help='existing directory for isolated per-repository work trees')
    a = p.parse_args()
    if a.output.exists() or a.max_files_per_repo < 1 or a.jobs < 1:
        p.error('output must be new, file cap and jobs must be positive')
    if (a.behavior or a.stages_only) and not (a.compile_discovery or a.generate_discovery):
        p.error('--behavior and --stages-only require --compile-discovery or --generate-discovery')
    if a.embedded_python and not a.compile_discovery:
        p.error('--embedded-python requires --compile-discovery')
    if a.work_directory is not None and not a.work_directory.is_dir():
        p.error('--work-directory must be an existing directory')
    records = load_records(a.manifest or DEFAULTS)
    if a.fetch_only:
        if not a.network:
            p.error('--fetch-only requires --network')
        with ThreadPoolExecutor(max_workers=a.jobs) as pool:
            archives = list(pool.map(lambda entry: download(entry, a.cache), records))
        with a.output.open('x', encoding='utf-8') as stream:
            json.dump({'archives_verified': len(archives), 'repositories_requested': len(records)}, stream)
        return 0
    report = run(records, a.cache, network=a.network,
                 compile_discovery=a.compile_discovery, max_files=a.max_files_per_repo, jobs=a.jobs,
                 workloads=json.loads(a.behavior.read_text(encoding='utf-8')) if a.behavior else None,
                 scan_inventory=not a.stages_only, progress=True, embedded_python=a.embedded_python,
                 generate_discovery=a.generate_discovery, work_directory=a.work_directory)
    with a.output.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write('\n')
    print(f"Verified {report['archives_verified']}/{report['repositories_requested']}, scanned "
          f"{report['repositories_scanned']}; wrote {a.output}")
    complete = (all(r['status'] == 'VERIFIED' for r in report['repositories']) if a.stages_only else
                all(r['status'] == 'SCANNED' and r['scan']['scanned'] for r in report['repositories']))
    return 0 if complete else 2


if __name__ == '__main__':
    raise SystemExit(main())
