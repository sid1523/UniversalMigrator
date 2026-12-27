"""JSON Schema definitions and structural validator for Universal Migrator reports."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from universal_migrator.io import parse_manifest, read_bounded_bytes

SCHEMAS: dict[str, dict] = {
    "doctor-report-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "doctor-report-v1",
        "type": "object",
        "required": ["schema", "python", "tools", "packages", "capabilities", "warnings"],
        "properties": {
            "schema": {"type": "string", "const": "doctor-report-v1"},
            "python": {"type": "object", "required": ["version", "executable", "platform"]},
            "tools": {"type": "object"},
            "packages": {"type": "object"},
            "capabilities": {"type": "object"},
            "warnings": {"type": "array"},
        },
    },
    "repository-suite-report-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "repository-suite-report-v1",
        "type": "object",
        "required": ["schema", "image", "matched", "cases", "proof"],
        "properties": {
            "schema": {"type": "string", "const": "repository-suite-report-v1"},
            "image": {"type": "string"},
            "matched": {"type": "boolean"},
            "proof": {"type": "boolean"},
            "cases": {"type": "array"},
        },
    },
    "repository-suite-discovery-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "repository-suite-discovery-v1",
        "type": "object",
        "required": ["schema", "root", "candidates"],
        "properties": {
            "schema": {"type": "string", "const": "repository-suite-discovery-v1"},
            "root": {"type": "string"},
            "candidates": {"type": "array"},
        },
    },
    "assess-report-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "assess-report-v1",
        "type": "object",
        "required": ["schema", "root", "target_language", "summary", "ranked_blockers", "suite_candidates", "recommendations"],
        "properties": {
            "schema": {"type": "string", "const": "assess-report-v1"},
            "root": {"type": "string"},
            "target_language": {"type": ["string", "null"]},
            "summary": {"type": "object"},
            "ranked_blockers": {"type": "array"},
            "suite_candidates": {"type": "array"},
            "recommendations": {"type": "array"},
        },
    },
    "scalar-mir-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "scalar-mir-v1",
        "type": "object",
        "required": ["schema", "functions"],
        "properties": {
            "schema": {"type": "string", "const": "scalar-mir-v1"},
            "functions": {"type": "object"},
        },
    },
    "scalar-mir-v2": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "scalar-mir-v2",
        "type": "object",
        "required": ["schema", "functions"],
        "properties": {
            "schema": {"type": "string", "const": "scalar-mir-v2"},
            "functions": {"type": "object"},
        },
    },
    "umig-lir-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "umig-lir-v1",
        "type": "object",
        "required": ["schema", "ir_version", "name", "source_contract", "target_contract", "functions", "semantic_digest"],
        "properties": {
            "schema": {"type": "string", "const": "umig-lir-v1"},
            "ir_version": {"type": "integer"},
            "name": {"type": "string"},
            "source_contract": {"type": "object"},
            "target_contract": {"type": "object"},
            "functions": {"type": "object"},
            "call_graph": {"type": "object"},
            "effects": {"type": "object"},
            "semantic_digest": {"type": "string"},
        },
    },
    "umig-memory-equivalence-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "umig-memory-equivalence-v1",
        "type": "object",
        "required": ["schema", "version", "status", "proof_level", "dimensions", "limitations"],
        "properties": {
            "schema": {"type": "string", "const": "umig-memory-equivalence-v1"},
            "version": {"type": "integer"},
            "status": {"type": "string"},
            "proof_level": {"type": "string"},
            "dimensions": {
                "type": "object",
                "required": ["pointers", "ownership", "aliasing", "lifetimes", "object_mutation"],
            },
            "limitations": {"type": "array"},
        },
    },
    "umig-ir-verification-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "umig-ir-verification-v1",
        "type": "object",
        "required": ["schema", "version", "status"],
        "properties": {
            "schema": {"type": "string", "const": "umig-ir-verification-v1"},
            "version": {"type": "integer"},
            "status": {"type": "string"},
            "before_digest": {"type": "string"},
            "after_digest": {"type": "string"},
            "semantic_variants": {"type": "object"},
            "memory_equivalence": {"type": "object"},
            "functions": {"type": "object"},
            "stages": {"type": "array"},
        },
    },
    "migration-certificate-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "migration-certificate-v1",
        "type": "object",
        "required": ["statement", "signature"],
        "properties": {
            "statement": {
                "type": "object",
                "required": ["schema", "evidence", "artifacts", "artifact_digest"],
                "properties": {
                    "schema": {"type": "string"},
                    "evidence": {
                        "type": "object",
                        "required": ["semantic_digest", "provenance_digest", "toolchains", "functions"],
                    },
                    "artifacts": {"type": "object"},
                    "artifact_digest": {"type": "string"},
                },
            },
            "signature": {"type": "string"},
        },
    },
    "strangle-plan-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "strangle-plan-v1",
        "type": "object",
        "required": ["schema", "root", "target_language", "step_count", "steps", "authorization"],
        "properties": {
            "schema": {"type": "string", "const": "strangle-plan-v1"},
            "root": {"type": "string"},
            "target_language": {"type": "string"},
            "step_count": {"type": "integer"},
            "steps": {"type": "array"},
            "authorization": {"type": "boolean", "const": False},
        },
    },
    "uir-report-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "uir-report-v1",
        "type": "object",
        "required": [
            "schema", "fidelity", "experimental", "source_language",
            "target_language", "source_files", "output_file", "output_digest",
        ],
        "properties": {
            "schema": {"type": "string", "const": "uir-report-v1"},
            "fidelity": {"type": "string", "const": "unverified"},
            "experimental": {"type": "boolean"},
            "source_language": {"type": "string"},
            "target_language": {"type": "string"},
            "source_files": {"type": "array"},
            "output_file": {"type": "string"},
            "output_digest": {"type": "string"},
        },
    },
    "c-rust-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "c-rust-v1",
        "type": "object",
        "required": ["schema", "kind", "status", "inputs", "functions", "tables", "files", "proof"],
        "properties": {
            "schema": {"type": "string", "const": "c-rust-v1"},
            "kind": {"type": "string"},
            "status": {"type": "string"},
            "inputs": {"type": "array"},
            "functions": {"type": "object"},
            "tables": {"type": "array"},
            "structs": {"type": "array"},
            "enums": {"type": "array"},
            "c_abi": {"type": "boolean"},
            "files": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "uir-repo-report-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "uir-repo-report-v1",
        "type": "object",
        "required": [
            "schema", "source_dir", "output_dir", "source_language", "target_language",
            "total_files", "migrated_files", "failed_files", "files",
        ],
        "properties": {
            "schema": {"type": "string", "const": "uir-repo-report-v1"},
            "source_dir": {"type": "string"},
            "output_dir": {"type": "string"},
            "source_language": {"type": "string"},
            "target_language": {"type": "string"},
            "total_files": {"type": "integer"},
            "migrated_files": {"type": "integer"},
            "failed_files": {"type": "integer"},
            "files": {"type": "array"},
        },
    },
    "strangle-execution-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "strangle-execution-v1",
        "type": "object",
        "required": [
            "schema", "root", "output", "target_language",
            "dry_run", "status", "step_count", "steps", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "strangle-execution-v1"},
            "root": {"type": "string"},
            "output": {"type": "string"},
            "target_language": {"type": "string"},
            "dry_run": {"type": "boolean"},
            "status": {"type": "string"},
            "step_count": {"type": "integer"},
            "steps": {"type": "array"},
            "proof": {"type": "boolean"},
        },
    },
    "java-python-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "java-python-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "java-python-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "java"},
            "target_language": {"type": "string", "const": "python"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "ts-python-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "ts-python-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "ts-python-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string"},
            "target_language": {"type": "string", "const": "python"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "csharp-java-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "csharp-java-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "csharp-java-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "csharp"},
            "target_language": {"type": "string", "const": "java"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "cpp-csharp-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "cpp-csharp-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "cpp-csharp-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "cpp"},
            "target_language": {"type": "string", "const": "csharp"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "rust-c-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rust-c-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "rust-c-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "rust"},
            "target_language": {"type": "string", "const": "c"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "rust-cpp-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rust-cpp-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "rust-cpp-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "rust"},
            "target_language": {"type": "string", "const": "cpp"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "c-python-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "c-python-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "c-python-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "c"},
            "target_language": {"type": "string", "const": "python"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "rust-java-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rust-java-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "rust-java-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "rust"},
            "target_language": {"type": "string", "const": "java"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "python-java-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "python-java-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "python-java-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "python"},
            "target_language": {"type": "string", "const": "java"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
    "py-target-v1": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "py-target-v1",
        "type": "object",
        "required": [
            "schema", "status", "source_language", "target_language",
            "frontend", "files", "traps", "errors", "proof",
        ],
        "properties": {
            "schema": {"type": "string", "const": "py-target-v1"},
            "status": {"type": "string"},
            "source_language": {"type": "string", "const": "python"},
            "target_language": {"type": "string"},
            "frontend": {"type": "string"},
            "files": {"type": "array"},
            "traps": {"type": "object"},
            "errors": {"type": "array"},
            "counts": {"type": "object"},
            "comparison": {"type": "object"},
            "proof": {"type": "boolean"},
        },
    },
}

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
