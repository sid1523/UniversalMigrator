"""Emit standalone target code from a validated portable typed program."""
import json

from universal_migrator.legacy.backend import C_RUNTIME, CSHARP_RUNTIME, JAVA_RUNTIME, PY_RUNTIME, RUST_RUNTIME, Emit
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.legacy.portable_argparse import decimal_digits, nonprintable_ranges
from universal_migrator.legacy.portable_collections import RUNTIMES as COLLECTION_RUNTIME
from universal_migrator.legacy.portable_files import RUNTIMES as FILE_RUNTIME
from universal_migrator.legacy.python_runtime import CLI_FINISH, CLI_RUNTIME, FLOAT_TO_INT
from universal_migrator.emit.runtime import C_EXTRA, CPP_EXTRA, CSHARP_EXTRA, JAVA_EXTRA, PY_EXTRA, RUST_EXTRA


_OCTAL_BYTES = tuple(f'\\{b:03o}' for b in range(256))
_RUST_STR_ESC = {'\n': '\\n', '\r': '\\r', '\t': '\\t', '\\': '\\\\', '"': '\\"'}
_RUST_ASCII_TABLE = str.maketrans({
    i: _RUST_STR_ESC.get(chr(i), f'\\u{{{i:x}}}' if i < 32 or i == 127 else chr(i))
    for i in range(128)
    if i < 32 or i == 127 or chr(i) in _RUST_STR_ESC
})
_SHARED_TYPE_ALIASES = {'argv_view': 'int', 'cli_namespace': 'list'}
_CS_TYPES = {'int': 'long', 'int32': 'int', 'float': 'double', 'bool': 'bool', 'str': 'string', 'list': 'long[]'}
_TARGET_TYPES = {
    'python': {'int': 'int', 'int32': 'int', 'float': 'float', 'bool': 'bool', 'str': 'str', 'list': 'list[int]'},
    'java': {'int': 'long', 'int32': 'int', 'float': 'double', 'bool': 'boolean', 'str': 'String', 'list': 'long[]'},
    'rust': {'int': 'i64', 'int32': 'i32', 'float': 'f64', 'bool': 'bool', 'str': 'String', 'list': 'Arr'},
    'c': {'int': 'int64_t', 'int32': 'int32_t', 'float': 'double', 'bool': 'int', 'str': 'const char *', 'list': 'Arr'},
}


_LIB_EMIT_CACHE: dict[tuple[str, str, int], list[str]] = {}


class RichEmit:
    def __init__(self,target):
        self.t=target;self.py=target=='python';self.j=target=='java';self.r=target=='rust';self.c=target in ('c','cpp');self.cs=target=='csharp';self.legacy=Emit(target)
        self.class_target = self.j or self.cs
        self._types = _CS_TYPES if self.cs else _TARGET_TYPES.get(target, _TARGET_TYPES['c'])
        self.argument_types = {}
    def typ(self,t):
        t = _SHARED_TYPE_ALIASES.get(t, t)
        if t == 'void':
            return '()' if self.r else 'void'
        return self._types[t]
    def text(self, ty, value):
        if self.py:
            return f'str({value})'
        if self.j and ty in ('int', 'int32'):
            return f'{"Integer" if ty == "int32" else "Long"}.toString({value})'
        if self.r:
            if ty == 'bool':
                return f'String::from(if {value} {{ "True" }} else {{ "False" }})'
            return f'({value}).to_string()'
        if ty == 'bool':
            return f'({value} ? "True" : "False")'
        if self.cs:
            return f'({value}).ToString(System.Globalization.CultureInfo.InvariantCulture)'
        return f'{"text_i32" if ty == "int32" else "text_i64"}({value})'
    def call(self, function, args, types):
        values = [self.expr(arg) for arg in args]
        if not self.c or types is None:
            return function + '(' + ', '.join(values) + ')'
        evaluations = [i for i, arg in enumerate(args) if arg[0] not in ('literal', 'var')]
        assignments = []
        if len(evaluations) > 1:
            # The comma operator sequences these operands inside the expression,
            # including loop tests and short-circuited or conditional branches.
            for i in evaluations:
                temporary = f'ordered_arg_{len(self.argument_temporaries)}'
                self.argument_temporaries.append(f'{self.typ(types[i])} {temporary};')
                assignments.append(f'{temporary} = {values[i]}')
                values[i] = temporary
        invocation = function + '(' + ', '.join(values) + ')'
        return '(' + ', '.join([*assignments, invocation]) + ')' if assignments else invocation
    def unicode_tables(self):
        ranges=', '.join(str(value) for value in nonprintable_ranges())
        digits=decimal_digits()
        if self.py:
            return f'cli_unicode_digits = {digits!r}\ncli_unicode_ranges = ({ranges})'
        if self.j:
            return f'    static final String cli_unicode_digits = {json.dumps(digits)};\n' \
                   f'    static final long[] cli_unicode_ranges = {{{ranges}}};'
        if self.cs:
            return f'    private const string cli_unicode_digits = {json.dumps(digits)};\n' \
                   f'    private static readonly long[] cli_unicode_ranges = {{{ranges}}};'
        if self.r:
            return f'const CLI_UNICODE_DIGITS: &str = "{digits}";\n' \
                   f'std::thread_local! {{ static CLI_UNICODE_RANGES: Arr = Rc::new(RefCell::new(vec![{ranges}])); }}'
        string=self.expr(('literal','str',digits))
        return f'static const char cli_unicode_digits[] = {string};\n' \
               f'static const int64_t cli_unicode_data[] = {{{ranges}}};\n' \
               'static Arr cli_unicode_ranges(void) {\n' \
               '    /* Schema helpers only read this array view. */\n' \
               '    Arr ranges = { sizeof(cli_unicode_data)/sizeof(cli_unicode_data[0]), (int64_t*)cli_unicode_data };\n' \
               '    return ranges;\n}'
    def expr(self,e):
        k=e[0]
        if k=='unicode_ranges':
            return 'CLI_UNICODE_RANGES.with(|ranges| ranges.clone())' if self.r else 'cli_unicode_ranges()' if self.c else 'cli_unicode_ranges'
        if k=='unicode_digits':
            return 'String::from(CLI_UNICODE_DIGITS)' if self.r else 'cli_unicode_digits'
        if k=='literal':
            _,t,v=e
            if t=='int':return str(v) if self.py else self.legacy.expr(('lit',v))
            if t=='int32':
                if self.py:return str(v)
                if self.r:return 'i32::MIN' if v==-(1<<31) else f'{v}i32'
                if self.j:return 'Integer.MIN_VALUE' if v==-(1<<31) else str(v)
                if self.cs:return 'int.MinValue' if v==-(1<<31) else str(v)
                return 'INT32_MIN' if v==-(1<<31) else f'((int32_t){v})'
            if t=='bool':return str(v) if self.py else self.legacy.expr(('bool',v))
            if t=='float':return repr(v)+('f64' if self.r else '')
            if t=='str':
                if self.c:return '"'+''.join(_OCTAL_BYTES[b] for b in v.encode('utf8'))+'"'
                if self.r:
                    if v.isascii():
                        return 'String::from("'+v.translate(_RUST_ASCII_TABLE)+'")'
                    return 'String::from("'+''.join(_RUST_STR_ESC.get(c,('\\u{%x}'%ord(c)) if ord(c)<32 or ord(c)==127 else c) for c in v)+'")'
                return repr(v) if self.py else json.dumps(v,ensure_ascii=True)
        if k=='widen_i32':
            value=self.expr(e[1])
            if self.py:return value
            if self.r:return f'(({value}) as i64)'
            if self.c:return f'((int64_t)({value}))'
            return f'((long)({value}))'
        if k=='narrow_i32':
            return f'ck32({self.expr(e[1])})'
        if k=='var':return 'v_'+e[1]+('.clone()' if self.r and self.env[e[1]] in ('str','list','cli_namespace') else '')
        if k in ('call', 'library_op'):
            return self.call('f_' + e[1], e[2], self.argument_types.get(e[1]))
        if k == 'file_op':
            return e[1] + '(' + ', '.join(map(self.expr,e[2])) + ')'
        if k == 'portable_op':
            return self.call(*e[1:])
        if k=='intrinsic':
            _,name,ty,args=e
            if ty=='int32':
                if name=='abs_wrap':return 'abs_i32('+self.expr(args[0])+')'
                if name=='abs_ck':return 'ck_abs_i32('+self.expr(args[0])+')'
            if name in ('abs','sign'):
                return name+('_i32(' if ty=='int32' else '_i64(')+self.expr(args[0])+')'
            if name=='clamp':
                return ('clamp_i32(' if ty=='int32' else 'clamp_i64(')+', '.join(map(self.expr,args))+')'
            left,right=map(self.expr,args)
            if self.py:return ('min' if name=='min' else 'max')+'('+left+', '+right+')'
            if self.j:return 'Math.'+name+'('+left+', '+right+')'
            if self.cs:return 'Math.'+name.title()+'('+left+', '+right+')'
            return ('min' if name=='min' else 'max')+('_i32(' if ty=='int32' else '_i64(')+left+', '+right+')'
        if k=='conditional':
            condition,yes,no=map(self.expr,e[1:])
            if self.py:return '('+yes+' if '+condition+' else '+no+')'
            if self.r:return '(if '+condition+' { '+yes+' } else { '+no+' })'
            return '('+condition+' ? '+yes+' : '+no+')'
        if k=='list':
            a=', '.join(map(self.expr,e[1]));n=len(e[1]);return '['+a+']' if self.py else 'new long[]{'+a+'}' if self.class_target else 'Rc::new(RefCell::new(vec!['+a+']))' if self.r else 'make_list({'+a+'})' if self.t=='cpp' else ('make_arr((int64_t[]){'+a+'}, '+str(n)+')' if n else 'make_arr(NULL,0)')
        if k=='array_zeros':return 'zeros_i64('+self.expr(e[1])+')'
        if k in ('parse_i64','parse_python_i64'):return k+'('+self.expr(e[1])+')'
        if k == 'cli_argc':
            return {'rust': 'cli_argc()', 'java': '((long)cli_arguments.length + 1)',
                    'csharp': '(cli_arguments.LongLength + 1)'}.get(self.t, 'cli_count')
        if k in ('cli_arg', 'file_size', 'float_to_int'):
            return f'{k}({self.expr(e[1])})'
        if k == 'int_to_float':
            value = self.expr(e[1])
            return f'float({value})' if self.py else f'({value} as f64)' if self.r else f'((double)({value}))'
        if k == 'print_argument':
            return f'print_value_{e[1]}'
        if k=='array_copy':return 'array_copy('+', '.join(map(self.expr,e[1:]))+')'
        if k=='index':return 'idx('+self.expr(e[1])+', '+self.expr(e[2])+')'
        if k=='native_index':return 'nidx('+self.expr(e[1])+', '+self.expr(e[2])+')'
        if k=='length':return ('alen' if e[1]=='list' else 'slen')+'('+self.expr(e[2])+')'
        if k=='utf16_length':
            value=self.expr(e[1])
            if self.py:return '(len('+value+'.encode("utf-16-le", "surrogatepass")) // 2)'
            if self.j:return value+'.length()'
            if self.t=='csharp':return value+'.Length'
            return 'utf16len('+value+')'
        if k=='string_empty':
            value=self.expr(e[1])
            if self.py:return '(len('+value+') == 0)'
            if self.j:return value+'.isEmpty()'
            if self.t=='csharp':return '('+value+'.Length == 0)'
            if self.r:return value+'.is_empty()'
            return '(utf16len('+value+') == 0)'
        if k=='string_equals':
            left,right=map(self.expr,e[1:])
            if self.py:return '('+left+' == '+right+')'
            if self.j:return left+'.equals('+right+')'
            if self.t=='csharp':return '('+left+' == '+right+')'
            if self.r:return '('+left+' == '+right+')'
            return 'seq('+left+', '+right+')'
        if k=='string_replace':
            value,old,new=(self.expr(part) for part in e[1:])
            if self.py or self.j:return value+'.replace('+old+', '+new+')'
            if self.cs:return value+'.Replace('+old+', '+new+')'
            return 'str_replace('+value+', '+old+', '+new+')'
        if k in ('string_contains','string_starts_with','string_ends_with'):
            left,right=map(self.expr,e[1:])
            if self.py:
                return '('+right+' in '+left+')' if k=='string_contains' else left+('.startswith(' if k=='string_starts_with' else '.endswith(')+right+')'
            if self.j:
                method={'string_contains':'contains','string_starts_with':'startsWith','string_ends_with':'endsWith'}[k]
                return left+'.'+method+'('+right+')'
            if self.t=='csharp':
                if k=='string_contains':return '('+left+'.IndexOf('+right+', StringComparison.Ordinal) >= 0)'
                method={'string_starts_with':'StartsWith','string_ends_with':'EndsWith'}[k]
                return left+'.'+method+'('+right+', StringComparison.Ordinal)'
            if self.r:
                method={'string_contains':'contains','string_starts_with':'starts_with','string_ends_with':'ends_with'}[k]
                return left+'.'+method+'('+right+'.as_str())'
            return {'string_contains':'str_contains','string_starts_with':'str_starts_with','string_ends_with':'str_ends_with'}[k]+'('+left+', '+right+')'
        if k in ('string_index_of','string_last_index_of'):
            left,right=map(self.expr,e[1:])
            method='indexOf' if k=='string_index_of' else 'lastIndexOf'
            if self.j:return left+'.'+method+'('+right+')'
            if self.cs and k=='string_index_of':return left+'.IndexOf('+right+', StringComparison.Ordinal)'
            return ('str_index_of' if k=='string_index_of' else 'str_last_index_of')+'('+left+', '+right+')'
        if k=='text':return self.text(e[1], self.expr(e[2]))
        if k in ('unary','checked_unary'):
            _,op,t,a=e;a=self.expr(a)
            if op=='-' and t=='int':return 'neg('+a+')'
            if op=='-' and t=='int32':return ('ck_neg32(' if k=='checked_unary' else 'neg32(')+a+')'
            return '('+('not ' if self.py and op=='not' else '!' if op=='not' else '-')+a+')'
        if k=='checked_binary':
            _,op,t,a,b=e;a=self.expr(a);b=self.expr(b)
            fn={'+':'ck_add32','-':'ck_sub32','*':'ck_mul32','tdiv':'ck_tdiv32','tmod':'ck_tmod32'}[op]
            return f'{fn}({a}, {b})'
        if k=='binary':
            _,op,t,a,b=e;a=self.expr(a);b=self.expr(b)
            if t=='int32':
                fn={'+':'add32','-':'sub32','*':'mul32','//':'fldiv32','%':'flmod32','tdiv':'tdiv32','tmod':'tmod32'}.get(op)
                if fn:return f'{fn}({a}, {b})'
            fn={'+' :'add','-':'sub','*':'mul','//':'fldiv','%':'flmod','tdiv':'tdiv','tmod':'tmod'}.get(op) if t=='int' else 'float_div' if op=='float_div' else 'ieee_div' if t=='float' and op=='/' and self.py else 'cat' if t=='str' and op=='+' else 'seq' if t=='str' and op in ('==','!=') and not self.cs else None
            if fn:
                text=fn+'('+a+', '+b+')';return ('(not '+text+')' if self.py else '(!'+text+')') if t=='str' and op=='!=' else text
            op=op if self.py else {'and':'&&','or':'||'}.get(op,op);return '('+a+' '+op+' '+b+')'
        raise Unsupported('unknown expression in backend '+k)
    def stmts(self,body,d):
        p='    '*d;out=[]
        for n in body:
            k=n[0];end='' if self.py else ';'
            if k in ('break','continue'):out.append(p+k+end)
            elif k=='set':out.append(p+'v_'+n[1]+' = '+self.expr(n[3])+end)
            elif k in ('store','native_store'):
                helper='nstore' if k=='native_store' else 'store'
                index,value=map(self.expr,n[2:])
                indent=p if self.py else p+'    '
                declaration='' if self.py else 'let ' if self.r else self.typ('int')+' '
                if not self.py:out.append(p+'{')
                if k=='store':
                    out.append(indent+declaration+'store_operand = '+value+end)
                    value='store_operand'
                else:
                    out.append(indent+declaration+'store_operand = '+index+end)
                    index='store_operand'
                out.append(indent+helper+'('+self.expr(('var',n[1]))+', '+index+', '+value+')'+end)
                if not self.py:out.append(p+'}')
            elif k in ('portable_mutation','file_effect'):out.append(p+self.expr(n[1])+end)
            elif k=='array_copy':out.append(p+'array_copy('+', '.join(map(self.expr,n[1:]))+')'+end)
            elif k=='return':out.append(p+'return '+self.expr(n[2])+end)
            elif k=='return_void':out.append(p+'return'+end)
            elif k=='call_statement':out.append(p+self.expr(n[1])+end)
            elif k in ('cli_exit', 'cli_exit_message'):out.append(p+k+'('+self.expr(n[1])+')'+end)
            elif k == 'cli_finish':out.append(p+'cli_finish('+', '.join(map(self.expr,n[1:]))+')'+end)
            elif k=='print_many':out.extend(self.print_many(n[1],d))
            elif k in ('print','write'):
                t=n[1];e=self.expr(n[2]);newline=k=='print'
                if t=='bool':e=self.text(t,e)
                if self.py:text='print('+e+(', end="")' if not newline else ')')
                elif self.j:text='System.out.'+('println' if newline else 'print')+'('+e+')'
                elif self.cs:text='Console.'+('WriteLine' if newline else 'Write')+'('+e+')'
                elif self.r:text=('println' if newline else 'print')+'!("{}", '+e+')'
                elif t in ('int', 'int32'):
                    fmt = 'PRId32' if t == 'int32' else 'PRId64'
                    cast = 'int32_t' if t == 'int32' else 'int64_t'
                    text = f'printf("%" {fmt} ' + ('"\\n"' if newline else '""') + f', ({cast})({e}))'
                else:text=('puts('+e+')' if newline else 'fputs('+e+', stdout)')
                out.append(p+text+end)
            elif k in ('if','while'):
                e=self.expr(n[1]);e='truth('+e+')' if self.j and k=='while' else e
                out.append(p+k+' '+(e if self.py or self.r else '('+e+')')+(':' if self.py else ' {'));out+=self.stmts(n[2],d+1)
                if not self.py:out.append(p+'}')
                if k=='if' and n[3]:out.append(p+('else:' if self.py else 'else {'));out+=self.stmts(n[3],d+1);out+=[] if self.py else [p+'}']
            elif k=='do_while':
                e=self.expr(n[1])
                if self.py:
                    out.append(p+'while True:');out+=self.stmts(self.do_continue_body(n[2],n[1]),d+1);out.append(p+'    if not ('+e+'):');out.append(p+'        break')
                elif self.r:
                    out.append(p+'loop {');out+=self.stmts(self.do_continue_body(n[2],n[1]),d+1);out.append(p+'    if !('+e+') { break; }');out.append(p+'}')
                else:
                    out.append(p+'do {');out+=self.stmts(n[2],d+1);out.append(p+'} while ('+e+');')
        return out or ([p+'pass'] if self.py else [])

    def print_many(self, values, depth):
        indent = '    ' * depth
        if self.py:
            args = ', '.join(self.expr(value) for _, value in values)
            return [f'{indent}print({args})']
        if not values:
            return self.stmts([('print', 'str', ('literal', 'str', ''))], depth)
        lines = [indent + '{']
        writes = []
        for i, (ty, value) in enumerate(values):
            declaration = 'let' if self.r else self.typ(ty)
            lines.append(f'{indent}    {declaration} print_value_{i} = {self.expr(value)};')
            if i:
                writes.append(('write', 'str', ('literal', 'str', ' ')))
            writes.append(('write', ty, ('print_argument', i)))
        writes[-1] = ('print', *writes[-1][1:])
        return lines + self.stmts(writes, depth + 1) + [indent + '}']
    @staticmethod
    def do_continue_body(body,condition):
        out=[]
        for node in body:
            if node[0]=='continue':
                out.append(('if',condition,[('continue',)],[('break',)]))
            elif node[0]=='if':
                out.append(('if',node[1],RichEmit.do_continue_body(node[2],condition),RichEmit.do_continue_body(node[3],condition)))
            elif node[0] in ('while','do_while'):
                out.append(node)
            else:out.append(node)
        return out
    def sig(self,n,a,t):
        args=', '.join(('v_'+v if self.py else 'mut v_'+v+': '+self.typ(ty) if self.r else self.typ(ty)+' v_'+v) for v,ty in a)
        if self.py:return 'def f_'+n+'('+args+'): '
        if self.r:return 'fn f_'+n+'('+args+') -> '+self.typ(t)
        return ('private ' if self.cs else '')+'static '+self.typ(t)+' f_'+n+'('+(args or ('void' if self.c else ''))+')'
    def entry_signature(self):
        return {'python':'def main():', 'java':'public static void main(String[] args)',
                'csharp':'public static void Main(string[] args)', 'rust':'fn main()'}.get(self.t, 'int main(void)')
    def render(self,ir):
        lines=[PY_RUNTIME+PY_EXTRA if self.py else JAVA_RUNTIME+JAVA_EXTRA if self.j else CSHARP_RUNTIME+CSHARP_EXTRA if self.cs else RUST_RUNTIME+RUST_EXTRA if self.r else C_RUNTIME+C_EXTRA+(CPP_EXTRA if self.t=='cpp' else '')];d=1 if self.class_target else 0;p='    '*d
        cli_runtime = getattr(ir, 'cli_runtime', False)
        if cli_runtime:lines.append(CLI_RUNTIME[self.t])
        if getattr(ir, 'argparse_runtime', False):lines.extend((CLI_FINISH[self.t],self.unicode_tables()))
        if getattr(ir, 'float_conversion', False):lines.append(FLOAT_TO_INT[self.t])
        if getattr(ir, 'collection_runtime', False):lines.append(COLLECTION_RUNTIME[self.t])
        if getattr(ir,'file_runtime',False):lines.append(FILE_RUNTIME[self.t])
        self.argument_types = {name: tuple(ty for _, ty in args) for name, args, _, _ in ir.funcs}
        if self.c:lines.extend(self.sig(n,a,t)+';' for n,a,t,_ in ir.funcs)
        for n,a,t,b in ir.funcs+[(None,[],None,ir.main)]:
            if n is not None and n.startswith('10__um_stdlib_'):
                cache_key = (self.t, n, id(b))
                cached_lines = _LIB_EMIT_CACHE.get(cache_key)
                if cached_lines is not None:
                    lines.extend(cached_lines)
                    continue
                fn_lines = []
                self.env=ir.locals[n];sig=self.sig(n,a,t)
                fn_lines.append(p+sig+('' if self.py else ' {'))
                q=p+'    '
                if not self.py:
                    arg_names = {v for v, _ in a}
                    for v,ty in sorted(self.env.items()):
                        if v in arg_names or ty == 'void_value':continue
                        ty = {'optional_int': 'int', 'argv_view': 'int', 'cli_namespace': 'list'}.get(ty, ty)
                        init={'int':'0L','int32':'0','float':'0.0','bool':'false','str':'string.Empty','list':'Array.Empty<long>()'}[ty] if self.cs else {'int':'0','int32':'0','float':'0.0','bool':'false' if self.j or self.r else '0','str':'String::new()' if self.r else 'null' if self.j else 'NULL','list':'Rc::new(RefCell::new(Vec::new()))' if self.r else 'null' if self.j else '{0,NULL}'}[ty]
                        fn_lines.append(q+('let mut v_'+v+': '+self.typ(ty)+' = '+init if self.r else self.typ(ty)+' v_'+v+' = '+init)+';')
                self.argument_temporaries = []
                body = self.stmts(b, d + 1)
                fn_lines.extend(q + declaration for declaration in self.argument_temporaries)
                fn_lines.extend(body)
                if not self.py:fn_lines.append(p+'}')
                _LIB_EMIT_CACHE[cache_key] = fn_lines
                lines.extend(fn_lines)
                continue
            self.env=ir.locals[n or 'entry'];sig=self.sig(n,a,t) if n else self.entry_signature()
            if n is None and self.c and cli_runtime:sig='int main(int argc, char **argv)'
            lines.append(p+sig+('' if self.py else ' {'))
            q=p+'    '
            if self.c and n is None:lines.append(q+'atexit(cleanup);')
            if n is None and cli_runtime:
                if self.c:lines.extend((q+'cli_count = argc;', q+'cli_arguments = argv;'))
                elif self.class_target:lines.append(q+'cli_arguments = args;')
                if getattr(ir, 'argparse_runtime', False):
                    if self.c:
                        lines.append(q+'cli_use_unicode_argv();')
                    elif self.cs:
                        lines.append(q+'Console.OutputEncoding = new System.Text.UTF8Encoding(false);')
                    elif self.j:
                        for stream in ('Out', 'Err'):
                            lines.append(q+f'System.set{stream}(new java.io.PrintStream(System.{stream.lower()}, true, java.nio.charset.StandardCharsets.UTF_8));')
            if not self.py:
                for v,ty in sorted(self.env.items()):
                    if v in dict(a) or ty == 'void_value':continue
                    ty = {'optional_int': 'int', 'argv_view': 'int', 'cli_namespace': 'list'}.get(ty, ty)
                    init={'int':'0L','int32':'0','float':'0.0','bool':'false','str':'string.Empty','list':'Array.Empty<long>()'}[ty] if self.cs else {'int':'0','int32':'0','float':'0.0','bool':'false' if self.j or self.r else '0','str':'String::new()' if self.r else 'null' if self.j else 'NULL','list':'Rc::new(RefCell::new(Vec::new()))' if self.r else 'null' if self.j else '{0,NULL}'}[ty]
                    lines.append(q+('let mut v_'+v+': '+self.typ(ty)+' = '+init if self.r else self.typ(ty)+' v_'+v+' = '+init)+';')
            self.argument_temporaries = []
            body = self.stmts(b, d + 1)
            lines.extend(q + declaration for declaration in self.argument_temporaries)
            lines.extend(body)
            if self.c and n is None:lines.append(q+'return 0;')
            if not self.py:lines.append(p+'}')
        if self.class_target:lines.append('}')
        if self.py:lines.append('\nif __name__ == "__main__":\n    main()')
        return '\n'.join(lines)+'\n'
