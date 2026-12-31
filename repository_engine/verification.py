"""Deterministic observation comparison for independently executed test cases.

This module does not execute commands. Capture is deliberately separated from
execution; callers must run original/target in independently isolated sandboxes.
A matching finite suite is evidence only, never a universal semantic proof.
"""
import argparse
import hashlib
import os
import stat
import sys
from pathlib import Path
from typing import NoReturn

from universal_migrator.io import is_linked, json_bytes, write_new_file

from .inventory import Limits, read_manifest, read_regular

SCHEMA='repository-observation-v1'
CATEGORIES=('pure-native','compatibility-runtime','ffi-assisted','partial')

def file_observation(path,limit):
    data=read_regular(path,limit)
    return {'sha256':hashlib.sha256(data).hexdigest(),'size':len(data)}


_SNAPSHOT_LIMITS = Limits(files=10000, file_bytes=16 * 1024 * 1024, total_bytes=128 * 1024 * 1024)


def tree_snapshot(root, limits=_SNAPSHOT_LIMITS):
    root=Path(root)
    if not root.is_dir() or is_linked(root.lstat()): raise ValueError('snapshot requires real directory')
    result={}; total=0; count=0
    def fail(exc) -> NoReturn: raise exc
    for base,dirs,files in os.walk(root,followlinks=False,onerror=fail):
        dirs.sort(); files.sort()
        for name in dirs+files:
            count+=1
            if count>limits.files: raise ValueError('snapshot entry limit')
            path=Path(base)/name; key=path.relative_to(root).as_posix(); _path(key); st=path.lstat()
            if is_linked(st): raise ValueError('snapshot symlink or junction unsupported: '+key)
            if stat.S_ISDIR(st.st_mode): result[key]={'kind':'directory','mode':stat.S_IMODE(st.st_mode)}; continue
            if not stat.S_ISREG(st.st_mode): raise ValueError('nonregular snapshot entry: '+key)
            remaining=limits.total_bytes-total
            if remaining<0: raise ValueError('snapshot total budget')
            obs=file_observation(path,min(limits.file_bytes,remaining)); total+=obs['size']
            result[key]={'kind':'file','mode':stat.S_IMODE(st.st_mode),**obs}
    return dict(sorted(result.items()))


def capture(case_id,input_file,stdout,stderr,exit_code,before,after,*,return_value=None,serialized=None):
    """Capture bytes, exit code and tree delta; no inference from missing data."""
    if not isinstance(case_id,str) or not case_id or type(exit_code)!=int: raise ValueError('invalid case id or exit code')
    _validate_tree(before); _validate_tree(after)
    delta={p:{'before':before.get(p),'after':after.get(p)} for p in sorted(before.keys()|after.keys()) if before.get(p)!=after.get(p)}
    result={'case_id':case_id,'input':file_observation(input_file,16*1024*1024),'stdout':file_observation(stdout,16*1024*1024),'stderr':file_observation(stderr,16*1024*1024),'exit_code':exit_code,'initial_tree':before,'filesystem_delta':delta,'return_value':file_observation(return_value,16*1024*1024) if return_value is not None else None,'serialized':{k:file_observation(v,16*1024*1024) for k,v in sorted((serialized or {}).items())}}
    _cases({'schema':SCHEMA,'cases':[result]})
    return result


def _hash_record(value):
    if not isinstance(value,dict) or set(value)!={'sha256','size'} or not isinstance(value['sha256'],str) or len(value['sha256'])!=64 or any(c not in '0123456789abcdef' for c in value['sha256']) or type(value['size'])!=int or value['size']<0: raise ValueError('invalid observation digest')


def _tree_record(value):
    if not isinstance(value,dict) or value.get('kind') not in ('directory','file') or type(value.get('mode'))!=int or not 0<=value['mode']<=0o7777: raise ValueError('invalid filesystem record')
    if value['kind']=='file':
        if set(value)!={'kind','mode','sha256','size'}: raise ValueError('invalid file record')
        _hash_record({k:value[k] for k in ('sha256','size')})
    elif set(value)!={'kind','mode'}: raise ValueError('invalid directory record')


def _path(key):
    if not isinstance(key,str) or not key or '\\' in key or ':' in key or '\0' in key or key.startswith('/') or any(p in ('','.','..') for p in key.split('/')): raise ValueError('invalid filesystem observation path')


def _validate_tree(tree):
    if not isinstance(tree,dict) or len(tree)>10000: raise ValueError('invalid filesystem tree')
    for k,v in tree.items():
        _path(k); _tree_record(v)
        if '/' in k:
            parent=tree.get(k.rsplit('/',1)[0])
            if not isinstance(parent,dict) or parent.get('kind')!='directory': raise ValueError('filesystem observation missing parent directory')


def _cases(payload):
    if not isinstance(payload,dict) or payload.get('schema')!=SCHEMA or not isinstance(payload.get('cases'),list) or not payload['cases'] or len(payload['cases'])>10000: raise ValueError('invalid observation suite')
    result={}
    fields={'case_id','input','stdout','stderr','exit_code','initial_tree','filesystem_delta','return_value','serialized'}
    for case in payload['cases']:
        if not isinstance(case,dict) or set(case)!=fields or not isinstance(case['case_id'],str) or not case['case_id'] or case['case_id'] in result or type(case['exit_code'])!=int: raise ValueError('invalid/duplicate observation case')
        for k in ('input','stdout','stderr'): _hash_record(case[k])
        if case['return_value'] is not None: _hash_record(case['return_value'])
        if not isinstance(case['serialized'],dict): raise ValueError('invalid serialized observations')
        for k,v in case['serialized'].items(): _path(k); _hash_record(v)
        _validate_tree(case['initial_tree'])
        after=dict(case['initial_tree'])
        if not isinstance(case['filesystem_delta'],dict) or len(case['filesystem_delta'])>20000: raise ValueError('invalid filesystem delta')
        for k,v in case['filesystem_delta'].items():
            _path(k)
            if not isinstance(v,dict) or set(v)!={'before','after'} or v['before']==v['after'] or v['before']!=case['initial_tree'].get(k): raise ValueError('inconsistent filesystem delta')
            for item in v.values():
                if item is not None: _tree_record(item)
            if v['after'] is None: after.pop(k,None)
            else: after[k]=v['after']
        _validate_tree(after)
        result[case['case_id']]=case
    return result


def _contract(payload):
    if not isinstance(payload,dict) or payload.get('schema')!='repository-verification-contract-v1' or not isinstance(payload.get('cases'),list) or not 1<=len(payload['cases'])<=10000: raise ValueError('invalid verification contract')
    result={}
    for row in payload['cases']:
        if not isinstance(row,dict) or set(row)!={'case_id','input','return_value_required','serialized_required','expected_exit_code'}: raise ValueError('invalid contract case')
        k=row['case_id']; fields=row['serialized_required']
        if not isinstance(k,str) or not k or k in result or type(row['return_value_required'])!=bool or type(row['expected_exit_code'])!=int or row['expected_exit_code']<0 or not isinstance(fields,list): raise ValueError('invalid contract case fields')
        _hash_record(row['input'])
        for f in fields: _path(f)
        if len(set(fields))!=len(fields): raise ValueError('duplicate contract output')
        result[k]=row
    return result


def compare(original,target,category,*,contract=None):
    if category not in CATEGORIES: raise ValueError('invalid migration category')
    a,b=_cases(original),_cases(target); rows=[]
    required=_contract(contract) if contract is not None else {}
    for key in sorted(a.keys()|b.keys()|required.keys()):
        if contract is not None and key not in required: rows.append({'case_id':key,'status':'unexpected_observation','differences':['contract_case_set']}); continue
        if key not in a or key not in b: rows.append({'case_id':key,'status':'missing_observation','differences':['case_set']}); continue
        x,y=a[key],b[key]; differences=sorted(k for k in x if x[k]!=y[k])
        # Negative codes are process signals on POSIX; identical crashes are not
        # successful behavioral observations. Explicit timeouts must be excluded
        # by the external runner, not encoded as ordinary exits.
        status='incomparable_inputs' if 'input' in differences or 'initial_tree' in differences else 'abnormal_termination' if min(x['exit_code'],y['exit_code'])<0 else 'different' if differences else 'match'
        if key in required:
            rule=required[key]; violations=[]
            for label,case in (('original',x),('target',y)):
                if case['input']!=rule['input']: violations.append(label+':input')
                if case['exit_code']!=rule['expected_exit_code']: violations.append(label+':exit_code')
                if rule['return_value_required'] and case['return_value'] is None: violations.append(label+':return_value')
                if not set(rule['serialized_required'])<=case['serialized'].keys(): violations.append(label+':serialized')
            if violations: status='contract_violation'; differences=sorted(set(differences+violations))
        rows.append({'case_id':key,'status':status,'differences':differences,'return_value_observed':x['return_value'] is not None and y['return_value'] is not None,'serialized_outputs_observed':sorted(x['serialized'].keys()&y['serialized'].keys())})
    return {'schema':'repository-differential-v1','declared_category':category,'cases':rows,'matched_cases':sum(x['status']=='match' for x in rows),'all_observed_cases_match':all(x['status']=='match' for x in rows),'contract_checked':contract is not None,'contract_satisfied':contract is not None and all(x['status']=='match' for x in rows),'success_category':None,'proof':False,'scope':'externally supplied finite observations; original suite completeness, provenance, compilation and semantic equivalence not certified'}


def main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository verify'); p.add_argument('original',type=Path); p.add_argument('target',type=Path); p.add_argument('output',type=Path); p.add_argument('--category',choices=CATEGORIES,required=True); p.add_argument('--contract',type=Path,help='required independent case and output contract')
    a=p.parse_args(argv)
    try:
        read=lambda path: read_manifest(path,64*1024*1024)
        result=compare(read(a.original),read(a.target),a.category,contract=read(a.contract) if a.contract else None); write_new_file(a.output,json_bytes(result)); return 0 if result['all_observed_cases_match'] else 1
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        print('verification rejected: '+str(exc),file=sys.stderr); return 2


def snapshot_main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository snapshot'); p.add_argument('root',type=Path); p.add_argument('output',type=Path)
    a=p.parse_args(argv)
    try:
        if a.output.resolve().is_relative_to(a.root.resolve()): raise ValueError('snapshot output must be outside observed tree')
        write_new_file(a.output,json_bytes({'schema':'repository-tree-v1','entries':tree_snapshot(a.root)})); return 0
    except (OSError,ValueError,TypeError,RuntimeError) as exc:
        print('snapshot rejected: '+str(exc),file=sys.stderr); return 2


def observe_main(argv):
    p=argparse.ArgumentParser(prog='migrator.py repository observe',description='Capture externally executed test cases from a JSON specification; never executes commands.')
    p.add_argument('specification',type=Path); p.add_argument('output',type=Path); a=p.parse_args(argv)
    try:
        read=lambda path: read_manifest(path,64*1024*1024)
        base=a.specification.resolve().parent; spec=read(a.specification); cases=[]
        def spec_path(value):
            if not isinstance(value,str) or not value or '\x00' in value: raise ValueError('invalid specification path')
            rel=Path(value)
            if rel.is_absolute() or rel.anchor or not rel.parts or '..' in rel.parts: raise ValueError('specification path must be relative and contained: '+value)
            cur=base
            for part in rel.parts:
                cur=cur/part
                if is_linked(cur.lstat()): raise ValueError('linked specification path unsupported: '+value)
            if not cur.resolve().is_relative_to(base): raise ValueError('specification path escapes directory: '+value)
            return cur
        def tree(path):
            r=read(spec_path(path))
            if not isinstance(r,dict) or r.get('schema')!='repository-tree-v1' or not isinstance(r.get('entries'),dict): raise ValueError('invalid tree snapshot')
            return r['entries']
        if not isinstance(spec,list) or not 1<=len(spec)<=10000: raise ValueError('invalid capture specification')
        required={'case_id','input','stdout','stderr','exit_code','before','after'}; allowed=required|{'return_value','serialized'}
        for entry in spec:
            if not isinstance(entry,dict) or not required<=entry.keys()<=allowed: raise ValueError('invalid capture entry')
            serialized=entry.get('serialized',{})
            if not isinstance(serialized,dict): raise ValueError('invalid serialized specification')
            ret=entry.get('return_value')
            cases.append(capture(entry['case_id'],spec_path(entry['input']),spec_path(entry['stdout']),spec_path(entry['stderr']),entry['exit_code'],tree(entry['before']),tree(entry['after']),return_value=spec_path(ret) if ret is not None else None,serialized={k:spec_path(v) for k,v in serialized.items()}))
        payload={'schema':SCHEMA,'cases':cases}; _cases(payload); write_new_file(a.output,json_bytes(payload)); return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        print('observation rejected: '+str(exc),file=sys.stderr); return 2
