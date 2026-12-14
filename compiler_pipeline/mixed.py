"""Explicit incremental C migration with original C entry points.

Only closed scalar selections are translated. The remainder is retained, not
counted as translated; the original translation unit is never modified.
"""
import argparse
from ctypes import sizeof, c_long, c_void_p
import hashlib
import os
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
PROJECTED_PARAMETER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?\Z')


def _host_abi():
    return 'ILP32' if sizeof(c_void_p) == 4 else 'LP64' if sizeof(c_long) == 8 else 'LLP64'


def _bridge_type(typ):
    base = {8: 'char', 16: 'short', 32: 'int', 64: 'long long'}[typ.width]
    return ('signed ' if typ.width == 8 else '') + base if typ.signed else 'unsigned ' + base


def generate(path, names, *, trusted=False, signed_wrap=False, include_dirs=(), defines=(),
             allow_constant_macros=False, target='cpp'):
    profile = core.SemanticProfile('c', _host_abi(), signed_wrap=signed_wrap)
    unit = flow.prepare_clang_unit(path, profile, trusted=trusted, include_dirs=include_dirs, defines=defines)
    return _generate(unit, names, target=target, allow_constant_macros=allow_constant_macros)


def _generate(unit, names, *, target, allow_constant_macros, layout_cache=None):
    if target not in ('cpp', 'rust'):
        raise ValueError('mixed target must be cpp or rust')
    path, data = unit.path, unit.data
    interfaces = {}
    program = flow.Program(flow.extract_clang_unit(unit, names, source_interfaces=interfaces,
        allow_constant_macros=allow_constant_macros,allow_record_parameters=target=='rust'))
    if path.read_bytes() != data:
        raise ValueError('source changed')
    profile = core.SemanticProfile(target, unit.profile.abi, **(
        {'rust_overflow_checks': True, 'rust_panic': 'abort'} if target == 'rust' else {}))
    report = flow.lower(program, profile)
    prefix = 'migbridge_' + hashlib.sha256(data).hexdigest()[:16] + '_'
    if prefix.encode() in data:
        raise ValueError('bridge namespace collision')
    patches, wrappers = [], []
    abi_types = {}
    layouts = {} if layout_cache is None else layout_cache
    used_layouts = {}
    for f in program.functions:
        interface = interfaces[f.name]
        start, end = interface['body']
        ret = interface['return']
        params = interface['parameters']
        if (not _scalar_spelling(ret) or any(not _scalar_spelling(t) or not n or not PROJECTED_PARAMETER.fullmatch(n) for n,t in params)
                or not IDENT.fullmatch(f.name) or data[start:start+1] != b'{' or data[end-1:end] != b'}'):
            raise ValueError('unsupported ABI spelling or body location: ' + f.name)
        c_ret = _bridge_type(f.returns)
        c_params = [_bridge_type(p.type) for p in f.parameters]
        abi_types[c_ret] = f.returns
        abi_types.update(zip(c_params, (p.type for p in f.parameters)))
        bridge = prefix + f.name
        declaration = ', '.join(c_params) or 'void'
        names = ', '.join(n for n,_ in params)
        abi_checks = []
        for spelling, record in interface['records']:
            from record_layout import compare
            if not _scalar_spelling(spelling) and spelling != 'struct '+record.name:
                raise ValueError('unsupported record parameter spelling: '+spelling)
            if record not in layouts:
                layouts[record] = compare(record,unit.profile,profile,trusted=True)
            evidence = layouts[record]
            if evidence['status'] != 'LAYOUT_MATCH':
                raise ValueError('record layout mismatch: '+record.name)
            measured = evidence['source']
            checks = [f'sizeof({spelling}) == {measured["size"]}',f'_Alignof({spelling}) == {measured["alignment"]}']
            checks.extend(f'__builtin_offsetof({spelling}, {field}) == {offset}' for field,offset in measured['offsets'].items())
            abi_checks.append(f'_Static_assert({" && ".join(checks)}, "mixed record layout changed");')
            used_layouts[record.name]=evidence
        declared_types = [(ret, f.returns, interface['return_bool'])]
        declared_types.extend((spelling, p.type, is_bool) for (_, spelling), p, is_bool in
                              zip(params, f.parameters, interface['parameter_bools'], strict=True))
        for spelling, typ, is_bool in declared_types:
            check = f'_Generic(({spelling})0, _Bool: 1, default: 0)' if is_bool else (
                f'sizeof({spelling}) == sizeof({_bridge_type(typ)}) && '
                f'((({spelling})-1 < ({spelling})0) == {int(typ.signed)})')
            abi_checks.append(f'_Static_assert({check}, "mixed source ABI changed");')
        wrapper_args = ', '.join(t+' a'+str(i) for i,t in enumerate(c_params))
        wrapper_values = ', '.join('a'+str(i) for i in range(len(params)))
        body = f'{{ {" ".join(abi_checks)} extern {c_ret} {bridge}({declaration}); return {bridge}({names}); }}'.encode()
        # Keep line count of removed bodies for later __LINE__ uses.
        body += b'\n' * max(0, data[start:end].count(b'\n') - body.count(b'\n'))
        patches.append((start,end,body))
        if target == 'cpp':
            wrappers.append(f'extern "C" {c_ret} {bridge}({wrapper_args}) {{ return {prefix}impl::{f.name}({wrapper_values}); }}')
        else:
            args = ', '.join(f'a{i}: {p.type.id}' for i,p in enumerate(f.parameters))
            wrappers.append(f'#[no_mangle]\npub extern "C" fn {bridge}({args}) -> {f.returns.id} '
                            f'{{ {f.name}({wrapper_values}) }}')
    retained = data
    for start,end,body in sorted(patches,reverse=True):
        retained = retained[:start] + body + retained[end:]
    artifacts = {'retained.c': retained}
    if target == 'cpp':
        first, rest = report['code'].split('\n',1)
        if first != '#include <cstdint>':
            raise ValueError('unexpected C++ lowerer preamble')
        checks = ['static_assert(CHAR_BIT == 8);']
        for spelling,t in sorted(abi_types.items()):
            checks.append(f'static_assert(sizeof({spelling}) * CHAR_BIT == {t.width});')
            checks.append(f'static_assert(std::is_signed_v<{spelling}> == {str(t.signed).lower()});')
        artifacts['migrated.cpp'] = (first + '\n#include <climits>\n#include <type_traits>\n' + '\n'.join(checks)
            + '\nnamespace ' + prefix + 'impl {\n' + rest + '\n}\n' + '\n'.join(wrappers)+'\n').encode()
    else:
        artifacts['migrated.rs'] = (report['code'] + '\n'.join(wrappers) + '\n').encode()
        artifacts['Cargo.toml'] = b'[package]\nname = "mixed_migration"\nversion = "0.1.0"\nedition = "2021"\n\n[lib]\npath = "migrated.rs"\ncrate-type = ["staticlib"]\n\n[profile.dev]\npanic = "abort"\n\n[profile.release]\npanic = "abort"\noverflow-checks = true\n'
    metadata = {'status': 'MIXED_GENERATED_UNVERIFIED', 'selected': [f.name for f in program.functions],
        'source_sha256': hashlib.sha256(data).hexdigest(), 'semantic_digest': report['semantic_digest'],
        'selected_body_bytes': sum(end-start for start,end,_ in patches), 'original_source_bytes': len(data),
        'unselected_original_bytes': len(data)-sum(end-start for start,end,_ in patches),
        'artifact_sha256': {k:hashlib.sha256(v).hexdigest() for k,v in artifacts.items()},
        'limitations': ['C ABI host profile only; no cross-machine ABI certification',
            'unselected C code remains original; no whole-program equivalence claim',
            'original include paths and build configuration must be retained',
            'source-sensitive macros, linker symbol interposition and instrumentation may affect behavior'],
        'constant_macro_opt_in':allow_constant_macros, 'native_proof': False, 'target':target,
        'record_layouts':used_layouts}
    return artifacts, metadata


def _scalar_spelling(spelling):
    return spelling in PRIMITIVES or spelling == '_Bool' or IDENT.fullmatch(spelling)


def compile_objects(artifacts, *, source, signed_wrap=False, include_dirs=(), defines=(), timeout=30):
    """Compile both sides and check their linkage with the host toolchain."""
    cc = core._tool('clang')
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
        c_target = []
        linking = []
        if 'migrated.rs' in artifacts:
            rustc = core._tool('rustc')
            rust_flags = ['--edition=2021','-Cpanic=abort','-Coverflow-checks=yes']
            if os.name=='nt':
                version = subprocess.run([rustc,'-vV'],cwd=tmp,capture_output=True,text=True,timeout=timeout)
                host = re.search(r'^host: ([\w-]+-windows-(?:gnu|gnullvm|msvc))$',version.stdout,re.MULTILINE)
                if version.returncode or host is None:
                    return {'status':'REJECTED','stage':'rustc host','diagnostics':'Rust Windows target unavailable'}
                # The C and Rust objects must use the same Windows runtime. A MinGW
                # object may reference its startup hooks even in a C source with no imports.
                triple = host.group(1)
                c_target = ['--target='+triple]
                if triple.endswith('-msvc'):
                    c_target.append('-fms-runtime-lib=dll')
                linking.append([rustc,'--crate-type=cdylib',*rust_flags,'-C',f'link-arg={tmp / "retained.o"}',
                                'migrated.rs','-o','mixed.dll'])
            else:
                linking.extend([[rustc,'--crate-type=staticlib',*rust_flags,'migrated.rs','-o','libmigrated.a'],
                                [cc,'-r','retained.o','libmigrated.a','-o','mixed.o']])
        elif 'migrated.cpp' in artifacts:
            cxx = core._tool('clang++')
            linking.extend([[cxx,'-std=c++20','-c','migrated.cpp','-o','migrated.o'],
                            [cxx,'-shared' if os.name=='nt' else '-r','retained.o','migrated.o','-o',
                             'mixed.dll' if os.name=='nt' else 'mixed.o']])
        elif os.name == 'nt':
            # Match the DLL link contract on Windows so baseline checks do not
            # silently pass with unresolved externals that later fail linking.
            linking.append([cc, *c_target, '-shared', 'retained.o', '-o', 'mixed.dll'])
        commands = [[cc,*c_target,'-std=c17',*flags,'-c','retained.c','-o','retained.o'],*linking]
        for command in commands:
            result = subprocess.run(command,cwd=tmp,capture_output=True,timeout=timeout)
            if result.returncode:
                return {'status':'REJECTED','stage':command[-1], 'diagnostics':result.stderr.decode(errors='replace')[:4000]}
    kind = 'shared_library' if os.name=='nt' else 'relocatable_object'
    return {'status':'OBJECTS_LINKED','link_kind':kind,'full_link':False,'behaviorally_verified':False}


def bisect_failure(groups, verify):
    """Find adjacent passing and failing dependency prefixes by bisection."""
    if not groups or not verify(()) or verify(tuple(groups)):
        raise ValueError('bisection requires a passing baseline and a failing full selection')
    low, high = 0, len(groups)
    while high-low > 1:
        middle = (low+high)//2
        if verify(tuple(groups[:middle])):
            low = middle
        else:
            high = middle
    return low, groups[low]


def automatic(path, *, trusted=False, signed_wrap=False, include_dirs=(), defines=(),
              allow_constant_macros=False, target='cpp', verify_build=False):
    """Dependency-ordered closed scalar selection; retain everything else in C."""
    from compiler_pipeline.clang_audit import callee, children, walk
    from repository_engine.schedule import dependency_components

    profile = core.SemanticProfile('c', _host_abi(), signed_wrap=signed_wrap)
    unit = flow.prepare_clang_unit(path, profile, trusted=trusted, include_dirs=include_dirs, defines=defines)
    opts = dict(target=target, allow_constant_macros=allow_constant_macros,layout_cache={})
    definitions = {}
    current = None
    for node in children(unit.ast):
        location = node.get('loc', {})
        if 'file' in location:
            current = Path(location['file']).resolve()
        if (current == unit.path and node.get('kind') == 'FunctionDecl'
                and IDENT.fullmatch(node.get('name','')) and not location.get('includedFrom')
                and any(child['kind'] == 'CompoundStmt' for child in children(node))):
            definitions[node['name']] = node
    if len(definitions)>256: raise ValueError('automatic selection function budget exceeded')
    graph = {name: set() for name in definitions}
    for name, definition in definitions.items():
        for node in walk(definition):
            if node.get('kind') == 'CallExpr':
                ref = callee(node)
                if ref and ref.get('name') in definitions:
                    graph[name].add(ref['name'])
    selected, accepted, rejected = [], [], {}
    result = None
    components = dependency_components(graph)
    ordered = [component['members'] for component in components]
    pending = ordered
    if len(ordered) > 1:
        # A fully supported unit needs just one extraction and lowering.
        # Keep the component order for build bisection and rejection evidence.
        names = [name for group in ordered for name in group]
        try:
            result = _generate(unit, names, **opts)
        except ValueError:
            pass
        else:
            selected = names
            accepted = [tuple(group) for group in ordered]
            pending = []
    failed_names = set()
    while pending:
        retry=[]
        progressed = False
        for group in pending:
            group_set = set(group)
            blocked_deps = sorted({callee_name for name in group for callee_name in graph[name]
                                   if callee_name not in group_set and callee_name in failed_names})
            if blocked_deps:
                reason = 'blocked by rejected callee(s): ' + ', '.join(blocked_deps)
                for name in group:
                    rejected[name] = reason
                failed_names.update(group)
                continue
            try:
                candidate=_generate(unit,selected+list(group),**opts)
            except ValueError as error:
                for name in group: rejected[name]=str(error)
                retry.append(group)
            else:
                selected.extend(group); result=candidate
                accepted.append(tuple(group))
                progressed = True
                for name in group: rejected.pop(name,None)
        if not progressed:
            failed_names.update(name for group in retry for name in group)
            break
        pending=retry
    if result is None:
        raise ValueError('no eligible independent scalar functions: '+str(rejected))
    files,report=result
    if verify_build:
        build_limits = dict(source=unit.path,signed_wrap=signed_wrap,include_dirs=include_dirs,defines=defines)
        results = {tuple(accepted):(files,report,compile_objects(files,**build_limits))}
        def verify(groups):
            if groups not in results:
                names = [name for group in groups for name in group]
                draft,metadata = _generate(unit,names,**opts) if groups else ({'retained.c':unit.data},{})
                results[groups] = draft,metadata,compile_objects(draft,**build_limits)
            return results[groups][2]['status'] == 'OBJECTS_LINKED'
        prefix = tuple(accepted)
        if not verify(prefix):
            if not verify(()):
                raise ValueError(f'baseline retained C unit failed host build check: {results[()][2]}')
            length, group = bisect_failure(accepted,verify)
            if not length:
                raise ValueError(f'first migration group {group} rejected by the build: {results[(group,)][2]}')
            prefix = prefix[:length]
            files,report,_ = results[prefix]
            report['build_bisection'] = {'first_failing_boundary':list(group),'passing_groups':length,
                                         'failed_build':results[(*prefix,group)][2],
                                         'scope':'adjacent prefixes measured; later combinations may differ'}
            selected = [name for component in prefix for name in component]
            rejected.update((name,'retained after a failing build boundary')
                            for component in accepted[length:] for name in component)
        report['build'] = results[prefix][2]
        report['status'] = 'MIXED_OBJECTS_LINKED'
    report['automatic_selection']={'selected':selected,'retained_candidates':rejected,'scope':'dependency-ordered SCC selections with retries; unresolved functions retained, not translated','dependency_groups':ordered,'dependency_waves':components}
    return files,report


def main(argv=None, *, strangle=False):
    parser = argparse.ArgumentParser(prog='migrator.py strangle' if strangle else 'migrator.py mixed')
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    if not strangle:
        selection=parser.add_mutually_exclusive_group(required=True)
        selection.add_argument('--functions',nargs='+')
        selection.add_argument('--auto',action='store_true')
    parser.add_argument('--trusted',action='store_true',required=True)
    parser.add_argument('--signed-wrap',action='store_true')
    parser.add_argument('--include-dir',action='append',default=[])
    parser.add_argument('--define',action='append',default=[])
    parser.add_argument('--compile',action='store_true')
    parser.add_argument('--to',choices=('cpp','rust'),default='rust' if strangle else 'cpp')
    parser.add_argument('--allow-constant-macros',action='store_true')
    args = parser.parse_args(argv)
    try:
        opts = dict(signed_wrap=args.signed_wrap,include_dirs=args.include_dir,defines=args.define)
        if strangle or args.auto:
            files,report = automatic(args.source,trusted=True,allow_constant_macros=args.allow_constant_macros,
                                     target=args.to,verify_build=strangle and args.compile,**opts)
        else:
            files,report = generate(args.source,args.functions,trusted=True,allow_constant_macros=args.allow_constant_macros,target=args.to,**opts)
        if args.compile and not strangle:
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
