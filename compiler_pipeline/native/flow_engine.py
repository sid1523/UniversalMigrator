"""V4 structured systems IR: typed mutable locals, loop control and closed calls.
Conservative C/C++ extraction and C/C++/Rust lowering. Trusted local sources only.
Not a general C++ object model, termination proof, or native-code equivalence proof.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import compiler_pipeline.native.semantic_core as s


@dataclass(frozen=True)
class Call:
    slot: str
    symbol: str
    signature: str
    args: tuple[Value,...]
    type: s.IntegerType

@dataclass(frozen=True)
class Value:
    core: s.Expr
    calls: tuple[Call,...] = ()

@dataclass(frozen=True)
class Statement:
    kind: str
    span: s.Span
    name: str = ''
    type: s.IntegerType | None = None
    value: Value | None = None
    body: tuple[Statement,...] = ()
    otherwise: tuple[Statement,...] = ()
    step: tuple[Statement,...] = ()

@dataclass(frozen=True)
class Function:
    name: str
    signature: str
    parameters: tuple[s.Parameter,...]
    returns: s.IntegerType
    body: tuple[Statement,...]
    source: s.SemanticProfile
    span: s.Span
    source_digest: str
    source_validation: str = 'clang_syntax_checked'
    library_rules: tuple[str,...] = ()

@dataclass(frozen=True)
class Program:
    functions: tuple[Function,...]


@dataclass(frozen=True)
class ClangUnit:
    path: Path
    data: bytes
    profile: s.SemanticProfile
    ast: dict


def fail(code,detail) -> NoReturn: raise s.SemanticError(code,str(detail))

def _name(name):
    s.ident(name)
    if name.startswith('v4'): fail('RESERVED_GENERATED_PREFIX',name)
    return name


def selection_name(name):
    if not isinstance(name,str) or not re.fullmatch(r'(?:[A-Za-z_][A-Za-z_0-9]*::)*[A-Za-z_][A-Za-z_0-9]*|\?[A-Za-z0-9_@$?]+',name):
        fail('FUNCTION_SELECTION_INVALID',name)
    return name


def _clang_functions(unit):
    def walk(nodes, namespaces=(), current=None):
        for node in nodes:
            loc = node.get('loc',{})
            if 'file' in loc:
                current = Path(loc['file']).resolve()
            kind, name = node.get('kind'), node.get('name')
            if kind == 'FunctionDecl' and name:
                yield node,'::'.join((*namespaces,name)),current
            elif kind == 'NamespaceDecl' and name:
                yield from walk(node.get('inner',()),(*namespaces,name),current)
            elif kind == 'LinkageSpecDecl':
                yield from walk(node.get('inner',()),namespaces,current)
    return list(walk(unit.ast.get('inner',())))

def prepare_clang_unit(path, profile, *, trusted=False, include_dirs=(), system_include_dirs=(),
                       defines=(), flags=(), standard=None, directory=None, timeout=30):
    from compiler_pipeline.native.build_context import STANDARDS, replay_flag
    if not trusted: fail('TRUST_REQUIRED','Clang processes trusted source only')
    if profile.language not in ('c','cpp'): fail('FLOW_FRONTEND_UNSUPPORTED',profile.language)
    path=Path(path).resolve(); data=path.read_bytes()
    tool=s._tool('clang' if profile.language=='c' else 'clang++')
    standard=standard or ('c17' if profile.language=='c' else 'c++20')
    if standard not in STANDARDS[profile.language]: fail('COMPILE_FLAG_UNSUPPORTED',standard)
    args=[tool,'-x','c' if profile.language=='c' else 'c++','-std='+standard]
    if profile.signed_wrap: args+=['-fwrapv']
    for flag in flags:
        if not replay_flag(flag): fail('COMPILE_FLAG_UNSUPPORTED',flag)
        args.append(flag)
    for d in include_dirs: args+=['-I',str(Path(d).resolve())]
    for d in system_include_dirs: args+=['-isystem',str(Path(d).resolve())]
    for d in defines:
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:=[A-Za-z_0-9+.-]+)?',d): fail('DEFINE_UNSUPPORTED',d)
        args+=['-D'+d]
    def run(argv, stdin=None):
        r=s._run(argv,cwd=directory or path.parent,timeout=timeout,input_bytes=stdin)
        if r['returncode']!=0 or r['timeout']: fail('CLANG_FAILED',r['stderr'].decode(errors='replace')[:4000])
        return r['stdout']
    macros=dict(re.findall(r'^#define (\w+) ([0-9]+)$',run(args+['-dM','-E','-'],b'').decode(),re.M))
    expected={'__CHAR_BIT__':8,'__SIZEOF_SHORT__':2,'__SIZEOF_INT__':4,'__SIZEOF_LONG_LONG__':8,'__SIZEOF_LONG__':8 if profile.abi=='LP64' else 4,'__SIZEOF_POINTER__':4 if profile.abi=='ILP32' else 8}
    if any(macros.get(k)!=str(v) for k,v in expected.items()): fail('ABI_MISMATCH',expected)
    ast=json.loads(run(args+['-fsyntax-only','-Xclang','-ast-dump=json',str(path)]))
    if path.read_bytes()!=data: fail('SOURCE_CHANGED',path)
    return ClangUnit(path, data, profile, ast)


def extract(path, profile, names, *, source_interfaces=None, allow_constant_macros=False,
            linked_selectors=(), **options):
    unit = prepare_clang_unit(path, profile, **options)
    return extract_clang_unit(unit, names, source_interfaces=source_interfaces,
                              allow_constant_macros=allow_constant_macros,linked_selectors=linked_selectors)


def extract_clang_unit(unit, names, *, source_interfaces=None, allow_constant_macros=False,
                       linked_selectors=(), allow_record_parameters=False):
    path, data, profile, ast = unit.path, unit.data, unit.profile, unit.ast
    names=tuple(names)
    if not names or len(set(names))!=len(names): fail('FUNCTION_SELECTION_INVALID',names)
    for name in names: selection_name(name)
    def constant_tree(n):
        # Opt-in only: compiler-expanded, side-effect-free integer constant trees.
        kind=n.get('kind'); children=n.get('inner',[])
        if kind=='IntegerLiteral': return not children
        if kind in ('ParenExpr','ImplicitCastExpr','CStyleCastExpr','UnaryOperator'):
            return len(children)==1 and constant_tree(children[0])
        if kind=='BinaryOperator' and n.get('opcode') in (*s.OPS.values(), *s.CMP.values(), *s.BIT.values(), *s.SHIFTS.values()):
            return len(children)==2 and all(constant_tree(c) for c in children)
        return False
    def span(n):
        a=n.get('range',{}).get('begin',{}); b=n.get('range',{}).get('end',{})
        if any(k in a or k in b for k in ('spellingLoc','expansionLoc','includedFrom')):
            permitted = constant_tree(n) or (n.get('kind')=='ReturnStmt' and len(n.get('inner',[]))==1 and constant_tree(n['inner'][0]))
            if not allow_constant_macros or not permitted:
                fail('MACRO_OR_HEADER_REQUIRES_REVIEW',n.get('kind'))
            a=a.get('expansionLoc',a); b=b.get('expansionLoc',b)
            if any(k in a or k in b for k in ('includedFrom','spellingLoc','expansionLoc','isMacroArgExpansion')):
                fail('MACRO_OR_HEADER_REQUIRES_REVIEW',n.get('kind'))
        if any('file' in loc and Path(loc['file']).resolve()!=path for loc in (a,b)): fail('EXTERNAL_SOURCE_LOCATION',n.get('kind'))
        if 'offset' not in a or 'offset' not in b: fail('SOURCE_LOCATION_UNKNOWN',n.get('kind'))
        e=b['offset']+b.get('tokLen',0)
        if not 0<=a['offset']<=e<=len(data): fail('SOURCE_LOCATION_UNKNOWN',n.get('kind'))
        return s.Span(str(path),a['offset'],e)
    def typ(n): return s._clang_type(n,profile)
    def qt(n): return n.get('type',{}).get('desugaredQualType',n.get('type',{}).get('qualType',''))
    def kids(n): return n.get('inner',[])
    typedefs = {n['name']: qt(n) for n in kids(ast) if n.get('kind') == 'TypedefDecl' and n.get('name')}
    records = {n['name']: n for n in kids(ast) if n.get('kind')=='RecordDecl' and n.get('name')
               and n.get('tagUsed')=='struct' and n.get('completeDefinition')}
    selected={k:[] for k in names}
    functions=_clang_functions(unit)
    declarations={n.get('id'):n for n,_,_ in functions}
    qualified={n.get('id'):name for n,name,_ in functions}
    linked_selectors=frozenset(linked_selectors)
    emitted = {}
    selection = []
    def emitted_name(node, symbol):
        local = _name(node['name'])
        suffix = hashlib.sha256((symbol+'\0'+(node.get('mangledName') or qt(node))).encode()).hexdigest()[:16]
        return f'umflow_{local}_{suffix}'
    for node, symbol, current in functions:
        loc=node.get('loc',{})
        if not any(child.get('kind')=='CompoundStmt' for child in kids(node)):
            continue
        for selector in {symbol,node.get('mangledName')} & selected.keys():
            if current!=path or any(k in loc for k in ('includedFrom','expansionLoc','spellingLoc')):
                fail('EXTERNAL_FUNCTION_REQUIRES_REVIEW',symbol)
            selected[selector].append(node)
    for selector in names:
        if len(selected[selector])!=1:
            fail('FUNCTION_UNRESOLVED_OR_OVERLOADED',selector)
        node,=selected[selector]
        if node['id'] in emitted:
            fail('FUNCTION_SELECTION_INVALID','duplicate declaration selected by multiple names')
        symbol=qualified[node['id']]
        _name(node['name'])
        if symbol == selector == node['name']:
            name=symbol
        else:
            name=emitted_name(node,symbol)
        selection.append((node,name))
        decl=node
        while decl is not None and decl['id'] not in emitted:
            emitted[decl['id']]=name
            decl=declarations.get(decl.get('previousDecl'))
    out=[]
    interfaces={}
    for n,name in selection:
        ch=kids(n)
        if any(n.get(k) for k in ('variadic','storageClass','inline','constexpr','consteval','isDeleted','isInvalid')) or any(c.get('kind') not in ('ParmVarDecl','CompoundStmt') for c in ch): fail('FUNCTION_CONTRACT_UNSUPPORTED',name)
        signature=qt(n); retq=signature.split(' (',1)[0]
        if '(' in retq or 'noexcept' in signature: fail('FUNCTION_CONTRACT_UNSUPPORTED',signature)
        rt=typ({'type':{'qualType':typedefs.get(retq,retq)}})
        env={}; params=[]; count=[0]; callcount=[0]; budget=[0]; library_rules=[]
        record_params={}; record_interfaces=[]; parameter_interfaces=[]; parameter_bools=[]
        def newvar(decl, *, count=count):
            if any(decl.get(k) for k in ('storageClass','tls','constexpr','isInvalid')): fail('LOCAL_CONTRACT_UNSUPPORTED',qt(decl))
            t=typ(decl); count[0]+=1; v=f'v4v{count[0]}'
            return (v,t)
        for p in ch:
            if p.get('kind')!='ParmVarDecl': continue
            if kids(p): fail('PARAMETER_CONTRACT_UNSUPPORTED',name)
            spelling=p['type']['qualType']
            source_name=p.get('name')
            if allow_record_parameters and qt(p).startswith('struct '):
                from compiler_pipeline.native.record_layout import Field, Record
                tag=qt(p).removeprefix('struct ')
                record=records.get(tag)
                if (record is None or not source_name or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',source_name)
                        or not kids(record) or len(kids(record))>32):
                    fail('RECORD_PARAMETER_UNSUPPORTED',tag)
                fields=[]
                projections={}
                for field in kids(record):
                    member=field.get('name')
                    if (field.get('kind')!='FieldDecl' or not member or kids(field) or field.get('isBitfield')
                            or qt(field) in ('bool','_Bool')):
                        fail('RECORD_FIELD_UNSUPPORTED',tag)
                    s.ident(member)
                    v,t=newvar(field)
                    fields.append(Field(member,t.id))
                    projections[member]=(v,t,field['id'])
                    params.append(s.Parameter(v,t))
                    parameter_interfaces.append((source_name+'.'+member,field['type']['qualType']))
                    parameter_bools.append(False)
                record_params[p['id']]=projections
                record_interfaces.append((spelling,Record(tag,tuple(fields))))
                continue
            v,t=newvar(p); env[p['id']]=(v,t)
            is_bool=qt(p) in ('bool','_Bool')
            params.append(s.Parameter(v,t,(0,1) if is_bool else None))
            parameter_interfaces.append((source_name,spelling))
            parameter_bools.append(is_bool)
        def ref(x,scope):
            rid=x.get('referencedDecl',{}).get('id')
            if x.get('kind')!='DeclRefExpr' or rid not in scope: fail('NON_LOCAL_REFERENCE',x.get('referencedDecl',{}).get('name'))
            v,t=scope[rid]; return s.Expr('parameter',t,value=v,span=span(x))
        def expression(x,scope,*,budget=budget,name=name,record_params=record_params,library_rules=library_rules,callcount=callcount):
            calls=[]
            def ex(z,lazy=False):
                budget[0]+=1
                if budget[0]>15000: fail('FLOW_COMPLEXITY_LIMIT',name)
                k=z.get('kind'); sp=span(z); t=typ(z); c=kids(z)
                if k=='IntegerLiteral': return s.Expr('literal',t,value=int(z['value']),span=sp)
                if k=='CXXBoolLiteralExpr': return s.Expr('literal',s.BOOL,value=int(z['value']),span=sp)
                if k=='DeclRefExpr': return ref(z,scope)
                if k=='MemberExpr' and allow_record_parameters and len(c)==1 and not z.get('isArrow'):
                    base=c[0]
                    while base.get('kind')=='ParenExpr' and len(kids(base))==1:
                        base=kids(base)[0]
                    field=record_params.get(base.get('referencedDecl',{}).get('id'),{}).get(z.get('name'))
                    if field is None or base.get('kind')!='DeclRefExpr' or z.get('referencedMemberDecl')!=field[2]:
                        fail('RECORD_FIELD_UNSUPPORTED',z.get('name'))
                    return s.Expr('parameter',field[1],value=field[0],span=sp)
                if k=='CallExpr' and c:
                    if lazy: fail('LAZY_CALL_REQUIRES_REVIEW',name)
                    callee=c[0]
                    if callee.get('kind')=='ImplicitCastExpr' and callee.get('castKind') in ('FunctionToPointerDecay','BuiltinFnToFnPtr') and len(kids(callee))==1: callee=kids(callee)[0]
                    span(callee)
                    r=callee.get('referencedDecl',{})
                    if callee.get('kind')!='DeclRefExpr' or r.get('kind')!='FunctionDecl': fail('INDIRECT_CALL_UNSUPPORTED',name)
                    decl=declarations.get(r.get('id'))
                    from compiler_pipeline.library import lookup, rewrite
                    rule=lookup(r.get('name'),profile)
                    if rule and rule.operation!='review' and decl and decl.get('isImplicit') and any(a.get('kind')=='BuiltinAttr' for a in kids(decl)):
                        arguments=tuple(expression(a,scope) for a in c[1:])
                        if any(a.calls for a in arguments): fail('LIBRARY_EFFECTS_UNSUPPORTED',r.get('name'))
                        replacement=rewrite(r['name'],tuple(a.core for a in arguments),t,profile,sp,compiler_builtin=True)
                        if replacement is not None:
                            library_rules.append(r['name']+':'+rule.operation)
                            return replacement
                    if decl is None or any(decl.get(k) for k in ('storageClass','inline','constexpr','consteval','variadic')) or any(a.get('kind','').endswith('Attr') for a in kids(decl)): fail('CALL_LINKAGE_UNSUPPORTED',r.get('name'))
                    sym=emitted.get(r.get('id'))
                    if sym is None:
                        symbol=qualified.get(r.get('id'))
                        if decl.get('mangledName') in linked_selectors and decl.get('mangledName') != r.get('name'):
                            sym=emitted_name(decl,symbol)
                        elif symbol in linked_selectors and symbol!=r.get('name'):
                            sym=emitted_name(decl,symbol)
                        elif symbol is not None and symbol!=r.get('name'):
                            fail('CALL_TARGET_UNRESOLVED',symbol)
                        else:
                            sym=_name(r.get('name'))
                    sig=qt(r)
                    av=tuple(expression(a,scope) for a in c[1:]); callcount[0]+=1; slot=f'v4call{callcount[0]}'
                    calls.append(Call(slot,sym,sig,av,t)); return s.Expr('parameter',t,value=slot,span=sp)
                if k in ('ParenExpr','ImplicitCastExpr','CStyleCastExpr','CXXStaticCastExpr') and len(c)==1:
                    a=ex(c[0],lazy); cast=z.get('castKind')
                    if k=='ParenExpr' or cast in ('LValueToRValue','NoOp'):
                        if a.type!=t: fail('CAST_UNSUPPORTED',cast)
                        return a
                    if cast=='IntegralCast': return s.Expr('cast',t,(a,),span=sp)
                    if cast=='IntegralToBoolean': return s.Expr('ne',s.BOOL,(a,s.Expr('literal',a.type,value=0)),span=sp)
                if k=='BinaryOperator' and len(c)==2:
                    opcode=z.get('opcode')
                    for ops in (s.OPS,s.CMP,s.BIT,s.SHIFTS):
                        if opcode in ops.values(): return s.Expr(next(o for o,v in ops.items() if v==opcode),t,tuple(ex(a,lazy) for a in c),span=sp)
                    if opcode in ('&&','||'):
                        a=ex(c[0],lazy); b=ex(c[1],True); b=s.Expr('ne',t,(b,s.Expr('literal',b.type,value=0)),span=sp)
                        const=s.Expr('literal',t,value=int(opcode=='||'))
                        return s.Expr('select',t,(a,const,b) if opcode=='||' else (a,b,const),span=sp)
                if k=='ConditionalOperator' and len(c)==3: return s.Expr('select',t,(ex(c[0],lazy),ex(c[1],True),ex(c[2],True)),span=sp)
                if k=='UnaryOperator' and len(c)==1:
                    a=ex(c[0],lazy)
                    if z.get('opcode')=='-': return s.Expr('sub',t,(s.Expr('literal',t,value=0),a),span=sp)
                    if z.get('opcode')=='!': return s.Expr('eq',t,(a,s.Expr('literal',a.type,value=0)),span=sp)
                fail('FLOW_EXPRESSION_UNSUPPORTED',k)
            core=ex(x); return Value(core,tuple(calls))
        def statements(nodes,scope,depth=0,loops=0,*,budget=budget,name=name,rt=rt):
            if depth>60: fail('FLOW_COMPLEXITY_LIMIT',name)
            result=[]
            for z in nodes:
                budget[0]+=1
                if budget[0]>15000: fail('FLOW_COMPLEXITY_LIMIT',name)
                k=z.get('kind'); c=kids(z); sp=span(z)
                if k=='NullStmt': continue
                if k=='CompoundStmt': result.append(Statement('block',sp,body=statements(c,dict(scope),depth+1,loops))); continue
                if k=='DeclStmt':
                    for d in c:
                        if d.get('kind')!='VarDecl' or len(kids(d))!=1: fail('LOCAL_INITIALIZATION_REQUIRED',d.get('name'))
                        v,t=newvar(d); val=expression(kids(d)[0],scope)
                        if val.core.type!=t: fail('LOCAL_TYPE_MISMATCH',v)
                        scope[d['id']]=(v,t); result.append(Statement('let',span(d),v,t,val))
                    continue
                if k=='ReturnStmt' and len(c)==1:
                    val=expression(c[0],scope)
                    if val.core.type!=rt: fail('RETURN_TYPE_MISMATCH',name)
                    result.append(Statement('return',sp,value=val)); continue
                if k=='IfStmt' and len(c) in (2,3) and not any(z.get(x) for x in ('hasInit','hasVar','isConstexpr','isConsteval')):
                    result.append(Statement('if',sp,value=expression(c[0],scope),body=statements([c[1]],dict(scope),depth+1,loops),otherwise=statements(c[2:],dict(scope),depth+1,loops))); continue
                if k=='WhileStmt' and len(c)==2 and not z.get('hasVar'):
                    result.append(Statement('while',sp,value=expression(c[0],scope),body=statements([c[1]],dict(scope),depth+1,loops+1))); continue
                if k=='ForStmt' and len(c)==5 and not c[1].get('kind'):
                    sub=dict(scope); init=statements([c[0]],sub,depth+1,loops) if c[0].get('kind') else ()
                    cond=expression(c[2],sub) if c[2].get('kind') else Value(s.Expr('literal',s.BOOL,value=1))
                    step=statements([c[3]],dict(sub),depth+1,loops) if c[3].get('kind') else ()
                    body=statements([c[4]],dict(sub),depth+1,loops+1)
                    result.append(Statement('block',sp,body=init+(Statement('while',sp,value=cond,body=body,step=step),))); continue
                if k in ('BreakStmt','ContinueStmt') and loops:
                    result.append(Statement('break' if k=='BreakStmt' else 'continue',sp)); continue
                if k in ('BinaryOperator','CompoundAssignOperator','UnaryOperator') and c:
                    op=z.get('opcode'); lhs=ref(c[0],scope); t=lhs.type
                    if op=='=' and len(c)==2: val=expression(c[1],scope)
                    elif op in ('+=','-=','*=','/=','%=') and len(c)==2:
                        if qt({'type':z.get('computeLHSType',{})})!=qt(c[0]) or qt({'type':z.get('computeResultType',{})})!=qt(c[0]): fail('COMPOUND_PROMOTION_UNSUPPORTED',op)
                        rhs=expression(c[1],scope); val=Value(s.Expr(next(a for a,b in s.OPS.items() if b==op[0]),t,(lhs,rhs.core),span=sp),rhs.calls)
                    elif op in ('++','--') and len(c)==1 and t.width>=32: val=Value(s.Expr('add' if op=='++' else 'sub',t,(lhs,s.Expr('literal',t,value=1)),span=sp))
                    else: fail('FLOW_STATEMENT_UNSUPPORTED',op)
                    if val.core.type!=t: fail('LOCAL_TYPE_MISMATCH',lhs.value)
                    result.append(Statement('assign',sp,lhs.value,t,val)); continue
                fail('FLOW_STATEMENT_UNSUPPORTED',k)
            return tuple(result)
        compound=next(c for c in ch if c['kind']=='CompoundStmt')
        body=statements(kids(compound),env)
        if source_interfaces is not None:
            interfaces[name] = {'body': (span(compound).start, span(compound).end),
                                'symbol':qualified[n['id']], 'mangled':n.get('mangledName'),
                                'return': n['type']['qualType'].split(' (',1)[0],
                                'return_bool': typedefs.get(retq,retq) in ('bool','_Bool'),
                                'parameters':parameter_interfaces,'parameter_bools':parameter_bools,
                                'records':record_interfaces}
        out.append(Function(name,signature,tuple(params),rt,body,profile,span(n),hashlib.sha256(data).hexdigest(),library_rules=tuple(library_rules)))
    if source_interfaces is not None:
        source_interfaces.update(interfaces)
    return tuple(out)


def lower(program, target, *, smt_optimize=False, extra_rules=()):
    """Closed call graph; all scalar arithmetic is checked by v3 lowering.
    Loop bounds come from the validated MIR interval analysis.
    """
    funcs={f.name:f for f in program.functions}
    if not funcs or len(funcs)!=len(program.functions): fail('DUPLICATE_OR_EMPTY_PROGRAM','functions')
    from compiler_pipeline import mir
    from compiler_pipeline.ir_verify import verify_lir_transformation
    from compiler_pipeline.lir import contract_for_language, lower_lir_for_target
    from compiler_pipeline.memory_model import verify_memory_equivalence
    from compiler_pipeline.pipeline import analyze
    loop_blocks={}
    analysis=analyze(program,loop_blocks=loop_blocks)
    if len({f.source for f in program.functions})!=1: fail('MIXED_SOURCE_PROFILE_UNSUPPORTED','closed call graph requires one profile')
    src_contract = contract_for_language(program.functions[0].source.language)
    src_lir = mir.to_lir(program, loop_blocks=loop_blocks, source_contract=src_contract, base=analysis['mir'])
    tgt_lir = lower_lir_for_target(src_lir, contract_for_language(target.language))
    mem_eq = verify_memory_equivalence(src_lir, tgt_lir)
    if mem_eq['status'] != 'EQUIVALENT':
        fail('LIR_MEMORY_VERIFICATION_FAILED', mem_eq['status'])
    ir_ver = verify_lir_transformation(src_lir, tgt_lir, use_smt=False, finite_limit=64)
    if ir_ver['status'] in ('MISMATCH', 'COUNTEREXAMPLE', 'UNSOUND_LOWERING'):
        fail('LIR_VERIFICATION_FAILED', ir_ver['status'])
    lir_verification = {
        'lir_digest': src_lir['semantic_digest'],
        'memory_status': mem_eq['status'],
        'ir_verify_status': ir_ver['status'],
        'mir_schema': 'scalar-mir-v2',
    }
    lang=target.language; helpers={}; definitions=[]; provenance=[]; rewrite_evidence=[]; seq=[0]
    if lang=='rust' and (target.rust_overflow_checks is None or target.rust_panic is None): fail('BUILD_PROFILE_REQUIRED','Rust target')
    def nt(t): return s._native_type(t,lang)
    def sig(f):
        ps=', '.join(f'{"mut " if lang=="rust" else ""}{p.name}: {nt(p.type)}' if lang=='rust' else f'{nt(p.type)} {p.name}' for p in f.parameters)
        if lang=='rust': return f'pub fn {f.name}({ps}) -> {nt(f.returns)}'
        return f'{nt(f.returns)} {f.name}({ps or ("void" if lang=="c" else "")})'
    for f in program.functions:
        _name(f.name); types={p.name:p.type for p in f.parameters}
        analyzed=analysis['mir']['functions'][f.name]['blocks']
        ranges=analysis['intervals'][f.name].get('ranges',{})
        def emitval(v,env,*,types=types,f=f):
            callargs={}; calltypes={}
            for call in v.calls:
                callargs[call.slot]=call.symbol+'('+', '.join(emitval(a,env)[0] for a in call.args)+')'; calltypes[call.slot]=call.type
            refs=s.expression_refs(v.core)
            ps=[]; args=[]
            for n,t in sorted(refs.items()):
                if n in callargs:
                    if t!=calltypes[n]: fail('CALL_TYPE_MISMATCH',n)
                    ps.append(s.Parameter(n,t)); args.append(callargs[n])
                elif n in env and types[n]==t:
                    ps.append(s.Parameter(n,t,env[n])); args.append(n)
                else: fail('SYMBOL_OUT_OF_SCOPE',n)
            seq[0]+=1; name=f'v4expr{seq[0]}'
            ir=s.FunctionIR(name,tuple(ps),v.core.type,v.core,f.source,source_validation=f.source_validation)
            r=s.lower_function(ir,target,private=True)
            if smt_optimize and not v.calls:
                from dataclasses import replace

                from compiler_pipeline.rewrite import optimize
                candidate,evidence=optimize(v.core,tuple(ps),f.source,extra_rules=extra_rules)
                if evidence is not None:
                    evidence['function']=f.name
                    if evidence['selected']:
                        try:
                            r=s.lower_function(replace(ir,body=candidate),target,private=True)
                        except s.SemanticError:
                            evidence['selected']=False
                            evidence['target_rejected']=True
                    rewrite_evidence.append(evidence)
            helpers.update(r['helpers'])
            helpers[name]=r['definition']
            sp = v.core.span
            provenance.append({'function':f.name,'helper':name,'source_span':{'file':sp.file,'start':sp.start,'end':sp.end} if sp is not None else None,'rules':r['provenance'],'domain':r['domain']})
            return name+'('+', '.join(args)+')',tuple(r['result_bounds'])
        def loop_ranges(label, env, *, analyzed=analyzed, ranges=ranges):
            if label not in analyzed:
                return env
            for phi in analyzed[label]['phis']:
                name = phi['id'].rsplit(':',1)[-1]
                if name in env and phi['id'] in ranges:
                    env[name] = tuple(ranges[phi['id']])
            return env
        def assigned(stmts):
            return {st.name for st in stmts if st.kind=='assign'} | set().union(
                *(assigned(st.body + st.otherwise + st.step) for st in stmts))
        def block(stmts,env,indent=1,loop_step=None,*,types=types,f=f,analyzed=analyzed):
            lines=[]; term=False; pad='    '*indent
            def put(t): lines.append(pad+t)
            for st in stmts:
                if term: break
                k=st.kind
                if k=='let':
                    code,bounds=emitval(st.value,env); types[st.name]=st.type; env[st.name]=bounds
                    put(f'let mut {st.name}: {nt(st.type)} = {code};' if lang=='rust' else f'{nt(st.type)} {st.name} = {code}; (void){st.name};')
                elif k=='assign':
                    code,bounds=emitval(st.value,env)
                    if st.name not in env: fail('SYMBOL_OUT_OF_SCOPE',st.name)
                    put(f'{st.name} = {code};'); env[st.name]=bounds
                elif k=='return':
                    code,_=emitval(st.value,env); put(f'return {code};'); term=True
                elif k=='block':
                    put('{'); sub,after,term=block(st.body,dict(env),indent+1,loop_step); lines.extend(sub); put('}')
                    env={n:after[n] for n in env}
                elif k=='if':
                    cond,_=emitval(st.value,env); put(f'if ({cond} != 0) {{' if lang!='rust' else f'if {cond} != 0 {{')
                    # Only direct pure variable comparisons refine; unreachable paths are conservatively analyzed anyway.
                    a=s._refine(st.value.core,env,True) if not st.value.calls else env
                    b=s._refine(st.value.core,env,False) if not st.value.calls else env
                    al,ae,at=block(st.body,dict(a if a is not None else env),indent+1,loop_step); lines.extend(al); put('} else {')
                    bl,be,bt=block(st.otherwise,dict(b if b is not None else env),indent+1,loop_step); lines.extend(bl); put('}')
                    term=at and bt
                    env={n:be[n] if at else ae[n] if bt else (min(ae[n][0],be[n][0]),max(ae[n][1],be[n][1])) for n in env}
                elif k=='while':
                    head,step,done=loop_blocks[f.name][id(st)]
                    changed=assigned(st.body + st.step)
                    base={n:(types[n].lo,types[n].hi) if n in changed else bounds for n,bounds in env.items()}
                    invariant=loop_ranges(head,dict(base)); cond,_=emitval(st.value,invariant); put(f'while ({cond} != 0) {{' if lang!='rust' else f'while {cond} != 0 {{')
                    refined=s._refine(st.value.core,invariant,True) if not st.value.calls else invariant
                    # A for-loop step is emitted using full ranges, also before each continue.
                    step_lines=[]
                    if step in analyzed:
                        step_lines,_,_=block(st.step,loop_ranges(step,dict(base)),indent+1,None)
                    body_lines,_,body_term=block(st.body,dict(refined if refined is not None else invariant),indent+1,tuple(line.lstrip() for line in step_lines)); lines.extend(body_lines)
                    if not body_term: lines.extend(step_lines)
                    put('}'); env=loop_ranges(done,base)
                elif k in ('break','continue'):
                    if loop_step is None: fail('LOOP_CONTROL_OUTSIDE_LOOP',k)
                    if k=='continue':
                        for line in loop_step: put(line)
                    put(k+';'); term=True
                else: fail('FLOW_STATEMENT_UNSUPPORTED',k)
            return lines,env,term
        initial={p.name:s._interval(p.type,p.bounds) for p in f.parameters}
        body,_,terminal=block(f.body,initial)
        if not terminal: fail('MISSING_RETURN_PROOF',f.name)
        unused=[] if lang=='rust' else ['    (void)'+p.name+';' for p in f.parameters]
        definitions.append(sig(f)+' {\n'+'\n'.join(unused+body)+'\n}\n')
    imports='' if lang=='rust' else '#include <stdint.h>\n' if lang=='c' else '#include <cstdint>\n'
    declarations='' if lang=='rust' else '\n'.join(sig(f)+';' for f in program.functions)+'\n'
    code=imports+declarations+'\n'+'\n'.join(helpers.values())+'\n'+'\n'.join(definitions)
    prog_digest = s.semantic_digest(program)
    code_digest = hashlib.sha256(code.encode()).hexdigest()
    return {'analysis':analysis,'lir_verification':lir_verification,'rewrite_validation':rewrite_evidence,'library_rules':{f.name:list(f.library_rules) for f in program.functions},'status':'MODEL_ONLY_UNCOMPILED_SOURCE' if any(f.source_validation=='rust_subset_parsed_not_compiled' for f in program.functions) else 'LOWERED_DEFINED_SCALAR_OPERATIONS','source_validation':{f.name:f.source_validation for f in program.functions},'code':code,'target_profile':target.describe(),'call_graph':analysis['mir']['call_graph'],'source_digests':{f.span.file:f.source_digest for f in program.functions},'provenance':provenance,'ir_digest':prog_digest,'semantic_digest':prog_digest,'provenance_digest':s.provenance_digest(program,provenance),'artifact_digest':s.artifact_digest({'code':code_digest}),'code_digest':code_digest,'proof':False,'limitations':['no termination, resource, native compiler or whole-program equivalence proof','closed scalar call graph only; no globals, addressable memory, exceptions or external calls','full-width loop invariants may reject otherwise safe code','generated interfaces use fixed-width types, not original ABI signatures']}


def lower_via_lir(program, target):
    """Lower a closed scalar call graph directly through scalar-mir-v2 -> umig-lir-v1 -> lir_emit."""
    from compiler_pipeline import mir
    from compiler_pipeline.ir_verify import verify_lir_transformation
    from compiler_pipeline.lir import contract_for_language, lower_lir_for_target
    from compiler_pipeline.lir_emit import emit_lir
    from compiler_pipeline.memory_model import verify_memory_equivalence

    funcs = {f.name: f for f in program.functions}
    if not funcs or len(funcs) != len(program.functions):
        fail('DUPLICATE_OR_EMPTY_PROGRAM', 'functions')
    if len({f.source for f in program.functions}) != 1:
        fail('MIXED_SOURCE_PROFILE_UNSUPPORTED', 'closed call graph requires one profile')
    src_lang = program.functions[0].source.language
    src_contract = contract_for_language(src_lang)
    src_lir = mir.to_lir(program, source_contract=src_contract)
    tgt_lir = lower_lir_for_target(src_lir, contract_for_language(target.language))
    mem_eq = verify_memory_equivalence(src_lir, tgt_lir)
    if mem_eq['status'] != 'EQUIVALENT':
        fail('LIR_MEMORY_VERIFICATION_FAILED', mem_eq['status'])
    ir_ver = verify_lir_transformation(src_lir, tgt_lir, use_smt=False, finite_limit=64)
    if ir_ver['status'] in ('MISMATCH', 'COUNTEREXAMPLE', 'UNSOUND_LOWERING'):
        fail('LIR_VERIFICATION_FAILED', ir_ver['status'])
    code = emit_lir(tgt_lir, target.language, include_main=False)
    return {
        'code': code,
        'lir': tgt_lir,
        'lir_verification': {
            'lir_digest': src_lir['semantic_digest'],
            'memory_status': mem_eq['status'],
            'ir_verify_status': ir_ver['status'],
            'mir_schema': 'scalar-mir-v2',
        },
    }
