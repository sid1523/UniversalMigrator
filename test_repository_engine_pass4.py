"""Pass 4: compiler-backed Java attribution and evaluated model regressions."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from repository_engine.engine import analyze, report
from repository_engine.java_evidence import collect, attach
from repository_engine.jvm_meson import maven_tree, meson_targets
from repository_engine.impact import restore
from repository_engine.cmake_evidence import attach as cmake_attach


class Pass4(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.work=Path(tmp.name); self.root=self.work/'repo'; self.root.mkdir()
    def put(self,path,text):
        p=self.root/path; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(text); return p
    def target(self,g,prefix,name):
        return next(p for p in report(g)['plans'] if p['target'].startswith(prefix) and g.nodes[p['target']]['name']==name)
    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'),'JDK required')
    def test_real_java_overload_constructor_generic_field_and_unrelated(self):
        self.put('p/Lib.java','package p; public class Lib { public int value=3; public Lib(){} public static int f(int n){return n;} public static String f(String s){return s;} public static <T> T id(T t){return t;} }')
        self.put('p/App.java','package p; class App { public static void main(String[] a){ Lib l=new Lib(); System.out.println(Lib.f(l.value)); String s=Lib.id("x"); } }')
        self.put('p/Unrelated.java','package p; class Unrelated {}')
        files=['p/App.java','p/Lib.java','p/Unrelated.java']; g=analyze(self.root)
        baseline=next(p for p in report(g)['plans'] if p['target']=='entry:p/App.java'); self.assertNotIn('file:p/Lib.java',baseline['candidate_files'])
        evidence=collect(self.root,files,trusted=True); oid=attach(g,self.root,evidence)
        p=next(p for p in report(g)['plans'] if p['target']=='entry:p/App.java'); self.assertIn('file:p/Lib.java',p['candidate_files']); self.assertNotIn('file:p/Unrelated.java',p['candidate_files']); self.assertIn('JAVA_ATTRIBUTION_UNATTESTED',p['blockers']); self.assertIsNone(p['success_category'])
        uses=[n for n in g.nodes.values() if n['kind']=='java-use']; calls={n['symbol']:n for n in uses if n['use_kind']=='call'}
        self.assertIn('p.Lib#f(int)',calls); self.assertNotIn('p.Lib#f(java.lang.String)',calls); self.assertIn('p.Lib#<init>()',calls); self.assertEqual(calls['p.Lib#id(java.lang.Object)']['type'],'java.lang.String'); self.assertTrue(any(n['symbol']=='p.Lib#value' for n in uses))
        self.assertTrue(any(e.kind=='binding-candidate' and g.nodes[e.target].get('symbol')=='p.Lib#f(int)' for e in g.edges)); self.assertEqual(attach(g,self.root,evidence),oid)
        self.assertEqual(restore(json.loads(json.dumps(report(g)))).report(),g.report())
        self.put('p/Lib.java','package p; class Lib {}')
        with self.assertRaisesRegex(ValueError,'changed'): attach(analyze(self.root),self.root,evidence)
    def test_java_refuses_untrusted(self):
        with self.assertRaisesRegex(ValueError,'trusted'): collect(self.root,['A.java'])
    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'),'JDK required')
    def test_java_rejects_invalid_compilation(self):
        self.put('A.java','class A { Missing m; }')
        with self.assertRaisesRegex(ValueError,'javac attribution rejected'): collect(self.root,['A.java'],trusted=True)
    def test_java_atomic_invalid_report(self):
        from repository_engine.java_evidence import SCHEMA
        self.put('A.java','class A {}'); g=analyze(self.root); before=g.report(); p=str(self.root/'A.java')
        evidence={'schema':SCHEMA,'source_root':str(self.root),'sources':{p:g.nodes['file:A.java']['sha256']},'records':[{'source':p,'destination':'/unknown','kind':'call','start_utf16':0,'end_utf16':1}]}
        with self.assertRaises(ValueError): attach(g,self.root,evidence)
        self.assertEqual(g.report(),before)
    def maven(self):
        self.put('pom.xml','<project><modelVersion>4.0.0</modelVersion><groupId>org.example</groupId><artifactId>app</artifactId><version>1</version></project>')
        def dep(name,version,scope='compile',children=(),classifier=''):
            return dict(groupId='org.example',artifactId=name,version=version,type='jar',scope=scope,classifier=classifier,optional='false',children=list(children))
        return dep('app','1','compile',[dep('lib','2',children=[dep('transitive','3','runtime')]),dep('lib','2','test',classifier='tests')])
    def test_maven_resolved_occurrences(self):
        payload=self.maven(); g=analyze(self.root); oid=maven_tree(g,self.root,'pom.xml',payload); p=self.target(g,'target:maven-observed:','app')
        self.assertEqual({(g.nodes[n]['name'],g.nodes[n]['constraint'],g.nodes[n]['scope'],g.nodes[n]['classifier']) for n in p['dependencies']},{('org.example:lib','2','compile',''),('org.example:lib','2','test','tests'),('org.example:transitive','3','runtime','')}); self.assertIn('MAVEN_TREE_UNATTESTED',p['blockers']); self.assertEqual(maven_tree(g,self.root,'pom.xml',payload),oid)
    def test_maven_invalid_scope_atomic(self):
        payload=self.maven(); g=analyze(self.root); before=g.report(); payload['children'][1]['scope']='invented'
        with self.assertRaises(ValueError): maven_tree(g,self.root,'pom.xml',payload)
        self.assertEqual(g.report(),before)
    def meson(self):
        mf=self.put('meson.build',"project('x','c')\nname='app'\nexecutable(name, 'main.c')")
        for n in ('main','lib','unused'): self.put(n+'.c','int '+n+'(void){return 0;}')
        build=self.work/'build'
        def target(name,kind,src,depends=()):
            return dict(name=name,id=name+'@id',type=kind,defined_in=str(mf),filename=[str(build/name)],target_sources=[dict(language='c',compiler=['cc'],parameters=['-DVALUE=1'],sources=[str(self.root/src)],generated_sources=[])],depends=list(depends),dependencies=[],extra_files=[])
        return build,[target('app','executable','main.c',['lib@id']),target('lib','static library','lib.c'),target('unused','static library','unused.c')]
    def test_meson_exact_target_closure(self):
        build,payload=self.meson(); g=analyze(self.root); payload[0]['target_sources'][0]['generated_sources']=[str(build/'generated.c')]; oid=meson_targets(g,self.root,build,payload)
        p=self.target(g,'target:meson-observed:','app'); self.assertIn('file:main.c',p['candidate_files']); self.assertIn('file:lib.c',p['candidate_files']); self.assertNotIn('file:unused.c',p['candidate_files']); self.assertIn('MESON_GENERATED_SOURCE_UNVERIFIED',p['blockers']); self.assertEqual(meson_targets(g,self.root,build,payload),oid)
    def test_meson_invalid_model_atomic(self):
        build,payload=self.meson(); g=analyze(self.root); before=g.report(); payload.append(payload[0]);
        with self.assertRaises(ValueError): meson_targets(g,self.root,build,payload)
        self.assertEqual(g.report(),before)
    @unittest.skipUnless(shutil.which('cmake'),'CMake required')
    def test_cmake_distinct_observations_same_build_directory(self):
        self.put('CMakeLists.txt','cmake_minimum_required(VERSION 3.15)\nproject(x C)\nadd_library(x STATIC x.c)\n'); self.put('x.c','int f(void){return 1;}')
        build=self.work/'build'; query=build/'.cmake/api/v1/query'; query.mkdir(parents=True); (query/'codemodel-v2').touch(); reply=build/'.cmake/api/v1/reply'
        def configure(value):
            self.put('CMakeLists.txt','cmake_minimum_required(VERSION 3.15)\nproject(x C)\nadd_library(x STATIC x.c)\ntarget_compile_definitions(x PRIVATE X='+str(value)+')\n')
            generator = ['-G', 'MinGW Makefiles'] if os.name == 'nt' and shutil.which('mingw32-make') else []
            subprocess.run(['cmake','-S',str(self.root),'-B',str(build),*generator],
                           check=True,capture_output=True,timeout=60)
            return next(reply.glob('index-*.json'))

        first=configure(1)
        saved=self.work/'first'
        shutil.copytree(reply,saved)
        second=configure(2)
        g=analyze(self.root)
        a=cmake_attach(g,self.root,saved/first.name)
        b=cmake_attach(g,self.root,second)
        self.assertNotEqual(a,b)
        configurations=[]
        for observation,value in ((a,1),(b,2)):
            nodes=[n for n in g.nodes.values() if n.get('observation')==observation]
            self.assertTrue(nodes)
            configs={n['configuration'] for n in nodes}
            self.assertEqual(len(nodes),len(configs))
            self.assertEqual({n['name'] for n in nodes},{'x'})
            for node in nodes:
                defines={d['define'] for group in node['compile_groups'] for d in group.get('defines',[])}
                self.assertIn(f'X={value}',defines)
            configurations.append(configs)
        self.assertEqual(*configurations)

    @unittest.skipUnless(shutil.which('ninja'),'Ninja required')
    def test_real_ninja_evaluated_inputs_no_build_execution(self):
        from repository_engine.ninja_evidence import collect as nc, attach as na
        self.put('build.ninja','include rules.ninja\nsrc = a$ b.c\nbuild core.o: cc $src | header.h\nbuild app: link core.o || stamp\nbuild unused: cc unused.c\n')
        self.put('rules.ninja','rule cc\n command = touch COMMAND_RAN\nrule link\n command = touch COMMAND_RAN\n')
        for f in ('a b.c','header.h','stamp','unused.c'): self.put(f,'')
        g=analyze(self.root); model=nc(self.root,self.root,['app','core.o'],trusted=True)
        self.assertFalse((self.root/'COMMAND_RAN').exists()); na(g,self.root,model)
        p=self.target(g,'target:ninja-observed:','app'); self.assertIn('file:a b.c',p['candidate_files']); self.assertIn('file:header.h',p['candidate_files']); self.assertIn('file:stamp',p['candidate_files']); self.assertNotIn('file:unused.c',p['candidate_files']); self.assertIn('NINJA_INPUTS_UNATTESTED',p['blockers'])
        self.put('build.ninja','# changed')
        with self.assertRaisesRegex(ValueError,'manifest changed'): na(analyze(self.root),self.root,model)
    def test_ninja_untrusted_and_option_rejection(self):
        from repository_engine.ninja_evidence import collect as nc, _path
        with self.assertRaisesRegex(ValueError,'trusted'): nc(self.root,self.root,['app'])
        with self.assertRaises(ValueError): _path('-h')
    def test_maven_wrong_pom_rejected(self):
        model=self.maven(); model['artifactId']='different'; g=analyze(self.root); before=g.report()
        with self.assertRaisesRegex(ValueError,'coordinate mismatch'): maven_tree(g,self.root,'pom.xml',model)
        self.assertEqual(g.report(),before)
    def test_contract_prevents_mutually_missing_evidence(self):
        from repository_engine.verification import capture, compare, SCHEMA
        f=self.put('bytes','7'); a=capture('a',f,f,f,0,{},{}); observations={'schema':SCHEMA,'cases':[a]}
        contract={'schema':'repository-verification-contract-v1','cases':[{'case_id':'a','input':a['input'],'return_value_required':True,'serialized_required':['value'],'expected_exit_code':0}]}
        self.assertTrue(compare(observations,observations,'pure-native')['all_observed_cases_match'])
        r=compare(observations,observations,'pure-native',contract=contract); self.assertFalse(r['contract_satisfied']); self.assertEqual(r['cases'][0]['status'],'contract_violation'); self.assertIsNone(r['success_category'])
        a['return_value']=a['input']; a['serialized']={'value':a['input']}; self.assertTrue(compare(observations,observations,'pure-native',contract=contract)['contract_satisfied'])
        contract['cases'].append(dict(contract['cases'][0],case_id='missing')); self.assertFalse(compare(observations,observations,'pure-native',contract=contract)['contract_satisfied'])
    def test_tree_rejects_impossible_parent(self):
        from repository_engine.verification import capture,compare,SCHEMA
        f=self.put('bytes','7'); impossible={'missing/child':{'kind':'directory','mode':0o755}}
        with self.assertRaisesRegex(ValueError,'parent directory'): capture('a',f,f,f,0,{},impossible)
        # External observations may bypass capture. Verify still independently
        # rejects an impossible final tree.
        a=capture('a',f,f,f,0,{},{}); a['filesystem_delta']={'missing/child':{'before':None,'after':impossible['missing/child']}}; payload={'schema':SCHEMA,'cases':[a]}
        with self.assertRaisesRegex(ValueError,'parent directory'): compare(payload,payload,'partial')
    def test_tool_limits(self):
        import sys
        from repository_engine.trusted_tools import run
        self.assertEqual(run([sys.executable,'-c','import sys; sys.stdout.buffer.write(b"42\\n")'],
                             cwd=self.root).stdout,b'42\n')
        with self.assertRaisesRegex(ValueError,'output budget'): run([sys.executable,'-c','print("x"*1000000)'],cwd=self.root,max_output=1000)
        with self.assertRaises(subprocess.TimeoutExpired): run([sys.executable,'-c','import time; time.sleep(5)'],cwd=self.root,timeout=.1)

if __name__=='__main__': unittest.main()
