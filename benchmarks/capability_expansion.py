"""Compare identical local probes and bundled projects on two engine revisions.

This measures generation only, not semantic equivalence or external repository
coverage. Run from the expanded checkout with an extracted original checkout:
    python benchmarks/capability_expansion.py /path/to/original report.json
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))
from migrator import LANGS
from test_capability_expansion import ARRAY_SOURCES, COLLECTION_SOURCE, java_main

RUN_TRANSLATE = '''import json,sys
from migrator import translate, translate_legacy
from universal_migrator.legacy.frontend import Unsupported
record=json.load(sys.stdin)
try:
    fn=translate if record['strict'] else translate_legacy
    code=fn(record['source'],record['language'],record['target'],**({} if record['strict'] else {'rich':True}))
    print(json.dumps({'status':'generated','bytes':len(code.encode())}))
except Unsupported as e:
    print(json.dumps({'status':'rejected','detail':str(e)}))
'''


def invoke(engine, record):
    result = subprocess.run([sys.executable, '-c', RUN_TRANSLATE], cwd=engine,
                            input=json.dumps(record), capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        return {'status': 'unexpected', 'detail': result.stderr[-1000:]}
    return json.loads(result.stdout)


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def projects(engine, manifest, source_lang, target, mode):
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / 'project'
        result = subprocess.run([sys.executable, str(engine / 'migrator.py'), str(manifest), str(dest),
                                 '--from', source_lang, '--to', target, '--legacy-portable', '--' + mode],
                                cwd=engine, capture_output=True, text=True, timeout=30)
        if result.returncode == 0 and dest.is_dir() and any(p.is_file() for p in dest.rglob('*')):
            return {'status': 'generated'}
        if result.returncode == 2 and not dest.exists():
            return {'status': 'rejected', 'detail': result.stderr.strip()[-1000:]}
        return {'status': 'unexpected', 'detail': result.stderr[-1000:]}


def summary(rows):
    return {'routes':len(rows), **{version:{status:sum(row[version]['status']==status for row in rows)
            for status in ('generated','rejected','unexpected')} for version in ('before','after')}}


def compare(before):
    probes=[]
    for name,lang,source in [('unicode-and-lists','python',COLLECTION_SOURCE),
                             *((f'array-{lang}',lang,source) for lang,source in ARRAY_SOURCES.items())]:
        for target in LANGS:
            probes.append((name,{'source':source,'language':lang,'target':target,'strict':False}))
    probes.append(('strict-java-integers',{'source':java_main('int a=0xffff_ffff; a >>>= 5; System.out.println(Integer.rotateLeft(a,2));'),
                                           'language':'java','target':'python','strict':True}))
    rows=[]
    for name,record in probes:
        rows.append({'probe':name,'language':record['language'],'target':record['target'],'strict':record['strict'],
                     'source_sha256':hashlib.sha256(record['source'].encode()).hexdigest(),
                     'before':invoke(before,record),'after':invoke(ROOT,record)})
    bundled=[]
    for relative,lang,mode in [('examples/project/project.json','python','project'),
                               ('examples/csharp_project/project.json','python','project'),
                               ('examples/workspace/project.json','c','workspace')]:
        manifest=ROOT / relative
        # Confirm these are the original, unchanged project trees; run both
        # engines on the same original manifest and source files.
        original=before/relative
        files={str(p.relative_to(manifest.parent)):file_digest(p) for p in manifest.parent.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
        original_files={str(p.relative_to(original.parent)):file_digest(p) for p in original.parent.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
        if files!=original_files: raise ValueError('bundled project differs: '+relative)
        for target in LANGS:
            if target==lang:continue
            bundled.append({'project':relative,'language':lang,'target':target,'source_sha256':files,
                            'before':projects(before,original,lang,target,mode),
                            'after':projects(ROOT,original,lang,target,mode)})
    return {'kind':'generation-only paired local measurements; not upstream repository equivalence',
            'targeted_probes':{'summary':summary(rows),'routes':rows},
            'unchanged_bundled_projects':{'summary':summary(bundled),'routes':bundled},
            'upstream_corpus':{'status':'not_measured','note':'Requires identical checksum-verified archive cache; use the existing real_codebases benchmark on each engine revision.'}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args()
    with args.output.open('x',encoding='utf-8') as out:
        json.dump(compare(args.before.resolve()),out,indent=2);out.write('\n')
