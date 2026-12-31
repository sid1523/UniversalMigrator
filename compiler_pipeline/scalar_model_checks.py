"""Compare fixed-width scalar IR over the declared input domain."""
from __future__ import annotations

import random

from .scalar_ir import (
    SemanticError,
    _evaluate_validated,
    _interval,
    _ir_to_dict,
    digest,
    validate_ir,
)


def generate_cases(fn, *, count=64, seed=0):
    if type(count) is not int or not 1<=count<=10000: raise SemanticError('CASE_COUNT_INVALID',str(count))
    params=validate_ir(fn); rng=random.Random(seed); names=list(params); limits=[_interval(params[n].type,params[n].bounds) for n in names]
    base=[min(hi,max(lo,0)) for lo,hi in limits]; rows=[tuple(base)]
    for i,(lo,hi) in enumerate(limits):
        for v in dict.fromkeys(v for v in (lo,lo+1,-1,0,1,hi-1,hi) if lo<=v<=hi):
            row=base.copy(); row[i]=v; rows.append(tuple(row))
    rows.extend([tuple(lo for lo,hi in limits),tuple(hi for lo,hi in limits)])
    # deterministic independent random values, then dedup; count is upper bound
    rows.extend(tuple(rng.randint(lo,hi) for lo,hi in limits) for _ in range(count))
    return [dict(zip(names,row)) for row in list(dict.fromkeys(rows))[:count]]


def verify_models(source, target, *, exhaustive_limit=10000, count=256, seed=0):
    """Compare two pure IR functions over the same declared domain. A mismatch is
    shrunk deterministically toward zero/boundaries. Model-only, never native proof.
    Exceptions/undefined behavior are inconclusive, even if their labels match.
    """
    import itertools
    import math
    a=validate_ir(source); b=validate_ir(target)
    if [(k,p.type,_interval(p.type,p.bounds)) for k,p in a.items()]!=[(k,p.type,_interval(p.type,p.bounds)) for k,p in b.items()] or source.returns!=target.returns:
        raise SemanticError('MODEL_SIGNATURE_MISMATCH','types, names and declared domains must match')
    if type(exhaustive_limit) is not int or not 0<=exhaustive_limit<=100000: raise SemanticError('LIMIT_INVALID',str(exhaustive_limit))
    if type(count) is not int or not 1<=count<=10000: raise SemanticError('CASE_COUNT_INVALID',str(count))
    # Exhaustive enumeration only for small finite domains; otherwise sample.
    # An error in either model makes that observation inconclusive.
    names=list(a); limits={k:_interval(p.type,p.bounds) for k,p in a.items()}; size=math.prod(hi-lo+1 for lo,hi in limits.values())
    exhaustive=size<=exhaustive_limit
    rows=(dict(zip(names,v)) for v in itertools.product(*(range(lo,hi+1) for lo,hi in limits.values()))) if exhaustive else iter(generate_cases(source,count=count,seed=seed))
    def observation(fn,row,params):
        try: return {'value':_evaluate_validated(fn,row,params)}
        except SemanticError as e: return {'error':e.code}
    def compare(row):
        x,y=observation(source,row,a),observation(target,row,b)
        status='INCONCLUSIVE' if 'error' in x or 'error' in y else 'MATCH' if x==y else 'MISMATCH'
        return {'input':dict(row),'source':x,'target':y,'status':status}
    def shrink(row):
        row=dict(row); attempts=0
        for _ in range(4):
            changed=False
            for k in names:
                lo,hi=limits[k]; v=row[k]; anchor=max(lo,min(hi,0)); options=[anchor,max(lo,min(hi,-1)),max(lo,min(hi,1)),lo,hi]
                mid=v
                while mid!=anchor and len(options)<140:
                    mid=anchor+(mid-anchor)//2 if mid>anchor else anchor-((anchor-mid)//2)
                    options.append(mid)
                for c in sorted(set(options),key=lambda n:(abs(n-anchor),n)):
                    if abs(c-anchor)>=abs(v-anchor): continue
                    candidate={**row,k:c}; attempts+=1
                    if compare(candidate)['status']=='MISMATCH': row=candidate;changed=True;break
            if not changed: break
        return compare(row),attempts
    stats={'MATCH':0,'MISMATCH':0,'INCONCLUSIVE':0}; witness=None; attempts=0
    for row in rows:
        result=compare(row); stats[result['status']]+=1
        if result['status']=='MISMATCH': witness,attempts=shrink(row); break
    status='MISMATCH' if witness else 'INCONCLUSIVE' if stats['INCONCLUSIVE'] else 'EXHAUSTIVE_MODEL_MATCH' if exhaustive else 'SAMPLED_MODEL_MATCH'
    report={'status':status,'domain_size':size,'exhaustive_requested':exhaustive,'exhaustive_completed':exhaustive and sum(stats.values())==size,'counts':stats,'counterexample':witness,'shrink_attempts':attempts,'native_proof':False,'source_ir_digest':digest(_ir_to_dict(source)),'target_ir_digest':digest(_ir_to_dict(target))}
    report['certificate_digest']=digest(report); return report
