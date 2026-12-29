"""Shared opt-in formal verification and Ed25519 certificate hooks for migration CLIs.

Provides ``maybe_verify_and_sign()`` so any compiler-backed route can expose
``--verify-functions``, ``--sign-cert``, and ``--cert-key`` with a single
consistent, fail-closed contract:

- When ``verify_functions=True``: runs ``verify_sidecar.FunctionCertifier``
  over eligible pure/scalar functions, writes ``verify_functions.json`` and
  replayable ``proofs/*.lir.json`` artifacts, and raises ``RouteError`` on any
  mismatch/counterexample/signature mismatch.
- When ``sign_cert=True``: builds and signs a hybrid Ed25519 certificate via
  ``flagship_cert.manifest_from_route_report`` + ``sign_manifest``, writes
  ``manifest.json`` and ``certificate.json`` (never mutating the already-signed
  ``report.json``), and saves ``certificate.key.pem`` + ``certificate.pub.pem``
  when generating a fresh keypair (i.e. when ``cert_key`` is omitted).
"""
from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path
from typing import Any

from compiler_pipeline.flagship_cert import (
    manifest_from_route_report,
    sign_manifest,
)
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.verify_sidecar import (
    FunctionCertifier,
    _serializable_summary,
)
from universal_migrator.io import json_bytes

_MAX_CERT_PROOFS = 16
_SCALAR_LIFTABLE_LANGS = frozenset({"c", "rust", "python"})


def _normalize_lang(lang: str) -> str:
    low = lang.strip().lower()
    return {
        "rs": "rust",
        "py": "python",
        "c++": "cpp",
        "cxx": "cpp",
        "ts": "typescript",
        "js": "javascript",
        "cs": "csharp",
        "c#": "csharp",
    }.get(low, low)


def _find_target_file(out_dir: Path, source_lang: str, target_lang: str) -> Path | None:
    preferred: list[str] = []
    if target_lang == "c":
        preferred = ["src/migrated.c", "migrated.c"]
    elif target_lang == "cpp":
        preferred = ["src/migrated.cpp", "migrated.cpp"]
    elif target_lang == "rust":
        preferred = ["src/lib.rs", "src/main.rs"]
    elif target_lang == "python":
        preferred = ["migrated.py"]
    elif target_lang == "java":
        preferred = ["Migrated.java"]
    elif target_lang == "csharp":
        preferred = ["Migrated.cs"]

    for rel in preferred:
        candidate = out_dir / rel
        if candidate.is_file():
            return candidate

    ext_map = {
        "c": ".c",
        "cpp": ".cpp",
        "rust": ".rs",
        "python": ".py",
        "java": ".java",
        "csharp": ".cs",
    }
    ext = ext_map.get(target_lang)
    if ext is not None:
        matches = sorted(
            p for p in out_dir.rglob(f"*{ext}")
            if p.is_file() and p.name not in ("java_rt.py", "ts_rt.py")
        )
        if matches:
            return matches[0]
    return None


def _write_bytes_overwrite(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _run_function_verification(
    out_dir: Path,
    src_lang: str,
    tgt_lang: str,
    source_files: Sequence[Path],
    *,
    use_smt: bool,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    src_paths = [Path(p) for p in source_files if Path(p).is_file()]
    tgt_path = _find_target_file(out_dir, src_lang, tgt_lang)

    if src_lang not in _SCALAR_LIFTABLE_LANGS or tgt_lang not in _SCALAR_LIFTABLE_LANGS:
        reason = (
            f"formal scalar lifting is not yet supported for {src_lang}->{tgt_lang} "
            f"(supported languages: {', '.join(sorted(_SCALAR_LIFTABLE_LANGS))})"
        )
        verify_doc: dict[str, Any] = {
            "schema": "umig-verify-functions-v1",
            "source_lang": src_lang,
            "target_lang": tgt_lang,
            "smt_used": False,
            "smt_available": False,
            "verified_functions": {},
            "skipped_functions": {"<module>": reason},
            "failed_functions": {},
            "memory_equivalence": {},
            "summary": {
                "proved": 0,
                "unverified": 1,
                "mismatch": 0,
                "skipped": 1,
                "failed": 0,
            },
        }
        _write_bytes_overwrite(out_dir / "verify_functions.json", json_bytes(verify_doc))
        return verify_doc, {}

    if not src_paths or tgt_path is None:
        reason = "missing source or generated target file for function verification"
        verify_doc = {
            "schema": "umig-verify-functions-v1",
            "source_lang": src_lang,
            "target_lang": tgt_lang,
            "smt_used": False,
            "smt_available": False,
            "verified_functions": {},
            "skipped_functions": {"<module>": reason},
            "failed_functions": {},
            "memory_equivalence": {},
            "summary": {
                "proved": 0,
                "unverified": 1,
                "mismatch": 0,
                "skipped": 1,
                "failed": 0,
            },
        }
        _write_bytes_overwrite(out_dir / "verify_functions.json", json_bytes(verify_doc))
        return verify_doc, {}

    source_text = "\n\n".join(p.read_text(encoding="utf-8") for p in src_paths)
    target_text = tgt_path.read_text(encoding="utf-8")

    certifier = FunctionCertifier(
        source_lang=src_lang,
        target_lang=tgt_lang,
        use_smt=use_smt,
    )
    raw_res = certifier.verify_sources(
        source_text,
        target_text,
        artifact_root=out_dir,
        proof_subdir="proofs",
    )

    proof_entries: dict[str, dict[str, Any]] = {}
    for fname, entry in sorted(raw_res.get("verified_functions", {}).items()):
        if entry.get("status") == "proved" and "lir_equivalence_proof" in entry:
            proof_entries[fname] = {
                "status": "proved",
                "evidence": entry["evidence"],
                "lir_equivalence_proof": entry["lir_equivalence_proof"],
            }

    compact = _serializable_summary(raw_res)
    proved = len(raw_res.get("verified_functions", {}))
    skipped = len(raw_res.get("skipped_functions", {}))
    failed = len(raw_res.get("failed_functions", {}))
    verify_doc = {
        "schema": "umig-verify-functions-v1",
        **compact,
        "summary": {
            "proved": proved,
            "unverified": skipped,
            "mismatch": failed,
            "skipped": skipped,
            "failed": failed,
        },
    }
    _write_bytes_overwrite(out_dir / "verify_functions.json", json_bytes(verify_doc))

    if failed > 0:
        details = [
            f"{fname}: {info.get('status', 'MISMATCH')} ({info.get('reason', '')})"
            for fname, info in sorted(raw_res.get("failed_functions", {}).items())
        ]
        raise RouteError(
            f"formal verification failed for {failed} function(s) (see {out_dir / 'verify_functions.json'})",
            details,
        )

    return verify_doc, proof_entries


def _load_or_generate_ed25519_key(
    out_dir: Path,
    cert_key: Path | None,
) -> tuple[Any, Path | None, Path | None]:
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError as exc:
        raise RouteError("cryptography package is required for --sign-cert") from exc

    if cert_key is not None:
        key_path = Path(cert_key)
        if not key_path.is_file():
            raise RouteError(f"--cert-key file not found: {key_path}")
        try:
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        except Exception as exc:
            raise RouteError(f"failed to load --cert-key {key_path}: {exc}") from exc
        if not isinstance(key, Ed25519PrivateKey):
            raise RouteError("an Ed25519 private key PEM is required for --cert-key")
        return key, None, None

    key = Ed25519PrivateKey.generate()
    priv_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_path = out_dir / "certificate.key.pem"
    pub_path = out_dir / "certificate.pub.pem"
    _write_bytes_overwrite(priv_path, priv_pem)
    if os.name != "nt":
        os.chmod(priv_path, 0o600)
    _write_bytes_overwrite(pub_path, pub_pem)
    return key, priv_path, pub_path


def maybe_verify_and_sign(
    out_dir: Path,
    source_lang: str,
    target_lang: str,
    *,
    source_files: Sequence[Path] = (),
    verify_functions: bool = False,
    sign_cert: bool = False,
    cert_key: Path | None = None,
    report: dict[str, Any] | None = None,
    use_smt: bool = True,
) -> dict[str, object]:
    """Optionally run formal per-function verification and emit a signed Ed25519 certificate."""
    if not verify_functions and not sign_cert:
        return {}

    root = Path(out_dir)
    if not root.is_dir():
        raise RouteError(f"output directory not found for verification/signing: {root}")

    src_lang = _normalize_lang(source_lang)
    tgt_lang = _normalize_lang(target_lang)

    if report is None:
        report_path = root / "report.json"
        if not report_path.is_file():
            raise RouteError(f"report.json not found in {root}")
        report = json.loads(report_path.read_text(encoding="utf-8"))

    result: dict[str, object] = {}
    proof_entries: dict[str, dict[str, Any]] = {}

    if verify_functions:
        verify_doc, proof_entries = _run_function_verification(
            root,
            src_lang,
            tgt_lang,
            source_files,
            use_smt=use_smt,
        )
        result["verify_functions"] = {
            "report": str(root / "verify_functions.json"),
            **verify_doc["summary"],
            "smt_used": bool(verify_doc.get("smt_used")),
        }

    if sign_cert:
        attached_proofs = dict(sorted(proof_entries.items())[:_MAX_CERT_PROOFS])
        omitted_proofs = max(0, len(proof_entries) - len(attached_proofs))
        source_kind = str(report.get("source_kind") or "multi-file-library")
        if source_kind not in ("upstream-repo", "multi-file-library", "cleanroom-core"):
            source_kind = "multi-file-library"
        manifest = manifest_from_route_report(
            f"{src_lang}-{tgt_lang}:{root.name}",
            report,
            root,
            source_kind=source_kind,
            function_proofs=attached_proofs or None,
        )
        manifest_path = root / "manifest.json"
        _write_bytes_overwrite(manifest_path, json_bytes(manifest))

        private_key, saved_priv, saved_pub = _load_or_generate_ed25519_key(root, cert_key)
        try:
            cert = sign_manifest(manifest, root, private_key)
        except Exception as exc:
            raise RouteError(f"certificate signing failed: {exc}") from exc

        cert_path = root / "certificate.json"
        _write_bytes_overwrite(cert_path, json_bytes(cert))
        cert_meta: dict[str, object] = {
            "certificate": str(cert_path),
            "manifest": str(manifest_path),
            "artifacts": len(manifest["artifacts"]),
            "proved_functions": len(attached_proofs),
        }
        if omitted_proofs:
            cert_meta["omitted_proofs_over_limit"] = omitted_proofs
        if saved_pub is not None:
            cert_meta["public_key"] = str(saved_pub)
        if saved_priv is not None:
            cert_meta["private_key"] = str(saved_priv)
        result["certificate"] = cert_meta

    return result


__all__ = ["maybe_verify_and_sign"]
