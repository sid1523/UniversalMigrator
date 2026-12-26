"""Bounded six-language source inventory. Lexical candidates are not semantic bindings."""
import argparse
import ast
import builtins
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from adapter_catalogs import c, cpp, rust

EXTENSIONS = {'.c':'c','.h':'c','.cc':'cpp','.cpp':'cpp','.cxx':'cpp','.hpp':'cpp','.hh':'cpp','.hxx':'cpp','.rs':'rust','.java':'java','.cs':'csharp','.py':'python'}
LEXERS = {'c':'c','cpp':'cpp','rust':'rust','java':'java','csharp':'csharp'}
CATALOGS = {m.LANGUAGE:m.OPERATIONS for m in (c,cpp,rust)}
SYMBOLS = {lang:defaultdict(list) for lang in CATALOGS}
for lang, operations in CATALOGS.items():
    for operation, rule in operations.items():
        for symbol in rule['symbols']:
            SYMBOLS[lang][symbol].append(operation)


def candidates(language, symbol):
    exact = SYMBOLS.get(language, {}).get(symbol, [])
    return [{'operation': op, 'available_target_catalogs': sorted(l for l, rules in CATALOGS.items() if op in rules),
             'requirements': CATALOGS[language][op]['requirements'], 'emission_authorized': False} for op in sorted(exact)]


def python_scan(text):
    tree = ast.parse(text)
    features, calls = Counter(type(n).__name__ for n in ast.walk(tree)), Counter()
    def name(n):
        if isinstance(n,ast.Name): return n.id
        if isinstance(n,ast.Attribute):
            parent = name(n.value)
            return parent + '.' + n.attr if parent else None
        return None
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for alias in n.names: features['import:' + alias.name] += 1
        elif isinstance(n, ast.ImportFrom):
            features['import:' + '.' * n.level + (n.module or '')] += 1
        if isinstance(n, ast.Call):
            symbol = name(n.func) or '<dynamic>'
            calls[symbol] += 1
            if isinstance(n.func, ast.Name) and callable(getattr(builtins, symbol, None)):
                features['builtin_candidate:' + symbol] += 1
    for feature, count in list(features.items()):
        if feature.startswith('import:'):
            module = feature.removeprefix('import:').split('.')[0]
            if module in sys.stdlib_module_names:
                features['stdlib_import:' + module] += count
    return features, calls, 'python_ast_unresolved'


CALL = re.compile(r'(?<![\w.])([A-Za-z_][\w]*(?:(?:\s*::\s*|\s*\.\s*|\s*->\s*)[A-Za-z_][\w]*)*)\s*(!\s*)?\(')
NONCALLS = {'if','else','for','while','switch','catch','return','sizeof','alignof','typeof','match','loop','with','using','lock','synchronized','assert','do','fn','foreach'}
FEATURES = {'pointer':'->','scope':'::','array':'[','generic_candidate':'<','lambda':'=>','preprocessor':'#','exception':'throw','async':'async','await':'await','unsafe':'unsafe','allocation':'new','trait':'trait','template':'template','attribute_candidate':'@','interpolation_candidate':'$'}
NATIVE_IMPORT = {
    'java': re.compile(r'(?m)^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;'),
    'csharp': re.compile(r'(?m)^\s*(?:global\s+)?using\s+(?:static\s+)?([\w.]+)\s*;'),
    'rust': re.compile(r'(?m)^\s*(?:pub\s+)?(?:use|extern\s+crate)\s+(\w+)'),
}
DATA_STRUCTURES = {
    'cpp': re.compile(r'\bstd\s*::\s*(vector|array|map|unordered_map|set|unordered_set|string|unique_ptr|shared_ptr)\b'),
    'java': re.compile(r'\b(ArrayList|List|Map|HashMap|Set|HashSet|ArrayDeque|StringBuilder|Optional)\s*(?=<|\[)'),
    'csharp': re.compile(r'\b(List|IList|Dictionary|IDictionary|HashSet|Queue|IEnumerable|Span|Memory)\s*(?=<|\[)'),
    'rust': re.compile(r'\b(Vec|HashMap|HashSet|BTreeMap|VecDeque|Box|Option|Result|String)\s*(?=<|::)'),
}
_WS_RE = re.compile(r'\s+')
_LEXER_CACHE = {}
_ALPHA_FEATURES = None
_ALPHA_FEATURE_RE = None
_PLAIN_FEATURES = None


def _get_lexer(language):
    lexer = _LEXER_CACHE.get(language)
    if lexer is None:
        from pygments.lexers import get_lexer_by_name
        lexer = get_lexer_by_name(LEXERS[language], stripnl=False)
        _LEXER_CACHE[language] = lexer
    return lexer


def _feature_matchers():
    global _ALPHA_FEATURES, _ALPHA_FEATURE_RE, _PLAIN_FEATURES
    if _ALPHA_FEATURES is None:
        alpha = {v: k for k, v in FEATURES.items() if v.isalpha()}
        _ALPHA_FEATURES = alpha
        _ALPHA_FEATURE_RE = re.compile(r'\b(?:' + '|'.join(re.escape(v) for v in alpha) + r')\b') if alpha else None
        _PLAIN_FEATURES = [(k, v) for k, v in FEATURES.items() if not v.isalpha()]
    return _ALPHA_FEATURES, _ALPHA_FEATURE_RE, _PLAIN_FEATURES


def lexical_scan(language, text):
    from pygments import lex
    from pygments.token import Comment, Error, String
    parts, features = [], Counter()
    for token, value in lex(text, _get_lexer(language)):
        if token in String: features['string_token'] += 1
        if token in Comment.Preproc: features['preprocessor_token'] += 1
        if language in ('c', 'cpp') and token in Comment.PreprocFile:
            features['include:' + value] += 1
        if token in Error: features['lexer_error'] += 1
        parts.append(' ' * len(value) if token in Comment or token in String else value)
    clean = ''.join(parts)
    if language in NATIVE_IMPORT:
        for module in NATIVE_IMPORT[language].findall(clean):
            features['import:' + module] += 1
    if language in DATA_STRUCTURES:
        for structure in DATA_STRUCTURES[language].findall(clean):
            features['type_candidate:' + structure] += 1
    alpha_map, alpha_re, plain_items = _feature_matchers()
    if alpha_re is not None:
        for tok in alpha_re.findall(clean):
            features[alpha_map[tok]] += 1
    for k, v in plain_items:
        count = clean.count(v)
        if count:
            features[k] += count
    calls = Counter()
    # Rust turbofish arguments may be nested; blank them without losing the path.
    if language=='rust' and '::<' in clean:
        chars=list(clean); i=0
        while i<len(clean)-2:
            if clean[i:i+3]=='::<':
                j=i+3; depth=1
                while j<len(clean) and depth:
                    if clean[j]=='<': depth+=1
                    elif clean[j]=='>': depth-=1
                    j+=1
                if not depth:
                    chars[i:j]=' '*(j-i); i=j; continue
            i+=1
        clean=''.join(chars)
    for match in CALL.finditer(clean):
        symbol = _WS_RE.sub('', match[1])
        if symbol not in NONCALLS:
            calls[symbol + ('!' if match[2] else '')] += 1
    return features, calls, 'lexical_candidates_including_declarations'


def scan_file(path, language, *, semantic=False):
    return scan_bytes(path.read_bytes(), language, semantic_path=path if semantic else None)


def scan_bytes(data, language, *, semantic_path=None):
    if language=='python':
        import io
        import tokenize
        encoding,_=tokenize.detect_encoding(io.BytesIO(data).readline)
        text=data.decode(encoding,errors='strict')
    else:
        text=data.decode('utf-8',errors='strict')
    call_groups=None
    if language == 'python':
        features,calls,mode = python_scan(text)
    elif semantic_path is not None and language in ('c','cpp'):
        from compiler_pipeline.api_inventory import inventory
        result = inventory(semantic_path,language,trusted=True)
        if result['status'] != 'COMPILER_AST_INVENTORY':
            features,calls,mode = lexical_scan(language,text)
            mode = 'compiler_rejected_lexical_candidates'
        else:
            features = Counter(result['features'])
            calls = Counter(r['symbol'] or '<unresolved>' for r in result['calls'])
            call_groups=Counter((r['binding'],r['symbol'] or '<unresolved>') for r in result['calls'])
            mode = 'clang_ast_inventory'
    else:
        features,calls,mode = lexical_scan(language,text)
    return {'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'language':language,'mode':mode,
            'features':dict(features),'calls':dict(calls),'call_groups':[{'binding':b,'symbol':k,'count':v} for (b,k),v in sorted(call_groups.items())] if call_groups is not None else None}


def scan_entries(entries, *, semantic=False, max_files=10000, max_bytes=512000):
    totals, features, modes = Counter(), Counter(), Counter()
    sources, failures = [], []
    repos = defaultdict(set)
    mode_origins=defaultdict(set)
    file_presence=Counter(); origin_presence=defaultdict(set); examples=defaultdict(list)
    attempted = 0
    from itertools import islice
    def bounded_entries():
        iterator=iter(islice(entries,max_files))
        while True:
            try: entry=next(iterator)
            except StopIteration: return
            except (OSError,ValueError,RuntimeError,zipfile.BadZipFile) as error:
                failures.append({'origin':None,'path':None,'reason':str(error)[:300],'scope':'entry_source'}); return
            yield entry
    for origin, path, relative in bounded_entries():
        attempted += 1
        in_memory = isinstance(path, bytes)
        suffix = Path(relative).suffix if in_memory else path.suffix
        language = EXTENSIONS.get(suffix.lower())
        if not language: continue
        try:
            if in_memory:
                if semantic or len(path) > max_bytes:
                    raise ValueError('in-memory source requires a bounded non-semantic scan')
                row = scan_bytes(path, language)
            else:
                from universal_migrator.io import is_linked
                if is_linked(path.lstat()) or not path.is_file() or path.stat().st_size > max_bytes:
                    raise ValueError('symlink, missing file, or size limit')
                row = scan_file(path,language,semantic=semantic)
        except (OSError,ValueError,ImportError,SyntaxError,RuntimeError,RecursionError,LookupError,subprocess.TimeoutExpired) as error:
            failures.append({'origin':origin,'path':relative,'reason':str(error)[:300]}); continue
        repos[language].add(origin)
        modes[language,row['mode']] += 1
        mode_origins[language,row['mode']].add(origin)
        sources.append({'origin':origin,'path':relative,'sha256':row['sha256'],'bytes':row['bytes'],'language':language,'mode':row['mode']})
        for k,v in row['features'].items(): features[language,row['mode'],k] += v
        groups=row['call_groups'] if row['call_groups'] is not None else [{'binding':'unresolved_candidate','symbol':k,'count':v} for k,v in row['calls'].items()]
        for group in groups:
            binding,k,v=group['binding'],group['symbol'],group['count']
            key=(language,row['mode'],binding or 'unresolved_candidate',k); totals[key]+=v; file_presence[key]+=1; origin_presence[key].add(origin)
            if len(examples[key]) < 5:
                examples[key].append({'origin':origin,'path':relative,'count':v})
    ranked = []
    for (l, m, b, s), n in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0])):
        cands = candidates(l, s)
        ranked.append({
            'language': l, 'mode': m, 'symbol': s, 'binding': b, 'count': n,
            'file_presence': file_presence[l, m, b, s],
            'origin_presence': len(origin_presence[l, m, b, s]),
            'file_denominator': modes[l, m],
            'origin_denominator': len(mode_origins[l, m]),
            'catalog_candidates': cands,
            'coverage': 'catalog_candidate' if cands else 'no_exact_catalog_symbol',
            'examples': examples[l, m, b, s],
        })
    return {'schema':1,'attempted':attempted,'scanned':len(sources),'failed':len(failures),'files':sources,'failures':failures,
            'origins_by_language':{l:len(repos[l]) for l in sorted(set(EXTENSIONS.values()))},
            'scan_modes':[{'language':l,'mode':m,'files':n} for (l,m),n in sorted(modes.items())],
            'api_rank':ranked,'feature_rank':[{'language':l,'mode':m,'feature':s,'count':n,'support':'not_assessed'} for (l,m,s),n in sorted(features.items(),key=lambda kv:(-kv[1],kv[0]))],
            'limitations':['origins are supplied labels, not verified repositories','catalog candidates do not imply executable mapping','no exact catalog symbol does not prove unsupported; may be user code, overload or declaration','feature counts are inventory, not migration attempts','headers .h default to C; supply compile configuration for semantic accuracy']}


def directory_entries(roots):
    for root in sorted(map(Path,roots)):
        root = root.resolve()
        if not root.is_dir(): raise ValueError('missing or invalid scan root: '+str(root))
        def onerror(error): raise error
        from universal_migrator.io import is_linked
        for base, dirs, files in os.walk(root,followlinks=False,onerror=onerror):
            dirs[:] = sorted(d for d in dirs if d not in {'.git','node_modules','target','build','__pycache__','.venv'} and not is_linked((Path(base)/d).lstat()))
            for name in sorted(files):
                path = Path(base)/name
                if path.suffix.lower() in EXTENSIONS: yield str(root),path,path.relative_to(root).as_posix()


def installed_entries(limit_per_distribution=20):
    from importlib.metadata import distributions
    for dist in sorted(distributions(),key=lambda d:(d.metadata.get('Name','').lower(),d.version)):
        name = dist.metadata.get('Name','')+'=='+dist.version
        by_language = Counter()
        for p in sorted(dist.files or [],key=str):
            language = EXTENSIONS.get(p.suffix.lower())
            if language and by_language[language] < limit_per_distribution and not any(x=='..' for x in p.parts):
                by_language[language] += 1
                yield name,Path(dist.locate_file(p)),str(p)


def main(argv=None):
    p = argparse.ArgumentParser(prog='migrator.py corpus')
    p.add_argument('output',type=Path);p.add_argument('roots',nargs='*',type=Path)
    p.add_argument('--manifest',type=Path);p.add_argument('--cache',type=Path)
    p.add_argument('--installed',action='store_true');p.add_argument('--semantic',action='store_true')
    p.add_argument('--trusted',action='store_true');p.add_argument('--max-files',type=int,default=10000)
    a=p.parse_args(argv)
    if a.semantic and not a.trusted: p.error('--semantic requires --trusted')
    if not a.roots and not a.installed and not a.manifest: p.error('supply roots, --manifest or --installed')
    if bool(a.manifest)!=bool(a.cache): p.error('--manifest and --cache must be supplied together')
    if a.manifest and a.semantic: p.error('archive scanning is lexical/AST-only; unpack trusted build context for semantic scans')
    if a.max_files < 1: p.error('--max-files must be positive')
    from itertools import chain

    from compiler_pipeline.corpus_archives import archive_entries
    entries=chain(directory_entries(a.roots),installed_entries() if a.installed else (),archive_entries(a.manifest,a.cache) if a.manifest else ())
    try:
        report=scan_entries(entries,semantic=a.semantic,max_files=a.max_files)
    except (ValueError,OSError) as error:
        report={'status':'FAILED','error':str(error),'attempted':None,'scanned':None,'failed':None,'origins_by_language':{}}
    else:
        report['status']=('PARTIAL' if report['scanned'] else 'FAILED') if report['failed'] else 'SCANNED'
    with a.output.open('x') as f: json.dump(report,f,indent=2,sort_keys=True);f.write('\n')
    print(json.dumps({k:report[k] for k in ('attempted','scanned','failed','origins_by_language')}))
    return 0 if report['status']=='SCANNED' else 2
