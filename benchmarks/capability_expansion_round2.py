"""Paired generation measurements against the preceding expansion checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import capability_expansion as base
from migrator import LANGS
from test_capability_expansion_round2 import LIBRARY, FILES, EXCEPTIONS, GATHER, OBJECTS, JAVA

base.RUN_TRANSLATE = base.RUN_TRANSLATE.replace("{'rich':True}","{'rich':not record.get('advanced',False),'advanced':record.get('advanced',False)}")

def compare(before):
    rows=[]
    cases=[('library',LIBRARY,False),('file-and-csv',FILES,False),('typed-exceptions',EXCEPTIONS,True),('pure-gather',GATHER,True),('derived-constructors',OBJECTS,True)]
    routes=[(name,dict(source=source,language='python',target=target,strict=False,advanced=advanced)) for name,source,advanced in cases for target in LANGS]
    routes.append(('strict-java-control',dict(source=JAVA,language='java',target='python',strict=True)))
    for name,record in routes:
        rows.append(dict(probe=name,language=record['language'],target=record['target'],strict=record['strict'],source_sha256=hashlib.sha256(record['source'].encode()).hexdigest(),before=base.invoke(before,record),after=base.invoke(base.ROOT,record)))
    bundled=[]
    for relative,lang,mode in [('examples/project/project.json','python','project'),('examples/csharp_project/project.json','python','project'),('examples/workspace/project.json','c','workspace')]:
        original=before/relative
        manifest=base.ROOT/relative
        def digest(path):return {str(p.relative_to(path.parent)):base.file_digest(p) for p in path.parent.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
        if digest(original)!=digest(manifest):raise ValueError('fixture changed: '+relative)
        for target in LANGS:
            if target!=lang:
                bundled.append(dict(project=relative,language=lang,target=target,source_sha256=digest(original),before=base.projects(before,original,lang,target,mode),after=base.projects(base.ROOT,original,lang,target,mode)))
    return dict(kind='paired generation-only tests; not external repository equivalence',targeted_probes=dict(summary=base.summary(rows),routes=rows),unchanged_bundled_projects=dict(summary=base.summary(bundled),routes=bundled),upstream_corpus=dict(status='not_measured',reason='Pinned source archive cache unavailable'))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('before',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    report=compare(a.before.resolve());a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v['summary'] for k,v in report.items() if isinstance(v,dict) and 'summary' in v}))
