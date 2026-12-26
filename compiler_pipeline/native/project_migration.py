"""Deterministic selected-function project export for C17, C++20, Rust 2021.
No implicit build-script execution, dependency fetching, or full-project claim.
"""
from __future__ import annotations

import hashlib
import re
import sys
import tempfile
from pathlib import Path

import adapter_catalogs.c_adapter as c
import adapter_catalogs.cpp_adapter as cpp
import adapter_catalogs.rust_adapter as rust
import compiler_pipeline.native.semantic_core as s
from compiler_pipeline.scalar_ir import host_abi
from universal_migrator.io import json_bytes, write_new_directory

ADAPTERS={'c':c,'cpp':cpp,'rust':rust}


def project_paths(root, destination, *, trusted):
    if trusted is not True:
        raise s.SemanticError('TRUST_REQUIRED', 'compiler-backed project extraction requires trusted local sources')
    root = Path(root).resolve()
    destination = Path(destination).absolute()
    if not root.is_dir():
        raise s.SemanticError('PROJECT_NOT_FOUND', str(root))
    if destination.exists() or destination.is_symlink():
        raise s.SemanticError('DESTINATION_EXISTS', str(destination))
    return root, destination


def _sha(data): return hashlib.sha256(data).hexdigest()
def profile(config):
    if not isinstance(config,dict): raise s.SemanticError('PROFILE_INVALID','expected object')
    try: return s.SemanticProfile(**{'abi': host_abi(), **config})
    except TypeError as exc: raise s.SemanticError('PROFILE_INVALID',str(exc)) from exc


def configuration(config):
    if not isinstance(config, dict) or config.keys() != {'target_profile', 'selections'}:
        raise s.SemanticError('MANIFEST_INVALID', 'expected target_profile and selections')
    selections = config['selections']
    if not isinstance(selections, list) or not selections:
        raise s.SemanticError('EMPTY_PROJECT', 'selections must be a nonempty array')
    return profile(config['target_profile']), selections


def selection_path(root, entry, *, extras=(), name_validator=s.ident):
    required = {'file', 'functions'}
    if (not isinstance(entry, dict) or not required <= entry.keys() <= required | set(extras)
            or not isinstance(entry['file'], str) or not entry['file']
            or not isinstance(entry['functions'], list) or not entry['functions']):
        raise s.SemanticError('SELECTION_INVALID', repr(entry))
    names = entry['functions']
    for name in names:
        name_validator(name)
    if len(set(names)) != len(names):
        raise s.SemanticError('FUNCTION_SELECTION_INVALID', 'duplicate function names in selection')
    relative = Path(entry['file'])
    path = (root / relative).resolve()
    if relative.anchor or not path.is_relative_to(root) or not path.is_file():
        raise s.SemanticError('SOURCE_PATH_INVALID', entry['file'])
    return path


def cargo_manifest(target):
    if target.rust_overflow_checks is None or target.rust_panic is None:
        raise s.SemanticError('BUILD_PROFILE_REQUIRED', 'target Rust profile incomplete')
    text = '[package]\nname = "migrated"\nversion = "0.1.0"\nedition = "2021"\n'
    for mode in ('dev', 'release'):
        text += (f'\n[profile.{mode}]\noverflow-checks = {str(target.rust_overflow_checks).lower()}\n'
                 f'panic = "{target.rust_panic}"\n')
    return text


def cmake_manifest(target, sources):
    language, standard = ('C', 17) if target.language == 'c' else ('CXX', 20)
    text = (f'cmake_minimum_required(VERSION 3.16)\nproject(migrated LANGUAGES {language})\n'
            f'add_library(migrated STATIC {" ".join(sources)})\n'
            f'set_target_properties(migrated PROPERTIES {language}_STANDARD {standard} '
            f'{language}_STANDARD_REQUIRED YES {language}_EXTENSIONS NO)\n'
            'target_include_directories(migrated PUBLIC include)\n')
    if target.signed_wrap:
        text += (f'if(CMAKE_{language}_COMPILER_ID MATCHES "GNU|Clang")\n'
                 '  target_compile_options(migrated PRIVATE -fwrapv)\nelse()\n'
                 '  message(FATAL_ERROR "Target signed-wrap compiler profile not supported")\nendif()\n')
    return text


def native_flags(target):
    flags = ['-std=c17' if target.language == 'c' else '-std=c++20', '-Wall', '-Wextra', '-Werror']
    return flags + (['-fwrapv'] if target.signed_wrap else [])


def publish(destination, files, report, target, *, compile_target, link_check=False):
    """Check a staged snapshot and publish exactly its bytes to a new destination."""
    artifacts = {name: content.encode('utf-8') for name, content in files.items()}
    report['files'] = {name: _sha(content) for name, content in sorted(artifacts.items())}
    report['artifact_digest'] = s.artifact_digest(report['files'])
    if 'functions' in report:
        report['semantic_digest'] = s.digest({'schema': 'scalar-project-v1', 'functions': [r['semantic_digest'] for r in report['functions']]})
        report['provenance_digest'] = s.digest({'schema': 'scalar-project-provenance-v1', 'functions': [r['provenance_digest'] for r in report['functions']]})
    if compile_target:
        with tempfile.TemporaryDirectory(prefix='migration-check-') as temp:
            stage = Path(temp) / 'output'
            write_new_directory(stage, artifacts)
            try:
                compilation = compile_project(stage, target, trusted=True)
                if link_check and target.language != 'rust' and compilation['status'] == 'PASSED':
                    language = 'c' if target.language == 'c' else 'c++'
                    extension = 'c' if language == 'c' else 'cpp'
                    tool = compilation['tool']
                    result = s._run([tool, *native_flags(target), f'src/migrated.{extension}', '-x', language,
                                     '-', '-o', str(Path(temp) / 'linked.exe')],
                                    cwd=stage, input_bytes=b'int main(void) { return 0; }\n')
                    report['link_check'] = s._jsonrun(result)
                    if result['returncode'] != 0 or result['timeout']:
                        compilation['status'] = 'LINK_FAILED'
            except s.SemanticError as exc:
                compilation = {'status': 'TOOL_ERROR', 'detail': str(exc)}
        report['compilation'] = compilation
        report['status'] = ('COMPILE_CHECK_PASSED' if compilation['status'] == 'PASSED'
                            else 'GENERATED_COMPILE_NOT_VERIFIED')
    report['report_digest'] = s.digest(report)
    artifacts['migration-report.json'] = json_bytes(report)
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_new_directory(destination, artifacts)
    return report

def migrate_project(root, selection, destination, *, target, trusted=False, compile_target=False, allow_uncompiled_rust=False):
    """Select named pure scalar functions across files; reject the entire export on
    unsupported code. Target compilation is evidence only, not differential proof.
    Selection entries: file, functions, source_profile, optional bounds. Paths are
    relative to root. Build flags/includes are not automatically replayed.
    """
    root, dest = project_paths(root, destination, trusted=trusted)
    if not isinstance(target,s.SemanticProfile): raise s.SemanticError('PROFILE_INVALID','target')
    selection=list(selection)
    if not selection: raise s.SemanticError('EMPTY_PROJECT','no selections')
    results=[]; seen=set(); functions=[]; diagnostics=[]
    for entry in selection:
        path = selection_path(root, entry, extras=('source_profile', 'bounds'))
        rel = path.relative_to(root).as_posix()
        source_profile = profile(entry.get('source_profile'))
        kwargs={'profile':source_profile,'bounds':entry.get('bounds'),'trusted':trusted}
        if source_profile.language=='rust': kwargs['allow_uncompiled']=allow_uncompiled_rust
        try:
            fs=ADAPTERS[source_profile.language].extract_scalar_functions(path,entry['functions'],**kwargs)
            for f in fs:
                if f.name in seen: raise s.SemanticError('DUPLICATE_SYMBOL',f.name)
                seen.add(f.name); result=s.lower_function(f,target); functions.append(f);results.append({'file':path.relative_to(root).as_posix(),'name':f.name,**result})
        except s.SemanticError as exc:
            diagnostics.append({'file':rel,'code':exc.code,'detail':exc.detail})
    if diagnostics:
        report={'status':'REJECTED_NO_OUTPUT','diagnostics':diagnostics,'selected_functions_lowered_before_rejection':len(results),'proof':False}
        report['report_digest']=s.digest(report); return report
    files={}; lang=target.language; imports=set()
    if lang=='rust':
        mods=[]
        for i,r in enumerate(results):
            name=f'unit_{i:04d}'; files[f'src/{name}.rs']=r['code']; mods.extend([f'mod {name};',f'pub use {name}::{r["name"]};'])
        files['src/lib.rs']='\n'.join(mods)+'\n'
        files['Cargo.toml']=cargo_manifest(target)
    else:
        ext='c' if lang=='c' else 'cpp'; names=[]; declarations=[]
        for i,(f,r) in enumerate(zip(functions,results)):
            name=f'src/unit_{i:04d}.{ext}'; names.append(name); files[name]=r['code']; imports.update(r['imports'])
            args=', '.join(f'{s._native_type(p.type,lang)} {p.name}' for p in f.parameters) or ('void' if lang=='c' else '')
            declarations.append(f'{s._native_type(f.returns,lang)} {f.name}({args});')
        files['include/migrated.h' if lang=='c' else 'include/migrated.hpp']='#pragma once\n'+'\n'.join(sorted(imports)+declarations)+'\n'
        files['CMakeLists.txt']=cmake_manifest(target,names)
    status = ('MODEL_ONLY_UNCOMPILED_SOURCE' if any(f.source_validation == 'rust_subset_parsed_not_compiled'
                                                     for f in functions) else 'LOWERED_DEFINED_SCALAR_OPERATIONS')
    report={'status':'GENERATED_NOT_COMPILED','semantic_status':status,'proof':False,'target_profile':target.describe(),'functions':results,'diagnostics':[],'limitations':['Selected pure scalar functions only; no inter-function calls or original project linkage','ABI and integration not preserved automatically','Declared input bounds are caller obligations','Compiler validation is not differential execution','Original dependency graph and build scripts are not migrated']}
    return publish(dest,files,report,target,compile_target=compile_target)

def compile_project(directory, profile, *, trusted=False, timeout=30):
    if not trusted: raise s.SemanticError('TRUST_REQUIRED','compile only trusted generated code')
    directory=Path(directory).resolve(); lang=profile.language
    candidates={'c':('clang','gcc'),'cpp':('clang++','g++'),'rust':('rustc',)}[lang]
    missing=None
    for candidate in candidates:
        try:
            tool=s._tool(candidate)
            break
        except s.SemanticError as exc:
            if exc.code!='TOOL_UNAVAILABLE': raise
            missing=missing or exc
    else:
        raise missing
    runs=[]
    with tempfile.TemporaryDirectory() as tmp:
        if lang=='rust':
            if profile.rust_overflow_checks is None or profile.rust_panic is None: raise s.SemanticError('BUILD_PROFILE_REQUIRED','target Rust profile incomplete')
            cfg=s._run([tool,'--print','cfg'],timeout=timeout)
            expected = s._rust_pointer_width(profile)
            if cfg['returncode']!=0 or expected not in cfg['stdout'].decode(errors='replace').splitlines(): return {'status':'ABI_MISMATCH','runs':[]}
            commands = [[tool, '--edition=2021', '--crate-type', 'rlib', '--crate-name', 'migrated',
                         *s._rust_codegen_flags(profile), 'src/lib.rs', '-o', str(Path(tmp) / 'libmigrated.rlib')]]
        else:
            flags=native_flags(profile)
            m=s._run([tool,*flags,'-dM','-E','-x','c' if lang=='c' else 'c++','-'],input_bytes=b'',timeout=timeout)
            macros=dict(re.findall(r'^#define (\w+) ([0-9]+)$',m['stdout'].decode(errors='replace'),re.M)); expected={'__CHAR_BIT__':8,'__SIZEOF_SHORT__':2,'__SIZEOF_INT__':4,'__SIZEOF_LONG_LONG__':8,'__SIZEOF_LONG__':8 if profile.abi=='LP64' else 4,'__SIZEOF_POINTER__':4 if profile.abi=='ILP32' else 8}
            if m['returncode']!=0 or any(macros.get(k)!=str(v) for k,v in expected.items()): return {'status':'ABI_MISMATCH','runs':[]}
            commands=[[tool,*flags,'-c',p.relative_to(directory).as_posix(),'-o',str(Path(tmp)/(p.stem+'.o'))] for p in sorted((directory/'src').glob('*.c' if lang=='c' else '*.cpp'))]
            if not commands: raise s.SemanticError('EMPTY_PROJECT','no translation units')
        for argv in commands:
            r=s._run(argv,cwd=directory,timeout=timeout);runs.append({'input':argv[-3],**s._jsonrun(r)})
    return {'status':'PASSED' if all(r['returncode']==0 and not r['timeout'] for r in runs) else 'FAILED','tool':tool,'runs':runs,'proof':False}

def main(argv=None):
    """Compatibility entry point for the standalone project script."""
    from compiler_pipeline.native.native_cli import main as native_main

    return native_main(['scalar', *(sys.argv[1:] if argv is None else argv)])
if __name__=='__main__': sys.exit(main())
