"""Regression tests for the independently reported v0.13 audit symptoms."""
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from compiler_pipeline.native import java_scalar
from universal_migrator.legacy.frontend import Unsupported
from test_migrator import NATIVE_ABI
import compiler_pipeline.native.semantic_core as core
from compiler_pipeline import corpus, mir, mixed, collect
from compiler_pipeline.api_inventory import inventory
from compiler_pipeline.corpus_archives import archive_entries, sha256
from compiler_pipeline.memory_compat import generate

CLANG=bool(shutil.which('clang') and shutil.which('clang++'))

class AuditPortable(unittest.TestCase):
    def test_a01_keywords(self):
        for name, template in product(
            ('public', 'interface', 'this', 'throw', 'finally', 'enum', 'assert', 'null', 'true', '_'),
            ('public class {} {{ public static void main(String[] args) {{ }} }}',
             'public class Main {{ public static void main(String[] {}) {{ }} }}',
             'public class Main {{ public static void main(String[] args) {{ int {}=1; }} }}'),
        ):
            with self.subTest(name=name, template=template), self.assertRaises(Unsupported):
                java_scalar.translate(template.format(name))

    def test_a02_hash_seeds(self):
        script='''from itertools import permutations
import json
import compiler_pipeline.native.ownership_flow as o
reports = []
for order in permutations(('read', 'free', 'keep')):
    blocks = [o.Block('entry', (o.Event('alloc', 'p', site='A', family='malloc'),), order),
              o.Block('read', (o.Event('read', src='p'),)),
              o.Block('free', (o.Event('free', src='p', family='malloc'),)), o.Block('keep', ())]
    reports.append([o.analyze(blocks, 'entry', state_limit=n) for n in range(1, 9)])
assert all(report == reports[0] for report in reports)
print(json.dumps(reports[0], sort_keys=True))'''
        results=[subprocess.check_output([sys.executable,'-c',script],env={**os.environ,'PYTHONHASHSEED':str(i)},timeout=5) for i in range(8)]
        self.assertEqual(len(set(results)),1)

    def test_a11_a13_lexical(self):
        for outer, inner in product(('Vec', 'Option'), ('i32', 'Vec<u8>', 'Option<Vec<u8>>')):
            code = f'fn f(){{{outer}::<{inner}>::new(); std::mem::size_of::<{inner}>();}}'
            _, calls, _ = corpus.lexical_scan('rust', code)
            self.assertEqual(calls[f'{outer}::new'], 1)
            self.assertEqual(calls['std::mem::size_of'], 1)
        for left, right in product(('', ' ', '\t', '\n'), repeat=2):
            self.assertEqual(corpus.lexical_scan('csharp', f'(){left}=>{right}1')[0]['lambda'], 1)

    def test_a12_python_encodings(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.py'
            for encoding, char, count in product(('utf-8-sig', 'latin-1', 'cp1252'), ('é', 'ñ'), range(1, 4)):
                data = (f'# coding: {encoding}\n' + f'print("{char}")\n' * count).encode(encoding)
                p.write_bytes(data)
                report = corpus.scan_file(p, 'python')
                self.assertEqual(report['calls']['print'], count)
                self.assertEqual(report['sha256'], hashlib.sha256(data).hexdigest())

    def test_a14_a15_archives(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);rev='a'*40;z=root/'owner/repo'/f'{rev}.zip';z.parent.mkdir(parents=True)
            with zipfile.ZipFile(z,'w') as f:
                f.writestr('repo/a.py','print(1)');f.writestr('repo/./a.py','print(2)')
            entry={'repo':'owner/repo','commit':rev,'archive_sha256':sha256(z)}
            manifest=root/'m.json';manifest.write_text(json.dumps({'entries':[entry]}))
            with self.assertRaisesRegex(ValueError,'duplicate archive'):list(archive_entries(manifest,root))
            manifest.write_text(json.dumps({'entries':[entry,entry]}))
            with self.assertRaisesRegex(ValueError,'duplicate manifest'):list(archive_entries(manifest,root))
            with zipfile.ZipFile(z,'w') as f:f.writestr('repo/a.py','print(1)')
            entry['archive_sha256']=sha256(z)
            manifest.write_text(json.dumps({'entries':[entry,{'repo':'owner/missing','commit':rev}]}))
            r=corpus.scan_entries(archive_entries(manifest,root),max_files=1)
            self.assertEqual((r['scanned'],r['failed']),(1,0))
            r=corpus.scan_entries(archive_entries(manifest,root),max_files=2)
            self.assertEqual((r['scanned'],r['failed']),(1,1))

    def test_a14_archive_paths_collide_after_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            revision = 'a' * 40
            archive = root / 'owner/repo' / f'{revision}.zip'
            archive.parent.mkdir(parents=True)
            manifest = root / 'manifest.json'
            for alias in ('repo/./a.py', 'repo//a.py', './repo/a.py'):
                with self.subTest(alias=alias):
                    with zipfile.ZipFile(archive, 'w') as zipped:
                        zipped.writestr('repo/a.py', 'print(1)')
                        zipped.writestr(alias, 'print(2)')
                    entry = {'repo': 'owner/repo', 'commit': revision, 'archive_sha256': sha256(archive)}
                    manifest.write_text(json.dumps({'entries': [entry]}))
                    with self.assertRaisesRegex(ValueError, 'duplicate archive'):
                        next(archive_entries(manifest, root))
                    manifest.write_text(json.dumps({'entries': [entry, dict(entry, repo='OWNER/REPO')]}))
                    with self.assertRaisesRegex(ValueError, 'duplicate manifest'):
                        next(archive_entries(manifest, root))

    def test_a15_scan_takes_only_the_bounded_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'a.py'
            source.write_text('print(1)')
            for count, budget in product(range(5), range(6)):
                fetched = []

                def entries(*, count=count, fetched=fetched):
                    for index in range(count):
                        fetched.append(index)
                        yield 'repo', source, f'{index}.py'
                    fetched.append('error')
                    raise OSError('iterator failed')

                with self.subTest(count=count, budget=budget):
                    report = corpus.scan_entries(entries(), max_files=budget)
                    prefix = list(range(min(count, budget)))
                    self.assertEqual(report['scanned'], len(prefix))
                    self.assertEqual(report['failed'], int(budget > count))
                    self.assertEqual(fetched, prefix + (['error'] if budget > count else []))

    def test_a16_missing_root(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);output=root/'report.json'
            self.assertEqual(corpus.main([str(output),str(root/'missing')]),2)
            self.assertEqual(json.loads(output.read_text())['status'],'FAILED')

    def test_a16_reports_walk_failures_after_preserving_the_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.py').write_text('print(1)')
            for prefix in ([], ['a.py']):
                output = root / f'report-{len(prefix)}.json'

                def walk(path, *, followlinks, onerror, prefix=prefix):
                    yield path, [], prefix
                    onerror(PermissionError('cannot read subtree'))

                with patch.object(corpus.os, 'walk', side_effect=walk):
                    self.assertEqual(corpus.main([str(output), str(root)]), 2)
                report = json.loads(output.read_text())
                self.assertEqual(report['status'], 'PARTIAL' if prefix else 'FAILED')
                self.assertEqual(report['scanned'], len(prefix))
                self.assertEqual(report['failed'], 1)

    def test_a06_expansion_budget_applies_to_shared_nodes(self):
        profile = core.SemanticProfile('c', abi=NATIVE_ABI)
        typ = core.IntegerType(32, False)
        body = core.Expr('parameter', typ, value='x')
        for depth in range(1, 14):
            body = core.Expr('add', typ, (body, body))
            fn = core.FunctionIR('f', (core.Parameter('x', typ),), typ, body, profile)
            with self.subTest(depth=depth):
                if depth < 11:
                    self.assertEqual(core.evaluate(fn, {'x': 3}), 3 << depth)
                else:
                    with self.assertRaisesRegex(core.SemanticError, 'IR_COMPLEXITY_LIMIT'):
                        core.validate_ir(fn)

    def test_resume_verified_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);rev='a'*40;z=root/'owner/repo'/f'{rev}.zip';z.parent.mkdir(parents=True)
            with zipfile.ZipFile(z,'w') as f:f.writestr('repo/a.py','print(1)')
            manifest=root/'m.json';out=root/'r.json'
            manifest.write_text(json.dumps({'complete':True,'entries':[{'language':'python','repo':'owner/repo','commit':rev,'archive_sha256':sha256(z)}],'counts':{'python':{'target':1,'downloaded':1}},'errors':[]}))
            self.assertEqual(collect.main([str(out),'--network','--cache',str(root),'--resume',str(manifest)]),0)
            self.assertEqual(json.loads(out.read_text())['counts']['python']['downloaded'],1)

@unittest.skipUnless(CLANG,'Clang required')
class AuditCompiler(unittest.TestCase):
    @unittest.skipUnless(Path('/usr/include/string.h').is_file() and os.name == 'posix', 'Linux libc required')
    def test_a03_a04_reject(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'x.c'
            for literal, text in product(("'a'", "'\\n'", "'\\0'"), ('x', 'xyz')):
                path.write_text(f'#include <string.h>\nint f(void){{return sizeof({literal})+strlen("{text}");}}')
                with self.assertRaisesRegex(ValueError, 'character literal'):
                    generate(path, trusted=True)
            for directive in ('#ifdef __cplusplus', '#ifndef __cplusplus', '#if 1'):
                path.write_text('#include <string.h>\n' + directive + '\n#define V 1\n'
                                '#else\n#define V 2\n#endif\nint f(void){return V+strlen("abc");}')
                with self.assertRaisesRegex(ValueError, 'preprocessor or header context'):
                    generate(path, trusted=True)

    @unittest.skipUnless(Path('/usr/include/string.h').is_file() and os.name == 'posix', 'Linux libc required')
    def test_a05_unchanged_c_caller(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / 'x.c'
            names = ('length', 'measure_length', 'count_bytes')
            path.write_text('#include <string.h>\n' + '\n'.join(
                f'size_t {name}(const char *p){{return strlen(p);}}' for name in names
            ))
            code, _ = generate(path, trusted=True)
            (root / 'x.cpp').write_bytes(code)
            prototypes = ''.join(f'size_t {name}(const char*);' for name in names)
            mismatches = ' || '.join(f'{name}("{text}")!={len(text)}'
                                      for name, text in product(names, ('', 'a', 'abc')))
            (root / 'main.c').write_text(f'#include <stddef.h>\n{prototypes}int main(void){{return {mismatches};}}')
            for cmd in (['clang','-c','main.c','-o','main.o'],['clang++','-c','x.cpp','-o','x.o'],['clang++','main.o','x.o','-o','run']):subprocess.run(cmd,cwd=root,check=True,timeout=15)
            subprocess.run([str(root/'run')],check=True,timeout=5)

    def test_a06_repeated_assignments_are_bound_once(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('unsigned f(unsigned x){'+'x=x+x;'*10+'return x;}')
            fn=core.clang_extract(p,core.SemanticProfile('c', abi=NATIVE_ABI),['f'],trusted=True)[0]
            result=core.lower_function(fn,core.SemanticProfile('cpp', abi=NATIVE_ABI))
            self.assertEqual(core.evaluate(fn,{'x':2}),2048)
            self.assertEqual(result['code'].count('std::uint32_t mig3_local_'),10)

    @unittest.skipUnless(os.name == 'posix', 'bounded compiler inventory requires POSIX')
    def test_a07_a08_a09_a10_inventory(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'x.c'
            for count in range(1, 5):
                expression = '+'.join(['h()'] * count)
                path.write_text(f'int h(void);\n#define EXPR ({expression})\nint f(void){{return EXPR;}}')
                rows = inventory(path, 'c', trusted=True)['calls']
                self.assertEqual(len(rows), count)
                self.assertEqual(len({row['spelling_offset'] for row in rows}), count)
                self.assertEqual(len({row['offset'] for row in rows}), 1)
            path = Path(d) / 'x.cpp'
            for namespace, member in (('N', 'f'), ('Other', 'run'), ('Deep::Nested', 'eval')):
                path.write_text(f'int h(); int f(){{auto a=[](){{return h();}};return h();}} '
                                f'namespace {namespace}{{struct S{{int {member}();}}; int x=h();}} '
                                f'int {namespace}::S::{member}(){{return 1;}} int x=h();')
                report = inventory(path, 'cpp', trusted=True)
                calls = [row['caller'] for row in report['calls'] if row['symbol'] == 'h']
                self.assertEqual(len(calls), 4)
                self.assertEqual(calls.count('f'), 1)
                self.assertIn(f'{namespace}::S::{member}', {row['symbol'] for row in report['functions']})
                self.assertIn('<initializer>::x', calls)
                self.assertTrue(any(caller.startswith('<initializer>::') and caller != '<initializer>::x'
                                    and caller.endswith('::x') for caller in calls))

    @unittest.skipUnless(os.name == 'posix', 'bounded compiler inventory requires POSIX')
    def test_a17_retry_callee(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('unsigned z(unsigned x){return x+1;} unsigned a(unsigned x){return z(x);}')
            _,r=mixed.automatic(p,trusted=True);self.assertEqual(set(r['selected']),{'z','a'})

    def test_mir_derivation(self):
        from compiler_pipeline.native import flow_engine
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('unsigned f(void){unsigned y=1;y=2;return y;}')
            fn=flow_engine.extract(p,core.SemanticProfile('c', abi=NATIVE_ABI),['f'],trusted=True)[0]
            g=mir.build(fn);self.assertTrue(mir.validate_derivation(g,fn))
            b=g['blocks']['b0'];uses=b['terminator']['uses'];key=next(iter(uses));uses[key]=b['operations'][0]['id']
            mir.validate(g)
            with self.assertRaisesRegex(core.SemanticError,'DERIVATION_MISMATCH'):mir.validate_derivation(g,fn)

    @unittest.skipUnless(os.name == 'posix', 'bounded compiler inventory requires POSIX')
    def test_scc_and_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'x.c';header=root/'x.h';header.write_text('#define VALUE 0\n')
            p.write_text('#include "x.h"\nunsigned b(unsigned x); unsigned a(unsigned x){if(x==0)return 0;return b(x-1);} unsigned b(unsigned x){if(x==0)return 1;return a(x-1);}')
            r=inventory(p,'c',trusted=True);self.assertEqual(r['dependency_sha256'][str(header.resolve())],sha256(header))
            self.assertIn('clang',r['compiler_version'].lower())
            _,report=mixed.automatic(p,trusted=True)
            self.assertEqual(report['automatic_selection']['dependency_groups'],[['a','b']])
