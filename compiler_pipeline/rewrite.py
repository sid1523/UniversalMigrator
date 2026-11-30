"""Bounded typed e-graph extraction, gated by the original expression SMT model."""
from dataclasses import replace
from compiler_pipeline.smt import verify
import semantic_core as core


def size(e):
    return 1 + sum(size(a) for a in e.args)


def candidates(e):
    if len(e.args) == 2:
        a, b = e.args
        def literal(x, n): return x.kind == 'literal' and x.value == n
        if e.kind in ('add', 'or', 'xor'):
            if literal(b, 0): yield a
            if literal(a, 0): yield b
        if e.kind == 'sub' and literal(b, 0): yield a
        if e.kind == 'mul':
            if literal(b, 1): yield a
            if literal(a, 1): yield b
        if e.kind in ('sub', 'xor') and core.semantic_digest(a) == core.semantic_digest(b):
            yield core.Expr('literal', e.type, value=0, span=e.span)
    for i, arg in enumerate(e.args):
        for replacement in candidates(arg):
            yield replace(e, args=e.args[:i] + (replacement,) + e.args[i+1:])


def optimize(e, parameters, profile, *, limit=32):
    from compiler_pipeline.egraph import EGraph
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError('invalid e-graph budget')
    # Preserve prior behavior for very large expressions; avoid quadratic work.
    if size(e) > 256:
        return e, None
    graph = EGraph(e)
    rounds = graph.saturate(extra_nodes=limit)
    best = graph.extract()
    if size(best) >= size(e):
        return e, None
    evidence = verify(e, best, parameters, profile)
    evidence.update({'before': core.semantic_digest(e), 'candidate': core.semantic_digest(best),
                     'egraph_nodes': len(graph.entries), 'egraph_classes': graph.class_count,
                     'saturation_rounds': rounds, 'selected': evidence['status'] == 'equivalent'})
    return (best if evidence['selected'] else e), evidence
