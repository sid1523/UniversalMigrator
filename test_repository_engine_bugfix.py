"""Reproductions for Pass 4 correctness defects (no new feature scope)."""
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import os
import zipfile
import tempfile
import unittest
from unittest.mock import patch

from repository_engine.engine import analyze, plan, report
from repository_engine.model import Graph
from repository_engine.impact import restore, compare as impact
from repository_engine.handoff import native_flow_manifest
from repository_engine.compiler_evidence import attach as attach_compiler
from repository_engine.ninja_evidence import attach as attach_ninja, SCHEMA as NINJA_SCHEMA
from repository_engine.verification import capture, tree_snapshot
from repository_engine.cache import PersistentParseCache
from repository_engine.corpus import benchmark, extract_snapshot


class BugFixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.root = self.work / 'repo'
        self.root.mkdir()

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_member_reassignment_does_not_bind_original_function(self):
        self.put('lib.py', 'def f(): return 1\n')
        self.put('app.py', 'import lib as alias\nalias.f = lambda: 2\ndef run(): return alias.f()\n')
        g = analyze(self.root)
        self.assertFalse(any(e.kind == 'binding-candidate' for e in g.edges))

    def test_default_expression_module_rebinding_not_ignored(self):
        self.put('lib.py', 'def f(): return 1\n')
        self.put('app.py', 'from lib import f\ndef reset(x=(f := lambda: 2)): pass\ndef run(): return f()\n')
        g = analyze(self.root)
        self.assertFalse(any(e.kind == 'binding-candidate' for e in g.edges))

    def test_ordinary_attribute_assignment_does_not_disable_unrelated_alias(self):
        self.put('lib.py', 'def f(): return 1\n')
        self.put('app.py', 'import lib as alias\nclass C:\n def update(self): self.x=1\ndef run(): return alias.f()\n')
        g = analyze(self.root)
        self.assertTrue(any(e.kind == 'binding-candidate' and e.target == 'symbol:lib.py:1:f' for e in g.edges))

    def test_duplicate_compile_command_is_idempotent(self):
        source = self.put('a.c', 'int f(void){return 1;}')
        row = {'directory': str(self.root), 'file': str(source), 'arguments': ['clang','-c',str(source)]}
        self.put('compile_commands.json', json.dumps([row,row]))
        g = analyze(self.root)
        self.assertFalse(any(d.code == 'MANIFEST_REJECTED' for d in g.diagnostics))
        self.assertEqual(sum(n['kind'] == 'compile-unit' for n in g.nodes.values()), 1)

    def test_rejected_manifest_discards_partial_evidence(self):
        self.put('a/compile_commands.json', json.dumps([
            {'directory': str(self.root), 'file': 'valid.c', 'arguments': ['clang', '-c', 'valid.c']},
        ]))
        self.put('b/compile_commands.json', json.dumps([
            {'directory': str(self.root), 'file': 'valid.c', 'arguments': ['clang', '-c', 'valid.c']},
            {'directory': str(self.root), 'file': 'partial.c', 'command': 'clang -c partial.c'},
            {},
        ]))
        self.put('broken/pyproject.toml', '[project]\nname = "partial"\ndependencies = ["valid>=1", 42]')
        graph = analyze(self.root)
        rejected = {'project:b/compile_commands.json', 'project:broken/pyproject.toml'}
        self.assertEqual({d.owner for d in graph.diagnostics if d.code == 'MANIFEST_REJECTED'}, rejected)
        self.assertEqual([node['file'] for node in graph.nodes.values() if node['kind'] == 'compile-unit'], ['valid.c'])
        self.assertFalse(any(e.source in rejected and e.kind in {'declares', 'depends'} for e in graph.edges))
        self.assertFalse(any(d.code == 'COMPILE_COMMAND_NOT_TOKENIZED' for d in graph.diagnostics))
        self.assertNotIn('metadata', graph.nodes['project:broken/pyproject.toml'])

    def test_same_line_lexical_declarations_do_not_collide(self):
        self.put('A.java','class Outer { class A {} interface A2 {} } class Other { interface A {} }')
        g = analyze(self.root)
        self.assertEqual(sum(n['kind'] == 'symbol' and n['name'] == 'A' for n in g.nodes.values()),2)

    def test_scoped_compiler_diagnostic_does_not_pollute_sibling(self):
        g = Graph(); g.node('repository','repository')
        for t in ('A','B'):
            g.node(t,'target',target_type='library'); g.node('call','compiler-call'); g.edge(t,'call','call-site')
        before = report(g)
        g.diag('call','COMPILER_LINK_CANDIDATE_MISSING','B')
        after = report(g); p = {x['target']:x for x in after['plans']}
        self.assertNotIn('COMPILER_LINK_CANDIDATE_MISSING',p['A']['blockers'])
        self.assertIn('COMPILER_LINK_CANDIDATE_MISSING',p['B']['blockers'])
        changes = {x['target']:x for x in impact(before,after)['targets']}
        self.assertEqual(changes['A']['status'],'unchanged_evidence')
        self.assertEqual(changes['A']['changed_evidence'],[])
        self.assertEqual(changes['B']['status'],'affected')

    def test_handoff_does_not_follow_excluded_project_membership(self):
        a = self.put('a.c','int a(void){return 1;}'); b = self.put('b.c','int b(void){return 2;}')
        self.put('CMakeLists.txt','add_library(a STATIC a.c)')
        rows = [{'directory':str(self.root),'file':str(p),'arguments':['clang','-std=c17','-c',str(p)]} for p in (a,b)]
        self.put('compile_commands.json',json.dumps(rows)); g=analyze(self.root)
        tid='target:CMakeLists.txt#a'; g.node('project:unrelated','project',root='.',system='cmake',manifest='CMakeLists.txt')
        g.edge(tid,'project:compile_commands.json','depends'); g.edge('project:compile_commands.json','project:unrelated','module'); g.edge('project:unrelated','file:b.c','source-candidate')
        self.assertNotIn('file:b.c',next(p for p in plan(g) if p['target']==tid)['candidate_files'])
        with self.assertRaisesRegex(ValueError,'outside target'):
            native_flow_manifest(g,self.root,tid,[{'file':'b.c','functions':['b']}],{'language':'cpp'})

    def test_invalid_snapshot_cannot_disappear_in_delta(self):
        file=self.put('data','x')
        with self.assertRaises(ValueError):
            capture('case',file,file,file,0,{}, {'invalid':None})

    @unittest.skipIf(os.name=='nt','colon is not a valid Windows filename')
    def test_snapshot_rejects_unrepresentable_paths_at_capture(self):
        self.put('bad:name','x')
        with self.assertRaises(ValueError): tree_snapshot(self.root)

    def test_graph_restore_rejects_inconsistent_derived_cycles(self):
        g=Graph(); g.node('repository','repository'); g.node('A','target'); g.node('B','target'); g.edge('A','B','depends'); g.edge('B','A','depends')
        r=g.report(); r['cycles']=[]; r.pop('digest')
        r['digest']=hashlib.sha256(json.dumps(r,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        with self.assertRaises(ValueError): restore(r)

    def test_graph_restore_rejects_duplicate_edges_even_with_valid_digest(self):
        g=Graph(); g.node('repository','repository'); g.node('A','target'); g.edge('repository','A','declares')
        r=g.report(); r['edges'].append(copy.deepcopy(r['edges'][0])); r.pop('digest')
        r['digest']=hashlib.sha256(json.dumps(r,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        with self.assertRaises(ValueError): restore(r)

    def test_alternate_python_registry_not_equated_with_default(self):
        self.put('pyproject.toml','[project]\nname="app"\ndependencies=["foo==1.0"]')
        self.put('uv.lock','[[package]]\nname="foo"\nversion="1.0"\nsource={registry="https://private.example/simple"}')
        g=analyze(self.root)
        self.assertFalse(any(e.kind=='lock-version-candidate' for e in g.edges))
        self.assertTrue(any(e.kind=='lock-unverified-candidate' for e in g.edges))

    def test_invalid_compiler_binding_fields_rejected_atomically(self):
        p=self.put('a.c','int a(void){return 1;}'); h=hashlib.sha256(p.read_bytes()).hexdigest(); g=analyze(self.root); before=g.report()
        payload={'status':'COMPILER_AST_INVENTORY','compiler_version':'clang fixture','compiler_arguments':[str(p)],'dependency_sha256':{str(p):h},'source_sha256':h,'functions':[{'symbol':'a','signature':'int (void)','mangled':[]}],'calls':[]}
        with self.assertRaises(ValueError): attach_compiler(g,self.root,payload)
        self.assertEqual(g.report(),before)

    def test_missing_local_ninja_manifest_rejected(self):
        mf=self.put('build.ninja','rule cc\n command = cc $in -o $out\nbuild a.o: cc a.c\n'); self.put('a.c','int a;')
        payload={'schema':NINJA_SCHEMA,'source_root':str(self.root),'build_root':str(self.root),'manifest_sha256':hashlib.sha256(mf.read_bytes()).hexdigest(),'ninja_version':'1.12.1','targets':[{'target':'a.o','inputs':['a.c']}],'authorization':False}
        mf.unlink(); g=analyze(self.root); before=g.report()
        with self.assertRaises(ValueError): attach_ninja(g,self.root,payload)
        self.assertEqual(g.report(),before)

    def test_corpus_unreadable_archive_does_not_abort_batch(self):
        cache=self.work/'cache'; rev='a'*40; p=cache/'owner/project'/(rev+'.zip'); p.parent.mkdir(parents=True); p.write_bytes(b'broken')
        manifest=self.put('manifest.json',json.dumps([{'repo':'owner/project','commit':rev,'archive_sha256':'f'*64},{'repo':'owner/other','commit':rev,'archive_sha256':'f'*64}]))
        with patch('repository_engine.corpus.sha256',side_effect=PermissionError('unreadable')):
            result=benchmark([manifest],cache)
        self.assertEqual(result['status_counts'],{'ARCHIVE_MISSING':1,'REJECTED':1})

    def test_busy_optional_cache_read_falls_back_to_parser(self):
        self.put('a.py','def f(): return 1')
        expected=report(analyze(self.root))
        db=self.work/'cache.db'
        with PersistentParseCache(db) as cache:
            cache.db.execute('PRAGMA busy_timeout=0')
            other=sqlite3.connect(db,timeout=0)
            try:
                other.execute('BEGIN EXCLUSIVE')
                actual=report(analyze(self.root,cache=cache))
                self.assertEqual(actual,expected)
                self.assertGreater(cache.disk_rejections,0)
            finally: other.close()

    def test_custom_cargo_crate_root_resolves_sibling_module(self):
        self.put('Cargo.toml','[package]\nname="app"\nversion="1.0.0"\n[[bin]]\nname="tool"\npath="tools/tool.rs"')
        self.put('tools/tool.rs','mod util; fn main() {}')
        self.put('tools/util.rs','pub fn actual() {}')
        self.put('tools/tool/util.rs','pub fn unrelated() {}')
        g=analyze(self.root); p=next(p for p in plan(g) if p['target']=='target:Cargo.toml#tool@bin')
        self.assertIn('file:tools/util.rs',p['candidate_files'])
        self.assertNotIn('file:tools/tool/util.rs',p['candidate_files'])

    def test_unrecognized_lock_source_not_assumed_default_registry(self):
        self.put('pyproject.toml','[project]\nname="app"\ndependencies=["foo==1.0"]')
        self.put('uv.lock','[[package]]\nname="foo"\nversion="1.0"\nsource={unexpected="unknown"}')
        g=analyze(self.root)
        self.assertFalse(any(e.kind=='lock-version-candidate' for e in g.edges))
        self.assertTrue(any(e.kind=='lock-unverified-candidate' for e in g.edges))

    def test_target_scoped_link_edge_not_hashed_for_other_targets(self):
        g=Graph(); g.node('repository','repository'); g.node('call','compiler-call'); g.node('def','compiler-symbol')
        for t in ('A','B'):
            g.node(t,'target',target_type='library'); g.edge(t,'call','call-site'); g.edge(t,'def','declares-symbol')
        before=report(g); g.edge('call','def','compiler-link-candidate','B'); after=report(g)
        changes={x['target']:x for x in impact(before,after)['targets']}
        self.assertEqual(changes['A']['status'],'unchanged_evidence')
        self.assertEqual(changes['A']['changed_evidence'],[])
        self.assertEqual(changes['B']['status'],'affected')

    def test_case_colliding_implicit_zip_directories_rejected(self):
        archive=self.work/'repo.zip'; dest=self.work/'unzip'; dest.mkdir()
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('repo/Lib/a.py','x=1'); z.writestr('repo/lib/b.py','x=2')
        with self.assertRaisesRegex(ValueError,'case-colliding'): extract_snapshot(archive,dest)

    def test_compiler_evidence_without_version_cannot_be_linked(self):
        p=self.put('a.c','int a(void){return 1;}'); h=hashlib.sha256(p.read_bytes()).hexdigest(); g=analyze(self.root); before=g.report()
        payload={'status':'COMPILER_AST_INVENTORY','compiler_arguments':[str(p)],'dependency_sha256':{str(p):h},'source_sha256':h,'functions':[{'symbol':'a','signature':'int (void)','mangled':'a'}],'calls':[]}
        with self.assertRaisesRegex(ValueError,'compiler version'): attach_compiler(g,self.root,payload)
        self.assertEqual(g.report(),before)


if __name__=='__main__': unittest.main()
