"""Comprehensive regressions for Phases A through D fixes and features."""
import ast
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from compiler_pipeline.native import build_context
from compiler_pipeline import csharp_scalar_frontend, intervals, library, mir, ownership_rust, ruler
from compiler_pipeline.native.cxx_port import VOID_POINTER, project_definitions
from compiler_pipeline.native.flow_engine import Function, Statement, Value
from universal_migrator.frameworks.catalog import FrameworkBudgetError, declarations as fw_declarations, inventory as fw_inventory
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.io import load_manifest
import migrator
from universal_migrator.legacy.optimizer import optimize_typed
import compiler_pipeline.native.ownership_flow as oflow
from universal_migrator.bridges.pyo3_backend import generate as pyo3_generate
from repository_engine.engine import analyze as repo_analyze
from repository_engine.generate import generate_console
from repository_engine.inventory import role as inv_role
from repository_engine import suite as repo_suite
from compiler_pipeline.native import rust_frontend
import compiler_pipeline.native.semantic_core as core
from universal_migrator.emit.portable import RichEmit
from universal_migrator.frontends.csharp import CSharpParser, translate_csharp
from universal_migrator.frontends.python import RichParser
from universal_migrator.ir.portable import TypedIR


class PhaseACompilerTests(unittest.TestCase):
    def test_csharp_compound_bitwise_syntax_kinds(self):
        exprs = csharp_scalar_frontend._EXPRESSIONS
        self.assertEqual(exprs['AndAssignmentExpression'], 'AND_ASSIGNMENT')
        self.assertEqual(exprs['OrAssignmentExpression'], 'OR_ASSIGNMENT')
        self.assertEqual(exprs['ExclusiveOrAssignmentExpression'], 'XOR_ASSIGNMENT')
        self.assertNotIn('BitwiseAndAssignmentExpression', exprs)
        self.assertNotIn('BitwiseOrAssignmentExpression', exprs)
        self.assertNotIn('LogicalAndAssignmentExpression', exprs)

    def test_csharp_forward_class_reference_and_cycle_rejection(self):
        def make_tree(cyclic=False):
            call_b = {
                'kind': 'InvocationExpression', 'type': 'int', 'console_print': False,
                'dispatch': {'B': 'B.Get()'}, 'children': [
                    {'kind': 'SimpleMemberAccessExpression', 'type': 'int', 'binding_kind': 'Method', 'children': [
                        {'kind': 'ObjectCreationExpression', 'type': 'B', 'children': [
                            {'kind': 'IdentifierName', 'type': 'B', 'name': 'B', 'children': []},
                            {'kind': 'ArgumentList', 'children': []},
                        ]},
                    ]},
                ],
            }
            call_a = {
                'kind': 'InvocationExpression', 'type': 'int', 'console_print': False,
                'dispatch': {'A': 'A.Run()'}, 'children': [
                    {'kind': 'SimpleMemberAccessExpression', 'type': 'int', 'binding_kind': 'Method', 'children': [
                        {'kind': 'ObjectCreationExpression', 'type': 'A', 'children': [
                            {'kind': 'IdentifierName', 'type': 'A', 'name': 'A', 'children': []},
                            {'kind': 'ArgumentList', 'children': []},
                        ]},
                    ]},
                ],
            }
            b_ret = call_a if cyclic else {'kind': 'NumericLiteralExpression', 'type': 'int', 'literal': 42, 'children': []}
            return {
                'kind': 'CompilationUnit', 'has_directives': False, 'children': [
                    {'kind': 'ClassDeclaration', 'declared_type': 'A', 'base_type': None, 'interfaces': [], 'children': [
                        {'kind': 'MethodDeclaration', 'is_entry': False, 'instance_method': True,
                         'abstract_method': False, 'signature': 'A.Run()', 'children': [
                             {'kind': 'PredefinedType', 'type': 'int', 'children': []},
                             {'kind': 'ParameterList', 'children': []},
                             {'kind': 'ArrowExpressionClause', 'children': [call_b]},
                         ]},
                    ]},
                    {'kind': 'ClassDeclaration', 'declared_type': 'B', 'base_type': None, 'interfaces': [], 'children': [
                        {'kind': 'MethodDeclaration', 'is_entry': False, 'instance_method': True,
                         'abstract_method': False, 'signature': 'B.Get()', 'children': [
                             {'kind': 'PredefinedType', 'type': 'int', 'children': []},
                             {'kind': 'ParameterList', 'children': []},
                             {'kind': 'ArrowExpressionClause', 'children': [b_ret]},
                         ]},
                    ]},
                    {'kind': 'GlobalStatement', 'children': [
                        {'kind': 'ExpressionStatement', 'children': [
                            {'kind': 'InvocationExpression', 'type': 'void', 'console_print': True,
                             'name': 'WriteLine', 'dispatch': None, 'children': [
                                 {'kind': 'ArgumentList', 'children': [{'kind': 'Argument', 'children': [call_a]}]},
                             ]},
                        ]},
                    ]},
                ],
            }

        code = csharp_scalar_frontend.Lowering().program(make_tree(cyclic=False))
        buf = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(buf):
            exec(compile(code, '<csharp-forward>', 'exec'), {'__name__': '__main__'})
        self.assertEqual(buf.getvalue().strip(), '42')
        with self.assertRaisesRegex(Unsupported, 'recursive instance method dispatch'):
            csharp_scalar_frontend.Lowering().program(make_tree(cyclic=True))

    def test_ruler_sub32_uses_rust_profile(self):
        with patch.object(ruler, 'verify', return_value={'status': 'equivalent'}) as mocked:
            report = ruler.synthesize(width=8, max_expressions=160, max_rules=2, refinement_budget=0)
        self.assertEqual(report['status'], 'SYNTHESIZED')
        self.assertEqual(report['profiles'], ['rust'])
        self.assertTrue(report['rules'])
        self.assertTrue(all(call.args[3].language == 'rust' for call in mocked.call_args_list))

    def test_mir_preserves_parameter_bounds_for_intervals(self):
        typ = core.IntegerType(32, True)
        span = core.Span('src.c', 0, 1)
        param = core.Parameter('flag', typ, bounds=(0, 1))
        ret = Statement('return', span, value=Value(core.Expr('parameter', typ, value='flag')))
        fn = Function('f', 'int (int)', (param,), typ, (ret,), core.SemanticProfile('c'), span, '')
        graph = mir.build(fn)
        self.assertEqual(graph['parameter_bounds'], {'arg:flag': [0, 1]})
        analysis = intervals.analyze(graph)
        self.assertEqual(analysis['ranges']['arg:flag'], [0, 1])
        bad = dict(graph, parameter_bounds={'arg:flag': [5, 1]})
        with self.assertRaisesRegex(core.SemanticError, 'SSA_INVALID'):
            mir.validate(bad)

    def test_ownership_rust_multi_write_and_branch_validation(self):
        blocks = (
            oflow.Block('start', (
                oflow.Event('alloc', 'p', site='s0', family='malloc'),
            ), ('yes', 'no')),
            oflow.Block('yes', (
                oflow.Event('assume_nonnull', src='p'),
                oflow.Event('write', src='p'),
                oflow.Event('write', src='p'),
                oflow.Event('free', src='p', family='malloc'),
            ), ('done',)),
            oflow.Block('no', (oflow.Event('assume_null', src='p'),), ('done',)),
            oflow.Block('done', ()),
        )
        report = oflow.analyze(blocks, 'start')
        report.update(function='multi', entry='start', cfg=[
            {'name': b.name, 'events': [e.__dict__ for e in b.events], 'successors': list(b.successors)}
            for b in blocks
        ])
        with patch.object(ownership_rust, '_run', return_value={'returncode': 0, 'timeout': False, 'stderr': b''}), \
             patch.object(ownership_rust, '_tool', return_value='rustc'):
            code = ownership_rust.emit(report, {('yes', 1): 11, ('yes', 2): 22})
        self.assertIn('[0] = 11;', code)
        self.assertIn('[0] = 22;', code)
        bad_report = dict(report, cfg=[
            {'name': 'start', 'events': [], 'successors': ['a', 'b']},
            {'name': 'a', 'events': [], 'successors': []},
            {'name': 'b', 'events': [], 'successors': []},
        ])
        with self.assertRaisesRegex(ValueError, 'missing null assumption'):
            ownership_rust.emit(bad_report, {})


class PhaseARepoAndPortableTests(unittest.TestCase):
    def test_suite_ulimit_expected_exit_and_mount_validation(self):
        self.assertIn('ulimit -f 262144', repo_suite._SCRIPT)
        self.assertIn('chmod -R u+w /tmp/work', repo_suite._SCRIPT)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = root / 'a,b'
            bad.mkdir()
            good = root / 'ok'
            good.mkdir()
            manifest = {'schema': 'repository-suite-v1', 'cases': [
                {'id': 'nonzero', 'original': ['python'], 'target': ['python'], 'expected_exit_code': 2},
            ]}
            with self.assertRaisesRegex(ValueError, 'comma'):
                repo_suite.verify(bad, good, 'umig-ci', manifest)
            with patch('repository_engine.suite.stream', return_value=2):
                result = repo_suite.verify(good, good, 'umig-ci', manifest)
            self.assertTrue(result['matched'])
            with patch('repository_engine.suite.stream', return_value=125):
                result = repo_suite.verify(good, good, 'umig-ci', manifest)
            self.assertFalse(result['matched'])
            self.assertEqual(result['cases'][0]['original']['status'], 'error')

    def test_manifest_and_lock_fixes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'packages.lock.json').write_text(json.dumps({
                'version': 1,
                'dependencies': {
                    'net10.0': {
                        'Newtonsoft.Json': {'resolved': '13.0.3', 'dependencies': {'system.runtime': '4.3.0'}},
                        'System.Runtime': {'resolved': '4.3.0', 'dependencies': {}},
                    },
                },
            }), encoding='utf-8')
            (root / 'requirements.txt').write_text('  git+https://example.com/repo.git\n', encoding='utf-8')
            (root / 'pyproject.toml').write_text(
                '[tool.poetry.dependencies]\npython = "^3.12"\nMy_Pkg = "^1.0"\n', encoding='utf-8',
            )
            (root / 'pom.xml').write_text(
                '<project><artifactId>demo</artifactId><build><sourceDirectory>.</sourceDirectory></build></project>',
                encoding='utf-8',
            )
            (root / 'App.java').write_text('class App {}', encoding='utf-8')
            (root / 'Demo.csproj').write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><EnableDefaultCompileItems>False</EnableDefaultCompileItems></PropertyGroup>'
                '<ItemGroup><Compile Include="*.cs"/></ItemGroup></Project>',
                encoding='utf-8',
            )
            (root / 'CMakeLists.txt').write_text(
                'add_library(core STATIC core.c)\nadd_executable(app main.c)\n'
                'target_link_libraries(app PRIVATE core $<BUILD_INTERFACE:extra>)\n',
                encoding='utf-8',
            )
            (root / 'core.c').write_text('int f(void){return 1;}', encoding='utf-8')
            (root / 'main.c').write_text('int main(void){return 0;}', encoding='utf-8')
            graph = repo_analyze(root)
            diags = {d.code for d in graph.diagnostics}
            self.assertNotIn('LOCK_EDGE_UNRESOLVED', diags)
            self.assertIn('REQUIREMENT_UNRESOLVED', diags)
            self.assertIn('COMPILE_ITEM_UNEVALUATED', diags)
            self.assertNotIn('FILE_NOT_FOUND', diags)
            dep_names = {n.get('name') for n in graph.nodes.values() if n.get('kind') == 'dependency'}
            self.assertIn('my-pkg', dep_names)
            self.assertNotIn('git', dep_names)
            maven_edges = [e for e in graph.edges if e.source == 'target:pom.xml#demo' and e.kind == 'source-candidate']
            self.assertEqual([e.target for e in maven_edges], ['file:App.java'])
            cmake_links = [e for e in graph.edges if e.source == 'target:CMakeLists.txt#app' and e.kind == 'links']
            self.assertEqual([e.target for e in cmake_links], ['target:CMakeLists.txt#core'])

    def test_cxx_port_and_build_context_underscore_defines(self):
        defs = project_definitions(['_GNU_SOURCE', '_POSIX_C_SOURCE=200809L', '_CRT_SECURE_NO_WARNINGS', 'VER="1.0"'])
        self.assertEqual(defs['_GNU_SOURCE'], '1')
        self.assertEqual(defs['_POSIX_C_SOURCE'], '200809L')
        self.assertIsNotNone(VOID_POINTER.fullmatch('const void * const'))
        self.assertIsNotNone(VOID_POINTER.fullmatch('volatile void *restrict'))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'a.c').write_text('int f(void) { return 0; }\n', encoding='utf-8')
            (root / 'compile_commands.json').write_text(json.dumps([
                {'directory': str(root), 'file': 'a.c',
                 'arguments': ['clang', '-std=c17', '-D_GNU_SOURCE', '-D_POSIX_C_SOURCE=200809L', '-c', 'a.c']},
            ]), encoding='utf-8')
            ctx = build_context.load(root, 'a.c')
            self.assertIn('_GNU_SOURCE', ctx.defines)

    def test_inventory_roles_and_benchmark_case_collision(self):
        self.assertEqual(inv_role(Path('script/gen.py'), None), 'build-utility')
        self.assertEqual(inv_role(Path('build.py'), None), 'build-utility')
        self.assertEqual(inv_role(Path('fuzz/f.c'), None), 'build-utility')
        bench_dir = str(Path(__file__).resolve().parents[1] / 'benchmarks' / 'real_codebases')
        sys.path.insert(0, bench_dir)
        try:
            import benchmark as bench_mod
        finally:
            sys.path.remove(bench_dir)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'bad.zip'
            with ZipFile(archive, 'w') as zf:
                zf.writestr('repo/Sub/a.txt', b'1')
                zf.writestr('repo/sub/b.txt', b'2')
            with self.assertRaisesRegex(ValueError, 'case-colliding'):
                bench_mod.materialize(archive, root / 'out')

    def test_csharp_negation_chained_cmp_bom_and_optimizer(self):
        src = 'using System; class P { static void Main() { long _9223372036854775808 = 5L; Console.WriteLine(-_9223372036854775808); } }'
        py = translate_csharp(src, 'python')
        self.assertIn('v__9223372036854775808', py)
        self.assertNotIn('-9223372036854775808', py)
        with self.assertRaisesRegex(Unsupported, 'chained comparisons'):
            CSharpParser('class P { static void Main() { bool b = 1 < 2 < 3; } }').program()
        cli_py = 'import argparse\np = argparse.ArgumentParser()\np.add_argument("--flag", action="store_true")\na = p.parse_args()\nif a.flag:\n    print(1)\n'
        parsed = RichParser(cli_py).program()
        ir = TypedIR({'entry': parsed}, 'entry')
        optimize_typed(ir)
        cs_code = RichEmit('csharp').render(ir)
        self.assertIn('new System.Text.UTF8Encoding(false)', cs_code)
        self.assertNotIn('System.Text.Encoding.UTF8;', cs_code)

    def test_pyo3_tab_staticmethod_and_isqrt_msrv(self):
        src = (
            'from math import isqrt\n'
            'class Math:\n'
            '\t@staticmethod\n'
            '\tdef root(n: int) -> int:\n'
            '\t\tif n == -9223372036854775808:\n'
            '\t\t\treturn 0\n'
            '\t\treturn isqrt(n)\n'
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mod.py'
            path.write_text(src, encoding='utf-8')
            files = pyo3_generate(path, ['Math.root'])
        ast.parse(files['mod.py'].decode('utf-8'))
        self.assertIn('rust-version = "1.84"', files['Cargo.toml'].decode('utf-8'))
        self.assertIn('i64::MIN', files['src/lib.rs'].decode('utf-8'))


class PhaseBToDTests(unittest.TestCase):
    def test_cli_help_version_and_packaging_no_rich_collision(self):
        pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text(encoding='utf-8'))
        self.assertNotIn('rich', pyproject['tool']['setuptools']['py-modules'])
        self.assertIn('universal_migrator.frameworks', pyproject['tool']['setuptools']['packages'])
        self.assertIn('pygments>=2.17', pyproject['project']['dependencies'])
        with TemporaryDirectory() as tmp:
            big = Path(tmp) / 'big.json'
            big.write_text('{"a": 1}', encoding='utf-8')
            with self.assertRaises(Unsupported):
                load_manifest(big, limit=2)
        run = subprocess.run([sys.executable, 'migrator.py', '--version'], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0)
        self.assertIn(pyproject['project']['version'], run.stdout)
        help_run = subprocess.run([sys.executable, 'migrator.py', '--help'], capture_output=True, text=True, timeout=15)
        for sub in ('repository', 'sign-cert', 'verify-cert', 'strangle', 'prove', 'verify-proof'):
            self.assertIn(sub, help_run.stdout)
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.py'
            src.write_text('x = 1\n', encoding='utf-8')
            with self.assertRaises(SystemExit) as ctx:
                migrator.main([str(src), str(Path(tmp) / 'out.c'), '--from', 'python', '--to', 'c', '--cython-script'])
            self.assertEqual(ctx.exception.code, 2)

    def test_framework_catalog_budget_and_malformed_vcpkg(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            vcpkg = root / 'vcpkg.json'
            vcpkg.write_text('{"dependencies": [123]}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'invalid vcpkg'):
                list(fw_declarations(vcpkg))
            (root / 'a.txt').write_text('x', encoding='utf-8')
            (root / 'b.txt').write_text('y', encoding='utf-8')
            with self.assertRaises(FrameworkBudgetError):
                fw_inventory(root, max_files=1)

    def test_rust_lexer_strings_comments_attributes_and_let_binding(self):
        src = '''
#[cfg(test)]
mod tests {
    /* nested /* block */ comment */
    fn helper<'a>(s: &'a str) -> &'a str {
        let _ = "unbalanced } {{{";
        let _ = r#"raw } string"#;
        let _ = b'{';
        s
    }
}
pub fn clamp_abs(x: i32, y: i32) -> i32 {
    let a: i32 = (x.wrapping_add(1i32)).min(y.wrapping_add(2i32));
    a.wrapping_abs()
}
'''
        profile = core.SemanticProfile('rust', rust_overflow_checks=False, rust_panic='abort')
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lib.rs'
            path.write_text(src, encoding='utf-8')
            fns = rust_frontend.extract(path, profile, ['clamp_abs'], allow_uncompiled=True)
        self.assertEqual(len(fns), 1)
        self.assertEqual(fns[0].name, 'clamp_abs')
        self.assertEqual(core.evaluate(fns[0], {'x': -10, 'y': 5}), 9)

    def test_catalog_builtins_and_operation_lowering(self):
        u32 = core.IntegerType(32, False)
        i32 = core.IntegerType(32, True)
        prof = core.SemanticProfile('c')
        span = core.Span('a.c', 0, 1)
        pop = library.rewrite('__builtin_popcount', (core.Expr('literal', u32, value=0b10110),), i32, prof, span, compiler_builtin=True)
        self.assertEqual(pop.value, 3)
        clz = library.rewrite('__builtin_clz', (core.Expr('literal', u32, value=8),), i32, prof, span, compiler_builtin=True)
        self.assertEqual(clz.value, 28)
        ctz = library.rewrite('__builtin_ctz', (core.Expr('literal', u32, value=8),), i32, prof, span, compiler_builtin=True)
        self.assertEqual(ctz.value, 3)
        bswap = library.rewrite('__builtin_bswap32', (core.Expr('literal', u32, value=0x12345678),), u32, prof, span, compiler_builtin=True)
        self.assertEqual(bswap.value, 0x78563412)
        lowered = library.catalog_lower_operation('c', 'cpp', 'strlen', {'s': 'buf'})
        self.assertEqual(lowered['operation'], 'c_memory.cstr_len')
        self.assertIn('std::strlen(buf)', lowered['target_expression'])

    def test_repository_generate_library_target_without_main(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            out = Path(tmp) / 'generated'
            (root / 'src' / 'mylib').mkdir(parents=True)
            (root / 'src' / 'mylib' / '__init__.py').write_text('', encoding='utf-8')
            (root / 'src' / 'mylib' / 'math_ops.py').write_text(
                'def double(x: int) -> int:\n    return x * 2\n', encoding='utf-8',
            )
            generate_console(root, 'module:mylib.math_ops', out, 'rust')
            self.assertTrue((out / 'Cargo.toml').is_file())
            rs_files = list(out.rglob('*.rs'))
            self.assertTrue(rs_files)
            self.assertIn('math_ops_double(mut v_x: i64) -> i64', rs_files[0].read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
