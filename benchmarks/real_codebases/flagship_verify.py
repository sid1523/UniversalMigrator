"""Unified runner for flagship migration differential gates and certificate manifests."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.flagship_cert import (
    manifest_from_c_rust_report,
    manifest_from_gate_report,
    manifest_from_route_report,
    sign_manifest,
)
from universal_migrator.io import json_bytes, write_new_file

JAVA_CODEC_OOP_DIR = ROOT / "compiler_pipeline" / "java_python" / "fixtures" / "codec_oop"
TS_CODEC_LIB_DIR = ROOT / "compiler_pipeline" / "ts_python" / "fixtures" / "codec_lib"
DEFAULT_SUITES = ("semver", "codec", "java-codec-oop", "ts-codec-lib")
ALL_SUITES = ("semver", "codec", "java-codec-oop", "ts-codec-lib", "smaz")


def _load_private_key(path: Path):
    from cryptography.hazmat.primitives import serialization

    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def _verify_cert_replay(cert_path: Path, artifact_root: Path, sign_key: Path) -> bool:
    from cryptography.hazmat.primitives import serialization
    from migrator import main as umig_main

    pub_pem = _load_private_key(sign_key).public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    pub_path = cert_path.with_suffix(".pub.pem")
    pub_path.write_bytes(pub_pem)
    try:
        return umig_main(["verify-cert", str(cert_path), str(artifact_root), "--key", str(pub_path)]) == 0
    finally:
        pub_path.unlink(missing_ok=True)


def _write_manifest_and_cert(
    name: str,
    manifest: dict,
    artifact_root: Path,
    out_dir: Path,
    sign_key: Path | None,
    *,
    verify_replay: bool = False,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / f"{name}.manifest.json"
    write_new_file(manifest_path, json_bytes(manifest))
    entry = {
        "name": name,
        "source_kind": manifest["source_kind"],
        "manifest": str(manifest_path),
        "functions": manifest["evidence"]["functions"],
    }
    if sign_key is not None:
        cert = sign_manifest(manifest, artifact_root, _load_private_key(sign_key))
        cert_path = out_dir / f"{name}.certificate.json"
        write_new_file(cert_path, json_bytes(cert))
        entry["certificate"] = str(cert_path)
        if verify_replay:
            entry["verify_cert_ok"] = _verify_cert_replay(cert_path, artifact_root, sign_key)
    return entry


def run_flagships(
    out_dir: Path,
    *,
    suites: tuple[str, ...] = DEFAULT_SUITES,
    smaz_source: Path | None = None,
    sign_key: Path | None = None,
    verify_replay: bool = False,
) -> dict:
    """Execute selected flagship differential gates and emit certificate manifests."""
    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []

    if "semver" in suites:
        from benchmarks.real_codebases import semver_universal

        rep = semver_universal.run_gate()
        tools = {"python": sys.version.split()[0]}
        for tool in ("g++", "rustc"):
            if p := shutil.which(tool):
                tools[tool] = p
        manifest = manifest_from_gate_report(
            "python-semver",
            rep,
            ROOT,
            ["benchmarks/real_codebases/semver_universal.py", "validation/corpus/python_semver/expected.json"],
            toolchains=tools,
            source_kind="cleanroom-core",
        )
        results.append(_write_manifest_and_cert("python-semver", manifest, ROOT, out_path, sign_key, verify_replay=verify_replay))

    if "codec" in suites:
        from benchmarks.real_codebases import codec_python

        rep = codec_python.run_gate()
        tools = {"python": sys.version.split()[0]}
        for tool in ("javac", "java"):
            if p := shutil.which(tool):
                tools[tool] = p
        manifest = manifest_from_gate_report(
            "commons-codec",
            rep,
            ROOT,
            ["benchmarks/real_codebases/codec_python.py", "validation/corpus/commons_codec/expected.json"],
            toolchains=tools,
            source_kind="cleanroom-core",
        )
        results.append(_write_manifest_and_cert("commons-codec", manifest, ROOT, out_path, sign_key, verify_replay=verify_replay))

    if "java-codec-oop" in suites:
        from compiler_pipeline import java_python

        dest = out_path / "java-codec-oop"
        rep = java_python.migrate(
            [JAVA_CODEC_OOP_DIR],
            dest,
            main="codec.CodecSuiteDriver",
            compare_runs=[{"args": []}],
            trusted=True,
        )
        manifest = manifest_from_route_report(
            "java-codec-oop",
            rep,
            dest,
            source_kind="multi-file-library",
        )
        entry = _write_manifest_and_cert("java-codec-oop", manifest, dest, out_path, sign_key, verify_replay=verify_replay)
        entry["counts"] = rep.get("counts", {})
        entry["traps"] = len(rep.get("traps", {}))
        results.append(entry)

    if "ts-codec-lib" in suites:
        from compiler_pipeline import ts_python

        dest = out_path / "ts-codec-lib"
        rep = ts_python.migrate(
            [TS_CODEC_LIB_DIR],
            dest,
            entry=TS_CODEC_LIB_DIR / "driver.ts",
            compare=True,
            trusted=True,
        )
        manifest = manifest_from_route_report(
            "ts-codec-lib",
            rep,
            dest,
            source_kind="multi-file-library",
        )
        entry = _write_manifest_and_cert("ts-codec-lib", manifest, dest, out_path, sign_key, verify_replay=verify_replay)
        entry["counts"] = rep.get("counts", {})
        entry["traps"] = len(rep.get("traps", {}))
        results.append(entry)

    if "smaz" in suites and smaz_source is not None:
        from benchmarks.real_codebases import smaz_rust

        crate_dir = out_path / "smaz-crate"
        count, rep = smaz_rust.replay(smaz_source, crate_dir, trusted=True)
        manifest = manifest_from_c_rust_report(rep, crate_dir, source_kind="upstream-repo")
        entry = _write_manifest_and_cert("smaz", manifest, crate_dir, out_path, sign_key, verify_replay=verify_replay)
        entry["cases"] = count
        results.append(entry)

    summary = {
        "schema": "flagship-verify-v1",
        "suites": list(suites),
        "results": results,
        "proof": False,
    }
    write_new_file(out_path / "flagship-summary.json", json_bytes(summary))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output directory for manifests and optional certs")
    parser.add_argument("--suite", action="append", choices=ALL_SUITES, help="Suite(s) to run")
    parser.add_argument("--smaz-source", type=Path, help="Path to local smaz.c (with smaz.h alongside)")
    parser.add_argument("--sign-key", type=Path, help="Optional Ed25519 private PEM key to sign manifests")
    parser.add_argument("--verify-cert", action="store_true", help="Replay `umig verify-cert` on generated certificates")
    args = parser.parse_args(argv)
    suites = tuple(args.suite) if args.suite else DEFAULT_SUITES
    if "smaz" in suites and args.smaz_source is None:
        parser.error("--suite smaz requires --smaz-source")
    summary = run_flagships(
        args.out,
        suites=suites,
        smaz_source=args.smaz_source,
        sign_key=args.sign_key,
        verify_replay=args.verify_cert,
    )
    print(json.dumps(summary, indent=2))
    if args.verify_cert and any(not r.get("verify_cert_ok", True) for r in summary["results"]):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
