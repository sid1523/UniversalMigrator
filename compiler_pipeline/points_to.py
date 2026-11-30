"""Flow-insensitive, field-insensitive inclusion constraints.

The LLVM adapter accepts only a restricted pointer model. Unrecognized pointer
operations make the report incomplete, never authorize a migration. Object names
are allocation sites, not unique dynamic allocations.
"""
from collections import defaultdict

UNKNOWN = '$external'


def solve(constraints, *, escapes=(), limit=1000):
    """Constraints: addr(dst,obj), copy(dst,src), load(dst,ptr), store(ptr,src).

    Unknown external memory may alias any object; pointer values seeded with
    UNKNOWN may refer to any allocation site. No strong updates are made.
    """
    constraints = tuple(constraints)
    escapes = tuple(escapes)
    if type(limit) is not int or limit < 1:
        raise ValueError('positive iteration limit required')
    objects = {b for op, a, b in constraints if op == 'addr'} | {UNKNOWN}
    points = defaultdict(set)
    memory = defaultdict(set)
    escaped = set()
    for op, a, b in constraints:
        if op not in ('addr', 'copy', 'load', 'store'):
            raise ValueError('invalid inclusion constraint')
        points[a]
        if op != 'addr':
            points[b]
    def expanded(values):
        return objects if UNKNOWN in values else values
    def add(target, values):
        old = len(target)
        target.update(values)
        return len(target) != old
    for iteration in range(1, limit + 1):
        changed = False
        for op, a, b in constraints:
            if op == 'addr':
                changed |= add(points[a], {b})
            elif op == 'copy':
                changed |= add(points[a], points[b])
            elif op == 'load':
                for obj in sorted(expanded(points[b])):
                    changed |= add(points[a], memory[obj])
                    if obj == UNKNOWN or obj in escaped:
                        changed |= add(points[a], {UNKNOWN})
            else:
                for obj in sorted(expanded(points[a])):
                    changed |= add(memory[obj], points[b])
        # An external pointer may observe values stored into an escaped object.
        changed |= add(escaped, expanded(memory[UNKNOWN]))
        for v in escapes:
            changed |= add(escaped, expanded(points[v]))
        while True:
            more = set().union(*(expanded(memory[o]) for o in escaped)) - escaped
            if not more:
                break
            escaped.update(more)
            changed = True
        if not changed:
            return {'status': 'FIXPOINT', 'iterations': iteration,
                    'points_to': {v: sorted(expanded(p)) for v, p in sorted(points.items())},
                    'memory': {v: sorted(expanded(p)) for v, p in sorted(memory.items())},
                    'escaping_sites': sorted(escaped - {UNKNOWN}), 'authorization': False}
    return {'status': 'LIMIT_REACHED', 'authorization': False}


def inspect_ir(text):
    from llvmlite import binding as llvm
    with llvm.parse_assembly(text) as module:
        module.verify()
        reports = {}
        for function in module.functions:
            if function.is_declaration:
                continue
            constraints, escapes, unsupported = [], [], []
            ids = {}
            def name(v):
                if v not in ids:
                    ids[v] = 'v' + str(len(ids))
                return ids[v]
            def pointer(v):
                return v.type.is_pointer
            def operand(v):
                n = name(v)
                if v.value_kind.name not in ('argument', 'instruction'):
                    # Even null is overapproximated, avoiding an unsound no-alias claim.
                    constraints.append(('addr', n, UNKNOWN))
                return n
            for arg in function.arguments:
                if pointer(arg):
                    constraints.append(('addr', name(arg), UNKNOWN))
            for block in function.blocks:
                for inst in block.instructions:
                    op = inst.opcode
                    args = list(inst.operands)
                    # Aggregate/vector pointer payloads are outside this adapter.
                    if any(v.type.is_struct or v.type.is_array or v.type.is_vector for v in [inst,*args]):
                        unsupported.append('aggregate_or_vector')
                    dest = name(inst) if pointer(inst) else None
                    if op == 'alloca':
                        constraints.append(('addr', dest, 'site:' + dest))
                    elif op in ('getelementptr', 'bitcast', 'addrspacecast') and dest and pointer(args[0]):
                        constraints.append(('copy', dest, operand(args[0])))
                    elif op in ('phi', 'select') and dest:
                        for v in args:
                            if pointer(v):
                                constraints.append(('copy', dest, operand(v)))
                    elif op == 'load' and dest:
                        constraints.append(('load', dest, operand(args[0])))
                    elif op == 'store' and pointer(args[0]):
                        constraints.append(('store', operand(args[1]), operand(args[0])))
                    elif op == 'store':
                        # Integer writes can overlap pointer representations under opaque pointers.
                        unsupported.append('nonpointer_store')
                    elif op == 'ret' and args and pointer(args[0]):
                        escapes.append(operand(args[0]))
                    elif op in ('call', 'invoke', 'callbr'):
                        # No interprocedural summaries: all pointer arguments escape.
                        escapes.extend(operand(v) for v in args if pointer(v))
                        if dest:
                            constraints.append(('addr', dest, UNKNOWN))
                        unsupported.append(op)
                    elif dest or (op not in ('load', 'store', 'icmp', 'br', 'switch', 'ret', 'unreachable') and any(pointer(v) for v in args)):
                        if dest:
                            constraints.append(('addr', dest, UNKNOWN))
                        unsupported.append(op)
            report = solve(constraints, escapes=escapes)
            report['unsupported_operations'] = sorted(set(unsupported))
            report['scope'] = 'function-local field-insensitive inclusion model; external memory overapproximated'
            report['constraints'] = [list(c) for c in constraints]
            if unsupported and report['status'] == 'FIXPOINT':
                report['status'] = 'INCOMPLETE_MODEL'
            reports[function.name] = report
        return reports
