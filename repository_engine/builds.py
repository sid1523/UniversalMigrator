"""Static manifest readers. Unsupported evaluation is explicit; no build execution."""
from pathlib import PurePosixPath as P
import ast
import configparser
import copy
import hashlib
import json
import posixpath
import re
import tomllib
import xml.etree.ElementTree as ET
from migration_io import parse_manifest


def rel(base, value):
    if not isinstance(value,str) or not value or '\\' in value or ':' in value or value.startswith('/') or '\x00' in value:
        raise ValueError('nonportable path: '+repr(value))
    p = posixpath.normpath(posixpath.join(base,value))
    if p == '..' or p.startswith('../'): raise ValueError('path escapes repository: '+value)
    return p


def xml(data):
    # Reject DTD/entity declarations, including non-UTF8 tricks.
    text = data.decode('utf-8-sig')
    if '\x00' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)',text,re.I): raise ValueError('DTD/entity unsupported')
    root = ET.fromstring(text)
    for n in root.iter(): n.tag = n.tag.rsplit('}',1)[-1]
    return root


class Builds:
    def __init__(self, graph, manifests):
        self.g = graph; self.manifests = manifests
        self.files = {v['path']: k for k,v in graph.nodes.items() if v['kind']=='file'}
        self.projects = {}; self.targets = {}; self.locked = {}

    def project(self, fid):
        if fid in self.projects: return self.projects[fid]
        f = self.g.nodes[fid]; base = str(P(f['path']).parent)
        ident = 'project:'+f['path']
        self.g.node(ident,'project',root=base,system=f['build_system'],manifest=f['path'])
        self.g.edge('repository',ident,'contains'); self.g.edge(ident,fid,'manifest')
        self.projects[fid] = ident
        return ident

    def target(self, project, name, kind, language, **attrs):
        ident = 'target:'+project.removeprefix('project:')+'#'+str(name)
        self.g.node(ident,'target',name=str(name),target_type=kind,language=language,**attrs)
        self.g.edge(project,ident,'declares'); self.targets[(project,str(name))]=ident
        return ident

    def _ensure_target(self, project, name, kind, language, diag_code, **attrs):
        key = (project, str(name))
        if key in self.targets:
            t = self.targets[key]
            self.g.diag(t, diag_code, str(name))
            return t, True
        return self.target(project, name, kind, language, **attrs), False

    def file(self, owner, base, name, kind='source'):
        try: path=rel(base,name)
        except ValueError as exc: self.g.diag(owner,'PATH_UNRESOLVED',exc); return
        if path in self.files: self.g.edge(owner,self.files[path],kind)
        else: self.g.diag(owner,'FILE_NOT_FOUND',path)

    def dep(self, owner, ecosystem, name, constraint='', scope='runtime', **attrs):
        if not isinstance(name,str) or not name: raise ValueError('invalid dependency name')
        spec = {'ecosystem':ecosystem,'name':name,'constraint':str(constraint),'scope':scope,'declared_by':owner,**attrs}
        key = hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()
        ident = 'dependency:'+key
        self.g.node(ident,'dependency',**spec)
        self.g.edge(owner,ident,'depends')
        return ident

    def requirement(self, owner, value, scope='runtime'):
        if not isinstance(value,str): raise ValueError('requirement must be string')
        match = re.fullmatch(r'\s*([A-Za-z0-9][A-Za-z0-9_.-]*)(.*)',value)
        if not match or value.startswith(('-','git+','http:','https:')):
            self.g.diag(owner,'REQUIREMENT_UNRESOLVED',value); return
        name, rest = match.groups()
        self.dep(owner,'pypi',re.sub(r'[-_.]+','-',name).lower(),rest.strip(),scope,raw=value)

    def cargo(self, fid, data):
        d=tomllib.loads(data.decode('utf-8-sig')); p=self.project(fid); base=self.g.nodes[p]['root']
        if 'workspace' in d:
            w=d['workspace']; self.g.nodes[p]['workspace']={k:w[k] for k in ('members','exclude','default-members','resolver','dependencies') if k in w}
            # Literal workspace member paths are explicit; glob semantics and exclusions
            # remain unevaluated, so never label the result effective Cargo membership.
            import fnmatch
            excluded=w.get('exclude',[])
            for member in w.get('members',[]):
                pattern=rel(base,member.rstrip('/')+'/Cargo.toml')
                matches=[x for x in self.files if fnmatch.fnmatchcase(x,pattern)]
                for candidate in sorted(matches):
                    local=posixpath.relpath(str(P(candidate).parent),base)
                    if not any(fnmatch.fnmatchcase(local,pat) for pat in excluded): self.g.edge(p,self.files[candidate],'manifest','workspace member candidate')
                if not matches: self.g.diag(p,'WORKSPACE_MEMBER_UNRESOLVED',member)
            self.g.diag(p,'CARGO_WORKSPACE_UNEVALUATED','workspace member patterns, inheritance and features require Cargo resolution')
        package=d.get('package')
        if not package: return
        name=package['name']; self.g.nodes[p]['package']=name
        self.g.nodes[p]['features']=d.get('features',{})
        self.g.nodes[p]['package_metadata']={k:package[k] for k in ('version','edition','rust-version','links','build','autobins','autolib') if k in package}
        def add(name, kind, path, **attrs):
            t=self.target(p,name,kind,'rust',**attrs); self.file(t,base,path); return t
        lib=d.get('lib')
        if lib is not None or (package.get('autolib',True) and rel(base,'src/lib.rs') in self.files):
            lib=lib or {}; add(lib.get('name',name.replace('-','_')),'library',lib.get('path','src/lib.rs'),crate_type=lib.get('crate-type',[]))
        declared=set()
        for section, kind in (('bin','executable'),('example','example'),('test','test'),('bench','benchmark')):
            for item in d.get(section,[]):
                n=item['name']; default='src/bin/'+n+'.rs' if section=='bin' else {'example':'examples','test':'tests','bench':'benches'}[section]+'/'+n+'.rs'
                path=item.get('path', 'src/main.rs' if section=='bin' and n==name and rel(base,'src/main.rs') in self.files else default)
                add(n+'@'+section,kind,path,required_features=item.get('required-features',[])); declared.add(rel(base,path))
        if package.get('autobins',True):
            candidates=[]
            if rel(base,'src/main.rs') in self.files: candidates.append((name,rel(base,'src/main.rs')))
            prefix=rel(base,'src/bin')+'/'
            for path in self.files:
                if path.startswith(prefix):
                    tail=path[len(prefix):]; parts=P(tail).parts
                    if len(parts)==1 and tail.endswith('.rs'): candidates.append((P(tail).stem,path))
                    elif len(parts)==2 and parts[-1]=='main.rs': candidates.append((parts[0],path))
            for n,path in sorted(candidates):
                if path not in declared: add(n+'@bin','executable',posixpath.relpath(path,base))
        for table,scope in (('dependencies','runtime'),('dev-dependencies','dev'),('build-dependencies','build')):
            for condition, container in [('',d),*sorted(d.get('target',{}).items())]:
                for n,v in sorted(container.get(table,{}).items()):
                    attrs=v if isinstance(v,dict) else {'version':v}
                    dep=self.dep(p,'cargo',attrs.get('package',n),attrs.get('version',''),scope,alias=n,condition=condition,spec=attrs)
                    if 'path' in attrs: self.file(dep,base,attrs['path'].rstrip('/')+'/Cargo.toml','manifest')
                    if attrs.get('workspace'): self.g.diag(dep,'WORKSPACE_INHERITANCE_UNRESOLVED',n)
        build=package.get('build','build.rs')
        if build is not False and (build!='build.rs' or rel(base,'build.rs') in self.files):
            self.file(p,base,build,'build-input'); self.g.diag(p,'BUILD_SCRIPT_NOT_EVALUATED',build)
        self.g.diag(p,'CARGO_CONFIGURATION_UNEVALUATED','features, workspace inheritance, target conditions and auto targets require Cargo resolution')

    def python_project(self,fid,data):
        d=tomllib.loads(data.decode('utf-8-sig')); p=self.project(fid); base=self.g.nodes[p]['root']; meta=d.get('project',{}); poetry=d.get('tool',{}).get('poetry',{})
        self.g.nodes[p]['metadata']={k:meta[k] for k in ('name','version','requires-python','dynamic') if k in meta}
        self.g.nodes[p]['build_backend']=d.get('build-system',{})
        for v in d.get('build-system',{}).get('requires',[]): self.requirement(p,v,'build')
        for v in meta.get('dependencies',[]): self.requirement(p,v)
        for group,values in meta.get('optional-dependencies',{}).items():
            for v in values: self.requirement(p,v,'optional:'+group)
        for group,values in d.get('dependency-groups',{}).items():
            for v in values:
                if isinstance(v,str): self.requirement(p,v,'group:'+group)
                else: self.g.diag(p,'DEPENDENCY_GROUP_UNRESOLVED',str(v))
        for name,value in poetry.get('dependencies',{}).items():
            if name!='python': self.dep(p,'pypi',name,value if isinstance(value,str) else '',spec=value)
        for table,scope in [('group','dev')]:
            for group,group_data in poetry.get(table,{}).items():
                for name,value in group_data.get('dependencies',{}).items(): self.dep(p,'pypi',name,value if isinstance(value,str) else '',scope+':'+group,spec=value)
        console = {**poetry.get('scripts',{}), **meta.get('scripts',{})}
        gui = meta.get('gui-scripts',{})
        for name in sorted(console.keys() | gui.keys()):
            if name in console and name in gui:
                self.g.diag(p, 'ENTRY_AMBIGUOUS', name)
                continue
            self.python_entry(p, base, name, console[name] if name in console else gui[name],
                              entry_kind='console' if name in console else 'gui')
        self.g.diag(p,'PYTHON_PACKAGING_UNEVALUATED','backend, package selection, resources and environment markers not evaluated')

    def python_entry(self, project, base, name, entry, *, entry_kind):
        target = self.target(project, name, 'executable', 'python', entry=entry, entry_kind=entry_kind)
        if isinstance(entry, str) and re.fullmatch(r'[\w.]+:[\w.]+', entry):
            module = entry.partition(':')[0].replace('.', '/')
            found = [(path, rel(base, prefix.rstrip('/') or '.'))
                     for prefix in ('', 'src/') for suffix in ('.py', '/__init__.py')
                     if (path := rel(base, prefix + module + suffix)) in self.files]
            if len(found) == 1:
                path, import_root = found[0]
                self.g.nodes[target]['import_root'] = import_root
                self.g.edge(target, self.files[path], 'source')
                return
        self.g.diag(target, 'ENTRY_UNRESOLVED', str(entry))

    def requirements(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']
        for line in data.decode('utf-8-sig').splitlines():
            line=re.split(r'\s+#',line.strip(),maxsplit=1)[0]
            if not line or line.startswith('#'): continue
            if line.startswith(('-r ','--requirement ','-c ','--constraint ')):
                value=line.split(None,1)[1]; constraint=line.startswith(('-c ','--constraint ')); self.file(p,base,value,'constraint-manifest' if constraint else 'manifest')
                if constraint: self.g.diag(p,'REQUIREMENT_CONSTRAINT_UNAPPLIED',value)
                try: included=rel(base,value)
                except ValueError: continue
                if 'file:'+included not in self.manifests: self.g.diag(p,'REQUIREMENTS_INCLUDE_UNPARSED',included)
                continue
            self.requirement(p,line)

    def setuptools(self,fid,data):
        c=configparser.ConfigParser(interpolation=None); c.read_string(data.decode('utf-8-sig')); p=self.project(fid)
        for v in c.get('options','install_requires',fallback='').splitlines():
            if v.strip(): self.requirement(p,v)
        if c.has_section('options.extras_require'):
            for group,values in c.items('options.extras_require'):
                for v in values.splitlines():
                    if v.strip(): self.requirement(p,v,'optional:'+group)
        scripts = {}
        ambiguous = set()
        for group, entry_kind in (('console_scripts', 'console'), ('gui_scripts', 'gui')):
            declarations = c.get('options.entry_points', group, fallback='')
            for declaration in filter(str.strip, declarations.splitlines()):
                name, separator, entry = declaration.partition('=')
                if not separator or not name.strip() or not entry.strip():
                    self.g.diag(p, 'ENTRY_UNRESOLVED', declaration.strip())
                    continue
                name = name.strip()
                if name in scripts:
                    ambiguous.add(name)
                scripts[name] = entry.strip(), entry_kind
        for name, (entry, entry_kind) in sorted(scripts.items()):
            if name in ambiguous:
                self.g.diag(p, 'ENTRY_AMBIGUOUS', name)
            else:
                self.python_entry(p, self.g.nodes[p]['root'], name, entry, entry_kind=entry_kind)
        self.g.diag(p,'SETUPTOOLS_UNEVALUATED','configuration not evaluated by backend')

    def lock(self,fid,data):
        p=self.project(fid); system=self.g.nodes[fid]['build_system']
        d=tomllib.loads(data.decode('utf-8-sig'))
        packages=d.get('package',[]); index={}
        if not isinstance(packages,list): raise ValueError('expected lockfile package list')
        from .resolution import compatible, normalize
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
            node=self.dep(p,system,name,version,'locked',record=pkg)
            if not version: self.g.diag(node,'LOCK_VERSION_MISSING',name)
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
                if len(found)==1: self.g.edge(nodes[0],found[0],'lock-candidate')
                else: self.g.diag(nodes[0],'LOCK_EDGE_UNRESOLVED',repr(entry))
        self.g.diag(p,'LOCK_NOT_RESOLVED','lock records are observed, not an evaluated dependency solution')

    def maven(self,fid,data):
        d=xml(data); p=self.project(fid); base=self.g.nodes[p]['root']
        self.g.nodes[p]['coordinates']={k:d.findtext(k) for k in ('groupId','artifactId','version','packaging')}
        for module in d.findall('./modules/module'):
            self.file(p,base,(module.text or '').strip()+'/pom.xml','manifest')
        parent=d.find('parent')
        if parent is not None:
            path=parent.findtext('relativePath',default='../pom.xml')
            if path: self.file(p,base,path,'manifest')
            self.dep(p,'maven',(parent.findtext('groupId') or '')+':'+(parent.findtext('artifactId') or ''),parent.findtext('version',''),'parent')
        for path,default in (('./dependencies/dependency','compile'),('./dependencyManagement/dependencies/dependency','managed')):
            for dep in d.findall(path):
                name=dep.findtext('groupId','')+':'+dep.findtext('artifactId','')
                self.dep(p,'maven',name,dep.findtext('version',''),dep.findtext('scope',default),optional=dep.findtext('optional','false'),type=dep.findtext('type','jar'),classifier=dep.findtext('classifier',''),exclusions=[x.findtext('groupId','')+':'+x.findtext('artifactId','') for x in dep.findall('./exclusions/exclusion')])
        packaging=d.findtext('packaging','jar')
        if packaging!='pom':
            t=self.target(p,d.findtext('artifactId','main'),packaging,'java')
            src=rel(base,d.findtext('./build/sourceDirectory','src/main/java'))+'/'
            for path,f in sorted(self.files.items()):
                if path.startswith(src) and self.g.nodes[f]['language']=='java': self.g.edge(t,f,'source-candidate')
        self.g.diag(p,'MAVEN_MODEL_UNEVALUATED','parent properties, profiles, plugins, effective scopes and generated sources unresolved')

    def msbuild(self,fid,data):
        d=xml(data); p=self.project(fid); base=self.g.nodes[p]['root']; f=self.g.nodes[fid]
        self.g.nodes[p]['sdk']=d.get('Sdk','')
        self.g.nodes[p]['properties']=[{'name':n.tag,'value':n.text or '', 'condition':n.get('Condition',group.get('Condition',''))} for group in d.findall('PropertyGroup') for n in group]
        for group in d.findall('ItemGroup'):
            for item in group:
                cond=item.get('Condition',group.get('Condition','')); inc=item.get('Include') or item.get('Update') or ''
                if item.tag in ('PackageReference','PackageVersion','Reference') and inc:
                    self.dep(p,'nuget' if item.tag!='Reference' else 'assembly',inc,item.get('Version',item.findtext('Version','')),condition=cond,reference_kind=item.tag)
                elif item.tag=='ProjectReference' and inc: self.file(p,base,inc.replace('\\','/'),'manifest')
        if f['build_system']=='msbuild-project':
            kind=d.findtext('./PropertyGroup/OutputType','Library'); language='csharp' if P(f['path']).suffix=='.csproj' else None
            t=self.target(p,P(f['path']).stem,kind,language)
            explicit=d.findall('./ItemGroup/Compile'); default=d.findtext('./PropertyGroup/EnableDefaultCompileItems','true')!='false' and bool(d.get('Sdk'))
            if default and language=='csharp':
                prefix='' if base=='.' else base+'/'
                for path,fid2 in sorted(self.files.items()):
                    if path.startswith(prefix) and self.g.nodes[fid2]['language']=='csharp' and not set(P(path[len(prefix):]).parts)&{'bin','obj'}:
                        self.g.edge(t,fid2,'source-candidate')
            for item in explicit:
                value=item.get('Include')
                if value: self.file(t,base,value.replace('\\','/'),'source-candidate')
                if item.get('Remove') or item.get('Update'): self.g.diag(t,'COMPILE_ITEM_UNEVALUATED',str(item.attrib))
        self.g.diag(p,'MSBUILD_MODEL_UNEVALUATED','conditions, imported props/targets, globs, generators and SDK defaults require evaluation')

    def compile_db(self,fid,data):
        p=self.project(fid); rows=parse_manifest(data.decode('utf-8-sig'))
        if not isinstance(rows,list): raise ValueError('expected compile database array')
        # Exact command context is retained as evidence; never replayed here.
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('file'),str) or not isinstance(row.get('directory'),str): raise ValueError('invalid compile database entry')
            args=row.get('arguments'); command=row.get('command')
            if args is None:
                if not isinstance(command,str): raise ValueError('missing command')
            elif not isinstance(args,list) or not args or not all(isinstance(a,str) for a in args): raise ValueError('invalid arguments')
            record={k:row[k] for k in ('directory','file','arguments','command','output') if k in row}
            key=hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest(); ident='compile:'+key
            # An identical command may occur more than once or in two databases.
            # Its derived option evidence is already attached to the shared node.
            if ident in self.g.nodes:
                self.g.edge(p,ident,'declares'); continue
            self.g.node(ident,'compile-unit',**record); self.g.edge(p,ident,'declares')
            if args is not None:
                fields={'include_dirs':[], 'system_include_dirs':[], 'quote_include_dirs':[], 'defines':[], 'undefines':[], 'forced_includes':[], 'library_dirs':[], 'libraries':[], 'standards':[], 'platform':[], 'unclassified':[]}
                options={'-I':'include_dirs','-isystem':'system_include_dirs','-iquote':'quote_include_dirs','-D':'defines','-U':'undefines','-include':'forced_includes','-L':'library_dirs','-l':'libraries','-std':'standards','--target':'platform','-target':'platform'}
                i=1
                while i<len(args):
                    a=args[i]; i+=1; matched=False
                    for flag in sorted(options,key=len,reverse=True):
                        if a==flag:
                            if i<len(args): fields[options[flag]].append(args[i]); i+=1
                            else: self.g.diag(ident,'COMPILE_OPTION_MISSING_VALUE',flag)
                            matched=True; break
                        prefix=flag+'=' if flag in ('-std','--target','-target') else flag
                        if a.startswith(prefix) and len(a)>len(prefix): fields[options[flag]].append(a[len(prefix):]); matched=True; break
                    if not matched: fields['unclassified'].append(a)
                self.g.nodes[ident]['option_evidence']=fields
            else: self.g.diag(ident,'COMPILE_COMMAND_NOT_TOKENIZED','command quoting is platform-dependent; use arguments array for structured evidence')
            # Root-relative match is performed separately using actual root; no suffix guessing.
        self.g.diag(p,'LINK_GRAPH_UNAVAILABLE','compile database does not describe link targets')

    def cmake(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; text=data.decode('utf-8-sig')
        # Literal subset: comments and quotes recognized; nested calls, bracket syntax,
        # variable expansion and conditionals are not evaluated.
        token=re.compile(r'\s+|#[^\n]*|"(?:\\.|[^"\\])*"|[()]|[^\s()"#]+')
        tokens=[]; end=0
        for m in token.finditer(text):
            if m.start()!=end: raise ValueError('unsupported CMake token')
            end=m.end(); v=m.group()
            if v.startswith('#') and re.match(r'#\[=*\[', v):
                self.g.diag(p,'CMAKE_BRACKET_UNSUPPORTED','bracket syntax'); return
            if not v.isspace() and not v.startswith('#') and not v.startswith('"') and re.match(r'\[=*\[', v):
                self.g.diag(p,'CMAKE_BRACKET_UNSUPPORTED','bracket syntax'); return
            if not v.isspace() and not v.startswith('#'): tokens.append(v)
        if end!=len(text): raise ValueError('unterminated CMake token')
        calls=[]; i=0
        while i<len(tokens):
            name=tokens[i].lower(); i+=1
            if i>=len(tokens) or tokens[i]!='(': raise ValueError('expected CMake call')
            i+=1; depth=1; vals=[]
            while i<len(tokens) and depth:
                a=tokens[i]; i+=1
                if a=='(': depth+=1
                elif a==')': depth-=1
                if depth: vals.append(a[1:-1] if a.startswith('"') else a)
            if depth: raise ValueError('unclosed CMake call')
            calls.append((name,vals))
        conditional=any(n in {'if','foreach','while','function','macro','block','include','cmake_language','add_subdirectory'} for n,_ in calls)
        if conditional: self.g.diag(p,'CMAKE_CONTROL_FLOW_UNEVALUATED','conditional or included commands; membership is candidate only')
        for name,vals in calls:
            if not vals: continue
            if any(re.search(r'[$;\\]',v) for v in vals):
                self.g.diag(p,'CMAKE_EXPANSION_UNRESOLVED',name); continue
            if name in ('add_executable','add_library'):
                n,*sources=vals; kind='executable' if name=='add_executable' else 'library'
                options={'STATIC','SHARED','MODULE','OBJECT','INTERFACE','EXCLUDE_FROM_ALL','WIN32','MACOSX_BUNDLE','IMPORTED','GLOBAL','ALIAS'}
                if set(sources)&{'IMPORTED','ALIAS'}: self.g.diag(p,'CMAKE_IMPORTED_OR_ALIAS',n); continue
                src=[s for s in sources if s not in options]
                t, duplicate = self._ensure_target(p,n,kind,None,'CMAKE_DUPLICATE_TARGET',options=[s for s in sources if s in options])
                if duplicate and self.g.nodes[t].get('target_type') != kind:
                    self.g.diag(t, 'CMAKE_TARGET_KIND_CONFLICT', kind)
                for s in src: self.file(t,base,s,'source-candidate' if (conditional or duplicate) else 'source')
            elif name=='add_subdirectory': self.file(p,base,vals[0]+'/CMakeLists.txt','subdirectory-manifest')
        for name,vals in calls:
            if not vals or any(re.search(r'[$;\\]',v) for v in vals): continue
            t=self.targets.get((p,vals[0]))
            if not t: continue
            args=vals[1:]
            if name=='target_sources':
                for s in args:
                    if s not in ('PUBLIC','PRIVATE','INTERFACE'): self.file(t,base,s,'source-candidate' if conditional else 'source')
            if name in ('target_include_directories','target_compile_definitions','target_compile_options','target_link_options','target_link_libraries','target_compile_features'):
                self.g.nodes[t].setdefault('options_by_command',{}).setdefault(name,[]).append(args)
                if name=='target_link_libraries':
                    for lib in args:
                        if lib in ('PRIVATE','PUBLIC','INTERFACE','debug','optimized','general'): continue
                        linked=self.targets.get((p,lib))
                        if linked: self.g.edge(t,linked,'links')
                        else: self.dep(t,'native-link',lib)
        self.g.diag(p,'CMAKE_MODEL_UNEVALUATED','literal commands only; compiler defaults, functions, properties and generated sources not evaluated')

    def make(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; text=data.decode('utf-8-sig')
        # Record literal prerequisite edges. Rules with variable expansion, pattern
        # rules, includes or shell-generated names are never evaluated.
        self.g.nodes[p]['variables']={}
        rules=[]
        for line in text.replace('\\\n',' ').splitlines():
            if line.startswith('\t'): continue
            line=line.split('#',1)[0].strip()
            if not line: continue
            assignment=re.match(r'^([A-Za-z_][\w.-]*)\s*(?::=|\?=|\+=|=)\s*(.*)$',line)
            if assignment:
                self.g.nodes[p]['variables'][assignment[1]]=assignment[2]; continue
            m=re.fullmatch(r'([\w./-]+)\s*:\s*([^;]*)',line)
            if not m or m[1].startswith('.') or '$' in m[2] or '%' in m[2]: continue
            name=m[1]; prereqs=m[2].split(); rules.append((name,prereqs))
            if (p,name) not in self.targets: self.target(p,name,'make-rule',None)
        for name,prereqs in rules:
            t=self.targets[p,name]
            for dep in prereqs:
                if dep=='|': continue
                if (p,dep) in self.targets: self.g.edge(t,self.targets[p,dep],'links','rule prerequisite candidate')
                else: self.file(t,base,dep,'source-candidate')
        self.g.diag(p,'MAKE_MODEL_UNEVALUATED','literal rule prerequisites only; recipes, implicit rules, includes and expansions not evaluated')

    def ninja(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; rows=[]
        for line in data.decode('utf-8-sig').replace('$\n','').splitlines():
            if not line.startswith('build '): continue
            m=re.fullmatch(r'build ([^:]+):\s*(\S+)(?:\s+(.*))?',line)
            if not m or '$' in line or '|' in m[1]:
                self.g.diag(p,'NINJA_EDGE_UNRESOLVED',line); continue
            for name in m[1].split():
                self._ensure_target(p,name,'ninja-output',None,'NINJA_DUPLICATE_TARGET',rule=m[2]); rows.append((name,(m[3] or '').split()))
        for name,inputs in rows:
            for source in inputs:
                if source in ('|','||','|@'): continue
                t=self.targets[p,name]
                if (p,source) in self.targets: self.g.edge(t,self.targets[p,source],'links','ninja prerequisite candidate')
                else: self.file(t,base,source,'source-candidate')
        self.g.diag(p,'NINJA_MODEL_UNEVALUATED','rule commands, substitutions, includes and dyndep not evaluated')

    def bazel(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; text=data.decode('utf-8-sig')
        try: tree=ast.parse(text)
        except SyntaxError:
            self.g.diag(p,'BAZEL_SYNTAX_UNEVALUATED','not in static Starlark-Python subset'); return
        pending=[]
        for stmt in tree.body:
            if not isinstance(stmt,ast.Expr) or not isinstance(stmt.value,ast.Call): continue
            call=stmt.value
            if not isinstance(call.func,ast.Name): continue
            rule=call.func.id
            if rule not in ('cc_library','cc_binary','cc_test','java_library','java_binary','java_test','py_library','py_binary','py_test','rust_library','rust_binary','rust_test'): continue
            attrs={}
            for kw in call.keywords:
                try: attrs[kw.arg]=ast.literal_eval(kw.value)
                except (ValueError,TypeError,RecursionError): self.g.diag(p,'BAZEL_ATTRIBUTE_UNRESOLVED',str(kw.arg))
            name=attrs.get('name')
            if not isinstance(name,str): self.g.diag(p,'BAZEL_TARGET_UNRESOLVED',rule); continue
            lang={'cc':'cpp','py':'python','java':'java','rust':'rust'}[rule.split('_')[0]]
            t, duplicate = self._ensure_target(p,name,rule,lang,'BAZEL_DUPLICATE_TARGET')
            for k in ('srcs','hdrs','data'):
                values=attrs.get(k,[])
                if isinstance(values,(list,tuple)):
                    for v in values:
                        if isinstance(v,str) and not v.startswith(('//',':','@')): self.file(t,base,v,'source-candidate' if k!='data' else 'resource-candidate')
                        else: self.g.diag(t,'BAZEL_LABEL_UNRESOLVED',repr(v))
            pending.append((t,attrs.get('deps',[])))
            if not duplicate:
                for k in ('copts','defines','local_defines','includes','linkopts','visibility','tags','target_compatible_with'):
                    if k in attrs: self.g.nodes[t][k]=attrs[k]
        for t,values in pending:
            if not isinstance(values,(tuple,list)): continue
            for v in values:
                if isinstance(v,str) and v.startswith(':') and (p,v[1:]) in self.targets: self.g.edge(t,self.targets[p,v[1:]],'links')
                else: self.dep(t,'bazel-label',str(v))
        self.g.diag(p,'BAZEL_MODEL_UNEVALUATED','literal rules only; macros, select, glob, configuration and external labels not evaluated')

    def meson(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; text=data.decode('utf-8-sig')
        # Meson single-quoted literals overlap Python syntax; parse only compatible
        # top-level literal calls, not arbitrary expressions or Meson control flow.
        try: tree=ast.parse(text)
        except SyntaxError:
            self.g.diag(p,'MESON_SYNTAX_UNEVALUATED','not in static literal-call subset'); return
        for stmt in tree.body:
            call=stmt.value if isinstance(stmt,(ast.Expr,ast.Assign)) else None
            if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name): continue
            rule=call.func.id
            if rule not in ('executable','library','static_library','shared_library','shared_module'): continue
            try: args=[ast.literal_eval(v) for v in call.args]
            except (ValueError,TypeError): self.g.diag(p,'MESON_ARGUMENT_UNRESOLVED',rule); continue
            if not args or not isinstance(args[0],str): continue
            t, _ = self._ensure_target(p,args[0],rule,None,'MESON_DUPLICATE_TARGET')
            for value in args[1:]:
                for v in value if isinstance(value,(list,tuple)) else [value]:
                    if isinstance(v,str): self.file(t,base,v,'source-candidate')
                    else: self.g.diag(t,'MESON_SOURCE_UNRESOLVED',repr(v))
        self.g.diag(p,'MESON_MODEL_UNEVALUATED','only compatible literal calls; normal Meson keyword syntax, variables and dependency objects not evaluated')

    def ant(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; root=xml(data)
        self.g.nodes[p]['default_target']=root.get('default')
        for item in root.findall('target'):
            name=item.get('name')
            if not name: continue
            t, _ = self._ensure_target(p,name,'ant-target','java','ANT_DUPLICATE_TARGET',tasks=[x.tag for x in item],condition={k:item.get(k) for k in ('if','unless') if item.get(k)})
            for javac in item.findall('javac'):
                src=javac.get('srcdir','')
                if not src or '$' in src: self.g.diag(t,'ANT_SOURCE_UNRESOLVED',src); continue
                prefix=rel(base,src)+'/'
                for path,f in self.files.items():
                    if path.startswith(prefix) and self.g.nodes[f]['language']=='java': self.g.edge(t,f,'source-candidate')
        for item in root.findall('target'):
            t=self.targets.get((p,item.get('name')))
            if t:
                for name in item.get('depends','').split(','):
                    name=name.strip()
                    if name and (p,name) in self.targets: self.g.edge(t,self.targets[p,name],'links')
                    elif name: self.g.diag(t,'ANT_TARGET_UNRESOLVED',name)
        self.g.diag(p,'ANT_MODEL_UNEVALUATED','tasks, includes, properties and classpaths not evaluated')

    def solution(self,fid,data):
        p=self.project(fid); base=self.g.nodes[p]['root']; text=data.decode('utf-8-sig')
        if self.g.nodes[fid]['path'].endswith('.slnx'):
            for item in xml(data).iter('Project'):
                if item.get('Path'): self.file(p,base,item.get('Path').replace('\\','/'),'manifest')
        else:
            for m in re.finditer(r'(?m)^Project\([^\n]*?\)\s*=\s*"[^"\n]*",\s*"([^"\n]+)"',text):
                path=m[1].replace('\\','/')
                if path.endswith(('.csproj','.fsproj','.vbproj')): self.file(p,base,path,'manifest')
        self.g.diag(p,'SOLUTION_CONFIGURATION_UNEVALUATED','solution configuration and project selection not evaluated')

    def nuget(self,fid,data):
        p=self.project(fid); root=xml(data)
        for item in root.findall('package'):
            if item.get('id'): self.dep(p,'nuget',item.get('id'),item.get('version',''),framework=item.get('targetFramework',''))
        self.g.diag(p,'NUGET_CONFIGURATION_UNEVALUATED','package sources, credentials and configuration not evaluated or exported')

    def nuget_lock(self,fid,data):
        p=self.project(fid); d=parse_manifest(data.decode('utf-8-sig'))
        for framework,packages in d.get('dependencies',{}).items():
            index={}
            for name,record in packages.items():
                index[name]=self.dep(p,'nuget',name,record.get('resolved',''),'locked',framework=framework,record=record)
            for name,record in packages.items():
                for dependency in record.get('dependencies',{}):
                    if dependency in index: self.g.edge(index[name],index[dependency],'lock-candidate')
                    else: self.g.diag(index[name],'LOCK_EDGE_UNRESOLVED',dependency)
        self.g.diag(p,'LOCK_NOT_RESOLVED','lock records observed, not validated against effective project')

    def gradle(self,fid,data):
        p=self.project(fid); text=data.decode('utf-8-sig')
        # Only line-oriented literal declaration candidates; Groovy/Kotlin semantics
        # and comments are not evaluated. Do not use these to authorize migration.
        for m in re.finditer(r'(?m)^\s*(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly)\s*\(?\s*["\']([^"\'\n]+)["\']',text):
            parts=m[2].split(':')
            if len(parts)==3 and '$' not in m[2]: self.dep(p,'maven',':'.join(parts[:2]),parts[2],m[1],evidence='gradle-lexical-candidate')
        self.g.diag(p,'GRADLE_MODEL_UNEVALUATED','literal dependency candidates only; scripts, plugins, settings and resolution not evaluated')

    def run(self):
        handlers={'cargo':self.cargo,'python-project':self.python_project,'requirements':self.requirements,'setuptools':self.setuptools,
                  'cargo-lock':self.lock,'poetry-lock':self.lock,'uv-lock':self.lock,'maven':self.maven,'msbuild-project':self.msbuild,'msbuild':self.msbuild,
                  'compile-db':self.compile_db,'cmake':self.cmake,'ninja':self.ninja,'make':self.make,
                  'autotools':self.make,'bazel':self.bazel,'meson':self.meson,'ant':self.ant,'solution':self.solution,'nuget':self.nuget,'nuget-lock':self.nuget_lock,'gradle':self.gradle}
        for fid,data in sorted(self.manifests.items()):
            system=self.g.nodes[fid]['build_system']; p=self.project(fid)
            saved=(copy.deepcopy(self.g.nodes),set(self.g.edges),set(self.g.diagnostics),dict(self.projects),dict(self.targets),dict(self.locked))
            try:
                handler=handlers.get(system)
                if handler: handler(fid,data)
                else: self.g.diag(p,'BUILD_SYSTEM_UNEVALUATED',system+' detected; no static evaluator implemented')
            except (ValueError,TypeError,KeyError,AttributeError,IndexError,ET.ParseError,configparser.Error,RecursionError,SyntaxError) as exc:
                self.g.nodes,self.g.edges,self.g.diagnostics,self.projects,self.targets,self.locked=saved
                self.g.diag(p,'MANIFEST_REJECTED',str(exc))
        # Associate explicit manifest edges with their corresponding project.
        for e in sorted(self.g.edges):
            if e.kind in ('manifest','subdirectory-manifest') and e.target in self.projects and e.source!=self.projects[e.target]:
                self.g.edge(e.source,self.projects[e.target],'module')
                if self.g.nodes[e.source].get('system')=='requirements' and self.g.nodes[self.projects[e.target]].get('system')=='requirements': self.g.edge(e.source,self.projects[e.target],'requirements-include')
