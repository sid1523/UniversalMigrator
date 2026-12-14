"""Compare two repository snapshots without executing code or trusting plans."""
import argparse
from pathlib import Path
import hashlib
import json
import sys
from .model import Graph, SCHEMA
from .engine import plan, TARGET_SCOPED_DIAGNOSTICS
from .inventory import read_manifest
from migration_io import json_bytes, write_new_file


def restore(r):
    keys=('schema','nodes','edges','diagnostics','cycles')
    core={k:r[k] for k in keys}
    digest=hashlib.sha256(json.dumps(core,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if core['schema']!=SCHEMA or digest!=r.get('digest'): raise ValueError('graph schema or digest mismatch')
    if not isinstance(core['nodes'],dict) or any(not isinstance(core[k],list) for k in ('edges','diagnostics','cycles')): raise ValueError('invalid graph shape')
    if len(core['nodes'])>1000000 or len(core['edges'])>4000000 or len(core['diagnostics'])>4000000: raise ValueError('graph budget exceeded')
    graph=Graph()
    for ident,node in core['nodes'].items():
        if not isinstance(ident,str) or not ident or not isinstance(node,dict) or not isinstance(node.get('kind'),str) or not node['kind']: raise ValueError('invalid graph node')
        attrs=dict(node); kind=attrs.pop('kind'); graph.node(ident,kind,**attrs)
    for e in core['edges']:
        if not isinstance(e,dict) or set(e)!={'source','target','kind','evidence'} or any(not isinstance(v,str) for v in e.values()): raise ValueError('invalid graph edge')
        graph.edge(**e)
    for d in core['diagnostics']:
        if not isinstance(d,dict) or set(d)!={'owner','code','detail'} or any(not isinstance(v,str) for v in d.values()): raise ValueError('invalid graph diagnostic')
        if d['owner'] not in graph.nodes: raise ValueError('orphan diagnostic')
        graph.diag(**d)
    # Rebuild derived SCCs and canonical sets; a self-consistent digest alone
    # cannot make duplicate records or fabricated cycles valid.
    if graph.report()['digest']!=digest: raise ValueError('noncanonical or inconsistent graph report')
    return graph


def compare(before,after):
    a,b=restore(before),restore(after)
    old={r['target']:r for r in plan(a)}; new={r['target']:r for r in plan(b)}
    added=sorted(b.nodes.keys()-a.nodes.keys()); removed=sorted(a.nodes.keys()-b.nodes.keys())
    changed=sorted(k for k in a.nodes.keys()&b.nodes.keys() if a.nodes[k]!=b.nodes[k])
    changed_nodes=set(added)|set(removed)|set(changed)
    from collections import defaultdict
    scoped=defaultdict(set)
    for e in a.edges^b.edges:
        if e.kind=='compiler-link-candidate': scoped[e.evidence].add(e.source)
        else: changed_nodes.add(e.source)
    for d in a.diagnostics^b.diagnostics:
        if d.code in TARGET_SCOPED_DIAGNOSTICS: scoped[d.detail].add(d.owner)
        else: changed_nodes.add(d.owner)
    targets=[]
    for t in sorted(old.keys()|new.keys()):
        x,y=old.get(t),new.get(t)
        status='added' if x is None else 'removed' if y is None else 'affected' if x['input_fingerprint']!=y['input_fingerprint'] else 'unchanged_evidence'
        closure=set((x or {}).get('closure_nodes',[]))|set((y or {}).get('closure_nodes',[]))|{'repository'}
        targets.append({'target':t,'status':status,'changed_evidence':sorted((closure&changed_nodes)|(closure&scoped[t]))})
    return {'schema':'repository-impact-v1','before':before['digest'],'after':after['digest'],'added_nodes':added,'removed_nodes':removed,'changed_nodes':changed,'targets':targets,'scope':'candidate graph only; unchanged evidence is not build or behavioral equivalence'}


def main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository impact'); p.add_argument('before',type=Path); p.add_argument('after',type=Path); p.add_argument('output',type=Path)
    a=p.parse_args(argv)
    try:
        read=lambda path: read_manifest(path,128*1024*1024)
        result=compare(read(a.before),read(a.after)); write_new_file(a.output,json_bytes(result)); return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        print('impact rejected: '+str(exc),file=sys.stderr); return 2
