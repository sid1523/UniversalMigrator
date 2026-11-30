"""Explicit, compiler-checked host C->C++ compatibility for ten libc memory APIs.
Not a strict semantic migration: C++ still uses native pointers and arrays.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
from compiler_pipeline.api_inventory import inventory
from migration_io import write_new_directory, json_bytes
from adapter_catalogs import c, cpp

MEMORY = {rule['symbols'][0]:op for op,rule in c.OPERATIONS.items()
          if op.startswith('c_memory.') and op in cpp.OPERATIONS}


def generate(path, *, trusted=False):
    if not trusted: raise ValueError('trusted source required')
    path=Path(path).resolve();data=path.read_bytes()
    report=inventory(path,'c',trusted=True)
    if report['status']!='COMPILER_AST_INVENTORY': raise ValueError('source compiler rejected')
    if path.read_bytes()!=data: raise ValueError('source changed')
    if not re.search(rb'(?m)^\s*#\s*include\s*<string\.h>\s*$',data):
        raise ValueError('explicit standard string.h inclusion required')
    if re.search(rb'(?m)^\s*#\s*(?:define|undef)\s+(?:'+b'|'.join(x.encode() for x in sorted(MEMORY))+rb')\b',data):
        raise ValueError('macro redefinition of a mapped function')
    if not Path('/usr/include/string.h').is_file(): raise ValueError('supported host libc header unavailable')
    # Reject preprocessor-dependent translation units and C character constants.
    # Only a small allowlist of standard headers is supported by this route.
    includes=list(re.finditer(rb'(?m)^[ \t]*#[ \t]*include[ \t]*<(?:string|stdio|stdlib|stdint|stddef|limits)\.h>[ \t]*\r?$',data))
    body_start=includes[-1].end() if includes else 0
    prefix=data[:body_start]
    for match in reversed(includes): prefix=prefix[:match.start()]+prefix[match.end():]
    if prefix.strip() or re.search(rb'(?m)^[ \t]*#',data[body_start:]) or b'\\\n' in data or b'??' in data:
        raise ValueError('unsupported preprocessor or header context')
    if report['features'].get('CharacterLiteral') or report['features'].get('PredefinedExpr'):
        raise ValueError('C-specific character literal or predefined expression requires review')
    if re.search(rb'\b(?:__\w+__|_Generic|_Alignof|_Atomic|_Bool)\b',data):
        raise ValueError('language-sensitive construct requires review')
    patches={}; rows=[]
    local={r['symbol'] for r in report['functions']}
    for call in report['calls']:
        symbol=call['symbol']
        if symbol not in MEMORY: continue
        off=call['offset']; old=symbol.encode()
        # An exact compiler binding to the host system header and bare source spelling are required.
        if (symbol in local or call['binding']!='compiler_decl' or call['mangled']!=symbol or call['macro_expanded']
                or call['declaration_file']!='/usr/include/string.h' or not isinstance(off,int)
                or data[off:off+len(old)]!=old or not re.match(rb'\s*\(',data[off+len(old):])):
            raise ValueError('unverified memory API binding: '+symbol)
        op=MEMORY[symbol];target=cpp.OPERATIONS[op]['symbols'][0]
        patches[off]=(old,target.encode());rows.append({'operation':op,'source':symbol,'target':target,'offset':off,'requirements':c.OPERATIONS[op]['requirements']})
    if not patches: raise ValueError('no eligible direct memory calls')
    changed=data
    for off,(old,new) in sorted(patches.items(),reverse=True):
        changed=changed[:off]+new+changed[off+len(old):]
    # Preserve original line numbers for subsequent source text.
    changed=(b'#include <cstring>\n#line 1 '+json.dumps(path.name).encode()+b'\n'
             +changed[:body_start]+b'\nextern "C" {\n#line '+str(data[:body_start].count(b'\n')+1).encode()+b' '+json.dumps(path.name).encode()+b'\n'+changed[body_start:]+b'\n}\n')
    tool=shutil.which('clang++')
    if not tool: raise ValueError('Clang++ unavailable')
    with tempfile.TemporaryDirectory() as temp:
        out=Path(temp)/'migrated.cpp';out.write_bytes(changed)
        p=subprocess.run([tool,'-std=c++20','-I',str(path.parent),'-fsyntax-only',str(out)],capture_output=True,timeout=30)
        if p.returncode: raise ValueError('C++ compatibility rejected: '+p.stderr.decode(errors='replace')[:3000])
    return changed, {'status':'COMPATIBILITY_SYNTAX_CHECKED','source_sha256':hashlib.sha256(data).hexdigest(),
        'artifact_sha256':hashlib.sha256(changed).hexdigest(),'mappings':rows,'strict_semantic_authorization':False,
        'limitations':['host Linux libc header only','native pointer and array behavior retained; no bounds, lifetime, overlap or general ABI proof; C linkage requested','target syntax checked, not behaviorally verified; path-sensitive macros may differ','explicit compatibility path, not default strict lowering']}


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--trusted',action='store_true',required=True);a=p.parse_args(argv)
    try:
        code,report=generate(a.source,trusted=True)
        write_new_directory(a.output,{'migrated.cpp':code,'migration-report.json':json_bytes(report)})
        print(report['status']);return 0
    except (ValueError,OSError,subprocess.TimeoutExpired) as error:
        print('compatibility rejected: '+str(error));return 2
