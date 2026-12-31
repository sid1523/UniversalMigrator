import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from compiler_pipeline.native import build_context
from compiler_pipeline import mlir_export, mixed, smt
from compiler_pipeline.points_to import solve
from universal_migrator.legacy.discover import discover, migrate_discovered
import compiler_pipeline.native.flow_engine as flow
from universal_migrator.frameworks.migration import OPERATIONS, recognize
from compiler_pipeline.native.java_scalar import translate
from universal_migrator.io import write_new_directory
from universal_migrator.bridges import pyo3_backend
import compiler_pipeline.native.semantic_core as core


class RoadmapRegressions(unittest.TestCase):
    def test_discovery_follows_production_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'docs').mkdir()
            (root/'docs'/'helper.py').write_text('raise RuntimeError()\n',encoding='utf-8')
            (root/'CMakeLists.txt').write_text('add_executable(app main.c)\n',encoding='utf-8')
            (root/'main.c').write_text('int main(void) { return 0; }\n',encoding='utf-8')
            (root/'unrelated.c').write_text('int ambiguous(' ,encoding='utf-8')
            report = discover(root,'c')
        self.assertEqual(set(report['modules']),{'main'})

    def test_out_of_tree_gcc_compile_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)/'source'
            build = root.parent/'build'
            root.mkdir()
            build.mkdir()
            source = root/'unit.c'
            source.touch()
            args = ['gcc','-std=gnu99','-fPIC','-pthread','-Wno-unused-function','-isystem',str(build),
                    '-c',str(source),'-o','unit.o']
            database = root/'compile_commands.json'
            database.write_text(json.dumps([{'file':str(source),'directory':str(build),'arguments':args}]),encoding='utf-8')
            context = build_context.load(root,'unit.c')
            self.assertEqual((context.standard,context.recorded_compiler),('gnu99','gcc'))
            self.assertEqual(context.system_include_dirs,(str(build.resolve()),))

    def test_discovery_replays_build_macro_and_records_unknown_feature(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / 'source'
            root.mkdir()
            source = root / 'main.c'
            source.write_text('''
#include <stdio.h>
#include <inttypes.h>
#if FEATURE
int main(void) { printf("%" PRId64 "\\n", (int64_t)(42LL)); return 0; }
#elif defined(UNKNOWN_FEATURE)
#error unknown feature must be disabled
#else
int main(void) { printf("%" PRId64 "\\n", (int64_t)(7LL)); return 0; }
#endif
''', encoding='utf-8')
            first = base / 'default'
            migrate_discovered(root, first, 'python', 'c')
            config = [{
                'file': source.name, 'directory': str(root),
                'arguments': ['gcc', '-std=c17', '-DFEATURE=1', '-c', source.name],
            }]
            (root / 'compile_commands.json').write_text(json.dumps(config), encoding='utf-8')
            second = base / 'configured'
            migrate_discovered(root, second, 'python', 'c')
            for output, value in ((first, '7'), (second, '42')):
                run = subprocess.run([sys.executable, str(output / 'main.py')],
                                     check=True, capture_output=True, text=True)
                self.assertEqual(run.stdout.strip(), value)
            report = json.loads((first / 'migration.json').read_text(encoding='utf-8'))
            self.assertEqual(report['preprocessor_evidence']['main']['assumed_undefined'],
                             ['FEATURE', 'UNKNOWN_FEATURE'])

    def test_java_skips_inactive_arithmetic(self):
        source = '''public class Main {
    public static void main(String[] args) {
        boolean active = false;
        if (active) { int result = 1 / 0; }
        while (active) { int result = 1 / 0; }
        int value = active ? 1 / 0 : 42;
        boolean shorted = active && (1 / 0 == 0);
    }
}'''
        namespace = {}
        exec(translate(source),namespace)
        self.assertEqual(namespace['_j1'],42)
        self.assertIs(namespace['_j2'],False)

    def test_loop_interval_feeds_target_lowering(self):
        typ = core.IntegerType(32,True)
        origin = core.SemanticProfile('c')
        span = core.Span('loop.c',0,1)
        x = core.Expr('parameter',typ,value='i')
        def lit(n):
            return core.Expr('literal',typ,value=n)
        condition = flow.Value(core.Expr('lt',typ,(x,lit(10))))
        increment = flow.Value(core.Expr('add',typ,(x,lit(1))))
        fn = flow.Function('count','int (void)',(),typ,(
            flow.Statement('let',span,'i',typ,flow.Value(lit(0))),
            flow.Statement('while',span,value=condition,body=(flow.Statement('assign',span,'i',typ,increment),)),
            flow.Statement('return',span,value=flow.Value(x)),
        ),origin,span,'digest')
        result = flow.lower(flow.Program((fn,)),core.SemanticProfile('cpp'))
        self.assertTrue(any(rule['rule']=='range_safe_arithmetic' for entry in result['provenance'] for rule in entry['rules']))

    @unittest.skipUnless(smt.find_z3_library(),'Z3 shared library required')
    def test_solver_handles_guarded_division_and_checked_shift(self):
        typ = core.IntegerType(32,False)
        profile = core.SemanticProfile('c')
        x = core.Expr('parameter',typ,value='x')
        one = core.Expr('literal',typ,value=1)
        two = core.Expr('literal',typ,value=2)
        shift = core.Expr('shr',typ,(x,one))
        divide = core.Expr('div',typ,(x,two))
        proof = smt.verify(shift,divide,(core.Parameter('x',typ),),profile,prove_defined=True)
        self.assertEqual(proof['status'],'equivalent')

    def test_mlir_exports_closed_calls_and_nonzero_divisors(self):
        typ = core.IntegerType(32,False)
        profile = core.SemanticProfile('c')
        span = core.Span('math.c',0,1)
        parameter = core.Parameter('x',typ)
        x = core.Expr('parameter',typ,value='x')
        two = core.Expr('literal',typ,value=2)
        signature = 'unsigned int (unsigned int)'
        half = flow.Function('half',signature,(parameter,),typ,(
            flow.Statement('return',span,value=flow.Value(core.Expr('div',typ,(x,two)))),
        ),profile,span,'digest')
        call = flow.Call('slot','half',signature,(flow.Value(x),),typ)
        root = flow.Function('root',signature,(parameter,),typ,(
            flow.Statement('return',span,value=flow.Value(core.Expr('parameter',typ,value='slot'),(call,))),
        ),profile,span,'digest')
        text = mlir_export.export(flow.Program((half,root)))
        self.assertIn('arith.divui',text)
        self.assertIn('func.call @half',text)

    def test_integer_overwrite_invalidates_pointer_slot(self):
        result = solve([('addr','p','slot'),('addr','q','object'),('store','p','q'),
                        ('clobber','p','p'),('load','loaded','p')])
        self.assertIn('$external',result['points_to']['loaded'])

    def test_scoped_bindings_do_not_duplicate_or_alias_sibling_values(self):
        typ = core.IntegerType(32,True)
        profile = core.SemanticProfile('c')
        ref = core.Expr('parameter',typ,value='local')
        def binding(n):
            return core.Expr('let',typ,(core.Expr('literal',typ,value=n),ref),value='local')
        body = core.Expr('add',typ,(binding(12),binding(30)))
        fn = core.FunctionIR('calculated',(),typ,body,profile)
        lowered = core.lower_function(fn,profile)
        self.assertEqual(core.evaluate(fn,{}),42)
        self.assertEqual(lowered['result_bounds'],[42,42])
        self.assertIn('mig3_local_1',lowered['code'])
        self.assertIn('mig3_local_2',lowered['code'])

    def test_bisector_returns_a_failing_boundary(self):
        groups = [('first',),('second',),('third',),('fourth',)]
        visited = []
        def verify(prefix):
            visited.append(prefix)
            return len(prefix) < 3
        self.assertEqual(mixed.bisect_failure(groups,verify),(2,('third',)))
        self.assertEqual(len(visited),4)

    def test_pyo3_shim_preserves_python_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root/'example.py'
            source.write_text('def floor_number(a, b=-3):\n    return a // b\n',encoding='utf-8')
            output = root/'generated'
            write_new_directory(output,pyo3_backend.generate(source,['floor_number']))
            result = subprocess.run([sys.executable,'-c','import example; print(example.floor_number(10**50))'],
                                    cwd=output,capture_output=True,text=True,check=True,timeout=10)
            self.assertEqual(result.stdout,f'{10**50 // -3}\n')
            self.assertIn('floor_div(a0, a1)',(output/'src'/'lib.rs').read_text(encoding='utf-8'))

    def test_pyo3_recognizes_simple_static_methods_without_narrowing_unused_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root/'cost.py'
            source.write_text('class Cost:\n    @staticmethod\n    def size(value):\n        return 1\n',encoding='utf-8')
            generated = pyo3_backend.generate(source,['Cost.size'])
            self.assertIn(b"_a0: &Bound<'_, PyAny>",generated['src/lib.rs'])
            self.assertIn(b"size = ",generated['cost.py'])
            compile(generated['cost.py'],'cost.py','exec')

    def test_wasm_components_compare_unsigned_wit_exports(self):
        try:
            import wasmtime
            from wasmtime import component
        except ImportError:
            self.skipTest('Wasmtime component API required')
        self.assertTrue(component.Component)
        from compiler_pipeline.wasm_compare import compare
        wat = '''(component
            (core module $m (func (export "twice") (param i32) (result i32)
                local.get 0 i32.const 2 i32.mul))
            (core instance $i (instantiate $m))
            (func $twice (param "value" u32) (result u32) (canon lift (core func $i "twice")))
            (export "twice" (func $twice)))'''
        with tempfile.TemporaryDirectory() as temporary:
            left,right = Path(temporary)/'left.wasm',Path(temporary)/'right.wasm'
            left.write_bytes(wasmtime.wat2wasm(wat))
            right.write_bytes(wasmtime.wat2wasm(wat.replace('i32.const 2 i32.mul','i32.const 1 i32.shl')))
            report = compare(left,right,'twice',[[2**32-1],[21]])
            self.assertEqual(report['status'],'TESTED_EQUIVALENT')
            self.assertEqual(report['cases'][0]['source']['result'],2**32-2)
            self.assertIn('func(%value: u32) -> u32',report['wit'])
            self.assertEqual(compare(left,right,'twice',[[21]],fuel=1)['status'],'INCONCLUSIVE')
            with self.assertRaisesRegex(ValueError,'invalid'):
                compare(left,right,'twice',[[-1]])

    def test_sqlite_identifies_the_actual_prepared_statement(self):
        expression = OPERATIONS['sql_delete_key']['sqlite']
        self.assertEqual(recognize('sqlite',expression,'i32_delete_key'),'sql_delete_key')
        with self.assertRaisesRegex(ValueError,'unrecognized'):
            recognize('sqlite','sqlite3_step(statement)','i32_delete_key')


@unittest.skipUnless(shutil.which('rustc'),'rustc required')
class CompilerEvidenceTests(unittest.TestCase):
    def test_rustc_emits_borrow_checked_mir(self):
        from compiler_pipeline.rust_evidence import inspect
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'example.rs'
            path.write_text('pub fn get(value: &i32) -> i32 { *value }\n',encoding='utf-8')
            report = inspect(path,trusted=True)
        self.assertEqual(report['status'],'RUSTC_MIR')
        self.assertIn('fn get',report['mir'])
