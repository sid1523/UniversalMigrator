"""Closed Python framework function recognition; never imports or executes source."""
import ast
import json

from universal_migrator.io import json_bytes
from universal_migrator.legacy.frontend import Unsupported

# Source arity and ordering must be explicit. No generic free-name heuristics.
PARAMETERS = {
    'sum_i32':('values',), 'count_nonzero_i32':('values',),
    'min_i32':('values',), 'max_i32':('values',),
    'dot_i32_bounded':('left','right'), 'sort_i32_copy':('values',),
    'matmul_i32_bounded':('left','right'), 'transpose_i32_copy':('values',),
    'json_scalar':('value',), 'json_i32_vector':('values',), 'json_bool_vector':('values',),
    'json_decode_i32_vector':('text',), 'json_decode_bool_vector':('text',),
}


# (module, symbol if from-import, canonical expression name)
FUNCTION_IMPORTS = {
    'numpy':('numpy',None,'numpy'), 'pandas':('pandas',None,'pandas'),
    'flask':('flask',None,'flask'),
    'fastapi':('fastapi.responses','JSONResponse','JSONResponse'),
    'django':('django.core.serializers.json','DjangoJSONEncoder','DjangoJSONEncoder'),
}

def lower_function(source_framework,target_framework,source,value_type):
    from universal_migrator.frameworks.migration import OPERATIONS, TYPES, lower
    if source_framework not in FUNCTION_IMPORTS or len(source)>250000:
        raise Unsupported('function source supports only bounded Python framework modules')
    try:
        tree=ast.parse(source)
        # Compile only for syntax/scope validation; the code object is discarded.
        compile(tree,"<framework-source>","exec",dont_inherit=True)
    except (SyntaxError,RecursionError,ValueError) as exc:
        raise Unsupported('invalid Python function module') from exc
    if len(tree.body)!=2 or not isinstance(tree.body[1],ast.FunctionDef):
        raise Unsupported('expected one framework import and one function definition')
    imports,fn=tree.body
    module,symbol,canonical_name=FUNCTION_IMPORTS[source_framework]
    if symbol is None:
        names = {module, 'flask.json'} if source_framework == 'flask' else {module}
        valid_import=isinstance(imports,ast.Import) and len(imports.names)==1 and imports.names[0].name in names
        if valid_import and imports.names[0].name == 'flask.json' and imports.names[0].asname is not None:
            raise Unsupported('expected Flask package binding for flask.json')
    else:
        valid_import=isinstance(imports,ast.ImportFrom) and imports.level==0 and imports.module==module and len(imports.names)==1 and imports.names[0].name==symbol
    if not valid_import:
        raise Unsupported('expected a single canonical framework import')
    alias=imports.names[0].asname or canonical_name
    a=fn.args
    if (fn.name==alias or fn.decorator_list or fn.returns is not None or getattr(fn,'type_params',[]) or fn.type_comment or
        a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or a.defaults or a.kw_defaults or
        any(p.annotation is not None or p.arg==alias for p in a.args) or
        len({p.arg for p in a.args})!=len(a.args) or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return) or fn.body[0].value is None):
        raise Unsupported('expected plain unannotated single-return function without shadowing')
    # Compare original AST against canonical AST with names transformed to the
    # actual source names. Never transform user expressions or execute them.
    actual=ast.dump(fn.body[0].value,include_attributes=False)
    class Rename(ast.NodeTransformer):
        def __init__(self, mapping):
            self.mapping = mapping

        def visit_Name(self, node):
            if node.id in self.mapping:
                node.id = self.mapping[node.id]
            return node

    matches=[]
    for op,params in PARAMETERS.items():
        if source_framework not in OPERATIONS[op] or value_type not in TYPES[op] or len(params)!=len(a.args):
            continue
        mapping={canonical_name:alias,**dict(zip(params,(p.arg for p in a.args)))}
        canonical=Rename(mapping).visit(ast.parse(OPERATIONS[op][source_framework],mode='eval').body)
        if ast.dump(canonical,include_attributes=False)==actual: matches.append(op)
    if len(matches)!=1:
        raise Unsupported('FRAMEWORK_API_UNSUPPORTED: unsupported or ambiguous function body/type')
    files=lower(source_framework,target_framework,OPERATIONS[matches[0]][source_framework],value_type)
    report=json.loads(files['migration-report.json'])
    report.update(source_form='single-return Python framework function',source_function=fn.name,
                  source_parameters=[p.arg for p in a.args],target_parameters=list(PARAMETERS[matches[0]]),
                  source_import=module,source_import_symbol=symbol,source_import_alias=alias)
    report['preconditions'].append('Caller guarantees import resolves to intended installed third-party package, no monkey-patching, and declared input domain; target helper name is migrate/Migrate, not a whole-program replacement.')
    files['migration-report.json']=json_bytes(report)
    return files
