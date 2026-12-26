"""Round 9 regression tests for previously accepted invalid inputs and outputs."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.frameworks.catalog import inventory
from universal_migrator.frameworks.dynamic_web import lower_dynamic
from universal_migrator.frameworks.web import lower_web
from universal_migrator.io import parse_manifest, json_bytes
from universal_migrator.legacy.portable_regex import compile_fullmatch
from universal_migrator.frameworks.migration import batch, recognize


class StabilizationTests(unittest.TestCase):
    def test_manifest_nonfinite_numbers_and_excess_nesting(self):
        for token in ('NaN', 'Infinity', '-Infinity', '1e999', '-1e999'):
            with self.subTest(token=token), self.assertRaises(Unsupported):
                parse_manifest('{"x":[' + token + ']}')
        with self.assertRaises(Unsupported):
            parse_manifest('[' * 1500 + '0' + ']' * 1500)
        with self.assertRaises(ValueError):
            json_bytes({'x': float('nan')})
        self.assertEqual(parse_manifest('{"x":1.25,"y":null}'), {'x':1.25,'y':None})

    def test_inventory_is_atomic_per_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p/'requirements.txt').write_text('numpy\n')
            (p/'vcpkg.json').write_text('{"dependencies":["zlib",{"name":[]}]}')
            (p/'Cargo.toml').write_text('[dependencies]\ntokio="1"\nserde={package=3}\n')
            (p/'pyproject.toml').write_text('[project]\ndependencies=["flask", 7]\n')
            (p/'sub').mkdir()
            (p/'sub'/'vcpkg.json').write_text('{"dependencies":["openssl"],"dependencies":["zlib"]}')
            report=inventory(p)
            self.assertEqual([x['framework'] for x in report['evidence']], ['numpy'])
            self.assertEqual(len(report['parse_errors']),4)
            self.assertEqual(report, inventory(p))
            (p/'vcpkg.json').write_text('{"dependencies":["zlib",{"name":"openssl"}]}')
            (p/'Cargo.toml').write_text('[dependencies]\ntokio="1"\nserde={package="serde_json",version="1"}\n')
            (p/'pyproject.toml').write_text('[project]\ndependencies=["flask"]\n')
            report=inventory(p)
            self.assertEqual({x['framework'] for x in report['evidence']},{'numpy','zlib','openssl','tokio','serde','flask'})
            self.assertEqual(len(report['parse_errors']),1)

    def test_inventory_rejects_wrong_container_shapes(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            for text in ('[project]\ndependencies="numpy"\n', '[project.optional-dependencies]\nfoo="numpy"\n', '[tool.poetry]\ndependencies=["numpy"]\n'):
                (p/'pyproject.toml').write_text(text)
                report=inventory(p)
                self.assertEqual(report['evidence'],[])
                self.assertEqual(len(report['parse_errors']),1)

    def test_regex_repetition_overflow_is_unsupported(self):
        for pattern in ('a{4294967296}', 'a{9999999999999999999999999999999999999}', 'a{65}'):
            with self.subTest(pattern=pattern), self.assertRaises(Unsupported):
                compile_fullmatch(pattern)
        self.assertTrue(compile_fullmatch('a{1,4}'))

    def test_deep_framework_expression_is_unsupported(self):
        with self.assertRaisesRegex(Unsupported, 'FRAMEWORK_API_UNSUPPORTED'):
            recognize('numpy', '+' * 5000 + '1', 'i32_vector')

    @staticmethod
    def static_source(value, path='/x'):
        return 'from fastapi import FastAPI\napp = FastAPI()\n@app.get('+repr(path)+')\ndef f():\n    return '+repr(value)+'\n'

    def test_jvm_payload_limit_preserves_valid_routes(self):
        # 15 full 4096-character items + one smaller string, JSON syntax included.
        v=['a'*4096]*15+['b'*4000]
        # adjust exactly to the constant-pool boundary
        v[-1]+='b'*(65534-len(json.dumps(v,separators=(',',':'))))
        self.assertEqual(len(json.dumps(v,separators=(',',':'))),65534)
        s=self.static_source(v)
        self.assertIn('src/main/java/migration/Application.java',lower_web('fastapi','spring',s))
        v[-1]+='b'
        s=self.static_source(v)
        with self.assertRaisesRegex(Unsupported,'JVM string constant'):
            lower_web('fastapi','spring',s)
        # No change to supported Python output.
        self.assertIn('app.py',lower_web('fastapi','fastapi',s))

    def test_jvm_path_limit_and_atomic_batch(self):
        static=self.static_source(1,'/'+'x'*65535)
        dynamic='from fastapi import FastAPI\napp = FastAPI()\n@app.get('+repr('/'+'x'*65535+'/{value}')+')\ndef f(value: str):\n    return {"message":value}\n'
        for src,lower in ((static,lower_web),(dynamic,lower_dynamic)):
            with self.assertRaisesRegex(Unsupported,'JVM string constant'):
                lower('fastapi','spring',src)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); (p/'source.py').write_text(static)
            (p/'jobs.json').write_text(json.dumps({'jobs':[{'id':'bad','mode':'web','source':'source.py','source_framework':'fastapi','target_framework':'spring'}]}))
            with self.assertRaisesRegex(Unsupported,'job bad'):
                batch(p/'jobs.json')
            self.assertEqual(sorted(x.name for x in p.iterdir()),['jobs.json','source.py'])

    @unittest.skipUnless(shutil.which('javac'), 'JDK required')
    def test_jvm_limit_confirmed_by_real_compiler(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'Boundary.java'
            for n in (65534,65535,65536):
                src.write_text('class Boundary { static String s = "'+'a'*n+'"; }')
                result=subprocess.run(['javac',str(src)],capture_output=True,timeout=15)
                self.assertEqual(result.returncode==0,n==65534,result.stderr.decode(errors='replace')[:160])
