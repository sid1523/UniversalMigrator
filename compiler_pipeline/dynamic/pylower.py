"""Python modules to JavaScript modules that keep Python's behaviour through ``pyrt.js``."""
from __future__ import annotations

import ast
import json
import re
import sys
import sysconfig
from pathlib import Path

RESERVED = frozenset(
    ["abstract", "arguments", "await", "async", "boolean", "break", "byte", "case", "catch", "char", "class", "const", "continue", "debugger", "default", "delete", "do", "double", "else", "enum", "eval", "export", "extends", "false", "final", "finally", "float", "for", "function", "goto", "if", "implements", "import", "in", "instanceof", "int", "interface", "let", "long", "native", "new", "null", "package", "private", "protected", "public", "return", "short", "static", "super", "switch", "synchronized", "this", "throw", "throws", "transient", "true", "try", "typeof", "undefined", "var", "void", "volatile", "while", "with", "yield", "NaN", "Infinity", "module", "exports", "require", "of", "get", "set", "__proto__", "constructor", "prototype", "Object", "Array", "globalThis",
     "m"])  # m is the module object in the output
BIN = {
    ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "div", ast.FloorDiv: "fdiv", ast.Mod: "mod", ast.Pow: "pow", ast.LShift: "shl",
    ast.RShift: "shr", ast.BitOr: "bor", ast.BitXor: "bxor", ast.BitAnd: "band", ast.MatMult: "matmul",
}
CMP = {
    ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Is: "is", ast.IsNot: "isnt", ast.In: "in_", ast.NotIn: "nin",
}
BOOLEAN = (ast.Is, ast.IsNot, ast.In, ast.NotIn)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


class Unsupported(ValueError):
    pass


def js_str(s: str) -> str:
    return re.sub(r"[\u2028\u2029]", lambda m: f"\\u{ord(m.group()):04x}", json.dumps(s))


def mangle(name: str) -> str:
    out = "".join(c if c.isascii() else f"$u{ord(c):x}" for c in name)
    return out + "$" if out in RESERVED else out


def member(name: str) -> str:
    """The name as a property: ``m`` and ``$c`` keep Python's own names."""
    return "." + name if name.isascii() else f"[{js_str(name)}]"


class Scope:
    def __init__(self, kind: str, parent: Scope | None):
        self.kind, self.parent = kind, parent
        self.bound: set[str] = set()
        self.globals: set[str] = set()
        self.nonlocals: set[str] = set()
        self.sure: set[str] = set()
        self.is_async = self.is_gen = False
        self.private: str | None = parent.private if parent else None

    def function(self) -> Scope:
        s = self
        while s.kind == "comp" and s.parent:
            s = s.parent
        return s


def _targets(node, out: set[str]) -> None:
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)


def collect(body, scope: Scope) -> None:
    """The names that ``body`` binds in its own scope."""
    def visit(n) -> None:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope.bound.add(n.name)
            outer = [*n.decorator_list]
            if isinstance(n, ast.ClassDef):
                outer += [*n.bases, *(k.value for k in n.keywords)]
            else:
                outer += [*n.args.defaults, *(d for d in n.args.kw_defaults if d)]
            for e in outer:
                visit(e)
            return
        if isinstance(n, ast.Lambda):
            for e in [*n.args.defaults, *(d for d in n.args.kw_defaults if d)]:
                visit(e)
            return
        if isinstance(n, COMPS):
            for w in ast.walk(n):
                if isinstance(w, ast.NamedExpr):
                    scope.bound.add(w.target.id)
            visit(n.generators[0].iter)
            return
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            scope.bound.add(n.id)
        elif isinstance(n, ast.Global):
            scope.globals.update(n.names)
        elif isinstance(n, ast.Nonlocal):
            scope.nonlocals.update(n.names)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name != "*":
                    scope.bound.add(a.asname or a.name.split(".")[0])
        elif (isinstance(n, ast.ExceptHandler) and n.name) or (isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name):
            scope.bound.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            scope.bound.add(n.rest)
        for c in ast.iter_child_nodes(n):
            visit(c)
    for s in body:
        visit(s)
    scope.bound -= scope.globals | scope.nonlocals


def _own(body):
    """The nodes of a function without those of the functions, classes and generators inside."""
    todo = list(body)
    while todo:
        n = todo.pop()
        yield n
        if isinstance(n, (*FUNCTIONS, ast.ClassDef)):
            continue
        todo.extend(ast.iter_child_nodes(n))


def _awaits(n) -> bool:
    return any(isinstance(x, ast.Await) or (isinstance(x, ast.comprehension) and x.is_async) for x in _own([n]))


class Lower:
    def __init__(self, name: str, text: str, project: Project, package: bool):
        self.name, self.project, self.package = name, project, package
        self.tree = ast.parse(text)
        self.out: list[str] = []
        self.ind = 0
        self.count = 0
        self.scope = Scope("module", None)
        collect(self.tree.body, self.scope)
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Global):
                self.scope.bound.update(n.names)
        self.star = any(isinstance(n, ast.ImportFrom) and n.names[0].name == "*" for n in ast.walk(self.tree))
        self.lines: list[int] = []

    # ---- text
    def w(self, s: str) -> None:
        self.out.append("  " * self.ind + s)

    def tmp(self, hint: str = "t") -> str:
        self.count += 1
        return f"${hint}{self.count}"

    def module(self) -> str:
        self.w('"use strict";')
        if self.name != "builtins":
            self.w(f'const $ = require({js_str(self.project.relative(self.name, "$rt"))});')
        self.w(f"const m = $.module({js_str(self.name)}, exports, {'true' if self.package else 'false'});")
        body = self.tree.body
        self.doc(body, "m")
        self.block(body)
        self.w("$.loaded(m);")
        return "\n".join(self.out) + "\n"

    def doc(self, body, where: str) -> None:
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            self.w(f"{where}.__doc__ = {js_str(body[0].value.value)};")

    # ---- names
    def private(self, name: str) -> str:
        p = self.scope.private
        return f"_{p.lstrip('_')}{name}" if p and name.startswith("__") and not name.endswith("__") else name

    def find(self, name: str) -> tuple[str, Scope | None]:
        """How a name is reached: local, class, cell, module or builtin."""
        s: Scope | None = self.scope
        first = True
        while s and s.kind != "module":
            if name in s.globals:
                return "module", None
            if name in s.bound and (s.kind != "class" or first):
                return ("class" if s.kind == "class" else "local" if first else "cell"), s
            if s.kind != "comp":
                first = False
            s = s.parent
        root = self.scope
        while root.parent:
            root = root.parent
        return ("module", None) if name in root.bound else ("builtin", None)

    def load(self, name: str) -> str:
        name = self.private(name)
        how, s = self.find(name)
        v = mangle(name)
        if how == "class":
            outer = self.scope
            self.scope = s.parent
            rest = self.load(name) if self.find(name)[0] != "builtin" else f"$.global(m, {js_str(name)})"
            self.scope = outer
            p = "$c" + member(name)
            return p if name in s.sure else f"({p} !== undefined ? {p} : {rest})"
        if how in ("local", "cell"):
            return v if name in s.sure else f"$.bound({v}, {js_str(name)})"
        if how == "module":
            root = self.scope
            while root.parent:
                root = root.parent
            return "m" + member(name) if self.scope is root and name in root.sure else f"$.global(m, {js_str(name)})"
        if name == "__class__" or self.star:
            return "$cls" if name == "__class__" else f"$.global(m, {js_str(name)})"
        if name == "__name__":
            return "m.__name__"
        return "$.b" + member(name) if name in self.project.builtins else f"$.global(m, {js_str(name)})"

    def store(self, name: str, value: str) -> str:
        name = self.private(name)
        how, s = self.find(name)
        v = mangle(name)
        root = self.scope
        while root.parent:
            root = root.parent
        (s or root).sure.add(name) if how in ("local", "class") or self.scope is root else None
        return f"$c{member(name)} = {value}" if how == "class" else f"m{member(name)} = {value}" if how in ("module", "builtin") else f"{v} = {value}"

    # ---- expressions
    def args(self, call: ast.Call) -> tuple[str, str]:
        items = [f"...$.list({self.e(a.value)})" if isinstance(a, ast.Starred) else self.e(a) for a in call.args]
        kw = [f"[null, {self.e(k.value)}]" if k.arg is None else f"[{js_str(k.arg)}, {self.e(k.value)}]" for k in call.keywords]
        return f"[{', '.join(items)}]", f", $.kw([{', '.join(kw)}])" if kw else ""

    def cond(self, n) -> str:
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], BOOLEAN):
            return self.e(n)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return "!" + self.cond(n.operand)
        if isinstance(n, ast.BoolOp):
            return "(" + (" && " if isinstance(n.op, ast.And) else " || ").join(self.cond(v) for v in n.values) + ")"
        if isinstance(n, ast.Constant) and isinstance(n.value, bool):
            return "true" if n.value else "false"
        return f"$.truth({self.e(n)})"

    def e(self, n) -> str:
        method = getattr(self, "e_" + type(n).__name__, None)
        if method is None:
            raise Unsupported(f"line {getattr(n, 'lineno', '?')}: {type(n).__name__}")
        return method(n)

    def e_Constant(self, n) -> str:
        return self.const(n.value)

    def const(self, v) -> str:
        if v is None:
            return "null"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, int):
            return str(v) if abs(v) < 2 ** 53 else f'$.big("{v}")' if v.bit_length() < 14000 else f'$.big("{v:#x}")'
        if isinstance(v, float):
            return "$.float(Infinity)" if v == float("inf") else f"$.float({v!r})"
        if isinstance(v, str):
            return js_str(v)
        if isinstance(v, bytes):
            return f"$.bytes([{', '.join(map(str, v))}])" if len(v) < 200 else f"$.bytesOf({js_str(v.decode('latin-1'))})"
        if v is Ellipsis:
            return "$.b.Ellipsis"
        if isinstance(v, complex):
            return f"$.cx({self.const(v.imag)}.v)"
        raise Unsupported(f"constant {type(v).__name__}")

    def e_Name(self, n) -> str:
        return self.load(n.id)

    def e_Attribute(self, n) -> str:
        return f"$.get({self.e(n.value)}, {js_str(self.private(n.attr))})"

    def e_Subscript(self, n) -> str:
        return f"$.item({self.e(n.value)}, {self.e(n.slice)})"

    def e_Slice(self, n) -> str:
        return f"$.slice({', '.join(self.e(x) if x else 'null' for x in (n.lower, n.upper, n.step))})"

    def e_Call(self, n) -> str:
        a, kw = self.args(n)
        f = n.func
        if isinstance(f, ast.Name) and f.id == "super" and not n.args and self.find("super")[0] == "builtin":
            return f"$.super_($cls, {self.first or 'null'})"
        if isinstance(f, ast.Name) and f.id in ("locals", "vars", "globals") and not n.args and self.find(f.id)[0] == "builtin":
            if f.id == "globals" or self.scope.kind == "module":
                return "$.globals(m)"
            s = self.scope.function()
            return "$.locals({" + ", ".join(f"{js_str(b)}: {'$c' + member(b) if s.kind == 'class' else mangle(b)}" for b in sorted(s.bound)) + "})"
        if isinstance(f, ast.Attribute):
            return f"$.callm({self.e(f.value)}, {js_str(self.private(f.attr))}, {a}{kw})"
        return f"$.call({self.e(f)}, {a}{kw})"

    def e_BinOp(self, n) -> str:
        return f"$.{BIN[type(n.op)]}({self.e(n.left)}, {self.e(n.right)})"

    def e_UnaryOp(self, n) -> str:
        if isinstance(n.op, ast.Not):
            return "!" + self.cond(n.operand)
        if isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant) and type(n.operand.value) in (int, float):
            return self.const(-n.operand.value) if n.operand.value != 0 or isinstance(n.operand.value, int) else "$.float(-0)"
        return f"$.{ {ast.USub: 'neg', ast.UAdd: 'pos', ast.Invert: 'inv'}[type(n.op)]}({self.e(n.operand)})"

    def e_BoolOp(self, n) -> str:
        r = self.e(n.values[-1])
        for v in reversed(n.values[:-1]):
            t = self.local()
            r = f"($.truth({t} = {self.e(v)}) ? {r} : {t})" if isinstance(n.op, ast.And) else f"($.truth({t} = {self.e(v)}) ? {t} : {r})"
        return r

    def local(self) -> str:
        t = self.tmp()
        self.temps.append(t)
        return t

    def e_Compare(self, n) -> str:
        if len(n.ops) == 1:
            return f"$.{CMP[type(n.ops[0])]}({self.e(n.left)}, {self.e(n.comparators[0])})"
        left, parts = self.e(n.left), []
        for i, (op, c) in enumerate(zip(n.ops, n.comparators)):
            right = self.e(c)
            if i < len(n.ops) - 1:
                t = self.local()
                right = f"({t} = {right})"
            parts.append(f"$.{CMP[type(op)]}({left}, {right})")
            left = t if i < len(n.ops) - 1 else ""
        r = parts[-1]
        for p in reversed(parts[:-1]):
            t = self.local()
            r = f"($.truth({t} = {p}) ? {r} : {t})"
        return r

    def e_IfExp(self, n) -> str:
        return f"({self.cond(n.test)} ? {self.e(n.body)} : {self.e(n.orelse)})"

    def seq(self, elts) -> str:
        return "[" + ", ".join(f"...$.list({self.e(x.value)})" if isinstance(x, ast.Starred) else self.e(x) for x in elts) + "]"

    def e_List(self, n) -> str:
        return self.seq(n.elts)

    def e_Tuple(self, n) -> str:
        return f"$.tuple({self.seq(n.elts)})"

    def e_Set(self, n) -> str:
        return f"$.set_({self.seq(n.elts)})"

    def e_Dict(self, n) -> str:
        return "$.dict([" + ", ".join(f"[{self.e(k) if k else 'undefined'}, {self.e(v)}]" for k, v in zip(n.keys, n.values)) + "])"

    def e_Starred(self, n) -> str:
        return f"...$.list({self.e(n.value)})"

    def e_NamedExpr(self, n) -> str:
        t = self.local()
        name = n.target.id
        s, keep = self.scope, self.scope
        while s.kind == "comp":
            s = s.parent
        self.scope = s
        sure = set(s.sure)
        r = self.store(name, f"{t} = {{}}")
        s.sure.clear()
        s.sure.update(sure)
        self.scope = keep
        return "(" + r.replace("{}", self.e(n.value), 1) + ")"

    def e_JoinedStr(self, n) -> str:
        parts = [js_str(v.value) if isinstance(v, ast.Constant) else self.e(v) for v in n.values]
        return "(" + " + ".join(['""', *parts]) + ")"

    def e_FormattedValue(self, n) -> str:
        spec = self.e(n.format_spec) if n.format_spec else '""'
        conv = {-1: "", 115: "s", 114: "r", 97: "a"}[n.conversion]
        return f"$.fmt({self.e(n.value)}, {js_str(conv)}, {spec})"

    def e_Lambda(self, n) -> str:
        return self.function(n, "<lambda>", [ast.Return(n.body)])

    def e_Await(self, n) -> str:
        return f"(yield* $.await_({self.e(n.value)}))"

    def e_Yield(self, n) -> str:
        v = self.e(n.value) if n.value else "null"
        return f"(yield $.item_({v}))" if self.scope.function().is_async else f"(yield {v})"

    def e_YieldFrom(self, n) -> str:
        return f"(yield* $.from({self.e(n.value)}))"

    def comp(self, n, emit) -> str:
        """A comprehension as a function that is called where it stands."""
        gens = n.generators
        outer = self.e(gens[0].iter)
        s = Scope("comp", self.scope)
        s.is_async, s.is_gen = self.scope.function().is_async, False
        for g in gens:
            _targets(g.target, s.bound)
        lazy = isinstance(n, ast.GeneratorExp)
        inner = [x for x in ast.iter_child_nodes(n) if x is not gens[0]] + [gens[0].target, *gens[0].ifs]
        waits = any(_awaits(x) for x in inner) or gens[0].is_async
        keep, out, ind, temps = self.scope, self.out, self.ind, self.temps
        self.scope, self.out, self.ind, self.temps = s, [], 1, []
        first = self.tmp("s")
        r = self.tmp("r")
        depth = 0
        for i, g in enumerate(gens):
            it, x = self.tmp("i"), self.tmp("x")
            src = first if i == 0 else self.e(g.iter)
            self.w(f"for (let {it} = $.{'aiter' if g.is_async else 'iter'}({src}), {x}; ({x} = {'yield* $.anext(' + it + ')' if g.is_async else it + '.next()'}) !== $.END;) {{")
            self.ind += 1
            depth += 1
            self.assign(g.target, x)
            for c in g.ifs:
                self.w(f"if (!{self.cond(c)}) continue;")
        self.w(f"yield {'$.item_(' if waits else ''}{self.e(n.elt)}{')' if waits else ''};" if lazy else emit(r))
        for _ in range(depth):
            self.ind -= 1
            self.w("}")
        names = [mangle(b) for b in sorted(s.bound)] + self.temps
        lines = self.out
        self.scope, self.out, self.ind, self.temps = keep, out, ind, temps
        pad = "  " * self.ind
        head = [f"  let {', '.join(names)};"] if names else []
        if not lazy:
            head.append(f"  const {r} = {emit(None)};")
            lines.append(f"  return {r};")
        body = "\n".join(pad + x for x in [*head, *lines])
        if lazy:
            return f"$.{'agen' if waits else 'gen'}((function* ({first}) {{\n{body}\n{pad}}})({outer if waits else '$.iter(' + outer + ')'}))"
        call = f"(function* ({first}) {{\n{body}\n{pad}}})({outer})" if waits else f"(({first}) => {{\n{body}\n{pad}}})({outer})"
        return f"(yield* {call})" if waits else call

    def e_ListComp(self, n) -> str:
        return self.comp(n, lambda r: "[]" if r is None else f"{r}.push({self.e(n.elt)});")

    def e_SetComp(self, n) -> str:
        return self.comp(n, lambda r: "$.set_([])" if r is None else f"$.setAdd({r}, {self.e(n.elt)});")

    def e_DictComp(self, n) -> str:
        return self.comp(n, lambda r: "$.dict([])" if r is None else f"$.dictSet({r}, {self.e(n.key)}, {self.e(n.value)});")

    def e_GeneratorExp(self, n) -> str:
        return self.comp(n, None)

    # ---- functions and classes
    first: str | None = None
    temps: list[str] = []

    def function(self, n, name: str, body) -> str:
        a = n.args
        pos = [*a.posonlyargs, *a.args]
        params = [*pos, *a.kwonlyargs, *([a.vararg] if a.vararg else []), *([a.kwarg] if a.kwarg else [])]
        spec = [f"p: [{', '.join(js_str(self.private(p.arg)) for p in pos)}]"]
        if a.posonlyargs:
            spec.append(f"only: {len(a.posonlyargs)}")
        if a.defaults:
            spec.append(f"d: [{', '.join(self.e(d) for d in a.defaults)}]")
        if a.kwonlyargs:
            spec.append(f"k: [{', '.join(js_str(p.arg) for p in a.kwonlyargs)}]")
            spec.append("kd: [" + ", ".join(self.e(d) if d else "undefined" for d in a.kw_defaults) + "]")
        if a.vararg:
            spec.append("v: true")
        if a.kwarg:
            spec.append("kw: true")
        if not isinstance(n, ast.Lambda) and self.wants_types:
            notes = [(p.arg, p.annotation) for p in params if p.annotation] + ([("return", n.returns)] if n.returns else [])
            if notes:
                spec.append("t: () => [" + ", ".join(f"[{js_str(k)}, {self.note(v)}]" for k, v in notes) + "]")
        s = Scope("function", self.scope)
        collect(body, s)
        s.bound |= {p.arg for p in params}
        s.bound = {self.private(b) for b in s.bound}
        s.sure = {self.private(p.arg) for p in params}
        own = list(_own(body))
        s.is_async = isinstance(n, ast.AsyncFunctionDef)
        s.is_gen = any(isinstance(x, (ast.Yield, ast.YieldFrom)) for x in own)
        keep = self.scope, self.out, self.ind, self.temps, self.first
        self.scope, self.out, self.temps = s, [], []
        self.first = mangle(pos[0].arg) if pos else mangle(a.vararg.arg) + ".a[0]" if a.vararg else None
        if keep[0].kind == "function" and "super" in {x.id for b in body for x in ast.walk(b) if isinstance(x, ast.Name)} and not pos:
            self.first = keep[4]
        self.ind += 1
        self.block(body)
        lines, temps = self.out, self.temps
        self.scope, self.out, self.ind, self.temps, self.first = keep
        pad = "  " * (self.ind + 1)
        names = sorted(s.bound - {self.private(p.arg) for p in params})
        decl = [f"{pad}let {', '.join([mangle(b) for b in names] + temps)};"] if names or temps else []
        kind = ("g" if s.is_gen else "") + ("a" if s.is_async else "")
        if kind:
            spec.append(f"g: {js_str(kind)}")
        doc = ast.get_docstring(n, clean=False) if not isinstance(n, ast.Lambda) else None
        if doc is not None:
            spec.append(f"doc: {js_str(doc)}")
        tail = "" if lines and re.match(r"\s*(return|throw)\b", lines[-1]) and lines[-1].startswith(pad) and not lines[-1].startswith(pad + " ") else f"{pad}return null;"
        text = "\n".join([*decl, *lines, *([tail] if tail else [])])
        star = "*" if kind else ""
        qual = self.qualname(name)
        return f"$.def({js_str(name)}, {{ {', '.join(spec)} }}, function{star} ({', '.join(mangle(self.private(p.arg)) for p in params)}) {{\n{text}\n{'  ' * self.ind}}}, m{', ' + js_str(qual) if qual != name else ''})"

    quals: list[str] = []
    wants_types = True

    def qualname(self, name: str) -> str:
        return ".".join([*self.quals, name])

    def note(self, v) -> str:
        try:
            keep = self.temps
            self.temps = []
            r = self.e(v)
            clean, self.temps = not self.temps, keep
            return r if clean else "null"
        except Unsupported:
            return "null"

    def s_FunctionDef(self, n) -> None:
        quals = self.quals
        text = None
        decorators = [self.decorator(d) for d in n.decorator_list]
        text = self.function_named(n)
        for d in reversed(decorators):
            text = f"$.call({d}, [{text}])"
        self.quals = quals
        self.w(self.store(n.name, text) + ";")

    s_AsyncFunctionDef = s_FunctionDef

    def decorator(self, d) -> str:
        t = self.local()
        self.w(f"{t} = {self.e(d)};")
        return t

    def function_named(self, n) -> str:
        quals = self.quals
        self.name_stack = getattr(self, "name_stack", [])
        text_quals = [*quals, n.name, "<locals>"]
        # defaults see the enclosing scope, the body has its own qualified name
        body = n.body[1:] if ast.get_docstring(n, clean=False) is not None else n.body
        saved = self.block
        def block(b, _saved=saved):
            inner = self.quals
            self.quals = text_quals
            _saved(b)
            self.quals = inner
        self.block = block  # type: ignore[method-assign]
        one = {"used": False}
        def once(b):
            if not one["used"]:
                one["used"] = True
                self.block = saved  # type: ignore[method-assign]
                block(b)
            else:
                saved(b)
        self.block = once  # type: ignore[method-assign]
        try:
            return self.function(n, n.name, body or [ast.Pass()])
        finally:
            self.block = saved  # type: ignore[method-assign]

    def s_ClassDef(self, n) -> None:
        decorators = [self.decorator(d) for d in n.decorator_list]
        bases = self.seq(n.bases)
        kws = [f"[null, {self.e(k.value)}]" if k.arg is None else f"[{js_str(k.arg)}, {self.e(k.value)}]" for k in n.keywords]
        s = Scope("class", self.scope)
        s.private = n.name
        collect(n.body, s)
        s.bound = {f"_{n.name.lstrip('_')}{b}" if b.startswith("__") and not b.endswith("__") else b for b in s.bound}
        keep = self.scope, self.out, self.ind, self.temps, self.quals, self.first
        self.scope, self.out, self.temps, self.quals, self.first = s, [], [], [*self.quals, n.name], None
        self.ind += 1
        self.doc(n.body, "$c")
        notes = [(b.target.id, b.annotation) for b in n.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)]
        self.block(n.body)
        if notes:
            self.w("$c.__annotations__ = $.notes([" + ", ".join(f"[{js_str(self.private(k))}, () => {self.note(v)}, {js_str(ast.unparse(v))}]" for k, v in notes) + "]);")
        lines, temps, qual = self.out, self.temps, ".".join(self.quals)
        self.scope, self.out, self.ind, self.temps, self.quals, self.first = keep
        pad = "  " * (self.ind + 1)
        body = "\n".join([*([f"{pad}let {', '.join(temps)};"] if temps else []), *lines])
        text = f"$.class_({js_str(n.name)}, {bases}, ($c, $set) => {{\n{pad}let $cls = null; $set((c) => {{ $cls = c; }});\n{body}\n{'  ' * self.ind}}}, m, {js_str(qual)}{', $.kw([' + ', '.join(kws) + '])' if kws else ''})"
        for d in reversed(decorators):
            text = f"$.call({d}, [{text}])"
        self.w(self.store(n.name, text) + ";")

    # ---- statements
    def block(self, body) -> None:
        for s in body:
            method = getattr(self, "s_" + type(s).__name__, None)
            if method is None:
                raise Unsupported(f"line {s.lineno}: {type(s).__name__}")
            top = self.scope.kind == "module" and self.ind == 0
            if top:
                self.temps = []
                at = len(self.out)
            method(s)
            if top and self.temps:
                self.out.insert(at, f"let {', '.join(self.temps)};")

    def s_Expr(self, n) -> None:
        if isinstance(n.value, ast.Constant):
            return
        self.w(self.e(n.value) + ";")

    def s_Pass(self, n) -> None:
        pass

    def s_Global(self, n) -> None:
        pass

    s_Nonlocal = s_Global

    def assign(self, t, value: str) -> None:
        if isinstance(t, ast.Name):
            self.w(self.store(t.id, value) + ";")
        elif isinstance(t, ast.Attribute):
            self.w(f"$.set({self.e(t.value)}, {js_str(self.private(t.attr))}, {value});")
        elif isinstance(t, ast.Subscript):
            self.w(f"$.setItem({self.e(t.value)}, {self.e(t.slice)}, {value});")
        elif isinstance(t, ast.Starred):
            self.assign(t.value, value)
        elif isinstance(t, (ast.Tuple, ast.List)):
            star = next((i for i, x in enumerate(t.elts) if isinstance(x, ast.Starred)), -1)
            v = self.local()
            self.w(f"{v} = $.unpack({value}, {len(t.elts)}, {star});")
            for i, x in enumerate(t.elts):
                self.assign(x, f"{v}[{i}]")
        else:
            raise Unsupported(f"assignment to {type(t).__name__}")

    def s_Assign(self, n) -> None:
        if len(n.targets) == 1:
            t = n.targets[0]
            if isinstance(t, (ast.Attribute, ast.Subscript)):  # the value comes first
                v = self.e(n.value)
                if not re.fullmatch(r'[\w$.]+|"[^"\\]*"', v):
                    x = self.local()
                    self.w(f"{x} = {v};")
                    v = x
                return self.assign(t, v)
            return self.assign(t, self.e(n.value))
        v = self.local()
        self.w(f"{v} = {self.e(n.value)};")
        for t in n.targets:
            self.assign(t, v)

    def s_AnnAssign(self, n) -> None:
        if n.value is not None:
            self.s_Assign(ast.Assign([n.target], n.value))

    def s_AugAssign(self, n) -> None:
        op = "i" + BIN[type(n.op)]
        t = n.target
        if isinstance(t, ast.Name):
            self.w(self.store(t.id, f"$.{op}({self.load(t.id)}, {self.e(n.value)})") + ";")
        else:
            o = self.local()
            self.w(f"{o} = {self.e(t.value)};")
            if isinstance(t, ast.Attribute):
                k = js_str(self.private(t.attr))
                self.w(f"$.set({o}, {k}, $.{op}($.get({o}, {k}), {self.e(n.value)}));")
            else:
                k = self.local()
                self.w(f"{k} = {self.e(t.slice)};")
                self.w(f"$.setItem({o}, {k}, $.{op}($.item({o}, {k}), {self.e(n.value)}));")

    def s_Return(self, n) -> None:
        self.w(f"return {self.e(n.value) if n.value else 'null'};")

    def s_Delete(self, n) -> None:
        for t in n.targets:
            if isinstance(t, ast.Name):
                name = self.private(t.id)
                self.w(f"{self.load(t.id)}; {self.store(t.id, 'undefined')};")
                s = self.find(name)[1] or self.scope
                s.sure.discard(name)
            elif isinstance(t, ast.Attribute):
                self.w(f"$.del({self.e(t.value)}, {js_str(self.private(t.attr))});")
            elif isinstance(t, ast.Subscript):
                self.w(f"$.delItem({self.e(t.value)}, {self.e(t.slice)});")
            elif isinstance(t, (ast.Tuple, ast.List)):
                self.s_Delete(ast.Delete(t.elts))

    def branch(self, body, sure: set[str]) -> set[str]:
        self.scope.sure = set(sure)
        self.ind += 1
        self.block(body)
        self.ind -= 1
        left = body and isinstance(body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))
        r, self.scope.sure = self.scope.sure, set(sure)
        return r if not left else r | self.scope.bound

    def s_If(self, n) -> None:
        self.w(f"if ({self.cond(n.test)}) {{")
        sure = set(self.scope.sure)
        a = self.branch(n.body, sure)
        b = sure
        if n.orelse:
            self.w("} else {")
            b = self.branch(n.orelse, sure)
        self.w("}")
        self.scope.sure = a & b if a & b != self.scope.bound else sure

    def loop(self, n, head: str, prologue) -> None:
        sure = set(self.scope.sure)
        broke = None
        if n.orelse and any(isinstance(x, ast.Break) for x in ast.walk(n)):
            broke = self.local()
            self.w(f"{broke} = false;")
        self.w(head)
        self.breaks.append(broke)
        self.ind += 1
        prologue()
        self.ind -= 1
        self.branch(n.body, self.scope.sure)
        self.breaks.pop()
        self.w("}")
        self.scope.sure = set(sure)
        if n.orelse:
            if broke:
                self.w(f"if (!{broke}) {{")
                self.branch(n.orelse, sure)
                self.w("}")
            else:
                self.block(n.orelse)
        self.scope.sure = sure

    breaks: list = []

    def s_While(self, n) -> None:
        self.loop(n, f"while ({self.cond(n.test)}) {{", lambda: None)

    def s_For(self, n) -> None:
        it, x = self.tmp("i"), self.tmp("x")
        self.loop(n, f"for (let {it} = $.iter({self.e(n.iter)}), {x}; ({x} = {it}.next()) !== $.END;) {{", lambda: self.assign(n.target, x))

    def s_AsyncFor(self, n) -> None:
        it, x = self.tmp("i"), self.tmp("x")
        self.loop(n, f"for (let {it} = $.aiter({self.e(n.iter)}), {x}; ({x} = yield* $.anext({it})) !== $.END;) {{", lambda: self.assign(n.target, x))

    def s_Break(self, n) -> None:
        b = self.breaks[-1] if self.breaks else None
        self.w((f"{b} = true; " if b else "") + "break;")

    def s_Continue(self, n) -> None:
        self.w("continue;")

    def s_Raise(self, n) -> None:
        if n.exc is None:
            self.w("throw $.current();")
        else:
            self.w(f"throw $.raise({self.e(n.exc)}{', ' + self.e(n.cause) if n.cause else ''});")

    def s_Assert(self, n) -> None:
        self.w(f"if (!{self.cond(n.test)}) throw $.raise($.make(\"AssertionError\"{', ' + self.e(n.msg) if n.msg else ''}));")

    def s_Try(self, n) -> None:
        sure = set(self.scope.sure)
        done = None
        if n.finalbody:
            self.w("try {")
            self.ind += 1
        if n.handlers:
            if n.orelse:
                done = self.local()
                self.w(f"{done} = false;")
            self.w("try {")
            a = self.branch(n.body, sure)
            if done:
                self.w(f"  {done} = true;")
            e = self.tmp("e")
            self.w(f"}} catch ({e}$) {{")
            self.ind += 1
            self.w(f"const {e} = $.caught({e}$);")
            self.w("try {")
            self.ind += 1
            every = [a]
            closed = False
            for i, h in enumerate(n.handlers):
                test = f"$.matches({e}, {self.e(h.type)})" if h.type else None
                self.w(("} else " if i else "") + (f"if ({test}) {{" if test else "{" if i else "if (true) {"))
                closed = closed or test is None
                if h.name:
                    self.ind += 1
                    self.scope.sure = set(sure)
                    self.w(self.store(h.name, e) + ";")
                    self.ind -= 1
                    r = self.branch(h.body, self.scope.sure)
                    r.discard(h.name)
                    self.scope.sure = set(sure)
                else:
                    r = self.branch(h.body, sure)
                every.append(r)
            if not closed:
                self.w(f"}} else throw {e};")
            else:
                self.w("}")
            self.ind -= 1
            self.w("} finally { $.handled(); }")
            self.ind -= 1
            self.w("}")
            after = set.intersection(*every)
            self.scope.sure = after if after != self.scope.bound else sure
            if done:
                self.w(f"if ({done}) {{")
                r = self.branch(n.orelse, self.scope.sure | a)
                self.w("}")
        else:
            self.block(n.body)
            self.block(n.orelse)
        if n.finalbody:
            self.ind -= 1
            self.w("} finally {")
            after = set(self.scope.sure)
            r = self.branch(n.finalbody, sure)
            self.w("}")
            self.scope.sure = after | (r if r != self.scope.bound else set())

    def s_TryStar(self, n) -> None:
        raise Unsupported(f"line {n.lineno}: except*")

    def with_(self, n, wait: bool) -> None:
        def go(items) -> None:
            if not items:
                return self.block(n.body)
            i = items[0]
            x, ok, e = self.local(), self.local(), self.tmp("e")
            y, yy = ("(yield* $.await_(", "))") if wait else ("", "")
            names = ("__aenter__", "__aexit__") if wait else ("__enter__", "__exit__")
            self.w(f"{x} = {self.e(i.context_expr)};")
            v = f'{y}$.callm({x}, "{names[0]}", []){yy}'
            if i.optional_vars is not None:
                self.assign(i.optional_vars, v)
            else:
                self.w(v + ";")
            sure = set(self.scope.sure)
            self.w(f"{ok} = true;")
            self.w("try {")
            self.ind += 1
            go(items[1:])
            self.ind -= 1
            self.w(f"}} catch ({e}$) {{")
            self.w(f"  const {e} = $.caught({e}$); {ok} = false;")
            self.w(f'  try {{ if (!$.truth({y}$.callm({x}, "{names[1]}", $.exit({e})){yy})) throw {e}; }} finally {{ $.handled(); }}')
            self.w("} finally {")
            self.w(f'  if ({ok}) {y}$.callm({x}, "{names[1]}", [null, null, null]){yy};')
            self.w("}")
            self.scope.sure = sure
        go(list(n.items))

    def s_With(self, n) -> None:
        self.with_(n, False)

    def s_AsyncWith(self, n) -> None:
        self.with_(n, True)

    # ---- imports
    def s_Import(self, n) -> None:
        for a in n.names:
            top = a.name.split(".")[0]
            self.project.imported.add(top)
            chain = self.project.chain(self.name, a.name)
            self.w(self.store(a.asname or top, f"$.import_({js_str(a.name)}, {chain}, {'false' if a.asname else 'true'})") + ";")

    def s_ImportFrom(self, n) -> None:
        if n.module == "__future__":
            return
        if n.level:
            base = self.name.split(".")
            if not self.package:
                base = base[:-1]
            base = base[:len(base) - n.level + 1]
            full = ".".join([*base, *([n.module] if n.module else [])]) or (n.module or "")
        else:
            full = n.module or ""
        self.project.imported.add(full.split(".")[0])
        x = self.local()
        self.w(f"{x} = $.import_({js_str(full)}, {self.project.chain(self.name, full)}, false);")
        for a in n.names:
            if a.name == "*":
                self.w(f"$.star({x}, m);")
                continue
            sub = f"{full}.{a.name}" if full else a.name
            chain = self.project.chain(self.name, sub) if sub in self.project.names else "null"
            self.w(self.store(a.asname or a.name, f"$.pick({x}, {js_str(a.name)}{', ' + chain if chain != 'null' else ''})") + ";")

    # ---- match
    def s_Match(self, n) -> None:
        v, hit = self.local(), self.local()
        self.w(f"{v} = {self.e(n.subject)}; {hit} = false;")
        sure = set(self.scope.sure)
        for c in n.cases:
            self.w(f"if (!{hit} && {self.pattern(c.pattern, v)}{' && ' + self.cond(c.guard) if c.guard else ''}) {{")
            self.w(f"  {hit} = true;")
            self.branch(c.body, sure)
            self.w("}")
        self.scope.sure = sure

    def bind(self, name: str, v: str) -> str:
        sure = set(self.scope.sure)
        r = self.store(name, v)
        self.scope.sure = sure
        return f"(({r}), true)"

    def pattern(self, p, v: str) -> str:
        if isinstance(p, ast.MatchValue):
            return f"$.truth($.eq({v}, {self.e(p.value)}))"
        if isinstance(p, ast.MatchSingleton):
            return f"{v} === {self.const(p.value)}"
        if isinstance(p, ast.MatchAs):
            inner = self.pattern(p.pattern, v) if p.pattern else "true"
            return f"({inner} && {self.bind(p.name, v)})" if p.name else inner
        if isinstance(p, ast.MatchOr):
            return "(" + " || ".join(self.pattern(x, v) for x in p.patterns) + ")"
        if isinstance(p, ast.MatchSequence):
            star = next((i for i, x in enumerate(p.patterns) if isinstance(x, ast.MatchStar)), -1)
            t = self.local()
            parts = [f"({t} = $.matchSeq({v}, {len(p.patterns)}, {star})) !== null"]
            for i, x in enumerate(p.patterns):
                if isinstance(x, ast.MatchStar):
                    if x.name:
                        parts.append(self.bind(x.name, f"{t}[{i}]"))
                else:
                    parts.append(self.pattern(x, f"{t}[{i}]"))
            return "(" + " && ".join(parts) + ")"
        if isinstance(p, ast.MatchMapping):
            t = self.local()
            keys = "[" + ", ".join(self.e(k) for k in p.keys) + "]"
            parts = [f"({t} = $.matchMap({v}, {keys})) !== null", *(self.pattern(x, f"{t}[{i}]") for i, x in enumerate(p.patterns))]
            if p.rest:
                parts.append(self.bind(p.rest, f"{t}[{len(p.keys)}]"))
            return "(" + " && ".join(parts) + ")"
        if isinstance(p, ast.MatchClass):
            t = self.local()
            names = "[" + ", ".join(map(js_str, p.kwd_attrs)) + "]"
            parts = [f"({t} = $.matchClass({v}, {self.e(p.cls)}, {len(p.patterns)}, {names})) !== null"]
            parts += [self.pattern(x, f"{t}[{i}]") for i, x in enumerate([*p.patterns, *p.kwd_patterns])]
            return "(" + " && ".join(parts) + ")"
        raise Unsupported(f"pattern {type(p).__name__}")

    def s_TypeAlias(self, n) -> None:
        self.w(self.store(n.name.id, self.e(n.value)) + ";")


class Project:
    """The modules of a program and where their JavaScript goes."""

    def __init__(self, files: list[Path], builtins: frozenset[str]):
        self.builtins = builtins
        self.names: dict[str, Path] = {}
        self.taken: dict[str, str] = {}  # file names in lower case, for the disks that do not tell them apart
        self.imported: set[str] = set()
        self.packages: set[str] = set()
        roots: dict[Path, None] = {}
        for f in files:
            top = f.parent
            while (top / "__init__.py").is_file() and top.parent != top:
                top = top.parent
            roots[top] = None
        self.roots = list(roots)
        todo = list(files)
        while todo:
            f = todo.pop(0)
            name = self.name_of(f)
            if name in self.names:
                if self.names[name] != f:
                    self.names[f"{f.parent.name}.{name}"] = f
                continue
            self.names[name] = f
            if f.name == "__init__.py":
                self.packages.add(name)
            parts = name.split(".")
            for i in range(1, len(parts)):
                up = ".".join(parts[:i])
                if up not in self.names:
                    init = self.locate(up)
                    if init:
                        todo.append(init)

    def name_of(self, f: Path) -> str:
        for r in sorted(self.roots, key=lambda p: -len(p.parts)):
            if r in f.parents:
                parts = list(f.relative_to(r).with_suffix("").parts)
                if parts[-1] == "__init__" and len(parts) > 1:
                    parts.pop()
                return ".".join(parts)
        return f.stem

    def locate(self, name: str) -> Path | None:
        for r in self.roots:
            p = r.joinpath(*name.split("."))
            for q in (p / "__init__.py", p.with_suffix(".py")):
                if q.is_file():
                    return q
        return self.standard(name)

    def standard(self, name: str) -> Path | None:
        """The file of a standard module that CPython itself keeps as Python source, which is translated like the program."""
        if name in STANDARD:
            p = Path(sysconfig.get_paths()["stdlib"]).joinpath(*STANDARD[name].split("."))
        else:  # what CPython has in C, or over the threads of the system
            p = Path(__file__).with_name("pylib").joinpath(*name.split("."))
        return next((q for q in (p / "__init__.py", p.with_suffix(".py")) if q.is_file()), None)

    def add_imports(self, limit: int = 200) -> None:
        """Follow the imports to the project's other files."""
        seen: set[str] = set()
        while len(self.names) < limit:
            todo = [n for n in self.names if n not in seen]
            if not todo:
                return
            for name in todo:
                seen.add(name)
                try:
                    tree = ast.parse(self.names[name].read_text(encoding="utf-8-sig"))
                except (SyntaxError, ValueError):
                    continue
                for n in ast.walk(tree):
                    wanted = []
                    if isinstance(n, ast.Import):
                        wanted = [a.name for a in n.names]
                    elif isinstance(n, ast.ImportFrom):
                        base = n.module or ""
                        if n.level:
                            up = name.split(".") if name in self.packages else name.split(".")[:-1]
                            up = up[:len(up) - n.level + 1]
                            base = ".".join([*up, *([n.module] if n.module else [])])
                        wanted = [base, *(f"{base}.{a.name}" if base else a.name for a in n.names)]
                    for w in wanted:
                        parts = w.split(".")
                        for i in range(1, len(parts) + 1):
                            part = ".".join(parts[:i])
                            if part and part not in self.names:
                                f = self.locate(part)
                                if f:
                                    self.names[part] = f
                                    if f.name == "__init__.py":
                                        self.packages.add(part)

    def path(self, name: str) -> str:
        if name == "$rt":
            return "pyrt.js"
        safe = re.sub(r"[^A-Za-z0-9_./-]", "_", name.replace(".", "/"))
        end = "/__init__.js" if name in self.packages else ".js" if safe != "pyrt" else "_.js"
        while self.taken.setdefault((safe + end).lower(), name) != name:
            safe += "_"
        return safe + end

    def relative(self, here: str, there: str) -> str:
        a, b = self.path(here).split("/")[:-1], self.path(there).split("/")
        while a and len(b) > 1 and a[0] == b[0]:
            a, b = a[1:], b[1:]
        return "../" * len(a) + "/".join(b) if a else "./" + "/".join(b)

    def chain(self, here: str, name: str) -> str:
        parts, r = name.split("."), []
        for i in range(1, len(parts) + 1):
            n = ".".join(parts[:i])
            if n in self.names:
                r.append(f"[{js_str(n)}, () => require({js_str(self.relative(here, n))})]")
            elif self.locate_dir(n):
                r.append(f"[{js_str(n)}, null]")
            else:
                break
        return "null" if not r or len(r) < len(parts) else "[" + ", ".join(r) + "]"

    def locate_dir(self, name: str) -> bool:
        return any(n.startswith(name + ".") for n in self.names)


# Standard modules taken from the library of the Python that runs the translator, instead of written again in pyrt.js.
STANDARD = {
    "decimal": "_pydecimal", "fractions": "fractions", "statistics": "statistics", "calendar": "calendar", "html": "html",
    "html.entities": "html.entities", "colorsys": "colorsys", "graphlib": "graphlib", "numbers": "numbers",
    "posixpath": "posixpath", "genericpath": "genericpath", "stat": "stat", "random": "random",
}

CHUNK = re.compile(r'(?:mod\("|\{ const old = lazy\.\w+; mod\(")([\w.]+)"')


def shake(runtime: str, imported: set[str]) -> str:
    """``pyrt.js`` with only the library modules that the program imports, and those that they use."""
    core: list[str] = []
    chunks: list[tuple[str, list[str]]] = []
    into = core
    for line in runtime.split("\n"):
        if line[:1] not in ("", " ", "}"):
            m = CHUNK.match(line)
            into = [] if m else core
            if m:
                chunks.append((m[1], into))
        into.append(line)
    text = {i: "\n".join(lines) for i, (_, lines) in enumerate(chunks)}
    uses = re.compile(r'std\("(\w+)|lazy\.(\w+)')
    todo = [*imported, *(a or b for a, b in uses.findall("\n".join(core)))]
    keep: set[int] = set()
    seen: set[str] = set()
    while todo:
        root = todo.pop().split(".")[0]
        if root in seen:
            continue
        seen.add(root)
        for i, (name, _) in enumerate(chunks):
            if name.split(".")[0] == root:
                keep.add(i)
                todo += [a or b for a, b in uses.findall(text[i])]
    out: list[str] = []
    i, dropped = -1, False
    for line in runtime.split("\n"):
        if line[:1] not in ("", " ", "}"):
            m = CHUNK.match(line)
            if m:
                i += 1
            dropped = bool(m) and i not in keep
        if not dropped:
            out.append(line)
    return "\n".join(out)


def lower(files: list[Path], builtins: frozenset[str], library: bool = False) -> tuple[Project, dict[str, str]]:
    """The project of ``files`` and the JavaScript of each of its modules, by path."""
    project = Project(files, builtins)
    project.add_imports()
    errors, out, broken = [], {}, {}
    for name, file in project.names.items():
        try:
            text = file.read_text(encoding="utf-8-sig")
            out[project.path(name)] = Lower(name, text, project, name in project.packages).module()
        except (SyntaxError, UnicodeDecodeError) as e:
            if len(broken) + 1 == len(project.names) or (file == files[0] and not library):
                errors.append(f"{file.name}: does not parse as Python {sys.version_info[0]}.{sys.version_info[1]}: {e}")
            # Python too stops only when something imports the file.
            broken[name] = f"does not parse as Python {sys.version_info[0]}.{sys.version_info[1]}: {e}"
            out[project.path(name)] = (
                f'"use strict";\nconst $ = require({js_str(project.relative(name, "$rt"))});\n'
                f'throw $.make("SyntaxError", {js_str(getattr(e, "msg", None) or str(e))});\n')
        except (Unsupported, ValueError, RecursionError) as e:
            errors.append(f"{file.name}: {e}")
    if errors:
        raise Unsupported("; ".join(errors))
    project.broken = broken
    return project, out
