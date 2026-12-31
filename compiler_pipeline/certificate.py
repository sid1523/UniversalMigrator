"""Sign and independently verify migration evidence and its artifact hashes."""
import argparse
import hashlib
import re
import stat
import sys
from base64 import b64decode, b64encode
from pathlib import Path, PurePosixPath

from repository_engine.inventory import read_manifest, read_regular
from universal_migrator.io import is_linked, json_bytes, write_new_file

SCHEMA = 'umig-equivalence-certificate-v1'
_MAX_DOCUMENT = 4 * 1024 * 1024
_MAX_ARTIFACT_BYTES = 32 * 1024 * 1024
_MAX_FINITE_PROOFS = 16
_DIGEST = re.compile(r'[a-f0-9]{64}')
_PART = re.compile(r'[A-Za-z0-9_.-]+')
_EVIDENCE_REQUIRED = frozenset(('semantic_digest', 'provenance_digest', 'functions', 'toolchains'))
_EVIDENCE_ALL = _EVIDENCE_REQUIRED | frozenset(('semantic_artifact',))
_FINITE_PROOF_KEYS = frozenset(('certificate', 'left_source', 'right_source'))
_AFFINE_KEYS = frozenset(('certificate', 'left_source', 'right_source'))
_PROOF_CLAIM_KEYS = frozenset(('finite_proof', 'affine_proof', 'native_finite_proof', 'smt_proof', 'lir_equivalence_proof'))


def _artifact_paths(root, names):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('artifact root must be a directory')
    if not isinstance(names, list) or not 1 <= len(names) <= 4096:
        raise ValueError('expected between 1 and 4096 artifact names')
    seen = set()
    for name in names:
        if not isinstance(name, str):
            raise ValueError('artifact name must be text')
        relative = PurePosixPath(name)
        parts = relative.parts
        if (not parts or name != relative.as_posix() or relative.is_absolute()
                or any(not _PART.fullmatch(part) or part in ('.', '..') or part.endswith('.') for part in parts)
                or name.casefold() in seen):
            raise ValueError(f'invalid or repeated artifact path: {name!r}')
        seen.add(name.casefold())
        path = root
        for part in parts:
            path /= part
            if is_linked(path.lstat()):
                raise ValueError(f'linked artifact path: {name!r}')
        if not path.resolve().is_relative_to(root) or not stat.S_ISREG(path.stat().st_mode):
            raise ValueError(f'artifact must be a contained regular file: {name!r}')
        yield name, path


def _artifact_hashes(root, names):
    hashes = {}
    for name, path in _artifact_paths(root, names):
        h = hashlib.sha256()
        total = 0
        with path.open('rb') as stream:
            while chunk := stream.read(65536):
                total += len(chunk)
                if total > _MAX_ARTIFACT_BYTES:
                    raise ValueError(f'artifact exceeds size limit: {name!r}')
                h.update(chunk)
        hashes[name] = h.hexdigest()
    return hashes


def _validate_evidence(evidence):
    if not isinstance(evidence, dict) or not (_EVIDENCE_REQUIRED <= evidence.keys() <= _EVIDENCE_ALL):
        raise ValueError('expected semantic and provenance digests, function evidence and toolchain versions')
    for field in ('semantic_digest', 'provenance_digest'):
        if not isinstance(evidence[field], str) or not _DIGEST.fullmatch(evidence[field]):
            raise ValueError(f'invalid {field}')
    if 'semantic_artifact' in evidence and (not isinstance(evidence['semantic_artifact'], str) or not evidence['semantic_artifact']):
        raise ValueError('invalid semantic_artifact')
    tools = evidence['toolchains']
    if (not isinstance(tools, dict) or not tools or
            any(not name or not isinstance(version, str) or not version.strip() for name, version in tools.items())):
        raise ValueError('expected nonempty toolchain versions')
    functions = evidence['functions']
    if not isinstance(functions, dict) or not functions:
        raise ValueError('expected verification evidence for at least one function')
    for name, claim in functions.items():
        if not name or not isinstance(claim, dict):
            raise ValueError('invalid function evidence')
        status = claim.get('status')
        if status == 'bounded':
            count = claim.get('bound')
            if type(count) is not int or count < 1:
                raise ValueError(f'positive bound required for {name}')
        elif status == 'proved':
            if not any(k in claim for k in _PROOF_CLAIM_KEYS):
                raise ValueError(f'proved status requires verifiable proof payload for {name}')
        elif status not in ('tested-only', 'unverified'):
            raise ValueError(f'invalid verification status for {name}')
        if not isinstance(claim.get('evidence'), str) or not claim['evidence'].strip():
            raise ValueError(f'evidence description required for {name}')


def _deserialize_function_ir(payload):
    import compiler_pipeline.native.semantic_core as core

    int_types = {}

    def int_type(spec):
        w, sg = spec['width'], spec['signed']
        key = (w, sg)
        t = int_types.get(key)
        if t is None:
            t = core.IntegerType(w, sg)
            int_types[key] = t
        return t

    def expr(node):
        typ = int_type(node['type'])
        sem = None
        if node.get('semantics'):
            s = node['semantics']
            raw_div = s.get('division', core.DivisionMode.TRUNCATE.value)
            if raw_div == 'truncating':
                raw_div = core.DivisionMode.TRUNCATE.value
            sem = core.IntegerSemantics(
                int_type(s['type']),
                core.OverflowMode(s['overflow']),
                core.DivisionMode(raw_div),
                s.get('invalid_division', 'undefined'),
            )
        return core.Expr(node['kind'], typ, tuple(expr(a) for a in node.get('args', ())), node.get('value'), semantics=sem)

    params = tuple(
        core.Parameter(p['name'], int_type(p['type']),
                       tuple(p['bounds']) if p.get('bounds') is not None else None)
        for p in payload['parameters']
    )
    ret = int_type(payload['returns'])
    prof = core.SemanticProfile(**{k: payload['source'][k] for k in (
        'language', 'abi', 'signed_wrap', 'rust_overflow_checks', 'rust_panic') if k in payload['source']})
    return core.FunctionIR(payload['name'], params, ret, expr(payload['body']), prof)


def _replay_finite_proofs(evidence, root, artifacts):
    def read_bound_artifact(name):
        if not isinstance(name, str) or name not in artifacts:
            raise ValueError('proof inputs must be signed artifacts')
        _, path = next(_artifact_paths(root, [name]))
        data = read_regular(path, _MAX_DOCUMENT)
        if hashlib.sha256(data).hexdigest() != artifacts[name]:
            raise ValueError(f'artifact changed during proof replay: {name}')
        return data.decode('utf-8')

    if 'semantic_artifact' in evidence:
        import compiler_pipeline.native.semantic_core as core
        from compiler_pipeline.native.proof import read_proof_json

        payload = read_proof_json(read_bound_artifact(evidence['semantic_artifact']))
        if not isinstance(payload, dict):
            raise ValueError('semantic_artifact must be a JSON object')
        if {'name', 'parameters', 'returns', 'body', 'source'} <= payload.keys():
            recomputed = core.semantic_digest(_deserialize_function_ir(payload))
        elif isinstance(payload.get('ir'), dict) and {'name', 'parameters', 'returns', 'body', 'source'} <= payload['ir'].keys():
            recomputed = core.semantic_digest(_deserialize_function_ir(payload['ir']))
        else:
            raise ValueError('semantic_artifact requires verifiable FunctionIR fields')
        if 'semantic_digest' in payload and payload['semantic_digest'] != recomputed:
            raise ValueError('semantic_artifact internal semantic_digest mismatch')
        if recomputed != evidence['semantic_digest']:
            raise ValueError('semantic_digest does not match signed semantic_artifact')

    finite_claims = [(name, claim) for name, claim in evidence['functions'].items() if 'finite_proof' in claim]
    affine_claims = [(name, claim) for name, claim in evidence['functions'].items() if 'affine_proof' in claim]
    native_claims = [(name, claim) for name, claim in evidence['functions'].items() if 'native_finite_proof' in claim]
    smt_claims = [(name, claim) for name, claim in evidence['functions'].items() if 'smt_proof' in claim]
    lir_claims = [(name, claim) for name, claim in evidence['functions'].items() if 'lir_equivalence_proof' in claim]
    total = len(finite_claims) + len(affine_claims) + len(native_claims) + len(smt_claims) + len(lir_claims)
    if not total:
        return
    if total > _MAX_FINITE_PROOFS:
        raise ValueError('too many replay proofs in one certificate')

    from compiler_pipeline.native.proof import read_proof_json

    if finite_claims:
        from compiler_pipeline.native.verify_program import verify as verify_finite

        for name, claim in finite_claims:
            reference = claim['finite_proof']
            if (claim['status'] != 'bounded' or not isinstance(reference, dict)
                    or reference.keys() != _FINITE_PROOF_KEYS):
                raise ValueError(f'invalid finite proof reference for {name}')
            proof = read_proof_json(read_bound_artifact(reference['certificate']))
            if not isinstance(proof, dict) or proof.get('cases') != claim['bound']:
                raise ValueError(f'finite proof bound mismatch for {name}')
            for side in ('left', 'right'):
                spec = proof.get(side)
                if not isinstance(spec, dict) or spec.get('source') != read_bound_artifact(reference[f'{side}_source']):
                    raise ValueError(f'finite proof {side} source mismatch for {name}')
            if proof['right'].get('function') != name or not verify_finite(proof):
                raise ValueError(f'finite proof replay failed for {name}')

    if affine_claims:
        from compiler_pipeline.native.proof import verify as verify_affine

        for name, claim in affine_claims:
            reference = claim['affine_proof']
            if (claim['status'] != 'proved' or not isinstance(reference, dict)
                    or reference.keys() != _AFFINE_KEYS):
                raise ValueError(f'invalid affine proof reference for {name}')
            cert = read_proof_json(read_bound_artifact(reference['certificate']))
            if not isinstance(cert, dict):
                raise ValueError(f'invalid affine proof payload for {name}')
            for side in ('left', 'right'):
                if cert.get(side) != read_bound_artifact(reference[f'{side}_source']).strip():
                    raise ValueError(f'affine proof {side} expression mismatch for {name}')
            if not verify_affine(cert):
                raise ValueError(f'affine proof replay failed for {name}')

    if native_claims:
        from compiler_pipeline.scalar_model_checks import verify_models

        for name, claim in native_claims:
            reference = claim['native_finite_proof']
            if (claim['status'] != 'bounded' or not isinstance(reference, dict)
                    or set(reference) != {'left_ir', 'right_ir'}):
                raise ValueError(f'invalid native finite proof reference for {name}')
            left_fn = _deserialize_function_ir(read_proof_json(read_bound_artifact(reference['left_ir'])))
            right_fn = _deserialize_function_ir(read_proof_json(read_bound_artifact(reference['right_ir'])))
            if right_fn.name != name:
                raise ValueError(f'native finite proof target mismatch for {name}')
            result = verify_models(left_fn, right_fn)
            if (result['status'] != 'EXHAUSTIVE_MODEL_MATCH'
                    or not result.get('exhaustive_completed')
                    or result['counts']['MATCH'] < claim['bound']):
                raise ValueError(f'native finite proof replay failed for {name}: {result["status"]}')

    if smt_claims:
        from compiler_pipeline.smt import verify as verify_smt

        for name, claim in smt_claims:
            reference = claim['smt_proof']
            if (claim['status'] != 'proved' or not isinstance(reference, dict)
                    or set(reference) != {'left_ir', 'right_ir'}):
                raise ValueError(f'invalid SMT proof reference for {name}')
            left_fn = _deserialize_function_ir(read_proof_json(read_bound_artifact(reference['left_ir'])))
            right_fn = _deserialize_function_ir(read_proof_json(read_bound_artifact(reference['right_ir'])))
            if right_fn.name != name or left_fn.parameters != right_fn.parameters:
                raise ValueError(f'SMT proof signature mismatch for {name}')
            if left_fn.returns != right_fn.returns or left_fn.source != right_fn.source:
                # verify_smt reads both bodies with one set of language rules.
                raise ValueError(f'SMT proof return type or language rules differ for {name}')
            result = verify_smt(left_fn.body, right_fn.body, left_fn.parameters, left_fn.source, prove_defined=True)
            if result['status'] != 'equivalent':
                raise ValueError(f'SMT proof replay failed for {name}: {result["status"]}')

    if lir_claims:
        from compiler_pipeline.ir_verify import verify_lir_transformation
        from compiler_pipeline.memory_model import verify_memory_equivalence

        for name, claim in lir_claims:
            reference = claim['lir_equivalence_proof']
            if (claim['status'] not in ('proved', 'bounded') or not isinstance(reference, dict)
                    or set(reference) != {'left_lir', 'right_lir'}):
                raise ValueError(f'invalid LIR equivalence proof reference for {name}')
            left_lir = read_proof_json(read_bound_artifact(reference['left_lir']))
            right_lir = read_proof_json(read_bound_artifact(reference['right_lir']))
            if any(name not in (side.get('functions') or {}) for side in (left_lir, right_lir)):
                raise ValueError(f'LIR equivalence proof has no function {name}')
            mem_res = verify_memory_equivalence(left_lir, right_lir)
            if mem_res['status'] != 'EQUIVALENT':
                raise ValueError(f'LIR memory equivalence replay failed for {name}: {mem_res["status"]}')
            res = verify_lir_transformation(left_lir, right_lir)
            fn_res = res['functions'][name]
            if claim['status'] == 'proved':
                if res['status'] != 'PROVED' or fn_res['status'] != 'PROVED':
                    raise ValueError(f'LIR equivalence proof replay failed for {name}: {res["status"]}')
            else:
                if (res['status'] not in ('PROVED', 'PROVED_BOUNDED', 'BOUNDED_MATCH')
                        or (res['status'] != 'PROVED' and fn_res.get('cases_tested', 0) < claim['bound'])):
                    raise ValueError(f'LIR bounded equivalence replay failed for {name}: {res["status"]}')


def sign(evidence, artifact_root, artifact_names, private_key):
    _validate_evidence(evidence)
    artifacts = _artifact_hashes(artifact_root, artifact_names)
    _replay_finite_proofs(evidence, artifact_root, artifacts)
    statement = {'schema': SCHEMA, 'evidence': evidence, 'artifacts': artifacts,
                 'artifact_digest': hashlib.sha256(json_bytes(artifacts)).hexdigest()}
    signature = private_key.sign(json_bytes(statement))
    return {'statement': statement, 'signature': b64encode(signature).decode('ascii')}


def verify(certificate, artifact_root, public_key):
    from cryptography.exceptions import InvalidSignature

    if not isinstance(certificate, dict) or set(certificate) != {'statement', 'signature'}:
        raise ValueError('invalid certificate envelope')
    statement = certificate['statement']
    if (not isinstance(statement, dict) or set(statement) != {'schema', 'evidence', 'artifacts', 'artifact_digest'}
            or statement['schema'] != SCHEMA or not isinstance(certificate['signature'], str)):
        raise ValueError('unsupported certificate')
    try:
        public_key.verify(b64decode(certificate['signature'], validate=True), json_bytes(statement))
    except InvalidSignature as error:
        raise ValueError('invalid certificate signature') from error
    _validate_evidence(statement['evidence'])
    artifacts = statement['artifacts']
    if (not isinstance(artifacts, dict)
            or hashlib.sha256(json_bytes(artifacts)).hexdigest() != statement['artifact_digest']):
        raise ValueError('invalid aggregate artifact digest')
    if _artifact_hashes(artifact_root, list(artifacts)) != artifacts:
        raise ValueError('artifact digest mismatch')
    _replay_finite_proofs(statement['evidence'], artifact_root, artifacts)
    return statement


def main(argv=None, *, verify_only=False):
    parser = argparse.ArgumentParser(prog='umig verify-cert' if verify_only else 'umig sign-cert')
    parser.add_argument('input', type=Path, help='certificate' if verify_only else 'evidence manifest')
    parser.add_argument('artifact_root', type=Path)
    if not verify_only:
        parser.add_argument('output', type=Path)
    parser.add_argument('--key', type=Path, required=True, help='trusted public PEM' if verify_only else 'private PEM')
    options = parser.parse_args(argv)
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )

        data = read_manifest(options.input, _MAX_DOCUMENT)
        key_bytes = read_regular(options.key, 16384)
        if verify_only:
            key = serialization.load_pem_public_key(key_bytes)
            if not isinstance(key, Ed25519PublicKey):
                raise ValueError('an Ed25519 public key is required')
            statement = verify(data, options.artifact_root, key)
            print(f"Verified signature and {len(statement['artifacts'])} artifact digests.")
            proofs = sum(
                any(k in claim for k in _PROOF_CLAIM_KEYS)
                for claim in statement['evidence']['functions'].values()
            )
            if proofs:
                print(f'Replayed {proofs} proofs against signed artifacts.')
        else:
            key = serialization.load_pem_private_key(key_bytes, password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise ValueError('an Ed25519 private key is required')
            if not isinstance(data, dict) or set(data) != {'evidence', 'artifacts'}:
                raise ValueError('expected evidence and artifact paths')
            certificate = sign(data['evidence'], options.artifact_root, data['artifacts'], key)
            write_new_file(options.output, json_bytes(certificate))
        return 0
    except (OSError, ValueError, TypeError, ImportError) as error:
        print(f'certificate rejected: {error}', file=sys.stderr)
        return 2
