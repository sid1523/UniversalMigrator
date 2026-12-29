"""The C++ standard library as this translator supports it."""
from __future__ import annotations

from .expressions import NOPT, X, quote, simple
from .parser import N, Ty, reject
from .types import (
    BOOL, CHAR, CSTR, DOUBLE, ERRORS, FLOATS, INT, LLONG, NULL, POINTERS, SEQUENCES, SIZE, STREAMS, STRING, TREES, VOID,
    by_reference, common, int_info, is_int, is_num, is_object, is_text, plain, promoted, same,
)

MANIPULATORS = {"endl": "Endl()", "flush": "Flush()", "fixed": "Style('f')", "scientific": "Style('e')", "defaultfloat": "Style('g')", "hex": "Radix(16)", "dec": "Radix(10)",
                "oct": "Radix(8)", "left": "Side('l')", "right": "Side('r')", "internal": "Side('i')", "boolalpha": "Flag('b', true)", "noboolalpha": "Flag('b', false)",
                "showpos": "Flag('+', true)", "noshowpos": "Flag('+', false)", "uppercase": "Flag('u', true)", "nouppercase": "Flag('u', false)",
                "showbase": "Flag('x', true)", "noshowbase": "Flag('x', false)", "showpoint": "Flag('.', true)", "noshowpoint": "Flag('.', false)"}
MATH = {"sqrt": "Sqrt", "floor": "Floor", "ceil": "Ceiling", "sin": "Sin", "cos": "Cos", "tan": "Tan", "asin": "Asin", "acos": "Acos", "atan": "Atan", "exp": "Exp",
        "log": "Log", "log10": "Log10", "sinh": "Sinh", "cosh": "Cosh", "tanh": "Tanh", "fabs": "Abs", "trunc": "Truncate"}
LETTERS = {"isalpha": "Alpha", "isdigit": "Digit", "isalnum": "Alnum", "isspace": "Space", "isupper": "Upper", "islower": "Lower", "ispunct": "Punct", "isxdigit": "Hex",
           "isprint": "Print"}
CONSTANTS = {"M_PI": "Math.PI", "M_E": "Math.E"}
KNOWN = {"sort", "stable_sort", "reverse", "find", "find_if", "find_if_not", "count", "count_if", "accumulate", "min_element", "max_element", "all_of", "any_of", "none_of",
         "for_each", "transform", "copy", "copy_if", "fill", "fill_n", "iota", "remove", "remove_if", "unique", "lower_bound", "upper_bound", "binary_search", "equal",
         "rotate", "next_permutation", "swap", "max", "min", "clamp", "distance", "next", "prev", "advance", "abs", "labs", "llabs", "to_string", "stoi", "stol", "stoll",
         "stoul", "stoull", "stod", "stof", "atoi", "getline", "make_pair", "make_tuple", "make_unique", "make_shared", "move", "forward", "get", "tolower", "toupper",
         "exit", "gcd", "lcm", "begin", "end", "size", "setw", "setprecision", "setfill", "back_inserter", "printf", "pow", "fmod", "atan2", "hypot", "round", "lround",
         "llround", "static_pointer_cast", "dynamic_pointer_cast", "strlen", "strcmp", "putchar", "puts", "isnan", "isinf", "inserter", "partial_sum", "cbegin", "cend",
         "swap_ranges", "exchange", "inner_product", "nullopt", "fmax", "fmin", "abort", "copysign", "cbrt"} | set(MATH) | set(LETTERS)


class Library:
    # -- names -----------------------------------------------------------------------------------------------------

    def std_name(self, path, node):
        name, args = path[-1]
        if len(path) == 1:
            if name in ("cout", "cerr", "clog", "cin"):
                return X({"cout": "Cpp.Cout", "cin": "Cpp.Cin"}.get(name, "Cpp.Cerr"), Ty("istream" if name == "cin" else "ostream"), lv=True)
            if name in MANIPULATORS:
                return X(MANIPULATORS[name], Ty("manip"))
            if name == "nullopt":
                return X("null", NOPT)
            if name in CONSTANTS:
                return X(CONSTANTS[name], DOUBLE)
            if name in (
                "INT_MAX", "INT_MIN", "UINT_MAX", "LLONG_MAX", "LLONG_MIN", "ULLONG_MAX", "LONG_MAX", "LONG_MIN",
                "INT8_MIN", "INT8_MAX", "UINT8_MAX", "INT16_MIN", "INT16_MAX", "UINT16_MAX",
                "INT32_MIN", "INT32_MAX", "UINT32_MAX", "INT64_MIN", "INT64_MAX", "UINT64_MAX",
                "INTMAX_MIN", "INTMAX_MAX", "UINTMAX_MAX",
            ):
                kind = {
                    "INT": "int", "UINT": "uint", "LLONG": "llong", "ULLONG": "ullong", "LONG": "long",
                    "INT8": "schar", "UINT8": "uchar", "INT16": "short", "UINT16": "ushort",
                    "INT32": "int", "UINT32": "uint", "INT64": "llong", "UINT64": "ullong",
                    "INTMAX": "llong", "UINTMAX": "ullong",
                }[name[:-4]]
                return self.limit(Ty(kind), name[-3:].lower(), node)
            if name in KNOWN:
                return X("", Ty("stdfn", (tuple(path),)), node=node)
            reject(node, f"unknown or unsupported name {name}")
        if path[0][0] == "numeric_limits":
            return X("", Ty("stdfn", (tuple(path),)), node=node)
        return self.type_member(self.std_type(path[0][0], path[0][1], node.at), name, node)

    def type_member(self, owner, name, node):
        if owner.name == "string" and name == "npos":
            return X("ulong.MaxValue", SIZE, value=(1 << 64) - 1)
        reject(node, f"unsupported name {name}")

    def limit(self, ty, name, node):
        if is_int(ty):
            _, bits, signed, _ = int_info(ty)
            high = (1 << (bits - signed)) - 1
            if name == "digits":
                return self.lit(bits - signed, INT)
            return self.lit(high if name == "max" else -high - 1 if signed else 0, ty)
        if ty.name in FLOATS:
            cs = self.cs(ty)
            code = {"max": f"{cs}.MaxValue", "lowest": f"{cs}.MinValue", "infinity": f"{cs}.PositiveInfinity", "quiet_NaN": f"{cs}.NaN",
                    "min": "2.2250738585072014E-308" if ty == DOUBLE else "1.17549435E-38f", "epsilon": "2.220446049250313E-16" if ty == DOUBLE else "1.1920929E-07f"}.get(name)
            if code:
                return X(code, ty)
        reject(node, f"numeric_limits::{name} is not supported")

    # -- streams ---------------------------------------------------------------------------------------------------

    def stream(self, op, s, x, node):
        if op == ">>":
            if x.ty.name in ("string", "char", "int", "uint", "long", "ulong", "llong", "ullong", "double") and x.lv and not x.place:
                return X(f"{s.p}.Get(ref {x.code})", s.ty, lv=True)
            return self.user_op("operator>>", [s, x], node) or reject(node, f"reading a {self.say(x.ty)} is not supported")
        ty = x.ty
        if ty.name in ("class", "enum") or is_object(ty):
            if y := self.user_op("operator<<", [s, x], node):
                return y.replace(ty=s.ty)
        if ty.name == "manip":
            return X(f"{s.p}.{x.code}", s.ty, lv=True)
        if ty.name in ("char", "schar", "uchar"):
            return X(f"{s.p}.Put({quote(chr(x.value & 255))})" if x.literal and x.value >= 32 else f"{s.p}.PutChar({x.code})", s.ty, lv=True)
        if ty.name == "enum" and not ty.args[0].scoped:
            x = self.as_(x, promoted(ty.args[0].base))
        elif ty.name == "ushort":
            x = self.as_(x, Ty("uint"))
        elif ty.name == "float":
            x = X(f"(double){x.lvl(13)}", DOUBLE)
        elif not (is_text(ty) or is_num(ty)):
            reject(node, f"printing a {self.say(ty)} is not supported")
        return X(f"{s.p}.Put({x.code})", s.ty, lv=True)

    # -- construction ----------------------------------------------------------------------------------------------

    def ordering(self, ty, node, function=None):
        """The comparison an ordered container uses."""
        key = ty.args[0]
        given = ty.args[2:] if "map" in ty.name else ty.args[1:]
        if not given:
            if ty.name.startswith("unordered") and key.name in ("class", "pair", "tuple", "vector"):
                reject(node, f"a hash of {self.say(key)} is not supported")
            if key.name in POINTERS:
                reject(node, "the order of addresses is not defined")
            if key.name == "enum":
                return f"({self.cs(key)} a, {self.cs(key)} b) => a < b"
            return self.less_fn(key, node)
        how = given[0]
        if how.name == "fn":
            if function is None:
                reject(node, "this container needs its comparison function")
            return self.callback(function, [self.const_ref(key)] * 2, BOOL, node)[0]
        if how.name == "class":
            made = self.construct(how, [], node)
            return self.two(key, lambda a, b, at: self.cond(self.call_value(X(made.code, how), [a, b], at)), node)
        if how.name != "functor":
            reject(node, "this way of ordering a container is not supported")
        return self.two(key, lambda a, b, at: self.cond(self.binary(">" if how.args[0] == "greater" else "<", a, b, at)), node)

    def construct_std(self, ty, args, node):
        if ty.name == "functor":
            return "null"   # what it does is in its type
        name, cs = ty.name, self.cs(ty)
        xs = self.xs(args)
        if name in TREES or name == "priority_queue":
            if len(xs) == 1 and same(xs[0].ty, ty):
                return self.init(xs[0], ty, node)
            function = None
            if xs and not xs[-1].is_list and (xs[-1].ty.name in ("fn", "lambda", "fnset", "functor") or same(xs[-1].ty, ty.args[-1])):
                function = xs.pop()
            if name in TREES:
                new = f"new {cs}({self.ordering(ty, node, function)}{', true' if name.startswith('multi') else ''})"
            else:
                if xs:
                    reject(node, "a priority_queue made from values is not supported")
                return f"new {cs}({self.ordering(ty, node, function)})"
            if not xs:
                return new
            if len(xs) == 2 and xs[0].ty.name in ("iter", "titer", "ptr", "citer"):
                return f"{new}.With({self.range_copy(xs[0], xs[1], self.element(ty), node)}.ToArray())"
            if len(xs) == 1 and xs[0].is_list:
                return self.from_list(xs[0].node, ty, node)
            reject(node, f"unsupported way to make a {name}")
        if name in SEQUENCES:
            if not xs:
                return self.default(ty, node) if name in ("array", "carray") else f"new {cs}()"
            if len(xs) == 1 and (same(xs[0].ty, ty) or xs[0].is_list):
                return self.init(xs[0], ty, node)
            elem = ty.args[0]
            if name in ("vector", "deque"):
                if len(xs) == 1 and is_num(xs[0].ty):
                    return self.filled(elem, self.as_(xs[0], SIZE).code, node)
                if len(xs) == 2 and is_num(xs[0].ty):
                    count = self.as_(xs[0], SIZE).code
                    value = self.init(xs[1], elem, node)
                    if not is_object(elem):
                        return f"{cs}.Fill({count}, {value})"
                    if xs[1].lv or simple(value):
                        return f"{cs}.Make({count}, () => {value})"
                    return f"{cs}.Make({count}, () => {value})" if value.startswith("new ") else f"Cpp.With({value}, x => {cs}.Make({count}, () => {self.copy_of('x', elem, node)}))"
                if len(xs) == 2:
                    return self.range_copy(xs[0], xs[1], elem, node)
            reject(node, f"unsupported way to make a {name}")
        if name == "string":
            if not xs:
                return '""'
            if is_text(xs[0].ty):
                if len(xs) == 1:
                    return self.init(xs[0], ty, node)
                if xs[0].ty == CSTR:
                    return f"Str.Sub({xs[0].code}, 0, {self.as_(xs[1], SIZE).code})"
                return f"Str.Sub({', '.join([xs[0].code, *(self.as_(x, SIZE).code for x in xs[1:])])})"
            if len(xs) == 2 and is_num(xs[0].ty):
                return f"Str.Repeat({self.as_(xs[0], SIZE).code}, {self.conv(xs[1], CHAR)})"
            if len(xs) == 2 and xs[0].ty.name == "citer":
                return f"Str.Sub({xs[0].obj.code}, {xs[0].code}, unchecked({xs[1].code} - {X(xs[0].code, SIZE).lvl(12)}))"
            if len(xs) == 2 and xs[0].ty.name == "riter" and xs[0].obj.ty.name == "string":
                return f"Str.Reversed({xs[0].obj.code})"
            if len(xs) == 2 and xs[0].ty.name == "iter":
                return f"Str.From({self.range_copy(xs[0], xs[1], CHAR, node)})"
            reject(node, "unsupported way to make a string")
        if name in ("pair", "tuple"):
            if len(xs) == 1 and xs[0].ty.name == name:
                return self.init(xs[0], ty, node)
            if xs and len(xs) != len(ty.args):
                reject(node, f"wrong number of values for a {name}")
            return f"new {cs}({', '.join(self.init(x, t, node) for x, t in zip(xs, ty.args)) if xs else ', '.join(self.default(t, node) for t in ty.args)})"
        if name == "optional":
            return self.init(xs[0], ty, node) if xs else f"new {cs}()"
        if name in STREAMS:
            if name in ("ostream", "istream"):
                reject(node, "unsupported stream")
            return f"new Stream({', '.join(self.init(x, STRING, node) for x in xs[:1])})"
        if name == "error":
            if len(xs) == 1 and same(xs[0].ty, ty):
                return self.init(xs[0], ty, node)
            return f"new {ty.args[0]}({', '.join(self.init(x, STRING, node) for x in xs)})"
        reject(node, f"unsupported way to make a {self.say(ty)}")

    def range_copy(self, a, b, elem, node):
        """A new Vec with the elements between two iterators."""
        if a.ty.name == "riter":
            x = a.obj
            vec = self.clone(x.code, x.ty, node)
            return f"Cpp.Reversed({vec})"
        if a.ty.name == "citer":
            whole = f"Str.Bytes({self.construct_std(STRING, [a, b], node)})"
            return whole if elem == CHAR else f"Cpp.Each({whole}, x => {self.conv(X('x', CHAR), elem)})"
        have = a.ty.args[0]
        if a.ty.name == "titer" and a.ty.args[2]:
            reject(node, "the order of an unordered container is not defined, so copying it to a sequence is not supported")
        a, b = self.decay(a), self.decay(b)
        copy = f"Cpp.Range({a.code}, {b.code}, x => {self.copy_of('x', have, node)})"
        return copy if same(have, elem) else f"Cpp.Each({copy}, x => {self.init(X('x', have), elem, node)})"

    # -- methods ---------------------------------------------------------------------------------------------------

    def method(self, obj, name, args, node):
        ty = obj.ty
        kind = "vector" if ty.name in SEQUENCES else "tree" if ty.name in TREES else "stream" if ty.name in STREAMS else "string" if ty.name in ("string", "cstr") else \
            "pointer" if ty.name in POINTERS else "error" if ty.name in ("error", "class") else ty.name
        handler = getattr(self, "m_" + kind, None)
        xs = self.xs(args)
        out = handler(obj, name, xs, node) if handler else None
        if out is None:
            reject(node, f"{self.say(ty)}::{name} is not supported")
        return out

    def m_error(self, x, name, xs, node):
        return X(f"{x.p}.what()", CSTR) if name == "what" else None

    def m_vector(self, x, name, xs, node):
        ty, elem, p = x.ty, plain(x.ty.args[0]), x.p
        if name in ("size", "empty"):
            return X(f"{p}.{'Size' if name == 'size' else 'Empty'}", SIZE if name == "size" else BOOL)
        if name in ("front", "back", "top"):
            front = name == "front"
            return X(f"{p}.{'Front' if front else 'Back'}", elem, lv=True, const=x.const, addr=f"{p}.Begin" if front else f"{p}.End - 1")
        if name == "at":
            return X(f"{p}.At({self.as_(xs[0], SIZE).code}, {quote({'vector': 'vector::_M_range_check', 'array': 'array::at', 'deque': 'deque::_M_range_check'}[ty.name])})", elem,
                     lv=True, const=x.const, addr=f"{p}.Begin + {self.as_(xs[0], LLONG).lvl(12)}")
        if name in ("push_back", "push") and len(xs) == 1:
            return X(f"{p}.Add({self.init(xs[0], elem, node)})", VOID)
        if name in ("emplace_back", "emplace") and (name == "emplace_back" or ty.name in ("stack", "queue")):
            return X(f"{p}.Emplace({self.construct(elem, xs, node).code})", elem, lv=True)
        if name in ("push_front", "emplace_front"):
            return X(f"{p}.AddFront({self.construct(elem, xs, node).code})", VOID)
        if name in ("pop_back", "pop_front", "pop"):
            return X(f"{p}.{'PopFront' if name == 'pop_front' or ty.name == 'queue' else 'PopBack'}()", VOID)
        if name == "clear":
            return X(f"{p}.Clear()", VOID)
        if name in ("reserve", "shrink_to_fit"):
            return X("", VOID)
        if name in ("begin", "end", "cbegin", "cend"):
            return X(f"{p}.{name.lstrip('c').capitalize()}", Ty("iter", (elem,)))
        if name in ("rbegin", "rend"):
            return X("", Ty("riter", (name,)), obj=x)
        if name == "data" and not by_reference(elem):
            return X(f"{p}.Begin", Ty("ptr", (elem,)))
        if name == "resize":
            count = self.as_(xs[0], SIZE).code
            return X(f"{p}.Resize({count}, () => {self.init(xs[1], elem, node) if len(xs) > 1 else self.default(elem, node)})", VOID)
        if name == "fill":
            return X(f"Cpp.Fill({p}.Begin, {p}.End, () => {self.init(xs[0], elem, node)})", VOID) if not is_object(elem) else None
        if name == "assign" and len(xs) in (1, 2):
            return X(f"{p}.Assign({self.construct_std(Ty('vector', (elem,)), xs, node)})", VOID)
        if name == "swap":
            return X(f"Cpp.SwapValues({x.code}, {xs[0].code})", VOID)
        if name in ("insert", "emplace"):
            at = Ty("iter", (elem,))
            if name == "emplace" or len(xs) == 2 and not xs[1].is_list:
                return X(f"{p}.Insert({xs[0].code}, {self.init(xs[1], elem, node) if name == 'insert' else self.construct(elem, xs[1:], node).code})", at)
            if len(xs) == 2:
                return X(f"{p}.Insert({xs[0].code}, {self.from_list(xs[1].node, Ty('vector', (elem,)), node)})", at)
            if len(xs) == 3 and is_num(xs[1].ty):
                return X(f"{p}.Insert({xs[0].code}, {self.construct_std(Ty('vector', (elem,)), xs[1:], node)})", at)
            return X(f"{p}.Insert({xs[0].code}, {self.range_copy(xs[1], xs[2], elem, node)})", at)
        if name == "erase":
            return X(f"{p}.Erase({', '.join(i.code for i in xs)})", Ty("iter", (elem,)))
        return None

    def m_priority_queue(self, x, name, xs, node):
        elem, p = plain(x.ty.args[0]), x.p
        if name in ("size", "empty"):
            return X(f"{p}.{name.capitalize()}", SIZE if name == "size" else BOOL)
        if name == "top":
            return X(f"{p}.Top", elem, lv=True, const=True)
        if name in ("push", "emplace"):
            return X(f"{p}.Push({self.init(xs[0], elem, node) if name == 'push' else self.construct(elem, xs, node).code})", VOID)
        return X(f"{p}.Pop()", VOID) if name == "pop" else None

    def m_tree(self, x, name, xs, node):
        ty, p = x.ty, x.p
        is_map, key, elem = "map" in ty.name, plain(ty.args[0]), self.element(ty)
        it = Ty("titer", (elem, key, ty.name.startswith("unordered")))
        if name in ("size", "empty"):
            return X(f"{p}.{name.capitalize()}", SIZE if name == "size" else BOOL)
        if name == "clear":
            return X(f"{p}.Clear()", VOID)
        if name in ("reserve", "rehash"):
            return X("", VOID)
        if name in ("begin", "cbegin"):
            if it.args[2]:
                reject(node, "the order of an unordered container is not defined, so begin() is not supported")
            return X(f"{p}.Begin", it)
        if name in ("end", "cend"):
            return X(f"{p}.End", it)
        if name in ("find", "count", "lower_bound", "upper_bound"):
            word = {"find": "Find", "count": "Count", "lower_bound": "LowerBound", "upper_bound": "UpperBound"}[name]
            return X(f"{p}.{word}({self.look_key(xs[0], key, node)})", SIZE if name == "count" else it)
        if name == "at" and is_map:
            return X(f"{p}.At({self.look_key(xs[0], key, node)}, {quote('map::at' if ty.name == 'map' else '_Map_base::at')})", plain(ty.args[1]), lv=True, const=x.const)
        if name == "erase" and len(xs) == 1:
            if xs[0].ty.name == "titer":
                return X(f"{p}.Erase({xs[0].code})", it)
            return X(f"{p}.Erase({self.look_key(xs[0], key, node)})", SIZE)
        done = Ty("pair", (it, BOOL))
        if name == "swap":
            return X(f"Cpp.SwapValues({x.code}, {xs[0].code})", VOID)
        if name in ("insert", "emplace"):
            if name == "insert" and len(xs) == 2:
                return X(f"{p}.With({self.range_copy(xs[0], xs[1], elem, node)}.ToArray())", VOID)
            if name == "insert" and xs[0].is_list and xs[0].node.items and (xs[0].node.items[0].kind == "list" or not is_object(elem)
                                                                            or same(self.lower(xs[0].node.items[0]).ty, elem)):
                return X(f"{p}.With({', '.join(self.init(self.lower(i), elem, node) for i in xs[0].node.items)})", VOID)
            value = self.init(xs[0], elem, node) if name == "insert" or len(xs) == 1 and same(xs[0].ty, elem) else self.construct(elem, xs, node).code
            return X(f"{p}.Insert({value}).First", it) if ty.name.startswith("multi") else X(f"{p}.Insert({value})", done)
        if name in ("insert_or_assign", "try_emplace") and is_map:
            k = self.init(xs[0], key, node)
            if name == "insert_or_assign":
                return X(f"{p}.Put({k}, {self.init(xs[1], ty.args[1], node)})", done)
            return X(f"{p}.Insert(new {self.cs(elem)}({k}, {self.construct(ty.args[1], xs[1:], node).code}))", done)
        return None

    def look_key(self, x, key, node):
        """A key that is only looked at needs no copy."""
        return x.code if same(x.ty, key) and not x.is_list else self.init(x, key, node)

    def m_optional(self, x, name, xs, node):
        inner, p = plain(x.ty.args[0]), x.p
        if name == "has_value":
            return X(f"{p}.Has", BOOL)
        if name == "value":
            return X(f"{p}.Value", inner, lv=True, const=x.const)
        if name == "value_or":
            code = "o" if not simple(x.code) else x.code
            out = f"{code}.Has ? {self.copy_of(code + '.V', inner, node)} : {X(self.init(xs[0], inner, node), inner).lvl(2)}"
            return X(f"Cpp.With({x.code}, o => {out})" if code == "o" else out, inner)
        if name == "reset":
            return X(f"{p}.Reset()", VOID)
        if name == "emplace":
            return X(f"{p}.Assign(new {self.cs(x.ty)}({self.construct(inner, xs, node).code}))", VOID)
        return None

    def m_pointer(self, x, name, xs, node):
        inner = x.ty.args[0]
        if name == "get":
            return X(x.code, Ty("ptr", (inner,)), level=x.level)
        if name == "release":
            return X(f"Cpp.Move(ref {x.code})", Ty("ptr", (inner,)))
        if name == "reset" and not self.effect(inner):
            return X(f"{x.code} = {self.init(xs[0], Ty('ptr', (inner,)), node) if xs else self.default(x.ty, node)}", VOID, level=1)
        if name == "swap":
            return X(f"Cpp.Swap(ref {x.code}, ref {xs[0].code})", VOID)
        if name == "reset":
            if xs:
                reject(node, "reset to another object whose class has a destructor is not supported")
            return X(f"Cpp.Move(ref {x.code})?.Destroy()", VOID)
        return None

    def m_stream(self, x, name, xs, node):
        p = x.p
        if name == "str":
            return X(f"{p}.Text = {self.init(xs[0], STRING, node)}", VOID, level=1) if xs else X(f"{p}.Text", STRING)
        if name in ("good", "eof"):
            return X(f"{p}.{name.capitalize()}", BOOL)
        if name == "fail":
            return X(f"!{p}.Ok", BOOL)
        if name == "clear" and not xs:
            return X(f"{p}.Reset()", VOID)
        if name == "tie":
            return X("", VOID)
        if name == "flush":
            return X(f"{p}.Flush()", x.ty, lv=True)
        if name == "put":
            return X(f"{p}.PutChar({xs[0].code})", x.ty, lv=True)
        if name == "precision" and xs:
            return X(f"{p}.Precision({self.conv(xs[0], INT)})", VOID)
        if name == "get":
            return X(f"{p}.NextChar(ref {xs[0].code})", x.ty, lv=True) if xs else X(f"{p}.Next()", INT)
        if name == "peek":
            return X(f"{p}.Look()", INT)
        if name == "ignore":
            return X(f"{p}.Ignore({self.as_(xs[0], SIZE).code if xs else '1'}, {self.conv(xs[1], INT) if len(xs) > 1 else '-2'})", x.ty, lv=True)
        return None

    def m_string(self, x, name, xs, node):
        s, p = x.code, x.p
        size = [self.as_(a, SIZE).code if is_num(a.ty) else a.code for a in xs]
        npos = "ulong.MaxValue"
        if name in ("size", "length"):
            return X(f"(ulong){p}.Length", SIZE, level=13)
        if name == "empty":
            return X(f"{p}.Length == 0", BOOL, level=8)
        if name in ("c_str", "data"):
            return X(s, CSTR, level=x.level)
        if name in ("begin", "end", "cbegin", "cend"):
            return X("0UL" if "begin" in name else f"(ulong){p}.Length", Ty("citer"), obj=x)
        if name in ("rbegin", "rend"):
            return X("", Ty("riter", (name,)), obj=x)
        if name == "at":
            return X(f"Str.At({s}, {size[0]})", CHAR, lv=True, const=x.const, place=(x, size[0]))
        if name in ("front", "back"):
            return self.text_element(x, "0" if name == "front" else f"(ulong){p}.Length - 1")
        if name == "substr":
            return X(f"Str.Sub({', '.join([s, *size])})", STRING)
        if name in ("find", "rfind"):
            text = self.text_of(xs[0], node).code
            return X(f"Str.{'Find' if name == 'find' else 'FindLast'}({', '.join([s, text, *size[1:]])})", SIZE)
        if name in ("find_first_of", "find_first_not_of", "find_last_of", "find_last_not_of"):
            word = "FindAny" if "first" in name else "FindLastAny"
            start = size[1] if len(xs) > 1 else "0" if "first" in name else npos
            return X(f"Str.{word}({s}, {self.text_of(xs[0], node).code}, {start}, {'false' if 'not' in name else 'true'})", SIZE)
        if name == "compare" and len(xs) == 1:
            return X(f"Str.Compare({s}, {xs[0].code})", INT)
        if name == "compare" and len(xs) == 3:
            return X(f"Str.Compare(Str.Sub({s}, {size[0]}, {size[1]}), {xs[2].code})", INT)
        if x.const or not x.lv or x.ty == CSTR:
            return None
        if name == "push_back":
            return X(f"{s} += {self.text_of(self.as_(xs[0], CHAR), node).code}", VOID, level=1)
        if name == "append":
            text = f"Str.Repeat({size[0]}, {xs[1].code})" if len(xs) == 2 and is_num(xs[0].ty) else self.construct_std(STRING, xs, node) if len(xs) > 1 else self.text_of(xs[0], node).code
            return X(f"{s} += {text}", STRING, level=1)
        if name == "pop_back":
            return X(f"Str.PopBack(ref {s})", VOID)
        if name == "clear":
            return X(f'{s} = ""', VOID, level=1)
        if name in ("reserve", "shrink_to_fit"):
            return X("", VOID)
        if name == "resize":
            return X(f"Str.Resize(ref {s}, {size[0]}, {xs[1].code if len(xs) > 1 else '0'})", VOID)
        if name == "erase" and xs and is_num(xs[0].ty):
            return X(f"Str.Erase({', '.join(['ref ' + s, *size])})", VOID)
        if name == "erase" and xs and xs[0].ty.name == "citer":
            count = "1" if len(xs) == 1 else f"unchecked({xs[1].code} - {X(xs[0].code, SIZE).lvl(12)})"
            return X(f"Str.Erase(ref {s}, {xs[0].code}, {count})", VOID)
        if name == "insert" and is_num(xs[0].ty):
            text = f"Str.Repeat({size[1]}, {xs[2].code})" if len(xs) == 3 else xs[1].code
            return X(f"Str.Insert(ref {s}, {size[0]}, {text})", VOID)
        if name == "replace" and len(xs) == 3 and is_num(xs[0].ty):
            return X(f"Str.Replace(ref {s}, {size[0]}, {size[1]}, {xs[2].code})", VOID)
        if name == "assign" and len(xs) <= 2:
            return X(f"{s} = {self.construct_std(STRING, xs, node)}", VOID, level=1)
        if name == "swap":
            return X(f"Cpp.Swap(ref {s}, ref {xs[0].code})", VOID)
        return None

    # -- functions -------------------------------------------------------------------------------------------------

    def std_call(self, path, args, node):
        name, targs = path[-1]
        if len(path) == 2 and path[0][0] == "numeric_limits":
            return self.limit(self.template_arg(path[0][1][0]), name, node)
        if len(path) == 2 and path[0][0] in ("ios", "ios_base") and name == "sync_with_stdio":
            return X("", VOID)
        if len(path) != 1:
            reject(node, f"unsupported function {name}")
        xs = self.xs(args)
        if name in MATH and len(xs) == 1:
            return self.math(f"Math.{MATH[name]}", xs, node)
        if name in LETTERS:
            return X(f"Cpp.Is{LETTERS[name]}({self.conv(xs[0], INT)})", BOOL)
        handler = getattr(self, "f_" + name, None)
        if handler:
            out = handler(xs, node, [self.template_arg(a) for a in targs or ()])
            if out is not None:
                return out
        if len(xs) >= 2 and xs[0].ty.name in ("iter", "ptr", "carray", "titer", "citer") and hasattr(self, "a_" + name):
            return self.algorithm(name, xs, node)
        reject(node, f"std::{name} is not supported" + (" with these arguments" if name in KNOWN else ""))

    def math(self, name, xs, node):
        single = all(x.ty.name == "float" for x in xs)
        codes = [self.conv(self.plain_number(x, node), DOUBLE) for x in xs]
        code = f"{name}({', '.join(f'(double){X(c, DOUBLE).lvl(13)}' if is_int(x.ty) and not x.literal else c for c, x in zip(codes, xs))})"
        return X(f"(float){code}", Ty("float")) if single else X(code, DOUBLE)

    def f_pow(self, xs, node, targs):
        return self.math("Math.Pow", xs, node)

    def f_atan2(self, xs, node, targs):
        return self.math("Math.Atan2", xs, node)

    def f_hypot(self, xs, node, targs):
        return self.math("Cpp.Hypot", xs, node)

    def f_cbrt(self, xs, node, targs):
        return self.math("Cpp.Cbrt", xs, node)

    def f_fmax(self, xs, node, targs):
        return self.math("Math.Max", xs, node)

    def f_fmin(self, xs, node, targs):
        return self.math("Math.Min", xs, node)

    def f_round(self, xs, node, targs):
        return X(f"Math.Round({self.conv(xs[0], DOUBLE)}, MidpointRounding.AwayFromZero)", DOUBLE)

    def f_lround(self, xs, node, targs):
        return X(self.conv(self.f_round(xs, node, targs), Ty("long")), Ty("long"))

    def f_llround(self, xs, node, targs):
        return X(self.conv(self.f_round(xs, node, targs), LLONG), LLONG)

    def f_fmod(self, xs, node, targs):
        a, b = (X(self.conv(x, DOUBLE), DOUBLE) for x in xs)
        return X(f"{a.lvl(12)} % {b.lvl(13)}", DOUBLE, level=12)

    def f_isnan(self, xs, node, targs):
        return X(f"double.IsNaN({xs[0].code})", BOOL)

    def f_isinf(self, xs, node, targs):
        return X(f"double.IsInfinity({xs[0].code})", BOOL)

    def f_abs(self, xs, node, targs):
        x = self.plain_number(xs[0], node)
        ty = promoted(x.ty) if is_int(x.ty) else x.ty
        return X(f"Math.Abs({self.as_(x, ty).code})", ty)

    f_labs = f_llabs = f_abs

    def f_tolower(self, xs, node, targs):
        return X(f"Cpp.ToLower({self.conv(xs[0], INT)})", INT)

    def f_toupper(self, xs, node, targs):
        return X(f"Cpp.ToUpper({self.conv(xs[0], INT)})", INT)

    def pick_one(self, xs, op, node, targs):
        """max and min: the first of equals."""
        ty = targs[0] if targs else None
        if len(xs) == 1 and xs[0].is_list:
            items = self.xs(xs[0].node.items)
            ty = ty or (STRING if items[0].ty == CSTR else plain(items[0].ty))
            vec = f"Vec<{self.cs(ty)}>.Of({', '.join(self.init(i, ty, node) for i in items)})"
            better = self.two(ty, lambda a, b, at: self.cond(self.binary(op, a, b, at)), node)
            return X(f"Cpp.Best({vec}, {better})", ty)
        a, b = xs[:2]
        if len(xs) == 3:
            better, _ = self.callback(xs[2], [Ty("ref", (Ty(a.ty.name, a.ty.args, True),))] * 2, BOOL, node)
            args = "a, b" if op == ">" else "b, a"
            cs = self.cs(a.ty)
            return X(f"Cpp.With<{cs}, {cs}, Less<{cs}>, {cs}>({a.code}, {b.code}, {better}, (a, b, less) => less({args}) ? b : a)", plain(a.ty), lv=a.lv and b.lv, const=True)
        ty = ty or (STRING if is_text(a.ty) else plain(a.ty))
        if is_int(ty) and self.cs(ty) != "bool":
            return X(f"Math.{'Max' if op == '>' else 'Min'}({self.as_(a, ty).code}, {self.as_(b, ty).code})", ty)
        if same(a.ty, ty) and same(b.ty, ty) and simple(a.code) and simple(b.code):
            return X(f"{self.cond(self.binary(op, b, a, node))} ? {b.code} : {a.code}", ty, level=2, lv=a.lv and b.lv and is_object(ty), const=True)
        inner = self.cond(self.binary(op, X("b", ty, lv=True), X("a", ty, lv=True), node))
        lv = is_object(ty) and a.lv and b.lv
        codes = (a.code, b.code) if lv else (self.init(a, ty, node), self.init(b, ty, node))
        return X(f"Cpp.With({codes[0]}, {codes[1]}, (a, b) => {inner} ? b : a)", ty, lv=lv, const=True)

    def f_max(self, xs, node, targs):
        return self.pick_one(xs, ">", node, targs)

    def f_min(self, xs, node, targs):
        return self.pick_one(xs, "<", node, targs)

    def f_clamp(self, xs, node, targs):
        if len(xs) != 3 or not is_num(xs[0].ty):
            return None
        ty = targs[0] if targs else plain(xs[0].ty)
        a, b, c = (self.as_(x, ty).code for x in xs)
        return X(f"Math.Min(Math.Max({a}, {b}), {c})", ty)

    def f_gcd(self, xs, node, targs):
        ty = common(xs[0].ty, xs[1].ty)
        return X(f"({self.cs(ty)})Cpp.{'Gcd'}({self.as_(xs[0], LLONG).code}, {self.as_(xs[1], LLONG).code})", ty)

    def f_lcm(self, xs, node, targs):
        ty = common(xs[0].ty, xs[1].ty)
        return X(f"checked(({self.cs(ty)})Cpp.Lcm({self.as_(xs[0], LLONG).code}, {self.as_(xs[1], LLONG).code}))", ty)

    def f_to_string(self, xs, node, targs):
        x = self.plain_number(xs[0], node)
        if x.ty.name == "float":
            x = X(f"(double){x.lvl(13)}", DOUBLE)
        return X(f"Cpp.Text({self.as_(x, promoted(x.ty)).code if is_int(x.ty) else x.code})", STRING)

    def parse_number(self, what, ty, xs, node):
        if len(xs) > 1 and xs[1].ty != NULL:
            reject(node, f"{what} with a position is not supported")
        radix = f", {self.conv(xs[2], INT)}" if len(xs) > 2 else ""
        if ty in FLOATS or ty == "double":
            return X(f"Str.ToDouble({xs[0].code}, {quote(what)})", DOUBLE)
        t = Ty(ty)
        if ty.startswith("u"):
            return X(self.conv(X(f"Str.ToULong({xs[0].code}, {quote(what)}{radix})", SIZE), t), t)
        cs = self.cs(t)
        code = f"Str.ToLong({xs[0].code}, {quote(what)}, {cs}.MinValue, {cs}.MaxValue{radix})"
        return X(code if cs == "long" else f"({cs}){code}", t)

    def f_stoi(self, xs, node, targs):
        return self.parse_number("stoi", "int", xs, node)

    def f_stol(self, xs, node, targs):
        return self.parse_number("stol", "long", xs, node)

    def f_stoll(self, xs, node, targs):
        return self.parse_number("stoll", "llong", xs, node)

    def f_stoull(self, xs, node, targs):
        return self.parse_number("stoull", "ullong", xs, node)

    def f_stod(self, xs, node, targs):
        return self.parse_number("stod", "double", xs, node)

    def f_getline(self, xs, node, targs):
        if not xs[1].lv or xs[1].ty != STRING:
            return None
        return X(f"{xs[0].p}.Line(ref {xs[1].code}{', ' + self.conv(xs[2], INT) if len(xs) > 2 else ''})", xs[0].ty, lv=True)

    def f_setw(self, xs, node, targs):
        return X(f"Width({self.conv(xs[0], INT)})", Ty("manip"))

    def f_setprecision(self, xs, node, targs):
        return X(f"Precision({self.conv(xs[0], INT)})", Ty("manip"))

    def f_setfill(self, xs, node, targs):
        return X(f"Fill({xs[0].code})", Ty("manip"))

    def f_make_pair(self, xs, node, targs):
        ty = Ty("pair", tuple(STRING if x.ty == CSTR and False else plain(self.decay(x).ty) for x in xs))
        return X(self.construct_std(ty, xs, node), ty)

    def f_make_tuple(self, xs, node, targs):
        if len(xs) not in (2, 3, 4):
            return None
        ty = Ty("pair" if len(xs) == 2 else "tuple", tuple(plain(x.ty) for x in xs))
        return X(self.construct_std(ty, xs, node), ty)

    def f_make_unique(self, xs, node, targs, kind="unique_ptr"):
        ty = targs[0]
        if ty.name == "carray":
            if by_reference(ty.args[0]) or kind != "unique_ptr":
                return None
            return X(f"{self.filled(ty.args[0], self.as_(xs[0], SIZE).code, node)}.Begin", Ty(kind, (ty.args[0],)))
        if kind == "shared_ptr" and self.effect(ty):
            reject(node, "shared_ptr to a class whose destructor does something is not supported")
        self.owner = True
        made = self.construct(ty, xs, node)
        return X(made.code if by_reference(ty) else f"It<{self.cs(ty)}>.Box({made.code})", Ty(kind, (ty,)))

    def f_make_shared(self, xs, node, targs):
        return self.f_make_unique(xs, node, targs, "shared_ptr")

    def f_static_pointer_cast(self, xs, node, targs):
        return X(f"({self.cs(targs[0])}){xs[0].lvl(13)}", Ty("shared_ptr", (targs[0],)))

    def f_dynamic_pointer_cast(self, xs, node, targs):
        return X(f"{xs[0].lvl(9)} as {self.cs(targs[0])}", Ty("shared_ptr", (targs[0],)), level=9)

    def f_move(self, xs, node, targs):
        return xs[0].replace(moved=xs[0].lv) if len(xs) == 1 else None

    def f_forward(self, xs, node, targs):
        if targs and targs[0].name == "ref":
            return xs[0]
        reject(node, "std::forward is not supported")

    def f_exchange(self, xs, node, targs):
        x = xs[0]
        if is_object(x.ty) or not x.lv:
            return None
        return X(f"Cpp.Exchange(ref {x.code}, {self.init(xs[1], x.ty, node)})", plain(x.ty))

    def f_swap(self, xs, node, targs):
        a, b = xs
        if a.place and b.place:
            if a.place[0].code != b.place[0].code:
                return None
            return X(f"Str.Swap(ref {a.place[0].code}, {a.place[1]}, {b.place[1]})", VOID)
        if is_object(a.ty):
            self.movable(a.ty)
            return X(f"Cpp.SwapValues({a.code}, {b.code})", VOID)
        return X(f"Cpp.Swap(ref {a.code}, ref {b.code})", VOID)

    def movable(self, ty):
        if ty.name == "class":
            self.want(ty.args[0], "Assign")
            self.want(ty.args[0], "Shallow")

    def f_get(self, xs, node, targs):
        parts = self.parts(xs[0], node)
        if not isinstance(targs[0], int) or targs[0] >= len(parts):
            return None
        return parts[targs[0]]

    def f_begin(self, xs, node, targs):
        x = xs[0]
        return self.method(x, "begin", [], node)

    def f_end(self, xs, node, targs):
        return self.method(xs[0], "end", [], node)

    f_cbegin, f_cend = f_begin, f_end

    def f_size(self, xs, node, targs):
        return self.method(xs[0], "size", [], node)

    def f_distance(self, xs, node, targs):
        if xs[0].ty.name == "titer":
            return X(f"(long)Cpp.Range({xs[0].code}, {xs[1].code}, x => x).Size", LLONG) if not xs[0].ty.args[2] else None
        return self.binary("-", xs[1], xs[0], node)

    def f_next(self, xs, node, targs, sign="+"):
        x = xs[0]
        n = xs[1] if len(xs) > 1 else self.lit(1, INT)
        if x.ty.name == "titer":
            return X(f"Cpp.Step({x.code}, {sign if sign == '-' else ''}{self.conv(n, LLONG)})", x.ty) if not x.ty.args[2] else None
        return self.binary(sign, x, n, node)

    def f_prev(self, xs, node, targs):
        return self.f_next(xs, node, targs, "-")

    def f_advance(self, xs, node, targs):
        x = xs[0]
        moved = self.f_next(xs, node, targs)
        return X(f"{x.code} = {moved.code}", VOID, level=1)

    def f_back_inserter(self, xs, node, targs):
        if xs[0].ty.name not in ("vector", "deque"):
            return None
        return X(xs[0].code, Ty("inserter", (plain(xs[0].ty.args[0]),)))

    def f_exit(self, xs, node, targs):
        return X(f"Cpp.Exit({self.conv(xs[0], INT)})", VOID)

    def f_strlen(self, xs, node, targs):
        return X(f"(ulong){xs[0].p}.Length", SIZE, level=13)

    def f_strcmp(self, xs, node, targs):
        return X(f"Str.Compare({xs[0].code}, {xs[1].code})", INT)

    def f_printf(self, xs, node, targs):
        codes = []
        for x in xs[1:]:
            if x.ty.name == "enum":
                x = self.as_(x, x.ty.args[0].base)
            if not (is_num(x.ty) or x.ty == CSTR):
                reject(node, f"printf of a {self.say(x.ty)} is not supported")
            codes.append(self.as_(x, promoted(x.ty)).code if is_int(x.ty) else x.code)
        if xs[0].node is None or xs[0].node.kind != "str" or "%n" in xs[0].node.value or "%p" in xs[0].node.value:
            reject(node, "printf needs a literal format without %n or %p")
        return X(f"Cpp.Printf({', '.join([xs[0].code, *codes])})", INT)

    def f_puts(self, xs, node, targs):
        return X(f"Cpp.Printf(\"%s\\n\", {xs[0].code})", INT)

    def f_putchar(self, xs, node, targs):
        return X(f"Cpp.Printf(\"%c\", {self.conv(xs[0], INT)})", INT)

    # -- algorithms ------------------------------------------------------------------------------------------------

    def algorithm(self, name, xs, node):
        a, b = xs[0], xs[1]
        if name == "fill_n" or a.ty.name == b.ty.name == "titer" and a.ty.args[2]:
            reject(node, f"std::{name} is not supported here")
        run = getattr(self, "a_" + name)
        if name == "next_permutation" and a.ty.name == "citer" and len(xs) == 2 and a.obj.lv and a.code == "0UL" and b.code == f"(ulong){a.obj.p}.Length":
            return X(f"Str.NextPermutation(ref {a.obj.code})", BOOL)
        if a.ty.name in ("citer", "titer"):   # work on a copy, and put a changed string back
            elem = CHAR if a.ty.name == "citer" else a.ty.args[0]
            whole = a.ty.name == "citer" and a.code == "0UL" and b.code == f"(ulong){a.obj.p}.Length"
            if a.ty.name == "citer" and not whole:
                reject(node, f"std::{name} on part of a string is not supported")
            copy = f"Str.Bytes({a.obj.code})" if whole else f"Cpp.Range({a.code}, {b.code}, x => x)"
            it = Ty("iter", (elem,))
            if name == "transform" and whole and xs[2].ty.name == "citer":
                if xs[2].obj.code != a.obj.code or xs[2].code != "0UL":
                    reject(node, "transform into another string is not supported")
                xs[2] = X("r.Begin", it)
                back = True
            else:
                back = name != "transform"
            out = run(X("r.Begin", it), X("r.End", it), elem, xs[2:], node)
            changes = name in ("sort", "stable_sort", "reverse", "transform", "fill", "for_each", "next_permutation", "rotate") and whole and back
            if out.ty.name in ("iter", "ptr") and name != "transform":
                reject(node, f"the place std::{name} finds in this container is not supported")
            if changes:
                if a.obj.const:
                    changes = False
                elif not a.obj.lv:
                    reject(node, "changing a temporary string")
            if changes:
                if out.ty == BOOL:
                    reject(node, f"std::{name} on a string is not supported")
                call = out.code
                return X(f"{a.obj.code} = Str.Change({a.obj.code}, r => {call})", VOID, level=1)
            if out.ty == VOID:
                return X(f"Cpp.Do({copy}, r => {out.code})", VOID)
            return X(f"Cpp.With({copy}, r => {out.code})", out.ty)
        a, b = self.decay(a), self.decay(b)
        return run(a, b, plain(a.ty.args[0]), xs[2:], node)

    def const_ref(self, elem):
        return Ty("ref", (Ty(elem.name, elem.args, True),))

    def ordering_of(self, elem, rest, node):
        return self.callback(rest[0], [self.const_ref(elem)] * 2, BOOL, node)[0] if rest else self.less_fn(elem, node)

    def keep(self, a, b, elem, code):
        """Objects stay in their places when a range is rearranged: a reference to a place sees the new value."""
        if not is_object(elem):
            return X(code, VOID)
        self.movable(elem)
        return X(f"Cpp.Keep({a.code}, {b.code}, () => {code})", VOID)

    def a_sort(self, a, b, elem, rest, node, word="Sort"):
        return self.keep(a, b, elem, f"Cpp.{word}({a.code}, {b.code}, {self.ordering_of(elem, rest, node)})")

    def a_stable_sort(self, a, b, elem, rest, node):
        return self.a_sort(a, b, elem, rest, node, "StableSort")

    def a_reverse(self, a, b, elem, rest, node):
        return self.keep(a, b, elem, f"Cpp.Reverse({a.code}, {b.code})")

    def a_rotate(self, a, b, elem, rest, node):
        return self.keep(a, rest[0], elem, f"Cpp.Rotate({a.code}, {b.code}, {rest[0].code})")

    def a_next_permutation(self, a, b, elem, rest, node):
        if is_object(elem):
            return reject(node, "next_permutation of objects is not supported")
        return X(f"Cpp.NextPermutation({a.code}, {b.code}, {self.ordering_of(elem, rest, node)})", BOOL)

    def test(self, elem, rest, node, value):
        """A condition on an element: a function, or equality with a value."""
        if value:
            x = rest[0]
            code = self.cond(self.binary("==", X("x", elem, lv=True, const=True), x, node))
            return f"x => {code}"
        return self.callback(rest[0], [self.const_ref(elem)], BOOL, node)[0]

    def a_find(self, a, b, elem, rest, node, value=True):
        return X(f"Cpp.FindIf({a.code}, {b.code}, {self.test(elem, rest, node, value)})", a.ty)

    def a_find_if(self, a, b, elem, rest, node):
        return self.a_find(a, b, elem, rest, node, False)

    def a_find_if_not(self, a, b, elem, rest, node):
        return X(f"Cpp.FindIf({a.code}, {b.code}, Cpp.Not<{self.cs(elem)}>({self.test(elem, rest, node, False)}))", a.ty)

    def a_count(self, a, b, elem, rest, node, value=True):
        return X(f"Cpp.CountIf({a.code}, {b.code}, {self.test(elem, rest, node, value)})", LLONG)

    def a_count_if(self, a, b, elem, rest, node):
        return self.a_count(a, b, elem, rest, node, False)

    def a_any_of(self, a, b, elem, rest, node):
        return X(f"Cpp.FindIf({a.code}, {b.code}, {self.test(elem, rest, node, False)}) != {b.lvl(9)}", BOOL, level=8)

    def a_none_of(self, a, b, elem, rest, node):
        return X(f"Cpp.FindIf({a.code}, {b.code}, {self.test(elem, rest, node, False)}) == {b.lvl(9)}", BOOL, level=8)

    def a_all_of(self, a, b, elem, rest, node):
        return X(f"{self.a_find_if_not(a, b, elem, rest, node).code} == {b.lvl(9)}", BOOL, level=8)

    def a_remove(self, a, b, elem, rest, node, value=True):
        if is_object(elem) and value and rest[0].lv:
            reject(node, "std::remove of an object that may be in the range is not supported")
        self.movable(elem)
        return X(f"Cpp.RemoveIf({a.code}, {b.code}, {self.test(elem, rest, node, value)})", a.ty)

    def a_remove_if(self, a, b, elem, rest, node):
        return self.a_remove(a, b, elem, rest, node, False)

    def a_unique(self, a, b, elem, rest, node):
        same_code = self.callback(rest[0], [self.const_ref(elem)] * 2, BOOL, node)[0] if rest else self.two(elem, self.eq_code, node)
        return X(f"Cpp.Unique({a.code}, {b.code}, {same_code})", a.ty)

    def a_accumulate(self, a, b, elem, rest, node):
        ty = STRING if rest[0].ty == CSTR else plain(rest[0].ty)
        start = self.init(rest[0], ty, node)
        cs = self.cs(ty)
        if len(rest) > 1:
            step, _ = self.callback(rest[1], [ty, self.const_ref(elem)], ty, node)
        else:
            total = self.binary("+", X("sum", ty, lv=True), X("x", elem, lv=True, const=True), node)
            step = f"(sum, x) => {self.init(total, ty, node)}"
        return X(f"Cpp.Fold<{self.cs(elem)}, {cs}>({a.code}, {b.code}, {start}, {step})", ty)

    def a_inner_product(self, a, b, elem, rest, node):
        if len(rest) != 2 or is_object(elem):
            return reject(node, "this form of inner_product is not supported")
        ty = plain(rest[1].ty)
        other = plain(rest[0].ty.args[0])
        product = self.binary("*", X("x", elem), X("y", other), node)
        total = self.binary("+", X("sum", ty), product, node)
        return X(f"Cpp.Fold2<{self.cs(elem)}, {self.cs(other)}, {self.cs(ty)}>({a.code}, {b.code}, {rest[0].code}, {self.init(rest[1], ty, node)}, (sum, x, y) => {self.init(total, ty, node)})", ty)

    def best(self, a, b, elem, rest, node, bigger):
        if rest:
            less = self.callback(rest[0], [self.const_ref(elem)] * 2, BOOL, node)[0]
            return X(f"Cpp.BestBy({a.code}, {b.code}, {less}, {'true' if bigger else 'false'})", a.ty)
        better = self.two(elem, lambda x, y, at: self.cond(self.binary(">" if bigger else "<", x, y, at) if not is_object(elem) else
                                                           self.binary("<", y, x, at) if bigger else self.binary("<", x, y, at)), node)
        return X(f"Cpp.Best({a.code}, {b.code}, {better})", a.ty)

    def a_max_element(self, a, b, elem, rest, node):
        return self.best(a, b, elem, rest, node, True)

    def a_min_element(self, a, b, elem, rest, node):
        return self.best(a, b, elem, rest, node, False)

    def a_for_each(self, a, b, elem, rest, node):
        code, _ = self.callback(rest[0], [Ty("ref", (elem,))], VOID, node)
        return X(f"Cpp.ForEach({a.code}, {b.code}, {code})", VOID) if not is_object(elem) else X(f"Cpp.ForEachObject({a.code}, {b.code}, {code})", VOID)

    def a_transform(self, a, b, elem, rest, node):
        if len(rest) != 2:
            reject(node, "transform of two ranges is not supported")
        out, f = rest
        if out.ty.name not in ("inserter", "iter", "ptr"):
            reject(node, "unsupported place for the results of transform")
        to = plain(out.ty.args[0])
        code, _ = self.callback(f, [self.const_ref(elem)], to, node)
        if out.ty.name == "inserter":
            return X(f"Cpp.TransformTo({a.code}, {b.code}, {out.code}, {code})", VOID)
        if is_object(to):
            reject(node, "transform over existing objects is not supported")
        return X(f"Cpp.Transform({a.code}, {b.code}, {out.code}, {code})", out.ty)

    def a_copy(self, a, b, elem, rest, node, test=None):
        out = rest[0]
        each = f"x => {self.init(X('x', elem, lv=True, const=True), plain(out.ty.args[0]), node)}" if out.ty.name in ("inserter", "iter", "ptr") else reject(node, "unsupported place for the copy")
        if out.ty.name == "inserter":
            return X(f"Cpp.CopyTo({a.code}, {b.code}, {out.code}, {test + ', ' if test else ''}{each})", VOID)
        if is_object(elem) or test or not same(elem, out.ty.args[0]):
            reject(node, "this form of copy is not supported")
        return X(f"Cpp.Copy({a.code}, {b.code}, {out.code}, {each})", out.ty)

    def a_copy_if(self, a, b, elem, rest, node):
        return self.a_copy(a, b, elem, rest, node, self.test(elem, rest[1:], node, False))

    def a_fill(self, a, b, elem, rest, node):
        if is_object(elem):
            reject(node, "fill with objects is not supported")
        return X(f"Cpp.Fill({a.code}, {b.code}, () => {self.init(rest[0], elem, node)})", VOID)

    def a_iota(self, a, b, elem, rest, node):
        ty = plain(rest[0].ty)
        nxt = self.conv(self.arithmetic("+", X("x", ty), self.lit(1, INT), node), ty)
        value = self.conv(X("x", ty), elem)
        return X(f"Cpp.Iota<{self.cs(elem)}, {self.cs(ty)}>({a.code}, {b.code}, {rest[0].code}, x => {value}, x => {nxt})", VOID)

    def a_lower_bound(self, a, b, elem, rest, node):
        if len(rest) > 1:
            before = self.compare_with(rest[1], elem, rest[0], node, False)
        else:
            before = f"x => {self.cond(self.binary('<', X('x', elem, lv=True, const=True), rest[0], node))}"
        return X(f"Cpp.LowerBound({a.code}, {b.code}, {before})", a.ty)

    def compare_with(self, f, elem, value, node, flipped):
        pair = [X("x", elem, lv=True, const=True), value.replace(moved=False)]
        if f.ty.name == "lambda":
            tys = [self.const_ref(elem), self.const_ref(value.ty)]
            ty = self.lambda_type(f) or self.emit_lambda(f, Ty("fn", (BOOL, *(tys[::-1] if flipped else tys))))[1]
            f = X(f"({self.emit_lambda(f, ty)[0]})", ty)
        call = self.cond(self.call_value(f, pair[::-1] if flipped else pair, node))
        return f"x => !({call})" if flipped else f"x => {call}"

    def a_upper_bound(self, a, b, elem, rest, node):
        if len(rest) > 1:
            before = self.compare_with(rest[1], elem, rest[0], node, True)
        else:
            before = f"x => !({self.cond(self.binary('<', rest[0], X('x', elem, lv=True, const=True), node))})"
        return X(f"Cpp.LowerBound({a.code}, {b.code}, {before})", a.ty)

    def a_binary_search(self, a, b, elem, rest, node):
        if len(rest) > 1:
            reject(node, "binary_search with a comparison is not supported")
        value = self.init(rest[0], elem, node)
        return X(f"Cpp.BinarySearch({a.code}, {b.code}, {value}, {self.less_fn(elem, node)})", BOOL)

    def a_equal(self, a, b, elem, rest, node):
        if len(rest) != 1 or not same(rest[0].ty, a.ty):
            reject(node, "this form of equal is not supported")
        return X(f"Cpp.Equal({a.code}, {b.code}, {rest[0].code}, {self.two(elem, self.eq_code, node)})", BOOL)

    def a_partial_sum(self, a, b, elem, rest, node):
        if len(rest) != 1 or is_object(elem) or rest[0].ty.name not in ("iter", "ptr"):
            reject(node, "this form of partial_sum is not supported")
        total = self.init(self.binary("+", X("sum", elem), X("x", elem), node), elem, node)
        return X(f"Cpp.PartialSum({a.code}, {b.code}, {rest[0].code}, (sum, x) => {total})", VOID)


assert ERRORS and N   # shared with the other parts
