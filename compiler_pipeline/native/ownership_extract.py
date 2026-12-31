"""Compiler-checked extraction of a closed C allocation/alias CFG.

This is analysis, not a translation or an ownership proof. The selected
function is never executed. Unknown statements are rejected rather than
omitted from the pointer-event graph.
"""
import hashlib
import json
from pathlib import Path
from typing import NoReturn

from compiler_pipeline.native.ownership_flow import Block, Event, analyze
from compiler_pipeline.native.semantic_core import SemanticError, _run, _tool, ident


def extract(path, function, *, trusted=False, state_limit=10000, literal_stores=None):
    if trusted is not True:
        raise SemanticError('TRUST_REQUIRED','ownership extraction requires trusted C source')
    from universal_migrator.io import read_bounded_bytes
    raw_path=Path(path); ident(function)
    if raw_path.suffix != '.c':
        raise SemanticError('OWNERSHIP_SOURCE_UNSUPPORTED','only C17 source is supported')
    data=read_bounded_bytes(raw_path, 1024*1024, reject_links=True, error_cls=lambda m: SemanticError('OWNERSHIP_SOURCE_UNSUPPORTED', m))
    path=raw_path.resolve()
    result=_run([_tool('clang'),'-x','c','-std=c17','-fsyntax-only','-Xclang','-ast-dump=json',str(path)],cwd=path.parent,timeout=30)
    if result['returncode']!=0 or result['timeout']:
        raise SemanticError('CLANG_FAILED',result['stderr'].decode(errors='replace')[:4000])
    if data!=read_bounded_bytes(path, 1024*1024, error_cls=lambda m: SemanticError('SOURCE_CHANGED', m)): raise SemanticError('SOURCE_CHANGED',str(path))
    ast=json.loads(result['stdout']); selected=[]; allocators={}; current=None
    for node in ast.get('inner',[]):
        loc=node.get('loc',{})
        if 'file' in loc: current=Path(loc['file']).resolve()
        if node.get('kind')!='FunctionDecl': continue
        name=node.get('name'); children=node.get('inner',[])
        if name in ('malloc','free') and current and current.name in ('stdlib.h','malloc.h','_malloc.h','corecrt_malloc.h') and 'includedFrom' in loc and any(c.get('kind')=='BuiltinAttr' for c in children):
            allocators[node['id']]=name
        if name in ('malloc','free') and any(c.get('kind')=='CompoundStmt' for c in children):
            raise SemanticError('OWNERSHIP_SOURCE_UNSUPPORTED','allocator definition requires review')
        if name==function and any(c.get('kind')=='CompoundStmt' for c in children):
            if current!=path or 'includedFrom' in loc: raise SemanticError('OWNERSHIP_SOURCE_UNSUPPORTED','external function')
            selected.append(node)
    def fail(node, detail='') -> NoReturn:
        raise SemanticError('OWNERSHIP_SOURCE_UNSUPPORTED',node.get('kind','?')+(' '+detail if detail else ''))
    if len(selected)!=1: raise SemanticError('FUNCTION_UNRESOLVED_OR_OVERLOADED',function)
    node=selected[0]; children=node.get('inner',[])
    if node.get('type',{}).get('qualType')!='void (void)' or len(children)!=1 or children[0].get('kind')!='CompoundStmt': fail(node,'requires void function(void)')
    def check(n):
        r=n.get('range',{})
        for loc in (r.get('begin',{}),r.get('end',{})):
            if any(k in loc for k in ('spellingLoc','expansionLoc','includedFrom')) or ('file' in loc and Path(loc['file']).resolve()!=path) or not 0<=loc.get('offset',-1)<len(data): fail(n,'macro or unknown location')
        for c in n.get('inner',[]): check(c)
    check(node)
    vars={}; blocks={}; counter=0
    def block(events=(), successors=()):
        nonlocal counter
        name=f'b{counter:05d}'; counter+=1
        blocks[name]=Block(name,tuple(events),tuple(successors));return name
    def replace(name,events=(),successors=()): blocks[name]=Block(name,tuple(events),tuple(successors))
    def unwrap(n):
        while n.get('kind') in ('ImplicitCastExpr','ParenExpr'):
            if n.get('kind')=='ImplicitCastExpr' and n.get('castKind') not in ('BitCast','NullToPointer','LValueToRValue','FunctionToPointerDecay','IntegralToBoolean','PointerToBoolean'): fail(n,'unsupported cast')
            ch=n.get('inner',[])
            if len(ch)!=1:fail(n)
            n=ch[0]
        return n
    def pointer(n):
        n=unwrap(n); ref=n.get('referencedDecl',{})
        if n.get('kind')!='DeclRefExpr' or ref.get('id') not in vars:fail(n,'local pointer required')
        return vars[ref['id']]
    def zero(n):
        n=unwrap(n);return n.get('kind')=='IntegerLiteral' and n.get('value')=='0'
    def call(n):
        ch=n.get('inner',[])
        if n.get('kind')!='CallExpr' or len(ch)!=2:fail(n,'one-argument allocator call required')
        fn=unwrap(ch[0]);name=allocators.get(fn.get('referencedDecl',{}).get('id'))
        if not name:fail(n,'call must resolve to standard malloc/free')
        return name,ch[1]
    def value(dest,n):
        n=unwrap(n)
        if zero(n): return Event('null',dest)
        if n.get('kind')=='DeclRefExpr':return Event('copy',dest,src=pointer(n))
        if n.get('kind')=='CallExpr':
            name,arg=call(n); arg=unwrap(arg)
            if name!='malloc' or arg.get('kind')!='UnaryExprOrTypeTraitExpr' or arg.get('name')!='sizeof' or arg.get('argType',{}).get('qualType')!='int' or arg.get('inner'):fail(n,'requires malloc(sizeof(int))')
            return Event('alloc',dest,site='offset_'+str(n['range']['begin']['offset']),family='malloc')
        fail(n,'unsupported pointer initializer')
    def condition(n):
        n=unwrap(n); k=n.get('kind'); ch=n.get('inner',[])
        if k=='BinaryOperator' and n.get('opcode') in ('==','!=') and len(ch)==2:
            if zero(ch[0]): p=pointer(ch[1])
            elif zero(ch[1]):p=pointer(ch[0])
            else:fail(n,'only null comparisons')
            return p,n['opcode']=='!='
        if k=='UnaryOperator' and n.get('opcode')=='!' and len(ch)==1:return pointer(ch[0]),False
        return pointer(n),True
    def statement(n,start):
        k=n.get('kind'); ch=n.get('inner',[])
        if k=='CompoundStmt':return sequence(ch,start)
        if k=='IfStmt' and len(ch) in (2,3):
            p,nonnull=condition(ch[0]);yes=block();no=block();join=block()
            a=block((Event('assume_nonnull' if nonnull else 'assume_null',src=p),),(yes,))
            b=block((Event('assume_null' if nonnull else 'assume_nonnull',src=p),),(no,))
            replace(start,successors=(a,b));replace(statement(ch[1],yes),successors=(join,))
            replace(statement(ch[2],no) if len(ch)==3 else no,successors=(join,));return join
        if k=='WhileStmt' and len(ch)==2:
            p,nonnull=condition(ch[0]);body=block();done=block()
            a=block((Event('assume_nonnull' if nonnull else 'assume_null',src=p),),(body,))
            b=block((Event('assume_null' if nonnull else 'assume_nonnull',src=p),),(done,))
            replace(start,successors=(a,b));replace(statement(ch[1],body),successors=(start,));return done
        events=[]
        if k=='DeclStmt':
            for v in ch:
                if v.get('kind')!='VarDecl' or v.get('type',{}).get('qualType')!='int *' or v.get('storageClass') or len(v.get('inner',[]))!=1:fail(v,'initialized local int* required')
                name=v['name']+'@'+str(v['loc']['offset']);events.append(value(name,v['inner'][0]));vars[v['id']]=name
        elif k=='BinaryOperator' and n.get('opcode')=='=' and len(ch)==2:
            left=unwrap(ch[0]);right=unwrap(ch[1])
            if left.get('kind')=='UnaryOperator' and left.get('opcode')=='*':
                if right.get('kind')!='IntegerLiteral': fail(right,'integer literal store required')
                if literal_stores is not None:
                    value_to_store = int(right['value'])
                    if not 0 <= value_to_store <= 2147483647:
                        fail(right, 'literal store outside the portable C int range')
                    literal_stores[(start, len(events))] = value_to_store
                events.append(Event('write',src=pointer(left['inner'][0])))
            else:events.append(value(pointer(left),right))
        elif k=='CStyleCastExpr' and n.get('type',{}).get('qualType')=='void' and len(ch)==1:
            inner=unwrap(ch[0])
            if inner.get('kind')=='UnaryOperator' and inner.get('opcode')=='*' and len(inner.get('inner',[]))==1:
                events.append(Event('read',src=pointer(inner['inner'][0])))
            else:
                fail(n,'unmodeled void cast statement')
        elif k=='CallExpr':
            name,arg=call(n)
            if name!='free': fail(n,'unbound allocation')
            events.append(Event('free',src=pointer(arg),family='malloc'))
        elif k=='NullStmt': pass
        else:fail(n,'unmodeled statement')
        end=block();replace(start,events,(end,));return end
    def sequence(stmts,start):
        local=[]
        for n in stmts:
            if n.get('kind')=='DeclStmt':local.extend(v['id'] for v in n.get('inner',[]))
            start=statement(n,start)
        end=block();replace(start,tuple(Event('null',vars[v]) for v in local),(end,));return end
    entry=block();sequence(children[0].get('inner',[]),entry)
    report=analyze(blocks.values(),entry,state_limit=state_limit)
    report.update({'function':function,'source_digest':hashlib.sha256(data).hexdigest(),'source_language':'c','compiler_checked':True,'emission_authorized':False,'entry':entry,'cfg':[{'name':b.name,'events':[e.__dict__ for e in b.events],'successors':list(b.successors)} for b in blocks.values()]})
    report['limitations'] += ['C17 void(void) closed int-pointer subset; no general allocation sizes, reads, returns, calls, macros, pointer arithmetic, realloc or C++ lifetime extraction','does not model integer initialization, object bounds, effective types or all C undefined behavior','not a translation or Rust borrow/lifetime proof']
    return report
