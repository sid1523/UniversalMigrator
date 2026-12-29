"""Pluggable formal verification sidecar for flagship migration routes.

Lifts eligible pure/scalar functions from source and target code into
``umig-lir-v1``, verifies memory-model equivalence (``memory_model.py``) and
semantic-variant + symbolic DAG / Z3 ``QF_BV`` SMT equivalence
(``ir_verify.py``), and emits replayable ``lir_equivalence_proof`` payloads
accepted by ``compiler_pipeline.certificate.verify()``.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from copy import deepcopy
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any

from compiler_pipeline.ir_verify import (
    verify_lir_lowering_pipeline,
    verify_lir_transformation,
)
from compiler_pipeline.lir import (
    contract_for_language,
    make_lir_module,
    validate_lir_function,
)
from compiler_pipeline.lir_adapters import from_flagship_scalar_source
from compiler_pipeline.memory_model import verify_memory_equivalence
from compiler_pipeline.smt import find_z3_library
from universal_migrator.io import json_bytes

_SAFE_PART_RE = re.compile(r'[^A-Za-z0-9_-]+')


def _safe_artifact_stem(fname: str) -> str:
    stem = _SAFE_PART_RE.sub('_', fname).strip('._')
    return stem or 'fn'


def _alpha_align_target_params(
    sfn: dict[str, Any],
    tfn: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Soundly alpha-rename target parameter names/IDs to match source positional params."""
    sparams = sfn['parameters']
    tparams = tfn['parameters']
    if len(sparams) != len(tparams):
        return None, f'parameter count mismatch: source={len(sparams)} target={len(tparams)}'
    for idx, (sp, tp) in enumerate(zip(sparams, tparams)):
        if sp['type'] != tp['type']:
            return (
                None,
                f'parameter {idx} type mismatch: source={sp["type"]} target={tp["type"]}',
            )
    if sfn['return_type'] != tfn['return_type']:
        return (
            None,
            f'return type mismatch: source={sfn["return_type"]} target={tfn["return_type"]}',
        )

    aligned = deepcopy(tfn)
    rename_ids: dict[str, str] = {}
    for sp, tp in zip(sparams, aligned['parameters']):
        if tp['id'] != sp['id']:
            rename_ids[tp['id']] = sp['id']
        tp['id'] = sp['id']
        tp['name'] = sp['name']

    if rename_ids:
        for blk in aligned['blocks'].values():
            for phi in blk['phis']:
                phi['inputs'] = {
                    pred: rename_ids.get(val, val)
                    for pred, val in phi['inputs'].items()
                }
            for inst in blk['instructions']:
                inst['args'] = [rename_ids.get(a, a) for a in inst['args']]
            term = blk['terminator']
            tval = term.get('value')
            if isinstance(tval, str) and tval in rename_ids:
                term['value'] = rename_ids[tval]

    validate_lir_function(aligned, return_dom=False)
    return aligned, None


class FunctionCertifier:
    """Formal per-function equivalence certifier backed by umig-lir-v1 and Z3."""

    def __init__(
        self,
        *,
        source_lang: str,
        target_lang: str,
        use_smt: bool = True,
        signed_wrap: bool = False,
        rust_overflow_checks: bool | None = None,
    ) -> None:
        self.source_lang = source_lang.lower()
        self.target_lang = target_lang.lower()
        self.use_smt = bool(use_smt)
        self.signed_wrap = bool(signed_wrap)
        self.rust_overflow_checks = rust_overflow_checks
        self.source_contract = contract_for_language(
            self.source_lang,
            signed_wrap=self.signed_wrap,
            rust_overflow_checks=self.rust_overflow_checks,
        )
        self.target_contract = contract_for_language(
            self.target_lang,
            signed_wrap=self.signed_wrap,
            rust_overflow_checks=self.rust_overflow_checks,
        )

    def verify_sources(
        self,
        source_text: str,
        target_text: str,
        *,
        functions: Sequence[str] | None = None,
        artifact_root: Path | None = None,
        proof_subdir: str = 'proofs',
    ) -> dict[str, Any]:
        """Lift and formally verify eligible pure/scalar functions across source and target."""
        src_mod, src_skipped = from_flagship_scalar_source(
            source_text,
            self.source_lang,
            functions=functions,
            contract=self.source_contract,
            name='source',
        )
        tgt_mod, tgt_skipped = from_flagship_scalar_source(
            target_text,
            self.target_lang,
            functions=functions,
            contract=self.target_contract,
            name='target',
        )

        src_funcs = src_mod['functions'] if src_mod is not None else {}
        tgt_funcs = tgt_mod['functions'] if tgt_mod is not None else {}

        verified_functions: dict[str, dict[str, Any]] = {}
        skipped_functions: dict[str, str] = {}
        failed_functions: dict[str, dict[str, Any]] = {}
        memory_equivalence: dict[str, dict[str, Any]] = {}
        smt_used = False
        smt_available = find_z3_library() is not None

        for fname, reason in sorted(src_skipped.items()):
            if fname in tgt_skipped:
                skipped_functions[fname] = f'source skipped ({reason}); target skipped ({tgt_skipped[fname]})'
            else:
                skipped_functions[fname] = f'source skipped: {reason}'

        for fname, reason in sorted(tgt_skipped.items()):
            if fname not in skipped_functions:
                skipped_functions[fname] = f'target skipped: {reason}'

        for fname in sorted(src_funcs):
            if fname not in tgt_funcs:
                if fname not in skipped_functions:
                    failed_functions[fname] = {
                        'status': 'MISSING_TARGET_FUNCTION',
                        'backend': 'signature_check',
                        'reason': f'function {fname!r} missing from target source',
                    }
                continue

            sfn = src_funcs[fname]
            tfn = tgt_funcs[fname]
            aligned_tfn, sig_err = _alpha_align_target_params(sfn, tfn)
            if sig_err is not None or aligned_tfn is None:
                failed_functions[fname] = {
                    'status': 'SIGNATURE_MISMATCH',
                    'backend': 'signature_check',
                    'reason': sig_err or 'signature mismatch',
                }
                continue

            left_lir = make_lir_module(
                fname,
                {fname: deepcopy(sfn)},
                self.source_contract,
                target_contract=self.source_contract,
                validate=True,
            )
            right_lir = make_lir_module(
                fname,
                {fname: aligned_tfn},
                self.target_contract,
                target_contract=self.target_contract,
                validate=True,
            )

            mem_res = verify_memory_equivalence(left_lir, right_lir)
            memory_equivalence[fname] = {
                'status': mem_res['status'],
                'dimensions': mem_res['dimensions'],
            }

            ver_res = verify_lir_transformation(
                left_lir,
                right_lir,
                stage_name=f'{self.source_lang}_to_{self.target_lang}',
                use_smt=self.use_smt,
            )
            fn_res = ver_res['functions'].get(fname, {})
            backend = str(fn_res.get('backend', ''))
            if backend == 'z3_smt':
                smt_used = True

            if (
                mem_res['status'] == 'EQUIVALENT'
                and ver_res['status'] == 'PROVED'
                and fn_res.get('status') == 'PROVED'
            ):
                verified_functions[fname] = {
                    'status': 'proved',
                    'backend': backend,
                    'evidence': (
                        f'umig-lir-v1 formal equivalence proof '
                        f'({self.source_lang}->{self.target_lang}, '
                        f'backend={backend}, memory={mem_res["status"]})'
                    ),
                    'left_digest': left_lir['semantic_digest'],
                    'right_digest': right_lir['semantic_digest'],
                    'left_lir': left_lir,
                    'right_lir': right_lir,
                    'memory_status': mem_res['status'],
                    'verification_status': ver_res['status'],
                }
            elif (
                ver_res['status'] in ('COUNTEREXAMPLE', 'MISMATCH', 'UNSOUND_LOWERING')
                or mem_res['status'] in ('MISMATCH', 'UNSOUND_LOWERING')
            ):
                entry: dict[str, Any] = {
                    'status': ver_res['status'],
                    'backend': backend,
                    'reason': fn_res.get('reason') or ver_res['status'],
                    'memory_status': mem_res['status'],
                    'semantic_variants': {
                        k: v['status'] for k, v in ver_res['semantic_variants'].items()
                    },
                }
                if 'counterexample' in fn_res:
                    entry['counterexample'] = fn_res['counterexample']
                if 'model' in fn_res:
                    entry['model'] = fn_res['model']
                failed_functions[fname] = entry
            else:
                skipped_functions[fname] = (
                    f'not universally proved (status={ver_res["status"]}, '
                    f'backend={backend}, memory={mem_res["status"]})'
                )

        result: dict[str, Any] = {
            'source_lang': self.source_lang,
            'target_lang': self.target_lang,
            'smt_used': smt_used,
            'smt_available': smt_available,
            'verified_functions': verified_functions,
            'skipped_functions': skipped_functions,
            'failed_functions': failed_functions,
            'memory_equivalence': memory_equivalence,
            'summary': {
                'proved': len(verified_functions),
                'skipped': len(skipped_functions),
                'failed': len(failed_functions),
            },
        }

        if artifact_root is not None:
            self.write_proof_artifacts(result, artifact_root, proof_subdir=proof_subdir)

        return result

    def verify_files(
        self,
        source_path: Path,
        target_path: Path,
        *,
        functions: Sequence[str] | None = None,
        artifact_root: Path | None = None,
        proof_subdir: str = 'proofs',
    ) -> dict[str, Any]:
        """Read source and target files and verify eligible functions."""
        return self.verify_sources(
            Path(source_path).read_text(encoding='utf-8'),
            Path(target_path).read_text(encoding='utf-8'),
            functions=functions,
            artifact_root=artifact_root,
            proof_subdir=proof_subdir,
        )

    def write_proof_artifacts(
        self,
        result: dict[str, Any],
        artifact_root: Path,
        *,
        proof_subdir: str = 'proofs',
    ) -> dict[str, dict[str, Any]]:
        """Materialize verified LIR proof artifacts under artifact_root for certificate signing."""
        root = Path(artifact_root)
        subdir = PurePosixPath(proof_subdir).as_posix().strip('/')
        out_dir = root / subdir if subdir else root
        out_dir.mkdir(parents=True, exist_ok=True)

        function_proofs: dict[str, dict[str, Any]] = {}
        used_stems: set[str] = set()
        for fname, entry in sorted(result.get('verified_functions', {}).items()):
            if entry.get('status') != 'proved':
                continue
            left_lir = entry.get('left_lir')
            right_lir = entry.get('right_lir')
            if not isinstance(left_lir, dict) or not isinstance(right_lir, dict):
                continue
            base = _safe_artifact_stem(fname)
            stem = base
            suffix = 1
            while stem.casefold() in used_stems:
                suffix += 1
                stem = f'{base}_{suffix}'
            used_stems.add(stem.casefold())

            left_rel = f'{subdir}/{stem}.left.lir.json' if subdir else f'{stem}.left.lir.json'
            right_rel = f'{subdir}/{stem}.right.lir.json' if subdir else f'{stem}.right.lir.json'
            (root / left_rel).write_bytes(json_bytes(left_lir))
            (root / right_rel).write_bytes(json_bytes(right_lir))

            proof_ref = {'left_lir': left_rel, 'right_lir': right_rel}
            entry['lir_equivalence_proof'] = proof_ref
            function_proofs[fname] = {
                'status': 'proved',
                'evidence': entry['evidence'],
                'lir_equivalence_proof': proof_ref,
            }

        return function_proofs

    def verify_lowering_pipeline(
        self,
        source_text: str,
        *,
        functions: Sequence[str] | None = None,
        optimize: bool = True,
    ) -> dict[str, Any]:
        """Lift source and verify LIR optimize + lower_lir_for_target pipeline stages."""
        src_mod, skipped = from_flagship_scalar_source(
            source_text,
            self.source_lang,
            functions=functions,
            contract=self.source_contract,
            name='source',
        )
        if src_mod is None:
            return {
                'status': 'SKIPPED',
                'skipped_functions': skipped,
                'report': None,
                'artifacts': None,
            }
        report, artifacts = verify_lir_lowering_pipeline(
            src_mod,
            self.target_contract,
            optimize=optimize,
            use_smt=self.use_smt,
        )
        return {
            'status': report['status'],
            'skipped_functions': skipped,
            'report': report,
            'artifacts': artifacts,
        }


def verify_flagship_functions(
    source_text: str,
    target_text: str,
    *,
    source_lang: str,
    target_lang: str,
    functions: Sequence[str] | None = None,
    use_smt: bool = True,
    signed_wrap: bool = False,
    rust_overflow_checks: bool | None = None,
    artifact_root: Path | None = None,
    proof_subdir: str = 'proofs',
) -> dict[str, Any]:
    """Lift and formally verify eligible pure/scalar functions between flagship source and target."""
    certifier = FunctionCertifier(
        source_lang=source_lang,
        target_lang=target_lang,
        use_smt=use_smt,
        signed_wrap=signed_wrap,
        rust_overflow_checks=rust_overflow_checks,
    )
    return certifier.verify_sources(
        source_text,
        target_text,
        functions=functions,
        artifact_root=artifact_root,
        proof_subdir=proof_subdir,
    )


def _serializable_summary(result: dict[str, Any]) -> dict[str, Any]:
    """Strip inline LIR blobs for concise CLI/JSON report output."""
    out = dict(result)
    compact_verified: dict[str, dict[str, Any]] = {}
    for fname, entry in result.get('verified_functions', {}).items():
        compact_verified[fname] = {
            k: v for k, v in entry.items() if k not in ('left_lir', 'right_lir')
        }
    out['verified_functions'] = compact_verified
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m compiler_pipeline.routes.verify_sidecar',
        description='Formally verify eligible scalar functions across flagship migration source/target files.',
    )
    parser.add_argument('source', type=Path, help='Source file path')
    parser.add_argument('target', type=Path, help='Migrated target file path')
    parser.add_argument('--from', dest='source_lang', required=True, help='Source language (c, rust, python)')
    parser.add_argument('--to', dest='target_lang', required=True, help='Target language (c, rust, python)')
    parser.add_argument('--functions', help='Comma-separated list of function names to check')
    parser.add_argument('--no-smt', action='store_true', help='Disable Z3 QF_BV SMT escalation')
    parser.add_argument('--signed-wrap', action='store_true', help='Treat C signed integer overflow as wrapping (-fwrapv)')
    parser.add_argument('--proof-dir', type=Path, help='Optional artifact root directory to write replayable LIR proof files')
    parser.add_argument('--out', type=Path, help='Optional path to write JSON verification report')
    args = parser.parse_args(argv)

    try:
        fn_list = [f.strip() for f in args.functions.split(',') if f.strip()] if args.functions else None
        certifier = FunctionCertifier(
            source_lang=args.source_lang,
            target_lang=args.target_lang,
            use_smt=not args.no_smt,
            signed_wrap=args.signed_wrap,
        )
        result = certifier.verify_files(
            args.source,
            args.target,
            functions=fn_list,
            artifact_root=args.proof_dir,
        )
        summary = _serializable_summary(result)
        payload = json.dumps(summary, indent=2, sort_keys=True)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(payload + '\n', encoding='utf-8')
        print(payload)
        return 1 if result['failed_functions'] else 0
    except (OSError, ValueError) as exc:
        print(f'verify-sidecar error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
