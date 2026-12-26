"""Compare canonical LLVM IR for selected closed scalar functions."""
import argparse
import difflib
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from universal_migrator.io import json_bytes, write_new_file


SCALAR = frozenset(('add','sub','mul','sdiv','udiv','srem','urem','shl','lshr','ashr','and','or','xor',
                    'icmp','select','phi','br','ret','switch','zext','sext','trunc','freeze','unreachable'))
_LLVM_SYM_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
_LLVM_INT_TY_RE = re.compile(r'i[0-9]+')
_LLVM_ATTR_SUFFIX_RE = re.compile(r' #\d+ \{$')


def _compile(source, language, directory, label, timeout):
    compiler = {'c':'clang','cpp':'clang++','rust':'rustc'}[language]
    tool = shutil.which(compiler)
    if tool is None:
        raise FileNotFoundError(compiler)
    flags = (['--crate-name', 'comparison', '--crate-type=lib','--edition=2021','-Copt-level=2',
              '-Cpanic=abort','--emit=llvm-ir'] if language == 'rust' else
             ['-x','c++' if language == 'cpp' else 'c','-std=c++20' if language == 'cpp' else '-std=c17',
              '-O2','-S','-emit-llvm'])
    output = directory / f'{label}.ll'
    snapshot = source.read_bytes()
    run = subprocess.run([tool,*flags,str(source),'-o',str(output)],cwd=source.parent,
                         capture_output=True,timeout=timeout)
    if run.returncode:
        raise ValueError(f'{label} compiler rejected source: {run.stderr.decode(errors="replace")[:4000]}')
    if source.read_bytes() != snapshot:
        raise ValueError(f'{label} source changed during compilation')
    if output.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('LLVM IR size budget exceeded')
    return output.read_text(encoding='utf-8')


def _signature(module, symbol, llvm):
    if not _LLVM_SYM_RE.fullmatch(symbol):
        raise ValueError('expected one unmangled C ABI symbol')
    target = llvm.Target.from_triple(module.triple).create_target_machine()
    with llvm.create_pass_builder(target,llvm.PipelineTuningOptions(2)) as builder:
        with llvm.create_new_module_pass_manager() as passes:
            passes.add_instruction_combine_pass()
            passes.add_simplify_cfg_pass()
            passes.run(module,builder)
    module.verify()
    function = module.get_function(symbol)
    if function.is_declaration:
        raise ValueError(f'missing LLVM definition: {symbol}')
    ftype = function.global_value_type
    if ftype.is_function_vararg or any(not _LLVM_INT_TY_RE.fullmatch(str(t)) for t in
                                      (*ftype.get_function_parameters(),ftype.get_function_return())):
        raise ValueError('LLVM comparison requires an integer-only scalar interface')
    for number,arg in enumerate(function.arguments):
        arg.name = f'um_argument_{number}'
    for number,block in enumerate(function.blocks):
        block.name = f'um_block_{number}'
        for index,inst in enumerate(block.instructions):
            if inst.opcode not in SCALAR:
                raise ValueError(f'non-scalar or external operation in {symbol}: {inst.opcode}')
            if str(inst.type) != 'void':
                inst.name = f'um_value_{number}_{index}'
    text = str(function).splitlines()
    header = next(line for line in text if line.startswith('define '))
    header = _LLVM_ATTR_SUFFIX_RE.sub(' {',header).replace('@'+symbol+'(', '@selected(')
    instructions = [header]
    for block in function.blocks:
        instructions.append(block.name + ':')
        instructions.extend(str(inst).strip() for inst in block.instructions)
    return instructions


def compare_ir(before, after, symbols):
    try:
        from llvmlite import binding as llvm
    except ImportError:
        return {'status':'UNAVAILABLE','reason':'llvmlite is required','equivalence_proven':False}
    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()
    with llvm.parse_assembly(before) as left, llvm.parse_assembly(after) as right:
        left.verify()
        right.verify()
        if (left.triple,left.data_layout) != (right.triple,right.data_layout):
            return {'status':'INCOMPATIBLE_TARGETS','targets':[left.triple,right.triple], 'equivalence_proven':False}
        a, b = (_signature(module,symbol,llvm) for module,symbol in zip((left,right),symbols,strict=True))
    diff = list(difflib.unified_diff(a,b,fromfile='source',tofile='migrated',lineterm=''))
    return {'status':'MATCHING_IR' if not diff else 'DIFFERENT_IR','diff':diff[:2000],
            'symbols':list(symbols),'equivalence_proven':False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py llvm-compare')
    parser.add_argument('source',type=Path)
    parser.add_argument('migrated',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--source-language',choices=('c','cpp','rust'),required=True)
    parser.add_argument('--target-language',choices=('c','cpp','rust'),required=True)
    parser.add_argument('--symbols',nargs=2,required=True)
    parser.add_argument('--trusted',action='store_true',required=True)
    options = parser.parse_args(argv)
    try:
        with TemporaryDirectory() as tmp:
            before = _compile(options.source.resolve(),options.source_language,Path(tmp),'source',30)
            after = _compile(options.migrated.resolve(),options.target_language,Path(tmp),'migrated',30)
        report = compare_ir(before,after,options.symbols)
        write_new_file(options.output,json_bytes(report))
        print(report['status'])
        return 0 if report['status'] == 'MATCHING_IR' else 2
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
        print(f'LLVM comparison failed: {error}',file=sys.stderr)
        return 2
