"""Read externally evaluated Cargo/NuGet models; never run package/build tools.

The inputs are observations, not attestations. Model-local identities and
configuration-specific edges are kept separate from static guesses.
"""
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from .inventory import read_manifest
from .model import Graph


def stable(prefix, value):
    return prefix+hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',', ':')).encode()).hexdigest()


def load(path):
    return read_manifest(path,32*1024*1024)


def obj(v):
    if not isinstance(v,dict): raise ValueError('expected object')
    return v


def seq(v, limit=100000):
    if not isinstance(v,list) or len(v)>limit: raise ValueError('invalid or oversized sequence')
    return v


def string(v):
    if not isinstance(v,str) or not v or '\0' in v: raise ValueError('expected nonempty string')
    return v


def local(g, root, value):
    p=Path(string(value))
    if not p.is_absolute(): raise ValueError('absolute model path required')
    try: rel=p.resolve().relative_to(root).as_posix()
    except (ValueError,OSError,RuntimeError): return None
    fid='file:'+rel
    return fid if g.nodes.get(fid,{}).get('sha256') else None


def begin(graph, root, system, payload):
    g=Graph(dict(graph.nodes),set(graph.edges),set(graph.diagnostics))
    oid=stable('build-observation:',[system,payload])
    g.node(oid,'build-observation',system=system,model_sha256=stable('',payload),source_root=str(root),authorization=False)
    g.edge('repository',oid,'contains')
    return g,oid


def ensure_capacity(g, nodes=0, edges=0):
    if len(g.nodes)+nodes>1000000 or len(g.edges)+edges>4000000: raise ValueError('evaluated graph budget exceeded')


def commit(graph,g,oid):
    ensure_capacity(g)
    graph.nodes,graph.edges,graph.diagnostics=g.nodes,g.edges,g.diagnostics
    return oid


def cargo(graph,root,payload):
    root=Path(root).resolve(); obj(payload)
    if payload.get('version')!=1 or not Path(string(payload['workspace_root'])).is_absolute() or Path(payload['workspace_root']).resolve()!=root: raise ValueError('Cargo metadata v1 workspace root mismatch')
    g,oid=begin(graph,root,'cargo-metadata',payload)
    if oid in graph.nodes: return oid
    packages={}; resolved={}; package_targets=defaultdict(list)
    for p in seq(payload['packages'],20000):
        pid=string(p['id']); name=string(p['name']); version=string(p['version'])
        if pid in packages: raise ValueError('duplicate Cargo package identity')
        packages[pid]=p
        ensure_capacity(g,1,2)
        nid=stable('cargo-package:',[oid,pid]); mf=local(g,root,p['manifest_path'])
        g.node(nid,'dependency',ecosystem='cargo',name=name,constraint=version,scope='observed-package',package_id=pid,source=p.get('source'),edition=p.get('edition'),links=p.get('links'),authorization=False)
        g.edge(nid,oid,'build-input')
        if mf: g.edge(nid,mf,'manifest')
        elif p.get('source') is None: g.diag(nid,'CARGO_LOCAL_PACKAGE_UNAVAILABLE',p['manifest_path'])
        if p.get('links'): g.diag(nid,'CARGO_NATIVE_LINK_UNVERIFIED',p['links'])
        if mf:
            for t in seq(p['targets'],10000):
                kinds=seq(t['kind'],32); name=string(t['name']); path=string(t['src_path']); fid=local(g,root,path)
                ensure_capacity(g,1,3)
                if not kinds or not all(isinstance(k,str) for k in kinds): raise ValueError('invalid Cargo target kinds')
                tid=stable('target:cargo-observed:',[oid,pid,name,kinds,path])
                if tid in g.nodes: raise ValueError('duplicate Cargo target')
                kind='library' if set(kinds)&{'lib','rlib','dylib','staticlib','cdylib','proc-macro'} else {'bin':'executable','custom-build':'build-script','bench':'benchmark'}.get(kinds[0],kinds[0])
                g.node(tid,'target',name=name,target_type=kind,language='rust',package_id=pid,observation=oid,crate_types=seq(t['crate_types'],32),required_features=t.get('required-features',[]),edition=t.get('edition'),authorization=False)
                g.edge(oid,tid,'declares'); g.edge(tid,nid,'depends')
                if fid: g.edge(tid,fid,'source','Cargo crate root')
                else: g.diag(tid,'CARGO_CRATE_ROOT_UNAVAILABLE',path)
                g.diag(tid,'CARGO_TARGET_UNVERIFIED','crate root only; cfg, macro expansion, generated files and target-specific dependency activation not evaluated')
                package_targets[pid].append((tid,kind))
    members=seq(payload['workspace_members'],20000)
    if len(set(members))!=len(members) or not set(members)<=packages.keys(): raise ValueError('unknown or duplicate workspace member')
    resolve=payload.get('resolve')
    if resolve is None:
        g.diag(oid,'CARGO_RESOLVE_MISSING','metadata generated without resolved dependencies')
    else:
        for n in seq(obj(resolve)['nodes'],20000):
            pid=string(n['id'])
            if pid not in packages or pid in resolved: raise ValueError('invalid Cargo resolve identity')
            resolved[pid]=n
        if set(resolved)!=set(packages): raise ValueError('Cargo resolution/package set mismatch')
    for pid,n in sorted(resolved.items()):
        nid=stable('cargo-package:',[oid,pid]); features=seq(n['features'],10000)
        if not all(isinstance(f,str) for f in features): raise ValueError('invalid feature')
        g.nodes[nid]['active_features']=sorted(set(features))
        deps=seq(n['deps'],20000)
        if set(seq(n['dependencies'],20000))!={d['pkg'] for d in deps}: raise ValueError('Cargo dependency lists disagree')
        for d in deps:
            dst=string(d['pkg']); alias=string(d['name'])
            if dst not in resolved: raise ValueError('unknown resolved Cargo dependency')
            if not d['dep_kinds']: raise ValueError('missing Cargo dependency kind')
            for k in seq(d['dep_kinds'],1000):
                kind=k.get('kind') or 'normal'; condition=k.get('target')
                if kind not in ('normal','dev','build') or not isinstance(condition,(str,type(None))): raise ValueError('invalid Cargo dependency kind')
                # Keep conditional/dev/build relationships visible but do not
                # claim they are active for every individual target.
                evidence=json.dumps({'alias':alias,'kind':kind,'target':condition},sort_keys=True)
                ensure_capacity(g,edges=2+(1+len(package_targets[pid]))*(1+len(package_targets[dst])))
                dest=stable('cargo-package:',[oid,dst]); g.edge(nid,dest,'observed-package-dependency',evidence)
                if kind=='normal':
                    g.edge(nid,dest,'depends',evidence)
                    for other,other_kind in package_targets[dst]:
                        if other_kind=='library': g.edge(nid,other,'links',evidence)
                for tid,t_kind in package_targets[pid]:
                    if kind=='dev' and t_kind not in ('test','benchmark','example'): continue
                    if kind=='build' and t_kind!='build-script': continue
                    g.edge(tid,dest,'depends',evidence)
                    for other,other_kind in package_targets[dst]:
                        if other_kind=='library': g.edge(tid,other,'links',evidence)
        # The crate's own library and build script are distinct targets.
        ensure_capacity(g,edges=len(package_targets[pid])**2)
        for tid,kind in package_targets[pid]:
            for other,other_kind in package_targets[pid]:
                if tid!=other and (other_kind=='build-script' or (other_kind=='library' and kind not in ('library','build-script'))): g.edge(tid,other,'links','same-package build candidate')
    for lock in ('Cargo.toml','Cargo.lock'):
        fid='file:'+lock
        if fid in g.nodes: g.edge(oid,fid,'build-input')
    g.diag(oid,'CARGO_METADATA_UNATTESTED','external metadata; invocation, platform, freshness and package bytes not independently verified')
    return commit(graph,g,oid)


def nuget(graph,root,payload):
    root=Path(root).resolve(); obj(payload)
    if payload.get('version')!=3: raise ValueError('expected NuGet assets version 3')
    project=obj(payload['project']); restore=obj(project['restore']); mf=local(graph,root,restore['projectPath'])
    if not mf or graph.nodes[mf]['build_system']!='msbuild-project': raise ValueError('assets project not in source inventory')
    g,oid=begin(graph,root,'nuget-assets',payload)
    if oid in graph.nodes: return oid
    libraries=obj(payload['libraries']); targets=obj(payload['targets'])
    if len(targets)>128 or len(libraries)>100000: raise ValueError('NuGet model budget exceeded')
    static='project:'+graph.nodes[mf]['path']
    static_targets={e.target for e in g.edges if e.source==static and e.kind=='declares'}
    source_candidates=sorted({e.target for e in g.edges if e.kind in ('source','source-candidate') and e.source in static_targets})
    g.edge(oid,mf,'build-input')
    for config,entries in sorted(targets.items()):
        string(config); obj(entries)
        if len(entries)>20000: raise ValueError('NuGet target package limit')
        ensure_capacity(g,1+len(entries),3+len(source_candidates)+3*len(entries))
        tid=stable('target:nuget-observed:',[oid,config]); g.node(tid,'target',name=restore.get('projectName',graph.nodes[mf]['path']),target_type='project-configuration',language='csharp',configuration=config,project_file=mf,observation=oid,authorization=False)
        g.edge(oid,tid,'declares'); g.edge(tid,oid,'build-input')
        for fid in source_candidates: g.edge(tid,fid,'source-candidate','static project source; assets does not evaluate Compile items')
        g.diag(tid,'NUGET_COMPILE_ITEMS_UNVERIFIED','restore assets do not enumerate effective project source files')
        index={}
        for key,record in sorted(entries.items()):
            name,sep,version=string(key).rpartition('/')
            if not sep or not name or not version or key not in libraries: raise ValueError('invalid or missing NuGet library identity')
            obj(record); lib=obj(libraries[key]); typ=string(record['type'])
            if lib.get('type')!=typ: raise ValueError('NuGet library type mismatch')
            if name.casefold() in index: raise ValueError('ambiguous NuGet package per configuration')
            nid=stable('nuget-package:',[oid,config,key]); index[name.casefold()]=nid
            assets={k:sorted(obj(record[k])) for k in ('compile','runtime','native','runtimeTargets','resource','build','buildTransitive','contentFiles') if k in record}
            g.node(nid,'dependency',ecosystem='nuget',name=name,constraint=version,scope='observed-package',configuration=config,package_type=typ,assets=assets,package_sha512=lib.get('sha512'),authorization=False)
            if typ=='project':
                rel=lib.get('msbuildProject',lib.get('path'))
                if isinstance(rel,str):
                    candidate=(root/graph.nodes[mf]['path']).parent/rel
                    fid=local(g,root,str(candidate.absolute()))
                    if fid and g.nodes[fid]['build_system']=='msbuild-project': g.edge(nid,fid,'manifest')
                    else: g.diag(nid,'NUGET_PROJECT_UNAVAILABLE',rel)
                else: g.diag(nid,'NUGET_PROJECT_UNAVAILABLE',key)
        for key,record in sorted(entries.items()):
            nid=index[key.rpartition('/')[0].casefold()]
            ensure_capacity(g,edges=len(obj(record.get('dependencies',{}))))
            for name,constraint in sorted(obj(record.get('dependencies',{})).items()):
                if name.casefold() not in index: g.diag(nid,'NUGET_RESOLVED_EDGE_MISSING',name)
                else: g.edge(nid,index[name.casefold()],'depends',string(constraint))
        framework=config.split('/',1)[0]; frameworks=obj(project.get('frameworks',{})); fw=frameworks.get(framework)
        if fw is None:
            fw_candidates=[v for k,v in frameworks.items() if isinstance(v,dict) and v.get('targetAlias')==framework]
            fw=fw_candidates[0] if len(fw_candidates)==1 else None
        if fw is None: g.diag(tid,'NUGET_FRAMEWORK_UNRESOLVED',framework)
        else:
            direct=set(obj(fw.get('dependencies',{})))
            restore_fw=obj(restore.get('frameworks',{})).get(framework,{})
            for path,rec in obj(restore_fw.get('projectReferences',{})).items():
                fid=local(g,root,rec.get('projectPath',path))
                if fid: g.edge(tid,fid,'build-input','restored project reference')
                else: g.diag(tid,'NUGET_PROJECT_UNAVAILABLE',path)
            for name in sorted(direct):
                if name.casefold() in index: g.edge(tid,index[name.casefold()],'depends','restored direct dependency')
                else: g.diag(tid,'NUGET_DIRECT_DEPENDENCY_UNRESOLVED',name)
            # Project references may not occur in framework.dependencies.
            for nid in index.values():
                if g.nodes[nid]['package_type']=='project': g.edge(tid,nid,'depends','restored project candidate')
        # Preserve every resolved package as configuration evidence, even if
        # the direct dependency model is incomplete.
        for nid in index.values(): g.edge(tid,nid,'resolved-package')
    g.diag(oid,'NUGET_ASSETS_UNATTESTED','external restore model; package bytes, freshness and effective MSBuild configuration not independently verified')
    return commit(graph,g,oid)


def msbuild(graph,root,payload):
    """MSBuild -getProperty:... -getItem:... JSON (MSBuild 17.8+)."""
    root=Path(root).resolve(); obj(payload); props=obj(payload['Properties']); items=obj(payload['Items'])
    mf=local(graph,root,props['MSBuildProjectFullPath'])
    if not mf or graph.nodes[mf]['build_system']!='msbuild-project': raise ValueError('evaluated MSBuild project not in source inventory')
    framework=string(props['TargetFramework']); rid=props.get('RuntimeIdentifier','')
    if not isinstance(rid,str): raise ValueError('invalid runtime identifier')
    if 'Compile' not in items or 'ProjectReference' not in items: raise ValueError('Compile and ProjectReference item queries required')
    g,oid=begin(graph,root,'msbuild-items',payload)
    if oid in graph.nodes: return oid
    config=framework+('/'+rid if rid else '')
    tid=stable('target:msbuild-observed:',[oid,config]); lang={'csproj':'csharp'}.get(Path(graph.nodes[mf]['path']).suffix.removeprefix('.'))
    g.node(tid,'target',name=props.get('AssemblyName') or Path(graph.nodes[mf]['path']).stem,target_type=props.get('OutputType') or 'unknown',language=lang,configuration=config,build_configuration=props.get('Configuration'),platform=props.get('Platform'),project_file=mf,observation=oid,properties=props,authorization=False)
    g.edge(oid,tid,'declares'); g.edge(tid,oid,'build-input'); g.edge(oid,mf,'build-input')
    project_refs=[]
    for item_type in ('Compile','ProjectReference','EmbeddedResource','Content','None','Reference','PackageReference','Analyzer','AdditionalFiles'):
        for item in seq(items.get(item_type,[]),100000):
            ensure_capacity(g,1,1)
            obj(item); identity=string(item['Identity'])
            if item_type in ('Reference','PackageReference'):
                dep=stable('msbuild-reference:',[tid,item_type,item]); g.node(dep,'dependency',ecosystem='nuget' if item_type=='PackageReference' else 'assembly',name=identity,constraint=item.get('Version',''),scope='evaluated-item',metadata=item,authorization=False); g.edge(tid,dep,'depends'); continue
            path=item.get('FullPath')
            if not path:
                g.diag(tid,'MSBUILD_ITEM_PATH_MISSING',item_type+':'+identity); continue
            fid=local(g,root,path)
            if not fid:
                g.diag(tid,'MSBUILD_ITEM_UNAVAILABLE',item_type+':'+identity); continue
            if item_type=='ProjectReference':
                if g.nodes[fid]['build_system']!='msbuild-project': raise ValueError('ProjectReference is not a project file')
                project_refs.append({'file':fid,'metadata':item}); g.edge(tid,fid,'build-input','evaluated ProjectReference')
            else:
                kind='source' if item_type=='Compile' else 'resource-candidate' if item_type in ('EmbeddedResource','Content','None') else 'build-input'
                g.edge(tid,fid,kind,item_type)
                if item_type=='Analyzer': g.diag(tid,'MSBUILD_ANALYZER_UNVERIFIED',identity)
    g.nodes[tid]['project_references']=project_refs
    # Include imported build files reported by MSBuildAllProjects, which is not
    # a comprehensive source snapshot. Imported files outside root stay unknown.
    for path in props.get('MSBuildAllProjects','').split(';'):
        if not path: continue
        fid=local(g,root,path)
        if fid: g.edge(oid,fid,'build-input','MSBuildAllProjects')
        else: g.diag(tid,'MSBUILD_EXTERNAL_IMPORT',path)
    g.diag(tid,'MSBUILD_ITEMS_UNATTESTED','external evaluated item list; generated source, target execution and compiler command not independently verified')
    return commit(graph,g,oid)


def connect_msbuild(graph):
    """Connect matching project/configuration observations; never choose by name."""
    index=defaultdict(list); assets=defaultdict(list); deps=defaultdict(list)
    for tid,n in sorted(graph.nodes.items()):
        if tid.startswith('target:msbuild-observed:'): index[n['project_file'],n['configuration'],n.get('build_configuration'),n.get('platform')].append(tid)
        elif tid.startswith('target:nuget-observed:'): assets[n['project_file'],n['configuration']].append(tid)
    graph.edges={e for e in graph.edges if e.evidence not in ('matched evaluated project configuration','matched restored configuration')}
    graph.diagnostics={d for d in graph.diagnostics if d.code not in ('MSBUILD_PROJECT_CONFIGURATION_UNRESOLVED','MSBUILD_RESTORE_CONFIGURATION_UNRESOLVED') and not d.code.startswith('MSBUILD_RESTORE_OBSERVATION_')}
    for e in sorted(graph.edges):
        if e.kind=='resolved-package': deps[e.source].append(e.target)
    restore_diags=defaultdict(list)
    for d in graph.diagnostics: restore_diags[d.owner].append(d)
    for (project,config,build_config,platform),ids in sorted(index.items(),key=lambda kv:repr(kv[0])):
        for tid in ids:
            for ref in graph.nodes[tid]['project_references']:
                meta=ref['metadata']; candidates=index.get((ref['file'],config,build_config,platform),[]) if build_config and platform else []
                # Configuration overrides and framework negotiation require
                # explicit effective build evidence, not simple matching.
                if any(meta.get(k) for k in ('SetTargetFramework','SetConfiguration','SetPlatform','AdditionalProperties','GlobalPropertiesToRemove','UndefineProperties')): candidates=[]
                if len(candidates)==1: graph.edge(tid,candidates[0],'links','matched evaluated project configuration')
                else: graph.diag(tid,'MSBUILD_PROJECT_CONFIGURATION_UNRESOLVED',ref['file'])
            matching=assets[project,config]
            if len(matching)==1:
                aid=matching[0]; graph.edge(tid,graph.nodes[aid]['observation'],'build-input','matched restored configuration')
                ensure_capacity(graph,edges=len(deps[aid]))
                for d in deps[aid]: graph.edge(tid,d,'resolved-package','matched restored configuration')
                # Copy configuration-level diagnostics without inheriting static
                # Compile guesses from the restore-only target.
                for d in restore_diags[aid]:
                    if d.code!='NUGET_COMPILE_ITEMS_UNVERIFIED': graph.diag(tid,'MSBUILD_RESTORE_OBSERVATION_'+d.code,d.detail)
            else: graph.diag(tid,'MSBUILD_RESTORE_CONFIGURATION_UNRESOLVED',config)
