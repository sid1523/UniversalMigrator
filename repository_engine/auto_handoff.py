"""Propose a strict native export from observed C/C++ library definitions.

This does not execute any program or approve semantic lowering. The existing
native flow command must independently re-extract and verify every function.
"""
import hashlib
import re
from collections import defaultdict
from pathlib import Path

from compiler_pipeline.native.flow_engine import selection_name
from compiler_pipeline.native.semantic_core import ident

from .engine import plan_target
from .handoff import native_flow_manifest
from .inventory import read_regular

_OPERATOR_SYM_RE = re.compile(r'(?:^|::)operator(?:[^A-Za-z0-9_]|$)')


def propose(graph,root,target_id,target_profile):
    root=Path(root).resolve(); target=graph.nodes.get(target_id,{})
    if target.get('kind')!='target' or target.get('target_type') not in ('library','static_library','shared_library','object_library'): raise ValueError('automatic selection supports native library targets only')
    p=plan_target(graph, target_id)
    closure=set(p['closure_nodes'])
    targets={n for n in closure if graph.nodes[n]['kind']=='target'}
    sources={e.target for e in graph.edges if e.source in targets and e.kind in ('source','source-candidate') and graph.nodes[e.target]['kind']=='file' and graph.nodes[e.target].get('language') in ('c','cpp')}
    if not sources: raise ValueError('no native translation units in target closure')
    if any(graph.nodes[t].get('target_type') not in ('library','static_library','shared_library','object_library') for t in targets): raise ValueError('non-library target in closure')
    # All local files named by the target and compiler evidence must still
    # match the analyzed snapshot. This is not an atomic filesystem attestation.
    for fid in p['candidate_files']:
        n=graph.nodes[fid]; path=root/n['path']
        if not path.resolve().is_relative_to(root) or not n.get('sha256') or hashlib.sha256(read_regular(path,max(1,n['size']))).hexdigest()!=n['sha256']:
            raise ValueError('snapshot changed or unverified: '+n['path'])
    observations=defaultdict(list); definitions=defaultdict(list); calls=defaultdict(list)
    for e in graph.edges:
        if e.source in sources and e.kind=='compiler-observation': observations[e.source].append(e.target)
        elif e.kind=='declares-symbol': definitions[e.source].append(graph.nodes[e.target])
        elif e.kind=='observed-call': calls[e.source].append(graph.nodes[e.target])
    selected=[]; all_names=set(); all_mangled=set()
    for fid in sorted(sources):
        candidates=observations[fid]
        if len(candidates)!=1: raise ValueError('missing or ambiguous compiler inventory: '+fid)
        rid=candidates[0]; defs=definitions[rid]
        if not defs: raise ValueError('no observed definitions: '+fid)
        names=[]
        for fn in defs:
            name=fn['symbol']; mangled=fn.get('mangled')
            if not isinstance(name,str) or not name: raise ValueError('invalid observed symbol name: '+repr(name))
            if _OPERATOR_SYM_RE.search(name): raise ValueError('operator symbol requires explicit migration review: '+name)
            if '<' in name or '>' in name: raise ValueError('template symbol requires explicit migration review: '+name)
            if mangled is not None and mangled in all_mangled: raise ValueError('duplicate mangled symbol: '+mangled)
            ident(name.rsplit('::',1)[-1])
            selector = mangled if mangled and mangled != name else name
            selection_name(selector)
            if not fn.get('signature') or selector in all_names:
                raise ValueError('unsupported/ambiguous automatic function selection: '+name)
            all_names.add(selector); names.append(selector)
            if mangled is not None: all_mangled.add(mangled)
        # Initializers aren't selectable functions; reject observed initializer calls.
        if any(c['caller'].startswith('<initializer>') for c in calls[rid]): raise ValueError('global initializer call requires explicit migration review: '+fid)
        selected.append({'file':graph.nodes[fid]['path'],'functions':sorted(names)})
    manifest=native_flow_manifest(graph,root,target_id,selected,target_profile)
    return manifest,{'schema':'native-selection-evidence-v1','target':target_id,'input_fingerprint':p['input_fingerprint'],'translation_units':sorted(sources),'functions':sorted(all_names),'blockers':p['blockers'],'authorization':False,'scope':'all reported definitions in candidate native library units; global state, ABI, configuration and completeness require strict native flow validation; not whole-library equivalence'}
