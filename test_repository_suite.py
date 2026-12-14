"""Repository suite dispatch, isolation arguments and optional Docker smoke run."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from migrator import main


def fixture(root):
    original, target = root / 'original', root / 'target'
    manifest, output = root / 'suite.json', root / 'evidence.json'
    for case in (original, target):
        case.mkdir()
        (case / 'test_example.py').write_text('from pathlib import Path\n'
                                              'Path("created").write_text("only in sandbox")\n'
                                              'print("passed")\n', encoding='utf-8')
    argv = ['python', 'test_example.py']
    manifest.write_text(json.dumps({'schema': 'repository-suite-v1', 'cases': [
        {'id': 'example', 'original': argv, 'target': argv},
    ]}), encoding='utf-8')
    return original, target, manifest, output


class SuiteTests(unittest.TestCase):
    def test_dispatch_checks_outputs_and_isolates_each_checkout(self):
        with TemporaryDirectory() as directory:
            original, target, manifest, output = fixture(Path(directory))
            args = ['repository', 'verify-suite', *map(str, (original, target, manifest, output)),
                    '--image', 'umig-ci']
            with patch('repository_engine.suite.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 0, b'ok\n', b''),
                    subprocess.CompletedProcess([], 0, b'different\n', b''),
            ]) as run:
                self.assertEqual(main(args), 1)
            for root, call in zip((original, target), run.call_args_list, strict=True):
                command = call.args[0]
                self.assertEqual(command[command.index('--network') + 1], 'none')
                self.assertIn(f'type=bind,source={root.resolve()},target=/checkout,readonly', command)
                self.assertIn('--read-only', command)
                self.assertEqual(command[-2:], ['python', 'test_example.py'])
            self.assertNotEqual(run.call_args_list[0].args[0][3], run.call_args_list[1].args[0][3])
            report = json.loads(output.read_text(encoding='utf-8'))
            self.assertFalse(report['matched'])
            self.assertEqual(report['cases'][0]['original']['exit_code'], 0)

    def test_equal_failures_cannot_pass(self):
        with TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            with patch('repository_engine.suite.subprocess.run',
                       return_value=subprocess.CompletedProcess([], 1, b'', b'failed')):
                self.assertEqual(main(['repository', 'verify-suite', *map(str, paths), '--image', 'umig-ci']), 1)

    def test_manifest_is_validated_before_launch(self):
        with TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            manifest = paths[2]
            definition = json.loads(manifest.read_text(encoding='utf-8'))
            definition['cases'].append({'id': 'bad', 'original': 'python -m unittest', 'target': ['python']})
            manifest.write_text(json.dumps(definition), encoding='utf-8')
            with patch('repository_engine.suite.subprocess.run') as run:
                self.assertEqual(main(['repository', 'verify-suite', *map(str, paths), '--image', 'umig-ci']), 2)
            run.assert_not_called()
            self.assertFalse(paths[3].exists())


if os.environ.get('UM_SUITE_DOCKER_IMAGE'):
    class DockerSmoke(unittest.TestCase):
        def test_real_offline_containers(self):
            with TemporaryDirectory() as directory:
                paths = fixture(Path(directory))
                self.assertEqual(main(['repository', 'verify-suite', *map(str, paths), '--image',
                                       os.environ['UM_SUITE_DOCKER_IMAGE']]), 0)
                for root in paths[:2]:
                    self.assertFalse((root / 'created').exists())
