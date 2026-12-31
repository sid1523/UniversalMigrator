"""Direct Rust 2021 backend for ``compiler_pipeline.py_direct``.

Emits a single standalone Rust 2021 file starting with ``#![forbid(unsafe_code)]``
with zero external crates and 100% deterministic output.
"""
from __future__ import annotations

import ast
from pathlib import Path

from .builder import Class, E, Function, S
from .emit import Emitter, walk
from .library import EXCEPTIONS
from .types import FLOAT, T, Unsupported, final, same

_WORDS = frozenset(
    """as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut
    pub ref return self Self static struct super trait true type unsafe use where while abstract become box do final macro
    override priv try typeof unsized virtual yield main str char bool i8 i16 i32 i64 i128 isize u8 u16 u32 u64 u128 usize
    f32 f64 String Vec Option Some None Result Ok Err Box Rc RefCell VecDeque BTreeMap Default Clone Copy Debug PartialEq
    Eq PartialOrd Ord Hash Iterator From Into Drop""".split()
)

_FALLIBLE_OPS = frozenset(
    {
        "int_floordiv",
        "int_mod",
        "int_truediv",
        "int_lshift",
        "int_rshift",
        "pow_mod",
        "float_truediv",
        "float_mod",
        "float_floordiv",
        "float_pow",
        "num_truediv",
        "num_floordiv",
        "num_mod",
        "float_to_int",
        "num_to_int",
        "round_int",
        "str_to_int",
        "str_to_float",
        "ord",
        "chr",
        "format",
        "str",
        "repr",
        "hash",
        "eq",
        "lt",
        "le",
        "gt",
        "ge",
        "truth",
        "print_all",
        "input",
        "sys_exit",
        "sys_exit_message",
        "list_get",
        "list_set",
        "list_del",
        "list_slice",
        "list_set_slice",
        "list_from",
        "list_extend",
        "list_pop",
        "list_index",
        "list_remove",
        "list_count",
        "list_contains",
        "list_sort",
        "list_sort_by",
        "vtuple_get",
        "vtuple_slice",
        "vtuple_from",
        "vtuple_index",
        "vtuple_count",
        "vtuple_contains",
        "bytes_get",
        "bytes_slice",
        "bytes_from",
        "bytes_zero",
        "bytearray_zero",
        "bytearray_from",
        "bytearray_append",
        "bytearray_extend",
        "bytearray_set",
        "deque_get",
        "deque_set",
        "deque_from",
        "deque_pop",
        "deque_popleft",
        "deque_extend",
        "deque_extendleft",
        "deque_count",
        "deque_contains",
        "dict_get",
        "dict_set",
        "dict_find",
        "dict_find_opt",
        "dict_get_or",
        "dict_contains",
        "dict_del",
        "dict_pop",
        "dict_pop_opt",
        "dict_popitem",
        "dict_setdefault",
        "dict_update",
        "dict_or",
        "dict_plain",
        "dict_copy",
        "dict_from",
        "counter_from",
        "counter_update",
        "counter_add",
        "counter_sub",
        "set_from",
        "set_add",
        "set_discard",
        "set_remove",
        "set_contains",
        "set_copy",
        "set_update",
        "set_union",
        "set_intersection",
        "set_difference",
        "set_or",
        "set_and",
        "set_sub",
        "set_xor",
        "set_iand",
        "set_isub",
        "set_ixor",
        "set_issubset",
        "set_issuperset",
        "set_isdisjoint",
        "set_le",
        "set_ge",
        "set_lt",
        "set_gt",
        "next",
        "next_opt",
        "iter_contains",
        "unpack",
        "sorted",
        "sorted_by",
        "min",
        "max",
        "min_by",
        "max_by",
        "min_opt",
        "max_opt",
        "min_opt_by",
        "max_opt_by",
        "sum_int",
        "sum_bool",
        "sum_float",
        "sum_num",
        "str_get",
        "str_slice",
        "str_split",
        "str_rsplit",
        "str_join",
        "str_find",
        "str_rfind",
        "str_index",
        "str_rindex",
        "str_count",
        "str_startswith",
        "str_partition",
        "str_rpartition",
        "str_ljust",
        "str_rjust",
        "str_center",
        "enum_by_name",
        "enum_by_value",
        "math_sqrt",
        "math_exp",
        "math_log",
        "math_log2",
        "math_log10",
        "math_log1p",
        "math_sin",
        "math_cos",
        "math_tan",
        "math_asin",
        "math_acos",
        "math_pow",
        "math_fmod",
        "math_floor",
        "math_ceil",
        "math_trunc",
        "math_isqrt",
        "math_factorial",
        "math_perm",
        "math_comb",
        "re_compile",
        "re_match",
        "re_search",
        "re_fullmatch",
        "re_findall",
        "re_sub",
        "re_split",
        "pattern_match",
        "pattern_search",
        "pattern_fullmatch",
        "pattern_findall",
        "pattern_sub",
        "pattern_split",
        "match_group",
        "match_group_opt",
        "match_group_name",
        "match_group_name_opt",
        "match_start",
        "match_end",
        "match_span",
        "json_loads_str",
        "json_loads_list_str",
        "json_loads_list_int",
        "json_loads_dict_str",
        "json_loads_dict_int",
    }
)


def _rust_str(text: str) -> str:
    out = ['"']
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\0":
            out.append("\\0")
        elif ord(ch) < 32 or ord(ch) == 127:
            out.append(f"\\u{{{ord(ch):x}}}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def bare(text: str) -> str:
    return text


def _is_copy(t: T) -> bool:
    t = final(t)
    return t.k in ("int", "float", "bool", "none", "num")


class Rust(Emitter):
    target = "rust"
    reserved = _WORDS
    indent = "    "
    self_name = "self"
    arrow = "."

    def __init__(self, program):
        super().__init__(program)
        self.plain_cells: set[str] = set()
        self.opt_keys: set[str] = set()
        self.global_keys: set[str] = set()
        self.static_map: dict[tuple[str, str], str] = {}
        self.loop_depth = 0
        self.scope_depth = 0
        self.try_stack: list[tuple[int, int, str]] = []
        self._roots: dict[str, Class] = {}
        self._families: dict[str, list[Class]] = {}
        self._cur_ret = "()"
        self._tmp_n = 0
        self.cell_keys: set[str] = set()
        self._init_hierarchies()
        self._init_cells()

    def _init_cells(self) -> None:
        """Mark every captured variable that is mutated anywhere (or flagged as cell by walker) as a PyCell."""
        assigned: set[str] = set()
        captured: set[str] = set()
        explicit_cells: set[str] = set()

        def scan(fn: Function) -> None:
            for node in walk(fn.body):
                if isinstance(node, E) and node.op == "var":
                    _name, kind, key = node.v
                    if kind == "cell" and key:
                        explicit_cells.add(key)
                    if key and kind != "global" and not self.home(fn, key):
                        captured.add(key)
                if isinstance(node, S) and node.op == "assign" and node.a[0].op == "var":
                    _name, kind, key = node.a[0].v
                    if key and kind != "global":
                        assigned.add(key)
                if isinstance(node, E) and node.op == "lambda":
                    scan(node.v)

        scan(self.p.main)
        for fn in self.p.done.values():
            scan(fn)
        self.cell_keys = explicit_cells | (captured & assigned)

    def _fresh(self, prefix: str = "_r") -> str:
        self._tmp_n += 1
        return f"{prefix}{self._tmp_n}"

    def _init_hierarchies(self) -> None:
        used = self.classes()
        used_names = {c.name for c in used}
        # Include any non-exception base classes referenced by used classes
        all_user: list[Class] = []
        seen: set[str] = set()
        for c in used:
            if c.is_error:
                continue
            for anc in reversed(c.mro):
                if anc.node is not None and anc.name not in seen:
                    seen.add(anc.name)
                    all_user.append(anc)
        self._user_classes = all_user
        self._user_names = used_names | seen
        for c in all_user:
            root = [a for a in c.mro if a.node is not None][-1]
            self._roots[c.name] = root
            self._families.setdefault(root.name, [])
            if c not in self._families[root.name]:
                self._families[root.name].append(c)

    def _is_err_class(self, name: str) -> bool:
        return name in self.p.classes and self.p.classes[name].is_error

    def _has_subs(self, cls: Class) -> bool:
        root = self._roots[cls.name]
        return len(self._families.get(root.name, [])) > 1

    def _is_root(self, cls: Class) -> bool:
        return self._roots[cls.name] is cls

    def _root_of(self, cls: Class) -> Class:
        return self._roots[cls.name]

    def _family(self, root: Class) -> list[Class]:
        return self._families[root.name]

    # ---- names & types -------------------------------------------------------------------------------------------

    def safe(self, name: str) -> str:
        if name == "_":
            return "_unused_"
        if name.startswith("__") and name.endswith("__"):
            return name.strip("_") + "_"
        if not name.isascii():
            name = "".join(c if c.isascii() else f"u{ord(c):x}" for c in name)
        if name in self.reserved or name.startswith("py_") or name.startswith("Py"):
            return name + "_"
        return name

    def class_name(self, name: str) -> str:
        if self._is_err_class(name):
            return "PyErr"
        return self.safe(name)

    def type(self, t: T) -> str:
        t = final(t)
        if t.k == "int":
            return "i64"
        if t.k == "float":
            return "f64"
        if t.k == "num":
            return "PyNum"
        if t.k == "bool":
            return "bool"
        if t.k == "str":
            return "String"
        if t.k == "path":
            return "String"
        if t.k == "pattern":
            return "PyPattern"
        if t.k == "match":
            return "PyMatch"
        if t.k == "bytes":
            return "PyBytes"
        if t.k == "none":
            return "()"
        if t.k == "bytearray":
            return "PyList<i64>"
        if t.k == "opt":
            return f"Option<{self.type(t.a[0])}>"
        if t.k == "list":
            return f"PyList<{self.type(t.a[0])}>"
        if t.k == "set":
            return f"PySet<{self.type(t.a[0])}>"
        if t.k == "deque":
            return f"PyDeque<{self.type(t.a[0])}>"
        if t.k == "vtuple":
            return f"PyVTuple<{self.type(t.a[0])}>"
        if t.k == "iter":
            return f"PyIter<{self.type(t.a[0])}>"
        if t.k in ("dict", "counter"):
            return f"PyDict<{self.type(t.a[0])}, {self.type(t.a[1])}>"
        if t.k == "tuple":
            if len(t.a) == 0:
                return "()"
            if len(t.a) == 1:
                return f"({self.type(t.a[0])},)"
            if len(t.a) > 12:
                raise Unsupported(self.fn.node, f"tuples with {len(t.a)} elements are not supported in Rust backend")
            return f"({', '.join(self.type(a) for a in t.a)})"
        if t.k == "func":
            ps = ", ".join(self.type(p) for p in t.a[:-1])
            ret = self.type(t.a[-1])
            return f"Rc<dyn Fn({ps}) -> Result<{ret}, PyErr>>"
        if t.k == "class":
            return self.class_name(t.n)
        if t.k == "cls":
            return "()"
        raise Unsupported(self.fn.node, f"unsupported type in Rust backend: {t!r}")

    def constant(self, value, t: T) -> str:
        if value is None:
            return "()"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            if value == -(2**63):
                return "i64::MIN"
            return f"({value}_i64)" if value < 0 else f"{value}_i64"
        if isinstance(value, float):
            if value != value:
                return "f64::NAN"
            if value == float("inf"):
                return "f64::INFINITY"
            if value == float("-inf"):
                return "f64::NEG_INFINITY"
            if value == 0.0 and str(value).startswith("-"):
                return "(-0.0_f64)"
            text = repr(value)
            if "." not in text and "e" not in text and "E" not in text:
                text += ".0"
            return f"({text}_f64)" if text.startswith("-") else f"{text}_f64"
        if isinstance(value, bytes):
            bs = ", ".join(f"{b}u8" for b in value)
            return f"PyBytes::from_vec(vec![{bs}])"
        if isinstance(value, str):
            return f"{_rust_str(value)}.to_string()"
        raise Unsupported(self.fn.node, f"unsupported constant in Rust backend: {value!r}")

    # ---- conversions ---------------------------------------------------------------------------------------------

    def nothing(self, t: T) -> str:
        t = final(t)
        if t.k == "opt":
            return f"None::<{self.type(t.a[0])}>"
        return "None"

    def wrap(self, text: str, t: T) -> str:
        return f"Some({bare(text)})"

    def number(self, text: str, s: str, d: str) -> str:
        if s == d:
            return text
        return f"py_{s}_as_{d}({bare(text)})"

    def upcast(self, text: str, s: T, d: T) -> str:
        sc = self.p.classes[s.n]
        dc = self.p.classes[d.n]
        if sc.is_error and dc.is_error:
            return text
        if sc.name == dc.name:
            return text
        root = self._root_of(dc)
        if sc is root:
            return text
        base_expr = f"{text}.0.clone()"
        if dc is root:
            return base_expr
        return f"{self.class_name(dc.name)}({base_expr})"

    def map_some(self, e: E, s: T, d: T) -> str:
        val = self.x(e)
        inner_s = s.a[0]
        inner_d = d.a[0]
        if same(inner_s, inner_d):
            return val
        tmp = self._fresh("_opt")
        conv = self.convert(E("var", inner_s, v=(tmp, "local", "")), inner_s, inner_d)
        return f"match {val} {{ Some({tmp}) => Some({conv}), None => None::<{self.type(inner_d)}> }}"

    def convert(self, e: E, s: T, d: T) -> str:
        if s.k == "none" and d.k == "opt":
            return self.nothing(d)
        if same(s, d) or {s.k, d.k} == {"path", "str"}:
            return self.x(e)
        if s.k in ("func", "list", "dict", "set", "deque", "iter", "counter", "vtuple", "none", "cls") and d.k == s.k:
            return self.x(e)
        if d.k == "opt":
            if s.k == "opt":
                return self.map_some(e, s, d)
            return self.wrap(self.convert(e, s, d.a[0]), d)
        if s.k == "opt":
            inner = E("unwrap", s.a[0], [e])
            return self.convert(inner, s.a[0], d)
        if s.k == d.k == "class":
            return self.upcast(self.x(e), s, d)
        if s.k == "tuple" and d.k in ("tuple", "vtuple"):
            wants = d.a if d.k == "tuple" else [d.a[0]] * len(s.a)
            if e.op == "tuple":
                items = [self.convert(x, a, b) for x, a, b in zip(e.a, s.a, wants)]
            elif e.op == "var":
                items = [self.convert(E("item", a, [e], i), a, b) for i, (a, b) in enumerate(zip(s.a, wants))]
            else:
                tmp = self._fresh("_tc")
                held = E("var", s, v=(tmp, "local", ""))
                items = [self.convert(E("item", a, [held], i), a, b) for i, (a, b) in enumerate(zip(s.a, wants))]
                body = self.tuple(items, d) if d.k == "tuple" else self.vtuple(items, d)
                return f"{{ let {tmp}: {self.type(s)} = {bare(self.x(e))}; {body} }}"
            return self.tuple(items, d) if d.k == "tuple" else self.vtuple(items, d)
        if s.k in ("bool", "int", "float", "num") and d.k in ("int", "float", "num"):
            if e.op == "const" and s.k == "int" and d.k == "float" and abs(e.v) <= 2**53:
                return self.constant(float(e.v), FLOAT)
            return self.number(self.x(e), s.k, d.k)
        raise Unsupported(self.fn.node, f"a {s!r} cannot be used as a {d!r}")

    def tuple(self, items: list[str], t: T) -> str:
        if len(items) == 0:
            return "()"
        if len(items) == 1:
            return f"({items[0]},)"
        return f"({', '.join(items)})"

    def vtuple(self, items: list[str], t: T) -> str:
        t = final(t)
        elem_t = self.type(t.a[0]) if t.a else "()"
        if not items:
            return f"PyVTuple::<{elem_t}>::from_vec(vec![])"
        return f"PyVTuple::from_vec(vec![{', '.join(items)}])"

    # ---- expressions ---------------------------------------------------------------------------------------------

    def _raw_var_name(self, e: E) -> str:
        name, _kind, _key = e.v
        if name == self.receiver:
            return self.self_name
        return self.safe(name)

    def e_var(self, e: E) -> str:
        name, kind, key = e.v
        if name == self.receiver:
            return f"{self.self_name}.clone()"
        sname = self.safe(name)
        if key in self.global_keys or kind == "global":
            gfield = f"g_{sname}"
            if key in self.p.checked:
                return f"py_bound(&PY_GLOBALS.with(|_g| _g.borrow().{gfield}.clone()), {_rust_str(name)})?"
            return f"PY_GLOBALS.with(|_g| _g.borrow().{gfield}.clone()).unwrap_or_else(|| py_trap({_rust_str(f'uninitialized global {name}')}))"
        if kind == "cell" or key in self.cell_keys:
            if key in self.opt_keys:
                if key in self.p.checked:
                    return f"py_bound(&{sname}.borrow().clone(), {_rust_str(name)})?"
                return f"{sname}.borrow().clone().unwrap_or_else(|| py_trap({_rust_str(f'uninitialized local {name}')}))"
            return f"{sname}.borrow().clone()"
        if key in self.opt_keys:
            if key in self.p.checked:
                return f"py_bound(&{sname}, {_rust_str(name)})?"
            return f"{sname}.clone().unwrap_or_else(|| py_trap({_rust_str(f'uninitialized local {name}')}))"
        return f"{sname}.clone()"

    def e_unwrap(self, e: E) -> str:
        return f"py_unwrap({bare(self.x(e.a[0]))})"

    def e_item(self, e: E) -> str:
        tup = self.x(e.a[0])
        return f"{tup}.{e.v}.clone()"

    def e_tuple(self, e: E) -> str:
        if not e.a:
            raise Unsupported(self.fn.node, "an empty tuple is not supported for Rust")
        return self.tuple([self.x(a) for a in e.a], final(e.t))

    def e_vtuple(self, e: E) -> str:
        return self.vtuple([self.x(a) for a in e.a], final(e.t))

    def e_tuplecat(self, e: E) -> str:
        temps = []
        lets = []
        for a in e.a:
            tn = self._fresh("_cat")
            lets.append(f"let {tn} = {self.x(a)};")
            temps.append((tn, len(final(a.t).a)))
        items = [f"{tn}.{i}.clone()" for tn, n in temps for i in range(n)]
        if len(items) > 12:
            raise Unsupported(self.fn.node, "concatenated tuple with more than 12 elements is not supported")
        return f"{{ {' '.join(lets)} {self.tuple(items, final(e.t))} }}"

    def e_list(self, e: E) -> str:
        t = final(e.t)
        elem_t = self.type(t.a[0])
        if not e.a:
            return f"PyList::<{elem_t}>::new()"
        return f"PyList::from_vec(vec![{', '.join(bare(self.x(a)) for a in e.a)}])"

    def e_set(self, e: E) -> str:
        t = final(e.t)
        elem_t = self.type(t.a[0])
        if not e.a:
            return f"PySet::<{elem_t}>::new()"
        return f"PySet::from_vec(vec![{', '.join(bare(self.x(a)) for a in e.a)}])?"

    def e_dict(self, e: E) -> str:
        t = final(e.t)
        kt, vt = self.type(t.a[0]), self.type(t.a[1])
        if not e.a:
            return f"PyDict::<{kt}, {vt}>::new()"
        pairs = [f"({bare(self.x(k))}, {bare(self.x(v))})" for k, v in zip(e.a[::2], e.a[1::2])]
        return f"PyDict::from_pairs(vec![{', '.join(pairs)}])?"

    def e_counter(self, e: E) -> str:
        t = final(e.t)
        kt = self.type(t.a[0])
        return f"PyDict::<{kt}, i64>::new_counter()"

    def e_deque(self, e: E) -> str:
        t = final(e.t)
        elem_t = self.type(t.a[0])
        return f"PyDeque::<{elem_t}>::new()"

    def e_effect(self, e: E) -> str:
        reals = [
            self.x(a)
            for a in e.a
            if a.op not in ("var", "const") and not (a.op in ("coerce", "unwrap") and a.a[0].op in ("var", "const"))
        ]
        val = self.constant(e.v, final(e.t))
        if not reals:
            return val
        stmts = "; ".join(f"let _ = {r}" for r in reals)
        return f"{{ {stmts}; {val} }}"

    def e_join(self, e: E) -> str:
        if not e.a:
            return "String::new()"
        if len(e.a) == 1:
            return self.x(e.a[0])
        tmp = self._fresh("_j")
        stmts = [f"let mut {tmp} = String::new();"]
        for a in e.a:
            if a.op == "const" and isinstance(a.v, str):
                if a.v:
                    stmts.append(f"{tmp}.push_str({_rust_str(a.v)});")
            else:
                stmts.append(f"{tmp}.push_str(&({bare(self.x(a))}));")
        stmts.append(tmp)
        return f"{{ {' '.join(stmts)} }}"

    def e_print(self, e: E) -> str:
        sep, end, error = e.v
        parts = [bare(self.x(a)) for a in e.a]
        arr = f"&[{', '.join(parts)}]" if parts else "&[]"
        if error or sep.op != "const" or end.op != "const" or sep.v != " " or end.v != "\n":
            return f"py_print_with({arr}, &({bare(self.x(sep))}), &({bare(self.x(end))}), {'true' if error else 'false'})"
        return f"py_print({arr})"

    def e_and(self, e: E) -> str:
        return f"({' && '.join(self.x(a) for a in e.a)})"

    def e_or(self, e: E) -> str:
        return f"({' || '.join(self.x(a) for a in e.a)})"

    def e_not(self, e: E) -> str:
        return f"!({bare(self.x(e.a[0]))})"

    def e_cond(self, e: E) -> str:
        a, b, c = e.a[0], E("coerce", e.t, [e.a[1]]), E("coerce", e.t, [e.a[2]])
        return f"(if {bare(self.x(a))} {{ {bare(self.x(b))} }} else {{ {bare(self.x(c))} }})"

    def e_block(self, e: E) -> str:
        body, result = e.v
        lines = self.block(body, 1)
        res_expr = self.x(E("coerce", e.t, [result]))
        return "\n".join(["{", *lines, f"{self.indent}{res_expr}", "}"])

    def e_field(self, e: E) -> str:
        obj_expr = self.x(e.a[0])
        obj_cls = self.p.classes[final(e.a[0].t).n]
        if obj_cls.is_error:
            if e.v == "msg":
                return f"{obj_expr}.msg.clone()"
            raise Unsupported(self.fn.node, f"custom attribute {obj_cls.name}.{e.v} on exception is not supported")
        return f"{obj_expr}._get_{self.field(e.v)}()"

    def e_static(self, e: E) -> str:
        cls_name, attr = e.v
        gfield = self._static_field(cls_name, attr)
        return f"PY_GLOBALS.with(|_g| _g.borrow().{gfield}.clone()).unwrap_or_else(|| py_trap({_rust_str(f'uninitialized {cls_name}.{attr}')}))"

    def e_call(self, e: E) -> str:
        fn = e.v
        args = [bare(self.x(a)) for a in e.a if a.op != "cls"]
        if fn.cls is not None:
            return self.static_call(fn, args)
        return f"{self.function_name(fn)}({', '.join(args)})?"

    def static_call(self, fn: Function, args: list[str]) -> str:
        return f"{self.class_name(fn.cls.name)}::{self.safe(fn.node.name)}({', '.join(args)})?"

    def e_method(self, e: E) -> str:
        recv = bare(self.x(e.a[0]))
        args = [bare(self.x(a)) for a in e.a[1:]]
        return f"{recv}.{self.safe(e.v.node.name)}({', '.join(args)})?"

    def e_super(self, e: E) -> str:
        fn = e.v
        recv = bare(self.x(e.a[0]))
        args = [bare(self.x(a)) for a in e.a[1:]]
        owner = fn.cls
        recv_cls = self.p.classes[final(e.a[0].t).n]
        if owner is recv_cls:
            return f"{self.class_name(owner.name)}::_impl_{self.safe(fn.node.name)}(&{recv}, {', '.join(args)})?"
        root = self._root_of(owner)
        if owner is root:
            return f"{self.class_name(owner.name)}::_impl_{self.safe(fn.node.name)}(&{recv}.0, {', '.join(args)})?"
        return f"{self.class_name(owner.name)}::_impl_{self.safe(fn.node.name)}(&{self.class_name(owner.name)}({recv}.0.clone()), {', '.join(args)})?"

    def e_new(self, e: E) -> str:
        cls, _ = e.v
        args = [bare(self.x(a)) for a in e.a]
        if cls.is_error:
            msg = args[0] if args else "String::new()"
            return f"PyErr::new({_rust_str(cls.name)}, {msg})"
        return f"{self.class_name(cls.name)}::create({', '.join(args)})?"

    def e_isinstance(self, e: E) -> str:
        obj = bare(self.x(e.a[0]))
        obj_t = final(e.a[0].t)
        if obj_t.k == "class" and self._is_err_class(obj_t.n):
            checks = [f"{obj}.is({_rust_str(n)})" for n in e.v]
            return f"({' || '.join(checks)})"
        checks = []
        for n in e.v:
            if n not in self.p.classes or self._is_err_class(n):
                checks.append("false")
                continue
            target_cls = self.p.classes[n]
            root = self._root_of(target_cls)
            if not self._has_subs(root):
                checks.append("true")
                continue
            variants = [
                f"{root.name}Ext::{c.name}" + ("" if c is root else "(_)")
                for c in self._family(root)
                if target_cls in c.mro
            ]
            pat = " | ".join(variants)
            recv_expr = f"{obj}.0.0" if (obj_t.k == "class" and not self._is_root(self.p.classes[obj_t.n])) else f"{obj}.0"
            checks.append(f"matches!({recv_expr}.borrow()._ext, {pat})")
        return f"({' || '.join(checks)})"

    def e_func(self, e: E) -> str:
        fn = e.v
        fname = self.function_name(fn)
        ps = [f"a{i}: {self.type(t)}" for i, (_, t) in enumerate(fn.params)]
        ptypes = ", ".join(self.type(t) for _, t in fn.params)
        args = ", ".join(f"a{i}" for i in range(len(fn.params)))
        ret = self.type(fn.ret)
        return f"(Rc::new(move |{', '.join(ps)}| -> Result<{ret}, PyErr> {{ {fname}({args}) }}) as Rc<dyn Fn({ptypes}) -> Result<{ret}, PyErr>>)"

    def e_bound(self, e: E) -> str:
        fn = e.v
        recv = self._fresh("_recv")
        recv_val = bare(self.x(e.a[0]))
        mname = self.safe(fn.node.name)
        ps = [f"a{i}: {self.type(t)}" for i, (_, t) in enumerate(fn.params[1:])]
        ptypes = ", ".join(self.type(t) for _, t in fn.params[1:])
        args = ", ".join(f"a{i}" for i in range(len(fn.params) - 1))
        ret = self.type(fn.ret)
        return f"{{ let {recv} = {recv_val}; Rc::new(move |{', '.join(ps)}| -> Result<{ret}, PyErr> {{ {recv}.{mname}({args}) }}) as Rc<dyn Fn({ptypes}) -> Result<{ret}, PyErr>> }}"

    def e_invoke(self, e: E) -> str:
        callee = self.x(e.a[0])
        args = [bare(self.x(a)) for a in e.a[1:]]
        return f"({callee})({', '.join(args)})?"

    def _free_vars(self, fn: Function) -> list[tuple[str, str, str]]:
        params = {n for n, _ in fn.params}
        seen: set[str] = set()
        out: list[tuple[str, str, str]] = []
        for node in walk(fn.body):
            if isinstance(node, E) and node.op == "var":
                name, kind, key = node.v
                if kind == "global" or key in self.global_keys:
                    continue
                if key == "":
                    # Compiler temp from enclosing scope? Skip if declared inside fn.body via s_let/s_for/s_range/s_try
                    continue
                if self.home(fn, key) or name in params:
                    continue
                sname = self.safe(name)
                if sname not in seen:
                    seen.add(sname)
                    out.append((name, kind, key))
        return out

    def e_lambda(self, e: E) -> str:
        fn = e.v
        free = self._free_vars(fn)
        kept = (self.fn, self.receiver, set(self.first), self._cur_ret, list(self.try_stack), self.loop_depth, self.scope_depth)
        self.fn = fn
        self.receiver = ""
        self.try_stack = []
        self.loop_depth = 0
        self.scope_depth = 0
        self._cur_ret = self.type(fn.ret)

        pre_clones: list[str] = []
        for name, kind, key in free:
            sname = self.safe(name)
            if kind == "cell" or key in self.cell_keys:
                pre_clones.append(f"let {sname} = Rc::clone(&{sname});")
            else:
                pre_clones.append(f"let {sname} = {sname}.clone();")

        body_lines = self.body(fn)
        ps = ", ".join(f"{self._param_binding(fn, n)}: {self.type(t)}" for n, t in fn.params)
        ptypes = ", ".join(self.type(t) for _, t in fn.params)
        ret = self.type(fn.ret)
        self.fn, self.receiver, self.first, self._cur_ret, self.try_stack, self.loop_depth, self.scope_depth = kept

        lines = ["{"]
        for c in pre_clones:
            lines.append(f"{self.indent}{c}")
        lines.append(f"{self.indent}Rc::new(move |{ps}| -> Result<{ret}, PyErr> {{")
        for line in body_lines:
            lines.append(f"{self.indent * 2}{line}" if line else "")
        lines.append(f"{self.indent}}}) as Rc<dyn Fn({ptypes}) -> Result<{ret}, PyErr>>")
        lines.append("}")
        return "\n".join(lines)

    # ---- e_rt ----------------------------------------------------------------------------------------------------

    def _ref(self, e: E) -> str:
        return f"&({bare(self.x(e))})"

    def _opt_val(self, args: list[E], idx: int, ty: str) -> str:
        if idx >= len(args):
            return f"None::<{ty}>"
        return f"Some({bare(self.x(args[idx]))})"

    def _opt_str(self, args: list[E], idx: int) -> str:
        if idx >= len(args):
            return "None::<&str>"
        return f"Some({bare(self.x(args[idx]))}.as_str())"

    def e_rt(self, e: E) -> str:
        name = e.v
        a = e.a
        if name.startswith("bytearray_") and name in ("bytearray_get", "bytearray_slice", "bytearray_clear", "bytearray_pop", "bytearray_reverse"):
            name = name.replace("bytearray_", "list_")

        if name == "sum_float" and final(e.t).k == "num":
            return f"py_sum_real({bare(self.x(a[0]))}, {bare(self.x(a[1]))})?"

        # Unary / special ops
        if name == "unwrap":
            return f"py_unwrap({bare(self.x(a[0]))})"
        if name == "or_else":
            return f"py_or_else({bare(self.x(a[0]))}, {bare(self.x(a[1]))})"
        if name == "is_some":
            return f"py_is_some(&({bare(self.x(a[0]))}))"
        if name == "always":
            return f"{{ let _ = {bare(self.x(a[0]))}; true }}"
        if name == "same":
            t0 = final(a[0].t)
            t1 = final(a[1].t)
            e0 = bare(self.x(a[0]))
            e1 = bare(self.x(a[1]))
            if t0.k == "opt" or t1.k == "opt":
                o0 = e0 if t0.k == "opt" else f"Some({e0})"
                o1 = e1 if t1.k == "opt" else f"Some({e1})"
                return f"(match ({o0}, {o1}) {{ (Some(_a), Some(_b)) => Rc::ptr_eq(_a._py_ptr(), _b._py_ptr()), (None, None) => true, _ => false }})"
            if t0.k == "class" and not self._is_err_class(t0.n):
                return f"Rc::ptr_eq({e0}._py_ptr(), {e1}._py_ptr())"
            return f"py_eq(&({e0}), &({e1}))?"
        if name == "abs":
            k = final(a[0].t).k
            fn_name = {"int": "py_int_abs", "float": "py_float_abs", "num": "py_num_abs"}[k]
            return f"{fn_name}({bare(self.x(a[0]))})"
        if name == "class_name":
            t0 = final(a[0].t)
            if t0.k == "class" and self._is_err_class(t0.n):
                return f"py_class_name_err({self._ref(a[0])})"
            return f"{bare(self.x(a[0]))}._py_class_name().to_string()"
        if name == "set_message":
            return f"py_set_message(&mut {self._raw_var_name(a[0])}, {bare(self.x(a[1]))})"
        if name == "error_message":
            return f"py_error_message({self._ref(a[0])})"
        if name == "error_str":
            return f"py_error_str({self._ref(a[0])})"
        if name == "error_repr":
            return f"py_error_repr({self._ref(a[0])})"
        if name == "print_all":
            return f"py_print_all({bare(self.x(a[0]))}, &({bare(self.x(a[1]))}), &({bare(self.x(a[2]))}), {bare(self.x(a[3]))})?"
        if name == "write":
            return f"py_write(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})"
        if name == "argv":
            return "py_argv()"
        if name == "input":
            return f"py_input(&({bare(self.x(a[0]))}))?"
        if name in ("sys_exit", "sys_exit_message"):
            return f"py_{name}({bare(self.x(a[0]))})?"
        if name == "format":
            return f"py_format({self._ref(a[0])}, &({bare(self.x(a[1]))}))?"
        if name in ("str", "repr", "truth", "hash"):
            return f"py_{name}({self._ref(a[0])})?"
        if name in ("eq", "lt", "le", "gt", "ge"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name == "len":
            return f"py_len({self._ref(a[0])})"
        if name in ("iter", "iter_any_order"):
            return f"py_iter({self._ref(a[0])})"
        if name in ("next", "next_opt"):
            return f"py_{name}({self._ref(a[0])})?"
        if name == "iter_contains":
            return f"py_iter_contains({self._ref(a[0])}, {self._ref(a[1])})?"
        if name in ("ord", "str_to_float"):
            return f"py_{name}(&({bare(self.x(a[0]))}))?"
        if name == "str_to_int":
            return f"py_str_to_int(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})?"
        if name == "chr":
            return f"py_chr({bare(self.x(a[0]))})?"
        if name in ("bin", "hex", "oct"):
            return f"py_{name}({bare(self.x(a[0]))})"

        # Math
        if name == "math_log":
            return f"py_math_log({bare(self.x(a[0]))}, {self._opt_val(a, 1, 'f64')})?"

        # Strings
        if name in ("str_strip", "str_lstrip", "str_rstrip"):
            return f"py_{name}(&({bare(self.x(a[0]))}), {self._opt_str(a, 1)})"
        if name in ("str_split", "str_rsplit"):
            return f"py_{name}(&({bare(self.x(a[0]))}), {self._opt_str(a, 1)}, {self._opt_val(a, 2, 'i64')})?"
        if name == "str_replace":
            return f"py_str_replace(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), &({bare(self.x(a[2]))}), {self._opt_val(a, 3, 'i64')})"
        if name in ("str_find", "str_rfind", "str_index", "str_rindex", "str_count"):
            return f"py_{name}(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), {self._opt_val(a, 2, 'i64')}, {self._opt_val(a, 3, 'i64')})?"
        if name == "str_startswith":
            return f"py_str_startswith(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), {self._opt_val(a, 2, 'i64')})?"
        if name in ("str_ljust", "str_rjust", "str_center"):
            return f"py_{name}(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))}, {self._opt_str(a, 2)})?"
        if name == "str_expandtabs":
            return f"py_str_expandtabs(&({bare(self.x(a[0]))}), {self._opt_val(a, 1, 'i64')})"
        if name == "str_join":
            return f"py_str_join(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})?"
        if name.startswith("str_") and name in (
            "str_upper", "str_lower", "str_casefold", "str_swapcase", "str_capitalize", "str_title",
            "str_isdigit", "str_isdecimal", "str_isnumeric", "str_isalpha", "str_isalnum", "str_isspace",
            "str_isupper", "str_islower", "str_splitlines", "str_encode_utf8", "str_encode_ascii", "str_encode_latin1",
        ):
            return f"py_{name}(&({bare(self.x(a[0]))}))"
        if name in ("str_contains", "str_endswith", "str_removeprefix", "str_removesuffix"):
            return f"py_{name}(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}))"
        if name == "str_zfill":
            return f"py_str_zfill(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})"
        if name in ("str_partition", "str_rpartition"):
            return f"py_{name}(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}))?"
        if name == "str_repeat":
            return f"py_str_repeat(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})"
        if name == "str_get":
            return f"py_str_get(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})?"
        if name == "str_slice":
            return f"py_str_slice(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))}, {bare(self.x(a[2]))}, {bare(self.x(a[3]))})?"

        # Bytes / bytearray
        if name in ("bytes_hex", "bytes_decode_utf8", "bytes_decode_ascii", "bytes_decode_latin1"):
            return f"py_{name}({self._ref(a[0])})"
        if name in ("bytes_get", "bytes_concat", "bytes_repeat"):
            q = "?" if name in _FALLIBLE_OPS else ""
            if name == "bytes_concat":
                return f"py_bytes_concat({self._ref(a[0])}, {self._ref(a[1])})"
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}){q}"
        if name == "bytes_slice":
            return f"py_bytes_slice({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))}, {bare(self.x(a[3]))})?"
        if name in ("bytearray_append", "bytearray_extend"):
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))})?"
        if name == "bytearray_set":
            return f"py_bytearray_set({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))})?"

        # List
        if name == "list_pop":
            return f"py_list_pop({self._ref(a[0])}, {self._opt_val(a, 1, 'i64')})?"
        if name == "list_index":
            return f"py_list_index({self._ref(a[0])}, {self._ref(a[1])}, {self._opt_val(a, 2, 'i64')}, {self._opt_val(a, 3, 'i64')})?"
        if name in ("list_remove", "list_count", "list_contains"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name in ("list_get", "list_del", "list_extend", "list_append", "list_repeat"):
            q = "?" if name in _FALLIBLE_OPS else ""
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}){q}"
        if name in ("list_set", "list_insert"):
            q = "?" if name in _FALLIBLE_OPS else ""
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))}){q}"
        if name in ("list_slice", "list_set_slice"):
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))}, {bare(self.x(a[3]))})?"
        if name in ("list_reverse", "list_clear", "list_copy"):
            return f"py_{name}({self._ref(a[0])})"
        if name == "list_concat":
            return f"py_list_concat({self._ref(a[0])}, {self._ref(a[1])})"
        if name == "list_sort":
            return f"py_list_sort({self._ref(a[0])}, {bare(self.x(a[1]))})?"
        if name == "list_sort_by":
            return f"py_list_sort_by({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))})?"

        # VTuple
        if name in ("vtuple_index", "vtuple_count", "vtuple_contains", "vtuple_concat"):
            q = "?" if name in _FALLIBLE_OPS else ""
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])}){q}"
        if name in ("vtuple_get", "vtuple_repeat"):
            q = "?" if name in _FALLIBLE_OPS else ""
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}){q}"
        if name == "vtuple_slice":
            return f"py_vtuple_slice({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))}, {bare(self.x(a[3]))})?"

        # Deque
        if name == "deque_rotate":
            return f"py_deque_rotate({self._ref(a[0])}, {self._opt_val(a, 1, 'i64')})"
        if name in ("deque_count", "deque_contains"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name in ("deque_pop", "deque_popleft"):
            return f"py_{name}({self._ref(a[0])})?"
        if name in ("deque_clear", "deque_copy", "deque_reverse"):
            return f"py_{name}({self._ref(a[0])})"
        if name in ("deque_get", "deque_append", "deque_appendleft", "deque_extend", "deque_extendleft"):
            q = "?" if name in _FALLIBLE_OPS else ""
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}){q}"
        if name == "deque_set":
            return f"py_deque_set({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))})?"

        # Dict & Counter
        if name == "dict_pop":
            if len(a) == 2:
                return f"py_dict_pop({self._ref(a[0])}, {self._ref(a[1])})?"
            return f"py_dict_pop_default({self._ref(a[0])}, {self._ref(a[1])}, {bare(self.x(a[2]))})?"
        if name in ("dict_get", "dict_find", "dict_find_opt", "dict_contains", "dict_del", "dict_pop_opt"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name == "dict_get_or":
            return f"py_dict_get_or({self._ref(a[0])}, {self._ref(a[1])}, {bare(self.x(a[2]))})?"
        if name in ("dict_set", "dict_setdefault"):
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))}, {bare(self.x(a[2]))})?"
        if name in ("dict_update", "dict_or"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name in ("dict_popitem", "dict_plain", "dict_copy"):
            return f"py_{name}({self._ref(a[0])})?"
        if name in ("dict_clear", "dict_keys", "dict_values", "dict_items"):
            return f"py_{name}({self._ref(a[0])})"
        if name == "counter_most_common":
            return f"py_counter_most_common({self._ref(a[0])}, {self._opt_val(a, 1, 'i64')})"
        if name == "counter_total":
            return f"py_counter_total({self._ref(a[0])})"
        if name == "counter_update":
            return f"py_counter_update({self._ref(a[0])}, {bare(self.x(a[1]))})?"
        if name in ("counter_add", "counter_sub"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"

        # Set
        if name in ("set_discard", "set_remove", "set_contains"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name in ("set_add", "set_update", "set_union", "set_intersection", "set_difference"):
            return f"py_{name}({self._ref(a[0])}, {bare(self.x(a[1]))})?"
        if name in ("set_or", "set_and", "set_sub", "set_xor", "set_iand", "set_isub", "set_ixor", "set_issubset", "set_issuperset", "set_isdisjoint", "set_le", "set_ge", "set_lt", "set_gt"):
            return f"py_{name}({self._ref(a[0])}, {self._ref(a[1])})?"
        if name == "set_clear":
            return f"py_set_clear({self._ref(a[0])})"
        if name == "set_copy":
            return f"py_set_copy({self._ref(a[0])})?"

        # Enum
        if name == "enum_by_name":
            cls_name = final(e.t).n
            return f"py_enum_by_name({self._ref(a[0])}, |m: &{self.class_name(cls_name)}| m._get_name(), &({bare(self.x(a[1]))}))?"
        if name == "enum_by_value":
            cls_name = final(e.t).n
            return f"py_enum_by_value({self._ref(a[0])}, |m: &{self.class_name(cls_name)}| m._get_value(), {self._ref(a[1])}, &({bare(self.x(a[2]))}))?"

        # re & json.loads
        if name == "re_compile":
            return f"py_re_compile(&({bare(self.x(a[0]))}), {bare(self.x(a[1]))})?"
        if name in ("re_match", "re_search", "re_fullmatch", "re_findall", "re_split"):
            if name == "re_split":
                return f"py_re_split(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), {bare(self.x(a[2]))}, {bare(self.x(a[3]))})?"
            return f"py_{name}(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), {bare(self.x(a[2]))})?"
        if name == "re_sub":
            return f"py_re_sub(&({bare(self.x(a[0]))}), &({bare(self.x(a[1]))}), &({bare(self.x(a[2]))}), {bare(self.x(a[3]))}, {bare(self.x(a[4]))})?"
        if name in ("pattern_match", "pattern_search", "pattern_fullmatch", "pattern_findall"):
            m = name.split("_", 1)[1]
            return f"({self._ref(a[0])}).{m}_str(&({bare(self.x(a[1]))}))?"
        if name == "pattern_sub":
            cnt = bare(self.x(a[3])) if len(a) > 3 else "0"
            return f"({self._ref(a[0])}).sub_str(&({bare(self.x(a[1]))}), &({bare(self.x(a[2]))}), {cnt})?"
        if name == "pattern_split":
            ms = bare(self.x(a[2])) if len(a) > 2 else "0"
            return f"({self._ref(a[0])}).split_str(&({bare(self.x(a[1]))}), {ms})?"
        if name in ("match_group", "match_group_opt", "match_start", "match_end", "match_span"):
            m = name.split("_", 1)[1]
            idx = bare(self.x(a[1])) if len(a) > 1 else "0"
            return f"({self._ref(a[0])}).{m}({idx})?"
        if name in ("match_group_name", "match_group_name_opt"):
            m = name.split("_", 1)[1]
            return f"({self._ref(a[0])}).{m}(&({bare(self.x(a[1]))}))?"
        if name in ("match_groups", "match_groupdict"):
            m = name.split("_", 1)[1]
            dv = f"&({bare(self.x(a[1]))})" if len(a) > 1 else '""'
            return f"({self._ref(a[0])}).{m}({dv})"
        if name in ("json_loads_str", "json_loads_list_str", "json_loads_list_int", "json_loads_dict_str", "json_loads_dict_int"):
            return f"py_{name}(&({bare(self.x(a[0]))}))?"

        # Generic fallback: call py_<name>(args...)[?]
        args = [bare(self.x(x)) for x in a]
        q = "?" if name in _FALLIBLE_OPS else ""
        return f"py_{name}({', '.join(args)}){q}"

    # ---- statements ----------------------------------------------------------------------------------------------

    def block(self, body: list[S], depth: int) -> list[str]:
        out: list[str] = []
        for s in body:
            handler = getattr(self, f"s_{s.op}", None)
            if handler is None:
                raise Unsupported(self.fn.node, f"statement op {s.op!r} is not supported in Rust backend")
            for line in handler(s):
                for part in line.split("\n"):
                    out.append(self.indent * depth + part if part else "")
        return out

    def s_expr(self, s: S) -> list[str]:
        return [f"let _ = {bare(self.x(s.a[0]))};"]

    def s_let(self, s: S) -> list[str]:
        name, t = s.v
        val = bare(self.x(E("coerce", t, [s.a[0]])))
        return [f"let mut {self.safe(name)}: {self.type(final(t))} = {val};"]

    def s_assign(self, s: S) -> list[str]:
        place, value = s.a
        rhs = bare(self.x(value))
        if place.op == "var":
            name, kind, key = place.v
            sname = self.safe(name)
            if id(s) in self.first:
                ty = self.type(final(place.t))
                if kind == "cell" or key in self.cell_keys:
                    return [f"let {sname}: PyCell<{ty}> = py_cell({rhs});"]
                return [f"let mut {sname}: {ty} = {rhs};"]
            if key in self.global_keys or kind == "global":
                gfield = f"g_{sname}"
                tmp = self._fresh("_gv")
                return [f"let {tmp} = {rhs}; PY_GLOBALS.with(|_g| {{ _g.borrow_mut().{gfield} = Some({tmp}); }});"]
            if kind == "cell" or key in self.cell_keys:
                tmp = self._fresh("_cv")
                if key in self.opt_keys:
                    return [f"let {tmp} = {rhs}; *{sname}.borrow_mut() = Some({tmp});"]
                return [f"let {tmp} = {rhs}; *{sname}.borrow_mut() = {tmp};"]
            if key in self.opt_keys:
                return [f"{sname} = Some({rhs});"]
            return [f"{sname} = {rhs};"]
        if place.op == "field":
            tmp_v = self._fresh("_fv")
            tmp_o = self._fresh("_fo")
            obj_cls = self.p.classes[final(place.a[0].t).n]
            if obj_cls.is_error:
                raise Unsupported(self.fn.node, f"assigning attribute {obj_cls.name}.{place.v} on exception is not supported")
            return [f"let {tmp_v} = {rhs};", f"let {tmp_o} = {bare(self.x(place.a[0]))};", f"{tmp_o}._set_{self.field(place.v)}({tmp_v});"]
        if place.op == "static":
            cls_name, attr = place.v
            gfield = self._static_field(cls_name, attr)
            tmp = self._fresh("_sv")
            return [f"let {tmp} = {rhs}; PY_GLOBALS.with(|_g| {{ _g.borrow_mut().{gfield} = Some({tmp}); }});"]
        raise Unsupported(self.fn.node, f"unsupported assignment target {place.op!r} in Rust backend")

    def s_if(self, s: S) -> list[str]:
        if not s.body and not s.other:
            return [f"let _ = {bare(self.x(s.a[0]))};"] if s.a[0].op not in ("var", "const") else []
        out = [f"if {bare(self.x(s.a[0]))} {{", *self.block(s.body, 1), "}"]
        cur = s
        while len(cur.other) == 1 and cur.other[0].op == "if" and cur.other[0].body:
            cur = cur.other[0]
            out[-1] = f"}} else if {bare(self.x(cur.a[0]))} {{"
            out += [*self.block(cur.body, 1), "}"]
        if cur.other:
            out[-1] = "} else {"
            out += [*self.block(cur.other, 1), "}"]
        return out

    def s_while(self, s: S) -> list[str]:
        self.loop_depth += 1
        body = self.block(s.body, 1)
        self.loop_depth -= 1
        return [f"while {bare(self.x(s.a[0]))} {{", *body, "}"]

    def s_for(self, s: S) -> list[str]:
        name, t = s.v
        it_tmp = self._fresh("_it")
        step_tmp = self._fresh("_st")
        src = bare(self.x(s.a[0]))
        self.loop_depth += 1
        body = self.block(s.body, 1)
        self.loop_depth -= 1
        return [
            f"let {it_tmp} = {src};",
            f"while let Some({step_tmp}) = {it_tmp}.py_next_raw() {{",
            f"{self.indent}let mut {self.safe(name)}: {self.type(final(t))} = {step_tmp}?;",
            *body,
            "}",
        ]

    def s_range(self, s: S) -> list[str]:
        name, _ = s.v
        start = bare(self.x(s.a[0]))
        stop = bare(self.x(s.a[1]))
        step = bare(self.x(s.a[2]))
        rs, re, rp, rn = self._fresh("_rs"), self._fresh("_re"), self._fresh("_rp"), self._fresh("_rn")
        self.loop_depth += 1
        body = self.block(s.body, 1)
        self.loop_depth -= 1
        return [
            f"let {rs}: i64 = {start};",
            f"let {re}: i64 = {stop};",
            f"let {rp}: i64 = {step};",
            f'if {rp} == 0 {{ return Err(PyErr::new("ValueError", "range() arg 3 must not be zero")); }}',
            f"let mut {rn}: Option<i64> = Some({rs});",
            f"while let Some({self.safe(name)}) = {rn} {{",
            f"{self.indent}if (if {rp} > 0 {{ {self.safe(name)} >= {re} }} else {{ {self.safe(name)} <= {re} }}) {{ break; }}",
            f"{self.indent}{rn} = {self.safe(name)}.checked_add({rp});",
            *body,
            "}",
        ]

    def s_break(self, s: S) -> list[str]:
        if self.try_stack and self.loop_depth == self.try_stack[-1][0]:
            return ["return Ok(PyFlow::Break);"]
        return ["break;"]

    def s_continue(self, s: S) -> list[str]:
        if self.try_stack and self.loop_depth == self.try_stack[-1][0]:
            return ["return Ok(PyFlow::Continue);"]
        return ["continue;"]

    def s_scope(self, s: S) -> list[str]:
        label = f"'_s_{self.safe(s.v)}"
        self.scope_depth += 1
        body = self.block(s.body, 1)
        self.scope_depth -= 1
        return [f"{label}: {{", *body, "}"]

    def s_leave(self, s: S) -> list[str]:
        return [f"break '_s_{self.safe(s.v)};"]

    def s_return(self, s: S) -> list[str]:
        val = bare(self.x(s.a[0])) if s.a and final(s.a[0].t).k != "none" else "()"
        if self.try_stack:
            return [f"return Ok(PyFlow::Return({val}));"]
        return [f"return Ok({val});"]

    def s_raise(self, s: S) -> list[str]:
        return [f"return Err({bare(self.x(s.a[0]))});"]

    def s_yield(self, s: S) -> list[str]:
        raise Unsupported(self.fn.node, "generators (yield) are not supported in Rust backend")

    def s_try(self, s: S) -> list[str]:
        ret_t = self._cur_ret
        res_tmp = self._fresh("_tr")
        out_res = self._fresh("_to")
        self.try_stack.append((self.loop_depth, self.scope_depth, ret_t))
        try_body = self.block(s.body, 1)
        self.try_stack.pop()

        lines: list[str] = [
            f"let mut {out_res}: Result<PyFlow<{ret_t}>, PyErr> = {{",
            f"{self.indent}let {res_tmp}: Result<PyFlow<{ret_t}>, PyErr> = (|| -> Result<PyFlow<{ret_t}>, PyErr> {{",
            *[f"{self.indent}{line}" if line else "" for line in try_body],
            f"{self.indent * 2}Ok(PyFlow::Done)",
            f"{self.indent}}})();",
        ]
        if s.v:
            lines.append(f"{self.indent}match {res_tmp} {{")
            lines.append(f"{self.indent * 2}Ok(_f) => Ok(_f),")
            lines.append(f"{self.indent * 2}Err(_error) => {{")
            head = "if"
            for names, var, _t, hbody in s.v:
                cond = " || ".join(f"_error.is({_rust_str(n)})" for n in names)
                self.try_stack.append((self.loop_depth, self.scope_depth, ret_t))
                h_lines = self.block(hbody, 0)
                self.try_stack.pop()
                prefix = f"{self.indent * 3}{head} {cond} {{"
                lines.append(prefix)
                lines.append(f"{self.indent * 4}let {self.safe(var)}: PyErr = _error.clone();")
                lines.append(f"{self.indent * 4}(|| -> Result<PyFlow<{ret_t}>, PyErr> {{")
                for hl in h_lines:
                    lines.append(f"{self.indent * 5}{hl}" if hl else "")
                lines.append(f"{self.indent * 5}Ok(PyFlow::Done)")
                lines.append(f"{self.indent * 4}}})()")
                head = "} else if"
            lines.append(f"{self.indent * 3}}} else {{")
            lines.append(f"{self.indent * 4}Err(_error)")
            lines.append(f"{self.indent * 3}}}")
            lines.append(f"{self.indent * 2}}}")
            lines.append(f"{self.indent}}}")
        else:
            lines.append(f"{self.indent}{res_tmp}")
        lines.append("};")

        if s.other:
            # finally block runs regardless of outcome
            lines.extend(self.block(s.other, 0))

        lines.append(f"match {out_res}? {{")
        lines.append(f"{self.indent}PyFlow::Done => {{}}")
        if self.try_stack:
            lines.append(f"{self.indent}PyFlow::Return(_v) => return Ok(PyFlow::Return(_v)),")
            lines.append(f"{self.indent}PyFlow::Break => return Ok(PyFlow::Break),")
            lines.append(f"{self.indent}PyFlow::Continue => return Ok(PyFlow::Continue),")
        else:
            lines.append(f"{self.indent}PyFlow::Return(_v) => return Ok(_v),")
            if self.loop_depth > 0:
                lines.append(f"{self.indent}PyFlow::Break => break,")
                lines.append(f"{self.indent}PyFlow::Continue => continue,")
            else:
                lines.append(f'{self.indent}PyFlow::Break | PyFlow::Continue => py_trap("unexpected loop flow"),')
        lines.append("}")
        return lines

    # ---- functions -----------------------------------------------------------------------------------------------

    def _param_binding(self, fn: Function, name: str) -> str:
        sname = self.safe(name)
        return sname

    def _param_is_cell(self, fn: Function, name: str) -> bool:
        key = f"{fn.name}|{name}"
        if key in self.cell_keys:
            return True
        for node in walk(fn.body):
            if isinstance(node, E) and node.op == "var" and node.v[2] == key and node.v[1] == "cell":
                return True
        return False

    def body(self, fn: Function) -> list[str]:
        out: list[str] = []
        # Shadow captured-and-mutated parameters in PyCell
        for pname, ptype in fn.params:
            if pname == self.receiver:
                continue
            if self._param_is_cell(fn, pname):
                sn = self.safe(pname)
                out.append(f"let {sn}: PyCell<{self.type(final(ptype))}> = py_cell({sn});")
        # Declare locals that are not initialized at first assignment
        for name, t, kind, key in self.locals_of(fn):
            self.opt_keys.add(key)
            sn = self.safe(name)
            ty = self.type(final(t))
            if kind == "cell" or key in self.cell_keys:
                out.append(f"let {sn}: PyCell<Option<{ty}>> = py_cell(None);")
            else:
                out.append(f"let mut {sn}: Option<{ty}> = None;")
        out += self.block(fn.body, 0)
        if final(fn.ret).k == "none" and (not fn.body or fn.body[-1].op not in ("return", "raise")):
            out.append("Ok(())")
        elif final(fn.ret).k != "none" and not out:
            out.append(f'py_trap("function {fn.name} fell off the end")')
        elif final(fn.ret).k != "none" and fn.body and fn.body[-1].op not in ("return", "raise"):
            # Safe unreachable tail in case control flow analysis sees a trailing branch
            out.append(f'Ok(py_trap("function {fn.name} fell off the end"))')
        return out

    def emit_function(self, fn: Function, fname: str, receiver_mode: str = "") -> list[str]:
        if fn.generator:
            raise Unsupported(fn.node, f"generator function {fn.name} is not supported in Rust backend")
        kept = (self.fn, self.receiver, set(self.first), self._cur_ret, list(self.try_stack), self.loop_depth, self.scope_depth)
        self.fn = fn
        self.try_stack = []
        self.loop_depth = 0
        self.scope_depth = 0
        self._cur_ret = self.type(fn.ret)

        has_self = bool(receiver_mode)
        self.receiver = fn.params[0][0] if has_self else ""
        ps = []
        if receiver_mode == "method":
            ps.append("&self")
        elif receiver_mode == "impl":
            ps.append(f"self_: &{self.class_name(fn.cls.name)}")
            self.receiver = fn.params[0][0]
            self.self_name = "self_"
        skip = 1 if (fn.cls is not None and self.p.classes[fn.cls.name].kinds.get(fn.node.name) != "staticmethod") else 0
        for pname, ptype in fn.params[skip:]:
            sn = self.safe(pname)
            ps.append(f"mut {sn}: {self.type(final(ptype))}" if not self._param_is_cell(fn, pname) else f"{sn}: {self.type(final(ptype))}")

        body_lines = self.body(fn)
        self.self_name = "self"
        self.fn, self.receiver, self.first, self._cur_ret, self.try_stack, self.loop_depth, self.scope_depth = kept

        ret = self.type(fn.ret)
        lines = [f"fn {fname}({', '.join(ps)}) -> Result<{ret}, PyErr> {{"]
        for bl in body_lines:
            lines.append(f"{self.indent}{bl}" if bl else "")
        lines.append("}")
        return lines

    # ---- classes -------------------------------------------------------------------------------------------------

    def _static_field(self, cls_name: str, attr: str) -> str:
        key = (cls_name, attr)
        if key not in self.static_map:
            self.static_map[key] = f"s_{self.safe(cls_name)}_{self.safe(attr)}"
        return self.static_map[key]

    def _own_fields(self, cls: Class) -> list[tuple[str, T]]:
        parent_fields = set(cls.base.fields) if (cls.base and cls.base.node is not None) else set()
        return [(n, final(t)) for n, t in cls.fields.items() if n not in parent_fields]

    def _all_fields_below(self, cls: Class, root: Class) -> list[tuple[str, T]]:
        chain: list[Class] = []
        cur: Class | None = cls
        while cur is not None and cur is not root:
            chain.append(cur)
            cur = cur.base
        out: list[tuple[str, T]] = []
        seen: set[str] = set()
        for c in reversed(chain):
            for n, t in self.fields(c):
                if n not in seen and n not in root.fields:
                    seen.add(n)
                    out.append((n, t))
        return out

    def _emit_class_family(self, root: Class) -> list[str]:
        family = self._family(root)
        has_subs = len(family) > 1
        rname = self.safe(root.name)
        out: list[str] = []

        # Data structs
        if has_subs:
            out.append(f"enum {rname}Ext {{")
            for c in family:
                if c is root:
                    out.append(f"    {self.safe(c.name)},")
                else:
                    out.append(f"    {self.safe(c.name)}({self.safe(c.name)}Data),")
            out.append("}")
            for c in family[1:]:
                cn = self.safe(c.name)
                out.append(f"struct {cn}Data {{")
                for fname, ft in self._all_fields_below(c, root):
                    out.append(f"    {self.field(fname)}: Option<{self.type(ft)}>,")
                out.append("}")

        out.append(f"struct {rname}Data {{")
        out.append("    _py_id: i64,")
        for fname, ft in self.fields(root):
            out.append(f"    {self.field(fname)}: Option<{self.type(ft)}>,")
        if has_subs:
            out.append(f"    _ext: {rname}Ext,")
        out.append("}")

        out.append("#[derive(Clone)]")
        out.append(f"struct {rname}(Rc<RefCell<{rname}Data>>);")
        for c in family[1:]:
            cn = self.safe(c.name)
            out.append("#[derive(Clone)]")
            out.append(f"struct {cn}({rname});")

        # Root impl: _py_ptr, _py_class_name, field accessors, constructors, methods
        out.append(f"impl {rname} {{")
        out.append(f"    fn _py_ptr(&self) -> &Rc<RefCell<{rname}Data>> {{ &self.0 }}")
        if has_subs:
            out.append("    fn _py_class_name(&self) -> &'static str {")
            out.append("        match self.0.borrow()._ext {")
            for c in family:
                pat = f"{rname}Ext::{self.safe(c.name)}" + ("" if c is root else "(_)")
                out.append(f"            {pat} => {_rust_str(c.name)},")
            out.append("        }")
            out.append("    }")
        else:
            out.append(f"    fn _py_class_name(&self) -> &'static str {{ {_rust_str(root.name)} }}")

        # Root field accessors
        for fname, ft in self.fields(root):
            sf = self.field(fname)
            ty = self.type(ft)
            out.append(f"    fn _get_{sf}(&self) -> {ty} {{ self.0.borrow().{sf}.clone().unwrap_or_else(|| py_trap({_rust_str(f'uninitialized field {root.name}.{fname}')})) }}")
            out.append(f"    fn _set_{sf}(&self, v: {ty}) {{ self.0.borrow_mut().{sf} = Some(v); }}")

        # Root constructor
        out.extend(self._emit_create(root, root, has_subs))

        # Collect all built methods across the family for dynamic dispatch on root (skip __init__)
        root_methods: dict[str, list[Class]] = {}
        for c in family:
            for mname, fn in c.built.items():
                if fn.static or mname == "__init__":
                    continue
                root_methods.setdefault(mname, []).append(c)

        # Static/class methods defined on root
        for mname, fn in root.built.items():
            if fn.static:
                for line in self.emit_function(fn, self.safe(mname)):
                    out.append(f"    {line}" if line else "")
        if has_subs and "__init__" in root.built:
            for line in self.emit_function(root.built["__init__"], "_impl_init_", receiver_mode="impl"):
                out.append(f"    {line}" if line else "")
        elif not has_subs and "__init__" in root.built:
            for line in self.emit_function(root.built["__init__"], "init_", receiver_mode="method"):
                out.append(f"    {line}" if line else "")

        # Instance methods on root
        for mname, definers in sorted(root_methods.items()):
            sm = self.safe(mname)
            rep_cls = definers[0]
            rep_fn = rep_cls.built[mname]
            # Use highest class in hierarchy that defines this method for signature
            sig_cls = min(definers, key=lambda c: len(c.mro))
            sig_fn = sig_cls.built[mname]
            if not has_subs:
                if root in definers:
                    for line in self.emit_function(root.built[mname], sm, receiver_mode="method"):
                        out.append(f"    {line}" if line else "")
                continue
            # Emit _impl_ for root if root defines it
            if root in definers:
                for line in self.emit_function(root.built[mname], f"_impl_{sm}", receiver_mode="impl"):
                    out.append(f"    {line}" if line else "")
            # Emit dynamic dispatcher on root
            ps = [f"a{i}: {self.type(final(t))}" for i, (_, t) in enumerate(sig_fn.params[1:])]
            args = ", ".join(f"a{i}" for i in range(len(sig_fn.params) - 1))
            ret = self.type(final(sig_fn.ret))
            out.append(f"    fn {sm}(&self, {', '.join(ps)}) -> Result<{ret}, PyErr> {{")
            out.append("        let _tag: u8 = match self.0.borrow()._ext {")
            for idx, c in enumerate(family):
                pat = f"{rname}Ext::{self.safe(c.name)}" + ("" if c is root else "(_)")
                out.append(f"            {pat} => {idx},")
            out.append("        };")
            out.append("        match _tag {")
            for idx, c in enumerate(family):
                owner = c.find(mname)
                if owner is not None and mname in owner.built:
                    if owner is root:
                        call = f"{rname}::_impl_{sm}(self{', ' + args if args else ''})"
                    else:
                        on = self.safe(owner.name)
                        call = f"{on}::_impl_{sm}(&{on}(self.clone()){', ' + args if args else ''})"
                    out.append(f"            {idx} => {call},")
            out.append(f"            _ => py_trap({_rust_str(f'missing method {mname}')}),")
            out.append("        }")
            out.append("    }")
            _ = rep_fn

        out.append("}")

        # Subclass impls
        for c in family[1:]:
            cn = self.safe(c.name)
            out.append(f"impl {cn} {{")
            out.append(f"    fn _py_ptr(&self) -> &Rc<RefCell<{rname}Data>> {{ &self.0.0 }}")
            out.append("    fn _py_class_name(&self) -> &'static str { self.0._py_class_name() }")
            # Inherited root fields
            for fname, ft in self.fields(root):
                sf = self.field(fname)
                ty = self.type(ft)
                out.append(f"    fn _get_{sf}(&self) -> {ty} {{ self.0._get_{sf}() }}")
                out.append(f"    fn _set_{sf}(&self, v: {ty}) {{ self.0._set_{sf}(v); }}")
            # Subclass fields (matched across c and all descendants of c)
            sub_holders = [d for d in family if c in d.mro]
            for fname, ft in self._all_fields_below(c, root):
                sf = self.field(fname)
                ty = self.type(ft)
                out.append(f"    fn _get_{sf}(&self) -> {ty} {{")
                out.append("        match &self.0.0.borrow()._ext {")
                for h in sub_holders:
                    hn = self.safe(h.name)
                    out.append(f"            {rname}Ext::{hn}(_d) => _d.{sf}.clone().unwrap_or_else(|| py_trap({_rust_str(f'uninitialized field {c.name}.{fname}')})),")
                out.append(f"            _ => py_trap({_rust_str(f'invalid field {c.name}.{fname}')}),")
                out.append("        }")
                out.append("    }")
                out.append(f"    fn _set_{sf}(&self, v: {ty}) {{")
                out.append("        match &mut self.0.0.borrow_mut()._ext {")
                for h in sub_holders:
                    hn = self.safe(h.name)
                    out.append(f"            {rname}Ext::{hn}(_d) => _d.{sf} = Some(v),")
                out.append(f"            _ => py_trap({_rust_str(f'invalid field {c.name}.{fname}')}),")
                out.append("        }")
                out.append("    }")

            out.extend(self._emit_create(c, root, has_subs))

            # Static/class methods on subclass
            for mname, fn in c.built.items():
                if fn.static:
                    for line in self.emit_function(fn, self.safe(mname)):
                        out.append(f"    {line}" if line else "")

            # Instance methods defined on subclass
            for mname, fn in c.built.items():
                if not fn.static:
                    for line in self.emit_function(fn, f"_impl_{self.safe(mname)}", receiver_mode="impl"):
                        out.append(f"    {line}" if line else "")

            # Forwarding wrappers for every method in root_methods
            for mname, definers in sorted(root_methods.items()):
                if c.find(mname) is None:
                    continue
                sm = self.safe(mname)
                sig_cls = min(definers, key=lambda d: len(d.mro))
                sig_fn = sig_cls.built[mname]
                ps = [f"a{i}: {self.type(final(t))}" for i, (_, t) in enumerate(sig_fn.params[1:])]
                args = ", ".join(f"a{i}" for i in range(len(sig_fn.params) - 1))
                ret = self.type(final(sig_fn.ret))
                out.append(f"    fn {sm}(&self, {', '.join(ps)}) -> Result<{ret}, PyErr> {{ self.0.{sm}({args}) }}")

            out.append("}")

        # Trait impls for every class in the family
        for c in family:
            out.extend(self._emit_class_traits(c, root))

        out.append("")
        return out

    def _emit_create(self, cls: Class, root: Class, has_subs: bool) -> list[str]:
        if cls.name not in self.p.instantiated:
            return []
        rname = self.safe(root.name)
        cname = self.safe(cls.name)
        owner = cls.find("__init__")
        init = owner.built["__init__"] if (owner and "__init__" in owner.built) else None
        params = init.params[1:] if init else []
        ps = ", ".join(f"{self.safe(n)}: {self.type(final(t))}" for n, t in params)
        args = ", ".join(self.safe(n) for n, _ in params)

        lines = [f"    fn create({ps}) -> Result<{cname}, PyErr> {{"]
        # Initialize root data
        rfields = ["_py_id: py_next_obj_id()"]
        for fname, _ft in self.fields(root):
            rfields.append(f"{self.field(fname)}: None")
        if has_subs:
            if cls is root:
                rfields.append(f"_ext: {rname}Ext::{cname}")
            else:
                sfields = [f"{self.field(fname)}: None" for fname, _ft in self._all_fields_below(cls, root)]
                rfields.append(f"_ext: {rname}Ext::{cname}({cname}Data {{ {', '.join(sfields)} }})")
        if cls is root:
            lines.append(f"        let _made = {cname}(Rc::new(RefCell::new({rname}Data {{ {', '.join(rfields)} }})));")
        else:
            lines.append(f"        let _made = {cname}({rname}(Rc::new(RefCell::new({rname}Data {{ {', '.join(rfields)} }}))));")
        if init is not None:
            if has_subs:
                on = self.safe(owner.name)
                if owner is cls:
                    lines.append(f"        {on}::_impl_init_(&_made{', ' + args if args else ''})?;")
                elif owner is root:
                    lines.append(f"        {on}::_impl_init_(&_made.0{', ' + args if args else ''})?;")
                else:
                    lines.append(f"        {on}::_impl_init_(&{on}(_made.0.clone()){', ' + args if args else ''})?;")
            else:
                lines.append(f"        _made.init_({args})?;")
        lines.append("        Ok(_made)")
        lines.append("    }")
        return lines

    def _emit_class_traits(self, cls: Class, root: Class) -> list[str]:
        cn = self.safe(cls.name)
        is_root = cls is root
        out = [f"impl PyCounterZero for {cn} {{}}"]

        # PyEq
        eq_owner = cls.find("__eq__")
        if eq_owner and "__eq__" in eq_owner.built:
            other_t = final(eq_owner.built["__eq__"].params[1][1])
            arg = "other.clone()" if other_t.n == cls.name else self.upcast("other.clone()", T("class", n=cls.name), other_t)
            out.append(f"impl PyEq for {cn} {{ fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {{ self.eq_({arg}) }} }}")
        else:
            out.append(f"impl PyEq for {cn} {{ fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {{ Ok(Rc::ptr_eq(self._py_ptr(), other._py_ptr())) }} }}")

        # PyOrd
        lt_owner = cls.find("__lt__")
        if lt_owner and "__lt__" in lt_owner.built:
            other_t = final(lt_owner.built["__lt__"].params[1][1])
            arg = "other.clone()" if other_t.n == cls.name else self.upcast("other.clone()", T("class", n=cls.name), other_t)
            out.append(f"impl PyOrd for {cn} {{ fn py_lt(&self, other: &Self) -> Result<bool, PyErr> {{ self.lt_({arg}) }} }}")

        # PyHash
        h_owner = cls.find("__hash__")
        if h_owner and "__hash__" in h_owner.built:
            out.append(f"impl PyHash for {cn} {{ fn py_hash(&self) -> Result<i64, PyErr> {{ self.hash_() }} }}")
        else:
            ptr = "self.0" if is_root else "self.0.0"
            out.append(f"impl PyHash for {cn} {{ fn py_hash(&self) -> Result<i64, PyErr> {{ Ok({ptr}.borrow()._py_id) }} }}")

        # PyRepr / PyStr
        r_owner = cls.find("__repr__")
        s_owner = cls.find("__str__")
        if r_owner and "__repr__" in r_owner.built:
            out.append(f"impl PyRepr for {cn} {{ fn py_repr(&self) -> Result<String, PyErr> {{ self.repr_() }} }}")
        else:
            out.append(f"impl PyRepr for {cn} {{ fn py_repr(&self) -> Result<String, PyErr> {{ py_trap(\"the address of an object\") }} }}")
        if s_owner and "__str__" in s_owner.built:
            out.append(f"impl PyStr for {cn} {{ fn py_str(&self) -> Result<String, PyErr> {{ self.str_() }} }}")
        else:
            out.append(f"impl PyStr for {cn} {{}}")

        # PyTruth
        b_owner = cls.find("__bool__")
        l_owner = cls.find("__len__")
        if b_owner and "__bool__" in b_owner.built:
            out.append(f"impl PyTruth for {cn} {{ fn py_truth(&self) -> Result<bool, PyErr> {{ self.bool_() }} }}")
        elif l_owner and "__len__" in l_owner.built:
            out.append(f"impl PyTruth for {cn} {{ fn py_truth(&self) -> Result<bool, PyErr> {{ Ok(self.len_()? != 0) }} }}")
        else:
            out.append(f"impl PyTruth for {cn} {{ fn py_truth(&self) -> Result<bool, PyErr> {{ Ok(true) }} }}")

        # PyLen
        return out

    # ---- exception hierarchy helper ------------------------------------------------------------------------------

    def _emit_err_hierarchy(self) -> list[str]:
        err_map: dict[str, str] = dict(EXCEPTIONS)
        for c in sorted(self.p.classes.values(), key=lambda x: x.name):
            if c.is_error and c.name not in err_map:
                err_map[c.name] = c.base.name if c.base else "BaseException"
        lines = [
            "fn py_err_is(kind: &str, target: &str) -> bool {",
            "    if kind == target { return true; }",
            "    match kind {",
        ]
        for name in sorted(err_map):
            chain = []
            cur = err_map[name]
            while cur:
                chain.append(cur)
                cur = err_map.get(cur, "")
            if chain:
                pat = " | ".join(_rust_str(x) for x in chain)
                lines.append(f"        {_rust_str(name)} => matches!(target, {pat}),")
        lines.extend(["        _ => false,", "    }", "}"])
        return lines

    # ---- whole program -------------------------------------------------------------------------------------------

    def program(self) -> str:
        # Prepare globals & statics
        globs = self.globals()
        self.global_keys = {k for _, _, k in globs}
        statics = self.statics()
        for cls_name, attr, _t in statics:
            self._static_field(cls_name, attr)

        for c in self.p.classes.values():
            if c.is_error and c.node is not None and any(not isinstance(st, (ast.Pass, ast.Expr)) for st in c.node.body):
                raise Unsupported(c.node, f"exception {c.name} with methods or attributes of its own is not supported for Rust")

        parts: list[str] = []

        # Exception hierarchy matcher
        parts.extend(self._emit_err_hierarchy())
        parts.append("")

        # Globals + class statics struct (thread_local, zero unsafe)
        parts.append("struct PyGlobals {")
        for gname, gt, _gkey in globs:
            parts.append(f"    g_{gname}: Option<{self.type(gt)}>,")
        for cls_name, attr, st in statics:
            parts.append(f"    {self._static_field(cls_name, attr)}: Option<{self.type(st)}>,")
        parts.append("}")
        parts.append("impl PyGlobals {")
        parts.append("    fn new() -> Self {")
        parts.append("        Self {")
        for gname, _gt, _gkey in globs:
            parts.append(f"            g_{gname}: None,")
        for cls_name, attr, _st in statics:
            parts.append(f"            {self._static_field(cls_name, attr)}: None,")
        parts.append("        }")
        parts.append("    }")
        parts.append("}")
        parts.append("thread_local! {")
        parts.append("    static PY_GLOBALS: RefCell<PyGlobals> = RefCell::new(PyGlobals::new());")
        parts.append("}")
        parts.append("")

        # User classes (grouped by root family, deterministic order)
        for root in self._user_classes:
            if self._is_root(root):
                parts.extend(self._emit_class_family(root))

        # Top-level functions
        for fn in self.functions():
            parts.extend(self.emit_function(fn, self.function_name(fn)))
            parts.append("")

        # py_main & Rust fn main()
        parts.extend(self.emit_function(self.p.main, "py_main"))
        parts.append("")
        parts.append("fn main() {")
        parts.append("    // Python allows 1000 nested calls whatever their size; the default main stack does not.")
        parts.append("    let _ = std::thread::Builder::new().stack_size(256 << 20).spawn(|| py_run(py_main)).unwrap().join();")
        parts.append("}")
        parts.append("")

        runtime_src = (Path(__file__).parent / "runtime" / "py_rt.rs").read_text(encoding="utf-8")
        return runtime_src.rstrip() + "\n\n// ---- program ----\n\n" + "\n".join(parts)


__all__ = ["Rust"]
