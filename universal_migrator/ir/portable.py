"""Typed representation and semantic checks for portable programs."""
from functools import lru_cache

from universal_migrator.frontends.python import RichParser, lowercase_boolean
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.legacy.portable_argparse import INTEGER_LIMIT_TEXT
from universal_migrator.legacy.portable_cli_algorithms import (
    SOURCE as CLI_LIBRARY_SOURCE,
)
from universal_migrator.legacy.portable_collections import (
    ARRAY_MUTATIONS,
    ARRAY_VALUES,
    STRING_TRIM,
    resolve_method,
)
from universal_migrator.legacy.portable_inference import resolve_signatures
from universal_migrator.legacy.portable_library import MODULE as LIBRARY_MODULE
from universal_migrator.legacy.portable_library import SOURCE as LIBRARY_SOURCE
from universal_migrator.legacy.portable_library import resolve as resolve_library


@lru_cache(maxsize=1)
def _uppercase_tables():
    # Pin the host Python Unicode mapping, including multi-scalar expansions.
    keys, values = [], []
    for n in range(0x110000):
        char = chr(n)
        upper = char.upper()
        if char != upper:
            keys.append(char)
            values.append(upper.ljust(3))
    return ''.join(keys), ''.join(values)


@lru_cache(maxsize=2)
def _parsed_library(source):
    # TypedIR reads parser results and creates fresh typed nodes for each build.
    # Only the bundled library uses this cache. User modules are never retained.
    return RichParser(source).program()


@lru_cache(maxsize=2)
def _compiled_library_table(argparse_runtime):
    """Precompile static portable library functions, locals, deps, and runtime flags once."""
    program = _parsed_library(LIBRARY_SOURCE + (CLI_LIBRARY_SOURCE if argparse_runtime else ''))
    ir = TypedIR.__new__(TypedIR)
    ir.sigs = {}
    ir.funcs = []
    ir.locals = {}
    ir.maps = {}
    ir.loop_depth = 0
    ir.argparse_runtime = argparse_runtime
    mapping = {}
    for n, a, t, _ in program.funcs:
        q = _qualify_name(LIBRARY_MODULE, n)
        mapping[n] = q
        ir.sigs[q] = (tuple(x[1] for x in a), t)
    ir.maps[LIBRARY_MODULE] = mapping
    ir.names = mapping
    ir.source_lang = program.lang
    ir.synthetic_prefix = program.synthetic_prefix
    ir.library_internal = True
    declarations = {mapping[f[0]]: f for f in program.funcs}
    table = {}
    for q, func in declarations.items():
        ir.file_runtime = False
        ir.cli_runtime = False
        ir.float_conversion = False
        ir.collection_runtime = False
        typed = ir.type_function(LIBRARY_MODULE, func)
        deps = set()
        _collect_library_refs(typed[3], declarations, deps)
        deps.discard(q)
        flags = (ir.file_runtime, ir.cli_runtime, ir.float_conversion, ir.collection_runtime)
        table[q] = (typed, ir.locals[q], tuple(sorted(deps)), flags)
    return tuple(declarations.keys()), table


@lru_cache(maxsize=512)
def _qualify_name(mod, n):
    if '.' in mod:
        qualified = ''.join(f'{len(part)}_{part}' for part in mod.split('.'))
        return f'p{len(qualified)}_{qualified}_{n}'
    return f'{len(mod)}_{mod}_{n}'


def _collect_library_refs(root, declarations, needed, pending=None):
    stack = [root]
    while stack:
        node = stack.pop()
        if node:
            if node[0] in ('library_op', 'call') and node[1] in declarations:
                dep = node[1]
                if dep not in needed:
                    needed.add(dep)
                    if pending is not None:
                        pending.append(dep)
            for child in reversed(node):
                if isinstance(child, (tuple, list)):
                    stack.append(child)


class TypedIR:
    # Specialized IRs inherit the default even when they supply their own initializer.
    library_internal = False

    def __init__(self,programs,entry, *, console_function=None):
        self.sigs={};self.funcs=[];self.locals={};self.maps={};self.loop_depth=0
        self.file_runtime = False
        for p in programs.values():
            if not getattr(p,'module_dependencies',set()) <= programs.keys():
                raise Unsupported('unresolved project module import')
            if set(getattr(p,'runtime_imports',{}).values()) & programs.keys():
                raise Unsupported('project module shadows a mapped runtime module')
        self.argparse_runtime = any(getattr(p, 'argparse_bindings', {}) for p in programs.values())
        library_enabled = any(getattr(p, 'library_requests', False) for p in programs.values())
        if library_enabled:
            if LIBRARY_MODULE in programs:
                raise Unsupported('reserved portable library module name')
            programs = dict(programs)
            programs[LIBRARY_MODULE] = _parsed_library(
                LIBRARY_SOURCE + (CLI_LIBRARY_SOURCE if self.argparse_runtime else '')
            )
        self.cli_runtime = self.argparse_runtime or any(
            set(getattr(p, 'runtime_imports', {}).values()) & {'sys', 'os'} for p in programs.values()
        )
        self.float_conversion = False
        self.collection_runtime = False
        ordered_programs = sorted(programs.items())
        for mod,p in ordered_programs:
            mapping={}
            for n,a,t,b in p.funcs:
                q=self.q(mod,n)
                if n in mapping:raise Unsupported('duplicate function '+n)
                mapping[n]=q;self.sigs[q]=(tuple(x[1] for x in a),t)
            for alias,(m,n) in p.imports.items():
                if alias in mapping:raise Unsupported('import shadows local function '+alias)
                mapping[alias]=self.q(m,n)
            self.maps[mod]=mapping
        for mod,mapping in self.maps.items():
            for q in mapping.values():
                if q not in self.sigs:raise Unsupported('unresolved import '+q)
        resolve_signatures(
            [(mod, p) for mod, p in ordered_programs if mod != LIBRARY_MODULE],
            entry, self.maps, self.sigs,
        )
        for mod,p in ordered_programs:
            if library_enabled and mod == LIBRARY_MODULE:
                continue
            self.names=self.maps[mod];self.source_lang=p.lang
            self.synthetic_prefix = getattr(p, 'synthetic_prefix', '')
            if mod!=entry and p.main:raise Unsupported('imported module has top-level side effects')
            for function in p.funcs:
                self.funcs.append(self.type_function(mod, function))
        self.names = self.maps[entry]
        entry_program = programs[entry]
        self.source_lang = entry_program.lang
        self.synthetic_prefix = getattr(entry_program, 'synthetic_prefix', '')
        self.declared = {}
        body = list(entry_program.main)
        if console_function is None:
            body.extend(getattr(entry_program, 'guarded_main', None) or ())
        else:
            # Installed wrappers import the module before calling its entry.
            signature = self.sigs.get(self.q(entry, console_function))
            if signature == ((), 'void'):
                body.append(('call_statement', console_function, ()))
            elif signature == ((), 'int'):
                self.cli_runtime = True
                body.append(('cli_exit', ('call', console_function, ())))
            else:
                raise Unsupported('console entry requires a local zero-argument function returning None or int')
        self.main, _, _ = self.block(body, {}, None)
        self.locals['entry'] = self.declared.copy()
        if library_enabled:
            insert_at = sum(len(p.funcs) for mod, p in ordered_programs if mod < LIBRARY_MODULE)
            self.funcs[insert_at:insert_at] = self.type_library(programs[LIBRARY_MODULE])

    def type_function(self, module, function):
        name, args, _, body = function
        qualified = self.q(module, name)
        types, result = self.sigs[qualified]
        args = list(zip((parameter for parameter, _ in args), types))
        params = dict(args)
        if len(params) != len(args) or params.keys() & self.names.keys():
            raise Unsupported('duplicate/shadowing parameter')
        self.declared = params.copy()
        typed, _, returns = self.block(body, params, result)
        if not returns and result != 'void':
            raise Unsupported('missing return ' + name)
        self.locals[qualified] = self.declared.copy()
        return qualified, args, result, typed

    def type_library(self, program):
        order, table = _compiled_library_table(self.argparse_runtime)
        needed = set()
        _collect_library_refs(self.main, table, needed)
        for _, _, _, body in self.funcs:
            _collect_library_refs(body, table, needed)
        pending = list(needed)
        while pending:
            name = pending.pop()
            for dep in table[name][2]:
                if dep not in needed:
                    needed.add(dep)
                    pending.append(dep)
        out = []
        for name in order:
            if name in needed:
                typed, loc, _, (f_rt, c_rt, fl_conv, col_rt) = table[name]
                self.locals[name] = loc.copy()
                if f_rt:
                    self.file_runtime = True
                if c_rt:
                    self.cli_runtime = True
                if fl_conv:
                    self.float_conversion = True
                if col_rt:
                    self.collection_runtime = True
                out.append(typed)
        return out

    q = staticmethod(_qualify_name)

    def function_call(self, name, types, args):
        q = self.names.get(name)
        sig = self.sigs.get(q)
        if not sig or len(sig[0]) != len(types):
            raise Unsupported('unknown function or incompatible arguments: ' + name)
        widened = []
        for expected, actual, value in zip(sig[0], types, args):
            if expected == actual:
                widened.append(value)
            elif self.source_lang in ('java', 'csharp') and expected == 'int' and actual == 'int32':
                widened.append(('widen_i32', value))
            else:
                raise Unsupported('unknown function or incompatible arguments: ' + name)
        return sig[1], ('call', q, tuple(widened))

    def _widen(self, ty, value):
        if self.source_lang in ('java', 'csharp') and ty == 'int32':
            return 'int', ('widen_i32', value)
        return ty, value

    def presence(self, name):
        return self.synthetic_prefix + 'present_' + name

    def argparse_expression(self, node, env):
        def lit(ty, value):
            return ('literal', ty, value)

        def ints(values):
            return ('list', tuple(lit('int', n) for n in values))

        def helper(result, name, *args):
            return result, ('library_op', self.q(LIBRARY_MODULE, name), args)

        kind, argument, data = node
        ty, value = self.expr(argument, env)
        if kind == 'argparse_scan':
            if ty != 'argv_view':
                raise Unsupported('argparse parse_args requires the original command-line tail')
            return helper('cli_namespace', 'cli_parse_schema', value, lit('str', data.flags),
                          ints(data.positions), lit('str', data.labels), ints(data.required), ints(data.switches),
                          lit('int', data.count), lit('str', data.program), lit('str', data.usage),
                          lit('str', data.help), lit('bool', data.abbreviate), lit('bool', data.legacy_short_options),
                          lit('bool', data.eager_ambiguity), ints(data.positional),
                          ('unicode_digits',), ('unicode_ranges',))
        if ty != 'cli_namespace':
            raise Unsupported('argparse field requires an initialized parser namespace')
        field, mode, default, required, action = data
        if mode == 'bool':
            absent = ('binary', '==', 'int', ('index', value, lit('int', field * 2)), lit('int', 0))
            return 'bool', ('conditional', absent, lit('bool', default), lit('bool', action == 'store_true'))
        if mode == 'none':
            if default is not None or required:
                return 'bool', lit('bool', False)
            index = ('index', value, lit('int', field * 2))
            return 'bool', ('binary', '==', 'int', index, lit('int', 0))
        if mode == 'str':
            return helper('str', 'cli_option_text', value, lit('int', field), lit('str', default or ''))
        return helper('int', 'cli_option_integer', value, lit('int', field), lit('bool', default is not None),
                      lit('str', default or ''), ('unicode_digits',), ('unicode_ranges',),
                      lit('str', INTEGER_LIMIT_TEXT))

    def expr(self,e,env):
        k=e[0]
        if k=='literal':return e[1],e
        if k=='var':
            if e[1] not in env:raise Unsupported('uninitialized variable '+e[1])
            t = env[e[1]]
            if t == 'void_value':
                raise Unsupported('None from a procedure call cannot be used as a portable value')
            return ('int' if t == 'present_int' else t), e
        if k == 'cli_view':
            return 'argv_view', ('literal', 'int', 1)
        if k in ('argparse_scan', 'argparse_value'):
            return self.argparse_expression(e, env)
        if k == 'membership':
            value_type, value = self.expr(e[1], env)
            sequence_type, sequence = self.expr(e[2], env)
            op = {('int', 'list'): 'contains_int', ('str', 'str'): 'contains_text'}.get((value_type, sequence_type))
            if op is None:
                raise Unsupported('membership requires integer list or Unicode substring operands')
            found = ('library_op', self.q(LIBRARY_MODULE, op), (value, sequence))
            return 'bool', ('unary', 'not', 'bool', found) if e[3] else found
        if k == 'none_test':
            _, name, negate = e
            if env.get(name) not in ('optional_int', 'present_int'):
                raise Unsupported('None identity requires an initialized optional integer: ' + name)
            present = ('var', self.presence(name))
            return 'bool', present if negate else ('unary', 'not', 'bool', present)
        if k=='list':
            vals=[self._widen(*self.expr(x,env)) for x in e[1]]
            if any(t!='int' for t,_ in vals):raise Unsupported('only integer lists supported')
            return 'list',('list',tuple(v for _,v in vals))
        if k=='range_check':
            t,v = self.expr(e[1],env)
            if t!='int': raise Unsupported('range step must be integer')
            self.collection_runtime = True
            return 'int', ('portable_op','nonnegative_i64',(('conditional',('binary','==','int',v,('literal','int',0)),('literal','int',-1),('literal','int',0)),), ('int',))
        if k=='array_zeros':
            t,size=self._widen(*self.expr(e[1],env))
            if t!='int':raise Unsupported('array length must be an integer')
            return 'list',('array_zeros',size)
        if k=='parse_i64':
            t,value=self.expr(e[1],env)
            if t!='str':raise Unsupported('signed integer parsing requires a string')
            return 'int',('parse_i64',value)
        if k == 'file_size':
            t, path = self.expr(e[1], env)
            if t != 'str':
                raise Unsupported('os.path.getsize requires a string path')
            return 'int', ('file_size', path)
        if k == 'int_conversion':
            t, value = self.expr(e[1], env)
            if t == 'int':
                return t, value
            if t == 'str':
                return 'int', ('parse_python_i64', value)
            if t != 'float':
                raise Unsupported('int() requires a numeric value or decimal string in this subset')
            self.float_conversion = True
            return 'int', ('float_to_int', value)
        if k == 'csv_int_read':
            t,value=self.expr(e[1],env)
            if t!='str': raise Unsupported('CSV integer reader requires text')
            return 'list',('library_op',self.q(LIBRARY_MODULE,'csv_int_read'),(value,))
        if k == 'csv_row':
            t, value = self.expr(e[1],env)
            if t != 'list': raise Unsupported('CSV writerow requires an integer list')
            return 'str', ('library_op', self.q(LIBRARY_MODULE,'csv_row'), (value,))
        if k in ('file_read','file_write'):
            typed = [self.expr(a, env) for a in e[1:]]
            arg_types = tuple(t for t, _ in typed)
            required = ('str','bool') if k == 'file_read' else ('str','str','bool')
            if arg_types != required: raise Unsupported('file context requires Unicode text')
            self.file_runtime = True
            return ('str' if k == 'file_read' else 'int'), ('file_op', 'file_read_utf8' if k == 'file_read' else 'file_write_utf8', tuple(v for _,v in typed))
        if k == 'regex_fullmatch':
            typed = [self.expr(a, env) for a in e[1]]
            if tuple(t for t,_ in typed) != ('str','str','list','list','list','int'):
                raise Unsupported('re.fullmatch requires text')
            return 'bool', ('library_op', self.q(LIBRARY_MODULE, 'regex_match'), tuple(v for _,v in typed))
        if k == 'library_call':
            _, module, member, operands = e
            if not operands:
                types = args = ()
            elif len(operands) == 1:
                t0, v0 = self.expr(operands[0], env)
                types = (t0,)
                args = (v0,)
            else:
                typed = [self.expr(a, env) for a in operands]
                types = tuple(t for t, _ in typed)
                args = tuple(v for _, v in typed)
            result, helper = resolve_library(module, member, types)
            return result, ('library_op', self.q(LIBRARY_MODULE, helper), args)
        if k == 'json_load':
            if len(e[1]) != 1:
                raise Unsupported('json.loads requires one argument')
            source = e[1][0]
            if source[0] == 'library_call' and source[1:3] == ('json', 'dumps') and len(source[3]) == 1:
                t, v = self.expr(source[3][0], env)
                resolve_library('json','dumps',(t,))
                if t == 'list':
                    self.collection_runtime = True
                    return t, ('portable_op','list_copy',(v,), ('list',))
                return t, v
            if source[:2] != ('literal','str') or len(source[2]) > 100000:
                raise Unsupported('json.loads requires a bounded literal or a supported json.dumps round trip')
            import json
            try:
                data = json.loads(source[2])
            except (ValueError, RecursionError) as exc:
                raise Unsupported('invalid or oversized JSON literal') from exc
            def literal(v):
                if type(v) is bool: return ('literal','bool',v)
                if type(v) is int and -(1<<63) <= v < (1<<63): return ('literal','int',v)
                if type(v) is str and '\0' not in v and not any(0xD800 <= ord(c) <= 0xDFFF for c in v): return ('literal','str',v)
                raise Unsupported('JSON value outside portable scalar domain')
            if type(data) is list and len(data) <= 4096 and all(type(v) is int for v in data):
                return self.expr(('list', tuple(literal(v) for v in data)), env)
            return self.expr(literal(data), env)
        if k == 'portable_array':
            typed = [self.expr(arg, env) for arg in e[2]]
            signature, result = ARRAY_VALUES[e[1]]
            if len(typed) != len(signature):
                raise Unsupported('unsupported portable array signature: ' + e[1])
            widened = []
            for expected, (actual, val) in zip(signature, typed):
                if expected == 'int':
                    actual, val = self._widen(actual, val)
                if actual != expected:
                    raise Unsupported('unsupported portable array signature: ' + e[1])
                widened.append(val)
            self.collection_runtime = True
            node = ('portable_op', e[1], tuple(widened), signature)
            if self.source_lang in ('java', 'csharp') and e[1] in ('list_find', 'list_rfind'):
                return 'int32', ('narrow_i32', node)
            return result, node
        if k == 'portable_method':
            receiver, value = self.expr(e[1], env)
            operands = e[3]
            if not operands:
                arg_types = arg_vals = ()
            elif len(operands) == 1:
                t0, v0 = self.expr(operands[0], env)
                arg_types = (t0,)
                arg_vals = (v0,)
            else:
                typed = [self.expr(arg, env) for arg in operands]
                arg_types = tuple(t for t, _ in typed)
                arg_vals = tuple(v for _, v in typed)
            if e[2] == 'upper' and receiver == 'str' and not operands:
                keys, values = _uppercase_tables()
                return 'str', ('library_op', self.q(LIBRARY_MODULE, 'upper_text'),
                               (value, ('literal', 'str', keys), ('literal', 'str', values)))
            if e[2] in STRING_TRIM:
                if receiver != 'str' or arg_types not in ((), ('str',)):
                    raise Unsupported('text trimming accepts zero or one string argument')
                method = e[2]
                chars = arg_vals[0] if arg_vals else ('literal', 'str', '')
                return 'str', ('library_op', self.q(LIBRARY_MODULE, 'trim_text'),
                               (value, chars, ('literal', 'bool', not arg_vals),
                                ('literal', 'bool', method != 'rstrip'),
                                ('literal', 'bool', method != 'lstrip')))
            helper, result = resolve_method(receiver, e[2], arg_types)
            self.collection_runtime = True
            return result, ('portable_op', helper, (value, *arg_vals),
                            (receiver, *arg_types))
        if k == 'portable_slice':
            receiver, value = self.expr(e[1], env)
            if receiver not in ('str', 'list'):
                raise Unsupported('slicing requires a string or integer list')
            bounds = []
            for bound, default in zip(e[2:], (0, (1 << 63) - 1)):
                t, v = self.expr(bound, env) if bound is not None else ('int', ('literal', 'int', default))
                if t != 'int': raise Unsupported('slice bounds must be integers')
                bounds.append(v)
            self.collection_runtime = True
            return receiver, ('portable_op', 'cp_slice' if receiver == 'str' else 'list_slice',
                              (value, *bounds), (receiver, 'int', 'int'))
        if k=='index':
            if e[1] == ('cli_argv',):
                t, index = self.expr(e[2], env)
                if t != 'int':
                    raise Unsupported('sys.argv requires an integer index')
                return 'str', ('cli_arg', index)
            t,a=self.expr(e[1],env);u,b=self.expr(e[2],env)
            if self.source_lang == 'python' and (t,u)==('str','int'):
                self.collection_runtime = True
                return 'str', ('portable_op', 'cp_at', (a,b), ('str', 'int'))
            u, b = self._widen(u, b)
            if (t,u)!=('list','int'):raise Unsupported('only integer list indexing supported')
            return 'int',('index',a,b)
        if k=='native_index':
            t,a=self.expr(e[1],env);u,b=self._widen(*self.expr(e[2],env))
            if (t,u)!=('list','int'):raise Unsupported('array indexing requires an integer array and index')
            return 'int',('native_index',a,b)
        if k=='length':
            t,value=self.expr(e[2],env)
            if t!=e[1]:raise Unsupported('invalid length operand')
            return 'int',('length',e[1],value)
        if k=='array_length':
            t,value=self.expr(e[1],env)
            if t!='list':raise Unsupported('array length requires an integer array')
            return 'int32',('narrow_i32',('length','list',value))
        if k=='member_length':
            t,value=self.expr(e[1],env)
            if t=='str':return 'int32',('narrow_i32',('utf16_length',value))
            if t=='list':return 'int32',('narrow_i32',('length','list',value))
            raise Unsupported('Length requires a string or integer array')
        if k=='utf16_length':
            t,value=self.expr(e[1],env)
            if t!='str':raise Unsupported('UTF-16 length requires a string')
            return 'int32',('narrow_i32',('utf16_length',value))
        if k=='string_empty':
            t,value=self.expr(e[1],env)
            if t!='str':raise Unsupported('string emptiness requires a string')
            return 'bool',('string_empty',value)
        if k=='string_equals':
            left,a=self.expr(e[1],env);right,b=self.expr(e[2],env)
            if left!='str' or right!='str':raise Unsupported('string equality requires two strings')
            return 'bool',('string_equals',a,b)
        if k=='string_replace':
            receiver,value=self.expr(e[1],env);old,needle=self.expr(e[2],env);new,replacement=self.expr(e[3],env)
            if (receiver,old,new)!=('str','str','str'):raise Unsupported('string replacement requires three strings')
            if e[2][0]!='literal' or not e[2][2]:raise Unsupported('string replacement requires a nonempty literal search string')
            return 'str',('string_replace',value,needle,replacement)
        if k in ('string_contains','string_starts_with','string_ends_with'):
            left,a=self.expr(e[1],env);right,b=self.expr(e[2],env)
            if left!='str' or right!='str':raise Unsupported('string matching requires two strings')
            return 'bool',(k,a,b)
        if k in ('string_index_of','string_last_index_of'):
            left,a=self.expr(e[1],env);right,b=self.expr(e[2],env)
            if left!='str' or right!='str':raise Unsupported('string search requires two strings')
            return 'int32',('narrow_i32',(k,a,b))
        if k=='call':
            if e[1] == 'len' and e[2] == (('cli_argv',),):
                return 'int', ('cli_argc',)
            vals=[self.expr(x,env) for x in e[2]];ts=tuple(t for t,_ in vals);args=tuple(v for _,v in vals)
            if e[1] == '_portable_zeros' and self.library_internal:
                if ts != ('int',): raise Unsupported('invalid internal allocation')
                return 'list', ('array_zeros',args[0])
            if self.library_internal and e[1:] == ('_portable_cli_count', ()):
                return 'int', ('cli_argc',)
            if self.library_internal and e[1] == '_portable_cli_arg' and ts == ('int',):
                return 'str', ('cli_arg', args[0])
            if e[1] == '_portable_nonnegative' and self.library_internal:
                if ts != ('int',): raise Unsupported('invalid internal domain check')
                self.collection_runtime = True
                return 'int', ('portable_op','nonnegative_i64',args, ('int',))
            if e[1] == '_portable_chr' and self.library_internal:
                if ts != ('int',): raise Unsupported('invalid internal scalar conversion')
                self.collection_runtime = True
                return 'str', ('portable_op','cp_chr',args, ('int',))
            if e[1] == 'ord' and self.library_internal:
                if e[1] in env or ts != ('str',):
                    raise Unsupported('ord requires one Unicode scalar string')
                self.collection_runtime = True
                return 'int', ('portable_op', 'cp_ord', args, ('str',))
            if e[1]=='len':
                if ts not in (('list',),('str',)):raise Unsupported('len requires a string/list')
                return 'int',('length',ts[0],args[0])
            if e[1] in ('__math_min','__math_max'):
                if len(ts)!=2:raise Unsupported('Math.Min/Max require two integer values')
                if self.source_lang in ('java','csharp') and set(ts)<={'int','int32'}:
                    if ts==('int32','int32'):return 'int32',('intrinsic',e[1][7:],'int32',args)
                    widened=tuple(('widen_i32',a) if t=='int32' else a for t,a in zip(ts,args))
                    return 'int',('intrinsic',e[1][7:],'int',widened)
                if ts!=('int','int'):raise Unsupported('Math.Min/Max require two integer values')
                return 'int',('intrinsic',e[1][7:], 'int',args)
            if e[1]=='__math_abs':
                if ts==('int32',) and self.source_lang in ('java','csharp'):
                    return 'int32',('intrinsic','abs_wrap' if self.source_lang=='java' else 'abs_ck','int32',args)
                if ts!=('int',):raise Unsupported('Math.Abs/Sign require one integer value')
                return 'int',('intrinsic','abs','int',args)
            if e[1]=='__math_sign':
                if ts==('int32',) and self.source_lang in ('java','csharp'):
                    if self.source_lang=='java':
                        return 'int32',('narrow_i32',('intrinsic','sign','int',(('widen_i32',args[0]),)))
                    return 'int32',('intrinsic','sign','int32',args)
                if ts!=('int',):raise Unsupported('Math.Abs/Sign require one integer value')
                if self.source_lang in ('java','csharp'):
                    return 'int32',('narrow_i32',('intrinsic','sign','int',args))
                return 'int',('intrinsic','sign','int',args)
            if e[1]=='__math_clamp':
                if len(ts)==3 and self.source_lang in ('java','csharp') and set(ts)<={'int','int32'}:
                    if ts==('int32','int32','int32'):return 'int32',('intrinsic','clamp','int32',args)
                    widened=tuple(('widen_i32',a) if t=='int32' else a for t,a in zip(ts,args))
                    return 'int',('intrinsic','clamp','int',widened)
                if ts!=('int','int','int'):raise Unsupported('Math.Clamp requires an integer value and integer bounds')
                return 'int',('intrinsic','clamp','int',args)
            t, call = self.function_call(e[1], ts, args)
            if t == 'void':
                raise Unsupported('procedure result cannot be used as a value')
            return t, call
        if k in ('unary','checked_unary'):
            t,a=self.expr(e[2],env)
            if (e[1]=='not' and t!='bool') or (e[1]=='-' and t not in ('int','int32','float')):raise Unsupported('invalid unary operand')
            node_kind='checked_unary' if k=='checked_unary' and e[1]=='-' and t=='int32' else 'unary'
            return t,(node_kind,e[1],t,a)
        if k=='conditional':
            condition,cond=self.expr(e[1],env)
            if condition!='bool':raise Unsupported('conditional expression requires a bool condition')
            yes,yes_value=self.expr(e[2],env);no,no_value=self.expr(e[3],env)
            if self.source_lang in ('java','csharp') and {yes,no}=={'int','int32'}:
                yes,yes_value=self._widen(yes,yes_value)
                no,no_value=self._widen(no,no_value)
            if yes!=no:raise Unsupported('conditional branches must have matching types')
            return yes,('conditional',cond,yes_value,no_value)
        if k == 'text':
            ty, value = self.expr(e[1], env)
            if ty == 'str':
                return ty, value
            if ty not in ('int', 'int32', 'bool'):
                raise Unsupported('interpolation requires an integer, bool, or string')
            return 'str', ('text', ty, value)
        if k in ('binary','checked_binary'):
            op=e[1];t,a=self.expr(e[2],env);u,b=self.expr(e[3],env)
            if self.source_lang == 'python' and 'list' in (t, u):
                if t == u == 'list' and op in ('==', '!='):
                    self.collection_runtime = True
                    result = ('portable_op', 'list_equal', (a, b), ('list', 'list'))
                    return 'bool', result if op == '==' else ('unary', 'not', 'bool', result)
                if t == u == 'list' and op == '+':
                    return 'list', ('library_op', self.q(LIBRARY_MODULE, 'concat_ints'), (a, b))
                if op == '*' and (t, u) in (('list', 'int'), ('int', 'list')):
                    helper = 'repeat_ints' if t == 'list' else 'repeat_ints_left'
                    return 'list', ('library_op', self.q(LIBRARY_MODULE, helper), (a, b))
            if op == '**':
                if a[0] == b[0] == 'literal' and t == u == 'int' and 0 <= b[2] <= 63:
                    value = a[2] ** b[2]
                    if -(1 << 63) <= value < (1 << 63):
                        return 'int', ('literal', 'int', value)
                raise Unsupported('exponentiation requires a bounded constant integer power')
            if self.source_lang == 'python' and op == '/' and (t, u) != ('float', 'float'):
                if t == u == 'int' and (b[0] != 'literal' or b[2] <= 0 or b[2] & (b[2] - 1)):
                    raise Unsupported('integer true division requires a positive constant power-of-two divisor')
                if t not in ('int', 'float') or u not in ('int', 'float'):
                    raise Unsupported('true division requires numbers')
                a = ('int_to_float', a) if t == 'int' else a
                b = ('int_to_float', b) if u == 'int' else b
                return 'float', ('binary', 'float_div', 'float', a, b)
            if op=='+' and self.source_lang in ('java','csharp') and 'str' in (t,u):
                if t not in ('str','int','int32','bool') or u not in ('str','int','int32','bool'):
                    raise Unsupported('string concatenation requires a string, integer, or bool')
                if t!='str':a=lowercase_boolean(a) if t=='bool' and self.source_lang=='java' else ('text',t,a)
                if u!='str':b=lowercase_boolean(b) if u=='bool' and self.source_lang=='java' else ('text',u,b)
                return 'str',('binary','+','str',a,b)
            if self.source_lang=='java' and op=='floor_mod' and (t,u)==('int','int32'):
                return 'int32',('narrow_i32',('binary','%','int',a,('widen_i32',b)))
            if self.source_lang in ('java','csharp') and {t,u}=={'int','int32'}:
                t,a=self._widen(t,a);u,b=self._widen(u,b)
            if t!=u:raise Unsupported('mixed operand types are not supported')
            int_types=('int','int32')
            if op in ('and','or') and t=='bool':ret='bool'
            elif op in ('==','!=') and t in ('int','int32','float','bool','str'):
                if t=='str' and self.source_lang=='java':raise Unsupported('Java string identity comparisons are unsupported')
                ret='bool'
            elif op in ('<','>','<=','>=') and t in ('int','int32','float'):ret='bool'
            elif op in ('+','-','*') and t in ('int','int32','float'):ret=t
            elif op in ('//','%') and t=='int' and self.source_lang=='python':ret=t
            elif op in ('floor_div','floor_mod') and t in int_types:ret=t;op='//' if op=='floor_div' else '%'
            elif op in ('/','%') and t in int_types and self.source_lang!='python':ret=t;op='tdiv' if op=='/' else 'tmod'
            elif op=='/' and t=='float':
                ret=t
                if self.source_lang=='python':op='float_div'
            elif op=='+' and t=='str':ret=t
            else:raise Unsupported(f'unsupported operator {op} for {t}')
            node_kind='checked_binary' if k=='checked_binary' and t=='int32' and op in ('+','-','*','tdiv','tmod') else 'binary'
            return ret,(node_kind,op,t,a,b)
        raise Unsupported('unknown expression')
    def block(self,body,env,ret_type):
        out=[];env=env.copy();ret=False
        groups = (node[1] if node[0] == 'range_unit' else (node,) for node in body)
        for n in (statement for group in groups for statement in group):
            if ret:raise Unsupported('unreachable statement')
            k=n[0]
            if k=='pass':continue
            if k in ('set','decl'):
                _,name,ann,e=n
                if self.source_lang == 'python' and (e == ('none',) or self.declared.get(name) == 'optional_int'):
                    t, v = ('none', None) if e == ('none',) else self.expr(e, env)
                    if (name in self.names or ann is not None or t not in ('none', 'int')
                        or self.declared.get(name, 'optional_int') != 'optional_int'):
                        raise Unsupported('expected an optional integer assignment: ' + name)
                    self.declared[name] = 'optional_int'
                    flag = self.presence(name)
                    self.declared[flag] = 'bool'
                    env[name] = 'optional_int'
                    if t == 'int':
                        out.append(('set', name, 'int', v))
                    out.append(('set', flag, 'bool', ('literal', 'bool', t == 'int')))
                    continue
                if (self.source_lang=='python' and ann in ('int','bool','list','str') and e[0]=='json_load'
                    and len(e[1])==1 and e[1][0][:2]!=('literal','str')
                    and not (e[1][0][0]=='library_call' and e[1][0][1:3]==('json','dumps'))):
                    ty, arg = self.expr(e[1][0],env)
                    if ty!='str': raise Unsupported('typed json.loads requires text')
                    t,v=ann,('library_op',self.q(LIBRARY_MODULE,'load_'+ann),(arg,))
                elif (self.source_lang == 'python' and e[0] == 'call'
                      and self.sigs.get(self.names.get(e[1]), (None, None))[1] == 'void'):
                    if ann is not None or name in self.names or self.declared.get(name, 'void_value') != 'void_value':
                        raise Unsupported('cannot replace a typed value with a procedure result: ' + name)
                    values = tuple(self.expr(arg, env) for arg in e[2])
                    _, call = self.function_call(e[1], tuple(t for t, _ in values), tuple(v for _, v in values))
                    out.append(('call_statement', call))
                    self.declared[name] = env[name] = 'void_value'
                    continue
                else:
                    t,v=self.expr(e,env)
                if t == 'optional_int':
                    raise Unsupported('test an optional integer against None before reading it')
                if (ann or self.declared.get(name)) == 'int':
                    t, v = self._widen(t, v)
                if name in self.names or (ann and ann!=t) or self.declared.get(name,t)!=t:raise Unsupported('incompatible variable declaration '+name)
                if self.source_lang!='python':
                    if k=='decl' and name in self.declared:raise Unsupported('duplicate/shadowing declaration '+name)
                    if k=='set' and name not in env:raise Unsupported('assignment to undeclared '+name)
                self.declared[name]=t;env[name]=t;out.append(('set',name,t,v))
            elif k in ('store','native_store'):
                if ret_type is not None and not self.library_internal:raise Unsupported('list mutation is restricted to entry statements')
                if env.get(n[1])!='list':raise Unsupported('index assignment requires initialized integer list')
                t,i=self._widen(*self.expr(n[2],env));u,v=self._widen(*self.expr(n[3],env))
                if t!='int' or u!='int':raise Unsupported('list index/value must be int')
                out.append((k,n[1],i,v))
            elif k=='file_effect':
                _, value = self.expr(n[1],env)
                out.append(('file_effect',value))
            elif k=='portable_mutation':
                if ret_type is not None:raise Unsupported('list mutation is restricted to entry statements')
                typed = [self.expr(arg, env) for arg in n[2]]
                signature = ARRAY_MUTATIONS[n[1]]
                if tuple(t for t, _ in typed) != signature:
                    raise Unsupported('unsupported portable mutation signature: ' + n[1])
                self.collection_runtime = True
                out.append(('portable_mutation', ('portable_op', n[1], tuple(v for _, v in typed), signature)))
            elif k=='array_copy':
                if ret_type is not None:raise Unsupported('array copy is restricted to entry statements')
                source,source_value=self.expr(n[1],env);source_index,source_index_value=self._widen(*self.expr(n[2],env))
                target,target_value=self.expr(n[3],env);target_index,target_index_value=self._widen(*self.expr(n[4],env))
                count,count_value=self._widen(*self.expr(n[5],env))
                if source!='list' or target!='list' or (source_index,target_index,count)!=('int','int','int'):
                    raise Unsupported('array copy requires integer arrays and integer ranges')
                out.append(('array_copy',source_value,source_index_value,target_value,target_index_value,count_value))
            elif k == 'return_void':
                if ret_type != 'void':
                    raise Unsupported('bare return requires a procedure')
                ret = True
                out.append(n)
            elif k == 'call_statement':
                values = [self.expr(arg, env) for arg in n[2]]
                if self.library_internal and n[1] == '_portable_cli_finish':
                    if tuple(t for t, _ in values) != ('int', 'str', 'str'):
                        raise Unsupported('invalid internal command-line terminal effect')
                    out.append(('cli_finish', *(v for _, v in values)))
                    continue
                _, call = self.function_call(n[1], tuple(t for t, _ in values), tuple(v for _, v in values))
                out.append((k, call))
            elif k == 'cli_exit':
                if ret_type not in (None, 'void') and self.source_lang != 'python':
                    raise Unsupported('sys.exit is restricted to entry statements and procedures')
                t, value = self.expr(n[1], env)
                if t not in ('int', 'str'):
                    raise Unsupported('sys.exit requires an integer status or string diagnostic')
                out.append(('cli_exit_message' if t == 'str' else k, value))
            elif k == 'print_many':
                if ret_type not in (None, 'void'):
                    raise Unsupported('print is restricted to entry statements and procedures')
                values = tuple(self.expr(value, env) for value in n[1])
                if any(t not in ('int', 'int32', 'bool', 'str') for t, _ in values):
                    raise Unsupported('unsupported print argument type')
                out.append((k, values))
            elif k in ('return','print','write'):
                t,v=self.expr(n[1],env)
                if k=='return':
                    if ret_type == 'int':
                        t, v = self._widen(t, v)
                    if t!=ret_type:raise Unsupported('return type mismatch')
                    ret=True
                elif k in ('print','write'):
                    allowed = {'python': ('int', 'str', 'bool'), 'csharp': ('int', 'int32', 'str', 'bool'),
                               'java': ('int', 'int32', 'str', 'bool'), 'rust': ('int', 'str', 'bool'),
                               'c': ('int', 'str'), 'cpp': ('int', 'str')}
                    if ret_type not in (None, 'void') or t not in allowed.get(self.source_lang, ('int',)):
                        raise Unsupported('unsupported print type or scope')
                    if t=='bool' and self.source_lang in ('java','rust'):
                        t,v='str',lowercase_boolean(v)
                out.append((k,t,v))
            elif k in ('break','continue'):
                if not self.loop_depth:raise Unsupported(k+' outside loop')
                out.append((k,))
            elif k in ('if','while','do_while'):
                if k != 'if':
                    env = {name: 'optional_int' if ty == 'present_int' else ty for name, ty in env.items()}
                t,c=self.expr(n[1],env)
                if t!='bool':raise Unsupported('condition requires bool')
                yes_env, no_env = env, env
                if k == 'if' and n[1][0] == 'none_test':
                    _, name, negate = n[1]
                    narrowed = dict(env, **{name: 'present_int'})
                    # The absent branch may be impossible, but remains checked.
                    absent = dict(env, **{name: 'optional_int'})
                    yes_env, no_env = (narrowed, absent) if negate else (absent, narrowed)
                if k in ('while','do_while'):self.loop_depth+=1
                try:a,ae,ar=self.block(n[2],yes_env,ret_type)
                finally:
                    if k in ('while','do_while'):self.loop_depth-=1
                if k=='if':
                    b,be,br=self.block(n[3],no_env,ret_type);ret=ar and br
                    if self.source_lang=='python':
                        env = be if ar else ae if br else {
                            x: t if t == be[x] else 'optional_int'
                            for x, t in ae.items() if x in be
                        }
                    out.append((k,c,a,b))
                elif k=='do_while':ret=ar;out.append((k,c,a))
                else:out.append((k,c,a))
            else:raise Unsupported('unknown statement')
        return out,env,ret
