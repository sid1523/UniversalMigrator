"""Pass 2 integration and adversarial cases; no upstream scripts executed."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from repository_engine.engine import analyze, report
from repository_engine.cache import PersistentParseCache
from repository_engine.impact import compare
from repository_engine.resolution import compatible
from repository_engine.cmake_evidence import attach as attach_cmake


class RepositoryPass2(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name); self.root=self.work/'repo'; self.root.mkdir()
    def put(self,p,text):
        f=self.root/p; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(text); return f
    def graph(self): return analyze(self.root)
    def plan(self,g,t): return next(x for x in report(g)['plans'] if x['target']==t)
    def edges(self,g,kind): return [(e.source,e.target) for e in g.edges if e.kind==kind]
    def test_cargo_workspace_isolation_and_path_reference(self):
        self.put('Cargo.toml','[workspace]\nmembers=["a","b","unused"]')
        for p in ('a','b','unused'):
            self.put(p+'/Cargo.toml',f'[package]\nname="{p}"\nversion="1.0.0"'+('\n[dependencies]\nb={path="../b"}' if p=='a' else ''))
            self.put(p+'/src/lib.rs','pub fn f() {}')
        g=self.graph(); p=self.plan(g,'target:a/Cargo.toml#a')
        self.assertIn('file:b/src/lib.rs',p['candidate_files']); self.assertNotIn('file:unused/src/lib.rs',p['candidate_files'])
        self.assertTrue(self.edges(g,'project-reference'))
    def test_cargo_lock_workspace_and_versions(self):
        self.put('Cargo.toml','[workspace]\nmembers=["a"]'); self.put('a/Cargo.toml','[package]\nname="a"\nversion="0.1.0"\n[dependencies]\nfoo="^1.2"'); self.put('a/src/lib.rs','pub fn f() {}')
        self.put('Cargo.lock','version=3\n[[package]]\nname="foo"\nversion="1.9.0"\nsource="registry+https://github.com/rust-lang/crates.io-index"\ndependencies=["bar"]\n[[package]]\nname="foo"\nversion="2.0.0"\nsource="registry+https://github.com/rust-lang/crates.io-index"\n[[package]]\nname="bar"\nversion="1.0.0"')
        g=self.graph(); edges=self.edges(g,'lock-version-candidate'); self.assertEqual(len(edges),1); self.assertEqual(g.nodes[edges[0][1]]['constraint'],'1.9.0'); p=self.plan(g,'target:a/Cargo.toml#a'); self.assertIn('file:Cargo.lock',p['candidate_files']); self.assertIn('bar',[g.nodes[d]['name'] for d in p['dependencies']])
        self.assertNotIn('2.0.0',[g.nodes[d]['constraint'] for d in p['dependencies']]); self.assertIsNone(p['success_category'])
    def test_version_comparators_and_unknown(self):
        for spec,v,result in [('^0.2.3','0.2.9',True),('^0.2.3','0.3.0',False),('0','0.9.0',True),('^0.0.3','0.0.4',False),('~1.2','1.3.0',False),('>=1.2.0','2.0.0',True),('1.*','1.0.0',None),('1.0.0-alpha','1.0.0',None)]: self.assertIs(compatible('cargo',spec,v),result)
        self.assertIs(compatible('nuget','[1.0.0]','1.0.0'),True); self.assertIsNone(compatible('nuget','1.0.0','1.0.0'))
    def test_python_lock_is_owner_scoped(self):
        for p,v in [('a','1.2'),('b','2.2')]:
            self.put(f'{p}/pyproject.toml','[project]\nname="demo"\ndependencies=["some_pkg>=1"]\n[project.scripts]\nrun="app:main"'); self.put(f'{p}/app.py','def main(): return 1')
            self.put(f'{p}/uv.lock',f'[[package]]\nname="some-pkg"\nversion="{v}"\nsource={{registry="https://pypi.org/simple"}}')
        g=self.graph(); edges=self.edges(g,'lock-version-candidate'); self.assertEqual(len(edges),2)
        for src,dst in edges: self.assertEqual(g.nodes[src]['declared_by'].split('/')[0],g.nodes[dst]['declared_by'].split('/')[0])
        p=self.plan(g,'target:a/pyproject.toml#run'); self.assertNotIn('file:b/uv.lock',p['candidate_files'])
    def test_git_source_never_equated_with_registry(self):
        self.put('Cargo.toml','[package]\nname="app"\nversion="1.0.0"\n[dependencies]\nfoo="1"'); self.put('src/lib.rs','pub fn f() {}'); self.put('Cargo.lock','[[package]]\nname="foo"\nversion="1.0.0"\nsource="git+https://example.com/foo"')
        g=self.graph(); self.assertFalse(self.edges(g,'lock-version-candidate')); self.assertTrue(self.edges(g,'lock-unverified-candidate'))
    def test_requirements_recursive_and_constraints_not_dependencies(self):
        self.put('requirements.txt','-r extra.txt\n-c constraints.txt'); self.put('extra.txt','-r requirements.txt\nfoo==1'); self.put('constraints.txt','bar==2')
        g=self.graph(); self.assertIn('project:extra.txt',g.nodes); self.assertEqual(len(self.edges(g,'requirements-include')),2); self.assertTrue(self.edges(g,'constraint-manifest')); self.assertFalse(any(n.get('name')=='bar' for n in g.nodes.values()))
    def test_python_reexport_and_local_shadow(self):
        self.put('pkg/__init__.py','from .impl import f as public'); self.put('pkg/impl.py','def f(): return 7'); self.put('app.py','from pkg import public as run\ndef main(): return run()\ndef shadow(run): return run()\ndef assigned():\n    run=lambda: 2\n    return run()')
        g=self.graph(); edges=self.edges(g,'binding-candidate'); self.assertEqual(len(edges),1); self.assertEqual(edges[0][1],'symbol:pkg/impl.py:1:f'); self.assertEqual(g.nodes[edges[0][0]]['caller'],'main'); self.assertFalse(g.nodes[edges[0][0]]['authorization'])
    def test_python_nested_roots_and_reassignment(self):
        for name in ('a','b'):
            self.put(f'{name}/pyproject.toml','[project]\nname="pkg"'); self.put(f'{name}/src/pkg/api.py','def f(): return 1'); self.put(f'{name}/src/pkg/entry.py','from .api import f\ndef run(): return f()')
        self.put('a/src/pkg/dynamic.py','from .api import f\nf=0\ndef run(): return f()')
        g=self.graph(); edges=self.edges(g,'binding-candidate'); self.assertEqual(len(edges),2)
        for a,b in edges: self.assertEqual(a.split('/')[0].split(':')[1],b.split('/')[0].split(':')[1])
    def test_python_reexport_cycle_no_binding(self):
        self.put('a.py','from b import f\ndef main(): return f()'); self.put('b.py','from a import f')
        g=self.graph(); self.assertFalse(self.edges(g,'binding-candidate')); self.assertTrue(any(d.code=='PYTHON_STATIC_CALL_UNRESOLVED' for d in g.diagnostics))
    def test_cmake_cross_directory_and_bazel_cross_package(self):
        self.put('CMakeLists.txt','add_subdirectory(lib)\nadd_executable(app a.c)\ntarget_link_libraries(app PRIVATE util)'); self.put('a.c','int main(){return 0;}'); self.put('lib/CMakeLists.txt','add_library(util STATIC b.c)'); self.put('lib/b.c','int f(){return 1;}'); self.put('other/CMakeLists.txt','add_library(util STATIC x.c)'); self.put('other/x.c','int x;')
        self.put('BUILD.bazel','cc_binary(name="app",srcs=["a.c"],deps=["//lib:util"])'); self.put('lib/BUILD.bazel','cc_library(name="util",srcs=["b.c"])')
        g=self.graph();
        for target in ('target:CMakeLists.txt#app','target:BUILD.bazel#app'):
            files=self.plan(g,target)['candidate_files']; self.assertIn('file:lib/b.c',files); self.assertNotIn('file:other/x.c',files)
    def test_msbuild_reference_target_closure(self):
        self.put('a/A.csproj','<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><ProjectReference Include="../b/B.csproj"/></ItemGroup></Project>'); self.put('b/B.csproj','<Project Sdk="Microsoft.NET.Sdk"/>'); self.put('a/A.cs','class A {}'); self.put('b/B.cs','class B {}')
        g=self.graph(); self.assertIn('file:b/B.cs',self.plan(g,'target:a/A.csproj#A')['candidate_files'])
    def test_persistent_cache_and_snapshot_invalidation(self):
        self.put('app.py','import helper\nif __name__=="__main__": pass'); self.put('helper.py','def f(): return 1'); self.put('other.py','if __name__=="__main__": pass')
        path=self.work/'cache.db'
        with PersistentParseCache(path) as c: a=report(analyze(self.root,cache=c)); self.assertEqual(c.disk_writes,3)
        with PersistentParseCache(path) as c: b=report(analyze(self.root,cache=c)); self.assertEqual(c.disk_hits,3)
        self.assertEqual(a,b)
        self.put('helper.py','def f(): return 2')
        with PersistentParseCache(path) as c: d=report(analyze(self.root,cache=c)); self.assertEqual(c.disk_hits,2); self.assertEqual(c.misses,1)
        result=compare(b,d); statuses={x['target']:x['status'] for x in result['targets']}; self.assertEqual(statuses['entry:app.py'],'affected'); self.assertEqual(statuses['entry:other.py'],'unchanged_evidence')
        b['nodes']['repository']['tampered']=True
        with self.assertRaisesRegex(ValueError,'digest'): compare(b,d)
    def test_cache_corrupted_payload_reparsed(self):
        self.put('a.py','def f(): return 1'); path=self.work/'cache.db'
        with PersistentParseCache(path) as c: a=report(analyze(self.root,cache=c)); c.db.execute('UPDATE parse_facts SET payload=?',(b'bad',)); c.db.commit()
        with PersistentParseCache(path) as c: b=report(analyze(self.root,cache=c)); self.assertEqual(c.disk_rejections,1)
        self.assertEqual(a,b)
    @unittest.skipUnless(shutil.which('cmake') and shutil.which('cc'),'CMake/CC required')
    def test_real_cmake_file_api_configuration(self):
        self.put('CMakeLists.txt','cmake_minimum_required(VERSION 3.16)\nproject(demo LANGUAGES C)\nset(SOURCES a.c)\nadd_subdirectory(lib)\nadd_executable(app ${SOURCES})\ntarget_link_libraries(app PRIVATE util)\nif(ENABLE_TESTS)\nadd_executable(tests tests.c)\nendif()')
        self.put('a.c','int main(void){return 0;}'); self.put('tests.c','int main(void){return 0;}'); self.put('lib/CMakeLists.txt','add_library(util STATIC b.c)'); self.put('lib/b.c','int f(void){return 1;}')
        build=self.work/'build'; query=build/'.cmake/api/v1/query'; query.mkdir(parents=True); (query/'codemodel-v2').touch()
        generator = ['-G', 'MinGW Makefiles'] if sys.platform == 'win32' and shutil.which('mingw32-make') else []
        subprocess.run(['cmake', *generator, '-S', str(self.root), '-B', str(build), '-DENABLE_TESTS=OFF'],
                       check=True, capture_output=True, timeout=90)
        index=next((query.parent/'reply').glob('index-*.json')); g=self.graph(); self.assertNotIn('target:CMakeLists.txt#app',g.nodes); pid=attach_cmake(g,self.root,index)
        observed={n['name']:k for k,n in g.nodes.items() if n.get('observation')==pid}; self.assertEqual(set(observed),{'app','util'}); p=self.plan(g,observed['app']); self.assertIn('file:a.c',p['candidate_files']); self.assertIn('file:lib/b.c',p['candidate_files']); self.assertNotIn('file:tests.c',p['candidate_files']); self.assertIsNone(p['success_category'])
        attach_cmake(g,self.root,index)
        other=self.work/'other'; other.mkdir()
        with self.assertRaisesRegex(ValueError,'root'): attach_cmake(g,other,index)
    def test_cmake_file_api_traversal_rejected_atomically(self):
        g=self.graph(); original=g.report(); p=self.work/'index.json'; p.write_text(json.dumps({'objects':[{'kind':'codemodel','version':{'major':2},'jsonFile':'../evil.json'}]}))
        with self.assertRaisesRegex(ValueError,'unsafe'): attach_cmake(g,self.root,p)
        self.assertEqual(original,g.report())

    def test_cmake_generator_targets_stay_out_of_source_target_closures(self):
        reply = self.work / 'reply'
        reply.mkdir()

        def write(name, data):
            (reply / name).write_text(json.dumps(data), encoding='utf-8')

        entries = []
        for name, kind, generator, dependencies in (
            ('app', 'EXECUTABLE', False, ['ZERO_CHECK', 'custom', 'missing']),
            ('ZERO_CHECK', 'UTILITY', True, []),
            ('custom', 'UTILITY', False, []),
        ):
            filename = f'{name}.json'
            entries.append({'id': name, 'name': name, 'jsonFile': filename})
            write(filename, {'id': name, 'name': name, 'type': kind,
                             'isGeneratorProvided': generator,
                             'dependencies': [{'id': dep} for dep in dependencies]})
        version = {'major': 2}
        write('index.json', {'objects': [{'kind': 'codemodel', 'version': version, 'jsonFile': 'model.json'}]})
        write('model.json', {'kind': 'codemodel', 'version': version,
                             'paths': {'source': str(self.root), 'build': str(self.work / 'build')},
                             'configurations': [{'name': 'Debug', 'targets': entries}]})

        graph = self.graph()
        observation = attach_cmake(graph, self.root, reply / 'index.json')
        observed = {node['name']: key for key, node in graph.nodes.items() if node.get('observation') == observation}
        self.assertEqual(set(observed), {'app', 'custom'})
        app = observed['app']
        self.assertEqual({edge.target for edge in graph.edges if edge.source == app and edge.kind == 'links'},
                         {observed['custom']})
        self.assertEqual({diag.detail for diag in graph.diagnostics
                          if diag.owner == app and diag.code == 'CMAKE_TARGET_DEPENDENCY_UNRESOLVED'}, {'missing'})

    @unittest.skipUnless(shutil.which('clang'),'Clang required')
    @unittest.skipIf(sys.platform=='win32','the bounded inventory needs POSIX resource limits')
    def test_real_clang_cross_translation_unit_candidate(self):
        from compiler_pipeline.api_inventory import inventory
        from repository_engine.compiler_evidence import attach,link_candidates
        self.put('CMakeLists.txt','add_library(lib STATIC a.c b.c)'); self.put('a.h','unsigned f(unsigned x);'); a=self.put('a.c','#include "a.h"\nunsigned f(unsigned x){return x+1;}'); b=self.put('b.c','#include "a.h"\nunsigned run(unsigned x){return f(x);}')
        g=self.graph()
        for f in (a,b): attach(g,self.root,inventory(f,'c',trusted=True))
        link_candidates(g); e=self.edges(g,'compiler-link-candidate'); self.assertEqual(len(e),1); self.assertEqual(g.nodes[e[0][1]]['symbol'],'f'); self.assertFalse(g.nodes[e[0][1]]['authorization']); before=g.report(); link_candidates(g); self.assertEqual(before,g.report())
    def test_lock_cycles_detected_in_dependency_graph(self):
        self.put('Cargo.lock','[[package]]\nname="a"\nversion="1.0.0"\ndependencies=["b"]\n[[package]]\nname="b"\nversion="1.0.0"\ndependencies=["a"]')
        g=self.graph(); cycles=g.report()['cycles']; self.assertTrue(any({g.nodes[n]['name'] for n in cycle}=={'a','b'} for cycle in cycles))
