"""Deterministic Layer-2 cleanup and runtime tree-shaking for ``ts-python`` outputs.

Provides:
- ``strip_redundant_parens_and_wrappers``: AST-verified removal of redundant
  outer parentheses (e.g. ``if js_truthy((x < y)):`` -> ``if js_truthy(x < y):``,
  ``((expr))`` -> ``(expr)``), nested ``js_str(js_str(x))`` -> ``js_str(x)``,
  and literal ``js_str("...")`` -> ``"..."``.
- ``prune_unused_imports``: AST-based removal of unused imports (including
  unused symbols in ``from js_rt import (...)`` and unused stdlib imports like
  ``asyncio`` / ``math``).
- ``tree_shake_js_rt``: Transitive reachability tree-shaker that emits only
  the definitions and imports in ``js_rt.py`` actually needed by the generated
  user Python files.
- ``clean_python_layer2``: Optional Layer-2 cleanup pass integrating
  ``compiler_pipeline.routes.egraph_polish.polish_expressions_detailed`` where
  sound and syntax-verified.
"""
from __future__ import annotations

import ast
import io
import tokenize
from typing import Any


def _ast_equivalent(src_a: str, src_b: str) -> bool:
    try:
        return ast.dump(ast.parse(src_a)) == ast.dump(ast.parse(src_b))
    except SyntaxError:
        return False


def _fold_js_str_calls(source: str) -> str:
    """Fold ``js_str(js_str(x))`` -> ``js_str(x)`` and ``js_str("lit")`` -> ``"lit"``.

    Only applied when the transformed module remains AST-valid and keeps exact
    semantics (``js_str`` returns ``str`` unchanged).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source

    lines = source.splitlines(keepends=True)
    starts: list[int] = []
    pos = 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln)

    def _span(node: ast.AST) -> tuple[int, int] | None:
        ln0 = getattr(node, "lineno", None)
        c0 = getattr(node, "col_offset", None)
        ln1 = getattr(node, "end_lineno", None)
        c1 = getattr(node, "end_col_offset", None)
        if None in (ln0, c0, ln1, c1):
            return None
        if ln0 < 1 or ln1 < 1 or ln0 > len(lines) or ln1 > len(lines):
            return None
        s = starts[ln0 - 1] + len(lines[ln0 - 1].encode("utf-8")[:c0].decode("utf-8"))
        e = starts[ln1 - 1] + len(lines[ln1 - 1].encode("utf-8")[:c1].decode("utf-8"))
        return s, e

    replacements: list[tuple[int, int, str]] = []

    def _visit(node: ast.AST) -> None:
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "js_str"
            and len(node.args) == 1
            and not node.keywords
        ):
            inner = node.args[0]
            # js_str("literal") -> "literal"
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                outer_span = _span(node)
                inner_span = _span(inner)
                if outer_span is not None and inner_span is not None:
                    replacements.append((outer_span[0], outer_span[1], source[inner_span[0]:inner_span[1]]))
                    return
            # js_str(js_str(x)) -> js_str(x) (recurse into inner first only via return False)
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Name)
                and inner.func.id == "js_str"
                and len(inner.args) == 1
                and not inner.keywords
            ):
                outer_span = _span(node)
                inner_span = _span(inner)
                if outer_span is not None and inner_span is not None:
                    replacements.append((outer_span[0], outer_span[1], source[inner_span[0]:inner_span[1]]))
                    return
        for child in ast.iter_child_nodes(node):
            _visit(child)

    _visit(tree)
    if not replacements:
        return source

    replacements.sort(key=lambda r: (r[0], -r[1]))
    out = source
    last_end = len(out) + 1
    applied = False
    for s, e, rep in reversed(replacements):
        if e <= last_end:
            out = out[:s] + rep + out[e:]
            last_end = s
            applied = True
    if not applied:
        return source
    try:
        ast.parse(out)
    except SyntaxError:
        return source
    return out


def _strip_single_arg_call_and_double_parens(source: str) -> str:
    """Remove redundant ``((...))`` and ``js_truthy((...))`` outer parentheses.

    Every accepted edit is verified by exact ``ast.dump`` equality against the
    original module, guaranteeing zero change to Python semantics or precedence.
    """
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError):
        return source

    lines = source.splitlines(keepends=True)
    starts: list[int] = []
    pos = 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln)

    def _offset(rc: tuple[int, int]) -> int:
        return starts[rc[0] - 1] + rc[1]

    # Map matching paren token indices.
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for idx, tok in enumerate(tokens):
        if tok.type == tokenize.OP and tok.string == "(":
            stack.append(idx)
        elif tok.type == tokenize.OP and tok.string == ")" and stack:
            open_idx = stack.pop()
            pairs[open_idx] = idx

    def _is_significant(tok: tokenize.TokenInfo) -> bool:
        return tok.type not in (
            tokenize.NL,
            tokenize.COMMENT,
            tokenize.ENCODING,
        )

    # Identify candidate paren pairs (open_idx, close_idx) whose removal is redundant.
    drop_indices: set[int] = set()

    def _has_top_level_comma_or_gen(open_idx: int, close_idx: int) -> bool:
        depth = 0
        for j in range(open_idx + 1, close_idx):
            t = tokens[j]
            if t.type == tokenize.OP:
                if t.string in ("(", "[", "{"):
                    depth += 1
                elif t.string in (")", "]", "}"):
                    depth -= 1
                elif t.string == "," and depth == 0:
                    return True
            elif depth == 0 and t.type == tokenize.NAME and t.string in ("for", "yield"):
                return True
        return False

    for open_idx, close_idx in sorted(pairs.items()):
        # Skip multi-line groups to avoid breaking line continuation.
        if tokens[open_idx].start[0] != tokens[close_idx].end[0]:
            continue
        # Skip tuples / generator expressions / empty parens.
        if open_idx + 1 >= close_idx or _has_top_level_comma_or_gen(open_idx, close_idx):
            continue

        # Case 1: double parens `(( ... ))` -> drop inner pair if outer wraps only inner.
        inner_open = open_idx + 1
        while inner_open < close_idx and not _is_significant(tokens[inner_open]):
            inner_open += 1
        inner_close = close_idx - 1
        while inner_close > inner_open and not _is_significant(tokens[inner_close]):
            inner_close -= 1
        if (
            inner_open < inner_close
            and tokens[inner_open].type == tokenize.OP
            and tokens[inner_open].string == "("
            and pairs.get(inner_open) == inner_close
            and not _has_top_level_comma_or_gen(inner_open, inner_close)
        ):
            # Drop the OUTER pair only if inner is not a tuple/genexpr (checked above).
            # Dropping inner is even safer because outer may be a call's argument parens!
            drop_indices.add(inner_open)
            drop_indices.add(inner_close)
            continue

        # Case 2: single-arg call with redundant inner parens `js_truthy((a >= b))`
        #         already handled by Case 1 above! Also handle `return (x)` or `= (a - b)`
        #         for `js_truthy` / `return` / simple top-level assignments if needed.
        prev_idx = open_idx - 1
        while prev_idx >= 0 and not _is_significant(tokens[prev_idx]):
            prev_idx -= 1
        next_idx = close_idx + 1
        while next_idx < len(tokens) and not _is_significant(tokens[next_idx]):
            next_idx += 1
        if prev_idx >= 0 and next_idx < len(tokens):
            prev_tok = tokens[prev_idx]
            next_tok = tokens[next_idx]
            # Handle `if (cond):`, `elif (cond):`, `while (cond):`, `return (expr)`.
            if (
                prev_tok.type == tokenize.NAME
                and prev_tok.string in ("if", "elif", "while")
                and next_tok.type == tokenize.OP
                and next_tok.string == ":"
            ):
                # Do not remove if group contains `:=` without outer parens? Actually ast.dump verifies!
                drop_indices.add(open_idx)
                drop_indices.add(close_idx)
            elif (
                prev_tok.type == tokenize.NAME
                and prev_tok.string == "return"
                and next_tok.type in (tokenize.NEWLINE, tokenize.ENDMARKER, tokenize.OP)
                and (next_tok.type != tokenize.OP or next_tok.string == ";")
            ):
                drop_indices.add(open_idx)
                drop_indices.add(close_idx)

    if not drop_indices:
        return source

    # Delete character spans from right to left.
    spans = sorted(
        [(_offset(tokens[i].start), _offset(tokens[i].end)) for i in drop_indices],
        reverse=True,
    )
    candidate = source
    for s, e in spans:
        candidate = candidate[:s] + candidate[e:]

    if _ast_equivalent(source, candidate):
        return candidate

    # Fallback: apply per-pair safely if one candidate changed precedence.
    pair_items = sorted(
        {
            (open_idx, pairs[open_idx])
            for open_idx in pairs
            if open_idx in drop_indices and pairs[open_idx] in drop_indices
        },
        key=lambda p: tokens[p[0]].start,
        reverse=True,
    )
    current = source
    # Recompute token positions cleanly by applying one pair at a time via offset tracking.
    # For determinism and simplicity, test pairs independently on original offsets from right to left.
    for open_idx, close_idx in pair_items:
        s1, e1 = _offset(tokens[open_idx].start), _offset(tokens[open_idx].end)
        s2, e2 = _offset(tokens[close_idx].start), _offset(tokens[close_idx].end)
        if e2 > len(current):
            continue
        trial = current[:s2] + current[e2:]
        trial = trial[:s1] + trial[e1:]
        if _ast_equivalent(current, trial):
            current = trial
    return current


def strip_redundant_parens_and_wrappers(source: str) -> str:
    """Fold trivial ``js_str`` wrappers and strip AST-verified redundant parens."""
    # Fixed-point up to 3 passes (handles nested js_str(js_str("x")) and (((x)))).
    current = source
    for _ in range(3):
        updated = _fold_js_str_calls(current)
        updated = _strip_single_arg_call_and_double_parens(updated)
        if updated == current:
            break
        current = updated
    return current


def _collect_used_names(tree: ast.AST) -> set[str]:
    """Collect all identifier names referenced outside import statements."""
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
    return used


def _format_from_import(module: str, names: list[tuple[str, str | None]]) -> str:
    items = [f"{orig} as {alias}" if alias else orig for orig, alias in names]
    if len(items) <= 4:
        return f"from {module} import {', '.join(items)}\n"
    lines = [f"from {module} import (\n"]
    for i in range(0, len(items), 6):
        chunk = ", ".join(items[i:i + 6])
        lines.append(f"    {chunk},\n")
    lines.append(")\n")
    return "".join(lines)


def prune_unused_imports(source: str) -> str:
    """Remove unused top-level imports deterministically via Python AST."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source

    used = _collect_used_names(tree)
    lines = source.splitlines(keepends=True)
    # Collect edits as (start_line_0, end_line_0_excl, replacement_text).
    edits: list[tuple[int, int, str]] = []

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            if any(alias.name == "*" for alias in node.names):
                continue
            kept: list[tuple[str, str | None]] = []
            for alias in node.names:
                local = alias.asname or alias.name
                if local in used:
                    kept.append((alias.name, alias.asname))
            if len(kept) == len(node.names):
                continue
            if not kept:
                edits.append((node.lineno - 1, node.end_lineno, ""))
            else:
                mod = ("." * node.level) + (node.module or "")
                # Keep deterministic order for js_rt imports.
                if mod == "js_rt":
                    kept.sort(key=lambda pair: pair[0])
                edits.append((node.lineno - 1, node.end_lineno, _format_from_import(mod, kept)))
        elif isinstance(node, ast.Import):
            kept_imp: list[str] = []
            for alias in node.names:
                local = alias.asname or alias.name.split(".", 1)[0]
                if local in used:
                    kept_imp.append(f"{alias.name} as {alias.asname}" if alias.asname else alias.name)
            if len(kept_imp) == len(node.names):
                continue
            if not kept_imp:
                edits.append((node.lineno - 1, node.end_lineno, ""))
            else:
                edits.append((node.lineno - 1, node.end_lineno, f"import {', '.join(kept_imp)}\n"))

    if not edits:
        return source

    edits.sort(key=lambda e: e[0], reverse=True)
    new_lines = list(lines)
    for start, end, rep in edits:
        if rep:
            new_lines[start:end] = [rep]
        else:
            del new_lines[start:end]
    result = "".join(new_lines)
    try:
        ast.parse(result)
    except SyntaxError:
        return source
    return result


def _collect_user_js_rt_roots(user_sources: list[str]) -> set[str] | None:
    """Return set of ``js_rt`` symbols referenced by ``user_sources``.

    Returns ``None`` if any user file uses ``from js_rt import *`` or dynamic
    module access requiring the full runtime.
    """
    roots: set[str] = set()
    for src in user_sources:
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return None
        rt_aliases: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "js_rt":
                for alias in node.names:
                    if alias.name == "*":
                        return None
                    roots.add(alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "js_rt":
                        rt_aliases.add(alias.asname or "js_rt")
        if rt_aliases:
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in rt_aliases:
                    roots.add(node.attr)
                elif isinstance(node, ast.Name) and node.id in rt_aliases:
                    # Check if used as standalone value rather than `rt.attr`.
                    pass
            # If any alias is passed around dynamically (not just attribute access), be conservative.
            attr_value_ids = {
                id(n.value)
                for n in ast.walk(tree)
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in rt_aliases
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and node.id in rt_aliases and id(node) not in attr_value_ids:
                    return None
    return roots


def _defined_names(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        out: list[str] = []
        for tgt in node.targets:
            if isinstance(tgt, ast.Name):
                out.append(tgt.id)
        return out
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _referenced_names(node: ast.AST) -> set[str]:
    refs: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            refs.add(sub.id)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            # Preserve symbols referenced only in forward-ref string annotations.
            pass
    return refs


def tree_shake_js_rt(runtime_source: str, user_sources: list[str]) -> str:
    """Emit only transitively reachable definitions and imports from ``js_rt.py``."""
    roots = _collect_user_js_rt_roots(user_sources)
    if roots is None:
        return runtime_source

    try:
        tree = ast.parse(runtime_source)
    except SyntaxError:
        return runtime_source

    lines = runtime_source.splitlines(keepends=True)

    docstring_text: str | None = None
    future_lines: list[str] = []
    import_nodes: list[tuple[int, ast.stmt, list[tuple[str, str | None]], str | None]] = []
    def_nodes: list[tuple[int, ast.stmt, list[str], set[str]]] = []
    name_to_def_idx: dict[str, int] = {}

    for idx, node in enumerate(tree.body):
        if (
            idx == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            docstring_text = "".join(lines[node.lineno - 1:node.end_lineno])
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            future_lines.append("".join(lines[node.lineno - 1:node.end_lineno]))
            continue
        if isinstance(node, ast.Import):
            aliases = [(a.name, a.asname) for a in node.names]
            import_nodes.append((idx, node, aliases, None))
            continue
        if isinstance(node, ast.ImportFrom):
            aliases = [(a.name, a.asname) for a in node.names]
            mod = ("." * node.level) + (node.module or "")
            import_nodes.append((idx, node, aliases, mod))
            continue
        names = _defined_names(node)
        if not names:
            # Unknown top-level statement (side effects, etc.): fail closed.
            return runtime_source
        refs = _referenced_names(node)
        def_idx = len(def_nodes)
        def_nodes.append((idx, node, names, refs))
        for nm in names:
            name_to_def_idx[nm] = def_idx

    # Transitive reachability closure from user roots (deterministic BFS).
    kept_def_indices: set[int] = set()
    queue: list[int] = sorted({name_to_def_idx[r] for r in roots if r in name_to_def_idx})
    while queue:
        cur = queue.pop(0)
        if cur in kept_def_indices:
            continue
        kept_def_indices.add(cur)
        _orig_idx, _node, _names, refs = def_nodes[cur]
        nxt_indices = sorted({name_to_def_idx[r] for r in refs if r in name_to_def_idx and name_to_def_idx[r] not in kept_def_indices})
        queue.extend(nxt_indices)

    if not kept_def_indices:
        return (docstring_text or '"""Tree-shaken js_rt runtime (no helpers required)."""\n')

    # Determine which imported names are referenced by any kept definition.
    kept_refs: set[str] = set()
    for d_idx in kept_def_indices:
        kept_refs.update(def_nodes[d_idx][3])

    out_parts: list[str] = []
    if docstring_text:
        out_parts.append(docstring_text.rstrip() + "\n")
    for fl in future_lines:
        out_parts.append(fl.rstrip() + "\n")

    imp_lines: list[str] = []
    for _orig_idx, _node, aliases, mod in import_nodes:
        if mod is None:
            for orig, asname in sorted(aliases):
                local = asname or orig.split(".", 1)[0]
                if local in kept_refs:
                    imp_lines.append(f"import {orig} as {asname}" if asname else f"import {orig}")
        else:
            kept_als = sorted(
                (orig, asname) for orig, asname in aliases if (asname or orig) in kept_refs
            )
            if kept_als:
                items = [f"{orig} as {asname}" if asname else orig for orig, asname in kept_als]
                imp_lines.append(f"from {mod} import {', '.join(items)}")
    if imp_lines:
        out_parts.append("\n" + "\n".join(imp_lines) + "\n")

    for d_idx in sorted(kept_def_indices):
        _orig_idx, node, _names, _refs = def_nodes[d_idx]
        decs = getattr(node, "decorator_list", ())
        start_line = min([node.lineno, *(d.lineno for d in decs)]) - 1
        end_line = node.end_lineno
        snippet = "".join(lines[start_line:end_line]).rstrip()
        out_parts.append("\n\n" + snippet + "\n")

    result = "".join(out_parts)
    try:
        compile(result, "js_rt.py", "exec")
    except SyntaxError:
        return runtime_source
    return result


def clean_python_layer2(
    outputs: dict[str, bytes],
    *,
    use_egraph: bool = True,
    require_smt: bool = False,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Apply deterministic Layer-2 cleanup (and optional Z3-verified e-graph polish).

    Returns ``(cleaned_outputs, stats)``.
    """
    runtime_bytes = outputs.get("js_rt.py")
    runtime_src = runtime_bytes.decode("utf-8") if runtime_bytes is not None else None
    runtime_loc_before = sum(1 for ln in (runtime_src or "").splitlines() if ln.strip())

    egraph_counts: dict[str, int] = {}
    egraph_meta: dict[str, Any] = {}
    polish_fn = None
    if use_egraph:
        from compiler_pipeline.routes.egraph_polish import polish_expressions_detailed
        polish_fn = polish_expressions_detailed

    cleaned: dict[str, bytes] = {}
    user_sources: list[str] = []
    for rel in sorted(outputs):
        data = outputs[rel]
        if rel == "js_rt.py" or not rel.endswith(".py"):
            cleaned[rel] = data
            continue
        text = data.decode("utf-8")
        text = strip_redundant_parens_and_wrappers(text)
        if polish_fn is not None:
            polished, counts, meta = polish_fn(text, "python", require_smt=require_smt)
            try:
                compile(polished, rel, "exec")
                text = polished
                for k, v in counts.items():
                    egraph_counts[k] = egraph_counts.get(k, 0) + int(v)
                egraph_meta = meta
            except SyntaxError:
                pass
        text = prune_unused_imports(text)
        compile(text, rel, "exec")
        cleaned[rel] = text.encode("utf-8")
        user_sources.append(text)

    runtime_loc_after = runtime_loc_before
    if runtime_src is not None:
        shaken = tree_shake_js_rt(runtime_src, user_sources)
        compile(shaken, "js_rt.py", "exec")
        cleaned["js_rt.py"] = shaken.encode("utf-8")
        runtime_loc_after = sum(1 for ln in shaken.splitlines() if ln.strip())

    stats: dict[str, Any] = {
        "runtime_loc_before": runtime_loc_before,
        "runtime_loc_after": runtime_loc_after,
        "egraph_counts": egraph_counts,
        "egraph_meta": egraph_meta,
    }
    return cleaned, stats


__all__ = [
    "clean_python_layer2",
    "prune_unused_imports",
    "strip_redundant_parens_and_wrappers",
    "tree_shake_js_rt",
]
