"""JSON Schema definitions and structural validator for Universal Migrator reports."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from universal_migrator.io import parse_manifest, read_bounded_bytes

def _schema(name: str, required: list[str], properties: dict[str, str | dict]) -> dict:
    """An object schema. A property given as text is any value of that type."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": name,
        "type": "object",
        "required": required,
        "properties": {key: {"type": kind} if isinstance(kind, str) else kind for key, kind in properties.items()},
    }


def _report(name: str, required: list[str], properties: dict[str, str | dict]) -> dict:
    """A schema whose documents name it in their ``schema`` field."""
    return _schema(name, ["schema", *required], {"schema": {"type": "string", "const": name}, **properties})


def _route(name: str, source: str | None, target: str | None) -> dict:
    """The report of a compiler-backed route; None is a language that varies."""
    def language(value: str | None) -> dict:
        return {"type": "string"} if value is None else {"type": "string", "const": value}

    return _report(
        name,
        ["status", "source_language", "target_language", "frontend", "files", "traps", "errors", "proof"],
        {
            "status": "string", "source_language": language(source), "target_language": language(target),
            "frontend": "string", "files": "array", "traps": "object", "errors": "array", "counts": "object",
            "comparison": "object", "proof": "boolean",
        },
    )


SCHEMAS: dict[str, dict] = {schema["title"]: schema for schema in (
    _report(
        "doctor-report-v1",
        ["python", "tools", "packages", "capabilities", "warnings"],
        {
            "python": {"type": "object", "required": ["version", "executable", "platform"]}, "tools": "object",
            "packages": "object", "capabilities": "object", "warnings": "array",
        },
    ),
    _report(
        "repository-suite-report-v1",
        ["image", "matched", "cases", "proof"],
        {"image": "string", "matched": "boolean", "proof": "boolean", "cases": "array"},
    ),
    _report(
        "repository-suite-discovery-v1",
        ["root", "candidates"],
        {"root": "string", "candidates": "array"},
    ),
    _report(
        "assess-report-v1",
        ["root", "target_language", "summary", "ranked_blockers", "suite_candidates", "recommendations"],
        {
            "root": "string", "target_language": {"type": ["string", "null"]}, "summary": "object",
            "ranked_blockers": "array", "suite_candidates": "array", "recommendations": "array",
        },
    ),
    _report(
        "scalar-mir-v1",
        ["functions"],
        {"functions": "object"},
    ),
    _report(
        "scalar-mir-v2",
        ["functions"],
        {"functions": "object"},
    ),
    _report(
        "umig-lir-v1",
        ["ir_version", "name", "source_contract", "target_contract", "functions", "semantic_digest"],
        {
            "ir_version": "integer", "name": "string", "source_contract": "object", "target_contract": "object",
            "functions": "object", "call_graph": "object", "effects": "object", "semantic_digest": "string",
        },
    ),
    _report(
        "umig-memory-equivalence-v1",
        ["version", "status", "proof_level", "dimensions", "limitations"],
        {
            "version": "integer", "status": "string", "proof_level": "string",
            "dimensions": {"type": "object", "required": ["pointers", "ownership", "aliasing", "lifetimes", "object_mutation"]},
            "limitations": "array",
        },
    ),
    _report(
        "umig-ir-verification-v1",
        ["version", "status"],
        {
            "version": "integer", "status": "string", "before_digest": "string", "after_digest": "string",
            "semantic_variants": "object", "memory_equivalence": "object", "functions": "object",
            "stages": "array",
        },
    ),
    _schema(
        "migration-certificate-v1",
        ["statement", "signature"],
        {
            "statement": {"type": "object", "required": ["schema", "evidence", "artifacts", "artifact_digest"], "properties": {"schema": {"type": "string"}, "evidence": {"type": "object", "required": ["semantic_digest", "provenance_digest", "toolchains", "functions"]}, "artifacts": {"type": "object"}, "artifact_digest": {"type": "string"}}},
            "signature": "string",
        },
    ),
    _report(
        "strangle-plan-v1",
        ["root", "target_language", "step_count", "steps", "authorization"],
        {
            "root": "string", "target_language": "string", "step_count": "integer", "steps": "array",
            "authorization": {"type": "boolean", "const": False},
        },
    ),
    _report(
        "uir-report-v1",
        [
            "fidelity", "experimental", "source_language", "target_language", "source_files", "output_file",
            "output_digest",
        ],
        {
            "fidelity": {"type": "string", "const": "unverified"}, "experimental": "boolean",
            "source_language": "string", "target_language": "string", "source_files": "array",
            "output_file": "string", "output_digest": "string",
        },
    ),
    _report(
        "c-rust-v1",
        ["kind", "status", "inputs", "functions", "tables", "files", "proof"],
        {
            "kind": "string", "status": "string", "inputs": "array", "functions": "object", "tables": "array",
            "structs": "array", "enums": "array", "c_abi": "boolean", "files": "object", "comparison": "object",
            "proof": "boolean",
        },
    ),
    _report(
        "uir-repo-report-v1",
        [
            "source_dir", "output_dir", "source_language", "target_language", "total_files", "migrated_files",
            "failed_files", "files",
        ],
        {
            "source_dir": "string", "output_dir": "string", "source_language": "string",
            "target_language": "string", "total_files": "integer", "migrated_files": "integer",
            "failed_files": "integer", "files": "array",
        },
    ),
    _report(
        "strangle-execution-v1",
        ["root", "output", "target_language", "dry_run", "status", "step_count", "steps", "proof"],
        {
            "root": "string", "output": "string", "target_language": "string", "dry_run": "boolean",
            "status": "string", "step_count": "integer", "steps": "array", "proof": "boolean",
        },
    ),
    _route("c-cpp-v1", "c", "cpp"),
    _route("java-python-v1", "java", "python"),
    _route("ts-python-v1", None, "python"),
    _route("csharp-java-v1", "csharp", "java"),
    _route("cpp-csharp-v1", "cpp", "csharp"),
    _route("rust-c-v1", "rust", "c"),
    _route("rust-cpp-v1", "rust", "cpp"),
    _route("c-python-v1", "c", "python"),
    _route("rust-java-v1", "rust", "java"),
    _route("python-java-v1", "python", "java"),
    _route("py-target-v1", "python", None),
    _route("java-csharp-v1", "java", "csharp"),
    _route("dynamic-v1", None, None),
    _route("composed-v1", None, None),
    _report(
        "migrate-plan-v1",
        ["mode", "valid", "source", "target", "tier", "reasons", "proof"],
        {"mode": "string", "valid": "boolean", "source": "string", "target": "string", "tier": {"type": ["string", "null"]}, "reasons": "array", "proof": "boolean"},
    ),
    _report(
        "chained-plan-v1",
        ["source", "pivot", "target", "valid", "reasons", "direct_route_available", "alternative_pivots", "hops", "proof"],
        {"source": "string", "pivot": "string", "target": "string", "valid": "boolean", "reasons": "array", "direct_route_available": "boolean", "alternative_pivots": "array", "hops": "array", "proof": "boolean"},
    ),
    _report(
        "route-oracle-v1",
        ["route", "source_language", "target_language", "trusted", "mode", "generator", "total_seeds", "counts", "zero_silent_mismatch", "elapsed_s", "reproducers", "results"],
        {"route": "string", "source_language": "string", "target_language": "string", "trusted": "boolean", "mode": "string", "generator": "string", "total_seeds": "integer", "counts": "object", "zero_silent_mismatch": "boolean", "elapsed_s": "number", "reproducers": "array", "results": "array"},
    ),
    _report(
        "umig-oracle-nightly-v1",
        ["timestamp", "mode", "engine", "toolchains", "unavailable", "totals", "directions", "total_mismatches"],
        {"timestamp": "string", "mode": "string", "engine": "string", "toolchains": "object", "unavailable": "array", "totals": "object", "directions": "array", "total_mismatches": "integer"},
    ),
    _report(
        "umig-verify-functions-v1",
        ["summary"],
        {"summary": "object"},
    ),
    _report(
        "uir-verification-v1",
        ["solver", "scope", "functions"],
        {"solver": "string", "scope": "string", "functions": "object"},
    ),
    _report(
        "c-rust-static-analysis-v1",
        ["frontend", "memory_recommendation", "flat_reasons", "functions", "summary", "authorization"],
        {"frontend": "string", "memory_recommendation": "string", "flat_reasons": "array", "functions": "object", "summary": "object", "authorization": "boolean"},
    ),
    _report(
        "polish-report-v1",
        ["status", "proof", "gate", "dry_run", "published", "files_changed", "gates"],
        {"status": "string", "proof": "boolean", "gate": {"type": ["string", "null"]}, "dry_run": "boolean", "published": "boolean", "files_changed": "array", "gates": {"type": ["array", "object"]}},
    ),
    _report(
        "polish-layer3-report-v1",
        ["status", "proof", "language", "provider", "model_calls", "base_sha256", "patch_sha256", "output_sha256", "files_changed", "accepted_count", "reverted_count", "functions"],
        {"status": "string", "proof": "boolean", "language": "string", "provider": "string", "model_calls": "integer", "base_sha256": "string", "patch_sha256": "string", "output_sha256": "string", "files_changed": "array", "accepted_count": "integer", "reverted_count": "integer", "functions": "array"},
    ),
    _report(
        "polish-manifest-v1",
        ["language", "provider", "base_sha256", "patch_sha256", "output_sha256", "changed_files", "files", "proof"],
        {"language": "string", "provider": "string", "base_sha256": "string", "patch_sha256": "string", "output_sha256": "string", "changed_files": "array", "files": {"type": ["array", "object"]}, "proof": "boolean"},
    ),
    _report(
        "polish-replay-report-v1",
        ["status", "provider", "model_calls", "proof", "manifest_verified", "base_sha256", "patch_sha256", "output_sha256", "files_changed", "output"],
        {"status": "string", "provider": "string", "model_calls": "integer", "proof": "boolean", "manifest_verified": "boolean", "base_sha256": "string", "patch_sha256": "string", "output_sha256": "string", "files_changed": "array", "output": "string"},
    ),
)}

_PY_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}


def _matches_type(value: object, expected: str | list[str]) -> bool:
    allowed = expected if isinstance(expected, list) else [expected]
    for kind in allowed:
        if kind == "integer" and isinstance(value, bool):
            continue
        if kind == "number" and isinstance(value, bool):
            continue
        py_ty = _PY_TYPES.get(kind)
        if py_ty is not None and isinstance(value, py_ty):
            return True
    return False


def _validate_node(value: object, schema: dict, path: str, errors: list[str]) -> None:
    expected = schema.get("type")
    if expected is not None and not _matches_type(value, expected):
        target = f"field {path!r}" if path else "root"
        errors.append(f"{target} must have type {expected}")
        return
    if "const" in schema and value != schema["const"]:
        target = f"field {path!r}" if path else "root"
        errors.append(f"{target} must equal {schema['const']!r}")
    if not isinstance(value, dict):
        return
    for req in schema.get("required", []):
        if req not in value:
            fq = f"{path}.{req}" if path else req
            errors.append(f"missing required field: {fq}")
    for key, prop in schema.get("properties", {}).items():
        if key not in value or not isinstance(prop, dict):
            continue
        fq = f"{path}.{key}" if path else key
        _validate_node(value[key], prop, fq, errors)


def validate_against_schema(data: object, schema_name: str) -> list[str]:
    """Validate a parsed JSON document against a named schema, returning any errors."""
    schema = SCHEMAS.get(schema_name)
    if schema is None:
        return [f"unknown schema: {schema_name}"]
    errors: list[str] = []
    _validate_node(data, schema, "", errors)
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig schema", description=__doc__)
    parser.add_argument("name", nargs="?", help="Schema name to print or validate against")
    parser.add_argument("--list", action="store_true", help="List available schemas")
    parser.add_argument("--validate", type=Path, help="Validate a JSON file against the named schema")
    args = parser.parse_args(argv)

    if args.list or not args.name:
        for name in sorted(SCHEMAS):
            print(name)
        return 0 if args.list else 2

    if args.name not in SCHEMAS:
        print(f"unknown schema: {args.name!r} (run `umig schema --list`)", file=sys.stderr)
        return 2

    if args.validate is not None:
        try:
            raw = read_bounded_bytes(args.validate, 16 * 1024 * 1024, reject_links=True, error_cls=ValueError)
            doc = parse_manifest(raw.decode("utf-8-sig"))
        except (OSError, ValueError, RecursionError) as exc:
            print(f"schema validation rejected: {exc}", file=sys.stderr)
            return 2
        errs = validate_against_schema(doc, args.name)
        if errs:
            for err in errs:
                print(err, file=sys.stderr)
            return 1
        print(f"valid {args.name}")
        return 0

    print(json.dumps(SCHEMAS[args.name], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
