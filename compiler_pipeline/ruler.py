"""Enumerate small rewrite candidates and publish only solver-proven identities."""
import argparse
from dataclasses import asdict
from itertools import product
from pathlib import Path
from random import Random

from compiler_pipeline.egraph import EGraph
from compiler_pipeline.rewrite import size
from compiler_pipeline.smt import verify
from migration_io import json_bytes, write_new_file
import semantic_core as core


def synthesize(width=32, *, max_expressions=512, max_rules=32):
    if width not in (8,16,32,64) or not 16 <= max_expressions <= 4096 or not 1 <= max_rules <= 128:
        raise ValueError('invalid synthesis bounds')
    typ = core.IntegerType(width,False)
    parameters = (core.Parameter('x',typ),core.Parameter('y',typ))
    profiles = (core.SemanticProfile('c'),core.SemanticProfile('cpp'),
                core.SemanticProfile('rust',rust_overflow_checks=False,rust_panic='abort'))
    leaves = [core.Expr('parameter',typ,value=p.name) for p in parameters]
    leaves.extend(core.Expr('literal',typ,value=n) for n in (0,1,2,typ.hi))
    cases = list(product((0,1,2,typ.hi,typ.hi-1),repeat=2))
    random = Random(0)
    cases.extend((random.getrandbits(width),random.getrandbits(width)) for _ in range(12))
    expressions = leaves.copy()
    operators = ('add','sub','mul') + (('and','or','xor') if width>=32 else ())
    for level in (3,5,7):
        operands = tuple(expressions)
        for left,right,op in product(operands,leaves,operators):
            if len(expressions) >= max_expressions:
                break
            if size(left)+size(right)+1 == level:
                expressions.append(core.Expr(op,typ,(left,right)))
    shortest = {}
    rules = []
    for expression in expressions:
        function = core.FunctionIR('sample',parameters,typ,expression,profiles[-1])
        vector = tuple(core.evaluate(function,dict(zip(('x','y'),values))) for values in cases)
        incumbent = shortest.setdefault(vector,expression)
        if size(incumbent) >= size(expression):
            continue
        graph = EGraph(expression)
        graph.saturate()
        if size(graph.extract()) <= size(incumbent):
            continue
        proofs = [verify(expression,incumbent,parameters,profile,prove_defined=True) for profile in profiles]
        if any(proof['status'] == 'unavailable' for proof in proofs):
            return {'status':'UNAVAILABLE','reason':'Z3 shared library required','rules':[]}
        if all(proof['status']=='equivalent' for proof in proofs):
            rules.append({'before':asdict(expression),'after':asdict(incumbent),
                          'proofs':dict(zip((p.language for p in profiles),proofs))})
            if len(rules) == max_rules:
                break
    return {'status':'SYNTHESIZED','expressions':len(expressions),'sample_count':len(cases),'rules':rules}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py synthesize-rules')
    parser.add_argument('output',type=Path)
    parser.add_argument('--width',type=int,choices=(8,16,32,64),default=32)
    args = parser.parse_args(argv)
    report = synthesize(args.width)
    write_new_file(args.output,json_bytes(report))
    return int(report['status'] != 'SYNTHESIZED')
