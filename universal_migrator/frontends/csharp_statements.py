"""Statements and loop updates in the portable C# grammar."""
from universal_migrator.frontends.python import (
    native_array_copy,
    native_array_fill,
    native_array_foreach,
    native_array_update,
    with_loop_update,
)

from .csharp_grammar import _TYPES, _LocalScope


def block(self):
    self.need('{')
    self.local_scopes.append(_LocalScope())
    out = []
    while not self.take('}'):
        if self.peek() == '<eof>':
            self.error('unterminated block')
        out.extend(self.statement())
    self.close_local_scope()
    return out


def embedded_statement(self):
    """Parse a C# embedded statement, which excludes local declarations."""
    if self.peek() in _TYPES or self.peek() == 'var':
        self.error('local declarations in control-flow bodies require braces')
    return self.statement()


def statement(self):
    if self.take(';'):
        return []
    if self.peek() in ('break', 'continue'):
        control = self.pop()
        if not self.loop_stack:
            self.error(control + ' outside loop')
        if control == 'continue' and not any(kind in ('while', 'do', 'for', 'foreach') for kind in self.loop_stack):
            self.error('continue outside loop')
        if control == 'break' and self.loop_stack[-1] == 'switch':
            self.error('break must end a switch case directly or occur in a loop')
        self.need(';')
        return [(control,)]
    if self.peek() in ('checked', 'unchecked') and self.tokens[self.i + 1].text == '{':
        previous = self.in_checked
        self.in_checked = self.pop() == 'checked'
        try:
            return self.block()
        finally:
            self.in_checked = previous
    if self.take('{'):
        self.i -= 1
        return self.block()
    if self.take('if'):
        self.need('(')
        cond = self.expr()
        self.need(')')
        yes = self.embedded_statement()
        no = []
        if self.take('else'):
            if self.peek() == 'if':
                no = self.statement()
            else:
                no = self.embedded_statement()
        return [('if', cond, yes, no)]
    if self.take('while'):
        self.need('(')
        cond = self.expr()
        self.need(')')
        self.loop_stack.append('while')
        try:
            body = self.embedded_statement()
        finally:
            self.loop_stack.pop()
        return [('while', cond, body)]
    if self.take('do'):
        self.loop_stack.append('do')
        try:
            body = self.embedded_statement()
        finally:
            self.loop_stack.pop()
        self.need('while')
        self.need('(')
        cond = self.expr()
        self.need(')')
        self.need(';')
        return [('do_while', cond, body)]
    if self.take('switch'):
        self.need('(')
        selector = self.expr()
        self.need(')')
        if selector[0] != 'var':
            self.error('switch selector must be an integer or string variable')
        self.need('{')
        cases = []
        default = None
        labels = set()
        self.loop_stack.append('switch')
        try:
            while not self.take('}'):
                if self.take('case'):
                    label = self.expr()
                    if label[0] == 'unary' and label[1] == '-' and label[2][0] == 'literal' and label[2][1] in ('int', 'int32'):
                        label = ('literal', label[2][1], -label[2][2])
                    if label[0] != 'literal' or label[1] not in ('int', 'int32', 'str'):
                        self.error('switch labels must be integer or string literals')
                    if label[2] in labels:
                        self.error('duplicate switch case')
                    labels.add(label[2])
                    self.need(':')
                    body = []
                    terminated = False
                elif self.take('default'):
                    if default is not None:
                        self.error('duplicate default label')
                    self.need(':')
                    label = None
                    body = []
                    terminated = False
                else:
                    self.error('expected case or default label')
                while self.peek() not in ('case', 'default', '}'):
                    if self.peek() == 'break':
                        self.pop()
                        self.need(';')
                        terminated = True
                        break
                    body.extend(self.statement())
                if self.has_declaration(body):
                    self.error('switch case declarations are unsupported')
                if not terminated and not self.always_returns(body):
                    self.error('each switch case must end with break or return')
                if label is None:
                    default = body
                else:
                    cases.append((label, body))
        finally:
            self.loop_stack.pop()
        if not cases and default is None:
            self.error('switch requires at least one case')
        fallback = default or []
        for label, body in reversed(cases):
            condition = ('string_equals', selector, label) if label[1] == 'str' else ('binary', '==', selector, label)
            fallback = [('if', condition, body, fallback)]
        return fallback
    if self.take('foreach'):
        self.need('(')
        declared_type = None if self.take('var') else self.type()
        if declared_type not in (None, 'int'):
            self.error('foreach currently requires an integer array element')
        source_name = self.name()
        self.need('in')
        array = self.expr()
        self.need(')')
        array_temp = self.synthetic_variable('foreach_array')
        index_temp = self.synthetic_variable('foreach_index')
        self.local_scopes.append(_LocalScope())
        item_name = self.declare_local(source_name)
        self.loop_stack.append('foreach')
        try:
            body = self.embedded_statement()
        finally:
            self.loop_stack.pop()
            self.close_local_scope()
        return native_array_foreach(array, array_temp, index_temp, item_name, body)
    if self.take('for'):
        self.need('(')
        prefix = []
        loop_ir_name = None
        self.local_scopes.append(_LocalScope())

        if self.peek() in _TYPES or self.peek() == 'var':
            declared_type = None if self.take('var') else self.type()
            loop_ir_name = self.declare_local(self.name(), for_initializer=True)
            self.need('=')
            initial = self.expr()
            prefix.append(('decl', loop_ir_name, declared_type, initial))
            if self.peek() == ',':
                self.error('multiple for initializers are unsupported')
            self.need(';')
        elif not self.take(';'):
            loop_ir_name = self.variable_name(self.name())
            self.need('=')
            initial = self.expr()
            prefix.append(('set', loop_ir_name, None, initial))
            if self.peek() == ',':
                self.error('multiple for initializers are unsupported')
            self.need(';')

        if self.peek() == ';':
            self.error('for loops without a condition are unsupported')
        condition = self.expr()
        self.need(';')

        update = None
        if self.peek() != ')':
            update_name, update = self.for_update()
            if loop_ir_name is not None and update_name != loop_ir_name:
                self.error('for initializer and iterator must update the same variable')
            if self.peek() == ',':
                self.error('multiple for iterators are unsupported')
        self.need(')')
        self.loop_stack.append('for')
        try:
            body = self.embedded_statement()
        finally:
            self.loop_stack.pop()
        self.close_local_scope()
        step = ('set', update_name, None, update) if update is not None else None
        prefix.append(('while', condition, with_loop_update(body, step)))
        return prefix
    if self.take('return'):
        value = self.expr()
        self.need(';')
        return [('return', value)]
    if self.peek() == 'Array' and self.tokens[self.i + 1].text == '.':
        if self.class_name == 'Array':
            self.error('Array refers to the current class in this scope')
        self.use_member_name(self.pop())
        self.need('.')
        method = self.pop()
        self.need('(')
        if method == 'Fill':
            array = self.expr()
            self.need(',')
            value = self.expr()
            self.need(')')
            self.need(';')
            return native_array_fill(array, value, self.synthetic_variable)
        if method == 'Copy':
            args = self.args()
            self.need(';')
            if len(args) != 5:
                self.error('Array.Copy requires source, source index, target, target index, and count')
            return native_array_copy(args, self.synthetic_variable)
        if method in ('Sort', 'Reverse'):
            if 'System' not in self.using_namespaces: self.error('System.Array binding required')
            args = tuple(self.args())
            self.need(';')
            return [('portable_mutation', 'list_sort' if method == 'Sort' else 'list_reverse', args)]
        self.error('unsupported System.Array mutation signature')
    if self.peek() == 'Console' and self.tokens[self.i + 1].text == '.':
        if self.class_name == 'Console':
            self.error('Console refers to the current class in this scope')
        self.use_member_name(self.pop())
        self.need('.')
        method = self.pop()
        if method not in ('Write', 'WriteLine'):
            self.error('only Console.Write and Console.WriteLine are supported')
        self.need('(')
        if method == 'WriteLine' and self.take(')'):
            self.need(';')
            return [('print', ('literal', 'str', ''))]
        value = self.expr()
        self.need(')')
        self.need(';')
        return [('print' if method == 'WriteLine' else 'write', value)]
    if self.peek() in _TYPES or self.peek() == 'var':
        declared_type = None if self.take('var') else self.type()
        name = self.declare_local(self.name())
        self.need('=')
        value = self.expr()
        self.need(';')
        return [('decl', name, declared_type, value)]
    if self.peek() in ('++', '--'):
        update_name, value = self.for_update()
        self.need(';')
        return [('set', update_name, None, value)]
    start = self.i
    name = self.name()
    if self.peek() in ('++', '--', '+=', '-='):
        self.i = start
        update_name, value = self.for_update()
        self.need(';')
        return [('set', update_name, None, value)]
    if self.take('['):
        index = self.expr()
        self.need(']')
        name = self.variable_name(name)
        if self.peek() in ('++', '--', '+=', '-='):
            operator = self.pop()
            value = ('literal', 'int32', 1) if operator in ('++', '--') else self.expr()
            self.need(';')
            return native_array_update(name, index, operator[0], value, self.synthetic_variable('array_index'),
                                       self.synthetic_variable('array_previous'))
        self.need('=')
        value = self.expr()
        self.need(';')
        return [('native_store', name, index, value)]
    name = self.variable_name(name)
    self.need('=')
    value = self.expr()
    self.need(';')
    return [('set', name, None, value)]


def for_update(self):
    """Parse the supported single-variable C# for-iterator forms."""
    prefix = self.take('++') or self.take('--')
    if prefix:
        operator = self.tokens[self.i - 1].text
        source_name = self.name()
        name = self.variable_name(source_name)
        operation = '+' if operator == '++' else '-'
        value = self._binary(operation, ('var', name), ('literal', 'int32', 1))
        return name, value

    source_name = self.name()
    name = self.variable_name(source_name)
    if self.take('++') or self.take('--'):
        operator = self.tokens[self.i - 1].text
        operation = '+' if operator == '++' else '-'
        value = self._binary(operation, ('var', name), ('literal', 'int32', 1))
        return name, value
    if self.take('+=') or self.take('-='):
        operator = self.tokens[self.i - 1].text
        value = self._binary('+' if operator == '+=' else '-', ('var', name), self.expr())
        return name, value
    self.need('=')
    return name, self.expr()
