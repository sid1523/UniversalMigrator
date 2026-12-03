"""Source evidence extraction. Python uses CPython's AST; other evidence is lexical
and deliberately never promoted to compiler-resolved symbols."""
import ast
from bisect import bisect_right
from collections import OrderedDict, defaultdict
import hashlib
from pathlib import PurePosixPath as P
import re
import sys
import tokenize
from io import BytesIO


def dotted(node):
    parts=[]
    while isinstance(node,ast.Attribute): parts.append(node.attr); node=node.value
    if isinstance(node,ast.Name): return '.'.join([node.id,*reversed(parts)])
    return None


def python_facts(data):
    encoding,_=tokenize.detect_encoding(BytesIO(data).readline)
    text=data.decode(encoding); tree=ast.parse(text)
    facts={'imports':[], 'symbols':[], 'calls':[], 'flags':[], 'entry':False,'parser':'python-ast'}
    # Scope and line evidence, not dynamic binding or type inference.
    stack=[(tree,())]
    while stack:
        node,scope=stack.pop(); line=getattr(node,'lineno',0)
        child_scope=scope
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            child_scope=(*scope,node.name)
            facts['symbols'].append({'name':'.'.join(child_scope),'line':line,'declaration':type(node).__name__,'visibility':'convention-private' if node.name.startswith('_') else 'public-candidate'})
        elif isinstance(node,ast.Import):
            for a in node.names: facts['imports'].append({'module':a.name,'level':0,'name':None,'alias':a.asname,'line':line,'scope':'.'.join(scope)})
        elif isinstance(node,ast.ImportFrom):
            for a in node.names: facts['imports'].append({'module':node.module or '', 'level':node.level,'name':a.name,'alias':a.asname,'line':line,'scope':'.'.join(scope)})
        elif isinstance(node,ast.Call):
            name=dotted(node.func)
            facts['calls'].append({'name':name,'line':line,'scope':'.'.join(scope)})
            if name is None or name.split('.')[-1] in ('__import__','import_module','exec','eval','getattr','setattr','CDLL','PyDLL','dlopen'):
                facts['flags'].append(['DYNAMIC_BEHAVIOR_CANDIDATE',line,name or '<expression>'])
        elif isinstance(node,ast.If) and not scope:
            test=node.test
            if isinstance(test,ast.Compare) and len(test.ops)==1 and isinstance(test.ops[0],ast.Eq):
                a,b=test.left,test.comparators[0]
                if any(isinstance(x,ast.Name) and x.id=='__name__' and isinstance(y,ast.Constant) and y.value=='__main__' for x,y in ((a,b),(b,a))): facts['entry']=True
        stack.extend((n,child_scope) for n in reversed(list(ast.iter_child_nodes(node))))
    from .python_bindings import binding_facts
    facts['binding_facts']=binding_facts(tree,text)
    return facts


def lexical_facts(lang,data):
    from pygments import lex
    from pygments.lexers import get_lexer_by_name
    from pygments.token import Comment, String
    text=data.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n'); lexer={'c-header':'c','cpp-header':'cpp','csharp':'csharp'}.get(lang,lang)
    facts={'parser':'lexical-candidate','imports':[],'symbols':[],'calls':[],'flags':[],'entry':False}
    parts=[]; offset=0; directives=[]; line=1
    starts=[0]+[m.end() for m in re.finditer('\n',text)]
    def line_at(pos): return bisect_right(starts,pos)
    for tok,val in lex(text,get_lexer_by_name(lexer,stripnl=False,ensurenl=False)):
        if tok in Comment.Preproc or tok in Comment.PreprocFile:
            directives.append((offset,val))
        # Preserve newlines in removed comments and strings.
        parts.append(re.sub(r'[^\n]',' ',val) if tok in Comment or tok in String else val)
        offset+=len(val)
    clean=''.join(parts)
    if lang in ('c','cpp','c-header','cpp-header'):
        # Use only preprocessor-token spans, not arbitrary source text.
        lines=set(); cursor=0
        for offset,value in directives:
            lines.add(starts[line_at(offset)-1])
        for start in sorted(lines):
            end=text.find('\n',start); end=len(text) if end<0 else end
            raw=text[start:end]; number=line_at(start)
            m=re.match(r'\s*#\s*include\s*([<"])([^>"\n]+)[>"]',raw)
            if m: facts['imports'].append({'module':m[2],'quoted':m[1]=='"','line':number})
            elif re.match(r'\s*#\s*include\b',raw): facts['flags'].append(['MACRO_INCLUDE_UNRESOLVED',number,raw.strip()])
            if re.match(r'\s*#\s*(if|ifdef|ifndef|elif|else|endif|define|undef|pragma)\b',raw): facts['flags'].append(['PREPROCESSOR_UNEVALUATED',number,raw.strip()])
        facts['entry']=bool(re.search(r'\b(?:int|void)\s+main\s*\(',clean))
    elif lang=='rust':
        for m in re.finditer(r'\bmod\s+([A-Za-z_]\w*)\s*;',clean): facts['imports'].append({'module':m[1],'line':line_at(m.start())})
        for m in re.finditer(r'\b(?:use|extern\s+crate)\s+([^;]+);',clean): facts['flags'].append(['RUST_IMPORT_UNRESOLVED',line_at(m.start()),m[1].strip()])
        if re.search(r'#\s*\[|\b(?:include|include_str|include_bytes)\s*!',clean): facts['flags'].append(['RUST_MACROS_OR_ATTRIBUTES_UNEVALUATED',0,'attributes or include macros'])
        facts['entry']=bool(re.search(r'\bfn\s+main\s*\(',clean))
    elif lang in ('java','csharp'):
        pattern=r'\bimport\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;' if lang=='java' else r'\busing\s+(?:static\s+)?([\w.]+)\s*;'
        for m in re.finditer(pattern,clean): facts['imports'].append({'module':m[1],'line':line_at(m.start())})
        pkg=re.search(r'\b(?:package|namespace)\s+([\w.]+)\s*[;{]',clean)
        facts['namespace']=pkg[1] if pkg else ''
        for m in re.finditer(r'\b(class|interface|enum|record|struct)\s+([A-Za-z_]\w*)',clean): facts['symbols'].append({'name':m[2],'line':line_at(m.start()),'declaration':m[1]})
        facts['entry']=bool(re.search(r'\bstatic\s+(?:void|int)\s+'+('main' if lang=='java' else 'Main')+r'\s*\(',clean))
    return facts


class ParseCache:
    """Bounded in-process content-addressed cache; resolutions are always rebuilt.
    No unsafe on-disk deserialization or reuse of stale path-specific bindings."""
    def __init__(self,max_bytes=32*1024*1024):
        if max_bytes<0: raise ValueError('negative cache budget')
        self.max_bytes=max_bytes; self.size=0; self.values=OrderedDict(); self.hits=0; self.misses=0
    def parse(self,lang,data):
        key=(lang,hashlib.sha256(data).hexdigest())
        if key in self.values:
            self.hits+=1; self.values.move_to_end(key); return self.values[key][0]
        self.misses+=1
        facts=python_facts(data) if lang=='python' else lexical_facts(lang,data)
        self._remember(key,facts,len(data))
        return facts
    def _remember(self,key,facts,input_size):
        # Approximate serialized size plus input charge, not a hard RSS cap.
        import json
        size=input_size+len(json.dumps(facts,ensure_ascii=True))*4+512
        if size<=self.max_bytes:
            while self.size+size>self.max_bytes:
                _,(_,cost)=self.values.popitem(last=False); self.size-=cost
            self.values[key]=(facts,size); self.size+=size


def module_names(path):
    parts=list(P(path).with_suffix('').parts)
    if parts[-1]=='__init__': parts.pop()
    if not parts: return []
    # Only conventional repo root and src roots; not arbitrary suffix guessing.
    candidates=[parts]
    if parts[0]=='src': candidates.append(parts[1:])
    return ['.'.join(x) for x in candidates if x and all(p.isidentifier() for p in x)]


def resolve(graph, facts):
    nodes=graph.nodes; files={v['path']:k for k,v in nodes.items() if v['kind']=='file'}
    from .python_bindings import project_names, imported_modules, attach
    identities,py=project_names(graph,facts); managed=defaultdict(set)
    # Cargo targets declare crate roots even when they are not named lib.rs or
    # main.rs. A crate root resolves `mod x;` relative to its own directory.
    rust_roots={e.target for e in graph.edges if e.kind in ('source','source-candidate')
                and nodes[e.source]['kind']=='target' and nodes[e.source].get('language')=='rust'}
    for f,info in facts.items():
        v=nodes[f]; lang=v['language']; path=v['path']
        if lang in ('java','csharp'):
            for s in info['symbols']: managed[(lang,'.'.join(filter(None,[info.get('namespace'),s['name']])) )].add(f)
    for f,info in sorted(facts.items()):
        v=nodes[f]; lang=v['language']; path=v['path']; base=P(path).parent
        v['parse_status']=info['parser']; v['entry_candidate']=info['entry']
        root,names=identities.get(f,('.',[]))
        symbol_occurrences=defaultdict(int)
        for s in info['symbols']:
            prefix=names[-1] if names else info.get('namespace','')
            sid=f'symbol:{path}:{s["line"]}:{s["name"]}'
            symbol_occurrences[sid]+=1
            if symbol_occurrences[sid]>1: sid+=f':occurrence:{symbol_occurrences[sid]}'
            graph.node(sid,'symbol',qualified_name='.'.join(filter(None,[prefix,s['name']])),**s,binding='declaration-candidate')
            graph.edge(f,sid,'declares-symbol')
        if info['calls']: v['call_candidates']=info['calls']
        if info['imports']: v['import_evidence']=info['imports']
        for code,line,detail in info['flags']: graph.diag(f,code,f'{line}: {detail}')
        for imp in info['imports']:
            name=imp['module']; found=set(); std=False; kind='imports'; evidence=str(imp['line'])
            if lang=='python':
                candidates=imported_modules(graph,f,imp,identities,py)
                for mod in candidates:
                    found.update(py.get((root,mod),()))
                    if imp['name'] and imp['name']!='*': found.update(py.get((root,mod+'.'+imp['name']),()))
                    components=mod.split('.')
                    for i in range(1,len(components)):
                        for parent in py.get((root,'.'.join(components[:i])),()):
                            if P(nodes[parent]['path']).name=='__init__.py': graph.edge(f,parent,'imports','package initializer candidate')
                std=not imp['level'] and name.split('.')[0] in sys.stdlib_module_names
                if imp['name']=='*': graph.diag(f,'STAR_IMPORT_UNRESOLVED',name)
            elif lang in ('c','cpp','c-header','cpp-header'):
                kind='includes'
                if imp['quoted']:
                    import posixpath
                    candidate=posixpath.normpath(str(base/name)); found={files[candidate]} if candidate in files else set()
            elif lang=='rust':
                # Rust module location differs between crate roots, mod.rs and foo.rs.
                root=base if f in rust_roots or P(path).name in ('lib.rs','main.rs','mod.rs') else base/P(path).stem
                for q in (root/(name+'.rs'),root/name/'mod.rs'):
                    if str(q) in files: found.add(files[str(q)])
                kind='module'
            else: found.update(managed.get((lang,name),()))
            if found:
                for dst in sorted(found): graph.edge(f,dst,kind,evidence)
                if len(found)>1 or (std and found): graph.diag(f,'IMPORT_AMBIGUOUS',repr(imp))
            else:
                # No guess that the import name equals a distribution name.
                key=hashlib.sha256(f'{lang}\0{name}\0{imp.get("level",0)}'.encode()).hexdigest()
                dep='import:'+key; graph.node(dep,'external-reference',language=lang,name=name,classification='stdlib-candidate' if std else 'unresolved')
                graph.edge(f,dep,kind,evidence)
                graph.diag(f,'STDLIB_BINDING_UNVERIFIED' if std else 'IMPORT_UNRESOLVED',repr(imp))
        if lang!='python': graph.diag(f,'COMPILER_BINDINGS_REQUIRED','lexical evidence only')
        else: graph.diag(f,'PYTHON_BINDINGS_UNRESOLVED','runtime imports, scopes, calls and type bindings not proven')

    attach(graph,facts,identities,py)
