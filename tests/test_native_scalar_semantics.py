import itertools, pathlib, shutil, tempfile, unittest
from dataclasses import replace
from test_migrator import NATIVE_ABI
import compiler_pipeline.native.semantic_core as s
from compiler_pipeline.native_tools import sanitizer_libraries
import adapter_catalogs.rust_adapter as rust
C=s.SemanticProfile('c', abi=NATIVE_ABI); CPP=s.SemanticProfile('cpp', abi=NATIVE_ABI); R=s.SemanticProfile('rust',rust_overflow_checks=True,rust_panic='unwind')
I=s.IntegerType(32,True)
NATIVE=bool(shutil.which('clang') and shutil.which('clang++'))

class NativeScalarSemanticsTests(unittest.TestCase):
    def extract(self,text,lang=C,names=('calc',),**kwargs):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/('source.c' if lang.language=='c' else 'source.cpp'); p.write_text(text)
            return s.clang_extract(p,lang,names,trusted=True,**kwargs)
    def rust_parse(self,text,names=('calc',),**kw):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'source.rs';p.write_text(text)
            return rust.extract_scalar_functions(p,names,profile=R,allow_uncompiled=True,**kw)
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_branch_local(self):
        src='int calc(int x){ if(x<0) return x+1; if(x>100) return x-1; int y=x+1; y=y*2; return y; }'
        for profile,target in [(C,CPP),(CPP,C)]:
            f=self.extract(src,profile)[0]; result=s.lower_function(f,target)
            self.assertEqual(result['fidelity'],'interval_verified_defined_domain')
            for v in [I.lo,-100,-1,0,1,100,101,I.hi]:
                expected=v+1 if v<0 else v-1 if v>100 else (v+1)*2
                self.assertEqual(s.evaluate(f,{'x':v}),expected)
            harness='\n#include <stdio.h>\nint main(void){int x; while(scanf("%d",&x)==1) printf("%d\\n",calc(x)); return 0;}'
            inputs=' '.join(map(str,[I.lo,-100,-1,0,1,100,101,I.hi]))
            cert = s.differential_verify(src+harness,result['code']+harness,profile,target,[inputs],trusted=True)
            if cert['status'] == 'TOOL_UNAVAILABLE':
                self.skipTest('no working verification toolchain')
            self.assertEqual(cert['status'], 'TESTED_EQUIVALENT', cert)
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_discarded_ub(self):
        f=self.extract('int calc(int x){int y=x+1; return 0;}')[0]
        self.assertRaisesRegex(s.SemanticError,'SOURCE_OVERFLOW_POSSIBLE',s.lower_function,f,R)
        self.assertRaisesRegex(s.SemanticError,'SOURCE_UNDEFINED',s.evaluate,f,{'x':I.hi})
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_short_circuit(self):
        for p in (C,CPP):
            f=self.extract('int calc(int x){return x>0 && 100/x>0;}',p)[0]
            s.lower_function(f,R)
            self.assertEqual(s.evaluate(f,{'x':0}),0); self.assertEqual(s.evaluate(f,{'x':10}),1)
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_reject_mutation_memory(self):
        for text in ['int calc(int x){ static int y=0; return y; }','int calc(int x){volatile int y=x; return y;}','int calc(int x){while(x) x--; return x;}','int calc(int x){int *p=&x;return *p;}']:
            self.assertRaises(s.SemanticError,self.extract,text)
    def test_rust_parse(self):
        f=self.rust_parse('pub fn calc(x:i32)->i32 { let z:i32=x.wrapping_add(1i32); if z < 0i32 { z.saturating_sub(1i32) } else { z } }')[0]
        self.assertEqual(f.source_validation,'rust_subset_parsed_not_compiled'); self.assertEqual(s.evaluate(f,{'x':I.hi}),I.lo)
        self.assertIn('mig3_wrapping_add_i32',s.lower_function(f,C)['code'])
    def test_rust_negative_and_reject(self):
        f=self.rust_parse('fn calc(x:i8)->i8 { if x < 0i8 { -128i8 } else { x } }')[0]; self.assertEqual(s.evaluate(f,{'x':-1}),-128)
        for text in ['fn calc(x:i32)->i32 { x+1 }','fn calc(x:i32)->i32 { -1i32.saturating_add(x) }','fn calc(x:i32)->i32 { if x>0i32 { return 1i32; } else { 2i32 } + 3i32 }','fn calc(x:i32)->i32 { foo(x) }','fn calc(x:i32)->i32 { let a:i32=x; let a:i32=x; a }']:
            self.assertRaises(s.SemanticError,self.rust_parse,text)
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_abi_verification(self):
        cert=s.differential_verify('int main(void){return 0;}','int main(void){return 0;}',replace(C,abi='ILP32'),CPP,[''],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'],'ABI_MISMATCH')
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_isolated_workdirs(self):
        src='#include <stdio.h>\nint main(void){ FILE *f=fopen("marker","r"); if(f){fclose(f);puts("old");}else{f=fopen("marker","w");if(!f)return 1;fclose(f);puts("new");}return 0;}'
        cert=s.differential_verify(src,src,C,CPP,['',''],trusted=True)
        if cert['status'] == 'TOOL_UNAVAILABLE':
            self.skipTest('no working verification toolchain')
        self.assertEqual(cert['status'],'TESTED_EQUIVALENT')
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_helpers_all_widths(self):
        # Compare native C and C++ output independently against the IR evaluator,
        # not merely against one another. One translation unit per target.
        for target in (C,CPP):
            imports=set(); definitions=[]; calls=[]; expected=[]
            for width,signed,mode,op in itertools.product((8,16,32,64),(False,True),(s.OverflowMode.WRAPPING,s.OverflowMode.SATURATING),('add','sub','mul')):
                t=s.IntegerType(width,signed); ps=(s.Parameter('a',t),s.Parameter('b',t)); name=f'calc_{t.id}_{mode.value}_{op}'
                f=s.FunctionIR(name,ps,t,s.Expr(op,t,tuple(s.Expr('parameter',t,value=p.name) for p in ps),semantics=s.IntegerSemantics(t,mode,invalid_division='panic')),R)
                out=s.lower_function(f,target); imports.update(out['imports']); definitions.append('\n'.join(line for line in out['code'].splitlines() if not line.startswith('#include')))
                values=list(dict.fromkeys([t.lo,t.lo+1,0,1,t.hi-1,t.hi]+([-1] if signed else [])))
                for a,b in itertools.product(values,repeat=2):
                    result=s.evaluate(f,{'a':a,'b':b}); expected.append(str(result)); fmt='%lld' if signed else '%llu'; cast='long long' if signed else 'unsigned long long'
                    calls.append(f'printf("{fmt}\\n", ({cast}){name}({s._literal(t,a,target.language)}, {s._literal(t,b,target.language)}));')
            source='\n'.join(sorted(imports))+'\n#include <stdio.h>\n'+'\n'.join(definitions)+'\nint main(void){\n'+'\n'.join(calls)+'\nreturn 0;}'
            with tempfile.TemporaryDirectory() as d:
                p=pathlib.Path(d)/('a.c' if target==C else 'a.cpp');p.write_text(source); exe=str(pathlib.Path(d)/'a')
                flags=['-std=c17' if target==C else '-std=c++20','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=undefined']
                tool, evidence=s.native_verification_tool(target.language,flags,timeout=30)
                if tool is None: self.skipTest('no working UBSan toolchain: '+repr(evidence))
                r=s._run([tool,*flags,str(p),*sanitizer_libraries(tool,flags),'-o',exe],timeout=30)
                self.assertEqual(r['returncode'],0,r['stderr'].decode()); run=s._run([exe]); self.assertEqual(run['returncode'],0,run['stderr'].decode()); self.assertEqual(run['stdout'].decode().splitlines(),expected)
    @unittest.skipUnless(shutil.which('rustc'),'rustc unavailable')
    def test_rust_compiler_frontend(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'source.rs';p.write_text('pub fn calc(x:i32)->i32{x.wrapping_add(1i32)}')
            f=rust.extract_scalar_functions(p,['calc'],profile=R,trusted=True)[0];self.assertEqual(f.source_validation,'rustc_type_checked')
    @unittest.skipUnless(NATIVE,'Clang required')
    def test_selected_project(self):
        import compiler_pipeline.native.project_migration as project
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);(root/'one.c').write_text('unsigned int add(unsigned int x){return x+1;}');(root/'two.cpp').write_text('int choose(int x){return x<0?x+1:x-1;}')
            entries=[{'file':'one.c','functions':['add'],'source_profile':{'language':'c'}},{'file':'two.cpp','functions':['choose'],'source_profile':{'language':'cpp'}}]
            dest=root/'out';r=project.migrate_project(root,entries,dest,target=CPP,trusted=True,compile_target=True)
            self.assertEqual(r['status'],'COMPILE_CHECK_PASSED',r);self.assertEqual(len(r['functions']),2);self.assertTrue((dest/'include/migrated.hpp').exists())
            (root/'bad.c').write_text('int bad(int x){return x+1;}');entries.append({'file':'bad.c','functions':['bad'],'source_profile':{'language':'c'}})
            rejected=project.migrate_project(root,entries,root/'rejected',target=CPP,trusted=True);self.assertEqual(rejected['status'],'REJECTED_NO_OUTPUT');self.assertFalse((root/'rejected').exists())
    def test_model_verification_and_shrink(self):
        p=s.Parameter('x',I,(-10,10)); x=s.Expr('parameter',I,value='x'); a=s.FunctionIR('calc',(p,),I,x,C)
        b=replace(a,body=s.Expr('add',I,(x,s.Expr('literal',I,value=1))))
        cert=s.verify_models(a,a);self.assertEqual(cert['status'],'EXHAUSTIVE_MODEL_MATCH');self.assertEqual(cert['counts']['MATCH'],21)
        cert=s.verify_models(a,b);self.assertEqual(cert['status'],'MISMATCH');self.assertEqual(cert['counterexample']['input'],{'x':0});self.assertFalse(cert['native_proof'])
if __name__=='__main__': unittest.main()
