"""Shared input validation and no-overwrite output for the migration commands."""

import hashlib
import json
import math
import os
import stat
from pathlib import Path
from typing import NoReturn

from universal_migrator.errors import Unsupported

WINDOWS_MOUNT_POINT = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003)


def is_linked(info):
    """Recognize symbolic links and Windows junctions from lstat metadata."""
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, 'st_reparse_tag', 0) == WINDOWS_MOUNT_POINT
    )


def source_root(root):
    """The resolved repository folder, which may not be a link."""
    path = Path(root)
    if not path.is_dir() or is_linked(path.lstat()):
        raise Unsupported('discovery requires a non-linked directory')
    return path.resolve()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _read_file(path, limit, before, reject_links, error_cls):
    """Check the opened descriptor too. Parent directories must remain stable."""
    if reject_links and is_linked(before):
        raise error_cls(f'linked input file is rejected: {os.path.basename(path)}')
    if not stat.S_ISREG(before.st_mode):
        raise error_cls(f'expected a regular input file: {os.path.basename(path)}')
    if before.st_size > limit:
        raise error_cls(f'input exceeds {limit} byte size bound: {os.path.basename(path)}')
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    if reject_links:
        flags |= getattr(os, 'O_NOFOLLOW', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        info = os.fstat(stream.fileno())
        # Windows DirEntry.stat can omit file IDs. Compare them when available.
        if (not stat.S_ISREG(info.st_mode) or info.st_size != before.st_size
                or (before.st_ino and not os.path.samestat(before, info))):
            raise error_cls(f'input changed before reading: {os.path.basename(path)}')
        # A large configured limit must not reserve that much space per small file.
        data = stream.read(info.st_size + 1)
    if len(data) != info.st_size:
        raise error_cls(f'input changed while reading: {os.path.basename(path)}')
    return data


def read_regular(path, max_bytes, *, _lstat=None):
    """Read an unlinked repository file, reusing inventory metadata when supplied."""
    before = os.lstat(path) if _lstat is None else _lstat
    return _read_file(path, max_bytes, before, True, ValueError)


def read_bounded_bytes(path, limit=16 * 1024 * 1024, *, reject_links=False, error_cls=Unsupported):
    """Bound the actual bytes read, optionally rejecting symlinks/junctions."""
    try:
        before = os.stat(path, follow_symlinks=not reject_links)
    except OSError as exc:
        raise error_cls(f'expected a regular input file: {os.path.basename(path)}') from exc
    return _read_file(path, limit, before, reject_links, error_cls)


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

    def reject_constant(token) -> NoReturn:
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
        # One iterator per nesting level, even for very wide arrays.
        stack = [iter((value,))]
        while stack:
            for node in stack[-1]:
                if len(stack) > 257:
                    raise Unsupported('manifest nesting exceeds 256')
                if isinstance(node, (dict, list)):
                    stack.append(iter(node.values() if isinstance(node, dict) else node))
                    break
            else:
                stack.pop()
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
