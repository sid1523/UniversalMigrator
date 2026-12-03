"""Conservative CPython AST/symtable binding candidates, not runtime resolution."""
import ast
from collections import defaultdict, Counter
from pathlib import PurePosixPath as P
import symtable
import sys


def binding_facts(tree,text):
    from .sources import dotted
    table=symtable.symtable(text,'<repository>','exec')
    direct={}; counts=Counter(); unsafe=False
    # Record all possible module writes, including conditional statements; do not
    # confuse assignments local to functions/classes with module assignments.
    stack=list(tree.body)
    while stack:
        n=stack.pop()
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            counts[n.name]+=1
            # Defaults, annotations, decorators and class bases are evaluated
            # outside the new body scope. Include their possible module writes.
            body_ids={id(child) for child in n.body}
            stack.extend(child for child in ast.iter_child_nodes(n) if id(child) not in body_ids)
            continue
        if isinstance(n,(ast.Lambda,ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)):
            # Walrus expressions in comprehensions can bind an enclosing scope.
            if any(isinstance(x,ast.NamedExpr) for x in ast.walk(n)): unsafe=True
            continue
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            for a in n.names:
                if a.name=='*': unsafe=True
                else: counts[a.asname or (a.name.split('.')[0] if isinstance(n,ast.Import) else a.name)]+=1
        if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)): counts[n.id]+=1
        if isinstance(n,(ast.ExceptHandler,ast.MatchAs,ast.MatchStar)) and n.name: counts[n.name]+=1
        if isinstance(n,ast.MatchMapping) and n.rest: counts[n.rest]+=1
        stack.extend(ast.iter_child_nodes(n))
    # Explicit global writes in any nested scope make candidate binding unstable.
    for n in ast.walk(tree):
        if isinstance(n,ast.Global): counts.update(n.names)
        # Explicit member mutation invalidates a static alias chain. A nested
        # scope might shadow the name; conservatively suppress that candidate
        # rather than claim the old member survives a possible write.
        if isinstance(n,(ast.Attribute,ast.Subscript)) and isinstance(n.ctx,(ast.Store,ast.Del)):
            name=dotted(n if isinstance(n,ast.Attribute) else n.value)
            if name: counts[name.split('.')[0]]+=1
        if isinstance(n,ast.Call) and dotted(n.func) in ('exec','eval','globals','locals','vars','setattr','delattr','__import__'): unsafe=True
    if not unsafe:
        for n in tree.body:
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and not n.decorator_list and counts[n.name]==1:
                direct[n.name]={'kind':'function','line':n.lineno}
            elif isinstance(n,(ast.Import,ast.ImportFrom)):
                for a in n.names:
                    alias=a.asname or (a.name.split('.')[0] if isinstance(n,ast.Import) else a.name)
                    if counts[alias]!=1 or a.name=='*': continue
                    if isinstance(n,ast.Import):
                        direct[alias]={'kind':'module','module':a.name if a.asname else a.name.split('.')[0],'level':0}
                    else: direct[alias]={'kind':'from','module':n.module or '', 'level':n.level,'name':a.name}
    calls=[]
    children={(t.get_name(),t.get_lineno()):t for t in table.get_children() if t.get_type()=='function'}
    for fn in tree.body:
        if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)): continue
        scope=children.get((fn.name,fn.lineno))
        if not scope: continue
        stack=list(reversed(fn.body))
        while stack:
            n=stack.pop()
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda,ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)): continue
            if isinstance(n,ast.Call):
                name=dotted(n.func)
                if name:
                    base=name.split('.')[0]
                    try: symbol=scope.lookup(base)
                    except KeyError: symbol=None
                    if symbol and symbol.is_global() and not symbol.is_assigned() and base in direct:
                        calls.append({'name':name,'line':n.lineno,'column':n.col_offset,'caller':fn.name,'caller_line':fn.lineno})
            stack.extend(reversed(list(ast.iter_child_nodes(n))))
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
