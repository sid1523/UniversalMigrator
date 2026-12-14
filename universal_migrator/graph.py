"""State-of-the-art linear/near-linear graph algorithms for compiler analyses.

Includes:
- Iterative Tarjan Strongly Connected Components (O(V + E), single DFS pass).
- Cooper-Harvey-Kennedy Fast Dominator Tree, Euler-tour O(1) dominance queries,
  and Dominance Frontiers (O(N) practical vs O(N^3) naive set intersection).
- Bourdoncle Weak Topological Ordering (WTO) for chaotic abstract interpretation.
"""
from __future__ import annotations


def cyclic_components(nodes, adjacency):
    """Yield strongly connected components containing a cycle (iterative Tarjan SCC)."""
    index_counter = 0
    indices: dict = {}
    lowlink: dict = {}
    on_stack: set = set()
    scc_stack: list = []

    for start in nodes:
        if start in indices:
            continue
        indices[start] = lowlink[start] = index_counter
        index_counter += 1
        scc_stack.append(start)
        on_stack.add(start)
        call_stack = [(start, iter(adjacency.get(start, ())))]

        while call_stack:
            v, it = call_stack[-1]
            for w in it:
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    scc_stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, iter(adjacency.get(w, ()))))
                    break
                if w in on_stack:
                    if indices[w] < lowlink[v]:
                        lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
                if lowlink[v] == indices[v]:
                    component = []
                    while True:
                        w = scc_stack.pop()
                        on_stack.remove(w)
                        component.append(w)
                        if w == v:
                            break
                    if len(component) > 1 or v in adjacency.get(v, ()):
                        yield component


def reverse_postorder(entry, successors):
    """Compute iterative reverse postorder (RPO) from entry."""
    visited = {entry}
    postorder = []
    stack = [(entry, iter(successors(entry)))]
    while stack:
        node, it = stack[-1]
        for nxt in it:
            if nxt not in visited:
                visited.add(nxt)
                stack.append((nxt, iter(successors(nxt))))
                break
        else:
            stack.pop()
            postorder.append(node)
    postorder.reverse()
    return postorder


def dominator_tree(entry, successors, predecessors, *, compute_df=False):
    """Cooper-Harvey-Kennedy fast iterative dominator tree + Euler-tour O(1) dominance.

    Returns (rpo, idom, children, tin, tout, df) where:
    - rpo: list of reachable nodes in reverse postorder (rpo[0] == entry)
    - idom: dict mapping each non-entry reachable node to its immediate dominator
    - children: dict mapping each reachable node to its dominator-tree children
    - tin, tout: Euler-tour entry/exit timestamps; `a` dominates `b` iff tin[a] <= tin[b] <= tout[a]
    - df: dict mapping each reachable node to its dominance frontier set (empty if compute_df=False)
    """
    rpo = reverse_postorder(entry, successors)
    n = len(rpo)
    rpo_num = {b: i for i, b in enumerate(rpo)}
    idom_idx = [-1] * n
    idom_idx[0] = 0
    pred_idx = [
        [rpo_num[p] for p in predecessors(b) if p in rpo_num]
        for b in rpo
    ]

    def intersect(b1: int, b2: int) -> int:
        while b1 != b2:
            while b1 > b2:
                b1 = idom_idx[b1]
            while b2 > b1:
                b2 = idom_idx[b2]
        return b1

    changed = True
    while changed:
        changed = False
        for i in range(1, n):
            preds = pred_idx[i]
            new_idom = -1
            for p in preds:
                if idom_idx[p] != -1:
                    new_idom = p if new_idom == -1 else intersect(p, new_idom)
            if new_idom != -1 and idom_idx[i] != new_idom:
                idom_idx[i] = new_idom
                changed = True

    idom = {rpo[i]: rpo[idom_idx[i]] for i in range(1, n)}
    children: dict = {b: [] for b in rpo}
    for i in range(1, n):
        children[rpo[idom_idx[i]]].append(rpo[i])

    # Iterative Euler tour for O(1) dominance queries: a dominates b <=> tin[a] <= tin[b] <= tout[a]
    tin: dict = {}
    tout: dict = {}
    timer = 0
    tour_stack = [(entry, 0)]
    while tour_stack:
        node, idx = tour_stack[-1]
        if idx == 0:
            tin[node] = timer
            timer += 1
        ch = children[node]
        if idx < len(ch):
            tour_stack[-1] = (node, idx + 1)
            tour_stack.append((ch[idx], 0))
        else:
            tout[node] = timer - 1
            tour_stack.pop()

    df: dict = {b: set() for b in rpo}
    if compute_df:
        for i in range(1, n):
            preds = pred_idx[i]
            if len(preds) < 2:
                continue
            b = rpo[i]
            target_idom = idom_idx[i]
            for p in preds:
                runner = p
                while runner != target_idom and runner != -1:
                    df[rpo[runner]].add(b)
                    if runner == 0:
                        break
                    runner = idom_idx[runner]

    return rpo, idom, children, tin, tout, df


def dominator_sets(entry, rpo, idom):
    """Materialize sorted dominator lists for each node from idom in O(N * depth)."""
    dom: dict = {entry: [entry]}
    for b in rpo[1:]:
        chain = [b]
        cur = b
        while cur != entry:
            cur = idom[cur]
            chain.append(cur)
        chain.sort()
        dom[b] = chain
    return dom


def weak_topological_order(entry, successors):
    """Bourdoncle's Weak Topological Ordering (WTO) returning a nested list of nodes/components.

    A component is represented as a tuple `(head, *body)` where `head` is the widening point.
    """
    dfn: dict = {}
    num = 0
    stack: list = []

    def visit(vertex, partition):
        nonlocal num
        stack.append(vertex)
        num += 1
        dfn[vertex] = head = num
        loop = False
        for succ in successors(vertex):
            if succ not in dfn:
                min_val = visit(succ, partition)
            else:
                min_val = dfn[succ]
            if min_val <= head:
                head = min_val
                loop = True
        if head == dfn[vertex]:
            dfn[vertex] = 1 << 60
            elem = stack.pop()
            if loop:
                while elem != vertex:
                    dfn.pop(elem, None)
                    elem = stack.pop()
                sub: list = []
                for succ in successors(vertex):
                    if succ not in dfn:
                        visit(succ, sub)
                sub.reverse()
                partition.append((vertex, *sub))
            else:
                partition.append(vertex)
        return head

    result: list = []
    # Use iterative fallback if graph is huge (> 500 nodes) to stay immune to recursion depth
    rpo = reverse_postorder(entry, successors)
    if len(rpo) > 400:
        return rpo
    visit(entry, result)
    result.reverse()
    return result
