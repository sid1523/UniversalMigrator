"""Download pinned GitHub source archives without checking out or running code."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.request import Request, urlopen


CORPUS = Path(__file__).with_name('corpus.json')
REPOSITORY = re.compile(r'[\w.-]+/[\w.-]+', re.ASCII)
COMMIT = re.compile(r'[0-9a-f]{40}')
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
_MAX_CORPUS_BYTES = 4 * 1024 * 1024
_WINDOWS_MOUNT_POINT = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003)


def _is_linked(path):
    st = path.lstat()
    return stat.S_ISLNK(st.st_mode) or getattr(st, 'st_reparse_tag', 0) == _WINDOWS_MOUNT_POINT


def request(url):
    headers = {'User-Agent': 'Universal-Migrator-real-codebase-benchmark'}
    return urlopen(Request(url, headers=headers), timeout=60)


def archive_path(cache, repo, commit):
    return cache / repo.split('/')[0] / repo.split('/')[1] / (commit + '.zip')


def sha256(path):
    if _is_linked(path) or not path.is_file():
        raise ValueError(f'archive must be a regular unlinked file: {path}')
    h = hashlib.sha256()
    total = 0
    with path.open('rb') as source:
        while True:
            chunk = source.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_ARCHIVE_BYTES:
                raise ValueError(f'archive exceeds {_MAX_ARCHIVE_BYTES} byte limit: {path}')
            h.update(chunk)
    return h.hexdigest()


def fetch(entry, cache):
    repo = entry['repo']
    if not REPOSITORY.fullmatch(repo) or '..' in repo or any(part == '.' for part in repo.split('/')):
        raise ValueError(f'invalid GitHub repository name {repo!r}')
    commit = entry.get('commit')
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise ValueError(f'a full commit hash is required for {repo}')
    destination = archive_path(cache, repo, commit)
    expected = entry['archive_sha256']
    if destination.exists() or destination.is_symlink():
        if sha256(destination) != expected:
            raise ValueError(f'cached archive checksum mismatch for {repo} at {commit}')
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        part = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='wb', dir=destination.parent, prefix='.fetch-', suffix='.part', delete=False
            ) as output:
                part = Path(output.name)
                h = hashlib.sha256()
                total = 0
                with request(f'https://codeload.github.com/{repo}/zip/{commit}') as source:
                    while True:
                        chunk = source.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > _MAX_ARCHIVE_BYTES:
                            raise ValueError(f'downloaded archive exceeds {_MAX_ARCHIVE_BYTES} byte limit for {repo}')
                        h.update(chunk)
                        output.write(chunk)
            if h.hexdigest() != expected:
                raise ValueError(f'downloaded archive checksum mismatch for {repo} at {commit}')
            os.replace(part, destination)
            part = None
        finally:
            if part is not None:
                part.unlink(missing_ok=True)
    print(f'{repo} {commit} {destination.stat().st_size:,} bytes', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path, help='directory for upstream zip files')
    parser.add_argument('--corpus', type=Path, default=CORPUS, help='manifest of pinned upstream repositories')
    args = parser.parse_args()
    if _is_linked(args.corpus) or not args.corpus.is_file():
        raise ValueError('corpus manifest must be a regular unlinked file')
    with args.corpus.open('rb') as stream:
        raw = stream.read(_MAX_CORPUS_BYTES + 1)
    if len(raw) > _MAX_CORPUS_BYTES:
        raise ValueError(f'corpus manifest exceeds {_MAX_CORPUS_BYTES} byte limit')
    entries = json.loads(raw.decode('utf-8'))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda entry: fetch(entry, args.cache), entries))


if __name__ == '__main__':
    main()
