"""Conservative interval fixed point over the scalar SSA graph."""
from bisect import bisect_left, bisect_right
from compiler_pipeline.mir import validate
import semantic_core as core


def type_bounds(name):
    t = core.IntegerType(int(name[1:]), name[0] == 'i')
    return t.lo, t.hi


def join(xs):
    return min(x[0] for x in xs), max(x[1] for x in xs)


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
                        op = {'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq','ne':'ne'}[op]
                    if left['op'] == 'parameter' and right['op'] == 'literal':
                        guards.append((term['uses'][left['value']], op, right['value'], term['targets'][0] == child))
            child = parent
        constraints[label] = guards
    return constraints


def _refined(interval, op, value, truth):
    lo, hi = interval
    if not truth:
        op = {'lt':'ge','le':'gt','gt':'le','ge':'lt','eq':'ne','ne':'eq'}[op]
    if op == 'lt': hi = min(hi,value-1)
    if op == 'le': hi = min(hi,value)
    if op == 'gt': lo = max(lo,value+1)
    if op == 'ge': lo = max(lo,value)
    if op == 'eq': lo, hi = max(lo,value), min(hi,value)
    if op == 'ne': lo, hi = lo + (lo == value), hi - (hi == value)
    return (lo, hi) if lo <= hi else None


def analyze(mir):
    validate(mir)
    ranges = {p: type_bounds(t) for p, t in mir['parameters'].items()}
    blocks = mir['blocks']
    guards = branch_constraints(blocks)
    literals = set()
    for block in blocks.values():
        for row in (*block['operations'], block['terminator']):
            todo = [row['expression']['core']] if row['expression'] else []
            while todo:
                node = todo.pop()
                if node['op'] == 'literal':
                    value = node['value']
                    literals.update((value-1, value, value+1))
                todo.extend(node['args'])
    thresholds = {}
    updates = {}
    def bound(label, name):
        interval = ranges.get(name)
        for variable, op, value, truth in guards[label]:
            if name == variable and interval is not None:
                interval = _refined(interval, op, value, truth)
        return interval
    def expr(node, env, slots):
        full = type_bounds(node['type'])
        op = node['op']
        if op == 'literal': return node['value'], node['value']
        if op == 'parameter': return slots.get(node['value'], env.get(node['value']))
        if op == 'let':
            initializer,body=node['args']
            bound=expr(initializer,env,slots)
            return expr(body,{**env,node['value']:bound},slots) if bound is not None else None
        args = [expr(a, env, slots) for a in node['args']]
        if any(a is None for a in args): return None
        if op in ('add', 'sub', 'mul'):
            a, b = core._range(op, *args)
            return (a, b) if full[0] <= a <= b <= full[1] else full
        if op in ('div', 'rem'):
            x, y = args
            if y[0] <= 0 <= y[1] or (full[0] < 0 and x[0] == full[0] and y[0] <= -1 <= y[1]):
                return full
            if op == 'div':
                values = [core._raw('div', a, b) for a in x for b in y]
                return min(values), max(values)
            magnitude = min(max(map(abs,x)), max(map(abs,y))-1)
            return (-magnitude if x[0] < 0 else 0, magnitude if x[1] > 0 else 0)
        if op in core.BIT and full[0] == 0:
            x, y = args
            if op == 'and': return 0, min(x[1],y[1])
            return 0, (1 << max(x[1],y[1]).bit_length())-1
        if op in core.CMP: return (0, 1)
        if op == 'cast': return args[0] if full[0] <= args[0][0] <= args[0][1] <= full[1] else full
        if op == 'select': return join(args[1:])
        if op == 'sequence': return args[1]
        return full
    def value(label, op):
        data = op['expression']
        env = {n: bound(label, v) for n, v in op['uses'].items()}
        slots = {c['slot']: type_bounds(c['type']) for c in data['calls']}
        return expr(data['core'], env, slots)
    def update(name, interval, typ):
        if interval is None: return False
        old = ranges.get(name)
        new = interval if old is None else join([old, interval])
        if new == old: return False
        updates[name] = updates.get(name, 0) + 1
        if updates[name] >= 4:
            if typ not in thresholds:
                lo, hi = type_bounds(typ)
                thresholds[typ] = sorted({lo, hi} | {n for n in literals if lo < n < hi})
            candidates = thresholds[typ]
            new = (candidates[bisect_right(candidates,new[0])-1] if new[0] < old[0] else old[0],
                   candidates[bisect_left(candidates,new[1])] if new[1] > old[1] else old[1])
        if new == old: return False
        ranges[name] = new
        return True
    limit = (4 + len(literals)) * (1 + sum(len(b['phis']) + len(b['operations']) for b in blocks.values()))
    for iteration in range(limit + 1):
        changed = False
        for label, block in blocks.items():
            for phi in block['phis']:
                known = [r for predecessor,v in phi['inputs'].items() if (r := bound(predecessor,v)) is not None]
                changed |= update(phi['id'], join(known) if known else None, phi['type'])
            for op in block['operations']:
                changed |= update(op['id'], value(label, op), op['type'])
        if not changed:
            return {'status': 'FIXPOINT', 'ranges': {k:list(v) for k,v in ranges.items()},
                    'iterations': iteration+1, 'authorization': False}
    return {'status': 'LIMIT_REACHED', 'authorization': False}
