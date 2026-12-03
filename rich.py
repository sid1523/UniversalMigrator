"""Typed Python subset with an original parser, IR, and native emitters."""
import ast, keyword, re, math, json
import token as python_token
import symtable
from functools import lru_cache
from frontend import (
    Parser, Unsupported, decode_python_string, is_plain_python_string, lex_python, python_integer,
)
from backend import C_RUNTIME, CSHARP_RUNTIME, JAVA_RUNTIME, RUST_RUNTIME, PY_RUNTIME, Emit
from python_runtime import CLI_RUNTIME, CLI_FINISH, FLOAT_TO_INT
from portable_argparse import bind as bind_argparse, decimal_digits, INTEGER_LIMIT_TEXT, nonprintable_ranges
from portable_cli_algorithms import SOURCE as CLI_LIBRARY_SOURCE
from portable_files import RUNTIMES as FILE_RUNTIME
from portable_library import MODULE as LIBRARY_MODULE, MODULES as LIBRARY_MODULES, SOURCE as LIBRARY_SOURCE, resolve as resolve_library
from portable_collections import (METHOD_NAMES, STRING_TRIM, resolve_method, ARRAY_VALUES, ARRAY_MUTATIONS,
                                  RUNTIMES as COLLECTION_RUNTIME)
from portable_library import SIGNATURES
from portable_inference import has_value_return, resolve_signatures

# Scalar types and homogeneous integer lists. Lists support fixed-size updates in the entry point.
TYPES={'int','float','bool','str','list'}
OPS={'or':(10,'or'),'and':(20,'and'),'==':(40,'=='),'!=':(40,'!='),'<':(40,'<'),'>':(40,'>'),'<=':(40,'<='),'>=':(40,'>='),'+':(60,'+'),'-':(60,'-'),'*':(70,'*'),'/':(70,'/'),'//':(70,'//'),'%':(70,'%'),'**':(85,'**')}


def falls_through(body):
    if not body:
        return True
    last = body[-1]
    if last[0] == 'if':
        return falls_through(last[2]) or falls_through(last[3])
    return last[0] not in ('break', 'continue', 'return')


def always_returns(body):
    if not body:
        return False
    last = body[-1]
    return last[0] == 'return' or (
        last[0] == 'if' and always_returns(last[2]) and always_returns(last[3])
    )


def has_declaration(body):
    for node in body:
        if node[0] == 'decl':
            return True
        if node[0] == 'if' and (has_declaration(node[2]) or has_declaration(node[3])):
            return True
        if node[0] in ('while', 'do_while') and has_declaration(node[2]):
            return True
    return False


def with_loop_update(body, update):
    """Insert a for-loop update before this loop's continues and fallthrough."""
    if update is None:
        return body

    def before_continue(statements):
        out = []
        for node in statements:
            if node[0] == 'continue':
                out.extend((update, node))
            elif node[0] == 'if':
                out.append(('if', node[1], before_continue(node[2]), before_continue(node[3])))
            else:
                out.append(node)
        return out

    body = before_continue(body)
    if falls_through(body):
        body.append(update)
    return body


def native_array_update(name, index, op, value, index_temp, previous_temp):
    position = ('var', index_temp)
    return [('decl', index_temp, 'int', index),
            ('decl', previous_temp, 'int', ('native_index', ('var', name), position)),
            ('native_store', name, position, ('binary', op, ('var', previous_temp), value))]


def _native_array_loop(array, array_name, index_name, body, *, setup=()):
    index = ('var', index_name)
    length = ('length', 'list', ('var', array_name))
    update = ('set', index_name, None, ('binary', '+', index, ('literal', 'int', 1)))
    return [('decl', array_name, 'list', array), *setup,
            ('decl', index_name, 'int', ('literal', 'int', 0)),
            ('while', ('binary', '<', index, length), with_loop_update(body, update))]


def native_array_foreach(array, array_name, index_name, item_name, body):
    item = ('native_index', ('var', array_name), ('var', index_name))
    return _native_array_loop(array, array_name, index_name, [('decl', item_name, 'int', item), *body])


def native_array_fill(array, value, temporary):
    array_name = temporary('fill_array')
    value_name = temporary('fill_value')
    index_name = temporary('fill_index')
    store = ('native_store', array_name, ('var', index_name), ('var', value_name))
    return _native_array_loop(array, array_name, index_name, [store], setup=[('decl', value_name, 'int', value)])


def native_array_copy(args, temporary):
    names = [temporary('copy_arg') for _ in args]
    declarations = [('decl', name, None, value) for name, value in zip(names, args)]
    return declarations + [('array_copy', *(('var', name) for name in names))]


def lowercase_boolean(value):
    return ('conditional', value, ('literal', 'str', 'true'), ('literal', 'str', 'false'))


def lex(text):
    return lex_python(text)


def unshadowed_builtins(text, tokens):
    """Only claim a builtin when no supported scope can rebind its name."""
    supported = {name for module, name in SIGNATURES if module == 'builtins'}
    candidates = {token.text for token, following in zip(tokens, tokens[1:])
                  if following.text == '(' and token.text in supported}
    if not candidates:
        return candidates
    try:
        scopes = [symtable.symtable(text, '<migration-input>', 'exec')]
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise Unsupported(f'cannot establish Python builtin binding: {exc}') from exc
    while scopes:
        scope = scopes.pop()
        for symbol in scope.get_symbols():
            if symbol.is_assigned() or symbol.is_imported() or symbol.is_parameter():
                if symbol.get_name() == '__builtins__':
                    return set()
                candidates.discard(symbol.get_name())
        scopes.extend(scope.get_children())
    return candidates

def string(s):
    out=[];i=1;esc={'n':'\n','r':'\r','t':'\t','\\':'\\','"':'"',"'":"'"}
    while i<len(s)-1:
        c=s[i];i+=1
        if c=='\\':
            if i>=len(s)-1 or s[i] not in esc:raise Unsupported('unsupported string escape')
            c=esc[s[i]];i+=1
        if c=='\0' or 0xD800<=ord(c)<=0xDFFF:raise Unsupported('NUL/surrogate not supported')
        out.append(c)
    return ''.join(out)

class RichParser(Parser):
    def __init__(self,text, *, program_name='main.py'):
        self.tokens=lex(text);self.i=0;self.lang='python';self.py=True;self.funcs=[];self.main=[];self.guarded_main=None;self.imports={};self.cmain=False
        self.runtime_imports = {}
        self.runtime_functions = {}
        self.module_imports = {}
        self.unaliased_modules = set()
        self.module_dependencies = set()
        self.library_requests = False
        self.builtins = unshadowed_builtins(text, self.tokens)
        self.file_handles = set()
        self.seen_names = set()
        self.uses_file_context = False
        self.uses_csv_read = False
        self.range_counter = 0
        self.range_identifier = False
        self.synthetic_prefix = '__um_python_'
        reserved = {token.text.removeprefix(self.synthetic_prefix).partition('_')[0]
                    for token in self.tokens if token.text.startswith(self.synthetic_prefix)}
        if reserved:
            index = next(i for i in range(len(reserved) + 1) if str(i) not in reserved)
            self.synthetic_prefix += f'{index}_'
        self.argparse_bindings = {}
        if any(token.text == 'argparse' for token in self.tokens):
            text, self.argparse_bindings = bind_argparse(text, self.synthetic_prefix, program_name)
            if self.argparse_bindings:
                self.tokens = lex(text)
                self.library_requests = True
                self.runtime_imports['@argparse'] = 'argparse'
    def name(self):
        n=self.peek()
        if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',n) or keyword.iskeyword(n) or n in {'print','len','int','float','bool','str','list','__name__'} or n in self.runtime_imports or n in self.runtime_functions or n in self.module_imports:self.err('unsupported identifier')
        self.seen_names.add(n)
        if n == 'range':
            self.range_identifier = True
        return self.pop()
    def typ(self):
        t=self.pop()
        if t not in TYPES:self.err('unsupported type')
        if t=='list':self.need('[');self.need('int');self.need(']')
        return t
    def expr(self,minimum=0):
        x=self.pop()
        if x in ('-','not'):
            if x=='-' and python_integer(self.tokens[self.i])==1<<63:self.pop();left=('literal','int',-(1<<63))
            else:left=('unary',x,self.expr(35 if x=='not' else 80))
        elif x=='(' :left=self.expr();self.need(')')
        elif x=='[':
            vals=[]
            if not self.take(']'):
                vals.append(self.expr())
                while self.take(','):
                    if self.peek()==']':break
                    vals.append(self.expr())
                self.need(']')
            left=('list',tuple(vals))
        elif x in ('True','False'):left=('literal','bool',x=='True')
        elif x == 'list':
            # A typed one-record CSV idiom; not arbitrary iterator execution.
            for tok in ('(', 'map', '(', 'int', ',', 'next', '('): self.need(tok)
            alias=self.pop()
            if self.runtime_imports.get(alias)=='csv':
                self.need('.'); self.need('reader')
            elif self.runtime_functions.get(alias)!=('csv','reader'):
                self.err('expected imported csv.reader')
            self.need('('); self.need('['); text=self.expr()
            self.need(']'); self.need(')'); self.need(')'); self.need(')'); self.need(')')
            self.uses_csv_read=True;self.library_requests=True
            left=('csv_int_read',text)
        elif x == 'int':
            self.need('(')
            left = ('int_conversion', self.expr())
            self.need(')')
        elif x in self.argparse_bindings:
            kind, data = self.argparse_bindings[x]
            self.need('(')
            args = self.args()
            left = (kind,) if kind == 'cli_view' else (kind, args[0], data)
        elif x in self.runtime_imports:
            self.need('.')
            if self.runtime_imports[x] == 'sys':
                self.need('argv')
                left = ('cli_argv',)
            elif self.runtime_imports[x] == 'os':
                for part in ('path', '.', 'getsize', '('):
                    self.need(part)
                left = ('file_size', self.expr())
                self.need(')')
            else:
                module = self.runtime_imports[x]
                member = self.pop()
                if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*",member): self.err("invalid runtime member")
                self.need('(')
                args = tuple(self.args())
                left = self.library_expression(module, member, args)
        elif x in self.module_imports:
            left = ('call', *self.imported_call(x))
        elif x in self.runtime_functions:
            self.need('(')
            left = self.library_expression(*self.runtime_functions[x], tuple(self.args()))
        elif x in self.builtins and self.take('('):
            left = self.library_expression('builtins', x, tuple(self.args()))
        elif (literal := self.python_literal(self.tokens[self.i - 1])) is not None:
            left=literal
        else:
            self.i-=1;n=self.pop() if x=='len' else self.name()
            left=('call',n,tuple(self.args())) if self.take('(') else ('var',n)
        compared=left[0] == 'regex_fullmatch'
        while True:
            if self.peek()=='[' and minimum<=90:
                self.pop()
                idx = None if self.peek() == ':' else self.expr()
                if self.take(':'):
                    stop = None if self.peek() == ']' else self.expr()
                    self.need(']')
                    left = ('portable_slice', left, idx, stop)
                else:
                    self.need(']');left=('index',left,idx)
                continue
            if self.peek() == '.' and minimum <= 90:
                self.pop(); member = self.pop()
                if member not in METHOD_NAMES: self.err('unsupported portable method')
                self.need('('); left = ('portable_method', left, member, tuple(self.args()))
                self.library_requests |= member in STRING_TRIM
                continue
            if minimum <= 40 and self.take('is'):
                if compared or left[0] != 'var':
                    self.err('None identity requires a local variable')
                negate = self.take('not')
                self.need('None')
                left = ('none_test', left[1], negate)
                compared = True
                continue
            if minimum <= 40 and (self.peek() == 'in' or
                                  self.peek() == 'not' and self.tokens[self.i + 1].text == 'in'):
                if compared:
                    self.err('chained comparison unsupported')
                negate = self.take('not')
                self.need('in')
                left = ('membership', left, self.expr(41), negate)
                compared = True
                self.library_requests = True
                continue
            if self.peek() not in OPS:break
            prec,op=OPS[self.peek()]
            if prec<minimum:break
            if prec==40 and compared:self.err('chained comparison unsupported')
            compared|=prec==40;self.pop();left=('binary',op,left,self.expr(prec if op=='**' else prec+1))
            self.library_requests |= op in ('+', '*')
        return self.python_conditional(left, minimum)

    def import_identifier(self):
        part = self.peek()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', part) or keyword.iskeyword(part):
            self.err('invalid import identifier')
        return self.pop()

    def imported_call(self, module_alias):
        self.need('.')
        path = []
        while True:
            path.append(self.import_identifier())
            if not self.take('.'):
                break
        module = self.module_imports[module_alias].get(tuple(path[:-1]))
        if module is None:
            self.err('call requires an explicitly imported module path')
        self.need('(')
        identity = ''.join(f'{len(part)}_{part}_' for part in (module_alias, *path[:-1]))
        alias = f'{self.synthetic_prefix}import_{identity}{path[-1]}'
        self.imports[alias] = module, path[-1]
        return alias, tuple(self.args())

    def library_expression(self, module, member, args):
        self.library_requests = True
        if module == 're' and member == 'fullmatch':
            if len(args) != 2 or args[0][:2] != ('literal', 'str'):
                self.err('re.fullmatch requires a literal pattern and one text argument')
            self.need('is'); self.need('not'); self.need('None')
            from portable_regex import compile_fullmatch
            alphabet, classes, rows, accepting, width = compile_fullmatch(args[0][2])
            ints = lambda items: ('list', tuple(('literal', 'int', v) for v in items))
            left = ('regex_fullmatch', (args[1], ('literal','str',alphabet), ints(classes), ints(rows), ints(accepting), ('literal','int',width)))
        elif module == 'json' and member == 'loads':
            left = ('json_load', args)
        else:
            left = ('library_call', module, member, args)
        return left

    def python_conditional(self, value, minimum):
        if minimum <= 5 and self.take('if'):
            condition = self.expr(6)
            self.need('else')
            return ('conditional', condition, value, self.expr(5))
        return value

    def python_assignment(self, name, annotation):
        op = self.peek()
        if annotation is None and op in ('+=', '-=', '*=', '/=', '//=', '%='):
            self.pop()
            value = ('binary', op[:-1], ('var', name), self.expr())
        else:
            self.need('=')
            value = ('none',) if self.take('None') else self.expr()
        self.end()
        return ('set', name, annotation, value)
    def stmt(self):
        x=self.peek()
        if x == 'with':
            return self.file_context()
        if x in ('break','continue'):
            self.pop();self.end();return (x,)
        if x=='if':
            self.pop();return self.if_stmt()
        if x=='while':
            self.pop();c=self.expr();return ('while',c,self.block())
        if self.take('for'):
            name = self.name()
            for token in ('in', 'range', '('):
                self.need(token)
            args = self.args()
            if not 1 <= len(args) <= 3: self.err('range requires one to three arguments')
            lit = lambda n: ('literal', 'int', n)
            var = lambda n: ('var', n)
            bin = lambda op,a,b: ('binary',op,a,b)
            start, stop = (lit(0), args[0]) if len(args)==1 else args[:2]
            step = args[2] if len(args)==3 else lit(1)
            counter = self.range_counter
            self.range_counter += 1
            if len(args)<3:
                cursor,bound=(f'{self.synthetic_prefix}range_{counter}_{part}' for part in ('cursor','bound'))
                current=var(cursor)
                return ('range_unit',[('set',cursor,'int',start),('set',bound,'int',stop),('while',bin('<',current,var(bound)),[('set',name,None,current),('set',cursor,'int',bin('+',current,lit(1))),*self.block()])])
            cursor, bound, stride, checked = (f'{self.synthetic_prefix}range_{counter}_{part}' for part in ('cursor','bound','stride','checked'))
            current, end, delta = var(cursor), var(bound), var(stride)
            positive = bin('>',delta,lit(0))
            next_value = ('conditional', positive,
                ('conditional',bin('>',current,bin('-',lit(9223372036854775807),delta)),end,bin('+',current,delta)),
                ('conditional',bin('<',current,bin('-',lit(-9223372036854775808),delta)),end,bin('+',current,delta)))
            return ('range_unit', [
                ('set', cursor, 'int', start), ('set', bound, 'int', stop), ('set', stride,'int',step),
                ('set', checked, 'int', ('range_check',delta)),
                ('while', ('conditional',positive,bin('<',current,end),bin('>',current,end)),
                 [('set', name, None, current), ('set',cursor,'int',next_value), *self.block()]),
            ])
        if self.take('return'):
            if self.peek() == '<nl>' or self.take('None'):
                self.end()
                return ('return_void',)
            v=self.expr();self.end();return ('return',v)
        if self.take('pass'):self.end();return ('pass',)
        if self.take('print'):return self.print_stmt()
        if self.runtime_imports.get(x) == 'sys':
            self.pop()
            for part in ('.', 'exit', '('):
                self.need(part)
            value = self.expr()
            self.need(')')
            self.end()
            return ('cli_exit', value)
        if x in self.module_imports:
            self.pop()
            call = self.imported_call(x)
            self.end()
            return ('call_statement', *call)
        n=self.name()
        if self.take('.'):
            method = self.pop()
            if method not in ('sort', 'reverse'): self.err('unsupported portable mutation')
            self.need('(');self.need(')');self.end()
            return ('portable_mutation', 'list_'+method, (('var',n),))
        if self.take('('):
            arguments = tuple(self.args())
            self.end()
            return ('call_statement', n, arguments)
        if self.take('['):
            i=self.expr();self.need(']');self.need('=');v=self.expr();self.end();return ('store',n,i,v)
        return self.python_assignment(n, self.typ() if self.take(':') else None)

    def file_context(self):
        # Deliberately accept a single full-file read or write. No open handle
        # escapes, arbitrary body effects, custom encodings or partial reads.
        for token in ('with','open','('): self.need(token)
        self.uses_file_context = True
        path = self.expr(); self.need(',')
        mode = self.expr()
        if mode[:2] != ('literal','str') or mode[2] not in ('r','w','a'):
            self.err('file context requires literal r, w or a mode')
        mode = mode[2]
        self.need(','); self.need('encoding'); self.need('=')
        if self.expr() != ('literal','str','utf-8'):
            self.err('file context requires encoding="utf-8"')
        universal = True
        if self.take(',') and self.peek() != ')':
            self.need('newline'); self.need('=')
            if self.take('None'):
                universal = True
            else:
                newline = self.expr()
                if newline not in (('literal','str',''),('literal','str','\n')):
                    self.err('unsupported newline policy')
                universal = False
            self.take(',')
        if mode != 'r' and universal:
            self.err('file writing requires explicit newline="" or newline="\n"')
        self.need(')'); self.need('as')
        before = self.seen_names.copy()
        handle = self.name(); self.seen_names = before
        if handle == 'open': self.err('file handle cannot shadow open')
        self.file_handles.add(handle)
        self.need(':'); self.end(); self.need('<indent>')
        name = None
        if self.peek() != handle and self.runtime_imports.get(self.peek()) != 'csv':
            name = self.name(); self.need('=')
        if mode == 'r':
            if name is None: self.err('read must assign the entire text')
            for token in (handle,'.','read','(',')'): self.need(token)
            value = ('file_read', path, ('literal','bool',universal))
        else:
            if self.runtime_imports.get(self.peek()) == 'csv':
                self.pop()
                for token in ('.','writer','(',handle,')','.','writerow','('): self.need(token)
                row = self.expr(); self.need(')')
                def literal_int(e):
                    return e[:2] == ('literal','int') or (e[:2] == ('unary','-') and e[2][:2] == ('literal','int'))
                if row[0] != 'var' and not (row[0] == 'list' and all(literal_int(e) for e in row[1])):
                    self.err('CSV row must be an already evaluated integer list or literal integer list')
                self.library_requests = True
                text = ('csv_row', row)
            else:
                for token in (handle,'.','write','('): self.need(token)
                text = self.expr(); self.need(')')
                if text[0] not in ('literal','var'):
                    self.err('file write requires an already evaluated text value')
            value = ('file_write',path,text,('literal','bool',mode=='a'))
        self.end(); self.need('<dedent>')
        return ('set',name,None,value) if name is not None else ('file_effect',value)

    def print_stmt(self):
        self.need('(')
        values = []
        if not self.take(')'):
            values.append(self.expr())
            while self.take(',') and self.peek() != ')':
                if self.peek() == ',':
                    self.need(')')
                values.append(self.expr())
            self.need(')')
        self.end()
        if len(values) == 1:
            return ('print', values[0])
        return ('print_many', tuple(values))

    @staticmethod
    def python_text(value, token):
        if '\x00' in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise Unsupported(f'line {token.line}:{token.col}: NUL/surrogate not supported')
        return ('literal', 'str', value)

    def python_interpolation(self, token):
        location = f'line {token.line}:{token.col}'
        try:
            tree = ast.parse(token.text, mode='eval').body
        except SyntaxError as error:
            raise Unsupported(f'{location}: invalid Python interpolation') from error
        for part in tree.values:
            if isinstance(part, ast.Constant):
                yield self.python_text(part.value, token)
                continue
            if part.format_spec is not None or part.conversion != -1:
                raise Unsupported(f'{location}: interpolation format and conversion are unsupported')
            expression = ast.get_source_segment(token.text, part.value)
            if expression is None:
                raise Unsupported(f'{location}: unsupported interpolated expression')
            saved = self.tokens, self.i
            try:
                self.tokens, self.i = lex('(' + expression + '\n)'), 0
                value = self.expr()
                self.end()
                self.need('<eof>')
            finally:
                self.tokens, self.i = saved
            yield ('text', value)

    def python_literal(self, token):
        if token.kind == python_token.NUMBER:
            number = python_integer(token)
            if number is not None:
                if number >= 1 << 63:
                    raise Unsupported(f'line {token.line}:{token.col}: integer outside supported domain')
                return 'literal', 'int', number
            try:
                number = float(token.text)
            except ValueError as error:
                raise Unsupported(f'line {token.line}:{token.col}: unsupported Python number literal') from error
            if not math.isfinite(number):
                raise Unsupported(f'line {token.line}:{token.col}: non-finite float literal')
            return 'literal', 'float', number
        if token.kind != python_token.STRING:
            return None
        value = ('literal', 'str', '')
        while True:
            if is_plain_python_string(token):
                parts = (self.python_text(decode_python_string(token), token),)
            elif re.match(r"(?i)(?:f|fr|rf)['\"]", token.text):
                parts = self.python_interpolation(token)
            else:
                raise Unsupported(f'line {token.line}:{token.col}: unsupported Python text or bytes literal')
            for part in parts:
                if value[0] == part[0] == 'literal':
                    value = ('literal', 'str', value[2] + part[2])
                else:
                    value = ('binary', '+', value, part)
            if self.tokens[self.i].kind != python_token.STRING:
                return value
            token = self.tokens[self.i]
            self.pop()

    def import_from(self):
        prefix = ''
        while self.peek() in ('.', '...'):
            prefix += self.pop()
        path = []
        if self.peek() != 'import':
            path.append(self.name())
            while self.take('.'):
                path.append(self.name())
        if not prefix and not path:
            self.err('expected import module')
        module = prefix + '.'.join(path)
        self.need('import')
        parenthesized = self.take('(')
        names = []
        while True:
            name = self.name()
            alias = self.name() if self.take('as') else name
            names.append((name, alias))
            if not self.take(',') or (parenthesized and self.peek() == ')'):
                break
        if parenthesized:
            self.need(')')
        self.end()
        if module == '__future__':
            if self.imports or names != [('annotations', 'annotations')]:
                self.err('unsupported future import or placement')
            return
        for name, alias in names:
            if alias in self.imports or alias in self.runtime_imports or alias in self.runtime_functions or alias in self.module_imports:
                self.err('duplicate import alias')
            if module in LIBRARY_MODULES:
                if (module, name) not in SIGNATURES and (module, name) not in {('json','loads'), ('re','fullmatch'), ('csv','reader')}:
                    self.err('unsupported portable library import')
                self.runtime_functions[alias] = (module, name)
                self.runtime_imports['@'+module] = module
            else:
                self.imports[alias] = (module, name)

    def program(self):
        self.discard_docstring()
        while self.peek()!='<eof>':
            if self.take('from'):
                if self.funcs or self.main:self.err('imports must precede code')
                self.import_from()
            elif self.take('def'):
                if self.main:self.err('functions must precede entry statements')
                n=self.name();self.need('(');a=[]
                if not self.take(')'):
                    while True:
                        p=self.name();a.append((p,self.typ() if self.take(':') else None))
                        if not self.take(',') or self.peek()==')':break
                    self.need(')')
                annotated = self.take('->')
                t = ('void' if self.take('None') else self.typ()) if annotated else None
                body = self.block(docstring=True)
                if not annotated and not has_value_return(body):
                    t = 'void'
                self.funcs.append((n,a,t,body))
            elif (guard := self.entry_guard()) is not None:
                self.guarded_main = guard
            elif self.peek()=='@':
                self.err('decorators require a supported runtime mapping')
            elif self.peek()=='import':
                if self.funcs or self.main:
                    self.err('imports must precede code')
                self.pop()
                while True:
                    parts = [self.import_identifier()]
                    while self.take('.'):
                        parts.append(self.import_identifier())
                    module='.'.join(parts)
                    explicit_alias = self.take('as')
                    alias = self.name() if explicit_alias else parts[0]
                    path = () if explicit_alias else tuple(parts[1:])
                    if len(parts) > 1 and parts[0] in LIBRARY_MODULES | {'sys', 'os'}:
                        self.err('unsupported dotted standard-library import')
                    if (alias in self.imports or alias in self.runtime_imports or alias in self.runtime_functions
                            or (alias in self.module_imports and (explicit_alias or alias not in self.unaliased_modules
                                                                  or path in self.module_imports[alias]))):
                        self.err('duplicate import alias')
                    if module in ('sys','os') or module in LIBRARY_MODULES:
                        self.runtime_imports[alias]=module
                    else:
                        if not explicit_alias:
                            self.unaliased_modules.add(alias)
                        self.module_imports.setdefault(alias, {})[path] = module
                        self.module_dependencies.add(module)
                    if not self.take(','):
                        break
                self.end()
            else:
                self.main.append(self.stmt())
        if self.uses_file_context and ('open' in self.seen_names or self.file_handles & self.seen_names):
            self.err('file context requires unshadowed open and non-escaping file handles')
        if self.uses_csv_read and {'map','next'} & self.seen_names: self.err('CSV reading requires unshadowed map and next')
        if self.range_counter and self.range_identifier:
            self.err('range loops require an unshadowed built-in range')
        return self

@lru_cache(maxsize=2)
def _parsed_library(source):
    # TypedIR reads parser results and creates fresh typed nodes for each build.
    # Only the bundled library uses this cache. User modules are never retained.
    return RichParser(source).program()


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
        self.names = self.maps[LIBRARY_MODULE]
        self.source_lang = program.lang
        self.synthetic_prefix = program.synthetic_prefix
        self.library_internal = True
        declarations = {self.names[f[0]]: f for f in program.funcs}

        def references(node):
            if isinstance(node, (tuple, list)):
                if node and node[0] in ('library_op', 'call') and node[1] in declarations:
                    yield node[1]
                for child in node:
                    yield from references(child)

        needed = set(references(self.main))
        for _, _, _, body in self.funcs:
            needed.update(references(body))
        pending = sorted(needed, reverse=True)
        compiled = {}
        while pending:
            name = pending.pop()
            typed = self.type_function(LIBRARY_MODULE, declarations[name])
            compiled[name] = typed
            for dependency in references(typed[3]):
                if dependency not in needed:
                    needed.add(dependency)
                    pending.append(dependency)
        self.library_internal = False
        return [compiled[name] for name in declarations if name in compiled]
    @staticmethod
    def q(mod, n):
        if '.' in mod:
            qualified = ''.join(f'{len(part)}_{part}' for part in mod.split('.'))
            return f'p{len(qualified)}_{qualified}_{n}'
        return f'{len(mod)}_{mod}_{n}'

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
                          lit('bool', data.eager_ambiguity),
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
            required = ('str','bool') if k == 'file_read' else ('str','str','bool')
            if tuple(t for t,_ in typed) != required: raise Unsupported('file context requires Unicode text')
            self.file_runtime = True
            return ('str' if k == 'file_read' else 'int'), ('file_op', 'file_read_utf8' if k == 'file_read' else 'file_write_utf8', tuple(v for _,v in typed))
        if k == 'regex_fullmatch':
            typed = [self.expr(a, env) for a in e[1]]
            if tuple(t for t,_ in typed) != ('str','str','list','list','list','int'):
                raise Unsupported('re.fullmatch requires text')
            return 'bool', ('library_op', self.q(LIBRARY_MODULE, 'regex_match'), tuple(v for _,v in typed))
        if k == 'library_call':
            _, module, member, operands = e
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
            typed = [self.expr(arg, env) for arg in e[3]]
            if e[2] in STRING_TRIM:
                if receiver != 'str' or tuple(t for t, _ in typed) not in ((), ('str',)):
                    raise Unsupported('text trimming accepts zero or one string argument')
                method = e[2]
                chars = typed[0][1] if typed else ('literal', 'str', '')
                return 'str', ('library_op', self.q(LIBRARY_MODULE, 'trim_text'),
                               (value, chars, ('literal', 'bool', not typed),
                                ('literal', 'bool', method != 'rstrip'),
                                ('literal', 'bool', method != 'lstrip')))
            helper, result = resolve_method(receiver, e[2], tuple(t for t, _ in typed))
            self.collection_runtime = True
            return result, ('portable_op', helper, (value, *(v for _, v in typed)),
                            (receiver, *(t for t, _ in typed)))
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
                if ret_type not in (None, 'void'):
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

C_TEXT_INT=r'''
static const char *text_i64(int64_t value) {
    char buffer[21];
    int length=snprintf(buffer,sizeof(buffer),"%" PRId64,value);
    if(length<0 || (size_t)length>=sizeof(buffer)) trap();
    return cat(buffer, "");
}
static const char *text_i32(int32_t value) {
    char buffer[12];
    int length=snprintf(buffer,sizeof(buffer),"%" PRId32,value);
    if(length<0 || (size_t)length>=sizeof(buffer)) trap();
    return cat(buffer, "");
}
'''
C_EXTRA=r'''
#include <string.h>
#include <stddef.h>
typedef struct Mem { void *p; struct Mem *next; } Mem;
static Mem *mem_head;
static void cleanup(void) { while(mem_head) { Mem *n=mem_head->next; free(mem_head->p); free(mem_head); mem_head=n; } }
static void *alloc(size_t n) { void *p=malloc(n?n:1); Mem *m=(Mem*)malloc(sizeof(Mem)); if(!p || !m) trap(); m->p=p; m->next=mem_head; mem_head=m; return p; }
typedef struct { int64_t n; int64_t *p; } Arr;
static Arr make_arr(const int64_t *p,int64_t n) { Arr a; a.n=n; int64_t *q=(int64_t*)alloc((size_t)n*sizeof(int64_t)); if(n) memcpy(q,p,(size_t)n*sizeof(int64_t)); a.p=q; return a; }
static Arr zeros_i64(int64_t n) { if(n<0 || (uint64_t)n>SIZE_MAX/sizeof(int64_t)) trap(); Arr a; a.n=n; a.p=(int64_t*)alloc((size_t)n*sizeof(int64_t)); for(int64_t i=0;i<n;i++) a.p[i]=0; return a; }
static int64_t parse_i64(const char *s) { const unsigned char *p=(const unsigned char*)s; int negative=0; if(*p=='+' || *p=='-') { negative=*p=='-'; ++p; } if(!*p) trap(); uint64_t limit=negative?(uint64_t)INT64_MAX+1u:(uint64_t)INT64_MAX,value=0; for(;*p;++p) { if(*p<'0' || *p>'9') trap(); uint64_t digit=(uint64_t)(*p-'0'); if(value>(limit-digit)/10u) trap(); value=value*10u+digit; } if(negative) return value==limit?INT64_MIN:-(int64_t)value; return (int64_t)value; }
static int py_int_space(unsigned char c) { return c==' ' || (c>=9 && c<=13); }
static int64_t parse_python_i64(const char *s) {
    const unsigned char *p=(const unsigned char*)s;
    while(py_int_space(*p)) ++p;
    size_t n=strlen((const char*)p);
    while(n && py_int_space(p[n-1])) --n;
    char *clean=(char*)malloc(n+1); if(!clean) trap(); size_t j=0;
    for(size_t i=0;i<n;++i) {
        if(p[i]=='_') {
            if(i==0 || i+1==n || p[i-1]<'0' || p[i-1]>'9' || p[i+1]<'0' || p[i+1]>'9') trap();
        } else clean[j++]=(char)p[i];
    }
    clean[j]=0; int64_t value=parse_i64(clean); free(clean); return value;
}
static void array_copy(Arr s,int64_t si,Arr d,int64_t di,int64_t n) { if(si<0 || di<0 || n<0 || si>s.n-n || di>d.n-n) trap(); if(s.p==d.p) memmove(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); else memcpy(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); }
static int64_t idx(Arr a,int64_t i) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); return a.p[i]; }
static int64_t nidx(Arr a,int64_t i) { if(i<0 || i>=a.n) trap(); return a.p[i]; }
static void store(Arr a,int64_t i,int64_t v) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static void nstore(Arr a,int64_t i,int64_t v) { if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static int64_t alen(Arr a) { return a.n; }
static int64_t slen(const char *s) { int64_t n=0; while(*s) { if(((unsigned char)*s & 0xc0)!=0x80) ++n; ++s; } return n; }
static int64_t utf16len_n(const char *s,size_t bytes) {
    int64_t n=0; size_t i=0;
    while(i<bytes) {
        unsigned char c=(unsigned char)s[i];
        if(c<0x80) { ++n; ++i; }
        else if(c>=0xc2 && c<=0xdf) {
            if(bytes-i<2) trap();
            unsigned char c1=(unsigned char)s[i+1];
            if((c1&0xc0)!=0x80) trap();
            ++n; i+=2;
        } else if(c>=0xe0 && c<=0xef) {
            if(bytes-i<3) trap();
            unsigned char c1=(unsigned char)s[i+1], c2=(unsigned char)s[i+2];
            if((c1&0xc0)!=0x80 || (c2&0xc0)!=0x80) trap();
            if((c==0xe0 && c1<0xa0) || (c==0xed && c1>=0xa0)) trap();
            ++n; i+=3;
        } else if(c>=0xf0 && c<=0xf4) {
            if(bytes-i<4) trap();
            unsigned char c1=(unsigned char)s[i+1], c2=(unsigned char)s[i+2], c3=(unsigned char)s[i+3];
            if((c1&0xc0)!=0x80 || (c2&0xc0)!=0x80 || (c3&0xc0)!=0x80) trap();
            if((c==0xf0 && c1<0x90) || (c==0xf4 && c1>=0x90)) trap();
            n+=2; i+=4;
        } else trap();
    }
    return n;
}
static int64_t utf16len(const char *s) { return utf16len_n(s, strlen(s)); }
static const char *cat(const char *a,const char *b) { size_t x=strlen(a),y=strlen(b); if(y==SIZE_MAX || x>SIZE_MAX-y-1) trap(); char *s=(char*)alloc(x+y+1); memcpy(s,a,x); memcpy(s+x,b,y+1); return s; }
static int seq(const char *a,const char *b) { return strcmp(a,b)==0; }
static int str_contains(const char *a,const char *b) { return strstr(a,b)!=NULL; }
static int str_starts_with(const char *a,const char *b) { size_t n=strlen(b); return strlen(a)>=n && memcmp(a,b,n)==0; }
static int str_ends_with(const char *a,const char *b) { size_t x=strlen(a),n=strlen(b); return x>=n && memcmp(a+x-n,b,n)==0; }
static const char *str_replace(const char *s,const char *old,const char *replacement) {
    size_t oldn=strlen(old),newn=strlen(replacement),count=0,inputn=strlen(s);
    if(!oldn) trap();
    const char *p=s;
    while((p=strstr(p,old))!=NULL) { ++count; p+=oldn; }
    if(newn>oldn && count>(SIZE_MAX-inputn)/(newn-oldn)) trap();
    size_t outputn=newn>=oldn?inputn+count*(newn-oldn):inputn-count*(oldn-newn);
    if(outputn==SIZE_MAX) trap();
    char *out=(char*)alloc(outputn+1);const char *read=s;char *write=out;
    while((p=strstr(read,old))!=NULL) { size_t prefix=(size_t)(p-read);memcpy(write,read,prefix);write+=prefix;memcpy(write,replacement,newn);write+=newn;read=p+oldn; }
    size_t tail=strlen(read);memcpy(write,read,tail+1);return out;
}
static int64_t str_index_of(const char *a,const char *b) { const char *p=strstr(a,b); return p?utf16len_n(a,(size_t)(p-a)):-1; }
static int64_t str_last_index_of(const char *a,const char *b) { if(!*b) return utf16len(a); const char *p=a,*found=NULL; while((p=strstr(p,b))!=NULL) { found=p; ++p; } return found?utf16len_n(a,(size_t)(found-a)):-1; }
static int64_t min_i64(int64_t a,int64_t b) { return a<b?a:b; }
static int64_t max_i64(int64_t a,int64_t b) { return a>b?a:b; }
static int64_t abs_i64(int64_t a) { if(a==INT64_MIN) trap(); return a<0?-a:a; }
static int64_t sign_i64(int64_t a) { return (a>0)-(a<0); }
static int64_t clamp_i64(int64_t v,int64_t lo,int64_t hi) { if(lo>hi) trap(); return v<lo?lo:v>hi?hi:v; }
static int32_t add32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a+(uint32_t)b); }
static int32_t sub32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a-(uint32_t)b); }
static int32_t mul32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a*(uint32_t)b); }
static int32_t neg32(int32_t a) { return (int32_t)(0u-(uint32_t)a); }
static int32_t tdiv32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return INT32_MIN; return a/b; }
static int32_t tmod32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return 0; return a%b; }
static int32_t fldiv32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return INT32_MIN; int32_t q=a/b,r=a%b; return q-(r!=0 && ((r<0)!=(b<0))); }
static int32_t flmod32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return 0; int32_t r=a%b; return (r!=0 && ((r<0)!=(b<0))) ? r+b : r; }
static int32_t ck32(int64_t v) { if(v<INT32_MIN || v>INT32_MAX) trap(); return (int32_t)v; }
static int32_t ck_add32(int32_t a,int32_t b) { return ck32((int64_t)a+(int64_t)b); }
static int32_t ck_sub32(int32_t a,int32_t b) { return ck32((int64_t)a-(int64_t)b); }
static int32_t ck_mul32(int32_t a,int32_t b) { return ck32((int64_t)a*(int64_t)b); }
static int32_t ck_neg32(int32_t a) { return ck32(-(int64_t)a); }
static int32_t ck_tdiv32(int32_t a,int32_t b) { if(!b || (a==INT32_MIN && b==-1)) trap(); return a/b; }
static int32_t ck_tmod32(int32_t a,int32_t b) { if(!b || (a==INT32_MIN && b==-1)) trap(); return a%b; }
static int32_t min_i32(int32_t a,int32_t b) { return a<b?a:b; }
static int32_t max_i32(int32_t a,int32_t b) { return a>b?a:b; }
static int32_t abs_i32(int32_t a) { return a<0?neg32(a):a; }
static int32_t ck_abs_i32(int32_t a) { if(a==INT32_MIN) trap(); return a<0?-a:a; }
static int32_t sign_i32(int32_t a) { return (a>0)-(a<0); }
static int32_t clamp_i32(int32_t v,int32_t lo,int32_t hi) { if(lo>hi) trap(); return v<lo?lo:v>hi?hi:v; }
static double float_div(double a,double b) { if(b==0.0) trap(); return a/b; }
'''+C_TEXT_INT
CPP_EXTRA=r'''
#include <initializer_list>
static Arr make_list(std::initializer_list<int64_t> a) { return make_arr(a.begin(),(int64_t)a.size()); }
'''
CSHARP_EXTRA='''    private static long[] zeros_i64(long n) { if (n < 0 || n > int.MaxValue) throw new OverflowException("invalid array length"); return new long[(int)n]; }
    private static long parse_i64(string s) {
        int i = s.Length > 0 && (s[0] == '+' || s[0] == '-') ? 1 : 0;
        if (i == s.Length) throw new FormatException();
        for (; i < s.Length; i++) if (s[i] < '0' || s[i] > '9') throw new FormatException();
        return long.Parse(s, System.Globalization.NumberStyles.AllowLeadingSign, System.Globalization.CultureInfo.InvariantCulture);
    }
    private static long parse_python_i64(string s) {
        s = s.Trim(' ', (char)9, (char)10, (char)11, (char)12, (char)13);
        for (int i=0; i<s.Length; ++i)
            if (s[i]=='_' && (i==0 || i+1==s.Length || s[i-1]<'0' || s[i-1]>'9' || s[i+1]<'0' || s[i+1]>'9')) throw new FormatException();
        return parse_i64(s.Replace("_", ""));
    }
    private static void array_copy(long[] s, long si, long[] d, long di, long n) {
        if (si < 0 || di < 0 || n < 0 || si > s.LongLength - n || di > d.LongLength - n) throw new IndexOutOfRangeException();
        Array.Copy(s, (int)si, d, (int)di, (int)n);
    }
    private static long alen(long[] a) => a.LongLength;
    private static long idx(long[] a, long i) => nidx(a, i < 0 ? i + a.LongLength : i);
    private static void store(long[] a, long i, long v) => nstore(a, i < 0 ? i + a.LongLength : i, v);
    private static long nidx(long[] a, long i) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); return a[(int)i]; }
    private static void nstore(long[] a, long i, long v) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); a[(int)i] = v; }
    private static int add32(int a, int b) => unchecked(a + b);
    private static int sub32(int a, int b) => unchecked(a - b);
    private static int mul32(int a, int b) => unchecked(a * b);
    private static int neg32(int a) => unchecked(-a);
    private static int tdiv32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return int.MinValue; return a / b; }
    private static int tmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return 0; return a % b; }
    private static int fldiv32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return int.MinValue; int q = a / b, r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? q - 1 : q; }
    private static int flmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return 0; int r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? r + b : r; }
    private static int ck32(long a) => checked((int)a);
    private static int ck_add32(int a, int b) => checked(a + b);
    private static int ck_sub32(int a, int b) => checked(a - b);
    private static int ck_mul32(int a, int b) => checked(a * b);
    private static int ck_neg32(int a) => checked(-a);
    private static int ck_tdiv32(int a, int b) => checked(a / b);
    private static int ck_tmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) throw new OverflowException(); return a % b; }
    private static int abs_i32(int a) => a == int.MinValue ? int.MinValue : Math.Abs(a);
    private static int ck_abs_i32(int a) => Math.Abs(a);
    private static int sign_i32(int a) => Math.Sign(a);
    private static int clamp_i32(int v, int lo, int hi) { if (lo > hi) throw new ArgumentException("minimum exceeds maximum"); return Math.Max(lo, Math.Min(v, hi)); }
'''
JAVA_EXTRA='''    static long idx(long[] a,long i) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void store(long[] a,long i,long v) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long nidx(long[] a,long i) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void nstore(long[] a,long i,long v) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long alen(long[] a) { return a.length; }
    static long[] zeros_i64(long n) { if(n<0 || n>Integer.MAX_VALUE) throw new NegativeArraySizeException(); return new long[(int)n]; }
    static long parse_i64(String s) { if(s.isEmpty()) throw new NumberFormatException(); int i=(s.charAt(0)=='+' || s.charAt(0)=='-')?1:0; if(i==s.length()) throw new NumberFormatException(); for(;i<s.length();i++) if(s.charAt(i)<'0' || s.charAt(i)>'9') throw new NumberFormatException(); return Long.parseLong(s); }
    static long parse_python_i64(String s) {
        int a=0,b=s.length();
        while(a<b && (s.charAt(a)==' ' || (s.charAt(a)>=9 && s.charAt(a)<=13))) ++a;
        while(b>a && (s.charAt(b-1)==' ' || (s.charAt(b-1)>=9 && s.charAt(b-1)<=13))) --b;
        s=s.substring(a,b);
        for(int i=0;i<s.length();++i)
            if(s.charAt(i)=='_' && (i==0 || i+1==s.length() || s.charAt(i-1)<'0' || s.charAt(i-1)>'9' || s.charAt(i+1)<'0' || s.charAt(i+1)>'9')) throw new NumberFormatException();
        return parse_i64(s.replace("_",""));
    }
    static void array_copy(long[] s,long si,long[] d,long di,long n) { if(si<0 || di<0 || n<0 || si>s.length-n || di>d.length-n) throw new IndexOutOfBoundsException(); System.arraycopy(s,(int)si,d,(int)di,(int)n); }
    static long slen(String s) { return s.codePointCount(0,s.length()); }
    static String cat(String a,String b) { return a+b; }
    static boolean seq(String a,String b) { return a.equals(b); }
    static long abs_i64(long a) { if(a==Long.MIN_VALUE) throw new ArithmeticException("integer overflow"); return Math.abs(a); }
    static long sign_i64(long a) { return Long.signum(a); }
    static long clamp_i64(long v,long lo,long hi) { if(lo>hi) throw new IllegalArgumentException("minimum exceeds maximum"); return Math.max(lo,Math.min(v,hi)); }
    static int add32(int a,int b) { return a+b; }
    static int sub32(int a,int b) { return a-b; }
    static int mul32(int a,int b) { return a*b; }
    static int neg32(int a) { return -a; }
    static int tdiv32(int a,int b) { return a/b; }
    static int tmod32(int a,int b) { return a%b; }
    static int fldiv32(int a,int b) { return Math.floorDiv(a,b); }
    static int flmod32(int a,int b) { return Math.floorMod(a,b); }
    static int ck32(long a) { return Math.toIntExact(a); }
    static int ck_add32(int a,int b) { return Math.addExact(a,b); }
    static int ck_sub32(int a,int b) { return Math.subtractExact(a,b); }
    static int ck_mul32(int a,int b) { return Math.multiplyExact(a,b); }
    static int ck_neg32(int a) { return Math.negateExact(a); }
    static int ck_tdiv32(int a,int b) { if(a==Integer.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return a/b; }
    static int ck_tmod32(int a,int b) { if(b==0) throw new ArithmeticException("/ by zero"); if(a==Integer.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return a%b; }
    static int abs_i32(int a) { return Math.abs(a); }
    static int ck_abs_i32(int a) { if(a==Integer.MIN_VALUE) throw new ArithmeticException("overflow"); return Math.abs(a); }
    static int sign_i32(int a) { return Integer.signum(a); }
    static int clamp_i32(int v,int lo,int hi) { if(lo>hi) throw new IllegalArgumentException("minimum exceeds maximum"); return Math.max(lo,Math.min(v,hi)); }
    static double float_div(double a,double b) { if(b==0.0) throw new ArithmeticException(); return a/b; }
'''
RUST_EXTRA='''use std::rc::Rc;
use std::cell::RefCell;
type Arr = Rc<RefCell<Vec<i64>>>;
fn idx(a:Arr,mut i:i64)->i64 { let a=a.borrow(); let n=a.len() as i64; if i<0 {i+=n;} assert!(i>=0 && i<n); a[i as usize] }
fn nidx(a:Arr,i:i64)->i64 { let a=a.borrow(); let n=a.len() as i64; assert!(i>=0 && i<n); a[i as usize] }
fn store(a:Arr,mut i:i64,v:i64) { let mut a=a.borrow_mut(); let n=a.len() as i64; if i<0 {i+=n;} assert!(i>=0 && i<n); a[i as usize]=v; }
fn nstore(a:Arr,i:i64,v:i64) { let mut a=a.borrow_mut(); let n=a.len() as i64; assert!(i>=0 && i<n); a[i as usize]=v; }
fn zeros_i64(n:i64)->Arr { assert!(n>=0); Rc::new(RefCell::new(vec![0;n as usize])) }
fn parse_i64(s:String)->i64 { let bytes=s.as_bytes();let start=if bytes.first()==Some(&b'+') || bytes.first()==Some(&b'-') {1} else {0};assert!(start<bytes.len() && bytes[start..].iter().all(|b|b.is_ascii_digit()));s.parse::<i64>().expect("signed integer outside i64 domain") }
fn parse_python_i64(s:String)->i64 {
    let bytes=s.trim_matches(|c:char| c==' ' || (c as u32>=9 && c as u32<=13)).as_bytes();
    let mut clean=String::with_capacity(bytes.len());
    for (i,&b) in bytes.iter().enumerate() {
        if b==b'_' { assert!(i>0 && i+1<bytes.len() && bytes[i-1].is_ascii_digit() && bytes[i+1].is_ascii_digit()); }
        else { assert!(b.is_ascii()); clean.push(b as char); }
    }
    parse_i64(clean)
}
fn array_copy(s:Arr,si:i64,d:Arr,di:i64,n:i64) { let values={let source=s.borrow();let len=source.len() as i64;assert!(si>=0 && n>=0 && si<=len-n);source[si as usize..(si+n) as usize].to_vec()};let mut target=d.borrow_mut();let len=target.len() as i64;assert!(di>=0 && di<=len-n);target[di as usize..(di+n) as usize].copy_from_slice(&values); }
fn alen(a:Arr)->i64 {a.borrow().len() as i64}
fn slen(s:String)->i64 {s.chars().count() as i64}
fn utf16len(s:String)->i64 {s.encode_utf16().count() as i64}
fn cat(mut a:String,b:String)->String {a.push_str(&b);a}
fn seq(a:String,b:String)->bool {a==b}
fn str_contains(a:String,b:String)->bool {a.contains(b.as_str())}
fn str_starts_with(a:String,b:String)->bool {a.starts_with(b.as_str())}
fn str_ends_with(a:String,b:String)->bool {a.ends_with(b.as_str())}
fn str_replace(a:String,old:String,new:String)->String {a.replace(old.as_str(),new.as_str())}
fn str_index_of(a:String,b:String)->i64 {a.find(b.as_str()).map(|i|a[..i].encode_utf16().count() as i64).unwrap_or(-1)}
fn str_last_index_of(a:String,b:String)->i64 {a.rfind(b.as_str()).map(|i|a[..i].encode_utf16().count() as i64).unwrap_or(-1)}
fn min_i64(a:i64,b:i64)->i64 {a.min(b)}
fn max_i64(a:i64,b:i64)->i64 {a.max(b)}
fn abs_i64(a:i64)->i64 {a.checked_abs().expect("integer overflow")}
fn sign_i64(a:i64)->i64 {a.signum()}
fn clamp_i64(v:i64,lo:i64,hi:i64)->i64 {assert!(lo<=hi);v.clamp(lo,hi)}
fn add32(a:i32,b:i32)->i32 {a.wrapping_add(b)}
fn sub32(a:i32,b:i32)->i32 {a.wrapping_sub(b)}
fn mul32(a:i32,b:i32)->i32 {a.wrapping_mul(b)}
fn neg32(a:i32)->i32 {a.wrapping_neg()}
fn tdiv32(a:i32,b:i32)->i32 {a.wrapping_div(b)}
fn tmod32(a:i32,b:i32)->i32 {a.wrapping_rem(b)}
fn fldiv32(a:i32,b:i32)->i32 {assert!(b!=0);if a==i32::MIN && b==-1 {return i32::MIN;} let q=a/b;let r=a%b;q-if r!=0 && ((r<0)!=(b<0)) {1} else {0}}
fn flmod32(a:i32,b:i32)->i32 {assert!(b!=0);if a==i32::MIN && b==-1 {return 0;} let r=a%b;if r!=0 && ((r<0)!=(b<0)) {r+b} else {r}}
fn ck32(a:i64)->i32 {assert!(a>=i32::MIN as i64 && a<=i32::MAX as i64,"signed 32-bit overflow");a as i32}
fn ck_add32(a:i32,b:i32)->i32 {a.checked_add(b).expect("overflow")}
fn ck_sub32(a:i32,b:i32)->i32 {a.checked_sub(b).expect("overflow")}
fn ck_mul32(a:i32,b:i32)->i32 {a.checked_mul(b).expect("overflow")}
fn ck_neg32(a:i32)->i32 {a.checked_neg().expect("overflow")}
fn ck_tdiv32(a:i32,b:i32)->i32 {a.checked_div(b).expect("integer domain error")}
fn ck_tmod32(a:i32,b:i32)->i32 {a.checked_rem(b).expect("integer domain error")}
fn min_i32(a:i32,b:i32)->i32 {a.min(b)}
fn max_i32(a:i32,b:i32)->i32 {a.max(b)}
fn abs_i32(a:i32)->i32 {a.wrapping_abs()}
fn ck_abs_i32(a:i32)->i32 {a.checked_abs().expect("integer overflow")}
fn sign_i32(a:i32)->i32 {a.signum()}
fn clamp_i32(v:i32,lo:i32,hi:i32)->i32 {assert!(lo<=hi);v.clamp(lo,hi)}
fn float_div(a:f64,b:f64)->f64 {assert!(b!=0.0);a/b}
'''
PY_EXTRA='''def idx(a,i): return a[i]
def store(a,i,v): a[i]=v
def nidx(a,i):
    if i<0 or i>=len(a): raise IndexError('array index out of range')
    return a[i]
def nstore(a,i,v):
    if i<0 or i>=len(a): raise IndexError('array index out of range')
    a[i]=v
def zeros_i64(n):
    if n<0: raise ValueError('negative array length')
    return [0]*n
def parse_i64(s):
    start=1 if s.startswith(('+','-')) else 0
    if start==len(s) or any(c<'0' or c>'9' for c in s[start:]): raise ValueError('invalid signed decimal')
    digits=s[start:].lstrip('0')
    if len(digits)>19: raise OverflowError('signed 64-bit overflow')
    value=int(digits or '0')
    return ck(-value if s[0]=='-' else value)
def parse_python_i64(s):
    import re
    s=s.strip(' '+''.join(map(chr,range(9,14))))
    if not re.fullmatch('[+-]?[0-9](?:_?[0-9])*',s): raise ValueError('invalid signed decimal')
    return parse_i64(s.replace('_',''))
def array_copy(source,source_index,target,target_index,count):
    if source_index<0 or target_index<0 or count<0 or source_index>len(source)-count or target_index>len(target)-count:
        raise IndexError('array copy range out of bounds')
    target[target_index:target_index+count]=source[source_index:source_index+count]
def alen(a): return len(a)
def slen(a): return len(a)
def cat(a,b): return a+b
def seq(a,b): return a==b
def str_contains(a,b): return b in a
def str_starts_with(a,b): return a.startswith(b)
def str_ends_with(a,b): return a.endswith(b)
def str_replace(a,old,new): return a.replace(old,new)
def str_index_of(a,b):
    index=a.find(b)
    return -1 if index<0 else len(a[:index].encode('utf-16-le','surrogatepass'))//2
def str_last_index_of(a,b):
    index=a.rfind(b)
    return -1 if index<0 else len(a[:index].encode('utf-16-le','surrogatepass'))//2
def abs_i64(a):
    if a == -(1<<63): raise OverflowError('signed 64-bit overflow')
    return abs(a)
def sign_i64(a): return (a>0)-(a<0)
def clamp_i64(v,lo,hi):
    if lo>hi: raise ValueError('minimum exceeds maximum')
    return max(lo,min(v,hi))
def wrap32(x):
    return ((x+0x80000000)&0xffffffff)-0x80000000
def ck32(x):
    if not -(1<<31)<=x<(1<<31): raise OverflowError('signed 32-bit overflow')
    return x
def add32(a,b): return wrap32(a+b)
def sub32(a,b): return wrap32(a-b)
def mul32(a,b): return wrap32(a*b)
def neg32(a): return wrap32(-a)
def tdiv32(a,b):
    q=abs(a)//abs(b)
    return wrap32(-q if (a<0)!=(b<0) else q)
def tmod32(a,b):
    q=abs(a)//abs(b)
    return wrap32(a-(-q if (a<0)!=(b<0) else q)*b)
def fldiv32(a,b): return wrap32(a//b)
def flmod32(a,b): return wrap32(a%b)
def ck_add32(a,b): return ck32(a+b)
def ck_sub32(a,b): return ck32(a-b)
def ck_mul32(a,b): return ck32(a*b)
def ck_neg32(a): return ck32(-a)
def ck_tdiv32(a,b):
    q=abs(a)//abs(b)
    return ck32(-q if (a<0)!=(b<0) else q)
def ck_tmod32(a,b):
    if a==-(1<<31) and b==-1: raise OverflowError('signed 32-bit overflow')
    q=abs(a)//abs(b)
    return ck32(a-(-q if (a<0)!=(b<0) else q)*b)
def abs_i32(a): return wrap32(abs(a))
def ck_abs_i32(a): return ck32(abs(a))
def sign_i32(a): return (a>0)-(a<0)
def clamp_i32(v,lo,hi):
    if lo>hi: raise ValueError('minimum exceeds maximum')
    return max(lo,min(v,hi))
def float_div(a,b): return a/b
def ieee_div(a,b):
    if b!=0.0: return a/b
    from math import copysign, isnan
    if a==0.0 or isnan(a): return float('nan')
    return copysign(float('inf'),copysign(1.0,a)*copysign(1.0,b))
'''
class RichEmit:
    def __init__(self,target):
        self.t=target;self.py=target=='python';self.j=target=='java';self.r=target=='rust';self.c=target in ('c','cpp');self.cs=target=='csharp';self.legacy=Emit(target)
        self.class_target = self.j or self.cs
        self.argument_types = {}
    def typ(self,t):
        t = {'argv_view': 'int', 'cli_namespace': 'list'}.get(t, t)
        if t == 'void':
            return '()' if self.r else 'void'
        if self.cs:return {'int':'long','int32':'int','float':'double','bool':'bool','str':'string','list':'long[]'}[t]
        return {'int':('int','long','i64','int64_t'),'int32':('int','int','i32','int32_t'),'float':('float','double','f64','double'),'bool':('bool','boolean','bool','int'),'str':('str','String','String','const char *'),'list':('list[int]','long[]','Arr','Arr')}[t][0 if self.py else 1 if self.j else 2 if self.r else 3]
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
                if self.c:return '"'+''.join('\\%03o'%b for b in v.encode('utf8'))+'"'
                if self.r:return 'String::from("'+''.join({'\n':'\\n','\r':'\\r','\t':'\\t','\\':'\\\\','"':'\\"'}.get(c,('\\u{%x}'%ord(c)) if ord(c)<32 or ord(c)==127 else c) for c in v)+'")'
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
                        lines.append(q+'Console.OutputEncoding = System.Text.Encoding.UTF8;')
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

def translate_modules(sources,entry,target,*,optimize_ir=True):
    if entry not in sources:raise Unsupported('entry module missing')
    if any(not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',n) for n in sources):raise Unsupported('invalid module name')
    programs={}
    for n,s in sorted(sources.items()):
        try:programs[n]=RichParser(s, program_name=n+'.py').program()
        except Unsupported as e:raise Unsupported(f"module {n}: {e}") from e
    if any(set(program.runtime_imports.values()) & programs.keys() for program in programs.values()):
        raise Unsupported('project module shadows a mapped runtime module')
    # Reject cycles: Python import execution depends on initialization order.
    seen=set();visiting=set()
    def visit(n):
        if n in visiting:raise Unsupported('cyclic imports unsupported')
        if n in seen:return
        if n not in programs:raise Unsupported('unresolved module import '+n)
        visiting.add(n)
        for m in sorted(getattr(programs[n],'module_dependencies',())):visit(m)
        for m,_ in programs[n].imports.values():visit(m)
        visiting.remove(n);seen.add(n)
    visit(entry)
    if seen!=set(programs):raise Unsupported('unreachable module(s) in explicit project')
    ir=TypedIR(programs,entry)
    if optimize_ir:
        from optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)
