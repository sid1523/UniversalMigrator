"""C# tokenization and UTF-16 string literal decoding."""
import re

from universal_migrator.legacy.frontend import Token, Unsupported

_DIGITS = r'[0-9](?:_*[0-9])*'
_EXPONENT = rf'[eE][+-]?{_DIGITS}'
_INTEGER = rf'{_DIGITS}[lL]?'
_DOUBLE = rf'(?:(?:{_DIGITS})?\.{_DIGITS}(?:{_EXPONENT})?[dD]?|{_DIGITS}{_EXPONENT}[dD]?|{_DIGITS}[dD])'
_TOKEN = re.compile(
    rf'''[A-Za-z_][A-Za-z_0-9]*|{_DOUBLE}|{_INTEGER}|'''
    r'''\+\+|--|\+=|-=|==|!=|<=|>=|&&|\|\||=>|\?\?|\?\.|::|[+*/%<>=!.,:;(){}\[\]?&|^-]'''
)
_NEWLINE = re.compile(r'\r\n|[\r\n\x85\u2028\u2029]')
_NEWLINE_CHARS = '\r\n\x85\u2028\u2029'
_HSPACE_CHARS = ' \t\v\f'
_STRING_START = re.compile(r'(?:\$@|@\$|\$|@)?"')
_CHARACTER = re.compile(r"'(?:[^'\\\r\n\x85\u2028\u2029]|\\[^\r\n\x85\u2028\u2029])*'")
_STRING_ESCAPE = re.compile(r'\\(?:x[0-9a-fA-F]{1,4}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)')
_SIMPLE_ESCAPES = {
    "'": "'", '"': '"', '\\': '\\', '0': '\0', 'a': '\a', 'b': '\b',
    'e': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v',
}


def _comment_end(text, pos):
    if text.startswith('//', pos):
        newline = _NEWLINE.search(text, pos + 2)
        return newline.end() if newline else len(text)
    if text.startswith('/*', pos):
        end = text.find('*/', pos + 2)
        if end == -1:
            raise Unsupported('unterminated C# block comment')
        return end + 2
    return None


def _interpolation_end(text, pos):
    """Find the closing brace while respecting quotes and comments in an expression."""
    depth = 0
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch == '/':
            comment = _comment_end(text, pos)
            if comment is not None:
                pos = comment
                continue
        if ch in '"$@':
            prefix = _STRING_START.match(text, pos)
            if prefix:
                pos, _ = _scan_string(text, prefix)
                continue
        if ch == "'":
            character = _CHARACTER.match(text, pos)
            if character:
                pos = character.end()
                continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            if not depth:
                return pos
            depth -= 1
        pos += 1
    raise Unsupported('unterminated C# interpolation')


def _scan_string(text, prefix):
    """Return the end of a quoted token and its text and expression spans."""
    head = prefix[0]
    verbatim = '@' in head
    interpolated = '$' in head
    pos = chunk_start = prefix.end()
    n = len(text)
    if not verbatim and text.startswith('""', pos):
        raise Unsupported('C# raw string literals are unsupported')
    parts = []
    while pos < n:
        char = text[pos]
        if char == '"':
            if verbatim and pos + 1 < n and text[pos + 1] == '"':
                pos += 2
                continue
            parts.append((False, text[chunk_start:pos]))
            return pos + 1, parts
        if not verbatim:
            if char in _NEWLINE_CHARS:
                raise Unsupported('newline in regular C# string')
            if char == '\\':
                if pos + 1 == n or text[pos + 1] in _NEWLINE_CHARS:
                    raise Unsupported('invalid C# string escape')
                pos += 2
                continue
        if interpolated and (char == '{' or char == '}'):
            if pos + 1 < n and text[pos + 1] == char:
                pos += 2
                continue
            if char == '}':
                raise Unsupported('unescaped closing brace in C# interpolation')
            end = _interpolation_end(text, pos + 1)
            parts.append((False, text[chunk_start:pos]))
            parts.append((True, text[pos + 1:end]))
            pos = chunk_start = end + 1
            continue
        pos += 1
    raise Unsupported('unterminated C# string literal')


def lex_csharp(text):
    """Tokenize the supported C# subset and preserve line/column diagnostics."""
    text = text.removeprefix('\ufeff')
    line_starts = [0] + [match.end() for match in _NEWLINE.finditer(text)]
    num_lines = len(line_starts)
    line_idx = 1
    out = []
    pos = 0
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch in _HSPACE_CHARS:
            pos += 1
            while pos < n and text[pos] in _HSPACE_CHARS:
                pos += 1
            continue
        if ch in _NEWLINE_CHARS:
            if ch == '\r' and pos + 1 < n and text[pos + 1] == '\n':
                pos += 2
            else:
                pos += 1
            continue
        start = pos
        while line_idx < num_lines and line_starts[line_idx] <= start:
            line_idx += 1
        line = line_idx
        col = start - line_starts[line - 1] + 1
        try:
            if ch == '/':
                comment = _comment_end(text, pos)
                if comment is not None:
                    pos = comment
                    continue
            prefix = _STRING_START.match(text, pos) if ch in '"$@' else None
            if prefix:
                pos, _ = _scan_string(text, prefix)
            else:
                match = _CHARACTER.match(text, pos) if ch == "'" else _TOKEN.match(text, pos)
                if not match:
                    raise Unsupported(f'unsupported C# character {ch!r}')
                pos = match.end()
        except Unsupported as err:
            raise Unsupported(f'line {line}:{col}: {err}') from err
        out.append(Token(text[start:pos], line, col, col + pos - start))
    eof_line = num_lines + (line_starts[-1] != n)
    return out + [Token('<eof>', eof_line)]


def _decode_string_segment(segment, *, verbatim, interpolated):
    def replace_escape(match):
        sequence = match[0][1:]
        if len(sequence) > 1:
            value = int(sequence[1:], 16)
            if value <= 0x10FFFF:
                return chr(value)
        elif sequence in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[sequence]
        raise Unsupported('invalid C# string escape ' + repr(match[0]))

    if interpolated:
        segment = segment.replace('{{', '{').replace('}}', '}')
    decoded = segment.replace('""', '"') if verbatim else _STRING_ESCAPE.sub(replace_escape, segment)
    if '\0' in decoded:
        raise Unsupported('NUL in C# strings is outside the portable subset')
    try:
        # C# strings contain UTF-16 code units. Normalize a valid escaped
        # surrogate pair to the same scalar as its direct Unicode spelling.
        return decoded.encode('utf-16-le', 'surrogatepass').decode('utf-16-le')
    except UnicodeDecodeError as err:
        raise Unsupported('unpaired UTF-16 surrogate in C# string') from err
