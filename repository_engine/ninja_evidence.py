"""Ninja 1.12 input-closure observations, separate from build execution.

The tool's `inputs` mode lists explicit, implicit and order-only inputs, not
validation inputs. No command strings are executed by this collector. It is
trusted-only because Ninja can read included files outside the repository.
"""
import hashlib
import os
import re
import shlex
import shutil
from pathlib import Path

from .evaluated import begin, commit, ensure_capacity, seq, stable, string
from .inventory import read_regular
from .trusted_tools import run as run_tool

SCHEMA='repository-ninja-inputs-v1'
_VERSION_RE = re.compile(r'(\d+)\.(\d+)')


def _path(value):
    value=string(value)
    if any(x in value for x in ('\n','\r','\t','\0')) or value.startswith('-'): raise ValueError('unsupported Ninja path')
    return value


def collect(root, build_dir, targets, *, trusted=False, timeout=15):
    if not trusted: raise ValueError('explicit trusted Ninja inputs required; not a sandbox')
    root=Path(root).resolve(); build=Path(build_dir).resolve(); ninja=shutil.which('ninja')
    if not ninja: raise ValueError('Ninja unavailable')
    if not 1<=len(targets)<=128 or len(set(targets))!=len(targets): raise ValueError('invalid Ninja target set')
    if not 1<=timeout<=60: raise ValueError('invalid Ninja timeout')
    manifest=build/'build.ninja'; digest=hashlib.sha256(read_regular(manifest,8*1024*1024)).hexdigest()
    def run(args):
        # A fixed tool command, not a shell or arbitrary project command. Bound
        # output in memory; trusted input is mandatory for this reader.
        result=run_tool([ninja,*args],cwd=build,timeout=timeout,max_output=16*1024*1024)
        if result.returncode: raise ValueError('Ninja observation rejected: '+result.stderr[:8000].decode(errors='replace'))
        return result.stdout.decode('utf-8')
    version=run(['--version']).strip(); records=[]
    match = _VERSION_RE.match(version)
    if not match or tuple(map(int, match.groups())) < (1, 12):
        raise ValueError('Ninja input observations require Ninja 1.12 or newer')
    for target in sorted(targets):
        inputs=[]
        for line in run(['-t','inputs',_path(target)]).splitlines():
            if not line: continue
            if os.name == 'nt':
                item = line.strip()
                if len(item) >= 2 and item[0] == item[-1] and item[0] in ('"', "'"):
                    item = item[1:-1]
                inputs.append(_path(item))
            else:
                parts=shlex.split(line,posix=True)
                if len(parts)!=1: raise ValueError('unexpected Ninja input line')
                inputs.append(_path(parts[0]))
        if len(inputs)>100000: raise ValueError('Ninja input count budget')
        records.append({'target':target,'inputs':sorted(set(inputs))})
    if hashlib.sha256(read_regular(manifest,8*1024*1024)).hexdigest()!=digest: raise ValueError('Ninja manifest changed')
    return {'schema':SCHEMA,'source_root':str(root),'build_root':str(build),'manifest_sha256':digest,'ninja_version':version,'targets':records,'authorization':False}


def attach(graph, root, payload):
    root=Path(root).resolve()
    if payload.get('schema')!=SCHEMA or payload.get('source_root')!=str(root): raise ValueError('Ninja observation root/schema mismatch')
    build=Path(string(payload['build_root']))
    if not build.is_absolute() or build.resolve()!=build: raise ValueError('invalid Ninja build root')
    def resolve(p):
        return (build/_path(p)).resolve()
    def fid(path):
        if not path.is_relative_to(root): return None
        f='file:'+path.relative_to(root).as_posix()
        return f if graph.nodes.get(f,{}).get('sha256') else None
    mf=fid(build/'build.ninja'); digest=string(payload['manifest_sha256'])
    if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest): raise ValueError('invalid Ninja manifest digest')
    if (build/'build.ninja').is_relative_to(root) and not mf: raise ValueError('local Ninja manifest missing or unverified')
    if mf and graph.nodes[mf]['sha256']!=digest: raise ValueError('Ninja manifest changed')
    # If the build tree is external, the manifest is not part of the source
    # inventory; do not pretend that the supplied digest was independently checked.
    g,oid=begin(graph,root,'ninja-inputs',payload)
    if oid in graph.nodes: return oid
    targets={}; records=seq(payload['targets'],128)
    if not records: raise ValueError('empty Ninja observation')
    for row in records:
        name=_path(row['target']); path=resolve(name)
        if path in targets: raise ValueError('duplicate Ninja target output')
        tid=stable('target:ninja-observed:',[oid,name]); targets[path]=tid
        ensure_capacity(g,1,3)
        g.node(tid,'target',name=name,target_type='ninja-output',language=None,observation=oid,authorization=False)
        g.edge(oid,tid,'declares'); g.edge(tid,oid,'build-input')
        if mf: g.edge(tid,mf,'build-input')
        else: g.diag(tid,'NINJA_MANIFEST_UNATTESTED',str(build/'build.ninja'))
        g.diag(tid,'NINJA_INPUTS_UNATTESTED','external inputs closure; order-only inputs included, validation inputs, generated outputs, dyndep, commands and included manifests not independently verified')
    for row in records:
        tid=targets[resolve(row['target'])]
        for name in seq(row['inputs'],100000):
            path=resolve(name); f=fid(path); ensure_capacity(g,0,2)
            if path in targets: g.edge(tid,targets[path],'depends','Ninja transitive input output')
            if f: g.edge(tid,f,'source-candidate','Ninja inputs (includes order-only)')
            elif path not in targets: g.diag(tid,'NINJA_INPUT_UNAVAILABLE',name)
    return commit(graph,g,oid)
