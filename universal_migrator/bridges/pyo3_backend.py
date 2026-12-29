"""Generate a PyO3 extension and a Python fallback for selected scalar functions."""
import argparse
import ast
import hashlib
import io
import runpy
import symtable
import sys
import tokenize
from collections import Counter
from pathlib import Path

from universal_migrator.bridges.pyo3_structured import Kernel
from universal_migrator.io import json_bytes, read_bounded_bytes, write_new_directory, write_new_file


def _type_guard(statement, parameters):
    if (not isinstance(statement,ast.If) or statement.orelse or len(statement.body)!=1
            or not isinstance(statement.body[0],ast.Raise)):
        return False
    tests=statement.test.values if isinstance(statement.test,ast.BoolOp) and isinstance(statement.test.op,ast.Or) else [statement.test]
    for test in tests:
        if not isinstance(test,ast.UnaryOp) or not isinstance(test.op,ast.Not):
            return False
        call=test.operand
        if (not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id!='isinstance'
                or call.keywords or len(call.args)!=2 or not isinstance(call.args[0],ast.Name)
                or call.args[0].id not in parameters or not isinstance(call.args[1],ast.Name) or call.args[1].id!='int'):
            return False
    return True


def generate(source, names):
    source = Path(source)
    if source.suffix != '.py' or not source.stem.isidentifier() or len(set(names)) != len(names) or not names:
        raise ValueError('a Python module and distinct function names are required')
    data = read_bounded_bytes(source, 4 * 1024 * 1024, reject_links=True, error_cls=ValueError)
    encoding = tokenize.detect_encoding(io.BytesIO(data).readline)[0]
    text = io.TextIOWrapper(io.BytesIO(data), encoding).read()
    tree = ast.parse(text, filename=str(source))
    symbols = symtable.symtable(text, str(source), 'exec')
    digest = hashlib.sha256(text.encode()).hexdigest()
    extension = '_um_rust_' + digest[:16]
    if extension in text:
        raise ValueError('generated extension name collides with the source')
    lines = text.splitlines(keepends=True)
    functions, registrations, insertions = [], [], []
    kernels = []
    for index, name in enumerate(names):
        parts = name.split('.')
        if len(parts)>2 or any(not part.isidentifier() for part in parts):
            raise ValueError(f'{name}: expected a function name or Class.method')
        static = len(parts)==2
        namespace, table = tree, symbols
        if static:
            classes = [node for node in tree.body if isinstance(node,ast.ClassDef) and node.name==parts[0]]
            tables = [scope for scope in symbols.get_children() if scope.get_name()==parts[0]]
            if len(classes)!=1 or len(tables)!=1:
                raise ValueError(f'expected one unambiguous class named {parts[0]}')
            namespace, table = classes[0],tables[0]
        local_name = parts[-1]
        definitions = [node for node in namespace.body if isinstance(node, ast.FunctionDef) and node.name == local_name]
        scopes = [scope for scope in table.get_children() if scope.get_name() == local_name]
        if len(definitions) != 1 or len(scopes) != 1:
            raise ValueError(f'expected one unambiguous function named {name}')
        fn, = definitions
        scope, = scopes
        args = fn.args
        body = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
        arguments = (*args.posonlyargs,*args.args)
        has_guard = bool(body and _type_guard(body[0],{arg.arg for arg in arguments}))
        used = {node.id for statement in body for node in ast.walk(statement) if isinstance(node,ast.Name)}
        kernel = Kernel(arguments,used=used)
        if has_guard:
            body=body[1:]
        decorators = fn.decorator_list
        valid_decorators = (len(decorators)==1 and isinstance(decorators[0],ast.Name) and
                            decorators[0].id=='staticmethod') if static else not decorators
        if (not valid_decorators or args.vararg or args.kwarg or args.kwonlyargs
                or getattr(fn,'type_params',()) or not body
                or any(not scope.lookup(parameter).is_parameter() for parameter in kernel.args)):
            raise ValueError(f'{name}: expected a scalar module function or static method over positional parameters')
        if sum(1 for node in body for _ in ast.walk(node)) > 512:
            raise ValueError(f'{name}: kernel syntax budget exceeded')
        rust_name = f'function_{index}'
        functions.append(kernel.render(rust_name,body))
        kernels.append(kernel)
        kinds=tuple(kind for _,kind in kernel.args.values())
        bindings=kernel.builtins
        if has_guard:
            if set(kinds)-{'int','object'}:
                raise ValueError(f'{name}: unsupported multi-type isinstance guard')
            bindings.update(('int','isinstance'))
        if any(not scope.lookup(binding).is_global() for binding in bindings
               if binding!='__import__' and not binding.startswith('math.')):
            raise ValueError(f'{name}: native builtin binding is locally shadowed')
        if kernel.math_import and any(isinstance(node,ast.Name) and node.id=='math' and isinstance(node.ctx,ast.Store)
                                      for statement in body for node in ast.walk(statement)):
            raise ValueError(f'{name}: local math import is rebound')
        registrations.append(f'    module.add_function(wrap_pyfunction!({rust_name}, module)?)?;')
        # Install the wrapper at the definition site, preserving the original fallback.
        dispatch_method = 'wrap_static' if static else 'wrap'
        start = lines[fn.lineno-1]
        indent = start[:len(start)-len(start.lstrip())] if static else ''
        if static and not indent:
            raise ValueError(f'{name}: unsupported class indentation')
        step = '\t' if '\t' in indent else '    '
        insertion = (f'if __package__:\n'
                     f'{step}from .{extension}_dispatch import {dispatch_method} as {extension}_wrap\n'
                     f'else:\n{step}from {extension}_dispatch import {dispatch_method} as {extension}_wrap\n'
                     f'{local_name} = {extension}_wrap({local_name}, {rust_name!r}, {kinds!r}, {tuple(sorted(bindings))!r})\n'
                     f'del {extension}_wrap\n')
        insertions.append((fn.end_lineno,'\n' + ''.join(indent+line for line in insertion.splitlines(keepends=True))))
    for line, insertion in sorted(insertions, reverse=True):
        lines.insert(line, insertion)
    prelude = 'use pyo3::prelude::*;\n'
    if any(kernel.return_type=='bytes' for kernel in kernels):
        prelude += 'use pyo3::types::PyBytes;\n'
    if any(kernel.uses_slice for kernel in kernels):
        prelude += """
fn byte_slice(value: Vec<u8>, start: i64, stop: i64) -> Vec<u8> {
    let length = value.len() as i64;
    let clip = |index: i64| {
        let offset = if index < 0 { length.saturating_add(index) } else { index };
        offset.clamp(0, length) as usize
    };
    let start = clip(start);
    let stop = clip(stop).max(start);
    value[start..stop].to_vec()
}
"""
    if any(kernel.uses_division for kernel in kernels):
        prelude += """
fn floor_div(a: i64, b: i64) -> Option<(i64, i64)> {
    let quotient = a.checked_div(b)?;
    let remainder = a.checked_rem(b)?;
    if remainder != 0 && (remainder < 0) != (b < 0) {
        Some((quotient.checked_sub(1)?, remainder.checked_add(b)?))
    } else {
        Some((quotient, remainder))
    }
}

"""
    rust = prelude + '\n' + '\n\n'.join(functions) + f'\n\n#[pymodule]\nfn {extension}(module: &Bound<\'_, PyModule>) -> PyResult<()> {{\n' + '\n'.join(registrations) + '\n    Ok(())\n}\n'
    dispatch = f'''import builtins
import math
import sys
from functools import wraps
from inspect import signature
from types import BuiltinFunctionType

try:
    import {extension} as _native
except ModuleNotFoundError as error:
    if error.name != {extension!r}:
        raise
    _native = None

def wrap_static(original, native_name, kinds, bindings):
    if _native is None or type(original) is not staticmethod:
        return original
    return staticmethod(wrap(original.__func__, native_name, kinds, bindings))

def wrap(original, native_name, kinds, bindings):
    if _native is None:
        return original
    native = getattr(_native, native_name)
    call_signature = signature(original)
    types = tuple(getattr(builtins, kind) for kind in kinds)
    guards = {{name: math.isqrt if name == 'isqrt' else getattr(builtins, name)
              for name in bindings if not name.startswith('math.')}}
    math_guards = {{name[5:]: getattr(math, name[5:]) for name in bindings if name.startswith('math.')}}
    if 'isqrt' in guards:
        math_guards['isqrt'] = guards['isqrt']
    if any(type(fn) is not BuiltinFunctionType or fn.__module__ != 'math' or fn.__name__ != name
           for name, fn in math_guards.items()):
        return original

    @wraps(original)
    def dispatch(*args, **kwargs):
        orig_builtins = original.__builtins__
        if any(original.__globals__.get(
                name, orig_builtins.get(name) if isinstance(orig_builtins, dict) else getattr(orig_builtins, name, None)
               ) is not expected
               for name, expected in guards.items()):
            return original(*args, **kwargs)
        if math_guards and (sys.modules.get('math') is not math
                            or any(getattr(math, name, None) is not target for name, target in math_guards.items())):
            return original(*args, **kwargs)
        try:
            bound = call_signature.bind(*args, **kwargs)
        except TypeError:
            return original(*args, **kwargs)
        bound.apply_defaults()
        values = tuple(bound.arguments.values())
        if len(values) == len(types) and all(
                (expected is object or type(value) is expected) and (expected is not int or -(1 << 63) <= value < (1 << 63))
                and (expected not in (bytes, str) or len(value) <= 4096)
                for value, expected in zip(values, types)):
            try:
                result = native(*values)
            except UnicodeError:
                return original(*args, **kwargs)
            if result is not None:
                return result
        return original(*args, **kwargs)

    return dispatch
'''
    rust_version = 'rust-version = "1.84"\n' if any('isqrt' in kernel.builtins for kernel in kernels) else ''
    cargo = f'''[package]
name = "{extension.removeprefix('_')}"
version = "0.1.0"
edition = "2021"
{rust_version}
[lib]
name = "{extension}"
crate-type = ["cdylib"]

[dependencies]
pyo3 = {{ version = "0.23", features = ["extension-module", "abi3-py312"] }}
'''
    build = f'''[build-system]
requires = ["maturin>=1,<2"]
build-backend = "maturin"

[project]
name = "{extension.removeprefix('_')}"
version = "0.1.0"
requires-python = ">=3.12"

[tool.maturin]
module-name = "{extension}"
'''
    return {source.name: ''.join(lines).encode(encoding), extension + '_dispatch.py': dispatch.encode(),
            'src/lib.rs': rust.encode(), 'Cargo.toml': cargo.encode(), 'pyproject.toml': build.encode(),
            'migration.json': json_bytes({'status':'PYO3_SOURCE_GENERATED',
            'functions': names, 'source_text_sha256': digest, 'extension': extension,
            'compiled': False, 'upstream_tests_verified': False})}


def profile(source, script, args):
    """Collect bounded, aggregate argument type evidence from an explicitly trusted script."""
    monitoring = sys.monitoring
    source = Path(source).resolve()
    metadata = {}
    counts = Counter()

    def started(code, _offset):
        if code not in metadata:
            if len(metadata) >= 10000:
                return
            metadata[code] = (Path(code.co_filename).resolve() == source, code.co_varnames[:code.co_argcount])
        matches, parameters = metadata[code]
        if matches and len(counts) < 4096:
            values = sys._getframe(1).f_locals
            for name in parameters:
                typ = type(values[name])
                counts[(code.co_qualname, name, typ.__module__ + '.' + typ.__qualname__)] += 1

    tool = next((i for i in (3,4) if monitoring.get_tool(i) is None), None)
    if tool is None:
        raise ValueError('no free sys.monitoring tool slot')
    previous_argv = sys.argv
    monitoring.use_tool_id(tool,'universal-migrator')
    try:
        monitoring.register_callback(tool,monitoring.events.PY_START,started)
        monitoring.set_events(tool,monitoring.events.PY_START)
        sys.argv = [str(script),*args]
        runpy.run_path(str(script), run_name='__main__')
    finally:
        sys.argv = previous_argv
        monitoring.set_events(tool,0)
        monitoring.register_callback(tool,monitoring.events.PY_START,None)
        monitoring.free_tool_id(tool)
    return [{'function':fn,'parameter':parameter,'type':typ,'count':count}
            for (fn,parameter,typ),count in sorted(counts.items())]


def main(argv=None):
    parser = argparse.ArgumentParser(prog='migrator.py pyo3')
    commands = parser.add_subparsers(dest='command',required=True)
    build = commands.add_parser('generate')
    build.add_argument('source',type=Path)
    build.add_argument('output',type=Path)
    build.add_argument('--functions',nargs='+',required=True)
    trace = commands.add_parser('profile')
    trace.add_argument('--trusted',action='store_true',required=True)
    trace.add_argument('source',type=Path)
    trace.add_argument('script',type=Path)
    trace.add_argument('output',type=Path)
    trace.add_argument('args',nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    try:
        if options.command == 'generate':
            write_new_directory(options.output,generate(options.source,options.functions))
        else:
            write_new_file(options.output,json_bytes(profile(options.source,options.script,options.args)))
        return 0
    except (OSError,ValueError,SyntaxError,RecursionError) as error:
        print(f'PyO3 migration rejected: {error}',file=sys.stderr)
        return 2
