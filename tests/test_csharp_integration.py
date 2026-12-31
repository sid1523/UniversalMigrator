"""Integration checks for C# source, target, discovery, and .NET scaffolding."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from universal_migrator.legacy.discover import migrate_discovered
from migrator import translate_legacy as translate
from universal_migrator.legacy.project import migrate_project
from universal_migrator.legacy.workspace import migrate_workspace_data


CS_SOURCE = '''using System;
public static class Program {
    private static long half(long n) { return n / 2L; }
    public static void Main(string[] args) {
        long value = half(9L);
        Console.WriteLine(value);
    }
}
'''


class CSharpIntegrationTests(unittest.TestCase):
    def test_csharp_source_and_python_target(self):
        generated = translate(CS_SOURCE, 'csharp', 'python')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(generated, '<generated-python>', 'exec'), {'__name__': '__main__'})
        self.assertEqual(output.getvalue(), '4\n')

    def test_python_source_to_csharp_target(self):
        source = 'def half(n: int) -> int:\n    return n // 2\nprint(half(9))\n'
        generated = translate(source, 'python', 'csharp')
        self.assertIn('public static void Main(string[] args)', generated)
        self.assertIn('Console.WriteLine(f_5_entry_half(9L));', generated)
        self.assertIn('private static long fldiv(long a, long b)', generated)

    def test_cli_writes_csharp_from_python(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / 'Program.cs'
            result = subprocess.run(
                [sys.executable, str(root / 'migrator.py'),
                 str(root / 'examples' / 'csharp_project' / 'main.py'), str(output),
                 '--legacy-portable', '--from', 'python', '--to', 'csharp'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('public static class Program', output.read_text(encoding='utf-8'))

            project_output = Path(td) / 'generated-dotnet'
            project = subprocess.run(
                [sys.executable, str(root / 'migrator.py'),
                 str(root / 'examples' / 'csharp_project' / 'project.json'), str(project_output),
                 '--legacy-portable', '--from', 'python', '--to', 'csharp', '--project'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(project.returncode, 0, project.stderr)
            self.assertTrue((project_output / 'UniversalMigrator.csproj').is_file())

    def test_project_mode_writes_dotnet_project(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = Path(__file__).resolve().parents[1] / 'examples' / 'csharp_project' / 'project.json'
            out = root / 'generated'
            report = migrate_project(manifest, out, 'csharp')
            self.assertEqual(report['output'], 'Program.cs')
            self.assertTrue((out / 'Program.cs').is_file())
            project = ET.parse(out / 'UniversalMigrator.csproj').getroot()
            self.assertEqual(project.findtext('.//TargetFramework'), 'net10.0')
            self.assertIn('dotnet run --project UniversalMigrator.csproj', report['build'])
            self.assertIn('private static long fldiv', (out / 'Program.cs').read_text(encoding='utf-8'))

    def test_csharp_workspace_and_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source_root = root / 'src'
            source_root.mkdir()
            (source_root / 'Program.cs').write_text(CS_SOURCE, encoding='utf-8')
            data = {'entry': 'app', 'modules': {'app': {'path': 'Program.cs', 'language': 'csharp'}}}
            out = root / 'workspace-out'
            migrate_workspace_data(source_root, data, out, 'python', 'csharp')
            self.assertTrue((out / 'main.py').is_file())

            discovered = root / 'discovered-out'
            report = migrate_discovered(source_root, discovered, 'csharp', 'csharp')
            self.assertEqual(report['output'], 'Program.cs')
            self.assertTrue((discovered / 'UniversalMigrator.csproj').is_file())
            self.assertTrue((discovered / 'discovered-workspace.json').is_file())


if __name__ == '__main__':
    unittest.main()
