"""Bind declarative Python argparse schemas to portable command-line operations."""
import argparse
import ast
import keyword
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import NoReturn

from universal_migrator.errors import Unsupported


INTEGER_LIMIT_TEXT = '4300' if sys.version_info < (3, 11) else '4300 digits'
_FLAG_NAME_RE = re.compile(r'-[A-Za-z]|--[A-Za-z][A-Za-z0-9_-]*')
_HELP_PCT_RE = re.compile(r'%(?!%|\((?:prog|default|dest|metavar)\)s)')
_USAGE_PCT_RE = re.compile(r'%(?!\(prog\)s)')


@dataclass(frozen=True)
class Schema:
    flags: str
    positions: tuple
    labels: str
    required: tuple
    switches: tuple
    count: int
    program: str
    usage: str
    help: str
    abbreviate: bool
    legacy_short_options: bool
    eager_ambiguity: bool
    positional: tuple = ()


def fail(node, message) -> NoReturn:
    raise Unsupported(f'line {node.lineno}:{node.col_offset + 1}: argparse {message}')


def literal(node, types):
    if (not isinstance(node, ast.Constant) or type(node.value) not in types
            or (type(node.value) is str and ('\0' in node.value or len(node.value) > 8192
                or any(0xd800 <= ord(char) <= 0xdfff for char in node.value)))):
        fail(node, 'requires a bounded literal declaration')
    return node.value


def is_member(node, names, member):
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id in names and node.attr == member)


def call_arguments(call, supported, *, suppress_names=(), formatter_names=()):
    result = {}
    for item in call.keywords:
        if item.arg not in supported or item.arg in result:
            fail(item, 'unsupported or duplicate keyword')
        if item.arg == 'default' and is_member(item.value, suppress_names, 'SUPPRESS'):
            result[item.arg] = argparse.SUPPRESS
        elif item.arg == 'formatter_class' and is_member(
                item.value, formatter_names, 'ArgumentDefaultsHelpFormatter'):
            result[item.arg] = argparse.ArgumentDefaultsHelpFormatter
        else:
            result[item.arg] = literal(item.value, supported[item.arg])
    return result


def assignment(node):
    if (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call)):
        return node.targets[0].id, node.value
    return None, None


@lru_cache(maxsize=1)
def decimal_digits():
    return ''.join(chr(code) for code in range(0x110000) if chr(code).isdecimal())


@lru_cache(maxsize=1)
def nonprintable_ranges():
    ranges = []
    first = None
    for code in range(0x110001):
        if code < 0x110000 and not chr(code).isprintable():
            first = code if first is None else first
        elif first is not None:
            ranges.extend((first, code))
            first = None
    return tuple(ranges)


@lru_cache(maxsize=1)
def option_semantics():
    # These two changes shipped independently and were backported to some
    # CPython maintenance releases. Probe the standard library for both.
    class Probe(argparse.ArgumentParser):
        def print_help(self, file=None):
            pass

        def exit(self, status=0, message=None):
            raise SystemExit(status)

        def error(self, message):
            self.exit(2)

    parser = Probe(prog='probe')
    parser.add_argument('--output')
    parser.add_argument('--outline')

    def rejected(args):
        try:
            parser.parse_args(args)
        except SystemExit as exc:
            return exc.code != 0
        return False

    return rejected(['-hx']), rejected(['-h', '--out'])


class Bindings(ast.NodeTransformer):
    def __init__(self, aliases, constructors, sys_names, prefix, program):
        self.aliases = aliases
        self.constructors = constructors
        self.sys_names = sys_names
        self.prefix = prefix
        self.program = program
        self.operations = {}
        self.namespace = None
        self.present = frozenset()

    def operation(self, original, kind, data, *args):
        name = self.prefix + 'argparse_' + str(len(self.operations))
        self.operations[name] = (kind, data)
        return ast.copy_location(ast.Call(ast.Name(name, ast.Load()), list(args), []), original)

    def resolve_schema(self, constructor, declarations):
        if constructor.args:
            fail(constructor, 'constructor accepts keyword arguments only')
        settings = call_arguments(constructor, {
            'add_help': (bool,), 'allow_abbrev': (bool,), 'description': (str, type(None)),
            'epilog': (str, type(None)), 'prog': (str,), 'usage': (str, type(None)),
            'formatter_class': (),
        }, formatter_names=self.aliases)
        settings.setdefault('prog', self.program)
        formatter_type = settings.pop('formatter_class', argparse.HelpFormatter)
        def formatter(prog):
            return formatter_type(prog, width=78)
        parser = argparse.ArgumentParser(**settings, formatter_class=formatter)
        fields = {}
        flags, positions, labels, required = [], [], [], []
        switches = []
        positional = []
        if settings.get('add_help', True):
            flags.extend(('-h', '--help'))
            positions.extend((-1, -1))
            labels.append('-h/--help')
        if len(declarations) > 32:
            fail(constructor, 'schema exceeds 32 actions')
        for call in declarations:
            names = [literal(arg, (str,)) for arg in call.args]
            is_positional = len(names) == 1 and names[0].isascii() and names[0].isidentifier()
            if not is_positional and (not 1 <= len(names) <= 8 or any(
                    not _FLAG_NAME_RE.fullmatch(name) for name in names)):
                fail(call, 'requires one-character short options or named long options')
            settings_arg = call_arguments(call, {
                'action': (str,), 'default': (str, bool, type(None)), 'dest': (str,),
                'help': (str, type(None)), 'metavar': (str,), 'required': (bool,),
            }, suppress_names=self.aliases)
            if isinstance(settings_arg.get('help'), str) and _HELP_PCT_RE.search(
                    settings_arg['help'].replace('%%', '')):
                fail(call, 'unsupported help interpolation')
            action = settings_arg.get('action', 'store')
            if is_positional and (action != 'store' or settings_arg.keys() - {'help', 'metavar', 'action'}):
                fail(call, 'positional arguments require a single string value')
            switch = action in ('store_true', 'store_false')
            if action not in ('store', 'help') and not switch:
                fail(call, 'unsupported action (expected store, store_true, store_false, or help)')
            if action == 'store' and (settings_arg.get('default') is argparse.SUPPRESS
                                     or type(settings_arg.get('default')) is bool):
                fail(call, 'string store requires a string or None default')
            if switch and 'default' in settings_arg and type(settings_arg['default']) is not bool:
                fail(call, 'boolean action requires a boolean default')
            try:
                declared = parser.add_argument(*names, **settings_arg)
            except (argparse.ArgumentError, TypeError, ValueError) as exc:
                fail(call, str(exc))
            if not is_positional:
                flags.extend(names)
            if action == 'help':
                positions.extend((-1,) * len(names))
                if not labels:
                    labels.append('/'.join(names))
                elif not labels[0]:
                    labels[0] = '/'.join(names)
                elif labels[0] != '/'.join(names):
                    fail(call, 'supports one help action per schema')
                continue
            if (not declared.dest.isascii() or not declared.dest.isidentifier()
                    or keyword.iskeyword(declared.dest) or declared.dest.startswith('__')
                    or declared.dest in fields):
                fail(call, 'requires one unique identifier for each namespace field')
            index = len(fields)
            fields[declared.dest] = (index, declared.default, declared.required, action)
            if switch:
                switches.append(index)
            if is_positional:
                positional.append(index)
            else:
                positions.extend((index,) * len(names))
            if declared.required:
                required.append(index)
            if not labels:
                labels.append('')
            labels.append((declared.metavar or declared.dest) if is_positional else '/'.join(names))
        usage_template = settings.get('usage')
        if usage_template and _USAGE_PCT_RE.search(usage_template.replace('%%', '')):
            fail(constructor, 'unsupported usage interpolation')
        try:
            usage, help_text = parser.format_usage(), parser.format_help()
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            fail(constructor, f'invalid help formatting: {exc}')
        schema = Schema('\n'.join(flags) + '\n', tuple(positions), '\n'.join(labels) + '\n',
                        tuple(required), tuple(switches), len(fields), parser.prog, usage, help_text,
                        settings.get('allow_abbrev', True), *option_semantics(), tuple(positional))
        return schema, fields

    def scope(self, body):
        declarations = []
        for index, statement in enumerate(body):
            name, call = assignment(statement)
            if call is not None and (is_member(call.func, self.aliases, 'ArgumentParser')
                    or isinstance(call.func, ast.Name) and call.func.id in self.constructors):
                if declarations:
                    fail(statement, 'supports one parser per lexical scope')
                declarations.append((index, name, call))
        if not declarations:
            return [self.visit(node) for node in body]
        index, parser_name, constructor = declarations[0]
        end = index + 1
        options = []
        while end < len(body):
            statement = body[end]
            if (not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call)
                    or not is_member(statement.value.func, (parser_name,), 'add_argument')):
                break
            options.append(statement.value)
            end += 1
        if end == len(body):
            fail(constructor, 'parser setup must end in parse_args')
        namespace, parse = assignment(body[end])
        if (parse is None or not is_member(parse.func, (parser_name,), 'parse_args')
                or parse.keywords or len(parse.args) > 1 or namespace == parser_name):
            fail(body[end], 'requires a local parse_args result and zero or one argv argument')
        if {parser_name, namespace} & (self.aliases | self.constructors | self.sys_names):
            fail(body[end], 'cannot replace an imported name with a parser or namespace')
        prefix = [self.visit(node) for node in body[:index]]
        schema, fields = self.resolve_schema(constructor, options)
        argv = self.visit(parse.args[0]) if parse.args else self.operation(parse, 'cli_view', None)
        bound = ast.copy_location(ast.Assign([ast.Name(namespace, ast.Store())],
                                            self.operation(parse, 'argparse_scan', schema, argv)), body[end])
        remainder = body[end + 1:]
        previous = self.namespace
        self.namespace = (namespace, fields)
        try:
            expanded = [self.visit(node) for node in remainder]
        finally:
            self.namespace = previous
        for statement in [*prefix, *expanded]:
            if any(isinstance(node, ast.Name) and node.id == parser_name for node in ast.walk(statement)):
                fail(statement, 'parser object escapes its declaration')
        return [*prefix, bound, *expanded]

    def visit_Module(self, node):
        node.body = self.scope(node.body)
        return node

    def visit_FunctionDef(self, node):
        if self.namespace is not None:
            fail(node, 'cannot capture a parser namespace')
        if node.name in self.aliases | self.constructors | self.sys_names:
            fail(node, 'import binding is shadowed')
        node.args = self.visit(node.args)
        node.body = self.scope(node.body)
        return node

    def visit_arg(self, node):
        if node.arg in self.aliases | self.constructors | self.sys_names:
            fail(node, 'import binding is shadowed')
        return node

    def visit_If(self, node):
        test = node.test
        if (self.namespace is None and isinstance(test, ast.Compare) and len(test.ops) == 1
                and isinstance(test.ops[0], ast.Eq) and isinstance(test.left, ast.Name)
                and test.left.id == '__name__' and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == '__main__' and not node.orelse):
            node.body = self.scope(node.body)
            return node
        present = self.present
        node.test = self.visit(test)
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1
                and isinstance(test.ops[0], (ast.Is, ast.IsNot)) and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value is None and (spec := self.field(test.left)) is not None):
            node.body = [self.visit(statement) for statement in node.body]
            node.orelse = [self.visit(statement) for statement in node.orelse]
            return node
        try:
            positive = isinstance(test.ops[0], ast.IsNot)
            self.present = present | {spec[0]} if positive else present
            node.body = [self.visit(statement) for statement in node.body]
            self.present = present if positive else present | {spec[0]}
            node.orelse = [self.visit(statement) for statement in node.orelse]
        finally:
            self.present = present
        return node

    def visit_Name(self, node):
        if node.id in self.aliases | self.constructors:
            fail(node, 'imported parser binding escapes its declaration')
        if node.id in self.sys_names and not isinstance(node.ctx, ast.Load):
            fail(node, 'sys import binding is shadowed')
        if self.namespace and node.id == self.namespace[0]:
            fail(node, 'namespace must be read by a declared field')
        return node

    def field(self, node):
        if self.namespace and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == self.namespace[0]:
            spec = self.namespace[1].get(node.attr)
            if spec is None or not isinstance(node.ctx, ast.Load):
                fail(node, 'namespace field is undeclared or mutated')
            return spec
        return None

    def field_operation(self, node, spec, mode):
        index, default, required, action = spec
        return self.operation(node, 'argparse_value', (index, mode, default, required, action),
                              ast.Name(self.namespace[0], ast.Load()))

    def visit_Attribute(self, node):
        if (spec := self.field(node)) is not None:
            if spec[3] in ('store_true', 'store_false'):
                return self.field_operation(node, spec, 'bool')
            if spec[1] is None and not spec[2] and spec[0] not in self.present:
                fail(node, 'nullable text requires int() or an explicit None identity test')
            return self.field_operation(node, spec, 'str')
        return self.generic_visit(node)

    def visit_Call(self, node):
        if (isinstance(node.func, ast.Name) and node.func.id == 'int' and len(node.args) == 1
                and not node.keywords and (spec := self.field(node.args[0])) is not None):
            if spec[3] != 'store':
                fail(node, 'int conversion of a boolean field is outside this binding')
            return self.field_operation(node, spec, 'int')
        return self.generic_visit(node)

    def visit_Compare(self, node):
        if (len(node.ops) == 1 and isinstance(node.ops[0], (ast.Is, ast.IsNot))
                and isinstance(node.comparators[0], ast.Constant) and node.comparators[0].value is None
                and (spec := self.field(node.left)) is not None):
            check = self.field_operation(node, spec, 'none')
            return ast.copy_location(ast.UnaryOp(ast.Not(), check), node) if isinstance(node.ops[0], ast.IsNot) else check
        return self.generic_visit(node)

    def visit_Subscript(self, node):
        if (is_member(node.value, self.sys_names, 'argv') and isinstance(node.slice, ast.Slice)
                and isinstance(node.slice.lower, ast.Constant) and type(node.slice.lower.value) is int
                and node.slice.lower.value == 1 and node.slice.upper is None and node.slice.step is None):
            return self.operation(node, 'cli_view', None)
        return self.generic_visit(node)


def bind(source, prefix, program):
    """Return rewritten primitive expressions and their resolved bindings."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise Unsupported('invalid Python syntax for argparse binding: ' + str(exc)) from exc
    aliases, constructors, sys_names = set(), set(), set()
    imports = set()
    for statement in tree.body:
        if isinstance(statement, ast.Import):
            if any(item.name == 'argparse' for item in statement.names):
                imports.add(id(statement))
            for item in statement.names:
                if item.name == 'argparse':
                    aliases.add(item.asname or item.name)
                elif item.name == 'sys':
                    sys_names.add(item.asname or item.name)
        elif isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module == 'argparse':
            imports.add(id(statement))
            for item in statement.names:
                if item.name != 'ArgumentParser':
                    fail(statement, 'only ArgumentParser can be imported directly')
                constructors.add(item.asname or item.name)
    if not aliases and not constructors:
        return source, {}
    if 'parse_args' in source:
        from universal_migrator.frontends.python_cli import normalize_factory
        normalize_factory(tree)
    imported = [item.asname or item.name.split('.')[0] for node in tree.body
                if isinstance(node, (ast.Import, ast.ImportFrom)) for item in node.names]
    for name in aliases | constructors | sys_names:
        if imported.count(name) != 1:
            raise Unsupported('ambiguous argparse import identity: ' + name)
    tree.body = [node for node in tree.body
                 if not (id(node) in imports and isinstance(node, ast.ImportFrom))]
    for node in tree.body:
        if id(node) in imports:
            node.names = [item for item in node.names if item.name != 'argparse']
    tree.body = [node for node in tree.body if not isinstance(node, ast.Import) or node.names]
    bindings = Bindings(aliases, constructors, sys_names, prefix, program)
    try:
        result = bindings.visit(tree)
        return ast.unparse(ast.fix_missing_locations(result)) + '\n', bindings.operations
    except RecursionError as exc:
        raise Unsupported('argparse binding exceeds supported nesting depth') from exc
