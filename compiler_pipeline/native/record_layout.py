"""Fixed-layout record generation and actual compiler layout probes.
Schema is explicitly supplied, not inferred from arbitrary C++ classes.
Matching offsets/size/alignment are evidence of layout only, not calling ABI,
object lifetime, pointer validity, union active member or padding equivalence.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import compiler_pipeline.native.semantic_core as s


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    count: int | None = None

@dataclass(frozen=True)
class Record:
    name: str
    fields: tuple[Field,...]

_C={'i8':'int8_t','u8':'uint8_t','i16':'int16_t','u16':'uint16_t','i32':'int32_t','u32':'uint32_t','i64':'int64_t','u64':'uint64_t','f32':'float','f64':'double'}

def emit(record,language):
    if language not in s.LANGUAGES: raise s.SemanticError('LANGUAGE_UNSUPPORTED',language)
    s.ident(record.name)
    if not record.fields or len({f.name for f in record.fields})!=len(record.fields): raise s.SemanticError('RECORD_INVALID','empty or duplicate fields')
    fields=[]
    for field in record.fields:
        s.ident(field.name)
        if field.type not in _C or (field.count is not None and (type(field.count) is not int or not 1<=field.count<=1_000_000)):
            raise s.SemanticError('RECORD_FIELD_UNSUPPORTED',repr(field))
        if language=='rust': fields.append(f'    pub {field.name}: '+(field.type if field.count is None else f'[{field.type}; {field.count}]')+',')
        else: fields.append(f'    {_C[field.type]} {field.name}'+('' if field.count is None else f'[{field.count}]')+';')
    if language=='rust': return '#[repr(C)]\npub struct '+record.name+' {\n'+'\n'.join(fields)+'\n}\n'
    return '#include <stdint.h>\ntypedef struct '+record.name+' {\n'+'\n'.join(fields)+'\n} '+record.name+';\n'

def probe(record,profile,*,trusted=False,timeout=20):
    if not trusted: raise s.SemanticError('TRUST_REQUIRED','native compiler and execution required')
    lang=profile.language; code=emit(record,lang); n=record.name
    tool=s._tool({'c':'clang','cpp':'clang++','rust':'rustc'}[lang])
    if lang=='rust':
        code+='fn main() {\n'+f'    println!("{{}} {{}}", core::mem::size_of::<{n}>(), core::mem::align_of::<{n}>());\n'+''.join(f'    println!("{{}}", core::mem::offset_of!({n}, {f.name}));\n' for f in record.fields)+'}\n'
        args=[tool,'--edition=2021']; ext='rs'
    else:
        al='_Alignof' if lang=='c' else 'alignof'
        code+='#include <stddef.h>\n#include <stdio.h>\nint main(void) {\n'+f'    printf("%zu %zu\\n", sizeof({n}), {al}({n}));\n'+''.join(f'    printf("%zu\\n", offsetof({n}, {f.name}));\n' for f in record.fields)+'    return 0;\n}\n'
        args=[tool,'-std=c17' if lang=='c' else '-std=c++20','-Wall','-Wextra','-Werror'];ext='c' if lang=='c' else 'cpp'
    # Verify requested width model on the compiler before using results.
    if lang=='rust':
        cfg=s._run([tool,'--print','cfg'],timeout=timeout); expected='target_pointer_width="'+('32' if profile.abi=='ILP32' else '64')+'"'
        if cfg['returncode'] or expected not in cfg['stdout'].decode().splitlines(): raise s.SemanticError('ABI_MISMATCH',profile.abi)
    else:
        import re
        m=s._run(args+['-dM','-E','-x','c' if lang=='c' else 'c++','-'],input_bytes=b'',timeout=timeout)
        macros=dict(re.findall(r'^#define (\w+) ([0-9]+)$',m['stdout'].decode(),re.M))
        expected={'__CHAR_BIT__':8,'__SIZEOF_SHORT__':2,'__SIZEOF_INT__':4,'__SIZEOF_LONG_LONG__':8,'__SIZEOF_LONG__':8 if profile.abi=='LP64' else 4,'__SIZEOF_POINTER__':4 if profile.abi=='ILP32' else 8}
        if m['returncode'] or any(macros.get(k)!=str(v) for k,v in expected.items()): raise s.SemanticError('ABI_MISMATCH',profile.abi)
    with tempfile.TemporaryDirectory() as d:
        q=Path(d)/('probe.'+ext); q.write_text(code,encoding='utf-8');exe=Path(d)/'probe.exe'
        r=s._run(args+[str(q),'-o',str(exe)],timeout=timeout,cwd=d)
        if r['returncode'] or r['timeout']: raise s.SemanticError('LAYOUT_COMPILE_FAILED',r['stderr'].decode(errors='replace')[:4000])
        r=s._run([str(exe)],timeout=timeout,cwd=d)
        if r['returncode'] or r['timeout']: raise s.SemanticError('LAYOUT_EXECUTION_FAILED',r['stderr'].decode(errors='replace')[:4000])
        vals=list(map(int,r['stdout'].split()))
    if len(vals)!=len(record.fields)+2: raise s.SemanticError('LAYOUT_OUTPUT_INVALID',str(vals))
    return {'language':lang,'profile':profile.describe(),'size':vals[0],'alignment':vals[1],'offsets':{f.name:v for f,v in zip(record.fields,vals[2:])},'compiler':tool}

def compare(record,source,target,*,trusted=False):
    a=probe(record,source,trusted=trusted);b=probe(record,target,trusted=trusted)
    keys=('size','alignment','offsets')
    match=all(a[k]==b[k] for k in keys)
    return {'status':'LAYOUT_MATCH' if match else 'LAYOUT_MISMATCH','source':a,'target':b,'native_equivalence_proof':False,'limitations':['only generated schema layout measured; not source record extraction','padding values, calling ABI, endianness, ownership and FP semantics not proven']}
