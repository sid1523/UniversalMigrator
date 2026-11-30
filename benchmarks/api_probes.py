"""Bounded real installed-source API extraction probes, not migration benchmarks."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from compiler_pipeline.corpus import installed_entries, EXTENSIONS
from compiler_pipeline.api_inventory import inventory


def run(limit=12):
    rows=[];counts=Counter();calls=Counter();features=Counter()
    for origin,path,rel in installed_entries(100):
        lang=EXTENSIONS.get(path.suffix)
        if lang not in ('c','cpp') or path.suffix=='.h' or not path.is_file() or path.stat().st_size>18000 or counts[origin]: continue
        if len(rows)>=limit: break
        counts[origin]+=1
        row={'origin':origin,'path':rel,'language':lang,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        try:
            r=inventory(path,lang,trusted=True,timeout=15)
            row.update(status=r['status'],diagnostics=r.get('diagnostics'),functions=len(r.get('functions',[])),call_sites=len(r['calls']))
            if r['status']=='COMPILER_AST_INVENTORY':
                for call in r['calls']:
                    calls[(lang,call['binding'],call['symbol'] or '<unresolved>')]+=1
                for name,n in r['features'].items(): features[(lang,name)]+=n
        except (OSError,ValueError,subprocess.TimeoutExpired) as e: row.update(status='FAILED',diagnostics=str(e)[:2000])
        rows.append(row)
    return {'scope':'one small installed source file per distribution, default compiler flags, no build dependency resolution; not whole projects', 'attempted':len(rows),'compiler_success':sum(r['status']=='COMPILER_AST_INVENTORY' for r in rows),'rows':rows,
            'api_rank':[{'language':l,'binding':b,'symbol':s,'count':n} for (l,b,s),n in sorted(calls.items(),key=lambda kv:(-kv[1],kv[0]))],
            'feature_rank':[{'language':l,'feature':s,'count':n} for (l,s),n in sorted(features.items(),key=lambda kv:(-kv[1],kv[0]))]}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('report',type=Path);p.add_argument('--trusted',action='store_true',required=True);a=p.parse_args()
    r=run();a.report.write_text(json.dumps(r,indent=2)+'\n');print(r['attempted'],r['compiler_success'])
