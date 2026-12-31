"""Versioned, JSON-friendly repository graph. Evidence is not a semantic proof."""
import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass, field
from operator import attrgetter

from universal_migrator.graph import cyclic_components

SCHEMA = 'repository-intelligence-v1'
STAGES = ('discovery', 'dependency_resolution', 'parsing', 'symbol_resolution',
          'semantic_lowering', 'code_generation', 'dependency_reconstruction',
          'compilation', 'linking', 'execution', 'original_tests', 'behavioral_equivalence')

@dataclass(frozen=True, order=True, slots=True)
class Edge:
    source: str
    target: str
    kind: str
    evidence: str = ''

@dataclass(frozen=True, order=True, slots=True)
class Diagnostic:
    owner: str
    code: str
    detail: str

# The field order is part of the canonical graph and plan fingerprints.
EDGE_ORDER = attrgetter('source', 'target', 'kind', 'evidence')
DIAGNOSTIC_ORDER = attrgetter('owner', 'code', 'detail')
_CYCLE_KINDS = frozenset((
    'imports', 'includes', 'depends', 'module', 'links',
    'project-reference', 'requirements-include', 'lock-candidate', 'lock-version-candidate',
))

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
        return sorted(sorted(group) for group in cyclic_components(self.nodes, self.adjacency(kinds)))

    def report(self):
        result = {'schema': SCHEMA, 'nodes': dict(sorted(self.nodes.items())),
                  'edges': [{'source': e.source, 'target': e.target, 'kind': e.kind, 'evidence': e.evidence}
                            for e in sorted(self.edges, key=EDGE_ORDER)],
                  'diagnostics': [{'owner': d.owner, 'code': d.code, 'detail': d.detail}
                                  for d in sorted(self.diagnostics, key=DIAGNOSTIC_ORDER)],
                  'cycles': self.scc(_CYCLE_KINDS)}
        result['digest'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return result
