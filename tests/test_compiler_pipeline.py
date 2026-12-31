"""Compiler-pipeline regressions: real tools, fail-closed analysis and differential execution."""
from copy import deepcopy
from pathlib import Path
import importlib.util
import shutil
import tempfile
import unittest
from unittest.mock import patch

import compiler_pipeline.native.flow_engine as flow
import compiler_pipeline.native.semantic_core as s
from compiler_pipeline import mir, pipeline, smt, rewrite, mlir_export
from compiler_pipeline.clang_audit import audit
from compiler_pipeline.llvm_backend import inspect_native
from compiler_pipeline.managed_frontend import csharp_ast, java_ast
from test_migrator import NATIVE_ABI, csharp_sdk_available

C = s.SemanticProfile('c', abi=NATIVE_ABI)
CPP = s.SemanticProfile('cpp', abi=NATIVE_ABI)
U = s.IntegerType(32, False)
CLANG = bool(shutil.which('clang') and shutil.which('clang++'))
LOOP = '''unsigned int f(unsigned int n){unsigned int x=1;
for(unsigned int i=0;i<n;i++){if(i==3)continue;x+=i;if(x==20)break;}return x;}'''


class DependencyTests(unittest.TestCase):
    def test_invalidation_walks_old_and_new_callers_through_cycles(self):
        previous = {
            'fingerprints': {'leaf': 'old', 'middle': 'same', 'top': 'same', 'gone': 'old'},
            'calls': {'leaf': ['middle'], 'middle': ['leaf'], 'top': ['middle'], 'gone': ['leaf']},
        }
        current = {
            'fingerprints': {'leaf': 'new', 'middle': 'same', 'top': 'same'},
            'calls': {'leaf': [], 'middle': ['leaf'], 'top': ['middle']},
        }
        self.assertEqual(pipeline.invalidated(previous, current), ['gone', 'leaf', 'middle', 'top'])


class SolverTests(unittest.TestCase):
    @unittest.skipUnless(smt.find_z3_library(), 'Z3 shared library required')
    def test_counterexample_refinement_proves_retained_domain(self):
        from compiler_pipeline.ruler import refine

        x = s.Expr('parameter', U, value='x')
        zero = s.Expr('literal', U, value=0)
        positive = s.Expr('ne', s.BOOL, (x, zero))
        one = s.Expr('literal', s.BOOL, value=1)
        result = refine(positive, one, (s.Parameter('x', U),), C)
        self.assertEqual(result['status'], 'REFINED', result)
        self.assertEqual(result['rules'][0]['domains'], {'x': (1, U.hi)})
        self.assertEqual(result['rules'][0]['proof']['status'], 'equivalent')

    def setUp(self):
        self.x = s.Expr('parameter', U, value='x')
        self.zero = s.Expr('literal', U, value=0)
        self.add = s.Expr('add', U, (self.x, self.zero))
        self.params = (s.Parameter('x', U),)

    @unittest.skipUnless(smt.find_z3_library(), 'Z3 shared library unavailable')
    def test_equivalence_and_counterexample(self):
        self.assertEqual(smt.verify(self.add,self.x,self.params,C)['status'],'equivalent')
        counter = smt.verify(self.add,self.zero,self.params,C)
        self.assertEqual(counter['status'],'counterexample')
        self.assertIn('v0',counter['model'])
        best,evidence = rewrite.optimize(self.add,self.params,C)
        self.assertEqual(best,self.x)
        self.assertTrue(evidence['selected'])

    def test_undefined_arithmetic_not_proven(self):
        i = s.IntegerType(32,True)
        x=s.Expr('parameter',i,value='x')
        e=s.Expr('add',i,(x,s.Expr('literal',i,value=0)))
        self.assertEqual(smt.verify(e,x,(s.Parameter('x',i),),C)['status'],'unsupported')

    def test_missing_solver_no_rewrite(self):
        with patch('compiler_pipeline.smt.run_z3',return_value=None):
            best,evidence = rewrite.optimize(self.add,self.params,C)
        self.assertEqual(best,self.add)
        self.assertEqual(evidence['status'],'unavailable')


@unittest.skipUnless(CLANG,'Clang required')
class PipelineTests(unittest.TestCase):
    def extract(self,text,names=('f',)):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c'; p.write_text(text)
            return flow.Program(flow.extract(p,C,names,trusted=True))

    def test_cfg_ssa_loops_and_dominance(self):
        program=self.extract(LOOP)
        report=flow.lower(program,CPP)['analysis']
        graph=report['mir']['functions']['f']
        self.assertTrue(any(b['phis'] for b in graph['blocks'].values()))
        self.assertEqual(report['passes'],['mir','dependencies','intervals'])
        self.assertEqual(report['intervals']['f']['status'],'FIXPOINT')
        bad=deepcopy(graph)
        phi=next(p for b in bad['blocks'].values() for p in b['phis'])
        phi['inputs'].pop(next(iter(phi['inputs'])))
        with self.assertRaisesRegex(s.SemanticError,'SSA_INVALID'):
            mir.validate(bad)

    def test_branch_join_and_dependency_invalidation(self):
        source='unsigned int g(unsigned int x){return x+1;} unsigned int f(unsigned int x){unsigned int y=0;if(x)y=g(x);else y=3;return y;}'
        old=self.extract(source,('g','f'))
        new=self.extract(source.replace('x+1','x+2'),('g','f'))
        a,b=pipeline.analyze(old),pipeline.analyze(new)
        self.assertEqual(pipeline.invalidated(a['dependencies'],b['dependencies']),['f','g'])
        self.assertEqual(a['mir']['transitive_calls']['f'],['g'])
        sites = [site for calls in a['mir']['call_effects']['f'].values() for site in calls]
        self.assertEqual([(site['callee'], site['effects']['io']) for site in sites], [('g', 'none')])
        self.assertEqual(sites[0]['effects']['throw'], 'requires_source_domain_validation')
        self.assertEqual(pipeline.invalidated(a['dependencies'],a['dependencies']),[])

    def test_relocation_of_analysis(self):
        a,b=(pipeline.analyze(self.extract(LOOP)) for _ in range(2))
        self.assertEqual(a,b)

    @unittest.skipUnless(smt.find_z3_library(),'Z3 unavailable')
    def test_solver_gated_native_output(self):
        source='unsigned int f(unsigned int x){return (x+0u)*1u;}'
        program=self.extract(source)
        plain=flow.lower(program,CPP)
        result=flow.lower(program,CPP,smt_optimize=True)
        self.assertNotEqual(plain['code'],result['code'])
        self.assertTrue(result['rewrite_validation'][0]['selected'])
        harness='\n#include <stdio.h>\nint main(void){unsigned n;while(scanf("%u",&n)==1)printf("%u\\n",f(n));return 0;}'
        checked=s.differential_verify(source+harness,result['code']+harness,C,CPP,['0 1 7 2147483648 4294967295'],trusted=True)
        if checked['status']=='TOOL_UNAVAILABLE':self.skipTest('sanitizer compiler unavailable')
        self.assertEqual(checked['status'],'TESTED_EQUIVALENT')

    def test_library_builtin_and_external_rejection(self):
        prog=self.extract('long f(long x){return __builtin_expect(x,1L);}')
        report=flow.lower(prog,CPP)
        self.assertEqual(report['library_rules']['f'],['__builtin_expect:identity_hint'])
        self.assertNotIn('__builtin_expect',report['code'])
        prog=self.extract('int f(void){return __builtin_abs(7);}')
        self.assertEqual(flow.lower(prog,CPP)['library_rules']['f'],['__builtin_abs:constant_abs'])
        with self.assertRaises(s.SemanticError):
            flow.lower(self.extract('int f(int x){return __builtin_abs(x);}'),CPP)

    def test_ownership_extraction_and_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c'
            p.write_text('#include <stdlib.h>\nvoid f(void){int *p=malloc(sizeof(int));int *q=p;free(q);}\nvoid bad(void){int *p=malloc(sizeof(int));free(p);free(p);}\nvoid unknown(void){int *p=malloc(sizeof(int));if(p)free(p);}')
            result=audit(p,'c',['f','bad','unknown'],trusted=True)['functions']
            self.assertEqual(result['f']['ownership']['status'],'NO_ISSUE_IN_MODELED_EVENTS')
            self.assertIn('DOUBLE_FREE',{x['code'] for x in result['bad']['ownership']['diagnostics']})
            self.assertEqual(result['unknown']['ownership']['status'],'UNSUPPORTED')

    @unittest.skipUnless(importlib.util.find_spec('llvmlite'),'llvmlite unavailable')
    def test_real_llvm_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.c';p.write_text('unsigned f(unsigned x){unsigned y=x+0;return y;}')
            r=inspect_native(p,'c',trusted=True)
            self.assertEqual(r['status'],'LLVM_VERIFIED_IR',r)
            self.assertLess(r['instructions_after'],r['instructions_before'])
            self.assertFalse(r['equivalence_proven'])

    def test_mlir_preview_and_missing_tool(self):
        text=mlir_export.export(self.extract(LOOP))
        self.assertIn('cf.cond_br',text)
        self.assertIn('arith.addi',text)
        with patch('compiler_pipeline.mlir_export.shutil.which',return_value=None):
            self.assertEqual(mlir_export.validate_and_convert(text)['status'],'UNAVAILABLE')
        with self.assertRaisesRegex(ValueError,'non-total'):
            mlir_export.export(self.extract('int f(int x){return x+1;}'))


@unittest.skipUnless(shutil.which('java') and shutil.which('javac'),'JDK unavailable')
class JavaAstTests(unittest.TestCase):
    def test_resolved_type_and_compiler_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'Main.java'
            p.write_text('public class Main { public static void main(String[] args){int x=1;x+=1;}}')
            result=java_ast(p,trusted=True)
            self.assertEqual(result['status'],'JAVA_TYPED_AST',result)
            self.assertIn('int',[n['type'] for n in result['nodes'] if n['kind']=='PLUS_ASSIGNMENT'])
            p.write_text('public class Main { int x = "not an int"; }')
            self.assertEqual(java_ast(p,trusted=True)['status'],'REJECTED')


@unittest.skipUnless(csharp_sdk_available(), '.NET 10 SDK unavailable')
class RoslynAstTests(unittest.TestCase):
    def test_attributed_interpolation_and_compiler_rejection(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / 'Program.cs'
            source.write_text('using System; int n = 42; Console.WriteLine($"n={n}");', encoding='utf-8')
            evidence = csharp_ast(source, trusted=True)
            self.assertEqual(evidence['status'], 'CSHARP_TYPED_AST', evidence)
            pending = [evidence['tree']]
            interpolations = []
            while pending:
                node = pending.pop()
                pending.extend(node['children'])
                if node['kind'] == 'InterpolatedStringExpression':
                    interpolations.append(node['type'])
            self.assertEqual(interpolations, ['string'])

            source.write_text('int n = "wrong type";', encoding='utf-8')
            self.assertEqual(csharp_ast(source, trusted=True)['status'], 'REJECTED')


if __name__=='__main__':unittest.main()
