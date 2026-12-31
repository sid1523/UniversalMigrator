"""Compare adapter templates on defined C, C++ and Rust fixture domains."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from adapter_catalogs import c, cpp, rust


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


def collection_fixtures():
    yield 'vector', [
        ('new', {'T': 'integer'}, 'declare'),
        ('empty', {'v': 'values'}, 'observe'),
        ('push', {'v': 'values', 'x': '17'}, 'effect'),
        ('push', {'v': 'values', 'x': '-2'}, 'effect'),
        ('index_write', {'v': 'values', 'i': '0', 'x': '8'}, 'effect'),
        ('index_read', {'v': 'values', 'i': '0'}, 'observe'),
        ('index_read', {'v': 'values', 'i': '1'}, 'observe'),
        ('pop_discard', {'v': 'values'}, 'effect'),
        ('len', {'v': 'values'}, 'observe'),
        ('clear', {'v': 'values'}, 'effect'),
        ('empty', {'v': 'values'}, 'observe'),
    ]
    yield 'hash_map', [
        ('new', {'K': 'integer', 'V': 'integer'}, 'declare'),
        ('contains', {'m': 'values', 'k': '7'}, 'observe'),
        ('insert_discard', {'m': 'values', 'k': '7', 'v': '19'}, 'effect'),
        ('insert_discard', {'m': 'values', 'k': '7', 'v': '20'}, 'effect'),
        ('contains', {'m': 'values', 'k': '7'}, 'observe'),
        ('len', {'m': 'values'}, 'observe'),
        ('remove_discard', {'m': 'values', 'k': '7'}, 'effect'),
        ('contains', {'m': 'values', 'k': '7'}, 'observe'),
        ('len', {'m': 'values'}, 'observe'),
    ]


def collection_source(language):
    is_rust = language == 'rust'
    catalog = rust.OPERATIONS if is_rust else cpp.OPERATIONS
    begin = 'fn main() {' if is_rust else '#include <iostream>\n#include <unordered_map>\n#include <vector>\nint main() {'
    declare = 'let mut values = ' if is_rust else 'auto values = '
    lines = [begin]
    for family, operations in collection_fixtures():
        lines.append('{')
        for operation, arguments, action in operations:
            args = {name: ('i32' if is_rust else 'int') if value == 'integer' else value
                    for name, value in arguments.items()}
            expression = catalog[f'{family}.{operation}']['template'].format(**args).rstrip(';')
            if action == 'declare':
                lines.append(f'{declare}{expression};')
            elif action == 'observe':
                if is_rust:
                    lines.append(f'println!("{{}}", ({expression}) as i64);')
                else:
                    lines.append(f'std::cout << ({expression}) << "\\n";')
            else:
                lines.append(f'{expression};')
        lines.append('}')
    lines.append('}')
    return '\n'.join(lines) + '\n'


def run_collections(*, trusted=False):
    if not trusted:
        raise ValueError('trusted bundled fixtures required')
    from .native_tools import msvc_rust_env
    cpp_tool = shutil.which('g++') or shutil.which('clang++')
    rust_tool = shutil.which('rustc')
    if not cpp_tool or not rust_tool:
        return {'status': 'TOOL_UNAVAILABLE'}

    observations = {}
    with tempfile.TemporaryDirectory() as directory:
        for language, extension, compiler in (
            ('cpp', '.cpp', [cpp_tool, '-std=c++20']),
            ('rust', '.rs', [rust_tool, '--edition=2021']),
        ):
            path = Path(directory) / ('fixture' + extension)
            executable = path.with_suffix('.exe')
            path.write_text(collection_source(language), encoding='utf-8')
            build = subprocess.run([*compiler, str(path), '-o', str(executable)],
                                   env=msvc_rust_env() if language == 'rust' else None,
                                   capture_output=True, timeout=30)
            if build.returncode:
                return {'status': 'COMPILER_REJECTED', 'language': language,
                        'diagnostics': build.stderr.decode(errors='replace')[:4000]}
            run = subprocess.run([str(executable)], capture_output=True, timeout=10)
            if run.returncode:
                return {'status': 'EXECUTION_FAILED', 'language': language, 'returncode': run.returncode}
            observations[language] = run.stdout.decode().splitlines()
    expected_count = sum(action == 'observe' for _, operations in collection_fixtures()
                         for _, _, action in operations)
    matched = len(observations['cpp']) == expected_count and observations['cpp'] == observations['rust']
    return {'status': 'TESTED' if matched else 'MISMATCH', 'observations': observations}


def run(*, trusted=False):
    if not trusted: raise ValueError('trusted bundled fixtures required')
    cases=list(fixtures())
    if not all(shutil.which(t) for t in ('clang','clang++')):
        return {'status':'TOOL_UNAVAILABLE','operations':len(cases)}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp); results={}
        for lang,tool,ext,std in [('c','clang','c','c17'),('cpp','clang++','cpp','c++20')]:
            p=tmp/('test.'+ext); p.write_text(source(lang,cases)); exe=tmp/(lang + ('.exe' if os.name == 'nt' else ''))
            libs = [] if os.name == 'nt' else ['-lm']
            comp=subprocess.run([tool,'-std='+std,'-O0',str(p),*libs,'-o',str(exe)],capture_output=True,timeout=30)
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
    p = argparse.ArgumentParser()
    p.add_argument('output', type=Path)
    p.add_argument('--trusted', action='store_true', required=True)
    p.add_argument('--rust-collections', action='store_true')
    a = p.parse_args()
    compare = run_collections if a.rust_collections else run
    report = compare(trusted=a.trusted)
    with a.output.open('x') as f: json.dump(report,f,indent=2);f.write('\n')
    print({k:v for k,v in report.items() if k!='rows'});return int(report['status']!='TESTED')

if __name__=='__main__': raise SystemExit(main())
