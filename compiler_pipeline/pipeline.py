"""Deterministic pass dependencies and run-scoped analysis caching."""
from dataclasses import dataclass
import semantic_core as core
from compiler_pipeline import mir, intervals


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

    def require(self, name, program):
        key = (name, core.semantic_digest(program))
        if key in self.cache:
            return self.cache[key]
        if key in self.active:
            raise ValueError('cyclic pass dependency')
        self.active.add(key)
        try:
            p = self.passes[name]
            dependencies = {d: self.require(d, program) for d in p.dependencies}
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


def analyze(program):
    manager = PassManager((Pass('mir', (), lambda p, _: mir.summarize(p)),
                           Pass('dependencies', ('mir',), dependency_graph),
                           Pass('intervals', ('mir',), lambda p,d: {n: intervals.analyze(f) for n,f in d['mir']['functions'].items()})))
    graph = manager.require('dependencies', program)
    report = manager.require('mir', program)
    ranges = manager.require('intervals', program)
    return {'intervals': ranges, 'mir': report, 'dependencies': graph, 'passes': manager.executed,
            'hir_digest': core.semantic_digest(program), 'mir_digest': core.digest(report), 'role': 'validated analysis sidecar; structured HIR remains emission input'}
