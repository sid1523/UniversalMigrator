"""Deterministic dependency-first scheduling of candidate target components.

A schedule is a work queue, not permission to build or migrate. Mutually
recursive targets remain atomic; unresolved evidence remains attached.
"""
import argparse
from collections import defaultdict
import heapq
from pathlib import Path
import sys
from .engine import plan
from .model import Graph
from .impact import restore
from .inventory import read_manifest
from migration_io import json_bytes, write_new_file


def dependency_components(dependencies):
    """Return strongly connected groups in dependency order, with parallel waves."""
    wanted=set(dependencies)
    tg=Graph()
    for t in sorted(wanted): tg.node(t,'target')
    for t in sorted(wanted):
        for d in sorted(dependencies[t]&wanted): tg.edge(t,d,'requires')
    groups=tg.scc({'requires'}); assigned={t for g in groups for t in g}
    groups=sorted(groups+[[t] for t in wanted-assigned]); owner={t:i for i,g in enumerate(groups) for t in g}
    needs=[set() for _ in groups]; users=defaultdict(set)
    for e in tg.edges:
        a,b=owner[e.source],owner[e.target]
        if a!=b: needs[a].add(b); users[b].add(a)
    original_needs=[set(n) for n in needs]
    queue=[i for i,n in enumerate(needs) if not n]; heapq.heapify(queue)
    order=[]; level={}
    while queue:
        i=heapq.heappop(queue); order.append(i); level[i]=max((level[j]+1 for j in original_needs[i]),default=0)
        for j in sorted(users[i]):
            needs[j].remove(i)
            if not needs[j]: heapq.heappush(queue,j)
    if len(order)!=len(groups): raise RuntimeError('component condensation failed')
    return [{'component':i,'members':groups[i],'requires_components':sorted(original_needs[i]),
             'parallel_wave':level[i]} for i in order]


def schedule(graph, selected=None, *, before=None):
    plans={p['target']:p for p in plan(graph)}
    if selected is not None and (not selected or set(selected)-plans.keys()): raise ValueError('unknown or empty target selection')
    # Closures already include indirect project-owned dependency links.
    targets=set(plans)
    dependencies={t:(set(p['closure_nodes'])&targets)-{t} for t,p in plans.items()}
    wanted=set(selected) if selected is not None else targets
    wanted=wanted|set().union(*(dependencies[t] for t in wanted)) if wanted else set()
    old={p['target']:p for p in plan(before)} if before is not None else {}
    # Changed evidence is not a reuse authorization. Dependencies of affected
    # targets are listed even when unchanged; build validation remains mandatory.
    batches=[]
    for component in dependency_components({t:dependencies[t] for t in wanted}):
        members=component.pop('members')
        blockers=sorted({b for t in members for b in plans[t]['blockers']})
        changed=any(t not in old or old[t]['input_fingerprint']!=plans[t]['input_fingerprint'] for t in members)
        batches.append({**component,'targets':members,'mutually_dependent':len(members)>1,
                        'evidence_status':'changed_or_new' if changed else 'unchanged_evidence',
                        'blockers':blockers,'authorization':False})
    return {'schema':'repository-schedule-v1','requested_targets':sorted(selected if selected is not None else targets),'components':batches,'target_count':len(wanted),'success_category':None,'scope':'candidate work order only; no compile or semantic authorization'}


def main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository schedule'); p.add_argument('report',type=Path); p.add_argument('output',type=Path); p.add_argument('--target',action='append'); p.add_argument('--before',type=Path)
    a=p.parse_args(argv)
    try:
        read=lambda path: restore(read_manifest(path,128*1024*1024))
        result=schedule(read(a.report),a.target,before=read(a.before) if a.before else None)
        write_new_file(a.output,json_bytes(result)); return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError) as exc:
        print('schedule rejected: '+str(exc),file=sys.stderr); return 2
