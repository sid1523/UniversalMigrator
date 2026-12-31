"""Import effective Maven dependency trees and Meson target introspection.

Maven dependency:tree JSON (plugin 3.7+) is a resolved tree, not an effective
source or classpath model. Meson target output is configuration-local evidence.
Neither reader invokes external tools or treats the report as attestation.
"""
from pathlib import Path

from .evaluated import begin, commit, ensure_capacity, local, obj, seq, stable, string


def maven_tree(graph, root, manifest, payload):
    root=Path(root).resolve()
    if Path(manifest).is_absolute() or '..' in Path(manifest).parts: raise ValueError('repository-relative POM required')
    mf=local(graph,root,str(root/manifest))
    if not mf or graph.nodes[mf].get('build_system')!='maven': raise ValueError('Maven POM missing from inventory')
    obj(payload)
    g,oid=begin(graph,root,'maven-dependency-tree',[manifest,payload])
    if oid in graph.nodes: return oid
    def coordinate(n):
        return tuple(string(n[k]) for k in ('groupId','artifactId','type','version'))+(n.get('classifier') or '',)
    root_coord=coordinate(payload)
    import hashlib

    from .builds import xml
    from .inventory import read_regular
    data=read_regular(root/graph.nodes[mf]['path'],2*1024*1024)
    if hashlib.sha256(data).hexdigest()!=graph.nodes[mf]['sha256']: raise ValueError('Maven POM changed')
    pom=xml(data)
    if pom.tag!='project': raise ValueError('invalid Maven project')
    for key,value in zip(('groupId','artifactId','version'),(root_coord[0],root_coord[1],root_coord[3])):
        declared=pom.findtext(key) or (pom.findtext('parent/'+key) if key!='artifactId' else None)
        if declared and '${' not in declared and declared.strip()!=value: raise ValueError('Maven tree/POM coordinate mismatch: '+key)
    tid=stable('target:maven-observed:',[oid,root_coord]); g.node(tid,'target',name=root_coord[1],target_type='dependency-model',language='java',observation=oid,coordinate=list(root_coord),authorization=False)
    g.edge(oid,tid,'declares'); g.edge(tid,oid,'build-input'); g.edge(tid,mf,'manifest')
    stack=[(tid,n) for n in reversed(seq(payload.get('children',[]),20000))]; count=0
    # Keep occurrences (including effective scope) distinct; the same artifact
    # can appear with different scope or paths. No name-only version binding.
    while stack:
        parent,n=stack.pop(); obj(n); count+=1
        if count>100000: raise ValueError('Maven dependency tree budget')
        c=coordinate(n); classifier=c[-1]; scope=string(n['scope'])
        if not isinstance(classifier,str) or scope not in ('compile','runtime','test','provided','system','import'): raise ValueError('invalid Maven classifier/scope')
        optional=n.get('optional',False)
        if optional not in (True,False,'true','false'): raise ValueError('invalid Maven optional flag')
        nid=stable('maven-package-occurrence:',[oid,parent,c,scope,optional]); ensure_capacity(g,1,2)
        g.node(nid,'dependency',ecosystem='maven',name=c[0]+':'+c[1],constraint=c[3],scope=scope,artifact_type=c[2],classifier=classifier,optional=optional in (True,'true'),authorization=False)
        g.edge(parent,nid,'depends','resolved Maven tree occurrence')
        if scope in ('system','import'): g.diag(nid,'MAVEN_SCOPE_REQUIRES_REVIEW',scope)
        for child in reversed(seq(n.get('children',[]),20000)): stack.append((nid,child))
        if len(stack)>100000: raise ValueError('Maven pending dependency budget')
    g.diag(tid,'MAVEN_TREE_UNATTESTED','resolved dependency tree only; effective POM, source roots, reactor/classpath, profiles and artifact bytes not verified')
    return commit(graph,g,oid)


def meson_targets(graph,root,build_dir,payload):
    root=Path(root).resolve(); build=Path(build_dir).resolve()
    if not Path(build_dir).is_absolute(): raise ValueError('absolute Meson build directory required')
    seq(payload,10000)
    g,oid=begin(graph,root,'meson-intro-targets',[str(build),payload])
    if oid in graph.nodes: return oid
    targets={}; records=[]
    mapping={'executable':'executable','static library':'static_library','shared library':'shared_library','shared module':'shared_library','custom':'custom','run':'run','jar':'library'}
    for t in payload:
        obj(t); key=string(t['id']); name=string(t['name']); kind=string(t['type'])
        if key in targets: raise ValueError('duplicate Meson target id')
        tid=stable('target:meson-observed:',[oid,key]); targets[key]=tid; records.append((tid,t))
        groups=seq(t.get('target_sources',[]),10000); langs=set()
        for group in groups:
            lang=group.get('language');
            if lang: langs.add(string(lang))
        lang=next(iter(langs)) if len(langs)==1 else None
        ensure_capacity(g,1,4)
        g.node(tid,'target',name=name,target_type=mapping.get(kind,kind),language=lang,observation=oid,observed_id=key,compile_groups=groups,artifacts=seq(t['filename'],10000),build_by_default=t.get('build_by_default'),authorization=False)
        g.edge(oid,tid,'declares'); g.edge(tid,oid,'build-input')
        mf=local(g,root,t['defined_in'])
        if mf: g.edge(tid,mf,'build-input','Meson defined_in')
        else: g.diag(tid,'MESON_BUILD_INPUT_UNAVAILABLE',t['defined_in'])
        for group in groups:
            for path in seq(group.get('sources',[]),100000):
                fid=local(g,root,path)
                if fid: ensure_capacity(g,0,1); g.edge(tid,fid,'source','Meson target sources')
                else: g.diag(tid,'MESON_SOURCE_UNAVAILABLE',path)
            for path in seq(group.get('generated_sources',[]),100000): g.diag(tid,'MESON_GENERATED_SOURCE_UNVERIFIED',string(path))
        for path in seq(t.get('extra_files',[]),100000):
            fid=local(g,root,path)
            if fid: ensure_capacity(g,0,1); g.edge(tid,fid,'resource-candidate','Meson extra_files')
            else: g.diag(tid,'MESON_EXTRA_FILE_UNAVAILABLE',path)
        g.diag(tid,'MESON_MODEL_UNATTESTED','external introspection; exact linker inputs, dependency activation and source snapshot not certified')
    for tid,t in records:
        # Meson exposes depends for some target types; never infer a target from
        # an external dependency name or a similarly named library artifact.
        for key in seq(t.get('depends',[]),10000):
            if string(key) in targets: ensure_capacity(g,0,1); g.edge(tid,targets[key],'depends','Meson target id')
            else: g.diag(tid,'MESON_TARGET_DEPENDENCY_UNRESOLVED',key)
        for name in seq(t.get('dependencies',[]),10000): g.diag(tid,'MESON_EXTERNAL_DEPENDENCY_UNVERIFIED',string(name))
    return commit(graph,g,oid)
