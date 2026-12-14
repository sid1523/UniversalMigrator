"""Static Python packaging and requirements evidence."""
import configparser
import re
import tomllib

from .build_paths import rel
from .resolution import normalize

_REQ_SPLIT_RE = re.compile(r'([A-Za-z0-9][A-Za-z0-9_.-]*)(.*)')
_ENTRY_RE = re.compile(r'[\w.]+:[\w.]+')
_COMMENT_SPLIT_RE = re.compile(r'\s+#')


def requirement(builds, owner, value, scope='runtime'):
    if not isinstance(value,str): raise ValueError('requirement must be string')
    stripped = value.strip()
    match = _REQ_SPLIT_RE.fullmatch(stripped)
    if not match or stripped.startswith(('-','git+','http:','https:')):
        builds.g.diag(owner,'REQUIREMENT_UNRESOLVED',value); return
    name, rest = match.groups()
    builds.dep(owner,'pypi',normalize('pypi',name),rest.strip(),scope,raw=value)


def python_entry(builds, project, base, name, entry, *, entry_kind):
    target = builds.target(project, name, 'executable', 'python', entry=entry, entry_kind=entry_kind)
    if isinstance(entry, str) and _ENTRY_RE.fullmatch(entry):
        module = entry.partition(':')[0].replace('.', '/')
        found = [(path, rel(base, prefix.rstrip('/') or '.'))
                 for prefix in ('', 'src/') for suffix in ('.py', '/__init__.py')
                 if (path := rel(base, prefix + module + suffix)) in builds.files]
        if len(found) == 1:
            path, import_root = found[0]
            builds.edit_node(target)['import_root'] = import_root
            builds.g.edge(target, builds.files[path], 'source')
            return
    builds.g.diag(target, 'ENTRY_UNRESOLVED', str(entry))


def python_project(builds,fid,data):
    d=tomllib.loads(data.decode('utf-8-sig')); p=builds.project(fid); base=builds.g.nodes[p]['root']; meta=d.get('project',{}); poetry=d.get('tool',{}).get('poetry',{})
    builds.edit_node(p)['metadata']={k:meta[k] for k in ('name','version','requires-python','dynamic') if k in meta}
    builds.edit_node(p)['build_backend']=d.get('build-system',{})
    for v in d.get('build-system',{}).get('requires',[]): requirement(builds, p,v,'build')
    for v in meta.get('dependencies',[]): requirement(builds, p,v)
    for group,values in meta.get('optional-dependencies',{}).items():
        for v in values: requirement(builds, p,v,'optional:'+group)
    for group,values in d.get('dependency-groups',{}).items():
        for v in values:
            if isinstance(v,str): requirement(builds, p,v,'group:'+group)
            else: builds.g.diag(p,'DEPENDENCY_GROUP_UNRESOLVED',str(v))
    for name,value in poetry.get('dependencies',{}).items():
        if name!='python': builds.dep(p,'pypi',normalize('pypi',name),value if isinstance(value,str) else '',spec=value)
    for table,scope in [('group','dev')]:
        for group,group_data in poetry.get(table,{}).items():
            for name,value in group_data.get('dependencies',{}).items(): builds.dep(p,'pypi',normalize('pypi',name),value if isinstance(value,str) else '',scope+':'+group,spec=value)
    console = {**poetry.get('scripts',{}), **meta.get('scripts',{})}
    gui = meta.get('gui-scripts',{})
    for name in sorted(console.keys() | gui.keys()):
        if name in console and name in gui:
            builds.g.diag(p, 'ENTRY_AMBIGUOUS', name)
            continue
        python_entry(builds, p, base, name, console[name] if name in console else gui[name],
                          entry_kind='console' if name in console else 'gui')
    builds.g.diag(p,'PYTHON_PACKAGING_UNEVALUATED','backend, package selection, resources and environment markers not evaluated')


def requirements(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']
    for line in data.decode('utf-8-sig').splitlines():
        line=_COMMENT_SPLIT_RE.split(line.strip(),maxsplit=1)[0]
        if not line or line.startswith('#'): continue
        if line.startswith(('-r ','--requirement ','-c ','--constraint ')):
            value=line.split(None,1)[1]; constraint=line.startswith(('-c ','--constraint ')); builds.file(p,base,value,'constraint-manifest' if constraint else 'manifest')
            if constraint: builds.g.diag(p,'REQUIREMENT_CONSTRAINT_UNAPPLIED',value)
            try: included=rel(base,value)
            except ValueError: continue
            if 'file:'+included not in builds.manifests: builds.g.diag(p,'REQUIREMENTS_INCLUDE_UNPARSED',included)
            continue
        requirement(builds, p,line)


def setuptools(builds,fid,data):
    c=configparser.ConfigParser(interpolation=None); c.read_string(data.decode('utf-8-sig')); p=builds.project(fid)
    for v in c.get('options','install_requires',fallback='').splitlines():
        if v.strip(): requirement(builds, p,v)
    if c.has_section('options.extras_require'):
        for group,values in c.items('options.extras_require'):
            for v in values.splitlines():
                if v.strip(): requirement(builds, p,v,'optional:'+group)
    scripts = {}
    ambiguous = set()
    for group, entry_kind in (('console_scripts', 'console'), ('gui_scripts', 'gui')):
        declarations = c.get('options.entry_points', group, fallback='')
        for declaration in filter(str.strip, declarations.splitlines()):
            name, separator, entry = declaration.partition('=')
            if not separator or not name.strip() or not entry.strip():
                builds.g.diag(p, 'ENTRY_UNRESOLVED', declaration.strip())
                continue
            name = name.strip()
            if name in scripts:
                ambiguous.add(name)
            scripts[name] = entry.strip(), entry_kind
    for name, (entry, entry_kind) in sorted(scripts.items()):
        if name in ambiguous:
            builds.g.diag(p, 'ENTRY_AMBIGUOUS', name)
        else:
            python_entry(builds, p, builds.g.nodes[p]['root'], name, entry, entry_kind=entry_kind)
    builds.g.diag(p,'SETUPTOOLS_UNEVALUATED','configuration not evaluated by backend')
