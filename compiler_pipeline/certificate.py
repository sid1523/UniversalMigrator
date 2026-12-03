"""Sign and independently verify migration evidence and its artifact hashes."""
import argparse
from base64 import b64decode, b64encode
import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import sys

from migration_io import is_linked, json_bytes, write_new_file
from repository_engine.inventory import read_manifest, read_regular


SCHEMA = 'umig-equivalence-certificate-v1'
_MAX_DOCUMENT = 4 * 1024 * 1024
_DIGEST = re.compile(r'[a-f0-9]{64}')
_PART = re.compile(r'[A-Za-z0-9_.-]+')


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
        with path.open('rb') as stream:
            hashes[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return hashes


def _validate_evidence(evidence):
    if not isinstance(evidence, dict) or set(evidence) != {
        'semantic_digest', 'provenance_digest', 'functions', 'toolchains',
    }:
        raise ValueError('expected semantic and provenance digests, function evidence and toolchain versions')
    for field in ('semantic_digest', 'provenance_digest'):
        if not isinstance(evidence[field], str) or not _DIGEST.fullmatch(evidence[field]):
            raise ValueError(f'invalid {field}')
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
        elif status not in ('proved', 'tested-only', 'unverified'):
            raise ValueError(f'invalid verification status for {name}')
        if not isinstance(claim.get('evidence'), str) or not claim['evidence'].strip():
            raise ValueError(f'evidence description required for {name}')


def sign(evidence, artifact_root, artifact_names, private_key):
    _validate_evidence(evidence)
    artifacts = _artifact_hashes(artifact_root, artifact_names)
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
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

        data = read_manifest(options.input, _MAX_DOCUMENT)
        key_bytes = read_regular(options.key, 16384)
        if verify_only:
            key = serialization.load_pem_public_key(key_bytes)
            if not isinstance(key, Ed25519PublicKey):
                raise ValueError('an Ed25519 public key is required')
            statement = verify(data, options.artifact_root, key)
            print(f"Verified signature and {len(statement['artifacts'])} artifact digests.")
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
