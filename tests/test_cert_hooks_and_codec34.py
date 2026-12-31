"""Tests for Ticket 4.2 (cert_hooks + CLI flags) and Ticket 4.4 (java-python --adapters + Commons Codec 34/34)."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest

import pytest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.java_python import migrate as jp_migrate
from compiler_pipeline.routes.cert_hooks import maybe_verify_and_sign
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17
from compiler_pipeline.rust_c import migrate as rc_migrate

REPO_ROOT = Path(__file__).resolve().parents[1]
CODEC_ROOT = (
    REPO_ROOT
    / "build"
    / "upstream"
    / "apache__commons-codec"
    / "commons-codec-rel-commons-codec-1.17.1"
    / "src"
    / "main"
    / "java"
    / "org"
    / "apache"
    / "commons"
    / "codec"
)
CODEC_DIGEST_KEEP = frozenset({
    "PureJavaCrc32.java",
    "PureJavaCrc32C.java",
    "MurmurHash2.java",
    "MurmurHash3.java",
    "XXHash32.java",
})


def _has_jdk17() -> bool:
    try:
        find_jdk17()
        return True
    except Exception:
        return False


def _codec_34_files() -> list[Path]:
    return sorted(
        p
        for p in [
            *CODEC_ROOT.glob("*.java"),
            *(CODEC_ROOT / "binary").glob("*.java"),
            *(p for p in (CODEC_ROOT / "digest").glob("*.java") if p.name in CODEC_DIGEST_KEEP),
        ]
        if p.name not in ("module-info.java", "package-info.java")
    )


class TestCertHooks(unittest.TestCase):
    def test_noop_when_flags_disabled(self) -> None:
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            self.assertEqual(maybe_verify_and_sign(out, "rust", "c"), {})
            self.assertEqual(list(out.iterdir()), [])

    def test_rust_c_cli_verify_and_sign_replays_proof(self) -> None:
        with TemporaryDirectory(prefix="umig-rc-cert-") as tmp:
            root = Path(tmp)
            rs = root / "scalar.rs"
            rs.write_text(
                "fn add_mix(a: i32, b: i32) -> i32 {\n"
                "    a.wrapping_add(b).wrapping_mul(3)\n"
                "}\n"
                "fn main() {\n"
                '    println!("{}", add_mix(4, 5));\n'
                "}\n",
                encoding="utf-8",
            )
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "compiler_pipeline.rust_c.cli",
                    str(rs),
                    "--out",
                    str(out),
                    "--no-build",
                    "--verify-functions",
                    "--sign-cert",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            vf = json.loads((out / "verify_functions.json").read_text(encoding="utf-8"))
            self.assertEqual(vf["summary"]["proved"], 1)
            self.assertEqual(vf["summary"]["mismatch"], 0)
            self.assertIn("add_mix", vf["verified_functions"])

            vc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "migrator.py"),
                    "verify-cert",
                    str(out / "certificate.json"),
                    str(out),
                    "--key",
                    str(out / "certificate.pub.pem"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual([p.name for p in out.rglob("*") if p.is_file() and b"PRIVATE KEY" in p.read_bytes()], [])
            self.assertEqual(vc.returncode, 0, vc.stderr)
            self.assertIn("Replayed 1 proofs", vc.stdout)

    def test_rust_c_explicit_cert_key_does_not_copy_private_key(self) -> None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        with TemporaryDirectory(prefix="umig-rc-key-") as tmp:
            root = Path(tmp)
            key = Ed25519PrivateKey.generate()
            priv_path = root / "signing.key.pem"
            pub_path = root / "signing.pub.pem"
            priv_path.write_bytes(
                key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
            pub_path.write_bytes(
                key.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
            rs = root / "scalar.rs"
            rs.write_text(
                "fn triple(x: i32) -> i32 { x.wrapping_mul(3) }\n",
                encoding="utf-8",
            )
            out = root / "out"
            rep = rc_migrate([rs], out, target="c", build=False)
            info = maybe_verify_and_sign(
                out,
                "rust",
                "c",
                source_files=[rs],
                verify_functions=True,
                sign_cert=True,
                cert_key=priv_path,
                report=rep,
            )
            self.assertFalse((out / "certificate.key.pem").exists())
            self.assertEqual(info["certificate"]["proved_functions"], 1)
            vc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "migrator.py"),
                    "verify-cert",
                    str(out / "certificate.json"),
                    str(out),
                    "--key",
                    str(pub_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual([p.name for p in out.rglob("*") if p.is_file() and b"PRIVATE KEY" in p.read_bytes()], [])
            self.assertEqual(vc.returncode, 0, vc.stderr)

    def test_verify_functions_fails_closed_on_mismatch(self) -> None:
        with TemporaryDirectory(prefix="umig-mismatch-") as tmp:
            root = Path(tmp)
            rs = root / "src.rs"
            rs.write_text("fn calc(a: i32, b: i32) -> i32 { a.wrapping_add(b) }\n", encoding="utf-8")
            out = root / "out"
            (out / "src").mkdir(parents=True)
            (out / "src" / "migrated.c").write_text(
                "#include <stdint.h>\nint32_t calc(int32_t a, int32_t b) { return a - b; }\n",
                encoding="utf-8",
            )
            (out / "report.json").write_text(
                json.dumps({"schema": "rust-c-v1", "status": "compiled", "files": ["src/migrated.c"]}),
                encoding="utf-8",
            )
            with self.assertRaises(RouteError):
                maybe_verify_and_sign(
                    out,
                    "rust",
                    "c",
                    source_files=[rs],
                    verify_functions=True,
                    sign_cert=True,
                )
            vf = json.loads((out / "verify_functions.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(vf["summary"]["mismatch"], 1)
            self.assertFalse((out / "certificate.json").exists())

    def test_rust_cpp_cli_verify_and_sign_honest_skip(self) -> None:
        with TemporaryDirectory(prefix="umig-rcpp-cert-") as tmp:
            root = Path(tmp)
            rs = root / "scalar.rs"
            rs.write_text(
                "fn add_mix(a: i32, b: i32) -> i32 { a.wrapping_add(b).wrapping_mul(3) }\n",
                encoding="utf-8",
            )
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "compiler_pipeline.rust_c.cli_cpp",
                    str(rs),
                    "--out",
                    str(out),
                    "--no-build",
                    "--verify-functions",
                    "--sign-cert",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            vf = json.loads((out / "verify_functions.json").read_text(encoding="utf-8"))
            self.assertEqual(vf["summary"]["proved"], 0)
            self.assertEqual(vf["summary"]["mismatch"], 0)
            vc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "migrator.py"),
                    "verify-cert",
                    str(out / "certificate.json"),
                    str(out),
                    "--key",
                    str(out / "certificate.pub.pem"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual([p.name for p in out.rglob("*") if p.is_file() and b"PRIVATE KEY" in p.read_bytes()], [])
            self.assertEqual(vc.returncode, 0, vc.stderr)


@unittest.skipUnless(_has_jdk17(), "JDK 17 required")
class TestJavaPythonAdaptersAndCert(unittest.TestCase):
    def test_java_python_cli_verify_and_sign(self) -> None:
        with TemporaryDirectory(prefix="umig-jp-cert-") as tmp:
            root = Path(tmp)
            java = root / "Calc.java"
            java.write_text(
                "public class Calc {\n"
                "    public static int addMix(int a, int b) { return (a + b) * 3; }\n"
                "    public static void main(String[] args) { System.out.println(addMix(4, 5)); }\n"
                "}\n",
                encoding="utf-8",
            )
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "compiler_pipeline.java_python.cli",
                    str(java),
                    "--out",
                    str(out),
                    "--main",
                    "Calc",
                    "--verify-functions",
                    "--sign-cert",
                    "--no-daemon",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            vf = json.loads((out / "verify_functions.json").read_text(encoding="utf-8"))
            self.assertEqual(vf["summary"]["proved"], 0)
            self.assertEqual(vf["summary"]["mismatch"], 0)
            vc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "migrator.py"),
                    "verify-cert",
                    str(out / "certificate.json"),
                    str(out),
                    "--key",
                    str(out / "certificate.pub.pem"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual([p.name for p in out.rglob("*") if p.is_file() and b"PRIVATE KEY" in p.read_bytes()], [])
            self.assertEqual(vc.returncode, 0, vc.stderr)

    def test_adapters_override_prevents_trap_and_imports_module(self) -> None:
        with TemporaryDirectory(prefix="umig-jp-adapt-") as tmp:
            root = Path(tmp)
            java = root / "AdaptApp.java"
            java.write_text(
                "public class AdaptApp {\n"
                "    public static void main(String[] args) {\n"
                "        int cpus = Runtime.getRuntime().availableProcessors();\n"
                "        String env = System.getenv(\"UMIG_NONEXISTENT_KEY_44\");\n"
                "        System.out.println((cpus >= 1) + \":\" + (env == null));\n"
                "    }\n"
                "}\n",
                encoding="utf-8",
            )
            adapters_file = root / "adapters.json"
            adapters_file.write_text(
                json.dumps({
                    "schema": 1,
                    "rules": [
                        {
                            "id": "jp.runtime.get",
                            "source_lang": "java",
                            "target_lang": "python",
                            "source_symbol": "java.lang.Runtime#getRuntime(0)",
                            "target_template": "None",
                            "imports": [],
                            "effect": "pure",
                        },
                        {
                            "id": "jp.runtime.cpus",
                            "source_lang": "java",
                            "target_lang": "python",
                            "source_symbol": "java.lang.Runtime#availableProcessors(0)",
                            "target_template": "max(1, os.cpu_count() or 1)",
                            "imports": ["os"],
                            "effect": "read",
                        },
                        {
                            "id": "jp.system.getenv",
                            "source_lang": "java",
                            "target_lang": "python",
                            "source_symbol": "java.lang.System#getenv(1)",
                            "target_template": "os.environ.get({0})",
                            "imports": ["os"],
                            "effect": "read",
                        },
                    ],
                }),
                encoding="utf-8",
            )
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "compiler_pipeline.java_python.cli",
                    str(java),
                    "--out",
                    str(out),
                    "--main",
                    "AdaptApp",
                    "--adapters",
                    str(adapters_file),
                    "--no-daemon",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["traps"], {})
            self.assertEqual(
                sorted(rep["adapters"]["applied_rule_ids"]),
                ["jp.runtime.cpus", "jp.runtime.get", "jp.system.getenv"],
            )

            run_proc = subprocess.run(
                [sys.executable, str(out / "migrated.py")],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run_proc.returncode, 0, run_proc.stderr)
            self.assertEqual(run_proc.stdout.strip(), "true:true")

    def test_invalid_adapters_rejected(self) -> None:
        with TemporaryDirectory(prefix="umig-jp-bad-adapt-") as tmp:
            root = Path(tmp)
            java = root / "Hi.java"
            java.write_text("public class Hi { public static void main(String[] a) {} }\n", encoding="utf-8")
            bad = root / "bad.json"
            bad.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(RouteError):
                jp_migrate([java], root / "out", adapters=bad, use_daemon=False)

    @pytest.mark.upstream_checkout
    @unittest.skipUnless(CODEC_ROOT.is_dir(), "apache/commons-codec 1.17.1 checkout not present")
    def test_commons_codec_34_zero_traps_and_stream_roundtrip(self) -> None:
        files = _codec_34_files()
        self.assertEqual(len(files), 34)
        with TemporaryDirectory(prefix="umig-cc34-") as tmp:
            out = Path(tmp) / "out"
            rep = jp_migrate(files, out, use_daemon=False, clean=False)
            self.assertEqual(rep["status"], "compiled")
            self.assertEqual(rep["counts"]["classes"], 40)
            self.assertEqual(rep["counts"]["methods"], 308)
            self.assertEqual(rep["traps"], {})

            # Verify Resources.getInputStream and Base64OutputStream -> Base64InputStream roundtrip.
            script = (
                "import base64, pathlib, sys\n"
                f"out = pathlib.Path({str(out)!r})\n"
                "sys.path.insert(0, str(out))\n"
                "import migrated as m, java_rt\n"
                "(out / 'probe.txt').write_bytes(b'hello resources!')\n"
                "res_in = m.org_apache_commons_codec_Resources.getInputStream('probe.txt')\n"
                "assert bytes(int(x) & 0xFF for x in res_in.readAllBytes()) == b'hello resources!'\n"
                "msg = b'hello commons-codec streams!'\n"
                "raw = java_rt.JArray([java_rt._i8(b) for b in msg], 'byte')\n"
                "baos = java_rt.JByteArrayOutputStream()\n"
                "b64out_cls = m.org_apache_commons_codec_binary_Base64OutputStream\n"
                "b64out = b64out_cls._new_java_io_OutputStream_Z_(baos, True)\n"
                "b64out.write__AB_I_I_(raw, 0, len(raw))\n"
                "b64out.close()\n"
                "encoded = bytes(int(x) & 0xFF for x in baos.toByteArray())\n"
                "assert base64.b64decode(encoded) == msg, encoded\n"
                "b64in_cls = m.org_apache_commons_codec_binary_Base64InputStream\n"
                "b64in = b64in_cls._new_java_io_InputStream_(java_rt.JByteArrayInputStream(baos.toByteArray()))\n"
                "decoded_bytes = bytearray()\n"
                "while True:\n"
                "    ch = b64in.read__()\n"
                "    if ch == -1:\n"
                "        break\n"
                "    decoded_bytes.append(ch)\n"
                "assert bytes(decoded_bytes) == msg, decoded_bytes\n"
                "print('STREAM_AND_RESOURCE_OK')\n"
            )
            run_proc = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run_proc.returncode, 0, run_proc.stdout + run_proc.stderr)
            self.assertIn("STREAM_AND_RESOURCE_OK", run_proc.stdout)


if __name__ == "__main__":
    unittest.main()
