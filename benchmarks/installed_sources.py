"""Attempt real installed upstream source functions; no network or package install.
Not whole-repository migrations. Reproduce with the recorded distribution versions.
"""
import argparse
from importlib.metadata import distribution, PackageNotFoundError
from pathlib import Path
import hashlib
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import compiler_pipeline.native.flow_engine as flow
import compiler_pipeline.native.semantic_core as core

CASES = [
 ('biopython','Bio/Cluster/cluster.c','getclustercentroids',()),
 ('MDAnalysis','MDAnalysis/lib/formats/src/xdrfile.c','xdr_tell',('MDAnalysis/lib/formats/include',)),
 ('MDAnalysis','MDAnalysis/lib/formats/src/xdrfile_xtc.c','read_xtc_natoms',('MDAnalysis/lib/formats/include',)),
 ('MDAnalysis','MDAnalysis/lib/formats/src/xdrfile_trr.c','read_trr_natoms',('MDAnalysis/lib/formats/include',)),
 ('MDAnalysis','MDAnalysis/lib/formats/src/trr_seek.c','read_trr_n_frames',('MDAnalysis/lib/formats/include',)),
 ('MDAnalysis','MDAnalysis/lib/formats/src/xtc_seek.c','read_xtc_n_frames',('MDAnalysis/lib/formats/include',)),
 ('numba','numba/cext/utils.c','aligned_size',()),
 ('numba','numba/_helperlib.c','reraise_exc_is_none',()),
 ('blosc2','blosc2/matmul_kernels.c','b2_get_matmul_backend',()),
 ('snowflake-connector-python','snowflake/connector/nanoarrow_cpp/ArrowIterator/nanoarrow.c','ArrowNanoarrowVersionInt',()),
]


def run():
    results=[]
    for package,relative,name,includes in CASES:
        row={'distribution':package,'file':relative,'function':name}
        try:
            dist=distribution(package); row['version']=dist.version
            path=Path(dist.locate_file(relative)); row['source_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            row['source_lines']=len(path.read_bytes().splitlines())
            include_dirs=[str(dist.locate_file(i)) for i in includes]
            # Python development headers are a recorded host dependency, not assumed bundled.
            python_header=Path('/usr/include')/f'python{sys.version_info.major}.{sys.version_info.minor}'
            if python_header.is_dir(): include_dirs.append(str(python_header))
            row['include_dirs']=include_dirs
            prog=flow.Program(flow.extract(path,core.SemanticProfile('c'),[name],trusted=True,include_dirs=include_dirs,timeout=20))
            report=flow.lower(prog,core.SemanticProfile('cpp'))
            row.update(status='GENERATED_NOT_BEHAVIORALLY_VERIFIED',generated_sha256=report['code_digest'],generated_bytes=len(report['code'].encode()))
        except (PackageNotFoundError,FileNotFoundError) as error:
            row.update(status='SOURCE_UNAVAILABLE',detail=str(error))
        except (ValueError,OSError,RecursionError) as error:
            row.update(status='REJECTED',code=getattr(error,'code',type(error).__name__),detail=str(error)[:1500])
        results.append(row)
        print(package, name, row['status'], file=sys.stderr, flush=True)
    return {'kind':'installed-distribution selected-function probes, not whole repositories',
            'attempted':sum(x['status']!='SOURCE_UNAVAILABLE' for x in results),
            'generated':sum(x['status']=='GENERATED_NOT_BEHAVIORALLY_VERIFIED' for x in results),
            'behaviorally_verified':0,'results':results}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('report',type=Path);parser.add_argument('--trusted',action='store_true',required=True)
    args=parser.parse_args();result=run();args.report.write_text(json.dumps(result,indent=2)+'\n')
