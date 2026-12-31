"""Explicit, compiler-checked host C->C++ compatibility for ten libc memory APIs.
Not a strict semantic migration: C++ still uses native pointers and arrays.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from compiler_pipeline.api_inventory import bounded_clang, inventory
from compiler_pipeline.library import catalog_bindings
from universal_migrator.io import json_bytes, write_new_directory


def _system_headers(path, report):
    # The preprocessor's line markers carry Clang's system-header classification.
    # AST JSON supplies the declaration file but does not expose that flag.
    args = report['compiler_arguments'][:-4]
    status, output, errors = bounded_clang([report['compiler_identity'],*args,'-E',str(path)],cwd=path.parent,timeout=30)
    if status:
        raise ValueError('system header lookup rejected: ' + errors.decode(errors='replace'))
    headers = set()
    for line in output.splitlines():
        marker = re.fullmatch(rb'#\s+\d+\s+("(?:[^"\\]|\\.)*")((?:\s+\d+)*)',line)
        if marker and b'3' in marker[2].split():
            name = json.loads(marker[1])
            if not name.startswith('<'):
                headers.add((path.parent/name).resolve())
    return headers


def generate(path, *, trusted=False, categories=('c_memory',), target_language='cpp'):
    if not trusted: raise ValueError('trusted source required')
    supported = {'cpp':{'c_memory','math.f64'},'rust':{'c_memory','c_heap','c_stdio'}}
    if target_language not in supported or not categories or set(categories)-supported[target_language]:
        raise ValueError('unsupported catalog compatibility language or category')
    bindings = catalog_bindings('c',target_language,categories)
    from universal_migrator.io import is_linked
    path = Path(path)
    if is_linked(path.lstat()) or not path.is_file():
        raise ValueError('expected a regular unlinked input file')
    path = path.resolve()
    with path.open('rb') as stream:
        data = stream.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('source exceeds 4 MiB compatibility bound')
    report=inventory(path,'c',trusted=True)
    if report['status']!='COMPILER_AST_INVENTORY': raise ValueError('source compiler rejected')
    if path.read_bytes()!=data: raise ValueError('source changed')
    header_for = {'c_memory':'string.h','math.f64':'math.h','c_heap':'stdlib.h','c_stdio':'stdio.h'}
    for category in categories:
        header = header_for[category]
        if not re.search(rb'(?m)^\s*#\s*include\s*<'+re.escape(header.encode())+rb'>\s*$',data):
            raise ValueError(f'explicit standard {header} inclusion required')
    if re.search(rb'(?m)^\s*#\s*(?:define|undef)\s+(?:'+b'|'.join(re.escape(x.encode()) for x in sorted(bindings))+rb')\b',data):
        raise ValueError('macro redefinition of a mapped function')
    # Reject preprocessor-dependent translation units and C character constants.
    # Only a small allowlist of standard headers is supported by this route.
    includes=list(re.finditer(rb'(?m)^[ \t]*#[ \t]*include[ \t]*<(?:string|math|stdio|stdlib|stdint|stddef|limits)\.h>[ \t]*\r?$',data))
    body_start=includes[-1].end() if includes else 0
    prefix=data[:body_start]
    for match in reversed(includes): prefix=prefix[:match.start()]+prefix[match.end():]
    if prefix.strip() or re.search(rb'(?m)^[ \t]*#',data[body_start:]) or b'\\\n' in data or b'??' in data:
        raise ValueError('unsupported preprocessor or header context')
    if report['features'].get('CharacterLiteral') or report['features'].get('PredefinedExpr'):
        raise ValueError('C-specific character literal or predefined expression requires review')
    if re.search(rb'\b(?:__\w+__|_Generic|_Alignof|_Atomic|_Bool)\b',data):
        raise ValueError('language-sensitive construct requires review')
    patches={}; rows=[]; target_headers=set()
    prefix='miglib_'+hashlib.sha256(data).hexdigest()[:16]+'_'
    if prefix.encode() in data:
        raise ValueError('catalog bridge namespace collision')
    local={r['symbol'] for r in report['functions']}
    system_headers=_system_headers(path,report)
    for call in report['calls']:
        symbol=call['symbol']
        if symbol not in bindings: continue
        op,source_rule,target_rule=bindings[symbol]
        category=op.rsplit('.',1)[0]
        is_math=category=='math.f64'
        valid_headers={
            'math.f64':('math.h','mathcalls.h','_math.h'), 'c_memory':('string.h','_string.h'),
            'c_heap':('stdlib.h','malloc.h','corecrt_malloc.h'), 'c_stdio':('stdio.h','_stdio.h'),
        }[category]
        off=call['offset']; old=symbol.encode()
        # An exact compiler binding to the host system header and bare source spelling are required.
        declaration=Path(call['declaration_file']) if call['declaration_file'] else None
        if (symbol in local or call['binding']!='compiler_decl' or call['mangled']!=symbol or call['macro_expanded']
                or declaration not in system_headers or declaration.name not in valid_headers or not isinstance(off,int)
                or data[off:off+len(old)]!=old or not re.match(rb'\s*\(',data[off+len(old):])):
            raise ValueError(f'unverified {category} API binding: {symbol}')
        target=target_rule['symbols'][0]
        emitted=prefix+symbol if target_language=='rust' else target
        if is_math:
            operands=', '.join('double' for _ in source_rule['parameters'])
            if source_rule['returns']!='f64' or call['signature']!='double ('+operands+')':
                raise ValueError('math overload or classification requires reviewed binding: '+symbol)
            emitted=f'(static_cast<double (*)({operands})>(&{target}))'
        target_headers.update(target_rule['imports'])
        patches[off]=(old,emitted.encode());rows.append({'operation':op,'source':symbol,'target':target,'offset':off,'requirements':target_rule['requirements']})
    if not patches: raise ValueError('no eligible direct catalog calls')
    # Single-pass O(N) chunk reassembly instead of repeated O(K*N) buffer slicing.
    chunks = []
    cursor = 0
    for off, (old, new) in sorted(patches.items()):
        chunks.append(data[cursor:off])
        chunks.append(new)
        cursor = off + len(old)
    chunks.append(data[cursor:])
    changed = b''.join(chunks)
    if target_language=='rust':
        return _rust_forwarders(path,data,changed,body_start,prefix,rows)
    # Preserve original line numbers for subsequent source text.
    preamble=''.join(f'#include <{name}>\n' for name in sorted(target_headers)).encode()
    changed=(preamble+b'#line 1 '+json.dumps(path.name).encode()+b'\n'
             +changed[:body_start]+b'\nextern "C" {\n#line '+str(data[:body_start].count(b'\n')+1).encode()+b' '+json.dumps(path.name).encode()+b'\n'+changed[body_start:]+b'\n}\n')
    tool=shutil.which('clang++')
    if not tool: raise ValueError('Clang++ unavailable')
    with tempfile.TemporaryDirectory() as temp:
        out=Path(temp)/'migrated.cpp';out.write_bytes(changed)
        p=subprocess.run([tool,'-std=c++20','-I',str(path.parent),'-fsyntax-only',str(out)],capture_output=True,timeout=30)
        if p.returncode: raise ValueError('C++ compatibility rejected: '+p.stderr.decode(errors='replace')[:3000])
    return changed, {'status':'COMPATIBILITY_SYNTAX_CHECKED','source_sha256':hashlib.sha256(data).hexdigest(),
        'artifact_sha256':hashlib.sha256(changed).hexdigest(),'mappings':rows,'strict_semantic_authorization':False,
        'limitations':['host libc header binding required','native pointer and array behavior retained; no bounds, lifetime, overlap or general ABI proof; C linkage requested','target syntax checked, not behaviorally verified; path-sensitive macros may differ','explicit compatibility path, not default strict lowering']}


def _rust_forwarders(path, original, changed, body_start, prefix, rows):
    from compiler_pipeline.libc_shims import SIGNATURES, render
    from compiler_pipeline.native.semantic_core import _tool
    symbols={row['source'] for row in rows}
    if not symbols <= SIGNATURES.keys():
        raise ValueError('missing Rust ABI contract: '+', '.join(sorted(symbols-SIGNATURES.keys())))
    declarations,rust=render(symbols,prefix)
    retained=(changed[:body_start]+b'\n'+declarations.encode()+b'#line '+
              str(original[:body_start].count(b'\n')+1).encode()+b' '+json.dumps(path.name).encode()+b'\n'+changed[body_start:])
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary)
        (root/'retained.c').write_bytes(retained)
        (root/'forwarders.rs').write_text(rust,encoding='utf-8')
        for arguments in ([_tool('clang'),'-std=c17','-fsyntax-only','retained.c'],
                          [_tool('rustc'),'--crate-type=lib','--edition=2021','--emit=metadata','forwarders.rs']):
            run=subprocess.run(arguments,cwd=root,capture_output=True,timeout=30)
            if run.returncode:
                raise ValueError('Rust libc bridge compiler rejected: '+run.stderr.decode(errors='replace')[:3000])
    cargo=b'[package]\nname = "migration_libc_forwarders"\nversion = "0.1.0"\nedition = "2021"\n\n[lib]\npath = "forwarders.rs"\ncrate-type = ["staticlib"]\n'
    artifacts={'retained.c':retained,'forwarders.rs':rust.encode(),'Cargo.toml':cargo}
    report={'status':'RUST_LIBC_FORWARDERS_COMPILER_CHECKED','source_sha256':hashlib.sha256(original).hexdigest(),
            'artifact_sha256':{name:hashlib.sha256(data).hexdigest() for name,data in artifacts.items()},
            'mappings':rows,'strict_semantic_authorization':False,'behaviorally_verified':False,
            'limitations':['original C bodies retained','Rust forwards raw arguments to the same host C runtime',
                           'caller owns pointer validity, lifetimes and allocation contracts','runtime link and tests not executed']}
    return artifacts,report


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--trusted',action='store_true',required=True)
    p.add_argument('--category',choices=('c_memory','math.f64','c_heap','c_stdio'),action='append')
    p.add_argument('--to',choices=('cpp','rust'),default='cpp');a=p.parse_args(argv)
    try:
        code,report=generate(a.source,trusted=True,categories=tuple(dict.fromkeys(a.category or ('c_memory',))),target_language=a.to)
        artifacts={'migrated.cpp':code} if a.to=='cpp' else code
        artifacts['migration-report.json']=json_bytes(report)
        write_new_directory(a.output,artifacts)
        print(report['status']);return 0
    except (ValueError,OSError,subprocess.TimeoutExpired) as error:
        print('compatibility rejected: '+str(error));return 2
