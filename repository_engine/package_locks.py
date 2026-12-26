"""Package records and candidate dependency links from static lockfiles."""
import tomllib

from universal_migrator.io import parse_manifest

from .resolution import compatible, normalize


def lock(builds,fid,data):
    p=builds.project(fid); system=builds.g.nodes[fid]['build_system']
    d=tomllib.loads(data.decode('utf-8-sig'))
    packages=d.get('package',[]); index={}
    if not isinstance(packages,list): raise ValueError('expected lockfile package list')
    eco='cargo' if system=='cargo-lock' else 'pypi'
    for pkg in packages:
        if not isinstance(pkg,dict) or not isinstance(pkg.get('name'),str) or not pkg['name']: raise ValueError('invalid lockfile package record')
        name=pkg['name']
        if 'version' in pkg:
            version=pkg['version']
            if not isinstance(version,str): raise ValueError('invalid lockfile package version')
        elif system=='uv-lock':
            version=''
        else:
            raise KeyError('version')
        node=builds.dep(p,system,name,version,'locked',record=pkg)
        if not version: builds.g.diag(node,'LOCK_VERSION_MISSING',name)
        index.setdefault(normalize(eco,name),[]).append((version,node,pkg))
    for pkg in packages:
        nodes=[n for v,n,record in index[normalize(eco,pkg['name'])] if record==pkg]
        if len(nodes)!=1: continue
        deps=pkg.get('dependencies',[])
        if isinstance(deps,dict): deps=[{'name':n,'version':v if isinstance(v,str) else v.get('version') if isinstance(v,dict) else '<unresolved>'} for n,v in deps.items()]
        for entry in deps:
            if isinstance(entry,str):
                parts=entry.split(); name=parts[0] if parts else ''; version=parts[1] if len(parts)>1 else None
            elif isinstance(entry,dict): name=entry.get('name'); version=entry.get('version')
            else: continue
            found=[]
            for v,n,record in index.get(normalize(eco,name or ''),[]):
                if isinstance(entry,str) and len(parts)>2 and record.get('source')!=' '.join(parts[2:]).strip('()'): continue
                if isinstance(entry,dict) and 'source' in entry and entry['source']!=record.get('source'): continue
                if not version or v==version or (system=='poetry-lock' and compatible('pypi',version,v) is True): found.append(n)
            if len(found)==1: builds.g.edge(nodes[0],found[0],'lock-candidate')
            else: builds.g.diag(nodes[0],'LOCK_EDGE_UNRESOLVED',repr(entry))
    builds.g.diag(p,'LOCK_NOT_RESOLVED','lock records are observed, not an evaluated dependency solution')


def nuget_lock(builds,fid,data):
    p=builds.project(fid); d=parse_manifest(data.decode('utf-8-sig'))
    for framework,packages in d.get('dependencies',{}).items():
        index={}
        for name,record in packages.items():
            index[normalize('nuget',name)]=builds.dep(p,'nuget',name,record.get('resolved',''),'locked',framework=framework,record=record)
        for name,record in packages.items():
            src = index[normalize('nuget',name)]
            for dependency in record.get('dependencies',{}):
                dep_key = normalize('nuget',dependency)
                if dep_key in index: builds.g.edge(src,index[dep_key],'lock-candidate')
                else: builds.g.diag(src,'LOCK_EDGE_UNRESOLVED',dependency)
    builds.g.diag(p,'LOCK_NOT_RESOLVED','lock records observed, not validated against effective project')
