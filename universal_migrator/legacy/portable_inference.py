"""Resolve monomorphic Python function signatures before typing function bodies."""
from collections import defaultdict, deque

from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.legacy.portable_collections import ARRAY_MUTATIONS, METHODS, STRING_TRIM
from universal_migrator.legacy.portable_library import SIGNATURES


VALUE_TYPES = frozenset(('int', 'float', 'bool', 'str', 'list', 'argv_view', 'cli_namespace'))
NUMERIC_PAIRS = (('int', 'int'), ('float', 'float'))


def has_value_return(body):
    for statement in body:
        kind = statement[0]
        if kind == 'return':
            return True
        if kind == 'range_unit' and has_value_return(statement[1]):
            return True
        if kind in ('if', 'while') and has_value_return(statement[2]):
            return True
        if kind == 'if' and has_value_return(statement[3]):
            return True
    return False


class Constraints:
    def __init__(self):
        self.domains = []
        self.relations = []
        self.uses = defaultdict(list)

    def slot(self, annotation=None):
        index = len(self.domains)
        self.domains.append({annotation} if annotation else set(VALUE_TYPES))
        return index

    def relation(self, slots, choices, description):
        slots = tuple(slots)
        rows = tuple(row for row in choices if len(row) == len(slots)
                     and len(set(slots)) == len(set(zip(slots, row))))
        if not rows:
            raise Unsupported('incompatible Python inference constraint: ' + description)
        index = len(self.relations)
        self.relations.append((slots, rows, description))
        for slot in set(slots):
            self.uses[slot].append(index)

    def equal(self, first, second, description):
        self.relation((first, second), ((t, t) for t in sorted(VALUE_TYPES)), description)

    def restrict(self, slot, choices, description):
        self.relation((slot,), ((t,) for t in choices), description)

    def solve(self):
        pending = deque(range(len(self.relations)))
        queued = set(pending)
        while pending:
            index = pending.popleft()
            queued.remove(index)
            slots, rows, description = self.relations[index]
            viable = [row for row in rows if all(t in self.domains[s] for s, t in zip(slots, row))]
            if not viable:
                raise Unsupported('incompatible Python inference constraint: ' + description)
            for slot, types in zip(slots, zip(*viable)):
                domain = set(types)
                if domain != self.domains[slot]:
                    self.domains[slot] = domain
                    for dependent in self.uses[slot]:
                        if dependent not in queued:
                            pending.append(dependent)
                            queued.add(dependent)

    def resolve(self, slot, description):
        domain = self.domains[slot]
        if len(domain) != 1:
            raise Unsupported(f'cannot infer {description}; possible types: {", ".join(sorted(domain))}')
        return next(iter(domain))


class PythonConstraints:
    def __init__(self, constraints, names, signatures, params=(), result=None):
        self.type = constraints
        self.names = names
        self.signatures = signatures
        self.locals = dict(params)
        self.result = result

    def local(self, name):
        if name not in self.locals:
            self.locals[name] = self.type.slot()
        return self.locals[name]

    def call(self, name, args, result=None):
        parameters, returned, annotation = self.signatures.get(self.names.get(name), ((), None, None))
        operands = [self.expr(arg) for arg in args]
        if len(parameters) != len(operands):
            return False
        for parameter, argument in zip(parameters, operands):
            self.type.equal(parameter, argument, f'argument of {name}')
        if result is not None and returned is not None:
            self.type.equal(result, returned, f'return from {name}')
        return annotation == 'void'

    def expr(self, node):
        kind = node[0]
        if kind == 'var':
            return self.local(node[1])
        result = self.type.slot()
        operands, choices = (), ()
        if kind == 'literal':
            choices = ((node[1],),)
        elif kind == 'portable_array' and node[1] == 'list_appended':
            operands, choices = node[2], (('list', 'int', 'list'),)
        elif kind == 'list':
            operands = node[1]
            choices = (('int',) * len(operands) + ('list',),)
        elif kind == 'file_size':
            operands, choices = node[1:], (('str', 'int'),)
        elif kind == 'int_conversion':
            operands = node[1:]
            choices = tuple((t, 'int') for t in ('str', 'float', 'int'))
        elif kind == 'text':
            operands = node[1:]
            choices = tuple((t, 'str') for t in ('str', 'bool', 'int'))
        elif kind == 'cli_view':
            choices = (('argv_view',),)
        elif kind == 'argparse_scan':
            operands, choices = (node[1],), (('argv_view', 'cli_namespace'),)
        elif kind == 'argparse_value':
            operands = (node[1],)
            choices = (('cli_namespace', 'bool' if node[2][1] == 'none' else node[2][1]),)
        elif kind in ('index', 'portable_slice'):
            value = node[1]
            if value == ('cli_argv',):
                operands, choices = (node[2],), (('int', 'str'),)
            else:
                operands = (value, *(part for part in node[2:] if part is not None))
                index = ('int',) * (len(operands) - 1)
                choices = (('str', *index, 'str'),
                           ('list', *index, 'int' if kind == 'index' else 'list'))
        elif kind == 'range_check':
            operands, choices = node[1:], (('int', 'int'),)
        elif kind == 'none_test':
            choices = (('bool',),)
        elif kind == 'call':
            if node[1] == 'len':
                if node[2] == (('cli_argv',),):
                    choices = (('int',),)
                else:
                    operands, choices = node[2], (('str', 'int'), ('list', 'int'))
            else:
                self.call(node[1], node[2], result)
        elif kind == 'library_call':
            _, module, member, operands = node
            choices = tuple((*args, value) for args, (value, _) in SIGNATURES.get((module, member), {}).items())
        elif kind == 'portable_method':
            _, receiver, method, args = node
            operands = (receiver, *args)
            choices = tuple((ty, *params, value) for (ty, name), (_, params, value) in METHODS.items()
                            if name == method and len(params) == len(args))
            if (method in STRING_TRIM and len(args) <= 1) or (method == 'upper' and not args):
                choices = (('str',) * (2 + len(args)),)
        elif kind == 'membership':
            operands = node[1:3]
            choices = (('str', 'str', 'bool'), ('int', 'list', 'bool'))
        elif kind == 'unary':
            operands = (node[2],)
            choices = (('bool', 'bool'),) if node[1] == 'not' else NUMERIC_PAIRS
        elif kind == 'binary':
            op = node[1]
            operands = node[2:]
            pairs = NUMERIC_PAIRS
            if op == '+':
                pairs += (('str', 'str'),)
            elif op in ('%', '//', '**'):
                pairs = (('int', 'int'),)
            elif op in ('and', 'or'):
                pairs = (('bool', 'bool'),)
            elif op in ('==', '!='):
                pairs += (('bool', 'bool'), ('str', 'str'))
            elif op == '/':
                pairs += (('int', 'float'), ('float', 'int'))
            choices = tuple((left, right,
                             'bool' if op in ('==', '!=', '<', '>', '<=', '>=') else
                             'float' if op == '/' else left) for left, right in pairs)
            if op in ('+', '==', '!='):
                choices += (('list', 'list', 'list' if op == '+' else 'bool'),)
            if op == '*':
                choices += (('list', 'int', 'list'), ('int', 'list', 'list'))
        elif kind == 'conditional':
            operands = node[1:]
            choices = tuple(('bool', t, t, t) for t in sorted(VALUE_TYPES))
        elif kind == 'csv_int_read':
            operands, choices = node[1:], (('str', 'list'),)
        elif kind == 'csv_row':
            operands, choices = node[1:], (('list', 'str'),)
        elif kind == 'file_read':
            operands, choices = node[1:], (('str', 'bool', 'str'),)
        elif kind == 'file_write':
            operands, choices = node[1:], (('str', 'str', 'bool', 'int'),)
        elif kind == 'regex_fullmatch':
            operands, choices = node[1], (('str', 'str', 'list', 'list', 'list', 'int', 'bool'),)
        if choices:
            self.type.relation((*map(self.expr, operands), result), choices, kind)
        return result

    def block(self, statements):
        for statement in statements:
            kind = statement[0]
            if kind == 'set':
                _, name, annotation, value = statement
                slot = self.local(name)
                if annotation:
                    self.type.restrict(slot, (annotation,), name)
                if value[0] == 'call' and self.signatures.get(
                        self.names.get(value[1]), (None, None, None))[2] == 'void':
                    self.call(value[1], value[2])
                elif value[0] != 'none':
                    self.type.equal(slot, self.expr(value), f'assignment to {name}')
            elif kind == 'return' and self.result is not None:
                self.type.equal(self.result, self.expr(statement[1]), 'return value')
            elif kind == 'call_statement':
                self.call(statement[1], statement[2])
            elif kind in ('if', 'while'):
                self.type.restrict(self.expr(statement[1]), ('bool',), kind)
                self.block(statement[2])
                if kind == 'if':
                    self.block(statement[3])
            elif kind == 'range_unit':
                self.block(statement[1])
            elif kind == 'store':
                _, name, index, value = statement
                self.type.restrict(self.local(name), ('list',), kind)
                self.type.restrict(self.expr(index), ('int',), kind)
                self.type.restrict(self.expr(value), ('int',), kind)
            elif kind == 'portable_mutation':
                _, name, args = statement
                self.type.relation(tuple(map(self.expr, args)), (ARRAY_MUTATIONS[name],), name)
            elif kind == 'file_effect':
                self.expr(statement[1])
            elif kind in ('print', 'print_many', 'cli_exit'):
                values = statement[1] if kind == 'print_many' else statement[1:]
                allowed = ('int', 'str') if kind == 'cli_exit' else ('int', 'bool', 'str')
                for value in values:
                    self.type.restrict(self.expr(value), allowed, kind)


def resolve_signatures(programs, entry, maps, signatures):
    unresolved = {name for name, (params, result) in signatures.items() if None in (*params, result)}
    if not unresolved:
        return
    constraints = Constraints()
    slots = {name: (tuple(constraints.slot(t) for t in params),
                    None if result == 'void' else constraints.slot(result), result)
             for name, (params, result) in signatures.items()}
    declarations = {}
    for module, program in programs:
        if program.lang != 'python':
            continue
        names = maps[module]
        for name, params, _, body in program.funcs:
            qualified = names[name]
            parameters, result, _ = slots[qualified]
            declarations[qualified] = (module, name, params)
            PythonConstraints(constraints, names, slots,
                              zip((param for param, _ in params), parameters), result).block(body)
        main = [*program.main, *(program.guarded_main or ())] if module == entry else program.main
        PythonConstraints(constraints, names, slots).block(main)
    constraints.solve()
    for name in sorted(unresolved):
        module, function, params = declarations[name]
        parameters, result, annotation = slots[name]
        location = f'{module}.{function}'
        signatures[name] = (
            tuple(constraints.resolve(slot, f'parameter {param} of {location}')
                  for (param, _), slot in zip(params, parameters)),
            annotation or constraints.resolve(result, f'return type of {location}'),
        )
