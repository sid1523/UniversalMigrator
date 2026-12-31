"""CLI entrypoint for `umig java-python`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compiler_pipeline.routes.cert_hooks import maybe_verify_and_sign
from compiler_pipeline.routes.contract import RouteError

from . import _java_files, migrate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="umig java-python",
        description="Migrate Java programs and libraries to Python 3.12+ using javac 17 attributed trees.",
    )
    parser.add_argument("sources", nargs="+", type=Path, help="Java files or directories")
    parser.add_argument("--out", type=Path, required=True, help="Output directory (must not exist)")
    parser.add_argument("--main", help="Fully qualified main class name")
    parser.add_argument("--library", action="append", default=[], type=Path, help="Additional Java library sources")
    parser.add_argument("--classpath", action="append", default=[], help="Compile classpath JAR/dir")
    parser.add_argument("--compare", action="append", metavar="ARGS", help="Compare JVM vs Python output (space-separated args)")
    parser.add_argument("--tests", action="append", default=[], type=Path, help="JUnit 5 test files or directories to translate to pytest (and cross-check on JVM with --trusted)")
    parser.add_argument("--stdin", type=Path, help="Standard input file for --compare runs")
    parser.add_argument("--trusted", action="store_true", help="Required when executing JVM and generated Python with --compare")
    parser.add_argument("--no-daemon", action="store_true", help="Spawn a fresh JVM per invocation instead of using the warm worker")
    parser.add_argument("--adapters", type=Path, help="Optional JSON adapter override rule file (stdlib_bridge schema)")
    parser.add_argument("--adapter-pack", action="append", default=[], dest="adapter_packs", help="Built-in ecosystem adapter pack (e.g. logging, json, http-client, web-api, testing)")
    parser.add_argument("--verify-functions", action="store_true", help="Run formal per-function equivalence verification sidecar")
    parser.add_argument("--sign-cert", action="store_true", help="Emit a signed Ed25519 certificate (certificate.json)")
    parser.add_argument("--cert-key", type=Path, help="Ed25519 private PEM key for --sign-cert (if omitted, a new key signs once and is not kept)")
    args = parser.parse_args(argv)
    try:
        stdin_bytes = args.stdin.read_bytes() if args.stdin else b""
        compare_runs = (
            [{"args": a.split(), "stdin": stdin_bytes} for a in args.compare]
            if args.compare is not None
            else ()
        )
        report = migrate(
            args.sources,
            args.out,
            main=args.main,
            libraries=args.library,
            classpath=args.classpath,
            compare_runs=compare_runs,
            tests=args.tests,
            trusted=args.trusted,
            use_daemon=not args.no_daemon,
            adapters=args.adapters,
            adapter_packs=args.adapter_packs,
        )
        cert_info = maybe_verify_and_sign(
            args.out,
            "java",
            "python",
            source_files=_java_files(args.sources) if args.verify_functions else (),
            verify_functions=args.verify_functions,
            sign_cert=args.sign_cert,
            cert_key=args.cert_key,
            report=report,
        )
        print(f"java-python ({report['status']}): {len(report['files'])} files -> {args.out}")
        if report["traps"]:
            print(f"  traps: {len(report['traps'])}")
        if "tests_gate" in report:
            tg = report["tests_gate"]
            print(f"  tests-gate: {tg['passed']}/{tg['total']} passed, {tg['skipped']} skipped, {tg['failed']} failed (jvm_matched={tg['jvm_matched']})")
        if "verify_functions" in cert_info:
            vf = cert_info["verify_functions"]
            print(f"  verify-functions: proved={vf['proved']} unverified={vf['unverified']} mismatch={vf['mismatch']}")
        if "certificate" in cert_info:
            ci = cert_info["certificate"]
            print(f"  certificate: {ci['certificate']} ({ci['artifacts']} artifacts, {ci['proved_functions']} proved)")
        return 0
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
