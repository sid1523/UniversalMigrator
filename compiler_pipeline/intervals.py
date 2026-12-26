"""Conservative interval fixed point over the scalar SSA graph.

Uses Cooper-Harvey-Kennedy RPO ordering, pre-indexed branch guards, and
SSA def-use worklist chaotic iteration with threshold widening.
"""
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from compiler_pipeline.mir import validate
import compiler_pipeline.native.semantic_core as core
from universal_migrator.graph import reverse_postorder


_BOUNDS_CACHE = {
    f'{s}{w}': (-(1 << (w - 1)), (1 << (w - 1)) - 1) if s == 'i' else (0, (1 << w) - 1)
    for s in 'iu' for w in (8, 16, 32, 64, 128)
}
_SWAP_OP = {'lt': 'gt', 'le': 'ge', 'gt': 'lt', 'ge': 'le', 'eq': 'eq', 'ne': 'ne'}
_NEG_OP = {'lt': 'ge', 'le': 'gt', 'gt': 'le', 'ge': 'lt', 'eq': 'ne', 'ne': 'eq'}


def type_bounds(name):
    bounds = _BOUNDS_CACHE.get(name)
    if bounds is not None:
        return bounds
    t = core.IntegerType(int(name[1:]), name[0] == 'i')
    return t.lo, t.hi


def join(xs):
    lo = xs[0][0]
    hi = xs[0][1]
    for a, b in xs[1:]:
        if a < lo:
            lo = a
        if b > hi:
            hi = b
    return lo, hi


def branch_constraints(blocks):
    """A condition applies along single-predecessor paths until the next join."""
    constraints = {}
    for label in blocks:
        seen = {label}
        guards = []
        child = label
        while len(blocks[child]['predecessors']) == 1:
            parent, = blocks[child]['predecessors']
            if parent in seen:
                break
            seen.add(parent)
            term = blocks[parent]['terminator']
            data = term['expression']
            if term['kind'] == 'branch' and not data['calls'] and term['targets'].count(child) == 1:
                expr = data['core']
                if expr['op'] in core.CMP:
                    left, right = expr['args']
                    op = expr['op']
                    if left['op'] == 'literal' and right['op'] == 'parameter':
                        left, right = right, left
                        op = _SWAP_OP[op]
                    if left['op'] == 'parameter' and right['op'] == 'literal':
                        guards.append((term['uses'][left['value']], op, right['value'], term['targets'][0] == child))
            child = parent
        constraints[label] = guards
    return constraints


def _refined(interval, op, value, truth):
    lo, hi = interval
    if not truth:
        op = _NEG_OP[op]
    if op == 'lt':
        if value - 1 < hi:
            hi = value - 1
    elif op == 'le':
        if value < hi:
            hi = value
    elif op == 'gt':
        if value + 1 > lo:
            lo = value + 1
    elif op == 'ge':
        if value > lo:
            lo = value
    elif op == 'eq':
        if value > lo:
            lo = value
        if value < hi:
            hi = value
    elif op == 'ne':
        if lo == value:
            lo += 1
        if hi == value:
            hi -= 1
    return (lo, hi) if lo <= hi else None


def analyze(mir, *, _validate=True):
    if _validate:
        validate(mir, return_dom=False)
    declared_bounds = mir.get('parameter_bounds', {})
    ranges = {
        p: tuple(declared_bounds[p]) if p in declared_bounds else type_bounds(t)
        for p, t in mir['parameters'].items()
    }
    blocks = mir['blocks']
    guards_raw = branch_constraints(blocks)
    # Pre-index guards by (label, ssa_var) for O(1) lookup inside evaluation.
    guards_by_var = {}
    for label, g_list in guards_raw.items():
        if g_list:
            by_v = defaultdict(list)
            for variable, op, value, truth in g_list:
                by_v[variable].append((op, value, truth))
            guards_by_var[label] = dict(by_v)

    literals = set()
    for block in blocks.values():
        for row in block['operations']:
            expr_data = row['expression']
            if expr_data:
                todo = [expr_data['core']]
                while todo:
                    node = todo.pop()
                    if node['op'] == 'literal':
                        val = node['value']
                        literals.add(val - 1)
                        literals.add(val)
                        literals.add(val + 1)
                    args = node['args']
                    if args:
                        todo.extend(args)
        expr_data = block['terminator']['expression']
        if expr_data:
            todo = [expr_data['core']]
            while todo:
                node = todo.pop()
                if node['op'] == 'literal':
                    val = node['value']
                    literals.add(val - 1)
                    literals.add(val)
                    literals.add(val + 1)
                args = node['args']
                if args:
                    todo.extend(args)

    thresholds = {}
    updates = {}

    def bound(label, name):
        interval = ranges.get(name)
        if interval is None:
            return None
        by_v = guards_by_var.get(label)
        if by_v is not None:
            g_list = by_v.get(name)
            if g_list is not None:
                for op, value, truth in g_list:
                    interval = _refined(interval, op, value, truth)
                    if interval is None:
                        return None
        return interval

    def expr(node, env, slots):
        op = node['op']
        if op == 'literal':
            v = node['value']
            return v, v
        if op == 'parameter':
            v = node['value']
            return slots[v] if v in slots else env.get(v)
        if op == 'let':
            initializer, body = node['args']
            init_b = expr(initializer, env, slots)
            if init_b is None:
                return None
            return expr(body, {**env, node['value']: init_b}, slots)
        args = []
        for a in node['args']:
            r = expr(a, env, slots)
            if r is None:
                return None
            args.append(r)
        if op in core.CMP:
            return (0, 1)
        if op == 'select':
            a1, a2 = args[1], args[2]
            return (a1[0] if a1[0] < a2[0] else a2[0]), (a1[1] if a1[1] > a2[1] else a2[1])
        if op == 'sequence':
            return args[1]
        full = type_bounds(node['type'])
        if op in ('add', 'sub', 'mul'):
            a, b = core._range(op, args[0], args[1])
            return (a, b) if full[0] <= a <= b <= full[1] else full
        if op in ('div', 'rem'):
            x, y = args
            if y[0] <= 0 <= y[1] or (full[0] < 0 and x[0] == full[0] and y[0] <= -1 <= y[1]):
                return full
            if op == 'div':
                v0 = core._raw('div', x[0], y[0])
                v1 = core._raw('div', x[0], y[1])
                v2 = core._raw('div', x[1], y[0])
                v3 = core._raw('div', x[1], y[1])
                return min(v0, v1, v2, v3), max(v0, v1, v2, v3)
            magnitude = min(max(abs(x[0]), abs(x[1])), max(abs(y[0]), abs(y[1])) - 1)
            return (-magnitude if x[0] < 0 else 0, magnitude if x[1] > 0 else 0)
        if op in core.BIT and full[0] == 0:
            x, y = args
            if op == 'and':
                return 0, min(x[1], y[1])
            return 0, (1 << max(x[1], y[1]).bit_length()) - 1
        if op == 'cast':
            a0 = args[0]
            return a0 if full[0] <= a0[0] <= a0[1] <= full[1] else full
        return full

    def eval_op(label, op):
        data = op['expression']
        by_v = guards_by_var.get(label)
        uses = op['uses']
        if not uses:
            env = {}
        elif by_v is None:
            env = {n: ranges.get(v) for n, v in uses.items()}
        else:
            env = {}
            for n, v in uses.items():
                interval = ranges.get(v)
                if interval is not None:
                    g_list = by_v.get(v)
                    if g_list is not None:
                        for gop, gval, gtruth in g_list:
                            interval = _refined(interval, gop, gval, gtruth)
                            if interval is None:
                                break
                env[n] = interval
        calls = data['calls']
        slots = {c['slot']: type_bounds(c['type']) for c in calls} if calls else {}
        return expr(data['core'], env, slots)

    def update(name, interval, typ):
        if interval is None:
            return False
        old = ranges.get(name)
        if old is None:
            new = interval
        else:
            lo = old[0] if old[0] <= interval[0] else interval[0]
            hi = old[1] if old[1] >= interval[1] else interval[1]
            new = (lo, hi)
        if new == old:
            return False
        count = updates.get(name, 0) + 1
        updates[name] = count
        if count >= 4 and old is not None:
            candidates = thresholds.get(typ)
            if candidates is None:
                tlo, thi = type_bounds(typ)
                candidates = sorted({tlo, thi} | {n for n in literals if tlo < n < thi})
                thresholds[typ] = candidates
            nlo = candidates[bisect_right(candidates, new[0]) - 1] if new[0] < old[0] else old[0]
            nhi = candidates[bisect_left(candidates, new[1])] if new[1] > old[1] else old[1]
            new = (nlo, nhi)
        if new == old:
            return False
        ranges[name] = new
        return True

    # Build SSA def-use dependency graph in RPO order for O(E) chaotic worklist iteration.
    rpo = reverse_postorder(mir['entry'], lambda b: blocks[b]['terminator']['targets'])
    nodes = []  # (is_phi, label, item)
    users = defaultdict(list)

    for label in rpo:
        block = blocks[label]
        for phi in block['phis']:
            idx = len(nodes)
            nodes.append((True, label, phi))
            for v in phi['inputs'].values():
                users[v].append(idx)
        for op in block['operations']:
            idx = len(nodes)
            nodes.append((False, label, op))
            for v in op['uses'].values():
                users[v].append(idx)

    total_nodes = len(nodes)
    limit = (4 + len(literals)) * (1 + total_nodes)

    # Wave-based SSA def-use worklist: wave 1 visits all nodes in RPO; subsequent waves
    # visit ONLY nodes whose SSA operands actually changed.
    current_wave = deque(range(total_nodes))
    next_wave_set = set()
    next_wave = deque()
    iterations = 0

    while current_wave and iterations <= limit:
        iterations += 1
        changed = False
        while current_wave:
            idx = current_wave.popleft()
            is_phi, label, item = nodes[idx]
            if is_phi:
                known = [r for pred, v in item['inputs'].items() if (r := bound(pred, v)) is not None]
                did_change = update(item['id'], join(known) if known else None, item['type'])
            else:
                did_change = update(item['id'], eval_op(label, item), item['type'])
            if did_change:
                changed = True
                for dep in users.get(item['id'], ()):
                    if dep not in next_wave_set:
                        next_wave_set.add(dep)
                        next_wave.append(dep)
        if not changed:
            return {
                'status': 'FIXPOINT',
                'ranges': {k: list(v) for k, v in ranges.items()},
                'iterations': iterations,
                'authorization': False,
            }
        current_wave = next_wave
        next_wave = deque()
        next_wave_set.clear()

    if not current_wave:
        return {
            'status': 'FIXPOINT',
            'ranges': {k: list(v) for k, v in ranges.items()},
            'iterations': iterations + 1,
            'authorization': False,
        }
    return {'status': 'LIMIT_REACHED', 'authorization': False}
