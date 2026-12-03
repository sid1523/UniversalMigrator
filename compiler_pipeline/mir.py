"""CFG and pruned SSA for the existing structured native scalar HIR.

The analysis is a view of the same typed expressions used for target lowering.
Calls are represented as opaque typed operations, not assumed terminating.
"""
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from itertools import compress
import semantic_core as core


IR_VERSION = 1
_SCALAR_CALL_EFFECTS = {
    'read': 'local_scalar_only',
    'write': 'local_scalar_only',
    'allocate': 'none',
    'free': 'none',
    'io': 'none',
    'throw': 'requires_source_domain_validation',
    'nondeterminism': 'none_in_defined_domain',
}


@dataclass
class Block:
    name: str
    operations: list = field(default_factory=list)
    terminator: dict = field(default_factory=dict)


def refs(value):
    if value is None:
        return set()
    slots = {call.slot for call in value.calls}
    return (core.expression_refs(value.core).keys() - slots).union(
        *(refs(a) for call in value.calls for a in call.args))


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


def build(function):
    entry, blocks, types = cfg(function)
    preds = {b: [] for b in blocks}
    for b, block in blocks.items():
        for successor in block.terminator['targets']:
            preds[successor].append(b)
    # Backward liveness; only live-in names need merge definitions.
    uses, defs = {}, {}
    for b, block in blocks.items():
        u, d = set(), set()
        for name, value in block.operations:
            u |= refs(value) - d
            d.add(name)
        uses[b] = u | (refs(block.terminator['value']) - d)
        defs[b] = d
    live = {b: set() for b in blocks}
    changed = True
    while changed:
        changed = False
        for b, block in reversed(list(blocks.items())):
            out = set().union(*(live[n] for n in block.terminator['targets']))
            incoming = uses[b] | (out - defs[b])
            if live[b] != incoming:
                live[b] = incoming
                changed = True
    params = {p.name: 'arg:' + p.name for p in function.parameters}
    if live[entry] - params.keys():
        raise core.SemanticError('MIR_UNINITIALIZED', str(sorted(live[entry] - params.keys())))
    phis = {b: {n: f'{b}:phi:{n}' for n in sorted(live[b])} if len(preds[b]) > 1 else {} for b in blocks}
    incoming, outgoing = {}, {}
    pending = set(blocks)
    while pending:
        progress = False
        for b in blocks:
            if b not in pending:
                continue
            if b == entry:
                env = dict(params)
            elif len(preds[b]) > 1:
                env = dict(phis[b])
            elif len(preds[b]) == 1 and preds[b][0] in outgoing:
                env = dict(outgoing[preds[b][0]])
            else:
                continue
            incoming[b] = dict(env)
            for i, (name, _) in enumerate(blocks[b].operations):
                env[name] = f'{b}:{i}:{name}'
            outgoing[b] = env
            pending.remove(b)
            progress = True
        if not progress:
            raise core.SemanticError('MIR_CFG_INVALID', 'unresolved predecessor')
    def resolve(value, env):
        names = refs(value)
        missing = names - env.keys()
        if missing:
            raise core.SemanticError('MIR_UNINITIALIZED', str(sorted(missing)))
        return {n: env[n] for n in sorted(names)}
    def expression(value):
        if value is None:
            return None
        # Typed expression retained as normalized source-independent payload.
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
        for i, (name, value) in enumerate(block.operations):
            dest = f'{b}:{i}:{name}'
            ops.append({'id': dest, 'type': types[name].id, 'uses': resolve(value, env), 'expression': expression(value)})
            env[name] = dest
        t = block.terminator
        result[b] = {'predecessors': preds[b], 'phis': merge, 'operations': ops,
                     'terminator': {'kind': t['kind'], 'targets': list(t['targets']),
                                    'uses': resolve(t['value'], env), 'expression': expression(t['value'])}}
    mir = {'ir_version': IR_VERSION, 'entry': entry,
           'parameters': {params[p.name]: p.type.id for p in function.parameters},
           'blocks': result, 'profile': function.source.describe(), 'return_type': function.returns.id}
    validate(mir)
    return mir


def _validate_dominance(mir):
    blocks, entry = mir['blocks'], mir['entry']
    expected = {b: set() for b in blocks}
    for b, block in blocks.items():
        for target in block['terminator']['targets']:
            expected[target].add(b)
    if any(set(block['predecessors']) != expected[b] for b, block in blocks.items()):
        raise core.SemanticError('SSA_INVALID', 'predecessors')
    dom = {b: ({entry} if b == entry else set(blocks)) for b in blocks}
    changed = True
    while changed:
        changed = False
        for b in blocks:
            if b == entry:
                continue
            new = {b} | set.intersection(*(dom[p] for p in expected[b]))
            if new != dom[b]:
                dom[b] = new
                changed = True
    locations = {p: (entry, -2) for p in mir['parameters']}
    types = dict(mir['parameters'])
    for b, block in blocks.items():
        for i, op in [(-1, x) for x in block['phis']] + list(enumerate(block['operations'])):
            if op['id'] in locations:
                raise core.SemanticError('SSA_INVALID', 'duplicate definition')
            locations[op['id']] = (b, i)
            types[op['id']] = op['type']
    def check(value, b, i):
        if value not in locations:
            raise core.SemanticError('SSA_INVALID', 'undefined use ' + value)
        d, index = locations[value]
        if d not in dom[b] or (d == b and index >= i):
            raise core.SemanticError('SSA_INVALID', 'non-dominating use ' + value)
    for b, block in blocks.items():
        for phi in block['phis']:
            if set(phi['inputs']) != expected[b]:
                raise core.SemanticError('SSA_INVALID', 'phi predecessor mismatch')
            for p, value in phi['inputs'].items():
                check(value, p, len(blocks[p]['operations']))
                if types[value] != phi['type']:
                    raise core.SemanticError('SSA_INVALID', 'phi type mismatch')
        for i, op in enumerate(block['operations'] + [block['terminator']]):
            for value in op['uses'].values():
                check(value, b, i)
    return {b: sorted(d) for b, d in dom.items()}


_BIT_SELECTORS = bytes.maketrans(b'01', b'\x00\x01')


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
        # After each pivot, rows include paths whose internal vertices have
        # all been processed. Starting from edges excludes zero-length paths.
        rows = {name: sum(bits[target] for target in targets)
                for name, targets in graph.items() if targets}
        for pivot, bit in reversed(bits.items()):
            reachable = rows.get(pivot)
            if reachable is None:
                continue
            for name, targets in rows.items():
                if targets & bit:
                    rows[name] = targets | reachable
    # The least significant bit selects the first name in sorted order.
    return {name: list(compress(names, format(rows.get(name, 0), 'b').encode().translate(_BIT_SELECTORS)[::-1]))
            for name in graph}


def summarize(program):
    functions = {f.name: build(f) for f in program.functions}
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
            calls = []
            for operation in (*block['operations'], block['terminator']):
                collect_calls(operation['expression'], edges, calls)
            if calls:
                sites[block_id] = calls
        graph[name] = sorted(edges)
    return {'schema': 'scalar-mir-v1', 'ir_version': IR_VERSION, 'functions': functions, 'call_graph': graph,
            'transitive_calls': _transitive_calls(graph), 'call_effects': call_effects,
            'effects': {n: {'memory': 'local_scalar_only', 'external_calls': [],
                            'termination': 'not_proven', 'exceptional_execution': 'requires_source_domain_validation'}
                        for n in graph}}

def validate(mir):
    """Validate structural and typed scalar contracts before dominance checks."""
    def require(ok, detail):
        if not ok:
            raise core.SemanticError('SSA_INVALID', detail)

    def typ(name):
        require(name in {f'{s}{w}' for s in 'iu' for w in (8, 16, 32, 64, 128)}, 'invalid type')
        return core.IntegerType(int(name[1:]), name[0] == 'i')

    try:
        version = mir.get('ir_version', IR_VERSION)
        require(type(version) is int and version == IR_VERSION, 'unsupported MIR version')
        blocks, entry = mir['blocks'], mir['entry']
        require(entry in blocks, 'missing entry')
        profile = core.SemanticProfile(**{k: mir['profile'][k] for k in (
            'language', 'abi', 'signed_wrap', 'rust_overflow_checks', 'rust_panic')})
        typ(mir['return_type'])
        types = dict(mir['parameters'])
        predecessors = {b: set() for b in blocks}
        for b, block in blocks.items():
            term = block['terminator']
            kind, targets = term['kind'], term['targets']
            require(kind in ('jump', 'branch', 'return'), 'invalid terminator')
            require(len(targets) == {'jump': 1, 'branch': 2, 'return': 0}[kind]
                    and len(set(targets)) == len(targets), 'terminator arity')
            require((term['expression'] is not None) == (kind != 'jump'), 'terminator expression')
            for target in targets:
                require(target in blocks, 'unknown successor')
                predecessors[target].add(b)
            for op in block['phis'] + block['operations']:
                require(isinstance(op['id'], str) and op['id'] and op['id'] not in types, 'invalid definition')
                types[op['id']] = op['type']
        for t in types.values():
            typ(t)
        require(not predecessors[entry], 'entry has predecessors')
        seen, todo = set(), [entry]
        while todo:
            b = todo.pop()
            if b not in seen:
                seen.add(b)
                todo.extend(blocks[b]['terminator']['targets'])
        require(seen == set(blocks), 'unreachable blocks')
        for b, block in blocks.items():
            require(len(block['predecessors']) == len(predecessors[b]), 'duplicate or missing predecessors')
            require(not block['phis'] or len(predecessors[b]) >= 2, 'phi outside merge')
        dom = _validate_dominance(mir)

        def expression(payload, env):
            used, slots = set(), {}
            for call in payload['calls']:
                slot = call['slot']
                require(isinstance(slot, str) and slot and slot not in env and slot not in slots, 'invalid call slot')
                require(all(isinstance(call[k], str) and call[k] for k in ('symbol', 'signature')), 'invalid call binding')
                for arg in call['args']:
                    _, names = expression(arg, env)
                    used.update(names)
                slots[slot] = typ(call['type'])
            used_slots = set()

            def node(n,bound=frozenset()):
                t, kind, val = typ(n['type']), n['op'], n['value']
                if kind == 'parameter' and val not in bound:
                    require(val in slots or val in env, 'unmapped expression reference')
                    (used_slots if val in slots else used).add(val)
                sem = None
                if n['semantics'] is not None:
                    require(kind in core.OPS, 'unexpected arithmetic semantics')
                    default = profile.integer(t, kind)
                    sem = core.IntegerSemantics(t, core.OverflowMode(n['semantics']), default.division, default.invalid_division)
                args = (node(n['args'][0],bound),node(n['args'][1],bound|{val})) if kind=='let' else tuple(node(a,bound) for a in n['args'])
                return core.Expr(kind, t, args, val, semantics=sem)

            root = node(payload['core'])
            require(used_slots == set(slots), 'unused call slot')
            core._validate_expr(root, {n: core.Parameter(n, t) for n, t in (env | slots).items()}, profile)
            return root.type.id, used

        for block in blocks.values():
            for op in block['operations'] + [block['terminator']]:
                env = {n: typ(types[v]) for n, v in op['uses'].items()}
                require(all(v.rsplit(':',1)[-1] == n for n,v in op['uses'].items()), 'SSA variable binding mismatch')
                if op['expression'] is None:
                    require(not env and op.get('kind') == 'jump', 'missing expression or stray uses')
                    continue
                result, used = expression(op['expression'], env)
                require(used == set(env), 'expression/use mismatch')
                if 'id' in op:
                    require(result == op['type'], 'operation result type mismatch')
                elif op['kind'] == 'return':
                    require(result == mir['return_type'], 'return type mismatch')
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
    validate(graph)
    if {'ir_version': IR_VERSION, **graph} != build(function):
        raise core.SemanticError('SSA_DERIVATION_MISMATCH',function.name)
    return True
