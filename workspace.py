"""Deterministic manifest-based linking of scalar source modules.
C/C++ cross-unit prototypes are checked against imported signatures. Python
imports can refer to other IR modules, even other languages; this is logical
IR linking, not a claim that the original mixed-language repository had an FFI.
"""
from collections import deque
from pathlib import Path
from brace import BraceParser
from rich import RichParser,TypedIR,RichEmit
from frontend import Unsupported
from migration_io import load_manifest, source_path
from project import EXT, MODULE_PATH, manifest_modules, write_project_output
from optimizer import optimize_typed
from advanced import require
from csharp import CSharpParser

SUFFIX={'python':{'.py'},'c':{'.c'},'cpp':{'.cpp','.cc','.cxx'},'java':{'.java'},'rust':{'.rs'},'csharp':{'.cs'}}


def python_imports(unit, module, relative):
    """Resolve a unit's relative imports using its declared package name."""
    package = module if Path(relative).name == '__init__.py' and module != '__init__' else module.rpartition('.')[0]
    parts = package.split('.') if package else []
    imports = {}
    for alias, (origin, name) in unit.imports.items():
        dots = len(origin) - len(origin.lstrip('.'))
        if dots:
            require(dots <= len(parts), f'relative import outside package in {module}: {origin}')
            parent = '.'.join(parts[:len(parts) - dots + 1])
            suffix = origin[dots:]
            origin = f'{parent}.{suffix}' if suffix else parent
        imports[alias] = origin, name
    return imports


def package_initializers(module, paths):
    parents = module.split('.')[:-1]
    for size in range(1, len(parents) + 1):
        candidate = '.'.join(parents[:size])
        path = paths.get(candidate)
        if path is not None:
            require(Path(path).name == '__init__.py', f'module {candidate} shadows package for {module}')
            yield candidate


class UnitParser(BraceParser):
    def native_params(self):
        self.need('(')
        if self.take(')'):
            return []
        if self.take('void'):
            self.need(')')
            return []
        params = []
        while True:
            ty = self.typ()
            name = None if self.peek() in {',', ')'} else self.name()
            params.append((name, ty))
            if not self.take(','):
                break
        self.need(')')
        return params

    def program(self):
        j=self.lang=='java';r=self.lang=='rust';self.protos={};self.private=set()
        c_family = self.lang in ('c', 'cpp')
        prototypes = {}
        if j:
            self.java_preamble()
            self.java_class_header()
        elif r:
            self.rust_crate_preamble()
        end='}' if j else '<eof>'
        while self.peek()!=end:
            self.reset_member();external=False;private=False
            if j:
                public = self.java_static_member()
                if self.take('void'):
                    require(public, 'Java main must be public')
                    self.need('main')
                    self.java_main_parameters()
                    self.entry(self.block())
                    continue
            if r:
                if self.rust_item_visibility():
                    continue
                self.need('fn')
                if self.take('main'):self.need('(');self.need(')');self.entry(self.block());continue
                n=self.name();a=self.params();self.need('->');t=self.typ()
            else:
                if c_family:
                    external=self.take('extern');private=self.take('static');require(not(external and private),'invalid linkage')
                if self.lang in ('c','cpp') and self.take('int'):
                    require(not external and not private,'main cannot have a linkage modifier')
                    self.entry(self.c_main_body());continue
                t=self.typ();n=self.name();a=self.native_params() if c_family else self.params()
                if c_family and self.take(';'):
                    names = [name for name, _ in a if name is not None]
                    require(len(set(names)) == len(names), 'duplicate prototype parameter: ' + n)
                    require(n not in prototypes, 'duplicate prototype: ' + n)
                    prototypes[n] = ((tuple(ty for _, ty in a), t), private)
                    continue
                require(not external,'extern definitions unsupported')
                require(all(name is not None for name, _ in a), 'function definition requires named parameters: ' + n)
            if private:self.private.add(n)
            self.funcs.append((n,a,t,self.function_body()))
        if j:self.need('}')
        self.need('<eof>');self.has_main=self.main is not None
        if not self.has_main:self.main=[]
        definitions = {name: (tuple(ty for _, ty in args), result) for name, args, result, _ in self.funcs}
        for name, (signature, private) in prototypes.items():
            if name in definitions:
                require(signature == definitions[name], 'local prototype mismatch for ' + name)
                require(private or name not in self.private, 'local prototype linkage mismatch for ' + name)
                if private:
                    self.private.add(name)
            else:
                require(not private, 'missing definition for private prototype ' + name)
                self.protos[name] = signature
        return self


def read_unit(path, lang, *, label=None):
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-8-sig')
        if lang == 'python':
            unit = RichParser(text).program()
        elif lang == 'csharp':
            unit = CSharpParser(text).program()
            unit.has_main = True
        else:
            unit = UnitParser(text, lang).program()
    except (Unsupported, UnicodeError) as error:
        raise Unsupported(f'{label or path.name}: {error}') from error
    return raw, unit


def migrate_workspace(manifest, output, target, source_lang, *, optimize_ir=True):
    manifest = Path(manifest)
    return migrate_workspace_data(manifest.parent, load_manifest(manifest), output, target, source_lang,
                                  optimize_ir=optimize_ir)


def migrate_workspace_data(root, data, output, target, source_lang, *, optimize_ir=True):
    return _migrate_workspace(Path(root).resolve(), data, Path(output), target, source_lang, optimize_ir)


def _migrate_workspace(root, data, output, target, source_lang, optimize_ir, *, discovered_units=None):
    require(target in EXT, 'unknown target')
    require(source_lang in SUFFIX, 'unknown source language')
    entry, modules = manifest_modules(data, qualified=True)
    programs, sources, languages, python_paths = {}, {}, {}, {}
    paths = set()
    for name, spec in sorted(modules.items()):
        require(isinstance(spec, dict) and {'path', 'language'} <= spec.keys() <= {'path', 'language', 'imports'},
                f'invalid module specification for {name}')
        lang = spec['language']
        require(isinstance(lang, str) and lang in SUFFIX, f'invalid language for {name}')
        require(name != entry or lang == source_lang, '--from must match entry language')
        imports = spec.get('imports', {})
        require(isinstance(imports, dict), f'imports must be an object for {name}')
        if lang == 'csharp':
            require(name == entry and len(modules) == 1, 'C# workspaces currently support one entry source file')
        if discovered_units is None:
            path = source_path(root, spec['path'], SUFFIX[lang], paths)
            raw, unit = read_unit(path, lang)
        else:
            raw, unit = discovered_units[name]
        if lang == 'python':
            unit.imports = python_imports(unit, name, spec['path'])
            python_paths[name] = spec['path']
        else:
            require(unit.has_main == (name == entry), f'only the entry may define native main: {name}')
        if lang in ('c', 'cpp'):
            require(imports.keys() == unit.protos.keys(), f'manifest imports must match external prototypes for {name}')
            for alias, qual in sorted(imports.items()):
                require(isinstance(qual, str) and '.' in qual and MODULE_PATH.fullmatch(qual),
                        f'invalid import target for {alias}')
                unit.imports[alias] = tuple(qual.rsplit('.', 1))
        else:
            require(not imports, f'manifest imports are only supported for C/C++: {name}')
        programs[name], sources[name], languages[name] = unit, raw, lang

    seen, visiting = set(), set()
    bindings = {}
    initializers = deque()
    signatures = {
        mod: {name: (tuple(ty for _, ty in args), result) for name, args, result, _ in unit.funcs}
        for mod, unit in programs.items()
    }

    def visit(name):
        require(name in programs and name not in visiting, 'missing or cyclic module: ' + name)
        if name in seen:
            return
        visiting.add(name)
        unit = programs[name]
        resolved = {}
        for alias, (module, function) in unit.imports.items():
            visit(module)
            owner, export = bindings[module].get(function, (module, function)) if module in python_paths else (module, function)
            signature = signatures[owner].get(export)
            require(signature is not None and export not in getattr(programs[owner], 'private', ()),
                    f'missing or private imported function {module}.{function}')
            if hasattr(unit, 'protos'):
                require(unit.protos[alias] == signature, 'prototype mismatch for ' + alias)
            resolved[alias] = owner, export
        bindings[name] = resolved
        visiting.remove(name)
        seen.add(name)
        if name in python_paths:
            initializers.extend(package_initializers(name, python_paths))

    visit(entry)
    while initializers:
        visit(initializers.popleft())
    require(seen == programs.keys(), 'unreachable modules: ' + ', '.join(sorted(programs.keys() - seen)))
    for name, unit in programs.items():
        unit.imports = bindings[name]
    ir = TypedIR(programs, entry)
    if optimize_ir:
        optimize_typed(ir)
    code = RichEmit(target).render(ir).encode('utf-8')
    metadata = {'format': 'workspace-v1', 'entry': entry, 'languages': languages}
    return write_project_output(output, target, code, metadata, sources,
                                discovered=data if discovered_units is not None else None)
