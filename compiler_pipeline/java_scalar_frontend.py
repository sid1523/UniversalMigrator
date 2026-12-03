"""Lower javac's attributed tree for the closed Java scalar entry subset."""
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

from compiler_pipeline.managed_frontend import java_ast
from frontend import Unsupported
from java_integer_ops import BOX_ARITIES, MATH_ARITIES, _java_integer_api
from java_scalar import ClosedProgram, Value
from semantic_core import IntegerType


_WIDTH = {'boolean': 0, 'int': 32, 'long': 64}
_BINARY = {
    'PLUS': '+', 'MINUS': '-', 'MULTIPLY': '*', 'DIVIDE': '/', 'REMAINDER': '%',
    'LEFT_SHIFT': '<<', 'RIGHT_SHIFT': '>>', 'UNSIGNED_RIGHT_SHIFT': '>>>',
    'AND': '&', 'OR': '|', 'XOR': '^', 'CONDITIONAL_AND': '&&', 'CONDITIONAL_OR': '||',
    'EQUAL_TO': '==', 'NOT_EQUAL_TO': '!=', 'LESS_THAN': '<', 'GREATER_THAN': '>',
    'LESS_THAN_EQUAL': '<=', 'GREATER_THAN_EQUAL': '>=',
}
_CONSTANTS = {'MIN_VALUE', 'MAX_VALUE', 'SIZE', 'BYTES'}


class Lowering(ClosedProgram):
    def width(self, node):
        if node['type'] not in _WIDTH:
            self.fail('unsupported javac type: ' + node['type'])
        return _WIDTH[node['type']]

    def program(self, roots):
        if len(roots) != 1 or roots[0]['kind'] != 'COMPILATION_UNIT':
            self.fail('expected one compilation unit')
        classes = roots[0]['children']
        if len(classes) != 1 or classes[0]['kind'] != 'CLASS' or classes[0]['modifiers'] != ['public']:
            self.fail('expected a single public class')
        members = self.without_modifiers(classes[0])
        if len(members) != 1 or members[0]['kind'] != 'METHOD':
            self.fail('expected a class containing only main')
        method = members[0]
        children = self.without_modifiers(method)
        if (method['name'] != 'main' or method['type'] != '(java.lang.String[])void'
                or set(method['modifiers']) != {'public', 'static'}
                or [node['kind'] for node in children] != ['PRIMITIVE_TYPE', 'VARIABLE', 'BLOCK']):
            self.fail('expected public static void main(String[])')
        self.block(children[-1])
        return self.render()

    @staticmethod
    def without_modifiers(node):
        return [child for child in node['children'] if child['kind'] != 'MODIFIERS']

    def block(self, node):
        if node['kind'] != 'BLOCK':
            self.fail('expected a braced block')
        outer, names = set(self.env), self.names.copy()
        for statement in node['children']:
            self.statement(statement)
        self.env = {name: value for name, value in self.env.items() if name in outer}
        self.names = names

    def statement(self, node):
        self.statements += 1
        if self.statements > 10000 or len(self.lines) >= 20000:
            self.fail('closed-program statement budget exceeded')
        kind, children = node['kind'], node['children']
        if kind == 'VARIABLE':
            parts = self.without_modifiers(node)
            if (node['binding_kind'] != 'LOCAL_VARIABLE' or len(parts) != 2
                    or parts[0]['kind'] != 'PRIMITIVE_TYPE'):
                self.fail('expected an initialized primitive local')
            self.assign(node['name'], self.expression(parts[-1]), self.width(node))
        elif kind == 'EXPRESSION_STATEMENT':
            self.expression_statement(children[0])
        elif kind == 'IF':
            self.branch(children)
        elif kind == 'WHILE_LOOP':
            condition, body = children
            while self.expression(condition).value and self.active:
                self.loop_iterations += 1
                if self.loop_iterations > 1024:
                    self.fail('closed-loop iteration budget exceeded')
                before = self.env.copy()
                self.block(body)
                if all(self.env[name].value == value.value for name, value in before.items()):
                    self.fail('closed loop has no state progress')
            before = self.env.copy()
            with self.evaluating(False):
                self.block(body)
            self.env = before
        else:
            self.fail('unsupported javac statement: ' + kind)

    def branch(self, children):
        condition = self.expression(children[0])
        before = self.env.copy()
        self.lines.append(f'if {condition.code}:')
        self.branch_body(children[1], bool(condition.value))
        yes = self.env.copy()
        self.env = before
        if len(children) == 3:
            self.lines.append('else:')
            self.branch_body(children[2], not condition.value)
        if condition.value:
            self.env = yes

    def branch_body(self, node, active):
        start = len(self.lines)
        with self.evaluating(active):
            if node['kind'] == 'IF':
                self.statement(node)
            else:
                self.block(node)
        self.lines[start:] = ['    ' + line for line in self.lines[start:]] or ['    pass']

    def expression_statement(self, node):
        kind, children = node['kind'], node['children']
        if kind == 'METHOD_INVOCATION':
            self.print_call(node)
            return
        if kind == 'ASSIGNMENT':
            local = self.local(children[0])
            self.assign(children[0]['name'], self.expression(children[1]), local.width)
            return
        if kind in ('PREFIX_INCREMENT', 'POSTFIX_INCREMENT'):
            operation = 'PLUS'
        elif kind in ('PREFIX_DECREMENT', 'POSTFIX_DECREMENT'):
            operation = 'MINUS'
        else:
            operation = kind.removesuffix('_ASSIGNMENT')
        if operation not in _BINARY or len(children) not in (1, 2):
            self.fail('unsupported javac expression statement: ' + kind)
        local = self.local(children[0])
        right = self.expression(children[1]) if len(children) == 2 else Value(32, 1, '1')
        value = self.operation(_BINARY[operation], local, right)
        self.assign(children[0]['name'], value, local.width, narrow=True)

    def local(self, node):
        if (node['kind'] != 'IDENTIFIER' or node['binding_kind'] != 'LOCAL_VARIABLE'
                or node['name'] not in self.env):
            self.fail('expected a reference to an initialized local')
        return self.env[node['name']]

    def print_call(self, node):
        method, *arguments = node['children']
        receiver = method['children']
        if (method['kind'] != 'MEMBER_SELECT' or method['name'] not in ('print', 'println')
                or not node['signature'].startswith('java.io.PrintStream#' + method['name'] + '(')
                or len(receiver) != 1 or not self.static_member(receiver[0], 'System')
                or receiver[0]['name'] != 'out' or len(arguments) > 1):
            self.fail('expected a System.out print call')
        if not arguments:
            self.lines.append('print()')
            return
        value = self.expression(arguments[0])
        code = f'("true" if {value.code} else "false")' if value.width == 0 else value.code
        ending = ', end=""' if method['name'] == 'print' else ''
        self.lines.append(f'print({code}{ending})')

    @staticmethod
    def static_member(node, owner):
        return (node['kind'] == 'MEMBER_SELECT' and len(node['children']) == 1
                and node['children'][0]['binding_kind'] == 'CLASS'
                and node['children'][0]['type'] == 'java.lang.' + owner)

    def expression(self, node):
        # javac represents a long left-associative chain as a deep left spine.
        spine = []
        while node['kind'] in _BINARY:
            left, right = node['children']
            spine.append((_BINARY[node['kind']], right))
            node = left
        value = self.operand(node)
        for op, right in reversed(spine):
            skip = (op == '&&' and not value.value) or (op == '||' and value.value)
            with self.evaluating(not skip):
                other = self.expression(right)
            value = self.operation(op, value, other)
        return value

    def operand(self, node):
        kind, children = node['kind'], node['children']
        if kind in ('INT_LITERAL', 'LONG_LITERAL', 'BOOLEAN_LITERAL'):
            value = node['literal'] == 'true' if kind == 'BOOLEAN_LITERAL' else int(node['literal'])
            return Value(self.width(node), value, repr(value), True)
        if kind == 'IDENTIFIER':
            return self.local(node)
        if kind in ('PARENTHESIZED', 'UNARY_PLUS'):
            return self.expression(children[0])
        if kind in ('UNARY_MINUS', 'BITWISE_COMPLEMENT', 'LOGICAL_COMPLEMENT', 'TYPE_CAST'):
            value = self.expression(children[-1])
            if kind == 'UNARY_MINUS':
                return self.operation('-', Value(value.width, 0, '0', True), value)
            if kind == 'BITWISE_COMPLEMENT':
                return self.operation('^', value, Value(value.width, -1, '-1', True))
            if kind == 'LOGICAL_COMPLEMENT':
                return self.temporary(0, not value.value, f'(not {value.code})')
            width = self.width(node)
            if width == 0:
                return value
            half = 1 << (width - 1)
            return self.temporary(width, (value.value + half) % (2 * half) - half,
                                  f'_java_wrap({value.code}, {width})')
        if kind == 'CONDITIONAL_EXPRESSION':
            condition, yes, no = children
            test = self.expression(condition)
            with self.evaluating(bool(test.value)):
                selected = self.expression(yes)
            with self.evaluating(not test.value):
                other = self.expression(no)
            return self.temporary(self.width(node), selected.value if test.value else other.value,
                                  f'({selected.code} if {test.code} else {other.code})')
        if kind == 'METHOD_INVOCATION':
            return self.integer_call(node)
        if (kind == 'MEMBER_SELECT' and node['name'] in _CONSTANTS
                and any(self.static_member(node, owner) for owner in ('Integer', 'Long'))):
            width = 32 if children[0]['type'] == 'java.lang.Integer' else 64
            integer = IntegerType(width, True)
            value = {'MIN_VALUE': integer.lo, 'MAX_VALUE': integer.hi, 'SIZE': width, 'BYTES': width // 8}
            number = value[node['name']]
            return Value(self.width(node), number, repr(number), True)
        self.fail('unsupported javac expression: ' + kind)

    def integer_call(self, node):
        method, *arguments = node['children']
        owner = next((name for name in ('Math', 'Integer', 'Long') if self.static_member(method, name)), None)
        arities = MATH_ARITIES if owner == 'Math' else BOX_ARITIES
        name = method['name']
        parameters = node['selected_type'].partition(')')[0].removeprefix('(').split(',')
        if (owner is None or len(arguments) != arities.get(name)
                or not node['signature'].startswith(f'java.lang.{owner}#{name}(')
                or any(typ not in ('int', 'long') for typ in parameters)):
            self.fail('unsupported Java integer call: ' + node['signature'])
        args = [self.expression(argument) for argument in arguments]
        width = 32 if name == 'toIntExact' else max(_WIDTH[typ] for typ in parameters)
        try:
            value = _java_integer_api(name, width, *(arg.value for arg in args))
        except (OverflowError, ZeroDivisionError) as error:
            if self.active:
                self.fail('exceptional execution is not modeled: ' + str(error))
            value = 0
        self.integer_helpers = True
        arguments_text = ', '.join(arg.code for arg in args)
        return self.temporary(self.width(node), value, f'_java_integer_api({name!r}, {width}, {arguments_text})')


def translate(source):
    """Attribute an isolated source snapshot and lower the supported javac tree."""
    if len(source) > 100_000 or '\\u' in source:
        Lowering.fail('Unicode escapes or source size outside strict subset')
    try:
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'Source.java'
            path.write_text(source, encoding='utf-8', newline='')
            evidence = java_ast(path, trusted=True, source_text=True)
        status = evidence['status']
        if status == 'UNAVAILABLE':
            raise Unsupported('JAVA_FRONTEND_UNAVAILABLE: ' + evidence['reason'])
        if status != 'JAVA_TYPED_AST':
            raise Unsupported('JAVA_FRONTEND_REJECTED: ' + evidence['diagnostics'])
        if len(evidence['nodes']) > 12000:
            Lowering.fail('compiler tree budget exceeded')
        return Lowering().program(evidence['tree'])
    except TimeoutExpired as error:
        raise Unsupported('JAVA_FRONTEND_TIMEOUT: javac attribution exceeded its time limit') from error
    except RecursionError as error:
        raise Unsupported('STRICT_JAVA_SUBSET_UNSUPPORTED: nesting limit') from error
