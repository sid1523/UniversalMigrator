"""Typed Python subset with an original parser, IR, and native emitters."""
import ast, keyword, re, math, json
import token as python_token
from frontend import (
    Parser, Unsupported, decode_python_string, is_plain_python_string, lex_python, python_integer,
)
from backend import C_RUNTIME, CSHARP_RUNTIME, JAVA_RUNTIME, RUST_RUNTIME, PY_RUNTIME, Emit

# Scalar types and homogeneous integer lists. Lists support fixed-size updates in the entry point.
TYPES={'int','float','bool','str','list'}
OPS={'or':(10,'or'),'and':(20,'and'),'==':(40,'=='),'!=':(40,'!='),'<':(40,'<'),'>':(40,'>'),'<=':(40,'<='),'>=':(40,'>='),'+':(60,'+'),'-':(60,'-'),'*':(70,'*'),'/':(70,'/'),'//':(70,'//'),'%':(70,'%')}


def falls_through(body):
    if not body:
        return True
    last = body[-1]
    if last[0] == 'if':
        return falls_through(last[2]) or falls_through(last[3])
    return last[0] not in ('break', 'continue', 'return')


def native_array_update(name, index, op, value, index_temp, previous_temp):
    position = ('var', index_temp)
    return [('decl', index_temp, 'int', index),
            ('decl', previous_temp, 'int', ('native_index', ('var', name), position)),
            ('native_store', name, position, ('binary', op, ('var', previous_temp), value))]


def lowercase_boolean(value):
    return ('conditional', value, ('literal', 'str', 'true'), ('literal', 'str', 'false'))


def lex(text):
    return lex_python(text)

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
    def __init__(self,text):
        self.tokens=lex(text);self.i=0;self.lang='python';self.py=True;self.funcs=[];self.main=[];self.guarded_main=None;self.imports={};self.cmain=False
    def name(self):
        n=self.peek()
        if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',n) or keyword.iskeyword(n) or n in {'print','len','int','float','bool','str','list','__name__'}:self.err('unsupported identifier')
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
        elif (literal := self.python_literal(self.tokens[self.i - 1])) is not None:
            left=literal
        else:
            self.i-=1;n=self.pop() if x=='len' else self.name()
            left=('call',n,tuple(self.args())) if self.take('(') else ('var',n)
        compared=False
        while True:
            if self.peek()=='[' and minimum<=90:
                self.pop();idx=self.expr();self.need(']');left=('index',left,idx);continue
            if self.peek() not in OPS:break
            prec,op=OPS[self.peek()]
            if prec<minimum:break
            if prec==40 and compared:self.err('chained comparison unsupported')
            compared|=prec==40;self.pop();left=('binary',op,left,self.expr(prec+1))
        return self.python_conditional(left, minimum)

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
            value = self.expr()
        self.end()
        return ('set', name, annotation, value)
    def stmt(self):
        x=self.peek()
        if x in ('break','continue'):
            self.pop();self.end();return (x,)
        if x=='if':
            self.pop();return self.if_stmt()
        if x=='while':
            self.pop();c=self.expr();return ('while',c,self.block())
        if self.take('return'):v=self.expr();self.end();return ('return',v)
        if self.take('pass'):self.end();return ('pass',)
        if self.take('print'):return self.print_stmt()
        n=self.name()
        if self.take('['):
            i=self.expr();self.need(']');self.need('=');v=self.expr();self.end();return ('store',n,i,v)
        return self.python_assignment(n, self.typ() if self.take(':') else None)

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
            if alias in self.imports:
                self.err('duplicate import alias')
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
                        p=self.name();self.need(':');a.append((p,self.typ()))
                        if not self.take(',') or self.peek()==')':break
                    self.need(')')
                self.need('->');t=self.typ();self.funcs.append((n,a,t,self.block(docstring=True)))
            elif (guard := self.entry_guard()) is not None:
                self.guarded_main = guard
            elif self.peek()=='@':
                self.err('decorators require a supported runtime mapping')
            elif self.peek()=='import':
                self.err('module imports require a supported project binding')
            else:
                self.main.append(self.stmt())
        return self

class TypedIR:
    def __init__(self,programs,entry):
        self.sigs={};self.funcs=[];self.locals={};self.maps={};self.loop_depth=0
        for mod,p in sorted(programs.items()):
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
        for mod,p in sorted(programs.items()):
            self.names=self.maps[mod];self.source_lang=p.lang
            if mod!=entry and p.main:raise Unsupported('imported module has top-level side effects')
            for n,a,t,b in p.funcs:
                if len(dict(a))!=len(a) or set(dict(a))&self.names.keys():raise Unsupported('duplicate/shadowing parameter')
                self.declared=dict(a);bb,_,ret=self.block(b,dict(a),t)
                if not ret:raise Unsupported('missing return '+n)
                q=self.q(mod,n);self.locals[q]=self.declared.copy();self.funcs.append((q,a,t,bb))
        self.names = self.maps[entry]
        entry_program = programs[entry]
        self.source_lang = entry_program.lang
        self.declared = {}
        body = [*entry_program.main, *(getattr(entry_program, 'guarded_main', None) or ())]
        self.main, _, _ = self.block(body, {}, None)
        self.locals['entry'] = self.declared.copy()
    @staticmethod
    def q(mod, n):
        if '.' in mod:
            qualified = ''.join(f'{len(part)}_{part}' for part in mod.split('.'))
            return f'p{len(qualified)}_{qualified}_{n}'
        return f'{len(mod)}_{mod}_{n}'
    def expr(self,e,env):
        k=e[0]
        if k=='literal':return e[1],e
        if k=='var':
            if e[1] not in env:raise Unsupported('uninitialized variable '+e[1])
            return env[e[1]],e
        if k=='list':
            vals=[self.expr(x,env) for x in e[1]]
            if any(t!='int' for t,_ in vals):raise Unsupported('only integer lists supported')
            return 'list',('list',tuple(v for _,v in vals))
        if k=='array_zeros':
            t,size=self.expr(e[1],env)
            if t!='int':raise Unsupported('array length must be an integer')
            return 'list',('array_zeros',size)
        if k=='parse_i64':
            t,value=self.expr(e[1],env)
            if t!='str':raise Unsupported('signed integer parsing requires a string')
            return 'int',('parse_i64',value)
        if k=='index':
            t,a=self.expr(e[1],env);u,b=self.expr(e[2],env)
            if (t,u)!=('list','int'):raise Unsupported('only integer list indexing supported')
            return 'int',('index',a,b)
        if k=='native_index':
            t,a=self.expr(e[1],env);u,b=self.expr(e[2],env)
            if (t,u)!=('list','int'):raise Unsupported('array indexing requires an integer array and index')
            return 'int',('native_index',a,b)
        if k=='array_length':
            t,value=self.expr(e[1],env)
            if t!='list':raise Unsupported('array length requires an integer array')
            return 'int',('length','list',value)
        if k=='member_length':
            t,value=self.expr(e[1],env)
            if t=='str':return 'int',('utf16_length',value)
            if t=='list':return 'int',('length','list',value)
            raise Unsupported('Length requires a string or integer array')
        if k=='utf16_length':
            t,value=self.expr(e[1],env)
            if t!='str':raise Unsupported('UTF-16 length requires a string')
            return 'int',('utf16_length',value)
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
            return 'int',(k,a,b)
        if k=='call':
            vals=[self.expr(x,env) for x in e[2]];ts=tuple(t for t,_ in vals);args=tuple(v for _,v in vals)
            if e[1]=='len':
                if ts not in (('list',),('str',)):raise Unsupported('len requires a string/list')
                return 'int',('length',ts[0],args[0])
            if e[1] in ('__math_min','__math_max'):
                if len(ts)!=2 or ts[0]!=ts[1] or ts[0]!='int':raise Unsupported('Math.Min/Max require two integer values')
                return 'int',('intrinsic',e[1][7:], 'int',args)
            if e[1] in ('__math_abs','__math_sign'):
                if ts!=('int',):raise Unsupported('Math.Abs/Sign require one integer value')
                return 'int',('intrinsic',e[1][7:], 'int',args)
            if e[1]=='__math_clamp':
                if ts!=('int','int','int'):raise Unsupported('Math.Clamp requires an integer value and integer bounds')
                return 'int',('intrinsic','clamp','int',args)
            q=self.names.get(e[1]);sig=self.sigs.get(q)
            if not sig or sig[0]!=ts:raise Unsupported('unknown function or incompatible arguments: '+e[1])
            return sig[1],('call',q,args)
        if k=='unary':
            t,a=self.expr(e[2],env)
            if (e[1]=='not' and t!='bool') or (e[1]=='-' and t not in ('int','float')):raise Unsupported('invalid unary operand')
            return t,('unary',e[1],t,a)
        if k=='conditional':
            condition,cond=self.expr(e[1],env)
            if condition!='bool':raise Unsupported('conditional expression requires a bool condition')
            yes,yes_value=self.expr(e[2],env);no,no_value=self.expr(e[3],env)
            if yes!=no:raise Unsupported('conditional branches must have matching types')
            return yes,('conditional',cond,yes_value,no_value)
        if k == 'text':
            ty, value = self.expr(e[1], env)
            if ty == 'str':
                return ty, value
            if ty not in ('int', 'bool'):
                raise Unsupported('interpolation requires an integer, bool, or string')
            return 'str', ('text', ty, value)
        if k=='binary':
            op=e[1];t,a=self.expr(e[2],env);u,b=self.expr(e[3],env)
            if op=='+' and self.source_lang in ('java','csharp') and 'str' in (t,u):
                if t not in ('str','int','bool') or u not in ('str','int','bool'):
                    raise Unsupported('string concatenation requires a string, integer, or bool')
                if t!='str':a=lowercase_boolean(a) if t=='bool' and self.source_lang=='java' else ('text',t,a)
                if u!='str':b=lowercase_boolean(b) if u=='bool' and self.source_lang=='java' else ('text',u,b)
                return 'str',('binary','+','str',a,b)
            if t!=u:raise Unsupported('mixed operand types are not supported')
            if op in ('and','or') and t=='bool':ret='bool'
            elif op in ('==','!=') and t in ('int','float','bool','str'):
                if t=='str' and self.source_lang=='java':raise Unsupported('Java string identity comparisons are unsupported')
                ret='bool'
            elif op in ('<','>','<=','>=') and t in ('int','float'):ret='bool'
            elif op in ('+','-','*') and t in ('int','float'):ret=t
            elif op in ('//','%') and t=='int' and self.source_lang=='python':ret=t
            elif op in ('floor_div','floor_mod') and t=='int':ret=t;op='//' if op=='floor_div' else '%'
            elif op in ('/','%') and t=='int' and self.source_lang!='python':ret=t;op='tdiv' if op=='/' else 'tmod'
            elif op=='/' and t=='float':
                ret=t
                if self.source_lang=='python':op='float_div'
            elif op=='+' and t=='str':ret=t
            else:raise Unsupported(f'unsupported operator {op} for {t}')
            return ret,('binary',op,t,a,b)
        raise Unsupported('unknown expression')
    def block(self,body,env,ret_type):
        out=[];env=env.copy();ret=False
        for n in body:
            if ret:raise Unsupported('unreachable statement')
            k=n[0]
            if k=='pass':continue
            if k in ('set','decl'):
                _,name,ann,e=n;t,v=self.expr(e,env)
                if name in self.names or (ann and ann!=t) or self.declared.get(name,t)!=t:raise Unsupported('incompatible variable declaration '+name)
                if self.source_lang!='python':
                    if k=='decl' and name in self.declared:raise Unsupported('duplicate/shadowing declaration '+name)
                    if k=='set' and name not in env:raise Unsupported('assignment to undeclared '+name)
                self.declared[name]=t;env[name]=t;out.append(('set',name,t,v))
            elif k in ('store','native_store'):
                if ret_type is not None:raise Unsupported('list mutation is restricted to entry statements')
                if env.get(n[1])!='list':raise Unsupported('index assignment requires initialized integer list')
                t,i=self.expr(n[2],env);u,v=self.expr(n[3],env)
                if t!='int' or u!='int':raise Unsupported('list index/value must be int')
                out.append((k,n[1],i,v))
            elif k=='array_copy':
                if ret_type is not None:raise Unsupported('array copy is restricted to entry statements')
                source,source_value=self.expr(n[1],env);source_index,source_index_value=self.expr(n[2],env)
                target,target_value=self.expr(n[3],env);target_index,target_index_value=self.expr(n[4],env)
                count,count_value=self.expr(n[5],env)
                if source!='list' or target!='list' or (source_index,target_index,count)!=('int','int','int'):
                    raise Unsupported('array copy requires integer arrays and integer ranges')
                out.append(('array_copy',source_value,source_index_value,target_value,target_index_value,count_value))
            elif k in ('return','print','write'):
                t,v=self.expr(n[1],env)
                if k=='return':
                    if t!=ret_type:raise Unsupported('return type mismatch')
                    ret=True
                elif k in ('print','write'):
                    allowed = {'python': ('int', 'str', 'bool'), 'csharp': ('int', 'str', 'bool'),
                               'java': ('int', 'str', 'bool'), 'rust': ('int', 'str', 'bool'),
                               'c': ('int', 'str'), 'cpp': ('int', 'str')}
                    if ret_type is not None or t not in allowed.get(self.source_lang, ('int',)):
                        raise Unsupported('unsupported print type or scope')
                    if t=='bool' and self.source_lang in ('java','rust'):
                        t,v='str',lowercase_boolean(v)
                out.append((k,t,v))
            elif k in ('break','continue'):
                if not self.loop_depth:raise Unsupported(k+' outside loop')
                out.append((k,))
            elif k in ('if','while','do_while'):
                t,c=self.expr(n[1],env)
                if t!='bool':raise Unsupported('condition requires bool')
                if k in ('while','do_while'):self.loop_depth+=1
                try:a,ae,ar=self.block(n[2],env,ret_type)
                finally:
                    if k in ('while','do_while'):self.loop_depth-=1
                if k=='if':
                    b,be,br=self.block(n[3],env,ret_type);ret=ar and br
                    if self.source_lang=='python':env=be if ar else ae if br else {x:t for x,t in ae.items() if be.get(x)==t}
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
static void array_copy(Arr s,int64_t si,Arr d,int64_t di,int64_t n) { if(si<0 || di<0 || n<0 || si>s.n-n || di>d.n-n) trap(); if(s.p==d.p) memmove(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); else memcpy(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); }
static int64_t idx(Arr a,int64_t i) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); return a.p[i]; }
static int64_t nidx(Arr a,int64_t i) { if(i<0 || i>=a.n) trap(); return a.p[i]; }
static void store(Arr a,int64_t i,int64_t v) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static void nstore(Arr a,int64_t i,int64_t v) { if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static int64_t alen(Arr a) { return a.n; }
static int64_t slen(const char *s) { int64_t n=0; while(*s) { if(((unsigned char)*s & 0xc0)!=0x80) ++n; ++s; } return n; }
static int64_t utf16len(const char *s) { int64_t n=0; while(*s) { unsigned char c=(unsigned char)*s; if(c<0x80) {++n;++s;} else if((c&0xf8)==0xf0) {n+=2;s+=4;} else if((c&0xf0)==0xe0) {++n;s+=3;} else {++n;s+=2;} } return n; }
static int64_t utf16len_n(const char *s,size_t bytes) { int64_t n=0; size_t i=0; while(i<bytes) { unsigned char c=(unsigned char)s[i]; if(c<0x80) {++n;++i;} else if((c&0xf8)==0xf0) {n+=2;i+=4;} else if((c&0xf0)==0xe0) {++n;i+=3;} else {++n;i+=2;} } return n; }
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
    private static void array_copy(long[] s, long si, long[] d, long di, long n) {
        if (si < 0 || di < 0 || n < 0 || si > s.LongLength - n || di > d.LongLength - n) throw new IndexOutOfRangeException();
        Array.Copy(s, (int)si, d, (int)di, (int)n);
    }
    private static long alen(long[] a) => a.LongLength;
    private static long idx(long[] a, long i) => nidx(a, i < 0 ? i + a.LongLength : i);
    private static void store(long[] a, long i, long v) => nstore(a, i < 0 ? i + a.LongLength : i, v);
    private static long nidx(long[] a, long i) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); return a[(int)i]; }
    private static void nstore(long[] a, long i, long v) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); a[(int)i] = v; }
'''
JAVA_EXTRA='''    static long idx(long[] a,long i) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void store(long[] a,long i,long v) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long nidx(long[] a,long i) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void nstore(long[] a,long i,long v) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long alen(long[] a) { return a.length; }
    static long[] zeros_i64(long n) { if(n<0 || n>Integer.MAX_VALUE) throw new NegativeArraySizeException(); return new long[(int)n]; }
    static long parse_i64(String s) { if(s.isEmpty()) throw new NumberFormatException(); int i=(s.charAt(0)=='+' || s.charAt(0)=='-')?1:0; if(i==s.length()) throw new NumberFormatException(); for(;i<s.length();i++) if(s.charAt(i)<'0' || s.charAt(i)>'9') throw new NumberFormatException(); return Long.parseLong(s); }
    static void array_copy(long[] s,long si,long[] d,long di,long n) { if(si<0 || di<0 || n<0 || si>s.length-n || di>d.length-n) throw new IndexOutOfBoundsException(); System.arraycopy(s,(int)si,d,(int)di,(int)n); }
    static long slen(String s) { return s.codePointCount(0,s.length()); }
    static String cat(String a,String b) { return a+b; }
    static boolean seq(String a,String b) { return a.equals(b); }
    static long abs_i64(long a) { if(a==Long.MIN_VALUE) throw new ArithmeticException("integer overflow"); return Math.abs(a); }
    static long sign_i64(long a) { return Long.signum(a); }
    static long clamp_i64(long v,long lo,long hi) { if(lo>hi) throw new IllegalArgumentException("minimum exceeds maximum"); return Math.max(lo,Math.min(v,hi)); }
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
    def typ(self,t):
        if self.cs:return {'int':'long','float':'double','bool':'bool','str':'string','list':'long[]'}[t]
        return {'int':('int','long','i64','int64_t'),'float':('float','double','f64','double'),'bool':('bool','boolean','bool','int'),'str':('str','String','String','const char *'),'list':('list[int]','long[]','Arr','Arr')}[t][0 if self.py else 1 if self.j else 2 if self.r else 3]
    def text(self, ty, value):
        if self.py:
            return f'str({value})'
        if self.j and ty == 'int':
            return f'Long.toString({value})'
        if self.r:
            if ty == 'bool':
                return f'String::from(if {value} {{ "True" }} else {{ "False" }})'
            return f'({value}).to_string()'
        if ty == 'bool':
            return f'({value} ? "True" : "False")'
        if self.cs:
            return f'({value}).ToString(System.Globalization.CultureInfo.InvariantCulture)'
        return f'text_i64({value})'
    def expr(self,e):
        k=e[0]
        if k=='literal':
            _,t,v=e
            if t=='int':return str(v) if self.py else self.legacy.expr(('lit',v))
            if t=='bool':return str(v) if self.py else self.legacy.expr(('bool',v))
            if t=='float':return repr(v)+('f64' if self.r else '')
            if t=='str':
                if self.c:return '"'+''.join('\\%03o'%b for b in v.encode('utf8'))+'"'
                if self.r:return 'String::from("'+''.join({'\n':'\\n','\r':'\\r','\t':'\\t','\\':'\\\\','"':'\\"'}.get(c,('\\u{%x}'%ord(c)) if ord(c)<32 or ord(c)==127 else c) for c in v)+'")'
                return repr(v) if self.py else json.dumps(v,ensure_ascii=True)
        if k=='var':return 'v_'+e[1]+('.clone()' if self.r and self.env[e[1]] in ('str','list') else '')
        if k=='call':return 'f_'+e[1]+'('+', '.join(map(self.expr,e[2]))+')'
        if k=='intrinsic':
            _,name,ty,args=e
            if name in ('abs','sign'):
                return name+'_i64('+self.expr(args[0])+')'
            if name=='clamp':return 'clamp_i64('+', '.join(map(self.expr,args))+')'
            left,right=map(self.expr,args)
            if self.py:return ('min' if name=='min' else 'max')+'('+left+', '+right+')'
            if self.j:return 'Math.'+name+'('+left+', '+right+')'
            if self.t=='csharp':return 'Math.'+name.title()+'('+left+', '+right+')'
            return ('min_i64' if name=='min' else 'max_i64')+'('+left+', '+right+')'
        if k=='conditional':
            condition,yes,no=map(self.expr,e[1:])
            if self.py:return '('+yes+' if '+condition+' else '+no+')'
            if self.r:return '(if '+condition+' { '+yes+' } else { '+no+' })'
            return '('+condition+' ? '+yes+' : '+no+')'
        if k=='list':
            a=', '.join(map(self.expr,e[1]));n=len(e[1]);return '['+a+']' if self.py else 'new long[]{'+a+'}' if self.class_target else 'Rc::new(RefCell::new(vec!['+a+']))' if self.r else 'make_list({'+a+'})' if self.t=='cpp' else ('make_arr((int64_t[]){'+a+'}, '+str(n)+')' if n else 'make_arr(NULL,0)')
        if k=='array_zeros':return 'zeros_i64('+self.expr(e[1])+')'
        if k=='parse_i64':return 'parse_i64('+self.expr(e[1])+')'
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
        if k=='unary':
            _,op,t,a=e;a=self.expr(a)
            if op=='-' and t=='int':return 'neg('+a+')'
            return '('+('not ' if self.py and op=='not' else '!' if op=='not' else '-')+a+')'
        if k=='binary':
            _,op,t,a,b=e;a=self.expr(a);b=self.expr(b)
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
            elif k=='array_copy':out.append(p+'array_copy('+', '.join(map(self.expr,n[1:]))+')'+end)
            elif k=='return':out.append(p+'return '+self.expr(n[2])+end)
            elif k in ('print','write'):
                t=n[1];e=self.expr(n[2]);newline=k=='print'
                if t=='bool':e=self.text(t,e)
                if self.py:text='print('+e+(', end="")' if not newline else ')')
                elif self.j:text='System.out.'+('println' if newline else 'print')+'('+e+')'
                elif self.cs:text='Console.'+('WriteLine' if newline else 'Write')+'('+e+')'
                elif self.r:text=('println' if newline else 'print')+'!("{}", '+e+')'
                elif t=='int':text='printf("%" PRId64 '+('"\\n"' if newline else '""')+', (int64_t)('+e+'))'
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
        if self.c:lines.extend(self.sig(n,a,t)+';' for n,a,t,_ in ir.funcs)
        for n,a,t,b in ir.funcs+[(None,[],None,ir.main)]:
            self.env=ir.locals[n or 'entry'];sig=self.sig(n,a,t) if n else self.entry_signature();lines.append(p+sig+('' if self.py else ' {'))
            q=p+'    '
            if self.c and n is None:lines.append(q+'atexit(cleanup);')
            if not self.py:
                for v,ty in sorted(self.env.items()):
                    if v in dict(a):continue
                    init={'int':'0L','float':'0.0','bool':'false','str':'string.Empty','list':'Array.Empty<long>()'}[ty] if self.cs else {'int':'0','float':'0.0','bool':'false' if self.j or self.r else '0','str':'String::new()' if self.r else 'null' if self.j else 'NULL','list':'Rc::new(RefCell::new(Vec::new()))' if self.r else 'null' if self.j else '{0,NULL}'}[ty]
                    lines.append(q+('let mut v_'+v+': '+self.typ(ty)+' = '+init if self.r else self.typ(ty)+' v_'+v+' = '+init)+';')
            lines+=self.stmts(b,d+1)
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
        try:programs[n]=RichParser(s).program()
        except Unsupported as e:raise Unsupported(f"module {n}: {e}") from e
    # Reject cycles: Python import execution depends on initialization order.
    seen=set();visiting=set()
    def visit(n):
        if n in visiting:raise Unsupported('cyclic imports unsupported')
        if n in seen:return
        if n not in programs:raise Unsupported('unresolved module '+n)
        visiting.add(n)
        for m,_ in programs[n].imports.values():visit(m)
        visiting.remove(n);seen.add(n)
    visit(entry)
    if seen!=set(programs):raise Unsupported('unreachable module(s) in explicit project')
    ir=TypedIR(programs,entry)
    if optimize_ir:
        from optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)
