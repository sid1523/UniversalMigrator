"""Differential numeric workloads and a native libFuzzer entry point generator."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from compiler_pipeline.native.project_migration import profile
from compiler_pipeline.native.semantic_core import differential_verify
from repository_engine.inventory import read_manifest, read_regular
from universal_migrator.io import json_bytes, write_new_file


def hypothesis_runner(bounds, max_examples=64):
    from hypothesis import HealthCheck, find, settings, strategies
    from hypothesis.errors import NoSuchExample

    if (not isinstance(bounds,list) or not 1 <= len(bounds) <= 16 or type(max_examples) is not int
            or not 1 <= max_examples <= 256 or any(not isinstance(pair,list) or len(pair)!=2 or
                any(type(value) is not int for value in pair) or not -(1<<63) <= pair[0] <= pair[1] < 1<<63
                for pair in bounds)):
        raise ValueError('invalid integer fuzz domains or case limit')
    strategy = strategies.tuples(*(strategies.integers(lo,hi) for lo,hi in bounds))

    def run(execute):
        counts = {'MATCH':0,'MISMATCH':0,'INCONCLUSIVE':0}
        examples = {}
        def evaluate(args):
            case = ' '.join(map(str,args))+'\n'
            if args not in examples:
                row = execute(case)
                counts[row['status']] += 1
                examples[args] = row['status']
            return examples[args]=='MISMATCH'
        try:
            witness = find(strategy,evaluate,settings=settings(max_examples=max_examples,deadline=None,
                           database=None,derandomize=True,suppress_health_check=(HealthCheck.too_slow,)))
        except NoSuchExample:
            status = 'MATCH' if counts['MATCH'] and not counts['INCONCLUSIVE'] and not counts['MISMATCH'] else 'INCONCLUSIVE'
            return {'status':status,'counts':counts,'engine':'Hypothesis'}
        counterexample=execute(' '.join(map(str,witness))+'\n')
        status='MISMATCH' if counterexample['status']=='MISMATCH' else 'INCONCLUSIVE'
        return {'status':status,'counts':counts,'engine':'Hypothesis','counterexample':counterexample}
    return run


def libfuzzer_harness(before, after, arguments, result):
    def typ(name):
        if not isinstance(name,str) or not re.fullmatch(r'[iu](?:8|16|32|64)',name):
            raise ValueError('expected fixed-width integer type')
        return ('uint' if name.startswith('u') else 'int')+name[1:]+'_t'
    if (not all(isinstance(name,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',name) for name in (before,after))
            or before==after or not isinstance(arguments,list) or not 1 <= len(arguments) <= 16):
        raise ValueError('distinct C ABI symbols and argument types required')
    types = [typ(arg) for arg in arguments]
    ret = typ(result)
    signature = ', '.join(types)
    names = [f'arg{i}' for i in range(len(types))]
    arguments = ', '.join(names)
    size = ' + '.join(f'sizeof({arg})' for arg in types)
    lines = ['#include <stdint.h>','#include <stddef.h>','#include <stdlib.h>','#include <string.h>',
             '#ifdef __cplusplus','extern "C" {','#endif',
             f'{ret} {before}({signature});',f'{ret} {after}({signature});',
             'int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {',
             f'    if (size != {size}) return 0;']
    for arg,name in zip(types,names):
        lines.extend((f'    {arg} {name};',f'    memcpy(&{name}, data, sizeof({name}));',f'    data += sizeof({name});'))
    lines.extend((f'    {ret} expected = {before}({arguments});',f'    {ret} actual = {after}({arguments});',
                  '    if (expected != actual) abort();','    return 0;','}',
                  '#ifdef __cplusplus','}','#endif',''))
    return '\n'.join(lines)


def main(argv=None):
    parser=argparse.ArgumentParser(prog='migrator.py fuzz')
    commands=parser.add_subparsers(dest='mode',required=True)
    native=commands.add_parser('hypothesis')
    native.add_argument('source',type=Path)
    native.add_argument('target',type=Path)
    native.add_argument('manifest',type=Path)
    native.add_argument('output',type=Path)
    native.add_argument('--trusted',action='store_true',required=True)
    harness=commands.add_parser('libfuzzer-harness')
    harness.add_argument('manifest',type=Path)
    harness.add_argument('output',type=Path)
    oracle_cmd=commands.add_parser('oracle')
    oracle_cmd.add_argument('--src',required=True)
    oracle_cmd.add_argument('--dst',required=True)
    oracle_cmd.add_argument('--count',type=int,default=100)
    oracle_cmd.add_argument('--exec-count',type=int,default=0)
    oracle_cmd.add_argument('--mode',dest='oracle_mode',choices=('lir','exec','hybrid'),default='lir')
    oracle_cmd.add_argument('--seed',type=int,default=1)
    oracle_cmd.add_argument('--complexity',type=int,default=2)
    oracle_cmd.add_argument('--output',type=Path,default=None)
    oracle_cmd.add_argument('--append-stability',type=Path,default=None)
    oracle_cmd.add_argument('--fail-on-mismatch',action='store_true')
    options=parser.parse_args(argv)
    try:
        if options.mode=='oracle':
            from compiler_pipeline.oracle import (
                append_stability_cases,
                run_direction_oracle,
            )
            report=run_direction_oracle(
                options.src,options.dst,count=options.count,exec_count=options.exec_count,
                mode=options.oracle_mode,
                base_seed=options.seed,complexity=options.complexity,
            )
            if options.append_stability is not None and report['mismatches']:
                report['appended_stability_cases']=append_stability_cases(options.append_stability,report['mismatches'])
            if options.output is not None:
                write_new_file(options.output,json_bytes(report))
            else:
                print(json_bytes(report).decode('utf-8'))
            if options.fail_on_mismatch and report['accepted'] and report['matched']<report['accepted']:
                return 1
            return 0
        spec=read_manifest(options.manifest,1024*1024)
        if options.mode=='libfuzzer-harness':
            write_new_file(options.output,libfuzzer_harness(**spec).encode())
            return 0
        fuzz=hypothesis_runner(spec['bounds'],spec.get('max_examples',64))
        source,target=(read_regular(path,2*1024*1024).decode('utf-8') for path in (options.source,options.target))
        sanitize=spec.get('sanitize',True)
        if type(sanitize) is not bool:
            raise ValueError('sanitize must be a boolean')
        report=differential_verify(source,target,profile(spec['source_profile']),profile(spec['target_profile']),(),
                                   trusted=True,sanitize=sanitize,fuzz=fuzz)
        write_new_file(options.output,json_bytes(report))
        return int(report['status']!='TESTED_EQUIVALENT')
    except (OSError,ValueError,TypeError,KeyError,ImportError,subprocess.TimeoutExpired) as error:
        print(f'differential fuzzing rejected: {error}',file=sys.stderr)
        return 2
