"""Lower javac's attributed tree for the closed Java scalar entry subset."""
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

from compiler_pipeline.managed_frontend import java_ast
from frontend import Unsupported
from java_integer_ops import BOX_ARITIES, MATH_ARITIES, _java_integer_api
from compiler_pipeline.managed_scalar_ir import _WIDTH, ScalarLowering
from java_scalar import Value
from semantic_core import IntegerType


_CONSTANTS = {'MIN_VALUE', 'MAX_VALUE', 'SIZE', 'BYTES'}


class Lowering(ScalarLowering):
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

    def library_operand(self, node):
        kind, children = node['kind'], node['children']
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
