"""Conservative CPython AST/symtable binding candidates, not runtime resolution."""
import ast
from collections import defaultdict, Counter
from pathlib import PurePosixPath as P
import symtable
import sys


_NON_BODY_COMP = frozenset((ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
_DEF_NODES = frozenset((ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
_SKIP_IN_FN_BODY = frozenset((
    ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
    ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
))
_UNSAFE_BUILTINS = frozenset(('exec', 'eval', 'globals', 'locals', 'vars', 'setattr', 'delattr', '__import__'))
_STORE_DEL = (ast.Store, ast.Del)


def binding_facts(tree,text):
    from .sources import dotted
    direct={}; counts=Counter(); unsafe=False
    ast_cls = ast.AST
    list_cls = list
    # Single combined walk for module writes + nested global/mutation/dynamic checks.
    stack = [(stmt, True, False) for stmt in tree.body]
    while stack:
        n, in_mod, in_comp = stack.pop()
        cls = type(n)
        if cls is ast.Global:
            counts.update(n.names)
        elif cls is ast.Attribute or cls is ast.Subscript:
            if isinstance(n.ctx, _STORE_DEL):
                name = dotted(n if cls is ast.Attribute else n.value)
                if name:
                    counts[name.partition('.')[0]] += 1
        elif cls is ast.Call:
            if dotted(n.func) in _UNSAFE_BUILTINS:
                unsafe = True
        elif in_comp and not unsafe and cls is ast.NamedExpr:
            unsafe = True

        if cls in _DEF_NODES:
            if in_mod:
                counts[n.name] += 1
            d = n.__dict__
            for fname in cls._fields:
                val = d.get(fname)
                if fname == 'body':
                    if val:
                        for item in val:
                            stack.append((item, False, in_comp))
                elif type(val) is list_cls:
                    for item in val:
                        if isinstance(item, ast_cls):
                            stack.append((item, in_mod, in_comp))
                elif isinstance(val, ast_cls):
                    stack.append((val, in_mod, in_comp))
            continue

        if in_mod and cls in _NON_BODY_COMP:
            d = n.__dict__
            for fname in cls._fields:
                val = d.get(fname)
                if type(val) is list_cls:
                    for item in val:
                        if isinstance(item, ast_cls):
                            stack.append((item, False, True))
                elif isinstance(val, ast_cls):
                    stack.append((val, False, True))
            continue

        if in_mod:
            if cls is ast.Import:
                for a in n.names:
                    if a.name == '*':
                        unsafe = True
                    else:
                        counts[a.asname or a.name.partition('.')[0]] += 1
            elif cls is ast.ImportFrom:
                for a in n.names:
                    if a.name == '*':
                        unsafe = True
                    else:
                        counts[a.asname or a.name] += 1
            elif cls is ast.Name:
                if isinstance(n.ctx, _STORE_DEL):
                    counts[n.id] += 1
            elif cls is ast.ExceptHandler or cls is ast.MatchAs or cls is ast.MatchStar:
                if n.name:
                    counts[n.name] += 1
            elif cls is ast.MatchMapping:
                if n.rest:
                    counts[n.rest] += 1

        fields = cls._fields
        if fields:
            d = n.__dict__
            for fname in fields:
                val = d.get(fname)
                if type(val) is list_cls:
                    for item in val:
                        if isinstance(item, ast_cls):
                            stack.append((item, in_mod, in_comp))
                elif isinstance(val, ast_cls):
                    stack.append((val, in_mod, in_comp))

    if not unsafe:
        for n in tree.body:
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and not n.decorator_list and counts[n.name]==1:
                direct[n.name]={'kind':'function','line':n.lineno}
            elif isinstance(n,ast.Import):
                for a in n.names:
                    alias=a.asname or a.name.partition('.')[0]
                    if counts[alias]!=1 or a.name=='*': continue
                    direct[alias]={'kind':'module','module':a.name if a.asname else a.name.partition('.')[0],'level':0}
            elif isinstance(n,ast.ImportFrom):
                for a in n.names:
                    alias=a.asname or a.name
                    if counts[alias]!=1 or a.name=='*': continue
                    direct[alias]={'kind':'from','module':n.module or '', 'level':n.level,'name':a.name}
    if not direct:
        return {'bindings': direct, 'global_calls': []}
    table=symtable.symtable(text,'<repository>','exec')
    calls=[]
    children={(t.get_name(),t.get_lineno()):t for t in table.get_children() if t.get_type()=='function'}
    for fn in tree.body:
        if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)): continue
        scope=children.get((fn.name,fn.lineno))
        if not scope: continue
        stack=list(reversed(fn.body))
        while stack:
            n=stack.pop()
            cls = type(n)
            if cls in _SKIP_IN_FN_BODY: continue
            if cls is ast.Call:
                name=dotted(n.func)
                if name:
                    base=name.partition('.')[0]
                    if base in direct:
                        try: symbol=scope.lookup(base)
                        except KeyError: symbol=None
                        if symbol and symbol.is_global() and not symbol.is_assigned():
                            calls.append({'name':name,'line':n.lineno,'column':n.col_offset,'caller':fn.name,'caller_line':fn.lineno})
            fields = cls._fields
            if fields:
                d = n.__dict__
                for fname in reversed(fields):
                    val = d.get(fname)
                    if type(val) is list_cls:
                        for item in reversed(val):
                            if isinstance(item, ast_cls):
                                stack.append(item)
                    elif isinstance(val, ast_cls):
                        stack.append(val)
    return {'bindings':direct,'global_calls':calls}


def project_names(graph,facts):
    from .sources import module_names
    roots={P(n['path']).parent for n in graph.nodes.values() if n['kind']=='file' and n.get('build_system') in ('python-project','setuptools','setuptools-script')}
    index=defaultdict(set); identities={}
    for fid,info in sorted(facts.items()):
        if info['parser']!='python-ast': continue
        path=P(graph.nodes[fid]['path']); root=next((p for p in path.parents if p in roots),P('.'))
        names=module_names(path.relative_to(root))
        identities[fid]=(str(root),names)
        for name in names: index[str(root),name].add(fid)
    return identities,index


def imported_modules(graph,fid,imp,identities,index):
    root,names=identities[fid]; name=imp['module']; candidates=set()
    if imp.get('level'):
        for own in names:
            package=own.split('.') if P(graph.nodes[fid]['path']).name=='__init__.py' else own.split('.')[:-1]
            up=imp['level']-1
            if up>=len(package): continue
            if up: package=package[:-up]
            candidates.add('.'.join(package+([name] if name else [])))
    else: candidates.add(name)
    return candidates


def attach(graph,facts,identities,index):
    # Each step follows a unique static alias; never arbitrarily choose among
    # multiple definitions, project roots, module/package collisions or cycles.
    def resolve(fid,parts):
        seen=set()
        for _ in range(128):
            state=fid,tuple(parts)
            if state in seen or not parts: return None
            seen.add(state); info=facts[fid].get('binding_facts',{}); rec=info.get('bindings',{}).get(parts[0])
            if not rec: return None
            if rec['kind']=='function':
                if len(parts)!=1: return None
                sid=f"symbol:{graph.nodes[fid]['path']}:{rec['line']}:{parts[0]}"
                return sid if sid in graph.nodes else None
            root,_=identities[fid]; modules=imported_modules(graph,fid,rec,identities,index)
            if not rec.get('level') and rec['module'].split('.')[0] in sys.stdlib_module_names: return None
            possibilities=set()
            for mod in modules:
                suffix=([rec['name']] if rec['kind']=='from' else [])+parts[1:]
                # Consider actual module plus member and submodule prefixes.
                for k in range(len(suffix)):
                    full='.'.join([mod,*suffix[:k]]) if mod else '.'.join(suffix[:k])
                    for candidate in index.get((root,full),()): possibilities.add((candidate,tuple(suffix[k:])))
            if len(possibilities)!=1: return None
            fid,parts=next(iter(possibilities)); parts=list(parts)
        return None
    for fid,(root,names) in sorted(identities.items()):
        graph.nodes[fid]['python_project_root']=root
        graph.nodes[fid]['python_module_candidates']=names
        for call in facts[fid].get('binding_facts',{}).get('global_calls',[]):
            cid=f"python-call:{graph.nodes[fid]['path']}:{call['line']}:{call['column']}"
            target=resolve(fid,call['name'].split('.'))
            graph.node(cid,'python-call',**call,binding='static-candidate' if target else 'unresolved',authorization=False)
            graph.edge(fid,cid,'python-call-evidence')
            caller=f"symbol:{graph.nodes[fid]['path']}:{call['caller_line']}:{call['caller']}"
            if caller in graph.nodes: graph.edge(caller,cid,'call-site')
            if target: graph.edge(cid,target,'binding-candidate')
            else: graph.diag(cid,'PYTHON_STATIC_CALL_UNRESOLVED',call['name'])
