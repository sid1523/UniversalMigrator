"""Regressions for the corpus, semantic extraction and mapping validation."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
import shutil
from urllib.error import URLError
import importlib.util

from test_migrator import NATIVE_ABI, available
import compiler_pipeline.native.semantic_core as core
import compiler_pipeline.native.flow_engine as flow
from compiler_pipeline import mir, corpus, collect, mapping_tests, mixed
from compiler_pipeline.api_inventory import inventory

CLANG = bool(shutil.which('clang') and shutil.which('clang++'))
PYGMENTS = bool(importlib.util.find_spec('pygments'))


class RustCollectionMappingTests(unittest.TestCase):
    @unittest.skipUnless((shutil.which('g++') or shutil.which('clang++')) and available('rust'),
                         'C++ and Rust compilers with native linker required')
    def test_rust_collection_mapping_fixtures(self):
        report = mapping_tests.run_collections(trusted=True)
        self.assertEqual(report['status'], 'TESTED', report)
        self.assertEqual(report['observations']['rust'], ['1', '8', '-2', '1', '1', '0', '1', '1', '0', '0'])


@unittest.skipUnless(CLANG, 'Clang required')
class SSATests(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'f.c';p.write_text('unsigned f(unsigned x){unsigned y=2;if(x)y=x;return y;}')
            self.graph=mir.build(flow.extract(p,core.SemanticProfile('c', abi=NATIVE_ABI),['f'],trusted=True)[0])

    def test_invalid_graphs(self):
        variants=[]
        g=deepcopy(self.graph);g['entry']='missing';variants.append(g)
        g=deepcopy(self.graph);g['blocks']['dead']=deepcopy(g['blocks']['b0']);variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['terminator']['targets']=['b1','b1'];variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['terminator']['kind']='invalid';variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['terminator']['targets']=['b0','b1'];variants.append(g)
        for g in variants:
            with self.subTest(graph=g):
                with self.assertRaisesRegex(core.SemanticError,'SSA_INVALID'): mir.validate(g)

    def test_expression_validation(self):
        variants=[]
        g=deepcopy(self.graph);g['blocks']['b0']['terminator']['uses']={};variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['operations'][0]['expression']['core']['type']='u8';variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['operations'][0]['expression']['core']['value']=-1;variants.append(g)
        g=deepcopy(self.graph);g['return_type']='u64';variants.append(g)
        g=deepcopy(self.graph);g['blocks']['b0']['terminator']['expression']['core']['op']='fabricated';variants.append(g)
        for g in variants:
            with self.subTest(graph=g):
                with self.assertRaisesRegex(core.SemanticError,'SSA_INVALID'): mir.validate(g)

    def test_cpp_call_inventory(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.cpp';p.write_text('namespace ns { struct S { int f(){return 1;} }; int g(){S s;return s.f();} } int h(int(*p)()){return p();}')
            r=inventory(p,'cpp',trusted=True)
            self.assertEqual(r['status'],'COMPILER_AST_INVENTORY')
            self.assertIn('ns::S::f',[c['symbol'] for c in r['calls']])
            self.assertIn('constructor_type_only',[c['binding'] for c in r['calls']])
            self.assertIn('indirect_or_dependent',[c['binding'] for c in r['calls']])

    def test_c_catalog_link(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('#include <string.h>\nunsigned f(const char *p){return strlen(p);}')
            r=inventory(p,'c',trusted=True)
            call=next(c for c in r['calls'] if c['symbol']=='strlen')
            self.assertEqual(call['catalog_candidates'][0]['operation'],'c_memory.cstr_len')
            self.assertFalse(call['catalog_candidates'][0]['emission_authorized'])

    def test_auto_mixed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('unsigned f(unsigned x){return x+1;} int g(const char *p){return p[0];}')
            files,r=mixed.automatic(p,trusted=True)
            self.assertEqual(r['selected'],['f'])
            self.assertIn('g',r['automatic_selection']['retained_candidates'])
            self.assertIn(b'return p[0]',files['retained.c'])
            self.assertEqual(mixed.compile_objects(files,source=p)['status'],'OBJECTS_LINKED')

    def test_generated_mapping_fixtures(self):
        r=mapping_tests.run(trusted=True)
        self.assertEqual(r['status'],'TESTED',r)
        self.assertGreaterEqual(r['operations'],50)
        self.assertEqual(r['matched'],r['operations'])


@unittest.skipUnless(PYGMENTS,'Pygments required')
class ScannerTests(unittest.TestCase):
    def test_six_languages(self):
        snippets={'c':('.c','void f(){strlen("fake()"); /* phantom() */}'),
                  'cpp':('.cpp','void f(){std::strlen("fake()"); /* phantom() */}'),
                  'java':('.java','class X { void f(){System.out.println("fake()"); /* phantom() */} }'),
                  'csharp':('.cs','class X { void F(){System.Console.WriteLine("fake()"); /* phantom() */} }'),
                  'rust':('.rs','fn f(){println!("fake()"); /* phantom() */}'),
                  'python':('.py','print("fake()") # phantom()')}
        with tempfile.TemporaryDirectory() as d:
            entries=[]
            for lang,(ext,text) in snippets.items():
                p=Path(d)/('source'+ext);p.write_text(text);entries.append(('fixture',p,p.name))
            report=corpus.scan_entries(entries)
            self.assertEqual(report['scanned'],6)
            self.assertTrue(all(n==1 for n in report['origins_by_language'].values()))
            symbols={r['symbol'] for r in report['api_rank']}
            self.assertNotIn('phantom',symbols);self.assertNotIn('fake',symbols)
            self.assertIn('println!',symbols);self.assertIn('System.out.println',symbols)
            self.assertIn('System.Console.WriteLine',symbols)

    def test_rank_and_limits(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('void f(){strlen("a");strlen("b");}')
            report=corpus.scan_entries([('fixture',p,'x.c')]);r=report['api_rank'][0]
            self.assertEqual(r['symbol'],'strlen');self.assertEqual(r['count'],2)
            self.assertEqual(r['coverage'],'catalog_candidate')
            self.assertEqual(corpus.scan_entries([('fixture',p,'x.c')],max_bytes=1)['failed'],1)


class CollectionTests(unittest.TestCase):
    def test_pinning_and_dedup(self):
        from urllib.parse import parse_qs, urlsplit
        def request(path,token):
            if path.startswith('/search'):
                label=parse_qs(urlsplit(path).query)['q'][0].split('language:',1)[1].split(' ',1)[0]
                entry={'full_name':'test/repo'+str(list(collect.LANGUAGES.values()).index(label)),'language':label,'default_branch':'main'}
                return {'items':[entry,entry]}
            return {'sha':'a'*40}
        r=collect.collect(1,request=request)
        self.assertTrue(r['complete'],r);self.assertEqual(len(r['entries']),6)
        self.assertTrue(all(x['archive_sha256'] is None for x in r['entries']))

    def test_network_failure(self):
        def request(*args): raise URLError('offline')
        r=collect.collect(200,request=request)
        self.assertFalse(r['complete']);self.assertEqual(len(r['errors']),6)
        self.assertEqual(r['entries'],[])


class ArchiveTests(unittest.TestCase):
    def test_archive_scan_checksum_and_traversal(self):
        import json
        import zipfile
        from compiler_pipeline.corpus_archives import archive_entries,sha256
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);rev='a'*40;z=p/'owner/repo'/f'{rev}.zip';z.parent.mkdir(parents=True)
            with zipfile.ZipFile(z,'w') as f:
                f.writestr('repo/main.py','print(1)');f.writestr('../evil.py','evil()')
            m=p/'manifest.json';m.write_text(json.dumps({'entries':[{'repo':'owner/repo','commit':rev,'archive_sha256':sha256(z)}]}))
            r=corpus.scan_entries(archive_entries(m,p));self.assertEqual(r['scanned'],1)
            self.assertEqual(r['files'][0]['path'],'repo/main.py')
            z.write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError,'unverified'): list(archive_entries(m,p))

    @unittest.skipIf(os.name == 'nt', 'POSIX file modes')
    def test_downloaded_archives_are_readable_by_the_offline_container_user(self):
        import io
        import zipfile
        from compiler_pipeline.corpus_archives import download
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as z:
            z.writestr('repo/main.py', 'print(1)')
        with tempfile.TemporaryDirectory() as d:
            path, _ = download({'repo': 'owner/repo', 'commit': 'a' * 40}, d,
                               opener=lambda request, timeout: io.BytesIO(data.getvalue()))
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)


@unittest.skipUnless(CLANG,'host Clang required')
@unittest.skipUnless(Path('/usr/include/string.h').is_file(),'no /usr/include/string.h on this system')
class MemoryCompatibilityTests(unittest.TestCase):
    def test_memory_compat_differential(self):
        from compiler_pipeline.memory_compat import generate
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.c';p.write_text('#include <string.h>\n#include <stdio.h>\nint main(void){char a[8]="abc",b[8]="xyz";memcpy(a,b,4);memmove(a+1,a,3);printf("%zu %s\\n",strlen(a),a);return 0;}')
            code,r=generate(p,trusted=True);q=Path(d)/'b.cpp';q.write_bytes(code)
            self.assertEqual(len(r['mappings']),3);self.assertFalse(r['strict_semantic_authorization'])
            a,b=Path(d)/'a',Path(d)/'b'
            subprocess.run(['clang',str(p),'-o',str(a)],check=True,timeout=20)
            subprocess.run(['clang++',str(q),'-o',str(b)],check=True,timeout=20)
            self.assertEqual(subprocess.check_output([str(a)],timeout=5),subprocess.check_output([str(b)],timeout=5))
    def test_macro_rejected(self):
        from compiler_pipeline.memory_compat import generate
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.c';p.write_text('#include <string.h>\n#define strlen(s) 1\nint f(void){return strlen("a");}')
            with self.assertRaisesRegex(ValueError,'macro redefinition'): generate(p,trusted=True)
