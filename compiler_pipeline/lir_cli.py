"""CLI for unified LIR export, memory-model equivalence, and IR transformation verification.

Modes:
  1. Source migration verification:
       umig verify-ir <source> --from <lang> --to <lang> [-o <out_dir>] [--no-opt] [--emit-lir] [--report <path>]
  2. LIR artifact comparison:
       umig verify-ir --left-lir <a.json> --right-lir <b.json> [--report <path>]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from compiler_pipeline.ir_verify import verify_lir_transformation, verify_uir_pipeline
from compiler_pipeline.lir import (
    contract_for_language,
    from_uir,
    render_lir_text,
    validate_lir_module,
)
from universal_migrator.io import (
    json_bytes,
    parse_manifest,
    read_bounded_bytes,
    write_new_directory,
    write_new_file,
)

_MAX_INPUT_BYTES = 16 * 1024 * 1024
_LANGS = ('python', 'c', 'cpp', 'java', 'rust', 'csharp', 'javascript', 'typescript')


def _read_json(path: Path) -> dict:
    raw = read_bounded_bytes(path, _MAX_INPUT_BYTES, reject_links=True, error_cls=ValueError)
    data = parse_manifest(raw.decode('utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError(f'expected JSON object in {path}')
    return data


def _read_text(path: Path) -> str:
    raw = read_bounded_bytes(path, _MAX_INPUT_BYTES, reject_links=True, error_cls=ValueError)
    return raw.decode('utf-8-sig')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='umig verify-ir',
        description='Verify unified LIR transformations, semantic variants, and memory-model equivalence',
    )
    parser.add_argument('source', type=Path, nargs='?', help='Source file for end-to-end IR verification')
    parser.add_argument('--from', dest='source_lang', choices=_LANGS, help='Source language')
    parser.add_argument('--to', dest='target_lang', choices=_LANGS, help='Target language')
    parser.add_argument('--left-lir', type=Path, help='Left umig-lir-v1 JSON artifact')
    parser.add_argument('--right-lir', type=Path, help='Right umig-lir-v1 JSON artifact')
    parser.add_argument('-o', '--output', type=Path, help='New output directory for report and optional LIR artifacts')
    parser.add_argument('--report', type=Path, help='Write JSON verification report to this new file')
    parser.add_argument('--no-opt', action='store_true', help='Skip optimization stage')
    parser.add_argument('--emit-lir', action='store_true', help='Emit LIR JSON and text dumps into -o directory')
    parser.add_argument('--no-smt', action='store_true', help='Disable automatic Z3 SMT escalation')
    args = parser.parse_args(argv)

    try:
        artifacts: dict[str, bytes] = {}
        if args.left_lir or args.right_lir:
            if not (args.left_lir and args.right_lir) or args.source:
                raise ValueError('provide both --left-lir and --right-lir without a source path')
            left = _read_json(args.left_lir)
            right = _read_json(args.right_lir)
            validate_lir_module(left)
            validate_lir_module(right)
            report = verify_lir_transformation(left, right, stage_name='artifact_compare', use_smt=not args.no_smt)
            ok = report['status'] in ('PROVED', 'PROVED_BOUNDED', 'BOUNDED_MATCH')
        else:
            if not args.source or not args.source_lang or not args.target_lang:
                raise ValueError('source mode requires <source>, --from <lang>, and --to <lang>')
            from universal_migrator.uir.frontends import parse_to_uir
            from universal_migrator.uir.optimizer import optimize_uir
            from universal_migrator.uir.typecheck import infer_types

            src_text = _read_text(args.source)
            uir_mod = parse_to_uir(src_text, args.source_lang, module_name=args.source.stem)
            infer_types(uir_mod)

            source_lir = from_uir(uir_mod, source_contract=contract_for_language(args.source_lang))
            post_opt_mod = None
            if not args.no_opt:
                optimize_uir(uir_mod)
                post_opt_mod = uir_mod
            report, lir_arts = verify_uir_pipeline(
                source_lir,
                args.target_lang,
                post_opt_mod=post_opt_mod,
                optimize=not args.no_opt,
                use_smt=not args.no_smt,
            )
            ok = report['status'] in ('VERIFIED', 'BOUNDED_VERIFIED')

            if args.emit_lir:
                for key, lmod in (
                    ('source', lir_arts['source']),
                    ('uir_opt', lir_arts['uir_opt']),
                    ('opt', lir_arts['opt']),
                    ('target', lir_arts['target']),
                ):
                    if lmod is not None:
                        artifacts[f'{key}.lir.json'] = json_bytes(lmod)
                        artifacts[f'{key}.lir.txt'] = render_lir_text(lmod).encode('utf-8')

        if args.output:
            artifacts['verification-report.json'] = json_bytes(report)
            write_new_directory(args.output, artifacts)
        elif args.report:
            write_new_file(args.report, json_bytes(report))

        print(json.dumps({'schema': report['schema'], 'status': report['status']}, sort_keys=True))
        return 0 if ok else 2
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f'verify-ir rejected: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
