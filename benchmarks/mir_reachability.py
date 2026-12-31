"""Time MIR summaries for a chain of typed calls without a native compiler."""
import argparse
import runpy
from statistics import median
from time import perf_counter
from unittest.mock import patch

from compiler_pipeline import mir
from compiler_pipeline.native.flow_engine import Call, Function, Program, Statement, Value
from compiler_pipeline.native.semantic_core import Expr, IntegerType, SemanticProfile, Span


def chain(size):
    typ = IntegerType(32, False)
    profile = SemanticProfile('c')
    span = Span('chain.c', 1, 1)
    signature = 'unsigned int (void)'
    names = [f'f{i:06d}' for i in range(size)]
    bodies = [
        Value(Expr('parameter', typ, value='result'), (Call('result', name, signature, (), typ),))
        for name in names[1:]
    ]
    bodies.append(Value(Expr('literal', typ, value=0)))
    return Program(tuple(
        Function(name, signature, (), typ, (Statement('return', span, value=body),), profile, span, '')
        for name, body in zip(names, bodies)
    ))


def measure(summarize, program, repeats):
    samples = []
    for _ in range(repeats):
        start = perf_counter()
        result = summarize(program)
        samples.append(perf_counter() - start)
    return median(samples), result


def previous_closure(graph):
    """The v0.14 closure algorithm, retained as a benchmark reference."""
    closure = {name: set(edges) for name, edges in graph.items()}
    changed = True
    while changed:
        changed = False
        for name, edges in closure.items():
            expanded = edges.union(*(closure.get(callee, set()) for callee in edges))
            if expanded != edges:
                closure[name] = expanded
                changed = True
    return {name: sorted(edges) for name, edges in closure.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', type=int, default=500)
    parser.add_argument('--repeats', type=int, default=3)
    baseline_options = parser.add_mutually_exclusive_group()
    baseline_options.add_argument('--baseline', help='Path to the previous compiler_pipeline/mir.py')
    baseline_options.add_argument('--compare-closure', action='store_true',
                                  help='Compare against the v0.14 closure algorithm in the current pipeline')
    args = parser.parse_args()
    if args.size < 1 or args.repeats < 1:
        parser.error('size and repeats must be positive')
    program = chain(args.size)
    current, report = measure(mir.summarize, program, args.repeats)
    print(f'{args.size} functions, median of {args.repeats}: {current:.6f}s', flush=True)
    if args.baseline:
        baseline = runpy.run_path(args.baseline)['summarize']
        old, reference = measure(baseline, program, args.repeats)
    elif args.compare_closure:
        with patch.object(mir, '_transitive_calls', previous_closure):
            old, reference = measure(mir.summarize, program, args.repeats)
    else:
        return
    if reference != report:
        raise AssertionError('MIR summary differs from the baseline')
    print(f'Baseline: {old:.6f}s. Speedup: {old/current:.2f}x. Reports match.')


if __name__ == '__main__':
    main()
