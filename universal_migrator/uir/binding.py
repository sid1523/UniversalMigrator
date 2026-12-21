"""Conservative recovery for unresolved identifiers within a known scope."""
from __future__ import annotations

from collections.abc import Callable, Collection
from string import ascii_letters, digits

from universal_migrator.uir.nodes import T_ANY, UIRFunc


def _one_edit(left: str, right: str) -> bool:
    """Damerau-Levenshtein distance one, without a distance matrix."""
    if len(left) > len(right):
        left, right = right, left
    if len(right) - len(left) > 1 or left == right:
        return False
    i = 0
    while i < len(left) and left[i] == right[i]:
        i += 1
    if len(left) < len(right):
        return left[i:] == right[i + 1:]
    return (left[i + 1:] == right[i + 1:] or
            (left[i:i + 2] == right[i:i + 2][::-1] and left[i + 2:] == right[i + 2:]))


def _edits(name: str):
    """Enumerate single edits for hash lookups in large symbol tables."""
    for i in range(len(name) + 1):
        before, after = name[:i], name[i:]
        if after:
            yield before + after[1:]
        if len(after) >= 2:
            yield before + after[1] + after[0] + after[2:]
        for char in ascii_letters + digits + "_":
            yield before + char + after
            if after:
                yield before + char + after[1:]


def nearby_names(name: str, scope: Collection[str]) -> list[str]:
    if name in scope or not 4 <= len(name) <= 80 or not name.isascii() or name.startswith("__"):
        return []
    # Bound the number of comparisons by the smaller of the scope and
    # the edit neighborhood. Ordinary exact lookups never enter this path.
    if isinstance(scope, (dict, set, frozenset)) and len(scope) > 128 * len(name):
        candidates = {key for key in _edits(name) if key in scope}
    else:
        candidates = (key for key in scope if _one_edit(name, key))
    return sorted(key for key in candidates if 4 <= len(key) <= 80 and key.isascii()
                  and key.isidentifier() and not key.startswith("__"))


def recover(name: str, scope: Collection[str], records: list, *, kind: str, location: str,
            accepts: Callable[[str], bool] | None = None) -> str:
    """Only repair a single plausible binding. Exact names always win."""
    nearby = nearby_names(name, scope)
    if not nearby:
        return name
    valid = [key for key in nearby if accepts is None or accepts(key)]
    if len(valid) != 1:
        choices = ", ".join((valid or nearby)[:5])
        reason = "ambiguous" if valid else "incompatible"
        raise ValueError(f"{location} {reason} {kind} {name!r}, did you mean {choices}?")
    target, = valid
    records.append({"method": "identifier_correction", "kind": kind, "source": name,
                    "target": target, "location": location, "fidelity": "unverified"})
    return target


def accepts_call(fn: UIRFunc, args: list) -> bool:
    """Check arity, default arguments and available type evidence before recovery."""
    return (len(args) <= len(fn.params)
            and all(p.default is not None for p in fn.params[len(args):])
            and all(compatible(p.ty, a.ty) for p, a in zip(fn.params, args)))


def compatible(expected, actual) -> bool:
    return (expected == T_ANY or actual == T_ANY or expected == actual
            or (expected.is_int and actual.is_int))


def recover_call(name, args, names, functions, hidden, records, location):
    """Match only visible function declarations, before module name mangling."""
    if name in hidden:
        return name

    def accepts(key):
        fn = functions.get(names[key])
        return key not in hidden and fn is not None and accepts_call(fn, args)

    return recover(name, names, records, kind="function", location=location, accepts=accepts)


def bind_c_project(mod):
    """A closed C/C++ project must resolve all direct calls before export pruning."""
    from universal_migrator.uir.closure import local_names, walk_ir
    from universal_migrator.uir.nodes import Call

    functions = {fn.name: fn for fn in mod.functions}
    if len(functions) != len(mod.functions):
        raise ValueError("duplicate function definition in linked project")
    names = {key: key for key in functions}
    reserved = {d.name for d in (*mod.constants, *mod.enums, *mod.structs)}
    for fn in [*mod.functions, None]:
        body = fn.body if fn else mod.main_body
        hidden = None
        for call in walk_ir(body):
            if isinstance(call, Call) and call.callee not in functions:
                if hidden is None:
                    hidden = reserved | local_names(body, fn.params if fn else ())
                call.callee = recover_call(call.callee, call.args, names, functions, hidden, mod.resolutions,
                                           fn.name if fn else "main")
