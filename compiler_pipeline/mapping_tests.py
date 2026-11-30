"""Generate differential C/C++ tests directly from existing adapter templates.
Only defined fixture domains; this is not translator integration or universal proof.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from adapter_catalogs import c, cpp


def fixtures():
    # Integer arithmetic uses unsigned inputs with nonzero divisors and valid shifts.
    for op in sorted(set(c.OPERATIONS) & set(cpp.OPERATIONS)):
        if op.startswith(('integer.', 'compare.', 'bool.')):
            expr = {'a':'a','b':'b','x':'a'}
            yield op, expr, 'unsigned a=values[i], b=1u+(i%7u);', 'printf("%llu\\n", (unsigned long long)(EXPR));', 'unsigned values[]={0,1,2,7,31,255,4294967295u}; for(unsigned i=0;i<7;i++)'
        elif op.startswith('math.f64.'):
            # finite, positive, in-domain values (including valid acos/asin domain).
            expr={'x':'x','a':'x','b':'y'}
            yield op,expr,'double x=values[i], y=0.5;', 'printf("%a\\n", (double)(EXPR));', 'double values[]={0.125,0.25,0.5,0.75,1.0}; for(unsigned i=0;i<5;i++)'
    mem = {
        'compare': ('memcmp', {'a':'a','b':'b','bytes':'n'}, 'int r=EXPR; printf("%d\\n",(r>0)-(r<0));'),
        'copy': ('memcpy',{'dst':'a','src':'b','bytes':'n'},'void *p=EXPR; printf("%d:%u:%u:%u:%u\\n",p==a,(unsigned)(unsigned char)a[0],(unsigned)(unsigned char)a[1],(unsigned)(unsigned char)a[2],(unsigned)(unsigned char)a[3]);'),
        'cstr_compare':('strcmp',{'a':'a','b':'b'},'int r=EXPR; printf("%d\\n",(r>0)-(r<0));'),
        'cstr_copy':('strcpy',{'dst':'a','src':'b'},'char *p=EXPR; printf("%d:%s\\n",p==a,a);'),
        'cstr_find':('strchr',{'s':'a','ch':'ch'},'const char *p=EXPR; printf("%ld\\n",p?(long)(p-a):-1L);'),
        'cstr_len':('strlen',{'s':'a'},'printf("%zu\\n",(size_t)(EXPR));'),
        'cstr_ncompare':('strncmp',{'a':'a','b':'b','n':'n'},'int r=EXPR; printf("%d\\n",(r>0)-(r<0));'),
        'fill':('memset',{'dst':'a','byte':'ch','bytes':'n'},'void *p=EXPR; printf("%d:%u:%u:%u:%u\\n",p==a,(unsigned)(unsigned char)a[0],(unsigned)(unsigned char)a[1],(unsigned)(unsigned char)a[2],(unsigned)(unsigned char)a[3]);'),
        'find':('memchr',{'p':'a','byte':'ch','bytes':'n'},'const char *p=(const char *)(EXPR); printf("%ld\\n",p?(long)(p-a):-1L);'),
        'move':('memmove',{'dst':'a+1','src':'a','bytes':'n'},'void *p=EXPR; printf("%d:%u:%u:%u:%u\\n",p==a+1,(unsigned)(unsigned char)a[0],(unsigned)(unsigned char)a[1],(unsigned)(unsigned char)a[2],(unsigned)(unsigned char)a[3]);'),
    }
    for key, (_, args, body) in mem.items():
        yield 'c_memory.'+key,args,'char a[8]="abc", b[8]="abd"; size_t n=i%4; int ch=i<4?97+(int)i:0;',body,'for(unsigned i=0;i<8;i++)'


def source(lang, cases):
    catalog = c.OPERATIONS if lang=='c' else cpp.OPERATIONS
    header = '#include <stdio.h>\n#include <stddef.h>\n' + ('#include <string.h>\n#include <math.h>\n' if lang=='c' else '#include <cstring>\n#include <cmath>\n')
    body=[]
    for op,args,setup,statement,loop in cases:
        expr=catalog[op]['template'].format(**args)
        body.append('{ puts("'+op+'"); '+loop+' { '+setup+' '+statement.replace('EXPR',expr)+' } }')
    return header+'int main(void){\n'+'\n'.join(body)+'\nreturn 0;\n}\n'


def run(*, trusted=False):
    if not trusted: raise ValueError('trusted bundled fixtures required')
    cases=list(fixtures())
    if not all(shutil.which(t) for t in ('clang','clang++')):
        return {'status':'TOOL_UNAVAILABLE','operations':len(cases)}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp); results={}
        for lang,tool,ext,std in [('c','clang','c','c17'),('cpp','clang++','cpp','c++20')]:
            p=tmp/('test.'+ext); p.write_text(source(lang,cases)); exe=tmp/lang
            comp=subprocess.run([tool,'-std='+std,'-O0',str(p),'-lm','-o',str(exe)],capture_output=True,timeout=30)
            if comp.returncode: return {'status':'COMPILER_REJECTED','language':lang,'diagnostics':comp.stderr.decode(errors='replace')[:4000]}
            proc=subprocess.run([str(exe)],capture_output=True,timeout=10)
            if proc.returncode: return {'status':'EXECUTION_FAILED','language':lang,'returncode':proc.returncode}
            groups={}; current=None
            for line in proc.stdout.decode().splitlines():
                if line in c.OPERATIONS: current=line; groups[current]=[]
                elif current: groups[current].append(line)
            results[lang]=groups
        rows=[]
        for op,*_ in cases:
            a,b=results['c'].get(op,[]),results['cpp'].get(op,[])
            rows.append({'operation':op,'status':'MATCH' if a and a==b else 'MISMATCH','input_cases':len(a),'source_output':a,'target_output':b})
        return {'status':'TESTED' if all(r['status']=='MATCH' for r in rows) else 'MISMATCH','operations':len(rows),'matched':sum(r['status']=='MATCH' for r in rows),'input_cases':sum(r['input_cases'] for r in rows),'rows':rows,'limitations':['existing catalog templates, not newly implemented missing operations','C/C++ host only','finite fixture domains; no proof, ABI or full effect equivalence','memory fixtures compare selected bytes and pointer relationships, not arbitrary heap state']}


def main():
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--trusted',action='store_true',required=True);a=p.parse_args()
    report=run(trusted=a.trusted)
    with a.output.open('x') as f: json.dump(report,f,indent=2);f.write('\n')
    print({k:v for k,v in report.items() if k!='rows'});return int(report['status']!='TESTED')

if __name__=='__main__': raise SystemExit(main())
