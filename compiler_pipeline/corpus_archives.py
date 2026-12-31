"""Download and inspect pinned source archives without running their contents."""
import hashlib
import re
import tempfile
import zipfile
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

from compiler_pipeline.corpus import EXTENSIONS


def identity(entry):
    name, rev = entry['repo'], entry['commit']
    if (not re.fullmatch(r'[\w.-]+/[\w.-]+',name,re.ASCII) or any(x in ('.','..') for x in name.split('/'))
            or not re.fullmatch(r'[0-9a-f]{40}',rev)):
        raise ValueError('invalid repository identity')
    return name,rev


def sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(65536),b''): h.update(chunk)
    return h.hexdigest()


def download(entry, cache, *, max_bytes=100*1024*1024, opener=urlopen):
    name,rev=identity(entry)
    dest=Path(cache)/name/(rev+'.zip');dest.parent.mkdir(parents=True,exist_ok=True)
    expected=entry.get('archive_sha256')
    if dest.exists():
        if not expected or sha256(dest)!=expected:
            raise ValueError('cached archive is unverified or differs from recorded checksum')
        return dest,expected
    url=f'https://codeload.github.com/{name}/zip/{rev}'
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as part:
            tmp = Path(part.name)
            size=0
            with opener(Request(url,headers={'User-Agent':'migrator-corpus'}),timeout=45) as response:
                while chunk:=response.read(65536):
                    size+=len(chunk)
                    if size>max_bytes: raise ValueError('archive download exceeds limit')
                    part.write(chunk)
        digest=sha256(tmp)
        if expected and digest!=expected: raise ValueError('archive checksum mismatch')
        with zipfile.ZipFile(tmp) as z:
            if not z.infolist(): raise ValueError('empty archive')
        tmp.chmod(0o644)  # temporary files are owner-only; the offline container reads as another user
        tmp.replace(dest)
        return dest,digest
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def archive_entries(manifest,cache, *, max_bytes=512000, max_entries=100000, in_memory=False):
    """Yield temporary regular source files from hash-verified archives, never extract arbitrary paths."""
    from universal_migrator.io import is_linked, load_manifest
    payload=load_manifest(manifest)
    identities=set()
    for entry in payload['entries']:
        name,rev=identity(entry); key=(name.lower(),rev)
        if key in identities: raise ValueError('duplicate manifest identity: '+name)
        identities.add(key)
    for entry in payload['entries']:
        name,rev=identity(entry)
        dest=Path(cache)/name/(rev+'.zip')
        expected=entry.get('archive_sha256')
        if not expected or not dest.is_file() or is_linked(dest.lstat()) or sha256(dest)!=expected:
            raise ValueError('missing or unverified archive: '+name)
        with zipfile.ZipFile(dest) as z, (nullcontext() if in_memory else tempfile.TemporaryDirectory()) as temp:
            infos=z.infolist()
            if len(infos)>max_entries: raise ValueError('archive entry limit: '+name)
            if sum(i.file_size for i in infos)>1024*1024*1024: raise ValueError('aggregate archive size limit: '+name)
            paths=set()
            for info in infos:
                normalized=PurePosixPath(info.filename).as_posix()
                if normalized in paths: raise ValueError('duplicate archive member: '+normalized)
                paths.add(normalized)
            for i,info in enumerate(sorted(infos,key=lambda n:n.filename)):
                p=PurePosixPath(info.filename)
                mode=(info.external_attr>>16)&0o170000
                if (p.is_absolute() or '..' in p.parts or '\\' in info.filename or info.is_dir()
                        or mode not in (0,0o100000) or p.suffix.lower() not in EXTENSIONS or info.file_size>max_bytes):
                    continue
                with z.open(info) as f:
                    data=f.read(max_bytes+1)
                if len(data)>max_bytes: continue
                if in_memory:
                    yield name+'@'+rev,data,info.filename
                    continue
                # A new synthetic local filename prevents archive path traversal.
                out=Path(temp)/(str(i)+p.suffix.lower())
                out.write_bytes(data)
                yield name+'@'+rev,out,info.filename
                out.unlink(missing_ok=True)
