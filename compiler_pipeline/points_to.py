"""Bitset-accelerated flow-insensitive, field-insensitive Andersen inclusion solver.

Uses dense integer bitmasks (C-speed bitwise OR) with delta propagation for
loads/stores and worklist scheduling. The LLVM adapter accepts only a restricted
pointer model. Unrecognized pointer operations make the report incomplete, never
authorize a migration. Object names are allocation sites, not unique dynamic allocations.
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

    # Assign dense bit positions: bit 0 is always UNKNOWN, bits 1..M are sorted objects.
    obj_names = [UNKNOWN]
    obj_bit = {UNKNOWN: 1}
    for op, a, b in constraints:
        if op not in ('addr', 'copy', 'load', 'store', 'clobber') or (op == 'clobber' and a != b):
            raise ValueError('invalid inclusion constraint')
        if op == 'addr' and b not in obj_bit:
            obj_bit[b] = 1 << len(obj_names)
            obj_names.append(b)

    # Sort non-UNKNOWN object names once to speed up output materialization.
    sorted_objects = sorted(obj_names)
    obj_bit = {name: 1 << i for i, name in enumerate(sorted_objects)}
    obj_idx = {name: i for i, name in enumerate(sorted_objects)}
    num_objects = len(sorted_objects)
    unknown_idx = obj_idx[UNKNOWN]
    unknown_bit = 1 << unknown_idx
    all_mask = (1 << num_objects) - 1

    points: dict[str, int] = {}
    for op, a, b in constraints:
        points.setdefault(a, 0)
        if op != 'addr':
            points.setdefault(b, 0)
    for value in escapes:
        points.setdefault(value, 0)

    # Pre-encode addr constraints with their bitmask.
    encoded = [
        (op, a, obj_bit[b] if op == 'addr' else b)
        for op, a, b in constraints
    ]

    memory = [0] * num_objects
    memory_touched = [False] * num_objects
    memory_touched[unknown_idx] = True

    escaped_mask = 0
    escape_step = len(encoded)
    escape_roots = set(escapes)
    escape_values = set(escapes)
    escape_memory_mask = unknown_bit

    # Watchlists: pointer -> constraint indices, memory site idx -> load constraint indices
    point_users: dict[str, list[int]] = defaultdict(list)
    for index, (op, a, b) in enumerate(encoded):
        if op != 'addr':
            point_users[b].append(index)
        if op == 'store' and a != b:
            point_users[a].append(index)
    memory_loads: list[set[int]] = [set() for _ in range(num_objects)]

    # Delta caches so loads/stores only inspect newly discovered pointer targets.
    load_seen_sites = [0] * len(encoded)

    current: list[int] = []
    following: list[int] = []
    queued: set[int] = set()
    position = -1
    dense = True

    def wake(index: int) -> None:
        if dense and index > position:
            return
        if index not in queued:
            heappush(current if index > position else following, index)
            queued.add(index)

    def scheduled():
        while current:
            yield heappop(current)

    def add_points(value: str, mask: int) -> bool:
        old = points[value]
        new = old | mask
        if new == old:
            return False
        points[value] = new
        for index in point_users.get(value, ()):
            wake(index)
        if value in escape_roots:
            escape_values.add(value)
            wake(escape_step)
        return True

    def propagate_escapes() -> bool:
        nonlocal escaped_mask, escape_memory_mask
        pending = 0
        for value in escape_values:
            pm = points[value]
            pending |= all_mask if (pm & unknown_bit) else pm
        escape_values.clear()
        em = escape_memory_mask
        escape_memory_mask = 0
        while em:
            lsb = em & -em
            idx = lsb.bit_length() - 1
            mm = memory[idx]
            pending |= all_mask if (mm & unknown_bit) else mm
            em ^= lsb
        pending &= ~escaped_mask
        if not pending:
            return False
        while pending:
            lsb = pending & -pending
            pending ^= lsb
            idx = lsb.bit_length() - 1
            escaped_mask |= lsb
            memory_touched[idx] = True
            mm = memory[idx]
            nxt = all_mask if (mm & unknown_bit) else mm
            pending |= nxt & ~escaped_mask
            for index in memory_loads[idx]:
                wake(index)
        return True

    wake_heap_pop = heappop
    decode_cache: dict[int, tuple[str, ...]] = {}

    def decode_mask(mask: int) -> list[str]:
        if not mask:
            return []
        if mask & unknown_bit:
            return list(sorted_objects)
        if not (mask & (mask - 1)):
            return [sorted_objects[mask.bit_length() - 1]]
        cached = decode_cache.get(mask)
        if cached is not None:
            return list(cached)
        out = []
        m = mask
        while m:
            lsb = m & -m
            out.append(sorted_objects[lsb.bit_length() - 1])
            m ^= lsb
        decode_cache[mask] = tuple(out)
        return out

    for iteration in range(1, limit + 1):
        changed = False
        if dense:
            for position in range(escape_step + 1):
                queued.discard(position)
                if position == escape_step:
                    changed |= propagate_escapes()
                    continue
                op, a, b = encoded[position]
                if op == 'addr':
                    changed |= add_points(a, b)
                elif op == 'copy':
                    changed |= add_points(a, points[b])
                elif op == 'load':
                    pm = points[b]
                    sites = all_mask if (pm & unknown_bit) else pm
                    new_sites = sites & ~load_seen_sites[position]
                    if new_sites:
                        load_seen_sites[position] |= new_sites
                        rem = new_sites
                        while rem:
                            lsb = rem & -rem
                            rem ^= lsb
                            sidx = lsb.bit_length() - 1
                            memory_loads[sidx].add(position)
                    acc = 0
                    if sites & (unknown_bit | escaped_mask):
                        acc |= unknown_bit
                    rem = sites
                    while rem:
                        lsb = rem & -rem
                        rem ^= lsb
                        sidx = lsb.bit_length() - 1
                        memory_touched[sidx] = True
                        acc |= memory[sidx]
                    if acc:
                        changed |= add_points(a, acc)
                else:
                    stored = unknown_bit if op == 'clobber' else points[b]
                    pm = points[a]
                    sites = all_mask if (pm & unknown_bit) else pm
                    rem = sites
                    while rem:
                        lsb = rem & -rem
                        rem ^= lsb
                        sidx = lsb.bit_length() - 1
                        memory_touched[sidx] = True
                        old_m = memory[sidx]
                        new_m = old_m | stored
                        if new_m != old_m:
                            memory[sidx] = new_m
                            changed = True
                            for index in memory_loads[sidx]:
                                wake(index)
                            if lsb & (unknown_bit | escaped_mask):
                                escape_memory_mask |= lsb
                                wake(escape_step)
        else:
            while current:
                position = wake_heap_pop(current)
                queued.discard(position)
                if position == escape_step:
                    changed |= propagate_escapes()
                    continue
                op, a, b = encoded[position]
                if op == 'addr':
                    changed |= add_points(a, b)
                elif op == 'copy':
                    changed |= add_points(a, points[b])
                elif op == 'load':
                    pm = points[b]
                    sites = all_mask if (pm & unknown_bit) else pm
                    new_sites = sites & ~load_seen_sites[position]
                    if new_sites:
                        load_seen_sites[position] |= new_sites
                        rem = new_sites
                        while rem:
                            lsb = rem & -rem
                            rem ^= lsb
                            sidx = lsb.bit_length() - 1
                            memory_loads[sidx].add(position)
                    acc = 0
                    if sites & (unknown_bit | escaped_mask):
                        acc |= unknown_bit
                    rem = sites
                    while rem:
                        lsb = rem & -rem
                        rem ^= lsb
                        sidx = lsb.bit_length() - 1
                        memory_touched[sidx] = True
                        acc |= memory[sidx]
                    if acc:
                        changed |= add_points(a, acc)
                else:
                    stored = unknown_bit if op == 'clobber' else points[b]
                    pm = points[a]
                    sites = all_mask if (pm & unknown_bit) else pm
                    rem = sites
                    while rem:
                        lsb = rem & -rem
                        rem ^= lsb
                        sidx = lsb.bit_length() - 1
                        memory_touched[sidx] = True
                        old_m = memory[sidx]
                        new_m = old_m | stored
                        if new_m != old_m:
                            memory[sidx] = new_m
                            changed = True
                            for index in memory_loads[sidx]:
                                wake(index)
                            if lsb & (unknown_bit | escaped_mask):
                                escape_memory_mask |= lsb
                                wake(escape_step)
        if not changed:
            mem_out = {
                sorted_objects[idx]: decode_mask(memory[idx])
                for idx in range(num_objects)
                if memory_touched[idx] or memory[idx]
            }
            esc_mask = escaped_mask & ~unknown_bit
            esc_out = []
            while esc_mask:
                lsb = esc_mask & -esc_mask
                esc_out.append(sorted_objects[lsb.bit_length() - 1])
                esc_mask ^= lsb
            return {
                'status': 'FIXPOINT',
                'iterations': iteration,
                'points_to': {v: decode_mask(p) for v, p in sorted(points.items())},
                'memory': mem_out,
                'escaping_sites': esc_out,
                'authorization': False,
            }
        current, following = following, current
        dense = False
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
                    constraints.append(('addr', n, UNKNOWN))
                return n

            for arg in function.arguments:
                if pointer(arg):
                    constraints.append(('addr', name(arg), UNKNOWN))
            for block in function.blocks:
                for inst in block.instructions:
                    op = inst.opcode
                    args = list(inst.operands)
                    if any(v.type.is_struct or v.type.is_array or v.type.is_vector for v in [inst, *args]):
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
                        ptr = operand(args[1])
                        constraints.append(('clobber', ptr, ptr))
                    elif op == 'ret' and args and pointer(args[0]):
                        escapes.append(operand(args[0]))
                    elif op in ('call', 'invoke', 'callbr'):
                        direct = args[-1] if op == 'call' else None
                        symbol = direct.name if direct is not None and direct.value_kind.name == 'function' else None
                        declaration = module.get_function(symbol).is_declaration if symbol else False
                        if declaration and dest and symbol in ('malloc', 'calloc') and not any(pointer(v) for v in args[:-1]):
                            constraints.extend((('addr', dest, 'site:' + dest), ('addr', dest, UNKNOWN)))
                        else:
                            pointers = [operand(v) for v in args if pointer(v) and v is not direct]
                            escapes.extend(pointers)
                            for ptr in pointers:
                                constraints.append(('clobber', ptr, ptr))
                            if dest:
                                constraints.append(('addr', dest, UNKNOWN))
                            unsupported.append(op)
                    elif op == 'ptrtoint' and args and pointer(args[0]):
                        escapes.append(operand(args[0]))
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
