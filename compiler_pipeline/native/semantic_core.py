"""Compatibility API and native differential verification for fixed-width semantics."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path

from compiler_pipeline.clang_scalar import _clang_type as _clang_type
from compiler_pipeline.clang_scalar import clang_extract as clang_extract
from compiler_pipeline.native_project import (
    discover_project as discover_project,
)
from compiler_pipeline.native_project import (
    profile_from_flags as profile_from_flags,
)
from compiler_pipeline.native_project import (
    write_cargo_project as write_cargo_project,
)
from compiler_pipeline.native_tools import _run, sanitizer_libraries
from compiler_pipeline.native_tools import _tool as _tool
from compiler_pipeline.ownership_evidence import (
    AllocationFacts as AllocationFacts,
)
from compiler_pipeline.ownership_evidence import (
    analyze_ownership as analyze_ownership,
)
from compiler_pipeline.scalar_ir import (
    _RESERVED as _RESERVED,
)
from compiler_pipeline.scalar_ir import (
    BIT as BIT,
)
from compiler_pipeline.scalar_ir import (
    BOOL as BOOL,
)
from compiler_pipeline.scalar_ir import (
    CMP as CMP,
)
from compiler_pipeline.scalar_ir import (
    IR_VERSION as IR_VERSION,
)
from compiler_pipeline.scalar_ir import (
    LANGUAGES as LANGUAGES,
)
from compiler_pipeline.scalar_ir import (
    OPS as OPS,
)
from compiler_pipeline.scalar_ir import (
    SHIFTS as SHIFTS,
)
from compiler_pipeline.scalar_ir import (
    DivisionMode as DivisionMode,
)
from compiler_pipeline.scalar_ir import (
    Expr as Expr,
)
from compiler_pipeline.scalar_ir import (
    Extension as Extension,
)
from compiler_pipeline.scalar_ir import (
    FunctionIR as FunctionIR,
)
from compiler_pipeline.scalar_ir import (
    IntegerSemantics as IntegerSemantics,
)
from compiler_pipeline.scalar_ir import (
    IntegerType as IntegerType,
)
from compiler_pipeline.scalar_ir import (
    OverflowMode as OverflowMode,
)
from compiler_pipeline.scalar_ir import (
    Parameter as Parameter,
)
from compiler_pipeline.scalar_ir import (
    SemanticError,
    digest,
)
from compiler_pipeline.scalar_ir import (
    SemanticProfile as SemanticProfile,
)
from compiler_pipeline.scalar_ir import (
    Span as Span,
)
from compiler_pipeline.scalar_ir import (
    _compare as _compare,
)
from compiler_pipeline.scalar_ir import (
    _fit as _fit,
)
from compiler_pipeline.scalar_ir import (
    _interval as _interval,
)
from compiler_pipeline.scalar_ir import (
    _ir_to_dict as _ir_to_dict,
)
from compiler_pipeline.scalar_ir import (
    _raw as _raw,
)
from compiler_pipeline.scalar_ir import (
    _sem as _sem,
)
from compiler_pipeline.scalar_ir import (
    _trunc as _trunc,
)
from compiler_pipeline.scalar_ir import (
    _validate_expr as _validate_expr,
)
from compiler_pipeline.scalar_ir import (
    _wrap as _wrap,
)
from compiler_pipeline.scalar_ir import (
    artifact_digest as artifact_digest,
)
from compiler_pipeline.scalar_ir import (
    evaluate as evaluate,
)
from compiler_pipeline.scalar_ir import (
    expression_refs as expression_refs,
)
from compiler_pipeline.scalar_ir import (
    ident as ident,
)
from compiler_pipeline.scalar_ir import (
    integer_result as integer_result,
)
from compiler_pipeline.scalar_ir import (
    java_integer_semantics as java_integer_semantics,
)
from compiler_pipeline.scalar_ir import (
    provenance_digest as provenance_digest,
)
from compiler_pipeline.scalar_ir import (
    semantic_digest as semantic_digest,
)
from compiler_pipeline.scalar_ir import (
    validate_ir as validate_ir,
)
from compiler_pipeline.scalar_lowering import (
    _literal as _literal,
)
from compiler_pipeline.scalar_lowering import (
    _native_type as _native_type,
)
from compiler_pipeline.scalar_lowering import (
    _range as _range,
)
from compiler_pipeline.scalar_lowering import (
    _refine as _refine,
)
from compiler_pipeline.scalar_lowering import (
    lower_function as lower_function,
)
from compiler_pipeline.scalar_model_checks import (
    generate_cases as generate_cases,
)
from compiler_pipeline.scalar_model_checks import (
    verify_models as verify_models,
)


def _rust_pointer_width(profile):
    width = 32 if profile.abi == 'ILP32' else 64
    return f'target_pointer_width="{width}"'


def _rust_codegen_flags(profile):
    overflow = 'yes' if profile.rust_overflow_checks else 'no'
    return ['-C', f'overflow-checks={overflow}', '-C', f'panic={profile.rust_panic}']


def _jsonrun(r):
    return {**r,'stdout':r['stdout'].decode(errors='replace'),'stderr':r['stderr'].decode(errors='replace')}


def native_verification_tool(language, flags, *, timeout=20):
    """Select a compiler that can link and execute a trivial instrumented program.

    Never retry the user's program after a compile error and never silently drop
    requested instrumentation. Return probe evidence for the certificate.
    """
    candidates = {'c': ('clang', 'gcc'), 'cpp': ('clang++', 'g++')}[language]
    evidence = []
    with tempfile.TemporaryDirectory(prefix='migration-tool-probe-') as tmp:
        source = Path(tmp) / ('probe.c' if language == 'c' else 'probe.cpp')
        source.write_text(
            'static int checked(const int *p, int n) __attribute__((nonnull(1)));\n'
            'static int checked(const int *p, int n) { return *p + n; }\n'
            'int main(void) { int value = 1; const int *volatile p = &value; return checked(p, -1); }\n',
            encoding='utf-8',
        )
        exe = Path(tmp) / 'probe.exe'
        for candidate in candidates:
            tool = shutil.which(candidate)
            if not tool:
                evidence.append({'tool': candidate, 'status': 'missing'})
                continue
            exe.unlink(missing_ok=True)
            try:
                result = _run([tool, *flags, str(source), *sanitizer_libraries(tool, flags), '-o', str(exe)], cwd=tmp, timeout=timeout)
            except SemanticError as exc:
                evidence.append({'tool': tool, 'status': 'execution_failed', 'detail': str(exc)})
                continue
            item = {'tool': tool, 'compile': _jsonrun(result)}
            evidence.append(item)
            if result['returncode'] == 0 and not result['timeout']:
                try:
                    run = _run([str(exe)], cwd=tmp, timeout=timeout)
                except SemanticError as exc:
                    item['execute'] = {'status': 'execution_failed', 'detail': str(exc)}
                    continue
                item['execute'] = _jsonrun(run)
                if run['returncode'] == 0 and not run['timeout']:
                    return tool, evidence
    return None, evidence


def differential_verify(source_code, target_code, source: SemanticProfile, target: SemanticProfile, cases, *,
                        trusted=False, timeout=5, sanitize=True, fuzz=None):
    """Compile standalone programs and compare exit code/stdout/stderr exactly.
    Cases are stdin strings. Trusted source only; this is not a sandbox.
    No claim of proof or observation of uninstrumented undefined behavior."""
    if not trusted: raise SemanticError('TRUST_REQUIRED','native execution requires trusted code')
    cases=list(cases)
    if (not cases and fuzz is None) or any(not isinstance(s,str) for s in cases):
        raise SemanticError('CASES_INVALID','nonempty stdin strings required')
    if type(timeout) not in (int,float) or not 0<timeout<=120: raise SemanticError('TIMEOUT_INVALID',str(timeout))
    cert={'source_sha256':hashlib.sha256(source_code.encode()).hexdigest(),'target_sha256':hashlib.sha256(target_code.encode()).hexdigest(),'source_profile':source.describe(),'target_profile':target.describe(),'compiler_runs':{},'cases':[],'status':'NOT_VERIFIED','proof':False,'comparison':'exact stdout/stderr bytes and exit code; nonzero/timeout is inconclusive','limitations':['trusted code only; subprocess timeout is not isolation','sanitizers do not detect every undefined behavior','only supplied inputs and observables tested','ABI profile is caller-provided; cross-target verification not supported']}
    with tempfile.TemporaryDirectory(prefix='migration_verify_') as tmp:
        exes=[]
        for label,code,p in [('source',source_code,source),('target',target_code,target)]:
            probes = []
            suffix={'c':'.c','cpp':'.cpp','rust':'.rs'}[p.language]; f=Path(tmp)/(label+suffix); f.write_text(code,encoding='utf-8'); exe=Path(tmp)/(label+'.exe'); exes.append(str(exe))
            if p.language=='rust':
                if p.rust_overflow_checks is None or p.rust_panic is None: raise SemanticError('BUILD_PROFILE_REQUIRED','Rust effective overflow and panic config required')
                flags = ['--edition=2021', *_rust_codegen_flags(p)]
            else:
                flags=['-std=c17' if p.language=='c' else '-std=c++20','-Wall','-Wextra','-Werror']
                if os.name=='nt': flags+=['-D_CRT_SECURE_NO_WARNINGS']   # Windows' own headers call scanf deprecated
                if p.signed_wrap: flags+=['-fwrapv']
                if sanitize: flags+=['-fsanitize=undefined','-fno-sanitize-recover=undefined']
            if p.language != 'rust':
                tool, probes = native_verification_tool(p.language, flags, timeout=max(20, timeout))
            else:
                tool = shutil.which('rustc')
            if tool is None:
                cert['status'] = 'TOOL_UNAVAILABLE'
                cert['compiler_runs'][label] = {'probes': probes, 'flags': flags}
                cert['certificate_digest'] = digest(cert)
                return cert
            if p.language!='rust':
                mrun=_run([tool,*flags,'-dM','-E','-x','c' if p.language=='c' else 'c++','-'],cwd=tmp,input_bytes=b'',timeout=timeout)
                macros=dict(re.findall(r'^#define (\w+) ([0-9]+)$',mrun['stdout'].decode(errors='replace'),re.M))
                expected={'__CHAR_BIT__':8,'__SIZEOF_INT__':4,'__SIZEOF_LONG__':8 if p.abi=='LP64' else 4,'__SIZEOF_POINTER__':4 if p.abi=='ILP32' else 8,'__SIZEOF_SHORT__':2,'__SIZEOF_LONG_LONG__':8}
                if mrun['returncode']!=0 or any(macros.get(k)!=str(v) for k,v in expected.items()):
                    cert['status']='ABI_MISMATCH'; cert['compiler_runs'][label]={'expected':expected,'observed':{k:macros.get(k) for k in expected}}; cert['certificate_digest']=digest(cert); return cert
            else:
                cfg=_run([tool,'--print','cfg'],timeout=timeout)
                if cfg['returncode'] != 0 or _rust_pointer_width(p) not in cfg['stdout'].decode(errors='replace').splitlines():
                    cert['status']='ABI_MISMATCH'; cert['certificate_digest']=digest(cert); return cert
            version=_run([tool,'--version'],timeout=timeout)
            r=_run([tool,*flags,str(f),*sanitizer_libraries(tool,flags),'-o',str(exe)],cwd=tmp,timeout=max(20,timeout))
            cert['compiler_runs'][label]={'tool':tool,'version':version['stdout'].decode(errors='replace'),'flags':flags,'probes':probes,**_jsonrun(r)}
            if r['returncode']!=0: cert['status']='COMPILE_FAILED'; cert['certificate_digest']=digest(cert); return cert
        def evaluate_case(case):
            runs=[]
            for exe in exes:
                with tempfile.TemporaryDirectory(dir=tmp,prefix='case_') as cwd:
                    runs.append(_run([exe],cwd=cwd,input_bytes=case.encode(),timeout=timeout))
            a,b=runs
            good=all(r['returncode']==0 and not r['timeout'] for r in (a,b))
            lines=[r['stdout'].replace(b'\r\n',b'\n') if os.name=='nt' and p.language!='rust' else r['stdout'] for r,p in zip(runs,(source,target))]   # C on Windows ends each line with CR LF
            match=good and lines[0]==lines[1] and a['stderr']==b['stderr']
            return {'stdin':case,'status':'MATCH' if match else 'MISMATCH' if good else 'INCONCLUSIVE','source':_jsonrun(a),'target':_jsonrun(b),'source_stdout_sha256':hashlib.sha256(a['stdout']).hexdigest(),'target_stdout_sha256':hashlib.sha256(b['stdout']).hexdigest()}
        cert['cases'].extend(evaluate_case(case) for case in cases)
        if fuzz is not None:
            cert['fuzz'] = fuzz(evaluate_case)
        evidence = {case['status'] for case in cert['cases']}
        if fuzz is not None: evidence.add(cert['fuzz']['status'])
        cert['status']='MISMATCH' if 'MISMATCH' in evidence else 'INCONCLUSIVE' if evidence!={'MATCH'} else 'TESTED_EQUIVALENT'
    cert['certificate_digest']=digest(cert)
    return cert
