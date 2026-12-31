"""Import CMake File API codemodel v2, without running CMake or trusting replies.

One source-defined target per configuration; source membership from the observed
model is separate from static target guesses. No reply constitutes emission authority.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath

from universal_migrator.io import parse_manifest

from .inventory import read_regular


def attach(graph, root, index_path):
    root=Path(root).resolve(); index_path=Path(index_path); reply=index_path.parent
    budget=64*1024*1024; used=0; digests={}
    def read(path):
        nonlocal used
        data=read_regular(path,min(8*1024*1024,budget-used)); used+=len(data)
        digests[path.name]=hashlib.sha256(data).hexdigest()
        result=parse_manifest(data.decode('utf-8-sig'))
        if not isinstance(result,dict): raise ValueError('expected File API object')
        return result
    def object_file(record):
        name=record['jsonFile']
        if not isinstance(name,str) or name in ('.','..') or PurePosixPath(name).name!=name or '\\' in name or ':' in name or not name.endswith('.json'): raise ValueError('unsafe File API object path')
        return read(reply/name)
    index=read(index_path)
    models=[o for o in index['objects'] if o.get('kind')=='codemodel' and o.get('version',{}).get('major')==2]
    if len(models)!=1: raise ValueError('expected one codemodel v2 object')
    model=object_file(models[0]); paths=model['paths']
    if model.get('kind')!='codemodel' or model.get('version',{}).get('major')!=2 or not Path(paths['source']).is_absolute() or Path(paths['source']).resolve()!=root: raise ValueError('codemodel source root/version mismatch')
    build=Path(paths['build'])
    if not build.is_absolute(): raise ValueError('absolute build directory required')
    configurations=model['configurations']; records=[]; seen=set()
    if len(configurations)>128: raise ValueError('configuration limit')
    for config in configurations:
        name=config['name']
        if not isinstance(name,str) or name in seen: raise ValueError('duplicate/invalid configuration')
        seen.add(name); ids=set()
        for entry in config['targets']:
            t=object_file(entry)
            if t['id']!=entry['id'] or t['name']!=entry['name'] or t['id'] in ids: raise ValueError('target identity mismatch')
            ids.add(t['id']); records.append((name,t))
            if len(records)>10000: raise ValueError('target limit')
    # Construct in temporary graph: malformed input cannot leave a half-import.
    from .model import Graph
    result=Graph(nodes=dict(graph.nodes),edges=set(graph.edges),diagnostics=set(graph.diagnostics))
    tag=hashlib.sha256(json.dumps(digests,sort_keys=True).encode()).hexdigest(); pid='cmake-observation:'+tag
    if pid in result.nodes: return pid
    result.node(pid,'build-observation',system='cmake-file-api',digests=digests,source_root=str(root),build_root=str(build),generator=index.get('cmake',{}).get('generator'),authorization=False)
    result.edge('repository',pid,'contains')
    def local(value):
        if not isinstance(value,str): raise ValueError('invalid source path')
        try: path=(root/value).resolve().relative_to(root).as_posix()
        except (ValueError,OSError,RuntimeError): return None
        fid='file:'+path
        return fid if fid in result.nodes and result.nodes[fid].get('sha256') else None
    generator_targets={(config,t['id']) for config,t in records if t.get('isGeneratorProvided') is True}
    source_targets=[(config,t) for config,t in records if (config,t['id']) not in generator_targets]
    targets={}
    for config,t in source_targets:
        key=hashlib.sha256(json.dumps([tag,str(root),str(build),config,t['id']]).encode()).hexdigest(); tid='target:cmake-observed:'+key
        targets[config,t['id']]=tid
        groups=t.get('compileGroups',[]); sources=t.get('sources',[])
        if not isinstance(groups,list) or not isinstance(sources,list): raise ValueError('invalid compile groups or sources')
        langs=sorted({g['language'] for g in groups}); language={'C':'c','CXX':'cpp'}.get(langs[0]) if len(langs)==1 else None
        result.node(tid,'target',name=t['name'],target_type=t['type'].lower(),language=language,configuration=config,observed_id=t['id'],observation=pid,compile_groups=groups,link=t.get('link'),archive=t.get('archive'),artifacts=t.get('artifacts',[]),authorization=False)
        result.edge(pid,tid,'declares'); result.edge(tid,pid,'build-input'); result.diag(tid,'CMAKE_OBSERVATION_UNVERIFIED','externally supplied model; no source snapshot or build execution attestation')
        for i,source in enumerate(sources):
            group=source.get('compileGroupIndex')
            if group is not None and (type(group)!=int or not 0<=group<len(groups) or i not in groups[group].get('sourceIndexes',[])): raise ValueError('inconsistent compile group membership')
            path=source['path']
            if source.get('isGenerated'):
                result.diag(tid,'CMAKE_GENERATED_SOURCE_UNVERIFIED',path); continue
            fid=local(path)
            if fid: result.edge(tid,fid,'source',f'File API compile group {group}')
            else: result.diag(tid,'CMAKE_SOURCE_UNAVAILABLE',path)
        for group_index,g in enumerate(groups):
            indexes=g.get('sourceIndexes',[])
            if len(set(indexes))!=len(indexes): raise ValueError('duplicate compile group source index')
            for i in indexes:
                if type(i)!=int or not 0<=i<len(sources) or sources[i].get('compileGroupIndex')!=group_index: raise ValueError('invalid compile group source index')
        for path in t.get('backtraceGraph',{}).get('files',[]):
            fid=local(path)
            if fid: result.edge(tid,fid,'build-input','File API backtrace')
            else: result.diag(tid,'CMAKE_EXTERNAL_BUILD_INPUT',path)
        # Root configuration script always contributes to target model.
        fid=local('CMakeLists.txt')
        if fid: result.edge(tid,fid,'build-input','root configuration')
    for config,t in source_targets:
        tid=targets[config,t['id']]
        for d in t.get('dependencies',[]):
            key=(config,d['id'])
            if key in generator_targets:
                continue
            dst=targets.get(key)
            if dst: result.edge(tid,dst,'links','File API target dependency')
            else: result.diag(tid,'CMAKE_TARGET_DEPENDENCY_UNRESOLVED',d['id'])
    graph.nodes=result.nodes; graph.edges=result.edges; graph.diagnostics=result.diagnostics
    return pid
