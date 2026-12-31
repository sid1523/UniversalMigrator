"""Optimize LIR and lower to a target contract."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.graph import dominator_tree

from .lir import (
    _INT_BOUNDS,
    INT_KINDS,
    _finalize_lir_module,
    apply_int_arith,
    apply_int_div,
    fits_int,
    is_handle_type,
    is_int_kind,
    is_reference_like_type,
    is_signed_int,
    make_inst,
    scalar_type,
    validate_contract,
    validate_lir_module,
)


def _is_pure_removable(inst: dict[str, Any]) -> bool:
    return inst['effects'] == ['pure'] and inst['op'] in ('const', 'copy', 'unary', 'binop', 'cmp', 'cast', 'select')


def optimize_lir(lir_mod: dict[str, Any]) -> dict[str, Any]:
    """Run sound, contract-preserving LIR optimizations (never removes memory/trap/alias ops)."""
    validate_lir_module(lir_mod)
    mod = deepcopy(lir_mod)

    for fn in mod['functions'].values():
        contract = fn['contract']
        # Track only values whose identity must survive scalar propagation.
        references = {p['id'] for p in fn['parameters'] if is_reference_like_type(p['type'])}
        for block in fn['blocks'].values():
            for group in (block['phis'], block['instructions']):
                references.update(i['id'] for i in group if is_reference_like_type(i['type']))

        consts: dict[str, Any] = {}
        scalar_copies: dict[str, str] = {}

        def resolve(sid: str, *, scalar_copies: dict[str, str] = scalar_copies) -> str:
            seen: set[str] = set()
            while sid in scalar_copies and sid not in seen:
                seen.add(sid)
                sid = scalar_copies[sid]
            return sid

        # Pass 1: Constant folding, algebraic identities, pure scalar copy propagation
        for blk in fn['blocks'].values():
            for index, inst in enumerate(blk['instructions']):
                inst['args'] = [resolve(a) for a in inst['args']]
                op = inst['op']
                it = inst['type']
                ik = it['kind']
                attrs = inst['attrs']
                iid = inst['id']

                if op == 'const' and iid is not None:
                    consts[iid] = attrs.get('value')
                elif op == 'copy' and iid is not None and len(inst['args']) == 1:
                    src = inst['args'][0]
                    # NEVER propagate pointer/reference provenance copies or named source variables
                    # (mutating intrinsics like post_inc and structured loop/ternary emitters rely on them).
                    is_named_var = ':v:' in iid
                    if (not is_named_var
                            and not is_reference_like_type(it)
                            and src not in references):
                        scalar_copies[iid] = src
                        if src in consts:
                            consts[iid] = consts[src]
                elif op == 'unary' and len(inst['args']) == 1 and inst['args'][0] in consts:
                    cv = consts[inst['args'][0]]
                    uop = attrs.get('operator')
                    if uop == '!' and type(cv) is bool:
                        inst = make_inst(iid, 'const', scalar_type('bool'), (), {'value': not cv})
                        if iid:
                            consts[iid] = not cv
                    elif uop == '-' and type(cv) is int and ik in INT_KINDS:
                        if fits_int(-cv, ik):
                            inst = make_inst(iid, 'const', it, (), {'value': -cv})
                            if iid:
                                consts[iid] = -cv
                elif op == 'binop' and len(inst['args']) == 2:
                    a, b = inst['args']
                    bop = attrs.get('operator')
                    ov = attrs.get('overflow', contract['signed_overflow'] if is_signed_int(ik) else contract['unsigned_overflow'])
                    if a in consts and b in consts and ik in INT_KINDS:
                        av = consts[a]
                        bv = consts[b]
                        if type(av) is int and type(bv) is int:
                            folded = None
                            if bop in ('add', 'sub', 'mul'):
                                st, res = apply_int_arith(bop, av, bv, ik, ov)
                                if st == 'ok':
                                    folded = res
                            elif bop in ('and', 'or', 'xor'):
                                raw = av & bv if bop == 'and' else (av | bv if bop == 'or' else av ^ bv)
                                if fits_int(raw, ik):
                                    folded = raw
                            elif bop in ('div', 'fdiv', 'rem') and bv != 0:
                                if not (is_signed_int(ik) and av == _INT_BOUNDS[ik][0] and bv == -1):
                                    dmode = attrs.get('division', contract['division_mode'])
                                    st, res = apply_int_div(bop, av, bv, ik, dmode, attrs.get('invalid_division', contract['invalid_division']))
                                    if st == 'ok':
                                        folded = res
                            if folded is not None and fits_int(folded, ik):
                                inst = make_inst(iid, 'const', it, (), {'value': folded})
                                if iid:
                                    consts[iid] = folded
                    # Algebraic identities (pure, overflow-safe)
                    if inst['op'] == 'binop' and ik in INT_KINDS:
                        identity = _identity_operand(bop, a, b, consts)
                        if identity is not None:
                            inst = make_inst(iid, 'copy', it, [identity])
                            if iid:
                                scalar_copies[iid] = identity
                elif op == 'cmp' and len(inst['args']) == 2:
                    a, b = inst['args']
                    cop = attrs.get('operator')
                    if a in consts and b in consts:
                        av = consts[a]
                        bv = consts[b]
                        if type(av) is int and type(bv) is int:
                            res = {'eq': av == bv, 'ne': av != bv, 'lt': av < bv, 'le': av <= bv, 'gt': av > bv, 'ge': av >= bv}[cop]
                            inst = make_inst(iid, 'const', scalar_type('bool'), (), {'value': res})
                            if iid:
                                consts[iid] = res
                blk['instructions'][index] = inst
            tval = blk['terminator'].get('value')
            if tval is not None:
                blk['terminator']['value'] = resolve(tval)

        # Update phi inputs for resolved scalar copies
        for blk in fn['blocks'].values():
            for phi in blk['phis']:
                phi['inputs'] = {p: resolve(v) for p, v in phi['inputs'].items()}

        _remove_dead_instructions(fn)

    return _finalize_lir_module(mod)


def _identity_operand(op, a, b, constants):
    neutral = 1 if op == 'mul' else 0
    if op in ('add', 'sub', 'mul', 'or', 'xor') and constants.get(b) == neutral:
        return a
    if op in ('add', 'mul') and constants.get(a) == neutral:
        return b
    if op in ('and', 'or') and a == b:
        return a
    return None


def _remove_dead_instructions(fn):
    """Trace operands from retained instructions, phis and terminators once."""
    blocks = fn['blocks'].values()
    candidates = {}
    pending = []
    for block in blocks:
        for phi in block['phis']:
            pending.extend(phi['inputs'].values())
        if (result := block['terminator'].get('value')) is not None:
            pending.append(result)
        for inst in block['instructions']:
            if inst['id'] is not None and _is_pure_removable(inst):
                candidates[inst['id']] = inst['args']
            else:
                pending.extend(inst['args'])
    while pending and candidates:
        pending.extend(candidates.pop(pending.pop(), ()))
    if candidates:
        for block in blocks:
            block['instructions'] = [i for i in block['instructions'] if i['id'] not in candidates]


# ---------------------------------------------------------------------------
# Sound Target Lowering (Native <-> Managed Contract & Memory Adaptation)
# ---------------------------------------------------------------------------

def lower_lir_for_target(
    lir_mod: dict[str, Any],
    target_contract: dict[str, str],
    *,
    memory_strategy: str = 'auto',
) -> dict[str, Any]:
    """Lower LIR from source_contract to target_contract with explicit semantic guards."""
    from compiler_pipeline.memory_model import analyze_lir_memory

    validate_lir_module(lir_mod)
    tc = validate_contract(target_contract)
    sc = lir_mod['source_contract']
    lowered = deepcopy(lir_mod)
    lowered['target_contract'] = tc

    for fn in lowered['functions'].values():
        mem = analyze_lir_memory(fn)
        single_owner = set(mem['single_owner_sites'])
        aliased = set(mem['aliased_sites'])
        escaping = set(mem['escaping_sites'])
        mutated = set(mem['mutated_sites'])

        for p in fn['parameters']:
            if is_reference_like_type(p['type']):
                if tc['runtime_model'] == 'managed':
                    p['ownership'] = 'gc_shared'
                elif p.get('ownership') in ('gc_shared', 'value'):
                    p['ownership'] = 'shared'

        for blk in fn['blocks'].values():
            new_insts: list[dict[str, Any]] = []
            for inst in blk['instructions']:
                op = inst['op']
                attrs = dict(inst['attrs'])
                it = dict(inst['type'])

                if op == 'binop':
                    bop = attrs.get('operator')
                    # Preserve source overflow variant explicitly
                    src_ov = attrs.get('overflow')
                    if src_ov is None:
                        src_ov = sc['signed_overflow'] if is_signed_int(it['kind']) else sc['unsigned_overflow']
                    attrs['overflow'] = src_ov
                    # Preserve source division mode explicitly
                    if bop in ('div', 'fdiv', 'rem'):
                        attrs['division'] = 'floor' if bop == 'fdiv' else sc['division_mode']
                        attrs['invalid_division'] = sc['invalid_division']
                    # Preserve source shift mode explicitly
                    if bop in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = sc['shift_semantics']
                    # Insert explicit overflow_check when source checks overflow and target defaults to wrapping/UB
                    tgt_ov = tc['signed_overflow'] if is_signed_int(it['kind']) else tc['unsigned_overflow']
                    if bop in ('add', 'sub', 'mul') and is_int_kind(it['kind']) and src_ov == 'checked' and tgt_ov != 'checked':
                        fail_mode = 'panic' if tc['runtime_model'] == 'native' else ('trap' if sc['runtime_model'] == 'managed' else 'exception')
                        new_insts.append(make_inst(
                            None, 'overflow_check', scalar_type('void'), list(inst['args']),
                            {'operator': bop, 'on_fail': fail_mode, 'int_kind': it['kind']},
                        ))

                elif op == 'alloc':
                    site = attrs['site']
                    region = attrs['region']
                    if memory_strategy == 'auto':
                        if tc['runtime_model'] == 'managed':
                            region = 'gc_heap'
                            own = 'gc_shared'
                        else:
                            # Native target (e.g., Rust / C++): choose ownership soundly!
                            if site in single_owner and site not in escaping and site not in aliased:
                                region = 'heap'
                                own = 'unique'
                            elif site in aliased or (site in mutated and site in escaping):
                                # Aliased or externally mutated sites MUST use arena/shared handle
                                region = 'arena' if tc['aliasing_model'] == 'xor_mutability' else 'heap'
                                own = 'shared'
                            elif attrs.get('ownership') == 'gc_shared':
                                region = 'arena' if tc['aliasing_model'] == 'xor_mutability' else 'heap'
                                own = 'shared'
                            else:
                                own = 'unique' if tc['memory_management'] in ('raii', 'ownership_borrow') else 'raw'
                        attrs['region'] = region
                        attrs['ownership'] = own
                        if is_handle_type(it):
                            it['region'] = region
                            it['ownership'] = own

                elif op in ('load', 'store', 'mutate_container'):
                    if sc['null_deref'] in ('exception', 'panic') and attrs.get('null_checked'):
                        attrs['null_checked'] = True
                    if sc['bounds_check'] != 'unchecked_ub' and attrs.get('bounds_checked'):
                        attrs['bounds_checked'] = True
                        if sc['bounds_check'] == 'negative_wrap_then_exception':
                            attrs['negative_wrap'] = True

                elif op == 'clone' and tc['runtime_model'] == 'managed':
                    attrs['region'] = 'gc_heap'
                    attrs['ownership'] = 'gc_shared'
                    if is_handle_type(it):
                        it['region'] = 'gc_heap'
                        it['ownership'] = 'gc_shared'

                elif op == 'clone' and attrs.get('site') in aliased:   # like an allocation that has two names
                    attrs['region'] = 'arena' if tc['aliasing_model'] == 'xor_mutability' else 'heap'
                    attrs['ownership'] = 'shared'

                inst['attrs'] = attrs
                inst['type'] = it
                new_insts.append(inst)
            blk['instructions'] = new_insts

        if sc['memory_management'] == 'gc' and tc['memory_management'] in ('raii', 'ownership_borrow'):
            blocks = fn['blocks']
            def _succs(b: str, *, blocks: dict[str, Any] = blocks) -> tuple[str, ...]:
                t = blocks[b]['terminator']
                exc = t.get('exceptional_targets', [])
                return (*t['targets'], *exc) if exc else tuple(t['targets'])
            _, _, _, tin, tout, _ = dominator_tree(
                fn['entry'], _succs, lambda b, blocks=blocks: blocks[b]['predecessors'], compute_df=False
            )
            returned_ids = {
                blk['terminator']['value']
                for blk in blocks.values()
                if blk['terminator']['kind'] == 'return' and blk['terminator'].get('value')
            }
            ext_escaped_sites: set[str] = set()
            pts = mem.get('points_to', {})
            for blk in blocks.values():
                for inst in blk['instructions']:
                    if inst['op'] == 'call' and inst['attrs'].get('external'):
                        for a in inst['args']:
                            ext_escaped_sites.update(pts.get(a, ()))
                    elif inst['op'] == 'escape':
                        for a in inst['args']:
                            ext_escaped_sites.update(pts.get(a, ()))
            for value in returned_ids:   # also what is returned under another name
                ext_escaped_sites.update(pts.get(value, ()))
            unique_allocs: list[tuple[str, str, str]] = []
            for bname, blk in blocks.items():
                for inst in blk['instructions']:
                    if (inst['op'] == 'alloc' and inst['id'] is not None
                            and inst['attrs'].get('region') == 'heap'
                            and inst['attrs'].get('ownership') in ('unique', 'shared')
                            and inst['attrs']['site'] not in ext_escaped_sites
                            and inst['id'] not in returned_ids):
                        unique_allocs.append((bname, inst['id'], inst['attrs']['site']))
            if unique_allocs:
                for bname, blk in blocks.items():
                    if blk['terminator']['kind'] in ('return', 'throw'):
                        tb = tin[bname]
                        for alloc_b, alloc_id, site in unique_allocs:
                            if tin[alloc_b] <= tb <= tout[alloc_b]:
                                blk['instructions'].append(make_inst(
                                    None, 'drop', scalar_type('void'), [alloc_id],
                                    {'site': site, 'raii_auto': True},
                                ))

    return _finalize_lir_module(lowered)
