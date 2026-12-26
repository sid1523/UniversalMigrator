"""Classify allocation and ownership evidence."""
from __future__ import annotations

from dataclasses import dataclass

from universal_migrator.graph import cyclic_components

from .scalar_ir import SemanticError


@dataclass(frozen=True)
class AllocationFacts:
    object_id: str
    allocator: str | None = None
    deallocator: str | None = None
    lifetime_proven: bool = False
    unique_owner_proven: bool = False
    shared_owners_proven: bool = False
    aliases_complete: bool = False
    escapes: bool | None = None
    mutable_aliases: bool | None = None
    thread_shared: bool | None = None
    synchronization_proven: bool = False
    identity_observable: bool | None = None
    ownership_edges_complete: bool = False
    destruction_order_proven: bool = False
    allocator_equivalence_proven: bool = False
    transfer_proven: bool = False


def analyze_ownership(objects, ownership_edges=()):
    """Consumes frontend-proved facts; never infers exclusivity from spelling.
    Edges represent strong ownership, not arbitrary pointers. Recommendations
    are candidates, never permission to emit native ownership code."""
    objects=list(objects); by={o.object_id:o for o in objects}
    if len(by)!=len(objects): raise SemanticError('DUPLICATE_OBJECT','duplicate allocation IDs')
    graph={k:set() for k in by}
    for a,b in ownership_edges:
        if a not in by or b not in by: raise SemanticError('OWNERSHIP_EDGE_UNKNOWN',f'{a}->{b}')
        graph[a].add(b)
    cycle_members={key for component in cyclic_components(by,graph) for key in component}
    out=[]
    for k,o in sorted(by.items()):
        issues=[]; cycle=k in cycle_members
        for f in ('lifetime_proven','aliases_complete','ownership_edges_complete','destruction_order_proven','allocator_equivalence_proven','transfer_proven'):
            if getattr(o,f) is not True: issues.append(f)
        for f in ('escapes','mutable_aliases','thread_shared','identity_observable'):
            if type(getattr(o,f)) is not bool: issues.append(f+'_unknown')
        if o.unique_owner_proven==o.shared_owners_proven: issues.append('ownership_multiplicity_ambiguous')
        if not o.allocator or not o.deallocator: issues.append('allocator_family_unknown')
        if o.thread_shared and not o.synchronization_proven: issues.append('synchronization_unproven')
        if o.identity_observable: issues.append('identity_preservation_unproven')
        if o.escapes: issues.append('external_escape_requires_review')
        if cycle: issues.append('strong_ownership_cycle')
        if o.mutable_aliases: issues.append('mutable_aliasing_requires_runtime_semantics_review')
        candidate=None
        if not issues:
            candidate='Box' if o.unique_owner_proven and not o.thread_shared else 'Arc' if o.shared_owners_proven and o.thread_shared else 'Rc' if o.shared_owners_proven else None
            if candidate is None: issues.append('thread_transfer_requires_review')
        out.append({'object_id':k,'candidate':candidate,'cycle':cycle,'status':'OWNERSHIP_AMBIGUOUS: MANUAL_REVIEW_REQUIRED' if issues else 'CANDIDATE_ONLY','obligations':issues,'emission_authorized':False})
    return out
