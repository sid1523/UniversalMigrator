"""Extract the supported scalar subset from Clang AST evidence."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .native_tools import _run, _tool
from .scalar_ir import (
    BIT,
    BOOL,
    CMP,
    OPS,
    SHIFTS,
    Expr,
    FunctionIR,
    IntegerType,
    Parameter,
    SemanticError,
    SemanticProfile,
    Span,
    ident,
    validate_ir,
)


def _clang_type(node, profile):
    q=node.get('type',{}); s=q.get('desugaredQualType',q.get('qualType',''))
    # Signedness of plain char is deliberately not inferred.
    widths={'signed char':(8,True),'unsigned char':(8,False),'short':(16,True),'short int':(16,True),'unsigned short':(16,False),'unsigned short int':(16,False),'int':(32,True),'unsigned int':(32,False),'long':(64 if profile.abi=='LP64' else 32,True),'long int':(64 if profile.abi=='LP64' else 32,True),'unsigned long':(64 if profile.abi=='LP64' else 32,False),'unsigned long int':(64 if profile.abi=='LP64' else 32,False),'long long':(64,True),'long long int':(64,True),'unsigned long long':(64,False),'unsigned long long int':(64,False)}
    if s in ('bool','_Bool'): return BOOL
    if s not in widths: raise SemanticError('CLANG_TYPE_UNSUPPORTED',s)
    return IntegerType(*widths[s])


def clang_extract(path, profile: SemanticProfile, function_names, *, bounds=None, include_dirs=(), defines=(), compiler=None, trusted=False, timeout=30):
    """Extract selected scalar functions with Clang JSON AST. Supported body is
    one return expression, no calls, memory accesses, overloaded operators, macros
    in expressions, globals, control flow or side effects. Input files trusted only.
    ABI is checked against compiler predefined macros. No compile DB replay."""
    if not trusted: raise SemanticError('TRUST_REQUIRED','compiler execution requires trusted project input')
    if profile.language not in ('c','cpp'): raise SemanticError('FRONTEND_UNSUPPORTED',profile.language)
    from universal_migrator.io import read_bounded_bytes
    raw_path=Path(path)
    data=read_bounded_bytes(raw_path, 4*1024*1024, reject_links=True, error_cls=lambda m: SemanticError('SOURCE_UNSUPPORTED', m))
    path=raw_path.resolve(); names=list(function_names); bounds=bounds or {}
    if not names or len(names)!=len(set(names)): raise SemanticError('FUNCTION_SELECTION_INVALID','explicit unique function names required')
    for name in names: ident(name)
    exe=_tool(compiler or ('clang' if profile.language=='c' else 'clang++'))
    args=[exe,'-x','c' if profile.language=='c' else 'c++','-std=c17' if profile.language=='c' else '-std=c++20']
    if profile.signed_wrap: args+=['-fwrapv']
    for d in include_dirs: args+=['-I',str(Path(d).resolve())]
    for d in defines:
        if not isinstance(d,str) or d.startswith('_') or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*(?:=[A-Za-z_0-9+.-]+)?',d): raise SemanticError('DEFINE_UNSUPPORTED',repr(d))
        args+=['-D'+d]
    def run(a,stdin=None):
        r=_run(a,cwd=path.parent,timeout=timeout,input_bytes=stdin)
        if r['returncode']!=0: raise SemanticError('CLANG_FAILED',r['stderr'].decode(errors='replace')[:4000])
        return r['stdout']
    macros=run(args+['-dM','-E','-'],b'').decode(errors='replace')
    m=dict(re.findall(r'^#define (\w+) ([0-9]+)$',macros,re.M))
    want={'__CHAR_BIT__':8,'__SIZEOF_SHORT__':2,'__SIZEOF_INT__':4,'__SIZEOF_LONG__':8 if profile.abi=='LP64' else 4,'__SIZEOF_LONG_LONG__':8,'__SIZEOF_POINTER__':4 if profile.abi=='ILP32' else 8}
    if any(m.get(k)!=str(v) for k,v in want.items()): raise SemanticError('ABI_MISMATCH',str(want))
    ast=json.loads(run(args+['-fsyntax-only','-Xclang','-ast-dump=json',str(path)]))
    if read_bounded_bytes(path, 4*1024*1024, error_cls=lambda m: SemanticError('SOURCE_CHANGED', m))!=data: raise SemanticError('SOURCE_CHANGED',str(path))
    def span(n):
        r=n.get('range',{}); a=r.get('begin',{}); b=r.get('end',{})
        if any(k in a or k in b for k in ('spellingLoc','expansionLoc','includedFrom')): raise SemanticError('MACRO_OR_HEADER_REQUIRES_REVIEW',n.get('kind',''))
        for loc in (a,b):
            if 'file' in loc and Path(loc['file']).resolve()!=path: raise SemanticError('EXTERNAL_SOURCE_LOCATION',str(loc))
        if 'offset' not in a or 'offset' not in b: raise SemanticError('SOURCE_LOCATION_UNKNOWN',n.get('kind',''))
        end=b['offset']+b.get('tokLen',0)
        if not 0<=a['offset']<=end<=len(data): raise SemanticError('SOURCE_LOCATION_UNKNOWN',str(r))
        return Span(str(path),a['offset'],end)
    # Clang omits repeated file fields. Track top-level provenance conservatively.
    selected={name:[] for name in names}; current_file=None
    for n in ast.get('inner',[]):
        loc=n.get('loc',{})
        if 'file' in loc: current_file=Path(loc['file']).resolve()
        if n.get('kind')!='FunctionDecl' or n.get('name') not in selected: continue
        if not any(c.get('kind')=='CompoundStmt' for c in n.get('inner',[])): continue
        if current_file!=path or 'includedFrom' in loc or 'expansionLoc' in loc: raise SemanticError('EXTERNAL_FUNCTION_REQUIRES_REVIEW',n['name'])
        selected[n['name']].append(n)
    result=[]
    for name in names:
        if len(selected[name])!=1: raise SemanticError('FUNCTION_UNRESOLVED_OR_OVERLOADED',name)
        n=selected[name][0]; sp=span(n); children=n.get('inner',[])
        if n.get('variadic') or n.get('storageClass') or n.get('inline') or n.get('constexpr') or any(x.get('kind','').endswith('Attr') for x in children):
            raise SemanticError('FUNCTION_CONTRACT_UNSUPPORTED',name)
        if any(x.get('kind') not in ('ParmVarDecl','CompoundStmt') for x in children): raise SemanticError('FUNCTION_CONTRACT_UNSUPPORTED',name)
        ps=[]; ids={}
        for p in children:
            if p['kind']!='ParmVarDecl': continue
            if p.get('inner'): raise SemanticError('PARAMETER_CONTRACT_UNSUPPORTED',str(p.get('name')))
            pn=ident(p.get('name')); t=_clang_type(p,profile);
            if p['type'].get('desugaredQualType',p['type']['qualType']) in ('bool','_Bool'): raise SemanticError('BOOLEAN_ABI_UNSUPPORTED',pn)
            ids[p['id']]=pn; ps.append(Parameter(pn,t,bounds.get(name,{}).get(pn)))
        if set(bounds.get(name,{}))-set(ids.values()): raise SemanticError('DOMAIN_UNKNOWN_PARAMETER',name)
        compound=next(x for x in children if x['kind']=='CompoundStmt'); stmts=compound.get('inner',[])
        ret=_clang_type({'type':{'qualType':n['type']['qualType'].split(' (',1)[0]}},profile)
        if n['type']['qualType'].split(' (',1)[0] in ('bool','_Bool'): raise SemanticError('BOOLEAN_ABI_UNSUPPORTED',name)
        def expr(x,env):
            k=x.get('kind'); spx=span(x); t=_clang_type(x,profile); ch=x.get('inner',[])
            if k=='IntegerLiteral': return Expr('literal',t,value=int(x['value']),span=spx)
            if k=='CXXBoolLiteralExpr': return Expr('literal',BOOL,value=int(x['value']),span=spx)
            if k=='DeclRefExpr':
                ref=x.get('referencedDecl',{}); rid=ref.get('id')
                if rid not in env: raise SemanticError('NON_LOCAL_REFERENCE',str(ref.get('name')))
                return env[rid]
            if k in ('ParenExpr','ImplicitCastExpr','CStyleCastExpr','CXXStaticCastExpr') and len(ch)==1:
                inner=expr(ch[0],env); cast=x.get('castKind')
                if k=='ParenExpr' or cast in ('LValueToRValue','NoOp'):
                    if inner.type!=t: raise SemanticError('CAST_UNSUPPORTED',str(cast))
                    return inner
                if cast=='IntegralCast': return Expr('cast',t,(inner,),span=spx)
                if cast=='IntegralToBoolean': return Expr('ne',BOOL,(inner,Expr('literal',inner.type,value=0)),span=spx)
            if k=='BinaryOperator' and len(ch)==2:
                for ops in (OPS,CMP,BIT,SHIFTS):
                    if x.get('opcode') in ops.values():
                        op=next(o for o,v in ops.items() if v==x['opcode']); return Expr(op,t,tuple(expr(c,env) for c in ch),span=spx)
                if x.get('opcode') in ('&&','||'):
                    a,b=(expr(c,env) for c in ch); b=Expr('ne',t,(b,Expr('literal',b.type,value=0)),span=spx)
                    constant=Expr('literal',t,value=int(x['opcode']=='||'))
                    return Expr('select',t,(a,constant,b) if x['opcode']=='||' else (a,b,constant),span=spx)
            if k=='ConditionalOperator' and len(ch)==3: return Expr('select',t,tuple(expr(c,env) for c in ch),span=spx)
            if k=='UnaryOperator' and len(ch)==1:
                a=expr(ch[0],env)
                if x.get('opcode')=='-': return Expr('sub',t,(Expr('literal',t,value=0,span=spx),a),span=spx)
                if x.get('opcode')=='!': return Expr('eq',t,(a,Expr('literal',a.type,value=0)),span=spx)
            raise SemanticError('CLANG_NODE_UNSUPPORTED',str(k))
        # Bind each local version once so repeated uses do not expand its initializer.
        budget=[2000]
        ordinal=0
        def bind(value, tail, env, variable, location, finish, *, ids=ids):
            nonlocal ordinal
            ordinal+=1
            name=f'v3tmp{ordinal}'
            while name in ids.values():
                ordinal+=1
                name=f'v3tmp{ordinal}'
            body=block(tail,{**env,variable:Expr('parameter',value.type,value=name)},finish)
            return Expr('let',body.type,(value,body),value=name,span=location)
        def local_writes(node,env):
            kind=node.get('kind'); children=node.get('inner',[])
            if kind in ('NullStmt','DeclStmt'):
                return set()
            if kind=='BinaryOperator' and node.get('opcode')=='=' and len(children)==2:
                variable=children[0].get('referencedDecl',{}).get('id')
                return {variable} & env.keys()
            if kind in ('CompoundStmt','IfStmt'):
                groups=[local_writes(child,env) for child in (children if kind=='CompoundStmt' else children[1:])]
                if all(group is not None for group in groups):
                    return set().union(*groups)
            return None
        def block(stmts,env,finish=None,*,budget=budget,name=name):
            budget[0]-=1
            if budget[0]<0 or len(stmts)>100: raise SemanticError('FLOW_COMPLEXITY_LIMIT',name)
            if not stmts:
                if finish is not None: return finish(env)
                raise SemanticError('MISSING_RETURN',name)
            st,*tail=stmts; k=st.get('kind'); ch=st.get('inner',[]); spx=span(st)
            if k=='ReturnStmt' and len(ch)==1:
                return expr(ch[0],env)
            if k=='NullStmt': return block(tail,env,finish)
            if k=='CompoundStmt': return block(ch+tail,dict(env),finish)
            if k=='DeclStmt' and len(ch)==1 and ch[0].get('kind')=='VarDecl':
                v=ch[0]; init=v.get('inner',[]); typ=_clang_type(v,profile)
                if len(init)!=1 or v.get('storageClass') or v.get('tls') or v.get('constexpr'): raise SemanticError('LOCAL_CONTRACT_UNSUPPORTED',str(v.get('name')))
                value=expr(init[0],env)
                if value.type!=typ: raise SemanticError('LOCAL_TYPE_MISMATCH',str(v.get('name')))
                return bind(value,tail,env,v['id'],spx,finish)
            if k=='BinaryOperator' and st.get('opcode')=='=' and len(ch)==2 and ch[0].get('kind')=='DeclRefExpr':
                rid=ch[0].get('referencedDecl',{}).get('id')
                if rid not in env: raise SemanticError('NON_LOCAL_ASSIGNMENT',name)
                value=expr(ch[1],env)
                if value.type!=env[rid].type: raise SemanticError('LOCAL_TYPE_MISMATCH',name)
                return bind(value,tail,env,rid,spx,finish)
            if k=='IfStmt' and len(ch) in (2,3) and not any(st.get(x) for x in ('hasInit','hasVar','isConstexpr','isConsteval')):
                cond=expr(ch[0],env)
                arms=[ch[1:2],ch[2:]]
                changes=[local_writes(arm[0],env) if arm else set() for arm in arms]
                if all(change is not None for change in changes):
                    merged=set().union(*changes)
                    if len(merged)<=1:
                        variable=next(iter(merged),None)
                        def result(scope):
                            return scope[variable] if variable is not None else Expr('literal',BOOL,value=0)
                        yes,no=(block(arm,dict(env),result) for arm in arms)
                        branch=Expr('select',yes.type,(cond,yes,no),span=spx)
                        if variable is not None: return bind(branch,tail,env,variable,spx,finish)
                        out=block(tail,env,finish)
                        return Expr('sequence',out.type,(branch,out),span=spx)
                yes,no=(block(arm+tail,dict(env),finish) for arm in arms)
                if yes.type!=no.type: raise SemanticError('BRANCH_TYPE_MISMATCH',name)
                return Expr('select',yes.type,(cond,yes,no),span=spx)
            raise SemanticError('CLANG_STATEMENT_UNSUPPORTED',str(k))
        env={rid:Expr('parameter',p.type,value=p.name) for rid,p in zip(ids,ps)}
        body=block(stmts,env)
        fn=FunctionIR(name,tuple(ps),ret,body,profile,sp,hashlib.sha256(data).hexdigest(),'clang_syntax_checked'); validate_ir(fn); result.append(fn)
    return result
