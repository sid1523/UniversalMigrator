"""CLI for compiler-backed migration and explicit systems-language contracts."""

import argparse
import json
import sys
from pathlib import Path

import compiler_pipeline.native.project_migration as project
from compiler_pipeline.native.semantic_core import SemanticError
from universal_migrator.io import json_bytes, load_manifest, write_new_directory


def fields(value, required, optional=()):
    required = set(required)
    if not isinstance(value, dict) or not required <= value.keys() <= required | set(optional):
        raise SemanticError('MANIFEST_INVALID', f'expected fields {", ".join(sorted(required))}')
    return value


def array(value, label):
    if not isinstance(value, list):
        raise SemanticError('MANIFEST_INVALID', f'{label} must be an array')
    return value


def strings(value, label):
    items = array(value, label)
    if any(not isinstance(item, str) or not item for item in items):
        raise SemanticError('MANIFEST_INVALID', f'{label} must contain nonempty strings')
    return tuple(items)


def bridge(config, _args):
    from universal_migrator.bridges.ffi_bridge import Export, generate

    fields(config, ('exports', 'source_language', 'target_language', 'no_unwind', 'abi_confirmed'),
           ('library', 'headers'))
    exports = []
    for item in array(config['exports'], 'exports'):
        fields(item, ('symbol', 'returns', 'parameters'), ('implementation',))
        exports.append(Export(item['symbol'], item['returns'], strings(item['parameters'], 'parameters'),
                              item.get('implementation')))
    files, report = generate(exports, source_language=config['source_language'],
                             target_language=config['target_language'], library=config.get('library', 'migrated_native'),
                             headers=strings(config.get('headers', []), 'headers'),
                             no_unwind=config['no_unwind'], abi_confirmed=config['abi_confirmed'])
    return files, report, 0


def layout(config, args):
    from compiler_pipeline.native.record_layout import Field, Record, compare, emit

    fields(config, ('record', 'target_profile'), ('source_profile',))
    schema = fields(config['record'], ('name', 'fields'))
    record = Record(schema['name'], tuple(Field(**fields(item, ('name', 'type'), ('count',)))
                                         for item in array(schema['fields'], 'fields')))
    target = project.profile(config['target_profile'])
    suffix = {'c': 'h', 'cpp': 'hpp', 'rust': 'rs'}[target.language]
    code = emit(record, target.language)
    if 'source_profile' in config:
        report = compare(record, project.profile(config['source_profile']), target, trusted=args.trusted)
    else:
        report = {'status': 'LAYOUT_GENERATED', 'target_profile': target.describe(), 'native_equivalence_proof': False}
    return {f'record.{suffix}': code}, report, int(report['status'] == 'LAYOUT_MISMATCH')


def numeric(config, _args):
    from compiler_pipeline.native.numeric_atomic import (
        AtomicContract,
        FloatContract,
        lower_atomic,
        lower_float,
    )

    fields(config, ('name', 'kind', 'contract', 'target_profile'))
    target = project.profile(config['target_profile'])
    if config['kind'] == 'float':
        contract = fields(config['contract'], ('width', 'operation'),
                          ('rounding', 'finite_operands_and_result', 'gradual_underflow',
                           'no_observable_fp_environment', 'no_fast_math'))
        report = lower_float(config['name'], FloatContract(**contract), target)
    elif config['kind'] == 'atomic':
        contract = fields(config['contract'], ('width', 'operation', 'ordering'),
                          ('lifetime_and_aliasing_confirmed', 'platform_atomic_support_confirmed'))
        report = lower_atomic(config['name'], AtomicContract(**contract), target)
    else:
        raise SemanticError('MANIFEST_INVALID', 'kind must be float or atomic')
    suffix = {'c': 'c', 'cpp': 'cpp', 'rust': 'rs'}[target.language]
    report['target_profile'] = target.describe()
    return {f'operation.{suffix}': report.pop('code')}, report, 0


def ownership(config, _args):
    from compiler_pipeline.native.ownership_flow import Block, Event, analyze

    fields(config, ('entry', 'blocks'), ('state_limit',))
    blocks = []
    for block in array(config['blocks'], 'blocks'):
        fields(block, ('name', 'events'), ('successors',))
        events = tuple(Event(**fields(item, ('op',), ('dest', 'src', 'site', 'family')))
                       for item in array(block['events'], 'events'))
        blocks.append(Block(block['name'], events, strings(block.get('successors', []), 'successors')))
    report = analyze(blocks, config['entry'], state_limit=config.get('state_limit', 10000))
    return {}, report, int(report['status'] == 'MANUAL_REVIEW_REQUIRED')


def ownership_source(config, args):
    from compiler_pipeline.native.ownership_extract import extract
    from universal_migrator.io import source_path
    fields(config, ('file','function'), ('state_limit','traces','candidates'))
    path=source_path(args.root.resolve(),config['file'],{'.c'},set())
    literal_stores = {} if args.emit_rust else None
    report=extract(path,config['function'],trusted=args.trusted,state_limit=config.get('state_limit',10000),
                   literal_stores=literal_stores)
    if args.emit_rust:
        if 'traces' in config or 'candidates' in config:
            raise ValueError('Rust emission and supplied candidates are separate ownership operations')
        from compiler_pipeline.ownership_rust import emit, verify_rust_lowering_memory
        mem_eq = verify_rust_lowering_memory(report, literal_stores)
        code = emit(report, literal_stores)
        report['memory_equivalence'] = mem_eq
        report['status'] = 'RUST_OWNERSHIP_SUBSET_COMPILE_CHECKED'
        report['emission_authorized'] = True
        report['limitations'] = ['closed void C function with local int allocations, pointer aliases, and literal writes',
                                 'host allocator identity and timing are outside the observation model',
                                 'allocation failure is represented by None', 'no behavior or ABI equivalence proof']
        return {'ownership.rs': code}, report, 0
    if 'traces' in config or 'candidates' in config:
        from compiler_pipeline.ownership_candidates import check
        report['rust_candidates']=check(args.root,report,config.get('traces'),config.get('candidates'),trusted=args.trusted)
        return {},report,int(report['rust_candidates']['status']!='RUST_CANDIDATE_TYPE_CHECKED')
    return {},report,int(report['status']=='MANUAL_REVIEW_REQUIRED')


def generate_project(config, args):
    options = {'trusted': args.trusted, 'compile_target': args.compile,
               'allow_uncompiled_rust': args.allow_uncompiled_rust}
    if args.command == 'scalar':
        target, selections = project.configuration(config)
        return project.migrate_project(args.root, selections, args.output, target=target, **options)
    from compiler_pipeline.native.flow_project import migrate

    return migrate(args.root, config, args.output, smt_optimize=args.smt_optimize, ruler_rules=args.ruler_rules, **options)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py native', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, description in (('scalar', 'export independent scalar functions'),
                              ('flow', 'export a closed graph of scalar functions')):
        sub = commands.add_parser(name, help=description)
        sub.add_argument('root', type=Path, help='source project directory')
        sub.add_argument('manifest', type=Path, help='JSON selection and target profile')
        sub.add_argument('output', type=Path, help='new output directory')
        sub.add_argument('--trusted', action='store_true', help='allow compiler processing of trusted local source')
        if name == 'flow':
            sub.add_argument('--smt-optimize', action='store_true', help='opt in to solver-gated expression rewrites')
            sub.add_argument('--ruler-rules', type=Path, default=None, help='Ruler JSON report of proven rewrite rules (requires --smt-optimize)')
        sub.add_argument('--compile', action='store_true', help='check the generated target with its compiler')
        sub.add_argument('--allow-uncompiled-rust', action='store_true', help='use the Rust parser for a model-only source preview')
    for name, handler, description in (
        ('ffi', bridge, 'generate a retained-source ABI bridge'),
        ('layout', layout, 'emit a record schema and optionally compare compiler layouts'),
        ('numeric', numeric, 'lower a declared floating-point or atomic operation'),
        ('ownership', ownership, 'analyze a supplied pointer-event graph'),
    ):
        sub = commands.add_parser(name, help=description)
        sub.add_argument('manifest', type=Path, help='JSON contract')
        sub.add_argument('output', type=Path, help='new output directory')
        if name == 'layout':
            sub.add_argument('--trusted', action='store_true', help='allow native compilation and execution of layout probes')
        sub.set_defaults(handler=handler)
    sub=commands.add_parser('ownership-source',help='extract and analyze a bounded C pointer-event graph')
    sub.add_argument('root',type=Path,help='source directory')
    sub.add_argument('manifest',type=Path,help='JSON selection with file and function')
    sub.add_argument('output',type=Path,help='new report directory')
    sub.add_argument('--trusted',action='store_true',help='allow compiler processing of trusted local source')
    sub.add_argument('--emit-rust',action='store_true',help='compile-check safe Rust for the local allocation subset')
    sub.set_defaults(handler=ownership_source)
    args = parser.parse_args(argv)

    try:
        config = load_manifest(args.manifest)
        if args.command in ('scalar', 'flow'):
            report = generate_project(config, args)
            status = int(report['status'] not in ('GENERATED_NOT_COMPILED', 'COMPILE_CHECK_PASSED'))
        else:
            files, report, status = args.handler(config, args)
            artifacts = {name: code.encode('utf-8') for name, code in files.items()}
            artifacts['migration-report.json'] = json_bytes(report)
            write_new_directory(args.output, artifacts)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        rejected = {'status': 'REJECTED_NO_OUTPUT', 'detail': str(error)}
        if isinstance(error, SemanticError):
            rejected['code'] = error.code
        print(json.dumps(rejected, sort_keys=True), file=sys.stderr)
        return 2
    summary = {key: value for key, value in report.items() if key not in ('provenance', 'functions', 'analysis', 'rewrite_validation')}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return status
