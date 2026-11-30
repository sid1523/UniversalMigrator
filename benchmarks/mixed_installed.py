"""Two small installed-source probes; not repository or project migrations.
Recompile the complete original and mixed translation units with a small harness.
"""
import argparse
import hashlib
from importlib.metadata import distribution, PackageNotFoundError
import json
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compiler_pipeline import mixed


def run():
    cases = [('cmake-installation', Path('/usr/share/cmake-3.31/Modules/CheckIPOSupported/foo.c'), 'foo', False, None)]
    try:
        dist = distribution('snowflake-connector-python')
        cases.append(('snowflake-connector-python',Path(dist.locate_file('snowflake/connector/nanoarrow_cpp/ArrowIterator/nanoarrow.c')),'ArrowNanoarrowVersionInt',True,dist.version))
    except PackageNotFoundError:
        cases.append(('snowflake-connector-python',None,'ArrowNanoarrowVersionInt',True,None))
    rows=[]
    for origin,source,name,macros,version in cases:
        row={'origin':origin,'version':version,'function':name,'constant_macros':macros}
        try:
            if source is None or not source.is_file():
                raise FileNotFoundError('installed source not found')
            data=source.read_bytes();row.update(source_sha256=hashlib.sha256(data).hexdigest(), source_lines=len(data.splitlines()))
            files,report=mixed.generate(source,[name],trusted=True,allow_constant_macros=macros)
            row['migration']=report
            with tempfile.TemporaryDirectory() as d:
                tmp=Path(d)
                for filename,content in files.items(): (tmp/filename).write_bytes(content)
                (tmp/'harness.c').write_text(f'#include <stdio.h>\nint {name}(void);\nint main(void){{printf("%d\\n",{name}());return 0;}}\n')
                flags=['-I',str(source.parent)]
                commands=[['clang','-std=c17',*flags,str(source),'harness.c','-lm','-o','original'],
                          ['clang','-std=c17',*flags,'-c','retained.c','-o','retained.o'],
                          ['clang','-std=c17','-c','harness.c','-o','harness.o'],
                          ['clang++','-std=c++20','-c','migrated.cpp','-o','migrated.o'],
                          ['clang++','retained.o','migrated.o','harness.o','-lm','-o','mixed']]
                for cmd in commands:
                    proc=subprocess.run(cmd,cwd=tmp,capture_output=True,timeout=60)
                    if proc.returncode: raise ValueError('compile/link rejected: '+proc.stderr.decode(errors='replace')[:3000])
                result=[]
                for exe in ('original','mixed'):
                    p=subprocess.run([str(tmp/exe)],cwd=tmp,capture_output=True,timeout=10)
                    result.append({'returncode':p.returncode,'stdout':p.stdout.decode(),'stderr':p.stderr.decode()})
                row.update(original=result[0],mixed=result[1],status='TESTED_EQUIVALENT' if result[0]==result[1] and result[0]['returncode']==0 else 'MISMATCH')
        except FileNotFoundError as e: row.update(status='SOURCE_OR_TOOL_UNAVAILABLE',detail=str(e))
        except (OSError,ValueError,subprocess.TimeoutExpired) as e: row.update(status='REJECTED',detail=str(e))
        rows.append(row);print(origin,name,row['status'],file=sys.stderr,flush=True)
    return {'scope':'selected nullary functions, full translation unit compilation and link, one execution per case; not whole-repository migration', 'cases':rows,'attempted':len(rows),'matched':sum(r['status']=='TESTED_EQUIVALENT' for r in rows)}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('report',type=Path);parser.add_argument('--trusted',action='store_true',required=True)
    args=parser.parse_args();args.report.write_text(json.dumps(run(),indent=2)+'\n')
