"""Compare two repository snapshots without executing code or trusting plans."""
import argparse
import sys
from collections import defaultdict
from pathlib import Path

from universal_migrator.io import json_bytes, write_new_file

from .engine import TARGET_SCOPED_DIAGNOSTICS, iter_plans
from .inventory import read_manifest
from .model import SCHEMA, Graph


def restore(r):
    keys=('schema','nodes','edges','diagnostics','cycles')
    core={k:r[k] for k in keys}
    if core['schema'] != SCHEMA:
        raise ValueError('graph schema or digest mismatch')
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
    canonical = graph.report()
    if canonical.pop('digest') != r.get('digest'):
        raise ValueError('graph schema or digest mismatch')
    if canonical != core:
        raise ValueError('noncanonical or inconsistent graph report')
    return graph


def compare(before,after):
    a,b=restore(before),restore(after)
    added=sorted(b.nodes.keys()-a.nodes.keys()); removed=sorted(a.nodes.keys()-b.nodes.keys())
    changed=sorted(k for k in a.nodes.keys()&b.nodes.keys() if a.nodes[k]!=b.nodes[k])
    changed_nodes=set(added)|set(removed)|set(changed)
    scoped=defaultdict(set)
    for e in a.edges^b.edges:
        if e.kind=='compiler-link-candidate': scoped[e.evidence].add(e.source)
        else: changed_nodes.add(e.source)
    for d in a.diagnostics^b.diagnostics:
        if d.code in TARGET_SCOPED_DIAGNOSTICS: scoped[d.detail].add(d.owner)
        else: changed_nodes.add(d.owner)
    # Both iterators yield sorted targets. Keep only the current pair of
    # closures, even when every target includes the same large project.
    old, new = (iter_plans(graph, summary_only=True) for graph in (a, b))
    left, right = next(old, None), next(new, None)
    targets = []
    while left or right:
        t = min(plan['target'] for plan in (left, right) if plan)
        x = left if left and left['target'] == t else None
        y = right if right and right['target'] == t else None
        status='added' if x is None else 'removed' if y is None else 'affected' if x['input_fingerprint']!=y['input_fingerprint'] else 'unchanged_evidence'
        closure = {'repository'}
        if x:
            closure.update(x['closure_nodes'])
            left = next(old, None)
        if y:
            closure.update(y['closure_nodes'])
            right = next(new, None)
        evidence = (closure & changed_nodes) | closure.intersection(scoped.get(t, ()))
        targets.append({'target': t, 'status': status, 'changed_evidence': sorted(evidence)})
    return {'schema':'repository-impact-v1','before':before['digest'],'after':after['digest'],'added_nodes':added,'removed_nodes':removed,'changed_nodes':changed,'targets':targets,'scope':'candidate graph only; unchanged evidence is not build or behavioral equivalence'}


def main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository impact'); p.add_argument('before',type=Path); p.add_argument('after',type=Path); p.add_argument('output',type=Path)
    a=p.parse_args(argv)
    try:
        read=lambda path: read_manifest(path,128*1024*1024)
        result=compare(read(a.before),read(a.after)); write_new_file(a.output,json_bytes(result)); return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        print('impact rejected: '+str(exc),file=sys.stderr); return 2
