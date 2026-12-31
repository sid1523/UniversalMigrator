"""Explicit trusted javac attribution and read-only graph ingestion.

No build scripts, annotation processors, plugins or external classpath. The
collector is not a sandbox; untrusted repositories must use external isolation.
"""
import base64
import hashlib
import tempfile
from pathlib import Path

from compiler_pipeline.managed_frontend import jdk_launcher

from .evaluated import begin, commit, ensure_capacity, seq, string
from .inventory import read_regular
from .trusted_tools import run as run_tool

SCHEMA='repository-java-attribution-v1'


def collect(root, files, *, trusted=False, timeout=30):
    if not trusted: raise ValueError('explicit trusted Java sources required; not a sandbox')
    root=Path(root).resolve(); java=jdk_launcher()
    if not java: raise ValueError('JDK unavailable')
    if not 1<=timeout<=120: raise ValueError('invalid Java timeout')
    if not 1<=len(files)<=2000 or len(set(files))!=len(files): raise ValueError('invalid Java source set')
    paths={}; total=0
    for name in sorted(files):
        p=root/name
        if Path(name).is_absolute() or p.resolve()!=p or not p.is_relative_to(root) or p.suffix!='.java': raise ValueError('invalid Java source path')
        data=read_regular(p,2*1024*1024); total+=len(data)
        if total>32*1024*1024: raise ValueError('Java source budget')
        paths[str(p)]=hashlib.sha256(data).hexdigest()
    # Empty source/class path; JDK standard modules are the only external types.
    # Do not inherit Java option injection variables or a user's classpath.
    import os
    env={k:v for k,v in os.environ.items() if k.upper() not in ('JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS','_JAVA_OPTIONS','CLASSPATH')}
    with tempfile.TemporaryDirectory() as tmp:
        result=run_tool([java,'-Xmx512m',str(Path(__file__).with_name('RepositoryJava.java')),tmp,*paths],cwd=tmp,env=env,timeout=timeout,max_output=64*1024*1024)
        if result.returncode: raise ValueError('javac attribution rejected: '+result.stderr[:8000].decode(errors='replace'))
        raw=result.stdout
        result=run_tool([java,'-version'],cwd=tmp,env=env,timeout=timeout,max_output=65536)
        if result.returncode: raise ValueError('Java version inspection rejected')
        version=result.stderr.decode(errors='replace').strip()
    for p,digest in paths.items():
        if hashlib.sha256(read_regular(p,2*1024*1024)).hexdigest()!=digest: raise ValueError('Java source changed')
    records=[]
    for line in raw.splitlines():
        fields=[base64.b64decode(v,validate=True).decode() for v in line.split(b'\t')]
        source,kind,tree,symbol,dest,caller,start,end,typ,element,modifiers=fields
        if source not in paths or (dest and dest not in paths): raise ValueError('unexpected Java source attribution')
        records.append(dict(source=source,kind=kind,tree=tree,symbol=symbol,destination=dest,caller=caller,start_utf16=int(start),end_utf16=int(end),type=typ,element=element,modifiers=modifiers))
        if len(records)>200000: raise ValueError('Java record budget')
    return dict(schema=SCHEMA,source_root=str(root),sources=paths,compiler_version=version,records=records,authorization=False)


def attach(graph, root, payload):
    root=Path(root).resolve()
    if payload.get('schema')!=SCHEMA or payload.get('source_root')!=str(root): raise ValueError('Java attribution root/schema mismatch')
    sources=payload['sources']; records=seq(payload['records'],200000)
    if not isinstance(sources,dict) or not 1<=len(sources)<=2000: raise ValueError('invalid Java source map')
    ids={}
    for path,digest in sorted(sources.items()):
        p=Path(path)
        if not p.is_absolute() or p.resolve()!=p or not p.is_relative_to(root): raise ValueError('Java source outside root')
        fid='file:'+p.relative_to(root).as_posix(); n=graph.nodes.get(fid,{})
        if n.get('language')!='java' or not n.get('sha256') or n['sha256']!=digest: raise ValueError('Java source missing or changed: '+fid)
        ids[path]=fid
    g,oid=begin(graph,root,'javac-attribution',payload)
    if oid in graph.nodes: return oid
    ensure_capacity(g,len(records),len(records)*4+len(ids))
    # Observation is linked from each source, but not back to every input unit:
    # unrelated units must not become target dependencies simply by co-analysis.
    for f in ids.values(): g.edge(f,oid,'build-input')
    defs={}; nodes=[]
    for i,r in enumerate(records):
        if r['source'] not in ids or (r['destination'] and r['destination'] not in ids) or r['kind'] not in ('declaration','call','reference') or type(r['start_utf16'])!=int or type(r['end_utf16'])!=int or not 0<=r['start_utf16']<=r['end_utf16']: raise ValueError('invalid Java attribution record')
        for k in ('symbol','tree','element'): string(r[k])
        for k in ('caller','type','modifiers'):
            if not isinstance(r[k],str): raise ValueError('invalid Java attribution field')
        nid=oid+':'+str(i); fid=ids[r['source']]
        g.node(nid,'java-symbol' if r['kind']=='declaration' else 'java-use',**{k:v for k,v in r.items() if k!='kind'},use_kind=r['kind'],authorization=False)
        g.edge(fid,nid,'declares-symbol' if r['kind']=='declaration' else 'call-site')
        if r['kind']=='declaration': defs.setdefault(r['symbol'],[]).append(nid)
        nodes.append((nid,r))
    for nid,r in nodes:
        if r['kind']=='declaration': continue
        dest=ids.get(r['destination'])
        if dest:
            g.edge(nid,dest,'reported-declaration')
            candidates=[x for x in defs.get(r['symbol'],[]) if g.nodes[x]['source']==r['destination']]
            if len(candidates)==1: g.edge(nid,candidates[0],'binding-candidate')
            else: g.diag(nid,'JAVA_DECLARATION_NODE_UNAVAILABLE',r['symbol'])
        else: g.diag(nid,'JAVA_EXTERNAL_SYMBOL_UNVERIFIED',r['symbol'])
        callers=defs.get(r['caller'],[])
        if len(callers)==1 and g.nodes[callers[0]]['source']==r['source']: g.edge(callers[0],nid,'call-site')
    g.diag(oid,'JAVA_ATTRIBUTION_UNATTESTED','external compiler observation; dynamic dispatch, classpath, build configuration and semantic lowering not certified')
    return commit(graph,g,oid)
