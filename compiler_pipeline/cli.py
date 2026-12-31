"""Analysis commands for trusted sources; no automatic fallback or overwrite."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from universal_migrator.io import json_bytes, write_new_directory


def main(argv=None):
    p = argparse.ArgumentParser(prog='migrator.py analyze')
    p.add_argument('mode', choices=['llvm','llvm-analyses','llvm-export','clang','api','java','csharp','rust','mlir','lir'])
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--language', choices=['c','cpp'], default='c')
    p.add_argument('--functions', nargs='+')
    p.add_argument('--include-dir', action='append', default=[])
    p.add_argument('--define', action='append', default=[])
    p.add_argument('--signed-wrap', action='store_true')
    p.add_argument('--trusted', action='store_true', required=True)
    args = p.parse_args(argv)
    artifacts = {}
    try:
        if (args.include_dir or args.define) and args.mode != 'api':
            raise ValueError('--include-dir and --define are supported only for api analysis')
        if args.mode == 'llvm':
            from compiler_pipeline.llvm_backend import inspect_native
            report = inspect_native(args.source,args.language,trusted=True)
            for key in ('original_ir','optimized_ir'):
                if key in report: artifacts[key+'.ll'] = report.pop(key).encode()
        elif args.mode == 'llvm-analyses':
            import tempfile

            from compiler_pipeline.llvm_analyses import inspect
            from compiler_pipeline.llvm_backend import inspect_native
            from compiler_pipeline.points_to import inspect_ir
            native = inspect_native(args.source,args.language,trusted=True)
            if native['status'] != 'LLVM_VERIFIED_IR':
                report = native
            else:
                original = native['original_ir']
                artifacts['original.ll'] = original.encode()
                with tempfile.TemporaryDirectory() as tmp:
                    ir = Path(tmp) / 'input.ll'
                    ir.write_text(original)
                    report = inspect(ir,trusted=True)
                if 'printer_output' in report:
                    artifacts['llvm-analyses.txt'] = report.pop('printer_output').encode()
                report['points_to'] = inspect_ir(original)
                report['source_sha256'] = native['source_sha256']
        elif args.mode == 'api':
            from compiler_pipeline.api_inventory import inventory
            report = inventory(args.source,args.language,trusted=True,include_dirs=args.include_dir,defines=args.define)
        elif args.mode == 'java':
            from compiler_pipeline.managed_frontend import java_ast
            report = java_ast(args.source,trusted=True)
        elif args.mode == 'csharp':
            from compiler_pipeline.managed_frontend import csharp_ast
            report = csharp_ast(args.source,trusted=True)
        elif args.mode == 'rust':
            from compiler_pipeline.rust_evidence import inspect
            report = inspect(args.source,trusted=True)
            if 'mir' in report:
                artifacts['rustc.mir'] = report.pop('mir').encode()
        else:
            if not args.functions: raise ValueError('--functions required')
            if args.mode == 'clang':
                from compiler_pipeline.clang_audit import audit
                report = audit(args.source,args.language,args.functions,trusted=True)
            else:
                import compiler_pipeline.native.semantic_core as core
                from compiler_pipeline.native import flow_engine
                profile=core.SemanticProfile(args.language,signed_wrap=args.signed_wrap)
                program=flow_engine.Program(flow_engine.extract(args.source,profile,args.functions,trusted=True))
                if args.mode == 'llvm-export':
                    from compiler_pipeline.llvm_export import export
                    try:
                        artifacts['preview.ll']=export(program).encode()
                        report={'status':'LLVM_VERIFIED_IR','proof':False}
                    except ImportError:
                        report={'status':'UNAVAILABLE','reason':'llvmlite required'}
                elif args.mode == 'lir':
                    from compiler_pipeline import lir, memory_model, mir
                    summary = mir.summarize(program)
                    lir_mod = lir.from_scalar_mir(summary, name=args.source.stem)
                    mem = {n: memory_model.analyze_lir_memory(fn) for n, fn in lir_mod['functions'].items()}
                    artifacts['module.lir.json'] = json_bytes(lir_mod)
                    artifacts['module.lir.txt'] = lir.render_lir_text(lir_mod).encode('utf-8')
                    report = {
                        'status': 'LIR_VERIFIED',
                        'schema': lir_mod['schema'],
                        'semantic_digest': lir_mod['semantic_digest'],
                        'memory': mem,
                    }
                else:
                    from compiler_pipeline.mlir_export import (
                        export,
                        validate_and_convert,
                    )
                    text=export(program)
                    artifacts['preview.mlir']=text.encode()
                    report=validate_and_convert(text)
                    report['preview_only']=True
                    if 'llvm_dialect' in report: artifacts['lowered.mlir']=report.pop('llvm_dialect').encode()
        artifacts['analysis-report.json']=json_bytes(report)
        write_new_directory(args.output,artifacts)
        print(json.dumps({'status':report['status'],'output':str(args.output)},sort_keys=True))
        return int(report['status'] in ('UNAVAILABLE','REJECTED','COMPILER_REJECTED'))
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.TimeoutExpired) as error:
        print('analysis rejected: '+str(error),file=sys.stderr)
        return 2
