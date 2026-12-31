"""Finite, path-sensitive abstract ownership analysis over a supplied CFG.
Tracks allocation identity, pointer copies, nulls, deallocation, escape, leaks and
use-after-free. A diagnostic-free result is NOT a Rust ownership proof. The input
must faithfully encode all pointer events; arbitrary C/C++ extraction is pending.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import compiler_pipeline.native.semantic_core as s


@dataclass(frozen=True)
class Event:
    op: str
    dest: str = ''
    src: str = ''
    site: str = ''
    family: str = ''

@dataclass(frozen=True)
class Block:
    name: str
    events: tuple[Event,...]
    successors: tuple[str,...] = ()

@dataclass(frozen=True)
class State:
    pointers: tuple[tuple[str,str],...] = ()
    allocations: tuple[tuple[str,str,str],...] = () # site, family, live/freed/escaped


def analyze(blocks, entry, *, state_limit=10000):
    blocks=tuple(blocks); cfg={b.name:b for b in blocks}
    if len(cfg)!=len(blocks) or entry not in cfg or type(state_limit) is not int or state_limit<1: raise s.SemanticError('OWNERSHIP_CFG_INVALID','entry, duplicate block or limit')
    if any(x not in cfg for b in blocks for x in b.successors): raise s.SemanticError('OWNERSHIP_CFG_INVALID','unknown successor')
    # Distinct paths are kept separate instead of unioning unrelated pointer facts.
    work=deque([(entry,State())]); seen=set(); issues=set(); terminal=0; incomplete=False; visited=set()
    def issue(b,i,code,detail): issues.add((b,i,code,detail))
    def state(p,a): return State(tuple(sorted(p.items())),tuple(sorted((k,*v) for k,v in a.items())))
    while work:
        name,st=work.popleft()
        if (name,st) in seen: continue
        if len(seen)>=state_limit:
            issue(name,-1,'ANALYSIS_LIMIT','state budget exhausted'); incomplete=True; break
        seen.add((name,st)); visited.add(name); states=[st]; block=cfg[name]
        for i,e in enumerate(block.events):
            nxt=[]
            for cur in states:
                p=dict(cur.pointers); a={k:(f,t) for k,f,t in cur.allocations}
                if e.op=='alloc':
                    if not e.dest or not e.site or e.site in ('@null','@unknown') or not e.family: raise s.SemanticError('OWNERSHIP_EVENT_INVALID',repr(e))
                    if e.site in a:
                        surviving_alias = any(pointer != e.dest and target == e.site for pointer,target in p.items())
                        if a[e.site][1] != 'freed' or surviving_alias:
                            # A new generation must not share a site with a live object or a dangling alias.
                            issue(name,i,'ALLOCATION_SITE_REVISITED',e.site); incomplete=True; continue
                        del a[e.site]
                    # Allocation can fail: both success and null paths must be explored.
                    pn={**p,e.dest:'@null'}
                    for k,(_,status) in a.items():
                        if status=='live' and k not in pn.values(): issue(name,i,'LOST_ALLOCATION',k)
                    nxt.append(state(pn,a)); p[e.dest]=e.site; a[e.site]=(e.family,'live')
                elif e.op in ('copy','null','unknown'):
                    if not e.dest: raise s.SemanticError('OWNERSHIP_EVENT_INVALID',repr(e))
                    p[e.dest]=p.get(e.src,'@unknown') if e.op=='copy' else '@null' if e.op=='null' else '@unknown'
                    if e.op=='copy':
                        v=p[e.dest]
                        if v in a and a[v][1]=='freed':issue(name,i,'POINTER_COPY_AFTER_FREE',v)
                        elif v=='@unknown':issue(name,i,'POINTER_VALUE_UNKNOWN',e.src);incomplete=True
                elif e.op in ('assume_nonnull','assume_null'):
                    v=p.get(e.src,'@unknown')
                    if v=='@unknown': issue(name,i,'POINTER_VALUE_UNKNOWN',e.src); incomplete=True; continue
                    if v in a and a[v][1]=='freed':issue(name,i,'POINTER_TEST_AFTER_FREE',v)
                    if (v!='@null')!=(e.op=='assume_nonnull'): continue
                elif e.op in ('read','write','free','escape'):
                    v=p.get(e.src,'@unknown')
                    if v=='@unknown': issue(name,i,'POINTER_VALUE_UNKNOWN',e.src); incomplete=True; continue
                    if v=='@null':
                        if e.op not in ('free','escape'): issue(name,i,'NULL_DEREFERENCE',e.src)
                        nxt.append(state(p,a)); continue
                    family,status=a[v]
                    if status=='freed': issue(name,i,'DOUBLE_FREE' if e.op=='free' else 'USE_AFTER_FREE',v)
                    elif status=='escaped': issue(name,i,'ESCAPED_POINTER_EFFECT_UNKNOWN',v); incomplete=True
                    elif e.op=='free':
                        if e.family!=family: issue(name,i,'ALLOCATOR_MISMATCH',v)
                        a[v]=(family,'freed')
                    elif e.op=='escape':
                        a[v]=(family,'escaped'); issue(name,i,'ESCAPE_REQUIRES_REVIEW',v); incomplete=True
                else: raise s.SemanticError('OWNERSHIP_EVENT_UNSUPPORTED',e.op)
                # Detect live allocations that became unreachable through modeled pointers.
                for k,(_,status) in a.items():
                    if status=='live' and k not in p.values(): issue(name,i,'LOST_ALLOCATION',k)
                nxt.append(state(p,a))
            states=sorted(set(nxt), key=lambda st: (st.pointers, st.allocations))
            if len(states)>state_limit:
                issue(name,i,'ANALYSIS_LIMIT','in-block path budget exhausted'); incomplete=True; states=[]; break
        for st in states:
            if not block.successors:
                terminal+=1
                for site,_,status in st.allocations:
                    if status=='live': issue(name,len(block.events),'LIVE_ALLOCATION_AT_EXIT',site)
            else:
                for successor in sorted(set(block.successors)): work.append((successor,st))
    diagnostics=[{'block':b,'event':i,'code':c,'detail':d} for b,i,c,d in sorted(issues)]
    return {'status':'MANUAL_REVIEW_REQUIRED' if issues or incomplete or not terminal else 'NO_ISSUE_IN_MODELED_EVENTS','states_explored':len(seen),'terminal_states':terminal,'visited_blocks':sorted(visited),'complete_state_exploration':not incomplete,'diagnostics':diagnostics,'emission_authorized':False,'limitations':['input CFG must contain every relevant pointer operation and branch constraint','no pointer arithmetic, field-sensitive aliasing, concurrency, realloc, destructor or interprocedural extraction','site reuse requires deallocation and no surviving aliases, including on allocation failure','no ownership equivalence proof']}
