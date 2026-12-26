"""Offline, checksum-pinned repository discovery benchmark. Never executes archives."""
import argparse
import json
import stat
import sys
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from compiler_pipeline.corpus_archives import identity, sha256
from universal_migrator.io import json_bytes, load_manifest, write_new_directory

from .engine import analyze, report


def extract_snapshot(archive, destination, *, max_files=100000, max_bytes=512*1024*1024):
    with zipfile.ZipFile(archive) as z:
        infos=z.infolist()
        if len(infos)>max_files or sum(i.file_size for i in infos)>max_bytes: raise ValueError('archive budget exceeded')
        paths=set(); roots=set(); prefixes={}; total_written=0
        for i in infos:
            p=PurePosixPath(i.filename); mode=stat.S_IFMT(i.external_attr>>16)
            if not p.parts or p.is_absolute() or '..' in p.parts or '\\' in i.filename or ':' in i.filename or '\x00' in i.filename: raise ValueError('unsafe archive member')
            key=p.as_posix().casefold()
            if key in paths: raise ValueError('duplicate or case-colliding archive member')
            # Directory names may be implicit in ZIPs. Validate their casing
            # too, otherwise one archive can describe different trees on Linux
            # and case-insensitive filesystems.
            parent=0
            for part in p.parts:
                # Intern prefixes rather than storing a copy of every full
                # ancestor path (quadratic space for deeply nested members).
                slot=(parent,part.casefold())
                spelling,parent=prefixes.setdefault(slot,(part,len(prefixes)+1))
                if spelling!=part: raise ValueError('case-colliding archive path')
            paths.add(key); roots.add(p.parts[0])
            if i.is_dir(): continue
            if mode not in (0,stat.S_IFREG): raise ValueError('nonregular archive member')
            target=destination.joinpath(*p.parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            entry_written=0
            with z.open(i) as source,target.open('xb') as output:
                while chunk:=source.read(65536):
                    entry_written+=len(chunk); total_written+=len(chunk)
                    if entry_written>i.file_size or total_written>max_bytes: raise ValueError('archive budget exceeded')
                    output.write(chunk)
        if len(roots)!=1 or not (destination/next(iter(roots))).is_dir(): raise ValueError('expected one archive root')
        return destination/next(iter(roots))


def benchmark(manifests, cache, *, excluded=()):
    rows=[]; seen=set(); ranking=Counter(); cache=Path(cache)
    excluded={identity(x)[0].casefold() for x in excluded}
    for manifest in manifests:
        payload=load_manifest(Path(manifest)); entries=payload['entries'] if isinstance(payload,dict) else payload
        for entry in entries:
            name,rev=identity(entry); key=(name.casefold(),rev)
            if name.casefold() in excluded or key in seen: continue
            seen.add(key); row={'repository':name,'commit':rev,'language':entry.get('language'),'verified_migrations':0}
            path=cache/name/(rev+'.zip'); expected=entry.get('archive_sha256')
            try:
                if not path.is_file(): row['status']='ARCHIVE_MISSING'
                elif not expected or sha256(path)!=expected: row['status']='ARCHIVE_UNVERIFIED'
                else:
                    with TemporaryDirectory() as tmp:
                        root=extract_snapshot(path,Path(tmp)); r=report(analyze(root)); row.update(status='DISCOVERY_EVIDENCE',summary=r['summary'],digest=r['digest'])
                        ranking.update(set(r['summary']['diagnostics']))
            except (OSError,ValueError,RuntimeError,zipfile.BadZipFile) as exc: row.update(status='REJECTED',detail=str(exc))
            rows.append(row)
    return {'rows':rows,'status_counts':dict(sorted(Counter(r['status'] for r in rows).items())), 'repository_ranked_blockers':dict(sorted(ranking.items(),key=lambda kv:(-kv[1],kv[0]))),'verified_migrations':0,'verification_scope':'discovery only; missing archives are not migration failures'}


def main(argv=None):
    p=argparse.ArgumentParser(prog='umig repository corpus'); p.add_argument('cache',type=Path); p.add_argument('output',type=Path); p.add_argument('manifests',nargs='+',type=Path); p.add_argument('--exclude-manifest',type=Path,action='append',default=[])
    a=p.parse_args(argv)
    try:
        excluded=[]
        for m in a.exclude_manifest:
            data=load_manifest(m); excluded.extend(data['entries'] if isinstance(data,dict) else data)
        r=benchmark(a.manifests,a.cache,excluded=excluded); write_new_directory(a.output,{'corpus-report.json':json_bytes(r)}); print(json.dumps(r['status_counts'],sort_keys=True)); return 0
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,zipfile.BadZipFile) as exc:
        print('corpus benchmark rejected: '+str(exc),file=sys.stderr); return 2
