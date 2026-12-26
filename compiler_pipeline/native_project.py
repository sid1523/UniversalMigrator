"""Read native project evidence and emit standalone Cargo libraries."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .scalar_ir import LANGUAGES, SemanticError, SemanticProfile
from .scalar_lowering import lower_function


def discover_project(root):
    import tomllib
    root=Path(root).resolve()
    if not root.is_dir(): raise SemanticError('PROJECT_NOT_FOUND',str(root))
    names={'CMakeLists.txt','Makefile','makefile','GNUmakefile','compile_commands.json','Cargo.toml','Cargo.lock','rust-toolchain','rust-toolchain.toml','build.rs'}
    ext={'.c','.h','.cc','.cpp','.cxx','.hpp','.hh','.hxx','.rs'}
    files=[]; configs=[]; units=[]; cargo=[]; issues=[]
    import os
    for base,dirs,fs in os.walk(root,followlinks=False):
        dirs[:]=sorted(d for d in dirs if d not in ('.git','target','node_modules','.venv') and not (Path(base)/d).is_symlink())
        for name in sorted(fs):
            p=Path(base)/name
            if p.is_symlink() or not p.is_file(): continue
            rel=p.relative_to(root).as_posix()
            if p.suffix in ext: files.append(rel)
            if name not in names and rel not in ('.cargo/config.toml','.cargo/config'): continue
            raw=p.read_bytes(); configs.append({'file':rel,'sha256':hashlib.sha256(raw).hexdigest()})
            if name=='compile_commands.json':
                try:
                    entries=json.loads(raw)
                    if not isinstance(entries,list): raise ValueError('expected array')
                    for entry in entries:
                        if not isinstance(entry,dict) or not all(isinstance(entry.get(k),str) for k in ('directory','file')): raise ValueError('invalid entry')
                        if 'arguments' in entry:
                            argv=entry['arguments']
                            if not isinstance(argv,list) or not argv or not all(isinstance(x,str) for x in argv): raise ValueError('invalid arguments')
                        elif isinstance(entry.get('command'),str): argv=None
                        else: raise ValueError('missing command')
                        units.append({'database':rel,'directory':entry['directory'],'file':entry['file'],'arguments':argv,'command':entry.get('command'),'output':entry.get('output'),'status':'recorded_not_executed'})
                except (ValueError,TypeError) as exc: issues.append({'file':rel,'code':'COMPILE_DATABASE_INVALID','detail':str(exc)})
            elif name=='Cargo.toml' or rel in ('.cargo/config.toml','.cargo/config'):
                try: cargo.append({'file':rel,'data':tomllib.loads(raw.decode())})
                except (ValueError,UnicodeError) as exc: issues.append({'file':rel,'code':'TOML_INVALID','detail':str(exc)})
    # TOML can contain datetime values; normalize to JSON-compatible strings.
    cargo=json.loads(json.dumps(cargo,default=str))
    return {'root':str(root),'files':sorted(files),'configurations':sorted(configs,key=lambda x:x['file']),'compile_units':units,'cargo_manifests':cargo,'diagnostics':issues,
            'limitations':['CMake/Make files inventoried, not evaluated','Cargo dependency resolution, cfg and build scripts not executed','compile database arguments must be resolved and approved before use','external include and dependency content not snapshotted']}


def profile_from_flags(language, flags, *, abi, rust_overflow_checks=None, rust_panic=None):
    """Resolve a deliberately narrow flag subset; caller supplies verified ABI and
    effective flags (not just Cargo.toml). Unknown semantic flags are rejected."""
    if language not in LANGUAGES: raise SemanticError('PROFILE_INVALID',language)
    wrap=False
    for flag in flags:
        if language in ('c','cpp') and flag in ('-fwrapv','-fno-wrapv'): wrap=flag=='-fwrapv'
        elif language=='rust' and flag.startswith('-Coverflow-checks='):
            v=flag.split('=',1)[1]
            if v not in ('yes','no','on','off','true','false'): raise SemanticError('PROFILE_FLAG_UNSUPPORTED',flag)
            rust_overflow_checks=v in ('yes','on','true')
        elif language=='rust' and flag in ('-Cpanic=abort','-Cpanic=unwind'): rust_panic=flag.split('=')[1]
        else: raise SemanticError('PROFILE_FLAG_UNSUPPORTED',flag)
    return SemanticProfile(language,abi,wrap,rust_overflow_checks,rust_panic)


def write_cargo_project(directory, functions, *, package='migrated', overflow_checks=True, panic='unwind'):
    """Generate new dependency-free library crate from verified scalar lowerings.
    No overwrite; refuses conditional fragments. Caller still must compile/test."""
    if not re.fullmatch(r'[a-z][a-z0-9_]*',package) or type(overflow_checks) is not bool or panic not in ('abort','unwind'):
        raise SemanticError('CARGO_CONFIG_INVALID',package)
    functions=list(functions)
    if not functions: raise SemanticError('EMPTY_PROJECT','no functions')
    profile=SemanticProfile('rust',rust_overflow_checks=overflow_checks,rust_panic=panic)
    if len({f.name for f in functions})!=len(functions): raise SemanticError('DUPLICATE_SYMBOL','duplicate function names')
    outputs=[lower_function(f,profile) for f in functions]
    from universal_migrator.io import json_bytes, write_new_directory

    directory=Path(directory)
    if directory.exists() or directory.is_symlink(): raise SemanticError('DESTINATION_EXISTS',str(directory))
    manifest=f'[package]\nname = "{package}"\nversion = "0.1.0"\nedition = "2021"\n\n'
    for mode in ('dev','release'):
        manifest+=f'[profile.{mode}]\noverflow-checks = {str(overflow_checks).lower()}\npanic = "{panic}"\n\n'
    lib='\n'.join(o['code'] for o in outputs)
    report={'status':'GENERATED_NOT_COMPILED','functions':outputs,'files':{'Cargo.toml':hashlib.sha256(manifest.encode()).hexdigest(),'src/lib.rs':hashlib.sha256(lib.encode()).hexdigest()}}
    write_new_directory(directory, {'Cargo.toml': manifest.encode('utf-8'), 'src/lib.rs': lib.encode('utf-8'),
                                    'migration-report.json': json_bytes(report)})
    return report
