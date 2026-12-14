"""Stable rejection and diagnostic code catalog (`umig explain`)."""
from __future__ import annotations

import argparse
import json
import sys

REJECTION_CODES: dict[str, dict[str, str]] = {
    "SEMANTIC_PATH_UNAVAILABLE": {
        "category": "strict-policy",
        "title": "No strict equivalence-checked lowering for this path",
        "summary": "The requested language pair or mode is outside the strict fixed-width compiler-backed subset.",
        "cause": "Default `umig` rejects unmodeled constructs rather than falling back to unverified portable semantics.",
        "remediation": "Use `umig native` for supported C/C++/Rust functions, or explicitly opt into `--legacy-portable` or `--universal` (unverified).",
        "example": "umig input.py out.rs --from python --to rust --legacy-portable",
    },
    "TOOL_UNAVAILABLE": {
        "category": "environment",
        "title": "Required external compiler or analyzer binary not found",
        "summary": "A required compiler, JDK, .NET SDK, Rust toolchain, or verifier tool is missing from PATH.",
        "cause": "Strict paths never fabricate ASTs or sanitizer passes when the compiler/tool is absent.",
        "remediation": "Run `umig doctor` to inspect missing tools and install the required toolchain.",
        "example": "umig doctor",
    },
    "TOOL_EXECUTION_FAILED": {
        "category": "environment",
        "title": "External compiler or tool invocation failed at OS level",
        "summary": "Launching a configured compiler or analyzer raised an OS error.",
        "cause": "Invalid executable path, missing shared library, or permission error.",
        "remediation": "Verify the tool runs standalone and check `umig doctor` output.",
        "example": "umig doctor --json",
    },
    "COMPILER_REJECTED": {
        "category": "frontend",
        "title": "Source compiler rejected the input translation unit",
        "summary": "Clang, javac, or Roslyn failed to parse or typecheck the source file.",
        "cause": "Syntax error, missing include directory, missing macro definition, or incompatible language standard.",
        "remediation": "Supply `--include-dir` / `--define` / `--cxx-standard` as appropriate and confirm the source compiles standalone.",
        "example": "umig src.c out --from c --to cpp --legacy-portable --cxx-port --include-dir include",
    },
    "INCOMPLETE_MODEL": {
        "category": "analysis",
        "title": "Pointer or semantic model encountered unsupported IR operations",
        "summary": "The analysis encountered instructions outside its sound domain (e.g. aggregate pointers or ptrtoint).",
        "cause": "Unsupported LLVM/IR operations prevent complete sound points-to or semantic authorization.",
        "remediation": "Inspect `unsupported_operations` in the JSON report and restrict the target function to supported scalar/pointer forms.",
        "example": "umig analyze llvm-analyses source.c report-dir --trusted",
    },
    "LIMIT_REACHED": {
        "category": "analysis",
        "title": "Solver or proof budget limit reached",
        "summary": "Inclusion solver or bounded verification hit its iteration or domain cap before converging.",
        "cause": "Constraint graph or integer domain exceeded the configured safety budget.",
        "remediation": "Narrow the target function/domain or increase the explicit solver limit where supported.",
        "example": "umig verify-proof cert.json",
    },
    "LOCK_EDGE_UNRESOLVED": {
        "category": "repository",
        "title": "Lockfile dependency edge could not be resolved",
        "summary": "A package lockfile references a dependency entry that is absent or ambiguous in the repository graph.",
        "cause": "Incomplete lockfile, offline environment mismatch, or non-matching normalized package name.",
        "remediation": "Regenerate the lockfile or supply evaluated dependency evidence (`--cargo-metadata`, `--nuget-assets`).",
        "example": "umig repository ./repo ./out --nuget-assets obj/project.assets.json",
    },
    "REQUIREMENT_UNRESOLVED": {
        "category": "repository",
        "title": "Python requirement specifier cannot be resolved offline",
        "summary": "A requirement line uses an unpinned URL, VCS reference, or unresolvable specifier.",
        "cause": "Offline repository inventory rejects network/VCS dependencies without local evidence.",
        "remediation": "Pin dependencies or isolate pure-Python core modules before migration.",
        "example": "umig repository ./repo ./out",
    },
    "PYTHON_BINDINGS_UNRESOLVED": {
        "category": "repository",
        "title": "Python module bindings or imports could not be statically resolved",
        "summary": "Repository analysis found Python imports or bindings without resolved local targets.",
        "cause": "Third-party packages, dynamic imports, or missing local package roots.",
        "remediation": "Verify package layout or isolate self-contained modules.",
        "example": "umig assess ./repo --to rust",
    },
    "COMPILE_ITEM_UNEVALUATED": {
        "category": "repository",
        "title": "MSBuild compile item uses unevaluated wildcard or property",
        "summary": "A `.csproj` file contains glob or property syntax that requires MSBuild evaluation.",
        "cause": "Static XML parsing does not guess dynamic MSBuild properties or wildcard expansions.",
        "remediation": "Provide evaluated MSBuild items JSON via `--msbuild-items`.",
        "example": "umig repository ./repo ./out --msbuild-items msbuild.json",
    },
    "FILE_NOT_FOUND": {
        "category": "repository",
        "title": "Declared build file or source unit was not found",
        "summary": "A build manifest references a source path that does not exist inside the repository root.",
        "cause": "Generated source, broken relative path, or out-of-tree symlink.",
        "remediation": "Ensure all declared source files exist as regular files inside the repository root.",
        "example": "umig repository ./repo ./out",
    },
    "FRAMEWORK_BUDGET_EXCEEDED": {
        "category": "framework",
        "title": "Framework scan exceeded configured file or byte budget",
        "summary": "Repository framework catalog scan stopped to respect resource bounds.",
        "cause": "Directory tree has more files or bytes than `max_files` / `max_bytes`.",
        "remediation": "Target a narrower subdirectory or pass an explicit budget limit.",
        "example": "umig framework inventory ./app",
    },
    "SOURCE_OR_TOOL_UNAVAILABLE": {
        "category": "benchmark",
        "title": "Benchmark source snapshot or target toolchain missing",
        "summary": "Benchmark runner could not locate the pinned source snapshot or required compiler.",
        "cause": "Archive cache has not been fetched locally or toolchain is absent.",
        "remediation": "Fetch pinned sources or run `umig doctor` to check available toolchains.",
        "example": "umig doctor",
    },
}


def explain_code(code: str) -> dict[str, str] | None:
    """Return metadata for a known rejection or diagnostic code."""
    return REJECTION_CODES.get(code.strip().upper())


def format_explanation(code: str, info: dict[str, str]) -> str:
    return "\n".join([
        f"{code.upper()} [{info['category']}] — {info['title']}",
        "",
        f"Summary:     {info['summary']}",
        f"Cause:       {info['cause']}",
        f"Remediation: {info['remediation']}",
        f"Example:     {info['example']}",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig explain", description=__doc__)
    parser.add_argument("code", nargs="?", help="Rejection or diagnostic code to explain")
    parser.add_argument("--list", action="store_true", help="List all documented rejection codes")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    if args.list or not args.code:
        if args.json:
            print(json.dumps(REJECTION_CODES, indent=2, sort_keys=True))
        else:
            for k, v in sorted(REJECTION_CODES.items()):
                print(f"{k:28s} [{v['category']}] {v['title']}")
        return 0 if args.list else 2

    norm = args.code.strip().upper()
    info = explain_code(norm)
    if info is None:
        print(f"unknown rejection code: {args.code!r} (run `umig explain --list`)", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"code": norm, **info}, indent=2, sort_keys=True))
    else:
        print(format_explanation(norm, info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
