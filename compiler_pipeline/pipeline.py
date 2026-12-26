"""Deterministic pass dependencies and run-scoped analysis caching."""
from dataclasses import dataclass

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline import intervals, mir


@dataclass(frozen=True)
class Pass:
    name: str
    dependencies: tuple
    run: object


class PassManager:
    def __init__(self, passes):
        passes = tuple(passes)
        self.passes = {p.name: p for p in passes}
        if len(self.passes) != len(passes):
            raise ValueError('duplicate pass')
        self.cache = {}
        self.active = set()
        self.executed = []

    def require(self, name, program, *, _digest=None):
        program_digest = _digest if _digest is not None else core.semantic_digest(program)
        key = (name, program_digest)
        if key in self.cache:
            return self.cache[key]
        if key in self.active:
            raise ValueError('cyclic pass dependency')
        self.active.add(key)
        try:
            p = self.passes[name]
            dependencies = {d: self.require(d, program, _digest=program_digest) for d in p.dependencies}
            self.cache[key] = p.run(program, dependencies)
            self.executed.append(name)
            return self.cache[key]
        finally:
            self.active.remove(key)


def dependency_graph(program, deps):
    graph = deps['mir']['call_graph']
    fingerprints = {f.name: core.semantic_digest(f) for f in program.functions}
    return {'fingerprints': fingerprints, 'calls': graph}


def invalidated(previous, current):
    old, new = previous['fingerprints'], current['fingerprints']
    changed = {n for n in old.keys() | new.keys() if old.get(n) != new.get(n)}
    callers = {}
    for snapshot in (previous, current):
        for caller, edges in snapshot['calls'].items():
            for callee in edges:
                callers.setdefault(callee, set()).add(caller)
    pending = list(changed)
    while pending:
        callee = pending.pop()
        for caller in callers.get(callee, ()):
            if caller not in changed:
                changed.add(caller)
                pending.append(caller)
    return sorted(changed)


def analyze(program, *, loop_blocks=None, include_lir=False):
    program_digest = core.semantic_digest(program)
    passes = [
        Pass('mir', (), lambda p, _: mir.summarize(p, loop_blocks=loop_blocks)),
        Pass('dependencies', ('mir',), dependency_graph),
        Pass('intervals', ('mir',), lambda p, d: {n: intervals.analyze(f, _validate=False) for n, f in d['mir']['functions'].items()}),
    ]
    if include_lir:
        from compiler_pipeline import lir, memory_model

        passes.append(Pass('mir_v2', (), lambda p, _: mir.summarize_v2(p, loop_blocks=loop_blocks)))
        passes.append(Pass('lir', ('mir_v2',), lambda p, d: lir.from_scalar_mir(d['mir_v2'])))
        passes.append(Pass('memory', ('lir',), lambda p, d: {
            n: memory_model.analyze_lir_memory(fn) for n, fn in d['lir']['functions'].items()
        }))
    manager = PassManager(tuple(passes))
    graph = manager.require('dependencies', program, _digest=program_digest)
    report = manager.require('mir', program, _digest=program_digest)
    ranges = manager.require('intervals', program, _digest=program_digest)
    result = {
        'intervals': ranges, 'mir': report, 'dependencies': graph, 'passes': manager.executed,
        'hir_digest': program_digest, 'mir_digest': core.digest(report),
        'role': 'validated control flow, call graph and intervals for structured native emission',
    }
    if include_lir:
        mir_v2 = manager.require('mir_v2', program, _digest=program_digest)
        lir_mod = manager.require('lir', program, _digest=program_digest)
        mem = manager.require('memory', program, _digest=program_digest)
        result['mir_v2'] = mir_v2
        result['lir'] = lir_mod
        result['lir_digest'] = lir_mod['semantic_digest']
        result['memory'] = mem
    return result
