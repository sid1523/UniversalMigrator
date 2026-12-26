"""Tokens and source preprocessing for C, C++, Java and Rust."""
import re

from universal_migrator.legacy.frontend import Token, Unsupported

LEX=re.compile(r'''[ \t]+|[A-Za-z_][A-Za-z_0-9]*|(?:[0-9]+\.(?!\.)[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)'|==|!=|<=|>=|&&|\|\||->|::|[+*/%<>=!.,:;(){}\[\]&?@#^|~-]''')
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
RUST_STRING_FRAGMENT = re.compile(r'([^"\\]*(?:\\.[^"\\]*)*)("|\\?$)')
_NON_NL_RE = re.compile(r'[^\n]')
_ENDIF_RE = re.compile(r'#\s*endif')
_IDENT_FULL_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_SIMPLE_INT_RE = re.compile(r'[+-]?(?:0|[1-9][0-9]*)')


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
        return _NON_NL_RE.sub(' ', value) if value.startswith(('/*', '//')) else value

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
                if line == visible[-1][0] and _ENDIF_RE.fullmatch(raw):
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
        elif assumed_undefined is not None and _IDENT_FULL_RE.fullmatch(expression):
            negate, name, numeric = False, expression, True
        else:
            raise Unsupported(f'line {line}: unsupported preprocessor directive: #{op} {expression}')
    else:
        name = expression
        negate = op == 'ifndef'
        if not _IDENT_FULL_RE.fullmatch(name):
            raise Unsupported(f'line {line}: invalid preprocessor feature name: {name}')
    if name == '__cplusplus':
        defined = lang == 'cpp'
    elif name in macros:
        defined = macros[name] is not None
        if numeric and defined:
            value = ''.join(macros[name])
            if not _SIMPLE_INT_RE.fullmatch(value):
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
    out=[];lines=(text.replace('\r\n','\n').replace('\r','\n') if '\r' in text else text).split('\n');comment_depth=0;comment_start=None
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
        n_raw = len(raw)
        ws_chars = ' \t\f\v' if c_family else ' \t\f'
        while p < n_raw:
            ch = raw[p]
            if comment_depth:
                if lang=='rust' and ch == '/' and raw.startswith('/*',p):comment_depth+=1;p+=2;continue
                if ch == '*' and raw.startswith('*/',p):comment_depth-=1;p+=2;continue
                p+=1;continue
            if ch in ws_chars:
                p+=1
                while p < n_raw and raw[p] in ws_chars:
                    p+=1
                continue
            if ch == '/':
                if raw.startswith('//',p):break
                if raw.startswith('/*',p):
                    comment_depth=1;comment_start=(line,p+1);p+=2;continue
            if ((ch in '+-' and lang!='rust' and p+1<n_raw and raw[p+1]==ch)
                    or (ch in '+-*/%' and p+1<n_raw and raw[p+1]=='=')
                    or (ch=='<' and lang=='cpp' and p+1<n_raw and raw[p+1]=='<')):
                out.append(Token(raw[p:p+2],line,p+1,p+3));p+=2;continue
            if lang=='rust' and ch=='.':
                out.append(Token('.',line,p+1,p+2));p+=1;continue
            m=LEX.match(raw,p)
            if m is None and lang == 'rust' and ch == '"':
                token, line, raw, p = rust_multiline_string(source_lines, line, raw, p)
                n_raw = len(raw)
                out.append(token)
                continue
            if not m:raise Unsupported(f'line {line}:{p+1}: unsupported character {ch!r}')
            tok_text = m[0]
            end_p = m.end()
            replacement = macros.get(tok_text)
            if replacement is None:
                out.append(Token(tok_text,line,p+1,end_p+1))
            else:
                col = p+1
                end_col = end_p+1
                for token in replacement:
                    out.append(Token(token,line,col,end_col))
            p=end_p
    if conditionals:raise Unsupported('unterminated preprocessor conditional')
    if comment_depth:raise Unsupported(f'line {comment_start[0]}:{comment_start[1]}: unterminated block comment')
    return out+[Token('<eof>',len(lines)+(1 if lines[-1] else 0))]
