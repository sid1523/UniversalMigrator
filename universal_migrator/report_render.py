"""Render Universal Migrator JSON reports and certificates to Markdown or HTML."""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

from universal_migrator.io import parse_manifest, read_bounded_bytes, write_new_file


def _render_suite_md(data: dict) -> list[str]:
    lines = [
        "# Repository Suite Verification Report",
        "",
        f"- **Image:** `{data.get('image', '')}`",
        f"- **Matched:** `{data.get('matched')}`",
        f"- **Proof:** `{data.get('proof', False)}`",
        "",
        "| Case | Mode | Matched | Original | Target |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case in data.get("cases", []):
        orig = case.get("original", {})
        tgt = case.get("target", {})
        lines.append(
            f"| `{case.get('id', '')}` | `{case.get('comparison', '')}` | `{case.get('matched')}` "
            f"| `{orig.get('status')}` (exit {orig.get('exit_code')}) "
            f"| `{tgt.get('status')}` (exit {tgt.get('exit_code')}) |"
        )
    return lines


def _render_doctor_md(data: dict) -> list[str]:
    py = data.get("python", {})
    lines = [
        "# Universal Migrator Doctor Report",
        "",
        f"- **Python:** `{py.get('version', '')}` (`{py.get('platform', '')}`)",
        "",
        "| Capability | Ready | Requires |",
        "| --- | --- | --- |",
    ]
    for cap, info in sorted(data.get("capabilities", {}).items()):
        reqs = ", ".join(info.get("requires", []))
        lines.append(f"| `{cap}` | `{info.get('ready')}` | `{reqs}` |")
    warnings = data.get("warnings", [])
    if warnings:
        lines.extend(["", "## Warnings", ""])
        lines.extend(f"- {w}" for w in warnings)
    return lines


def _render_assess_md(data: dict) -> list[str]:
    summary = data.get("summary", {})
    lines = [
        "# Migration Readiness Assessment",
        "",
        f"- **Root:** `{data.get('root', '')}`",
        f"- **Target language:** `{data.get('target_language') or 'unspecified'}`",
        f"- **Targets:** `{summary.get('target_count', 0)}`",
        f"- **Total diagnostics:** `{summary.get('total_diagnostics', 0)}`",
        f"- **Suite candidates:** `{summary.get('suite_candidate_count', 0)}`",
    ]
    blockers = data.get("ranked_blockers", [])
    if blockers:
        lines.extend(["", "## Ranked Blockers", "", "| Code | Count | Capability Gap | Suggested Adaptation |", "| --- | ---: | --- | --- |"])
        for b in blockers:
            lines.append(
                f"| `{b.get('code', '')}` | {b.get('count', 0)} | `{b.get('capability_gap', '')}` | {b.get('suggested_adaptation', '')} |"
            )
    recs = data.get("recommendations", [])
    if recs:
        lines.extend(["", "## Recommendations", ""])
        lines.extend(f"- {r}" for r in recs)
    return lines


def _render_strangle_plan_md(data: dict) -> list[str]:
    lines = [
        "# Incremental Strangler Migration Plan",
        "",
        f"- **Root:** `{data.get('root', '')}`",
        f"- **Target language:** `{data.get('target_language', '')}`",
        f"- **Steps:** `{data.get('step_count', 0)}`",
        f"- **Authorization:** `{data.get('authorization', False)}`",
    ]
    steps = data.get("steps", [])
    if steps:
        lines.extend(["", "| Step | Wave | Targets | Route | Blockers |", "| ---: | ---: | --- | --- | --- |"])
        for step in steps:
            targets = ", ".join(f"`{t}`" for t in step.get("targets", []))
            blockers = ", ".join(f"`{b}`" for b in step.get("blockers", [])) or "none"
            lines.append(
                f"| {step.get('step', '')} | {step.get('wave', '')} | {targets} "
                f"| `{step.get('suggested_route', '')}` | {blockers} |"
            )
    return lines


def _render_uir_md(data: dict) -> list[str]:
    lines = [
        "# UIR Experimental Migration Report",
        "",
        f"- **Fidelity:** `{data.get('fidelity', 'unverified')}`",
        f"- **Experimental:** `{data.get('experimental', True)}`",
        f"- **Direction:** `{data.get('source_language', '')}` -> `{data.get('target_language', '')}`",
        f"- **Output file:** `{data.get('output_file', '')}`",
        f"- **Output SHA-256:** `{data.get('output_digest', '')}`",
    ]
    lir_ver = data.get("lir_verification")
    if isinstance(lir_ver, dict):
        lines.extend([
            "",
            "## LIR Transformation Verification",
            "",
            f"- **Status:** `{lir_ver.get('status', '')}`",
            f"- **Chain continuous:** `{lir_ver.get('chain_continuous', '')}`",
            f"- **Stages:** `{lir_ver.get('stage_count', len(lir_ver.get('stages', [])))}`",
        ])
    return lines


def _render_memory_equiv_md(data: dict) -> list[str]:
    lines = [
        "# Memory-Model Equivalence Report",
        "",
        f"- **Status:** `{data.get('status', '')}`",
        f"- **Proof level:** `{data.get('proof_level', '')}`",
        "",
        "| Dimension | Status | Violations |",
        "| --- | --- | ---: |",
    ]
    for dim, info in sorted(data.get("dimensions", {}).items()):
        lines.append(f"| `{dim}` | `{info.get('status', '')}` | {len(info.get('violations', []))} |")
    return lines


def _render_ir_verify_md(data: dict) -> list[str]:
    lines = [
        "# IR Transformation Verification Report",
        "",
        f"- **Status:** `{data.get('status', '')}`",
    ]
    if "chain_continuous" in data:
        lines.append(f"- **Chain continuous:** `{data.get('chain_continuous')}`")
    stages = data.get("stages")
    if isinstance(stages, list) and stages:
        lines.extend(["", "| Stage | Status | Chain | Memory |", "| --- | --- | --- | --- |"])
        for st in stages:
            mem_status = (st.get("memory_equivalence") or {}).get("status", "")
            lines.append(
                f"| `{st.get('stage', '')}` | `{st.get('status', '')}` "
                f"| `{st.get('chain_continuity', 'OK')}` | `{mem_status}` |"
            )
    elif isinstance(data.get("semantic_variants"), dict):
        lines.extend(["", "| Semantic Variant | Status |", "| --- | --- |"])
        for name, info in sorted(data["semantic_variants"].items()):
            lines.append(f"| `{name}` | `{info.get('status', '')}` |")
    return lines


def _render_lir_md(data: dict) -> list[str]:
    sc = data.get("source_contract", {})
    tc = data.get("target_contract", {})
    lines = [
        "# Unified Native/Managed LIR Summary",
        "",
        f"- **Module:** `{data.get('name', '')}`",
        f"- **Direction:** `{sc.get('language', '')}` (`{sc.get('runtime_model', '')}`) -> `{tc.get('language', '')}` (`{tc.get('runtime_model', '')}`)",
        f"- **Semantic digest:** `{data.get('semantic_digest', '')}`",
        f"- **Functions:** `{len(data.get('functions', {}))}`",
    ]
    return lines


def _render_generic_md(data: object) -> list[str]:
    lines = ["# Universal Migrator Report", ""]
    if isinstance(data, dict):
        if "schema" in data:
            lines.append(f"- **Schema:** `{data['schema']}`")
        for key in ("status", "source_language", "target_language", "matched", "ir_digest", "semantic_digest", "artifact_digest"):
            if key in data:
                lines.append(f"- **{key}:** `{data[key]}`")
        summary = data.get("summary")
        if isinstance(summary, dict):
            lines.extend(["", "## Summary", ""])
            for k, v in sorted(summary.items()):
                lines.append(f"- `{k}`: `{v}`")
        diagnostics = data.get("diagnostics")
        if isinstance(diagnostics, list) and diagnostics:
            lines.extend(["", "## Diagnostics", ""])
            for item in diagnostics[:100]:
                if isinstance(item, dict):
                    lines.append(f"- `{item.get('code', 'DIAG')}`: {item.get('message', item.get('detail', ''))}")
                else:
                    lines.append(f"- `{item}`")
    return lines


def render_markdown(data: object) -> str:
    """Render a parsed JSON report or certificate as Markdown."""
    if isinstance(data, dict):
        schema = data.get("schema")
        if schema == "repository-suite-report-v1":
            lines = _render_suite_md(data)
        elif schema == "doctor-report-v1":
            lines = _render_doctor_md(data)
        elif schema == "assess-report-v1":
            lines = _render_assess_md(data)
        elif schema == "strangle-plan-v1":
            lines = _render_strangle_plan_md(data)
        elif schema == "uir-report-v1":
            lines = _render_uir_md(data)
        elif schema == "umig-ir-verification-v1":
            lines = _render_ir_verify_md(data)
        elif schema == "umig-memory-equivalence-v1":
            lines = _render_memory_equiv_md(data)
        elif schema == "umig-lir-v1":
            lines = _render_lir_md(data)
        else:
            lines = _render_generic_md(data)
    else:
        lines = _render_generic_md(data)
    return "\n".join(lines) + "\n"


def render_html(data: object) -> str:
    """Render a parsed JSON report or certificate as escaped self-contained HTML."""
    md = render_markdown(data)
    escaped_body = html.escape(md)
    title = "Universal Migrator Report"
    if isinstance(data, dict) and data.get("schema"):
        title = f"{title} ({data['schema']})"
    rows_html = []
    if isinstance(data, dict):
        for k, v in sorted(data.items()):
            if isinstance(v, (str, int, float, bool)) or v is None:
                rows_html.append(
                    f"<tr><th>{html.escape(str(k))}</th><td><code>{html.escape(str(v))}</code></td></tr>"
                )
    table = f"<table>{''.join(rows_html)}</table>" if rows_html else ""
    return (
        "<!DOCTYPE html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>{html.escape(title)}</title>\n"
        "<style>"
        "body{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;line-height:1.5;}"
        "table{border-collapse:collapse;width:100%;margin:1rem 0;}"
        "th,td{border:1px solid #d0d7de;padding:0.4rem 0.6rem;text-align:left;}"
        "th{background:#f6f8fa;}"
        "pre{background:#f6f8fa;padding:1rem;border-radius:6px;overflow-x:auto;}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>{html.escape(title)}</h1>\n"
        f"{table}\n"
        f"<h2>Summary</h2>\n<pre>{escaped_body}</pre>\n"
        "</body>\n</html>\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig render-report", description=__doc__)
    parser.add_argument("input", type=Path, help="Input JSON report or certificate file")
    parser.add_argument("-o", "--output", type=Path, help="Output file path (new file; defaults to stdout)")
    parser.add_argument("--format", choices=("md", "html"), default="md", help="Output format")
    args = parser.parse_args(argv)
    try:
        raw = read_bounded_bytes(args.input, 16 * 1024 * 1024, reject_links=True, error_cls=ValueError)
        data = parse_manifest(raw.decode("utf-8-sig"))
        rendered = render_html(data) if args.format == "html" else render_markdown(data)
        if args.output is not None:
            write_new_file(args.output, rendered.encode("utf-8"))
        else:
            sys.stdout.write(rendered)
        return 0
    except (OSError, ValueError, RecursionError) as exc:
        print(f"render-report rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
