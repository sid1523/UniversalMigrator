"""Fuel-metered differential execution of core Wasm and WIT integer exports."""
import argparse
from pathlib import Path
import re
import sys

from universal_migrator.io import json_bytes, write_new_file
from repository_engine.inventory import read_manifest, read_regular


CORE_HEADER = b'\x00asm\x01\x00\x00\x00'
COMPONENT_HEADER = b'\x00asm\x0d\x00\x01\x00'


def _wit_signature(component, engine, binary, interface, export):
    if binary.type.imports(engine):
        raise ValueError('Wasm comparison requires components without host imports')
    exports = {name:getattr(item,'ty',item) for name,item in binary.type.exports(engine).items()}
    if interface is not None:
        namespace = exports.get(interface)
        if not isinstance(namespace,component.ComponentInstanceType):
            raise ValueError(f'missing WIT interface export: {interface}')
        exports = {name:getattr(item,'ty',item) for name,item in namespace.exports(engine).items()}
    declaration = exports.get(export)
    if not isinstance(declaration,component.FuncType):
        raise ValueError(f'missing WIT function export: {export}')
    widths = {getattr(component,kind.upper()):kind for kind in ('s8','u8','s16','u16','s32','u32','s64','u64')}

    def width(typ):
        name = widths.get(type(typ))
        if name is None:
            raise ValueError('only integer WIT parameters and results are supported')
        return name

    parameters = tuple((name,width(typ)) for name,typ in declaration.params)
    result = declaration.result
    return parameters, (width(result),) if result is not None else ()


def compare(left, right, export, cases, *, fuel=1000000, interface=None):
    if type(fuel) is not int or not 1 <= fuel <= 10000000:
        raise ValueError('invalid Wasm fuel budget')
    if (not isinstance(cases,list) or not 1 <= len(cases) <= 256 or any(
            not isinstance(case,list) or len(case)>32 or any(type(x) is not int for x in case) for case in cases)):
        raise ValueError('expected up to 256 integer argument lists')
    try:
        import wasmtime
    except ImportError:
        return {'status':'UNAVAILABLE','reason':'wasmtime Python package required','proof':False}
    config = wasmtime.Config()
    config.consume_fuel = True
    config.wasm_threads = False
    binaries = [read_regular(path,4*1024*1024) for path in (left,right)]
    headers = {data[:8] for data in binaries}
    if headers not in ({CORE_HEADER},{COMPONENT_HEADER}):
        raise ValueError('expected two core Wasm modules or two Wasm components')
    is_component = COMPONENT_HEADER in headers
    component = None
    if is_component:
        try:
            from wasmtime import component
            config.wasm_component_model = True
        except (ImportError,AttributeError):
            return {'status':'UNAVAILABLE','reason':'Wasmtime component API required','proof':False}
    elif interface is not None:
        raise ValueError('a WIT interface requires Wasm components')
    engine = wasmtime.Engine(config)
    linker = component.Linker(engine) if is_component else None
    modules = []
    signatures = []
    for path,data in zip((left,right),binaries):
        try:
            parser = component.Component if is_component else wasmtime.Module
            module = parser(engine,data)
        except wasmtime.WasmtimeError as error:
            raise ValueError(f'Wasm validation rejected {path}: {error}') from error
        if is_component:
            signature = _wit_signature(component,engine,module,interface,export)
        else:
            if module.imports:
                raise ValueError('Wasm comparison requires modules without host imports')
            declaration = next((item.type for item in module.exports if item.name==export),None)
            if not isinstance(declaration,wasmtime.FuncType):
                raise ValueError(f'missing Wasm function export: {export}')
            parameters = tuple((None,str(typ)) for typ in declaration.params)
            results = tuple(map(str,declaration.results))
            if set(typ for _,typ in parameters).union(results) - {'i32','i64'}:
                raise ValueError('only integer Wasm parameters and results are supported')
            signature = parameters,results
        modules.append(module)
        signatures.append(signature)
    if signatures[0] != signatures[1]:
        raise ValueError('Wasm function signatures differ')
    parameters,results = signatures[0]
    bounds = []
    for _,typ in parameters:
        bits = int(typ[1:])
        bounds.append((0,1 << bits) if typ.startswith('u') else (-(1 << (bits-1)),1 << (bits-1)))
    for case in cases:
        if len(case) != len(bounds) or any(not low <= value < high for value,(low,high) in zip(case,bounds)):
            raise ValueError('Wasm argument count or integer representation is invalid')

    def run(module, case):
        with wasmtime.Store(engine) as store:
            store.set_limits(memory_size=16*1024*1024,table_elements=1024,instances=1,tables=4,memories=1)
            store.set_fuel(fuel)
            try:
                if is_component:
                    instance = linker.instantiate(store,module)
                    index = export
                    if interface is not None:
                        namespace = instance.get_export_index(store,interface)
                        index = instance.get_export_index(store,export,namespace)
                    function = instance.get_func(store,index)
                    result = function(store,*case)
                    function.post_return(store)
                else:
                    instance = wasmtime.Instance(store,module,[])
                    result = instance.exports(store)[export](store,*case)
                return {'result':result}
            except wasmtime.Trap as trap:
                code = trap.trap_code
                return {'trap':code.name} if code is not None else {'indeterminate':'unknown trap'}
            except wasmtime.WasmtimeError as error:
                return {'indeterminate':str(error)[:1000]}

    rows = []
    for case in cases:
        a,b = (run(module,case) for module in modules)
        exhausted = any(row.get('trap') in ('OUT_OF_FUEL','STACK_OVERFLOW') or 'indeterminate' in row for row in (a,b))
        status = 'INCONCLUSIVE' if exhausted else 'MATCH' if a==b else 'MISMATCH'
        rows.append({'arguments':case,'source':a,'target':b,'status':status})
    statuses = {row['status'] for row in rows}
    report = {'status':'MISMATCH' if 'MISMATCH' in statuses else 'INCONCLUSIVE' if 'INCONCLUSIVE' in statuses else 'TESTED_EQUIVALENT',
              'cases':rows,'export':export,'fuel_per_instance':fuel,'proof':False}
    if is_component:
        report.update(interface=interface,parameters=dict(parameters),result=next(iter(results),None))
        identifiers = [export,*(name for name,_ in parameters)]
        if interface is None and all(re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*',name) for name in identifiers):
            arguments = ', '.join(f'%{name}: {typ}' for name,typ in parameters)
            returns = ' -> '+results[0] if results else ''
            report['wit'] = f'package migrator:comparison;\n\nworld comparison {{\n    export %{export}: func({arguments}){returns};\n}}\n'
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py wasm-compare')
    parser.add_argument('source',type=Path)
    parser.add_argument('migrated',type=Path)
    parser.add_argument('cases',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--export',required=True)
    parser.add_argument('--interface',help='select a function inside an exported WIT interface')
    parser.add_argument('--fuel',type=int,default=1000000)
    options = parser.parse_args(argv)
    try:
        report = compare(options.source,options.migrated,options.export,read_manifest(options.cases,1024*1024),
                         fuel=options.fuel,interface=options.interface)
        write_new_file(options.output,json_bytes(report))
        return int(report['status'] != 'TESTED_EQUIVALENT')
    except (OSError,ValueError,RuntimeError) as error:
        print(f'Wasm comparison failed: {error}',file=sys.stderr)
        return 2
