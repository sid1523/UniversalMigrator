"""Deterministic manifest-based linking of scalar source modules.
C/C++ cross-unit prototypes are checked against imported signatures. Python
imports can refer to other IR modules, even other languages; this is logical
IR linking, not a claim that the original mixed-language repository had an FFI.
"""
from collections import deque
from pathlib import Path, PurePosixPath
from universal_migrator.frontends.brace import BraceParser, lex
from universal_migrator.emit.portable import RichEmit
from universal_migrator.frontends.python import RichParser
from universal_migrator.ir.portable import TypedIR
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.io import load_manifest, source_path
from universal_migrator.legacy.project import EXT, MODULE_PATH, manifest_modules, write_project_output
from universal_migrator.legacy.optimizer import optimize_typed
from universal_migrator.ir.object_nodes import require
from universal_migrator.frontends.csharp import CSharpParser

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


def _package_exports(unit):
    """Recognize a pure re-export package with a complete literal __all__."""
    if unit.funcs or unit.guarded_main is not None or not unit.imports:
        return None
    fields = {}
    for statement in unit.main:
        if statement[0] != 'set' or statement[2] is not None or statement[1] in fields:
            return None
        _, name, _, value = statement
        if name in unit.imports:
            return None
        if name == '__all__' and value[0] == 'list' and all(v[:2] == ('literal', 'str') for v in value[1]):
            fields[name] = [v[2] for v in value[1]]
        elif name == '__version__' and value[:2] == ('literal', 'str'):
            fields[name] = value[2]
        else:
            return None
    names = fields.get('__all__', [])
    if sorted(names) != sorted(unit.imports):
        return None
    return fields


class UnitParser(BraceParser):
    def rust_use(self):
        require(not self.rust_member_public, 'public Rust re-exports require package API resolution')
        from_root = self.take('crate')
        require(from_root or self.take('self'), 'Rust imports outside an explicit local module path require dependency resolution')
        self.need('::')
        owner = self.name()
        self.need('::')
        if self.take('{'):
            members = []
            while self.peek() != '}':
                member = self.name()
                members.append((self.name() if self.take('as') else member, member))
                if not self.take(','):
                    break
            self.need('}')
        else:
            member = self.name()
            members = [(self.name() if self.take('as') else member, member)]
        self.need(';')
        for alias, member in members:
            require(alias not in self.rust_uses, 'duplicate Rust import alias ' + alias)
            self.rust_uses[alias] = from_root, owner, member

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
            self.workspace_static = True
            self.java_preamble()
            self.java_class_header()
        elif r:
            self.workspace_static = True
            self.rust_children = set()
            self.rust_uses = {}
            self.rust_crate_preamble()
        end='}' if j else '<eof>'
        while self.peek()!=end:
            self.reset_member();external=False;private=False
            if j:
                if self.java_empty_private_constructor():
                    continue
                public = self.java_static_member()
                private = self.java_member_private
                if self.take('void'):
                    require(public, 'Java main must be public')
                    self.need('main')
                    self.java_main_parameters()
                    self.entry(self.block())
                    continue
            if r:
                if self.rust_item_visibility():
                    continue
                if self.take('use'):
                    self.rust_use()
                    continue
                if self.take('mod'):
                    child = self.name()
                    self.need(';')
                    require(child not in self.rust_children, 'duplicate Rust module declaration ' + child)
                    self.rust_children.add(child)
                    continue
                private = not self.rust_member_public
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
            if j and public:
                self.java_public_members.add(n)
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


def native_include_dirs(root, names):
    require(isinstance(names, (tuple, list)), 'include_dirs must be an array of relative paths')
    directories = []
    for name in names:
        require(isinstance(name, str) and name and not Path(name).anchor, 'include directory must be project-relative')
        directory = (root / name).resolve()
        require(directory.is_relative_to(root) and directory.is_dir(), f'missing or outside include directory: {name}')
        directories.append(directory)
    return tuple(directories)


def native_includes(root, path, lang, snapshots, used, include_dirs, assumed_undefined=None):
    """Expand project headers in compiler search order using shared byte snapshots."""
    active, once = {path}, set()

    def loader(parent):
        def include(relative, macros, *, quoted):
            search = (parent.parent, *include_dirs) if quoted else include_dirs
            require(not relative.startswith('/'), f'outside local header {relative} from {parent.name}')
            for directory in search:
                candidate = (directory / relative).resolve()
                require(candidate.is_relative_to(root), f'missing or outside local header {relative} from {parent.name}')
                if candidate.is_file():
                    break
            else:
                require(not quoted, f'missing or outside local header {relative} from {parent.name}')
                return None
            if candidate in once:
                return ()
            require(candidate not in active, f'cyclic local header {relative} from {parent.name}')
            label = candidate.relative_to(root).as_posix()
            if label not in snapshots:
                from universal_migrator.io import read_bounded_bytes
                snapshots[label] = read_bounded_bytes(candidate, 16 * 1024 * 1024)
            used[label] = snapshots[label]
            active.add(candidate)
            try:
                text = used[label].decode('utf-8-sig')
                return lex(text, lang, include=loader(candidate), macros=macros,
                           pragma_once=lambda: once.add(candidate), assumed_undefined=assumed_undefined)[:-1]
            except (Unsupported, UnicodeError) as error:
                raise Unsupported(f'{label}: {error}') from error
            finally:
                active.remove(candidate)
        return include
    return loader(path)


def read_unit(path, lang, *, label=None, root=None, headers=None, include_dirs=(),
              macros=None, assumed_undefined=None):
    from universal_migrator.io import read_bounded_bytes
    raw = read_bounded_bytes(path, 16 * 1024 * 1024)
    try:
        text = raw.decode('utf-8-sig')
        if lang == 'python':
            unit = RichParser(text, program_name=path.name).program()
            if path.name == '__init__.py' and (exports := _package_exports(unit)):
                unit.package_metadata = exports
                unit.main = []
        elif lang == 'csharp':
            unit = CSharpParser(text, workspace=True).program()
        else:
            used = {}
            include = (native_includes(root, path, lang, headers, used, include_dirs, assumed_undefined)
                       if lang in ('c', 'cpp') and root else None)
            unit = UnitParser(text, lang, include=include, macros=macros, assumed_undefined=assumed_undefined).program()
            unit.header_sources = used
    except (Unsupported, UnicodeError) as error:
        raise Unsupported(f'{label or path.name}: {error}') from error
    return raw, unit


def migrate_workspace(manifest, output, target, source_lang, *, optimize_ir=True):
    manifest = Path(manifest)
    return migrate_workspace_data(manifest.parent, load_manifest(manifest), output, target, source_lang,
                                  optimize_ir=optimize_ir)


def migrate_workspace_data(root, data, output, target, source_lang, *, optimize_ir=True):
    return _migrate_workspace(Path(root).resolve(), data, Path(output), target, source_lang, optimize_ir)


def link_static_classes(programs, language):
    """Resolve qualified scalar calls and enforce package and member visibility."""
    classes = {}
    type_dependencies = {}
    runtime = {'Console', 'System', 'Math', 'Array', 'String'} if language == 'csharp' else {'Arrays', 'System', 'Math', 'Long', 'String'}
    for name, unit in programs.items():
        if unit.lang != language or unit.class_name is None:
            continue
        key = unit.namespace, unit.class_name
        require(len(programs) == 1 or unit.class_name not in runtime,
                f'static class shadows a mapped runtime type: {name}')
        require(key not in classes, f'duplicate {language} class {unit.class_name} in {unit.namespace}')
        classes[key] = name
    for name, unit in programs.items():
        if unit.lang != language:
            continue
        imports = getattr(unit, 'java_imports', {})
        namespaces = getattr(unit, 'project_namespaces', ())
        referenced_types = []
        for namespace in sorted(namespaces):
            require(any(candidate == namespace or candidate.startswith(namespace + '.') for candidate, _ in classes),
                    f'unresolved C# using namespace {namespace} from {name}')
        for owner, package in sorted(imports.items()):
            dependency = classes.get((package, owner))
            require(dependency is not None, f'unresolved Java class import {package}.{owner} from {name}')
            require(package == unit.namespace or programs[dependency].java_class_public,
                    f'inaccessible Java class import {package}.{owner} from {name}')
            referenced_types.append(dependency)
        if referenced_types:
            type_dependencies[name] = referenced_types
        for alias, (owner, member) in unit.static_calls.items():
            package = imports.get(owner, unit.namespace)
            dependency = classes.get((package, owner))
            if dependency is None and language == 'csharp':
                matches = [classes[namespace, owner] for namespace in sorted(namespaces) if (namespace, owner) in classes]
                require(len(matches) <= 1, f'ambiguous C# imported class {owner} from {name}')
                if matches:
                    dependency, = matches
            require(dependency is not None, f'unresolved {language} class {owner} from {name}')
            if language == 'java' and package != unit.namespace:
                require(member in programs[dependency].java_public_members,
                        f'inaccessible Java member {package}.{owner}.{member} from {name}')
            unit.imports[alias] = dependency, member
    return type_dependencies


def rust_module_files(relative, is_entry, children, paths):
    """Resolve Rust's two conventional on-disk locations for declared children."""
    path = PurePosixPath(relative)
    base = path.parent if is_entry or path.name == 'mod.rs' else path.with_suffix('')
    modules = {}
    for child in sorted(children):
        options = [(base / (child + '.rs')).as_posix(), (base / child / 'mod.rs').as_posix()]
        matches = [paths[option] for option in options if option in paths]
        require(len(matches) == 1, f'missing or ambiguous Rust module {child} in {relative}')
        modules[child] = matches[0]
    return modules


def _migrate_workspace(root, data, output, target, source_lang, optimize_ir, *, discovered_units=None,
                       repository_target=None):
    require(target in EXT, 'unknown target')
    require(source_lang in SUFFIX, 'unknown source language')
    entry, modules = manifest_modules(data, qualified=True, optional=('include_dirs', 'console_function'))
    console_function = data.get('console_function')
    if 'console_function' in data:
        require(source_lang == 'python' and isinstance(console_function, str)
                and console_function.isidentifier(), 'console function requires a Python function name')
    include_dirs = native_include_dirs(root, data.get('include_dirs', ()))
    programs, sources, languages, python_paths = {}, {}, {}, {}
    paths = set()
    headers = {}
    for name, spec in sorted(modules.items()):
        require(isinstance(spec, dict) and {'path', 'language'} <= spec.keys() <= {'path', 'language', 'imports'},
                f'invalid module specification for {name}')
        lang = spec['language']
        require(isinstance(lang, str) and lang in SUFFIX, f'invalid language for {name}')
        require(name != entry or lang == source_lang, '--from must match entry language')
        imports = spec.get('imports', {})
        require(isinstance(imports, dict), f'imports must be an object for {name}')
        if discovered_units is None:
            path = source_path(root, spec['path'], SUFFIX[lang], paths)
            raw, unit = read_unit(path, lang, root=root, headers=headers, include_dirs=include_dirs)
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
        for path, header in getattr(unit, 'header_sources', {}).items():
            sources[f'header:{path}'] = header

    java_type_dependencies = link_static_classes(programs, 'java')
    link_static_classes(programs, 'csharp')
    rust_paths = {Path(spec['path']).as_posix(): name for name, spec in modules.items() if languages[name] == 'rust'}
    rust_children = {}
    for name, unit in programs.items():
        if unit.lang != 'rust':
            continue
        children = rust_module_files(Path(modules[name]['path']).as_posix(), name == entry, unit.rust_children, rust_paths)
        rust_children[name] = children
        for alias, (owner, function) in unit.static_calls.items():
            require(owner in children, f'undeclared Rust module {owner} from {name}')
            unit.imports[alias] = children[owner], function
    for name, children in rust_children.items():
        unit = programs[name]
        for alias, (from_root, owner, function) in unit.rust_uses.items():
            scope = rust_children.get(entry, {}) if from_root else children
            require(owner in scope, f'unresolved Rust import {owner}::{function} from {name}')
            unit.imports[alias] = scope[owner], function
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
            exported_unit = programs[owner]
            checks_visibility = exported_unit.lang in ('c', 'cpp', 'csharp') or exported_unit.lang == unit.lang
            require(signature is not None and (not checks_visibility or export not in getattr(exported_unit, 'private', ())),
                    f'missing or private imported function {module}.{function}')
            if unit.lang in ('c', 'cpp'):
                require(unit.protos[alias] == signature, 'prototype mismatch for ' + alias)
            resolved[alias] = owner, export
        for module in sorted(getattr(unit, "module_dependencies", ())):
            visit(module)
        for child in rust_children.get(name, {}).values():
            visit(child)
        bindings[name] = resolved
        visiting.remove(name)
        seen.add(name)
        if name in python_paths:
            initializers.extend(package_initializers(name, python_paths))
        initializers.extend(java_type_dependencies.get(name, ()))

    visit(entry)
    while initializers:
        visit(initializers.popleft())
    require(seen == programs.keys(), 'unreachable modules: ' + ', '.join(sorted(programs.keys() - seen)))
    for name, unit in programs.items():
        unit.imports = bindings[name]
    ir = TypedIR(programs, entry, console_function=console_function)
    if optimize_ir:
        optimize_typed(ir)
    code = RichEmit(target).render(ir).encode('utf-8')
    metadata = {'format': 'workspace-v1', 'entry': entry, 'languages': languages}
    if package := getattr(programs[entry], 'package_metadata', None):
        metadata['package'] = package
        metadata['exports'] = {alias: ir.maps[entry][alias] for alias in package['__all__']}
    preprocessor = {name: unit.preprocessor_evidence for name, unit in programs.items()
                    if getattr(unit, 'preprocessor_evidence', None)}
    if preprocessor:
        metadata['preprocessor_evidence'] = preprocessor
    if console_function is not None:
        metadata.update(console_function=console_function, migration_mode='legacy-portable', status='generated')
    if repository_target is not None:
        metadata['repository_target'] = repository_target
    return write_project_output(output, target, code, metadata, sources,
                                discovered=data if discovered_units is not None else None)
