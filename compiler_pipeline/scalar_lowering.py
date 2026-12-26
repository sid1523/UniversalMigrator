"""Interval checks and target emission for fixed-width scalar IR."""
from __future__ import annotations

import hashlib

from .scalar_ir import (
    BIT,
    CMP,
    IR_VERSION,
    OPS,
    SHIFTS,
    FunctionIR,
    IntegerType,
    OverflowMode,
    SemanticError,
    SemanticProfile,
    _compare,
    _interval,
    _sem,
    artifact_digest,
    provenance_digest,
    semantic_digest,
    validate_ir,
)


def _refine(cond, env, truth):
    # Refine only direct parameter-to-literal comparisons; never infer through casts.
    if cond.kind not in CMP: return env
    a,b=cond.args; op=cond.kind
    if a.kind=='literal' and b.kind=='parameter':
        a,b=b,a; op={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq','ne':'ne'}[op]
    if a.kind!='parameter' or b.kind!='literal': return env
    if not truth: op={'lt':'ge','le':'gt','gt':'le','ge':'lt','eq':'ne','ne':'eq'}[op]
    lo,hi=env[a.value]; v=b.value
    if op=='lt': hi=min(hi,v-1)
    elif op=='le': hi=min(hi,v)
    elif op=='gt': lo=max(lo,v+1)
    elif op=='ge': lo=max(lo,v)
    elif op=='eq': lo=max(lo,v); hi=min(hi,v)
    elif op=='ne':
        if lo==v: lo+=1
        if hi==v: hi-=1
    if lo>hi: return None
    return {**env,a.value:(lo,hi)}


def _range(op,x,y):
    a,b=x; c,d=y
    if op=='add': return a+c,b+d
    if op=='sub': return a-d,b-c
    if op=='mul':
        v=[a*c,a*d,b*c,b*d]; return min(v),max(v)
    # conservative: for division/remainder with nonzero divisor, abs(result) <= abs(numerator)
    m=max(abs(a),abs(b))
    if op=='rem': m=max(0,min(m,max(abs(c),abs(d))-1))
    return (-m if a<0 or (op=='div' and c<0) else 0,m)


def _span_dict(span):
    return {'file': span.file, 'start': span.start, 'end': span.end} if span is not None else None


def _native_type(t,lang):
    if lang=='rust': return t.id
    if t.width==128: raise SemanticError('TARGET_TYPE_UNSUPPORTED','portable C/C++ has no required 128-bit integer')
    return ('std::' if lang=='cpp' else '') + ('int' if t.signed else 'uint') + str(t.width)+'_t'


def _literal(t,v,lang):
    if lang=='rust': return f'({v}{t.id})'
    # Decimal negative minima cannot be expressed as a positive signed literal.
    n=_native_type(t,lang)
    if v==t.lo and t.signed: return f'(({n})(-{abs(v)-1}LL - 1LL))'
    return f'(({n})({v}{"LL" if t.signed else "ULL"}))'


def lower_function(fn: FunctionIR, target: SemanticProfile, *, strict=True, private=False):
    """Prove totality over declared ranges by interval analysis. No unchecked
    source-UB or panic paths emitted in strict mode. Non-strict output is a
    conditional preview, not verified code. Unsupported contracts still reject."""
    params=validate_ir(fn); obligations=[]; provenance=[]; lang=target.language; helpers={}; temporaries=0
    bindings={}
    def helper(t,op,mode):
        name=f'mig3_{mode}_{op}_{t.id}'
        if name==fn.name or name in params: raise SemanticError('HELPER_NAME_COLLISION',name)
        if name in helpers: return name
        n=_native_type(t,lang); ut=_native_type(IntegerType(t.width,False),lang); wide=_native_type(IntegerType(max(32,t.width),False),lang)
        hi=_literal(t,t.hi,lang); lo=_literal(t,t.lo,lang); umax=_literal(IntegerType(t.width,False),(1<<t.width)-1,lang)
        if mode=='wrapping':
            operation=f'(({ut})(({wide})(({ut})a) {OPS[op]} ({wide})(({ut})b)))'
            if t.signed: body=f'{ut} u = {operation}; return u <= ({ut}){hi} ? ({n})u : ({n})(-1 - ({n})({umax} - u));'
            else: body=f'return {operation};'
        elif mode=='saturating':
            if not t.signed:
                check={'add':f'a > {hi} - b','sub':'a < b','mul':f'b != 0 && a > {hi} / b'}[op]
                clamp=lo if op=='sub' else hi
                body=f'if ({check}) return {clamp}; return ({n})(a {OPS[op]} b);'
            else:
                if op=='add': checks=f'if (b > 0 && a > {hi} - b) return {hi}; if (b < 0 && a < {lo} - b) return {lo};'
                elif op=='sub': checks=f'if (b < 0 && a > {hi} + b) return {hi}; if (b > 0 && a < {lo} + b) return {lo};'
                else: checks=f'if (a > 0 && b > 0 && a > {hi} / b) return {hi}; if (a > 0 && b < 0 && b < {lo} / a) return {lo}; if (a < 0 && b > 0 && a < {lo} / b) return {lo}; if (a < 0 && b < 0 && a < {hi} / b) return {hi};'
                body=f'{checks} return ({n})(a {OPS[op]} b);'
        else: raise SemanticError('HELPER_MODE_UNSUPPORTED',mode)
        helpers[name]=f'static inline {n} {name}({n} a, {n} b) {{ {body} }}\n'
        return name
    def require(code,e,why):
        item={'code':code,'reason':why,'span':_span_dict(e.span)}
        if strict: raise SemanticError(code,why)
        obligations.append(item)
    def discard(expression):
        return f'let _ = {expression};' if lang=='rust' else f'(void)({expression});'
    def emit(e,env,statements):
        nonlocal temporaries
        t=e.type; n=_native_type(t,lang)
        if e.kind=='literal': return _literal(t,e.value,lang),(e.value,e.value)
        if e.kind=='parameter': return bindings.get(e.value,e.value),env[e.value]
        a,x=emit(e.args[0],env,statements); rule='value_preserving_cast'
        if e.kind=='let':
            temporaries+=1
            name=f'mig3_local_{temporaries}'
            initial_type=_native_type(e.args[0].type,lang)
            statements.append(f'let {name}: {initial_type} = {a};' if lang=='rust' else f'{initial_type} {name} = {a};')
            statements.append(discard(name))
            bindings[e.value]=name
            try: return emit(e.args[1],{**env,e.value:x},statements)
            finally: del bindings[e.value]
        if e.kind=='select':
            branches=[]
            for truth,child in zip((True,False),e.args[1:]):
                sub=_refine(e.args[0],env,truth)
                if sub is None or (truth and x==(0,0)) or (not truth and not x[0]<=0<=x[1]): branches.append(None)
                else:
                    setup=[]
                    branch,ranges=emit(child,sub,setup)
                    branches.append((branch,ranges,setup))
            if branches[0] is None and branches[1] is None: raise SemanticError('UNREACHABLE_IR','both branches unreachable')
            if None in branches:
                # Condition is still evaluated (it can have arithmetic obligations).
                b,r,setup=next(v for v in branches if v is not None)
                if setup:
                    statements.extend((discard(a),*setup))
                    return b,r
                code=f'{{ let _ = {a}; {b} }}' if lang=='rust' else f'((void)({a}), ({b}))'
                return code,r
            (b,y,yes),(c,z,no)=branches
            if lang=='rust':
                code=f'(if ({a}) != 0 {{ {" ".join(yes)} {b} }} else {{ {" ".join(no)} {c} }})'
            elif yes or no:
                temporaries+=1
                code=f'mig3_select_{temporaries}'
                statements.append(f'{n} {code};')
                statements.append(f'if (({a}) != 0) {{ {" ".join(yes)} {code} = {b}; }} '
                                  f'else {{ {" ".join(no)} {code} = {c}; }}')
            else:
                code=f'(({a}) != 0 ? ({b}) : ({c}))'
            bounds=(min(y[0],z[0]),max(y[1],z[1]))
            provenance.append({'rule':'select','source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
            return code,bounds
        if e.kind=='sequence':
            statements.append(discard(a))
            code,bounds=emit(e.args[1],env,statements)
            provenance.append({'rule':'sequence','source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
            return code,bounds
        if e.kind in CMP:
            b,y=emit(e.args[1],env,statements)
            code=f'((({a}) {CMP[e.kind]} ({b})) as {n})' if lang=='rust' else f'(({n})(({a}) {CMP[e.kind]} ({b})))'
            if x[0]==x[1] and y[0]==y[1]:
                v=int(_compare(e.kind,x[0],y[0])); bounds=(v,v)
            else:
                bounds=(0,1)
            provenance.append({'rule':'comparison','source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
            return code,bounds
        if e.kind in BIT:
            b,y=emit(e.args[1],env,statements)
            code=f'(({a}) {BIT[e.kind]} ({b}))'
            if lang!='rust':
                if t.signed: raise SemanticError('TARGET_BITWISE_UNSUPPORTED','signed bitwise representation not established')
                code=f'(({n}){code})'
            bounds=(t.lo,t.hi)
            provenance.append({'rule':'bitwise','source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
            return code,bounds
        if e.kind in SHIFTS:
            b,y=emit(e.args[1],env,statements)
            if not 0 <= y[0] <= y[1] < t.width:
                raise SemanticError('SHIFT_COUNT_UNDEFINED','shift amount is not proven within integer width')
            if t.signed and (fn.source.language!='rust' or lang!='rust') and (
                    x[0]<0 or (e.kind=='shl' and x[1]<<y[1]>t.hi)):
                raise SemanticError('SIGNED_SHIFT_UNRESOLVED','signed shift outside portable subset')
            if lang=='rust':
                code=f'(({a}) {SHIFTS[e.kind]} ({b}))'
            else:
                operand = a
                if not t.signed and t.width<32:
                    operand = f'(({_native_type(IntegerType(32,False),lang)})({a}))'
                code=f'(({n})(({operand}) {SHIFTS[e.kind]} ({b})))'
            bounds=(t.lo,t.hi)
            provenance.append({'rule':'shift','source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
            return code,bounds
        if e.kind=='cast':
            fits=t.lo<=x[0] and x[1]<=t.hi
            if not fits and t.signed and (fn.source.language=='c' or lang=='c'):
                require('SIGNED_CONVERSION_UNRESOLVED',e,'signed narrowing requires an implementation-specific conversion proof')
            if not fits: rule='modulo_cast'
            code=f'(({a}) as {n})' if lang=='rust' else f'(({n})({a}))'
            bounds=x if fits else (t.lo,t.hi)
        else:
            b,y=emit(e.args[1],env,statements); s=_sem(e,fn.source)
            if e.kind in ('div','rem'):
                if y[0]<=0<=y[1]: require('DIVISOR_MAY_BE_ZERO',e,'nonzero divisor not established')
                if t.signed and x[0]<=t.lo<=x[1] and y[0]<=-1<=y[1]:
                    require('DIVISION_OVERFLOW_POSSIBLE',e,'MIN / -1 and MIN % -1 require explicit handling')
            raw=_range(e.kind,x,y); fits=t.lo<=raw[0] and raw[1]<=t.hi
            if e.kind in ('div','rem'):
                # Once the exceptional division cases are excluded, the result fits.
                fits=True; raw=(max(t.lo,raw[0]),min(t.hi,raw[1]))
            if not fits and s.overflow in (OverflowMode.UNDEFINED,OverflowMode.CHECKED):
                require('SOURCE_OVERFLOW_POSSIBLE',e,'source overflow or panic cannot be ruled out over declared domain')
            if e.kind in ('div','rem') and e.semantics is not None and s.overflow in (OverflowMode.SATURATING,OverflowMode.WRAPPING):
                raise SemanticError('DIVISION_CONTRACT_UNSUPPORTED','explicit wrapping/saturating division not lowered')
            if s.overflow in (OverflowMode.WRAPPING,OverflowMode.SATURATING) and not fits:
                if lang=='rust':
                    code=f'({a}).{s.overflow.value}_{e.kind}({b})'; rule=s.overflow.value+'_arithmetic'
                elif s.overflow==OverflowMode.WRAPPING and not t.signed and t.width>=32:
                    code=f'(({a}) {OPS[e.kind]} ({b}))'; rule='native_wrapping_arithmetic'
                else:
                    h=helper(t,e.kind,s.overflow.value); code=f'{h}({a}, {b})'; rule=s.overflow.value+'_portable_helper'
            else:
                code=f'(({a}) {OPS[e.kind]} ({b}))'; rule='range_safe_arithmetic' if fits else 'conditional_arithmetic'
                if lang!='rust': code=f'(({n}){code})'
            bounds=raw if fits else (t.lo,t.hi)
        provenance.append({'rule':rule,'source_span':_span_dict(e.span),'target_fragment':code,'result_bounds':list(bounds)})
        return code,bounds
    statements=[]
    body,bounds=emit(fn.body,{k:_interval(p.type,p.bounds) for k,p in params.items()},statements)
    prelude=''.join('    '+line+'\n' for line in statements)
    args=', '.join(f'{p.name}: {_native_type(p.type,lang)}' if lang=='rust' else f'{_native_type(p.type,lang)} {p.name}' for p in fn.parameters)
    rt=_native_type(fn.returns,lang)
    if lang=='rust': code=f'{"" if private else "pub "}fn {fn.name}({args}) -> {rt} {{\n{prelude}    {body}\n}}\n'
    else:
        if not args and lang=='c': args='void'
        code=f'{"static inline " if private else ""}{rt} {fn.name}({args}) {{\n{prelude}    return {body};\n}}\n'
    imports=[] if lang=='rust' else ['#include <cstdint>' if lang=='cpp' else '#include <stdint.h>']
    prefix='\n'.join(imports)+('\n\n' if imports else '')
    header_text = prefix + ''.join(helpers.values())
    body_offset = len(header_text)
    full = header_text + code
    # Byte ranges in the emitted UTF-8 function body (excluding helper preamble).
    # Repeated fragments are represented as candidates rather than claiming uniqueness.
    if len(full)>262144 or len(provenance)*len(full)>8_000_000:
        raise SemanticError('EMISSION_COMPLEXITY_LIMIT',fn.name)
    matches={}; total_candidates=0
    for p in provenance:
        frag=p['target_fragment']
        if frag not in matches:
            if frag:
                positions=[]
                step=len(frag)
                pos=code.find(frag)
                while pos!=-1:
                    positions.append([body_offset + pos, body_offset + pos + step])
                    pos=code.find(frag, pos + step)
                matches[frag]=positions
            else:
                matches[frag]=[[body_offset + idx, body_offset + idx] for idx in range(len(code) + 1)]
        total_candidates+=len(matches[frag])
        if total_candidates>100000:
            raise SemanticError('EMISSION_COMPLEXITY_LIMIT',fn.name)
        p['target_byte_candidates']=matches[frag]
    ir_hash=semantic_digest(fn)
    code_hash=hashlib.sha256(full.encode()).hexdigest()
    return {'ir_version':IR_VERSION,'code':full,'imports':imports,'helpers':helpers,'definition':code,'requirements':obligations,'fidelity':'conditional' if obligations else 'model_only_uncompiled_source' if fn.source_validation=='rust_subset_parsed_not_compiled' else 'interval_verified_defined_domain',
            'domain':{k:list(_interval(p.type,p.bounds)) for k,p in params.items()},'result_bounds':list(bounds),'source_profile':fn.source.describe(),'target_profile':target.describe(),
            'provenance':provenance,'ir_digest':ir_hash,'semantic_digest':ir_hash,'provenance_digest':provenance_digest(fn,provenance),'artifact_digest':artifact_digest({'code':code_hash}),'source_digest':fn.source_digest,'source_validation':fn.source_validation,'code_digest':code_hash,
            'limitations':['pure fixed-width scalar structured control flow only; no observable memory effects','domain restrictions are caller preconditions, not runtime guards','interval analysis is not a proof of native compiler correctness','ABI, external effects and whole-program equivalence not established']}
