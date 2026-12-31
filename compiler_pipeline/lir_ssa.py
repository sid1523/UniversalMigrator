"""Build SSA from raw control flow shared by the LIR adapters."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Any

from universal_migrator.graph import dominator_tree

from .lir import LIR_VERSION


class _RawBlock:
    __slots__ = ('name', 'instructions', 'terminator')

    def __init__(self, name: str):
        self.name = name
        self.instructions: list[dict[str, Any]] = []
        self.terminator: dict[str, Any] = {
            'kind': 'unreachable', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {},
        }


def _finalize_cfg_to_ssa(
    name: str,
    params: list[tuple[str, dict[str, Any], tuple[int, int] | None, bool, str]],
    return_type: dict[str, Any],
    contract: dict[str, str],
    entry: str,
    raw_blocks: dict[str, _RawBlock],
    var_types: dict[str, dict[str, Any]],
    *,
    external_effects: dict[str, list[str]] | None = None,
    ownership_hints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Consume the private raw blocks, prune unreachable code, place phis and rename to SSA."""
    # Reachability including exceptional edges
    reachable: set[str] = set()
    stack = [entry]
    while stack:
        b = stack.pop()
        if b in reachable:
            continue
        reachable.add(b)
        t = raw_blocks[b].terminator
        stack.extend(t['targets'])
        stack.extend(t.get('exceptional_targets', ()))
    blocks = {b: raw_blocks[b] for b in raw_blocks if b in reachable}

    preds: dict[str, list[str]] = {b: [] for b in blocks}
    for b, blk in blocks.items():
        t = blk.terminator
        # A normal and exceptional edge may share a destination.
        for succ in dict.fromkeys((*t['targets'], *t.get('exceptional_targets', ()))):
            preds[succ].append(b)

    # Identify mutable variable reads/writes (marked with '$var:<name>')
    var_prefix = '$var:'
    var_defs: dict[str, set[str]] = {}
    uses: dict[str, set[str]] = {b: set() for b in blocks}
    defs: dict[str, set[str]] = {b: set() for b in blocks}
    for b, blk in blocks.items():
        for inst in blk.instructions:
            for a in inst['args']:
                if a.startswith(var_prefix):
                    vn = a[len(var_prefix):]
                    if vn not in defs[b]:
                        uses[b].add(vn)
            iid = inst['id']
            if iid and iid.startswith(var_prefix):
                vn = iid[len(var_prefix):]
                defs[b].add(vn)
                var_defs.setdefault(vn, set()).add(b)
        tval = blk.terminator.get('value')
        if isinstance(tval, str) and tval.startswith(var_prefix):
            vn = tval[len(var_prefix):]
            if vn not in defs[b]:
                uses[b].add(vn)

    def _succs(b: str) -> tuple[str, ...]:
        t = blocks[b].terminator
        exc = t.get('exceptional_targets', ())
        return (*t['targets'], *exc) if exc else tuple(t['targets'])

    rpo, _, children, _, _, df = dominator_tree(entry, _succs, lambda b: preds[b], compute_df=True)

    # Backward liveness over mutable variables
    live_in: dict[str, set[str]] = {b: set() for b in blocks}
    work = deque(reversed(rpo))
    in_q = set(rpo)
    while work:
        b = work.popleft()
        in_q.discard(b)
        out_b: set[str] = set()
        for succ in _succs(b):
            out_b.update(live_in[succ])
        inc_b = uses[b] | (out_b - defs[b])
        if inc_b != live_in[b]:
            live_in[b] = inc_b
            for p in preds[b]:
                if p not in in_q:
                    in_q.add(p)
                    work.append(p)

    # Minimal pruned IDF phi placement
    phi_names: dict[str, set[str]] = {b: set() for b in blocks}
    for vn, def_blocks in var_defs.items():
        w = list(def_blocks)
        placed: set[str] = set()
        while w:
            d = w.pop()
            for y in df[d]:
                if y not in placed and vn in live_in[y] and len(preds[y]) >= 2:
                    placed.add(y)
                    phi_names[y].add(vn)
                    if y not in def_blocks:
                        w.append(y)

    # Seed the rename environment with the caller-supplied parameters.
    phis: dict[str, dict[str, str]] = {
        b: {vn: f'{b}:phi:{vn}' for vn in sorted(phi_names[b])}
        for b in blocks
    }
    param_specs = []
    init_env: dict[str, str] = {}
    for pname, ptype, pbounds, pis_ref, pown in params:
        pid = f'arg:{pname}'
        init_env[pname] = pid
        param_specs.append({
            'id': pid,
            'name': pname,
            'type': deepcopy(ptype),
            'bounds': list(pbounds) if pbounds is not None else None,
            'is_ref': bool(pis_ref),
            'ownership': pown,
        })

    # Record only values needed on incoming phi edges. Retaining a full
    # environment at every block is quadratic for long chains of declarations.
    phi_args = {b: {vn: {} for vn in names} for b, names in phis.items()}
    rename_stack = [(entry, init_env)]

    def value_of(env: dict[str, str], vn: str) -> str:
        if vn not in env:
            raise ValueError(f'{name}: {vn!r} may be used before it is assigned')
        return env[vn]

    while rename_stack:
        b, cur = rename_stack.pop()
        cur.update(phis[b])
        counters: dict[str, int] = {}
        blk = blocks[b]
        for index, inst in enumerate(blk.instructions):
            args = [value_of(cur, a[len(var_prefix):]) if a.startswith(var_prefix) else a for a in inst['args']]
            iid = inst['id']
            if iid and iid.startswith(var_prefix):
                vn = iid[len(var_prefix):]
                count = counters.get(vn, 0)
                counters[vn] = count + 1
                iid = cur[vn] = f'{b}:v:{vn}:{count}'
            blk.instructions[index] = dict(inst, id=iid, args=args)

        term = blk.terminator
        tval = term.get('value')
        if isinstance(tval, str) and tval.startswith(var_prefix):
            blk.terminator = dict(term, value=value_of(cur, tval[len(var_prefix):]))
        for succ in _succs(b):
            for vn, values in phi_args[succ].items():
                if vn in cur:
                    values[b] = cur[vn]
        # Each child needs an independent environment. Transfer this one to
        # the first child, avoiding all copies along straight-line paths.
        for child in reversed(children[b]):
            rename_stack.append((child, cur if child == children[b][0] else cur.copy()))

    # A phi with no value on some path is fine while nothing reads it: the variable is out of use there.
    unset = {phis[b][vn] for b in blocks for vn, values in phi_args[b].items() if any(p not in values for p in preds[b])}
    while more := {phis[b][vn] for b in blocks for vn, values in phi_args[b].items() if unset & set(values.values())} - unset:
        unset |= more
    for blk in blocks.values():
        for used in [*(a for inst in blk.instructions for a in inst['args']), blk.terminator.get('value')]:
            if isinstance(used, str) and used in unset:
                raise ValueError(f'{name}: {used.rpartition(":")[2]!r} may be used before it is assigned')

    out_blocks: dict[str, dict[str, Any]] = {}
    for b, blk in blocks.items():
        phi_list = []
        for vn, pid in phis[b].items():
            if pid in unset:
                continue
            phi_inputs = {p: phi_args[b][vn][p] for p in preds[b]}
            phi_list.append({
                'id': pid,
                'type': deepcopy(var_types[vn]),
                'inputs': phi_inputs,
            })
        out_blocks[b] = {
            'predecessors': list(preds[b]),
            'phis': phi_list,
            'instructions': blk.instructions,
            'terminator': deepcopy(blk.terminator),
        }

    return {
        'name': name,
        'ir_version': LIR_VERSION,
        'entry': entry,
        'parameters': param_specs,
        'return_type': deepcopy(return_type),
        'contract': deepcopy(contract),
        'blocks': out_blocks,
        'external_effects': {k: sorted(set(v)) for k, v in sorted((external_effects or {}).items())},
        'ownership_hints': deepcopy(ownership_hints or {}),
    }
