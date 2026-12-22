"""Compiler-backed API inventory; never authorizes emission from a name match."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import os
import re

from compiler_pipeline.clang_audit import children, unwrap

FUNCTIONS = {'FunctionDecl', 'CXXMethodDecl', 'CXXConstructorDecl', 'CXXDestructorDecl', 'CXXConversionDecl'}
CALLS = {'CallExpr', 'CXXMemberCallExpr', 'CXXOperatorCallExpr', 'CUDAKernelCallExpr', 'UserDefinedLiteral', 'CXXConstructExpr', 'CXXTemporaryObjectExpr', 'CXXNewExpr', 'CXXDeleteExpr'}
SCOPES = {'NamespaceDecl', 'RecordDecl', 'CXXRecordDecl', 'ClassTemplateSpecializationDecl'}
BODIES = {'CompoundStmt', 'CXXTryStmt', 'CoroutineBodyStmt'}
OUTPUT_LIMIT = 32 * 1024 * 1024
_DEP_ENTRY_RE = re.compile(r'(?:\\[ #:\t\\]|[^\s])+')
_DEP_UNESCAPE_RE = re.compile(r'\\([ #:\t\\])')


def bounded_clang(command, *, cwd, timeout):
    if os.name == 'posix':
        import resource

        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE,(OUTPUT_LIMIT,OUTPUT_LIMIT))
            if sys.platform != 'darwin':  # macOS refuses this limit
                resource.setrlimit(resource.RLIMIT_AS,(1024*1024*1024,1024*1024*1024))

        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            run = subprocess.run(command,stdout=output,stderr=errors,timeout=timeout,cwd=cwd,preexec_fn=limits)
            if max(output.tell(),errors.tell()) >= OUTPUT_LIMIT:
                raise ValueError('Clang output budget exceeded')
            output.seek(0)
            errors.seek(0)
            return run.returncode, output.read(), errors.read(4000)

    with subprocess.Popen(command, stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=cwd) as process:
        def read(stream):
            output = stream.read(OUTPUT_LIMIT + 1)
            if len(output) > OUTPUT_LIMIT:
                process.kill()
                raise ValueError('Clang output budget exceeded')
            return output

        with ThreadPoolExecutor(max_workers=2) as readers:
            output = readers.submit(read,process.stdout)
            errors = readers.submit(read,process.stderr)
            try:
                status = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
            return status, output.result(), errors.result()[:4000]


def _dep_paths(depfile, root):
    from migration_io import read_bounded_bytes
    text = read_bounded_bytes(depfile, 1024 * 1024, error_cls=ValueError).decode('utf-8').replace('\r\n','\n').replace('\\\n',' ')
    prefix, sep, dependencies = text.partition(':')
    if prefix.strip() != 'inventory' or not sep:
        raise ValueError('invalid compiler dependency target')
    entries = _DEP_ENTRY_RE.findall(dependencies)
    names = [_DEP_UNESCAPE_RE.sub(r'\1', item).replace('$$', '$') for item in entries]
    return sorted({str((root / item).resolve()) for item in names})


def inventory(path, language, *, trusted=False, include_dirs=(), defines=(), timeout=30):
    if not trusted or language not in ('c', 'cpp'):
        raise ValueError('trusted C/C++ source required')
    from migration_io import read_bounded_bytes
    raw_path = Path(path)
    data = read_bounded_bytes(raw_path, 4 * 1024 * 1024, reject_links=True, error_cls=ValueError)
    path = raw_path.resolve()
    tool = shutil.which('clang' if language == 'c' else 'clang++')
    if not tool:
        raise ValueError('Clang unavailable')
    cmd = [tool, '-x', 'c' if language == 'c' else 'c++', '-std=c17' if language == 'c' else '-std=c++20']
    for d in include_dirs:
        cmd += ['-I', str(Path(d).resolve())]
    cmd += ['-D' + d for d in defines]
    cmd += ['-fsyntax-only', '-Xclang', '-ast-dump=json', str(path)]
    with tempfile.TemporaryDirectory() as scratch:
        depfile=Path(scratch)/'dependencies.d'
        actual_cmd=cmd[:-1]+['-MD','-MF',str(depfile),'-MT','inventory',cmd[-1]]
        status,output,errors=bounded_clang(actual_cmd,cwd=path.parent,timeout=timeout)
        if status:
            return {'status':'COMPILER_REJECTED','diagnostics':errors.decode(errors='replace'),'calls':[],'features':{}}
        ast=json.loads(output)
        if not depfile.is_file():
            raise ValueError('dependency inventory unavailable or oversized')
        paths=_dep_paths(depfile,path.parent)
        if not paths or str(path) not in paths or len(paths)>10000:
            raise ValueError('invalid dependency inventory')
        dependency_hashes={}; total_bytes=0
        for item in paths:
            source=Path(item)
            if not source.is_file(): raise ValueError('dependency unavailable: '+item)
            h=hashlib.sha256()
            with source.open('rb') as stream:
                for chunk in iter(lambda:stream.read(65536),b''):
                    total_bytes += len(chunk)
                    if total_bytes>128*1024*1024: raise ValueError('dependency byte budget exceeded')
                    h.update(chunk)
            dependency_hashes[item]=h.hexdigest()
    version=subprocess.run([tool,'--version'],capture_output=True,timeout=5,check=True).stdout.decode(errors='replace')[:4000]
    if read_bounded_bytes(path, 4 * 1024 * 1024, error_cls=ValueError) != data:
        raise ValueError('source changed')
    count=0; stack=[(ast,0)]
    while stack:
        node,depth=stack.pop(); count+=1
        if count>200000 or depth>200: raise ValueError('AST node/depth budget exceeded')
        stack.extend((c,depth+1) for c in children(node))
    declarations, definitions, initializers, contexts = {}, [], [], {}
    last_file = None

    def visit(n, scope=(), inherited=None, in_function=False):
        nonlocal last_file
        loc = n.get('loc', {})
        effective = loc.get('expansionLoc', loc)
        if 'file' in effective:
            last_file = Path(effective['file']).resolve()
        file = Path(effective['file']).resolve() if 'file' in effective else inherited or last_file
        kind, name = n.get('kind'), n.get('name')
        if kind in FUNCTIONS:
            semantic_scope=contexts.get(n.get('parentDeclContextId'),scope)
            previous=declarations.get(n.get('previousDecl'))
            qname = previous['symbol'] if previous else '::'.join((*semantic_scope, name or '<anonymous>'))
            mangled = n.get('mangledName')
            if language == 'c' and mangled == '_' + (name or ''):
                mangled = name  # Apple's linker prefix, not part of the C name
            rec = {'symbol': qname, 'signature': n.get('type', {}).get('qualType'), 'mangled': mangled, 'declaration_file': str(file) if file else None, 'builtin': any(c.get('kind') == 'BuiltinAttr' for c in children(n))}
            declarations[n.get('id')] = rec
            if file == path and not n.get('isImplicit') and 'includedFrom' not in effective and any(c.get('kind') in BODIES for c in children(n)):
                definitions.append((n, rec))
        if kind=='VarDecl' and not in_function and file==path and not n.get('isImplicit') and 'includedFrom' not in effective and children(n):
            initializers.append((n,{'symbol':'<initializer>::'+'::'.join((*scope,name or '<anonymous>')),'signature':None}))
        if kind in SCOPES and name and not n.get('isImplicit'):
            scope = (*scope, name)
            contexts[n.get('id')]=scope
        # AST JSON omits repeated file names; siblings use last explicit file, not an unrelated declaration's file.
        for c in children(n):
            visit(c, scope, file if kind != 'TranslationUnitDecl' else None, in_function or kind in FUNCTIONS)

    visit(ast)
    calls, features = [], Counter()
    from compiler_pipeline.corpus import candidates
    seen = set()
    def executable_walk(node):
        yield node
        for child in children(node):
            if child.get('kind') in FUNCTIONS or child.get('kind') in SCOPES: continue
            if node.get('kind')=='LambdaExpr' and child.get('kind') in BODIES: continue
            yield from executable_walk(child)
    for fn, rec in definitions+initializers:
        for body in (c for c in children(fn) if fn.get('kind')=='VarDecl' or c.get('kind') in BODIES):
            for n in executable_walk(body):
                kind = n.get('kind', '')
                if kind:
                    features[kind] += 1
                if kind not in CALLS:
                    continue
                loc = n.get('range', {}).get('begin', {})
                macro = 'expansionLoc' in loc or 'spellingLoc' in loc
                spelling=loc.get('spellingLoc',loc)
                loc = loc.get('expansionLoc', loc)
                # Multiple template instantiations may share coordinates but differ by signature.
                target, binding = None, 'unresolved'
                if kind in {'CXXConstructExpr', 'CXXTemporaryObjectExpr'}:
                    target = {'symbol': n.get('type', {}).get('qualType'), 'signature': n.get('ctorType', {}).get('qualType')}
                    binding = 'constructor_type_only'
                elif kind in {'CXXNewExpr', 'CXXDeleteExpr'}:
                    ref = n.get('operatorNewDecl') or n.get('operatorDeleteDecl') or {}
                    target = declarations.get(ref.get('id'))
                    if target:
                        binding = 'compiler_decl'
                elif children(n):
                    first = unwrap(children(n)[0])
                    ref = first.get('referencedDecl', {})
                    refid = first.get('referencedMemberDecl') or ref.get('id')
                    target = declarations.get(refid)
                    if target:
                        binding = 'compiler_decl'
                    elif ref.get('kind') in FUNCTIONS:
                        target = {'symbol': ref.get('name'), 'signature': ref.get('type', {}).get('qualType')}
                        binding = 'compiler_decl_unqualified'
                    else:
                        binding = 'indirect_or_dependent'
                row = {'caller': rec['symbol'], 'caller_signature': rec['signature'], 'kind': kind,
                       'offset': loc.get('offset'), 'spelling_offset':spelling.get('offset'), 'binding': binding, 'symbol': (target or {}).get('symbol'),
                       'signature': (target or {}).get('signature'), 'declaration_file': (target or {}).get('declaration_file'),
                       'mangled': (target or {}).get('mangled'), 'macro_expanded': macro, 'builtin_declaration': (target or {}).get('builtin',False), 'catalog_match_authorizes_emission': False}
                row['catalog_candidates'] = candidates(language, row['symbol'])
                key = n.get('id') or (row['caller'], row['caller_signature'], row['offset'], row['spelling_offset'], kind, row['symbol'], row['signature'])
                if key not in seen:
                    seen.add(key)
                    row['occurrence']=len(calls)
                    calls.append(row)
    return {'status': 'COMPILER_AST_INVENTORY', 'source_sha256': hashlib.sha256(data).hexdigest(),
            'compiler_arguments':cmd[1:], 'compiler_identity':str(Path(tool).resolve()), 'compiler_version':version, 'dependency_sha256':dependency_hashes, 'dependency_snapshot':'post-compile read; not an atomic build snapshot', 'ast_nodes':count, 'functions': [r for _, r in definitions], 'calls': calls, 'features': dict(sorted(features.items())),
            'effect_inventory': {'call_sites': len(calls), 'unknown_call_effects': True,
                                 'array_accesses': features['ArraySubscriptExpr'],
                                 'allocation_expressions': features['CXXNewExpr'],
                                 'deallocation_expressions': features['CXXDeleteExpr'],
                                 'authorization': False},
            'limitations': ['translation unit only; compiler flags must match build', 'dependent calls and indirect calls may remain unresolved', 'constructor identity is type-only', 'not an emission or ownership proof']}
