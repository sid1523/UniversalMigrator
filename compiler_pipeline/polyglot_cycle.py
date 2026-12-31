"""Run and report a six-hop portable translation cycle on trusted programs."""
import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.managed_frontend import jdk_launcher
from repository_engine.inventory import read_regular
from universal_migrator.bridges.dotnet import (
    PROJECT_FILE,
    PROJECT_TEXT,
    TARGET_FRAMEWORK,
)
from universal_migrator.io import json_bytes, write_new_file

CYCLE=('python','rust','cpp','java','csharp','c','python')
FILENAME={'python':'main.py','rust':'main.rs','cpp':'main.cpp','java':'Main.java','csharp':'Program.cs','c':'main.c'}


def _execute(language, source, cases):
    with TemporaryDirectory() as temporary:
        work=Path(temporary)
        entry=work/FILENAME[language]
        entry.write_text(source,encoding='utf-8')
        executable=work/'program.exe'
        command=[str(executable)]
        compile_command=None
        if language=='python':
            command=[sys.executable,'-I','-X','utf8',str(entry)]
        elif language=='java':
            compile_command=['javac','-proc:none','-encoding','UTF-8',entry.name]
            command=[jdk_launcher() or 'java','-Dfile.encoding=UTF-8','-cp',str(work),'Main']
        elif language=='csharp':
            (work/PROJECT_FILE).write_text(PROJECT_TEXT,encoding='utf-8')
            (work/'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>',encoding='utf-8')
            compile_command=['dotnet','build',PROJECT_FILE,'--nologo','-v:q','-p:NuGetAudit=false']
            command=['dotnet',str(work/'bin'/'Debug'/TARGET_FRAMEWORK/Path(PROJECT_FILE).with_suffix('.dll'))]
        elif language=='rust':
            compile_command=['rustc','--edition=2021','-Coverflow-checks=yes',entry.name,'-o',str(executable)]
        else:
            compiler,standard=('gcc','c17') if language=='c' else ('g++','c++17')
            compile_command=[compiler,'-std='+standard,entry.name,'-o',str(executable),'-lm']
        if compile_command:
            if shutil.which(compile_command[0]) is None:
                raise FileNotFoundError(compile_command[0])
            build=subprocess.run(compile_command,cwd=work,capture_output=True,timeout=60)
            if build.returncode:
                raise ValueError((build.stderr or build.stdout).decode(errors='replace')[:2000])
        rows=[]
        for case in cases:
            with TemporaryDirectory(dir=work) as case_dir:
                run=subprocess.run(command,input=case.encode('utf-8'),cwd=case_dir,capture_output=True,timeout=10)
            rows.append((run.returncode,run.stdout,run.stderr))
        return rows


def run_cycle(source, cases, *, trusted=False, translate=None, execute=_execute):
    if not trusted:
        raise ValueError('trusted program execution required')
    if not cases or len(cases)>32 or any(not isinstance(case,str) or len(case)>4096 for case in cases):
        raise ValueError('expected 1–32 bounded input cases')
    if translate is None:
        from migrator import translate_legacy as translate
    report={'status':'MATCH','languages':list(CYCLE),'hops':[],'proof':False}
    try:
        reference=execute(CYCLE[0],source,cases)
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:
        report.update(status='SOURCE_REJECTED',detail=str(error))
        return report
    for origin,target in zip(CYCLE,CYCLE[1:]):
        hop={'from':origin,'to':target}
        report['hops'].append(hop)
        try:
            source=translate(source,origin,target)
        except (ValueError,RuntimeError,RecursionError) as error:
            report['status']=hop['status']='TRANSLATION_REJECTED'
            hop['detail']=str(error)[:2000]
            break
        try:
            outcomes=execute(target,source,cases)
        except (OSError,ValueError,subprocess.TimeoutExpired) as error:
            report['status']=hop['status']='EXECUTION_UNAVAILABLE'
            hop['detail']=str(error)[:2000]
            break
        hop['code_sha256']=hashlib.sha256(source.encode()).hexdigest()
        mismatches=[i for i,(left,right) in enumerate(zip(reference,outcomes,strict=True)) if left!=right]
        if mismatches:
            report['status']=hop['status']='MISMATCH'
            index=mismatches[0]
            def observation(row):
                return {'exit':row[0],'stdout':row[1][:4096].decode(errors='replace'),
                        'stderr':row[2][:4096].decode(errors='replace')}
            hop['counterexample']={'stdin':cases[index],'source':observation(reference[index]),
                                   'target':observation(outcomes[index])}
            break
        hop['status']='MATCH'
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(prog='migrator.py cycle')
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--trusted',action='store_true',required=True)
    parser.add_argument('--stdin',action='append')
    options=parser.parse_args(argv)
    try:
        data=read_regular(options.source,1024*1024).decode('utf-8-sig')
        report=run_cycle(data,options.stdin or [''],trusted=True)
        write_new_file(options.output,json_bytes(report))
        return int(report['status']!='MATCH')
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:
        print(f'polyglot cycle rejected: {error}',file=sys.stderr)
        return 2
