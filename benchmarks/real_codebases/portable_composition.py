"""Run authored composition workloads against independent native translations."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from feedback import record_target_stages
from stages import measure, run_original
from universal_migrator.io import json_bytes, write_new_file


APP = '''import sys as command
import argparse as cli
from operations import score
from json import loads

def run(argv):
    parser = cli.ArgumentParser(prog="portable-cli", description="Score a sequence",
                                formatter_class=cli.ArgumentDefaultsHelpFormatter)
    parser.add_argument("-n", "--number", default="2", help="repeat count")
    parser.add_argument("-i", "--input", required=True)
    parser.add_argument("-l", "--label")
    parser.add_argument("-v", "--verbose", action="store_true", help="show score details")
    parser.add_argument("-q", "--quiet", action="store_false", dest="show_label", help="suppress label")
    parser.add_argument("--layout", default="")
    options = parser.parse_args(argv)
    count = int(options.number)
    data: list[int] = loads(options.input.strip())
    joined = data + [4]
    if 0 <= count and count <= 12:
        repeated = joined * count
        reversed_order = count * joined
        print(repeated == reversed_order, 4 in repeated, 5 not in repeated)
        print(len(data), len(repeated), score(count))
    else:
        print(count)
    if options.verbose:
        print("verbose")
    if options.show_label:
        if options.label is not None:
            label = options.label.strip("💡 ").lstrip("~").rstrip("!")
            print(label, "é" in label, "" in label)

if __name__ == "__main__":
    run(command.argv[1:])
'''

OPERATIONS = '''def score(n):
    if n < 1:
        return 0
    return n + score(n - 1)
'''

CASES = [
    [], ['--help'], ['-h'], ['--help=unused'], ['-h='], ['-hx'],
    ['-i', '[]'], ['-i', '[1, -2, 4]', '-n', '3'],
    ['--i=[]', '-n0'], ['-i[]', '--n=-3'], ['-i', '[]', '-n', '-0'],
    ['-i', '[]', '-n', '1', '-n12'], ['-i', '[]', '-n', '1_0'],
    ['-i', '[]', '-n', '9223372036854775807'], ['-i', '[]', '-n', '-9223372036854775808'],
    ['-i', '[]', '-n', '0' * 4301],
    ['-i', '[]', '-n', ''], ['-i', '[]', '-n', '12__3'], ['-i', '[]', '-n', "a'\"\t"],
    ['-i', '[]', '-n'], ['-i', '--number', '1'], ['-i', '[]', '--', 'x'],
    ['-i', '[]', '--unknown', 'extra'], ['--unknown', '-h'],
    ['-i', '\u2003[2, 3]\u00a0', '-l', '💡 ~café!!💡 ', '-n', '２'],
    ['-i', '[]', '-l', ''], ['-i', '[]', '-n', '\u2003١_٠\u00a0'],
    ['-i', '[]', '-n', '∞\x1f'], ['-i', '[' + ','.join(['-1'] * 512) + ']'],
    ['-vvqi[]', '-l', 'hidden'], ['-i', '[]', '--verbose'], ['-i', '[]', '-v='],
    ['-i', '[]', '-vx'], ['-i', '[]', '-hhi'], ['-hi[]'], ['-i', '[]', '-v-h'],
    ['-h', '--la'], ['-v=', '--la'], ['--la=anything'], ['-i', '[]', '--', '--la'],
]

CAPABILITIES = {
    'argparse.schema': [0, 1, 3, 6, 8, 11, 19, 21, 22, 23],
    'argparse.optional_unicode_text': [5, 6, 24, 25],
    'argparse.decimal_conversion': [7, 9, 11, 12, 13, 14, 15, 16, 17, 18, 24, 26, 27],
    'argparse.boolean_actions_and_grouped_options': [1, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39],
    'python.cross_module_and_recursive_inference': [6, 7, 8, 11, 12, 24, 28],
    'python.unicode_trimming_and_membership': [24, 25],
    'python.integer_list_concat_repeat_equality_membership': [6, 7, 8, 11, 24, 28],
    'python.json_int_list_runtime_composition': [6, 7, 11, 24, 28],
}


def development_evidence(report):
    evidence = {}
    for repository in report['repositories']:
        if not repository['archive_verified']:
            continue
        for target in repository.get('discovery', {}).get('targets', ()):
            cases = target['equivalence'].get('cases', ())
            for operation, indexes in repository.get('capability_cases', {}).items():
                if not indexes or not all(i < len(cases) and cases[i]['status'] in ('exact', 'normalized')
                                          for i in indexes):
                    continue
                key = operation, repository['language'], target['target']
                evidence.setdefault(key, []).append({'repository': repository['repo'],
                    'commit': repository['commit'], 'observations': indexes})
    return evidence


def run(development_report=None):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / 'original'
        source.mkdir()
        (source / 'app.py').write_text(APP, encoding='utf-8')
        (source / 'operations.py').write_text(OPERATIONS, encoding='utf-8')
        workload = {'entry': 'app.py', 'cases': CASES, 'normalize_newlines': True,
                    'normalize_traceback': True, 'runtime_assets': {}}
        original, command = run_original(source, 'python', root, workload)
        observations = measure(source, 'python', root, workload, original=command)
    record_target_stages({'discovery': observations})
    real = {} if development_report is None else development_evidence(development_report)
    coverage = []
    for target in observations['targets']:
        results = target['equivalence'].get('cases', ())
        generated = target['translation']['status'] == 'passed'
        for capability, indexes in CAPABILITIES.items():
            executed = len(results) == len(CASES) and all('migrated_exit' in results[index] for index in indexes)
            matched = executed and all(
                results[index]['status'] in ('exact', 'normalized') for index in indexes
            )
            real_observations = real.get((capability, 'python', target['target']), [])
            coverage.append({
                'operation': capability, 'source': 'python', 'target': target['target'],
                'cataloged': None,
                'recognized': True if observations['parse']['status'] == 'passed' else None,
                'type_checked': 'included_in_generation' if generated else None,
                'semantic_ir': 'included_in_generation' if generated else None,
                'lowered': 'included_in_generation' if generated else None,
                'compiled': target['compile']['status'] == 'passed',
                'executed': executed,
                'differentially_verified': matched, 'verified_in_composition': matched,
                'verified_in_real_repository': True if real_observations else None,
                'real_repository_observations': real_observations,
                'observations': indexes,
            })
    return {'platform': sys.platform, 'original': original, 'workload': observations, 'capabilities': coverage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--development-report', type=Path)
    args = parser.parse_args()
    development = (json.loads(args.development_report.read_text(encoding='utf-8-sig'))
                   if args.development_report else None)
    report = run(development)
    write_new_file(args.output, json_bytes(report))
    return int(any(row['equivalence']['status'] != 'passed'
                   for row in report['workload']['targets']))


if __name__ == '__main__':
    raise SystemExit(main())
