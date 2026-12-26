import unittest, tempfile, pathlib, shutil, json
from unittest.mock import patch
from compiler_pipeline.native_tools import rust_linker_available
from test_migrator import NATIVE_ABI
import compiler_pipeline.native.semantic_core as s
import compiler_pipeline.native.flow_engine as f
import compiler_pipeline.native.flow_project as p
import compiler_pipeline.native.build_context as b
import universal_migrator.bridges.ffi_bridge as ffi
import compiler_pipeline.native.ownership_flow as o
C=s.SemanticProfile('c', abi=NATIVE_ABI); CPP=s.SemanticProfile('cpp', abi=NATIVE_ABI); R=s.SemanticProfile('rust',rust_overflow_checks=True,rust_panic='unwind')
NATIVE=bool(shutil.which('clang') and shutil.which('clang++'))
SRC='''unsigned int inc(unsigned int x){return x+1;}
unsigned int calc(unsigned int n){unsigned int a=0; for(unsigned int i=0;i<n;i++){if(i==3)continue; a+=inc(i); if(a==20)break;} while(n){n--;a+=n;} return a;}
unsigned int recur(unsigned int n){if(n==0)return 1;return n*recur(n-1);}
'''
HARNESS='''\n#include <stdio.h>
int main(void){unsigned int n;while(scanf("%u", &n)==1) printf("%u %u\\n",calc(n),recur(n));return 0;}'''
@unittest.skipUnless(NATIVE,'Clang unavailable')
class Flow(unittest.TestCase):
    def extract(self,text,profile=C,names=('calc',)):
        with tempfile.TemporaryDirectory() as d:
            q=pathlib.Path(d)/('x.c' if profile==C else 'x.cpp');q.write_text(text);return f.Program(f.extract(q,profile,names,trusted=True))
    def test_native_both_directions(self):
        for source,target in ((C,CPP),(CPP,C)):
            prog=self.extract(SRC,source,('inc','calc','recur'));r=f.lower(prog,target)
            self.assertEqual(r['call_graph'],{'inc':[],'calc':['inc'],'recur':['recur']})
            inputs=' '.join(map(str,range(80)))
            cert=s.differential_verify(SRC+HARNESS,r['code']+HARNESS,source,target,[inputs],trusted=True)
            if cert['status'] == 'TOOL_UNAVAILABLE':
                self.skipTest('no working verification toolchain')
            self.assertEqual(cert['status'],'TESTED_EQUIVALENT',cert)
    def test_rust_preview(self):
        prog=self.extract(SRC,names=('inc','calc','recur'));r=f.lower(prog,R)
        self.assertIn('wrapping_add',r['code']);self.assertIn('while ',r['code']);self.assertIn('continue;',r['code']);self.assertFalse(r['proof'])
    @unittest.skipUnless(shutil.which('rustc'),'rustc unavailable')
    def test_rust_native(self):
        prog=self.extract(SRC,names=('inc','calc','recur'));r=f.lower(prog,R)
        harness='\nfn main(){let mut line=String::new();std::io::stdin().read_line(&mut line).unwrap();for n in line.split_whitespace(){let n:u32=n.parse().unwrap();println!("{} {}",calc(n),recur(n));}}'
        cert=s.differential_verify(SRC+HARNESS,r['code']+harness,C,R,[' '.join(map(str,range(80)))+'\n'],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'],'TESTED_EQUIVALENT',cert)
    def test_fail_closed(self):
        for src in ['int calc(int x){while(x>0){x=x+1;}return x;}','int calc(int x){int *p=&x;return *p;}','unsigned int other(unsigned int); unsigned int calc(unsigned int x){return other(x);}', 'unsigned int other(unsigned int); unsigned int calc(unsigned int x){return x&&other(x);}', 'static unsigned int other(unsigned int x){return x;} unsigned int calc(unsigned int x){return other(x);}']:
            with self.subTest(src=src),self.assertRaises(s.SemanticError): f.lower(self.extract(src),R)
    def test_loop_local_and_nested_continue(self):
        src='unsigned int calc(unsigned int n){unsigned int x=0;for(unsigned int i=0;i<n;i++){for(unsigned int j=0;j<3;j++){if(j==1)continue;x+=i+j;}if(i==2)continue;x+=1;}return x;}'
        out=f.lower(self.extract(src),CPP)['code']; harness='\n#include <stdio.h>\nint main(void){for(unsigned int n=0;n<30;n++)printf("%u\\n",calc(n));return 0;}'
        cert = s.differential_verify(src+harness,out+harness,C,CPP,[''],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'], 'TESTED_EQUIVALENT', cert)
    def test_branch_return_and_scope(self):
        src='int calc(int x){if(x<0){int x=8;return x;}if(x>0)return x-1;return x;}'
        out=f.lower(self.extract(src),CPP)['code'];self.assertIn('return ',out)
    def test_multifile_and_db(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);(root/'a.c').write_text('unsigned int inc(unsigned int x){return x+1;}');(root/'b.c').write_text('unsigned int inc(unsigned int);unsigned int calc(unsigned int n){return inc(n);}')
            entries=[{'directory':d,'file':x,'arguments':['clang','-std=c17','-O2','-c',x,'-o',x+'.o']} for x in ('a.c','b.c')];(root/'compile_commands.json').write_text(json.dumps(entries))
            self.assertEqual(b.load(root,'a.c').flags,('-O2',));config={'target_profile':{'language':'cpp'},'selections':[{'file':x,'functions':[name],'compile_database':'compile_commands.json'} for x,name in [('a.c','inc'),('b.c','calc')]]}
            r=p.migrate(root,config,root/'out',trusted=True,compile_target=True);self.assertEqual(r['status'],'COMPILE_CHECK_PASSED',r);self.assertEqual(r['link_check']['returncode'],0)
            entries[0]['arguments'].insert(1,'-fplugin=unsafe.so');(root/'compile_commands.json').write_text(json.dumps(entries))
            self.assertRaisesRegex(s.SemanticError,'COMPILE_FLAG_UNSUPPORTED',b.load,root,'a.c')
    def test_ffi_native_cpp(self):
        files,report=ffi.generate([ffi.Export('add','u32',('u32','u32'),'math::add')],source_language='cpp',target_language='rust',headers=['native.hpp'],abi_confirmed=True,no_unwind=True)
        self.assertEqual(report['status'],'RETAINED_SOURCE_FFI_NOT_NATIVE_TRANSLATION');self.assertIn('extern "C"',files['bindings.rs'])
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)
            for k,v in files.items():(root/k).write_text(v)
            (root/'native.hpp').write_text('#include <stdint.h>\nnamespace math { inline uint32_t add(uint32_t a,uint32_t b){return a+b;} }')
            (root/'test.c').write_text('#include "bridge.h"\nint main(void){return migffi_add(4294967295U,2U)!=1U;}')
            exe=root/'test';obj=root/'test.o';r=s._run(['clang','-std=c17','-Wall','-Wextra','-Werror','-c',str(root/'test.c'),'-o',str(obj)]);self.assertEqual(r['returncode'],0,r)
            r=s._run(['clang++','-std=c++20','-Wall','-Wextra','-Werror',str(root/'bridge.cpp'),str(obj),'-o',str(exe)]);self.assertEqual(r['returncode'],0,r);self.assertEqual(s._run([str(exe)])['returncode'],0)
class Ownership(unittest.TestCase):
    def test_repeated_allocation_reuses_only_retired_site(self):
        blocks = [
            o.Block('alloc', (o.Event('alloc', 'p', site='A', family='malloc'),), ('success', 'null')),
            o.Block('success', (o.Event('assume_nonnull', src='p'), o.Event('free', src='p', family='malloc')), ('alloc',)),
            o.Block('null', (o.Event('assume_null', src='p'),)),
        ]
        self.assertEqual(o.analyze(blocks, 'alloc')['status'], 'NO_ISSUE_IN_MODELED_EVENTS')
        success = blocks[1]
        blocks[1] = o.Block(success.name, (success.events[0], o.Event('copy', 'q', src='p'), success.events[1]),
                            success.successors)
        result = o.analyze(blocks, 'alloc')
        self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertIn('ALLOCATION_SITE_REVISITED', {item['code'] for item in result['diagnostics']})

    @unittest.skipUnless(rust_linker_available(), 'rustc native linker unavailable')
    def test_ownership_source_emits_and_checks_aliased_rust(self):
        from migrator import main

        blocks = (
            o.Block('start', (o.Event('alloc', 'p', site='allocation', family='malloc'),), ('yes', 'no')),
            o.Block('yes', (o.Event('assume_nonnull', src='p'),), ('write',)),
            o.Block('no', (o.Event('assume_null', src='p'),), ('done',)),
            o.Block('write', (o.Event('copy', 'q', src='p'), o.Event('null', 'p'),
                              o.Event('write', src='q'), o.Event('free', src='q', family='malloc')), ('done',)),
            o.Block('done', ()),
        )
        report = o.analyze(blocks, 'start')
        report.update(function='sample', entry='start', cfg=[
            {'name': block.name, 'events': [event.__dict__ for event in block.events],
             'successors': list(block.successors)} for block in blocks
        ])

        def extract(_source, _function, *, trusted, state_limit, literal_stores):
            self.assertTrue(trusted)
            literal_stores['write'] = 7
            return report

        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'sample.c').write_text('void sample(void) {}', encoding='utf-8')
            manifest, output = root / 'selection.json', root / 'output'
            manifest.write_text(json.dumps({'file': 'sample.c', 'function': 'sample'}), encoding='utf-8')
            with patch('compiler_pipeline.native.ownership_extract.extract', side_effect=extract):
                self.assertEqual(main(['native', 'ownership-source', str(root), str(manifest), str(output),
                                       '--trusted', '--emit-rust']), 0)
            code = (output / 'ownership.rs').read_text(encoding='utf-8')
            self.assertIn('try_reserve_exact', code)
            self.assertIn('forbid(unsafe_code)', code)
            self.assertIn('[0] = 7;', code)
            self.assertIn('pointer1 = pointer0;', code)
            harness = output / 'run.rs'
            harness.write_text(code + '\nfn main() { sample(); }\n', encoding='utf-8')
            executable = output / 'run.exe'
            compile_result = s._run(['rustc', '--edition=2021', str(harness), '-o', str(executable)], cwd=root)
            self.assertEqual(compile_result['returncode'], 0, compile_result)
            self.assertEqual(s._run([str(executable)], cwd=root)['returncode'], 0)

    @unittest.skipUnless(shutil.which('clang') and shutil.which('rustc'), 'Clang and rustc required')
    def test_ownership_source_extracts_and_emits_c_literal_write(self):
        from compiler_pipeline.ownership_rust import emit
        from compiler_pipeline.native.ownership_extract import extract

        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'sample.c'
            path.write_text('#include <stdlib.h>\n'
                            'void f(void) { int *p = malloc(sizeof(int)); int *q = p; '
                            'if (q) { *q = 19; free(p); } }\n',
                            encoding='utf-8')
            literal_stores = {}
            report = extract(path, 'f', trusted=True, literal_stores=literal_stores)
            self.assertIn('[0] = 19;', emit(report, literal_stores))

    def test_null_and_alias_paths(self):
        blocks=[o.Block('entry',(o.Event('alloc','p',site='A',family='malloc'),),('ok','null')),o.Block('ok',(o.Event('assume_nonnull',src='p'),o.Event('copy','q','p'),o.Event('free',src='p',family='malloc'),o.Event('read',src='q'))),o.Block('null',(o.Event('assume_null',src='p'),))]
        r=o.analyze(blocks,'entry');self.assertIn('USE_AFTER_FREE',{x['code'] for x in r['diagnostics']});self.assertFalse(r['emission_authorized'])
    def test_balanced_free(self):
        r=o.analyze([o.Block('entry',(o.Event('alloc','p',site='A',family='malloc'),o.Event('free',src='p',family='malloc')))],'entry');self.assertEqual(r['status'],'NO_ISSUE_IN_MODELED_EVENTS');self.assertEqual(r['terminal_states'],2)
    def test_leak_and_wrong_family(self):
        r=o.analyze([o.Block('entry',(o.Event('alloc','p',site='A',family='new'),o.Event('alloc','q',site='B',family='malloc'),o.Event('free',src='p',family='malloc')))],'entry');self.assertEqual({x['code'] for x in r['diagnostics']},{'ALLOCATOR_MISMATCH','LIVE_ALLOCATION_AT_EXIT'})
    def test_ffi_requirements(self):
        self.assertRaises(s.SemanticError,ffi.generate,[ffi.Export('foo','i32',())],source_language='c',target_language='rust')

class Extensions(unittest.TestCase):
    def test_rust_flow_preview(self):
        from compiler_pipeline.native import rust_flow
        src='fn inc(x:u32)->u32{x.wrapping_add(1u32)} pub fn calc(mut x:u32)->u32 {let mut n:u32=0u32;while x>0u32 {n=inc(n);x=x.wrapping_sub(1u32);} n}'
        with tempfile.TemporaryDirectory() as d:
            q=pathlib.Path(d)/'s.rs';q.write_text(src);prog=f.Program(rust_flow.extract(q,R,['inc','calc'],allow_uncompiled=True));r=f.lower(prog,C)
            self.assertEqual(r['status'],'MODEL_ONLY_UNCOMPILED_SOURCE');self.assertIn('while',r['code']);self.assertEqual(r['call_graph']['calc'],['inc'])
            if NATIVE:
                harness='\n#include <stdio.h>\nint main(void){for(unsigned n=0;n<40;n++)if(calc(n)!=n)return 1;return 0;}'
                exe=pathlib.Path(d)/'x';p0=pathlib.Path(d)/'out.c';p0.write_text(r['code']+harness);self.assertEqual(s._run(['clang','-std=c17','-Wall','-Wextra','-Werror',str(p0),'-o',str(exe)])['returncode'],0);self.assertEqual(s._run([str(exe)])['returncode'],0)
            q.write_text('fn calc(x:u32)->u32 {x=1u32;x}')
            self.assertRaises(s.SemanticError,rust_flow.extract,q,R,['calc'],allow_uncompiled=True)
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_native_record_layout(self):
        import compiler_pipeline.native.record_layout as l
        schema=l.Record('Packet',(l.Field('tag','u8'),l.Field('values','u32',3),l.Field('weight','f64')))
        r=l.compare(schema,C,CPP,trusted=True);self.assertEqual(r['status'],'LAYOUT_MATCH');self.assertEqual(r['source']['offsets']['values'],4);self.assertIn('#[repr(C)]',l.emit(schema,'rust'))
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_native_atomic_and_float(self):
        import compiler_pipeline.native.numeric_atomic as n
        ac=n.AtomicContract(32,'fetch_add','acq_rel',True,True);fc=n.FloatContract(32,'add',finite_operands_and_result=True,gradual_underflow=True,no_observable_fp_environment=True,no_fast_math=True)
        c=n.lower_atomic('bump',ac,C)['code']+n.lower_float('sumf',fc,C)['code']+'\nint main(void){_Atomic(uint32_t) p=4294967295U;return !(bump(&p,2U)==4294967295U && p==1U && sumf(1.5f,2.25f)==3.75f);}'
        cpp=n.lower_atomic('bump',ac,CPP)['code']+n.lower_float('sumf',fc,CPP)['code']+'\nint main(void){std::atomic<std::uint32_t> p(4294967295U);return !(bump(p,2U)==4294967295U && p.load()==1U && sumf(1.5f,2.25f)==3.75f);}'
        r=s.differential_verify(c,cpp,C,CPP,[''],trusted=True)
        if r['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(r['status'],'TESTED_EQUIVALENT',r)
        self.assertRaises(s.SemanticError,n.lower_atomic,'loadx',n.AtomicContract(32,'load','release',True,True),R)
        self.assertRaises(s.SemanticError,n.lower_float,'sumf',n.FloatContract(32,'add'),R)

if __name__=='__main__': unittest.main()
