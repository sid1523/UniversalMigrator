"""Actual LLVM inspection of trusted C/C++ units, not source equivalence proof."""
import hashlib
from pathlib import Path
import subprocess
import shutil
import tempfile


def inspect_native(path, language, *, trusted=False, timeout=30):
    if not trusted:
        raise ValueError('trusted local source required')
    if language not in ('c', 'cpp'):
        raise ValueError('C/C++ only')
    try:
        from llvmlite import binding as llvm
    except ImportError:
        return {'status': 'UNAVAILABLE', 'reason': 'llvmlite not installed'}
    clang = shutil.which('clang' if language == 'c' else 'clang++')
    if not clang:
        return {'status': 'UNAVAILABLE', 'reason': 'Clang not installed'}
    path = Path(path).resolve()
    source = path.read_bytes()
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / 'module.ll'
        result = subprocess.run([clang, '-x', 'c' if language == 'c' else 'c++',
            '-std=c17' if language == 'c' else '-std=c++20', '-O0', '-Xclang',
            '-disable-O0-optnone', '-S', '-emit-llvm', str(path), '-o', str(out)],
            capture_output=True, timeout=timeout)
        if result.returncode:
            return {'status': 'REJECTED', 'reason': result.stderr.decode(errors='replace')[:4000]}
        if path.read_bytes() != source:
            raise ValueError('source changed during compiler invocation')
        original = out.read_text()
    try:
        llvm.initialize_native_target()
        llvm.initialize_native_asmprinter()
        module = llvm.parse_assembly(original)
        module.verify()
        before = sum(1 for f in module.functions for b in f.blocks for i in b.instructions)
        target = llvm.Target.from_default_triple().create_target_machine()
        tuning = llvm.PipelineTuningOptions(speed_level=2, size_level=0)
        with llvm.create_pass_builder(target, tuning) as builder, llvm.create_new_module_pass_manager() as manager:
            manager.add_sroa_pass()
            manager.add_instruction_combine_pass()
            manager.add_simplify_cfg_pass()
            manager.run(module, builder)
        module.verify()
        optimized = str(module)
        after = sum(1 for f in module.functions for b in f.blocks for i in b.instructions)
        return {'status': 'LLVM_VERIFIED_IR', 'llvm_version': list(llvm.llvm_version_info),
                'passes': ['SROA', 'InstCombine', 'SimplifyCFG'], 'instructions_before': before,
                'instructions_after': after, 'source_sha256': hashlib.sha256(source).hexdigest(),
                'original_ir': original, 'optimized_ir': optimized, 'equivalence_proven': False}
    except (RuntimeError, ValueError) as error:
        return {'status': 'REJECTED', 'reason': str(error)}
