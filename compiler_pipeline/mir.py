"""CFG and pruned SSA for the existing structured native scalar HIR.

Uses Cooper-Harvey-Kennedy fast dominators, O(1) Euler-tour dominance checks,
worklist integer-bitset liveness, and single-pass Tarjan SCC condensation.
Calls are represented as opaque typed operations, not assumed terminating.
"""
from collections import deque
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from itertools import compress
import semantic_core as core
from universal_migrator.graph import (
    cyclic_components,
    dominator_sets,
    dominator_tree,
)


IR_VERSION = 1
IR_VERSION_V2 = 2
EFFECT_KINDS = frozenset((
    'local_scalar', 'memory_read', 'memory_write', 'allocation',
    'deallocation', 'io', 'may_trap', 'unknown',
))
_SCALAR_CALL_EFFECTS = {
    'read': 'local_scalar_only',
    'write': 'local_scalar_only',
    'allocate': 'none',
    'free': 'none',
    'io': 'none',
    'throw': 'requires_source_domain_validation',
    'nondeterminism': 'none_in_defined_domain',
}
_VALID_TYPE_IDS = frozenset(f'{s}{w}' for s in 'iu' for w in (8, 16, 32, 64, 128))
_INT_TYPES = {name: core.IntegerType(int(name[1:]), name[0] == 'i') for name in _VALID_TYPE_IDS}
_TERM_ARITY = {'jump': 1, 'branch': 2, 'return': 0}


@dataclass(slots=True)
class Block:
    name: str
    operations: list = field(default_factory=list)
    terminator: dict = field(default_factory=dict)


def refs(value):
    if value is None:
        return set()
    slots = {call.slot for call in value.calls}
    out = set(core.expression_refs(value.core).keys()) - slots
    for call in value.calls:
        for arg in call.args:
            out.update(refs(arg))
    return out


def _walk_calls(value):
    if value is not None:
        for call in value.calls:
            yield call
            for arg in call.args:
                yield from _walk_calls(arg)


def calls(value):
    return {call.symbol for call in _walk_calls(value)}


def cfg(function, *, loop_blocks=None):
    blocks = {}
    types = {p.name: p.type for p in function.parameters}

    def new():
        name = 'b' + str(len(blocks))
        blocks[name] = Block(name)
        return name

    def term(name, kind, targets=(), value=None):
        blocks[name].terminator = {'kind': kind, 'targets': tuple(targets), 'value': value}

    def walk(stmts, current, loop=None):
        for st in stmts:
            if current is None:
                break
            k = st.kind
            if k in ('let', 'assign'):
                if st.name in types and types[st.name] != st.type:
                    raise core.SemanticError("SSA_INVALID", "inconsistent variable type")
                types[st.name] = st.type
                blocks[current].operations.append((st.name, st.value))
            elif k == 'return':
                term(current, k, value=st.value)
                current = None
            elif k == 'block':
                current = walk(st.body, current, loop)
            elif k == 'if':
                yes, no, join = new(), new(), new()
                term(current, 'branch', (yes, no), st.value)
                a, b = walk(st.body, yes, loop), walk(st.otherwise, no, loop)
                for end in (a, b):
                    if end is not None:
                        term(end, 'jump', (join,))
                current = join if a is not None or b is not None else None
            elif k == 'while':
                head, body, step, done = new(), new(), new(), new()
                if loop_blocks is not None:
                    loop_blocks[id(st)] = (head, step, done)
                term(current, 'jump', (head,))
                term(head, 'branch', (body, done), st.value)
                end = walk(st.body, body, (done, step))
                if end is not None:
                    term(end, 'jump', (step,))
                end = walk(st.step, step, loop)
                if end is not None:
                    term(end, 'jump', (head,))
                current = done
            elif k in ('break', 'continue') and loop is not None:
                term(current, 'jump', (loop[k == 'continue'],))
                current = None
            else:
                raise core.SemanticError('MIR_UNSUPPORTED', k)
        return current

    entry = new()
    end = walk(function.body, entry)
    if end is not None:
        term(end, 'fallthrough')
    reachable = set()
    todo = [entry]
    while todo:
        b = todo.pop()
        if b not in reachable:
            reachable.add(b)
            todo.extend(blocks[b].terminator['targets'])
    return entry, {b: v for b, v in blocks.items() if b in reachable}, types


def _dominators(entry, blocks, preds):
    """Cooper-Harvey-Kennedy dominators & dominance frontiers (compat signature)."""
    def _succs(b):
        blk = blocks[b]
        if isinstance(blk, Block):
            return blk.terminator['targets']
        term = blk['terminator']
        exc = term.get('exceptional_targets')
        return (*term['targets'], *exc) if exc else term['targets']

    rpo, idom, _, _, _, df = dominator_tree(entry, _succs, lambda b: preds[b], compute_df=True)
    dom = {b: set(anc) for b, anc in dominator_sets(entry, rpo, idom).items()}
    return dom, idom, df


def build(function, *, loop_blocks=None, _validate=True):
    entry, blocks, types = cfg(function, loop_blocks=loop_blocks)
    preds = {b: [] for b in blocks}
    for b, block in blocks.items():
        for successor in block.terminator['targets']:
            preds[successor].append(b)

    # Worklist integer-bitset backward liveness (O(E) bit operations in C).
    var_index = {}
    index_var = []

    def var_bit(name):
        bit = var_index.get(name)
        if bit is None:
            bit = 1 << len(index_var)
            var_index[name] = bit
            index_var.append(name)
        return bit

    uses_bits = {}
    defs_bits = {}
    var_defs = {}
    op_refs_cache = {}
    term_refs_cache = {}

    for b, block in blocks.items():
        u = 0
        d = 0
        op_refs = []
        for name, value in block.operations:
            rnames = refs(value)
            op_refs.append(rnames)
            for rn in rnames:
                rb = var_bit(rn)
                if not (d & rb):
                    u |= rb
            nb = var_bit(name)
            d |= nb
            var_defs.setdefault(name, set()).add(b)
        op_refs_cache[b] = op_refs
        trnames = refs(block.terminator['value'])
        term_refs_cache[b] = trnames
        for rn in trnames:
            rb = var_bit(rn)
            if not (d & rb):
                u |= rb
        uses_bits[b] = u
        defs_bits[b] = d

    rpo, idom, children, _, _, df = dominator_tree(
        entry,
        lambda b: blocks[b].terminator['targets'],
        lambda b: preds[b],
        compute_df=True,
    )

    live_bits = {b: 0 for b in blocks}
    worklist = deque(reversed(rpo))
    in_queue = set(rpo)
    while worklist:
        b = worklist.popleft()
        in_queue.discard(b)
        out_b = 0
        for succ in blocks[b].terminator['targets']:
            out_b |= live_bits[succ]
        incoming_b = uses_bits[b] | (out_b & ~defs_bits[b])
        if incoming_b != live_bits[b]:
            live_bits[b] = incoming_b
            for p in preds[b]:
                if p not in in_queue:
                    in_queue.add(p)
                    worklist.append(p)

    params = {p.name: 'arg:' + p.name for p in function.parameters}
    param_mask = 0
    for pname in params:
        if pname in var_index:
            param_mask |= var_index[pname]
    uninit_bits = live_bits[entry] & ~param_mask
    if uninit_bits:
        missing_vars = []
        rem = uninit_bits
        while rem:
            lsb = rem & -rem
            missing_vars.append(index_var[lsb.bit_length() - 1])
            rem ^= lsb
        raise core.SemanticError('MIR_UNINITIALIZED', str(sorted(missing_vars)))

    # Minimal pruned IDF phi placement using bitmask liveness tests.
    phi_names = {b: set() for b in blocks}
    for name, defining_blocks in var_defs.items():
        nbit = var_index[name]
        w = list(defining_blocks)
        placed = set()
        while w:
            d = w.pop()
            for y in df[d]:
                if y not in placed and (live_bits[y] & nbit):
                    placed.add(y)
                    phi_names[y].add(name)
                    if y not in defining_blocks:
                        w.append(y)
    phis = {b: {n: f'{b}:phi:{n}' for n in sorted(phi_names[b])} for b in blocks}

    # Iterative dominator-tree SSA renaming (immune to deep CFG recursion).
    incoming, outgoing = {}, {}
    rename_stack = [(entry, params)]
    while rename_stack:
        b, env = rename_stack.pop()
        cur = dict(env)
        for name, dest in phis[b].items():
            cur[name] = dest
        incoming[b] = dict(cur)
        for i, (name, _) in enumerate(blocks[b].operations):
            cur[name] = f'{b}:{i}:{name}'
        outgoing[b] = cur
        for child in reversed(children[b]):
            rename_stack.append((child, cur))

    if len(incoming) != len(blocks):
        raise core.SemanticError('MIR_CFG_INVALID', 'unresolved predecessor')

    def resolve_cached(names, env):
        missing = names - env.keys()
        if missing:
            raise core.SemanticError('MIR_UNINITIALIZED', str(sorted(missing)))
        return {n: env[n] for n in sorted(names)}

    def expression(value):
        if value is None:
            return None

        def expr(e):
            return {'op': e.kind, 'type': e.type.id, 'value': e.value,
                    'semantics': e.semantics.overflow.value if e.semantics else None,
                    'args': [expr(a) for a in e.args]}

        return {'core': expr(value.core), 'calls': [
            {'slot': c.slot, 'symbol': c.symbol, 'signature': c.signature,
             'type': c.type.id, 'args': [expression(a) for a in c.args]} for c in value.calls]}

    result = {}
    for b, block in blocks.items():
        env = dict(incoming[b])
        merge = []
        for name, dest in phis[b].items():
            if any(name not in outgoing[p] for p in preds[b]):
                raise core.SemanticError('MIR_UNINITIALIZED', name)
            merge.append({'id': dest, 'type': types[name].id, 'inputs': {p: outgoing[p][name] for p in preds[b]}})
        ops = []
        op_refs = op_refs_cache[b]
        for i, (name, value) in enumerate(block.operations):
            dest = f'{b}:{i}:{name}'
            ops.append({'id': dest, 'type': types[name].id,
                        'uses': resolve_cached(op_refs[i], env), 'expression': expression(value)})
            env[name] = dest
        t = block.terminator
        result[b] = {'predecessors': preds[b], 'phis': merge, 'operations': ops,
                     'terminator': {'kind': t['kind'], 'targets': list(t['targets']),
                                    'uses': resolve_cached(term_refs_cache[b], env),
                                    'expression': expression(t['value'])}}
    parameter_bounds = {params[p.name]: list(p.bounds) for p in function.parameters if p.bounds is not None}
    mir = {'ir_version': IR_VERSION, 'entry': entry,
           'parameters': {params[p.name]: p.type.id for p in function.parameters},
           'blocks': result, 'profile': function.source.describe(), 'return_type': function.returns.id}
    if parameter_bounds:
        mir['parameter_bounds'] = parameter_bounds
    if _validate:
        validate(mir, return_dom=False)
    return mir


def _validate_ssa_dominance(mir, *, include_exceptional=False, return_dom=True):
    """Unified O(N) Cooper-Harvey-Kennedy + O(1) Euler-tour SSA dominance validator."""
    blocks, entry = mir['blocks'], mir['entry']
    expected = {b: set() for b in blocks}
    for b, block in blocks.items():
        term = block['terminator']
        targets = (*term['targets'], *term['exceptional_targets']) if include_exceptional else term['targets']
        for target in targets:
            if target not in blocks:
                raise core.SemanticError('SSA_INVALID', 'unknown successor')
            expected[target].add(b)
    if expected[entry]:
        raise core.SemanticError('SSA_INVALID', 'entry has predecessors')
    for b, block in blocks.items():
        if set(block['predecessors']) != expected[b]:
            detail = 'predecessor mismatch with exceptional edges' if include_exceptional else 'predecessors'
            raise core.SemanticError('SSA_INVALID', detail)

    def _succs(b):
        term = blocks[b]['terminator']
        return (*term['targets'], *term['exceptional_targets']) if include_exceptional else term['targets']

    rpo, idom, _, tin, tout, _ = dominator_tree(entry, _succs, lambda b: expected[b], compute_df=False)
    if len(rpo) != len(blocks):
        raise core.SemanticError('SSA_INVALID', 'unreachable blocks')

    locations = {p: (entry, -2) for p in mir['parameters']}
    types = dict(mir['parameters'])
    for b, block in blocks.items():
        for phi in block['phis']:
            pid = phi['id']
            if pid in locations:
                raise core.SemanticError('SSA_INVALID', 'duplicate definition')
            locations[pid] = (b, -1)
            types[pid] = phi['type']
        for i, op in enumerate(block['operations']):
            oid = op['id']
            if oid in locations:
                raise core.SemanticError('SSA_INVALID', 'duplicate definition')
            locations[oid] = (b, i)
            types[oid] = op['type']

    for b, block in blocks.items():
        tb = tin[b]
        for phi in block['phis']:
            inputs = phi['inputs']
            if set(inputs) != expected[b]:
                raise core.SemanticError('SSA_INVALID', 'phi predecessor mismatch')
            phi_t = phi['type']
            for p, value in inputs.items():
                loc = locations.get(value)
                if loc is None:
                    raise core.SemanticError('SSA_INVALID', 'undefined use ' + str(value))
                d, idx = loc
                tp = tin[p]
                if not (tin[d] <= tp <= tout[d]) or (d == p and idx >= len(blocks[p]['operations'])):
                    raise core.SemanticError('SSA_INVALID', 'non-dominating use ' + str(value))
                if types[value] != phi_t:
                    raise core.SemanticError('SSA_INVALID', 'phi type mismatch')
        ops = block['operations']
        for i, op in enumerate(ops):
            for value in op['uses'].values():
                loc = locations.get(value)
                if loc is None:
                    raise core.SemanticError('SSA_INVALID', 'undefined use ' + str(value))
                d, idx = loc
                if not (tin[d] <= tb <= tout[d]) or (d == b and idx >= i):
                    raise core.SemanticError('SSA_INVALID', 'non-dominating use ' + str(value))
        term_idx = len(ops)
        for value in block['terminator']['uses'].values():
            loc = locations.get(value)
            if loc is None:
                raise core.SemanticError('SSA_INVALID', 'undefined use ' + str(value))
            d, idx = loc
            if not (tin[d] <= tb <= tout[d]) or (d == b and idx >= term_idx):
                raise core.SemanticError('SSA_INVALID', 'non-dominating use ' + str(value))

    return dominator_sets(entry, rpo, idom) if return_dom else None


def _validate_dominance(mir):
    return _validate_ssa_dominance(mir, include_exceptional=False, return_dom=True)


_BIT_SELECTORS = bytes.maketrans(b'01', b'\x00\x01')


def _called_names(names, reachable):
    if reachable.bit_count() > 8:
        return list(compress(names, format(reachable, 'b').encode().translate(_BIT_SELECTORS)[::-1]))
    result = []
    while reachable:
        bit = reachable & -reachable
        result.append(names[bit.bit_length() - 1])
        reachable ^= bit
    return result


def _transitive_calls(graph):
    names = sorted({target for targets in graph.values() for target in targets})
    bits = {name: 1 << i for i, name in enumerate(names)}
    rows = {}
    try:
        for name in TopologicalSorter(graph).static_order():
            reachable = 0
            for target in graph[name]:
                reachable |= bits[target] | rows[target]
            rows[name] = reachable
    except CycleError:
        owner = {name: name for name in graph}
        members = {}
        for group in cyclic_components(graph, graph):
            component = group[0]
            members[component] = sum(bits[name] for name in group)
            owner.update(dict.fromkeys(group, component))

        dependencies = {component: set() for component in owner.values()}
        for name, targets in graph.items():
            component = owner[name]
            dependencies[component].update(owner[target] for target in targets if owner[target] != component)
        component_rows = {}
        for component in TopologicalSorter(dependencies).static_order():
            reachable = members.get(component, 0)
            for target in dependencies[component]:
                reachable |= bits[target] | component_rows[target]
            component_rows[component] = reachable
        rows = {name: component_rows[component] for name, component in owner.items()}
    return {name: _called_names(names, rows.get(name, 0)) for name in graph}


def summarize(program, *, loop_blocks=None, _validate=True):
    functions = {f.name: build(f, loop_blocks=loop_blocks.setdefault(f.name, {})
                               if loop_blocks is not None else None, _validate=_validate) for f in program.functions}
    if not functions or len(functions) != len(program.functions):
        raise core.SemanticError('SSA_INVALID', 'duplicate or empty function set')
    declarations = {f.name: f for f in program.functions}

    def collect_calls(expression, edges, sites):
        if expression is None:
            return
        for call in expression['calls']:
            name = call['symbol']
            target = declarations.get(name)
            if (target is None or target.signature != call['signature'] or target.returns.id != call['type']
                    or [arg['core']['type'] for arg in call['args']] != [p.type.id for p in target.parameters]):
                raise core.SemanticError('CALL_TARGET_UNRESOLVED', name)
            edges.add(name)
            for argument in call['args']:
                collect_calls(argument, edges, sites)
            sites.append({'slot': call['slot'], 'callee': name, 'effects': dict(_SCALAR_CALL_EFFECTS)})

    graph = {}
    call_effects = {}
    for name, function in functions.items():
        edges = set()
        sites = call_effects[name] = {}
        for block_id, block in function['blocks'].items():
            calls_in_block = []
            for operation in (*block['operations'], block['terminator']):
                collect_calls(operation['expression'], edges, calls_in_block)
            if calls_in_block:
                sites[block_id] = calls_in_block
        graph[name] = sorted(edges)
    return {'schema': 'scalar-mir-v1', 'ir_version': IR_VERSION, 'functions': functions, 'call_graph': graph,
            'transitive_calls': _transitive_calls(graph), 'call_effects': call_effects,
            'effects': {n: {'memory': 'local_scalar_only', 'external_calls': [],
                            'termination': 'not_proven', 'exceptional_execution': 'requires_source_domain_validation'}
                        for n in graph}}


def validate(mir, *, return_dom=True, include_exceptional=False):
    """Validate structural and typed scalar contracts before dominance checks."""
    int_types = _INT_TYPES
    core_ops = core.OPS
    core_expr = core.Expr
    core_param = core.Parameter
    core_int_sem = core.IntegerSemantics
    core_overflow = core.OverflowMode
    validate_expr = core._validate_expr
    SemanticError = core.SemanticError

    def require(ok, detail):
        if not ok:
            raise SemanticError('SSA_INVALID', detail)

    def typ(name):
        t = int_types.get(name)
        if t is None:
            raise SemanticError('SSA_INVALID', 'invalid type')
        return t

    try:
        version = mir.get('ir_version', IR_VERSION)
        expected_version = IR_VERSION_V2 if include_exceptional else IR_VERSION
        require(type(version) is int and version == expected_version, 'unsupported MIR version')
        blocks, entry = mir['blocks'], mir['entry']
        require(entry in blocks, 'missing entry')
        profile_map = mir['profile']
        profile = core.SemanticProfile(
            profile_map['language'],
            profile_map['abi'],
            profile_map['signed_wrap'],
            profile_map['rust_overflow_checks'],
            profile_map['rust_panic'],
        )
        typ(mir['return_type'])
        params_map = mir['parameters']
        types = dict(params_map)
        if 'parameter_bounds' in mir:
            bounds_map = mir['parameter_bounds']
            require(isinstance(bounds_map, dict), 'invalid parameter bounds')
            for param_id, pair in bounds_map.items():
                require(param_id in params_map, 'bounds for unknown parameter')
                require(isinstance(pair, (list, tuple)) and len(pair) == 2
                        and type(pair[0]) is int and type(pair[1]) is int, 'invalid parameter bound pair')
                pt = typ(params_map[param_id])
                require(pt.lo <= pair[0] <= pair[1] <= pt.hi, 'parameter bounds outside type range')
        predecessors = {b: set() for b in blocks}
        for b, block in blocks.items():
            term = block['terminator']
            kind, targets = term['kind'], term['targets']
            arity = _TERM_ARITY.get(kind)
            require(arity is not None, 'invalid terminator')
            require(len(targets) == arity and len(set(targets)) == arity, 'terminator arity')
            require((term['expression'] is not None) == (kind != 'jump'), 'terminator expression')
            all_targets = (*targets, *term['exceptional_targets']) if include_exceptional else targets
            for target in all_targets:
                require(target in blocks, 'unknown successor')
                predecessors[target].add(b)
            for op in block['phis']:
                oid = op['id']
                require(isinstance(oid, str) and oid and oid not in types, 'invalid definition')
                types[oid] = op['type']
            for op in block['operations']:
                oid = op['id']
                require(isinstance(oid, str) and oid and oid not in types, 'invalid definition')
                types[oid] = op['type']
        for t in types.values():
            if t not in int_types:
                raise SemanticError('SSA_INVALID', 'invalid type')
        require(not predecessors[entry], 'entry has predecessors')
        for b, block in blocks.items():
            require(len(block['predecessors']) == len(predecessors[b]),
                    'predecessor mismatch with exceptional edges' if include_exceptional else 'duplicate or missing predecessors')
            require(not block['phis'] or len(predecessors[b]) >= 2, 'phi outside merge')
        dom = _validate_ssa_dominance(mir, include_exceptional=include_exceptional, return_dom=return_dom)
        param_cache = {}
        sem_cache = {}

        def expression(payload, env, param_env=None):
            used, slots = set(), {}
            calls = payload['calls']
            for call in calls:
                slot = call['slot']
                require(isinstance(slot, str) and slot and slot not in env and slot not in slots, 'invalid call slot')
                require(isinstance(call['symbol'], str) and bool(call['symbol'])
                        and isinstance(call['signature'], str) and bool(call['signature']), 'invalid call binding')
                for arg in call['args']:
                    _, names = expression(arg, env, param_env)
                    used.update(names)
                slots[slot] = typ(call['type'])
            used_slots = set()

            def node(n, bound=frozenset()):
                t = int_types.get(n['type'])
                if t is None:
                    raise SemanticError('SSA_INVALID', 'invalid type')
                kind, val = n['op'], n['value']
                if kind == 'parameter' and val not in bound:
                    if val in slots:
                        used_slots.add(val)
                    elif val in env:
                        used.add(val)
                    else:
                        raise SemanticError('SSA_INVALID', 'unmapped expression reference')
                sem_val = n['semantics']
                if sem_val is not None:
                    require(kind in core_ops, 'unexpected arithmetic semantics')
                    skey = (t, kind, sem_val)
                    sem = sem_cache.get(skey)
                    if sem is None:
                        default = profile.integer(t, kind)
                        sem = core_int_sem(t, core_overflow(sem_val), default.division, default.invalid_division)
                        sem_cache[skey] = sem
                else:
                    sem = None
                nargs = n['args']
                if kind == 'let':
                    args = (node(nargs[0], bound), node(nargs[1], bound | {val}))
                elif not nargs:
                    args = ()
                elif len(nargs) == 1:
                    args = (node(nargs[0], bound),)
                elif len(nargs) == 2:
                    args = (node(nargs[0], bound), node(nargs[1], bound))
                else:
                    args = tuple([node(a, bound) for a in nargs])
                return core_expr(kind, t, args, val, semantics=sem)

            root = node(payload['core'])
            if len(used_slots) != len(slots):
                raise SemanticError('SSA_INVALID', 'unused call slot')
            if slots:
                full_params = dict(param_env) if param_env is not None else {
                    k: param_cache.get((k, pt)) or param_cache.setdefault((k, pt), core_param(k, pt))
                    for k, pt in env.items()
                }
                for sk, st in slots.items():
                    pkey = (sk, st)
                    p = param_cache.get(pkey)
                    if p is None:
                        p = core_param(sk, st)
                        param_cache[pkey] = p
                    full_params[sk] = p
            elif param_env is not None:
                full_params = param_env
            else:
                full_params = {}
                for k, pt in env.items():
                    pkey = (k, pt)
                    p = param_cache.get(pkey)
                    if p is None:
                        p = core_param(k, pt)
                        param_cache[pkey] = p
                    full_params[k] = p
            validate_expr(root, full_params, profile)
            return root.type.id, used

        ret_type = mir['return_type']

        def check_op(op, is_term):
            uses_map = op['uses']
            if uses_map:
                env = {}
                p_env = {}
                for n, v in uses_map.items():
                    pt = int_types.get(types[v])
                    if pt is None:
                        raise SemanticError('SSA_INVALID', 'invalid type')
                    if v.rsplit(':', 1)[-1] != n:
                        raise SemanticError('SSA_INVALID', 'SSA variable binding mismatch')
                    env[n] = pt
                    pkey = (n, pt)
                    p = param_cache.get(pkey)
                    if p is None:
                        p = core_param(n, pt)
                        param_cache[pkey] = p
                    p_env[n] = p
            else:
                env = {}
                p_env = {}
            op_expr = op['expression']
            if op_expr is None:
                require(not env and op.get('kind') == 'jump', 'missing expression or stray uses')
                return
            result, used = expression(op_expr, env, p_env)
            if len(used) != len(env):
                raise SemanticError('SSA_INVALID', 'expression/use mismatch')
            if not is_term:
                require(result == op['type'], 'operation result type mismatch')
            elif op['kind'] == 'return':
                require(result == ret_type, 'return type mismatch')

        for block in blocks.values():
            for op in block['operations']:
                check_op(op, False)
            check_op(block['terminator'], True)
        return dom
    except core.SemanticError as error:
        if error.code == 'SSA_INVALID':
            raise
        raise core.SemanticError('SSA_INVALID', str(error)) from error
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError) as error:
        raise core.SemanticError('SSA_INVALID', 'malformed MIR: ' + str(error)) from error


def validate_derivation(graph, function):
    """Check exact deterministic derivation, not just structural SSA validity.

    The caller must independently authenticate the structured source function.
    """
    validate(graph, return_dom=False)
    if {'ir_version': IR_VERSION, **graph} != build(function):
        raise core.SemanticError('SSA_DERIVATION_MISMATCH', function.name)
    return True


def build_v2(function, *, loop_blocks=None, external_effects=None, exceptional_edges=None, ownership=None):
    """Build scalar-mir-v2 with explicit external effect contracts, exceptional edges, and ownership facts."""
    base = build(function, loop_blocks=loop_blocks, _validate=False)
    blocks = {}
    exc_map = exceptional_edges or {}
    for b, block in base['blocks'].items():
        term = dict(block['terminator'])
        term['exceptional_targets'] = list(exc_map.get(b, ()))
        blocks[b] = {**block, 'terminator': term}
    if exc_map:
        preds = {b: list(blocks[b]['predecessors']) for b in blocks}
        for b, targets in exc_map.items():
            if b in blocks:
                for target in targets:
                    if target in preds and b not in preds[target]:
                        preds[target].append(b)
        for b in blocks:
            blocks[b]['predecessors'] = preds[b]
    effects = {str(sym): sorted(set(kinds)) for sym, kinds in (external_effects or {}).items()}
    own = ownership if ownership is not None else {
        'sites': [], 'single_owner_sites': [], 'aliased_sites': [], 'escaping_sites': [],
    }
    mir = {
        **base,
        'schema': 'scalar-mir-v2',
        'ir_version': IR_VERSION_V2,
        'blocks': blocks,
        'external_effects': effects,
        'ownership': own,
    }
    validate_v2(mir, return_dom=False)
    return mir


def validate_v2(mir, *, return_dom=True):
    """Validate scalar-mir-v2 structural, SSA, effect-contract, exceptional-edge, and ownership invariants."""
    def require(ok, detail):
        if not ok:
            raise core.SemanticError('SSA_INVALID', detail)

    require(isinstance(mir, dict) and mir.get('schema') == 'scalar-mir-v2'
            and mir.get('ir_version') == IR_VERSION_V2, 'expected scalar-mir-v2')
    effects = mir.get('external_effects')
    require(isinstance(effects, dict), 'invalid external_effects')
    for sym, kinds in effects.items():
        require(isinstance(sym, str) and sym and isinstance(kinds, list)
                and all(k in EFFECT_KINDS for k in kinds), 'invalid external effect contract')
    own = mir.get('ownership')
    require(isinstance(own, dict) and {'sites', 'single_owner_sites', 'aliased_sites', 'escaping_sites'} <= own.keys(),
            'invalid ownership annotation')
    sites = set(own['sites'])
    single = set(own['single_owner_sites'])
    aliased = set(own['aliased_sites'])
    escaping = set(own['escaping_sites'])
    require(single <= sites and aliased <= sites and escaping <= sites, 'ownership site outside declared sites')
    require(not (single & aliased), 'site cannot be both single-owner and aliased')

    blocks = mir['blocks']
    v1_blocks = {}
    for b, block in blocks.items():
        term = dict(block['terminator'])
        exc_targets = term.pop('exceptional_targets', None)
        require(isinstance(exc_targets, list) and len(set(exc_targets)) == len(exc_targets),
                'invalid exceptional_targets')
        for target in exc_targets:
            require(target in blocks and target != mir['entry'], 'invalid exceptional successor')
        v1_blocks[b] = {**block, 'terminator': term}
    has_exc = any(block['terminator']['exceptional_targets'] for block in blocks.values())
    if not has_exc:
        return validate({**mir, 'ir_version': IR_VERSION, 'blocks': v1_blocks}, return_dom=return_dom)
    return validate(mir, return_dom=return_dom, include_exceptional=True)


def summarize_v2(program, *, loop_blocks=None, external_effects=None, exceptional_edges=None, ownership=None):
    """Build a validated scalar-mir-v2 program summary without redundant MIR rebuilds."""
    base = summarize(program, loop_blocks=loop_blocks, _validate=False)
    ext_map = external_effects or {}
    exc_map = exceptional_edges or {}
    own_map = ownership or {}
    functions = {}
    for f in program.functions:
        fn_v1 = base['functions'][f.name]
        exc_fn = exc_map.get(f.name) or {}
        blocks = {}
        for b, block in fn_v1['blocks'].items():
            term = dict(block['terminator'])
            term['exceptional_targets'] = list(exc_fn.get(b, ()))
            blocks[b] = {**block, 'terminator': term}
        if exc_fn:
            preds = {b: list(blocks[b]['predecessors']) for b in blocks}
            for b, targets in exc_fn.items():
                if b in blocks:
                    for target in targets:
                        if target in preds and b not in preds[target]:
                            preds[target].append(b)
            for b in blocks:
                blocks[b]['predecessors'] = preds[b]
        effects = {str(sym): sorted(set(kinds)) for sym, kinds in (ext_map.get(f.name) or {}).items()}
        own = own_map.get(f.name)
        if own is None:
            own = {'sites': [], 'single_owner_sites': [], 'aliased_sites': [], 'escaping_sites': []}
        fn_v2 = {
            **fn_v1,
            'schema': 'scalar-mir-v2',
            'ir_version': IR_VERSION_V2,
            'blocks': blocks,
            'external_effects': effects,
            'ownership': own,
        }
        validate_v2(fn_v2, return_dom=False)
        functions[f.name] = fn_v2
    return {
        **base,
        'schema': 'scalar-mir-v2',
        'ir_version': IR_VERSION_V2,
        'functions': functions,
    }
