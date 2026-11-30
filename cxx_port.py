"""Clang-checked compatibility lowering from a C translation unit to C++17."""

import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from frontend import Unsupported


QUOTED_INCLUDE = re.compile(rb'[ \t]*#[ \t]*include[ \t]*"([^"\r\n]+)"[ \t\r\n]*')
LEXICAL_SPAN = re.compile(rb'/\*.*?\*/|//[^\r\n]*|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', re.S)
VOID_POINTER = re.compile(r'(?:const )?void \*(?:const)?')
FUNCTION_POINTER = re.compile(r'\(\s*\*[^)]*\)\s*\(')


def _line(number, path, root):
    name = json.dumps(path.relative_to(root).as_posix(), ensure_ascii=False)
    return f'#line {number} {name}\n'.encode('utf-8')


def _with_local_headers(path, root, parents=()):
    if path in parents:
        raise Unsupported(f'cyclic quoted header include: {path.relative_to(root).as_posix()}')
    raw = path.read_bytes()
    if parents and re.search(rb'(?m)^\s*#\s*pragma\s+once\b', raw):
        raise Unsupported(f'quoted header uses #pragma once: {path.relative_to(root).as_posix()}')

    def hide_comments(match):
        token = match[0]
        return re.sub(rb'[^\r\n]', b' ', token) if token.startswith((b'//', b'/*')) else token

    visible = LEXICAL_SPAN.sub(hide_comments, raw).splitlines(keepends=True)
    source = [_line(1, path, root)]
    for number, (original, line) in enumerate(zip(raw.splitlines(keepends=True), visible, strict=True), 1):
        match = QUOTED_INCLUDE.fullmatch(line)
        if not match:
            source.append(original)
            continue
        if not QUOTED_INCLUDE.fullmatch(original):
            raise Unsupported(f'comments on a quoted header include: {path.name}:{number}')
        relative = Path(match[1].decode('utf-8'))
        header = (path.parent / relative).resolve()
        if relative.anchor or not header.is_relative_to(root):
            raise Unsupported(f'quoted header outside source directory: {relative}')
        if not header.is_file():
            raise Unsupported(f'quoted header missing: {header.relative_to(root).as_posix()}')
        source.extend((_with_local_headers(header, root, (*parents, path)), _line(number + 1, path, root)))
    return b''.join(source).rstrip(b'\r\n') + b'\n'


def _check(compiler, cwd, name, *, c_ast=False):
    flags = ['-std=c11', '-Xclang', '-ast-dump=json'] if c_ast else ['-std=c++17']
    try:
        result = subprocess.run([compiler, *flags, '-fsyntax-only', '-fno-color-diagnostics', name],
                                cwd=cwd, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired as error:
        raise Unsupported(f'{Path(compiler).stem} exceeded the validation timeout') from error
    if result.returncode:
        errors = result.stderr.decode('utf-8', errors='replace').splitlines()
        first = next((line for line in errors if 'error:' in line), '') or '\n'.join(errors[:2])
        language = 'C input' if c_ast else 'C++ output'
        raise Unsupported(f'{language} rejected by {Path(compiler).stem}: {first or result.returncode}')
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


def _cast_wrapper(node):
    kind = node.get('kind')
    if kind == 'CharacterLiteral':
        # A narrow C character constant has type int, including under sizeof.
        if node.get('type', {}).get('qualType') == 'int':
            return 'static_cast<int>(', ')'
        return None
    if kind != 'ImplicitCastExpr' or node.get('castKind') != 'BitCast':
        return None
    operand, = node['inner']
    before = operand['type']['qualType']
    after = node['type']['qualType']
    if VOID_POINTER.fullmatch(before) and after.endswith('*') and not VOID_POINTER.fullmatch(after):
        return f'static_cast<{after}>(', ')'
    if VOID_POINTER.fullmatch(after) and FUNCTION_POINTER.search(before):
        if operand.get('castKind') == 'FunctionToPointerDecay':
            return f'reinterpret_cast<{after}>(static_cast<{before}>(', '))'
        return f'reinterpret_cast<{after}>(', ')'
    return None


def _rewrite(raw, ast, filename):
    stack = [node for node in ast['inner']
             if 'offset' in node.get('loc', {}) and 'includedFrom' not in node['loc']]
    edits = {}
    while stack:
        node = stack.pop()
        stack.extend(node.get('inner', ()))
        wrapper = _cast_wrapper(node)
        if wrapper is None:
            continue
        extent = _range(node, filename)
        if extent is None:
            continue
        start, end = extent
        if not 0 <= start < end <= len(raw) or edits.get(extent, wrapper) != wrapper:
            raise Unsupported('conflicting C++ casts for a shared macro spelling')
        edits[extent] = wrapper

    # Wrappers may be nested. Insert close tokens before opens at a shared boundary.
    events, open_spans = [], []
    for (start, end), (prefix, suffix) in sorted(edits.items(), key=lambda item: (item[0][0], -item[0][1])):
        while open_spans and start >= open_spans[-1]:
            open_spans.pop()
        if open_spans and end > open_spans[-1]:
            raise Unsupported('overlapping C++ casts in macro expansion')
        open_spans.append(end)
        events.extend(((start, 1, -end, prefix), (end, 0, -start, suffix)))
    output, offset = [], 0
    for position, _, _, text in sorted(events):
        output.extend((raw[offset:position], text.encode('utf-8')))
        offset = position
    output.append(raw[offset:])
    return b''.join(output)


def translate_cxx(source):
    clang, clangxx = shutil.which('clang'), shutil.which('clang++')
    if not clang or not clangxx:
        raise Unsupported('--cxx-port requires clang and clang++ on PATH')
    source = Path(source).resolve()
    expanded = _with_local_headers(source, source.parent)
    with TemporaryDirectory(prefix='migrator-cxx-') as directory:
        work = Path(directory)
        c_file = work / 'input.c'
        c_file.write_bytes(expanded)
        ast = _check(clang, work, c_file.name, c_ast=True)
        cpp = _rewrite(expanded, ast, c_file.name)
        cpp_file = work / 'output.cpp'
        cpp_file.write_bytes(cpp)
        _check(clangxx, work, cpp_file.name)
    return cpp
