"""Explicit, fail-closed handoff to the existing strict native pipeline.
A handoff is a selected-function export request, never a full repository claim.
"""
import hashlib
from pathlib import Path

from compiler_pipeline.native.build_context import load
from compiler_pipeline.native.flow_engine import selection_name
from compiler_pipeline.native.project_migration import profile, selection_path
from compiler_pipeline.scalar_ir import host_abi

from .engine import target_closures
from .inventory import read_regular


def native_flow_manifest(graph, root, target_id, selections, target_profile):
    root=Path(root).resolve(); t=graph.nodes.get(target_id,{})
    if t.get('kind')!='target': raise ValueError('unknown target')
    target=profile(target_profile)
    if target.language not in ('c','cpp','rust'): raise ValueError('native flow target required')
    if not selections: raise ValueError('explicit function selections required')
    # Use the exact same target membership rules as reporting and auto-handoff.
    _, closure = next(target_closures(graph, target=target_id))
    files = {node for node in closure if graph.nodes[node]['kind'] == 'file'}
    result=[]; seen=set(); dbs={}
    for e in graph.edges:
        if e.kind=='declares' and graph.nodes[e.source]['kind']=='project' and graph.nodes[e.target]['kind']=='compile-unit':
            dbs.setdefault(e.target,[]).append(graph.nodes[e.source]['manifest'])
    contexts={}
    for e in graph.edges:
        if e.kind=='source' and graph.nodes[e.source]['kind']=='compile-unit': contexts.setdefault(e.target,set()).update(dbs.get(e.source,[]))
    for entry in selections:
        path=selection_path(root,entry,extras=('compile_database','abi'),name_validator=selection_name)
        rel=path.relative_to(root).as_posix(); fid='file:'+rel
        if fid not in files or fid in seen: raise ValueError('selection outside target or duplicate: '+rel)
        seen.add(fid); f=graph.nodes[fid]
        if f['language'] not in ('c','cpp'): raise ValueError('compile database handoff requires C/C++')
        db=entry.get('compile_database')
        possible=contexts.get(fid,set())
        if db is None and len(possible)==1: db=next(iter(possible))
        if db not in possible: raise ValueError('missing or ambiguous compile database for '+rel)
        dbnode=graph.nodes.get('file:'+db,{})
        for candidate,node in ((path,f),(root/db,dbnode)):
            if not node.get('sha256') or hashlib.sha256(read_regular(candidate, max(node.get('size',0),1))).hexdigest()!=node['sha256']:
                raise ValueError('snapshot changed: '+str(candidate.relative_to(root)))
        # Reuse the original strict flags/profile validation. This does not run clang.
        context=load(root,rel,database=db,abi=entry.get('abi',host_abi()))
        if context.profile.language!=f['language']: raise ValueError('language mismatch: '+rel)
        result.append({'file':rel,'functions':sorted(entry['functions']),'compile_database':db,'abi':entry.get('abi',host_abi())})
    return {'target_profile':target_profile,'selections':sorted(result,key=lambda e:e['file'])}
