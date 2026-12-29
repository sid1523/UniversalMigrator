"""Build, sign, and verify evidence manifests for flagship migration runs."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from compiler_pipeline.certificate import (
    _artifact_hashes,
    _validate_evidence,
    sign,
    verify,
)
from repository_engine.inventory import read_manifest
from universal_migrator.io import json_bytes, write_new_file


def _digest_obj(payload: object) -> str:
    return hashlib.sha256(json_bytes(payload)).hexdigest()


def _detect_toolchains(*names: str) -> dict[str, str]:
    found: dict[str, str] = {"python": sys.version.split()[0]}
    for name in names:
        if path := shutil.which(name):
            found[name] = path
    return found


VALID_SOURCE_KINDS = frozenset({"upstream-repo", "multi-file-library", "cleanroom-core"})
_PROOF_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _safe_proof_stem(name: str) -> str:
    stem = _PROOF_STEM_RE.sub("_", name).strip("._")
    return stem or "fn"


def _apply_function_proofs(
    functions: dict[str, dict],
    function_proofs: Mapping[str, dict] | None,
    root: Path,
    artifact_names: list[str],
) -> tuple[dict[str, dict], list[str]]:
    """Merge verified per-function formal proof claims into manifest functions and artifacts."""
    merged = {k: dict(v) for k, v in functions.items()}
    names = list(artifact_names)
    if not function_proofs:
        return merged, names

    used_stems: set[str] = set()
    for fname, proof in sorted(function_proofs.items()):
        if not isinstance(proof, Mapping):
            raise ValueError(f"invalid function proof entry for {fname!r}")
        if proof.get("status") != "proved":
            continue
        desc = proof.get("evidence")
        if not isinstance(desc, str) or not desc.strip():
            desc = f"umig-lir-v1 formal equivalence proof for {fname}"

        if "lir_equivalence_proof" in proof:
            ref = proof["lir_equivalence_proof"]
            if (
                not isinstance(ref, Mapping)
                or set(ref.keys()) != {"left_lir", "right_lir"}
                or not all(isinstance(v, str) and v.strip() for v in ref.values())
            ):
                raise ValueError(f"invalid lir_equivalence_proof reference for {fname!r}")
            left_rel = str(ref["left_lir"])
            right_rel = str(ref["right_lir"])
            names.extend((left_rel, right_rel))
            merged[fname] = {
                "status": "proved",
                "evidence": desc,
                "lir_equivalence_proof": {"left_lir": left_rel, "right_lir": right_rel},
            }
        elif "smt_proof" in proof:
            ref = proof["smt_proof"]
            if (
                not isinstance(ref, Mapping)
                or set(ref.keys()) != {"left_ir", "right_ir"}
                or not all(isinstance(v, str) and v.strip() for v in ref.values())
            ):
                raise ValueError(f"invalid smt_proof reference for {fname!r}")
            left_rel = str(ref["left_ir"])
            right_rel = str(ref["right_ir"])
            names.extend((left_rel, right_rel))
            merged[fname] = {
                "status": "proved",
                "evidence": desc,
                "smt_proof": {"left_ir": left_rel, "right_ir": right_rel},
            }
        elif isinstance(proof.get("left_lir"), dict) and isinstance(proof.get("right_lir"), dict):
            proofs_dir = root / "proofs"
            proofs_dir.mkdir(parents=True, exist_ok=True)
            base = _safe_proof_stem(fname)
            stem = base
            suffix = 1
            while stem.casefold() in used_stems:
                suffix += 1
                stem = f"{base}_{suffix}"
            used_stems.add(stem.casefold())
            left_rel = f"proofs/{stem}.left.lir.json"
            right_rel = f"proofs/{stem}.right.lir.json"
            (root / left_rel).write_bytes(json_bytes(proof["left_lir"]))
            (root / right_rel).write_bytes(json_bytes(proof["right_lir"]))
            names.extend((left_rel, right_rel))
            merged[fname] = {
                "status": "proved",
                "evidence": desc,
                "lir_equivalence_proof": {"left_lir": left_rel, "right_lir": right_rel},
            }
        else:
            raise ValueError(f"proved status requires verifiable proof payload for {fname}")

    return merged, names


def _validate_source_kind(source_kind: str) -> str:
    if source_kind not in VALID_SOURCE_KINDS:
        allowed = ", ".join(sorted(VALID_SOURCE_KINDS))
        raise ValueError(f"invalid source_kind {source_kind!r}; expected one of: {allowed}")
    return source_kind


def build_flagship_manifest(
    name: str,
    *,
    functions: dict[str, dict],
    artifact_root: Path,
    artifact_names: list[str],
    toolchains: dict[str, str],
    provenance_inputs: dict | None = None,
    source_kind: str = "cleanroom-core",
    function_proofs: Mapping[str, dict] | None = None,
) -> dict:
    """Build a canonical evidence manifest suitable for ``umig sign-cert``."""
    kind = _validate_source_kind(source_kind)
    root = Path(artifact_root)
    merged_functions, all_artifacts = _apply_function_proofs(
        functions, function_proofs, root, artifact_names
    )
    names = sorted(set(all_artifacts))
    artifact_hashes = _artifact_hashes(root, names)
    inputs = dict(provenance_inputs or {})
    inputs["source_kind"] = kind
    evidence = {
        "semantic_digest": _digest_obj({"flagship": name, "functions": merged_functions}),
        "provenance_digest": _digest_obj({
            "flagship": name,
            "source_kind": kind,
            "artifacts": artifact_hashes,
            "inputs": inputs,
        }),
        "functions": merged_functions,
        "toolchains": dict(toolchains),
    }
    _validate_evidence(evidence)
    return {"source_kind": kind, "evidence": evidence, "artifacts": names}


def manifest_from_c_rust_report(
    report: dict,
    crate_dir: Path,
    *,
    toolchains: dict[str, str] | None = None,
    source_kind: str = "upstream-repo",
    function_proofs: Mapping[str, dict] | None = None,
) -> dict:
    """Build a certificate manifest from a ``umig c-rust`` crate and ``report.json``."""
    root = Path(crate_dir)
    candidates = ["Cargo.toml", "report.json"]
    for rel in ("build.rs", "ffi/Cargo.toml", "include/migrated.h"):
        if (root / rel).is_file():
            candidates.append(rel)
    for folder in ("src", "ffi/src"):
        candidates += (p.relative_to(root).as_posix() for p in sorted((root / folder).rglob("*.rs")))
    status = report.get("status", "unverified")
    default_fn_status = "tested-only" if status == "tested-only" else "unverified"
    functions: dict[str, dict] = {}
    for fname, info in sorted((report.get("functions") or {}).items()):
        fn_status = info.get("verification") if isinstance(info, dict) else None
        if fn_status not in ("tested-only", "unverified"):
            fn_status = default_fn_status
        desc = (
            f"C-to-safe-Rust differential check ({report.get('comparison', {}).get('compiler', 'c')})"
            if fn_status == "tested-only"
            else f"C-to-safe-Rust crate status={status}"
        )
        functions[fname] = {"status": fn_status, "evidence": desc}
    if not functions:
        functions["crate"] = {"status": default_fn_status, "evidence": f"C-to-safe-Rust crate status={status}"}
    tools = toolchains or _detect_toolchains("rustc", "gcc", "clang")
    return build_flagship_manifest(
        str(report.get("name") or root.name),
        functions=functions,
        artifact_root=root,
        artifact_names=candidates,
        toolchains=tools,
        provenance_inputs={"schema": report.get("schema", "c-rust-v1"), "status": status},
        source_kind=source_kind,
        function_proofs=function_proofs,
    )


def manifest_from_route_report(
    name: str,
    report: dict,
    out_dir: Path,
    *,
    toolchains: dict[str, str] | None = None,
    source_kind: str = "multi-file-library",
    function_proofs: Mapping[str, dict] | None = None,
) -> dict:
    """Build a certificate manifest from any compiler-backed route ``report.json``."""
    root = Path(out_dir)
    schema = str(report.get("schema") or "route-v1")
    if schema == "c-rust-v1":
        return manifest_from_c_rust_report(
            report,
            root,
            toolchains=toolchains,
            source_kind=source_kind,
            function_proofs=function_proofs,
        )
    status = str(report.get("status") or "unverified")
    fn_status = "tested-only" if status == "tested-only" else "unverified"
    candidates = ["report.json"]
    for rel in report.get("files") or ():
        if isinstance(rel, str) and (root / rel).is_file():
            candidates.append(rel)
    if schema == "java-csharp-v1":
        for extra in ("Migrated.csproj", "JRT.cs"):
            if (root / extra).is_file():
                candidates.append(extra)
    default_tools = {
        "java-python-v1": ("javac", "java"),
        "ts-python-v1": ("node",),
        "csharp-java-v1": ("csc", "javac", "java"),
        "cpp-csharp-v1": ("g++", "clang++", "csc"),
        "java-csharp-v1": ("javac", "java", "csc"),
        "rust-c-v1": ("rustc", "gcc", "clang"),
        "rust-cpp-v1": ("rustc", "g++", "clang++"),
        "python-java-v1": ("javac", "java"),
        "c-python-v1": ("gcc", "clang"),
        "rust-java-v1": ("rustc", "javac", "java"),
        "py-target-v1": ("gcc", "g++", "javac", "rustc", "csc", "node"),
    }.get(schema, ())
    tools = toolchains or _detect_toolchains(*default_tools)
    traps = report.get("traps") or {}
    evidence = (
        f"Compiler-backed {report.get('source_language', '?')}->{report.get('target_language', '?')} "
        f"status={status} traps={len(traps)}"
    )
    return build_flagship_manifest(
        name,
        functions={name: {"status": fn_status, "evidence": evidence}},
        artifact_root=root,
        artifact_names=candidates,
        toolchains=tools,
        provenance_inputs={
            "schema": schema,
            "frontend": report.get("frontend", ""),
            "status": status,
        },
        source_kind=source_kind,
        function_proofs=function_proofs,
    )


def manifest_from_gate_report(
    name: str,
    report: dict,
    artifact_root: Path,
    artifact_names: list[str],
    *,
    toolchains: dict[str, str],
    source_kind: str = "cleanroom-core",
) -> dict:
    """Build a certificate manifest from a flagship differential gate report."""
    total = int(report.get("cases", 0))
    functions: dict[str, dict] = {}
    if "python_target" in report:
        pt = report["python_target"]
        matched = int(pt.get("matched", 0))
        all_ok = pt.get("status") == "tested-only" and matched == total and total > 0
        functions[name] = {
            "status": "tested-only" if all_ok else "unverified",
            "evidence": f"Differential gate {matched}/{total} cases matched ({pt.get('status', 'unknown')})",
        }
    elif "targets" in report and isinstance(report["targets"], dict):
        for target, info in sorted(report["targets"].items()):
            matched = int(info.get("matched", 0))
            all_ok = info.get("status") == "tested-only" and matched == total and total > 0
            functions[f"{name}:{target}"] = {
                "status": "tested-only" if all_ok else "unverified",
                "evidence": f"Differential gate {target}: {matched}/{total} cases matched ({info.get('status', 'unknown')})",
            }
    if not functions:
        raise ValueError(f"gate report for {name!r} has no target results")
    return build_flagship_manifest(
        name,
        functions=functions,
        artifact_root=artifact_root,
        artifact_names=artifact_names,
        toolchains=toolchains,
        provenance_inputs={"cases": total},
        source_kind=source_kind,
    )


def sign_manifest(manifest: dict, artifact_root: Path, private_key) -> dict:
    """Sign a manifest produced by this module using an Ed25519 private key."""
    return sign(manifest["evidence"], Path(artifact_root), manifest["artifacts"], private_key)


def verify_certificate(certificate: dict, artifact_root: Path, public_key) -> dict:
    """Verify a signed flagship certificate and all bound artifact digests."""
    return verify(certificate, Path(artifact_root), public_key)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m compiler_pipeline.flagship_cert", description=__doc__)
    parser.add_argument("crate_dir", type=Path, help="Migrated c-rust crate directory containing report.json")
    parser.add_argument("out_manifest", type=Path, help="Path to write evidence manifest JSON")
    parser.add_argument("--sign-key", type=Path, help="Optional Ed25519 private PEM key")
    parser.add_argument("--out-cert", type=Path, help="Output path for signed certificate (required with --sign-key)")
    args = parser.parse_args(argv)
    try:
        if bool(args.sign_key) != bool(args.out_cert):
            raise ValueError("provide both --sign-key and --out-cert together")
        report_path = args.crate_dir / "report.json"
        report = read_manifest(report_path, 4 * 1024 * 1024)
        manifest = manifest_from_c_rust_report(report, args.crate_dir)
        write_new_file(args.out_manifest, json_bytes(manifest))
        if args.sign_key and args.out_cert:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PrivateKey,
            )

            key = serialization.load_pem_private_key(args.sign_key.read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise ValueError("an Ed25519 private key is required")
            cert = sign_manifest(manifest, args.crate_dir, key)
            write_new_file(args.out_cert, json_bytes(cert))
        print(json.dumps({"manifest": str(args.out_manifest), "artifacts": len(manifest["artifacts"])}))
        return 0
    except (OSError, ValueError, ImportError) as exc:
        print(f"flagship-cert rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
