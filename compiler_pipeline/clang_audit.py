"""Compiler AST call inventory and a deliberately small ownership extractor.
The latter accepts only straight-line local malloc/copy/free/null operations.
Unknown constructs reject the ownership model rather than disappearing from it.
"""
import json
import shutil
import subprocess
from pathlib import Path

from compiler_pipeline.native.ownership_flow import Block, Event, analyze


def children(node):
    return node.get('inner', [])


def walk(node):
    yield node
    for child in children(node):
        yield from walk(child)


def unwrap(node):
    while node.get('kind') in ('ImplicitCastExpr', 'ParenExpr', 'CStyleCastExpr') and len(children(node)) == 1:
        node = children(node)[0]
    return node


def callee(node):
    if node.get('kind') != 'CallExpr' or not children(node):
        return {}
    return unwrap(children(node)[0]).get('referencedDecl', {})


def audit(path, language, names, *, trusted=False, timeout=30):
    if not trusted or language not in ('c', 'cpp'):
        raise ValueError('trusted C/C++ source required')
    path = Path(path).resolve()
    data = path.read_bytes()
    compiler = shutil.which('clang' if language == 'c' else 'clang++')
    if not compiler:
        raise ValueError('Clang unavailable')
    cmd = [compiler, '-x', 'c' if language == 'c' else 'c++', '-std=c17' if language == 'c' else '-std=c++20', '-fsyntax-only', '-Xclang', '-ast-dump=json', str(path)]
    process = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if process.returncode:
        raise ValueError(process.stderr.decode(errors='replace')[:4000])
    if path.read_bytes() != data:
        raise ValueError('source changed')
    ast = json.loads(process.stdout)
    declarations = {n.get('id'): n for n in walk(ast) if n.get('kind') == 'FunctionDecl'}
    definitions = {}
    current = None
    for n in children(ast):
        loc = n.get('loc', {})
        if 'file' in loc:
            current = Path(loc['file']).resolve()
        if (current == path and not any(k in loc for k in ('includedFrom', 'spellingLoc', 'expansionLoc'))
                and n.get('kind') == 'FunctionDecl' and any(c.get('kind') == 'CompoundStmt' for c in children(n))):
            definitions.setdefault(n['name'], []).append(n)
    names = tuple(names)
    if not names or len(set(names)) != len(names) or any(len(definitions.get(n, [])) != 1 for n in names):
        raise ValueError('selected function missing, overloaded, or duplicated')
    reports = {}
    # Registry lookup is for inventory only. ABI is unknown without a profile.
    from adapter_catalogs.preconditions import library_rules
    relevant_rules = library_rules(language)
    for name in names:
        fn = definitions[name][0]
        body = next(c for c in children(fn) if c['kind'] == 'CompoundStmt')
        api = []
        for n in walk(body):
            if n.get('kind') != 'CallExpr':
                continue
            ref = callee(n)
            symbol = ref.get('name') if ref.get('kind') == 'FunctionDecl' else None
            rule = relevant_rules.get(symbol)
            api.append({'symbol': symbol, 'signature': ref.get('type', {}).get('qualType'),
                        'candidate_rule': rule.operation if rule else None,
                        'effects': list(rule.effects) if rule else ['unknown'],
                        'binding_verified': False})
        report = {'api_calls': api, 'ownership': {'status': 'UNSUPPORTED'}}
        try:
            if language != 'c':
                raise ValueError('ownership extraction currently C only')
            if any(c.get('kind') != 'CompoundStmt' for c in children(fn)):
                raise ValueError('parameters or attributes require review')
            events = []
            variables = {}
            def refvar(n, *, variables=variables):
                r = unwrap(n).get('referencedDecl', {})
                if r.get('id') not in variables:
                    raise ValueError('nonlocal pointer reference')
                return variables[r['id']]
            def known_lib(n, symbol):
                r = callee(n)
                decl = declarations.get(r.get('id'), {})
                if (r.get('name') != symbol or not any(c.get('kind') == 'BuiltinAttr' for c in children(decl))
                        or symbol in definitions or 'includedFrom' not in decl.get('loc', {})):
                    raise ValueError('unverified allocator declaration')
            for st in children(body):
                if st.get('kind') == 'DeclStmt':
                    for d in children(st):
                        qt = d.get('type', {}).get('qualType', '')
                        if (d.get('kind') != 'VarDecl' or not qt.endswith('*') or 'volatile' in qt
                                or d.get('storageClass') or len(children(d)) != 1):
                            raise ValueError('unsupported pointer declaration')
                        val = unwrap(children(d)[0]); dest = 'p' + str(len(variables))
                        if val.get('kind') == 'CallExpr':
                            known_lib(val, 'malloc')
                            if len(children(val)) != 2 or any(a.get('kind') in ('CallExpr', 'DeclRefExpr', 'UnaryOperator', 'BinaryOperator') for a in walk(children(val)[1])):
                                raise ValueError('allocation size expression requires review')
                            events.append(Event('alloc', dest=dest, site='alloc' + str(len(events)), family='malloc'))
                        elif val.get('kind') == 'IntegerLiteral' and val.get('value') == '0':
                            events.append(Event('null', dest=dest))
                        else:
                            events.append(Event('copy', dest=dest, src=refvar(val)))
                        variables[d['id']] = dest
                elif st.get('kind') == 'CallExpr':
                    known_lib(st, 'free')
                    if len(children(st)) != 2:
                        raise ValueError('free arity')
                    events.append(Event('free', src=refvar(children(st)[1]), family='malloc'))
                elif st.get('kind') == 'NullStmt':
                    continue
                else:
                    raise ValueError('unmodeled statement: ' + str(st.get('kind')))
            own = analyze((Block('entry', tuple(events)),), 'entry')
            own['events'] = [
                {'op': e.op, 'dest': e.dest, 'src': e.src, 'site': e.site, 'family': e.family}
                for e in events
            ]
            own['assumptions'] = ['standard malloc/free binding, no interposition', 'no pointer operations outside modeled statements']
            report['ownership'] = own
        except ValueError as error:
            report['ownership']['reason'] = str(error)
        reports[name] = report
    return {'status': 'AUDIT_ONLY', 'functions': reports, 'emission_authorized': False}
