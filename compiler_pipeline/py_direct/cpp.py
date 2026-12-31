"""Direct C++17 backend for py_direct.

Produces a single standalone C++17 translation unit with the runtime header
inlined so output compiles cleanly with ``g++ -std=c++17 -O2``.
"""
from __future__ import annotations

import math
from pathlib import Path

from .builder import Class, E, Function, S
from .emit import Emitter, always_leaves, bare, walk
from .types import FLOAT, INT, T, Unsupported, final, same

_RESERVED = """
alignas alignof and and_eq asm auto bitand bitor bool break case catch char
char8_t char16_t char32_t class compl concept const consteval constexpr
constinit const_cast continue co_await co_return co_yield decltype default
delete do double dynamic_cast else enum explicit export extern false float for
friend goto if inline int long mutable namespace new noexcept not not_eq
nullptr operator or or_eq private protected public register reinterpret_cast
requires return short signed sizeof static static_assert static_cast struct
switch template this thread_local throw true try typedef typeid typename union
unsigned using virtual void volatile wchar_t while xor xor_eq
main std string vector tuple deque optional shared_ptr function pair map set
list count min max sort abs pow log exp sin cos tan sqrt ceil floor trunc round
exit abort printf free malloc uint8_t int64_t uint64_t size_t ptrdiff_t
nullptr_t EOF NULL stdin stdout stderr
BaseException Exception SystemExit KeyboardInterrupt ArithmeticError
ZeroDivisionError OverflowError LookupError IndexError KeyError ValueError
UnicodeError TypeError AttributeError RuntimeError NotImplementedError
RecursionError AssertionError StopIteration NameError UnboundLocalError
OSError EOFError SyntaxError PyObject PyTrap PyBytes PyCell PyNum PyIter PyVTuple PyList
PyDeque PyDict PySet PyBigUint PyFormatSpec PyDictObj PySetObj PyIterState
PyPattern PyMatch PyPath
"""

_BUILTIN_EXC = frozenset(
    """
BaseException Exception SystemExit KeyboardInterrupt ArithmeticError
ZeroDivisionError OverflowError LookupError IndexError KeyError ValueError
UnicodeError TypeError AttributeError RuntimeError NotImplementedError
RecursionError AssertionError StopIteration NameError UnboundLocalError
OSError EOFError SyntaxError
""".split()
)

_ARITH_BIN = {
    "int_add": "py_int_add",
    "int_sub": "py_int_sub",
    "int_mul": "py_int_mul",
    "int_floordiv": "py_int_floordiv",
    "int_mod": "py_int_mod",
    "int_truediv": "py_int_truediv",
    "int_pow": "py_int_pow",
    "int_lshift": "py_int_lshift",
    "int_rshift": "py_int_rshift",
    "int_and": "py_int_and",
    "int_or": "py_int_or",
    "int_xor": "py_int_xor",
    "float_add": "py_float_add",
    "float_sub": "py_float_sub",
    "float_mul": "py_float_mul",
    "float_truediv": "py_float_truediv",
    "float_floordiv": "py_float_floordiv",
    "float_mod": "py_float_mod",
    "float_pow": "py_float_pow",
}

_RT_DIRECT_NAMES = frozenset(
    {
        "abs",
        "always",
        "argv",
        "bin",
        "bool_and",
        "bool_or",
        "bool_xor",
        "bytearray_append",
        "bytearray_extend",
        "bytearray_from",
        "bytearray_set",
        "bytearray_zero",
        "bytes_concat",
        "bytes_contains",
        "bytes_decode_ascii",
        "bytes_decode_latin1",
        "bytes_decode_utf8",
        "bytes_from",
        "bytes_get",
        "bytes_hex",
        "bytes_repeat",
        "bytes_slice",
        "bytes_zero",
        "chr",
        "class_name",
        "code_points",
        "counter_add",
        "counter_most_common",
        "counter_sub",
        "counter_total",
        "counter_update",
        "deque_append",
        "deque_appendleft",
        "deque_clear",
        "deque_contains",
        "deque_copy",
        "deque_count",
        "deque_extend",
        "deque_extendleft",
        "deque_from",
        "deque_get",
        "deque_pop",
        "deque_popleft",
        "deque_reverse",
        "deque_rotate",
        "deque_set",
        "dict_clear",
        "dict_contains",
        "dict_copy",
        "dict_del",
        "dict_find",
        "dict_find_opt",
        "dict_from",
        "dict_get",
        "dict_get_or",
        "dict_items",
        "dict_keys",
        "dict_or",
        "dict_plain",
        "dict_pop",
        "dict_pop_opt",
        "dict_popitem",
        "dict_set",
        "dict_setdefault",
        "dict_update",
        "dict_values",
        "enumerate",
        "eq",
        "error_message",
        "error_repr",
        "error_str",
        "filter",
        "float_to_int",
        "format",
        "ge",
        "gt",
        "hash",
        "hex",
        "input",
        "int_as_float",
        "int_invert",
        "int_neg",
        "is_some",
        "iter",
        "iter_any_order",
        "iter_contains",
        "le",
        "len",
        "list_append",
        "list_clear",
        "list_concat",
        "list_contains",
        "list_copy",
        "list_count",
        "list_del",
        "list_extend",
        "list_from",
        "list_get",
        "list_index",
        "list_insert",
        "list_pop",
        "list_remove",
        "list_repeat",
        "list_reverse",
        "list_set",
        "list_set_slice",
        "list_slice",
        "list_sort",
        "list_sort_by",
        "lt",
        "map",
        "math_acos",
        "math_asin",
        "math_atan",
        "math_atan2",
        "math_ceil",
        "math_comb",
        "math_copysign",
        "math_cos",
        "math_cosh",
        "math_degrees",
        "math_exp",
        "math_expm1",
        "math_fabs",
        "math_factorial",
        "math_floor",
        "math_fmod",
        "math_gcd",
        "math_hypot",
        "math_isclose",
        "math_isfinite",
        "math_isinf",
        "math_isnan",
        "math_isqrt",
        "math_lcm",
        "math_log",
        "math_log10",
        "math_log1p",
        "math_log2",
        "math_perm",
        "math_pow",
        "math_radians",
        "math_sin",
        "math_sinh",
        "math_sqrt",
        "math_tan",
        "math_tanh",
        "math_trunc",
        "max",
        "max_by",
        "max_opt",
        "max_opt_by",
        "min",
        "min_by",
        "min_opt",
        "min_opt_by",
        "next",
        "next_opt",
        "num_add",
        "num_as_int",
        "num_floordiv",
        "num_mod",
        "num_mul",
        "num_neg",
        "num_sub",
        "num_to_int",
        "num_truediv",
        "oct",
        "or_else",
        "ord",
        "pow_mod",
        "print_all",
        "range",
        "repr",
        "reversed",
        "round_int",
        "round_to",
        "same",
        "set_add",
        "set_and",
        "set_clear",
        "set_contains",
        "set_copy",
        "set_difference",
        "set_discard",
        "set_from",
        "set_ge",
        "set_gt",
        "set_iand",
        "set_intersection",
        "set_isdisjoint",
        "set_issubset",
        "set_issuperset",
        "set_isub",
        "set_ixor",
        "set_le",
        "set_lt",
        "set_message",
        "set_or",
        "set_remove",
        "set_sub",
        "set_union",
        "set_update",
        "set_xor",
        "sorted",
        "sorted_by",
        "str",
        "str_capitalize",
        "str_casefold",
        "str_center",
        "str_contains",
        "str_count",
        "str_encode_ascii",
        "str_encode_latin1",
        "str_encode_utf8",
        "str_endswith",
        "str_expandtabs",
        "str_find",
        "str_get",
        "str_index",
        "str_isalnum",
        "str_isalpha",
        "str_isdecimal",
        "str_isdigit",
        "str_islower",
        "str_isnumeric",
        "str_isspace",
        "str_isupper",
        "str_join",
        "str_ljust",
        "str_lower",
        "str_lstrip",
        "str_partition",
        "str_removeprefix",
        "str_removesuffix",
        "str_repeat",
        "str_replace",
        "str_rfind",
        "str_rindex",
        "str_rjust",
        "str_rpartition",
        "str_rsplit",
        "str_rstrip",
        "str_slice",
        "str_split",
        "str_splitlines",
        "str_startswith",
        "str_strip",
        "str_swapcase",
        "str_title",
        "str_to_float",
        "str_to_int",
        "str_upper",
        "str_zfill",
        "sum_bool",
        "sum_float",
        "sum_int",
        "sum_num",
        "sys_exit",
        "sys_exit_message",
        "trap",
        "truth",
        "unpack",
        "vtuple_concat",
        "vtuple_contains",
        "vtuple_count",
        "vtuple_from",
        "vtuple_get",
        "vtuple_index",
        "vtuple_repeat",
        "vtuple_slice",
        "write",
        "zip2",
        "zip3",
        "zip_rows",
    }
)


def _cpp_str_literal(value: str) -> str:
    data = value.encode("utf-8")
    out: list[str] = []
    for b in data:
        if b == 92:
            out.append("\\\\")
        elif b == 34:
            out.append('\\"')
        elif b == 10:
            out.append("\\n")
        elif b == 13:
            out.append("\\r")
        elif b == 9:
            out.append("\\t")
        elif 32 <= b < 127:
            out.append(chr(b))
        else:
            out.append(f'\\x{b:02x}" "')
    return f'std::string("{"".join(out)}", {len(data)})'


def _is_nullable_ptr_type(t: T) -> bool:
    t = final(t)
    return t.k in ("class", "list", "dict", "counter", "set", "deque")


def _topo_classes(classes: list[Class]) -> list[Class]:
    by_name = {c.name: c for c in classes}
    visited: set[str] = set()
    order: list[Class] = []

    def visit(c: Class) -> None:
        if c.name in visited:
            return
        visited.add(c.name)
        if c.base is not None and c.base.name in by_name:
            visit(by_name[c.base.name])
        order.append(c)

    for c in classes:
        visit(c)
    return order


def _collect_captured_keys(fn: Function) -> set[str]:
    """Find every variable key owned by ``fn`` that is accessed in any nested lambda."""
    prefix = (fn.name if fn.name != "<module>" else "g") + "|"
    captured: set[str] = set()

    def scan_lambda(lam: Function) -> None:
        for x in walk(lam.body):
            if isinstance(x, E) and x.op == "var":
                _, kind, key = x.v
                if kind != "global" and key.startswith(prefix):
                    captured.add(key)

    def scan_body(body: list[S]) -> None:
        for x in walk(body):
            if isinstance(x, E) and x.op == "lambda":
                scan_lambda(x.v)

    scan_body(fn.body)
    return captured


class Cpp(Emitter):
    target = "cpp"
    reserved = frozenset(_RESERVED.split())
    indent = "    "
    self_name = "self_"
    arrow = "->"

    def __init__(self, program):
        super().__init__(program)
        self.all_captured_keys: set[str] = set()
        self.current_cls: Class | None = None
        self.tmp_counter = 0
        self.scope_labels: dict[str, str] = {}
        self.late_init_locals: dict[str, T] = {}
        self.fn_ret: T = T("none")
        self.in_main = False
        self.static_types: dict[tuple[str, str], T] = {}
        for c, n, t in self.statics():
            self.static_types[(c, n)] = t
        # Precompute captured keys for all functions and methods
        self._scan_all_captured(program.main)
        for fn in program.done.values():
            self._scan_all_captured(fn)
        for cls in program.classes.values():
            if cls.node is not None:
                for m in cls.built.values():
                    self._scan_all_captured(m)

    def _scan_all_captured(self, fn: Function) -> None:
        self.all_captured_keys.update(_collect_captured_keys(fn))
        for x in walk(fn.body):
            if isinstance(x, E) and x.op == "lambda":
                self._scan_all_captured(x.v)

    def _fresh(self, prefix: str = "_t") -> str:
        self.tmp_counter += 1
        return f"{prefix}_{self.tmp_counter}"

    # ---- names & types -----------------------------------------------------

    def class_raw_name(self, name: str) -> str:
        cls = self.p.classes.get(name)
        if cls is not None and cls.node is None and name in _BUILTIN_EXC:
            return name
        return self.safe(name)

    def class_name(self, name: str) -> str:
        cls = self.p.classes.get(name)
        if cls is not None and cls.node is None:
            self.used.add(name)
            if name in _BUILTIN_EXC:
                return name
        return self.safe(name)

    def type(self, t: T) -> str:
        t = final(t)
        if t.k == "int":
            return "int64_t"
        if t.k == "float":
            return "double"
        if t.k == "num":
            return "PyNum"
        if t.k == "bool":
            return "bool"
        if t.k == "str":
            return "std::string"
        if t.k == "path":
            return "std::string"
        if t.k == "pattern":
            return "PyPattern"
        if t.k == "match":
            return "PyMatch"
        if t.k == "bytes":
            return "PyBytes"
        if t.k == "bytearray":
            return "PyList<int64_t>"
        if t.k == "none":
            return "std::nullptr_t"
        if t.k == "opt":
            inner = final(t.a[0])
            if inner.k == "none":
                return "std::nullptr_t"
            if _is_nullable_ptr_type(inner):
                return self.type(inner)
            return f"std::optional<{self.type(inner)}>"
        if t.k == "list":
            return f"PyList<{self.type(t.a[0])}>"
        if t.k == "deque":
            return f"PyDeque<{self.type(t.a[0])}>"
        if t.k == "set":
            return f"PySet<{self.type(t.a[0])}>"
        if t.k == "dict":
            return f"PyDict<{self.type(t.a[0])}, {self.type(t.a[1])}>"
        if t.k == "counter":
            return f"PyDict<{self.type(t.a[0])}, int64_t>"
        if t.k == "iter":
            return f"PyIter<{self.type(t.a[0])}>"
        if t.k == "vtuple":
            return f"PyVTuple<{self.type(t.a[0])}>"
        if t.k == "tuple":
            return f"std::tuple<{', '.join(self.type(a) for a in t.a)}>"
        if t.k == "func":
            ret = self.ret_type(t.a[-1])
            params = ", ".join(self.type(a) for a in t.a[:-1])
            return f"std::function<{ret}({params})>"
        if t.k == "class":
            return f"std::shared_ptr<{self.class_name(t.n)}>"
        raise Unsupported(self.fn.node, f"unsupported C++ type {t!r}")

    def ret_type(self, t: T) -> str:
        t = final(t)
        return "void" if t.k == "none" else self.type(t)

    def var(self, e: E) -> str:
        name, kind, key = e.v
        if name == self.receiver:
            return self.self_name
        sname = self.safe(name)
        if kind != "global" and key in self.all_captured_keys:
            return f"{sname}->v"
        return sname

    def cell(self, name: str) -> str:
        return f"{name}->v"

    def bound(self, e: E, text: str) -> str:
        t = final(e.t)
        if t.k == "opt" or _is_nullable_ptr_type(t):
            return self.call_rt("bound", [text, _cpp_str_literal(e.v[0])])
        return text

    # ---- constants ---------------------------------------------------------

    def constant(self, value, t: T) -> str:
        t = final(t)
        if value is None:
            return self.nothing(t)
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            if value == -(1 << 63):
                return "(-INT64_C(9223372036854775807) - 1)"
            if value < -(1 << 63) or value >= (1 << 63):
                raise Unsupported(self.fn.node, f"integer literal {value} out of int64 range")
            # int64_t is `long` on Linux and `long long` on Windows and macOS: a suffix would pick another type on one of them.
            return f"(-INT64_C({-value}))" if value < 0 else f"INT64_C({value})"
        if isinstance(value, float):
            if math.isnan(value):
                return "std::numeric_limits<double>::quiet_NaN()"
            if math.isinf(value):
                return "std::numeric_limits<double>::infinity()" if value > 0 else "(-std::numeric_limits<double>::infinity())"
            if value == 0.0 and math.copysign(1.0, value) < 0:
                return "(-0.0)"
            text = repr(value)
            if "." not in text and "e" not in text and "E" not in text:
                text += ".0"
            return f"({text})" if text.startswith("-") else text
        if isinstance(value, bytes):
            if not value:
                return "PyBytes{}"
            return f"py_bytes(std::vector<uint8_t>{{{', '.join(str(b) for b in value)}}})"
        if isinstance(value, str):
            return _cpp_str_literal(value)
        raise Unsupported(self.fn.node, f"unsupported constant {value!r}")

    def nothing(self, t: T) -> str:
        t = final(t)
        if t.k == "opt":
            inner = final(t.a[0])
            if inner.k == "none" or _is_nullable_ptr_type(inner):
                return f"{self.type(t)}(nullptr)"
            return f"{self.type(t)}(std::nullopt)"
        return "nullptr"

    def wrap(self, text: str, t: T) -> str:
        t = final(t)
        if t.k == "opt":
            inner = final(t.a[0])
            if inner.k == "none" or _is_nullable_ptr_type(inner):
                return text
            return f"{self.type(t)}({bare(text)})"
        return text

    def upcast(self, text: str, s: T, d: T) -> str:
        if s.n == d.n:
            return text
        return f"std::static_pointer_cast<{self.class_name(d.n)}>({bare(text)})"

    def number(self, text: str, s: str, d: str) -> str:
        return self.call_rt(f"{s}_as_{d}", [bare(text)])

    def convert(self, e: E, s: T, d: T) -> str:
        if s.k == "none" and d.k == "opt":
            return self.nothing(d)
        if s.k == "none" and _is_nullable_ptr_type(d):
            return f"{self.type(d)}(nullptr)"
        if d.k == "opt" and s.k == "opt":
            si, di = final(s.a[0]), final(d.a[0])
            if si.k == "none":
                return self.nothing(d)
            if same(si, di):
                return self.x(e)
            if si.k == "class" and di.k == "class":
                return self.upcast(self.x(e), si, di)
            return self.map_some(e, s, d)
        if d.k == "opt" and s.k == "class" and final(d.a[0]).k == "class":
            return self.upcast(self.x(e), s, final(d.a[0]))
        if s.k == "opt" and d.k == "bool":
            return f"py_truth({bare(self.x(e))})"
        if s.k == "list" and d.k == "list" and e.op == "list" and not e.a:
            return f"py_list_make<{self.type(d.a[0])}>({{}})"
        if s.k == "dict" and d.k == "dict" and e.op == "dict" and not e.a:
            return f"py_dict_empty<{self.type(d.a[0])}, {self.type(d.a[1])}>()"
        if s.k == "set" and d.k == "set" and e.op == "set" and not e.a:
            return f"py_set_empty<{self.type(d.a[0])}>()"
        if s.k == "deque" and d.k == "deque" and e.op == "deque" and not e.a:
            return f"py_deque_empty<{self.type(d.a[0])}>()"
        if s.k == "counter" and d.k == "counter" and e.op == "counter":
            return f"py_counter_empty<{self.type(d.a[0])}>()"
        if s.k == "vtuple" and d.k == "vtuple" and e.op == "vtuple" and not e.a:
            return f"PyVTuple<{self.type(d.a[0])}>{{}}"
        if s.k == "func" and d.k == "func" and same(s, d):
            return self.x(e)
        if s.k == "iter" and d.k == "iter" and same(s.a[0], d.a[0]):
            return self.x(e)
        if s.k == "tuple" and d.k == "vtuple" and e.op == "tuple" and not e.a:
            return f"PyVTuple<{self.type(d.a[0])}>{{}}"
        if s.k == "tuple" and d.k == "tuple" and e.op == "tuple":
            if same(s, d):
                return self.x(e)
            items = [self.convert(x, a, b) for x, a, b in zip(e.a, s.a, d.a)]
            return self.tuple(items, d)
        return super().convert(e, s, d)

    def map_some(self, e: E, s: T, d: T) -> str:
        tmp = self._fresh("_opt")
        inner_s = final(s.a[0])
        is_ptr = _is_nullable_ptr_type(inner_s)
        cond = f"({tmp} != nullptr)" if is_ptr else f"{tmp}.has_value()"
        val = tmp if is_ptr else f"*{tmp}"
        conv_e = E("unwrap", inner_s, [E("var", s, v=(tmp, "local", ""))])
        mapped = self.convert(conv_e, inner_s, final(d.a[0])) if is_ptr else self.convert(E("const", inner_s, []), inner_s, final(d.a[0]))
        if not is_ptr:
            if inner_s.k in ("bool", "int", "float", "num") and final(d.a[0]).k in ("int", "float", "num"):
                mapped = self.number(val, inner_s.k, final(d.a[0]).k)
            else:
                mapped = val
        return f"([&]() -> {self.type(d)} {{ auto {tmp} = {bare(self.x(e))}; return {cond} ? {self.wrap(mapped, d)} : {self.nothing(d)}; }})()"

    # ---- expressions -------------------------------------------------------

    def tuple(self, items: list[str], t: T) -> str:
        t = final(t)
        types = ", ".join(self.type(a) for a in t.a)
        return f"std::tuple<{types}>{{{', '.join(items)}}}"

    def vtuple(self, items: list[str], t: T) -> str:
        t = final(t)
        elem = self.type(t.a[0])
        if not items:
            return f"PyVTuple<{elem}>{{}}"
        return f"py_vtuple<{elem}>({{{', '.join(items)}}})"

    def e_item(self, e: E) -> str:
        return f"std::get<{e.v}>({self.x(e.a[0])})"

    def e_tuplecat(self, e: E) -> str:
        t = final(e.t)
        if t.k == "tuple":
            return f"std::tuple_cat({', '.join(bare(self.x(a)) for a in e.a)})"
        return self.call_rt("vtuple_concat", [bare(self.x(a)) for a in e.a])

    def e_list(self, e: E) -> str:
        t = final(e.t)
        elem = self.type(t.a[0])
        items = [bare(self.x(E("coerce", t.a[0], [a]))) for a in e.a]
        return f"py_list_make<{elem}>({{{', '.join(items)}}})"

    def e_set(self, e: E) -> str:
        t = final(e.t)
        elem = self.type(t.a[0])
        if not e.a:
            return f"py_set_empty<{elem}>()"
        items = [bare(self.x(E("coerce", t.a[0], [a]))) for a in e.a]
        return f"py_set_of<{elem}>({{{', '.join(items)}}})"

    def e_dict(self, e: E) -> str:
        t = final(e.t)
        kt, vt = t.a[0], t.a[1]
        if not e.a:
            return f"py_dict_empty<{self.type(kt)}, {self.type(vt)}>()"
        pairs = []
        for k, v in zip(e.a[::2], e.a[1::2]):
            ks = bare(self.x(E("coerce", kt, [k])))
            vs = bare(self.x(E("coerce", vt, [v])))
            pairs.append(f"{{{ks}, {vs}}}")
        return f"py_dict_of<{self.type(kt)}, {self.type(vt)}>({{{', '.join(pairs)}}})"

    def e_counter(self, e: E) -> str:
        t = final(e.t)
        return f"py_counter_empty<{self.type(t.a[0])}>()"

    def e_deque(self, e: E) -> str:
        t = final(e.t)
        return f"py_deque_empty<{self.type(t.a[0])}>()"

    def e_effect(self, e: E) -> str:
        shown = self.constant(e.v, final(e.t))
        real = [bare(self.x(a)) for a in e.a if a.op not in ("var", "const") and not (a.op in ("coerce", "unwrap") and a.a[0].op in ("var", "const"))]
        if not real:
            return shown
        stmts = "; ".join(f"(void)({r})" for r in real)
        return f"([&]() {{ {stmts}; return {shown}; }})()"

    def e_join(self, e: E) -> str:
        if not e.a:
            return 'std::string("")'
        parts = [self.x(a) if final(a.t).k == "str" else self.call_rt("str", [bare(self.x(a))]) for a in e.a]
        return f"({' + '.join(parts)})" if len(parts) > 1 else parts[0]

    def e_print(self, e: E) -> str:
        sep, end, error = e.v
        parts = [bare(self.x(a)) if final(a.t).k == "str" else self.call_rt("str", [bare(self.x(a))]) for a in e.a]
        if error or sep.op != "const" or end.op != "const" or sep.v != " " or end.v != "\n":
            return self.call_rt("print_with", [f"{{{', '.join(parts)}}}", bare(self.x(sep)), bare(self.x(end)), "true" if error else "false"])
        return f"py_print({{{', '.join(parts)}}})"

    def e_cond(self, e: E) -> str:
        a, b, c = e.a
        t = final(e.t)
        if t.k == "none":
            return f"({self.x(a)} ? (void)({self.x(b)}) : (void)({self.x(c)}))"
        cond = self.x(a)
        bt = bare(self.x(E("coerce", t, [b])))
        ct = bare(self.x(E("coerce", t, [c])))
        return f"({cond} ? {self.type(t)}({bt}) : {self.type(t)}({ct}))"

    def e_isinstance(self, e: E) -> str:
        obj = bare(self.x(e.a[0]))
        tests = [f"(std::dynamic_pointer_cast<{self.class_name(n)}>({obj}) != nullptr)" for n in e.v]
        return f"({' || '.join(tests)})" if tests else "false"

    def e_func(self, e: E) -> str:
        t = final(e.t)
        fname = self.function_name(e.v)
        return f"{self.type(t)}({fname})" if t.k == "func" else fname

    def e_bound(self, e: E) -> str:
        fn = e.v
        obj = bare(self.x(e.a[0]))
        tmp = self._fresh("_obj")
        param_list = []
        call_args = []
        for i, (_, pt) in enumerate(fn.params[1:]):
            aname = f"_a{i}"
            param_list.append(f"{self.type(pt)} {aname}")
            call_args.append(aname)
        ret = self.ret_type(fn.ret)
        mname = self.safe(fn.node.name)
        return f"([{tmp} = {obj}]({', '.join(param_list)}) -> {ret} {{ return {tmp}->{mname}({', '.join(call_args)}); }})"

    def e_invoke(self, e: E) -> str:
        fn = self.x(e.a[0])
        args = [bare(self.x(a)) for a in e.a[1:]]
        return f"({fn})({', '.join(args)})"

    def e_super(self, e: E) -> str:
        fn = e.v
        args = [bare(self.x(a)) for a in e.a[1:]]
        return f"{self.class_name(fn.cls.name)}::{self.safe(fn.node.name)}({', '.join(args)})"

    def e_method(self, e: E) -> str:
        return f"{self.x(e.a[0])}->{self.safe(e.v.node.name)}({', '.join(bare(self.x(a)) for a in e.a[1:])})"

    def create(self, cls: Class, args: list[str]) -> str:
        return f"{self.class_name(cls.name)}::create({', '.join(args)})"

    def static_call(self, fn: Function, args: list[str]) -> str:
        return f"{self.class_name(fn.cls.name)}::{self.safe(fn.node.name)}({', '.join(args)})"

    def static_name(self, cls: str, name: str) -> str:
        return f"{self.class_name(cls)}::{self.safe(name)}"

    def e_lambda(self, e: E) -> str:
        fn = e.v
        if fn.generator:
            raise Unsupported(fn.node, "generators (yield) are not supported in direct C++17 output")
        kept = (self.fn, self.fn_ret, self.receiver, self.late_init_locals, self.first)
        shadowed = any(n == self.receiver for n, _ in fn.params)
        self.fn = fn
        self.fn_ret = final(fn.ret)
        if shadowed:
            self.receiver = ""
        self.late_init_locals = {}
        params = ", ".join(f"{self.type(t)} {self.safe(n)}" for n, t in fn.params)
        ret = self.ret_type(fn.ret)
        lines = self.body(fn)
        capture = "[=]"
        text = "\n".join([f"{capture}({params}) -> {ret} {{", *[self.indent + x if x else "" for x in lines], "}"])
        self.fn, self.fn_ret, self.receiver, self.late_init_locals, self.first = kept
        return text

    def e_block(self, e: E) -> str:
        body, result = e.v
        t = final(e.t)
        ret = self.ret_type(t)
        lines = self.block(body, 1)
        if t.k == "none":
            lines.append(f"{self.indent}{bare(self.x(result))};")
        else:
            lines.append(f"{self.indent}return {bare(self.x(E('coerce', t, [result])))};")
        return "\n".join([f"([&]() -> {ret} {{", *lines, "})()"])

    def e_rt(self, e: E) -> str:
        name = e.v
        if name in ("bytearray_get", "bytearray_slice", "bytearray_clear", "bytearray_pop", "bytearray_reverse"):
            e = E("rt", e.t, e.a, name.replace("bytearray", "list"))
            name = e.v
        if name in _ARITH_BIN:
            return f"{_ARITH_BIN[name]}({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))})"
        if name == "defaultdict":
            t = final(e.t)
            return f"py_defaultdict<{self.type(t.a[0])}, {self.type(t.a[1])}>({bare(self.x(e.a[0]))})"
        if name == "dict_from":
            t = final(e.t)
            return f"py_dict_from<{self.type(t.a[0])}, {self.type(t.a[1])}>({bare(self.x(e.a[0]))})"
        if name == "counter_from":
            t = final(e.t)
            return f"py_counter_from<{self.type(t.a[0])}>({bare(self.x(e.a[0]))})"
        if name == "dict_get_or":
            vt = final(e.t)
            return f"py_dict_get_or({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))}, {bare(self.x(E('coerce', vt, [e.a[2]])))})"
        if name == "dict_pop" and len(e.a) == 3:
            vt = final(e.t)
            return f"py_dict_pop({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))}, {bare(self.x(E('coerce', vt, [e.a[2]])))})"
        if name == "or_else":
            t = final(e.t)
            return f"py_or_else({bare(self.x(e.a[0]))}, {bare(self.x(E('coerce', t, [e.a[1]])))})"
        if name == "str_split":
            args = [bare(self.x(e.a[0]))]
            if len(e.a) >= 2:
                args.append(bare(self.x(E("coerce", T("opt", T("str")), [e.a[1]]))))
            if len(e.a) >= 3:
                args.append(bare(self.x(E("coerce", T("opt", INT), [e.a[2]]))))
            return f"py_str_split({', '.join(args)})"
        if name == "str_rsplit":
            args = [bare(self.x(e.a[0]))]
            if len(e.a) >= 2:
                args.append(bare(self.x(E("coerce", T("opt", T("str")), [e.a[1]]))))
            if len(e.a) >= 3:
                args.append(bare(self.x(E("coerce", T("opt", INT), [e.a[2]]))))
            return f"py_str_rsplit({', '.join(args)})"
        if name == "list_from":
            return f"py_list_from({bare(self.x(e.a[0]))})"
        if name == "set_from":
            return f"py_set_from({bare(self.x(e.a[0]))})"
        if name == "deque_from":
            return f"py_deque_from({bare(self.x(e.a[0]))})"
        if name == "enum_by_value":
            return f"py_enum_by_value(*({bare(self.x(e.a[0]))}), {bare(self.x(e.a[1]))}, {bare(self.x(e.a[2]))})"
        if name == "enum_by_name":
            return f"py_enum_by_name(*({bare(self.x(e.a[0]))}), {bare(self.x(e.a[1]))}, {bare(self.x(e.a[2]))})"
        if name == "sum_int":
            return f"py_sum_int({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))})"
        if name == "sum_float" and final(e.t).k == "num":
            return f"py_sum_real({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))})"
        if name == "sum_float":
            return f"py_sum_float({bare(self.x(e.a[0]))}, {bare(self.x(E('coerce', FLOAT, [e.a[1]])))})"
        if name == "sum_bool":
            return f"py_sum_bool({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))})"
        if name == "sum_num":
            return f"py_sum_num({bare(self.x(e.a[0]))}, {bare(self.x(e.a[1]))})"
        if name in _RT_DIRECT_NAMES:
            return self.call_rt(name, [bare(self.x(a)) for a in e.a], e)
        if name in ("re_compile", "re_match", "re_search", "re_fullmatch", "re_findall", "re_sub", "re_split",
                    "json_loads_str", "json_loads_list_str", "json_loads_list_int", "json_loads_dict_str", "json_loads_dict_int"):
            return self.call_rt(name, [bare(self.x(a)) for a in e.a], e)
        if name in ("pattern_match", "pattern_search", "pattern_fullmatch", "pattern_findall", "pattern_sub", "pattern_split"):
            m = name.split("_", 1)[1]
            return f"({bare(self.x(e.a[0]))}).{m}({', '.join(bare(self.x(a)) for a in e.a[1:])})"
        if name in ("match_group", "match_group_opt", "match_group_name", "match_group_name_opt",
                    "match_groups", "match_groupdict", "match_start", "match_end", "match_span"):
            m = name.split("_", 1)[1]
            return f"({bare(self.x(e.a[0]))}).{m}({', '.join(bare(self.x(a)) for a in e.a[1:])})"
        raise Unsupported(self.fn.node, f"unsupported runtime op {name!r} in direct C++17 output")

    def e_pending(self, e: E) -> str:
        raise Unsupported(self.fn.node, "a type in this function could not be worked out")

    e_cls = e_pending

    # ---- statements --------------------------------------------------------

    def block(self, body: list[S], depth: int) -> list[str]:
        lines = [part for line in super().block(body, 0) for part in line.split("\n")]
        return [self.indent * depth + line if line else "" for line in lines]

    def statement(self, e: E) -> str:
        return bare(self.x(e)) + ";"

    def s_let(self, s: S) -> list[str]:
        name, t = s.v
        t = final(t)
        val = bare(self.x(E("coerce", t, [s.a[0]])))
        return [f"{self.type(t)} {name} = {val};"]

    def s_assign(self, s: S) -> list[str]:
        place, value = s.a
        t = final(place.t)
        text = bare(self.x(E("coerce", t, [value])))
        if place.op == "var" and id(s) in self.first:
            return [f"{self.type(t)} {self.safe(place.v[0])} = {text};"]
        target = self.var(place) if place.op == "var" else self.x(place)
        return [f"{target} = {text};"]

    def s_for(self, s: S) -> list[str]:
        name, vt = s.v
        vt = final(vt)
        src = bare(self.x(s.a[0]))
        return self.braces(f"for ({self.type(vt)} {name} : {src})", s.body)

    def s_range(self, s: S) -> list[str]:
        name, _ = s.v
        start, stop, step = s.a
        sv = self._fresh("_stop")
        if step.op == "const" and isinstance(step.v, int):
            k = step.v
            if k == 0:
                return ['throw std::static_pointer_cast<BaseException>(ValueError::create("range() arg 3 must not be zero"));']
            op = "<" if k > 0 else ">"
            # The step belongs in the head, where `continue` reaches it; a step past the last int ends the loop.
            room = f"{name} <= std::numeric_limits<int64_t>::max() - {k}" if k > 0 else f"{name} >= std::numeric_limits<int64_t>::min() - ({k})"
            if stop.op == "const" and isinstance(stop.v, int) and abs(stop.v) < (1 << 62) and abs(k) < (1 << 30):
                head = f"for (int64_t {name} = {bare(self.x(start))}; {name} {op} {bare(self.x(stop))}; {name} += {k})"
                return self.braces(head, s.body)
            head = f"for (int64_t {name} = {bare(self.x(start))}, {sv} = {bare(self.x(stop))}; {name} {op} {sv}; {name} = {room} ? {name} + ({k}) : {sv})"
            return self.braces(head, s.body)
        return [
            f"for (int64_t {name} : py_range({bare(self.x(start))}, {bare(self.x(stop))}, {bare(self.x(step))})) {{",
            *self.block(s.body, 1),
            "}",
        ]

    def s_scope(self, s: S) -> list[str]:
        label = self._fresh(f"_scope_{s.v}")
        self.scope_labels[str(s.v)] = label
        return ["{", *self.block(s.body, 1), "}", f"{label}: ;"]

    def s_leave(self, s: S) -> list[str]:
        label = self.scope_labels[str(s.v)]
        return [f"goto {label};"]

    def s_return(self, s: S) -> list[str]:
        if self.fn_ret.k == "none" or not s.a:
            return ["return;"]
        return [f"return {bare(self.x(E('coerce', self.fn_ret, [s.a[0]])))};"]

    def s_raise(self, s: S) -> list[str]:
        return [f"throw std::static_pointer_cast<BaseException>({bare(self.x(s.a[0]))});"]

    def s_yield(self, s: S) -> list[str]:
        raise Unsupported(self.fn.node, "generators (yield) are not supported in direct C++17 output")

    def s_try(self, s: S) -> list[str]:
        out: list[str] = []
        if s.other:
            guard = self._fresh("_fin")
            fin_struct = self._fresh("_PyFinally")
            out.append("{")
            out.append(f"{self.indent}struct {fin_struct} {{ std::function<void()> fn; ~{fin_struct}() noexcept(false) {{ fn(); }} }};")
            fin_lines = self.block(s.other, 2)
            out.append(f"{self.indent}{fin_struct} {guard}{{[&]() {{")
            out.extend(fin_lines)
            out.append(f"{self.indent}}}}};")
        inner_indent = self.indent if s.other else ""
        if s.v:
            try_lines = self.block(s.body, 1)
            out.append(f"{inner_indent}try {{")
            out.extend(inner_indent + x if x else "" for x in try_lines)
            err = self._fresh("_err")
            out.append(f"{inner_indent}}} catch (const std::shared_ptr<BaseException>& {err}) {{")
            first_h = True
            for names, var, vt, hbody in s.v:
                vt = final(vt)
                cv = self._fresh("_c")
                if len(names) == 1:
                    cname = self.class_name(names[0])
                    cond = f"auto {cv} = std::dynamic_pointer_cast<{cname}>({err})"
                    kw = "if" if first_h else "} else if"
                    out.append(f"{inner_indent}{self.indent}{kw} ({cond}) {{")
                    out.append(f"{inner_indent}{self.indent * 2}{self.type(vt)} {self.safe(var)} = {cv};")
                else:
                    tests = " || ".join(f"(std::dynamic_pointer_cast<{self.class_name(n)}>({err}) != nullptr)" for n in names)
                    kw = "if" if first_h else "} else if"
                    out.append(f"{inner_indent}{self.indent}{kw} ({tests}) {{")
                    if vt.k == "class" and vt.n != "BaseException":
                        out.append(f"{inner_indent}{self.indent * 2}{self.type(vt)} {self.safe(var)} = std::static_pointer_cast<{self.class_name(vt.n)}>({err});")
                    else:
                        out.append(f"{inner_indent}{self.indent * 2}{self.type(vt)} {self.safe(var)} = {err};")
                out.extend(inner_indent + self.indent + x if x else "" for x in self.block(hbody, 1))
                first_h = False
            out.append(f"{inner_indent}{self.indent}}} else {{")
            out.append(f"{inner_indent}{self.indent * 2}throw;")
            out.append(f"{inner_indent}{self.indent}}}")
            out.append(f"{inner_indent}}}")
        else:
            out.append(f"{inner_indent}{{")
            out.extend(inner_indent + x if x else "" for x in self.block(s.body, 1))
            out.append(f"{inner_indent}}}")
        if s.other:
            out.append("}")
        return out

    # ---- functions & classes -----------------------------------------------

    def locals_of(self, fn: Function) -> list[tuple[str, T, str, str]]:
        found = super().locals_of(fn)
        if not self.all_captured_keys:
            return found
        params = {n for n, _ in fn.params}
        seen = {name for name, _, _, _ in found}
        extra: list[tuple[str, T, str, str]] = []
        for x in walk(fn.body):
            if isinstance(x, E) and x.op == "var":
                name, kind, key = x.v
                if kind != "global" and key in self.all_captured_keys and self.home(fn, key) and name not in params and name not in seen:
                    seen.add(name)
                    extra.append((name, x.t, kind, key))
            elif isinstance(x, S) and x.op == "assign" and x.a[0].op == "var":
                _, kind, key = x.a[0].v
                if kind != "global" and key in self.all_captured_keys and id(x) in self.first:
                    self.first.discard(id(x))
        return found + extra

    def _decl_local(self, name: str, t: T, kind: str, key: str) -> str:
        t = final(t)
        sname = self.safe(name)
        if kind != "global" and key in self.all_captured_keys:
            return f"auto {sname} = std::make_shared<PyCell<{self.type(t)}>>();"
        if key in self.p.checked and (t.k == "opt" or _is_nullable_ptr_type(t)):
            return f"{self.type(t)} {sname} = {self.nothing(t)};"
        return f"{self.type(t)} {sname}{{}};"

    def body(self, fn: Function) -> list[str]:
        out: list[str] = []
        # Check if any parameter is captured by a nested lambda
        for pname, pt in fn.params:
            if self.current_cls is not None and pname == self.receiver:
                continue
            key = f"{fn.name if fn.name != '<module>' else 'g'}|{pname}"
            if key in self.all_captured_keys:
                sname = self.safe(pname)
                out.append(f"auto {sname} = std::make_shared<PyCell<{self.type(pt)}>>({sname}_arg_);")
        for name, t, kind, key in self.locals_of(fn):
            out.append(self._decl_local(name, t, kind, key))
        out += self.block(fn.body, 0)
        return out

    def _param_list(self, fn: Function, skip_first: bool = False) -> str:
        out = []
        params = fn.params[1 if skip_first else 0 :]
        prefix = (fn.name if fn.name != "<module>" else "g") + "|"
        for pname, pt in params:
            sname = self.safe(pname)
            if f"{prefix}{pname}" in self.all_captured_keys:
                sname = f"{sname}_arg_"
            out.append(f"{self.type(pt)} {sname}")
        return ", ".join(out)

    def _function_sig(self, fn: Function, qual_name: str, skip_first: bool = False) -> str:
        return f"{self.ret_type(fn.ret)} {qual_name}({self._param_list(fn, skip_first)})"

    def _emit_function_def(self, fn: Function, qual_name: str, cls: Class | None = None, skip_first: bool = False) -> list[str]:
        if fn.generator:
            raise Unsupported(fn.node, "generators (yield) are not supported in direct C++17 output")
        kept = (self.fn, self.fn_ret, self.receiver, self.current_cls, self.first)
        self.fn = fn
        self.fn_ret = final(fn.ret)
        self.current_cls = cls
        self.receiver = fn.params[0][0] if (skip_first and fn.params) else ""
        lines = [f"{self._function_sig(fn, qual_name, skip_first)} {{"]
        if skip_first and cls is not None:
            cname = self.class_name(cls.name)
            lines.append(f"{self.indent}auto {self.self_name} = std::static_pointer_cast<{cname}>(shared_from_this());")
        body_lines = self.body(fn)
        lines.extend(self.indent + x if x else "" for x in body_lines)
        if self.fn_ret.k != "none" and not always_leaves(fn.body):
            lines.append(f"{self.indent}py_trap(\"function exited without return\");")
        lines.append("}")
        self.fn, self.fn_ret, self.receiver, self.current_cls, self.first = kept
        return lines

    def _emit_class_decl(self, cls: Class) -> list[str]:
        cname = self.class_name(cls.name)
        base = f" : public {self.class_name(cls.base.name)}" if cls.base is not None else " : public PyObject"
        out = [f"struct {cname}{base} {{"]
        # Fields (only those not already declared on a base class)
        base_fields: set[str] = set()
        if cls.base is not None:
            for anc in cls.base.mro:
                base_fields.update(anc.fields.keys())
        for fname, ft in self.fields(cls):
            if fname in base_fields:
                continue
            out.append(f"{self.indent}{self.type(ft)} {self.safe(fname)}{{}};")
        # Statics
        for c, sname, st in self.statics():
            if c == cls.name:
                out.append(f"{self.indent}static {self.type(st)} {self.safe(sname)};")
        # Type name override
        out.append(f'{self.indent}std::string py_type_name_() const override {{ return {_cpp_str_literal(cls.name)}; }}')
        # Static create factory
        owner = cls.find("__init__")
        if cls.name in self.p.instantiated:
            init = owner.built["__init__"] if owner else None
            params = init.params[1:] if init else [("msg", T("str"))] if cls.is_error else []
            sig_params = ", ".join(f"{self.type(pt)} {self.safe(pn)}" for pn, pt in params)
            arg_names = ", ".join(self.safe(pn) for pn, _ in params)
            out.append(f"{self.indent}static std::shared_ptr<{cname}> create({sig_params}) {{")
            out.append(f"{self.indent * 2}auto made = std::make_shared<{cname}>();")
            if init:
                out.append(f"{self.indent * 2}made->init_({arg_names});")
            elif cls.is_error:
                out.append(f"{self.indent * 2}made->msg = {arg_names};")
            out.append(f"{self.indent * 2}return made;")
            out.append(f"{self.indent}}}")
        # Method declarations
        base_methods: dict[str, Function] = {}
        if cls.base is not None:
            for anc in cls.base.mro:
                for bm, bfn in anc.built.items():
                    base_methods.setdefault(bm, bfn)
        for mname, fn in cls.built.items():
            kind = cls.kinds.get(mname)
            is_static = fn.static or kind == "staticmethod"
            skip_first = not is_static
            csafe = self.safe(mname)
            if is_static:
                out.append(f"{self.indent}static {self._function_sig(fn, csafe, skip_first=False)};")
            elif (mname in ("__str__", "__repr__") and final(fn.ret).k == "str") or (mname == "__hash__" and final(fn.ret).k == "int"):
                out.append(f"{self.indent}{self._function_sig(fn, csafe, skip_first=True)} const override;")
            else:
                bfn = base_methods.get(mname)
                same_sig = (
                    bfn is not None
                    and mname != "__init__"
                    and len(bfn.params) == len(fn.params)
                    and all(same(final(a[1]), final(b[1])) for a, b in zip(bfn.params[1:], fn.params[1:]))
                    and same(final(bfn.ret), final(fn.ret))
                )
                virt = "" if same_sig else "virtual "
                ovr = " override" if same_sig else ""
                out.append(f"{self.indent}{virt}{self._function_sig(fn, csafe, skip_first=skip_first)}{ovr};")
        # PyObject virtual bridges for __eq__, __lt__
        if "__eq__" in cls.built:
            out.append(f"{self.indent}bool has_eq_() const override {{ return true; }}")
            out.append(f"{self.indent}bool eq_obj_(const std::shared_ptr<PyObject>& other) const override {{")
            out.append(f"{self.indent * 2}auto o = std::dynamic_pointer_cast<{cname}>(other);")
            out.append(f"{self.indent * 2}if (!o) return false;")
            out.append(f"{self.indent * 2}return const_cast<{cname}*>(this)->eq_(o);")
            out.append(f"{self.indent}}}")
        if "__lt__" in cls.built:
            out.append(f"{self.indent}bool lt_obj_(const std::shared_ptr<PyObject>& other) const override {{")
            out.append(f"{self.indent * 2}auto o = std::dynamic_pointer_cast<{cname}>(other);")
            out.append(f'{self.indent * 2}if (!o) py_trap("cannot compare incompatible types");')
            out.append(f"{self.indent * 2}return const_cast<{cname}*>(this)->lt_(o);")
            out.append(f"{self.indent}}}")
        out.append("};")
        out.append("")
        return out

    def _emit_method_def(self, cls: Class, mname: str, fn: Function) -> list[str]:
        if fn.generator:
            raise Unsupported(fn.node, "generators (yield) are not supported in direct C++17 output")
        cname = self.class_name(cls.name)
        kind = cls.kinds.get(mname)
        is_static = fn.static or kind == "staticmethod"
        skip_first = not is_static
        csafe = self.safe(mname)
        is_const = (not is_static) and (
            (mname in ("__str__", "__repr__") and final(fn.ret).k == "str")
            or (mname == "__hash__" and final(fn.ret).k == "int")
        )
        kept = (self.fn, self.fn_ret, self.receiver, self.current_cls, self.first)
        self.fn = fn
        self.fn_ret = final(fn.ret)
        self.current_cls = cls
        self.receiver = fn.params[0][0] if (skip_first and fn.params) else ""
        sig = f"{self._function_sig(fn, f'{cname}::{csafe}', skip_first=skip_first)}{' const' if is_const else ''}"
        lines = [f"{sig} {{"]
        if skip_first:
            if is_const:
                lines.append(f"{self.indent}auto {self.self_name} = std::static_pointer_cast<{cname}>(std::const_pointer_cast<PyObject>(shared_from_this()));")
            else:
                lines.append(f"{self.indent}auto {self.self_name} = std::static_pointer_cast<{cname}>(shared_from_this());")
        body_lines = self.body(fn)
        lines.extend(self.indent + x if x else "" for x in body_lines)
        if self.fn_ret.k != "none" and not always_leaves(fn.body):
            lines.append(f"{self.indent}py_trap(\"function exited without return\");")
        lines.append("}")
        self.fn, self.fn_ret, self.receiver, self.current_cls, self.first = kept
        return lines

    def program(self) -> str:
        rt_header = (Path(__file__).parent / "runtime" / "py_rt.hpp").read_text(encoding="utf-8")
        classes = _topo_classes(self.classes())
        funcs = sorted(self.functions(), key=lambda f: self.function_name(f))
        globals_list = self.globals()
        statics_list = sorted(self.statics(), key=lambda x: (x[0], x[1]))

        parts: list[str] = [rt_header.rstrip(), "", "// ---- program ----", ""]
        # 1. Forward declare user classes
        for cls in classes:
            parts.append(f"struct {self.class_name(cls.name)};")
        if classes:
            parts.append("")
        # 2. Class definitions
        for cls in classes:
            parts.extend(self._emit_class_decl(cls))
        # 3. Static field definitions
        for cname, sname, st in statics_list:
            parts.append(f"{self.type(st)} {self.class_name(cname)}::{self.safe(sname)}{{}};")
        if statics_list:
            parts.append("")
        # 4. Global variables
        for gname, gt, _ in globals_list:
            parts.append(f"{self.type(gt)} {gname}{{}};")
        if globals_list:
            parts.append("")
        # 5. Forward declare top-level functions
        for fn in funcs:
            parts.append(f"{self._function_sig(fn, self.function_name(fn))};")
        if funcs:
            parts.append("")
        # 6. Class method definitions
        for cls in classes:
            for mname, fn in cls.built.items():
                parts.extend(self._emit_method_def(cls, mname, fn))
                parts.append("")
        # 7. Top-level function definitions
        for fn in funcs:
            parts.extend(self._emit_function_def(fn, self.function_name(fn)))
            parts.append("")
        # 8. Entry point py_main
        self.in_main = True
        parts.extend(self._emit_function_def(self.p.main, "py_main"))
        self.in_main = False
        parts.append("")
        parts.append("int main(int argc, char** argv) {")
        parts.append("    py_argv_vec.assign(argv + 1, argv + argc);")
        parts.append("    return py_run(py_main);")
        parts.append("}")
        parts.append("")
        return "\n".join(parts)
