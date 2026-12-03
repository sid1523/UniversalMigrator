"""Ed25519 evidence and artifact checks through the CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from migration_io import json_bytes
from migrator import main

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None


@unittest.skipUnless(Ed25519PrivateKey, 'Ed25519 certificate extra unavailable')
class CertificateTests(unittest.TestCase):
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
