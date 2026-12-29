"""Offline verification for Enterprise Strangler Showcase 2 (Java -> C#)."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from compiler_pipeline.flagship_cert import build_flagship_manifest, sign_manifest, verify_certificate
from compiler_pipeline.java_csharp import compare

HERE = Path(__file__).resolve().parent


def verify() -> dict[str, object]:
    src = HERE / "src" / "main" / "java" / "BillingApp.java"
    with TemporaryDirectory(prefix="umig-showcase-jc-") as tmp:
        out = Path(tmp) / "out"
        res = compare(
            [src],
            out,
            main="BillingApp",
            idiomatic=True,
            native_bcl=True,
        )
        assert res["status"] == "match"
        assert res["migration"]["native_bcl"]["enabled"] is True

        priv = Ed25519PrivateKey.generate()
        pub = priv.public_key()
        manifest = build_flagship_manifest(
            "showcase-java-to-csharp",
            functions={k: {"status": v["status"], "evidence": f"calls={v['calls']}"} for k, v in res["functions"].items()},
            artifact_root=out,
            artifact_names=["JRT.cs", "report.json"],
            toolchains={"route": "java-csharp"},
            provenance_inputs={"idiomatic": True, "native_bcl": True},
        )
        cert = sign_manifest(manifest, out, priv)
        assert verify_certificate(cert, out, pub)
        return {"showcase": "java_to_csharp", "status": res["status"], "cert_verified": True}


if __name__ == "__main__":
    print(verify())
