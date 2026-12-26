import unittest
import tempfile
import pathlib
import json
import shutil
import itertools
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_migrator import NATIVE_ABI
import compiler_pipeline.native.semantic_core as s
import adapter_catalogs.c_adapter as c
import adapter_catalogs.cpp_adapter as cpp
import adapter_catalogs.rust_adapter as rust

I=s.IntegerType(32,True); U=s.IntegerType(32,False)
C=s.SemanticProfile('c', abi=NATIVE_ABI); CPP=s.SemanticProfile('cpp', abi=NATIVE_ABI); R=s.SemanticProfile('rust',rust_overflow_checks=True,rust_panic='unwind'); RW=replace(R,rust_overflow_checks=False)
def exprfn(op='add', typ=I, source=C, bounds=None, sem=None):
    bounds=bounds or (None,None)
    ps=(s.Parameter('a',typ,bounds[0]),s.Parameter('b',typ,bounds[1]))
    return s.FunctionIR('calc',ps,typ,s.Expr(op,typ,tuple(s.Expr('parameter',typ,value=p.name) for p in ps),semantics=sem),source)
class SemanticTests(unittest.TestCase):
    def test_catalogs(self):
        from adapter_catalogs.runtime import get_adapter
        for m in (c,cpp,rust):
            self.assertIs(get_adapter(m.LANGUAGE), m._adapter)
            m.validate_catalog(); self.assertEqual(m.capabilities()['semantic_ir_version'],'3.0')
    def test_signed_overflow(self):
        f=exprfn()
        with self.assertRaisesRegex(s.SemanticError,'SOURCE_OVERFLOW_POSSIBLE'): s.lower_function(f,R)
        with self.assertRaisesRegex(s.SemanticError,'SOURCE_UNDEFINED'): s.evaluate(f,{'a':I.hi,'b':1})
        out=s.lower_function(f,R,strict=False); self.assertEqual(out['fidelity'],'conditional'); self.assertTrue(out['requirements'])
    def test_unsigned_wrap(self):
        f=exprfn(typ=U); self.assertIn('wrapping_add',s.lower_function(f,R)['code']); self.assertEqual(s.evaluate(f,{'a':U.hi,'b':1}),0)
    def test_signed_wrap(self):
        f=exprfn(source=replace(C,signed_wrap=True)); self.assertIn('wrapping_add',s.lower_function(f,R)['code']); self.assertEqual(s.evaluate(f,{'a':I.hi,'b':1}),I.lo)
        self.assertIn('mig3_wrapping_add_i32',s.lower_function(f,CPP)['code'])
    def test_rust_checks(self):
        f=exprfn(source=R); self.assertRaises(s.SemanticError,s.lower_function,f,C)
        with self.assertRaisesRegex(s.SemanticError,'SOURCE_PANIC'): s.evaluate(f,{'a':I.hi,'b':1})
        self.assertEqual(s.evaluate(exprfn(source=RW),{'a':I.hi,'b':1}),I.lo)
    def test_rust_profile_unknown(self):
        self.assertRaisesRegex(s.SemanticError,'BUILD_PROFILE_REQUIRED',s.lower_function,exprfn(source=s.SemanticProfile('rust')),C)
    def test_saturating(self):
        f=exprfn(source=R,sem=s.IntegerSemantics(I,s.OverflowMode.SATURATING,invalid_division='panic'))
        self.assertIn('saturating_add',s.lower_function(f,R)['code']); self.assertEqual(s.evaluate(f,{'a':I.hi,'b':1}),I.hi)
    def test_division(self):
        for op, expected in [('div',-2),('rem',-1)]:
            f=exprfn(op,bounds=((-8,8),(2,4)))
            s.lower_function(f,R); self.assertEqual(s.evaluate(f,{'a':-7,'b':3}),expected)
        for p in (C,CPP,R,RW):
            for op in ('div','rem'):
                f=exprfn(op,source=p); self.assertRaises(s.SemanticError,s.lower_function,f,R)
                self.assertRaises(s.SemanticError,s.evaluate,f,{'a':I.lo,'b':-1})
                self.assertRaises(s.SemanticError,s.evaluate,f,{'a':0,'b':0})
    def test_domain_property(self):
        for op in ('add','sub','mul','div','rem'):
            f=exprfn(op,bounds=((-9,9),(1,5))); out=s.lower_function(f,R)
            for a,b in itertools.product(range(-9,10),range(1,6)):
                v=s.evaluate(f,{'a':a,'b':b}); self.assertLessEqual(out['result_bounds'][0],v); self.assertGreaterEqual(out['result_bounds'][1],v)
    def test_cast(self):
        a=s.Expr('parameter',I,value='a'); t=s.IntegerType(8,False)
        f=s.FunctionIR('castval',(s.Parameter('a',I),),t,s.Expr('cast',t,(a,)),C)
        self.assertEqual(s.evaluate(f,{'a':-1}),255); self.assertIn('as u8',s.lower_function(f,R)['code'])
        f=replace(f,returns=s.IntegerType(8,True),body=s.Expr('cast',s.IntegerType(8,True),(a,)))
        self.assertRaisesRegex(s.SemanticError,'SIGNED_CONVERSION',s.lower_function,f,R)
    def test_promotions(self):
        narrow=s.IntegerType(8,False); self.assertRaisesRegex(s.SemanticError,'PROMOTIONS',s.lower_function,exprfn(typ=narrow),R)
    def test_extension_reject(self):
        f=replace(exprfn(),body=s.Extension('cpp','move','payload'))
        self.assertRaisesRegex(s.SemanticError,'EXTENSION',s.lower_function,f,R)
    def test_legacy_gate(self):
        self.assertRaisesRegex(s.SemanticError,'TYPED_ARITHMETIC_REQUIRED',c.migrate_operation,'integer.add',rust,{'a':'a','b':'b'})
        self.assertEqual(c.migrate_operation('integer.add',rust,{'a':'a','b':'b'},strict=False)['fidelity'],'conditional')
    def test_operation_migration_uses_external_catalog_contract(self):
        catalog = Mock(wraps=rust.catalog)
        external = SimpleNamespace(SCHEMA_VERSION=rust.SCHEMA_VERSION, LANGUAGE=rust.LANGUAGE,
                                   catalog=catalog, emit_operation=rust.emit_operation)
        arguments = {'a': 'a', 'b': 'b'}
        self.assertEqual(c.migrate_operation('integer.add', external, arguments, strict=False),
                         c.migrate_operation('integer.add', rust, arguments, strict=False))
        catalog.assert_called_once_with()
    def test_rust_frontends_keep_cfg_timeout_policies(self):
        from compiler_pipeline.native import rust_flow
        from compiler_pipeline.native import rust_frontend

        partial = {'returncode': None, 'stdout': b'target_pointer_width="64"\n', 'stderr': b'', 'timeout': True}
        completed = {'returncode': 0, 'stdout': b'', 'stderr': b'', 'timeout': False}
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / 'source.rs'
            source.write_text('pub fn keep(value: u32) -> u32 { value }', encoding='utf-8')
            with patch.object(s, '_tool', return_value='rustc'), patch.object(s, '_run', return_value=partial) as run:
                with self.assertRaisesRegex(s.SemanticError, 'ABI_MISMATCH'):
                    rust_frontend.extract(source, R, ['keep'], trusted=True)
                self.assertEqual(run.call_count, 1)
            with patch.object(s, '_tool', return_value='rustc'), patch.object(s, '_run', side_effect=(partial, completed)) as run:
                result, = rust_flow.extract(source, R, ['keep'], trusted=True)
                self.assertEqual(result.source_validation, 'rustc_type_checked')
                self.assertIn('--emit=metadata', run.call_args.args[0])
    def test_profile_flags(self):
        self.assertTrue(s.profile_from_flags('c',['-fwrapv'],abi='LP64').signed_wrap)
        self.assertFalse(s.profile_from_flags('c',['-fwrapv','-fno-wrapv'],abi='LP64').signed_wrap)
        self.assertRaises(s.SemanticError,s.profile_from_flags,'c',['-ftrapv'],abi='LP64')
    def test_ownership(self):
        o=s.AllocationFacts('a'); self.assertIn('MANUAL_REVIEW',s.analyze_ownership([o])[0]['status'])
        self.assertTrue(s.analyze_ownership([o],[('a','a')])[0]['cycle'])
        good=s.AllocationFacts('a','new','delete',True,True,False,True,False,False,False,False,False,True,True,True,True)
        result=s.analyze_ownership([good])[0]; self.assertEqual(result['candidate'],'Box'); self.assertFalse(result['emission_authorized'])

    def test_ownership_cycle_flags_only_cycle_members(self):
        objects = [s.AllocationFacts(name) for name in ('tail', 'a', 'b', 'lead', 'self')]
        edges = [('lead', 'a'), ('a', 'b'), ('b', 'a'), ('b', 'tail'), ('self', 'self')]
        rows = s.analyze_ownership(objects, edges)
        self.assertEqual([row['object_id'] for row in rows if row['cycle']], ['a', 'b', 'self'])

    def test_cases_deterministic(self):
        f=exprfn(typ=U); a=s.generate_cases(f,seed=3); self.assertEqual(a,s.generate_cases(f,seed=3)); self.assertIn({'a':U.hi,'b':U.hi},a)
    def test_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp); (p/'Cargo.toml').write_text('[package]\nname="x"\nversion="0.1.0"\n'); (p/'CMakeLists.txt').write_text('project(x)'); (p/'a.c').write_text('')
            (p/'compile_commands.json').write_text(json.dumps([{'file':'a.c','directory':tmp,'arguments':['clang','-c','a.c']}]))
            report=s.discover_project(p); self.assertEqual(report['files'],['a.c']); self.assertEqual(len(report['compile_units']),1); self.assertEqual(len(report['cargo_manifests']),1)
    def test_cargo_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/'project'; result=s.write_cargo_project(p,[exprfn(typ=U)]); self.assertEqual(result['status'],'GENERATED_NOT_COMPILED'); self.assertIn('wrapping_add',(p/'src/lib.rs').read_text()); self.assertRaises(s.SemanticError,s.write_cargo_project,p,[exprfn(typ=U)])
    @unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang not installed')
    def test_frontend(self):
        for mod,profile,suffix in [(c,C,'.c'),(cpp,CPP,'.cpp')]:
            with tempfile.TemporaryDirectory() as tmp:
                p=pathlib.Path(tmp)/('a'+suffix); p.write_text('unsigned int sum(unsigned int a,unsigned int b){return a+b;}\nint twice(int x){return x*2;}\nunsigned char narrow(unsigned char x){return (unsigned char)(x+1);}\n')
                fs=mod.extract_scalar_functions(p,['sum','twice','narrow'],profile=profile,bounds={'twice':{'x':(-100,100)}},trusted=True)
                self.assertIn('wrapping_add',mod.migrate_semantic_function(fs[0],rust,target_profile=R)['code']); self.assertEqual(s.evaluate(fs[2],{'x':255}),0)
                self.assertIn('as u8',s.lower_function(fs[2],R)['code']); self.assertTrue(fs[0].source_digest); self.assertTrue(s.lower_function(fs[1],R)['provenance'])
                p.write_text('#define A 2\nint macro_test(int x){return x+A;}\n'); self.assertRaisesRegex(s.SemanticError,'MACRO',mod.extract_scalar_functions,p,['macro_test'],profile=profile,trusted=True)
                p.write_text('int other(int x){return x;}\nint call(int x){return other(x);}\n'); self.assertRaises(s.SemanticError,mod.extract_scalar_functions,p,['call'],profile=profile,trusted=True)
    @unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang not installed')
    def test_native_differential(self):
        for source,target in [(C,CPP),(CPP,C)]:
            original='unsigned int calc(unsigned int a, unsigned int b){return a+b;}\n'
            with tempfile.TemporaryDirectory() as tmp:
                path=pathlib.Path(tmp)/('original.c' if source.language=='c' else 'original.cpp')
                path.write_text(original); f=s.clang_extract(path,source,['calc'],trusted=True)[0]
            a=original; b=s.lower_function(f,target)['code']
            main='\n#include <stdio.h>\n#include <inttypes.h>\nint main(void){ uint32_t a,b; if(scanf("%" SCNu32 " %" SCNu32,&a,&b)!=2)return 1; printf("%" PRIu32 "\\n",calc(a,b)); return 0;}\n'
            cases=[f'{x["a"]} {x["b"]}\n' for x in s.generate_cases(f,count=20)]
            cert=s.differential_verify(a+main,b+main,source,target,cases,trusted=True)
            if cert['status'] == 'TOOL_UNAVAILABLE':
                self.skipTest('no working verification toolchain')
            self.assertEqual(cert['status'],'TESTED_EQUIVALENT',cert.get('compiler_runs')); self.assertEqual(len(cert['cases']),20); self.assertFalse(cert['proof'])
    @unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang not installed')
    def test_counterexample_certificate(self):
        a='int main(void){return 0;}'
        b='#include <stdio.h>\nint main(void){puts("different");return 0;}'
        cert=s.differential_verify(a,b,C,CPP,[''],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'],'MISMATCH'); self.assertEqual(cert['cases'][0]['status'],'MISMATCH'); self.assertTrue(cert['certificate_digest'])
    @unittest.skipUnless(shutil.which('rustc') and shutil.which('clang'),'Rust and Clang required')
    def test_native_c_to_rust(self):
        f=exprfn(typ=U); a=s.lower_function(f,C)['code']+'\n#include <stdio.h>\n#include <inttypes.h>\nint main(void){uint32_t a,b;if(scanf("%" SCNu32 " %" SCNu32,&a,&b)!=2)return 1;printf("%" PRIu32 "\\n",calc(a,b));return 0;}'
        b=s.lower_function(f,R)['code']+'\nuse std::io::{self, Read}; fn main(){let mut s=String::new();io::stdin().read_to_string(&mut s).unwrap();let mut it=s.split_whitespace();let a=it.next().unwrap().parse::<u32>().unwrap();let b=it.next().unwrap().parse::<u32>().unwrap();println!("{}",calc(a,b));}'
        cert=s.differential_verify(a,b,C,R,['4294967295 1\n','1 2\n'],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'],'TESTED_EQUIVALENT')
if __name__=='__main__': unittest.main(verbosity=2)
