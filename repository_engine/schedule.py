"""Deterministic dependency-first scheduling of candidate target components.

A schedule is a work queue, not permission to build or migrate. Mutually
recursive targets remain atomic; unresolved evidence remains attached.
"""
import argparse
import heapq
import sys
from collections import defaultdict
from pathlib import Path

from universal_migrator.graph import cyclic_components
from universal_migrator.io import json_bytes, write_new_file

from .engine import iter_plans
from .impact import restore
from .inventory import read_manifest


def dependency_components(dependencies):
    """Return strongly connected groups in dependency order, with parallel waves."""
    wanted = set(dependencies)
    adjacency = {target: required & wanted for target, required in dependencies.items()}
    groups = [sorted(group) for group in cyclic_components(wanted, adjacency)]
    assigned = {target for group in groups for target in group}
    groups.extend([target] for target in wanted - assigned)
    groups.sort()
    owner = {target: index for index, group in enumerate(groups) for target in group}

    needs = [set() for _ in groups]
    for target, required in adjacency.items():
        component = owner[target]
        for dependency in required:
            parent = owner[dependency]
            if component != parent:
                needs[component].add(parent)
    users = defaultdict(list)
    for component, required in enumerate(needs):
        for parent in required:
            users[parent].append(component)

    remaining = [len(required) for required in needs]
    queue = [index for index, count in enumerate(remaining) if count == 0]
    heapq.heapify(queue)
    waves = [0] * len(groups)
    order = []
    while queue:
        component = heapq.heappop(queue)
        order.append(component)
        for user in users.get(component, ()):
            waves[user] = max(waves[user], waves[component] + 1)
            remaining[user] -= 1
            if remaining[user] == 0:
                heapq.heappush(queue, user)
    if len(order) != len(groups):
        raise RuntimeError('component condensation failed')
    return [{'component': i, 'members': groups[i], 'requires_components': sorted(needs[i]),
             'parallel_wave': waves[i]} for i in order]


def schedule(graph, selected=None, *, before=None):
    targets = {n for n, node in graph.nodes.items() if node['kind'] == 'target'}
    if selected is not None and (not selected or set(selected)-targets): raise ValueError('unknown or empty target selection')
    # Closures already include indirect project-owned dependency links.
    plans, dependencies = {}, {}
    for p in iter_plans(graph, summary_only=True):
        t = p['target']
        dependencies[t] = targets.intersection(p.pop('closure_nodes')) - {t}
        plans[t] = p
    wanted = targets if selected is None else set(selected).union(*(dependencies[t] for t in selected))
    old = {p['target']: p['input_fingerprint'] for p in iter_plans(before, summary_only=True)} if before is not None else {}
    # Changed evidence is not a reuse authorization. Dependencies of affected
    # targets are listed even when unchanged; build validation remains mandatory.
    batches=[]
    for component in dependency_components({t:dependencies[t] for t in wanted}):
        members=component.pop('members')
        blockers=sorted({b for t in members for b in plans[t]['blockers']})
        changed=any(old.get(t)!=plans[t]['input_fingerprint'] for t in members)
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
