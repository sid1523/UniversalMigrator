"""Exercise the newly integrated modes through their public CLI."""

from hashlib import sha256
import json
from pathlib import Path
import os
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.native.build_context import load as load_context
from compiler_pipeline.native.semantic_core import SemanticError
from test_migrator import available, execute


CLI = Path(__file__).resolve().parents[1] / 'migrator.py'
RUST_PROFILE = {'language': 'rust', 'rust_overflow_checks': True, 'rust_panic': 'unwind'}
RUST_SOURCE = '''pub fn increment(value: u32) -> u32 { value.wrapping_add(1u32) }
pub fn twice(value: u32) -> u32 { increment(increment(value)) }
'''


class NativeCliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root / 'manifest.json'
        self.output = self.root / 'output'

    def command(self, *args):
        return subprocess.run([sys.executable, str(CLI), *map(str, args)], cwd=self.root,
                              capture_output=True, encoding='utf-8', timeout=40)

    def native(self, command, config, *options):
        self.manifest.write_text(json.dumps(config), encoding='utf-8')
        root = [self.root] if command in ('scalar', 'flow') else []
        return self.command('native', command, *root, self.manifest, self.output, *options)

    def read_report(self):
        return json.loads((self.output / 'migration-report.json').read_text(encoding='utf-8'))

    def project(self, functions, target=RUST_PROFILE):
        (self.root / 'source.rs').write_text(RUST_SOURCE, encoding='utf-8')
        return {'target_profile': target,
                'selections': [{'file': 'source.rs', 'functions': functions, 'source_profile': RUST_PROFILE}]}

    def test_scalar_checks_rust_source_and_generated_library(self):
        if not available('rust'):
            self.skipTest('rustc unavailable')
        result = self.native('scalar', self.project(['increment']), '--trusted', '--compile')
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        report = self.read_report()
        self.assertEqual(report['status'], 'COMPILE_CHECK_PASSED')
        self.assertEqual(report['semantic_status'], 'LOWERED_DEFINED_SCALAR_OPERATIONS')
        for name, digest in report['files'].items():
            self.assertEqual(sha256((self.output / name).read_bytes()).hexdigest(), digest)
        self.assertIn('wrapping_add', (self.output / 'src/unit_0000.rs').read_text(encoding='utf-8'))

    def test_flow_projects_preserve_linked_calls(self):
        config = self.project(['increment', 'twice'], {'language': 'c', 'signed_wrap': True})
        result = self.native('flow', config, '--trusted', '--allow-uncompiled-rust')
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        report = self.read_report()
        self.assertEqual(report['semantic_status'], 'MODEL_ONLY_UNCOMPILED_SOURCE')
        self.assertEqual(report['call_graph'], {'increment': [], 'twice': ['increment']})
        self.assertIn('-fwrapv', (self.output / 'CMakeLists.txt').read_text(encoding='utf-8'))
        if available('c'):
            code = (self.output / 'src/migrated.c').read_text(encoding='utf-8')
            self.assertEqual(execute('c', code + '\nint main(void) { return twice(UINT32_MAX) != 1; }'), '')

    def test_project_validation_happens_before_output(self):
        config = self.project(['increment'])
        result = self.native('flow', config)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)['code'], 'TRUST_REQUIRED')
        self.assertFalse(self.output.exists())
        config['selections'][0]['compile_database'] = 'compile_commands.json'
        result = self.native('flow', config, '--trusted')
        self.assertEqual(json.loads(result.stderr)['code'], 'SELECTION_INVALID')
        self.assertFalse(self.output.exists())
        self.manifest.write_text('{"selections":[],"selections":[]}', encoding='utf-8')
        result = self.command('native', 'scalar', self.root, self.manifest, self.output, '--trusted')
        self.assertIn('duplicate manifest key', result.stderr)
        self.assertFalse(self.output.exists())

    def test_explicit_ffi_contract_and_no_overwrite(self):
        config = {'source_language': 'c', 'target_language': 'rust', 'abi_confirmed': 'true',
                  'no_unwind': True, 'exports': [{'symbol': 'increment', 'returns': 'u32', 'parameters': ['u32']}]}
        rejected = self.native('ffi', config)
        self.assertEqual(json.loads(rejected.stderr)['code'], 'FFI_CONTRACT_REQUIRED')
        self.assertFalse(self.output.exists())

        config['abi_confirmed'] = True
        result = self.native('ffi', config)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('pub fn increment(a0: u32) -> u32', (self.output / 'bindings.rs').read_text(encoding='utf-8'))
        original = {p.name: p.read_bytes() for p in self.output.iterdir()}
        config['exports'][0]['symbol'] = 'changed'
        self.assertEqual(self.native('ffi', config).returncode, 2)
        self.assertEqual(original, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_layout_numeric_and_ownership_commands(self):
        self.output = self.root / 'layout'
        result = self.native('layout', {'record': {'name': 'Packet', 'fields': [{'name': 'value', 'type': 'u32'}]},
                                       'target_profile': RUST_PROFILE})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('#[repr(C)]', (self.output / 'record.rs').read_text(encoding='utf-8'))

        self.output = self.root / 'numeric'
        result = self.native('numeric', {'name': 'load_value', 'kind': 'atomic', 'target_profile': RUST_PROFILE,
                                        'contract': {'width': 32, 'operation': 'load', 'ordering': 'acquire',
                                                     'lifetime_and_aliasing_confirmed': True,
                                                     'platform_atomic_support_confirmed': True}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Ordering::Acquire', (self.output / 'operation.rs').read_text(encoding='utf-8'))

        self.output = self.root / 'ownership'
        result = self.native('ownership', {'entry': 'start', 'blocks': [{'name': 'start', 'events': [
            {'op': 'alloc', 'dest': 'p', 'site': 'allocation', 'family': 'malloc'}]}]})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read_report()['status'], 'MANUAL_REVIEW_REQUIRED')

    def test_read_only_compile_database_parses_host_quoting(self):
        source = self.root / 'source with spaces.c'
        source.touch()
        compiler = 'clang.exe' if os.name == 'nt' else 'clang'
        argv = [str(self.root / 'compiler dir' / compiler), '-std=c17', '-O2', '-c', source.name, '-o', 'source.o']
        command = subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)
        database = self.root / 'compile_commands.json'
        row = {'file': source.name, 'directory': str(self.root), 'command': command}
        database.write_text(json.dumps([row]), encoding='utf-8-sig')
        self.assertEqual(load_context(self.root, source.name).flags, ('-O2',))
        row['arguments'] = [*argv, '-unknown-option']
        database.write_text(json.dumps([row]), encoding='utf-8')
        with self.assertRaisesRegex(SemanticError, 'COMPILE_FLAG_UNSUPPORTED'):
            load_context(self.root, source.name)

    def test_csharp_task_mode(self):
        source = '''using System;
using System.Threading;
using System.Threading.Tasks;
class Program {
    static async Task<int> Adjust(int value) {
        using var cancellation = new CancellationTokenSource();
        await Task.Delay(0, cancellation.Token);
        return value + 1;
    }
    static async Task<int> Main() {
        int result = await Adjust(41);
        Console.WriteLine($"value={result}");
        return 0;
    }
}'''
        path = self.root / 'Program.cs'
        path.write_text(source, encoding='utf-8')
        result = self.command(path, self.output, '--from', 'csharp', '--to', 'python', '--csharp-tasks', '--legacy-portable')
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = execute('csharp', source) if available('csharp') else 'value=42\n'
        self.assertEqual(execute('python', self.output.read_text(encoding='utf-8')), expected)
