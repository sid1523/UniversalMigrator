"""Bounded typed e-graph with congruence rebuilding and cost extraction.

Rules are candidate generators, not semantic axioms. The caller must validate
extracted expressions against the original under the exact semantic profile.
"""
from dataclasses import dataclass, replace
import semantic_core as core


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

    def canonical(self,node):
        return replace(node,children=tuple(self.find(x) for x in node.children))

    def add_node(self,node,span=None):
        node=self.canonical(node)
        for i,(other,_) in enumerate(self.entries):
            if self.canonical(other)==node:
                return self.find(i)
        i=len(self.entries);self.entries.append((node,span));self.parent.append(i)
        return i

    def union(self,a,b):
        a,b=self.find(a),self.find(b)
        if a==b:return False
        if self.entries[a][0].type!=self.entries[b][0].type:
            raise ValueError('e-class type mismatch')
        low,high=sorted((a,b));self.parent[high]=low
        return True

    def rebuild(self):
        changed=True
        while changed:
            changed=False;seen={}
            for i,(node,_) in enumerate(self.entries):
                key=self.canonical(node)
                if key in seen: changed |= self.union(i,seen[key])
                else: seen[key]=i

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
                def has(c,n):return n in literals.get(c,set())
                targets=[]
                if node.kind in ('add','or','xor'):
                    if has(a,0):targets.append(b)
                    if has(b,0):targets.append(a)
                if node.kind=='sub' and has(b,0):targets.append(a)
                if node.kind=='mul':
                    if has(a,1):targets.append(b)
                    if has(b,1):targets.append(a)
                if node.kind in ('sub','xor') and a==b and len(self.entries)<max_nodes:
                    targets.append(self.add_node(Node('literal',node.type,0,None,()),span))
                for target in targets:changed |= self.union(i,target)
                # Congruence closure makes child substitutions implicit. Add a
                # bounded commuted form to each commutative arithmetic class.
                if node.kind in ('add','mul','and','or','xor') and a!=b and len(self.entries)<max_nodes:
                    before=len(self.entries)
                    j=self.add_node(replace(node,children=(b,a)),span)
                    changed |= self.union(i,j) or len(self.entries)!=before
            if not changed:
                self.rebuild();return iteration+1
        self.rebuild();return rounds

    def extract(self):
        # Positive unit costs ensure cycles introduced by union cannot win.
        best={}
        for _ in range(len(self.entries)+1):
            changed=False
            for i,(raw,span) in enumerate(self.entries):
                node=self.canonical(raw);root=self.find(i)
                if any(c not in best for c in node.children):continue
                cost=1+sum(best[c][0] for c in node.children)
                if cost>256 or (root in best and cost>best[root][0]):continue
                children=tuple(best[c][2] for c in node.children)
                expr=core.Expr(node.kind,node.type,children,node.value,span,node.semantics)
                key=(cost,core.semantic_digest(expr))
                if root not in best or key<best[root][:2]:
                    best[root]=(*key,expr);changed=True
            if not changed:break
        return best[self.find(self.root)][2]

    @property
    def class_count(self):return len({self.find(i) for i in range(len(self.parent))})
