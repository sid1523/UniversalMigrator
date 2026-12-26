"""Enumerate small rewrite candidates and publish only solver-proven identities."""
import argparse
import re
from collections import deque
from dataclasses import replace
from itertools import product
from pathlib import Path
from random import Random

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.egraph import EGraph
from compiler_pipeline.rewrite import size
from compiler_pipeline.scalar_ir import _evaluate_validated, _ir_to_dict
from compiler_pipeline.smt import verify
from universal_migrator.io import json_bytes, write_new_file


def refine(before, after, parameters, profile, *, budget=12):
    """Restrict a proposed identity to boxes independently proven total and equal."""
    if type(budget) is not int or not 1 <= budget <= 64:
        raise ValueError('refinement budget must be between 1 and 64')
    pending = deque([tuple(parameters)])
    proved = []
    counterexamples = []
    queries = 0
    while pending and queries < budget:
        box = pending.popleft()
        result = verify(before, after, box, profile, prove_defined=True)
        queries += 1
        if result['status'] == 'equivalent':
            proved.append({'domains': {p.name: p.bounds for p in box}, 'proof': result})
        elif result['status'] == 'counterexample':
            model = {
                int(index): int(bits[2:], 16 if bits[1] == 'x' else 2)
                for index, bits in re.findall(r'\bv(\d+)\s+->\s+(#[xb][0-9a-fA-F]+)', result['model'])
            }
            choices = []
            for index, parameter in enumerate(box):
                if index not in model:
                    continue
                kind = parameter.type
                lo, hi = parameter.bounds or (kind.lo, kind.hi)
                value = model[index]
                if kind.signed and value > kind.hi:
                    value -= 1 << kind.width
                if lo <= value <= hi and lo < hi:
                    choices.append((hi - lo, index, value, lo, hi))
            counterexamples.append(result['model'])
            if choices:
                _, index, value, lo, hi = max(choices)
                for start, end in ((lo, value - 1), (value + 1, hi)):
                    if start <= end:
                        restricted = replace(box[index], bounds=(start, end))
                        pending.append((*box[:index], restricted, *box[index + 1:]))
        elif result['status'] == 'unavailable':
            return {'status': 'UNAVAILABLE', 'rules': [], 'queries': queries}
    return {'status': 'REFINED' if proved else 'NO_PROVEN_DOMAIN', 'rules': proved,
            'counterexamples': counterexamples, 'queries': queries}


def synthesize(width=32, *, max_expressions=512, max_rules=32, refinement_budget=12):
    if width not in (8,16,32,64) or not 16 <= max_expressions <= 4096 or not 1 <= max_rules <= 128:
        raise ValueError('invalid synthesis bounds')
    if type(refinement_budget) is not int or not 0 <= refinement_budget <= 64:
        raise ValueError('invalid refinement budget')
    typ = core.IntegerType(width,False)
    parameters = (core.Parameter('x',typ),core.Parameter('y',typ))
    rust_profile = core.SemanticProfile('rust',rust_overflow_checks=False,rust_panic='abort')
    # C and C++ integer promotion rejects sub-32-bit direct scalar arithmetic.
    profiles = (core.SemanticProfile('c'),core.SemanticProfile('cpp'),rust_profile) if width >= 32 else (rust_profile,)
    leaves = [core.Expr('parameter',typ,value=p.name) for p in parameters]
    leaves.extend(core.Expr('literal',typ,value=n) for n in (0,1,2,typ.hi))
    cases = list(product((0,1,2,typ.hi,typ.hi-1),repeat=2))
    random = Random(0)
    cases.extend((random.getrandbits(width),random.getrandbits(width)) for _ in range(12))
    expressions = leaves.copy()
    expr_sizes = {id(e): 1 for e in leaves}
    operators = ('add','sub','mul') + (('and','or','xor') if width>=32 else ())
    for level in (3,5,7):
        operands = tuple(expressions)
        for left,right,op in product(operands,leaves,operators):
            if len(expressions) >= max_expressions:
                break
            sz = expr_sizes[id(left)] + 2
            if sz == level:
                node = core.Expr(op,typ,(left,right))
                expressions.append(node)
                expr_sizes[id(node)] = sz
    shortest = {}
    rules = []
    restricted = []
    for expression in expressions:
        function = core.FunctionIR('sample',parameters,typ,expression,profiles[-1])
        validated_params = core.validate_ir(function)
        vector = tuple(_evaluate_validated(function, {'x': vx, 'y': vy}, validated_params) for vx, vy in cases)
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
            rules.append({'before':_ir_to_dict(expression),'after':_ir_to_dict(incumbent),
                          'proofs':dict(zip((p.language for p in profiles),proofs))})
            if len(rules) == max_rules:
                break
        elif refinement_budget:
            for profile, proof in zip(profiles, proofs, strict=True):
                if proof['status'] != 'counterexample' or not refinement_budget:
                    continue
                result = refine(expression, incumbent, parameters, profile, budget=refinement_budget)
                refinement_budget -= result['queries']
                if result['rules']:
                    restricted.append({'before': _ir_to_dict(expression), 'after': _ir_to_dict(incumbent),
                                       'profile': profile.describe(), **result})
    return {'status':'SYNTHESIZED','expressions':len(expressions),'sample_count':len(cases),
            'profiles':[p.language for p in profiles],'rules':rules,'restricted_rules': restricted}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py synthesize-rules')
    parser.add_argument('output',type=Path)
    parser.add_argument('--width',type=int,choices=(8,16,32,64),default=32)
    parser.add_argument('--refinement-budget', type=int, default=12)
    args = parser.parse_args(argv)
    if not 0 <= args.refinement_budget <= 64:
        parser.error('--refinement-budget must be between 0 and 64')
    report = synthesize(args.width, refinement_budget=args.refinement_budget)
    write_new_file(args.output,json_bytes(report))
    return int(report['status'] != 'SYNTHESIZED')
