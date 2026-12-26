"""Check bounded adaptations from the pinned Java, C++, Rust and C# corpus."""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

from benchmark import compile_generated, invoke, trial
from compiler_pipeline.managed_frontend import jdk_launcher
from fetch import sha256
from universal_migrator.legacy.project import EXT
from python_pilot import check_runtime, output


CORPUS = Path(__file__).with_name('four-medium.json')
LANGUAGES = ('python', 'c', 'cpp', 'java', 'rust', 'csharp')
TYPES = {'cpp': 'int64_t', 'java': 'long', 'rust': 'i64', 'csharp': 'long'}
SUFFIXES = {'cpp': 'LL', 'java': 'L', 'rust': 'i64', 'csharp': 'L'}


@dataclass(frozen=True)
class Probe:
    core: str
    cases: tuple
    oracle: str
    members: tuple = ()
    crates: tuple = ()


def literal(value, language):
    return str(value) + SUFFIXES[language]


def emit_core(source, language):
    comparisons = {ast.Eq: '==', ast.NotEq: '!=', ast.Lt: '<', ast.LtE: '<=', ast.Gt: '>', ast.GtE: '>='}
    arithmetic = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.FloorDiv: '/', ast.Mod: '%'}

    def expression(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return literal(node.value, language)
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            return node.func.id + '(' + ', '.join(map(expression, node.args)) + ')'
        if isinstance(node, ast.UnaryOp):
            op = {ast.Not: '!', ast.USub: '-'}[type(node.op)]
            return f'({op}{expression(node.operand)})'
        if isinstance(node, ast.BinOp):
            return f'({expression(node.left)} {arithmetic[type(node.op)]} {expression(node.right)})'
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            return f'({expression(node.left)} {comparisons[type(node.ops[0])]} {expression(node.comparators[0])})'
        if isinstance(node, ast.BoolOp):
            op = ' && ' if isinstance(node.op, ast.And) else ' || '
            return '(' + op.join(map(expression, node.values)) + ')'
        raise ValueError(f'unhandled probe expression {ast.dump(node)}')

    def statements(nodes, depth=1):
        indent = '    ' * depth
        for node in nodes:
            if isinstance(node, ast.Return):
                yield f'{indent}return {expression(node.value)};'
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                yield f'{indent}{node.targets[0].id} = {expression(node.value)};'
            elif isinstance(node, (ast.If, ast.While)):
                keyword = 'if' if isinstance(node, ast.If) else 'while'
                yield f'{indent}{keyword} ({expression(node.test)}) {{'
                yield from statements(node.body, depth + 1)
                if node.orelse:
                    yield f'{indent}}} else {{'
                    yield from statements(node.orelse, depth + 1)
                yield f'{indent}}}'
            else:
                raise ValueError(f'unhandled probe statement {ast.dump(node)}')

    for fn in ast.parse(source).body:
        parameters = [arg.arg for arg in fn.args.args]
        locals_ = sorted({node.id for node in ast.walk(fn) if isinstance(node, ast.Name)
                         and isinstance(node.ctx, ast.Store)} - set(parameters))
        if language == 'rust':
            args = ', '.join(f'mut {name}: i64' for name in parameters)
            yield f'fn {fn.name}({args}) -> i64 {{'
            for name in locals_:
                yield f'    let mut {name}: i64 = 0i64;'
        else:
            typ = TYPES[language]
            args = ', '.join(f'{typ} {name}' for name in parameters)
            yield f'static {typ} {fn.name}({args}) {{'
            for name in locals_:
                yield f'    {typ} {name} = {literal(0, language)};'
        yield from statements(fn.body)
        yield '}'


def program(language, body, cases, *, reference=False):
    if language == 'cpp':
        header = '#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>'
        entry, ending = 'int main(void) {', ['    return 0;', '}']
        emit = lambda expression: f'printf("%" PRId64 "\\n", (int64_t)({expression}));'
    elif language == 'java':
        header = 'public class Main {'
        entry, ending = 'public static void main(String[] args) {', ['}', '}']
        emit = lambda expression: f'System.out.println({expression});'
    elif language == 'rust':
        header = ''
        entry, ending = 'fn main() {', ['}']
        emit = lambda expression: f'println!("{{}}", {expression});'
    else:
        header = 'using System;\n'
        if reference:
            header += 'using System.Collections.Generic;\nusing System.Diagnostics;\nusing System.Linq;\n'
        header += 'public static class Program {'
        entry, ending = 'public static void Main(string[] args) {', ['}', '}']
        emit = lambda expression: f'Console.WriteLine({expression});'
    if reference and language == 'cpp':
        # Library includes belong at translation-unit scope.
        body, header = header + '\n' + body, ''
    lines = [header, body, entry]
    for index, arguments in enumerate(cases):
        args = ', '.join(literal(value, language) for value in arguments)
        lines.extend(('    ' + emit(literal(index, language)), '    ' + emit(f'probe({args})')))
    return '\n'.join(lines + ending) + '\n'


_C_TOKENS = re.compile(r'//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[{}]')


def member(snapshot, path, pattern):
    source = (snapshot / path).read_text(encoding='utf-8-sig')
    match = re.search(pattern, source, re.MULTILINE)
    if match is None:
        raise ValueError(f'pinned member missing in {path}: {pattern}')
    start = match.start()
    header = re.search(r'\{|=>|;', source[match.end():])
    if header is None:
        raise ValueError(f'member body missing in {path}')
    brace = match.end() + header.start()
    if header[0] in ('=>', ';'):
        return source[start:source.index(';', brace) + 1]
    depth = 0
    for token in _C_TOKENS.finditer(source, brace):
        if token[0] == '{':
            depth += 1
        elif token[0] == '}':
            depth -= 1
            if depth == 0:
                if re.match(r'\s*=', source[token.end():]):
                    return source[start:source.index(';', token.end()) + 1]
                return source[start:token.end()]
    raise ValueError(f'unterminated member in {path}')


def command_ok(command, work):
    result = invoke(command, work, timeout=120)
    if result.returncode:
        raise RuntimeError((result.stderr + result.stdout).strip())


def compile_rust_crates(probe, snapshot, snapshots, folder):
    bindings = []
    for name, dependency, config in probe.crates:
        package = snapshot if dependency is None else (snapshots / dependency / 'source').resolve()
        manifest = tomllib.loads((package / 'Cargo.toml').read_text(encoding='utf-8'))
        edition = manifest['package'].get('edition', '2015')
        artifact = folder / f'lib{name}.rlib'
        library = package / manifest.get('lib', {}).get('path', 'src/lib.rs')
        command_ok(['rustc', '--crate-name', name, '--crate-type', 'rlib', '--edition', edition,
                    '-L', f'dependency={folder}',
                    *[arg for feature in config for arg in ('--cfg', f'feature="{feature}"')],
                    *bindings, str(library), '-o', str(artifact)], folder)
        bindings.extend(('--extern', f'{name}={artifact}'))
    return bindings


def reference_output(probe, language, snapshot, snapshots, folder):
    folder.mkdir()
    declarations = '\n'.join(member(snapshot, path, pattern) for path, pattern in probe.members)
    source = folder / EXT[language]
    body = (probe.oracle.replace('/* pinned members */', declarations)
            if '/* pinned members */' in probe.oracle else declarations + '\n' + probe.oracle)
    source.write_text(program(language, body, probe.cases, reference=True),
                      encoding='utf-8')
    exe = 'reference.exe' if sys.platform == 'win32' else 'reference'
    if language == 'cpp':
        include = (snapshot, snapshot / 'include', snapshot / 'src/include', snapshot / 'single_include')
        command_ok(['g++', '-std=c++20', *(f'-I{item}' for item in include),
                    source.name, '-o', exe], folder)
    elif language == 'rust':
        bindings = compile_rust_crates(probe, snapshot, snapshots, folder)
        command_ok(['rustc', '--edition', '2021', *bindings, '-L', f'dependency={folder}',
                    source.name, '-o', exe], folder)
    elif language == 'java':
        command_ok(['javac', '-proc:none', '-encoding', 'UTF-8', source.name], folder)
        return output([jdk_launcher() or 'java', '-cp', str(folder), 'Main'], folder)
    else:
        result = compile_generated(source, language)
        if result['status'] != 'passed':
            raise RuntimeError(str(result))
        return output(['dotnet', str(folder / 'bin/Debug/net10.0/UniversalMigrator.dll')], folder)
    return output([str(folder / exe)], folder)


def run(record, snapshots, work, probes):
    name = record['repo'].split('/')[-1]
    if name not in probes:
        return {'repo': record['repo'], 'status': 'no bounded reference probe'}
    language = record['language']
    probe = probes[name]
    root = (snapshots / record['repo'] / 'source').resolve()
    if sha256(root / record['entry']) != record['selected_source_sha256']:
        raise ValueError(f'pinned source changed for {name}')
    folder = work / name
    folder.mkdir()
    try:
        expected = reference_output(probe, language, root, snapshots, folder / 'upstream')
        if len(expected) != 2 * len(probe.cases):
            raise RuntimeError('upstream reference produced an unexpected number of output lines')
        (folder / 'expected.txt').write_text('\n'.join(expected) + '\n', encoding='utf-8')
        source_folder = folder / 'normalized'
        source_folder.mkdir()
        source = source_folder / EXT[language]
        source.write_text(program(language, '\n'.join(emit_core(probe.core, language)), probe.cases),
                          encoding='utf-8')
        build = compile_generated(source, language)
        if build['status'] != 'passed':
            raise RuntimeError(f'normalized source failed its compiler check: {build}')
        result = check_runtime(source_folder, language, expected)
        if result['status'] != 'matched':
            raise RuntimeError(f'normalized source differs from upstream: {result}')
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f'{name}: {error}', flush=True)
        return {'repo': record['repo'], 'status': 'reference or normalization failed', 'diagnostic': str(error)}
    trials = []
    for target in LANGUAGES:
        if target == language:
            continue
        destination = folder / target
        result = trial(source, language, target, 'scalar', destination)
        if result.get('compile', {}).get('status') == 'passed':
            result['runtime'] = check_runtime(destination, target, expected)
        trials.append(result)
    matched = sum(t.get('runtime', {}).get('status') == 'matched' for t in trials)
    print(f'{name} ({language}): {matched}/5 targets matched', flush=True)
    return {'repo': record['repo'], 'language': language, 'commit': record['commit'],
            'input_cases': len(probe.cases), 'source_sha256': sha256(source), 'trials': trials}


def main():
    from four_medium_probes import probes

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('unchanged_report', type=Path)
    parser.add_argument('snapshots', type=Path)
    parser.add_argument('work', type=Path)
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--repo', action='append')
    parser.add_argument('--language', choices=tuple(TYPES), action='append')
    args = parser.parse_args()
    records = json.loads(args.unchanged_report.read_text(encoding='utf-8'))['repositories']
    def identity(record):
        return record['commit'], record['language'], record['entry']

    pins = {r['repo']: identity(r) for r in json.loads(CORPUS.read_text(encoding='utf-8'))}
    if not records or any(pins.get(r['repo']) != identity(r) for r in records):
        parser.error('the unchanged report must contain pinned corpus repositories')
    if args.repo:
        records = [r for r in records if r['repo'].split('/')[-1] in args.repo]
        if len(records) != len(set(args.repo)):
            parser.error('one or more requested repository names are unknown')
    if args.language:
        records = [r for r in records if r['language'] in args.language]
    if not records or args.jobs < 1:
        parser.error('select repositories and specify a positive job count')
    work = args.work.resolve()
    work.mkdir(parents=True)
    configured = probes()
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = list(workers.map(lambda row: run(row, args.snapshots, work, configured), records))
    (work / 'adapted.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return int(any(row.get('status') or any(
        trial.get('runtime', {}).get('status') != 'matched' for trial in row.get('trials', ())
    ) for row in results))


if __name__ == '__main__':
    sys.exit(main())
