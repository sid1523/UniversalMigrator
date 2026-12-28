"""Tests for flagship evidence manifests and Ed25519 certificate helpers."""
from base64 import b64encode
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline import c_rust
from compiler_pipeline.certificate import SCHEMA, _artifact_hashes
from compiler_pipeline.flagship_cert import (
    build_flagship_manifest,
    main as cert_cli_main,
    manifest_from_c_rust_report,
    manifest_from_gate_report,
    manifest_from_route_report,
    sign_manifest,
    verify_certificate,
)
from universal_migrator.io import json_bytes
from migrator import main as umig_main

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None
    serialization = None


class _FakePrivateKey:
    def sign(self, data: bytes) -> bytes:
        return hashlib.sha256(b"sig:" + data).digest()


class FlagshipCertTests(unittest.TestCase):
    def test_manifest_validates_and_binds_artifacts(self):
        with TemporaryDirectory(prefix="umig-fcert-") as td:
            root = Path(td)
            (root / "codec.py").write_text("print('ok')\n", encoding="utf-8")
            (root / "expected.json").write_text('{"cases": []}\n', encoding="utf-8")

            codec_rep = {"cases": 334, "python_target": {"status": "tested-only", "matched": 334}}
            m1 = manifest_from_gate_report(
                "commons-codec", codec_rep, root, ["codec.py", "expected.json"], toolchains={"python": "3.13"}
            )
            self.assertEqual(m1["source_kind"], "cleanroom-core")
            self.assertEqual(m1["evidence"]["functions"]["commons-codec"]["status"], "tested-only")
            self.assertEqual(m1["artifacts"], ["codec.py", "expected.json"])

            m1_up = manifest_from_gate_report(
                "commons-codec",
                codec_rep,
                root,
                ["codec.py", "expected.json"],
                toolchains={"python": "3.13"},
                source_kind="upstream-repo",
            )
            self.assertEqual(m1_up["source_kind"], "upstream-repo")
            self.assertNotEqual(m1["evidence"]["provenance_digest"], m1_up["evidence"]["provenance_digest"])

            with self.assertRaisesRegex(ValueError, "invalid source_kind"):
                build_flagship_manifest(
                    "bad-kind",
                    functions={"f": {"status": "tested-only", "evidence": "ok"}},
                    artifact_root=root,
                    artifact_names=["codec.py"],
                    toolchains={"python": "3.13"},
                    source_kind="synthetic",
                )

            semver_rep = {
                "cases": 255,
                "targets": {
                    "cpp": {"status": "tested-only", "matched": 255},
                    "rust": {"status": "tested-only", "matched": 254},
                },
            }
            m2 = manifest_from_gate_report(
                "python-semver", semver_rep, root, ["codec.py"], toolchains={"g++": "12.1", "rustc": "1.97"}
            )
            self.assertEqual(m2["evidence"]["functions"]["python-semver:cpp"]["status"], "tested-only")
            self.assertEqual(m2["evidence"]["functions"]["python-semver:rust"]["status"], "unverified")

            before = _artifact_hashes(root, ["codec.py"])
            (root / "codec.py").write_text("print('tampered')\n", encoding="utf-8")
            after = _artifact_hashes(root, ["codec.py"])
            self.assertNotEqual(before["codec.py"], after["codec.py"])

            with self.assertRaisesRegex(ValueError, "verifiable proof payload"):
                build_flagship_manifest(
                    "bad",
                    functions={"f": {"status": "proved", "evidence": "no payload"}},
                    artifact_root=root,
                    artifact_names=["codec.py"],
                    toolchains={"python": "3.13"},
                )

            (root / "migrated.py").write_text("print(1)\n", encoding="utf-8")
            (root / "report.json").write_text('{"schema":"java-python-v1"}', encoding="utf-8")
            route_rep = {
                "schema": "java-python-v1",
                "status": "tested-only",
                "source_language": "java",
                "target_language": "python",
                "frontend": "javac 17 attributed AST",
                "files": ["migrated.py"],
                "traps": {},
            }
            m3 = manifest_from_route_report("demo-jp", route_rep, root, toolchains={"javac": "17"})
            self.assertEqual(m3["source_kind"], "multi-file-library")
            self.assertEqual(m3["evidence"]["functions"]["demo-jp"]["status"], "tested-only")
            self.assertEqual(m3["artifacts"], ["migrated.py", "report.json"])

    def test_sign_and_verify_envelope(self):
        with TemporaryDirectory(prefix="umig-fcert-") as td:
            root = Path(td)
            (root / "out.rs").write_text("pub fn add(a: i32, b: i32) -> i32 { a + b }\n", encoding="utf-8")
            manifest = build_flagship_manifest(
                "add",
                functions={"add": {"status": "tested-only", "evidence": "Matched fixture"}},
                artifact_root=root,
                artifact_names=["out.rs"],
                toolchains={"rustc": "1.97"},
            )
            fake_cert = sign_manifest(manifest, root, _FakePrivateKey())
            self.assertEqual(set(fake_cert), {"statement", "signature"})
            stmt = fake_cert["statement"]
            self.assertEqual(stmt["schema"], SCHEMA)
            self.assertEqual(
                stmt["artifact_digest"],
                hashlib.sha256(json_bytes(stmt["artifacts"])).hexdigest(),
            )
            self.assertEqual(
                fake_cert["signature"],
                b64encode(_FakePrivateKey().sign(json_bytes(stmt))).decode("ascii"),
            )
            if Ed25519PrivateKey is not None:
                key = Ed25519PrivateKey.generate()
                cert = sign_manifest(manifest, root, key)
                verified = verify_certificate(cert, root, key.public_key())
                self.assertEqual(verified, cert["statement"])

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_live_c_rust_flagship_manifest(self):
        with TemporaryDirectory(prefix="umig-fcert-") as td:
            root = Path(td)
            src = root / "math.c"
            src.write_text("int add(int a, int b) { return a + b; }\n", encoding="utf-8")
            crate = root / "crate"
            report = c_rust.migrate([src], crate, build=True, c_abi=True)
            manifest = manifest_from_c_rust_report(report, crate)
            self.assertIn("src/lib.rs", manifest["artifacts"])
            self.assertIn("ffi/src/lib.rs", manifest["artifacts"])
            self.assertIn("include/migrated.h", manifest["artifacts"])
            self.assertIn("add", manifest["evidence"]["functions"])

            out_manifest = root / "manifest.json"
            self.assertEqual(cert_cli_main([str(crate), str(out_manifest)]), 0)
            saved = json.loads(out_manifest.read_text(encoding="utf-8"))
            self.assertEqual(saved["artifacts"], manifest["artifacts"])

    @unittest.skipUnless(Ed25519PrivateKey and shutil.which("rustc"), "cryptography and rustc required")
    def test_cli_sign_and_verify_ed25519_end_to_end(self):
        with TemporaryDirectory(prefix="umig-fcert-") as td:
            root = Path(td)
            src = root / "math.c"
            src.write_text("int add(int a, int b) { return a + b; }\n", encoding="utf-8")
            crate = root / "crate"
            c_rust.migrate([src], crate, build=True, c_abi=True)

            key = Ed25519PrivateKey.generate()
            wrong_key = Ed25519PrivateKey.generate()
            priv_pem = root / "private.pem"
            pub_pem = root / "public.pem"
            wrong_pem = root / "wrong.pem"
            priv_pem.write_bytes(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ))
            pub_pem.write_bytes(key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            ))
            wrong_pem.write_bytes(wrong_key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            ))

            manifest_path = root / "manifest.json"
            cert_path = root / "certificate.json"
            self.assertEqual(cert_cli_main([
                str(crate), str(manifest_path),
                "--sign-key", str(priv_pem), "--out-cert", str(cert_path),
            ]), 0)
            self.assertEqual(umig_main(["verify-cert", str(cert_path), str(crate), "--key", str(pub_pem)]), 0)
            self.assertEqual(umig_main(["verify-cert", str(cert_path), str(crate), "--key", str(wrong_pem)]), 2)

            lib_rs = crate / "src" / "lib.rs"
            lib_rs.write_text(lib_rs.read_text(encoding="utf-8") + "\n// tampered\n", encoding="utf-8")
            self.assertEqual(umig_main(["verify-cert", str(cert_path), str(crate), "--key", str(pub_pem)]), 2)

    @unittest.skipUnless(Ed25519PrivateKey and shutil.which("javac") and shutil.which("node"), "cryptography, javac, and node required")
    def test_flagship_verify_multi_file_libraries_with_ed25519_replay(self):
        from benchmarks.real_codebases.flagship_verify import run_flagships

        with TemporaryDirectory(prefix="umig-fverify-") as td:
            root = Path(td)
            key = Ed25519PrivateKey.generate()
            priv_pem = root / "private.pem"
            priv_pem.write_bytes(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ))
            out_dir = root / "out"
            summary = run_flagships(
                out_dir,
                suites=("java-codec-oop", "ts-codec-lib"),
                sign_key=priv_pem,
                verify_replay=True,
            )
            self.assertFalse(summary["proof"])
            by_name = {entry["name"]: entry for entry in summary["results"]}
            self.assertEqual(set(by_name), {"java-codec-oop", "ts-codec-lib"})
            for name in ("java-codec-oop", "ts-codec-lib"):
                entry = by_name[name]
                self.assertEqual(entry["source_kind"], "multi-file-library")
                self.assertTrue(entry["verify_cert_ok"])
                self.assertEqual(entry["traps"], 0)
                manifest = json.loads(Path(entry["manifest"]).read_text(encoding="utf-8"))
                self.assertEqual(manifest["source_kind"], "multi-file-library")
            self.assertTrue((out_dir / "flagship-summary.json").is_file())


if __name__ == "__main__":
    unittest.main()
