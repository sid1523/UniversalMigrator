"""JavaScript modules and strict TypeScript. Python ints are BigInt, floats are numbers."""
from __future__ import annotations

import json
from pathlib import Path
import re

from .builder import Class, E, Function, S
from .emit import Emitter, bare
from .types import T, final

_WORDS = """abstract any arguments as async await boolean break case catch class const continue constructor debugger declare default
delete do else enum eval export extends false finally for from function get if implements import in instanceof interface is keyof let module
namespace never new null number object of package private protected prototype public readonly require return set static string super switch
symbol this throw true try type typeof undefined unknown var void while with yield bigint process Map Set Array Object String Number BigInt
Math Symbol Error Date JSON globalThis console Promise Function Infinity NaN isNaN create Boolean RegExp name length"""
_ARITHMETIC = {"add": "+", "sub": "-", "mul": "*", "and": "&", "or": "|", "xor": "^"}
_ORDER = {"lt": "<", "le": "<=", "gt": ">", "ge": ">="}


class Ecma(Emitter):
    reserved = frozenset(_WORDS.split())
    indent = "  "

    def __init__(self, program, typed: bool):
        super().__init__(program)
        self.typed = typed
        self.plain_cells = set(program.vars)  # closures already share their variables

    def note(self, t: T) -> str:
        return f": {self.type(t)}" if self.typed else ""

    def type(self, t: T) -> str:
        t = final(t)
        if t.k == "list":
            inner = self.type(t.a[0])
            return f"({inner})[]" if "|" in inner or "=>" in inner else f"{inner}[]"
        if t.k == "opt":
            inner = self.type(t.a[0])
            return f"({inner}) | null" if "=>" in inner else f"{inner} | null"
        if t.k == "func":
            return f"({', '.join(f'p{i}: {self.type(p)}' for i, p in enumerate(t.a[:-1]))}) => {self.type(t.a[-1])}"
        if t.k == "class":
            return self.class_name(t.n)
        name = {"int": "bigint", "float": "number", "num": "bigint | number", "bool": "boolean", "str": "string", "path": "string", "none": "void",
                "dict": "PyDict", "counter": "PyDict", "set": "PySet", "deque": "PyDeque", "tuple": "PyTuple", "vtuple": "PyTuple", "bytes": "PyBytes", "bytearray": "bigint[]",
                "pattern": "PyPattern", "match": "PyMatch"}.get(t.k, "any")
        if name.startswith("Py"):
            self.used.add(name)
        return name

    def constant(self, value, t: T) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return f"{value}n" if value >= 0 else f"(-{-value}n)"
        if isinstance(value, float):
            if value != value:
                return "NaN"
            if value in (float("inf"), float("-inf")):
                return "Infinity" if value > 0 else "(-Infinity)"
            text = repr(value)
            text = text[:-2] if text.endswith(".0") else text
            return f"({text})" if text.startswith("-") else text
        if isinstance(value, bytes):
            return self.call_rt("bytes", [f"[{', '.join(map(str, value))}]"])
        return json.dumps(value, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x7f", "\\x7f")

    def number(self, text: str, s: str, d: str) -> str:
        if s == "bool":
            return f"Number({bare(text)})" if d == "float" else f"BigInt({bare(text)})"
        if s == "int" and d == "float":
            return self.call_rt("int_as_float", [bare(text)])
        if s == "num" and d == "float":
            return f"Number({bare(text)})"
        if s == "num":
            return self.call_rt("num_as_int", [bare(text)])
        return text

    def bound(self, e: E, text: str) -> str:
        return self.call_rt("bound", [text, json.dumps(e.v[0])])

    def tuple(self, items: list[str], t: T) -> str:
        return self.call_rt("tuple", [f"[{', '.join(items)}]"])

    vtuple = tuple

    def e_item(self, e: E) -> str:
        return f"{self.x(e.a[0])}.items[{e.v}]"

    def e_tuplecat(self, e: E) -> str:
        return self.call_rt("vtuple_concat", [self.x(a) for a in e.a])

    def e_list(self, e: E) -> str:
        return f"[{', '.join(bare(self.x(a)) for a in e.a)}]"

    def e_set(self, e: E) -> str:
        return self.call_rt("set_of", [self.e_list(e)])

    def e_dict(self, e: E) -> str:
        pairs = zip(e.a[::2], e.a[1::2])
        return self.call_rt("dict_of", [f"[{', '.join(f'[{bare(self.x(k))}, {bare(self.x(v))}]' for k, v in pairs)}]"])

    def e_counter(self, e: E) -> str:
        return self.call_rt("counter_from", ["[]"])

    def e_deque(self, e: E) -> str:
        return self.call_rt("deque_from", ["[]"])

    def e_effect(self, e: E) -> str:
        value = e.v if not isinstance(e.v, bool) and isinstance(e.v, int) else e.v
        shown = self.constant(value, e.t)
        real = [self.x(a) for a in e.a if a.op not in ("var", "const") and not (a.op in ("coerce", "unwrap") and a.a[0].op in ("var", "const"))]
        return f"({', '.join([*real, shown])})" if real else shown

    def e_join(self, e: E) -> str:
        if any(a.op == "const" for a in e.a) and len(e.a) > 1:
            out = []
            for a in e.a:
                if a.op == "const":
                    out.append(json.dumps(a.v, ensure_ascii=False)[1:-1].replace('\\"', '"').replace("`", "\\`").replace("${", "\\${"))
                else:
                    out.append(f"${{{bare(self.x(a))}}}")
            return f"`{''.join(out)}`"
        return f"({' + '.join(self.x(a) for a in e.a)})" if len(e.a) > 1 else self.x(e.a[0])

    def e_print(self, e: E) -> str:
        sep, end, error = e.v
        parts = [bare(self.x(a)) for a in e.a]
        if error or sep.op != "const" or end.op != "const" or sep.v != " " or end.v != "\n":
            return self.call_rt("print_with", [f"[{', '.join(parts)}]", bare(self.x(sep)), bare(self.x(end)), "true" if error else "false"])
        return self.call_rt("print", parts)

    def known(self, e: E) -> str:
        """An operand whose type TypeScript can see; runtime calls return ``any``."""
        text = self.x(e)
        return f"({text} as {self.type(e.t)})" if self.typed and text.startswith("py_") else text

    def e_rt(self, e: E) -> str:
        name, kinds = e.v, [final(a.t).k for a in e.a]
        kind, _, op = name.partition("_")
        if kind in ("int", "float", "num") and op in _ARITHMETIC and kind != "num":
            return f"({self.known(e.a[0])} {_ARITHMETIC[op]} {self.known(e.a[1])})"
        if kind in ("int", "float") and op == "neg":
            return f"(-{self.known(e.a[0])})"
        if name in _ORDER and set(kinds) <= {"int", "float", "num", "bool"}:
            return f"({self.x(e.a[0])} {_ORDER[name]} {self.x(e.a[1])})"
        if name == "eq" and set(kinds) <= {"int", "float", "bool", "str"}:
            return f"({self.x(e.a[0])} === {self.x(e.a[1])})"
        if name == "is_some":
            return f"({self.x(e.a[0])} !== null)"
        if name == "same":
            return f"({self.x(e.a[0])} === {self.x(e.a[1])})"
        if name == "always":
            return f"({self.x(e.a[0])}, true)"
        if name == "iter":
            return self.call_rt("iter", [self.x(e.a[0])])
        if name == "list_append":
            return f"{self.x(e.a[0])}.push({bare(self.x(e.a[1]))})"
        if name == "len" and kinds[0] in ("list", "bytearray"):
            return f"BigInt({self.x(e.a[0])}.length)"
        if name in ("pattern_match", "pattern_search", "pattern_fullmatch", "pattern_findall", "pattern_sub", "pattern_split"):
            m = name.split("_", 1)[1]
            return f"{self.x(e.a[0])}.{m}({', '.join(bare(self.x(a)) for a in e.a[1:])})"
        if name in ("match_group", "match_group_opt", "match_groups", "match_groupdict", "match_start", "match_end", "match_span"):
            m = name.split("_", 1)[1]
            return f"{self.x(e.a[0])}.{m}({', '.join(bare(self.x(a)) for a in e.a[1:])})"
        if name in ("match_group_name", "match_group_name_opt"):
            m = "group" if name == "match_group_name" else "group_opt"
            return f"{self.x(e.a[0])}.{m}({', '.join(bare(self.x(a)) for a in e.a[1:])})"
        return self.call_rt(name, [bare(self.source(a)) for a in e.a], e)

    def source(self, e: E) -> str:
        """A value that is read at once: a list needs no iterator, and an iterator that a variable holds stays open."""
        if final(e.t).k != "iter":
            return self.x(e)
        if e.op == "rt" and e.v == "iter" and final(e.a[0].t).k in ("list", "bytearray"):
            return self.x(e.a[0])
        inner = e
        while inner.op in ("coerce", "unwrap"):
            inner = inner.a[0]
        return self.call_rt("held", [self.x(e)]) if inner.op in ("var", "field", "static") else self.x(e)

    def e_not(self, e: E) -> str:
        inner = self.x(e.a[0])
        m = re.fullmatch(r"\(([\w.$]+) === ([\w.$\"]+)\)", inner)
        if m:
            return f"({m[1]} !== {m[2]})"
        if e.a[0].op == "rt" and e.a[0].v == "is_some" and inner.endswith(" !== null)"):
            return inner[: -len(" !== null)")] + " === null)"
        return f"!{inner}"

    def e_isinstance(self, e: E) -> str:
        return f"({' || '.join(f'{self.x(e.a[0])} instanceof {self.class_name(n)}' for n in e.v)})"

    def e_func(self, e: E) -> str:
        return self.function_name(e.v)

    def e_bound(self, e: E) -> str:
        names = [f"a{i}" for i in range(len(e.v.params) - 1)]
        typed = ", ".join(n + self.note(t) for n, (_, t) in zip(names, e.v.params[1:]))
        return f"(({typed}) => {self.x(e.a[0])}.{self.safe(e.v.node.name)}({', '.join(names)}))"

    def e_invoke(self, e: E) -> str:
        return f"{self.x(e.a[0])}({', '.join(bare(self.x(a)) for a in e.a[1:])})"

    def e_super(self, e: E) -> str:
        return f"super.{self.safe(e.v.node.name)}({', '.join(bare(self.x(a)) for a in e.a[1:])})"

    def e_method(self, e: E) -> str:
        return super().e_method(e)

    def e_lambda(self, e: E) -> str:
        fn = e.v
        kept = self.fn, self.receiver
        self.fn = fn
        params = ", ".join(self.safe(n) + self.note(t) for n, t in fn.params)
        if len(fn.body) == 1 and fn.body[0].op == "return" and fn.body[0].a:
            value = bare(self.x(fn.body[0].a[0]))
            text = f"(({params}) => {f'({value})' if value.startswith('{') else value})"
        else:
            lines = self.body(fn)
            text = "\n".join([f"(({params}){self.note(fn.ret)} => {{", *[self.indent + x if x else x for x in lines], "})"])
        self.fn, self.receiver = kept
        return text

    def e_block(self, e: E) -> str:
        body, result = e.v
        lines = self.block(body, 1)
        return "\n".join([f"((){self.note(e.t)} => {{", *lines, f"{self.indent}return {bare(self.x(E('coerce', e.t, [result])))};", "})()"])

    def block(self, body: list[S], depth: int) -> list[str]:
        lines = [part for line in super().block(body, 0) for part in line.split("\n")]
        return [self.indent * depth + line if line else line for line in lines]

    def declare(self, name: str, t: T, s: S | None = None) -> str:
        return f"{'const' if s is not None and not name.startswith('_t') else 'let'} {name}{self.note(t)}"

    def s_let(self, s: S) -> list[str]:
        name, t = s.v
        value = bare(self.x(E("coerce", t, [s.a[0]])))
        changed = s.a[0].op == "const" and final(t).k == "bool"
        shown = self.note(t) if s.a[0].op in ("list", "const", "dict") else ""
        return [f"{'let' if changed else 'const'} {name}{shown} = {value};"]

    def s_for(self, s: S) -> list[str]:
        name, _ = s.v
        source = s.a[0]
        return self.braces(f"for (const {name} of {bare(self.source(source))})", s.body)

    def s_range(self, s: S) -> list[str]:
        name, _ = s.v
        start, stop, step = s.a
        if step.op == "const" and step.v == 0:
            return ["throw " + self.create(self.p.classes["ValueError"], ['"range() arg 3 must not be zero"']) + ";"]
        if step.op != "const" or not (stop.op == "const" or stop.op == "coerce" and stop.a[0].op == "const"):
            if step.op == "const":
                sign, move = ("<", f"{name}++") if step.v == 1 else (">", f"{name}--") if step.v == -1 else ("<" if step.v > 0 else ">", f"{name} += {step.v}n")
                return self.braces(f"for (let {name} = {bare(self.x(start))}, {name}_end = {bare(self.x(stop))}; {name} {sign} {name}_end; {move})", s.body)
            return self.braces(f"for (const {name} of {self.call_rt('range', [bare(self.x(a)) for a in s.a])})", s.body)
        sign = "<" if step.v > 0 else ">"
        return self.braces(f"for (let {name} = {bare(self.x(start))}; {name} {sign} {bare(self.x(stop))}; {name} += {self.constant(step.v, step.t)})", s.body)

    def s_yield(self, s: S) -> list[str]:
        return [f"yield {bare(self.x(s.a[0]))};"]

    def s_try(self, s: S) -> list[str]:
        out = self.braces("try", s.body)
        if s.v:
            out[-1] = f"}} catch (_caught{': any' if self.typed else ''}) {{"
            out.append(f"{self.indent}const _error = {self.call_rt('caught', ['_caught'])};")
            head = "if"
            for names, var, t, body in s.v:
                test = " || ".join(f"_error instanceof {self.class_name(n)}" for n in names)
                text = "\n".join(self.block(body, 0))
                inside = [f"const {var} = _error;"] if re.search(rf"\b{var}\b", text) else []
                if head == "if":
                    out.append(f"{self.indent}if ({test}) {{")
                else:
                    out[-1] = f"{self.indent}}} else if ({test}) {{"
                out += [self.indent * 2 + x if x else x for x in [*inside, *text.split("\n")] if x]
                out.append(f"{self.indent}}}")
                head = "else"
            out[-1] = f"{self.indent}}} else {{"
            out += [f"{self.indent * 2}throw _error;", f"{self.indent}}}", "}"]
        if s.other:
            out[-1] = "} finally {"
            out += [*self.block(s.other, 1), "}"]
        return out

    def body(self, fn: Function) -> list[str]:
        out = [f"let {self.safe(n)}{self.note(t) + ' | undefined as any' if False else self.late(t)};" for n, t, _, _ in self.locals_of(fn)]
        return out + self.block(fn.body, 0)

    def late(self, t: T) -> str:
        return ": any" if self.typed else ""

    def function(self, fn: Function, head: str) -> list[str]:
        self.fn = fn
        first = fn.cls is not None and self.p.classes[fn.cls.name].kinds.get(fn.node.name) != "staticmethod"
        self.receiver = fn.params[0][0] if first and not fn.static else ""
        params = ", ".join(self.safe(n) + self.note(t) for n, t in fn.params[1 if first else 0:])
        if fn.generator:
            lines = self.body(fn)
            text = [f"{head}({params}){': any' if self.typed else ''} {{", f"{self.indent}return (function* ({'this: any' if self.typed and first else ''}){': any' if self.typed else ''} {{",
                    *[self.indent * 2 + x if x else x for x in lines], f"{self.indent}}}).call({'this' if first else 'undefined'});", "}"]
        else:
            text = [f"{head}({params}){self.note(fn.ret)} {{", *[self.indent + x if x else x for x in self.body(fn)], "}"]
        self.receiver = ""
        return text

    def class_(self, cls: Class) -> list[str]:
        base = f" extends {self.class_name(cls.base.name)}" if cls.base else ""
        out = [f"class {self.safe(cls.name)}{base} {{"]
        for name, t in self.fields(cls):
            start = f" = {self.static_name(next(c.name for c in cls.mro if name in c.statics), name)}" if any(name in c.statics for c in cls.mro) and self.class_value(cls, name) else ""
            out.append(f"  {self.field(name)}{('!' if not start else '') + self.note(t) if self.typed else ''}{start};")
        for c, name, t in self.statics():
            if c == cls.name:
                out.append(f"  static {self.safe(name)}{': any' if self.typed else ''};")
        owner = cls.find("__init__")
        if cls.name in self.p.instantiated:
            init = owner.built["__init__"] if owner else None
            params = init.params[1:] if init else [("msg", T("str"))] if cls.is_error else []
            typed = ", ".join(self.safe(n) + self.note(t) for n, t in params)
            names = ", ".join(self.safe(n) for n, _ in params)
            out.append(f"  static {'override ' if False else ''}create({typed}){': any' if self.typed else ''} {{")
            out.append(f"    const made{': any' if self.typed else ''} = new {self.safe(cls.name)}();")
            if init:
                out.append(f"    made.init_({names});")
            elif cls.is_error:
                out.append("    made.msg = msg;")
            out += ["    return made;", "  }"]
        for name, fn in cls.built.items():
            head = ("static " if fn.static else "") + self.safe(name)
            out += [self.indent + x if x else x for x in self.function(fn, head)]
        return [*out, "}", ""]

    def class_value(self, cls: Class, name: str) -> bool:
        return any((c, n) == (d.name, name) for c, n, _ in self.statics() for d in cls.mro)

    def program(self) -> str:
        main_body = self.function(self.p.main, "function py_main")
        parts: list[str] = []
        for cls in self.classes():
            parts += self.class_(cls)
        for name, t, _ in self.globals():
            parts.append(f"let {name}{self.late(t)};")
        for fn in self.functions():
            parts += [*self.function(fn, f"function {self.function_name(fn)}"), ""]
        parts += [*main_body, "", f"{self.runtime('run')}(py_main);", ""]
        text = "\n".join(parts)
        return f"{self.library(text)}\n// ---- program ----\n\n{text}"

    def library(self, text: str) -> str:
        source = (Path(__file__).parent / "runtime" / "py_rt.ts").read_text(encoding="utf-8")
        if self.typed:
            source = re.sub(r"\b(let|const) (\w+) = ", r"\1 \2: any = ", source)
            source = re.sub(r"^function\*? py_.*$", lambda m: re.sub(r"(?<=[(\s])(\w+): any(?=[,)])", r"\1?: any", m[0].split("): any {")[0] + ")") [:-1] + "): any {" + m[0].split("): any {", 1)[1], source, flags=re.M)
        else:
            source = re.sub(r": any(?:\[\])?(?=[,;)= {])|!(?=: any)| as any\b", "", re.sub(r"^declare .*\n", "", source, flags=re.M))
        blocks = [b for b in re.split(r"\n(?=(?:function\*?|class|const|let|declare) )", source) if b.strip()]
        named = [(re.match(r"(?:declare )?(?:function\*?|class|const|let) (\w+)", b), b) for b in blocks]
        wanted, todo = set(), [w for w in set(re.findall(r"\w+", text))]
        table = {m[1]: b for m, b in named if m}
        while todo:
            name = todo.pop()
            if name in table and name not in wanted:
                wanted.add(name)
                todo.extend(set(re.findall(r"\w+", table[name])))
        return "\n".join(b.rstrip() for m, b in named if m is None or m[1] in wanted) + "\n"
