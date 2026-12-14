"""Shared input validation and no-overwrite output for the migration commands."""

import json
import math
from pathlib import Path
import stat

from frontend import Unsupported

WINDOWS_MOUNT_POINT = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003)


def is_linked(info):
    """Recognize symbolic links and Windows junctions from lstat metadata."""
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, 'st_reparse_tag', 0) == WINDOWS_MOUNT_POINT
    )


def read_bounded_bytes(path, limit=16 * 1024 * 1024, *, reject_links=False, error_cls=Unsupported):
    """Bound the actual bytes read, optionally rejecting symlinks/junctions."""
    raw_path = Path(path)
    if reject_links:
        try:
            st = raw_path.lstat()
        except OSError as exc:
            raise error_cls(f'expected a regular unlinked input file: {raw_path.name}') from exc
        if is_linked(st):
            raise error_cls(f'linked input file is rejected: {raw_path.name}')
    if not raw_path.is_file():
        raise error_cls(f'expected a regular input file: {raw_path.name}')
    with raw_path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise error_cls(f'input exceeds {limit} byte size bound: {raw_path.name}')
    return data


def read_bounded_text(path, limit, *, reject_links=False):
    """Bound the actual bytes read, not only the initial file stat."""
    data = read_bounded_bytes(path, limit, reject_links=reject_links)
    return data.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')


def load_manifest(path, limit=32 * 1024 * 1024):
    return parse_manifest(read_bounded_text(path, limit))


def parse_manifest(text):
    def object_from_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise Unsupported(f'duplicate manifest key {key!r}')
            result[key] = value
        return result

    def reject_constant(token):
        raise Unsupported(f'invalid JSON constant {token}')

    def finite_float(token):
        value = float(token)
        if not math.isfinite(value):
            raise Unsupported('non-finite manifest number')
        return value

    try:
        value = json.loads(text, object_pairs_hook=object_from_pairs,
                           parse_constant=reject_constant, parse_float=finite_float)
        # Avoid interpreter-dependent recursion limits in downstream consumers.
        stack = [(value, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > 256:
                raise Unsupported('manifest nesting exceeds 256')
            if isinstance(node, dict):
                stack.extend((child, depth + 1) for child in node.values())
            elif isinstance(node, list):
                stack.extend((child, depth + 1) for child in node)
        return value
    except (json.JSONDecodeError, RecursionError) as exc:
        raise Unsupported(f'invalid manifest JSON: {exc}') from exc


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
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')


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
