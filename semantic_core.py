"""Compatibility API and native differential verification for fixed-width semantics."""
from __future__ import annotations
from pathlib import Path
import hashlib
import os
import re
import shutil
import tempfile
from compiler_pipeline.clang_scalar import _clang_type as _clang_type, clang_extract as clang_extract
from compiler_pipeline.native_project import (
    discover_project as discover_project,
    profile_from_flags as profile_from_flags,
    write_cargo_project as write_cargo_project,
)
from compiler_pipeline.native_tools import _run, _tool as _tool, sanitizer_libraries
from compiler_pipeline.ownership_evidence import (
    AllocationFacts as AllocationFacts,
    analyze_ownership as analyze_ownership,
)
from compiler_pipeline.scalar_ir import (
    IR_VERSION as IR_VERSION,
    LANGUAGES as LANGUAGES,
    SemanticError,
    OverflowMode as OverflowMode,
    DivisionMode as DivisionMode,
    IntegerType as IntegerType,
    SemanticProfile as SemanticProfile,
    IntegerSemantics as IntegerSemantics,
    Span as Span,
    Expr as Expr,
    Extension as Extension,
    Parameter as Parameter,
    FunctionIR as FunctionIR,
    OPS as OPS,
    SHIFTS as SHIFTS,
    CMP as CMP,
    BIT as BIT,
    BOOL as BOOL,
    _RESERVED as _RESERVED,
    ident as ident,
    digest,
    semantic_digest as semantic_digest,
    provenance_digest as provenance_digest,
    artifact_digest as artifact_digest,
    _interval as _interval,
    _trunc as _trunc,
    _raw as _raw,
    _fit as _fit,
    _ir_to_dict as _ir_to_dict,
    _wrap as _wrap,
    _sem as _sem,
    _validate_expr as _validate_expr,
    validate_ir as validate_ir,
    expression_refs as expression_refs,
    evaluate as evaluate,
    integer_result as integer_result,
    java_integer_semantics as java_integer_semantics,
    _compare as _compare,
)
from compiler_pipeline.scalar_lowering import (
    _refine as _refine,
    _range as _range,
    _native_type as _native_type,
    _literal as _literal,
    lower_function as lower_function,
)
from compiler_pipeline.scalar_model_checks import (
    generate_cases as generate_cases,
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
