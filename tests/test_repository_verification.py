import json
import os
from pathlib import Path
import stat
import sys
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from repository_engine.verification import capture,compare,tree_snapshot,SCHEMA

class ObservationTests(unittest.TestCase):
    def test_independent_execution_observations_and_regression(self):
        # Only this authored fixture is executed; the production comparator never runs commands.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); payload=root/'input'; payload.write_bytes(b'7')
            def run(name,script):
                work=root/name; work.mkdir(); (work/'old').write_text('delete'); before=tree_snapshot(work)
                proc=subprocess.run([sys.executable,'-I','-c',script],input=payload.read_bytes(),cwd=work,capture_output=True,timeout=5)
                out=root/(name+'.out'); err=root/(name+'.err'); out.write_bytes(proc.stdout); err.write_bytes(proc.stderr)
                return capture('7',payload,out,err,proc.returncode,before,tree_snapshot(work),return_value=work/'value',serialized={'value':work/'value'})
            source='import sys,pathlib; x=int(sys.stdin.read()); pathlib.Path("old").unlink(); pathlib.Path("value").write_text(str(x+1)); print(x+1); print("ok",file=sys.stderr)'
            same='from pathlib import Path; import sys; n=1+int(sys.stdin.read()); Path("old").unlink(); Path("value").write_text(str(n)); print(n); sys.stderr.write("ok\\n")'
            original={'schema':SCHEMA,'cases':[run('original',source)]}; target={'schema':SCHEMA,'cases':[run('target',same)]}
            r=compare(original,target,'pure-native'); self.assertTrue(r['all_observed_cases_match']); self.assertIsNone(r['success_category']); self.assertFalse(r['proof'])
            wrong={'schema':SCHEMA,'cases':[run('wrong',same.replace('1+int','2+int'))]}; r=compare(original,wrong,'partial'); self.assertFalse(r['all_observed_cases_match']); self.assertEqual(set(r['cases'][0]['differences']),{'stdout','filesystem_delta','return_value','serialized'})
            target['cases'][0]['exit_code']=-9; self.assertEqual(compare(original,target,'pure-native')['cases'][0]['status'],'abnormal_termination')
    def test_missing_and_bad_observations_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); f=root/'x'; f.write_bytes(b''); case=capture('a',f,f,f,0,{},{}); other=dict(case,case_id='b')
            a={'schema':SCHEMA,'cases':[case]}; b={'schema':SCHEMA,'cases':[other]}; self.assertFalse(compare(a,b,'ffi-assisted')['all_observed_cases_match'])
            with self.assertRaisesRegex(ValueError,'duplicate'): compare(a,{'schema':SCHEMA,'cases':[case,case]},'pure-native')
            with self.assertRaisesRegex(ValueError,'schema|suite'): compare(a,{'schema':SCHEMA,'cases':[]},'pure-native')
    def test_symlink_snapshot_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            observed, target = root / 'observed', root / 'target'
            observed.mkdir(); target.mkdir()
            (target / 'outside.txt').write_text('not part of the snapshot')
            link = observed / 'link'
            if os.name == 'nt':
                result = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)],
                                        capture_output=True, text=True)
                if result.returncode and 'access is denied' in result.stderr.casefold():
                    self.skipTest('host denied creating a Windows junction')
                result.check_returncode()
            else:
                link.symlink_to(target, target_is_directory=True)
            from repository_engine.engine import analyze
            self.assertNotIn('file:link/outside.txt', analyze(observed).nodes)
            with self.assertRaisesRegex(ValueError,'symlink or junction'): tree_snapshot(observed)

    def test_snapshot_rejects_junction_metadata_before_descending(self):
        from unittest.mock import patch
        from universal_migrator.io import WINDOWS_MOUNT_POINT
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link = root / 'link'
            link.mkdir()
            lstat = Path.lstat

            def report_junction(path):
                if path == link:
                    return SimpleNamespace(st_mode=stat.S_IFDIR,
                                           st_reparse_tag=WINDOWS_MOUNT_POINT)
                return lstat(path)

            with patch.object(Path, 'lstat', report_junction):
                with self.assertRaisesRegex(ValueError, 'junction'):
                    tree_snapshot(root)
    def test_observation_cli_roundtrip(self):
        from repository_engine.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); work=root/'work'; work.mkdir(); (root/'input').write_bytes(b'7'); (root/'out').write_bytes(b'8\n'); (root/'err').write_bytes(b'')
            self.assertEqual(main(['snapshot',str(work),str(root/'before.json')]),0); (work/'value').write_text('8'); self.assertEqual(main(['snapshot',str(work),str(root/'after.json')]),0)
            spec=[{'case_id':'a','input':'input','stdout':'out','stderr':'err','exit_code':0,'before':'before.json','after':'after.json','return_value':'work/value','serialized':{'value':'work/value'}}]; (root/'spec.json').write_text(json.dumps(spec))
            self.assertEqual(main(['observe',str(root/'spec.json'),str(root/'a.json')]),0); self.assertEqual(main(['observe',str(root/'spec.json'),str(root/'b.json')]),0)
            self.assertEqual(main(['verify',str(root/'a.json'),str(root/'b.json'),str(root/'result.json'),'--category','pure-native']),0)
            self.assertTrue(json.loads((root/'result.json').read_text())['all_observed_cases_match'])
