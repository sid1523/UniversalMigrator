"""Parser for the portable Python source subset."""
import ast
import keyword
import math
import re
import symtable
import token as python_token

from universal_migrator.legacy.frontend import (
    Parser,
    Unsupported,
    decode_python_string,
    is_plain_python_string,
    lex_python,
    python_integer,
)
from universal_migrator.legacy.portable_argparse import bind as bind_argparse
from universal_migrator.legacy.portable_collections import METHOD_NAMES, STRING_TRIM
from universal_migrator.legacy.portable_inference import has_value_return
from universal_migrator.legacy.portable_library import MODULES as LIBRARY_MODULES
from universal_migrator.legacy.portable_library import SIGNATURES

TYPES={'int','float','bool','str','list'}
OPS={'or':(10,'or'),'and':(20,'and'),'==':(40,'=='),'!=':(40,'!='),'<':(40,'<'),'>':(40,'>'),'<=':(40,'<='),'>=':(40,'>='),'+':(60,'+'),'-':(60,'-'),'*':(70,'*'),'/':(70,'/'),'//':(70,'//'),'%':(70,'%'),'**':(85,'**')}
_IDENT_FULL_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_RESERVED_PY_NAMES = frozenset({'print', 'len', 'int', 'float', 'bool', 'str', 'list', '__name__'})
_BUILTIN_NAMES = frozenset(name for module, name in SIGNATURES if module == 'builtins')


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
    supported = _BUILTIN_NAMES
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


def simplify_parameter_checks(text):
    """Discharge leading type guards implied by the checked portable signature."""
    try:
        tree = ast.parse(text)
        scopes = [symtable.symtable(text, '<migration-input>', 'exec')]
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise Unsupported(f'invalid Python parameter guard: {exc}') from exc
    while scopes:
        scope = scopes.pop()
        for symbol in scope.get_symbols():
            if (symbol.get_name() in {'isinstance', 'int', 'str', 'bool', '__builtins__'}
                    and (symbol.is_assigned() or symbol.is_imported() or symbol.is_parameter())):
                return text
        scopes.extend(scope.get_children())
    changed = False
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.decorator_list:
            continue
        types = {a.arg: a.annotation.id for a in fn.args.args
                 if isinstance(a.annotation, ast.Name) and a.annotation.id in ('int', 'str', 'bool')}
        start = int(ast.get_docstring(fn) is not None)
        while len(fn.body) > start + 1:
            guard = fn.body[start]
            if not (isinstance(guard, ast.If) and not guard.orelse and len(guard.body) == 1
                    and isinstance(guard.body[0], ast.Raise)):
                break
            test = guard.test
            checks = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) else [test]
            for check in checks:
                match check:
                    case ast.UnaryOp(op=ast.Not(), operand=ast.Call(
                        func=ast.Name(id='isinstance'), args=[ast.Name(id=name), ast.Name(id=kind)], keywords=[]
                    )) if types.get(name) == kind:
                        continue
                break
            else:
                del fn.body[start]
                changed = True
                continue
            break
    return ast.unparse(tree) + '\n' if changed else text

def _owned_appends(text):
    """Only grow fresh function-local lists whose identity cannot escape."""
    tree = ast.parse(text)
    allowed = set()
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        parents = {child: node for node in ast.walk(fn) for child in ast.iter_child_nodes(node)}
        for call in ast.walk(fn):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr == 'append' and isinstance(call.func.value, ast.Name)):
                continue
            name = call.func.value.id
            if any(a.arg == name for a in fn.args.args):
                continue
            writes = []
            for ref, parent in parents.items():
                if not isinstance(ref, ast.Name) or ref.id != name:
                    continue
                if isinstance(ref.ctx, ast.Store):
                    if not (isinstance(parent, (ast.Assign, ast.AnnAssign))
                            and isinstance(parent.value, ast.List) and parent in fn.body):
                        break
                    writes.append(parent)
                elif isinstance(parent, ast.Return):
                    continue
                elif isinstance(parent, ast.Subscript) and parent.value is ref:
                    continue
                elif isinstance(parent, ast.Attribute) and parent.attr == 'append':
                    continue
                elif isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id == 'len':
                    continue
                else:
                    break
            else:
                if len(writes) == 1 and writes[0].lineno < call.lineno:
                    allowed.add((name, call.lineno))
    return allowed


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
        if 'isinstance' in text and 'raise' in text and type(self) is RichParser:
            text = simplify_parameter_checks(text)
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
        if 'argparse' in text and any(token.text == 'argparse' for token in self.tokens):
            text, self.argparse_bindings = bind_argparse(text, self.synthetic_prefix, program_name)
            if self.argparse_bindings:
                self.tokens = lex(text)
                self.library_requests = True
                self.runtime_imports['@argparse'] = 'argparse'
        self.owned_appends = _owned_appends(text) if 'append' in text and type(self) is RichParser else set()
    def name(self):
        n=self.peek()
        if not _IDENT_FULL_RE.fullmatch(n) or keyword.iskeyword(n) or n in _RESERVED_PY_NAMES or n in self.runtime_imports or n in self.runtime_functions or n in self.module_imports:self.err('unsupported identifier')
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
                self.library_requests |= member in STRING_TRIM or member == 'upper'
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
                                  (self.peek() == 'not' and self.tokens[self.i + 1].text == 'in')):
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
            from universal_migrator.legacy.portable_regex import compile_fullmatch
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
            if self.peek() == 'append' and (n, self.tokens[self.i].line) in self.owned_appends:
                self.pop()
                self.need('(')
                value = self.expr()
                self.need(')')
                self.end()
                return ('set', n, None, ('portable_array', 'list_appended', (('var', n), value)))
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
