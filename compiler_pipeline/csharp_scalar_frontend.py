"""Lower Roslyn's bound tree for closed C# scalar console programs."""

from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

from compiler_pipeline.managed_frontend import csharp_ast
from compiler_pipeline.managed_scalar_ir import ScalarLowering
from frontend import Unsupported


_TYPE = {'bool': 'boolean', 'int': 'int', 'long': 'long'}
_OPERATORS = {
    'Add': 'PLUS', 'Subtract': 'MINUS', 'Multiply': 'MULTIPLY', 'Divide': 'DIVIDE',
    'Modulo': 'REMAINDER', 'LeftShift': 'LEFT_SHIFT', 'RightShift': 'RIGHT_SHIFT',
    'UnsignedRightShift': 'UNSIGNED_RIGHT_SHIFT', 'BitwiseAnd': 'AND',
    'BitwiseOr': 'OR', 'ExclusiveOr': 'XOR', 'LogicalAnd': 'CONDITIONAL_AND',
    'LogicalOr': 'CONDITIONAL_OR', 'Equals': 'EQUAL_TO', 'NotEquals': 'NOT_EQUAL_TO',
    'LessThan': 'LESS_THAN', 'GreaterThan': 'GREATER_THAN',
    'LessThanOrEqual': 'LESS_THAN_EQUAL', 'GreaterThanOrEqual': 'GREATER_THAN_EQUAL',
}
_COMPOUND_OPERATORS = {
    'Add': 'PLUS', 'Subtract': 'MINUS', 'Multiply': 'MULTIPLY', 'Divide': 'DIVIDE',
    'Modulo': 'REMAINDER', 'LeftShift': 'LEFT_SHIFT', 'RightShift': 'RIGHT_SHIFT',
    'UnsignedRightShift': 'UNSIGNED_RIGHT_SHIFT', 'And': 'AND', 'Or': 'OR',
    'ExclusiveOr': 'XOR',
}
_EXPRESSIONS = {
    **{source + 'Expression': target for source, target in _OPERATORS.items()},
    **{source + 'AssignmentExpression': target + '_ASSIGNMENT' for source, target in _COMPOUND_OPERATORS.items()},
    'SimpleAssignmentExpression': 'ASSIGNMENT', 'ParenthesizedExpression': 'PARENTHESIZED',
    'UnaryPlusExpression': 'UNARY_PLUS', 'UnaryMinusExpression': 'UNARY_MINUS',
    'LogicalNotExpression': 'LOGICAL_COMPLEMENT', 'BitwiseNotExpression': 'BITWISE_COMPLEMENT',
    'CastExpression': 'TYPE_CAST', 'ConditionalExpression': 'CONDITIONAL_EXPRESSION',
    'PostIncrementExpression': 'POSTFIX_INCREMENT', 'PreIncrementExpression': 'PREFIX_INCREMENT',
    'PostDecrementExpression': 'POSTFIX_DECREMENT', 'PreDecrementExpression': 'PREFIX_DECREMENT',
}


class Lowering(ScalarLowering):
    def __init__(self):
        super().__init__()
        self.classes = set()
        self.method_nodes = {}
        self.methods = {}
        self.lowering_methods = set()
        self.objects = {}
        self.normalized_block = None

    @staticmethod
    def fail(detail):
        raise Unsupported('STRICT_CSHARP_SUBSET_UNSUPPORTED: ' + detail)

    def extract_block(self, tree):
        if tree['kind'] != 'CompilationUnit' or tree['has_directives']:
            self.fail('expected a compilation unit without preprocessor directives')
        members = [node for node in tree['children'] if node['kind'] != 'UsingDirective']
        statements = [node['children'][0] for node in members if node['kind'] == 'GlobalStatement']
        types = [node for node in members if node['kind'] != 'GlobalStatement']
        names = {node['declared_type'] for node in types}
        if len(types) > 64 or len(types) != len(names) or None in names:
            self.fail('expected distinct local type declarations within the type budget')
        self.classes = {node['declared_type'] for node in types if node['kind'] == 'ClassDeclaration'}
        entries = []
        for node in types:
            if node['kind'] not in ('ClassDeclaration', 'InterfaceDeclaration'):
                self.fail('unsupported managed type declaration: ' + node['kind'])
            if node['base_type'] not in names | {None, 'object'} or set(node['interfaces']) - names:
                self.fail('external base class or interface')
            for member in node['children']:
                if member['kind'] == 'BaseList':
                    continue
                if member['kind'] != 'MethodDeclaration':
                    self.fail('only method members are supported in local managed types')
                if member['is_entry']:
                    entries.append(member)
                else:
                    self.collect_method(member)
        for signature in list(self.method_nodes):
            self.resolve_method(signature)
        if not statements:
            if len(entries) != 1:
                self.fail('expected top-level statements or a compiler-selected Main')
            signature = entries[0]['children']
            if ([node['kind'] for node in signature] != ['PredefinedType', 'ParameterList', 'Block']
                    or signature[0]['type'] != 'void'):
                self.fail('expected static void Main with a braced body')
            statements = signature[-1]['children']
        return self.node('BLOCK', [self.statement_node(node) for node in statements])

    def program(self, tree):
        normalized = self.extract_block(tree)
        self.normalized_block = normalized
        self.block(normalized)
        _verify_csharp_lir(normalized, target='python')
        return self.render().replace('# Java fixed-width integer semantics', '# Fixed-width integer semantics', 1)

    def collect_method(self, node):
        parts = [child for child in node['children'] if child['kind'] != 'ExplicitInterfaceSpecifier']
        if (len(parts) < 2 or parts[0]['kind'] != 'PredefinedType' or not node['instance_method']
                or parts[1]['kind'] != 'ParameterList' or parts[1]['children']):
            self.fail('expected a parameterless instance method')
        typ = _TYPE.get(parts[0]['type'])
        if typ is None:
            self.fail('instance methods must return bool, int, or long')
        if len(parts) == 2 and node['abstract_method']:
            return
        if len(parts) != 3:
            self.fail('expected a local implementation or an abstract member')
        body = parts[2]
        if body['kind'] == 'Block' and [child['kind'] for child in body['children']] == ['ReturnStatement']:
            expressions = body['children'][0]['children']
        elif body['kind'] == 'ArrowExpressionClause':
            expressions = body['children']
        else:
            self.fail('instance method must have a single scalar return expression')
        if len(expressions) != 1:
            self.fail('instance method must return a scalar value')
        self.method_nodes[node['signature']] = (typ, expressions[0])

    def resolve_method(self, signature):
        if signature in self.methods:
            return self.methods[signature]
        if signature not in self.method_nodes:
            return None
        if signature in self.lowering_methods:
            self.fail('recursive instance method dispatch is unsupported')
        self.lowering_methods.add(signature)
        try:
            typ, expression = self.method_nodes[signature]
            lowered = self.node('TYPE_CAST', [self.expression_node(expression)], type=typ)
        finally:
            self.lowering_methods.remove(signature)
        self.methods[signature] = lowered
        return lowered

    def object_type(self, node):
        if node['kind'] == 'IdentifierName' and node['local_id'] in self.objects:
            return self.objects[node['local_id']]
        parts = node['children']
        if (node['kind'] == 'ObjectCreationExpression' and node['type'] in self.classes
                and len(parts) == 2 and parts[1]['kind'] == 'ArgumentList' and not parts[1]['children']):
            return node['type']
        self.fail('expected an immutable local object or an implicit parameterless constructor')

    @staticmethod
    def node(kind, children=(), **fields):
        return {'kind': kind, 'children': list(children), **fields}

    def statement_node(self, node):
        kind, children = node['kind'], node['children']
        if kind == 'Block':
            return self.node('BLOCK', [self.statement_node(child) for child in children])
        if kind == 'LocalDeclarationStatement':
            parts = children[0]['children']
            if len(parts) != 2 or parts[1]['kind'] != 'VariableDeclarator':
                self.fail('expected a single initialized scalar declaration')
            local = parts[1]
            initializer = local['children']
            typ = _TYPE.get(local['local_type'])
            if typ is None and len(initializer) == 1 and initializer[0]['kind'] == 'EqualsValueClause':
                self.objects[local['local_id']] = self.object_type(initializer[0]['children'][0])
                return self.node('BLOCK')
            if typ is None or len(initializer) != 1 or initializer[0]['kind'] != 'EqualsValueClause':
                self.fail('expected an initialized bool, int, or long local')
            value = self.expression_node(initializer[0]['children'][0])
            return self.node('VARIABLE', [self.node('PRIMITIVE_TYPE'), value], type=typ,
                             name=local['name'], binding_kind='LOCAL_VARIABLE')
        if kind == 'ExpressionStatement':
            return self.node('EXPRESSION_STATEMENT', [self.expression_node(children[0])])
        if kind in ('IfStatement', 'WhileStatement'):
            condition, body, *otherwise = children
            parts = [self.expression_node(condition), self.statement_node(body)]
            if otherwise:
                parts.append(self.statement_node(otherwise[0]['children'][0]))
            return self.node('IF' if kind == 'IfStatement' else 'WHILE_LOOP', parts)
        self.fail('unsupported C# statement: ' + kind)

    def expression_node(self, node):
        kind, children = node['kind'], node['children']
        typ = _TYPE.get(node['type'])
        if kind == 'InvocationExpression' and node['console_print']:
            arguments = children[-1]['children']
            if len(arguments) <= 1 and all(len(argument['children']) == 1 for argument in arguments):
                return self.node('METHOD_INVOCATION', [self.expression_node(arg['children'][0]) for arg in arguments],
                                 name=node['name'])
        if kind == 'InvocationExpression' and node['dispatch'] and children[0]['kind'] == 'SimpleMemberAccessExpression':
            receiver = children[0]['children'][0]
            implementation = node['dispatch'].get(self.object_type(receiver))
            lowered = self.resolve_method(implementation)
            if lowered is not None:
                return lowered
            self.fail('instance call requires a supported local implementation')
        if typ is None:
            self.fail('unsupported C# scalar expression type: ' + str(node['type']))
        if kind in ('TrueLiteralExpression', 'FalseLiteralExpression'):
            return self.node('BOOLEAN_LITERAL', type=typ, literal=str(node['literal']).lower())
        constant = kind == 'NumericLiteralExpression' or (kind == 'UnaryMinusExpression'
                   and children[0]['kind'] == 'NumericLiteralExpression') or (
                       kind == 'SimpleMemberAccessExpression' and node['binding_kind'] == 'Field')
        if constant and type(node['literal']) is int:
            return self.node('LONG_LITERAL' if typ == 'long' else 'INT_LITERAL', type=typ, literal=node['literal'])
        if kind == 'IdentifierName' and node['binding_kind'] == 'Local':
            return self.node('IDENTIFIER', name=node['name'], type=typ, binding_kind='LOCAL_VARIABLE')
        if kind in _EXPRESSIONS:
            operands = children[1:] if kind == 'CastExpression' else children
            return self.node(_EXPRESSIONS[kind], [self.expression_node(child) for child in operands], type=typ)
        self.fail('unsupported C# expression: ' + kind)

    def operation(self, op, a, b):
        width = max(a.width, b.width)
        if (self.active and op in ('/', '%') and width and b.value == -1
                and a.value == -(1 << (width - 1))):
            self.fail('signed division or remainder can overflow')
        return super().operation(op, a, b)

    def print_call(self, node):
        arguments = node['children']
        if not arguments:
            self.lines.append('print()')
            return
        value = self.expression(arguments[0])
        ending = ', end=""' if node['name'] == 'Write' else ''
        self.lines.append(f'print({value.code}{ending})')


def _attribute(source):
    if len(source) > 100_000:
        Lowering.fail('source size outside strict subset')
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'Program.cs'
        path.write_text(source, encoding='utf-8', newline='')
        evidence = csharp_ast(path, trusted=True, executable=True)
    if evidence['status'] == 'UNAVAILABLE':
        raise Unsupported('CSHARP_FRONTEND_UNAVAILABLE: ' + evidence['reason'])
    if evidence['status'] != 'CSHARP_TYPED_AST':
        raise Unsupported('CSHARP_FRONTEND_REJECTED: ' + evidence['diagnostics'])
    return evidence


def _verify_csharp_lir(block_ast, target='python'):
    from compiler_pipeline.ir_verify import verify_lir_transformation
    from compiler_pipeline.lir import (
        contract_for_language,
        from_managed_scalar_ast,
        lower_lir_for_target,
        validate_lir_module,
    )
    from compiler_pipeline.memory_model import verify_memory_equivalence

    src_lir = from_managed_scalar_ast(block_ast, language='csharp', func_name='__main__')
    validate_lir_module(src_lir)
    tgt_lir = lower_lir_for_target(src_lir, contract_for_language(target))
    mem = verify_memory_equivalence(src_lir, tgt_lir)
    if mem['status'] != 'EQUIVALENT':
        raise Unsupported('LIR_MEMORY_VERIFICATION_FAILED: ' + mem['status'])
    ver = verify_lir_transformation(src_lir, tgt_lir, use_smt=False, finite_limit=64)
    if ver['status'] in ('MISMATCH', 'COUNTEREXAMPLE', 'UNSOUND_LOWERING'):
        raise Unsupported('LIR_VERIFICATION_FAILED: ' + ver['status'])
    return src_lir, tgt_lir, mem, ver


def lower_to_lir(source):
    """Attribute an isolated C# source snapshot and lower the strict subset to umig-lir-v1."""
    try:
        evidence = _attribute(source)
        lowering = Lowering()
        lowering.program(evidence['tree'])
        from compiler_pipeline.lir import from_managed_scalar_ast, validate_lir_module

        lir_mod = from_managed_scalar_ast(lowering.normalized_block, language='csharp', func_name='__main__')
        validate_lir_module(lir_mod)
        return lir_mod
    except TimeoutExpired as error:
        raise Unsupported('CSHARP_FRONTEND_TIMEOUT: Roslyn attribution exceeded its time limit') from error
    except RecursionError as error:
        raise Unsupported('STRICT_CSHARP_SUBSET_UNSUPPORTED: nesting limit') from error


def translate_to_target(source, target='python'):
    """Lower strict C# source through umig-lir-v1, verify, and emit target code."""
    try:
        evidence = _attribute(source)
        lowering = Lowering()
        lowering.program(evidence['tree'])
        _src_lir, tgt_lir, _mem, _ver = _verify_csharp_lir(lowering.normalized_block, target=target)
        from compiler_pipeline.lir_emit import emit_lir

        return emit_lir(tgt_lir, target)
    except TimeoutExpired as error:
        raise Unsupported('CSHARP_FRONTEND_TIMEOUT: Roslyn attribution exceeded its time limit') from error
    except RecursionError as error:
        raise Unsupported('STRICT_CSHARP_SUBSET_UNSUPPORTED: nesting limit') from error


def translate(source):
    try:
        evidence = _attribute(source)
        return Lowering().program(evidence['tree'])
    except TimeoutExpired as error:
        raise Unsupported('CSHARP_FRONTEND_TIMEOUT: Roslyn attribution exceeded its time limit') from error
    except RecursionError as error:
        raise Unsupported('STRICT_CSHARP_SUBSET_UNSUPPORTED: nesting limit') from error
