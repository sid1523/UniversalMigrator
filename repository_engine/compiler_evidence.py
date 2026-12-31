"""Import the existing compiler_pipeline API report, without executing a compiler.
Reports are externally supplied observations, not authenticated proof artifacts.
"""
import hashlib
import json
from pathlib import Path


def _id(prefix, record):
    return prefix+hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def attach(graph, root, payload):
    root=Path(root).resolve()
    if not isinstance(payload,dict) or payload.get('status')!='COMPILER_AST_INVENTORY': raise ValueError('expected compiler API inventory report')
    if not isinstance(payload.get('compiler_version'),str) or not payload['compiler_version'].strip(): raise ValueError('missing compiler version')
    args=payload.get('compiler_arguments'); deps=payload.get('dependency_sha256')
    if not isinstance(args,list) or not args or not all(isinstance(a,str) for a in args) or not isinstance(deps,dict): raise ValueError('missing compiler source/dependency provenance')
    def local(value):
        if not isinstance(value,str) or not Path(value).is_absolute(): return None
        try: return 'file:'+Path(value).resolve().relative_to(root).as_posix()
        except (ValueError,OSError,RuntimeError): return None
    source=local(args[-1]); node=graph.nodes.get(source,{})
    if node.get('language') not in ('c','cpp') or not node.get('sha256') or node.get('sha256')!=payload.get('source_sha256'): raise ValueError('compiler report source missing, outside repository, or changed')
    if deps.get(args[-1])!=node['sha256']: raise ValueError('compiler report lacks matching source dependency hash')
    external=[]; locals_=[]
    for path,digest in sorted(deps.items()):
        if not isinstance(path,str) or not Path(path).is_absolute() or not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest): raise ValueError('invalid compiler dependency provenance')
        fid=local(path)
        if fid:
            if not isinstance(digest,str) or len(digest)!=64 or graph.nodes.get(fid,{}).get('sha256')!=digest: raise ValueError('compiler report dependency missing or changed: '+fid)
            locals_.append(fid)
        else: external.append(path)
    functions=payload.get('functions'); calls=payload.get('calls')
    if not isinstance(functions,list) or not isinstance(calls,list) or len(functions)+len(calls)>200000: raise ValueError('invalid or oversized compiler report')
    rid=_id('compiler-evidence:',payload)
    if rid in graph.nodes: return rid
    # Validate before graph mutation; unknown call forms remain unknown.
    if any(not isinstance(x,dict) or not isinstance(x.get('symbol'),str) or any(not isinstance(x.get(k),(str,type(None))) for k in ('signature','mangled')) for x in functions): raise ValueError('invalid function record')
    if any(not isinstance(x,dict) or not isinstance(x.get('caller'),str) or any(not isinstance(x.get(k),(str,type(None))) for k in ('caller_signature','symbol','signature','mangled','binding','declaration_file')) for x in calls): raise ValueError('invalid call record')
    graph.node(rid,'compiler-evidence',source=source,source_sha256=node['sha256'],compiler_version=payload.get('compiler_version'),arguments=args,local_dependency_count=len(locals_),external_dependencies=external,provenance='supplied-report-local-hashes-matched',authorization=False)
    graph.edge(source,rid,'compiler-observation')
    for fid in locals_: graph.edge(rid,fid,'compiler-dependency')
    defs={}
    for i,fn in enumerate(functions):
        sid=rid+':definition:'+str(i); graph.node(sid,'compiler-symbol',symbol=fn['symbol'],signature=fn.get('signature'),mangled=fn.get('mangled'),binding='reported-definition',authorization=False)
        graph.edge(rid,sid,'declares-symbol'); defs.setdefault((fn['symbol'],fn.get('signature')),[]).append(sid)
    for i,call in enumerate(calls):
        cid=rid+':call:'+str(i); graph.node(cid,'compiler-call',caller=call['caller'],caller_signature=call.get('caller_signature'),symbol=call.get('symbol'),signature=call.get('signature'),mangled=call.get('mangled'),binding=call.get('binding'),offset=call.get('offset'),macro_expanded=call.get('macro_expanded'),authorization=False)
        graph.edge(rid,cid,'observed-call')
        owner=defs.get((call['caller'],call.get('caller_signature')),[])
        if len(owner)==1: graph.edge(owner[0],cid,'call-site')
        decl=local(call.get('declaration_file'))
        if decl and decl in graph.nodes and call.get('binding')=='compiler_decl': graph.edge(cid,decl,'reported-declaration')
        else: graph.diag(cid,'COMPILER_CALL_BINDING_INCOMPLETE',str(call.get('binding')))
    if external: graph.diag(rid,'EXTERNAL_COMPILER_DEPENDENCIES_UNVERIFIED',str(len(external)))
    graph.diag(rid,'COMPILER_REPORT_NOT_AUTHORIZATION','report imported; external dependencies, linkage and exact build configuration not independently verified')
    return rid


def link_candidates(graph):
    """Match reported mangled+qualified+type identities inside each target closure.

    Linkage (static/internal, weak, ABI, configuration) remains unproven, so
    cross-TU candidates never authorize emission or change the native compiler.
    """
    from collections import defaultdict

    from .engine import target_closures
    from .model import Graph
    defs, calls = defaultdict(list), defaultdict(list)
    pending = Graph(graph.nodes)

    def signature(report, symbol):
        return (graph.nodes[report].get('compiler_version'), symbol['mangled'], symbol['symbol'], symbol['signature'])

    # Idempotent when multiple report batches are attached.
    graph.edges={e for e in graph.edges if e.kind!='compiler-link-candidate'}
    graph.diagnostics={d for d in graph.diagnostics if not d.code.startswith('COMPILER_LINK_CANDIDATE_')}
    for e in graph.edges:
        if graph.nodes[e.source]['kind']!='compiler-evidence': continue
        if e.kind=='declares-symbol':
            n = graph.nodes[e.target]
            if n.get('mangled') and n.get('signature'):
                defs[e.source].append((signature(e.source, n), e.target))
            pending.edge(e.target, graph.nodes[e.source]['source'], 'definition-owner')
        elif e.kind=='observed-call': calls[e.source].append(e.target)
    graph.edges.update(pending.edges)
    pending.edges.clear()
    for tid, closure in target_closures(graph):
        reports = closure & calls.keys()
        if not reports:
            continue
        # Index only definitions visible in this target, once for all its calls.
        local = defaultdict(list)
        for rid in closure & defs.keys():
            for key, symbol in defs[rid]:
                local[key].append(symbol)
        for rid in reports:
            for cid in calls[rid]:
                call=graph.nodes[cid]
                if call.get('binding')!='compiler_decl' or not call.get('mangled') or not call.get('signature'): continue
                found = local.get(signature(rid, call), ())
                if len(found) == 1:
                    pending.edge(cid, found[0], 'compiler-link-candidate', tid)
                else:
                    pending.diag(cid, 'COMPILER_LINK_CANDIDATE_AMBIGUOUS' if found else 'COMPILER_LINK_CANDIDATE_MISSING', tid)
    # A failed aggregate closure budget must not publish partial candidate links.
    graph.edges.update(pending.edges)
    graph.diagnostics.update(pending.diagnostics)
