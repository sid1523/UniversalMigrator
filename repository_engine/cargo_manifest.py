"""Static Cargo manifest evidence."""
from fnmatch import fnmatchcase
from pathlib import PurePosixPath as P
import posixpath
import re
import tomllib

from .build_paths import rel

_GLOB_SPLIT_RE = re.compile(r'[*?\[]')


def cargo(builds, fid, data):
    d=tomllib.loads(data.decode('utf-8-sig')); p=builds.project(fid); base=builds.g.nodes[p]['root']
    if 'workspace' in d:
        w=d['workspace']; builds.edit_node(p)['workspace']={k:w[k] for k in ('members','exclude','default-members','resolver','dependencies') if k in w}
        # Literal workspace member paths are explicit; glob semantics and exclusions
        # remain unevaluated, so never label the result effective Cargo membership.
        excluded=w.get('exclude',[])
        for member in w.get('members',[]):
            pattern=rel(base,member.rstrip('/')+'/Cargo.toml')
            prefix=_GLOB_SPLIT_RE.split(pattern,maxsplit=1)[0]
            matches=[path for path in builds.paths_with_prefix(prefix) if fnmatchcase(path,pattern)]
            for candidate in matches:
                local=posixpath.relpath(str(P(candidate).parent),base)
                if not any(fnmatchcase(local,pat) for pat in excluded): builds.g.edge(p,builds.files[candidate],'manifest','workspace member candidate')
            if not matches: builds.g.diag(p,'WORKSPACE_MEMBER_UNRESOLVED',member)
        builds.g.diag(p,'CARGO_WORKSPACE_UNEVALUATED','workspace member patterns, inheritance and features require Cargo resolution')
    package=d.get('package')
    if not package: return
    name=package['name']; builds.edit_node(p)['package']=name
    builds.edit_node(p)['features']=d.get('features',{})
    builds.edit_node(p)['package_metadata']={k:package[k] for k in ('version','edition','rust-version','links','build','autobins','autolib') if k in package}
    def add(name, kind, path, **attrs):
        t=builds.target(p,name,kind,'rust',**attrs); builds.file(t,base,path); return t
    lib=d.get('lib')
    if lib is not None or (package.get('autolib',True) and rel(base,'src/lib.rs') in builds.files):
        lib=lib or {}; add(lib.get('name',name.replace('-','_')),'library',lib.get('path','src/lib.rs'),crate_type=lib.get('crate-type',[]))
    declared=set()
    for section, kind in (('bin','executable'),('example','example'),('test','test'),('bench','benchmark')):
        for item in d.get(section,[]):
            n=item['name']; default='src/bin/'+n+'.rs' if section=='bin' else {'example':'examples','test':'tests','bench':'benches'}[section]+'/'+n+'.rs'
            path=item.get('path', 'src/main.rs' if section=='bin' and n==name and rel(base,'src/main.rs') in builds.files else default)
            add(n+'@'+section,kind,path,required_features=item.get('required-features',[])); declared.add(rel(base,path))
    if package.get('autobins',True):
        candidates=[]
        if rel(base,'src/main.rs') in builds.files: candidates.append((name,rel(base,'src/main.rs')))
        prefix=rel(base,'src/bin')+'/'
        for path in builds.paths_with_prefix(prefix):
            tail=path[len(prefix):]; parts=P(tail).parts
            if len(parts)==1 and tail.endswith('.rs'): candidates.append((P(tail).stem,path))
            elif len(parts)==2 and parts[-1]=='main.rs': candidates.append((parts[0],path))
        for n,path in sorted(candidates):
            if path not in declared: add(n+'@bin','executable',posixpath.relpath(path,base))
    for table,scope in (('dependencies','runtime'),('dev-dependencies','dev'),('build-dependencies','build')):
        for condition, container in [('',d),*sorted(d.get('target',{}).items())]:
            for n,v in sorted(container.get(table,{}).items()):
                attrs=v if isinstance(v,dict) else {'version':v}
                dep=builds.dep(p,'cargo',attrs.get('package',n),attrs.get('version',''),scope,alias=n,condition=condition,spec=attrs)
                if 'path' in attrs: builds.file(dep,base,attrs['path'].rstrip('/')+'/Cargo.toml','manifest')
                if attrs.get('workspace'): builds.g.diag(dep,'WORKSPACE_INHERITANCE_UNRESOLVED',n)
    build=package.get('build','build.rs')
    if build is not False and (build!='build.rs' or rel(base,'build.rs') in builds.files):
        builds.file(p,base,build,'build-input'); builds.g.diag(p,'BUILD_SCRIPT_NOT_EVALUATED',build)
    builds.g.diag(p,'CARGO_CONFIGURATION_UNEVALUATED','features, workspace inheritance, target conditions and auto targets require Cargo resolution')
