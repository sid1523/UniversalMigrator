"""ABI struct layout verification bridging `c_rust` FFI structs with `record_layout.py`.

Extracts scalar and fixed-array struct schemas from C headers/sources and Rust
``#[repr(C)]`` FFI definitions, runs actual C (``clang``/``gcc``) and ``rustc``
layout probes via :mod:`compiler_pipeline.native.record_layout`, and fails closed
with :class:`CRustError` on any detected size, alignment, or field-offset mismatch.
"""
from __future__ import annotations

import re
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

import compiler_pipeline.native.record_layout as record_layout
import compiler_pipeline.native.semantic_core as s
from compiler_pipeline.native.record_layout import Field, Record
from compiler_pipeline.routes.conformance import find_tool
from compiler_pipeline.scalar_ir import host_abi

_C_TO_RECORD_TYPE: dict[str, str] = {
    "int8_t": "i8",
    "signed char": "i8",
    "char": "i8",
    "uint8_t": "u8",
    "unsigned char": "u8",
    "int16_t": "i16",
    "short": "i16",
    "short int": "i16",
    "signed short": "i16",
    "signed short int": "i16",
    "uint16_t": "u16",
    "unsigned short": "u16",
    "unsigned short int": "u16",
    "int32_t": "i32",
    "int": "i32",
    "signed": "i32",
    "signed int": "i32",
    "uint32_t": "u32",
    "unsigned": "u32",
    "unsigned int": "u32",
    "int64_t": "i64",
    "long long": "i64",
    "long long int": "i64",
    "signed long long": "i64",
    "signed long long int": "i64",
    "uint64_t": "u64",
    "unsigned long long": "u64",
    "unsigned long long int": "u64",
    "float": "f32",
    "double": "f64",
}

_RUST_RECORD_TYPES: frozenset[str] = frozenset(record_layout._C)

_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_C_TYPEDEF_STRUCT_RE = re.compile(
    r"\btypedef\s+struct(?:\s+([A-Za-z_][A-Za-z_0-9]*))?\s*\{([^{}]*)\}\s*([A-Za-z_][A-Za-z_0-9]*)\s*;",
    re.DOTALL,
)
_C_STRUCT_RE = re.compile(
    r"\bstruct\s+([A-Za-z_][A-Za-z_0-9]*)\s*\{([^{}]*)\}\s*;",
    re.DOTALL,
)
_RUST_REPR_C_STRUCT_RE = re.compile(
    r"#\[\s*repr\s*\(\s*C\s*\)\s*\](?:\s*#\[[^\]]*\])*\s*(?:pub(?:\([^)]*\))?\s+)?struct\s+([A-Za-z_][A-Za-z_0-9]*)\s*\{([^{}]*)\}",
    re.DOTALL,
)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")


def _strip_comments(text: str) -> str:
    return _COMMENT_RE.sub(" ", text)


def _normalize_c_type(raw: str) -> str | None:
    tokens = [tok for tok in raw.strip().split() if tok not in ("const", "restrict")]
    if not tokens:
        return None
    return _C_TO_RECORD_TYPE.get(" ".join(tokens))


def _parse_c_struct_fields(body: str) -> tuple[list[Field] | None, str | None]:
    fields: list[Field] = []
    seen: set[str] = set()
    for raw_stmt in body.split(";"):
        stmt = raw_stmt.strip()
        if not stmt:
            continue
        if ":" in stmt:
            return None, "bitfield_unsupported"
        if "*" in stmt:
            return None, "pointer_field_unsupported"
        if "(" in stmt or ")" in stmt:
            return None, "function_pointer_unsupported"
        if "struct " in stmt or "union " in stmt or "enum " in stmt:
            return None, "nested_aggregate_or_enum_unsupported"
        # Handle comma-separated declarators sharing one base type, e.g. `int a, b[4]`.
        parts = [p.strip() for p in stmt.split(",")]
        first = parts[0]
        # Extract base type + first declarator.
        m_first = re.match(r"^(.*\S)\s+([A-Za-z_][A-Za-z_0-9]*(?:\s*\[[^\]]*\])*)$", first)
        if not m_first:
            return None, f"unparsed_field:{stmt}"
        base_raw, first_decl = m_first.group(1), m_first.group(2)
        rec_ty = _normalize_c_type(base_raw)
        if rec_ty is None:
            return None, f"unsupported_field_type:{base_raw.strip()}"
        decls = [first_decl, *parts[1:]]
        for decl in decls:
            m_arr = re.match(r"^([A-Za-z_][A-Za-z_0-9]*)\s*(?:\[\s*([0-9]+)\s*\])?$", decl.strip())
            if not m_arr:
                return None, f"unsupported_declarator:{decl.strip()}"
            fname = m_arr.group(1)
            count_s = m_arr.group(2)
            if not _IDENT_RE.match(fname) or fname in seen:
                return None, f"invalid_or_duplicate_field:{fname}"
            seen.add(fname)
            count = int(count_s) if count_s is not None else None
            if count is not None and not (1 <= count <= 1_000_000):
                return None, f"array_length_out_of_range:{fname}[{count}]"
            fields.append(Field(name=fname, type=rec_ty, count=count))
    if not fields:
        return None, "empty_struct"
    return fields, None


def extract_c_records(c_text: str) -> tuple[list[Record], list[dict[str, str]]]:
    """Extract scalar/fixed-array C struct definitions into ``record_layout.Record`` values."""
    clean = _strip_comments(c_text)
    records: list[Record] = []
    skipped: list[dict[str, str]] = []
    seen_names: set[str] = set()

    matches: list[tuple[int, str, str]] = []
    for m in _C_TYPEDEF_STRUCT_RE.finditer(clean):
        name = m.group(1) or m.group(3)
        matches.append((m.start(), name, m.group(2)))
    for m in _C_STRUCT_RE.finditer(clean):
        # Skip if already captured as part of a `typedef struct`.
        prefix = clean[max(0, m.start() - 16):m.start()]
        if re.search(r"\btypedef\s*$", prefix):
            continue
        matches.append((m.start(), m.group(1), m.group(2)))

    matches.sort(key=lambda item: item[0])
    for _, name, body in matches:
        if name in seen_names:
            continue
        seen_names.add(name)
        fields, reason = _parse_c_struct_fields(body)
        if reason is not None or fields is None:
            skipped.append({"name": name, "reason": reason or "unsupported"})
            continue
        try:
            rec = Record(name=name, fields=tuple(fields))
            record_layout.emit(rec, "c")
        except s.SemanticError as exc:
            skipped.append({"name": name, "reason": f"{exc.code}:{exc.detail}"})
            continue
        records.append(rec)
    return records, skipped


def extract_rust_repr_c_records(rust_text: str) -> tuple[list[Record], list[dict[str, str]]]:
    """Extract ``#[repr(C)]`` Rust structs into ``record_layout.Record`` values."""
    clean = _strip_comments(rust_text)
    records: list[Record] = []
    skipped: list[dict[str, str]] = []
    seen_names: set[str] = set()

    for m in _RUST_REPR_C_STRUCT_RE.finditer(clean):
        name, body = m.group(1), m.group(2)
        if name in seen_names:
            continue
        seen_names.add(name)
        fields: list[Field] = []
        seen_fields: set[str] = set()
        skip_reason: str | None = None
        for raw_item in body.split(","):
            item = raw_item.strip()
            if not item:
                continue
            item = re.sub(r"^(?:pub(?:\([^)]*\))?\s+)", "", item)
            if ":" not in item:
                skip_reason = f"unparsed_rust_field:{item}"
                break
            raw_fname, raw_ty = item.split(":", 1)
            fname = raw_fname.strip()
            if fname.startswith("r#"):
                fname = fname[2:]
            ty_s = raw_ty.strip()
            count: int | None = None
            m_arr = re.match(r"^\[\s*([A-Za-z0-9_]+)\s*;\s*([0-9]+)\s*\]$", ty_s)
            if m_arr:
                base_ty = m_arr.group(1)
                count = int(m_arr.group(2))
            else:
                base_ty = ty_s
            if base_ty not in _RUST_RECORD_TYPES:
                skip_reason = f"unsupported_rust_field_type:{ty_s}"
                break
            if not _IDENT_RE.match(fname) or fname in seen_fields:
                skip_reason = f"invalid_or_duplicate_field:{fname}"
                break
            if count is not None and not (1 <= count <= 1_000_000):
                skip_reason = f"array_length_out_of_range:{fname}[{count}]"
                break
            seen_fields.add(fname)
            fields.append(Field(name=fname, type=base_ty, count=count))
        if skip_reason is not None or not fields:
            skipped.append({"name": name, "reason": skip_reason or "empty_struct"})
            continue
        try:
            rec = Record(name=name, fields=tuple(fields))
            record_layout.emit(rec, "rust")
        except s.SemanticError as exc:
            skipped.append({"name": name, "reason": f"{exc.code}:{exc.detail}"})
            continue
        records.append(rec)
    return records, skipped


def probe_c_record(
    record: Record,
    profile: s.SemanticProfile,
    *,
    trusted: bool = False,
    timeout: int = 20,
) -> dict[str, object]:
    """Probe C layout using ``record_layout.probe`` (clang) with native ``gcc`` fallback."""
    if not trusted:
        raise s.SemanticError("TRUST_REQUIRED", "native compiler and execution required")
    if find_tool("clang"):
        return record_layout.probe(record, profile, trusted=True, timeout=timeout)
    gcc = find_tool("gcc")
    if not gcc:
        raise s.SemanticError("TOOL_UNAVAILABLE", "clang or gcc")

    code = record_layout.emit(record, "c")
    n = record.name
    code += (
        "#include <stddef.h>\n"
        "#include <stdio.h>\n"
        "int main(void) {\n"
        f'    printf("%zu %zu\\n", sizeof({n}), _Alignof({n}));\n'
        + "".join(f'    printf("%zu\\n", offsetof({n}, {f.name}));\n' for f in record.fields)
        + "    return 0;\n}\n"
    )
    args = [gcc, "-std=c17", "-Wall", "-Wextra", "-Werror"]
    m = s._run([*args, "-dM", "-E", "-x", "c", "-"], input_bytes=b"", timeout=timeout)
    macros = dict(
        re.findall(
            r"^#define (\w+) ([0-9]+)$",
            m["stdout"].decode(errors="replace").replace("\r\n", "\n"),
            re.M,
        )
    )
    expected = {
        "__CHAR_BIT__": 8,
        "__SIZEOF_SHORT__": 2,
        "__SIZEOF_INT__": 4,
        "__SIZEOF_LONG_LONG__": 8,
        "__SIZEOF_LONG__": 8 if profile.abi == "LP64" else 4,
        "__SIZEOF_POINTER__": 4 if profile.abi == "ILP32" else 8,
    }
    if m["returncode"] or any(macros.get(k) != str(v) for k, v in expected.items()):
        raise s.SemanticError("ABI_MISMATCH", profile.abi)
    with tempfile.TemporaryDirectory(prefix="umig-abi-c-") as d:
        src_path = Path(d) / "probe.c"
        src_path.write_text(code, encoding="utf-8")
        exe_path = Path(d) / "probe.exe"
        comp = s._run([*args, str(src_path), "-o", str(exe_path)], timeout=timeout, cwd=d)
        if comp["returncode"] or comp["timeout"]:
            raise s.SemanticError("LAYOUT_COMPILE_FAILED", comp["stderr"].decode(errors="replace")[:4000])
        exe_res = s._run([str(exe_path)], timeout=timeout, cwd=d)
        if exe_res["returncode"] or exe_res["timeout"]:
            raise s.SemanticError("LAYOUT_EXECUTION_FAILED", exe_res["stderr"].decode(errors="replace")[:4000])
        vals = list(map(int, exe_res["stdout"].split()))
    if len(vals) != len(record.fields) + 2:
        raise s.SemanticError("LAYOUT_OUTPUT_INVALID", str(vals))
    return {
        "language": "c",
        "profile": profile.describe(),
        "size": vals[0],
        "alignment": vals[1],
        "offsets": {f.name: v for f, v in zip(record.fields, vals[2:])},
        "compiler": gcc,
    }


def probe_rust_record(
    record: Record,
    profile: s.SemanticProfile,
    *,
    trusted: bool = False,
    timeout: int = 20,
) -> dict[str, object]:
    """Probe Rust ``#[repr(C)]`` layout via ``record_layout.probe``."""
    return record_layout.probe(record, profile, trusted=trusted, timeout=timeout)


def _compare_layouts(c_layout: dict[str, object], rust_layout: dict[str, object]) -> list[str]:
    diffs: list[str] = []
    if c_layout.get("size") != rust_layout.get("size"):
        diffs.append(f"size: c={c_layout.get('size')} != rust={rust_layout.get('size')}")
    if c_layout.get("alignment") != rust_layout.get("alignment"):
        diffs.append(f"alignment: c={c_layout.get('alignment')} != rust={rust_layout.get('alignment')}")
    c_off = c_layout.get("offsets") or {}
    r_off = rust_layout.get("offsets") or {}
    if c_off != r_off:
        all_fields = list(dict.fromkeys([*c_off.keys(), *r_off.keys()]))
        for fname in all_fields:
            if c_off.get(fname) != r_off.get(fname):
                diffs.append(f"offset[{fname}]: c={c_off.get(fname)} != rust={r_off.get(fname)}")
    return diffs


def verify_c_rust_abi_layout(
    *,
    c_header: str | None = None,
    rust_ffi: str | None = None,
    c_sources: Sequence[str | Path] = (),
    records: Sequence[Record] = (),
    trusted: bool = False,
    fail_on_mismatch: bool = True,
    abi: str | None = None,
    probe_c: Callable[..., dict[str, object]] | None = None,
    probe_rust: Callable[..., dict[str, object]] | None = None,
) -> dict[str, object]:
    """Verify C vs Rust ``#[repr(C)]`` struct layouts with real compiler probes.

    Returns a structured dict with ``status`` in ``{"verified", "mismatch", "skipped"}``,
    ``records``, ``mismatches``, and ``skipped_records``. Raises :class:`CRustError`
    on any detected layout mismatch when ``fail_on_mismatch=True``.
    """
    from . import CRustError

    c_recs: list[Record] = list(records)
    skipped_records: list[dict[str, str]] = []
    seen_c: set[str] = {r.name for r in c_recs}

    if c_header is not None:
        extracted, sk = extract_c_records(c_header)
        for rec in extracted:
            if rec.name not in seen_c:
                c_recs.append(rec)
                seen_c.add(rec.name)
        skipped_records.extend(sk)

    for src in c_sources:
        path = Path(src)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        extracted, sk = extract_c_records(text)
        for rec in extracted:
            if rec.name not in seen_c:
                c_recs.append(rec)
                seen_c.add(rec.name)
        skipped_records.extend(sk)

    rust_map: dict[str, Record] = {}
    rust_skipped_names: set[str] = set()
    if rust_ffi is not None:
        r_recs, r_sk = extract_rust_repr_c_records(rust_ffi)
        for rec in r_recs:
            rust_map[rec.name] = rec
        for entry in r_sk:
            rust_skipped_names.add(entry["name"])
            skipped_records.append({"name": entry["name"], "reason": f"rust:{entry['reason']}"})

    if not c_recs:
        return {
            "status": "skipped",
            "reason": "no_supported_repr_c_structs",
            "abi": abi or host_abi(),
            "records": [],
            "mismatches": [],
            "skipped_records": skipped_records,
        }

    custom_probes = probe_c is not None or probe_rust is not None
    if not trusted and not custom_probes:
        raise CRustError("ABI layout verification executes native compiler probes and requires --trusted")

    use_abi = abi or host_abi()
    c_profile = s.SemanticProfile("c", abi=use_abi)
    rust_profile = s.SemanticProfile("rust", abi=use_abi, rust_overflow_checks=True)
    probe_c_fn = probe_c or probe_c_record
    probe_rust_fn = probe_rust or probe_rust_record

    record_results: list[dict[str, object]] = []
    mismatches: list[dict[str, object]] = []

    for c_rec in c_recs:
        if rust_ffi is not None:
            rust_rec = rust_map.get(f"C_{c_rec.name}") or rust_map.get(c_rec.name)
            if rust_rec is None:
                if f"C_{c_rec.name}" in rust_skipped_names or c_rec.name in rust_skipped_names:
                    skipped_records.append({"name": c_rec.name, "reason": "rust_struct_skipped"})
                    continue
                diff_msg = f"missing #[repr(C)] Rust struct for C struct {c_rec.name}"
                mismatch_entry = {
                    "name": c_rec.name,
                    "rust_name": None,
                    "diffs": [diff_msg],
                    "c": None,
                    "rust": None,
                }
                record_results.append({**mismatch_entry, "status": "LAYOUT_MISMATCH"})
                mismatches.append(mismatch_entry)
                continue
        else:
            rust_rec = c_rec

        try:
            c_layout = probe_c_fn(c_rec, c_profile, trusted=trusted)
            rust_layout = probe_rust_fn(rust_rec, rust_profile, trusted=trusted)
        except s.SemanticError as exc:
            raise CRustError(f"ABI layout probe failed for struct {c_rec.name}: {exc}") from exc

        diffs = _compare_layouts(c_layout, rust_layout)
        entry: dict[str, object] = {
            "name": c_rec.name,
            "rust_name": rust_rec.name,
            "status": "LAYOUT_MATCH" if not diffs else "LAYOUT_MISMATCH",
            "c": c_layout,
            "rust": rust_layout,
            "diffs": diffs,
        }
        record_results.append(entry)
        if diffs:
            mismatches.append(
                {
                    "name": c_rec.name,
                    "rust_name": rust_rec.name,
                    "diffs": diffs,
                    "c": c_layout,
                    "rust": rust_layout,
                }
            )

    if mismatches:
        report: dict[str, object] = {
            "status": "mismatch",
            "abi": use_abi,
            "records": record_results,
            "mismatches": mismatches,
            "skipped_records": skipped_records,
        }
        if fail_on_mismatch:
            summary = "; ".join(f"{m['name']} ({', '.join(m['diffs'])})" for m in mismatches)
            raise CRustError(f"ABI layout mismatch detected: {summary}")
        return report

    if not record_results:
        return {
            "status": "skipped",
            "reason": "all_structs_skipped",
            "abi": use_abi,
            "records": [],
            "mismatches": [],
            "skipped_records": skipped_records,
        }

    return {
        "status": "verified",
        "abi": use_abi,
        "records": record_results,
        "mismatches": [],
        "skipped_records": skipped_records,
    }


__all__ = [
    "extract_c_records",
    "extract_rust_repr_c_records",
    "probe_c_record",
    "probe_rust_record",
    "verify_c_rust_abi_layout",
]
