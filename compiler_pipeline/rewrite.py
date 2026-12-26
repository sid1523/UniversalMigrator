"""Bounded typed e-graph extraction, gated by the original expression SMT model."""
from compiler_pipeline.smt import verify
import compiler_pipeline.native.semantic_core as core


def size(e):
    return 1 + sum(size(a) for a in e.args)


def optimize(e, parameters, profile, *, limit=32, extra_rules=()):
    from compiler_pipeline.egraph import EGraph
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError('invalid e-graph budget')
    # Preserve prior behavior for very large expressions; avoid quadratic work.
    if size(e) > 256:
        return e, None
    graph = EGraph(e)
    rounds = graph.saturate(extra_nodes=limit, extra_rules=extra_rules)
    best = graph.extract()
    if size(best) >= size(e):
        return e, None
    evidence = verify(e, best, parameters, profile, prove_defined=True)
    evidence.update({'before': core.semantic_digest(e), 'candidate': core.semantic_digest(best),
                     'egraph_nodes': len(graph.entries), 'egraph_classes': graph.class_count,
                     'saturation_rounds': rounds, 'selected': evidence['status'] == 'equivalent'})
    return (best if evidence['selected'] else e), evidence
