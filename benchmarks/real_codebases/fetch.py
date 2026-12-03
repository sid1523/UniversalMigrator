"""Download pinned GitHub source archives without checking out or running code."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
from urllib.request import Request, urlopen


CORPUS = Path(__file__).with_name('corpus.json')
REPOSITORY = re.compile(r'[\w.-]+/[\w.-]+', re.ASCII)
COMMIT = re.compile(r'[0-9a-f]{40}')


def request(url):
    headers = {'User-Agent': 'Universal-Migrator-real-codebase-benchmark'}
    return urlopen(Request(url, headers=headers), timeout=60)


def archive_path(cache, repo, commit):
    return cache / repo.split('/')[0] / repo.split('/')[1] / (commit + '.zip')


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def fetch(entry, cache):
    repo = entry['repo']
    if not REPOSITORY.fullmatch(repo) or '..' in repo or any(part == '.' for part in repo.split('/')):
        raise ValueError(f'invalid GitHub repository name {repo!r}')
    commit = entry.get('commit')
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise ValueError(f'a full commit hash is required for {repo}')
    destination = archive_path(cache, repo, commit)
    expected = entry['archive_sha256']
    if destination.exists():
        if sha256(destination) != expected:
            raise ValueError(f'cached archive checksum mismatch for {repo} at {commit}')
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        part = destination.with_suffix('.part')
        try:
            with request(f'https://codeload.github.com/{repo}/zip/{commit}') as source, part.open('wb') as output:
                shutil.copyfileobj(source, output)
            if sha256(part) != expected:
                raise ValueError(f'downloaded archive checksum mismatch for {repo} at {commit}')
            part.replace(destination)
        finally:
            part.unlink(missing_ok=True)
    print(f'{repo} {commit} {destination.stat().st_size:,} bytes', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path, help='directory for upstream zip files')
    parser.add_argument('--corpus', type=Path, default=CORPUS, help='manifest of pinned upstream repositories')
    args = parser.parse_args()
    entries = json.loads(args.corpus.read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda entry: fetch(entry, args.cache), entries))


if __name__ == '__main__':
    main()
