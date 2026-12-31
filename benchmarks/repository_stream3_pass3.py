"""Compare unchanged synthetic repositories under Pass 2 and Pass 3.

Cargo/MSBuild/NuGet tool-output fixtures follow their JSON models; they are
not claimed to be captured from installed tools. No upstream code executes.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(ROOT))
from repository_engine.engine import analyze, report
from repository_engine.evaluated import cargo, nuget, msbuild, connect_msbuild
from universal_migrator.io import write_new_directory, json_bytes


def put(root,rel,text):
    path=root/rel; path.parent.mkdir(parents=True,exist_ok=True); path.write_text(text); return path


def baseline(checkout,root,out):
    subprocess.run([sys.executable,str(checkout/'migrator.py'),'repository',str(root),str(out)],cwd=checkout,check=True,capture_output=True,timeout=30)
    return json.loads((out/'repository-report.json').read_text())


def evaluate(root,checkout):
    cases=[]
    # Valid Cargo workspace inheritance; static reader cannot infer selected
    # effective workspace dependency. Metadata is an explicit synthetic model.
    r=root/'cargo'; r.mkdir()
    put(r,'Cargo.toml','[workspace]\nmembers=["app","util","unused"]\nresolver="2"\n[workspace.dependencies]\nutil={path="util"}\n')
    packages=[]
    for n in ('app','util','unused'):
        mf=put(r,n+'/Cargo.toml',f'[package]\nname="{n}"\nversion="0.1.0"\nedition="2021"\n'+('[dependencies]\nutil.workspace=true\n' if n=='app' else ''))
        src=put(r,n+'/src/lib.rs','pub fn f()->u32 { util::f() }' if n=='app' else 'pub fn f()->u32 { 1 }')
        packages.append({'id':n,'name':n,'version':'0.1.0','source':None,'manifest_path':str(mf),'targets':[{'name':n,'kind':['lib'],'crate_types':['lib'],'src_path':str(src)}]})
    nodes=[{'id':n,'features':[],'dependencies':['util'] if n=='app' else [],'deps':[{'name':'util','pkg':'util','dep_kinds':[{'kind':None,'target':None}]}] if n=='app' else []} for n in ('app','util','unused')]
    old=baseline(checkout,r,root/'baseline-cargo'); g=analyze(r); cargo(g,r,{'version':1,'workspace_root':str(r),'workspace_members':['app','util','unused'],'packages':packages,'resolve':{'nodes':nodes,'root':None}}); new=report(g)
    a=next(p for p in old['plans'] if p['target']=='target:app/Cargo.toml#app'); b=next(p for p in new['plans'] if p['target'].startswith('target:cargo-observed:') and new['nodes'][p['target']]['name']=='app')
    def membership(p,required,excluded): return all('file:'+f in p['candidate_files'] for f in required) and all('file:'+f not in p['candidate_files'] for f in excluded)
    cases.append({'fixture':'cargo-inherited-workspace-dependency','criterion':'include util crate; exclude unused workspace crate','pass2':membership(a,['util/src/lib.rs'],['unused/src/lib.rs']),'pass3':membership(b,['util/src/lib.rs'],['unused/src/lib.rs'])})
    # MSBuild Compile Remove: evaluated item evidence differs from static glob.
    r=root/'managed'; r.mkdir(); mf=put(r,'App.csproj','<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFrameworks>net8.0;net9.0</TargetFrameworks></PropertyGroup><ItemGroup><Compile Remove="Excluded.cs"/><PackageReference Include="Example" Version="1.0.0" Condition="\'$(TargetFramework)\' == \'net8.0\'"/><PackageReference Include="Example" Version="2.0.0" Condition="\'$(TargetFramework)\' == \'net9.0\'"/></ItemGroup></Project>'); src=put(r,'Program.cs','class Program {}'); put(r,'Excluded.cs','class Excluded {}')
    old=baseline(checkout,r,root/'baseline-managed'); g=analyze(r)
    nuget(g,r,{'version':3,'project':{'restore':{'projectPath':str(mf),'projectName':'App'},'frameworks':{'net8.0':{'dependencies':{'Example':{'version':'[1.0.0, )'}}},'net9.0':{'dependencies':{'Example':{'version':'[2.0.0, )'}}}}},'libraries':{'Example/1.0.0':{'type':'package'},'Example/2.0.0':{'type':'package'}},'targets':{'net8.0':{'Example/1.0.0':{'type':'package'}},'net9.0':{'Example/2.0.0':{'type':'package'}}}})
    for framework in ('net8.0','net9.0'):
        msbuild(g,r,{'Properties':{'MSBuildProjectFullPath':str(mf),'TargetFramework':framework,'Configuration':'Debug','Platform':'AnyCPU'},'Items':{'Compile':[{'Identity':'Program.cs','FullPath':str(src)}],'ProjectReference':[]}})
    connect_msbuild(g); new=report(g); a=next(p for p in old['plans'] if p['target']=='target:App.csproj#App'); b=next(p for p in new['plans'] if p['target'].startswith('target:msbuild-observed:') and new['nodes'][p['target']]['configuration']=='net8.0')
    cases.append({'fixture':'msbuild-effective-compile-items','criterion':'include Program.cs; exclude Compile Remove file','pass2':membership(a,['Program.cs'],['Excluded.cs']),'pass3':membership(b,['Program.cs'],['Excluded.cs'])})
    def isolated_versions(report_,prefix):
        by={report_['nodes'][p['target']].get('configuration'):{report_['nodes'][d]['constraint'] for d in p['dependencies'] if report_['nodes'][d].get('name')=='Example'} for p in report_['plans'] if p['target'].startswith(prefix)}
        return by.get('net8.0')=={'1.0.0'} and by.get('net9.0')=={'2.0.0'}
    cases.append({'fixture':'nuget-framework-resolution','criterion':'separate exact restored package versions per framework','pass2':isolated_versions(old,'target:'),'pass3':isolated_versions(new,'target:msbuild-observed:')})
    return {'scope':'three criteria on two unchanged synthetic development repositories; tool-output fixtures are authored, not live Cargo or MSBuild captures; not migration coverage','cases':cases,'pass2_correct':sum(c['pass2'] for c in cases),'pass3_correct':sum(c['pass3'] for c in cases),'upstream_repositories_verified':0}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('output',type=Path); p.add_argument('--baseline',type=Path,required=True); a=p.parse_args()
    with TemporaryDirectory() as tmp: result=evaluate(Path(tmp),a.baseline.resolve())
    write_new_directory(a.output,{'unchanged-fixture-comparison.json':json_bytes(result)}); print(json.dumps(result,sort_keys=True))

if __name__=='__main__': main()
