"""Ten reproducible synthetic C->C++ function migrations with actual execution.
Not ten repositories. Cases run in separate processes with UBSan and full output comparison.
"""
import argparse
from pathlib import Path
import json
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import compiler_pipeline.native.flow_engine as flow
import compiler_pipeline.native.semantic_core as core

CASES = {
    'wrap_add':'return x+1u;',
    'wrap_mul':'return x*3u;',
    'identity_rewrite':'return (x+0u)*1u;',
    'conditional':'if(x>7u)return x-7u;return x;',
    'branch_merge':'unsigned y=2u;if(x>7u)y=x;else y+=x;return y;',
    'bounded_while':'unsigned y=0u;while(x>0u&&x<50u){y+=x;x--;}return y;',
    'for_continue':'unsigned y=0u;for(unsigned i=0u;i<10u;i++){if(i==3u)continue;y+=x+i;}return y;',
    'for_break':'unsigned y=x;for(unsigned i=0u;i<10u;i++){if(y==5u)break;y+=i;}return y;',
    'bitwise':'return (x^3u)&255u;',
    'closed_call':'return helper(x);',
}
HARNESS='''\n#include <stdio.h>
int main(void){unsigned n;while(scanf("%u",&n)==1)printf("%u\\n",f(n));return 0;}'''
INPUTS = [str(x)+'\n' for x in (0,1,3,5,7,8,11,49,50,127,255,65535,2147483647,2147483648,4294967295)]


def run():
    rows=[]
    for name,body in CASES.items():
        source=('unsigned helper(unsigned x){return x+3u;}' if name=='closed_call' else '')+'unsigned f(unsigned x){'+body+'}'
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'source.c';path.write_text(source)
            try:
                c,cpp=core.SemanticProfile('c'),core.SemanticProfile('cpp')
                names=['helper','f'] if name=='closed_call' else ['f']
                program=flow.Program(flow.extract(path,c,names,trusted=True))
                result=flow.lower(program,cpp,smt_optimize=True)
                cert=core.differential_verify(source+HARNESS,result['code']+HARNESS,c,cpp,INPUTS,trusted=True)
                row={'name':name,'status':cert['status'],'source_bytes':len(source.encode()),'target_bytes':len(result['code'].encode()),
                     'source_lines':len(source.splitlines()),'target_lines':len(result['code'].splitlines()),
                     'input_cases':len(INPUTS),'matched':sum(x['status']=='MATCH' for x in cert['cases']),
                     'semantic_digest':result['semantic_digest'],'artifact_digest':result['artifact_digest'],
                     'smt_rewrites':sum(x['selected'] for x in result['rewrite_validation']),
                     'certificate':cert,'manual_interventions_after_fixture_selection':0,'retained_ffi_bytes':0,'safe_rust_percentage':None,
                     'runtime_performance':None,'peak_memory':None}
            except (ValueError,OSError) as e:
                row={'name':name,'status':'REJECTED','detail':str(e)}
        rows.append(row);print(name,row['status'],file=sys.stderr,flush=True)
    return {'kind':'synthetic selected-function controls, not upstream repositories',
            'attempted':len(rows),'verified':sum(x['status']=='TESTED_EQUIVALENT' for x in rows),
            'matched_cases':sum(x.get('matched',0) for x in rows),'cases':rows}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('report',type=Path);parser.add_argument('--trusted',action='store_true',required=True)
    args=parser.parse_args();args.report.write_text(json.dumps(run(),indent=2)+'\n')
