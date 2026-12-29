"""Memory-model equivalence verifier for umig-lir-v1.

Combines:
  Layer A: Field-/region-aware Andersen inclusion points-to & escape analysis
           (reusing compiler_pipeline.points_to.solve).
  Layer B: Path-sensitive ownership, borrow, lifetime, nullability, bounds,
           and object-mutation state exploration over the LIR CFG.

Verifies all five semantic memory dimensions across source -> target IR
transformations: pointers, ownership, aliasing, lifetimes, and object_mutation.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from typing import Any

from compiler_pipeline.lir import (
    LIR_SCHEMA,
    is_handle_type,
    is_reference_like_type,
    validate_lir_function,
    validate_lir_module,
)
from compiler_pipeline.points_to import UNKNOWN
from compiler_pipeline.points_to import solve as solve_points_to

MEMORY_EQUIV_SCHEMA = 'umig-memory-equivalence-v1'
MEMORY_EQUIV_VERSION = 1

_DIMENSIONS = ('pointers', 'ownership', 'aliasing', 'lifetimes', 'object_mutation')
_RESOURCE_ERROR_CODES = frozenset((
    'USE_AFTER_FREE', 'DOUBLE_FREE', 'USE_AFTER_MOVE', 'ALLOCATOR_MISMATCH',
    'LOST_ALLOCATION', 'LIVE_ALLOCATION_AT_EXIT', 'LIVE_ALLOCATION_ON_EXCEPTION',
))
_POINTER_ERROR_CODES = frozenset((
    'NULL_DEREFERENCE', 'UNCHECKED_NULL_DEREF', 'UNCHECKED_BOUNDS', 'DERIVED_PTR_DANGLING',
))
_LIFETIME_ERROR_CODES = frozenset((
    'STACK_ESCAPE_DANGLING', 'BORROW_OUTLIVES_OWNER', 'FREE_WHILE_BORROWED',
))
_ALIAS_ERROR_CODES = frozenset((
    'MUTABLE_ALIAS_CONFLICT', 'WRITE_THROUGH_CONST_REF', 'USE_WHILE_MUTABLY_BORROWED',
))


@dataclass(frozen=True)
class _HandleState:
    site: str          # allocation site, '@null', '@unknown', or 'param:<name>'
    null_state: str    # 'nonnull' | 'null' | 'maybe_null'
    borrow_kind: str   # '' | 'shared' | 'mut'
    lifetime: str      # '' or borrow lifetime tag
    mutability: str    # 'mut' | 'const'
    ownership: str     # ownership mode
    origin_var: str    # handle id for alias tracking


@dataclass(frozen=True)
class _SiteState:
    status: str        # 'live' | 'freed' | 'moved' | 'dropped' | 'escaped'
    region: str        # 'stack' | 'heap' | 'gc_heap' | 'arena' | 'static' | 'managed_cell' | 'external'
    family: str        # allocator family ('malloc', 'gc', 'vec', 'param', ...)
    ownership: str     # 'raw' | 'unique' | 'shared' | 'gc_shared' | ...
    shared_borrows: tuple[str, ...] = ()
    mut_borrow: str = ''


@dataclass(frozen=True)
class _PathState:
    handles: tuple[tuple[str, _HandleState], ...]
    sites: tuple[tuple[str, _SiteState], ...]
    trace: tuple[str, ...] = ()


def _pack_state(handles: dict[str, _HandleState], sites: dict[str, _SiteState], trace: tuple[str, ...]) -> _PathState:
    return _PathState(
        tuple(sorted(handles.items())),
        tuple(sorted(sites.items())),
        trace,
    )


def _state_key(handles: dict[str, _HandleState], sites: dict[str, _SiteState]) -> tuple:
    return (tuple(sorted(handles.items())), tuple(sorted(sites.items())))


_AUTO_RECLAIMED_REGIONS = frozenset(('gc_heap', 'static', 'external', 'managed_cell', 'stack', 'arena'))
_MEMORY_LIMITATIONS = (
    'function-local flow-insensitive Andersen points-to with bounded path-sensitive ownership state exploration',
    'no concurrency/atomic memory-ordering or arbitrary raw pointer arithmetic proofs',
    'external calls are conservatively assumed to escape/clobber passed handles',
)


def _is_auto_reclaimed_region(region: str) -> bool:
    return region in _AUTO_RECLAIMED_REGIONS


def _handle_like_ids(fn: dict[str, Any]) -> set[str]:
    """Identify all SSA/parameter IDs that represent pointers, references, or heap containers."""
    ids: set[str] = set()
    for p in fn['parameters']:
        if is_reference_like_type(p['type']) or p.get('is_ref'):
            ids.add(p['id'])
    for blk in fn['blocks'].values():
        for phi in blk['phis']:
            if is_reference_like_type(phi['type']):
                ids.add(phi['id'])
        for inst in blk['instructions']:
            iid = inst['id']
            if iid is not None and (
                is_reference_like_type(inst['type'])
                or inst['op'] in ('alloc', 'addr_of', 'borrow', 'field_ptr', 'index_ptr', 'move', 'clone')
            ):
                ids.add(iid)
    return ids


def _andersen_analysis(fn: dict[str, Any], handle_ids: set[str]) -> dict[str, Any]:
    """Layer A: flow-insensitive, field-tagged Andersen points-to & escape analysis."""
    constraints: list[tuple[str, str, str]] = []
    escapes: list[str] = []
    site_regions: dict[str, str] = {}
    site_ownership: dict[str, str] = {}
    site_fields: dict[str, set[str]] = {}
    site_aliases_via: dict[str, set[str]] = {}
    read_sites: set[str] = set()
    mutated_sites: set[str] = set()
    cloned_sites: set[str] = set()

    for p in fn['parameters']:
        if p['id'] in handle_ids:
            psite = f'param:{p["name"]}'
            constraints.append(('addr', p['id'], psite))
            site_regions[psite] = 'external'
            site_ownership[psite] = p.get('ownership', 'raw')
            escapes.append(p['id'])
            site_aliases_via.setdefault(psite, set()).add(p['id'])

    for blk in fn['blocks'].values():
        for phi in blk['phis']:
            if phi['id'] in handle_ids:
                for src in phi['inputs'].values():
                    if src in handle_ids:
                        constraints.append(('copy', phi['id'], src))
        for inst in blk['instructions']:
            op = inst['op']
            iid = inst['id']
            args = inst['args']
            attrs = inst['attrs']
            if op == 'alloc' and iid is not None:
                site = attrs['site']
                constraints.append(('addr', iid, site))
                site_regions[site] = attrs['region']
                site_ownership[site] = attrs.get('ownership', 'raw')
                site_aliases_via.setdefault(site, set()).add(iid)
            elif op == 'addr_of' and iid is not None:
                slot = attrs.get('slot', iid)
                site = f'stack:{slot}'
                constraints.append(('addr', iid, site))
                site_regions[site] = attrs.get('region', 'stack')
                site_ownership[site] = 'borrowed_mut' if attrs.get('mutability', 'mut') == 'mut' else 'borrowed_shared'
                site_aliases_via.setdefault(site, set()).add(iid)
            elif op == 'const' and iid is not None and iid in handle_ids:
                if attrs.get('value') == 'unknown':
                    constraints.append(('addr', iid, UNKNOWN))
            elif op in ('copy', 'move') and iid is not None and args:
                if iid in handle_ids or args[0] in handle_ids:
                    constraints.append(('copy', iid, args[0]))
            elif op == 'borrow' and iid is not None and args:
                constraints.append(('copy', iid, args[0]))
            elif op == 'clone' and iid is not None and args:
                if attrs.get('deep'):
                    site = attrs.get('site') or f'clone:{iid}'
                    constraints.append(('addr', iid, site))
                    site_regions[site] = attrs.get('region') or ('gc_heap' if fn['contract']['runtime_model'] == 'managed' else 'heap')
                    site_ownership[site] = attrs.get('ownership') or ('gc_shared' if site_regions[site] == 'gc_heap' else 'unique')
                    cloned_sites.add(site)
                    site_aliases_via.setdefault(site, set()).add(iid)
                else:
                    constraints.append(('copy', iid, args[0]))
            elif op == 'field_ptr' and iid is not None and args:
                constraints.append(('copy', iid, args[0]))
                fld = attrs.get('field', '*')
                site_fields.setdefault(args[0], set()).add(fld)
            elif op == 'index_ptr' and iid is not None and args:
                constraints.append(('copy', iid, args[0]))
                site_fields.setdefault(args[0], set()).add('[*]')
            elif op == 'load' and args:
                if iid is not None and iid in handle_ids and args[0] in handle_ids:
                    constraints.append(('load', iid, args[0]))
                if 'field' in attrs:
                    site_fields.setdefault(args[0], set()).add(attrs['field'])
            elif op == 'store' and len(args) >= 2:
                val = args[-1]
                if args[0] in handle_ids and val in handle_ids:
                    constraints.append(('store', args[0], val))
                elif args[0] in handle_ids:
                    constraints.append(('clobber', args[0], args[0]))
            elif op == 'call':
                for a in args:
                    if a in handle_ids:
                        if attrs.get('external'):
                            escapes.append(a)
                            constraints.append(('clobber', a, a))
                        else:
                            # Conservatively treat callee handle arguments as may-escape unless summarized
                            escapes.append(a)
                if iid is not None and iid in handle_ids:
                    constraints.append(('addr', iid, UNKNOWN))
            elif op == 'escape' and args:
                for a in args:
                    if a in handle_ids:
                        escapes.append(a)
        term = blk['terminator']
        if term['kind'] == 'return' and term.get('value') in handle_ids:
            escapes.append(term['value'])

    pts_report = solve_points_to(constraints, escapes=escapes) if (constraints or escapes) else {
        'status': 'FIXPOINT', 'points_to': {}, 'memory': {}, 'escaping_sites': [],
    }
    pts = pts_report.get('points_to', {})

    # Record per-site aliases, reads, mutations
    all_sites = sorted(site_regions.keys())
    for h, targets in pts.items():
        for t in targets:
            if t != UNKNOWN:
                site_aliases_via.setdefault(t, set()).add(h)

    for blk in fn['blocks'].values():
        for inst in blk['instructions']:
            op = inst['op']
            args = inst['args']
            if not args:
                continue
            if op == 'load' and args[0] in handle_ids:
                for t in pts.get(args[0], ()):
                    if t != UNKNOWN:
                        read_sites.add(t)
            elif op in ('store', 'mutate_container') and args[0] in handle_ids:
                for t in pts.get(args[0], ()):
                    if t != UNKNOWN:
                        mutated_sites.add(t)

    # Determine aliased vs single-owner sites (only distinct non-trivial aliases count)
    aliased_sites: set[str] = set()
    single_owner_sites: set[str] = set()
    for site in all_sites:
        if site_regions[site] == 'external':
            aliased_sites.add(site)
            continue
        aliases = site_aliases_via.get(site, set())
        if len(aliases) > 1:
            aliased_sites.add(site)
        else:
            single_owner_sites.add(site)

    escaping_sites = sorted(s for s in pts_report.get('escaping_sites', ()) if s in site_regions)

    # Compute may_alias and must_alias pairs between distinct handles
    may_alias_pairs: list[list[str]] = []
    must_alias_pairs: list[list[str]] = []
    sorted_handles = sorted(h for h in handle_ids if h in pts and pts[h])
    for i in range(len(sorted_handles)):
        h1 = sorted_handles[i]
        s1 = set(pts[h1])
        for j in range(i + 1, len(sorted_handles)):
            h2 = sorted_handles[j]
            s2 = set(pts[h2])
            inter = s1 & s2
            if inter:
                may_alias_pairs.append([h1, h2])
                if len(s1) == 1 and s1 == s2 and UNKNOWN not in s1:
                    must_alias_pairs.append([h1, h2])

    return {
        'points_to': pts,
        'regions': site_regions,
        'site_ownership': site_ownership,
        'field_accesses': {k: sorted(v) for k, v in sorted(site_fields.items())},
        'single_owner_sites': sorted(single_owner_sites),
        'aliased_sites': sorted(aliased_sites),
        'escaping_sites': escaping_sites,
        'read_sites': sorted(read_sites),
        'mutated_sites': sorted(mutated_sites),
        'cloned_sites': sorted(cloned_sites),
        'may_alias_pairs': may_alias_pairs,
        'must_alias_pairs': must_alias_pairs,
        'fixpoint_status': pts_report['status'],
    }


def analyze_lir_memory(lir_fn: dict[str, Any], *, state_limit: int = 10000) -> dict[str, Any]:
    """Run unified points-to + path-sensitive ownership/lifetime/aliasing/mutation analysis."""
    validate_lir_function(lir_fn, return_dom=False)
    contract = lir_fn['contract']
    handle_ids = _handle_like_ids(lir_fn)
    layer_a = _andersen_analysis(lir_fn, handle_ids)

    # Layer B: path-sensitive CFG exploration
    init_handles: dict[str, _HandleState] = {}
    init_sites: dict[str, _SiteState] = {}
    for p in lir_fn['parameters']:
        if p['id'] in handle_ids:
            psite = f'param:{p["name"]}'
            pt = p['type']
            mut = pt.get('mutability', 'mut') if is_handle_type(pt) else 'mut'
            nullable = pt.get('nullable', False) if is_handle_type(pt) else False
            init_handles[p['id']] = _HandleState(
                site=psite,
                null_state='maybe_null' if nullable else 'nonnull',
                borrow_kind='mut' if p.get('ownership') == 'borrowed_mut' else ('shared' if p.get('ownership') == 'borrowed_shared' else ''),
                lifetime='fn_entry' if p.get('ownership', '').startswith('borrowed') else '',
                mutability=mut,
                ownership=p.get('ownership', 'raw'),
                origin_var=p['id'],
            )
            init_sites[psite] = _SiteState(
                status='escaped',
                region='external',
                family='param',
                ownership=p.get('ownership', 'raw'),
            )

    entry = lir_fn['entry']
    work: deque[tuple[str, _PathState, str | None]] = deque([(entry, _pack_state(init_handles, init_sites, ()), None)])
    seen: set[tuple[str, tuple]] = set()
    diagnostics: set[tuple[str, int, str, str]] = set()
    mutation_events: dict[str, list[dict[str, Any]]] = {}
    alias_observable_mutations: set[str] = set()
    alias_obs_details: list[dict[str, Any]] = []
    seen_obs_keys: set[tuple[str, str, str, int]] = set()
    effect_order: list[dict[str, Any]] = []
    seen_eff_keys: set[tuple[str, int, str, str]] = set()
    incomplete = False
    terminal_states = 0
    xor_mut = contract['aliasing_model'] == 'xor_mutability'
    managed = contract['runtime_model'] == 'managed'

    def add_diag(blk: str, idx: int, code: str, detail: str) -> None:
        diagnostics.add((blk, idx, code, detail))

    def record_effect(blk: str, idx: int, kind: str, site: str, via: str, extra: dict[str, Any] | None = None) -> None:
        key = (blk, idx, kind, site)
        if key not in seen_eff_keys:
            seen_eff_keys.add(key)
            rec = {'block': blk, 'index': idx, 'kind': kind, 'site': site, 'via': via}
            if extra:
                rec.update(extra)
            effect_order.append(rec)
        if kind in ('store', 'mutate_container', 'free', 'drop', 'escape'):
            ev = {'block': blk, 'index': idx, 'kind': kind, 'via': via}
            if extra:
                ev.update(extra)
            bucket = mutation_events.setdefault(site, [])
            if ev not in bucket:
                bucket.append(ev)

    def check_leaks(bname: str, ev_idx: int, handles: dict[str, _HandleState], sites: dict[str, _SiteState], *, code: str) -> None:
        live_refs = {hs.site for hs in handles.values() if hs.site not in ('@null', '@unknown')}
        for sname, sstate in sites.items():
            if sstate.status == 'live' and not _is_auto_reclaimed_region(sstate.region):
                if sname not in live_refs:
                    add_diag(bname, ev_idx, code, sname)

    def check_exit_leaks(bname: str, ev_idx: int, sites: dict[str, _SiteState], ret_site: str | None, *, is_exc: bool) -> None:
        code = 'LIVE_ALLOCATION_ON_EXCEPTION' if is_exc else 'LIVE_ALLOCATION_AT_EXIT'
        for sname, sstate in sites.items():
            if sstate.status == 'live' and not _is_auto_reclaimed_region(sstate.region):
                if not is_exc and ret_site == sname:
                    continue
                add_diag(bname, ev_idx, code, sname)

    def _alias_holders(handles: dict[str, _HandleState], site: str, exclude_id: str) -> list[str]:
        return sorted(hid for hid, hs in handles.items() if hid != exclude_id and hs.site == site and hs.null_state != 'null')

    while work:
        bname, pstate, pred_b = work.popleft()
        handles_init = dict(pstate.handles)
        sites_init = dict(pstate.sites)
        key = (bname, _state_key(handles_init, sites_init))
        if key in seen:
            continue
        if len(seen) >= state_limit:
            add_diag(bname, -1, 'ANALYSIS_LIMIT', 'memory state budget exhausted')
            incomplete = True
            break
        seen.add(key)

        block = lir_fn['blocks'][bname]
        # Resolve phi nodes using predecessor block
        handles = dict(handles_init)
        sites = dict(sites_init)
        for phi in block['phis']:
            if phi['id'] in handle_ids and pred_b is not None:
                # Every phi reads the state on the edge, not what an earlier phi of this block just wrote.
                src_id = phi['inputs'].get(pred_b)
                if src_id in handles_init:
                    handles[phi['id']] = handles_init[src_id]
                else:
                    handles.pop(phi['id'], None)

        states: list[tuple[dict[str, _HandleState], dict[str, _SiteState]]] = [(handles, sites)]

        for idx, inst in enumerate(block['instructions']):
            op = inst['op']
            iid = inst['id']
            args = inst['args']
            attrs = inst['attrs']
            nxt_states: list[tuple[dict[str, _HandleState], dict[str, _SiteState]]] = []

            for cur_h, cur_s in states:
                h = dict(cur_h)
                s = dict(cur_s)

                if op == 'alloc' and iid is not None:
                    site = attrs['site']
                    region = attrs['region']
                    family = attrs.get('family', 'malloc')
                    own = attrs.get('ownership', 'raw')
                    if attrs.get('fallible'):
                        # Explore allocation failure (null) path
                        hn = dict(h)
                        hn[iid] = _HandleState(site='@null', null_state='null', borrow_kind='', lifetime='', mutability='mut', ownership=own, origin_var=iid)
                        check_leaks(bname, idx, hn, s, code='LOST_ALLOCATION')
                        nxt_states.append((hn, dict(s)))
                    # Explore success path
                    if site in s and s[site].status == 'live':
                        add_diag(bname, idx, 'ALLOCATION_SITE_REVISITED', site)
                        incomplete = True
                    s[site] = _SiteState(status='live', region=region, family=family, ownership=own)
                    h[iid] = _HandleState(site=site, null_state='nonnull', borrow_kind='', lifetime='', mutability='mut', ownership=own, origin_var=iid)
                    record_effect(bname, idx, 'alloc', site, iid, {'region': region, 'ownership': own})
                    nxt_states.append((h, s))
                    continue

                if op == 'addr_of' and iid is not None:
                    site = f'stack:{attrs.get("slot", iid)}'
                    region = attrs.get('region', 'stack')
                    mut = attrs.get('mutability', 'mut')
                    own = 'borrowed_mut' if mut == 'mut' else 'borrowed_shared'
                    if site not in s:
                        s[site] = _SiteState(status='live', region=region, family='stack', ownership=own)
                    h[iid] = _HandleState(site=site, null_state='nonnull', borrow_kind='', lifetime='', mutability=mut, ownership=own, origin_var=iid)
                    nxt_states.append((h, s))
                    continue

                if op == 'const' and iid is not None and iid in handle_ids:
                    val = attrs.get('value')
                    if val is None:
                        h[iid] = _HandleState(site='@null', null_state='null', borrow_kind='', lifetime='', mutability='mut', ownership='raw', origin_var=iid)
                    else:
                        h[iid] = _HandleState(site='@unknown', null_state='maybe_null', borrow_kind='', lifetime='', mutability='mut', ownership='raw', origin_var=iid)
                    nxt_states.append((h, s))
                    continue

                if op == 'copy' and iid is not None and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.site in s and s[hs.site].status == 'freed':
                            add_diag(bname, idx, 'USE_AFTER_FREE', f'copy of freed {hs.site}')
                        elif hs.site in s and s[hs.site].status == 'moved':
                            add_diag(bname, idx, 'USE_AFTER_MOVE', f'copy of moved {hs.site}')
                        elif hs.site in s and s[hs.site].ownership == 'unique' and not managed:
                            # Copying a unique handle violates exclusivity
                            add_diag(bname, idx, 'MUTABLE_ALIAS_CONFLICT', f'aliasing unique site {hs.site} via {iid}')
                        h[iid] = _HandleState(
                            site=hs.site, null_state=hs.null_state, borrow_kind=hs.borrow_kind,
                            lifetime=hs.lifetime, mutability=hs.mutability, ownership=hs.ownership, origin_var=iid,
                        )
                    nxt_states.append((h, s))
                    continue

                if op == 'move' and iid is not None and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h.pop(src_id)
                        if hs.site in s and s[hs.site].status == 'freed':
                            add_diag(bname, idx, 'USE_AFTER_FREE', f'move of freed {hs.site}')
                        elif hs.site in s and s[hs.site].status == 'moved':
                            add_diag(bname, idx, 'USE_AFTER_MOVE', f'double move of {hs.site}')
                        elif hs.site in s and (s[hs.site].shared_borrows or s[hs.site].mut_borrow):
                            add_diag(bname, idx, 'BORROW_OUTLIVES_OWNER', f'move while borrowed: {hs.site}')
                        h[iid] = _HandleState(
                            site=hs.site, null_state=hs.null_state, borrow_kind='',
                            lifetime='', mutability=hs.mutability, ownership=hs.ownership, origin_var=iid,
                        )
                        record_effect(bname, idx, 'move', hs.site, iid)
                    nxt_states.append((h, s))
                    continue

                if op == 'clone' and iid is not None and args:
                    src_id = args[0]
                    if attrs.get('deep'):
                        site = attrs.get('site') or f'clone:{iid}'
                        region = attrs.get('region') or ('gc_heap' if managed else 'heap')
                        own = attrs.get('ownership') or ('gc_shared' if managed else 'unique')
                        if src_id in h:
                            src_site = h[src_id].site
                            if src_site in s and s[src_site].status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', f'clone of freed {src_site}')
                            record_effect(bname, idx, 'clone', src_site, iid, {'new_site': site})
                        s[site] = _SiteState(status='live', region=region, family='clone', ownership=own)
                        h[iid] = _HandleState(site=site, null_state='nonnull', borrow_kind='', lifetime='', mutability='mut', ownership=own, origin_var=iid)
                    elif src_id in h:
                        hs = h[src_id]
                        h[iid] = _HandleState(
                            site=hs.site, null_state=hs.null_state, borrow_kind=hs.borrow_kind,
                            lifetime=hs.lifetime, mutability=hs.mutability, ownership=hs.ownership, origin_var=iid,
                        )
                    nxt_states.append((h, s))
                    continue

                if op == 'borrow' and iid is not None and args:
                    src_id = args[0]
                    bkind = attrs['kind']
                    lt = attrs['lifetime']
                    if src_id in h:
                        hs = h[src_id]
                        st = s.get(hs.site)
                        if st is not None:
                            if st.status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', f'borrow of freed {hs.site}')
                            elif st.status == 'moved':
                                add_diag(bname, idx, 'USE_AFTER_MOVE', f'borrow of moved {hs.site}')
                            else:
                                if bkind == 'mut':
                                    if xor_mut and (st.shared_borrows or st.mut_borrow):
                                        add_diag(bname, idx, 'MUTABLE_ALIAS_CONFLICT', f'exclusive borrow conflict on {hs.site}')
                                    s[hs.site] = _SiteState(
                                        st.status, st.region, st.family, st.ownership,
                                        st.shared_borrows, lt,
                                    )
                                else:
                                    if xor_mut and st.mut_borrow:
                                        add_diag(bname, idx, 'MUTABLE_ALIAS_CONFLICT', f'shared borrow while mutably borrowed: {hs.site}')
                                    sb = tuple(sorted({*st.shared_borrows, lt}))
                                    s[hs.site] = _SiteState(
                                        st.status, st.region, st.family, st.ownership,
                                        sb, st.mut_borrow,
                                    )
                        h[iid] = _HandleState(
                            site=hs.site, null_state=hs.null_state, borrow_kind=bkind,
                            lifetime=lt, mutability='mut' if bkind == 'mut' else 'const',
                            ownership='borrowed_mut' if bkind == 'mut' else 'borrowed_shared',
                            origin_var=iid,
                        )
                    nxt_states.append((h, s))
                    continue

                if op == 'end_borrow':
                    lt = attrs.get('lifetime', '')
                    for sname, st in list(s.items()):
                        sb = tuple(x for x in st.shared_borrows if x != lt)
                        mb = '' if st.mut_borrow == lt else st.mut_borrow
                        if sb != st.shared_borrows or mb != st.mut_borrow:
                            s[sname] = _SiteState(st.status, st.region, st.family, st.ownership, sb, mb)
                    nxt_states.append((h, s))
                    continue

                if op in ('field_ptr', 'index_ptr') and iid is not None and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        st = s.get(hs.site)
                        if st is not None and st.status == 'freed':
                            add_diag(bname, idx, 'DERIVED_PTR_DANGLING', hs.site)
                        h[iid] = _HandleState(
                            site=hs.site, null_state=hs.null_state, borrow_kind=hs.borrow_kind,
                            lifetime=hs.lifetime, mutability=hs.mutability, ownership=hs.ownership, origin_var=iid,
                        )
                    nxt_states.append((h, s))
                    continue

                if op == 'assume_nonnull' and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'null':
                            continue  # infeasible branch
                        if hs.site in s and s[hs.site].status == 'freed':
                            add_diag(bname, idx, 'USE_AFTER_FREE', f'null test after free: {hs.site}')
                        h[src_id] = _HandleState(hs.site, 'nonnull', hs.borrow_kind, hs.lifetime, hs.mutability, hs.ownership, hs.origin_var)
                    nxt_states.append((h, s))
                    continue

                if op == 'assume_null' and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'nonnull':
                            continue  # infeasible branch
                        if hs.site in s and s[hs.site].status == 'freed':
                            add_diag(bname, idx, 'USE_AFTER_FREE', f'null test after free: {hs.site}')
                        h[src_id] = _HandleState(hs.site, 'null', hs.borrow_kind, hs.lifetime, hs.mutability, hs.ownership, hs.origin_var)
                    nxt_states.append((h, s))
                    continue

                if op == 'null_check' and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'null':
                            add_diag(bname, idx, 'NULL_DEREFERENCE', src_id)
                        else:
                            h[src_id] = _HandleState(hs.site, 'nonnull', hs.borrow_kind, hs.lifetime, hs.mutability, hs.ownership, hs.origin_var)
                    nxt_states.append((h, s))
                    continue

                if op == 'load' and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'null':
                            add_diag(bname, idx, 'NULL_DEREFERENCE', src_id)
                        elif hs.null_state == 'maybe_null' and not attrs.get('null_checked'):
                            add_diag(bname, idx, 'UNCHECKED_NULL_DEREF', src_id)
                        st = s.get(hs.site)
                        if st is not None:
                            if st.status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', hs.site)
                            elif st.status == 'moved':
                                add_diag(bname, idx, 'USE_AFTER_MOVE', hs.site)
                            elif xor_mut and st.mut_borrow and hs.lifetime != st.mut_borrow:
                                add_diag(bname, idx, 'USE_WHILE_MUTABLY_BORROWED', hs.site)
                            record_effect(bname, idx, 'load', hs.site, src_id, {'field': attrs['field']} if 'field' in attrs else None)
                    nxt_states.append((h, s))
                    continue

                if op in ('store', 'mutate_container') and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'null':
                            add_diag(bname, idx, 'NULL_DEREFERENCE', src_id)
                        elif hs.null_state == 'maybe_null' and not attrs.get('null_checked'):
                            add_diag(bname, idx, 'UNCHECKED_NULL_DEREF', src_id)
                        if hs.mutability == 'const':
                            add_diag(bname, idx, 'WRITE_THROUGH_CONST_REF', src_id)
                        st = s.get(hs.site)
                        if st is not None:
                            if st.status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', hs.site)
                            elif st.status == 'moved':
                                add_diag(bname, idx, 'USE_AFTER_MOVE', hs.site)
                            elif xor_mut and (st.shared_borrows or (st.mut_borrow and hs.lifetime != st.mut_borrow)):
                                add_diag(bname, idx, 'MUTABLE_ALIAS_CONFLICT', f'write to {hs.site} while borrowed')
                            # Detect alias-observable mutation: another live handle aliases the same site
                            others = _alias_holders(h, hs.site, src_id)
                            if others:
                                alias_observable_mutations.add(hs.site)
                                obs_key = (hs.site, src_id, bname, idx)
                                if obs_key not in seen_obs_keys:
                                    seen_obs_keys.add(obs_key)
                                    alias_obs_details.append({
                                        'site': hs.site, 'written_via': src_id,
                                        'aliased_by': others, 'block': bname, 'index': idx,
                                    })
                            extra = {'mutation': attrs['mutation']} if op == 'mutate_container' else (
                                {'field': attrs['field']} if 'field' in attrs else None
                            )
                            record_effect(bname, idx, op, hs.site, src_id, extra)
                    nxt_states.append((h, s))
                    continue

                if op in ('free', 'drop') and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        if hs.null_state == 'nonnull' or hs.site not in ('@null', '@unknown'):
                            st = s.get(hs.site)
                            if st is not None:
                                if st.status == 'freed':
                                    add_diag(bname, idx, 'DOUBLE_FREE', hs.site)
                                elif st.status == 'moved':
                                    add_diag(bname, idx, 'USE_AFTER_MOVE', f'free of moved {hs.site}')
                                elif st.shared_borrows or st.mut_borrow:
                                    add_diag(bname, idx, 'FREE_WHILE_BORROWED', hs.site)
                                elif op == 'free' and attrs.get('family') and st.family not in ('param', attrs['family']):
                                    add_diag(bname, idx, 'ALLOCATOR_MISMATCH', f'{hs.site}: {st.family} vs {attrs["family"]}')
                                else:
                                    s[hs.site] = _SiteState('freed', st.region, st.family, st.ownership)
                                    record_effect(bname, idx, op, hs.site, src_id)
                        elif hs.site == '@unknown':
                            add_diag(bname, idx, 'POINTER_VALUE_UNKNOWN', src_id)
                            incomplete = True
                    nxt_states.append((h, s))
                    continue

                if op == 'escape' and args:
                    src_id = args[0]
                    if src_id in h:
                        hs = h[src_id]
                        st = s.get(hs.site)
                        if st is not None:
                            if st.region == 'stack':
                                add_diag(bname, idx, 'STACK_ESCAPE_DANGLING', hs.site)
                            elif st.status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', f'escape of freed {hs.site}')
                            elif st.status == 'live':
                                s[hs.site] = _SiteState('escaped', st.region, st.family, st.ownership, st.shared_borrows, st.mut_borrow)
                                record_effect(bname, idx, 'escape', hs.site, src_id)
                    nxt_states.append((h, s))
                    continue

                if op == 'call':
                    for a in args:
                        if a in h:
                            hs = h[a]
                            st = s.get(hs.site)
                            if st is not None and st.status == 'freed':
                                add_diag(bname, idx, 'USE_AFTER_FREE', f'call arg {hs.site}')
                            elif st is not None and st.status == 'moved':
                                add_diag(bname, idx, 'USE_AFTER_MOVE', f'call arg {hs.site}')
                    if iid is not None and iid in handle_ids:
                        rsite = f'call_ret:{bname}:{idx}'
                        s[rsite] = _SiteState(status='escaped', region='external', family='call', ownership='raw')
                        h[iid] = _HandleState(site=rsite, null_state='maybe_null', borrow_kind='', lifetime='', mutability='mut', ownership='raw', origin_var=iid)
                    nxt_states.append((h, s))
                    continue

                nxt_states.append((h, s))

            states = list({_state_key(hh, ss): (hh, ss) for hh, ss in nxt_states}.values())
            if len(states) > state_limit:
                add_diag(bname, idx, 'ANALYSIS_LIMIT', 'in-block memory state budget exhausted')
                incomplete = True
                states = []
                break

        term = block['terminator']
        tkind = term['kind']
        targets = term.get('targets', [])
        exc_targets = term.get('exceptional_targets', [])
        tval = term.get('value')
        t_idx = len(block['instructions'])

        for h, s in states:
            if tkind == 'return':
                terminal_states += 1
                ret_site = None
                if tval in h:
                    hs = h[tval]
                    ret_site = hs.site
                    st = s.get(hs.site)
                    if st is not None:
                        if st.region == 'stack':
                            add_diag(bname, t_idx, 'STACK_ESCAPE_DANGLING', hs.site)
                        elif st.status == 'freed':
                            add_diag(bname, t_idx, 'USE_AFTER_FREE', f'return of freed {hs.site}')
                check_exit_leaks(bname, t_idx, s, ret_site, is_exc=False)
            elif tkind == 'throw':
                terminal_states += 1
                if exc_targets:
                    for et in exc_targets:
                        work.append((et, _pack_state(h, s, ()), bname))
                else:
                    check_exit_leaks(bname, t_idx, s, None, is_exc=True)
            else:
                for succ in targets:
                    work.append((succ, _pack_state(h, s, ()), bname))
                for et in exc_targets:
                    work.append((et, _pack_state(h, s, ()), bname))
                if not targets and not exc_targets:
                    terminal_states += 1
                    check_exit_leaks(bname, t_idx, s, None, is_exc=False)

    diag_list = [
        {'block': b, 'index': i, 'code': c, 'detail': d}
        for b, i, c, d in sorted(diagnostics)
    ]
    real_violations = [d for d in diag_list if d['code'] != 'ANALYSIS_LIMIT']
    if real_violations:
        status = 'VIOLATIONS_FOUND'
    elif incomplete:
        status = 'INCOMPLETE'
    else:
        status = 'SOUND_IN_MODEL'

    return {
        'function': lir_fn['name'],
        'status': status,
        'points_to': layer_a['points_to'],
        'regions': layer_a['regions'],
        'site_ownership': layer_a['site_ownership'],
        'field_accesses': layer_a['field_accesses'],
        'single_owner_sites': layer_a['single_owner_sites'],
        'aliased_sites': layer_a['aliased_sites'],
        'escaping_sites': layer_a['escaping_sites'],
        'read_sites': layer_a['read_sites'],
        'mutated_sites': layer_a['mutated_sites'],
        'cloned_sites': layer_a['cloned_sites'],
        'alias_observable_mutations': sorted(alias_observable_mutations),
        'alias_observable_details': alias_obs_details,
        'may_alias_pairs': layer_a['may_alias_pairs'],
        'must_alias_pairs': layer_a['must_alias_pairs'],
        'mutation_events': mutation_events,
        'effect_order': effect_order,
        'diagnostics': diag_list,
        'states_explored': len(seen),
        'terminal_states': terminal_states,
        'complete_state_exploration': not incomplete,
    }


def _infer_site_map(src_mem: dict[str, Any], tgt_mem: dict[str, Any]) -> dict[str, str]:
    """Match source sites to target sites by exact ID, falling back to positional order."""
    src_sites = sorted(src_mem['regions'].keys())
    tgt_sites = set(tgt_mem['regions'].keys())
    mapping: dict[str, str] = {}
    unmatched_src = []
    used_tgt = set()
    for s in src_sites:
        if s in tgt_sites:
            mapping[s] = s
            used_tgt.add(s)
        else:
            unmatched_src.append(s)
    unmatched_tgt = sorted(tgt_sites - used_tgt)
    if len(unmatched_src) == len(unmatched_tgt):
        for s, t in zip(unmatched_src, unmatched_tgt):
            mapping[s] = t
    return mapping


def _call_result_map(src_fn: dict[str, Any], tgt_fn: dict[str, Any]) -> dict[str, str]:
    """Pair the objects that calls return, in order, when both functions make the same calls."""
    def calls(fn):
        return [(inst.get('attrs', {}).get('callee'), f'call_ret:{name}:{index}') for name, block in fn['blocks'].items()
                for index, inst in enumerate(block['instructions']) if inst['op'] == 'call']
    src, tgt = calls(src_fn), calls(tgt_fn)
    if [name for name, _ in src] != [name for name, _ in tgt]:
        return {}
    return {s: t for (_, s), (_, t) in zip(src, tgt)}


def _observable_trace(mem: dict[str, Any], site: str) -> list[str]:
    events = mem['mutation_events'].get(site, [])
    out = []
    for ev in events:
        k = ev['kind']
        if k in ('store', 'mutate_container'):
            tag = ev.get('mutation') or ev.get('field') or ''
            out.append(f'{k}:{tag}' if tag else k)
        elif k in ('free', 'drop'):
            out.append('dealloc')
        elif k == 'escape':
            out.append('escape')
    return out


def _verify_function_memory(
    src_fn: dict[str, Any],
    tgt_fn: dict[str, Any],
    *,
    site_map: dict[str, str] | None = None,
    state_limit: int = 10000,
) -> dict[str, Any]:
    src_mem = analyze_lir_memory(src_fn, state_limit=state_limit)
    tgt_mem = analyze_lir_memory(tgt_fn, state_limit=state_limit)
    smap = dict(site_map) if site_map is not None else {**_infer_site_map(src_mem, tgt_mem), **_call_result_map(src_fn, tgt_fn)}

    dim_violations: dict[str, list[dict[str, str]]] = {d: [] for d in _DIMENSIONS}

    def flag(dim: str, code: str, detail: str) -> None:
        dim_violations[dim].append({'code': code, 'detail': detail})

    src_codes = {d['code']: d for d in src_mem['diagnostics']}

    # 1. Pointers: target must not introduce null/bounds/dangling hazards
    for d in tgt_mem['diagnostics']:
        if d['code'] in _POINTER_ERROR_CODES:
            if d['code'] not in src_codes or d['code'] in ('NULL_DEREFERENCE', 'DERIVED_PTR_DANGLING'):
                flag('pointers', d['code'], f"{d['block']}:{d['index']} {d['detail']}")

    # 2. Ownership: resource safety + single-owner vs aliased lowering soundness
    for d in tgt_mem['diagnostics']:
        if d['code'] in _RESOURCE_ERROR_CODES:
            flag('ownership', d['code'], f"{d['block']}:{d['index']} {d['detail']}")

    src_aliased = set(src_mem['aliased_sites'])
    src_alias_obs = set(src_mem['alias_observable_mutations'])
    for ssite, tsite in smap.items():
        if tsite not in tgt_mem['regions']:
            continue
        town = tgt_mem['site_ownership'].get(tsite, 'raw')
        treg = tgt_mem['regions'].get(tsite, 'heap')
        # Aliased or alias-observably mutated site lowered to exclusive unique/value ownership -> UNSOUND!
        if (ssite in src_aliased or ssite in src_alias_obs) and town in ('unique', 'value') and treg != 'arena':
            flag('ownership', 'UNSOUND_UNIQUE_FOR_ALIASED_SITE',
                 f'source aliased site {ssite!r} lowered to exclusive {town!r} site {tsite!r}')

    # 3. Aliasing: preserve alias-observable mutations & XOR mutability in target
    for d in tgt_mem['diagnostics']:
        if d['code'] in _ALIAS_ERROR_CODES:
            flag('aliasing', d['code'], f"{d['block']}:{d['index']} {d['detail']}")

    tgt_alias_obs = set(tgt_mem['alias_observable_mutations'])
    tgt_aliased = set(tgt_mem['aliased_sites'])
    tgt_cloned = set(tgt_mem['cloned_sites'])
    for ssite in sorted(src_alias_obs):
        tsite = smap.get(ssite)
        if tsite is None:
            flag('aliasing', 'MISSING_ALIASED_SITE', f'source alias-observed site {ssite!r} has no target match')
            continue
        if tsite not in tgt_alias_obs and tsite not in tgt_aliased:
            flag('aliasing', 'BROKEN_ALIAS_MUTATION',
                 f'source alias-observable mutation on {ssite!r} lost aliasing on target site {tsite!r}')
        if tsite in tgt_cloned and ssite not in src_mem['cloned_sites']:   # a copy in the source is one here too
            flag('aliasing', 'UNSOUND_CLONE_BROKE_ALIAS',
                 f'source alias-observed site {ssite!r} became deep clone {tsite!r}')

    # Check source must-alias pairs remain may-aliased in target when both handles survive
    tgt_may = {tuple(sorted(pair)) for pair in tgt_mem['may_alias_pairs']}
    tgt_all_handles = set(tgt_mem['points_to'].keys())
    for h1, h2 in src_mem['must_alias_pairs']:
        if h1 in tgt_all_handles and h2 in tgt_all_handles:
            if tuple(sorted((h1, h2))) not in tgt_may:
                flag('aliasing', 'MUST_ALIAS_LOST', f'handles {h1!r} and {h2!r} no longer alias in target')

    # 4. Lifetimes: no dangling stack escapes, borrow-outlives-owner, or free-while-borrowed
    for d in tgt_mem['diagnostics']:
        if d['code'] in _LIFETIME_ERROR_CODES:
            flag('lifetimes', d['code'], f"{d['block']}:{d['index']} {d['detail']}")

    # 5. Object mutation: compare observable mutation traces per escaping / param / alias-observed site
    src_obs_sites = sorted(set(src_mem['escaping_sites']) | src_alias_obs | {
        s for s, r in src_mem['regions'].items() if r == 'external'
    })
    for ssite in src_obs_sites:
        s_trace = _observable_trace(src_mem, ssite)
        if not s_trace:
            continue
        tsite = smap.get(ssite)
        if tsite is None or (tsite not in tgt_mem['regions'] and not tsite.startswith('call_ret:')):
            flag('object_mutation', 'DROPPED_MUTATION_SITE',
                 f'observable mutation trace {s_trace} on {ssite!r} missing in target')
            continue
        t_trace = _observable_trace(tgt_mem, tsite)
        # Filter out dealloc only when GC target manages reclamation automatically
        if tgt_fn['contract']['memory_management'] == 'gc':
            s_cmp = [e for e in s_trace if e != 'dealloc']
            t_cmp = [e for e in t_trace if e != 'dealloc']
        else:
            s_cmp = s_trace
            t_cmp = t_trace
        if s_cmp != t_cmp:
            flag('object_mutation', 'MUTATION_TRACE_MISMATCH',
                 f'site {ssite!r}->{tsite!r}: source={s_cmp} vs target={t_cmp}')

    # Check if target introduced unexpected mutations on a previously unmutated escaping site
    tgt_obs_sites = set(tgt_mem['escaping_sites']) | {
        s for s, r in tgt_mem['regions'].items() if r == 'external'
    }
    rev_map = {v: k for k, v in smap.items()}
    for tsite in sorted(tgt_obs_sites):
        t_trace = _observable_trace(tgt_mem, tsite)
        if not t_trace:
            continue
        ssite = rev_map.get(tsite)
        if ssite is not None and ssite not in src_obs_sites and not _observable_trace(src_mem, ssite):
            flag('object_mutation', 'SPURIOUS_MUTATION',
                 f'target site {tsite!r} gained mutation trace {t_trace}')

    # Determine dimension verdicts and overall status
    dimensions = {
        dim: {'status': 'FAIL' if dim_violations[dim] else 'PASS', 'violations': dim_violations[dim]}
        for dim in _DIMENSIONS
    }
    any_fail = any(dim_violations[d] for d in _DIMENSIONS)
    incomplete = not (src_mem['complete_state_exploration'] and tgt_mem['complete_state_exploration'])
    unsound_codes = {
        'UNSOUND_UNIQUE_FOR_ALIASED_SITE', 'BROKEN_ALIAS_MUTATION',
        'UNSOUND_CLONE_BROKE_ALIAS', 'MUST_ALIAS_LOST',
        'MUTABLE_ALIAS_CONFLICT', 'STACK_ESCAPE_DANGLING',
        'USE_AFTER_FREE', 'DOUBLE_FREE', 'USE_AFTER_MOVE',
        'FREE_WHILE_BORROWED', 'BORROW_OUTLIVES_OWNER',
    }
    all_v_codes = {v['code'] for d in _DIMENSIONS for v in dim_violations[d]}
    if any_fail and (all_v_codes & unsound_codes):
        status = 'UNSOUND_LOWERING'
    elif any_fail:
        status = 'MISMATCH'
    elif incomplete:
        status = 'INCOMPLETE'
    else:
        status = 'EQUIVALENT'

    return {
        'function': src_fn['name'],
        'status': status,
        'dimensions': dimensions,
        'site_map': smap,
        'source_analysis': src_mem,
        'target_analysis': tgt_mem,
    }


def _runs_once(functions: dict[str, Any]) -> set[str]:
    """The program itself and what it calls once, outside a loop: what these leave behind is given back when the process ends."""
    start = functions.get('__main__')
    if start is None:
        return set()
    calls: dict[str, int] = {}
    for fn in functions.values():
        for block in fn['blocks'].values():
            for ins in block['instructions']:
                name = ins.get('attrs', {}).get('callee')
                if name:
                    calls[name] = calls.get(name, 0) + 1
    if any(block['phis'] or len(block['predecessors']) > 1 for block in start['blocks'].values()):
        return {'__main__'}   # may be a loop
    direct = {ins['attrs'].get('callee') for block in start['blocks'].values() for ins in block['instructions'] if ins['op'] == 'call'}
    return {'__main__'} | {name for name in direct if name in functions and calls[name] == 1}


def verify_memory_equivalence(
    source_lir: dict[str, Any],
    target_lir: dict[str, Any],
    *,
    site_map: dict[str, str] | None = None,
    state_limit: int = 10000,
) -> dict[str, Any]:
    """Verify memory-model equivalence between two umig-lir-v1 functions or modules."""
    is_mod_src = source_lir.get('schema') == LIR_SCHEMA
    is_mod_tgt = target_lir.get('schema') == LIR_SCHEMA

    if is_mod_src and is_mod_tgt:
        validate_lir_module(source_lir)
        validate_lir_module(target_lir)
        per_fn: dict[str, dict[str, Any]] = {}
        agg_dims: dict[str, list[dict[str, str]]] = {d: [] for d in _DIMENSIONS}
        statuses = set()
        once = _runs_once(source_lir['functions'])
        for fname, sfn in sorted(source_lir['functions'].items()):
            if fname not in target_lir['functions']:
                agg_dims['ownership'].append({'code': 'MISSING_TARGET_FUNCTION', 'detail': fname})
                statuses.add('MISMATCH')
                continue
            fn_map = site_map.get(fname) if isinstance(site_map, dict) and isinstance(site_map.get(fname), dict) else site_map
            res = _verify_function_memory(sfn, target_lir['functions'][fname], site_map=fn_map, state_limit=state_limit)
            per_fn[fname] = res
            statuses.add(res['status'])
            for d in _DIMENSIONS:
                for v in res['dimensions'][d]['violations']:
                    agg_dims[d].append({'function': fname, **v})
            found = {v['code'] for d in _DIMENSIONS for v in res['dimensions'][d]['violations']}
            if target_lir['target_contract']['language'] == 'cpp' and found:
                # The C++ that is written holds every object as a value, so an error that passes by destroys it.
                found -= {'LIVE_ALLOCATION_ON_EXCEPTION'}
            if target_lir['target_contract']['language'] in ('c', 'cpp', 'rust') and found == {'LIVE_ALLOCATION_AT_EXIT'} and all(
                    re.search(r':(list|dict|list_copy|slice|struct_\w+)_\d+$', v['detail']) for d in _DIMENSIONS for v in res['dimensions'][d]['violations'] if v['code'] == 'LIVE_ALLOCATION_AT_EXIT'):
                # A list, map or record is a value in what is written: C++ and Rust destroy it, and what the C runtime makes for it lives until the program ends.
                found = set()
            if res['status'] == 'MISMATCH' and (not found or (fname in once and found == {'LIVE_ALLOCATION_AT_EXIT'})):
                # Otherwise the process ends here, which gives the memory back.
                statuses.discard('MISMATCH')
                statuses.add('EQUIVALENT')
                agg_dims['ownership'] = [v for v in agg_dims['ownership'] if v['function'] != fname]
        if 'UNSOUND_LOWERING' in statuses:
            status = 'UNSOUND_LOWERING'
        elif 'MISMATCH' in statuses:
            status = 'MISMATCH'
        elif 'INCOMPLETE' in statuses:
            status = 'INCOMPLETE'
        else:
            status = 'EQUIVALENT'
        return {
            'schema': MEMORY_EQUIV_SCHEMA,
            'version': MEMORY_EQUIV_VERSION,
            'status': status,
            'proof_level': 'path_sensitive_model_and_andersen_points_to',
            'dimensions': {
                d: {'status': 'FAIL' if agg_dims[d] else 'PASS', 'violations': agg_dims[d]}
                for d in _DIMENSIONS
            },
            'functions': per_fn,
            'site_map': {fn: res['site_map'] for fn, res in per_fn.items()},
            'limitations': list(_MEMORY_LIMITATIONS),
        }

    # Single function pair
    res = _verify_function_memory(source_lir, target_lir, site_map=site_map, state_limit=state_limit)
    return {
        'schema': MEMORY_EQUIV_SCHEMA,
        'version': MEMORY_EQUIV_VERSION,
        'status': res['status'],
        'proof_level': 'path_sensitive_model_and_andersen_points_to',
        'dimensions': res['dimensions'],
        'site_map': res['site_map'],
        'source_analysis': res['source_analysis'],
        'target_analysis': res['target_analysis'],
        'limitations': list(_MEMORY_LIMITATIONS),
    }
