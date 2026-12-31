"""Map engine refusal messages back to accurate ``<file>:<line>:`` locations."""
from __future__ import annotations

import ast
from pathlib import Path
import re

_ALREADY_LOC = re.compile(r"^(.+?):(\d+)(?::\d+)?:\s*(.*)$", re.DOTALL)
_FN_PREFIX = re.compile(r"^(?:source uses constructs this engine does not model:\s*)?([A-Za-z_][A-Za-z0-9_]*):\s*(.+)$", re.DOTALL)
_FMT_SPEC = re.compile(r"unsupported Python format specifier '([^']*)'")
_UNRESOLVED_FN = re.compile(r"unresolved function ([A-Za-z_][A-Za-z0-9_]*)")
_NO_CTOR = re.compile(r"([A-Za-z_][A-Za-z0-9_]*) has no matching constructor")
_NO_METHOD = re.compile(r"type ([A-Za-z_][A-Za-z0-9_]*) has no method ([A-Za-z_][A-Za-z0-9_]*)")
_METHOD_OF = re.compile(r"method ([A-Za-z_][A-Za-z0-9_]*) of a ")
_MEMBER_OF = re.compile(r"member ([A-Za-z_][A-Za-z0-9_]*) of a ")
_FINALLY_CTRL = re.compile(r"finally around a return, break or continue")
_BAD_HANDLER = re.compile(r"a handler for ([A-Za-z_][A-Za-z0-9_]*)")
_BAD_ERR = re.compile(r"an error of the type ([A-Za-z_][A-Za-z0-9_]*)")


def _scope_node(tree: ast.Module, scope_name: str | None) -> ast.AST:
    if not scope_name or scope_name == "main":
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                return node
        return tree
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == scope_name:
            return node
    return tree


def _find_line(tree: ast.Module, message: str, scope_name: str | None = None) -> int | None:
    scope = _scope_node(tree, scope_name)
    search_nodes = [scope, tree] if scope is not tree else [tree]

    if m := _FMT_SPEC.search(message):
        want = m.group(1)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
                    spec = "".join(
                        str(v.value) for v in node.format_spec.values if isinstance(v, ast.Constant)
                    )
                    if spec == want:
                        return getattr(node, "lineno", None)

    for pattern, kind in (
        (_UNRESOLVED_FN, "call"),
        (_NO_CTOR, "call"),
    ):
        if m := pattern.search(message):
            target = m.group(1)
            for root in search_nodes:
                for node in ast.walk(root):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == target:
                        return getattr(node, "lineno", None)

    if m := _NO_METHOD.search(message):
        meth = m.group(2)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.Attribute) and node.attr == meth:
                    return getattr(node, "lineno", None)

    if m := _METHOD_OF.search(message):
        meth = m.group(1)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == meth:
                    return getattr(node, "lineno", None)

    if m := _MEMBER_OF.search(message):
        attr = m.group(1)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.Attribute) and node.attr == attr:
                    return getattr(node, "lineno", None)

    if _FINALLY_CTRL.search(message):
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.Try) and node.finalbody:
                    return getattr(node, "lineno", None)

    if m := _BAD_HANDLER.search(message):
        exc_name = m.group(1)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name) and node.type.id == exc_name:
                    return getattr(node, "lineno", None)

    if m := _BAD_ERR.search(message):
        exc_name = m.group(1)
        for root in search_nodes:
            for node in ast.walk(root):
                if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and isinstance(node.exc.func, ast.Name) and node.exc.func.id == exc_name:
                    return getattr(node, "lineno", None)
                if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name) and node.exc.id == exc_name:
                    return getattr(node, "lineno", None)

    if scope is not tree:
        return getattr(scope, "lineno", None)
    return None


def annotate_refusal(message: str, files: list[Path]) -> str:
    """Ensure a refusal message starts with ``<filename>:<line>:`` pointing at the original source."""
    text = str(message).strip()
    if not files:
        return text
    by_stem = {f.stem: f for f in files}
    by_name = {f.name: f for f in files}
    entry = files[0]

    if len(files) == 1 and (m := re.match(r"(\d+): (.*)", text, re.S)):   # the lowering knows the line, not the file
        return f"{entry.name}:{m.group(1)}: {m.group(2)}"
    if m := _ALREADY_LOC.match(text):
        prefix, line_no, rest = m.group(1), m.group(2), m.group(3)
        matched = by_name.get(Path(prefix).name) or by_stem.get(prefix)
        if matched is not None:
            # Clamp synthetic desugar line numbers past EOF to the file's end? No, keep original line if valid.
            try:
                total = len(matched.read_text(encoding="utf-8-sig").splitlines())
            except OSError:
                total = 0
            ln = int(line_no)
            if total and ln > total:
                ln = total
            return f"{matched.name}:{ln}: {rest}"
        return text

    scope_name: str | None = None
    body = text
    if m := _FN_PREFIX.match(text):
        scope_name, body = m.group(1), m.group(2)

    for src in files:
        try:
            tree = ast.parse(src.read_text(encoding="utf-8-sig"), filename=src.name)
        except (OSError, SyntaxError):
            continue
        lineno = _find_line(tree, text, scope_name) or _find_line(tree, body, None)
        if lineno is not None:
            return f"{src.name}:{lineno}: {text}"
    return f"{entry.name}:1: {text}"
