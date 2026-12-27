"""Repository stream integration, adversarial and deterministic regression tests."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from repository_engine.engine import analyze, plan, report
from repository_engine.inventory import Limits
from repository_engine.sources import ParseCache
from repository_engine.model import Graph, STAGES
from repository_engine.handoff import native_flow_manifest
from repository_engine.corpus import benchmark, extract_snapshot


class FastMaskTests(unittest.TestCase):
    """The quick scanner must read a file as Pygments does, or leave it to Pygments."""

    def test_same_as_pygments(self):
        from repository_engine import sources
        samples = {
            'java': ['class A { char q = \'"\'; String s = "a\\"//b"; /* class X */ int i = 6 / 2; // class Y\n}\n',
                     'String t = """\n  "class" \\""" import x;\n  """;\nimport java.util.*;\n'],
            'c': ['#include <a.h> // x\n  # define F(x) \\\n  (x / 2) /* y\n z */ + 1\nint main(void) { return L\'"\'; }\n',
                  '// one \\\n int main(\nchar *s = u8"\\"#if" "/*";\n/* #include "b.h" */\n#if X\n#endif\n'],
        }
        for lang, texts in samples.items():
            for text in texts:
                with self.subTest(text=text):
                    fast = sources._fast_mask(lang, text)
                    self.assertIsNotNone(fast)
                    clean, directives = sources._pygments_mask(lang, text)
                    self.assertEqual(fast[0], clean)
                    self.assertLessEqual(set(fast[1]), {*directives, *(i for i, ch in enumerate(text) if ch == ' ')})

    def test_unusual_text_is_left_to_pygments(self):
        from repository_engine import sources
        for lang, text in (('java', 'class // A\nB {}\n'), ('java', 'String s = "open;\n'), ('java', '/* open'), ('java', "'ab'"),
                           ('c', '#if 0\nint main(\n#endif\n'), ('c', 'char *s = "open\n";\n'), ('c', "int i = 1'000;\n"),
                           ('c', '#define A \\\n#include <b.h>\n'), ('c', 'x // no line end')):
            with self.subTest(text=text):
                self.assertIsNone(sources._fast_mask(lang, text))


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'repo'; self.root.mkdir()

    def put(self,name,text):
        path=self.root/name; path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(text if isinstance(text,bytes) else text.encode()); return path

    def graph(self): return analyze(self.root)
    def codes(self,g): return {d.code for d in g.diagnostics}
    def edge(self,g,a,b,kind): return any(e.source==a and e.target==b and e.kind==kind for e in g.edges)
    def plans(self,g): return {r['target']:r for r in report(g)['plans']}

    def test_cmake_target_closure_excludes_unrelated_broken_test(self):
        self.put('CMakeLists.txt','add_library(util STATIC util.c)\nadd_executable(app main.c)\ntarget_link_libraries(app PRIVATE util)\nadd_executable(tests tests/broken.c)')
        self.put('main.c','#include "util.h"\nint main(void){return 0;}'); self.put('util.h','int f(void);'); self.put('util.c','int f(void){return 1;}'); self.put('tests/broken.c',b'\xff')
        g=self.graph(); app=self.plans(g)['target:CMakeLists.txt#app']; self.assertEqual(set(app['candidate_files']),{'file:CMakeLists.txt','file:main.c','file:util.c','file:util.h'})
        self.assertNotIn('SOURCE_ANALYSIS_REJECTED',app['blockers']); self.assertIn('SOURCE_ANALYSIS_REJECTED',self.plans(g)['target:CMakeLists.txt#tests']['blockers']); self.assertIsNone(app['success_category'])
        self.assertEqual(set(app['stages']),set(STAGES)); self.assertEqual(app['stages']['behavioral_equivalence'],'not_attempted')

    def test_cmake_condition_and_dynamic_expansion(self):
        self.put('CMakeLists.txt','if(UNIX)\nadd_executable(x a.c)\nendif()\nadd_library(y ${SRC})\nexecute_process(COMMAND touch /tmp/never)'); self.put('a.c','int a;')
        g=self.graph(); self.assertIn('CMAKE_CONTROL_FLOW_UNEVALUATED',self.codes(g)); self.assertIn('CMAKE_EXPANSION_UNRESOLVED',self.codes(g)); self.assertTrue(self.edge(g,'target:CMakeLists.txt#x','file:a.c','source-candidate')); self.assertNotIn('target:CMakeLists.txt#y',g.nodes)

    def test_python_relative_imports_aliases_cycles(self):
        self.put('src/pkg/__init__.py','from . import a'); self.put('src/pkg/a.py','from .b import func as f\ndef run():\n    return f()\n'); self.put('src/pkg/b.py','from . import a\ndef func(): return 1'); self.put('pyproject.toml','[project]\nname="pkg"\nversion="1"\n[project.scripts]\napp="pkg.a:run"')
        g=self.graph(); self.assertTrue(self.edge(g,'file:src/pkg/a.py','file:src/pkg/b.py','imports')); self.assertTrue(self.edge(g,'file:src/pkg/b.py','file:src/pkg/a.py','imports')); self.assertTrue(any('file:src/pkg/a.py' in v and 'file:src/pkg/b.py' in v for v in g.report()['cycles']))
        self.assertEqual(g.nodes['file:src/pkg/a.py']['import_evidence'][0]['alias'],'f'); self.assertIn('PYTHON_BINDINGS_UNRESOLVED',self.codes(g))
        self.assertIn('file:src/pkg/b.py',self.plans(g)['target:pyproject.toml#app']['candidate_files'])

    def test_python_shadowing_and_dynamic_import(self):
        self.put('json.py','x=1'); self.put('app.py','import json\nimport importlib\nimportlib.import_module("unknown")'); g=self.graph()
        self.assertIn('IMPORT_AMBIGUOUS',self.codes(g)); self.assertIn('DYNAMIC_BEHAVIOR_CANDIDATE',self.codes(g)); self.assertIn('STDLIB_BINDING_UNVERIFIED',self.codes(g))

    def test_python_dependency_scope_and_requirements_recursion(self):
        self.put('pyproject.toml','[project]\nname="app"\ndependencies=["requests>=2; python_version > \'3.8\'"]\n[project.optional-dependencies]\ntest=["pytest>=7"]\n[build-system]\nrequires=["setuptools"]'); self.put('requirements.txt','-r more.txt\nrequests>=2'); self.put('more.txt','-r requirements.txt')
        g=self.graph(); deps=[v for v in g.nodes.values() if v['kind']=='dependency']; self.assertTrue(any(v['name']=='pytest' and v['scope']=='optional:test' for v in deps)); self.assertTrue(any(v['scope']=='build' for v in deps)); self.assertIn('PYTHON_PACKAGING_UNEVALUATED',self.codes(g))
        # Nonstandard requirement filenames are not silently treated as a fully parsed manifest.
        self.assertTrue(self.edge(g,'project:requirements.txt','file:more.txt','manifest'))

    def test_cargo_workspace_features_and_lock_candidates(self):
        self.put('Cargo.toml','[workspace]\nmembers=["crates/a"]'); self.put('crates/a/Cargo.toml','[package]\nname="a"\nversion="0.1.0"\n[dependencies]\nserde={version="1",optional=true}\n[target.\'cfg(unix)\'.dependencies]\nlibc="0.2"\n[features]\nextra=["serde"]'); self.put('crates/a/src/lib.rs','mod x;'); self.put('crates/a/src/x.rs','pub fn f() {}'); self.put('crates/a/build.rs','fn main() {}'); self.put('Cargo.lock','version=3\n[[package]]\nname="a"\nversion="0.1.0"\ndependencies=["serde"]\n[[package]]\nname="serde"\nversion="1.0.0"')
        g=self.graph(); self.assertIn('target:crates/a/Cargo.toml#a',g.nodes); self.assertTrue(self.edge(g,'file:crates/a/src/lib.rs','file:crates/a/src/x.rs','module')); self.assertIn('BUILD_SCRIPT_NOT_EVALUATED',self.codes(g)); self.assertTrue(any(e.kind=='lock-candidate' for e in g.edges)); self.assertTrue(any(v.get('condition')=='cfg(unix)' for v in g.nodes.values()))

    def test_maven_multimodule_and_scopes(self):
        self.put('pom.xml','<project xmlns="http://maven.apache.org/POM/4.0.0"><artifactId>root</artifactId><packaging>pom</packaging><modules><module>app</module></modules></project>'); self.put('app/pom.xml','<project><artifactId>app</artifactId><dependencies><dependency><groupId>g</groupId><artifactId>a</artifactId><version>1</version><scope>test</scope></dependency></dependencies></project>'); self.put('app/src/main/java/A.java','class A {}')
        g=self.graph(); self.assertTrue(self.edge(g,'project:pom.xml','project:app/pom.xml','module')); self.assertTrue(any(v.get('scope')=='test' for v in g.nodes.values())); self.assertTrue(self.edge(g,'target:app/pom.xml#app','file:app/src/main/java/A.java','source-candidate'))

    def test_msbuild_references_and_solution(self):
        self.put('App.sln','Project("{A}") = "App", "app\\App.csproj", "{B}"\nEndProject'); self.put('app/App.csproj','<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup><ItemGroup Condition="x"><PackageReference Include="P" Version="1"/><ProjectReference Include="../lib/Lib.csproj"/></ItemGroup></Project>'); self.put('lib/Lib.csproj','<Project Sdk="Microsoft.NET.Sdk"/>'); self.put('app/A.cs','class A {}')
        g=self.graph(); self.assertTrue(self.edge(g,'project:App.sln','project:app/App.csproj','module')); self.assertTrue(self.edge(g,'project:app/App.csproj','project:lib/Lib.csproj','module')); self.assertTrue(any(v.get('condition')=='x' and v.get('name')=='P' for v in g.nodes.values())); self.assertIn('MSBUILD_MODEL_UNEVALUATED',self.codes(g))

    def test_make_ninja_bazel_meson_ant(self):
        self.put('a.c','int a;'); self.put('Makefile','all: a.o\na.o: a.c\n\ttouch should-not-exist'); self.put('build.ninja','build a.o: cc a.c\nbuild app: link a.o'); self.put('BUILD.bazel','cc_library(name="a",srcs=["a.c"])\ncc_binary(name="b",deps=[":a"])'); self.put('meson.build',"executable('app','a.c')"); self.put('build.xml','<project default="b"><target name="a"/><target name="b" depends="a"/></project>')
        g=self.graph(); self.assertTrue(self.edge(g,'target:Makefile#all','target:Makefile#a.o','links')); self.assertTrue(self.edge(g,'target:build.ninja#app','target:build.ninja#a.o','links')); self.assertTrue(self.edge(g,'target:BUILD.bazel#b','target:BUILD.bazel#a','links')); self.assertTrue(self.edge(g,'target:meson.build#app','file:a.c','source-candidate')); self.assertTrue(self.edge(g,'target:build.xml#b','target:build.xml#a','links')); self.assertFalse((self.root/'should-not-exist').exists())

    def test_no_script_execution_or_symlink_follow(self):
        marker=Path(self.temp.name)/'marker'; self.put('setup.py',f'open({str(marker)!r}, "w").write("executed")'); self.put('build.rs','fn main() { panic!("never"); }'); self.put('Makefile','all:\n\tfalse'); self.put('CMakeLists.txt',f'execute_process(COMMAND touch "{marker}")'); self.put('pom.xml','<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><project>&e;</project>')
        outside=Path(self.temp.name)/'outside.py'; outside.write_text('x=1')
        try: (self.root/'link.py').symlink_to(outside)
        except OSError: pass
        g=self.graph(); self.assertFalse(marker.exists()); self.assertNotIn('file:link.py',g.nodes); self.assertIn('MANIFEST_REJECTED',self.codes(g)); self.assertIn('BUILD_SYSTEM_UNEVALUATED',self.codes(g))

    def test_limits_and_nonregular(self):
        self.put('a.py','x=1'); self.put('b.py','x'*50); self.put('c.py','x=3'); g=analyze(self.root,limits=Limits(files=2,file_bytes=10,total_bytes=100)); self.assertIn('FILE_LIMIT',self.codes(g)); self.assertIn('UNREADABLE_OR_LIMITED',self.codes(g)); self.assertIsNone(g.nodes['file:b.py']['sha256']); self.assertNotIn('file:c.py',g.nodes)

    def test_cache_warm_determinism_and_dependency_rebinding(self):
        self.put('a.py','import b'); cache=ParseCache(); first=report(analyze(self.root,cache=cache)); second=report(analyze(self.root,cache=cache)); self.assertEqual(first,second); self.assertEqual(cache.hits,1); self.put('b.py','x=1'); g=analyze(self.root,cache=cache); self.assertTrue(self.edge(g,'file:a.py','file:b.py','imports')); self.assertEqual(cache.hits,2); self.assertEqual(cache.misses,2)

    def test_iterative_scc_large_cycle(self):
        g=Graph(); n=5000
        for i in range(n): g.node(str(i),'unit')
        for i in range(n): g.edge(str(i),str((i+1)%n),'imports')
        self.assertEqual(len(g.scc({'imports'})[0]),n)

    def test_plan_crosses_nested_ownership_and_preserves_target_scoping(self):
        graph = Graph()
        for kind, nodes in {
            'repository': ('repository',), 'project': ('app-project', 'lib-project'),
            'target': ('app', 'lib', 'test'), 'file': ('shared',),
        }.items():
            for node in nodes:
                graph.node(node, kind)
        graph.edge('app-project', 'app', 'declares')
        graph.edge('app-project', 'lib', 'links')
        graph.edge('lib-project', 'lib', 'declares')
        graph.edge('lib-project', 'test', 'declares')
        graph.edge('lib-project', 'shared', 'manifest')
        graph.edge('shared', 'lib', 'imports')
        before = {entry['target']: entry for entry in plan(graph, max_memberships=12)}
        self.assertEqual(before['app']['closure_nodes'], ['app', 'app-project', 'lib', 'lib-project', 'shared'])
        with self.assertRaisesRegex(ValueError, 'target closure aggregate membership limit exceeded'):
            plan(graph, max_memberships=11)

        graph.edge('shared', 'test', 'compiler-link-candidate', 'app')
        graph.diag('shared', 'COMPILER_LINK_CANDIDATE_AMBIGUOUS', 'app')
        after = {entry['target']: entry for entry in plan(graph)}
        self.assertNotEqual(before['app']['input_fingerprint'], after['app']['input_fingerprint'])
        self.assertIn('COMPILER_LINK_CANDIDATE_AMBIGUOUS', after['app']['blockers'])
        self.assertEqual(before['lib'], after['lib'])
        self.assertEqual(before['test'], after['test'])

    def test_deterministic_report_across_paths(self):
        self.put('main.py','if __name__=="__main__": print(1)'); other=Path(self.temp.name)/'other'; shutil.copytree(self.root,other); self.assertEqual(report(self.graph()),report(analyze(other)))

    def test_compile_db_handoff_rejects_unsafe_flags_and_outside_selection(self):
        self.put('CMakeLists.txt','add_library(a STATIC a.c)'); self.put('a.c','unsigned f(unsigned x){return x;}'); self.put('unrelated.c','unsigned g(unsigned x){return x;}'); rows=[{'directory':str(self.root),'file':'a.c','arguments':['clang','-std=c17','-c','a.c','-fplugin=x.so']}]; self.put('compile_commands.json',json.dumps(rows)); g=self.graph()
        with self.assertRaisesRegex(ValueError,'COMPILE_FLAG_UNSUPPORTED'): native_flow_manifest(g,self.root,'target:CMakeLists.txt#a',[{'file':'a.c','functions':['f']}],{'language':'cpp'})
        with self.assertRaisesRegex(ValueError,'outside target'): native_flow_manifest(g,self.root,'target:CMakeLists.txt#a',[{'file':'unrelated.c','functions':['g']}],{'language':'cpp'})
        self.put('a.c','changed');
        with self.assertRaisesRegex(ValueError,'snapshot changed'): native_flow_manifest(g,self.root,'target:CMakeLists.txt#a',[{'file':'a.c','functions':['f']}],{'language':'cpp'})

    @unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang required')
    def test_native_handoff_multifile_compile_link_and_differential_execution(self):
        from compiler_pipeline.native import flow_project
        self.put('CMakeLists.txt','add_library(a STATIC a.c b.c)'); self.put('a.c','unsigned int inc(unsigned int x){return x+1;}'); self.put('b.c','unsigned int inc(unsigned int); unsigned int calc(unsigned int x){return inc(x);}')
        self.put('tests/broken.c',b'\xff'); self.put('compile_commands.json',json.dumps([{'directory':str(self.root),'file':x,'arguments':['clang','-std=c17','-c',x]} for x in ('a.c','b.c')]))
        config=native_flow_manifest(self.graph(),self.root,'target:CMakeLists.txt#a',[{'file':'a.c','functions':['inc']},{'file':'b.c','functions':['calc']}],{'language':'cpp'}); out=Path(self.temp.name)/'out'; r=flow_project.migrate(self.root,config,out,trusted=True,compile_target=True)
        self.assertEqual(r['status'],'COMPILE_CHECK_PASSED',r); self.assertEqual(r['call_graph']['calc'],['inc']); self.assertEqual(r['link_check']['returncode'],0)
        # Two independently built libraries with a fixed trusted fixture harness.
        harness='''#include <stdio.h>\nunsigned int calc(unsigned int);\nint main(void){unsigned int x;while(scanf("%u",&x)==1) printf("%u\\n",calc(x));return 0;}'''
        work=Path(self.temp.name); c=work/'h.c'; cpp=work/'h.cpp'; c.write_text(harness); cpp.write_text(harness)
        original=work/'original'; target=work/'target'; subprocess.run(['clang','-std=c17',str(self.root/'a.c'),str(self.root/'b.c'),str(c),'-o',str(original)],check=True,timeout=15); subprocess.run(['clang++','-std=c++20',str(out/'src/migrated.cpp'),str(cpp),'-o',str(target)],check=True,timeout=15)
        payload=b'0 1 2 100 4294967295\n'; a=subprocess.run([str(original)],input=payload,capture_output=True,timeout=5); b=subprocess.run([str(target)],input=payload,capture_output=True,timeout=5)
        self.assertEqual((a.returncode,a.stdout,a.stderr),(b.returncode,b.stdout,b.stderr)); self.assertEqual(a.stdout.replace(b'\r\n',b'\n'),b'1\n2\n3\n101\n0\n'); self.assertFalse(r['proof'])

    @unittest.skipUnless(shutil.which('clang'),'Clang required')
    @unittest.skipIf(sys.platform=='win32','the bounded inventory needs POSIX resource limits')
    def test_import_real_compiler_evidence_and_reject_stale_header(self):
        from compiler_pipeline.api_inventory import inventory
        from repository_engine.compiler_evidence import attach
        self.put('CMakeLists.txt','add_library(a STATIC a.c)'); header=self.put('a.h','unsigned int inc(unsigned int);'); source=self.put('a.c','#include "a.h"\nunsigned int calc(unsigned int x){return inc(x);}')
        payload=inventory(source,'c',trusted=True); self.assertEqual(payload['status'],'COMPILER_AST_INVENTORY')
        g=self.graph(); rid=attach(g,self.root,payload); self.assertTrue(self.edge(g,rid,'file:a.h','compiler-dependency')); self.assertTrue(any(e.kind=='reported-declaration' and e.target=='file:a.h' for e in g.edges)); self.assertFalse(g.nodes[rid]['authorization'])
        header.write_text('unsigned int inc(unsigned int); /* changed */')
        with self.assertRaisesRegex(ValueError,'dependency missing or changed'): attach(self.graph(),self.root,payload)

    def test_corpus_pinned_archive_and_exclusion(self):
        cache=Path(self.temp.name)/'cache'; rev='a'*40; path=cache/'owner/project'/(rev+'.zip'); path.parent.mkdir(parents=True)
        with zipfile.ZipFile(path,'w') as z: z.writestr('project/main.py','if __name__=="__main__": print(1)')
        entry={'repo':'owner/project','commit':rev,'archive_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}; m=self.put('manifest.json',json.dumps([entry])); r=benchmark([m,m],cache); self.assertEqual(r['status_counts'],{'DISCOVERY_EVIDENCE':1}); self.assertEqual(r['verified_migrations'],0); self.assertEqual(benchmark([m],cache,excluded=[entry])['rows'],[])
        entry['archive_sha256']='b'*64; self.put('manifest.json',json.dumps([entry])); self.assertEqual(benchmark([m],cache)['status_counts'],{'ARCHIVE_UNVERIFIED':1})

    def test_corpus_archive_traversal_rejected(self):
        p=Path(self.temp.name)/'bad.zip'
        with zipfile.ZipFile(p,'w') as z: z.writestr('../escape','data')
        with self.assertRaisesRegex(ValueError,'unsafe archive'): extract_snapshot(p,self.root)
        self.assertFalse((self.root.parent/'escape').exists())

    def test_cli_no_overwrite_and_no_repository_mutation(self):
        self.put('main.py','if __name__=="__main__": print(1)'); before={p.name:p.read_bytes() for p in self.root.iterdir()}; output=Path(self.temp.name)/'output'; cmd=[sys.executable,str(Path(__file__).resolve().parents[1] / 'migrator.py'),'repository',str(self.root),str(output),'--to','cpp']; first=subprocess.run(cmd,capture_output=True,timeout=15); self.assertEqual(first.returncode,0,first.stderr); self.assertEqual(subprocess.run(cmd,capture_output=True,timeout=15).returncode,2); self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()}); self.assertEqual(json.loads((output/'repository-report.json').read_text())['summary']['verified_migrations'],0)

if __name__=='__main__': unittest.main()
