"""Write Python comprehensions, ``any`` and ``all`` as the loops they stand for, before the tree is read."""
from __future__ import annotations

import ast

# Calls that neither print nor change anything, so that a comprehension may be worked out before them.
_PURE = frozenset({"abs", "all", "any", "bool", "chr", "dict", "enumerate", "float", "int", "len", "list", "max", "min", "ord", "print", "range", "round",
                   "reversed", "set", "sorted", "str", "sum", "tuple", "zip"})
_PURE_METHODS = frozenset({"count", "endswith", "find", "format", "get", "index", "items", "join", "keys", "lower", "lstrip", "replace", "rfind", "rstrip", "split",
                           "startswith", "strip", "upper", "values"})
_TAKES_ALL = frozenset({"sum", "max", "min", "sorted", "list", "tuple"})   # these read a generator to its end
_COMPREHENSIONS = (ast.ListComp, ast.DictComp)


def _quiet(node: ast.AST, inside: ast.AST) -> bool:
    """Whether nothing in ``node`` outside ``inside`` can have an effect that ``inside`` or its reader notices."""
    if node is inside:
        return True
    if isinstance(node, (ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom)):
        return False
    if isinstance(node, ast.Call):
        name = node.func.id in _PURE if isinstance(node.func, ast.Name) else isinstance(node.func, ast.Attribute) and (
            node.func.attr in _PURE_METHODS or (isinstance(node.func.value, ast.Name) and node.func.value.id.startswith("_um_made")))   # a list made here
        if not name:
            return False
    return all(_quiet(child, inside) for child in ast.iter_child_nodes(node))


class _Names(ast.NodeTransformer):
    def __init__(self, names: dict[str, str]) -> None:
        self.names = names

    def visit_Name(self, node: ast.Name) -> ast.Name:
        node.id = self.names.get(node.id, node.id)
        return node


def _by_key(node: ast.AST) -> tuple[str, ast.expr, bool] | None:
    """(the name of an item, its key, whether the largest comes first) of ``sorted(xs, key=..., reverse=True)``, ``min`` and ``max``."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("min", "max", "sorted") and len(node.args) == 1 and node.keywords):
        return None
    given = {k.arg: k.value for k in node.keywords}
    back = given.pop("reverse", None)
    key = given.pop("key", None)
    if given or (back is not None and not (node.func.id == "sorted" and isinstance(back, ast.Constant) and isinstance(back.value, bool))):
        return None
    if key is None:
        return "_um_x", ast.Name("_um_x", ast.Load()), bool(back and back.value)
    if isinstance(key, ast.Name):
        return "_um_x", ast.Call(ast.Name(key.id, ast.Load()), [ast.Name("_um_x", ast.Load())], []), bool(back and back.value)
    a = key.args if isinstance(key, ast.Lambda) else None
    if a is None or len(a.args) != 1 or a.vararg or a.kwarg or a.kwonlyargs or a.defaults or a.posonlyargs:
        return None
    return a.args[0].arg, key.body, bool(back and back.value)


class _Loops:
    def __init__(self) -> None:
        self.count = 0

    def _generator_of(self, node: ast.AST) -> str | None:
        """What reads this generator: ``any``, ``all``, or something that takes a list."""
        if not (isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords and isinstance(node.args[0], ast.GeneratorExp)):
            return None
        if isinstance(node.func, ast.Name):
            return node.func.id if node.func.id in _TAKES_ALL | {"any", "all"} else None
        if isinstance(node.func, ast.Attribute) and node.func.attr == "join":
            first = node.args[0].generators[0]
            plain = (isinstance(first.iter, ast.Call) and isinstance(first.iter.func, ast.Name) and first.iter.func.id == "groupby") or (
                len(first.ifs) == 1 and isinstance(first.ifs[0], ast.Compare) and isinstance(first.ifs[0].ops[0], ast.NotIn))   # the reader knows these two
            return None if plain else "join"
        return None

    def _find(self, node: ast.AST) -> ast.AST | None:
        """The first comprehension that is always worked out, in the order Python does it."""
        if isinstance(node, _COMPREHENSIONS) or self._generator_of(node) or _by_key(node) is not None:
            return node
        if isinstance(node, (ast.Lambda, ast.GeneratorExp, ast.SetComp)):
            return None
        children = [node.test] if isinstance(node, ast.IfExp) else node.values[:1] if isinstance(node, ast.BoolOp) else list(ast.iter_child_nodes(node))
        for child in children:
            if (found := self._find(child)) is not None:
                return found
        return None

    def _keyed(self, node: ast.Call, out: str) -> list[ast.stmt]:
        """``min(xs, key=lambda x: ...)``, ``max`` and ``sorted``. The sort puts each item after its equals, so it keeps their order."""
        n, what = self.count, node.func.id
        param, body, back = _by_key(node)
        item, of = f"_um_item{n}", node.args[0]
        if isinstance(of, ast.GeneratorExp):
            of = ast.copy_location(ast.ListComp(of.elt, of.generators), of)
        keys = body.elts if isinstance(body, ast.Tuple) else [body]
        names = [f"_um_key{n}_{i}" for i in range(len(keys))]
        less = "<" if (what == "min" or what == "sorted") and not back else ">"

        def before(other: str) -> str:
            made = ""
            for i, name in reversed(list(enumerate(names))):
                them = other.format(i=i)
                made = f"{name} {less} {them}" + (f" or ({name} == {them} and ({made}))" if made else "")
            return made

        worked = "".join(f"    {name} = 0\n" for name in names)   # the key itself is put there below
        if what == "sorted":
            text = f"{out} = []\n" + "".join(f"_um_keys{n}_{i} = []\n" for i in range(len(keys))) + f"for {item} in []:\n{worked}    _um_at{n} = len({out})\n    while _um_at{n} > 0 and ({before(f'_um_keys{n}_{{i}}[_um_at{n} - 1]')}):\n        _um_at{n} -= 1\n"
            for held, value in [(out, item), *((f"_um_keys{n}_{i}", name) for i, name in enumerate(names))]:
                text += f"    {held}.append({value})\n    _um_to{n} = len({held}) - 1\n    while _um_to{n} > _um_at{n}:\n        {held}[_um_to{n}] = {held}[_um_to{n} - 1]\n        _um_to{n} -= 1\n    {held}[_um_at{n}] = {value}\n"
        else:
            text = (f"_um_held{n} = []\n_um_at{n} = 0\n" + "".join(f"_um_keys{n}_{i} = []\n" for i in range(len(keys)))
                    + f"for {item} in []:\n{worked}    if len(_um_held{n}) == 0 or ({before(f'_um_keys{n}_{{i}}[_um_at{n}]')}):\n        _um_at{n} = len(_um_held{n})\n        _um_held{n}.append({item})\n"
                    + "".join(f"        _um_keys{n}_{i}.append({name})\n" for i, name in enumerate(names))
                    + f"if len(_um_held{n}) == 0:\n    raise ValueError('{what}() iterable argument is empty')\n{out} = _um_held{n}[_um_at{n}]\n")
        made = ast.parse(text).body
        loop = next(st for st in made if isinstance(st, ast.For))
        loop.iter = of
        rename = _Names({param: item})
        for i, key in enumerate(keys):
            loop.body[i].value = rename.visit(key)
        return made

    def _loop(self, node: ast.AST) -> tuple[list[ast.stmt], str]:
        self.count += 1
        out = f"_um_made{self.count}"
        if _by_key(node) is not None:
            made = self._keyed(node, out)
            for st in made:
                for n in ast.walk(st):
                    if not hasattr(n, "lineno") or n.lineno <= len(made) + 40:
                        ast.copy_location(n, node)
                ast.fix_missing_locations(st)
            return made, out
        kind = None if isinstance(node, _COMPREHENSIONS) else self._generator_of(node)
        comp = node if kind is None else node.args[0]
        names = {n.id: f"_um_{n.id}{self.count}" for g in comp.generators for n in ast.walk(g.target) if isinstance(n, ast.Name) and n.id != "_"}
        rename = _Names(names)
        for i, g in enumerate(comp.generators):
            g.target = rename.visit(g.target)
            g.ifs = [rename.visit(x) for x in g.ifs]
            if i:
                g.iter = rename.visit(g.iter)
        source: list[str] = []
        store: list[ast.stmt]
        if isinstance(comp, ast.DictComp):
            source = [f"{out} = {{}}"]
            key, value = rename.visit(comp.key), rename.visit(comp.value)
            store = [ast.Assign([ast.Subscript(ast.Name(out, ast.Load()), key, ast.Store())], value)]
        elif kind in ("any", "all"):
            source = [f"{out} = {kind == 'all'}"]
            test = rename.visit(comp.elt)
            if kind == "all":
                test = ast.UnaryOp(ast.Not(), test)
            store = [ast.If(test, ast.parse(f"{out} = {kind == 'any'}\nbreak").body, [])]
        else:
            source = [f"{out} = []"]
            store = [ast.Expr(ast.Call(ast.Attribute(ast.Name(out, ast.Load()), "append", ast.Load()), [rename.visit(comp.elt)], []))]
        for depth, g in reversed(list(enumerate(comp.generators))):
            if g.is_async:
                raise ValueError("unsupported Python async comprehension")
            for test in reversed(g.ifs):
                store = [ast.If(test, store, [])]
            store = [ast.For(g.target, g.iter, store, [])]
            if depth and kind in ("any", "all"):   # the loops around it stop too
                store += ast.parse(f"if {'' if kind == 'any' else 'not '}{out}:\n    break").body
        made = [*ast.parse("\n".join(source)).body, *store]
        for st in made:
            for n in ast.walk(st):
                if not hasattr(n, "lineno") or n.lineno == 1:
                    ast.copy_location(n, node)
            ast.fix_missing_locations(st)
        return made, out

    def _own(self, st: ast.stmt) -> list[str]:
        """The parts of a statement that are worked out once, before anything else it does."""
        if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Expr)):
            return ["value"]
        if isinstance(st, (ast.For,)):
            return ["iter"]
        return ["test"] if isinstance(st, ast.If) else []

    def body(self, stmts: list[ast.stmt]) -> list[ast.stmt]:
        out: list[ast.stmt] = []
        for st in stmts:
            if isinstance(st, ast.While) and not st.orelse and self._find(st.test) is not None:   # its test is worked out each time round
                leave = ast.If(ast.UnaryOp(ast.Not(), st.test), [ast.Break()], [])
                st.body.insert(0, ast.copy_location(leave, st))
                st.test = ast.copy_location(ast.Constant(True), st)
                ast.fix_missing_locations(st)
            for part in self._own(st):
                while (value := getattr(st, part)) is not None and (node := self._find(value)) is not None and _quiet(value, node):
                    before, name = self._loop(node)
                    kind = None if isinstance(node, _COMPREHENSIONS) or _by_key(node) is not None else self._generator_of(node)
                    new = ast.copy_location(ast.Name(name, ast.Load()), node)
                    if kind in (None, "any", "all"):
                        if value is node:
                            setattr(st, part, new)
                        else:
                            _Swap(node, new).visit(value)
                    else:
                        node.args[0] = new
                    out.extend(self.body(before))
            for part in ("body", "orelse", "finalbody"):
                if isinstance(getattr(st, part, None), list) and getattr(st, part):
                    setattr(st, part, self.body(getattr(st, part)))
            for handler in getattr(st, "handlers", ()):
                handler.body = self.body(handler.body)
            out.append(st)
        return out


class _Swap(ast.NodeTransformer):
    def __init__(self, old: ast.AST, new: ast.AST) -> None:
        self.old, self.new = old, new

    def visit(self, node: ast.AST) -> ast.AST:
        return self.new if node is self.old else self.generic_visit(node)


def expand(tree: ast.Module) -> ast.Module:
    """The same module with its comprehensions as loops, where that is exact. The others stay and are refused by name."""
    tree.body = _Loops().body(tree.body)
    return tree


__all__ = ["expand"]
