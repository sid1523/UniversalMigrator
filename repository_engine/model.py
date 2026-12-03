"""Versioned, JSON-friendly repository graph. Evidence is not a semantic proof."""
from dataclasses import dataclass, field, asdict
from collections import defaultdict, deque
import hashlib
import json

SCHEMA = 'repository-intelligence-v1'
STAGES = ('discovery', 'dependency_resolution', 'parsing', 'symbol_resolution',
          'semantic_lowering', 'code_generation', 'dependency_reconstruction',
          'compilation', 'linking', 'execution', 'original_tests', 'behavioral_equivalence')

@dataclass(frozen=True, order=True)
class Edge:
    source: str
    target: str
    kind: str
    evidence: str = ''

@dataclass(frozen=True, order=True)
class Diagnostic:
    owner: str
    code: str
    detail: str

@dataclass
class Graph:
    nodes: dict = field(default_factory=dict)
    edges: set = field(default_factory=set)
    diagnostics: set = field(default_factory=set)

    def node(self, ident, kind, **data):
        value = {'kind': kind, **data}
        if ident in self.nodes and self.nodes[ident] != value:
            raise ValueError('conflicting graph node: ' + ident)
        self.nodes[ident] = value
        return ident

    def edge(self, source, target, kind, evidence=''):
        if source not in self.nodes or target not in self.nodes:
            raise ValueError('dangling graph edge')
        self.edges.add(Edge(source, target, kind, evidence))

    def diag(self, owner, code, detail):
        self.diagnostics.add(Diagnostic(owner, code, str(detail)))

    def adjacency(self, kinds=None):
        result = defaultdict(set)
        for e in self.edges:
            if kinds is None or e.kind in kinds:
                result[e.source].add(e.target)
        return {n: tuple(sorted(v)) for n, v in result.items()}

    def closure(self, start, kinds=None, adjacency=None, *, max_nodes=None):
        adj = self.adjacency(kinds) if adjacency is None else adjacency
        seen, queue = {start}, deque([start])
        if max_nodes is not None and max_nodes < 1:
            raise ValueError('graph closure membership limit exceeded')
        while queue:
            for neighbor in adj.get(queue.popleft(), ()):
                if neighbor not in seen:
                    seen.add(neighbor)
                    if max_nodes is not None and len(seen) > max_nodes:
                        raise ValueError('graph closure membership limit exceeded')
                    queue.append(neighbor)
        return seen

    def scc(self, kinds):
        """Iterative Kosaraju; no recursion limit for deep repositories."""
        adj = self.adjacency(kinds)
        reverse = defaultdict(list)
        for n, dests in adj.items():
            for d in dests: reverse[d].append(n)
        seen, order = set(), []
        for n in sorted(self.nodes):
            if n in seen: continue
            seen.add(n); stack = [(n, iter(adj.get(n, ())))]
            while stack:
                v, it = stack[-1]
                d = next(it, None)
                if d is None:
                    stack.pop(); order.append(v)
                elif d not in seen:
                    seen.add(d); stack.append((d, iter(adj.get(d, ()))))
        seen, groups = set(), []
        for n in reversed(order):
            if n in seen: continue
            stack, group = [n], []
            seen.add(n)
            while stack:
                v = stack.pop(); group.append(v)
                for d in reverse.get(v, ()):
                    if d not in seen: seen.add(d); stack.append(d)
            if len(group) > 1 or n in adj.get(n, ()): groups.append(sorted(group))
        return sorted(groups)

    def report(self):
        result = {'schema': SCHEMA, 'nodes': dict(sorted(self.nodes.items())),
                  'edges': [asdict(e) for e in sorted(self.edges)],
                  'diagnostics': [asdict(d) for d in sorted(self.diagnostics)],
                  'cycles': self.scc({'imports', 'includes', 'depends', 'module', 'links', 'project-reference', 'requirements-include', 'lock-candidate', 'lock-version-candidate'})}
        result['digest'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return result
