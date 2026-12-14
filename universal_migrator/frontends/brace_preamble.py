"""Supported Java class headers and Rust crate attributes."""
from .brace_lexer import java_text


def qualified_name(self):
    parts = [self.name()]
    while self.take('.'):
        if self.take('*'):
            return '.'.join([*parts, '*'])
        parts.append(self.name())
    return '.'.join(parts)


def java_preamble(self):
    if self.take('package'):
        package = self.qualified_name()
        if package.endswith('.*'):
            self.err('Java package declaration requires a qualified name')
        self.namespace = package
        self.need(';')
    while self.take('import'):
        if self.take('static'):
            self.err('Java static imports require dependency resolution')
        if self.workspace_static and self.peek() not in ('java', 'javax', 'jdk'):
            package, _, name = self.qualified_name().rpartition('.')
            if not package or name in ('*', 'Arrays', 'System', 'Math', 'Long', 'String'):
                self.err('unsupported Java project import')
            if name in self.java_imports and self.java_imports[name] != package:
                self.err('ambiguous Java class import ' + name)
            self.java_imports[name] = package
            self.need(';')
            continue
        self.need('java');self.need('.')
        if self.take('lang'):
            self.need('.')
            if self.peek() not in ('String', 'System', '*'):
                self.err('unsupported Java import')
            self.pop()
        elif self.take('util'):
            self.need('.');self.need('Arrays');self.java_arrays_imported=True
        else:
            self.err('Java imports outside the supported java.lang/java.util scope require dependency resolution')
        self.need(';')


def java_annotations(self):
    while self.take('@'):
        if self.take('java'):
            for name in ('.', 'lang', '.'):
                self.need(name)
        if not self.take('SuppressWarnings'):
            self.err('unsupported Java annotation')
        self.need('(')
        multiple = self.take('{')
        if not multiple or self.peek() != '}':
            if not self.peek().startswith('"'):
                self.err('expected warning name string')
            java_text(self.pop())
            while multiple and self.take(',') and self.peek() != '}':
                if not self.peek().startswith('"'):
                    self.err('expected warning name string')
                java_text(self.pop())
        if multiple:
            self.need('}')
        self.need(')')


def java_class_header(self):
    self.java_annotations()
    self.java_class_public = self.take('public')
    self.take('final')
    self.need('class')
    name = self.name()
    if name == 'String':
        self.err('Java entry class may not shadow java.lang.String')
    if self.java_imports.get(name, self.namespace) != self.namespace:
        self.err('Java class declaration conflicts with import ' + name)
    self.need('{')
    self.class_name = name
    return name


def java_empty_private_constructor(self):
    """Consume an inert constructor on a class used only through static members."""
    if self.peek() != 'private' or self.tokens[self.i + 1].text != self.class_name:
        return False
    if self.java_has_constructor:
        self.err('duplicate Java constructor')
    self.pop()
    self.pop()
    for token in ('(', ')', '{', '}'):
        self.need(token)
    self.java_has_constructor = True
    return True


def java_main_parameters(self):
    self.need('(')
    self.take('final')
    if self.take('java'):
        for name in ('.', 'lang', '.'):
            self.need(name)
    self.need('String')
    if self.take('['):
        self.need(']')
        arg = self.name()
    elif self.take('.'):
        self.need('.')
        self.need('.')
        arg = self.name()
    else:
        arg = self.name()
        self.need('[')
        self.need(']')
    self.need(')')
    self.java_parameter_names.add(arg)
    return arg


def java_static_member(self):
    self.java_annotations()
    modifiers = set()
    while self.peek() in {'public', 'private', 'protected', 'static', 'final'}:
        modifier = self.pop()
        if modifier in modifiers:
            self.err(f'duplicate Java modifier {modifier!r}')
        modifiers.add(modifier)
    if 'static' not in modifiers or len(modifiers & {'public', 'private', 'protected'}) > 1:
        self.err('expected a supported Java static member')
    self.java_member_private = 'private' in modifiers
    return 'public' in modifiers


def rust_attribute(self, *, inner=False):
    self.need('[')
    if self.take('allow') or self.take('warn'):
        self.need('(')
        while self.peek() != ')':
            self.name()
            while self.take('::'):
                self.name()
            if not self.take(','):
                break
        self.need(')')
        kind = 'lint'
    elif not inner and self.take('inline'):
        if self.take('('):
            if self.peek() not in ('always', 'never'):
                self.err('expected always or never in Rust inline annotation')
            self.pop()
            self.need(')')
        kind = 'hint'
    elif not inner and self.take('cfg'):
        self.need('(')
        positive = not self.take('not')
        if not positive:
            self.need('(')
        if not self.take('test'):
            self.err('Rust cfg needs build configuration, except for test or not(test)')
        if not positive:
            self.need(')')
        self.need(')')
        kind = 'test' if positive else 'production'
    else:
        self.err('unsupported Rust attribute')
    self.need(']')
    return kind


def rust_crate_preamble(self):
    while self.peek() == '#' and self.tokens[self.i + 1].text == '!':
        self.pop()
        self.pop()
        self.rust_attribute(inner=True)


def rust_item_visibility(self):
    """Consume the item prefix, returning True for an inactive test module."""
    attributes = set()
    while self.take('#'):
        attributes.add(self.rust_attribute())
    if attributes == {'test'} and self.take('mod'):
        self.name()
        self.need(';')
        return True
    if 'test' in attributes:
        self.err('only out-of-line #[cfg(test)] modules may be omitted in production')
    self.rust_member_public = self.take('pub')
    if self.rust_member_public and self.take('('):
        self.need('crate')
        self.need(')')
    return False
