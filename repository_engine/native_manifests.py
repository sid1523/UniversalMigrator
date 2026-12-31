"""Static native build manifest evidence."""
import ast
import hashlib
import json
import re

from universal_migrator.io import parse_manifest

_CMAKE_TOKEN_RE = re.compile(r'\s+|#[^\n]*|"(?:[^"\\]*(?:\\.[^"\\]*)*)"|[()]|[^\s()"#]+')
_CMAKE_COMMENT_BRACKET_RE = re.compile(r'#\[=*\[')
_CMAKE_BRACKET_RE = re.compile(r'\[=*\[')
_CMAKE_EXP_RE = re.compile(r'[$;\\]')
_MAKE_ASSIGN_RE = re.compile(r'^([A-Za-z_][\w.-]*)\s*(?::=|\?=|\+=|=)\s*(.*)$')
_MAKE_RULE_RE = re.compile(r'([\w./-]+)\s*:\s*([^;]*)')
_NINJA_BUILD_RE = re.compile(r'build ([^:]+):\s*(\S+)(?:\s+(.*))?')


def compile_db(builds,fid,data):
    p=builds.project(fid); rows=parse_manifest(data.decode('utf-8-sig'))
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
        if ident in builds.g.nodes:
            builds.g.edge(p,ident,'declares'); continue
        builds.g.node(ident,'compile-unit',**record); builds.g.edge(p,ident,'declares')
        if args is not None:
            fields={'include_dirs':[], 'system_include_dirs':[], 'quote_include_dirs':[], 'defines':[], 'undefines':[], 'forced_includes':[], 'library_dirs':[], 'libraries':[], 'standards':[], 'platform':[], 'unclassified':[]}
            options={'-I':'include_dirs','-isystem':'system_include_dirs','-iquote':'quote_include_dirs','-D':'defines','-U':'undefines','-include':'forced_includes','-L':'library_dirs','-l':'libraries','-std':'standards','--target':'platform','-target':'platform'}
            i=1
            while i<len(args):
                a=args[i]; i+=1; matched=False
                for flag in sorted(options,key=len,reverse=True):
                    if a==flag:
                        if i<len(args): fields[options[flag]].append(args[i]); i+=1
                        else: builds.g.diag(ident,'COMPILE_OPTION_MISSING_VALUE',flag)
                        matched=True; break
                    prefix=flag+'=' if flag in ('-std','--target','-target') else flag
                    if a.startswith(prefix) and len(a)>len(prefix): fields[options[flag]].append(a[len(prefix):]); matched=True; break
                if not matched: fields['unclassified'].append(a)
            builds.edit_node(ident)['option_evidence']=fields
        else: builds.g.diag(ident,'COMPILE_COMMAND_NOT_TOKENIZED','command quoting is platform-dependent; use arguments array for structured evidence')
        # Root-relative match is performed separately using actual root; no suffix guessing.
    builds.g.diag(p,'LINK_GRAPH_UNAVAILABLE','compile database does not describe link targets')


def cmake(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; text=data.decode('utf-8-sig')
    # Literal subset: comments and quotes recognized; nested calls, bracket syntax,
    # variable expansion and conditionals are not evaluated.
    tokens=[]; end=0
    for m in _CMAKE_TOKEN_RE.finditer(text):
        if m.start()!=end: raise ValueError('unsupported CMake token')
        end=m.end(); v=m.group()
        if v.startswith('#') and _CMAKE_COMMENT_BRACKET_RE.match(v):
            builds.g.diag(p,'CMAKE_BRACKET_UNSUPPORTED','bracket syntax'); return
        if not v.isspace() and not v.startswith('#') and not v.startswith('"') and _CMAKE_BRACKET_RE.match(v):
            builds.g.diag(p,'CMAKE_BRACKET_UNSUPPORTED','bracket syntax'); return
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
    if conditional: builds.g.diag(p,'CMAKE_CONTROL_FLOW_UNEVALUATED','conditional or included commands; membership is candidate only')
    for name,vals in calls:
        if not vals: continue
        if any(_CMAKE_EXP_RE.search(v) for v in vals):
            builds.g.diag(p,'CMAKE_EXPANSION_UNRESOLVED',name); continue
        if name in ('add_executable','add_library'):
            n,*sources=vals; kind='executable' if name=='add_executable' else 'library'
            options={'STATIC','SHARED','MODULE','OBJECT','INTERFACE','EXCLUDE_FROM_ALL','WIN32','MACOSX_BUNDLE','IMPORTED','GLOBAL','ALIAS'}
            if set(sources)&{'IMPORTED','ALIAS'}: builds.g.diag(p,'CMAKE_IMPORTED_OR_ALIAS',n); continue
            src=[s for s in sources if s not in options]
            t, duplicate = builds._ensure_target(p,n,kind,None,'CMAKE_DUPLICATE_TARGET',options=[s for s in sources if s in options])
            if duplicate and builds.g.nodes[t].get('target_type') != kind:
                builds.g.diag(t, 'CMAKE_TARGET_KIND_CONFLICT', kind)
            for s in src: builds.file(t,base,s,'source-candidate' if (conditional or duplicate) else 'source')
        elif name=='add_subdirectory': builds.file(p,base,vals[0]+'/CMakeLists.txt','subdirectory-manifest')
    for name,vals in calls:
        if not vals or _CMAKE_EXP_RE.search(vals[0]): continue
        t=builds.targets.get((p,vals[0]))
        if not t: continue
        args=vals[1:]
        if name=='target_link_libraries':
            literal_args=[lib for lib in args if not _CMAKE_EXP_RE.search(lib)]
            if literal_args:
                builds.edit_node(t).setdefault('options_by_command',{}).setdefault(name,[]).append(literal_args)
            for lib in literal_args:
                if lib in ('PRIVATE','PUBLIC','INTERFACE','debug','optimized','general'): continue
                linked=builds.targets.get((p,lib))
                if linked: builds.g.edge(t,linked,'links')
                else: builds.dep(t,'native-link',lib)
            continue
        if any(_CMAKE_EXP_RE.search(v) for v in args): continue
        if name=='target_sources':
            for s in args:
                if s not in ('PUBLIC','PRIVATE','INTERFACE'): builds.file(t,base,s,'source-candidate' if conditional else 'source')
        if name in ('target_include_directories','target_compile_definitions','target_compile_options','target_link_options','target_compile_features'):
            builds.edit_node(t).setdefault('options_by_command',{}).setdefault(name,[]).append(args)
    builds.g.diag(p,'CMAKE_MODEL_UNEVALUATED','literal commands only; compiler defaults, functions, properties and generated sources not evaluated')


def make(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; text=data.decode('utf-8-sig')
    # Record literal prerequisite edges. Rules with variable expansion, pattern
    # rules, includes or shell-generated names are never evaluated.
    builds.edit_node(p)['variables']={}
    rules=[]
    for line in text.replace('\\\n',' ').splitlines():
        if line.startswith('\t'): continue
        line=line.split('#',1)[0].strip()
        if not line: continue
        assignment=_MAKE_ASSIGN_RE.match(line)
        if assignment:
            builds.edit_node(p)['variables'][assignment[1]]=assignment[2]; continue
        m=_MAKE_RULE_RE.fullmatch(line)
        if not m or m[1].startswith('.') or '$' in m[2] or '%' in m[2]: continue
        name=m[1]; prereqs=m[2].split(); rules.append((name,prereqs))
        if (p,name) not in builds.targets: builds.target(p,name,'make-rule',None)
    for name,prereqs in rules:
        t=builds.targets[p,name]
        for dep in prereqs:
            if dep=='|': continue
            if (p,dep) in builds.targets: builds.g.edge(t,builds.targets[p,dep],'links','rule prerequisite candidate')
            else: builds.file(t,base,dep,'source-candidate')
    builds.g.diag(p,'MAKE_MODEL_UNEVALUATED','literal rule prerequisites only; recipes, implicit rules, includes and expansions not evaluated')


def ninja(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; rows=[]
    for line in data.decode('utf-8-sig').replace('$\n','').splitlines():
        if not line.startswith('build '): continue
        m=_NINJA_BUILD_RE.fullmatch(line)
        if not m or '$' in line or '|' in m[1]:
            builds.g.diag(p,'NINJA_EDGE_UNRESOLVED',line); continue
        for name in m[1].split():
            builds._ensure_target(p,name,'ninja-output',None,'NINJA_DUPLICATE_TARGET',rule=m[2]); rows.append((name,(m[3] or '').split()))
    for name,inputs in rows:
        for source in inputs:
            if source in ('|','||','|@'): continue
            t=builds.targets[p,name]
            if (p,source) in builds.targets: builds.g.edge(t,builds.targets[p,source],'links','ninja prerequisite candidate')
            else: builds.file(t,base,source,'source-candidate')
    builds.g.diag(p,'NINJA_MODEL_UNEVALUATED','rule commands, substitutions, includes and dyndep not evaluated')


def bazel(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; text=data.decode('utf-8-sig')
    try: tree=ast.parse(text)
    except SyntaxError:
        builds.g.diag(p,'BAZEL_SYNTAX_UNEVALUATED','not in static Starlark-Python subset'); return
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
            except (ValueError,TypeError,RecursionError): builds.g.diag(p,'BAZEL_ATTRIBUTE_UNRESOLVED',str(kw.arg))
        name=attrs.get('name')
        if not isinstance(name,str): builds.g.diag(p,'BAZEL_TARGET_UNRESOLVED',rule); continue
        lang={'cc':'cpp','py':'python','java':'java','rust':'rust'}[rule.split('_')[0]]
        t, duplicate = builds._ensure_target(p,name,rule,lang,'BAZEL_DUPLICATE_TARGET')
        for k in ('srcs','hdrs','data'):
            values=attrs.get(k,[])
            if isinstance(values,(list,tuple)):
                for v in values:
                    if isinstance(v,str) and not v.startswith(('//',':','@')): builds.file(t,base,v,'source-candidate' if k!='data' else 'resource-candidate')
                    else: builds.g.diag(t,'BAZEL_LABEL_UNRESOLVED',repr(v))
        pending.append((t,attrs.get('deps',[])))
        if not duplicate:
            for k in ('copts','defines','local_defines','includes','linkopts','visibility','tags','target_compatible_with'):
                if k in attrs: builds.edit_node(t)[k]=attrs[k]
    for t,values in pending:
        if not isinstance(values,(tuple,list)): continue
        for v in values:
            if isinstance(v,str) and v.startswith(':') and (p,v[1:]) in builds.targets: builds.g.edge(t,builds.targets[p,v[1:]],'links')
            else: builds.dep(t,'bazel-label',str(v))
    builds.g.diag(p,'BAZEL_MODEL_UNEVALUATED','literal rules only; macros, select, glob, configuration and external labels not evaluated')


def meson(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; text=data.decode('utf-8-sig')
    # Meson single-quoted literals overlap Python syntax; parse only compatible
    # top-level literal calls, not arbitrary expressions or Meson control flow.
    try: tree=ast.parse(text)
    except SyntaxError:
        builds.g.diag(p,'MESON_SYNTAX_UNEVALUATED','not in static literal-call subset'); return
    for stmt in tree.body:
        call=stmt.value if isinstance(stmt,(ast.Expr,ast.Assign)) else None
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name): continue
        rule=call.func.id
        if rule not in ('executable','library','static_library','shared_library','shared_module'): continue
        try: args=[ast.literal_eval(v) for v in call.args]
        except (ValueError,TypeError): builds.g.diag(p,'MESON_ARGUMENT_UNRESOLVED',rule); continue
        if not args or not isinstance(args[0],str): continue
        t, _ = builds._ensure_target(p,args[0],rule,None,'MESON_DUPLICATE_TARGET')
        for value in args[1:]:
            for v in value if isinstance(value,(list,tuple)) else [value]:
                if isinstance(v,str): builds.file(t,base,v,'source-candidate')
                else: builds.g.diag(t,'MESON_SOURCE_UNRESOLVED',repr(v))
    builds.g.diag(p,'MESON_MODEL_UNEVALUATED','only compatible literal calls; normal Meson keyword syntax, variables and dependency objects not evaluated')
