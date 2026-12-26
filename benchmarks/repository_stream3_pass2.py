"""Reproduce the synthetic Stream 3 pass-2 metrics; no upstream execution.

Run from the repository root with --baseline pointing at a Pass 1 checkout.
The benchmark constructs the same input trees for both engines.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from repository_engine.engine import analyze, report
from repository_engine.cache import PersistentParseCache
from repository_engine.impact import compare
from universal_migrator.io import json_bytes, write_new_directory


def performance(root,n):
    repo=root/'repo'; repo.mkdir()
    for i in range(n): (repo/f'm{i}.py').write_text(f'import m{(i+1)%n}\ndef f(): return {i}\n')
    (repo/'app.py').write_text('from m0 import f\ndef run(): return f()\nif __name__=="__main__": run()\n')
    (repo/'standalone.py').write_text('if __name__=="__main__": print(1)\n')
    rows=[]; reports=[]
    for name in ('cold','warm','edited'):
        if name=='edited': (repo/'m0.py').write_text('import m1\ndef f(): return -1\n')
        start=perf_counter()
        with PersistentParseCache(root/'facts.db') as cache:
            r=report(analyze(repo,cache=cache)); rows.append({'run':name,'seconds':round(perf_counter()-start,4),'disk_hits':cache.disk_hits,'misses':cache.misses,'writes':cache.disk_writes,'nodes':len(r['nodes']),'edges':len(r['edges']),'digest':r['digest']}); reports.append(r)
    impact=compare(reports[1],reports[2]); return {'fixture':f'{n} Python modules in a cycle, 2 entry targets','rows':rows,'cold_warm_identical':reports[0]==reports[1],'impact':[{k:v for k,v in row.items() if k!='changed_evidence'} for row in impact['targets']],'cache_file_bytes':(root/'facts.db').stat().st_size}


def membership(root,baseline):
    fixtures={
        'cargo-path':({'Cargo.toml':'[workspace]\nmembers=["a","b","unrelated"]','a/Cargo.toml':'[package]\nname="a"\nversion="1.0.0"\n[dependencies]\nb={path="../b"}','b/Cargo.toml':'[package]\nname="b"\nversion="1.0.0"','unrelated/Cargo.toml':'[package]\nname="unrelated"\nversion="1.0.0"','a/src/lib.rs':'pub fn a() {}','b/src/lib.rs':'pub fn b() {}','unrelated/src/lib.rs':'pub fn c() {}'},'target:a/Cargo.toml#a','b/src/lib.rs','unrelated/src/lib.rs'),
        'cmake-subdirectory':({'CMakeLists.txt':'add_subdirectory(lib)\nadd_executable(app a.c)\ntarget_link_libraries(app PRIVATE util)','a.c':'int main(){return 0;}','lib/CMakeLists.txt':'add_library(util STATIC b.c)','lib/b.c':'int f(){return 1;}','other/CMakeLists.txt':'add_library(util STATIC x.c)','other/x.c':'int x;'},'target:CMakeLists.txt#app','lib/b.c','other/x.c'),
        'bazel-cross-package':({'BUILD.bazel':'cc_binary(name="app",srcs=["a.c"],deps=["//lib:util"])','lib/BUILD.bazel':'cc_library(name="util",srcs=["b.c"])','a.c':'int main(){return 0;}','lib/b.c':'int f(){return 1;}','other/x.c':'int x;'},'target:BUILD.bazel#app','lib/b.c','other/x.c'),
        'msbuild-project-reference':({'a/A.csproj':'<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><ProjectReference Include="../b/B.csproj"/></ItemGroup></Project>','b/B.csproj':'<Project Sdk="Microsoft.NET.Sdk"/>','a/A.cs':'class A {}','b/B.cs':'class B {}','c/C.cs':'class C {}'},'target:a/A.csproj#A','b/B.cs','c/C.cs'),
        'nested-python':({'a/pyproject.toml':'[project]\nname="a"\n[project.scripts]\nrun="pkg.entry:run"','b/pyproject.toml':'[project]\nname="b"','a/src/pkg/entry.py':'from .api import f\ndef run(): return f()','a/src/pkg/api.py':'def f(): return 1','b/src/pkg/api.py':'def f(): return 2'},'target:a/pyproject.toml#run','a/src/pkg/api.py','b/src/pkg/api.py')}
    results=[]
    for name,(files,target,include,exclude) in fixtures.items():
        p=root/name; p.mkdir()
        for k,v in files.items(): f=p/k; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(v)
        row={'fixture':name,'target':target,'required':include,'unrelated':exclude}
        for version,checkout in [('pass1',baseline),('pass2',ROOT)]:
            out=root/(name+'-'+version); subprocess.run([sys.executable,str(checkout/'migrator.py'),'repository',str(p),str(out)],cwd=checkout,capture_output=True,check=True,timeout=30)
            r=json.loads((out/'repository-report.json').read_text()); plan=next(x for x in r['plans'] if x['target']==target); closure=plan['candidate_files']; row[version]={'required_included':'file:'+include in closure,'unrelated_excluded':'file:'+exclude not in closure,'verified_migrations':r['summary']['verified_migrations']}
        results.append(row)
    return {'scope':'unchanged synthetic fixture target membership, not migration success','fixtures':results,**{version+'_correct':sum(r[version]['required_included'] and r[version]['unrelated_excluded'] for r in results) for version in ('pass1','pass2')}}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('output',type=Path); p.add_argument('--baseline',type=Path,required=True); p.add_argument('--modules',type=int,default=3000); a=p.parse_args()
    if not 2<=a.modules<=100000: p.error('modules must be 2..100000')
    with TemporaryDirectory() as tmp:
        root=Path(tmp); perf=performance(root,a.modules); cov=membership(root,a.baseline.resolve())
        write_new_directory(a.output,{'performance.json':json_bytes(perf),'unchanged-fixture-comparison.json':json_bytes(cov)})
    print(json.dumps({'performance':perf['rows'],'pass1_correct':cov['pass1_correct'],'pass2_correct':cov['pass2_correct']},sort_keys=True))

if __name__=='__main__': main()
