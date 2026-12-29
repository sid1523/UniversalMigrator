"""Offline, owner-scoped dependency and build relationship evidence.

A lock match is not a package installation, semantic mapping, or proof of an
active configuration. No resolver executes project code or accesses a registry.
"""
import re
from collections import defaultdict
from pathlib import PurePosixPath as P

LOCK_SYSTEMS={'cargo-lock':'cargo','uv-lock':'pypi','poetry-lock':'pypi','nuget-lock':'nuget'}
_PYPI_NORM_RE = re.compile(r'[-_.]+')
_CARGO_REQ_RE = re.compile(r'\s*(\^|~|=|>=|<=|>|<)?\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?\s*')
_SEMVER_RE = re.compile(r'(\d+)\.(\d+)\.(\d+)')
_NUGET_EXACT_RE = re.compile(r'\[([0-9]+\.[0-9]+\.[0-9]+)\]')

def normalize(ecosystem,name):
    if ecosystem=='pypi': return _PYPI_NORM_RE.sub('-',name).lower()
    if ecosystem=='nuget': return name.lower()
    return name

def compatible(ecosystem, requirement, version, raw=None):
    """True/False/None: static version compatibility, not solver selection."""
    if ecosystem=='pypi':
        try:
            from packaging.requirements import Requirement
            from packaging.specifiers import SpecifierSet
            from packaging.version import Version
            if raw:
                r=Requirement(raw)
                if r.url: return None
                spec=r.specifier
            else: spec=SpecifierSet(requirement)
            return spec.contains(Version(version),prereleases=None)
        except (ImportError, ValueError): return None
    if ecosystem=='cargo':
        # Stable numeric Cargo comparator subset; pre-releases, wildcards and
        # intersections are deliberately not approximated.
        m=_CARGO_REQ_RE.fullmatch(requirement)
        v=_SEMVER_RE.fullmatch(version)
        if not m or not v: return None
        op=m[1] or '^'; precision=1+int(m[3] is not None)+int(m[4] is not None)
        low=tuple(int(x or 0) for x in m.groups()[1:]); actual=tuple(map(int,v.groups()))
        if op=='=': return actual[:precision]==low[:precision]
        if op in ('>=','<=','>','<'):
            if precision!=3: return None
            return {'>=':actual>=low,'<=':actual<=low,'>':actual>low,'<':actual<low}[op]
        major,minor,patch=low
        if op=='~': upper=(major+1,0,0) if precision==1 else (major,minor+1,0)
        elif major or precision==1: upper=(major+1,0,0)
        elif minor or precision==2: upper=(0,minor+1,0)
        else: upper=(0,0,patch+1)
        return low<=actual<upper
    if ecosystem=='nuget':
        # Only exact [version] pins; floating, bare minimum and ranges are not exact.
        m=_NUGET_EXACT_RE.fullmatch(requirement)
        return m[1]==version if m and _SEMVER_RE.fullmatch(version) else None
    return None


def link_maven_modules(graph, owners, targets):
    """Link a dependency on a module of the same repository to that module's target.

    Coordinates must be literal, inherited from the declared parent, or the usual
    ``${project.groupId}`` and ``${project.version}``. A different literal version
    names a published artifact, not the module, and is left alone.
    """
    nodes=graph.nodes; parents={}
    for ident,n in nodes.items():
        if n['kind']=='dependency' and n.get('ecosystem')=='maven' and n.get('scope')=='parent':
            for owner in owners[ident]: parents[owner]=(n['name'].partition(':')[0],n['constraint'])
    modules=defaultdict(list); identity={}
    for ident,n in sorted(nodes.items()):
        known=n.get('coordinates') if n['kind']=='project' and n.get('system')=='maven' else None
        if not known: continue
        group,version=parents.get(ident,('',''))
        identity[ident]=(known.get('groupId') or group,known.get('version') or version)
        if known.get('artifactId'): modules[identity[ident][0]+':'+known['artifactId']].append(ident)
    for ident,n in sorted(nodes.items()):
        if n['kind']!='dependency' or n.get('ecosystem')!='maven' or n.get('scope') in ('parent','managed','system'): continue
        for owner in sorted(owners[ident]):
            if owner not in identity: continue
            group,version=identity[owner]
            def value(text, *, group=group, version=version):
                for name in ('project','pom'): text=text.replace('${'+name+'.groupId}',group).replace('${'+name+'.version}',version)
                return text.strip()
            found=[m for m in modules.get(value(n['name']),[]) if m!=owner]
            if len(found)!=1: continue
            wanted=value(n['constraint'] or '')
            if wanted and '${' not in wanted and wanted!=identity[found[0]][1]: continue
            graph.edge(ident,found[0],'project-reference','Maven module of the same repository')
            for t in targets[found[0]]: graph.edge(ident,t,'links','Maven module target candidate')


def enrich(graph):
    nodes=graph.nodes; original=sorted(graph.edges)
    owners=defaultdict(set); targets=defaultdict(list); manifest_projects={}; workspace_parents=defaultdict(list)
    for ident,n in sorted(nodes.items()):
        if n['kind']=='project': manifest_projects['file:'+n['manifest']]=ident
    for e in original:
        if e.kind=='depends': owners[e.target].add(e.source)
        if e.kind=='module' and nodes[e.source].get('system')=='cargo' and 'workspace' in nodes[e.source]: workspace_parents[e.target].append(e.source)
        if e.kind=='declares' and nodes[e.target]['kind']=='target': targets[e.source].append(e.target)
    # Explicit project references bring referenced build targets into closure;
    # workspace membership, parent POMs and solution membership do not.
    for e in original:
        if e.kind!='manifest' or e.target not in manifest_projects: continue
        dst=manifest_projects[e.target]; src=nodes[e.source]; dest=nodes[dst]
        if src['kind']=='dependency' and src.get('ecosystem')=='cargo':
            graph.edge(e.source,dst,'project-reference','Cargo path declaration')
            for t in targets[dst]:
                if nodes[t]['target_type']=='library': graph.edge(e.source,t,'links','Cargo path library candidate')
        elif src.get('system')=='msbuild-project' and dest.get('system')=='msbuild-project':
            graph.edge(e.source,dst,'project-reference','MSBuild ProjectReference candidate')
            for t in targets[dst]: graph.edge(e.source,t,'links','referenced project target candidate')
    link_maven_modules(graph, owners, targets)
    # Lock candidates are indexed by exact owner root, not globally by name.
    locks=defaultdict(lambda: defaultdict(list)); lock_roots=defaultdict(set)
    for ident,n in sorted(nodes.items()):
        if n['kind']!='dependency' or n.get('scope')!='locked': continue
        for owner in sorted(owners[ident]):
            p=nodes[owner]; ecosystem=LOCK_SYSTEMS.get(p.get('system'))
            if not ecosystem: continue
            key=(ecosystem,p['root']); lock_roots[key].add(owner)
            graph.edge(ident,'file:'+p['manifest'],'lock-manifest')
            locks[key][normalize(ecosystem,n['name'])].append((owner,ident))
    for ident,n in sorted(nodes.items()):
        if n['kind']!='dependency' or n.get('scope')=='locked': continue
        eco=n.get('ecosystem')
        if eco not in ('cargo','pypi','nuget'): continue
        for owner in sorted(owners[ident]):
            p=nodes[owner]
            if p['kind']!='project': continue
            root=p['root']; key=(eco,root)
            if eco=='cargo' and key not in lock_roots:
                # Only explicit ancestor workspace membership evidence qualifies.
                candidates=[]
                for parent in workspace_parents[owner]:
                    k=(eco,nodes[parent]['root'])
                    if k in lock_roots: candidates.append(k)
                if len(set(candidates))==1: key=candidates[0]
            if key not in lock_roots: continue
            spec=n.get('spec'); spec=spec if isinstance(spec,dict) else {}
            if any(k in spec for k in ('path','git','workspace','registry','url','source')):
                graph.diag(ident,'LOCK_SOURCE_UNRESOLVED',owner); continue
            matches=[]; uncertain=[]
            for lock_owner,locked in locks[key].get(normalize(eco,n['name']),[]):
                candidate=nodes[locked]; record=candidate.get('record',{})
                # Cargo git/path and alternative registry identity cannot be
                # equated with a default-registry requirement.
                if eco=='cargo' and record.get('source') not in ('registry+https://github.com/rust-lang/crates.io-index','sparse+https://index.crates.io/'):
                    uncertain.append(locked); continue
                source=record.get('source',{})
                if eco=='pypi' and source not in ({},{'registry':'https://pypi.org/simple'},{'registry':'https://pypi.org/simple/'}):
                    uncertain.append(locked); continue
                verdict=compatible(eco,n['constraint'],candidate['constraint'],n.get('raw'))
                if verdict is True: matches.append(locked)
                elif verdict is None: uncertain.append(locked)
            for dst in sorted(set(matches)): graph.edge(ident,dst,'lock-version-candidate',owner)
            for dst in sorted(set(uncertain)): graph.edge(ident,dst,'lock-unverified-candidate',owner)
            code=('LOCK_VERSION_CANDIDATE' if len(set(matches))==1 and not uncertain and len(lock_roots[key])==1 else 'LOCK_SELECTION_AMBIGUOUS' if matches or uncertain else 'LOCK_NO_COMPATIBLE_RECORD')
            graph.diag(ident,code,owner)
    # Cross-package Bazel labels with literal local workspace coordinates.
    bazel=defaultdict(list)
    bazel_label_re = re.compile(r'//([\w./-]*)(?::([\w./+-]+))?')
    for owner, ts in targets.items():
        p=nodes[owner]
        if p.get('system')=='bazel' and P(p['manifest']).name in ('BUILD','BUILD.bazel'):
            for t in ts: bazel[(p['root'],nodes[t]['name'])].append(t)
    for ident,n in sorted(nodes.items()):
        if n.get('ecosystem')!='bazel-label': continue
        m=bazel_label_re.fullmatch(n['name'])
        if not m or '..' in P(m[1]).parts: continue
        package=m[1] or '.'; name=m[2] or P(package).name
        found=bazel.get((package,name),[])
        if len(found)==1: graph.edge(ident,found[0],'links','literal root-workspace Bazel label candidate')
        elif found: graph.diag(ident,'BAZEL_LABEL_AMBIGUOUS',n['name'])
    # CMake local target names are meaningful inside a connected, literal
    # add_subdirectory graph. No name-only binding across unrelated projects.
    neighbors=defaultdict(set)
    for e in original:
        if e.kind=='subdirectory-manifest' and e.target in manifest_projects:
            dst=manifest_projects[e.target]; neighbors[e.source].add(dst); neighbors[dst].add(e.source)
    components={}; by_component=defaultdict(list)
    for p in sorted(targets):
        if nodes[p].get('system')!='cmake' or p in components: continue
        pending=[p]; components[p]=p
        while pending:
            current=pending.pop()
            for t in targets[current]: by_component[p,nodes[t]['name']].append(t)
            for other in sorted(neighbors[current]):
                if other not in components: components[other]=p; pending.append(other)
    target_owner={t:p for p,ts in targets.items() for t in ts}
    for ident,n in sorted(nodes.items()):
        if n.get('ecosystem')!='native-link': continue
        for owner in sorted(owners[ident]):
            project=target_owner.get(owner)
            if project not in components: continue
            matches=by_component.get((components[project],n['name']),[])
            if len(matches)==1: graph.edge(ident,matches[0],'links','literal connected CMake target candidate')
            elif matches: graph.diag(ident,'CMAKE_LINK_TARGET_AMBIGUOUS',n['name'])
