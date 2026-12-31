"""Source evidence extraction. Python uses CPython's AST; other evidence is lexical
and deliberately never promoted to compiler-resolved symbols."""
import ast
import hashlib
import posixpath
import re
import sys
import tokenize
from bisect import bisect_right
from collections import OrderedDict, defaultdict
from io import BytesIO
from pathlib import PurePosixPath as P

_DYNAMIC_CALL_NAMES = frozenset((
    '__import__', 'import_module', 'exec', 'eval', 'getattr', 'setattr', 'CDLL', 'PyDLL', 'dlopen'
))
_DEF_NODES = frozenset((ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
_FN_DEF_NODES = frozenset((ast.FunctionDef, ast.AsyncFunctionDef))
_NON_BODY_COMP = frozenset((ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
_UNSAFE_BUILTINS = frozenset(('exec', 'eval', 'globals', 'locals', 'vars', 'setattr', 'delattr', '__import__'))
_STORE_DEL = (ast.Store, ast.Del)
_LEAF_AST = frozenset((
    ast.Constant, ast.Name, ast.Global, ast.Nonlocal, ast.Pass, ast.Break,
    ast.Continue, ast.Import, ast.ImportFrom, ast.alias,
))
_AST_LOAD = ast.Load
_AST_CONST = ast.Constant
_AST_NAME = ast.Name
_NON_CHILD_FIELDS = frozenset((
    'ctx', 'op', 'ops', 'id', 'attr', 'name', 'asname', 'module', 'level',
    'is_async', 'conversion', 'kind', 'type_comment', 'simple', 'rest',
))
_CHILD_FIELDS_CACHE = {}


def _child_fields(cls):
    fields = _CHILD_FIELDS_CACHE.get(cls)
    if fields is None:
        if cls in _LEAF_AST:
            fields = ()
        else:
            fields = tuple(f for f in reversed(cls._fields) if f not in _NON_CHILD_FIELDS)
        _CHILD_FIELDS_CACHE[cls] = fields
    return fields


def dotted(node):
    cls = type(node)
    if cls is ast.Name:
        return node.id
    if cls is ast.Attribute:
        val = node.value
        if type(val) is ast.Name:
            return f'{val.id}.{node.attr}'
        parts = [node.attr]
        node = val
        while type(node) is ast.Attribute:
            parts.append(node.attr)
            node = node.value
        if type(node) is ast.Name:
            parts.append(node.id)
            parts.reverse()
            return '.'.join(parts)
    return None


def _decode_python(data):
    # Fast path for standard UTF-8 Python files without PEP 263 coding cookies.
    if not data.startswith(b'\xef\xbb\xbf'):
        nl1 = data.find(b'\n')
        head_end = data.find(b'\n', nl1 + 1) if nl1 != -1 else len(data)
        head = data[:head_end] if head_end != -1 else data
        if b'coding' not in head:
            try:
                return data.decode('utf-8')
            except UnicodeDecodeError:
                pass
    encoding, _ = tokenize.detect_encoding(BytesIO(data).readline)
    return data.decode(encoding)


def _param_names(args):
    names = set()
    for group in (args.posonlyargs, args.args, args.kwonlyargs):
        for a in group:
            names.add(a.arg)
    if args.vararg is not None:
        names.add(args.vararg.arg)
    if args.kwarg is not None:
        names.add(args.kwarg.arg)
    return names


def python_facts(data):
    text = _decode_python(data)
    tree = ast.parse(text)
    imports = []
    symbols = []
    calls = []
    flags = []
    entry = False
    counts = defaultdict(int)
    unsafe = False
    # Per top-level function: (fn_name, fn_lineno, assigned_set, raw_calls_list)
    top_fns = []

    ast_cls = ast.AST
    list_cls = list
    def_nodes = _DEF_NODES
    fn_def_nodes = _FN_DEF_NODES
    non_body_comp = _NON_BODY_COMP
    leaf_ast = _LEAF_AST
    dyn_names = _DYNAMIC_CALL_NAMES
    unsafe_builtins = _UNSAFE_BUILTINS
    store_del = _STORE_DEL
    child_fields_cache = _CHILD_FIELDS_CACHE

    # Single combined pre-order AST walk collecting both python_facts and binding_facts.
    # State tuple: (node, scope, in_mod, in_comp, fn_idx, fn_in_comp)
    # fn_idx >= 0 means directly inside top-level function body (not nested def/class/lambda);
    # fn_in_comp == True means inside a comprehension inside top_fns[fn_idx] (only NamedExpr leaks).
    stack = [(stmt, '', True, False, -1, False) for stmt in reversed(tree.body)]
    while stack:
        node, scope, in_mod, in_comp, fn_idx, fn_in_comp = stack.pop()
        cls = type(node)

        if cls in def_nodes:
            name = node.name
            line = node.lineno
            child_scope = f'{scope}.{name}' if scope else name
            symbols.append({
                'name': child_scope, 'line': line, 'declaration': cls.__name__,
                'visibility': 'convention-private' if name.startswith('_') else 'public-candidate',
            })
            if in_mod:
                counts[name] += 1
            elif fn_idx >= 0 and not fn_in_comp:
                top_fns[fn_idx][2].add(name)

            new_fn_idx = -1
            if in_mod and cls in fn_def_nodes and not scope:
                new_fn_idx = len(top_fns)
                top_fns.append((name, line, _param_names(node.args), []))

            fields = child_fields_cache.get(cls)
            if fields is None:
                fields = _child_fields(cls)
            d = node.__dict__
            for fname in fields:
                val = d.get(fname)
                if fname == 'body':
                    if val:
                        for item in reversed(val):
                            if isinstance(item, ast_cls):
                                stack.append((item, child_scope, False, in_comp, new_fn_idx, False))
                elif type(val) is list_cls:
                    for item in reversed(val):
                        if isinstance(item, ast_cls):
                            stack.append((item, child_scope, in_mod, in_comp, fn_idx, fn_in_comp))
                elif isinstance(val, ast_cls):
                    stack.append((val, child_scope, in_mod, in_comp, fn_idx, fn_in_comp))
            continue

        if cls is ast.Call:
            cname = dotted(node.func)
            line = node.lineno
            calls.append({'name': cname, 'line': line, 'scope': scope})
            if cname is None or cname.rsplit('.', 1)[-1] in dyn_names:
                flags.append(['DYNAMIC_BEHAVIOR_CANDIDATE', line, cname or '<expression>'])
            if cname in unsafe_builtins:
                unsafe = True
            if fn_idx >= 0 and not fn_in_comp and cname:
                top_fns[fn_idx][3].append((cname, line, node.col_offset))
        elif cls is ast.Name:
            if type(node.ctx) in store_del:
                if in_mod:
                    counts[node.id] += 1
                elif fn_idx >= 0 and not fn_in_comp:
                    top_fns[fn_idx][2].add(node.id)
            continue
        elif cls is ast.Attribute:
            if type(node.ctx) in store_del:
                aname = dotted(node)
                if aname:
                    counts[aname.partition('.')[0]] += 1
            val = node.value
            if type(val) not in leaf_ast or type(val) is ast.Name:
                if type(val) is not ast.Name:
                    stack.append((val, scope, in_mod, in_comp, fn_idx, fn_in_comp))
            continue
        elif cls is ast.Subscript:
            if type(node.ctx) in store_del:
                sname = dotted(node.value)
                if sname:
                    counts[sname.partition('.')[0]] += 1
        elif cls is ast.Import:
            line = node.lineno
            for a in node.names:
                an = a.name
                imports.append({'module': an, 'level': 0, 'name': None, 'alias': a.asname, 'line': line, 'scope': scope})
                if in_mod:
                    if an == '*':
                        unsafe = True
                    else:
                        counts[a.asname or an.partition('.')[0]] += 1
                elif fn_idx >= 0 and not fn_in_comp and an != '*':
                    top_fns[fn_idx][2].add(a.asname or an.partition('.')[0])
            continue
        elif cls is ast.ImportFrom:
            line = node.lineno
            mod = node.module or ''
            lvl = node.level
            for a in node.names:
                an = a.name
                imports.append({'module': mod, 'level': lvl, 'name': an, 'alias': a.asname, 'line': line, 'scope': scope})
                if in_mod:
                    if an == '*':
                        unsafe = True
                    else:
                        counts[a.asname or an] += 1
                elif fn_idx >= 0 and not fn_in_comp and an != '*':
                    top_fns[fn_idx][2].add(a.asname or an)
            continue
        elif cls is ast.Global:
            for gname in node.names:
                counts[gname] += 1
            continue
        elif cls is ast.NamedExpr:
            if in_comp and not unsafe:
                unsafe = True
            if fn_idx >= 0 and type(node.target) is ast.Name:
                top_fns[fn_idx][2].add(node.target.id)
        elif cls is ast.If and not scope:
            test = node.test
            if type(test) is ast.Compare and len(test.ops) == 1 and type(test.ops[0]) is ast.Eq:
                a, b = test.left, test.comparators[0]
                if ((type(a) is ast.Name and a.id == '__name__' and type(b) is ast.Constant and b.value == '__main__')
                        or (type(b) is ast.Name and b.id == '__name__' and type(a) is ast.Constant and a.value == '__main__')):
                    entry = True
        elif cls is ast.ExceptHandler or cls is ast.MatchAs or cls is ast.MatchStar:
            if node.name:
                if in_mod:
                    counts[node.name] += 1
                elif fn_idx >= 0 and not fn_in_comp:
                    top_fns[fn_idx][2].add(node.name)
        elif cls is ast.MatchMapping:
            if node.rest:
                if in_mod:
                    counts[node.rest] += 1
                elif fn_idx >= 0 and not fn_in_comp:
                    top_fns[fn_idx][2].add(node.rest)
        elif cls in leaf_ast:
            continue

        if cls in non_body_comp:
            child_in_mod = False if in_mod else in_mod
            child_in_comp = True if in_mod else in_comp
            if fn_idx >= 0:
                child_fn_idx = -1 if cls is ast.Lambda else fn_idx
                child_fn_in_comp = False if cls is ast.Lambda else True
            else:
                child_fn_idx = -1
                child_fn_in_comp = False
        else:
            child_in_mod = in_mod
            child_in_comp = in_comp
            child_fn_idx = fn_idx
            child_fn_in_comp = fn_in_comp

        fields = child_fields_cache.get(cls)
        if fields is None:
            fields = _child_fields(cls)
        if fields:
            d = node.__dict__
            ast_const = _AST_CONST
            ast_name = _AST_NAME
            ast_load = _AST_LOAD
            for fname in fields:
                val = d.get(fname)
                if val is None:
                    continue
                if type(val) is list_cls:
                    for item in reversed(val):
                        icls = type(item)
                        if icls is ast_const or (icls is ast_name and type(item.ctx) is ast_load):
                            continue
                        if isinstance(item, ast_cls):
                            stack.append((item, scope, child_in_mod, child_in_comp, child_fn_idx, child_fn_in_comp))
                else:
                    vcls = type(val)
                    if vcls is ast_const or (vcls is ast_name and type(val.ctx) is ast_load):
                        continue
                    if isinstance(val, ast_cls):
                        stack.append((val, scope, child_in_mod, child_in_comp, child_fn_idx, child_fn_in_comp))

    direct = {}
    if not unsafe:
        for n in tree.body:
            ncls = type(n)
            if ncls in fn_def_nodes and not n.decorator_list and counts[n.name] == 1:
                direct[n.name] = {'kind': 'function', 'line': n.lineno}
            elif ncls is ast.Import:
                for a in n.names:
                    alias = a.asname or a.name.partition('.')[0]
                    if counts[alias] != 1 or a.name == '*':
                        continue
                    direct[alias] = {'kind': 'module', 'module': a.name if a.asname else a.name.partition('.')[0], 'level': 0}
            elif ncls is ast.ImportFrom:
                for a in n.names:
                    alias = a.asname or a.name
                    if counts[alias] != 1 or a.name == '*':
                        continue
                    direct[alias] = {'kind': 'from', 'module': n.module or '', 'level': n.level, 'name': a.name}

    global_calls = []
    if direct:
        for fn_name, fn_line, assigned, fn_raw_calls in top_fns:
            for cname, cline, ccol in fn_raw_calls:
                base = cname.partition('.')[0]
                if base in direct and base not in assigned:
                    global_calls.append({
                        'name': cname, 'line': cline, 'column': ccol,
                        'caller': fn_name, 'caller_line': fn_line,
                    })

    return {
        'imports': imports, 'symbols': symbols, 'calls': calls, 'flags': flags,
        'entry': entry, 'parser': 'python-ast',
        'binding_facts': {'bindings': direct, 'global_calls': global_calls},
    }


_NON_NL_RE = re.compile(r'[^\n]')
_C_INC_RE = re.compile(r'\s*#\s*include\s*([<"])([^>"\n]+)[>"]')
_C_INC_ANY_RE = re.compile(r'\s*#\s*include\b')
_C_PP_RE = re.compile(r'\s*#\s*(if|ifdef|ifndef|elif|else|endif|define|undef|pragma)\b')
_C_MAIN_RE = re.compile(r'\b(?:int|void)\s+main\s*\(')
_RS_MOD_RE = re.compile(r'\bmod\s+([A-Za-z_]\w*)\s*;')
_RS_USE_RE = re.compile(r'\b(?:use|extern\s+crate)\s+([^;]+);')
_RS_MAC_RE = re.compile(r'#\s*\[|\b(?:include|include_str|include_bytes)\s*!')
_RS_MAIN_RE = re.compile(r'\bfn\s+main\s*\(')
_JAVA_IMP_RE = re.compile(r'\bimport\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;')
_CS_IMP_RE = re.compile(r'\busing\s+(?:static\s+)?([\w.]+)\s*;')
_PKG_NS_RE = re.compile(r'\b(?:package|namespace)\s+([\w.]+)\s*[;{]')
_TYPE_DECL_RE = re.compile(r'\b(class|interface|enum|record|struct)\s+([A-Za-z_]\w*)')
_JAVA_MAIN_RE = re.compile(r'\bstatic\s+(?:void|int)\s+main\s*\(')
_CS_MAIN_RE = re.compile(r'\bstatic\s+(?:void|int)\s+Main\s*\(')
_LEXER_CACHE = {}
_TOK_CLASS_CACHE = {}


def _cached_lexer(name):
    lexer = _LEXER_CACHE.get(name)
    if lexer is None:
        from pygments.lexers import get_lexer_by_name
        lexer = get_lexer_by_name(name, stripnl=False, ensurenl=False)
        _LEXER_CACHE[name] = lexer
    return lexer


# Comments, literals and directives of Java and C/C++, as Pygments delimits them. Pygments tries
# many rules at every token; these jump from one masked span to the next. What they do not cover
# is ``odd``, and then Pygments reads the file.
_JAVA_MASK_RE = re.compile(r"""
    //[^\n]*(?=\n) | /\*.*?\*/
  | \"{3}\n(?:[^\\"]++|\\[\\"]?+|"(?!""))*+\"{3}
  | "(?:[^\\"]++|\\[\\"]?+)*+"
  | '\\.' | '[^\\]' | '\\u[0-9a-fA-F]{4}'
  # After these words Pygments waits for a name, and reads quotes and comments before it differently.
  | (?P<odd>["']|/[/*]|(?<![\w$.])(?:class|interface|module|record|var|package|import)\b(?!\s+[^\W\d]))
""", re.VERBOSE | re.DOTALL)
_C_MASK_RE = re.compile(r"""
    ^[^\S\n]*\#[^\S\n]*include[^\S\n]*(?:"[^"\n]+"|<[^>\n]+>)[^\n]*(?<!\\)$
  | ^[^\S\n]*\#(?![^\S\n]*(?:include|if\s+0))(?:[^/\n\\]++|\\\n?+|/\*.*?\*/|/(?![/*]))*+(?://[^\n]*(?=\n)|$)
  | //(?:[^\n]|(?<=\\)\n)*(?=\n) | /\*.*?\*/
  | (?<![\w$])(?:[LuU]|u8)?"(?:[^\\"\n]++|\\.)*+"
  | (?<![\w$])(?:[LuU]|u8)?'(?:\\.|\\[0-7]{1,3}|\\x[a-fA-F0-9]{1,2}|[^\\'\n])'
  | (?P<odd>["'#]|/[/*]|/\\\n)
""", re.VERBOSE | re.DOTALL | re.MULTILINE)


def _blank(text):
    return _NON_NL_RE.sub(' ', text) if '\n' in text else ' ' * len(text)


def _fast_mask(lang, text):
    """The masked text and the offset of each directive, or None if Pygments has to decide."""
    java = lang == 'java'
    parts, directives, last = [], [], 0
    for m in (_JAVA_MASK_RE if java else _C_MASK_RE).finditer(text):
        if m['odd']:
            return None
        value = m[0]
        if not java and value.lstrip()[0] == '#':
            if re.search(r'\n\s*#', value):   # a directive's own continuation line looks like one
                return None
            directives.append(m.start())
        parts += text[last:m.start()], _blank(value)
        last = m.end()
    return ''.join((*parts, text[last:])), directives


def _pygments_mask(lexer, text):
    """The same for any language Pygments knows."""
    from pygments import lex
    from pygments.token import Comment, String
    parts, directives, offset = [], [], 0
    tok_cache = _TOK_CLASS_CACHE
    for tok, val in lex(text, _cached_lexer(lexer)):
        cls = tok_cache.get(tok)
        if cls is None:
            is_preproc = tok in Comment.Preproc or tok in Comment.PreprocFile
            is_masked = is_preproc or tok in Comment or tok in String
            cls = 2 if is_preproc else (1 if is_masked else 0)
            tok_cache[tok] = cls
        if cls == 2:
            directives.append(offset)
        parts.append(_blank(val) if cls else val)
        offset += len(val)
    return ''.join(parts), directives


def lexical_facts(lang, data):
    text = data.decode('utf-8-sig')
    if '\r' in text:
        text = text.replace('\r\n', '\n').replace('\r', '\n')
    lexer = {'c-header': 'c', 'cpp-header': 'cpp', 'csharp': 'csharp'}.get(lang, lang)
    facts = {'parser': 'lexical-candidate', 'imports': [], 'symbols': [], 'calls': [], 'flags': [], 'entry': False}
    starts = [0]
    pos = text.find('\n')
    while pos != -1:
        starts.append(pos + 1)
        pos = text.find('\n', pos + 1)

    def line_at(pos):
        return bisect_right(starts, pos)

    masked = _fast_mask(lang, text) if lexer in ('java', 'c', 'cpp') else None
    clean, directives = masked or _pygments_mask(lexer, text)
    if lang in ('c', 'cpp', 'c-header', 'cpp-header'):
        lines = {starts[line_at(off) - 1] for off in directives}
        for start in sorted(lines):
            end = text.find('\n', start)
            raw = text[start:] if end < 0 else text[start:end]
            number = line_at(start)
            m = _C_INC_RE.match(raw)
            if m:
                facts['imports'].append({'module': m[2], 'quoted': m[1] == '"', 'line': number})
            elif _C_INC_ANY_RE.match(raw):
                facts['flags'].append(['MACRO_INCLUDE_UNRESOLVED', number, raw.strip()])
            if _C_PP_RE.match(raw):
                facts['flags'].append(['PREPROCESSOR_UNEVALUATED', number, raw.strip()])
        facts['entry'] = bool(_C_MAIN_RE.search(clean))
    elif lang == 'rust':
        for m in _RS_MOD_RE.finditer(clean):
            facts['imports'].append({'module': m[1], 'line': line_at(m.start())})
        for m in _RS_USE_RE.finditer(clean):
            facts['flags'].append(['RUST_IMPORT_UNRESOLVED', line_at(m.start()), m[1].strip()])
        if _RS_MAC_RE.search(clean):
            facts['flags'].append(['RUST_MACROS_OR_ATTRIBUTES_UNEVALUATED', 0, 'attributes or include macros'])
        facts['entry'] = bool(_RS_MAIN_RE.search(clean))
    elif lang in ('java', 'csharp'):
        imp_re = _JAVA_IMP_RE if lang == 'java' else _CS_IMP_RE
        for m in imp_re.finditer(clean):
            facts['imports'].append({'module': m[1], 'line': line_at(m.start())})
        pkg = _PKG_NS_RE.search(clean)
        facts['namespace'] = pkg[1] if pkg else ''
        for m in _TYPE_DECL_RE.finditer(clean):
            facts['symbols'].append({'name': m[2], 'line': line_at(m.start()), 'declaration': m[1]})
        facts['entry'] = bool((_JAVA_MAIN_RE if lang == 'java' else _CS_MAIN_RE).search(clean))
    return facts


def _estimate_size(value):
    """Fast O(1) memory charge estimate for ParseCache entries."""
    if type(value) is dict and 'imports' in value:
        bf = value.get('binding_facts')
        b_size = (len(bf.get('bindings', ())) * 192 + len(bf.get('global_calls', ())) * 224) if bf else 0
        return (
            len(value.get('imports', ())) * 256
            + len(value.get('symbols', ())) * 224
            + len(value.get('calls', ())) * 192
            + len(value.get('flags', ())) * 160
            + b_size
            + 512
        )
    return 512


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
        # Approximate in-memory charge plus input charge, without JSON serialization.
        size=input_size+_estimate_size(facts)+512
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
    from .python_bindings import attach, imported_modules, project_names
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
