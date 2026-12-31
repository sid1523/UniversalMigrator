"""Repository suite dispatch, isolation arguments and optional Docker smoke run."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from migrator import main
from repository_engine import suite
from repository_engine.trusted_tools import OutputLimitExceeded, stream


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
            outputs = iter((b'ok\n', b'different\n'))

            def emit(command, *, consume, **kwargs):
                consume(0, b'x' * 4000)
                consume(0, next(outputs))
                return 0

            with patch('repository_engine.suite.stream', side_effect=emit) as run:
                self.assertEqual(main(args), 1)
            for root, call in zip((original, target), run.call_args_list, strict=True):
                command = call.args[0]
                self.assertEqual(command[command.index('--network') + 1], 'none')
                self.assertIn(f'type=bind,source={root.resolve()},target=/checkout,readonly,bind-recursive=disabled', command)
                self.assertIn('--no-healthcheck', command)
                self.assertIn('--read-only', command)
                self.assertIn('core=0:0', command)
                self.assertIn('nofile=1024:1024', command)
                self.assertEqual(command[command.index('--log-driver') + 1], 'none')
                self.assertEqual(command[-2:], ['python', 'test_example.py'])
            self.assertNotEqual(run.call_args_list[0].args[0][3], run.call_args_list[1].args[0][3])
            report = json.loads(output.read_text(encoding='utf-8'))
            self.assertFalse(report['matched'])
            self.assertEqual(report['cases'][0]['original']['exit_code'], 0)
            self.assertEqual(report['cases'][0]['original']['stdout'], {
                'size': 4003, 'sha256': hashlib.sha256(b'x' * 4000 + b'ok\n').hexdigest()})

    def test_equal_failures_cannot_pass(self):
        with TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            with patch('repository_engine.suite.stream', return_value=1):
                self.assertEqual(main(['repository', 'verify-suite', *map(str, paths), '--image', 'umig-ci']), 1)

    def test_streams_are_drained_concurrently_and_share_a_budget(self):
        command = [sys.executable, '-c', 'import sys; sys.stderr.buffer.write(b"y"*200000); sys.stdout.buffer.write(b"x"*200000)']
        results = [bytearray(), bytearray()]
        def consume(index, data):
            results[index].extend(data)
        self.assertEqual(stream(command, timeout=10, max_output=400000, consume=consume), 0)
        self.assertEqual(results, [b'x' * 200000, b'y' * 200000])
        with self.assertRaises(OutputLimitExceeded):
            stream(command, timeout=10, max_output=399999, consume=consume)

    def test_invalid_limits_never_launch(self):
        with patch.object(subprocess, 'Popen') as launch:
            for timeout, limit in [(0, 1), (float('inf'), 1), (1, 0), (1, float('nan'))]:
                with self.assertRaises(ValueError):
                    stream(['unused'], timeout=timeout, max_output=limit, consume=None)
            launch.assert_not_called()

    def test_host_limit_or_timeout_removes_the_named_container(self):
        for error, expected in [(OutputLimitExceeded(), 'error'), (subprocess.TimeoutExpired('docker', 5), 'timeout')]:
            with patch.object(suite, 'stream', side_effect=error) as launch, patch.object(subprocess, 'run') as cleanup:
                result = suite._run(Path.cwd(), 'umig-ci', ['true'], 5)
                self.assertEqual(result['status'], expected)
                self.assertEqual(cleanup.call_args.args[0], ['docker', 'rm', '-f', launch.call_args.args[0][3]])

    def test_solution_without_project_is_discoverable(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / 'App.sln').touch()
            self.assertEqual(suite.discover_suite_commands(directory)['candidates'][0]['manifest'], 'App.sln')

    def test_interrupt_cleans_up_and_propagates(self):
        with patch.object(suite, 'stream', side_effect=KeyboardInterrupt), patch.object(subprocess, 'run') as cleanup:
            with self.assertRaises(KeyboardInterrupt):
                suite._run(Path.cwd(), 'umig-ci', ['true'], 5)
            cleanup.assert_called_once()

    def test_filesystem_root_rejected_before_launch(self):
        with patch.object(suite, 'stream') as launch, self.assertRaisesRegex(ValueError, 'filesystem root'):
            suite.verify(Path.cwd().anchor, Path.cwd(), 'umig-ci', {})
        launch.assert_not_called()

    def test_manifest_is_validated_before_launch(self):
        with TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            manifest = paths[2]
            definition = json.loads(manifest.read_text(encoding='utf-8'))
            definition['cases'].append({'id': 'bad', 'original': 'python -m unittest', 'target': ['python']})
            manifest.write_text(json.dumps(definition), encoding='utf-8')
            with patch('repository_engine.suite.stream') as run:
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
