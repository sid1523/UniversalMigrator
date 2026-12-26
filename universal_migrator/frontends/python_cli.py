"""Normalize guarded Python CLIs with a declarative argparse factory."""
import ast
from copy import deepcopy
import re

from universal_migrator.legacy.frontend import Unsupported


def _plain_function(node):
    return (isinstance(node, ast.FunctionDef) and not node.decorator_list
            and not node.args.posonlyargs and not node.args.kwonlyargs
            and not node.args.vararg and not node.args.kwarg and not getattr(node, 'type_params', ()))


def _member(n, owner, member):
    return isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == owner and n.attr == member


def _inline_factory(tree):
    """Inline a single-use argument factory and its zero-arg CLI caller."""
    guard = tree.body[-1]
    if not (isinstance(guard, ast.If) and not guard.orelse and len(guard.body) == 1
            and ast.unparse(guard.test) == "__name__ == '__main__'"):
        return False
    match guard.body[0]:
        case ast.Expr(value=ast.Call(func=exit_fn, args=[ast.Call(func=ast.Name(id=entry), args=[], keywords=[])], keywords=[])) if _member(exit_fn, 'sys', 'exit'):
            pass
        case _:
            return False
    functions = {n.name: n for n in tree.body if _plain_function(n) and not n.args.args}
    main = functions.get(entry)
    if not main or len(main.body) < 2 or not isinstance(main.body[-1], ast.Return) or not main.body[-1].value:
        return False
    match main.body[0]:
        case ast.Assign(targets=[ast.Name(id=namespace)], value=ast.Call(func=ast.Name(id=helper), args=[], keywords=[])):
            pass
        case _:
            return False
    factory = functions.get(helper)
    if not factory or helper == entry or len(factory.body) < 3:
        return False
    match factory.body[0]:
        case ast.Assign(targets=[ast.Name(id=parser)], value=ast.Call(func=ctor)) if _member(ctor, 'argparse', 'ArgumentParser'):
            pass
        case _:
            return False
    if not isinstance(factory.body[-1], ast.Return) or ast.unparse(factory.body[-1]) != 'return ' + namespace:
        return False
    if sum(isinstance(n, ast.Name) and n.id in (helper, entry) for n in ast.walk(tree)) != 2:
        return False
    if any(isinstance(n, ast.Name) and n.id == parser for n in ast.walk(main)):
        return False
    setup = list(factory.body[:-1])
    if isinstance(setup[-1], ast.Assign) and len(setup[-1].targets) == 1:
        target = setup[-1].targets[0]
        if (_member(target, namespace, getattr(target, 'attr', None))
                and ast.unparse(target) == ast.unparse(setup[-1].value)
                and any(isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                        and _member(n.value.func, parser, 'add_argument') and n.value.args
                        and isinstance(n.value.args[0], ast.Constant) and n.value.args[0].value == target.attr
                        for n in setup)):
            setup.pop()
    if not (isinstance(setup[-1], ast.Assign) and len(setup[-1].targets) == 1
            and ast.unparse(setup[-1].targets[0]) == namespace
            and isinstance(setup[-1].value, ast.Call) and _member(setup[-1].value.func, parser, 'parse_args')):
        return False
    if not all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
               and _member(n.value.func, parser, 'add_argument') for n in setup[1:-1]):
        return False
    guard.body = [*setup, *main.body[1:-1], ast.Expr(ast.Call(exit_fn, [main.body[-1].value], []))]
    tree.body.remove(factory)
    tree.body.remove(main)
    return True


class _Constants(ast.NodeTransformer):
    def __init__(self):
        self.tables = {}
        self.patterns = {}
        self.errors = set()
        self.defaults = {}
        self.expansions = 0

    def visit_For(self, node):
        if not isinstance(node.iter, ast.Name) or node.iter.id not in self.tables:
            return self.generic_visit(node)
        if (node.orelse or not isinstance(node.target, ast.Tuple) or len(node.target.elts) != 2
                or not all(isinstance(n, ast.Name) for n in node.target.elts)
                or any(isinstance(n, (ast.Break, ast.Continue, ast.For)) for n in ast.walk(node) if n is not node)):
            raise Unsupported('expected a simple pair-table loop')
        rows = self.tables[node.iter.id]
        self.expansions += len(rows) * sum(1 for _ in ast.walk(node))
        if self.expansions > 16000:
            raise Unsupported('constant table expansion exceeds budget')
        result = []
        for row in rows:
            result.extend(ast.Assign([deepcopy(k)], ast.Constant(v)) for k, v in zip(node.target.elts, row))
            result.extend(self.visit(deepcopy(s)) for s in node.body)
        return result

    def visit_Compare(self, node):
        if (len(node.ops) == 2 and isinstance(node.comparators[0], ast.Name)
                and isinstance(node.comparators[1], ast.Constant)):
            middle, right = node.comparators
            return ast.BoolOp(ast.And(), [ast.Compare(node.left, node.ops[:1], [middle]),
                                          ast.Compare(middle, node.ops[1:], [right])])
        return self.generic_visit(node)

    def visit_Call(self, node):
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id in self.defaults and not node.keywords:
            count, default = self.defaults[node.func.id]
            if len(node.args) == count - 1:
                node.args.append(default)
        return node

    def visit_UnaryOp(self, node):
        # A search anchored at both ends is a full match, allowing the one
        # optional final newline that Python's $ assertion permits.
        call = node.operand
        if (isinstance(node.op, ast.Not) and isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                and call.func.value.id in self.patterns and call.func.attr == 'search'
                and len(call.args) == 1 and isinstance(call.args[0], ast.Name) and not call.keywords):
            pattern = self.patterns[call.func.value.id]
            name = call.args[0].id
            return ast.parse(f"not (re.fullmatch({pattern!r}, {name}[:-1] if {name}.endswith('\\n') else {name}) is not None)", mode='eval').body
        return self.generic_visit(node)

    def visit_Raise(self, node):
        match node:
            case ast.Raise(exc=ast.Call(func=ast.Name(id=kind), args=[message], keywords=[]), cause=None) if kind in self.errors:
                if (isinstance(message, ast.BinOp) and isinstance(message.op, ast.Mod)
                        and isinstance(message.left, ast.Constant) and isinstance(message.left.value, str)
                        and message.left.value.endswith('%s') and message.left.value.count('%') == 1):
                    message = ast.BinOp(ast.Constant(message.left.value[:-2]), ast.Add(), message.right)
                prefix = ast.Constant(f'Traceback (most recent call last):\n{kind}: ')
                return ast.Expr(ast.Call(ast.Attribute(ast.Name('sys', ast.Load()), 'exit', ast.Load()),
                                         [ast.BinOp(prefix, ast.Add(), message)], []))
        raise Unsupported('unsupported exception outside portable CLI domain')

    def visit_FunctionDef(self, node):
        strings = {a.arg for a in node.args.args if isinstance(a.annotation, ast.Name) and a.annotation.id == 'str'}
        for st in node.body:
            if isinstance(st, ast.If) and isinstance(st.test, ast.UnaryOp) and isinstance(st.test.op, ast.Not):
                arg = st.test.operand
                if isinstance(arg, ast.Name) and arg.id in strings:
                    st.test = ast.Compare(arg, [ast.Eq()], [ast.Constant('')])
        return self.generic_visit(node)


def normalize_factory(tree):
    imports = [a for n in tree.body if isinstance(n, ast.Import) for a in n.names]
    if not {'sys', 'argparse'} <= {a.name for a in imports if not a.asname}:
        return
    if not _inline_factory(tree):
        return
    normal = _Constants()
    retained = []
    for st in tree.body:
        if (isinstance(st, ast.ClassDef) and not st.decorator_list and not st.keywords
                and len(st.bases) == 1 and isinstance(st.bases[0], ast.Name)
                and st.bases[0].id in normal.errors | {'Exception'}
                and len(st.body) == 1 and isinstance(st.body[0], ast.Pass)):
            normal.errors.add(st.name)
            continue
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            name = st.targets[0].id
            value = st.value
            if name in ('__author__', '__copyright__', '__version__') and isinstance(value, ast.Constant):
                continue
            if isinstance(value, ast.Tuple) and 0 < len(value.elts) <= 64:
                rows = ast.literal_eval(value)
                if all(type(row) is tuple and len(row) == 2 and type(row[0]) is str and type(row[1]) is int for row in rows):
                    normal.tables[name] = rows
                    continue
            if (isinstance(value, ast.Call) and _member(value.func, 're', 'compile')
                    and len(value.args) == 2 and isinstance(value.args[0], ast.Constant)
                    and isinstance(value.args[0].value, str) and _member(value.args[1], 're', 'VERBOSE')
                    and not value.keywords and any(a.name == 're' and not a.asname for a in imports)):
                pattern = re.sub(r'#[^\n]*|[ \t\n\r\f\v]', '', value.args[0].value)
                if re.fullmatch(r'\^[a-zA-Z0-9(){}?,+*|]+\$', pattern) and '|' not in pattern.strip('^$').split('(')[0]:
                    normal.patterns[name] = pattern[1:-1]
                    continue
        if _plain_function(st) and len(st.args.defaults) == 1 and isinstance(st.args.defaults[0], ast.Constant):
            normal.defaults[st.name] = len(st.args.args), st.args.defaults.pop()
        retained.append(st)
    tree.body = retained
    normal.visit(tree)
    if any(isinstance(n, ast.Name) and n.id in normal.tables.keys() | normal.patterns.keys() | normal.errors
           for n in ast.walk(tree)):
        raise Unsupported('CLI constants or exception types escape their supported use')
    ast.fix_missing_locations(tree)
