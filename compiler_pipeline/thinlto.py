"""Opt-in trusted C/C++ ThinLTO build using actual Clang and LLD.
No program execution or semantic equivalence claim. Sources are explicit files.
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from universal_migrator.io import json_bytes, write_new_directory


def build(sources, *, trusted=False, timeout=90):
    if not trusted:
        raise ValueError('trusted local sources required')
    cc, cxx, linker = (shutil.which(n) for n in ('clang','clang++','ld64.lld' if sys.platform=='darwin' else 'ld.lld'))
    if not all((cc,cxx,linker)):
        return {}, {'status':'UNAVAILABLE','reason':'Clang and LLD required'}
    paths=tuple(Path(s).resolve() for s in sources)
    if len(paths)<2 or len(set(paths))!=len(paths) or any(p.suffix not in ('.c','.cc','.cpp','.cxx') for p in paths):
        raise ValueError('at least two distinct C/C++ source files required')
    original={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d); objects=[]; cache=tmp/'cache'; cache.mkdir()
        machine=subprocess.run([cxx,'-dumpmachine'],capture_output=True,text=True,timeout=timeout).stdout.strip()
        cache_flag='/lldltocache:' if machine.endswith('-msvc') else '-cache_path_lto,' if '-darwin' in machine or '-macos' in machine else '--thinlto-cache-dir='
        commands=[]
        for i,path in enumerate(paths):
            obj=tmp/f'unit{i}.o';objects.append(str(obj));is_c=path.suffix=='.c'
            commands.append([cc if is_c else cxx,'-std=c17' if is_c else '-std=c++20','-O2','-flto=thin','-c',str(path),'-o',str(obj)])
        commands.append([cxx,'-O2','-flto=thin','-fuse-ld=lld',*objects,'-Wl,'+cache_flag+str(cache),'-o',str(tmp/'program')])
        for cmd in commands:
            run=subprocess.run(cmd,capture_output=True,timeout=timeout,cwd=tmp)
            if run.returncode:
                return {},{'status':'REJECTED','diagnostics':run.stderr.decode(errors='replace')[:6000]}
        if any(hashlib.sha256(p.read_bytes()).hexdigest()!=h for p,h in original.items()):
            raise ValueError('source changed during build')
        contents=(tmp/'program').read_bytes()
        entries=sorted(p.name for p in cache.iterdir() if p.is_file() and p.name.startswith('llvmcache-'))
        return {'program':contents}, {'status':'THINLTO_LINKED','sources':[{'path':str(p),'sha256':h} for p,h in original.items()],
            'cache_entries':entries,'artifact_sha256':hashlib.sha256(contents).hexdigest(),'equivalence_proven':False,
            'limits':['explicit sources only; no general build-system integration','temporary per-build cache, not persistent incremental cache','program not executed']}


def main(argv=None):
    p=argparse.ArgumentParser(prog='migrator.py thinlto')
    p.add_argument('output',type=Path);p.add_argument('sources',nargs='+',type=Path)
    p.add_argument('--trusted',action='store_true',required=True)
    a=p.parse_args(argv)
    try:
        files,report=build(a.sources,trusted=True)
        files['thinlto-report.json']=json_bytes(report)
        write_new_directory(a.output,files)
        if 'program' in files: (a.output/'program').chmod(0o755)
        print(report['status'])
        return int(report['status']!='THINLTO_LINKED')
    except (OSError,ValueError,subprocess.TimeoutExpired) as e:
        print('ThinLTO rejected: '+str(e),file=sys.stderr);return 2
