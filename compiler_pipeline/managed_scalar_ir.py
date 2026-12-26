"""Normalized scalar statements and expressions consumed by strict managed emission."""

from subprocess import TimeoutExpired

from universal_migrator.legacy.frontend import Unsupported
from compiler_pipeline.native.java_scalar import ClosedProgram, Value


_WIDTH = {'boolean': 0, 'int': 32, 'long': 64}
_BINARY = {
    'PLUS': '+', 'MINUS': '-', 'MULTIPLY': '*', 'DIVIDE': '/', 'REMAINDER': '%',
    'LEFT_SHIFT': '<<', 'RIGHT_SHIFT': '>>', 'UNSIGNED_RIGHT_SHIFT': '>>>',
    'AND': '&', 'OR': '|', 'XOR': '^', 'CONDITIONAL_AND': '&&', 'CONDITIONAL_OR': '||',
    'EQUAL_TO': '==', 'NOT_EQUAL_TO': '!=', 'LESS_THAN': '<', 'GREATER_THAN': '>',
    'LESS_THAN_EQUAL': '<=', 'GREATER_THAN_EQUAL': '>=',
}


class ScalarLowering(ClosedProgram):
    def to_lir(self):
        from .lir import from_managed_scalar_ast

        # The builder validates the finished module. Reuse it for every target.
        if self._source_lir is None:
            self._source_lir = from_managed_scalar_ast(
                self.normalized_block, language=self.language, func_name='__main__')
        return self._source_lir

    def verified_target(self, target):
        from .ir_verify import verify_lir_transformation
        from .lir import contract_for_language, lower_lir_for_target
        from .memory_model import verify_memory_equivalence

        if target in self._verified:
            return self._verified[target]
        source = self.to_lir()
        lowered = lower_lir_for_target(source, contract_for_language(target))
        memory = verify_memory_equivalence(source, lowered)
        if memory['status'] != 'EQUIVALENT':
            raise Unsupported('LIR_MEMORY_VERIFICATION_FAILED: ' + memory['status'])
        result = verify_lir_transformation(source, lowered, use_smt=False, finite_limit=64)
        if result['status'] in ('MISMATCH', 'COUNTEREXAMPLE', 'UNSOUND_LOWERING'):
            raise Unsupported('LIR_VERIFICATION_FAILED: ' + result['status'])
        self._verified[target] = lowered
        return lowered

    def program(self, tree):
        self.normalized_block = self.extract_block(tree)
        self._source_lir = None
        self._verified = {}
        self.block(self.normalized_block)
        if self.language == 'csharp':
            self.verified_target('python')
            return self.render().replace('# Java fixed-width integer semantics', '# Fixed-width integer semantics', 1)
        return self.render()

    @classmethod
    def _process(cls, source, finish):
        try:
            lowering = cls()
            rendered = lowering.program(cls.attribute(source)['tree'])
            return finish(lowering, rendered)
        except TimeoutExpired as error:
            raise Unsupported(f'{cls.language.upper()}_FRONTEND_TIMEOUT: {cls.compiler} attribution exceeded its time limit') from error
        except RecursionError as error:
            raise Unsupported(f'STRICT_{cls.language.upper()}_SUBSET_UNSUPPORTED: nesting limit') from error

    @classmethod
    def lower_to_lir(cls, source):
        """Attribute and lower a strict scalar program to umig-lir-v1."""
        return cls._process(source, lambda lowering, _: lowering.to_lir())

    @classmethod
    def translate_to_target(cls, source, target='python'):
        """Verify and emit the requested target through LIR."""
        from .lir_emit import emit_lir

        return cls._process(source, lambda lowering, _: emit_lir(lowering.verified_target(target), target))

    @classmethod
    def translate(cls, source):
        """Check the Python lowering before returning the fixed-width implementation."""
        def checked(lowering, rendered):
            lowering.verified_target('python')
            return rendered
        return cls._process(source, checked)

    def width(self, node):
        if node['type'] not in _WIDTH:
            self.fail('unsupported scalar type: ' + node['type'])
        return _WIDTH[node['type']]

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
        elif kind == 'BLOCK':
            self.block(node)
        elif kind == 'IF':
            self.branch(children)
        elif kind == 'WHILE_LOOP':
            condition, body = children
            ran = False
            if self.active:
                while self.expression(condition).value:
                    ran = True
                    self.loop_iterations += 1
                    if self.loop_iterations > 1024:
                        self.fail('closed-loop iteration budget exceeded')
                    before = self.env.copy()
                    self.block(body)
                    if all(self.env[name].value == value.value for name, value in before.items()):
                        self.fail('closed loop has no state progress')
            else:
                self.expression(condition)
            if not ran:
                before = self.env.copy()
                with self.evaluating(False):
                    self.block(body)
                self.env = before
        else:
            self.fail('unsupported scalar statement: ' + kind)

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
            self.fail('unsupported scalar expression statement: ' + kind)
        local = self.local(children[0])
        right = self.expression(children[1]) if len(children) == 2 else Value(32, 1, '1')
        value = self.operation(_BINARY[operation], local, right)
        self.assign(children[0]['name'], value, local.width, narrow=True)

    def local(self, node):
        if (node['kind'] != 'IDENTIFIER' or node['binding_kind'] != 'LOCAL_VARIABLE'
                or node['name'] not in self.env):
            self.fail('expected a reference to an initialized local')
        return self.env[node['name']]

    def expression(self, node):
        # Consume left-associative chains without recursing down the left spine.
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
        return self.library_operand(node)

    def library_operand(self, node):
        self.fail('unsupported scalar expression: ' + node['kind'])
