"""Clang-checked compatibility lowering from a C translation unit to C++17."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from adapter_catalogs.cpp import KEYWORDS
from universal_migrator.io import is_linked, json_bytes, source_path, write_new_directory

QUOTED_INCLUDE = re.compile(rb'[ \t]*#[ \t]*include[ \t]*"([^"\r\n]+)"[ \t\r\n]*')
ANGLE_INCLUDE = re.compile(rb'[ \t]*#[ \t]*include[ \t]*<([^>\r\n]+)>[ \t\r\n]*')
LEXICAL_SPAN = re.compile(rb'/\*.*?\*/|//[^\r\n]*|"(?:[^"\\]*(?:\\.[^"\\]*)*)"|\'(?:[^\'\\]*(?:\\.[^\'\\]*)*)\'', re.S)
REGISTER_TOKEN = re.compile(LEXICAL_SPAN.pattern + rb'|(?P<keyword>\bregister\b)', re.S)
BOOLEAN_TOKEN = re.compile(LEXICAL_SPAN.pattern + rb'|(?P<c_bool>\b_Bool\b)', re.S)
PRAGMA_ONCE = re.compile(rb'[ \t]*#[ \t]*pragma[ \t]+once[ \t]*')
LINE_MARKER = re.compile(rb'# (\d+) ("(?:[^"\\]*(?:\\.[^"\\]*)*)")(.*)')
INCLUDE_MARKER = b' /* clang -E -dI */'
DECLARATION_END = re.compile(rb'(?:\s|/\*.*?\*/|//[^\r\n]*)*;', re.S)
ENUM_TYPE = re.compile(r'enum [A-Za-z_][A-Za-z_0-9]*')
VOID_POINTER = re.compile(r'(?:(?:const|volatile)\s+)*void\s*\*(?:\s*(?:const|volatile|restrict))*')
FUNCTION_POINTER = re.compile(r'\(\s*\*[^)]*\)\s*\(')
COMMAND_DEFINE = re.compile(r'([A-Za-z_][A-Za-z_0-9]*)(?:=(-?(?:0|[1-9][0-9]*)(?:[uU]?[lL]{0,2})|"(?:[^"\\]*(?:\\.[^"\\]*)*)"|[A-Za-z_0-9+.-]+))?')
CXX17_KEYWORDS = KEYWORDS - {'char8_t', 'co_await', 'co_return', 'co_yield', 'concept', 'consteval', 'constinit', 'requires'}
C_VALUE_DECLARATIONS = {'FunctionDecl', 'ParmVarDecl', 'VarDecl'}
C_TYPE_DECLARATIONS = {'RecordDecl', 'TypedefDecl', 'FieldDecl'}
PROMOTING_BINARY = {'+', '-', '*', '/', '%', '&', '|', '^', '<<', '>>', '<', '<=', '>', '>=', '==', '!=', '&&', '||'}
C_STANDARDS = {'c99', 'c11', 'c17', 'gnu99', 'gnu11', 'gnu17'}
_C_GUARD_RE = re.compile(r'#\s*ifndef\s+([A-Za-z_][A-Za-z_0-9]*)')
_C_DEFINED_GUARD_RE = re.compile(r'#\s*if\s+!\s*defined\s*\(\s*([A-Za-z_][A-Za-z_0-9]*)\s*\)')
_C_DIRECTIVE_RE = re.compile(r'#\s*([A-Za-z_][A-Za-z_0-9]*)\b.*')
_C_ENDIF_RE = re.compile(r'#\s*endif')
_COMPAT_ERROR_CLS: type[ValueError] | None = None


class CxxPortError(ValueError):
    """Error raised when a C translation unit cannot be safely ported to C++."""

    def __new__(cls, *args):
        if cls is CxxPortError:
            # Preserve isinstance(..., legacy.frontend.Unsupported) for existing
            # callers/tests when that module is already loaded, without importing it.
            legacy_mod = sys.modules.get('universal_migrator.legacy.frontend')
            legacy_exc = getattr(legacy_mod, 'Unsupported', None) if legacy_mod is not None else None
            if (isinstance(legacy_exc, type) and issubclass(legacy_exc, ValueError)
                    and not issubclass(cls, legacy_exc)):
                global _COMPAT_ERROR_CLS
                if _COMPAT_ERROR_CLS is None or not issubclass(_COMPAT_ERROR_CLS, legacy_exc):
                    _COMPAT_ERROR_CLS = type('CxxPortError', (CxxPortError, legacy_exc), {})
                return ValueError.__new__(_COMPAT_ERROR_CLS, *args)
        return ValueError.__new__(cls, *args)


Unsupported = CxxPortError


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _c_include_guard(lines):
    """Recognize a whole-header include guard while preserving line numbers."""
    if not lines:
        return None
    visible = [(number, raw) for number, raw in lines if raw.strip()]
    if len(visible) < 3:
        return None
    start = visible[0][1].strip()
    guard = _C_GUARD_RE.fullmatch(start) or _C_DEFINED_GUARD_RE.fullmatch(start)
    if not guard or not re.fullmatch(r'#\s*define\s+' + re.escape(guard[1]), visible[1][1].strip()):
        return None
    depth = 1
    for line, raw in visible[2:]:
        raw = raw.strip()
        directive = _C_DIRECTIVE_RE.fullmatch(raw)
        if not directive:
            continue
        kind = directive[1]
        if kind in ('if', 'ifdef', 'ifndef'):
            depth += 1
        elif kind == 'endif':
            depth -= 1
            if depth == 0:
                if line == visible[-1][0] and _C_ENDIF_RE.fullmatch(raw):
                    return guard[1], {visible[0][0], visible[1][0], line}
                return None
        elif depth == 1 and kind in ('else', 'elif', 'elifdef', 'elifndef'):
            return None
    return None


def _native_include_dirs(root: Path, names):
    """Validate and resolve project-relative include directories under ``root``."""
    if not isinstance(names, (tuple, list)):
        raise CxxPortError('include_dirs must be an array of relative paths')
    directories = []
    for name in names:
        if not isinstance(name, str) or not name or Path(name).anchor:
            raise CxxPortError('include directory must be project-relative')
        directory = (root / name).resolve()
        if not directory.is_relative_to(root) or not directory.is_dir():
            raise CxxPortError(f'missing or outside include directory: {name}')
        directories.append(directory)
    return tuple(directories)


@dataclass(frozen=True)
class UnitOptions:
    include_dirs: tuple = ()
    defines: tuple = ()
    standard: str = 'c11'
    flags: tuple = ()


class _MacroSpellingError(Unsupported):
    pass


def project_definitions(defines):
    if not isinstance(defines, (tuple, list)):
        raise Unsupported('C build definitions must be an array of strings')
    definitions = {}
    for item in defines:
        match = COMMAND_DEFINE.fullmatch(item) if isinstance(item, str) else None
        if not match or match[1] in definitions:
            raise Unsupported(f'invalid or duplicate C build definition: {item!r}')
        definitions[match[1]] = match[2] or '1'
    return definitions


def _line(number, path, root):
    name = json.dumps(path.relative_to(root).as_posix(), ensure_ascii=False)
    return f'#line {number} {name}\n'.encode('utf-8')


def _hide_comments(match):
    token = match[0]
    return re.sub(rb'[^\r\n]', b' ', token) if token.startswith((b'//', b'/*')) else token


_MAX_HEADER_BYTES = 4 * 1024 * 1024
_MAX_EXPANDED_BYTES = 16 * 1024 * 1024


def _with_local_headers(path, root, snapshots, include_dirs, parents=(), _budget=None):
    if _budget is None:
        _budget = [0]
    if path not in snapshots:
        if is_linked(path.lstat()) or not path.is_file():
            raise Unsupported(f'header must be a regular unlinked file: {path.name}')
        with path.open('rb') as stream:
            raw_bytes = stream.read(_MAX_HEADER_BYTES + 1)
        if len(raw_bytes) > _MAX_HEADER_BYTES:
            raise Unsupported(f'header exceeds {_MAX_HEADER_BYTES} byte limit: {path.name}')
        snapshots[path] = raw_bytes
    raw = snapshots[path]
    _budget[0] += len(raw)
    if _budget[0] > _MAX_EXPANDED_BYTES:
        raise Unsupported('expanded C header graph exceeds 16 MiB safety bound')
    visible = LEXICAL_SPAN.sub(_hide_comments, raw).splitlines(keepends=True)
    significant = [(i, line.strip()) for i, line in enumerate(visible, 1) if line.strip()]
    once = [i for i, line in significant if PRAGMA_ONCE.fullmatch(line)] if parents else []
    label = path.relative_to(root).as_posix()
    if once and (len(once) != 1 or significant[0][0] != once[0]):
        raise Unsupported(f'{label}: #pragma once must precede the header body')
    sentinel = ('UM_CPORT_HEADER_' + _sha256_hex(label.encode('utf-8'))).encode('ascii') if once else None
    if path in parents:
        guard = _c_include_guard([(i, line.decode('ascii', errors='replace')) for i, line in significant])
        condition = sentinel or (guard[0].encode('ascii') if guard else None)
        message = b'#error active recursive project include\n'
        # Clang evaluates the surrounding condition. A guarded back edge is
        # empty only when its guard is actually set at that point.
        return b'#ifndef ' + condition + b'\n' + message + b'#endif\n' if condition else message
    source = []
    if sentinel:
        source.append(b'#ifndef ' + sentinel + b'\n#define ' + sentinel + b'\n')
    source.append(_line(1, path, root))
    for number, (original, line) in enumerate(zip(raw.splitlines(keepends=True), visible, strict=True), 1):
        if once and number == once[0]:
            source.append(b'\n')
            continue
        quoted = QUOTED_INCLUDE.fullmatch(line)
        match = quoted or ANGLE_INCLUDE.fullmatch(line)
        if not match:
            source.append(original)
            continue
        relative = Path(match[1].decode('utf-8'))
        search = (path.parent, *include_dirs) if quoted else include_dirs
        for directory in search:
            header = (directory / relative).resolve()
            if relative.anchor or not header.is_relative_to(root):
                raise Unsupported(f'quoted header outside source directory: {relative}')
            if header.is_file():
                break
        else:
            # An absent project header may be in an inactive branch or be a
            # system header written with quotes. Let Clang resolve this case.
            source.append(original)
            continue
        pattern = QUOTED_INCLUDE if quoted else ANGLE_INCLUDE
        if not pattern.fullmatch(LEXICAL_SPAN.sub(_hide_comments, original)):
            raise Unsupported(f'{label}:{number}: project include spans a multiline comment')
        source.extend((_with_local_headers(header, root, snapshots, include_dirs, (*parents, path), _budget),
                       _line(number + 1, path, root)))
    if sentinel:
        source.append(b'\n#endif\n')
    return b''.join(source).rstrip(b'\r\n') + b'\n'


def _check(compiler, cwd, name, *, standard=None, options=(), cxx_standard=17):
    c_ast = standard is not None
    flags = [f'-std={standard}', '-Xclang', '-ast-dump=json'] if c_ast else [f'-std=c++{cxx_standard}']
    try:
        result = subprocess.run([compiler, *flags, *options, '-fsyntax-only', '-fno-color-diagnostics', name],
                                cwd=cwd, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired as error:
        raise Unsupported(f'{Path(compiler).stem} exceeded the validation timeout') from error
    if result.returncode:
        errors = result.stderr.decode('utf-8', errors='replace').splitlines()
        details = '\n'.join(line for line in errors if 'error:' in line or 'note:' in line)[:520]
        details = details or '\n'.join(errors[:2])
        language = 'C input' if c_ast else 'C++ output'
        raise Unsupported(f'{language} rejected by {Path(compiler).stem}: {details or result.returncode}')
    return json.loads(result.stdout) if c_ast else None


def _range(node, filename):
    extent = node.get('range', {})
    start, end = extent.get('begin', {}), extent.get('end', {})
    if ('spellingLoc' in start) != ('spellingLoc' in end):
        return None
    start, end = start.get('spellingLoc', start), end.get('spellingLoc', end)
    for location in (start, end):
        if ('offset' not in location or 'includedFrom' in location
                or ('file' in location and Path(location['file']).name != filename)):
            return None
    return start['offset'], end['offset'] + end['tokLen']


def _enum_values(ast):
    """Record values from unambiguous named enum definitions in this translation unit."""
    values = {}
    ambiguous = set()
    pending = list(ast.get('inner', ()))
    while pending:
        node = pending.pop()
        children = node.get('inner', ())
        pending.extend(children)
        name = node.get('name')
        if node.get('kind') != 'EnumDecl' or not name:
            continue
        constants = [child for child in children if child.get('kind') == 'EnumConstantDecl']
        if not constants:
            continue
        key = 'enum ' + name
        if key in values:
            ambiguous.add(key)
            continue
        members = set()
        current = -1
        for constant in constants:
            initializers = constant.get('inner', ())
            if initializers:
                value = next((child.get('value') for child in initializers if child.get('kind') == 'ConstantExpr'), None)
                current = int(value) if value is not None else None
            elif current is not None:
                current += 1
            if current is not None:
                members.add(current)
        values[key] = members
    return {name: members for name, members in values.items() if name not in ambiguous}


def _constant_integer(node):
    if node.get('kind') in ('IntegerLiteral', 'ConstantExpr') and 'value' in node:
        return int(node['value'])
    if node.get('kind') in ('ParenExpr', 'UnaryOperator') and len(node.get('inner', ())) == 1:
        sign = node.get('opcode', '+')
        value = _constant_integer(node['inner'][0]) if sign in ('+', '-') else None
        return -value if value is not None and sign == '-' else value
    return None


def _cast_wrapper(node, parent, enum_values):
    kind = node.get('kind')
    if kind == 'CharacterLiteral':
        # In these contexts C++ already promotes char to the C integer type.
        if parent.get('kind') == 'BinaryOperator' and parent.get('opcode') in PROMOTING_BINARY:
            return None
        if parent.get('kind') == 'UnaryOperator' and parent.get('opcode') in ('+', '-', '~', '!'):
            return None
        # A narrow C character constant has type int, including under sizeof.
        if node.get('type', {}).get('qualType') == 'int':
            return 'static_cast<int>(', ')'
        return None
    if kind != 'ImplicitCastExpr':
        return None
    after = node['type']['qualType']
    if node.get('castKind') == 'ArrayToPointerDecay' and after == 'char *':
        operand, = node['inner']
        if (operand.get('kind') == 'StringLiteral'
                and not parent.get('type', {}).get('qualType', '').startswith('const char *')):
            # C's narrow string literals decay to char*. Their storage remains non-writable.
            return 'const_cast<char *>(', ')'
    if node.get('castKind') == 'IntegralCast' and ENUM_TYPE.fullmatch(after):
        operand, = node['inner']
        if _constant_integer(operand) in enum_values.get(after, ()):
            return f'static_cast<{after}>(', ')'
    if node.get('castKind') != 'BitCast':
        return None
    operand, = node['inner']
    before = operand['type']['qualType']
    if VOID_POINTER.fullmatch(before) and after.endswith('*') and not VOID_POINTER.fullmatch(after):
        return f'static_cast<{after}>(', ')'
    if VOID_POINTER.fullmatch(after) and FUNCTION_POINTER.search(before):
        if operand.get('castKind') == 'FunctionToPointerDecay':
            return f'reinterpret_cast<{after}>(static_cast<{before}>(', '))'
        return f'reinterpret_cast<{after}>(', ')'
    return None


def _register_span(raw, node, filename):
    if node.get('kind') not in ('VarDecl', 'ParmVarDecl') or node.get('storageClass') != 'register':
        return None
    extent = _range(node, filename)
    location = node.get('loc', {})
    location = location.get('spellingLoc', location)
    end = location.get('offset', -1)
    if not extent or not extent[0] < end <= extent[1]:
        return None
    if any(child.get('kind') == 'AsmLabelAttr' for child in node.get('inner', ())):
        raise Unsupported('explicit register bindings require target-specific lowering')
    matches = [match.span() for match in REGISTER_TOKEN.finditer(raw, extent[0], end) if match.lastgroup == 'keyword']
    return matches[0] if len(matches) == 1 else None


def _walk(nodes):
    pending = list(nodes)
    while pending:
        node = pending.pop()
        yield node
        pending.extend(node.get('inner', ()))


def _macro_transformations(ast):
    """Find expansion sites where clang reports token pasting or stringification."""
    sites = set()
    for node in _walk(ast.get('inner', ())):
        extent = node.get('range', {})
        for location in (node.get('loc', {}), extent.get('begin', {}), extent.get('end', {})):
            spelling = location.get('spellingLoc', {})
            expansion = location.get('expansionLoc', {})
            if spelling.get('file') == '<scratch space>' and 'offset' in expansion:
                if 'includedFrom' not in expansion:
                    sites.add(expansion['offset'])
    return sites


def _keyword_span(raw, node, filename, transformed, keywords):
    if node.get('kind') == 'DeclRefExpr':
        declaration = node.get('referencedDecl', {})
        location = node.get('range', {}).get('begin', {})
    else:
        declaration = node
        location = node.get('loc', {})
    name = declaration.get('name')
    if declaration.get('kind') not in C_VALUE_DECLARATIONS | C_TYPE_DECLARATIONS or name not in keywords:
        return None
    spelling = location.get('spellingLoc', location)
    if 'includedFrom' in spelling or (spelling.get('file') not in (None, '<scratch space>')
                                      and Path(spelling['file']).name != filename):
        return None
    expansion = location.get('expansionLoc')
    if expansion and (not expansion.get('isMacroArgExpansion') or expansion.get('offset') in transformed):
        raise Unsupported(f'cannot rename C++ keyword {name} in a transforming macro expansion')
    if node.get('kind') == 'FunctionDecl' and any(child.get('kind') in ('PredefinedExpr', 'AsmLabelAttr')
                                                  for child in _walk(node.get('inner', ()))):
        raise Unsupported(f'cannot rename C++ keyword {name} when its function name is observed')
    start = spelling.get('offset')
    token = name.encode('ascii')
    if start is None or spelling.get('tokLen') != len(token) or raw[start:start + len(token)] != token:
        raise Unsupported(f'cannot locate the C identifier {name} for C++ renaming')
    return (start, start + len(token)), name


def _identifier_prefix(units):
    prefix = 'um_cport_'
    while any(prefix.encode('ascii') in raw for raw in units):
        prefix += '_'
    return prefix


def _function_linkages(raw, declarations, filename):
    """Keep the C linker names when the generated unit is compiled as C++."""
    functions = [node for node in declarations if node.get('kind') == 'FunctionDecl']
    internal = {node.get('name') for node in functions if node.get('storageClass') == 'static'}
    ends = {}
    definitions = set()
    for node in functions:
        if (node.get('name') in internal or node.get('name') == 'main'
                or node.get('isImplicit')):
            continue
        locations = (node['range']['begin'], node['range']['end'])
        extent = _range(node, filename)
        if extent is None or any('spellingLoc' in loc for loc in locations):
            raise _MacroSpellingError('C function linkage requires an expanded declaration')
        start, end = extent
        ends[start] = max(end, ends.get(start, 0))
        if any(child.get('kind') == 'CompoundStmt' for child in node.get('inner', ())):
            definitions.add(start)
    for node in declarations:
        if node.get('kind') == 'VarDecl' and (extent := _range(node, filename)) and extent[0] in ends:
            start, end = extent
            ends[start] = max(end, ends[start])
    for start, end in ends.items():
        if start not in definitions:
            terminator = DECLARATION_END.match(raw, end)
            if terminator is None:
                raise _MacroSpellingError('cannot locate the end of a C function declaration')
            end = terminator.end()
        yield start, end


def _global_linkages(raw, declarations, filename):
    globals_by_start = {}
    functions = {extent[0] for node in declarations if node.get('kind') == 'FunctionDecl'
                 if (extent := _range(node, filename)) is not None}
    for node in declarations:
        if node.get('kind') != 'VarDecl' or node.get('storageClass') == 'static' or node.get('isImplicit'):
            continue
        extent = _range(node, filename)
        if extent is None:
            raise _MacroSpellingError('C global linkage requires an expanded declaration')
        start, end = extent
        if start in functions:
            continue
        qual = node['type'].get('desugaredQualType',node['type']['qualType'])
        needs_extern = (node.get('storageClass') != 'extern'
                        and (qual.endswith(' const') or ' const[' in qual
                             or (qual.startswith('const ') and '*' not in qual)))
        old_end, old_extern = globals_by_start.get(start, (0, False))
        globals_by_start[start] = max(old_end, end), old_extern or needs_extern
    for start, (end, needs_extern) in globals_by_start.items():
        terminator = DECLARATION_END.match(raw, end)
        if terminator is None:
            raise _MacroSpellingError('cannot locate the end of a C global declaration')
        yield start, terminator.end(), 'extern ' if needs_extern else ''


def _rewrite(raw, ast, filename, prefix, *, projected=False, cxx_standard=17):
    declarations = [node for node in ast['inner']
                    if 'offset' in node.get('loc', {}) and 'includedFrom' not in node['loc']]
    stack = [(node, {}) for node in declarations]
    edits = {}
    replacements = {}
    renamed = {}
    type_keywords = set()
    keywords = CXX17_KEYWORDS if cxx_standard == 17 else KEYWORDS
    enum_values = _enum_values(ast)
    transformations = _macro_transformations(ast)
    while stack:
        node, parent = stack.pop()
        if projected and node.get('castKind') == 'NullToPointer':
            extent = _range(node, filename)
            if extent is None:
                raise Unsupported('cannot locate a projected C null pointer conversion')
            # C permits an integer constant expression or (void *)0 here.
            # Preserve the resolved pointer type for C++ overload resolution.
            replacements[extent] = f"static_cast<{node['type']['qualType']}>(nullptr)"
            continue
        context = parent if node.get('kind') == 'ParenExpr' else node
        stack.extend((child, context) for child in node.get('inner', ()))
        storage = _register_span(raw, node, filename)
        if storage:
            replacements[storage] = ''
        keyword = _keyword_span(raw, node, filename, transformations, keywords)
        if keyword:
            span, name = keyword
            replacement = renamed.setdefault(name, prefix + name)
            replacements[span] = replacement
            if node.get('kind') in C_TYPE_DECLARATIONS:
                type_keywords.add(name)
        wrapper = _cast_wrapper(node, parent, enum_values)
        if wrapper is None:
            continue
        extent = _range(node, filename)
        if extent is None:
            continue
        expansion = node['range']['begin'].get('expansionLoc', {})
        if expansion.get('isMacroArgExpansion') and expansion.get('offset') in transformations:
            raise _MacroSpellingError('cannot insert a C++ cast into a transforming macro argument')
        start, end = extent
        if not 0 <= start < end <= len(raw) or edits.get(extent, wrapper) != wrapper:
            raise Unsupported('conflicting C++ casts for a shared macro spelling')
        edits[extent] = wrapper

    # Clang JSON has declaration locations for fields and tags but omits some
    # source type locations, including designated initializer field names.
    # Rewrite their project token spellings consistently across the unit, while
    # keeping angle-bracket includes and preprocessor control lines untouched.
    if type_keywords:
        keyword_pattern = re.compile(r'\b(?:' + '|'.join(re.escape(k) for k in sorted(type_keywords)) + r')\b')
        def _rename_type(text):
            return keyword_pattern.sub(lambda m: renamed[m[0]], text)
        for span_key, value in list(replacements.items()):
            if value.startswith('static_cast<') and value.endswith('>(nullptr)'):
                replacements[span_key] = 'static_cast<' + _rename_type(value[12:-10]) + '>(nullptr)'
        for span_key, (opening, closing) in list(edits.items()):
            edits[span_key] = (_rename_type(opening), closing)
    names = sorted(type_keywords | {'restrict'})
    protected = (
        rb'(?m)^[ \t]*#[ \t]*include[ \t]*<[^>\r\n]*>'
        rb'|^[ \t]*#[ \t]*(?:pragma|line|error|warning|ifdef|ifndef|endif|undef)\b[^\r\n]*'
        rb'|' + LEXICAL_SPAN.pattern
    )
    tokens = re.compile(protected + rb'|(?P<name>\b(?:' + b'|'.join(n.encode() for n in names) + rb')\b)', re.S)
    for match in tokens.finditer(raw):
        if match.lastgroup == 'name':
            name = match[0].decode('ascii')
            replacements[match.span()] = '__restrict' if name == 'restrict' else renamed[name]

    # Wrappers may be nested. Insert close tokens before opens at a shared boundary.
    events, open_spans = [], []
    for (start, end), (opening, closing) in sorted(edits.items(), key=lambda item: (item[0][0], -item[0][1])):
        while open_spans and start >= open_spans[-1]:
            open_spans.pop()
        if open_spans and end > open_spans[-1]:
            raise Unsupported('overlapping C++ casts in macro expansion')
        open_spans.append(end)
        events.extend(((start, 1, -end, opening, start), (end, 0, -start, closing, end)))
    events.extend((start, 2, end, text, end) for (start, end), text in replacements.items())
    linkage_declarations = list(declarations)
    for node in ast['inner']:
        if node.get('kind') == 'FunctionDecl':
            expansion = node.get('loc', {}).get('expansionLoc', {})
            if 'offset' in expansion and 'includedFrom' not in expansion:
                linkage_declarations.append(node)
    for start, end in _function_linkages(raw, linkage_declarations, filename):
        events.extend(((start, 1, -end, 'extern "C" { ', start), (end, 0, -start, ' }', end)))
    for start, end, storage in _global_linkages(raw, declarations, filename):
        events.extend(((start, 1, -end, 'extern "C" { ' + storage, start), (end, 0, -start, ' }', end)))
    output, offset = [], 0
    for position, _, _, text, resume in sorted(events):
        if position < offset:
            raise Unsupported('overlapping C++ source edits')
        output.extend((raw[offset:position], text.encode('utf-8')))
        offset = resume
    output.append(raw[offset:])
    return b''.join(output), renamed


def _toolchain():
    clang, clangxx = shutil.which('clang'), shutil.which('clang++')
    if not clang or not clangxx:
        raise Unsupported('--cxx-port requires clang and clang++ on PATH')
    return clang, clangxx


def _project_preprocessed(clang, work, name, standard, flags):
    """Keep expanded project code and the live system directives for that code."""
    try:
        result = subprocess.run([clang, f'-std={standard}', *flags, '-E', '-dI', '-dD', name],
                                cwd=work, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired as error:
        raise Unsupported('Clang preprocessor exceeded the validation timeout') from error
    if result.returncode:
        diagnostic = result.stderr.decode('utf-8', errors='replace').splitlines()
        raise Unsupported('Clang preprocessor rejected macro projection: ' + '\n'.join(diagnostic[:2]))
    active = False
    source, spellings = [], []
    for line in result.stdout.splitlines():
        marker = LINE_MARKER.fullmatch(line)
        if marker:
            number, label, flags = marker.groups()
            attributes = flags.split()
            active = b'3' not in attributes and not label.startswith(b'"<')
            if active:
                if b'1' in attributes:
                    raise Unsupported('macro projection encountered an unsnapshotted user header')
                source.append(b'#line ' + number + b' ' + label)
            continue
        if active:
            if line.startswith(b'#include') and line.endswith(INCLUDE_MARKER):
                line = line[:-len(INCLUDE_MARKER)]
            source.append(line)
            if line.strip():
                spellings.append(line.strip())
    return b'\n'.join(source) + b'\n', spellings


def _translate_cxx(expanded, toolchain, prefix, standard='c11', flags=(), *, force_projection=False, cxx_standard=17):
    clang, clangxx = toolchain
    with TemporaryDirectory(prefix='migrator-cxx-') as directory:
        work = Path(directory)
        c_file = work / 'input.c'
        c_file.write_bytes(expanded)
        projected = force_projection
        if not projected:
            ast = _check(clang, work, c_file.name, standard=standard, options=flags)
            try:
                cpp, renamed = _rewrite(expanded, ast, c_file.name, prefix, cxx_standard=cxx_standard)
            except _MacroSpellingError:
                projected = True
        if projected:
            prepared, spellings = _project_preprocessed(clang, work, c_file.name, standard, flags)
            c_file.write_bytes(prepared)
            _, repeated = _project_preprocessed(clang, work, c_file.name, standard, flags)
            if repeated != spellings:
                raise Unsupported('Clang macro projection changed the preprocessed C source')
            ast = _check(clang, work, c_file.name, standard=standard, options=flags)
            cpp, renamed = _rewrite(prepared, ast, c_file.name, prefix, projected=True, cxx_standard=cxx_standard)
            if renamed and prefix.encode('ascii') in prepared:
                raise Unsupported('macro projection produced a conflicting C++ identifier prefix')
            # C's stdbool macro has already expanded into the C keyword. Keep
            # preprocessor directives and quoted spellings intact.
            cpp = b''.join(line if line.lstrip().startswith(b'#') else BOOLEAN_TOKEN.sub(
                lambda token: b'bool' if token.lastgroup == 'c_bool' else token[0], line)
                for line in cpp.splitlines(keepends=True))
        cpp_file = work / 'output.cpp'
        cpp_file.write_bytes(cpp)
        _check(clangxx, work, cpp_file.name, options=flags, cxx_standard=cxx_standard)
    return cpp, renamed, projected


def translate_cxx(source, *, cxx_standard=17):
    if cxx_standard not in (17,20):
        raise Unsupported('C++ port standard must be 17 or 20')
    source = Path(source).resolve()
    expanded = _with_local_headers(source, source.parent, {}, ())
    return _translate_cxx(expanded, _toolchain(), _identifier_prefix((expanded,)),cxx_standard=cxx_standard)[0]


def migrate_cxx_workspace(root, output, sources, *, include_dirs=(), defines=(), cxx_standard=17):
    """Translate explicit C translation units together against the same header snapshots."""
    root, output = Path(root).resolve(), Path(output)
    sources = tuple(sources)
    if not root.is_dir() or output.resolve().is_relative_to(root) or not sources:
        raise Unsupported('C++ port requires a source directory, explicit units and an external output directory')
    if output.exists():
        raise FileExistsError(f'output already exists: {output}')
    if any(not isinstance(name, str) for name in sources) or len(set(sources)) != len(sources):
        raise Unsupported('invalid or duplicate C translation unit')
    options = UnitOptions(include_dirs, defines)
    artifacts, report = render_cxx_units(root, dict.fromkeys(sources, options), cxx_standard=cxx_standard)
    report.update(include_dirs=list(include_dirs), defines=list(defines))
    artifacts['migration.json'] = json_bytes(report)
    write_new_directory(output, artifacts)
    return report


def render_cxx_units(root, sources, *, cxx_standard=17):
    """Convert selected input snapshots using each unit's build settings."""
    if cxx_standard not in (17, 20):
        raise Unsupported('C++ port standard must be 17 or 20')
    seen = set()
    tools = _toolchain()
    artifacts, snapshots, expanded, renamed, macro_projected = {}, {}, {}, {}, []
    for name, options in sorted(sources.items()):
        unit = source_path(root, name, {'.c'}, seen)
        if options.standard not in C_STANDARDS:
            raise Unsupported(f'{name}: unsupported C standard {options.standard}')
        directories = _native_include_dirs(root, options.include_dirs)
        definitions = project_definitions(options.defines)
        preamble = ''.join(f'#define {symbol} {value}\n' for symbol, value in definitions.items()).encode('ascii')
        try:
            expanded[unit.relative_to(root).as_posix()] = (
                preamble + _with_local_headers(unit, root, snapshots, directories), options)
        except Unsupported as error:
            raise Unsupported(f'{name}: {error}') from error
    prefix = _identifier_prefix(tuple(data for data, _ in expanded.values()))
    def emit(name, *, force_projection=False):
        data, options = expanded[name]
        try:
            return _translate_cxx(data, tools, prefix, options.standard, options.flags,
                                  force_projection=force_projection, cxx_standard=cxx_standard)
        except Unsupported as error:
            raise Unsupported(f'{name}: {error}') from error
    rendered = {name: emit(name) for name in expanded}
    if any(projected for _, _, projected in rendered.values()):
        # C preprocessing removes C++-only linkage guards. Every reconstructed
        # unit must see the same language view of its shared declarations.
        rendered = {name: value if value[2] else emit(name, force_projection=True)
                    for name, value in rendered.items()}
    for name, (cpp, names, projected) in rendered.items():
        artifacts[Path(name).with_suffix('.cpp').as_posix()] = cpp
        renamed.update(names)
        if projected:
            macro_projected.append(name)
    report = {'format': 'cxx-port-workspace-v1', 'cxx_standard': cxx_standard,
              'inputs': {path.relative_to(root).as_posix(): _sha256_hex(data) for path, data in sorted(snapshots.items())},
              'outputs': {path: _sha256_hex(data) for path, data in artifacts.items()}, 'renamed_identifiers': renamed,
              'macro_projected_units': macro_projected}
    return artifacts, report
