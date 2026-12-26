"""Paired acceptance and deterministic generation measurements, not native equivalence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
sys.path.insert(0,str(ROOT))
from universal_migrator.frameworks.catalog import LIBRARIES
from universal_migrator.frameworks.migration import OPERATIONS,TYPES
from universal_migrator.frameworks.web import WEB,lower_web,_NATIVE_FILES
from universal_migrator.frameworks.dynamic_web import lower_dynamic
from test_framework_migration import SOURCE
from test_framework_round5 import DYNAMIC

RUN='''import json,sys,hashlib
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.frameworks.migration import lower
from universal_migrator.frameworks.web import lower_web
try:
 from universal_migrator.frameworks.dynamic_web import lower_dynamic
except ImportError:
 lower_dynamic=None
out=[]
for c in json.load(sys.stdin):
 try:
  mode=c['mode']; f=lower if mode=='lower' else lower_web if mode=='web' else lower_dynamic
  if f is None: raise Unsupported('operation unavailable')
  args=[c['source_framework'],c['target_framework'],c['source']]+([c['type']] if mode=='lower' else [])
  files=f(*args); again=f(*args)
  if files!=again: raise RuntimeError('nondeterministic generation')
  out.append({'status':'generated','artifact_sha256':{k:hashlib.sha256(v).hexdigest() for k,v in sorted(files.items())}})
 except Unsupported as e:out.append({'status':'rejected','reason':str(e)})
 except Exception as e:out.append({'status':'error','reason':repr(e)})
print(json.dumps(out))
'''

def cases():
    rows=[]
    for op,apis in OPERATIONS.items():
        for s,fragment in apis.items():
            for t in apis:
                for typ in TYPES[op]:
                    rows.append(dict(mode='lower',operation=op,source_framework=s,target_framework=t,source=fragment,type=typ))
    for mode,op,emitter,source in [('web','static_json_get',lower_web,SOURCE),('web-dynamic','dynamic_json_get_string',lower_dynamic,DYNAMIC)]:
        for s in WEB:
            files=emitter('fastapi',s,source)
            code=files[_NATIVE_FILES.get(s,'urls.py' if s=='django' else 'app.py')].decode()
            for t in WEB:rows.append(dict(mode=mode,operation=op,source_framework=s,target_framework=t,source=code))
    return rows

def invoke(root,rows):
    p=subprocess.run([sys.executable,'-c',RUN],cwd=root,input=json.dumps(rows),text=True,capture_output=True,check=True,timeout=90)
    return json.loads(p.stdout)

def report(before):
    inputs=cases(); a=invoke(before,inputs); b=invoke(ROOT,inputs)
    if len(a)!=len(inputs) or len(b)!=len(inputs):raise RuntimeError('incomplete result')
    rows=[]
    for c,x,y in zip(inputs,a,b):
        rows.append({**{k:v for k,v in c.items() if k!='source'},'source_sha256':hashlib.sha256(c['source'].encode()).hexdigest(),'cross_language':LIBRARIES[c['source_framework']].language!=LIBRARIES[c['target_framework']].language,'before':x,'after':y})
    def summarize(rs):
        return {'routes':len(rs),'before_generated':sum(r['before']['status']=='generated' for r in rs),'after_generated':sum(r['after']['status']=='generated' for r in rs),'newly_generated':sum(r['before']['status']=='rejected' and r['after']['status']=='generated' for r in rs),'regressions':sum(r['before']['status']=='generated' and r['after']['status']!='generated' for r in rs),'unexpected_errors':sum(r[side]['status']=='error' for r in rs for side in ('before','after'))}
    return {'kind':'paired deterministic generation only, not native execution or external repository migration','summary':summarize(rows),'cross_language':summarize([r for r in rows if r['cross_language']]),'by_operation':{op:summarize([r for r in rows if r['operation']==op]) for op in sorted({r['operation'] for r in rows})},'rows':rows}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('before',type=Path);p.add_argument('output',type=Path);args=p.parse_args();r=report(args.before.resolve());args.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({k:r[k] for k in ('summary','cross_language','by_operation')},indent=2))
