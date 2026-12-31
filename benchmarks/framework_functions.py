"""Generate each supported typed Python function route twice and record digests."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from universal_migrator.frameworks.functions import PARAMETERS, FUNCTION_IMPORTS, lower_function
from universal_migrator.frameworks.migration import OPERATIONS,TYPES


def report():
    rows=[]
    for op,params in PARAMETERS.items():
        for source,(module,symbol,_) in FUNCTION_IMPORTS.items():
            if source not in OPERATIONS[op]: continue
            imp=f'from {module} import {symbol}' if symbol else f'import {module}'
            text=f'{imp}\ndef calculate({", ".join(params)}):\n    return {OPERATIONS[op][source]}\n'
            for target in OPERATIONS[op]:
                for typ in TYPES[op]:
                    args=(source,target,text,typ)
                    files=lower_function(*args)
                    if files!=lower_function(*args): raise RuntimeError('nondeterministic generation')
                    rows.append({'operation':op,'source':source,'target':target,'type':typ,
                        'source_sha256':hashlib.sha256(text.encode()).hexdigest(),
                        'files':{k:hashlib.sha256(v).hexdigest() for k,v in sorted(files.items())}})
    return {'count':len(rows),'kind':'Python function source generation only; overlaps fragment routes, not additive','routes':rows}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);args=p.parse_args()
    data=report();args.output.write_text(json.dumps(data,indent=2)+'\n');print(data['count'])
