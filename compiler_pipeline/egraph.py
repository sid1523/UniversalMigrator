"""Bounded typed e-graph with congruence rebuilding and cost extraction.

Rules are candidate generators, not semantic axioms. The caller must validate
extracted expressions against the original under the exact semantic profile.
"""
from collections import defaultdict
from dataclasses import dataclass, replace
import semantic_core as core

IDENTITIES = {'add': (0, True), 'or': (0, True), 'xor': (0, True),
              'sub': (0, False), 'mul': (1, True)}
COMMUTATIVE = frozenset(('add', 'mul', 'and', 'or', 'xor'))
SELF_ZERO = frozenset(('sub', 'xor'))


@dataclass(frozen=True)
class Node:
    kind: str
    type: core.IntegerType
    value: object
    semantics: object
    children: tuple


class EGraph:
    def __init__(self, expression):
        self.parent=[]
        self.entries=[]
        self._keys = []
        self._memo = defaultdict(set)
        self._parents = defaultdict(set)
        self._dirty = set()
        self._duplicates = set()
        self.root=self.add(expression)

    def find(self, i):
        while self.parent[i]!=i:
            self.parent[i]=self.parent[self.parent[i]]
            i=self.parent[i]
        return i

    def add(self, expression):
        children=tuple(self.add(x) for x in expression.args)
        return self.add_node(Node(expression.kind,expression.type,expression.value,
                                  expression.semantics,children),expression.span)

    def canonical(self, node):
        children = tuple(self.find(child) for child in node.children)
        return replace(node, children=children) if children != node.children else node

    def _reindex(self):
        # Only parents of merged classes can acquire a different canonical key.
        for i in self._dirty:
            old = self._keys[i]
            key = self.canonical(old)
            if key == old:
                continue
            bucket = self._memo[old]
            bucket.remove(i)
            if len(bucket) < 2:
                self._duplicates.discard(old)
            if not bucket:
                del self._memo[old]
            bucket = self._memo[key]
            bucket.add(i)
            if len(bucket) > 1:
                self._duplicates.add(key)
            self._keys[i] = key
        self._dirty.clear()

    def add_node(self, node, span=None):
        self._reindex()
        node = self.canonical(node)
        bucket = self._memo.get(node)
        if bucket:
            return self.find(min(bucket) if len(bucket) > 1 else next(iter(bucket)))
        i = len(self.entries)
        self.entries.append((node, span))
        self.parent.append(i)
        self._keys.append(node)
        self._memo[node].add(i)
        for child in node.children:
            self._parents[child].add(i)
        return i

    def union(self,a,b):
        a,b=self.find(a),self.find(b)
        if a==b:return False
        if self.entries[a][0].type!=self.entries[b][0].type:
            raise ValueError('e-class type mismatch')
        low,high=sorted((a,b));self.parent[high]=low
        affected = self._parents.pop(high, None)
        if affected:
            self._dirty.update(affected)
            self._parents[low].update(affected)
        return True

    def rebuild(self):
        self._reindex()
        while self._duplicates:
            duplicates = sorted(self._duplicates, key=lambda key: min(self._memo[key]))
            self._duplicates.clear()
            for key in duplicates:
                bucket = self._memo[key]
                first = min(bucket)
                for i in sorted(bucket):
                    self.union(first, i)
            self._reindex()

    def saturate(self,*,extra_nodes=32,rounds=16):
        max_nodes=len(self.entries)+extra_nodes
        for iteration in range(rounds):
            self.rebuild()
            literals={}
            for i,(node,_) in enumerate(self.entries):
                if node.kind=='literal':literals.setdefault(self.find(i),set()).add(node.value)
            changed=False
            for i,(raw,span) in enumerate(tuple(self.entries)):
                node=self.canonical(raw)
                if len(node.children)!=2:continue
                a,b=node.children
                targets=[]
                if identity := IDENTITIES.get(node.kind):
                    literal, symmetric = identity
                    if literal in literals.get(b,()): targets.append(a)
                    if symmetric and literal in literals.get(a,()): targets.append(b)
                if node.kind in SELF_ZERO and a==b and len(self.entries)<max_nodes:
                    targets.append(self.add_node(Node('literal',node.type,0,None,()),span))
                for target in targets:changed |= self.union(i,target)
                # Congruence closure makes child substitutions implicit. Add a
                # bounded commuted form to each commutative arithmetic class.
                if node.kind in COMMUTATIVE and a!=b and len(self.entries)<max_nodes:
                    before=len(self.entries)
                    j=self.add_node(replace(node,children=(b,a)),span)
                    changed |= self.union(i,j) or len(self.entries)!=before
            if not changed:
                self.rebuild();return iteration+1
        self.rebuild();return rounds

    def extract(self, *, node_cost=None):
        # Positive costs ensure cycles introduced by union cannot win.
        weights = [node_cost(node) if node_cost else 1 for node, _ in self.entries]
        if any(type(cost) is not int or cost < 1 for cost in weights):
            raise ValueError('e-graph node costs must be positive integers')
        best = {}
        considered = {}
        for _ in range(len(self.entries) + 1):
            changed = False
            for i, (raw, span) in enumerate(self.entries):
                node = self.canonical(raw)
                root = self.find(i)
                if any(child not in best for child in node.children):
                    continue
                cost = weights[i] + sum(best[child][0] for child in node.children)
                previous = best.get(root)
                if previous is not None and (cost > previous[0] or cost == previous[0] > 256):
                    continue
                children = tuple(best[child][2] for child in node.children)
                old_children = considered.get(i)
                # The incumbent can only improve. The same candidate cannot
                # win a comparison it previously lost.
                if old_children is not None and all(a is b for a, b in zip(children, old_children)):
                    continue
                considered[i] = children
                expr = core.Expr(node.kind, node.type, children, node.value, span, node.semantics)
                digest = None
                if previous is not None and cost == previous[0]:
                    digest = core.semantic_digest(expr)
                    if previous[1] is None:
                        previous[1] = core.semantic_digest(previous[2])
                    if digest >= previous[1]:
                        continue
                best[root] = [cost, digest, expr]
                changed = True
            if not changed:
                break
        root = best.get(self.find(self.root))
        if root is None:
            raise ValueError('e-graph root has no finite representative')
        return root[2]

    @property
    def class_count(self):return len({self.find(i) for i in range(len(self.parent))})
