"""Pass 3: resolved model ingestion, dependency scheduling, automatic handoff."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from repository_engine.engine import analyze, report
from repository_engine.evaluated import cargo, nuget, msbuild, connect_msbuild
from repository_engine.schedule import schedule
from repository_engine.auto_handoff import propose
from repository_engine.compiler_evidence import attach, link_candidates


class Pass3(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name); self.root=self.work/'repo'; self.root.mkdir()
    def put(self,name,text):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(text); return p
    def cargo_model(self):
        self.put('Cargo.toml','[workspace]\nmembers=["app","lib","unused"]')
        packages=[]
        for name in ('app','lib','unused','dev','build'):
            self.put(f'{name}/Cargo.toml',f'[package]\nname="{name}"\nversion="1.0.0"')
            src=self.put(f'{name}/src/lib.rs','pub fn f() {}')
            packages.append({'id':name,'name':name,'version':'1.0.0','manifest_path':str(self.root/name/'Cargo.toml'),'source':None,'targets':[{'name':name,'kind':['lib'],'crate_types':['lib'],'src_path':str(src)}]})
        for name,kind,path in [('app','bin','app/src/main.rs'),('test','test','app/tests/check.rs'),('build-script-build','custom-build','app/build.rs')]:
            src=self.put(path,'fn main() {}'); packages[0]['targets'].append({'name':name,'kind':[kind],'crate_types':['bin'],'src_path':str(src)})
        nodes=[]
        for p in packages:
            deps=[{'name':n,'pkg':n,'dep_kinds':[{'kind':k,'target':None}]} for n,k in [('lib',None),('dev','dev'),('build','build')]] if p['id']=='app' else []
            nodes.append({'id':p['id'],'deps':deps,'dependencies':[d['pkg'] for d in deps],'features':['selected'] if p['id']=='app' else []})
        return {'version':1,'workspace_root':str(self.root),'workspace_members':['app','lib','unused'],'packages':packages,'resolve':{'nodes':nodes,'root':None}}
    def observed(self,g,prefix,**attrs):
        return next(p for p in report(g)['plans'] if p['target'].startswith(prefix) and all(g.nodes[p['target']].get(k)==v for k,v in attrs.items()))
    def test_cargo_config_scopes_and_target_membership(self):
        model=self.cargo_model(); g=analyze(self.root); oid=cargo(g,self.root,model)
        p=self.observed(g,'target:cargo-observed:',name='app',target_type='executable')
        self.assertIn('file:lib/src/lib.rs',p['candidate_files']); self.assertIn('file:build/src/lib.rs',p['candidate_files']); self.assertIn('file:app/build.rs',p['candidate_files'])
        self.assertNotIn('file:unused/src/lib.rs',p['candidate_files']); self.assertNotIn('file:dev/src/lib.rs',p['candidate_files']); self.assertNotIn('file:app/tests/check.rs',p['candidate_files'])
        self.assertIn('CARGO_METADATA_UNATTESTED',p['blockers']); self.assertIn(oid,p['closure_nodes'])
        t=self.observed(g,'target:cargo-observed:',name='test'); self.assertIn('file:dev/src/lib.rs',t['candidate_files'])
        before=g.report(); self.assertEqual(cargo(g,self.root,model),oid); self.assertEqual(g.report(),before)
    def test_cargo_model_rejects_unknown_id_atomically(self):
        model=self.cargo_model(); g=analyze(self.root); before=g.report(); model['resolve']['nodes'][0]['deps'][0]['pkg']='unknown'; model['resolve']['nodes'][0]['dependencies'][0]='unknown'
        with self.assertRaisesRegex(ValueError,'unknown resolved'): cargo(g,self.root,model)
        self.assertEqual(g.report(),before)
    def test_cargo_missing_resolve_explicit(self):
        model=self.cargo_model(); model['resolve']=None; g=analyze(self.root); cargo(g,self.root,model)
        p=self.observed(g,'target:cargo-observed:',name='app',target_type='executable'); self.assertIn('CARGO_RESOLVE_MISSING',p['blockers']); self.assertIsNone(p['success_category'])
    def assets_model(self):
        app=self.put('app/app.csproj','<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFrameworks>net8.0;net9.0</TargetFrameworks></PropertyGroup></Project>'); self.put('app/Program.cs','class Program {}')
        return {'version':3,'project':{'restore':{'projectPath':str(app),'projectName':'app'},'frameworks':{'net8.0':{'dependencies':{'A':{'version':'[1.0.0, )'}}},'net9.0':{'dependencies':{'A':{'version':'[2.0.0, )'}}}}},'libraries':{'A/1.0.0':{'type':'package'},'A/2.0.0':{'type':'package'},'B/1.0.0':{'type':'package'}},'targets':{'net8.0':{'A/1.0.0':{'type':'package','dependencies':{'B':'1.0.0'},'compile':{'lib/net8.0/A.dll':{}}},'B/1.0.0':{'type':'package','native':{'runtimes/linux-x64/native/libb.so':{}}}},'net9.0':{'A/2.0.0':{'type':'package'}}}}
    def test_nuget_framework_isolation_and_transitive_assets(self):
        model=self.assets_model(); g=analyze(self.root); nuget(g,self.root,model)
        a=self.observed(g,'target:nuget-observed:',configuration='net8.0'); b=self.observed(g,'target:nuget-observed:',configuration='net9.0')
        self.assertEqual({(g.nodes[d]['name'],g.nodes[d]['constraint']) for d in a['dependencies']},{('A','1.0.0'),('B','1.0.0')}); self.assertEqual({(g.nodes[d]['name'],g.nodes[d]['constraint']) for d in b['dependencies']},{('A','2.0.0')})
        self.assertIn('file:app/Program.cs',a['candidate_files']); self.assertIn('NUGET_ASSETS_UNATTESTED',a['blockers']); self.assertTrue(any('native' in g.nodes[d]['assets'] for d in a['dependencies']))
        self.assertTrue(any(e.kind=='depends' and e.source in a['dependencies'] and e.target in a['dependencies'] for e in g.edges))
    def test_nuget_duplicate_casefold_rejected(self):
        model=self.assets_model(); model['libraries']['a/3.0.0']={'type':'package'}; model['targets']['net9.0']['a/3.0.0']={'type':'package'}; g=analyze(self.root); before=g.report()
        with self.assertRaisesRegex(ValueError,'ambiguous NuGet'): nuget(g,self.root,model)
        self.assertEqual(g.report(),before)
    def test_nuget_missing_edge_diagnosed(self):
        model=self.assets_model(); del model['targets']['net8.0']['B/1.0.0']; g=analyze(self.root); nuget(g,self.root,model)
        self.assertIn('NUGET_RESOLVED_EDGE_MISSING',self.observed(g,'target:nuget-observed:',configuration='net8.0')['blockers'])
    def test_msbuild_effective_compile_and_restore_configuration(self):
        model=self.assets_model(); self.put('app/Excluded.cs','class Excluded {}'); lib=self.put('lib/lib.csproj','<Project Sdk="Microsoft.NET.Sdk"/>'); libsrc=self.put('lib/Lib.cs','class Lib {}')
        def items(project,source,refs=(),framework='net8.0',configuration='Debug'):
            return {'Properties':{'MSBuildProjectFullPath':str(project),'TargetFramework':framework,'Configuration':configuration,'Platform':'AnyCPU','AssemblyName':project.stem},'Items':{'Compile':[{'Identity':source.name,'FullPath':str(source)}],'ProjectReference':[{'Identity':r.name,'FullPath':str(r)} for r in refs]}}
        app=self.root/'app/app.csproj'; src=self.root/'app/Program.cs'; g=analyze(self.root); nuget(g,self.root,model); msbuild(g,self.root,items(app,src,[lib])); msbuild(g,self.root,items(lib,libsrc,configuration='Release')); connect_msbuild(g)
        p=self.observed(g,'target:msbuild-observed:',name='app'); self.assertIn('MSBUILD_PROJECT_CONFIGURATION_UNRESOLVED',p['blockers']); self.assertNotIn('file:lib/Lib.cs',p['candidate_files']); self.assertNotIn('file:app/Excluded.cs',p['candidate_files'])
        msbuild(g,self.root,items(lib,libsrc)); connect_msbuild(g); p=self.observed(g,'target:msbuild-observed:',name='app'); self.assertIn('file:lib/Lib.cs',p['candidate_files']); self.assertNotIn('file:app/Excluded.cs',p['candidate_files']); self.assertEqual({g.nodes[d]['constraint'] for d in p['dependencies']},{'1.0.0'}); self.assertNotIn('MSBUILD_PROJECT_CONFIGURATION_UNRESOLVED',p['blockers']); before=g.report(); connect_msbuild(g); self.assertEqual(before,g.report())
    def test_msbuild_incomplete_model_atomic_rejection(self):
        model=self.assets_model(); g=analyze(self.root); before=g.report(); payload={'Properties':{'MSBuildProjectFullPath':model['project']['restore']['projectPath'],'TargetFramework':'net8.0'},'Items':{'Compile':[]}}
        with self.assertRaisesRegex(ValueError,'item queries required'): msbuild(g,self.root,payload)
        self.assertEqual(before,g.report())
    def test_cargo_model_configuration_hash_changes(self):
        model=self.cargo_model(); g=analyze(self.root); a=cargo(g,self.root,model); model['resolve']['nodes'][0]['features']=['other']; b=cargo(g,self.root,model); self.assertNotEqual(a,b); self.assertEqual(len([n for n in g.nodes.values() if n.get('system')=='cargo-metadata']),2)
    def test_schedule_dependency_order_cycle_and_independent(self):
        self.put('CMakeLists.txt','add_library(a STATIC a.c)\nadd_library(b STATIC b.c)\nadd_library(c STATIC c.c)\nadd_library(unused STATIC unused.c)\ntarget_link_libraries(a b)\ntarget_link_libraries(b c)\ntarget_link_libraries(c b)')
        for n in ('a','b','c','unused'): self.put(n+'.c','int '+n+'(void){return 1;}')
        g=analyze(self.root); s=schedule(g,['target:CMakeLists.txt#a']); self.assertEqual(s['target_count'],3); self.assertEqual(len(s['components']),2)
        self.assertTrue(s['components'][0]['mutually_dependent']); self.assertEqual(s['components'][1]['requires_components'],[s['components'][0]['component']]); self.assertEqual(s['components'][1]['parallel_wave'],1)
        self.assertEqual(schedule(g,['target:CMakeLists.txt#a'],before=g)['components'][0]['evidence_status'],'unchanged_evidence'); self.assertFalse(s['components'][0]['authorization'])
        with self.assertRaises(ValueError): schedule(g,['missing'])
    @unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang required')
    def test_auto_handoff_actual_multifile_migration(self):
        from compiler_pipeline.api_inventory import inventory
        from compiler_pipeline.native.flow_project import migrate
        self.put('CMakeLists.txt','add_library(a STATIC a.c b.c)'); a=self.put('a.c','unsigned inc(unsigned x){return x+1;}'); b=self.put('b.c','unsigned inc(unsigned); unsigned calc(unsigned x){return inc(x);}')
        self.put('unrelated.c','this is invalid'); self.put('compile_commands.json',json.dumps([{'directory':str(self.root),'file':p.name,'arguments':['clang','-std=c17','-c',p.name]} for p in (a,b)]))
        g=analyze(self.root); attach(g,self.root,inventory(a,'c',trusted=True));
        with self.assertRaisesRegex(ValueError,'missing or ambiguous'): propose(g,self.root,'target:CMakeLists.txt#a',{'language':'cpp'})
        attach(g,self.root,inventory(b,'c',trusted=True)); link_candidates(g)
        manifest,evidence=propose(g,self.root,'target:CMakeLists.txt#a',{'language':'cpp'}); self.assertEqual(evidence['functions'],['calc','inc']); self.assertFalse(evidence['authorization'])
        out=self.work/'out'; result=migrate(self.root,manifest,out,trusted=True,compile_target=True); self.assertEqual(result['status'],'COMPILE_CHECK_PASSED'); self.assertEqual(result['call_graph']['calc'],['inc'])
        if shutil.which('cmake'):
            subprocess.run(['cmake','-S',str(out),'-B',str(self.work/'cmake-build')],check=True,capture_output=True,timeout=120)
            subprocess.run(['cmake','--build',str(self.work/'cmake-build')],check=True,capture_output=True,timeout=120)
        harness='#include <stdio.h>\nunsigned calc(unsigned); int main(void){unsigned x;while(scanf("%u",&x)==1)printf("%u\\n",calc(x));return 0;}'
        for tool,ext,sources in [('clang','c',[a,b]),('clang++','cpp',[out/'src/migrated.cpp'])]:
            h=self.work/('h.'+ext); h.write_text(harness); subprocess.run([tool,*map(str,sources),str(h),'-o',str(self.work/ext)],check=True,timeout=10)
        values=b'0 1 7 4294967295\n'; original,target=[subprocess.run([str(self.work/ext)],input=values,capture_output=True,timeout=5) for ext in ('c','cpp')]; self.assertEqual((original.returncode,original.stdout,original.stderr),(target.returncode,target.stdout,target.stderr)); self.assertEqual(original.stdout.replace(b'\r\n',b'\n'),b'1\n2\n8\n0\n')
        a.write_text('changed')
        with self.assertRaisesRegex(ValueError,'snapshot changed'): propose(g,self.root,'target:CMakeLists.txt#a',{'language':'cpp'})

if __name__=='__main__': unittest.main()
