"""Ed25519 evidence and artifact checks through the CLI."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.certificate import sign, verify
from universal_migrator.io import json_bytes
from migrator import main
from compiler_pipeline.native.verify_program import main as proof_main

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None


@unittest.skipUnless(Ed25519PrivateKey, 'Ed25519 certificate extra unavailable')
class CertificateTests(unittest.TestCase):
    def test_bounded_proof_binds_signed_sources_and_replays(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = Ed25519PrivateKey.generate()
            original_path = root / 'original.py'
            migrated_path = root / 'migrated.c'
            original_path.write_bytes(b'def f(x: int) -> int:\r\n    return x + 1\r\n')
            migrated_source = b'#include <stdint.h>\nint64_t g(int64_t x) { return 1LL + x; }\n'
            migrated_path.write_bytes(migrated_source)
            proof_file = root / 'proof.json'
            self.assertEqual(proof_main(['prove', str(original_path), str(migrated_path), '--left-lang', 'python',
                                         '--right-lang', 'c', '--left-fn', 'f', '--right-fn', 'g',
                                         '--domains', '{"x": [-2, 2]}', '--output', str(proof_file)]), 0)
            finite = json.loads(proof_file.read_text(encoding='utf-8'))
            names = ['original.py', 'migrated.c', 'proof.json']
            claim = {'status': 'bounded', 'bound': 5, 'evidence': 'Checked scalar IR',
                     'finite_proof': {'certificate': 'proof.json', 'left_source': 'original.py',
                                      'right_source': 'migrated.c'}}
            evidence = {'semantic_digest': 'a' * 64, 'provenance_digest': 'b' * 64,
                        'toolchains': {'python': '3.13'}, 'functions': {'g': claim}}
            certificate = sign(evidence, root, names, key)
            self.assertEqual(verify(certificate, root, key.public_key()), certificate['statement'])
            with self.assertRaisesRegex(ValueError, 'must be signed artifacts'):
                sign(evidence, root, names[1:], key)
            migrated_path.write_bytes(b'int64_t g(int64_t x) { return x; }\n')
            with self.assertRaisesRegex(ValueError, 'right source mismatch'):
                sign(evidence, root, names, key)
            migrated_path.write_bytes(migrated_source)
            proof_file.write_bytes(json_bytes({**finite, 'outcome_sha256': '0' * 64}))
            with self.assertRaisesRegex(ValueError, 'replay failed'):
                sign(evidence, root, names, key)

    def test_cli_checks_key_and_artifact(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = Ed25519PrivateKey.generate()
            private, public, wrong = (root / name for name in ('private.pem', 'public.pem', 'wrong.pem'))
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
            for public_key, path in ((key.public_key(), public), (Ed25519PrivateKey.generate().public_key(), wrong)):
                path.write_bytes(public_key.public_bytes(serialization.Encoding.PEM,
                                                         serialization.PublicFormat.SubjectPublicKeyInfo))
            output = root / 'certificate.json'
            artifact = root / 'generated.c'
            artifact.write_bytes(b'int answer(void) { return 42; }\n')
            manifest = root / 'manifest.json'
            manifest.write_bytes(json_bytes({
                'artifacts': [artifact.name],
                'evidence': {
                    'semantic_digest': 'a' * 64,
                    'provenance_digest': 'b' * 64,
                    'functions': {'answer': {'status': 'tested-only', 'evidence': 'One CLI observation'}},
                    'toolchains': {'clang': '18.1.8'},
                },
            }))
            self.assertEqual(main(['sign-cert', str(manifest), str(root), str(output), '--key', str(private)]), 0)
            command = ['verify-cert', str(output), str(root), '--key']
            self.assertEqual(main([*command, str(public)]), 0)
            self.assertEqual(main([*command, str(wrong)]), 2)
            artifact.write_bytes(b'int answer(void) { return 43; }\n')
            self.assertEqual(main([*command, str(public)]), 2)
