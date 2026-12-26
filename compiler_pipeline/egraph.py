"""Bounded typed e-graph with congruence rebuilding and worklist bottom-up extraction.

Uses slotted e-nodes, indexed pattern matching, and priority-queue bottom-up
extraction waking only parent e-nodes (O(E log V) vs O(V*E) Bellman-Ford).
Rules are candidate generators, not semantic axioms. The caller must validate
extracted expressions against the original under the exact semantic profile.
"""
from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush

import compiler_pipeline.native.semantic_core as core

IDENTITIES = {'add': (0, True), 'or': (0, True), 'xor': (0, True),
              'sub': (0, False), 'mul': (1, True)}
COMMUTATIVE = frozenset(('add', 'mul', 'and', 'or', 'xor'))
ASSOCIATIVE = frozenset(('add', 'mul', 'and', 'or', 'xor'))
IDEMPOTENT = frozenset(('and', 'or'))
ABSORB_ZERO = frozenset(('mul', 'and'))
SELF_ZERO = frozenset(('sub', 'xor'))


def _wrap_literal(typ, value):
    mask = (1 << typ.width) - 1
    bits = value & mask
    return bits - (1 << typ.width) if typ.signed and bits >= (1 << (typ.width - 1)) else bits


def _fold_binary(kind, typ, a, b, semantics=None):
    if kind in ('add', 'sub', 'mul'):
        raw = a + b if kind == 'add' else a - b if kind == 'sub' else a * b
        if semantics is not None:
            mode = semantics.overflow
            if mode == core.OverflowMode.SATURATING:
                return min(typ.hi, max(typ.lo, raw))
            if mode != core.OverflowMode.WRAPPING:
                return raw if typ.lo <= raw <= typ.hi else None
        return _wrap_literal(typ, raw)
    mask = (1 << typ.width) - 1
    ua, ub = a & mask, b & mask
    if kind == 'and':
        return _wrap_literal(typ, ua & ub)
    if kind == 'or':
        return _wrap_literal(typ, ua | ub)
    if kind == 'xor':
        return _wrap_literal(typ, ua ^ ub)
    return None


def _parse_type(raw):
    if isinstance(raw, core.IntegerType):
        return raw
    if isinstance(raw, str) and len(raw) >= 2 and raw[0] in ('i', 'u') and raw[1:].isdigit():
        return core.IntegerType(int(raw[1:]), raw[0] == 'i')
    return core.IntegerType(raw['width'], raw['signed'])


def _expr_from_dict(data):
    typ = _parse_type(data['type'])
    args = tuple(_expr_from_dict(arg) for arg in data.get('args', ()))
    return core.Expr(data['kind'], typ, args, data.get('value'))


def load_ruler_rules(report):
    """Convert proven ruler.synthesize() report entries into typed pattern rewrite pairs."""
    rules = []
    for item in report.get('rules', ()):
        if 'proofs' in item:
            proofs = item['proofs']
            if not (isinstance(proofs, dict) and proofs and all(
                    isinstance(p, dict) and p.get('status') == 'equivalent' for p in proofs.values())):
                continue
        elif 'status' in item and item['status'] not in ('equivalent', 'proven_total'):
            continue
        before = item['before'] if isinstance(item['before'], core.Expr) else _expr_from_dict(item['before'])
        after = item['after'] if isinstance(item['after'], core.Expr) else _expr_from_dict(item['after'])
        rules.append((before, after))
    return tuple(rules)


@dataclass(frozen=True, slots=True)
class Node:
    kind: str
    type: core.IntegerType
    value: object
    semantics: object
    children: tuple


class EGraph:
    def __init__(self, expression):
        self.parent = []
        self.entries = []
        self._keys = []
        self._memo = defaultdict(set)
        self._parents = defaultdict(set)
        self._dirty = set()
        self._duplicates = set()
        self.root = self.add(expression)

    def find(self, i):
        parent = self.parent
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def add(self, expression):
        children = tuple(self.add(x) for x in expression.args)
        return self.add_node(Node(expression.kind, expression.type, expression.value,
                                  expression.semantics, children), expression.span)

    def canonical(self, node):
        old_children = node.children
        nch = len(old_children)
        if not nch:
            return node
        find = self.find
        if nch == 1:
            c0 = find(old_children[0])
            if c0 == old_children[0]:
                return node
            return Node(node.kind, node.type, node.value, node.semantics, (c0,))
        if nch == 2:
            c0 = find(old_children[0])
            c1 = find(old_children[1])
            if c0 == old_children[0] and c1 == old_children[1]:
                return node
            return Node(node.kind, node.type, node.value, node.semantics, (c0, c1))
        new_children = tuple(find(child) for child in old_children)
        if new_children == old_children:
            return node
        return Node(node.kind, node.type, node.value, node.semantics, new_children)

    def _reindex(self):
        if not self._dirty:
            return
        memo = self._memo
        keys = self._keys
        duplicates = self._duplicates
        for i in self._dirty:
            old = keys[i]
            key = self.canonical(old)
            if key == old:
                continue
            bucket = memo[old]
            bucket.remove(i)
            if len(bucket) < 2:
                duplicates.discard(old)
            if not bucket:
                del memo[old]
            bucket = memo[key]
            bucket.add(i)
            if len(bucket) > 1:
                duplicates.add(key)
            keys[i] = key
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

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b:
            return False
        if self.entries[a][0].type != self.entries[b][0].type:
            raise ValueError('e-class type mismatch')
        if a < b:
            low, high = a, b
        else:
            low, high = b, a
        self.parent[high] = low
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

    def _match_pattern(self, pattern, class_id, subst, by_class):
        root = self.find(class_id)
        if pattern.kind == 'parameter':
            existing = subst.get(pattern.value)
            if existing is not None:
                return [subst] if existing == root else []
            if self.entries[root][0].type != pattern.type:
                return []
            return [{**subst, pattern.value: root}]
        results = []
        p_kind = pattern.kind
        p_type = pattern.type
        p_sem = pattern.semantics
        p_arity = len(pattern.args)
        for idx in by_class.get(root, ()):
            node = self._keys[idx]
            if (node.kind != p_kind or node.type != p_type
                    or node.semantics != p_sem or len(node.children) != p_arity):
                continue
            if p_kind == 'literal' and node.value != pattern.value:
                continue
            matches = [subst]
            for sub_pat, child_id in zip(pattern.args, node.children):
                next_matches = []
                for env in matches:
                    next_matches.extend(self._match_pattern(sub_pat, child_id, env, by_class))
                matches = next_matches
                if not matches:
                    break
            results.extend(matches)
        return results

    def _instantiate_pattern(self, pattern, subst, span):
        if pattern.kind == 'parameter':
            return subst[pattern.value]
        children = tuple(self._instantiate_pattern(arg, subst, span) for arg in pattern.args)
        return self.add_node(Node(pattern.kind, pattern.type, pattern.value, pattern.semantics, children), span)

    def saturate(self, *, extra_nodes=32, rounds=16, extra_rules=()):
        max_nodes = len(self.entries) + extra_nodes
        for iteration in range(rounds):
            self.rebuild()
            literals = {}
            by_class = defaultdict(list)
            by_kind_type = defaultdict(set)
            for i, (node, _) in enumerate(self.entries):
                root = self.find(i)
                by_class[root].append(i)
                if node.kind == 'literal':
                    literals.setdefault(root, set()).add(node.value)
                elif extra_rules:
                    by_kind_type[(node.kind, node.type)].add(root)
            changed = False
            n_snapshot = len(self.entries)
            for i in range(n_snapshot):
                span = self.entries[i][1]
                node = self._keys[i]
                if len(node.children) != 2:
                    continue
                a, b = self.find(node.children[0]), self.find(node.children[1])
                kind = node.kind
                is_saturating = node.semantics is not None and node.semantics.overflow == core.OverflowMode.SATURATING
                targets = []
                identity = IDENTITIES.get(kind)
                if identity is not None:
                    literal, symmetric = identity
                    if literal in literals.get(b, ()):
                        targets.append(a)
                    if symmetric and literal in literals.get(a, ()):
                        targets.append(b)
                if kind in IDEMPOTENT and a == b:
                    targets.append(a)
                if kind in ABSORB_ZERO and (0 in literals.get(a, ()) or 0 in literals.get(b, ())) and len(self.entries) < max_nodes:
                    targets.append(self.add_node(Node('literal', node.type, 0, None, ()), span))
                if kind in SELF_ZERO and a == b and len(self.entries) < max_nodes:
                    targets.append(self.add_node(Node('literal', node.type, 0, None, ()), span))
                if a in literals and b in literals and len(self.entries) < max_nodes:
                    folded = _fold_binary(kind, node.type, min(literals[a]), min(literals[b]), node.semantics)
                    if folded is not None:
                        targets.append(self.add_node(Node('literal', node.type, folded, None, ()), span))
                for target in targets:
                    changed |= self.union(i, target)
                if kind in COMMUTATIVE and a != b and len(self.entries) < max_nodes:
                    cand = Node(kind, node.type, node.value, node.semantics, (b, a))
                    bucket = self._memo.get(cand) if not self._dirty else None
                    if bucket:
                        rep = next(iter(bucket)) if len(bucket) == 1 else min(bucket)
                        j = self.find(rep)
                        if j != self.find(i):
                            changed |= self.union(i, j)
                    else:
                        before = len(self.entries)
                        j = self.add_node(cand, span)
                        changed |= self.union(i, j) or len(self.entries) != before
                if kind in ASSOCIATIVE and not is_saturating and len(self.entries) + 2 <= max_nodes:
                    for left_idx in by_class.get(a, ()):
                        left_node = self._keys[left_idx]
                        if (left_node.kind == kind and left_node.type == node.type
                                and left_node.semantics == node.semantics and len(left_node.children) == 2):
                            x, y = self.find(left_node.children[0]), self.find(left_node.children[1])
                            before = len(self.entries)
                            inner = self.add_node(Node(kind, node.type, node.value, node.semantics, (y, b)), span)
                            outer = self.add_node(Node(kind, node.type, node.value, node.semantics, (x, inner)), span)
                            changed |= self.union(i, outer) or len(self.entries) != before
                            if len(self.entries) + 2 > max_nodes:
                                break
            if extra_rules and len(self.entries) < max_nodes:
                self._reindex()
                for before_pat, after_pat in extra_rules:
                    candidate_roots = (
                        sorted(by_class)
                        if before_pat.kind == 'parameter'
                        else sorted(by_kind_type.get((before_pat.kind, before_pat.type), ()))
                    )
                    for root in candidate_roots:
                        if len(self.entries) >= max_nodes:
                            break
                        for subst in self._match_pattern(before_pat, root, {}, by_class):
                            if len(self.entries) >= max_nodes:
                                break
                            before_len = len(self.entries)
                            rhs_id = self._instantiate_pattern(after_pat, subst, None)
                            changed |= self.union(root, rhs_id) or len(self.entries) != before_len
            if not changed:
                self.rebuild()
                return iteration + 1
        self.rebuild()
        return rounds

    def extract(self, *, node_cost=None):
        """Priority-queue / worklist bottom-up extraction (O(E log V))."""
        self.rebuild()
        n_entries = len(self.entries)
        weights = [node_cost(node) if node_cost else 1 for node, _ in self.entries]
        if any(type(cost) is not int or cost < 1 for cost in weights):
            raise ValueError('e-graph node costs must be positive integers')

        canon_nodes = self._keys
        find = self.find
        roots = [find(i) for i in range(n_entries)]
        parent_nodes = defaultdict(list)
        heap = []

        for i, node in enumerate(canon_nodes):
            nch = node.children
            if not nch:
                heappush(heap, (weights[i], i))
            elif len(nch) == 1:
                parent_nodes[nch[0]].append(i)
            elif len(nch) == 2:
                c0, c1 = nch
                parent_nodes[c0].append(i)
                if c1 != c0:
                    parent_nodes[c1].append(i)
            else:
                for child in set(nch):
                    parent_nodes[child].append(i)

        best = {}
        considered = {}
        digests = {}

        def cached_digest(candidate):
            key = id(candidate)
            value = digests.get(key)
            if value is None:
                value = core.semantic_digest(candidate)
                digests[key] = value
            return value

        while heap:
            est_cost, i = heappop(heap)
            node = canon_nodes[i]
            root = roots[i]
            nch = node.children
            nlen = len(nch)
            if nlen == 0:
                cost = weights[i]
                children = ()
            elif nlen == 1:
                b0 = best.get(nch[0])
                if b0 is None:
                    continue
                cost = weights[i] + b0[0]
                children = (b0[2],)
            elif nlen == 2:
                b0 = best.get(nch[0])
                if b0 is None:
                    continue
                b1 = best.get(nch[1])
                if b1 is None:
                    continue
                cost = weights[i] + b0[0] + b1[0]
                children = (b0[2], b1[2])
            else:
                if any(child not in best for child in nch):
                    continue
                cost = weights[i] + sum(best[child][0] for child in nch)
                children = tuple(best[child][2] for child in nch)
            previous = best.get(root)
            if previous is not None and (cost > previous[0] or cost == previous[0] > 256):
                continue
            old_children = considered.get(i)
            if old_children is not None and len(children) == len(old_children):
                if nlen == 0:
                    continue
                if nlen == 1 and children[0] is old_children[0]:
                    continue
                if nlen == 2 and children[0] is old_children[0] and children[1] is old_children[1]:
                    continue
                if nlen > 2 and all(a is b for a, b in zip(children, old_children)):
                    continue
            considered[i] = children
            expr = core.Expr(node.kind, node.type, children, node.value, self.entries[i][1], node.semantics)
            digest = None
            if previous is not None and cost == previous[0]:
                digest = cached_digest(expr)
                if previous[1] is None:
                    previous[1] = cached_digest(previous[2])
                if digest >= previous[1]:
                    continue
            best[root] = [cost, digest, expr]
            for parent_idx in parent_nodes.get(root, ()):
                pnode = canon_nodes[parent_idx]
                pnch = pnode.children
                pnlen = len(pnch)
                if pnlen == 1:
                    pb0 = best.get(pnch[0])
                    if pb0 is None:
                        continue
                    pcost = weights[parent_idx] + pb0[0]
                elif pnlen == 2:
                    pb0 = best.get(pnch[0])
                    if pb0 is None:
                        continue
                    pb1 = best.get(pnch[1])
                    if pb1 is None:
                        continue
                    pcost = weights[parent_idx] + pb0[0] + pb1[0]
                else:
                    if not all(ch in best for ch in pnch):
                        continue
                    pcost = weights[parent_idx] + sum(best[ch][0] for ch in pnch)
                pbest = best.get(roots[parent_idx])
                if pbest is None or pcost < pbest[0] or (pcost == pbest[0] <= 256):
                    heappush(heap, (pcost, parent_idx))

        root = best.get(self.find(self.root))
        if root is None:
            raise ValueError('e-graph root has no finite representative')
        return root[2]

    @property
    def class_count(self):
        return len({self.find(i) for i in range(len(self.parent))})
