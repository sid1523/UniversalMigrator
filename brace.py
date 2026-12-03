"""Handwritten scalar-typed grammar for C, C++, Java and Rust.
Int64 and binary64 only; avoids implicitly widening source types.
"""
import math,re
from frontend import Token,Unsupported
from rich import (RichParser, TypedIR, RichEmit, always_returns, has_declaration, native_array_copy,
                  native_array_fill, native_array_foreach, native_array_update, string, with_loop_update)
LEX=re.compile(r'''[ \t]+|[A-Za-z_][A-Za-z_0-9]*|(?:[0-9]+\.(?!\.)[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)'|==|!=|<=|>=|&&|\|\||->|::|[+*/%<>=!.,:;(){}\[\]&?@#^|~-]''')
T={'c':{'int64_t':'int','double':'float','_Bool':'bool','bool':'bool'},'cpp':{'int64_t':'int','double':'float','bool':'bool'},'java':{'int':'int32','long':'int','double':'float','boolean':'bool','String':'str'},'rust':{'i64':'int','f64':'float','bool':'bool'}}
OPS={'||':(10,'or'),'&&':(20,'and'),'==':(30,'=='),'!=':(30,'!='),'<':(40,'<'),'>':(40,'>'),'<=':(40,'<='),'>=':(40,'>='),'+':(60,'+'),'-':(60,'-'),'*':(70,'*'),'/':(70,'/'),'%':(70,'%')}
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
C_INCLUDE = re.compile(r'#\s*include\s*<(stdint\.h|inttypes\.h|stdio\.h|stdbool\.h|cstdint|cinttypes|cstdio|iostream)>')
C_LOCAL_INCLUDE = re.compile(r'#\s*include\s*"([A-Za-z_0-9./-]+\.(?:h|hh|hpp|hxx))"')
C_ANGLE_INCLUDE = re.compile(r'#\s*include\s*<([A-Za-z_0-9./-]+\.(?:h|hh|hpp|hxx))>')
C_PRAGMA_ONCE = re.compile(r'#\s*pragma\s+once')
C_INTEGER_MACRO = re.compile(r'#\s*define\s+([A-Za-z][A-Za-z_0-9]*)\s+(-?)\s*(0|[1-9][0-9]*)(LL)?')
C_EMPTY_MACRO = re.compile(r'#\s*define\s+([A-Za-z][A-Za-z_0-9]*)')
C_UNDEF = re.compile(r'#\s*undef\s+([A-Za-z][A-Za-z_0-9]*)')
C_GUARD = re.compile(r'#\s*ifndef\s+([A-Za-z_][A-Za-z_0-9]*)')
C_DEFINED_GUARD = re.compile(r'#\s*if\s+!\s*defined\s*\(\s*([A-Za-z_][A-Za-z_0-9]*)\s*\)')
C_DIRECTIVE = re.compile(r'#\s*([A-Za-z_][A-Za-z_0-9]*)\b.*')
C_CONTROL = re.compile(r'#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)')
C_DEFINED = re.compile(r'(!\s*)?defined\s*(?:\(\s*([A-Za-z_][A-Za-z_0-9]*)\s*\)|\s+([A-Za-z_][A-Za-z_0-9]*))')
C_SPAN = re.compile(r'''/\*.*?(?:\*/|\Z)|//[^\r\n]*|(?P<raw>\b(?:u8|u|U|L)?R")
                        |"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*' ''', re.S | re.X)
JAVA_ESCAPES = {'b':'\b', 't':'\t', 'n':'\n', 'f':'\f', 'r':'\r', 's':' ',
                "'":"'", '"':'"', '\\':'\\'}
HEX4 = re.compile(r'[0-9a-fA-F]{4}')
RUST_STRING_FRAGMENT = re.compile(r'((?:[^"\\]|\\.)*)("|\\?$)')


def c_logical_lines(lines):
    """Join only physical line splices, before recognizing C comments."""
    segments = []
    first = 1
    for line, raw in enumerate(lines, 1):
        if raw.endswith('\\') and line < len(lines):
            segments.append(raw[:-1])
            continue
        yield first, ''.join((*segments, raw)) if segments else raw
        segments.clear()
        first = line + 1


def c_visible_lines(lines, lang):
    """Replace comments after splicing, preserving positions and preprocessor line boundaries."""
    text = '\n'.join(raw for _, raw in lines)
    def mask_comment(match):
        value = match[0]
        if lang == 'cpp' and match.lastgroup == 'raw':
            raise Unsupported('C++ raw strings are unsupported in native preprocessing')
        if value.startswith('/*') and not value.endswith('*/'):
            offset = match.start()
            line = lines[text.count('\n', 0, offset)][0]
            column = offset - text.rfind('\n', 0, offset)
            raise Unsupported(f'line {line}:{column}: unterminated block comment')
        return re.sub(r'[^\n]', ' ', value) if value.startswith(('/*', '//')) else value

    return [(number, visible) for (number, _), visible in zip(
        lines, C_SPAN.sub(mask_comment, text).split('\n'), strict=True)]


def c_include_guard(lines):
    """Recognize a whole-header guard while retaining the original token locations."""
    if not lines:
        return None
    visible = [(number, raw) for number, raw in lines if raw.strip()]
    if len(visible) < 3:
        return None
    start = visible[0][1].strip()
    guard = C_GUARD.fullmatch(start) or C_DEFINED_GUARD.fullmatch(start)
    if not guard or not re.fullmatch(r'#\s*define\s+' + re.escape(guard[1]), visible[1][1].strip()):
        return None
    depth = 1
    for line, raw in visible[2:]:
        raw = raw.strip()
        directive = C_DIRECTIVE.fullmatch(raw)
        if not directive:
            continue
        kind = directive[1]
        if kind in ('if', 'ifdef', 'ifndef'):
            depth += 1
        elif kind == 'endif':
            depth -= 1
            if depth == 0:
                if line == visible[-1][0] and re.fullmatch(r'#\s*endif', raw):
                    return guard[1], {visible[0][0], visible[1][0], line}
                return None
        elif depth == 1 and kind in ('else', 'elif', 'elifdef', 'elifndef'):
            return None
    return None


def java_unicode_escapes(text):
    if '\\u' not in text:
        return text
    chars = []
    slash_count = i = 0
    from_escape = False
    while i < len(text):
        char = text[i]
        eligible = from_escape or slash_count % 2 == 0
        if char == '\\' and eligible and text.startswith('u', i + 1):
            digits = i + 2
            while text.startswith('u', digits):
                digits += 1
            match = HEX4.match(text, digits)
            if not match:
                line = text.count('\n', 0, i) + 1
                raise Unsupported(f'line {line}: malformed Java Unicode escape')
            char = chr(int(match[0], 16))
            i = match.end()
            from_escape = True
        else:
            i += 1
            from_escape = False
        slash_count = slash_count + 1 if char == '\\' else 0
        chars.append(char)
    return ''.join(chars)


def c_directive(raw, line, macros):
    # Only these exact directives enter the restricted translation unit.
    directive = raw.split('//', 1)[0].strip()
    if C_INCLUDE.fullmatch(directive) or C_PRAGMA_ONCE.fullmatch(directive):
        return
    integer = C_INTEGER_MACRO.fullmatch(directive)
    definition = integer or C_EMPTY_MACRO.fullmatch(directive)
    if definition:
        name, *pieces = definition.groups()
        replacement = tuple(part for part in pieces if part)
        if macros.get(name) is not None and macros[name] != replacement:
            raise Unsupported(f'line {line}: conflicting macro definition {name!r}')
        macros[name] = replacement
        return
    match = C_UNDEF.fullmatch(directive)
    if match:
        macros[match[1]] = None
        return
    raise Unsupported(f'line {line}: unsupported preprocessor directive: {directive}')


def c_condition(op, expression, lang, macros, line, assumed_undefined=None):
    numeric = False
    if op in ('if', 'elif'):
        if expression in ('0', '1'):
            return expression == '1'
        match = C_DEFINED.fullmatch(expression)
        if match:
            negate, parenthesized, bare = match.groups()
            name = parenthesized or bare
        elif assumed_undefined is not None and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', expression):
            negate, name, numeric = False, expression, True
        else:
            raise Unsupported(f'line {line}: unsupported preprocessor directive: #{op} {expression}')
    else:
        name = expression
        negate = op == 'ifndef'
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', name):
            raise Unsupported(f'line {line}: invalid preprocessor feature name: {name}')
    if name == '__cplusplus':
        defined = lang == 'cpp'
    elif name in macros:
        defined = macros[name] is not None
        if numeric and defined:
            value = ''.join(macros[name])
            if not re.fullmatch(r'[+-]?(?:0|[1-9][0-9]*)', value):
                raise Unsupported(f'line {line}: expected a simple integer feature macro: {name}')
            return value.lstrip('+-') != '0'
    elif assumed_undefined is not None and not name.startswith('_'):
        assumed_undefined.add(name)
        defined = False
    else:
        raise Unsupported(f'line {line}: unsupported preprocessor directive: symbol requires build configuration: {name}')
    return defined != bool(negate)


def c_conditional(control, stack, lang, macros, line, assumed_undefined=None):
    operation, expression = control[1], control[2].strip()
    if operation in ('if', 'ifdef', 'ifndef'):
        parent = not stack or stack[-1][1]
        selected = parent and c_condition(operation, expression, lang, macros, line, assumed_undefined)
        stack.append((parent, selected, selected, False))
        return
    if not stack:
        raise Unsupported(f'line {line}: unmatched #{operation}')
    parent, _, taken, had_else = stack[-1]
    if operation == 'endif' and not expression:
        stack.pop()
        return
    if had_else or operation == 'endif' or (operation == 'else' and expression):
        raise Unsupported(f'line {line}: invalid #{operation} in preprocessor conditional')
    selected = parent and not taken and (
        operation == 'else' or c_condition(operation, expression, lang, macros, line, assumed_undefined))
    stack[-1] = (parent, selected, taken or selected, operation == 'else')


def java_text(token):
    """Decode ordinary Java println literals in the portable text domain."""
    parts = []
    i = 1
    while i < len(token) - 1:
        char = token[i]
        if char == '\\':
            i += 1
            if token[i] not in JAVA_ESCAPES:
                raise Unsupported(f'unsupported Java text escape {token[i]!r}')
            char = JAVA_ESCAPES[token[i]]
        parts.append(char)
        i += 1
    result = ''.join(parts)
    if any(0xd800 <= ord(char) <= 0xdfff for char in result):
        try:
            result = result.encode('utf-16-le', 'surrogatepass').decode('utf-16-le')
        except UnicodeError as error:
            raise Unsupported('Java text contains an unpaired surrogate') from error
    if '\0' in result:
        raise Unsupported('Java text contains an embedded NUL')
    if token[0] == "'" and (len(result) != 1 or ord(result) > 0xffff):
        raise Unsupported('Java character literal requires one UTF-16 code unit')
    return result

def rust_multiline_string(lines, line, raw, start):
    """Fold Rust string continuations while keeping the following token's position."""
    location = line, start + 1
    parts = ['"']
    cursor = start + 1
    while True:
        fragment = RUST_STRING_FRAGMENT.match(raw, cursor)
        parts.append(fragment[1])
        ending = fragment[2]
        if ending == '"':
            parts.append(ending)
            return Token(''.join(parts), *location), line, raw, fragment.end()
        if not ending:
            parts.append(r'\n')
        for line, raw in lines:
            cursor = len(raw) - len(raw.lstrip(' \t')) if ending else 0
            if not ending or cursor < len(raw):
                break
        else:
            raise Unsupported(f'line {location[0]}:{location[1]}: unterminated Rust string')


def lex(text,lang,*,include=None,macros=None,pragma_once=None,assumed_undefined=None):
    if lang == 'java':
        text = java_unicode_escapes(text)
    out=[];lines=re.split(r'\r\n|\r|\n',text);comment_depth=0;comment_start=None
    if macros is None:
        macros = {}
    c_family = lang in ('c', 'cpp')
    if c_family:
        source_lines = c_visible_lines(list(c_logical_lines(lines)), lang)
    else:
        source_lines = enumerate(lines, 1)
    if pragma_once and (guard := c_include_guard(source_lines)):
        name, guard_lines = guard
        if macros.get(name) is not None:
            return [Token('<eof>', len(lines))]
        macros[name] = ()
        source_lines = [(line, raw) for line, raw in source_lines if line not in guard_lines]
    conditionals = []
    for line,raw in source_lines:
        if c_family and (control := C_CONTROL.fullmatch(raw.strip())):
            c_conditional(control, conditionals, lang, macros, line, assumed_undefined)
            continue
        if conditionals and not conditionals[-1][1]:
            continue
        if c_family and raw.lstrip().startswith('#'):
            directive = raw.split('//', 1)[0].strip()
            local = C_LOCAL_INCLUDE.fullmatch(directive) if include else None
            angle = C_ANGLE_INCLUDE.fullmatch(directive) if include else None
            included = include(local[1], macros, quoted=True) if local else (
                include(angle[1], macros, quoted=False) if angle else None)
            if included is not None:
                out.extend(included)
            elif pragma_once and C_PRAGMA_ONCE.fullmatch(directive):
                pragma_once()
            else:
                c_directive(raw,line,macros)
            continue
        p=0
        while p<len(raw):
            if comment_depth:
                if lang=='rust' and raw.startswith('/*',p):comment_depth+=1;p+=2;continue
                if raw.startswith('*/',p):comment_depth-=1;p+=2;continue
                p+=1;continue
            if raw[p] in ' \t\f' or raw[p]=='\v' and lang in ('c','cpp'):p+=1;continue
            if raw.startswith('//',p):break
            if raw.startswith('/*',p):
                comment_depth=1;comment_start=(line,p+1);p+=2;continue
            if ((lang!='rust' and raw.startswith(('++','--'),p))
                    or raw.startswith(('+=','-=','*=','/=','%='),p)
                    or lang=='cpp' and raw.startswith('<<',p)):
                out.append(Token(raw[p:p+2],line,p+1,p+3));p+=2;continue
            if lang=='rust' and raw[p]=='.':
                out.append(Token('.',line,p+1,p+2));p+=1;continue
            m=LEX.match(raw,p)
            if m is None and lang == 'rust' and raw[p] == '"':
                token, line, raw, p = rust_multiline_string(source_lines, line, raw, p)
                out.append(token)
                continue
            if not m:raise Unsupported(f'line {line}:{p+1}: unsupported character {raw[p]!r}')
            replacement = macros.get(m[0])
            for token in (m[0],) if replacement is None else replacement:
                out.append(Token(token,line,p+1,m.end()+1))
            p=m.end()
    if conditionals:raise Unsupported('unterminated preprocessor conditional')
    if comment_depth:raise Unsupported(f'line {comment_start[0]}:{comment_start[1]}: unterminated block comment')
    return out+[Token('<eof>',len(lines)+(1 if lines[-1] else 0))]

class BraceParser(RichParser):
    def __init__(self,text,lang,*,include=None,macros=None,assumed_undefined=None):
        self.lang=lang;self.py=False;self.tokens=lex(text,lang,include=include,macros=macros,assumed_undefined=assumed_undefined);self.i=0;self.funcs=[];self.main=None;self.imports={};self.cmain=False;self.loop_stack=[];self.java_arrays_imported=False;self.variable_aliases=[];self.synthetic_counter=0;self.source_identifiers={token.text for token in self.tokens}
        self.workspace_static = False
        self.namespace = ''
        self.class_name = None
        self.java_class_public = False
        self.java_has_constructor = False
        self.java_imports = {}
        self.java_public_members = set()
        self.static_calls = {}
        self.reset_member()
    def reset_member(self):
        self.mutable=set()
        self.java_int_names=set()
        self.java_string_names=set()
        self.java_parameter_names=set()
    def resolved_variable(self,name):
        for aliases in reversed(self.variable_aliases):
            if name in aliases:return aliases[name]
        return name
    def synthetic_variable(self,kind):
        while True:
            name=f'__um_java_{kind}_{self.synthetic_counter}';self.synthetic_counter+=1
            if name not in self.source_identifiers:self.source_identifiers.add(name);return name
    def name(self):
        x=self.peek()
        reserved={'fn','main','public','static','class','System','println','printf','void','mut','let','return','if','else','while','true','false','int','float','double','boolean','bool','char','for','switch','break','continue','const','struct','enum','new','try','catch','throw','async','await','unsafe','extern','match','use','mod','package','import','null','self','Self','super','crate','final','private','protected','long','short','unsigned','signed','default','do','goto','sizeof','typedef','union','this','namespace','template'}
        if self.lang=='java':reserved.update(('var','Math','Long'))
        if self.lang=='cpp':reserved.add('std')
        if x in T[self.lang] or x in reserved:self.err('reserved identifier')
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',x):self.err('expected identifier')
        return self.pop()
    def block(self):
        self.need('{');out=[]
        if self.lang=='java':self.variable_aliases.append({})
        try:
            while not self.take('}'):
                if self.peek()=='<eof>':self.err('unterminated block')
                node=self.stmt();out.extend(node if isinstance(node,list) else [node])
        finally:
            if self.lang=='java':self.variable_aliases.pop()
        return out
    def java_declare(self,name,source_type):
        if name in self.java_parameter_names or any(name in scope for scope in self.variable_aliases):
            self.err('Java declaration shadows an active local or parameter')
        physical=name if len(self.variable_aliases)==1 else self.synthetic_variable('local')
        self.variable_aliases[-1][name]=physical
        if source_type in ('int','var'):self.java_int_names.add(physical)
        if source_type in ('String','var'):self.java_string_names.add(physical)
        return physical
    def embedded_statement(self):
        if self.peek()=='{':return self.block()
        if self.take(';'):return []
        if self.peek() in T[self.lang] or self.peek()=='var':self.err('embedded declarations require braces')
        node=self.stmt()
        return node if isinstance(node,list) else [node]
    def c_main_body(self):
        self.need('main');self.need('(');self.take('void');self.need(')')
        self.cmain=True
        try:body=self.block()
        finally:self.cmain=False
        if body and body[-1][0]=='return':
            if body[-1]!=('return',('literal','int',0)):self.err('main must return 0 or fall through')
            body.pop()
        return body
    def typ(self):
        if self.lang=='java' and self.peek() in ('int','long'):
            source_type=self.pop()
            if self.take('['):
                self.need(']')
                if source_type!='long':self.err('only long[] arrays are supported')
                return 'list'
            return 'int32' if source_type=='int' else 'int'
        t=T[self.lang].get(self.peek())
        if t is None:self.err('expected supported scalar type')
        self.pop();return t
    def qualified_name(self):
        parts = [self.name()]
        while self.take('.'):
            if self.take('*'):
                return '.'.join([*parts, '*'])
            parts.append(self.name())
        return '.'.join(parts)

    def java_preamble(self):
        if self.take('package'):
            package = self.qualified_name()
            if package.endswith('.*'):
                self.err('Java package declaration requires a qualified name')
            self.namespace = package
            self.need(';')
        while self.take('import'):
            if self.take('static'):
                self.err('Java static imports require dependency resolution')
            if self.workspace_static and self.peek() not in ('java', 'javax', 'jdk'):
                package, _, name = self.qualified_name().rpartition('.')
                if not package or name in ('*', 'Arrays', 'System', 'Math', 'Long', 'String'):
                    self.err('unsupported Java project import')
                if name in self.java_imports and self.java_imports[name] != package:
                    self.err('ambiguous Java class import ' + name)
                self.java_imports[name] = package
                self.need(';')
                continue
            self.need('java');self.need('.')
            if self.take('lang'):
                self.need('.')
                if self.peek() not in ('String', 'System', '*'):
                    self.err('unsupported Java import')
                self.pop()
            elif self.take('util'):
                self.need('.');self.need('Arrays');self.java_arrays_imported=True
            else:
                self.err('Java imports outside the supported java.lang/java.util scope require dependency resolution')
            self.need(';')

    def java_annotations(self):
        while self.take('@'):
            if self.take('java'):
                for name in ('.', 'lang', '.'):
                    self.need(name)
            if not self.take('SuppressWarnings'):
                self.err('unsupported Java annotation')
            self.need('(')
            multiple = self.take('{')
            if not multiple or self.peek() != '}':
                if not self.peek().startswith('"'):
                    self.err('expected warning name string')
                java_text(self.pop())
                while multiple and self.take(',') and self.peek() != '}':
                    if not self.peek().startswith('"'):
                        self.err('expected warning name string')
                    java_text(self.pop())
            if multiple:
                self.need('}')
            self.need(')')

    def java_class_header(self):
        self.java_annotations()
        self.java_class_public = self.take('public')
        self.take('final')
        self.need('class')
        name = self.name()
        if name == 'String':
            self.err('Java entry class may not shadow java.lang.String')
        if self.java_imports.get(name, self.namespace) != self.namespace:
            self.err('Java class declaration conflicts with import ' + name)
        self.need('{')
        self.class_name = name
        return name

    def java_empty_private_constructor(self):
        """Consume an inert constructor on a class used only through static members."""
        if self.peek() != 'private' or self.tokens[self.i + 1].text != self.class_name:
            return False
        if self.java_has_constructor:
            self.err('duplicate Java constructor')
        self.pop()
        self.pop()
        for token in ('(', ')', '{', '}'):
            self.need(token)
        self.java_has_constructor = True
        return True

    def java_main_parameters(self):
        self.need('(')
        self.take('final')
        if self.take('java'):
            for name in ('.', 'lang', '.'):
                self.need(name)
        self.need('String')
        if self.take('['):
            self.need(']')
            arg = self.name()
        elif self.take('.'):
            self.need('.')
            self.need('.')
            arg = self.name()
        else:
            arg = self.name()
            self.need('[')
            self.need(']')
        self.need(')')
        self.java_parameter_names.add(arg)
        return arg

    def java_static_member(self):
        self.java_annotations()
        modifiers = set()
        while self.peek() in {'public', 'private', 'protected', 'static', 'final'}:
            modifier = self.pop()
            if modifier in modifiers:
                self.err(f'duplicate Java modifier {modifier!r}')
            modifiers.add(modifier)
        if 'static' not in modifiers or len(modifiers & {'public', 'private', 'protected'}) > 1:
            self.err('expected a supported Java static member')
        self.java_member_private = 'private' in modifiers
        return 'public' in modifiers

    def rust_attribute(self, *, inner=False):
        self.need('[')
        if self.take('allow') or self.take('warn'):
            self.need('(')
            while self.peek() != ')':
                self.name()
                while self.take('::'):
                    self.name()
                if not self.take(','):
                    break
            self.need(')')
            kind = 'lint'
        elif not inner and self.take('inline'):
            if self.take('('):
                if self.peek() not in ('always', 'never'):
                    self.err('expected always or never in Rust inline annotation')
                self.pop()
                self.need(')')
            kind = 'hint'
        elif not inner and self.take('cfg'):
            self.need('(')
            positive = not self.take('not')
            if not positive:
                self.need('(')
            if not self.take('test'):
                self.err('Rust cfg needs build configuration, except for test or not(test)')
            if not positive:
                self.need(')')
            self.need(')')
            kind = 'test' if positive else 'production'
        else:
            self.err('unsupported Rust attribute')
        self.need(']')
        return kind

    def rust_crate_preamble(self):
        while self.peek() == '#' and self.tokens[self.i + 1].text == '!':
            self.pop()
            self.pop()
            self.rust_attribute(inner=True)

    def rust_item_visibility(self):
        """Consume the item prefix, returning True for an inactive test module."""
        attributes = set()
        while self.take('#'):
            attributes.add(self.rust_attribute())
        if attributes == {'test'} and self.take('mod'):
            self.name()
            self.need(';')
            return True
        if 'test' in attributes:
            self.err('only out-of-line #[cfg(test)] modules may be omitted in production')
        self.rust_member_public = self.take('pub')
        if self.rust_member_public and self.take('('):
            self.need('crate')
            self.need(')')
        return False

    def function_body(self):
        if self.lang != 'rust':
            return self.block()
        self.need('{')
        statements = []
        while not self.take('}'):
            first=self.peek()
            macro=first in ('print','println') and self.tokens[self.i+1].text=='!'
            if not macro and first not in {'<eof>','if','while','for','return','let','break','continue'}:
                start = self.i
                value = self.expr()
                if self.take('}'):
                    statements.append(('return', value))
                    break
                self.i = start
            statements.append(self.stmt())
        return statements

    def return_expression(self):
        value = self.expr()
        if self.lang == 'rust' or not self.take('?'):
            return ('return', value)
        yes = self.return_expression()
        self.need(':')
        no = self.return_expression()
        return ('if', value, [yes], [no])

    def native_integer(self, token):
        if len(token)>19 or int(token)>=(1<<63) or len(token)>1 and token.startswith('0'):
            self.err('integer outside syntax/domain')
        if self.lang=='java':
            if self.take('L'):
                return ('literal','int',int(token))
            if int(token)>=(1<<31):
                self.err('integer literal outside signed 32-bit domain')
            return ('literal','int32',int(token))
        self.take('i64') if self.lang=='rust' else self.need('LL')
        return ('literal','int',int(token))

    def native_integer_limit(self, token):
        if self.lang in ('c','cpp') and token in ('INT64_MIN','INT64_MAX'):
            return ('literal','int',-(1<<63) if token=='INT64_MIN' else (1<<63)-1)
        if self.lang=='rust' and token=='i64' and self.take('::'):
            if self.take('MIN'):return ('literal','int',-(1<<63))
            self.need('MAX');return ('literal','int',(1<<63)-1)
        return None

    def expr(self,minimum=0):
        x=self.pop()
        if x in ('-','!'):
            if x=='-' and self.peek()=='9223372036854775808' and self.lang in ('java','rust'):
                self.pop()
                if self.lang=='java':self.need('L')
                else:self.take('i64')
                left=('literal','int',-(1<<63))
            elif x=='-' and self.lang=='java' and self.peek()=='2147483648' and self.tokens[self.i+1].text!='L':
                self.pop()
                left=('literal','int32',-(1<<31))
            else:left=('unary','not' if x=='!' else '-',self.expr(80))
        elif x=='(':left=self.expr();self.need(')')
        elif x in ('true','false'):left=('literal','bool',x=='true')
        elif self.lang=='java' and x.startswith('"'):left=('literal','str',java_text(x))
        elif x.isdigit():
            left=self.native_integer(x)
        elif (limit:=self.native_integer_limit(x)) is not None:left=limit
        elif re.fullmatch(r'(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',x):
            v=float(x)
            if not math.isfinite(v):self.err('non-finite literal')
            if self.lang=='rust':self.take('f64')
            elif self.lang=='java':self.take('d')
            left=('literal','float',v)
        elif self.lang=='java' and x=='Arrays' and self.peek()=='.':
            if (not self.java_arrays_imported or self.class_name=='Arrays' or x in self.java_parameter_names
                    or any(x in scope for scope in self.variable_aliases)):
                self.err('java.util.Arrays binding required')
            self.need('.');member=self.pop()
            helper={'equals':'list_equal','copyOf':'list_resize_copy'}.get(member)
            if helper is None:self.err('unsupported Arrays value method')
            self.need('(');left=('portable_array',helper,tuple(self.args()))
        elif self.lang=='java' and x=='Math':
            self.need('.');member=self.pop()
            if member in ('addExact','subtractExact','multiplyExact'):
                self.need('(');args=self.args()
                if len(args)!=2:self.err('checked Math arithmetic requires two integer values')
                left=('checked_binary',{'addExact':'+','subtractExact':'-','multiplyExact':'*'}[member],args[0],args[1])
            elif member in ('negateExact','incrementExact','decrementExact'):
                self.need('(');args=self.args()
                if len(args)!=1:self.err('checked unary Math arithmetic requires one integer value')
                if member=='negateExact':left=('checked_unary','-',args[0])
                else:left=('checked_binary','+' if member=='incrementExact' else '-',args[0],('literal','int32',1))
            elif member in ('min','max','abs','floorDiv','floorMod'):
                self.need('(');args=tuple(self.args())
                if member in ('floorDiv','floorMod'):
                    if len(args)!=2:self.err('floor division and remainder require two integer values')
                    left=('binary','floor_div' if member=='floorDiv' else 'floor_mod',args[0],args[1])
                else:left=('call','__math_'+member,args)
            else:self.err('unsupported Java Math method')
        elif self.lang=='java' and x=='Long':
            self.need('.');member=self.pop()
            if member in ('MIN_VALUE','MAX_VALUE'):
                left=('literal','int',-(1<<63) if member=='MIN_VALUE' else (1<<63)-1)
            elif member=='signum':
                self.need('(');left=('call','__math_sign',tuple(self.args()))
            elif member=='parseLong':
                self.need('(');value=self.expr();self.need(')');left=('parse_i64',value)
            else:self.err('unsupported Long member')
        elif self.lang=='java' and x=='new':
            element=self.pop()
            if element!='long':self.err('only long[] arrays are supported')
            self.need('[')
            if self.take(']'):
                self.need('{');items=[]
                if not self.take('}'):
                    items.append(self.expr())
                    while self.take(','):
                        if self.peek()=='}':break
                        items.append(self.expr())
                    self.need('}')
                left=('list',tuple(items))
            else:
                size=self.expr();self.need(']');left=('array_zeros',size)
        else:
            self.i -= 1
            n = self.name()
            if self.take('('):
                left = ('call', n, tuple(self.args()))
            elif (self.workspace_static and self.lang == 'java'
                  and n not in self.java_parameter_names
                  and not any(n in scope for scope in self.variable_aliases)
                  and self.i + 2 < len(self.tokens)
                  and self.peek() == '.' and self.tokens[self.i + 2].text == '('):
                self.need('.')
                member = self.name()
                self.need('(')
                alias = member
                if n != self.class_name:
                    alias = f'{n}.{member}'
                    self.static_calls[alias] = n, member
                left = ('call', alias, tuple(self.args()))
            elif self.workspace_static and self.lang == 'rust' and self.take('::'):
                member = self.name()
                self.need('(')
                alias = f'{n}::{member}'
                self.static_calls[alias] = n, member
                left = ('call', alias, tuple(self.args()))
            else:
                left = ('var', self.resolved_variable(n))
        compared=False
        while True:
            if self.lang=='java' and self.take('['):
                index=self.expr();self.need(']');left=('native_index',left,index);continue
            if self.lang=='java' and self.take('.'):
                if self.take('length'):
                    if self.take('('):self.need(')');left=('utf16_length',left)
                    else:left=('array_length',left)
                elif self.take('isEmpty'):
                    self.need('(');self.need(')');left=('string_empty',left)
                elif self.take('equals'):
                    self.need('(');right=self.expr();self.need(')');left=('string_equals',left,right)
                elif self.take('replace'):
                    self.need('(');old=self.expr();self.need(',');new=self.expr();self.need(')');left=('string_replace',left,old,new)
                elif self.take('contains'):
                    self.need('(');right=self.expr();self.need(')');left=('string_contains',left,right)
                elif self.take('startsWith'):
                    self.need('(');right=self.expr();self.need(')');left=('string_starts_with',left,right)
                elif self.take('endsWith'):
                    self.need('(');right=self.expr();self.need(')');left=('string_ends_with',left,right)
                elif self.take('indexOf'):
                    self.need('(');right=self.expr();self.need(')');left=('string_index_of',left,right)
                elif self.take('lastIndexOf'):
                    self.need('(');right=self.expr();self.need(')');left=('string_last_index_of',left,right)
                else:self.err('unsupported String method')
                continue
            if self.peek() not in OPS:break
            p,op=OPS[self.peek()]
            if p<minimum:break
            if p in (30,40) and compared:self.err('chained comparison unsupported')
            self.pop();left=('binary',op,left,self.expr(p+1))
            compared |= p in (30,40)
        if self.lang=='java' and minimum<=5 and self.take('?'):
            yes=self.expr();self.need(':');no=self.expr(5)
            left=('conditional',left,yes,no)
        return left
    always_returns = staticmethod(always_returns)
    has_declaration = staticmethod(has_declaration)

    def java_for_update(self):
        prefix=self.take('++') or self.take('--')
        if prefix:
            op=self.tokens[self.i-1].text;name=self.resolved_variable(self.name());sign='+' if op=='++' else '-'
            return ('set',name,None,('binary',sign,('var',name),('literal','int32',1)))
        name=self.resolved_variable(self.name())
        if self.take('++') or self.take('--'):
            op=self.tokens[self.i-1].text;sign='+' if op=='++' else '-';value=('binary',sign,('var',name),('literal','int32',1))
        elif self.take('+=') or self.take('-='):
            op=self.tokens[self.i-1].text;value=('binary','+' if op=='+=' else '-',('var',name),self.expr())
        elif self.take('='):value=self.expr()
        else:self.err('expected a simple Java for-loop update')
        return ('set',name,None,value)
    def rust_output(self):
        method=self.pop();self.need('!');self.need('(')
        if method=='println' and self.take(')'):
            self.end();return ('print',('literal','str',''))
        pattern=self.pop()
        if not pattern.startswith('"'):self.err('expected a Rust print format literal')
        if pattern=='"{}"':
            self.need(',')
            value=('literal','str',string(self.pop())) if self.peek().startswith('"') else self.expr()
            self.take(',')
        else:
            value=string(pattern)
            if '{' in value or '}' in value:self.err('Rust output supports a literal or one {} placeholder')
            value=('literal','str',value)
            self.take(',')
        self.need(')');self.end();return ('print' if method=='println' else 'write',value)
    def stmt(self):
        x=self.peek();r=self.lang=='rust'
        if x=='{' and self.lang=='java':return self.block()
        if self.lang=='java':
            if x in ('++','--'):
                op=self.pop();name=self.resolved_variable(self.name());self.end()
                return ('set',name,None,('binary','+' if op=='++' else '-',('var',name),('literal','int32',1)))
            start=self.i
            try:name=self.name()
            except Unsupported:self.i=start
            else:
                if self.peek() in ('++','--','+=','-='):
                    op=self.pop();name=self.resolved_variable(name)
                    if op in ('++','--'):value=('binary','+' if op=='++' else '-',('var',name),('literal','int32',1))
                    else:value=('binary','+' if op=='+=' else '-',('var',name),self.expr())
                    self.end();return ('set',name,None,value)
                self.i=start
        if self.lang=='java' and self.take('do'):
            self.loop_stack.append('do')
            try:body=self.block()
            finally:self.loop_stack.pop()
            self.need('while');self.need('(');cond=self.expr();self.need(')');self.need(';')
            return ('do_while',cond,body)
        if self.lang=='java' and self.take('for'):
            self.need('(')
            self.variable_aliases.append({})
            self.loop_stack.append('for')
            try:
                prefix=[]
                if self.peek() in T['java'] or self.peek()=='var':
                    source_type=self.peek()
                    element_type=None if self.take('var') else self.typ()
                    element_name=self.name()
                    if self.take(':'):
                        if element_type not in (None,'int'):self.err('enhanced for requires an integer array')
                        array=self.expr();self.need(')')
                        item=self.java_declare(element_name,source_type)
                        return native_array_foreach(array, self.synthetic_variable('foreach_array'),
                                                    self.synthetic_variable('foreach_index'), item, self.embedded_statement())
                    name=self.java_declare(element_name,source_type if element_type!='list' else None)
                    self.need('=');prefix.append(('decl',name,element_type,self.expr()));self.need(';')
                elif not self.take(';'):
                    prefix.append(self.java_for_update());self.need(';')
                if self.take(';'):cond=('literal','bool',True)
                else:cond=self.expr();self.need(';')
                update=None if self.peek()==')' else self.java_for_update()
                self.need(')');body=self.embedded_statement()
            finally:self.loop_stack.pop();self.variable_aliases.pop()
            return prefix + [('while', cond, with_loop_update(body, update))]
        if self.lang=='java' and self.take('switch'):
            self.need('(');selector=self.expr();self.need(')')
            if selector[0]!='var' or selector[1] not in (self.java_int_names|self.java_string_names):self.err('Java switch selector must be an int or String variable')
            self.need('{');cases=[];default=None;labels=set();self.loop_stack.append('switch')
            try:
                while not self.take('}'):
                    if self.take('case'):
                        label=self.expr()
                        if label[0]=='unary' and label[1]=='-' and label[2][0]=='literal' and label[2][1] in ('int','int32'):label=('literal',label[2][1],-label[2][2])
                        if label[0]!='literal' or label[1] not in ('int','int32','str'):self.err('switch labels must be integer or string literals')
                        if label[2] in labels:self.err('duplicate switch case')
                        labels.add(label[2]);self.need(':');body=[];terminated=False
                    elif self.take('default'):
                        if default is not None:self.err('duplicate default label')
                        self.need(':');label=None;body=[];terminated=False
                    else:self.err('expected case or default label')
                    while self.peek() not in ('case','default','}'):
                        if self.take('break'):
                            self.end();terminated=True;break
                        node=self.stmt();body.extend(node if isinstance(node,list) else [node])
                    if self.has_declaration(body):self.err('switch case declarations are unsupported')
                    if not terminated and not self.always_returns(body):self.err('each switch case must end with break or return')
                    if label is None:default=body
                    else:cases.append((label,body))
            finally:self.loop_stack.pop()
            if not cases and default is None:self.err('switch requires at least one case')
            fallback=default or []
            for label,body in reversed(cases):
                condition=('string_equals',selector,label) if label[1]=='str' else ('binary','==',selector,label)
                fallback=[('if',condition,body,fallback)]
            return fallback
        if x in ('if','while'):
            self.pop()
            if not r:self.need('(')
            c=self.expr()
            if not r:self.need(')')
            if x=='while':self.loop_stack.append('while')
            try:b=self.embedded_statement() if self.lang=='java' else self.block()
            finally:
                if x=='while':self.loop_stack.pop()
            if x=='while':return ('while',c,b)
            other=[]
            if self.take('else'):
                other=self.embedded_statement() if self.lang=='java' else [self.stmt()] if self.peek()=='if' else self.block()
            return ('if',c,b,other)
        if x in ('break','continue'):
            if x=='break' and (not self.loop_stack or self.loop_stack[-1]=='switch'):self.err('break must end a switch case directly or occur in a loop')
            if x=='continue' and not any(kind in ('while','do','for') for kind in self.loop_stack):self.err('continue outside loop')
            self.pop();self.end();return (x,)
        if self.take('return'):
            if self.cmain and self.peek()=='0' and self.tokens[self.i+1].text==';':
                self.pop();statement=('return',('literal','int',0))
            else:statement=self.return_expression()
            self.end();return statement
        if self.lang=='java' and self.take('System'):
            self.need('.')
            if self.take('arraycopy'):
                self.need('(');args=self.args();self.end()
                if len(args)!=5:self.err('System.arraycopy requires five arguments')
                return native_array_copy(args, self.synthetic_variable)
            self.need('out');self.need('.')
            method=self.pop()
            if method not in ('println','print'):self.err('only System.out.print and println are supported')
            self.need('(')
            if method=='println' and self.take(')'):
                self.end();return ('print',('literal','str',''))
            if self.peek().startswith("'"):
                v=('literal','str',java_text(self.pop()))
            else:v=self.expr()
            self.need(')');self.end();return ('print' if method=='println' else 'write',v)
        if self.lang=='java' and self.peek()=='Arrays' and self.tokens[self.i+1].text=='.':
            self.pop()
            if (not self.java_arrays_imported or self.class_name=='Arrays' or 'Arrays' in self.java_parameter_names
                    or any('Arrays' in scope for scope in self.variable_aliases)):
                self.err('java.util.Arrays binding required')
            self.need('.');member=self.pop();self.need('(')
            args=tuple(self.args());self.end()
            if member=='fill' and len(args)==2:return native_array_fill(*args, self.synthetic_variable)
            if member=='sort' and len(args)==1:return ('portable_mutation','list_sort',args)
            self.err('unsupported Arrays mutation signature')
        if self.lang in ('c','cpp') and self.take('printf'):
            for t in ('(','"%"','PRId64','"\\n"',',','(','int64_t',')','('):self.need(t)
            v=self.expr();self.need(')');self.need(')');self.end();return ('print',v)
        if self.lang in ('c','cpp') and self.take('puts'):
            self.need('(');value=self.pop()
            if not value.startswith('"'):self.err('puts requires a supported string literal')
            self.need(')');self.end();return ('print',('literal','str',string(value)))
        if self.lang=='cpp' and self.take('std'):
            self.need('::');self.need('cout');self.need('<<')
            value=('literal','str',string(self.pop())) if self.peek().startswith('"') else self.expr()
            newline=self.take('<<')
            if newline:self.need('std');self.need('::');self.need('endl')
            self.end();return ('print' if newline else 'write',value)
        if r and x in ('print','println') and self.tokens[self.i+1].text=='!':return self.rust_output()
        if r and self.take('let'):
            m=self.take('mut');n=self.name();t=self.typ() if self.take(':') else None
            if m:self.mutable.add(n)
            k='decl'
        elif self.lang=='java' and self.take('var'):
            n=self.java_declare(self.name(),'var');k='decl';t=None
        elif not r and x in T[self.lang]:
            source_type=x;t=self.typ();n=self.name();k='decl'
            if self.lang=='java':n=self.java_declare(n,source_type if t!='list' else None)
        else:
            n=self.name();t=None;k='set'
            if self.lang=='java':n=self.resolved_variable(n)
            if r and n not in self.mutable:self.err('assignment to immutable variable')
            if self.lang=='java' and self.take('['):
                index=self.expr();self.need(']')
                op=self.pop()
                if op in ('++','--','+=','-='):
                    value=('literal','int32',1) if op in ('++','--') else self.expr()
                    self.end();return native_array_update(n,index,op[0],value,self.synthetic_variable('array_index'),
                                                          self.synthetic_variable('array_previous'))
                if op!='=':self.err('expected array assignment or update')
                value=self.expr();self.end();return ('native_store',n,index,value)
        if k=='set' and self.peek() in ('++','--','+=','-=','*=','/=','%=') and self.lang in ('c','cpp','rust'):
            op=self.pop();value=('literal','int',1) if op in ('++','--') else self.expr()
            self.end();return (k,n,t,('binary',op[0],('var',n),value))
        self.need('=');v=self.expr();self.end();return (k,n,t,v)
    def params(self):
        a=[];self.need('(')
        if self.take(')'):return a
        if self.lang in ('c','cpp') and self.take('void'):self.need(')');return a
        while True:
            if self.lang=='rust':
                m=self.take('mut');n=self.name();self.need(':');t=self.typ()
                if m:self.mutable.add(n)
            else:
                source_type=self.peek();t=self.typ();n=self.name()
                if self.lang=='java':self.java_parameter_names.add(n)
                if self.lang=='java' and source_type=='int' and t=='int32':self.java_int_names.add(n)
                if self.lang=='java' and source_type=='String':self.java_string_names.add(n)
            a.append((n,t))
            if not self.take(','):break
        self.need(')');return a
    def program(self):
        j=self.lang=='java';r=self.lang=='rust'
        if j:
            self.java_preamble()
            self.java_class_header()
        if r:self.rust_crate_preamble()
        end='}' if j else '<eof>'
        while self.peek()!=end:
            self.reset_member()
            if j:
                public = self.java_static_member()
                if self.take('void'):
                    if not public:self.err('Java main must be public')
                    self.need('main');self.java_main_parameters();self.entry(self.block());continue
            if r:
                if self.rust_item_visibility():continue
                self.need('fn')
                if self.take('main'):self.need('(');self.need(')');self.entry(self.block());continue
                n=self.name();a=self.params();self.need('->');t=self.typ()
            else:
                private=not j and self.take('static')
                if self.lang in ('c','cpp') and self.take('int'):
                    if private:self.err('main cannot have a linkage modifier')
                    self.entry(self.c_main_body());continue
                t=self.typ();n=self.name();a=self.params()
            self.funcs.append((n,a,t,self.function_body()))
        if j:self.need('}')
        if self.main is None:self.err('missing main')
        self.need('<eof>');return self

def translate_brace(source,lang,target,*,optimize_ir=True):
    if lang in ('c','cpp'):
        from workspace import UnitParser
        parsed=UnitParser(source,lang).program()
        if not parsed.has_main:raise Unsupported('missing main')
        if parsed.protos:
            raise Unsupported('unresolved native prototypes require a workspace: '+', '.join(sorted(parsed.protos)))
    else:
        parsed=BraceParser(source,lang).program()
    ir=TypedIR({'entry':parsed},'entry')
    if optimize_ir:
        from optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)
