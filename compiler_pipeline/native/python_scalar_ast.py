"""Direct Python AST and symbol-table frontend for the checked scalar model."""
import ast
import re
import symtable
from typing import NoReturn

from universal_migrator.errors import Unsupported

OPERATORS = {ast.Add:'add',ast.Sub:'sub',ast.Mult:'mul',ast.FloorDiv:'div',ast.Mod:'mod'}
COMPARISONS = {ast.Eq:'==',ast.NotEq:'!=',ast.Lt:'<',ast.LtE:'<=',ast.Gt:'>',ast.GtE:'>='}
RESERVED = set('print int long i64 int64_t fn static true false mut let public void System printf println std __name__'.split())


def fail(node, message) -> NoReturn:
    raise Unsupported(f'line {node.lineno}:{node.col_offset+1}: {message}')


def name(node, identifier):
    if identifier in RESERVED or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',identifier):
        fail(node,'unsupported identifier')
    return identifier


def annotation(node):
    return isinstance(node,ast.Name) and node.id=='int'


def expression(node):
    if isinstance(node,ast.Constant):
        if type(node.value) is bool:
            return 'bool',node.value
        if type(node.value) is int and 0 <= node.value < 1<<63:
            return 'lit',node.value
        fail(node,'literal outside the scalar signed 64-bit subset')
    if isinstance(node,ast.Name):
        return 'var',name(node,node.id)
    if isinstance(node,ast.UnaryOp):
        if isinstance(node.op,ast.USub):
            if isinstance(node.operand,ast.Constant) and type(node.operand.value) is int and node.operand.value == 1<<63:
                return 'lit',-(1<<63)
            return 'neg',expression(node.operand)
        if isinstance(node.op,ast.Not):
            return 'not',expression(node.operand)
    if isinstance(node,ast.BinOp) and type(node.op) in OPERATORS:
        return OPERATORS[type(node.op)],expression(node.left),expression(node.right)
    if isinstance(node,ast.BoolOp):
        return 'logic','&&' if isinstance(node.op,ast.And) else '||',tuple(map(expression,node.values))
    if isinstance(node,ast.Compare):
        if len(node.ops)!=1 or type(node.ops[0]) not in COMPARISONS:
            fail(node,'chained or unsupported comparison')
        return 'cmp',COMPARISONS[type(node.ops[0])],expression(node.left),expression(node.comparators[0])
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
        return 'call',name(node,node.func.id),tuple(map(expression,node.args))
    fail(node,'unsupported scalar expression '+type(node).__name__)


def body(nodes):
    return [statement(node) for node in nodes]


def statement(node):
    if isinstance(node,ast.If):
        return 'if',expression(node.test),body(node.body),body(node.orelse)
    if isinstance(node,ast.While) and not node.orelse:
        return 'while',expression(node.test),body(node.body)
    if isinstance(node,(ast.Pass,ast.Break,ast.Continue)):
        return (type(node).__name__.lower(),)
    if isinstance(node,ast.Return) and node.value is not None:
        return 'return',expression(node.value)
    if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call):
        call=node.value
        if isinstance(call.func,ast.Name) and call.func.id=='print' and len(call.args)==1 and not call.keywords:
            return 'print',expression(call.args[0])
    if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
        return 'set',name(node.targets[0],node.targets[0].id),expression(node.value)
    if isinstance(node,ast.AnnAssign) and isinstance(node.target,ast.Name) and annotation(node.annotation) and node.value is not None:
        return 'set',name(node.target,node.target.id),expression(node.value)
    fail(node,'unsupported scalar statement '+type(node).__name__)


def _guard(node):
    if isinstance(node,ast.If) and isinstance(node.test,ast.Compare):
        test=node.test
        return (isinstance(test.left,ast.Name) and test.left.id=='__name__' and len(test.ops)==1
                and isinstance(test.ops[0],ast.Eq) and isinstance(test.comparators[0],ast.Constant)
                and test.comparators[0].value=='__main__')
    return False


def parse(source):
    if len(source)>1024*1024:
        raise Unsupported('scalar Python source size budget exceeded')
    try:
        tree=ast.parse(source)
        symtable.symtable(source,'<scalar-source>','exec')
        if sum(1 for _ in ast.walk(tree))>10000:
            raise Unsupported('scalar Python AST node budget exceeded')
        functions,main=[],[]
        top=tree.body[1:] if ast.get_docstring(tree,clean=False) is not None else tree.body
        for index,node in enumerate(top):
            if isinstance(node,ast.FunctionDef):
                args=node.args
                if (main or node.decorator_list or getattr(node,'type_params',()) or not annotation(node.returns)
                        or args.posonlyargs or args.kwonlyargs or args.defaults or args.vararg or args.kwarg
                        or any(not annotation(arg.annotation) for arg in args.args)):
                    fail(node,'expected an undecorated scalar function before entry statements')
                statements=node.body[1:] if ast.get_docstring(node,clean=False) is not None else node.body
                functions.append((name(node,node.name),[name(arg,arg.arg) for arg in args.args],body(statements)))
            elif _guard(node):
                if index!=len(top)-1 or node.orelse:
                    fail(node,'the __main__ guard must be the final top-level statement')
                main.extend(body(node.body))
            else:
                main.append(statement(node))
        return functions,main
    except (SyntaxError,RecursionError) as error:
        raise Unsupported(f'invalid scalar Python source: {error}') from error
