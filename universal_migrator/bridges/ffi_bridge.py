"""Generate an opt-in retained-source ABI bridge. No automatic safe Rust claims.
C/C++ to Rust: user builds trusted original static library and links generated
bindings. Rust to C/C++: user builds original Rust library with explicit C ABI.
Does not translate internals, exceptions, allocation or pointer lifetimes.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import compiler_pipeline.native.semantic_core as s

_FFI_LIB_RE = re.compile(r'[A-Za-z][A-Za-z0-9_]*')
_FFI_HDR_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_./-]*\.(h|hpp|hh|hxx)')
_FFI_CPP_IMPL_RE = re.compile(r'(?:[A-Za-z][A-Za-z0-9_]*::)*[A-Za-z][A-Za-z0-9_]*')

@dataclass(frozen=True)
class Export:
    symbol: str
    returns: str
    parameters: tuple[str,...]
    # For C++ shim calls, a fully qualified function identifier may be supplied.
    implementation: str | None = None

_C={'i8':'int8_t','u8':'uint8_t','i16':'int16_t','u16':'uint16_t','i32':'int32_t','u32':'uint32_t','i64':'int64_t','u64':'uint64_t','f32':'float','f64':'double','void':'void','const_void_ptr':'const void *','mut_void_ptr':'void *'}
_R={**{k:k for k in _C if k not in ('void','const_void_ptr','mut_void_ptr')},'void':'()','const_void_ptr':'*const core::ffi::c_void','mut_void_ptr':'*mut core::ffi::c_void'}

def generate(exports, *, source_language, target_language, library='migrated_native', headers=(), no_unwind=False, abi_confirmed=False):
    if source_language not in ('c','cpp','rust') or target_language not in ('c','cpp','rust') or source_language==target_language: raise s.SemanticError('FFI_LANGUAGE_PAIR_UNSUPPORTED',str((source_language,target_language)))
    if no_unwind is not True or abi_confirmed is not True: raise s.SemanticError('FFI_CONTRACT_REQUIRED','explicit no-unwind and ABI agreement required; no safety proof inferred')
    if not _FFI_LIB_RE.fullmatch(library): raise s.SemanticError('FFI_LIBRARY_INVALID',library)
    exports=tuple(exports); headers=tuple(headers)
    if not exports or len({e.symbol for e in exports})!=len(exports): raise s.SemanticError('FFI_EXPORTS_INVALID','empty or duplicate symbols')
    for h in headers:
        if not _FFI_HDR_RE.fullmatch(h) or any(x in ('..','.') for x in h.split('/')): raise s.SemanticError('FFI_HEADER_INVALID',h)
    def native(t,lang):
        if t not in _C: raise s.SemanticError('FFI_TYPE_UNSUPPORTED',t)
        return (_R if lang=='rust' else _C)[t]
    declarations=[]; rust=[]; cpp=[]; bridge_symbols=[]
    for e in exports:
        s.ident(e.symbol)
        if e.symbol.startswith('migffi_') or 'void' in e.parameters: raise s.SemanticError('FFI_EXPORTS_INVALID',e.symbol)
        implementation=e.implementation or e.symbol
        if source_language=='cpp':
            if not headers or not _FFI_CPP_IMPL_RE.fullmatch(implementation): raise s.SemanticError('FFI_CPP_IMPLEMENTATION_INVALID',implementation)
            bridge='migffi_'+e.symbol
        else:
            if e.implementation is not None: raise s.SemanticError('FFI_IMPLEMENTATION_UNSUPPORTED',implementation)
            bridge=e.symbol
        bridge_symbols.append(bridge)
        ret=native(e.returns,'c'); params=', '.join(native(t,'c')+' a'+str(i) for i,t in enumerate(e.parameters)) or 'void'
        declarations.append(f'{ret} {bridge}({params})'+(' MIGFFI_NOEXCEPT' if source_language=='cpp' else '')+';')
        rustparams=', '.join(f'a{i}: {native(t,"rust")}' for i,t in enumerate(e.parameters)); rustret=native(e.returns,'rust')
        rust.append(f'    pub fn {bridge}({rustparams}) -> {rustret};')
        if source_language=='cpp':
            # Resolve overloads to the exact declared ABI signature, not implicit conversions.
            signature=', '.join(native(t,'c') for t in e.parameters)
            args=', '.join('a'+str(i) for i in range(len(e.parameters)))
            cpp.append(f'extern "C" {ret} {bridge}({params}) noexcept {{\n    using Fn = {ret} (*)({signature});\n    auto fn = static_cast<Fn>(&{implementation});\n    '+('' if e.returns=='void' else 'return ')+f'fn({args});\n}}')
    header='#pragma once\n#include <stdint.h>\n#ifdef __cplusplus\n#define MIGFFI_NOEXCEPT noexcept\nextern "C" {\n#else\n#define MIGFFI_NOEXCEPT\n#endif\n'+'\n'.join(declarations)+'\n#ifdef __cplusplus\n}\n#endif\n#undef MIGFFI_NOEXCEPT\n'
    # Rust 2021 foreign functions remain unsafe to invoke; no safe façade emitted.
    bindings=f'#[link(name = "{library}", kind = "static")]\nextern "C" {{\n'+'\n'.join(rust)+'\n}\n'
    files={'bridge.h':header}
    if target_language=='rust': files['bindings.rs']=bindings
    if source_language=='cpp': files['bridge.cpp']='#include "bridge.h"\n'+'\n'.join(f'#include "{h}"' for h in headers)+'\n'+'\n'.join(cpp)+'\n'
    report={'status':'RETAINED_SOURCE_FFI_NOT_NATIVE_TRANSLATION','source':source_language,'target':target_language,'library':library,'exports':[{'symbol': e.symbol, 'returns': e.returns, 'parameters': e.parameters, 'implementation': e.implementation} for e in exports],'bridge_symbols':bridge_symbols,'contracts':['Caller verifies exact source symbol signature, platform C ABI and library linkage','No exceptions or Rust panics may cross the boundary; C++ wrapper terminates on violation','Pointer validity, ownership, lifetime, alignment and synchronization remain caller obligations','Original library and runtime dependencies must be built and linked externally; C++ runtime may be required','Floating point ABI agreement does not prove floating point equivalence'],'native_proof':False,'files':{k:hashlib.sha256(v.encode()).hexdigest() for k,v in files.items()}}
    return files,report
