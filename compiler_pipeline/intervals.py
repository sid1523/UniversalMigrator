"""Conservative interval fixed point over the scalar SSA graph.
No branch sensitivity, no use as emission authorization. Widen at loop merges.
"""
from compiler_pipeline.mir import validate
import semantic_core as core


def type_bounds(name):
    t = core.IntegerType(int(name[1:]), name[0] == 'i')
    return t.lo, t.hi


def join(xs):
    return min(x[0] for x in xs), max(x[1] for x in xs)


def analyze(mir):
    validate(mir)
    ranges = {p: type_bounds(t) for p, t in mir['parameters'].items()}
    updates = {}
    def expr(node, env, slots):
        full = type_bounds(node['type'])
        op = node['op']
        if op == 'literal': return node['value'], node['value']
        if op == 'parameter': return slots.get(node['value'], env.get(node['value']))
        args = [expr(a, env, slots) for a in node['args']]
        if any(a is None for a in args): return None
        if op in ('add', 'sub', 'mul'):
            a, b = core._range(op, *args)
            return (a, b) if full[0] <= a <= b <= full[1] else full
        if op in core.CMP: return (0, 1)
        if op == 'cast': return args[0] if full[0] <= args[0][0] <= args[0][1] <= full[1] else full
        if op == 'select': return join(args[1:])
        if op == 'sequence': return args[1]
        return full
    def value(op):
        data = op['expression']
        env = {n: ranges.get(v) for n, v in op['uses'].items()}
        slots = {c['slot']: type_bounds(c['type']) for c in data['calls']}
        return expr(data['core'], env, slots)
    def update(name, interval, typ):
        if interval is None: return False
        old = ranges.get(name)
        new = interval if old is None else join([old, interval])
        if new == old: return False
        updates[name] = updates.get(name, 0) + 1
        if updates[name] >= 4:
            new = type_bounds(typ)
        if new == old: return False
        ranges[name] = new
        return True
    limit = 4 * (1 + sum(len(b['phis']) + len(b['operations']) for b in mir['blocks'].values()))
    for iteration in range(limit + 1):
        changed = False
        for block in mir['blocks'].values():
            for phi in block['phis']:
                known = [ranges[v] for v in phi['inputs'].values() if v in ranges]
                changed |= update(phi['id'], join(known) if known else None, phi['type'])
            for op in block['operations']:
                changed |= update(op['id'], value(op), op['type'])
        if not changed:
            return {'status': 'FIXPOINT', 'ranges': {k:list(v) for k,v in ranges.items()},
                    'iterations': iteration+1, 'authorization': False}
    return {'status': 'LIMIT_REACHED', 'authorization': False}
