"""Shared input validation and no-overwrite output for the migration commands."""

import json
from pathlib import Path

from frontend import Unsupported


def load_manifest(path):
    return parse_manifest(path.read_text(encoding='utf-8-sig'))


def parse_manifest(text):
    def object_from_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise Unsupported(f'duplicate manifest key {key!r}')
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=object_from_pairs)


def source_path(root, relative, suffixes, seen):
    if not isinstance(relative, str) or not relative:
        raise Unsupported('source path must be a nonempty string')
    path = Path(relative)
    if path.anchor:
        raise Unsupported(f'invalid source path {relative!r}')
    resolved = (root / path).resolve()
    if (not resolved.is_relative_to(root) or resolved.suffix not in suffixes
            or resolved in seen or not resolved.is_file()):
        raise Unsupported(f'outside, invalid, missing, or duplicate source file {relative!r}')
    seen.add(resolved)
    return resolved


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode('utf-8')


def write_new_file(path, data):
    stream = path.open('xb')
    try:
        with stream:
            stream.write(data)
    except BaseException as error:
        try:
            path.unlink()
        except OSError as cleanup_error:
            raise cleanup_error from error
        raise


def write_new_directory(path, files):
    files = [(Path(name), data) for name, data in files.items()]
    if any(relative.anchor or not relative.name or '..' in relative.parts for relative, _ in files):
        raise Unsupported('output artifacts require contained relative paths')
    path.mkdir()
    written = []
    directories = []
    try:
        for relative, data in files:
            for parent in reversed(relative.parents):
                directory = path / parent
                if not directory.is_dir():
                    directory.mkdir()
                    directories.append(directory)
            destination = path / relative
            write_new_file(destination, data)
            written.append(destination)
    except BaseException as error:
        try:
            for destination in reversed(written):
                destination.unlink(missing_ok=True)
            for directory in reversed(directories):
                directory.rmdir()
            path.rmdir()
        except OSError as cleanup_error:
            raise cleanup_error from error
        raise
