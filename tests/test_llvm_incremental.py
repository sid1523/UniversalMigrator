"""Regression tests for new native infrastructure."""
import ctypes.util
import importlib.util
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import unittest
from compiler_pipeline import llvm_analyses, mixed, points_to
from compiler_pipeline.smt import find_z3_library


class InclusionTests(unittest.TestCase):
    def test_load_store_copy_escape(self):
        result = points_to.solve([('load','read','slot'),('copy','q','read'),
            ('store','slot','p'),('addr','slot','S'),('addr','p','A')],escapes=['q'])
        self.assertEqual(result['status'],'FIXPOINT')
        self.assertEqual(result['points_to']['q'],['A'])
        self.assertEqual(result['escaping_sites'],['A'])
        self.assertFalse(result['authorization'])

    def test_unknown_and_limit(self):
        constraints = [('addr','a','A'),('addr','p',points_to.UNKNOWN),('store','p','a'),('load','q','p')]
        result = points_to.solve(constraints)
        self.assertIn('A',result['escaping_sites'])
        self.assertIn(points_to.UNKNOWN,result['points_to']['q'])
        self.assertEqual(points_to.solve(constraints,limit=1)['status'],'LIMIT_REACHED')

    def test_late_escape_invalidates_an_earlier_load(self):
        constraints = [
            ('load', 'observed', 'slot'), ('store', 'slot', 'child'),
            ('store', 'child', 'leaf'), ('copy', 'argument', 'seed'),
            ('addr', 'slot', 'S'), ('addr', 'child', 'C'), ('addr', 'leaf', 'L'),
            ('copy', 'seed', 'slot'),
        ]
        escapes = ['argument', 'unbound']
        partial = points_to.solve(constraints, escapes=escapes, limit=3)
        self.assertEqual(partial, {'status': 'LIMIT_REACHED', 'authorization': False})
        result = points_to.solve(constraints, escapes=escapes, limit=4)
        self.assertEqual(result['status'], 'FIXPOINT')
        self.assertEqual(result['iterations'], 4)
        self.assertEqual(result['points_to']['observed'], [points_to.UNKNOWN, 'C', 'L', 'S'])
        self.assertEqual(result['points_to']['unbound'], [])
        self.assertEqual(result['escaping_sites'], ['C', 'L', 'S'])
        self.assertEqual(result['memory'], {points_to.UNKNOWN: [], 'C': ['L'], 'L': [], 'S': ['C']})

    @unittest.skipUnless(importlib.util.find_spec('llvmlite'),'llvmlite unavailable')
    def test_llvm_pointer_extraction(self):
        source = '''define ptr @f() { entry: %a = alloca i32
            %slot=alloca ptr
            store ptr %a, ptr %slot
            %v = load ptr, ptr %slot
            ret ptr %v }
            declare ptr @g(ptr)
            define ptr @unknown(ptr %x) { %v = call ptr @g(ptr %x)
            ret ptr %v }'''
        result = points_to.inspect_ir(source)
        self.assertEqual(result['f']['escaping_sites'],['site:v0'])
        self.assertEqual(result['f']['points_to']['v2'],['site:v0'])
        self.assertEqual(result['unknown']['status'],'INCOMPLETE_MODEL')


class EGraphTests(unittest.TestCase):
    def test_hashconsing_and_cascaded_congruence_repair(self):
        from compiler_pipeline.egraph import EGraph, Node
        import compiler_pipeline.native.semantic_core as core

        u = core.IntegerType(32, False)
        graph = EGraph(core.Expr('parameter', u, value='x'))
        x = graph.root
        y = graph.add(core.Expr('parameter', u, value='y'))
        ax = graph.add_node(Node('sub', u, None, None, (x, x)))
        ay = graph.add_node(Node('sub', u, None, None, (y, y)))
        bx = graph.add_node(Node('add', u, None, None, (ax, x)))
        by = graph.add_node(Node('add', u, None, None, (ay, x)))
        graph.union(x, y)
        self.assertEqual(graph.add_node(Node('sub', u, None, None, (y, y))), ax)
        self.assertNotEqual(graph.find(bx), graph.find(by))
        graph.rebuild()
        self.assertEqual(graph.find(ax), graph.find(ay))
        self.assertEqual(graph.find(bx), graph.find(by))
        self.assertEqual(graph.class_count, 3)

    @unittest.skipUnless(find_z3_library(),'Z3 unavailable')
    def test_congruence_and_solver_gate(self):
        import compiler_pipeline.native.semantic_core as core
        from compiler_pipeline.rewrite import optimize
        u=core.IntegerType(32,False)
        x=core.Expr('parameter',u,value='x'); zero=core.Expr('literal',u,value=0)
        inner=core.Expr('add',u,(x,zero))
        expression=core.Expr('xor',u,(inner,x))
        best,evidence=optimize(expression,(core.Parameter('x',u),),core.SemanticProfile('c'))
        self.assertEqual(best.kind,'literal');self.assertEqual(best.value,0)
        self.assertTrue(evidence['selected'])
        self.assertGreater(evidence['egraph_nodes'],evidence['egraph_classes'])


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'),'Clang unavailable')
class MixedTests(unittest.TestCase):
    def test_full_link_and_run(self):
        source = b'''#include <stdio.h>
unsigned helper(unsigned x) {return x+1u;}
unsigned f(unsigned x) {\nreturn helper(x)*3u;\n}
unsigned retained(unsigned x) { unsigned *p=&x; return *p; }
int main(void) {unsigned x; while(scanf("%u", &x)==1) printf("%u %u\\n",f(x),retained(x));return 0;}
'''
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d); path=tmp/'source.c'; path.write_bytes(source)
            files,report=mixed.generate(path,['helper','f'],trusted=True)
            self.assertEqual(path.read_bytes(),source)
            self.assertIn(b'unsigned *p=&x',files['retained.c'])
            self.assertEqual(files['retained.c'].count(b'\n'),source.count(b'\n'))
            self.assertEqual(mixed.compile_objects(files,source=path)['status'],'OBJECTS_LINKED')
            self.assertFalse(report['native_proof'])
            for name,data in files.items(): (tmp/name).write_bytes(data)
            for args in (['clang','source.c','-o','original'],['clang','-c','retained.c'],
                         ['clang++','-std=c++20','-c','migrated.cpp'],['clang++','retained.o','migrated.o','-o','mixed']):
                subprocess.run(args,cwd=tmp,check=True,capture_output=True,timeout=30)
            inputs=b'0 1 7 2147483648 4294967295\n'
            outputs=[subprocess.run([str(tmp/n)],input=inputs,capture_output=True,check=True,timeout=10).stdout for n in ('original','mixed')]
            self.assertEqual(outputs[0],outputs[1])

    def test_constant_macros_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('#define VALUE (3*100)\nint f(void){return VALUE;}')
            with self.assertRaises(ValueError): mixed.generate(p,['f'],trusted=True)
            files,report=mixed.generate(p,['f'],trusted=True,allow_constant_macros=True)
            self.assertTrue(report['constant_macro_opt_in'])
            self.assertEqual(mixed.compile_objects(files,source=p)['status'],'OBJECTS_LINKED')
            p.write_text('#define INC(x) (++(x))\nint f(int x){return INC(x);}')
            with self.assertRaises(ValueError): mixed.generate(p,['f'],trusted=True,allow_constant_macros=True)

    @unittest.skipUnless(shutil.which('ld64.lld' if sys.platform=='darwin' else 'ld.lld'),'LLD unavailable')
    def test_actual_thinlto_link(self):
        from compiler_pipeline.thinlto import build
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d); a=tmp/'a.c'; b=tmp/'b.c'
            a.write_text('unsigned step(unsigned x){return x+7u;}')
            b.write_text('unsigned step(unsigned);int main(void){return step(42u)!=49u;}')
            files,report=build([a,b],trusted=True)
            self.assertEqual(report['status'],'THINLTO_LINKED',report)
            self.assertTrue(report['cache_entries'])
            exe=tmp/'exe';exe.write_bytes(files['program']);exe.chmod(0o755)
            self.assertEqual(subprocess.run([str(exe)],timeout=10).returncode,0)
            self.assertFalse(report['equivalence_proven'])

    @unittest.skipUnless(any(ctypes.util.find_library(f'LLVM-{v}') for v in (22,21,20,19,18,17,16)), 'LLVM C API unavailable')
    def test_real_libcall_simplification_respects_nobuiltin(self):
        text='''target triple = "x86_64-unknown-linux-gnu"
@str = private constant [4 x i8] c"abc\\00"
declare i64 @strlen(ptr)
define i64 @fold() { %v = call i64 @strlen(ptr @str)
ret i64 %v }
define i64 @keep() { %v = call i64 @strlen(ptr @str) #0
ret i64 %v }
attributes #0 = { nobuiltin }
'''
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'libcall.ll';path.write_text(text)
            report=llvm_analyses.inspect(path,trusted=True)
            self.assertEqual(report['status'],'LLVM_ANALYSES',report)
            fold,keep=report['printer_output'].split('MemorySSA for function: keep',1)
            self.assertIn('ret i64 3',fold)
            self.assertIn('call i64 @strlen',keep)

    def test_untrusted_and_unsupported_reject(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c'; p.write_text('unsigned f(unsigned *x){return *x;}')
            with self.assertRaises(ValueError): mixed.generate(p,['f'])
            with self.assertRaises(ValueError): mixed.generate(p,['f'],trusted=True)

    @unittest.skipUnless(any(ctypes.util.find_library(f'LLVM-{v}') for v in (22,21,20,19,18,17,16)), 'LLVM C API unavailable')
    def test_actual_llvm_analyses(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c'; ir=p.with_suffix('.ll')
            p.write_text('unsigned f(unsigned *p,unsigned *q,unsigned n){unsigned x=0;for(unsigned i=0;i<n;i++){*p=i;x+=*q;}return x;}')
            subprocess.run(['clang','-O1','-S','-emit-llvm',str(p),'-o',str(ir)],check=True,capture_output=True,timeout=30)
            result=llvm_analyses.inspect(ir,trusted=True)
            self.assertEqual(result['status'],'LLVM_ANALYSES',result)
            for text in ('MemorySSA for function','MemoryDef','MemoryUse','Scalar Evolution Analysis','Alias Analysis Evaluator Report'):
                self.assertIn(text,result['printer_output'])
            self.assertFalse(result['emission_authorized'])
            ir.write_text('invalid IR')
            self.assertEqual(llvm_analyses.inspect(ir,trusted=True)['status'],'REJECTED')


if __name__=='__main__': unittest.main()
