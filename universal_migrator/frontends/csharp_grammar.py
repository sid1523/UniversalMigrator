"""Primitive types, precedence and local scopes for the C# parser."""
from dataclasses import dataclass, field


_TYPES = {'int': 'int32', 'long': 'int', 'double': 'float', 'bool': 'bool', 'string': 'str'}


_OPS = {
    '||': (10, 'or'), '&&': (20, 'and'),
    '==': (30, '=='), '!=': (30, '!='),
    '<': (40, '<'), '>': (40, '>'), '<=': (40, '<='), '>=': (40, '>='),
    '+': (60, '+'), '-': (60, '-'), '*': (70, '*'), '/': (70, '/'), '%': (70, '%'),
}


_KEYWORDS = {
    'abstract', 'as', 'base', 'bool', 'break', 'byte', 'case', 'catch', 'char',
    'checked', 'class', 'const', 'continue', 'decimal', 'default', 'delegate',
    'do', 'double', 'else', 'enum', 'event', 'explicit', 'extern', 'false',
    'finally', 'fixed', 'float', 'for', 'foreach', 'goto', 'if', 'implicit',
    'in', 'int', 'interface', 'internal', 'is', 'lock', 'long', 'namespace',
    'new', 'null', 'object', 'operator', 'out', 'override', 'params', 'private',
    'protected', 'public', 'readonly', 'ref', 'return', 'sbyte', 'sealed',
    'short', 'sizeof', 'stackalloc', 'static', 'string', 'struct', 'switch',
    'this', 'throw', 'true', 'try', 'typeof', 'uint', 'ulong', 'unchecked',
    'unsafe', 'ushort', 'using', 'var', 'virtual', 'void', 'volatile', 'while',
}


@dataclass
class _LocalScope:
    bindings: dict[str, str] = field(default_factory=dict)
    descendant_names: set[str] = field(default_factory=set)
    member_references: set[str] = field(default_factory=set)
