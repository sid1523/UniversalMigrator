"""Explicit incremental C -> C++ migration with original C entry points.

Only closed scalar selections are translated. The remainder is retained, not
counted as translated; the original translation unit is never modified.
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path
import subprocess
import tempfile

import flow_engine as flow
from migration_io import json_bytes, write_new_directory
import semantic_core as core

PRIMITIVES = frozenset(('signed char', 'unsigned char', 'short', 'short int',
    'unsigned short', 'unsigned short int', 'int', 'unsigned int', 'long',
    'long int', 'unsigned long', 'unsigned long int', 'long long', 'long long int',
    'unsigned long long', 'unsigned long long int'))
IDENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')


def generate(path, names, *, trusted=False, signed_wrap=False, include_dirs=(), defines=(), allow_constant_macros=False):
    if not trusted:
        raise ValueError('trusted source required')
    path = Path(path).resolve()
    data = path.read_bytes()
    interfaces = {}
    profile = core.SemanticProfile('c', signed_wrap=signed_wrap)
    program = flow.Program(flow.extract(path, profile, names, trusted=True,
        include_dirs=include_dirs, defines=defines, source_interfaces=interfaces,
        allow_constant_macros=allow_constant_macros))
    if path.read_bytes() != data:
        raise ValueError('source changed')
    report = flow.lower(program, core.SemanticProfile('cpp'))
    prefix = 'migbridge_' + hashlib.sha256(data).hexdigest()[:16] + '_'
    if prefix.encode() in data:
        raise ValueError('bridge namespace collision')
    patches, wrappers = [], []
    abi_types = {}
    for f in program.functions:
        interface = interfaces[f.name]
        start, end = interface['body']
        ret = interface['return']
        params = interface['parameters']
        if (ret not in PRIMITIVES or any(t not in PRIMITIVES or not n or not IDENT.fullmatch(n) for n,t in params)
                or not IDENT.fullmatch(f.name) or data[start:start+1] != b'{' or data[end-1:end] != b'}'):
            raise ValueError('unsupported ABI spelling or body location: ' + f.name)
        abi_types[ret] = f.returns
        for (_,spelling),p in zip(params,f.parameters):
            abi_types[spelling] = p.type
        bridge = prefix + f.name
        declaration = ', '.join(t for _,t in params) or 'void'
        names = ', '.join(n for n,_ in params)
        wrapper_args = ', '.join(t+' a'+str(i) for i,(_,t) in enumerate(params))
        wrapper_values = ', '.join('a'+str(i) for i in range(len(params)))
        body = f'{{ extern {ret} {bridge}({declaration}); return {bridge}({names}); }}'.encode()
        # Keep line count of removed bodies for later __LINE__ uses.
        body += b'\n' * max(0, data[start:end].count(b'\n') - body.count(b'\n'))
        patches.append((start,end,body))
        # Use the exact C primitive signature, not just equal bit width.
        wrappers.append(f'extern "C" {ret} {bridge}({wrapper_args}) {{ return {prefix}impl::{f.name}({wrapper_values}); }}')
    retained = data
    for start,end,body in sorted(patches,reverse=True):
        retained = retained[:start] + body + retained[end:]
    first, rest = report['code'].split('\n',1)
    if first != '#include <cstdint>':
        raise ValueError('unexpected C++ lowerer preamble')
    checks = ['static_assert(CHAR_BIT == 8);']
    for spelling,t in sorted(abi_types.items()):
        checks.append(f'static_assert(sizeof({spelling}) * CHAR_BIT == {t.width});')
        checks.append(f'static_assert(std::is_signed_v<{spelling}> == {str(t.signed).lower()});')
    generated = (first + '\n#include <climits>\n#include <type_traits>\n' + '\n'.join(checks) + '\nnamespace ' + prefix + 'impl {\n' + rest + '\n}\n' + '\n'.join(wrappers)+'\n').encode()
    artifacts = {'retained.c': retained, 'migrated.cpp': generated}
    metadata = {'status': 'MIXED_GENERATED_UNVERIFIED', 'selected': [f.name for f in program.functions],
        'source_sha256': hashlib.sha256(data).hexdigest(), 'semantic_digest': report['semantic_digest'],
        'selected_body_bytes': sum(end-start for start,end,_ in patches), 'original_source_bytes': len(data),
        'unselected_original_bytes': len(data)-sum(end-start for start,end,_ in patches),
        'artifact_sha256': {k:hashlib.sha256(v).hexdigest() for k,v in artifacts.items()},
        'limitations': ['C ABI host profile only; no cross-machine ABI certification',
            'unselected C code remains original; no whole-program equivalence claim',
            'original include paths and build configuration must be retained',
            'source-sensitive macros, linker symbol interposition and instrumentation may affect behavior'],
        'constant_macro_opt_in':allow_constant_macros, 'native_proof': False}
    return artifacts, metadata


def compile_objects(artifacts, *, source, signed_wrap=False, include_dirs=(), defines=(), timeout=30):
    """Compile both objects and perform a relocatable link, not a full build."""
    cc, cxx = core._tool('clang'), core._tool('clang++')
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        for name, contents in artifacts.items():
            (tmp/name).write_bytes(contents)
        flags = ['-I',str(Path(source).resolve().parent)]
        for directory in include_dirs:
            flags.extend(['-I',str(Path(directory).resolve())])
        flags.extend('-D'+d for d in defines)
        if signed_wrap:
            flags.append('-fwrapv')
        commands = [[cc,'-std=c17',*flags,'-c','retained.c','-o','retained.o'],
                    [cxx,'-std=c++20','-c','migrated.cpp','-o','migrated.o'],
                    [cxx,'-r','retained.o','migrated.o','-o','mixed.o']]
        for command in commands:
            result = subprocess.run(command,cwd=tmp,capture_output=True,timeout=timeout)
            if result.returncode:
                return {'status':'REJECTED','stage':command[-1], 'diagnostics':result.stderr.decode(errors='replace')[:4000]}
        return {'status':'OBJECTS_LINKED','full_link':False,'behaviorally_verified':False}


def automatic(path, *, trusted=False, signed_wrap=False, include_dirs=(), defines=(), allow_constant_macros=False):
    """Dependency-ordered closed scalar selection; retain everything else in C."""
    from compiler_pipeline.api_inventory import inventory
    if not trusted: raise ValueError('trusted source required')
    inv = inventory(path,'c',trusted=True,include_dirs=include_dirs,defines=defines)
    if inv['status'] != 'COMPILER_AST_INVENTORY': raise ValueError(str(inv))
    names = sorted({r['symbol'] for r in inv['functions'] if IDENT.fullmatch(r['symbol'])})
    opts = dict(trusted=True,signed_wrap=signed_wrap,include_dirs=include_dirs,defines=defines,allow_constant_macros=allow_constant_macros)
    selected, rejected = [], {}
    result = None
    # Resolve strongly connected groups once from the inventory. A recursive
    # group must be selected atomically; process dependency groups before callers.
    graph={n:set() for n in names}
    for call in inv['calls']:
        if call['caller'] in graph and call['symbol'] in graph and call['binding']=='compiler_decl':
            graph[call['caller']].add(call['symbol'])
    if len(graph)>256: raise ValueError('automatic selection function budget exceeded')
    def reachable(n):
        seen=set(); todo=[n]
        while todo:
            node=todo.pop()
            if node in seen: continue
            seen.add(node); todo.extend(sorted(graph[node]-seen))
        return seen
    reach={n:reachable(n) for n in names}
    groups=[]; remaining=set(names)
    while remaining:
        n=min(remaining); group=tuple(sorted(m for m in reach[n] if n in reach[m]))
        groups.append(group); remaining.difference_update(group)
    owner={n:g for g in groups for n in g}
    deps={g:{owner[m] for n in g for m in graph[n] if owner[m]!=g} for g in groups}
    pending=set(groups); ordered=[]
    while pending:
        ready=sorted(g for g in pending if not (deps[g]&pending))
        if not ready: raise ValueError('invalid SCC dependency graph')
        ordered.extend(ready); pending.difference_update(ready)
    pending=ordered
    while pending:
        retry=[]
        for group in pending:
            try:
                candidate=generate(path,selected+list(group),**opts)
            except ValueError as error:
                for name in group: rejected[name]=str(error)
                retry.append(group)
            else:
                selected.extend(group); result=candidate
                for name in group: rejected.pop(name,None)
        if len(retry)==len(pending): break
        pending=retry
    if result is None:
        raise ValueError('no eligible independent scalar functions: '+str(rejected))
    files,report=result
    report['automatic_selection']={'selected':selected,'retained_candidates':rejected,'scope':'dependency-ordered SCC selections with retries; unresolved functions retained, not translated','dependency_groups':[list(g) for g in ordered]}
    return files,report


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py mixed')
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--functions',nargs='+')
    selection.add_argument('--auto',action='store_true')
    parser.add_argument('--trusted',action='store_true',required=True)
    parser.add_argument('--signed-wrap',action='store_true')
    parser.add_argument('--include-dir',action='append',default=[])
    parser.add_argument('--define',action='append',default=[])
    parser.add_argument('--compile',action='store_true')
    parser.add_argument('--allow-constant-macros',action='store_true')
    args = parser.parse_args(argv)
    try:
        opts = dict(signed_wrap=args.signed_wrap,include_dirs=args.include_dir,defines=args.define)
        if args.auto:
            files,report = automatic(args.source,trusted=True,allow_constant_macros=args.allow_constant_macros,**opts)
        else:
            files,report = generate(args.source,args.functions,trusted=True,allow_constant_macros=args.allow_constant_macros,**opts)
        if args.compile:
            report['build'] = compile_objects(files,source=args.source,**opts)
            if report['build']['status'] != 'OBJECTS_LINKED':
                raise ValueError(str(report['build']))
            report['status'] = 'MIXED_OBJECTS_LINKED'
        files['migration-report.json'] = json_bytes(report)
        write_new_directory(args.output,files)
        print(report['status'])
        return 0
    except (ValueError,OSError,subprocess.TimeoutExpired) as error:
        print('mixed migration rejected: '+str(error),file=sys.stderr)
        return 2
