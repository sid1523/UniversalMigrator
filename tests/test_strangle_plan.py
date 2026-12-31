"""Every step of a strangler plan names its own route and the suites that really exercise it."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_plan import build_strangle_plan, format_text

POM = ('<project><modelVersion>4.0.0</modelVersion>{parent}<groupId>g</groupId><artifactId>{name}</artifactId><version>1</version>'
       '{body}</project>')


def dependency(name, version='1', group='g'):
    return (f'<dependencies><dependency><groupId>{group}</groupId><artifactId>{name}</artifactId>'
            f'<version>{version}</version></dependency></dependencies>')


class StranglePlan(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')

    def maven(self, app_dependency, *, core_test=False):
        self.write({
            'pom.xml': POM.format(parent='', name='all', body='<packaging>pom</packaging><modules><module>core</module><module>app</module></modules>'),
            'core/pom.xml': POM.format(parent='', name='core', body=''),
            'app/pom.xml': POM.format(parent='', name='app', body=app_dependency),
            'core/src/main/java/x/Core.java': 'package x; public class Core {}',
            'app/src/main/java/x/App.java': 'package x; public class App {}',
            'app/src/test/java/x/AppTest.java': 'package x; public class AppTest {}',
            **({'core/src/test/java/x/CoreTest.java': 'package x; public class CoreTest {}'} if core_test else {}),
        })

    def steps(self, target):
        plan = build_strangle_plan(self.root, target_language=target)
        self.assertEqual(validate_against_schema(plan, 'strangle-plan-v1'), [])
        self.assertTrue(format_text(plan))
        return {step['targets'][0].rsplit('#', 1)[-1]: step for step in plan['steps']}

    def test_maven_modules_are_ordered_and_covered_through_dependents(self):
        for version in ('1', '${project.version}', ''):
            with self.subTest(version=version):
                self.maven(dependency('core', version, '${project.groupId}'))
                steps = self.steps('csharp')
                core, app = steps['core'], steps['app']
                self.assertLess(core['step'], app['step'])
                self.assertEqual(app['depends_on_steps'], [core['step']])
                self.assertEqual({s['suggested_route'] for s in steps.values()}, {'umig java-csharp'})
                self.assertEqual(app['verification_gate']['coverage'], 'direct')
                self.assertEqual(app['verification_gate']['commands'], [['mvn', '-o', '-pl', 'app', '-am', 'test']])
                self.assertEqual(core['verification_gate']['coverage'], 'through-dependents')
                self.assertEqual(core['verification_gate']['covering_steps'], [app['step']])
                self.assertIn('no tests of its own', core['verification_gate']['missing_requirements'][0])

    def test_a_published_version_is_not_the_module(self):
        self.maven(dependency('core', '0.9'))
        steps = self.steps('csharp')
        self.assertEqual(steps['app']['depends_on_steps'], [])
        self.assertEqual(steps['core']['verification_gate']['mode'], 'verification-unavailable')

    def test_own_tests_win_over_dependents(self):
        self.maven(dependency('core'), core_test=True)
        gate = self.steps('csharp')['core']['verification_gate']
        self.assertEqual((gate['coverage'], gate['commands']), ('direct', [['mvn', '-o', '-pl', 'core', '-am', 'test']]))

    def test_suite_propagates_through_an_untested_intermediate_module(self):
        self.maven(dependency('middle'))
        self.write({'middle/pom.xml': POM.format(parent='', name='middle', body=dependency('core'))})
        steps = self.steps('csharp')
        for module in ('middle', 'core'):
            gate = steps[module]['verification_gate']
            self.assertEqual(gate['covering_steps'], [steps['app']['step']])
            self.assertEqual(gate['coverage'], 'through-dependents')

    def test_unsupported_pair_has_no_route(self):
        self.maven(dependency('core'))
        for step in self.steps('rust').values():
            self.assertFalse(step['route_available'])
            self.assertIn('no incremental route from java to rust', step['suggested_route'])

    def test_every_planned_route_can_run(self):
        from compiler_pipeline.routes import FROZEN_LANGUAGES
        from universal_migrator.strangle_exec import _ROUTE_HANDLERS
        from universal_migrator.strangle_plan import _route_suggestion

        planned = {(s, t) for s in FROZEN_LANGUAGES for t in FROZEN_LANGUAGES if s != t and _route_suggestion(s, t)}
        # C++ to Rust goes one component at a time through `umig strangle`.
        self.assertEqual(planned - _ROUTE_HANDLERS.keys(), {('cpp', 'rust')})

    def test_a_suite_of_another_language_is_not_a_gate(self):
        self.write({
            'pyproject.toml': '[project]\nname = "p"\nversion = "1"\n',
            'p/__init__.py': 'def f():\n    return 1\n',
            'tests/test_p.py': 'def test_f():\n    pass\n',
            'native/CMakeLists.txt': 'cmake_minimum_required(VERSION 3.20)\nproject(n C)\nadd_library(n STATIC n.c)\n',
            'native/n.c': 'int n(void) { return 1; }\n',
        })
        native = self.steps('rust')['n']
        self.assertEqual(native['source_languages'], ['c'])
        self.assertIn('umig strangle', native['suggested_route'])
        self.assertEqual(native['verification_gate']['commands'], [])
        self.assertEqual(native['verification_gate']['coverage'], 'none')


if __name__ == '__main__':
    unittest.main()
