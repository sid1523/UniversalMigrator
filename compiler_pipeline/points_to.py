"""Flow-insensitive, field-insensitive inclusion constraints.

The LLVM adapter accepts only a restricted pointer model. Unrecognized pointer
operations make the report incomplete, never authorize a migration. Object names
are allocation sites, not unique dynamic allocations.
"""
from collections import defaultdict
from heapq import heappop, heappush

UNKNOWN = '$external'


def solve(constraints, *, escapes=(), limit=1000):
    """Constraints: addr(dst,obj), copy(dst,src), load(dst,ptr), store(ptr,src), clobber(ptr,ptr).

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
    escape_step = len(constraints)
    escape_roots = set(escapes)
    escape_values = escape_roots.copy()
    escape_memory = {UNKNOWN}
    point_users = None
    memory_loads = defaultdict(set)
    for op, a, b in constraints:
        if op not in ('addr', 'copy', 'load', 'store', 'clobber') or (op == 'clobber' and a != b):
            raise ValueError('invalid inclusion constraint')
        points[a]
        if op != 'addr':
            points[b]
    for value in escapes:
        points[value]
    memory[UNKNOWN]

    # Keep the input order within each sweep. Changes wake only readers of the
    # changed fact. Readers already visited this sweep run in the next one.
    current = []
    following = []
    queued = set()
    position = -1
    dense = True

    def wake(index):
        if point_users is None or (dense and index > position):
            return
        if index not in queued:
            heappush(current if index > position else following, index)
            queued.add(index)

    def scheduled():
        while current:
            yield heappop(current)

    def expanded(values):
        return objects if UNKNOWN in values else values

    def add(target, values):
        old = len(target)
        target.update(values)
        return len(target) != old

    def add_points(value, sites):
        if not add(points[value], sites):
            return False
        if point_users is not None:
            for index in point_users.get(value, ()):
                wake(index)
        if value in escape_roots:
            escape_values.add(value)
            wake(escape_step)
        return True

    def propagate_escapes():
        pending = set()
        for value in escape_values:
            pending.update(expanded(points[value]))
        for site in escape_memory:
            pending.update(expanded(memory[site]))
        escape_values.clear()
        escape_memory.clear()
        pending.difference_update(escaped)
        changed = bool(pending)
        while pending:
            site = pending.pop()
            escaped.add(site)
            pending.update(expanded(memory[site]) - escaped)
            for index in memory_loads.get(site, ()):
                wake(index)
        return changed

    for iteration in range(1, limit + 1):
        # Short solves skip the watch index. For a longer solve, visit every
        # constraint once to seed the index before switching to the worklist.
        if iteration == 3:
            point_users = defaultdict(list)
            for index, (op, a, b) in enumerate(constraints):
                if op != 'addr':
                    point_users[b].append(index)
                if op == 'store' and a != b:
                    point_users[a].append(index)
        changed = False
        steps = range(escape_step + 1) if dense else scheduled()
        for position in steps:
            queued.discard(position)
            if position == escape_step:
                changed |= propagate_escapes()
                continue
            op, a, b = constraints[position]
            if op == 'addr':
                changed |= add_points(a, {b})
            elif op == 'copy':
                changed |= add_points(a, points[b])
            elif op == 'load':
                # Snapshot the address set in case a load writes back into its pointer.
                for site in tuple(expanded(points[b])):
                    if point_users is not None:
                        memory_loads[site].add(position)
                    changed |= add_points(a, memory[site])
                    if site == UNKNOWN or site in escaped:
                        changed |= add_points(a, {UNKNOWN})
            else:
                stored = {UNKNOWN} if op == 'clobber' else points[b]
                for site in expanded(points[a]):
                    if add(memory[site], stored):
                        changed = True
                        for index in memory_loads.get(site, ()):
                            wake(index)
                        if site == UNKNOWN or site in escaped:
                            escape_memory.add(site)
                            wake(escape_step)
        if not changed:
            return {'status': 'FIXPOINT', 'iterations': iteration,
                    'points_to': {v: sorted(expanded(p)) for v, p in sorted(points.items())},
                    'memory': {v: sorted(expanded(p)) for v, p in sorted(memory.items())},
                    'escaping_sites': sorted(escaped - {UNKNOWN}), 'authorization': False}
        current, following = following, current
        dense = iteration < 3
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
                        ptr = operand(args[1])
                        constraints.append(('clobber', ptr, ptr))
                    elif op == 'ret' and args and pointer(args[0]):
                        escapes.append(operand(args[0]))
                    elif op in ('call', 'invoke', 'callbr'):
                        direct = args[-1] if op == 'call' else None
                        symbol = direct.name if direct is not None and direct.value_kind.name == 'function' else None
                        declaration = module.get_function(symbol).is_declaration if symbol else False
                        if declaration and dest and symbol in ('malloc','calloc') and not any(pointer(v) for v in args[:-1]):
                            # Include null/foreign memory in the conservative model.
                            constraints.extend((('addr', dest, 'site:' + dest), ('addr', dest, UNKNOWN)))
                        else:
                            pointers = [operand(v) for v in args if pointer(v) and v is not direct]
                            escapes.extend(pointers)
                            for ptr in pointers:
                                constraints.append(('clobber', ptr, ptr))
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
