"""The everyday library of Rust, once the types are known.

A call that the parser could not settle (``v.iter().rev().take(2)``, ``map.remove(&k)``, ``text.split_once('=')``) becomes a call of a small
function made for its types. The function is written in Rust with what the rest of the engine already translates: loops, indexes and
records. So each target gets the same meaning, and there is one place that says what a method does.

A chain of iterators becomes one loop. What its closures use from outside is passed in. The chain is worked out where it stands; Rust does
the same work later or not at all, which only a closure that changes something could show, and such a closure is refused.
"""
from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir import rust_words as W
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.library import GRID_KINDS
from universal_migrator.uir.rust_compare import _Maker, _Unknown
from universal_migrator.uir.rust_demand import open_tuple, settle_demands
from universal_migrator.uir.source_rules import _plain
from universal_migrator.uir.steps import _inner

_FAIL = "source uses constructs this engine does not model: "
SORTED = "sorted"   # the name in the type of a BTreeMap and a BTreeSet, as long as the keys are being put in order
SET = -9   # ``bits`` of the type of a map that stands for a set, which no comparison of types sees
HEAP = -11   # ``bits`` of the list that a BinaryHeap is
_USIZE = N.T_U64
_NO_STEP = {"iter", "into_iter", "copied", "cloned", "by_ref", "into_boxed_slice", "as_slice"}

# (kind, method, arguments): the function. T is what a list holds, K and V what a map does. NAME is its name.
_LIST = {
    ("truncate", 1): "fn NAME(v: &mut Vec<T>, n: usize) { while v.len() > n { v.pop(); } }",
    ("swap", 2): "fn NAME(v: &mut Vec<T>, i: usize, j: usize) { let a: T = v[i].clone(); let b: T = v[j].clone(); v[i] = b; v[j] = a; }",
    ("swap_remove", 1): "fn NAME(v: &mut Vec<T>, i: usize) -> T { let last: usize = v.len() - 1; let a: T = v[i].clone(); let b: T = v[last].clone(); v[i] = b; v.pop(); return a; }",
    ("dedup", 0): "fn NAME(v: &mut Vec<T>) { let mut kept: Vec<T> = Vec::new(); let mut i: usize = 0; while i < v.len() { if i == 0 || v[i] != v[i - 1] { kept.push(v[i].clone()); } i += 1; } "
                  "v.clear(); i = 0; while i < kept.len() { v.push(kept[i].clone()); i += 1; } }",
    ("extend", 1): "fn NAME(v: &mut Vec<T>, w: &Vec<T>) { let n: usize = w.len(); let mut i: usize = 0; while i < n { v.push(w[i].clone()); i += 1; } }",
    ("append", 1): "fn NAME(v: &mut Vec<T>, w: &mut Vec<T>) { let n: usize = w.len(); let mut i: usize = 0; while i < n { v.push(w[i].clone()); i += 1; } w.clear(); }",
    ("split_off", 1): "fn NAME(v: &mut Vec<T>, at: usize) -> Vec<T> { if at > v.len() { panic!(\"`at` split index is out of bounds\"); } let mut w: Vec<T> = Vec::new(); let mut i: usize = at; "
                      "while i < v.len() { w.push(v[i].clone()); i += 1; } while v.len() > at { v.pop(); } return w; }",
    ("resize", 2): "fn NAME(v: &mut Vec<T>, n: usize, x: T) { while v.len() > n { v.pop(); } while v.len() < n { v.push(x.clone()); } }",
    ("fill", 1): "fn NAME(v: &mut Vec<T>, x: T) { let mut i: usize = 0; while i < v.len() { v[i] = x.clone(); i += 1; } }",
    ("rotate_left", 1): "fn NAME(v: &mut Vec<T>, k: usize) { let n: usize = v.len(); if k > n { panic!(\"assertion failed: mid <= self.len()\"); } let mut w: Vec<T> = Vec::new(); let mut i: usize = 0; "
                        "while i < n { w.push(v[(i + k) % n].clone()); i += 1; } i = 0; while i < n { v[i] = w[i].clone(); i += 1; } }",
    ("rotate_right", 1): "fn NAME(v: &mut Vec<T>, k: usize) { let n: usize = v.len(); if k > n { panic!(\"assertion failed: k <= self.len()\"); } let mut w: Vec<T> = Vec::new(); let mut i: usize = 0; "
                         "while i < n { w.push(v[(i + n - k) % n].clone()); i += 1; } i = 0; while i < n { v[i] = w[i].clone(); i += 1; } }",
    ("first", 0): "fn NAME(v: &Vec<T>) -> Option<T> { if v.len() == 0 { return None; } return Some(v[0].clone()); }",
    ("last", 0): "fn NAME(v: &Vec<T>) -> Option<T> { if v.len() == 0 { return None; } return Some(v[v.len() - 1].clone()); }",
    ("get", 1): "fn NAME(v: &Vec<T>, i: usize) -> Option<T> { if i >= v.len() { return None; } return Some(v[i].clone()); }",
    ("pop", 0): "fn NAME(v: &mut Vec<T>) -> Option<T> { if v.len() == 0 { return None; } let x: T = v[v.len() - 1].clone(); v.pop(); return Some(x); }",
    ("windows", 1): "fn NAME(v: &Vec<T>, n: usize) -> Vec<Vec<T>> { if n == 0 { panic!(\"window size must be non-zero\"); } let mut out: Vec<Vec<T>> = Vec::new(); let mut i: usize = 0; "
                    "while i + n <= v.len() { let mut w: Vec<T> = Vec::new(); let mut j: usize = 0; while j < n { w.push(v[i + j].clone()); j += 1; } out.push(w); i += 1; } return out; }",
    ("chunks", 1): "fn NAME(v: &Vec<T>, n: usize) -> Vec<Vec<T>> { if n == 0 { panic!(\"chunk size must be non-zero\"); } let mut out: Vec<Vec<T>> = Vec::new(); let mut i: usize = 0; "
                   "while i < v.len() { let mut w: Vec<T> = Vec::new(); let mut j: usize = 0; while j < n && i + j < v.len() { w.push(v[i + j].clone()); j += 1; } out.push(w); i += n; } return out; }",
    ("starts_with", 1): "fn NAME(v: &Vec<T>, w: &Vec<T>) -> bool { if w.len() > v.len() { return false; } let mut i: usize = 0; while i < w.len() { if v[i] != w[i] { return false; } i += 1; } return true; }",
    ("reversed", 0): "fn NAME(v: &Vec<T>) -> Vec<T> { let mut out: Vec<T> = Vec::new(); let mut i: usize = v.len(); while i > 0 { i -= 1; out.push(v[i].clone()); } return out; }",
    ("joined to", 1): "fn NAME(v: &Vec<T>, w: &Vec<T>) -> Vec<T> { let mut out: Vec<T> = Vec::new(); let mut i: usize = 0; while i < v.len() { out.push(v[i].clone()); i += 1; } "
                      "i = 0; while i < w.len() { out.push(w[i].clone()); i += 1; } return out; }",
    ("concat", 0): "fn NAME(v: &Vec<T>) -> T { let mut out: T = Vec::new(); let mut i: usize = 0; while i < v.len() { let mut j: usize = 0; while j < v[i].len() { out.push(v[i][j].clone()); j += 1; } i += 1; } return out; }",
}
_LIST["extend_from_slice", 1] = _LIST["extend", 1]
_DEQUE = {
    ("pop_front", 0): "fn NAME(v: &mut Vec<T>) -> Option<T> { if v.len() == 0 { return None; } let x: T = v.remove(0); return Some(x); }",
    ("pop_back", 0): _LIST["pop", 0], ("front", 0): _LIST["first", 0], ("back", 0): _LIST["last", 0],
}
_TEXTS = {("concat", 0): 'fn NAME(v: &Vec<String>) -> String { let mut out: String = String::new(); let mut i: usize = 0; while i < v.len() { out.push_str(&v[i]); i += 1; } return out; }'}
_STR = {
    ("chars", 0): "fn NAME(s: &str) -> Vec<char> { let mut out: Vec<char> = Vec::new(); for c in s.chars() { out.push(c); } return out; }",
    ("char_indices", 0): "fn NAME(s: &str) -> Vec<(usize, char)> { let mut out: Vec<(usize, char)> = Vec::new(); let mut at: usize = 0; for c in s.chars() { out.push((at, c)); "
                         "let k: i64 = c as i64; if k < 128 { at += 1; } else if k < 2048 { at += 2; } else if k < 65536 { at += 3; } else { at += 4; } } return out; }",
    ("lines", 0): "fn NAME(s: &str) -> Vec<String> { let mut out: Vec<String> = Vec::new(); let mut line: String = String::new(); let mut held: bool = false; let mut any: bool = false; for c in s.chars() { "
                  "if c == '\\n' { out.push(line); line = String::new(); held = false; any = false; } else { if held { line.push('\\r'); held = false; } any = true; if c == '\\r' { held = true; } else { line.push(c); } } } "
                  "if held { line.push('\\r'); } if any { out.push(line); } return out; }",
    ("bytes", 0): "fn NAME(s: &str) -> Vec<u8> { return s.as_bytes().to_vec(); }",
    ("find", 1): "fn NAME(s: &str, p: &str) -> Option<usize> { let a: Vec<u8> = s.as_bytes().to_vec(); let b: Vec<u8> = p.as_bytes().to_vec(); let mut i: usize = 0; while i + b.len() <= a.len() { "
                 "let mut j: usize = 0; while j < b.len() && a[i + j] == b[j] { j += 1; } if j == b.len() { return Some(i); } i += 1; } return None; }",
    ("rfind", 1): "fn NAME(s: &str, p: &str) -> Option<usize> { let a: Vec<u8> = s.as_bytes().to_vec(); let b: Vec<u8> = p.as_bytes().to_vec(); if b.len() > a.len() { return None; } let mut i: usize = a.len() - b.len() + 1; "
                  "while i > 0 { i -= 1; let mut j: usize = 0; while j < b.len() && a[i + j] == b[j] { j += 1; } if j == b.len() { return Some(i); } } return None; }",
    ("strip_prefix", 1): "fn NAME(s: &str, p: &str) -> Option<String> { if !s.starts_with(p) { return None; } let from: usize = p.len(); return Some(s[from..].to_string()); }",
    ("strip_suffix", 1): "fn NAME(s: &str, p: &str) -> Option<String> { if !s.ends_with(p) { return None; } let to: usize = s.len() - p.len(); return Some(s[..to].to_string()); }",
    ("pop", 0): "fn NAME(s: &str) -> Option<char> { let mut last: char = ' '; if s.len() == 0 { return None; } for c in s.chars() { last = c; } return Some(last); }",
}
_SPACES = "(c == ' ' || (c >= '\\t' && c <= '\\r'))"
_STR["trim_start", 0] = ("fn NAME(s: &str) -> String { let mut out: String = String::new(); let mut on: bool = false; for c in s.chars() { if !on { if c as i64 > 127 { panic!(\"trim_start of a letter that is not in ASCII\"); } "
                         f"if !{_SPACES} {{ on = true; }} }} if on {{ out.push(c); }} }} return out; }}")
_STR["trim_end", 0] = ("fn NAME(s: &str) -> String { let mut out: String = String::new(); let mut held: String = String::new(); for c in s.chars() { "
                       f"if {_SPACES} {{ held.push(c); }} else {{ if c as i64 == 133 || c as i64 == 160 || (c as i64 >= 5760 && c as i64 <= 12288) {{ panic!(\"trim_end of a letter that is not in ASCII\"); }} "
                       "out.push_str(&held); held = String::new(); out.push(c); } } return out; }")
_STR["split_once", 1] = ("fn NAME(s: &str, p: &str) -> Option<(String, String)> { let at: Option<usize> = FIND(s, p); if !at.um_some { return None; } "
                         "let from: usize = at.um_value; let to: usize = from + p.len(); return Some((s[..from].to_string(), s[to..].to_string())); }")
_STR["rsplit_once", 1] = _STR["split_once", 1].replace("FIND", "RFIND")
_MAP = {
    ("get", 1): "fn NAME(m: &HashMap<K, V>, k: K) -> Option<V> { if m.contains_key(&k) { return Some(m[&k].clone()); } return None; }",
    ("remove", 1): "fn NAME(m: &mut HashMap<K, V>, k: K) -> Option<V> { if m.contains_key(&k) { let v: V = m[&k].clone(); m.remove(&k); return Some(v); } return None; }",
    ("insert", 2): "fn NAME(m: &mut HashMap<K, V>, k: K, v: V) -> Option<V> { if m.contains_key(&k) { let old: V = m[&k].clone(); m.insert(k, v); return Some(old); } m.insert(k, v); return None; }",
}
_SET = {
    ("insert", 1): "fn NAME(m: &mut HashMap<K, bool>, k: K) -> bool { if m.contains_key(&k) { return false; } m.insert(k, true); return true; }",
    ("remove", 1): "fn NAME(m: &mut HashMap<K, bool>, k: K) -> bool { if m.contains_key(&k) { m.remove(&k); return true; } return false; }",
    ("contains", 1): "fn NAME(m: &HashMap<K, bool>, k: K) -> bool { return m.contains_key(&k); }",
}
_OPTION = {
    ("is_some", 0): "fn NAME(o: &Option<T>) -> bool { return o.um_some; }",
    ("is_none", 0): "fn NAME(o: &Option<T>) -> bool { return !o.um_some; }",
    ("unwrap", 0): "fn NAME(o: Option<T>) -> T { if !o.um_some { panic!(\"called `Option::unwrap()` on a `None` value\"); } return o.um_value; }",
    ("expect", 1): "fn NAME(o: Option<T>, why: &str) -> T { if !o.um_some { panic!(\"{}\", why); } return o.um_value; }",
    ("unwrap_or", 1): "fn NAME(o: Option<T>, other: T) -> T { if o.um_some { return o.um_value; } return other; }",
    ("or", 1): "fn NAME(o: Option<T>, other: Option<T>) -> Option<T> { if o.um_some { return o; } return other; }",
}
_OF_ANY = {"in format", "from digit", "to_vec", "clone", "to_owned", "into_bytes", "to_uppercase", "to_lowercase", "collect", "first_key_value", "last_key_value", "pop_first", "pop_last", "first", "last", "range",
           "intersection", "union", "difference", "symmetric_difference", "is_subset", "is_superset", "is_disjoint", "partition_point", "drain", *(name for name, _ in W.LETTER)}
_MARKED = {"trim_matches", "trim_start_matches", "trim_end_matches", "splitn", "split", "contains", "find", "rfind", "replace", "starts_with", "ends_with", "strip_prefix", "strip_suffix", "split_once", "rsplit_once", "matches", "rsplit", "splitn"}
_OPERATORS = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}
_PLACES = {("last", 0), ("find", 1)}   # of a list and a text, and also the end of a chain
_CLOSURES = {"map", "filter", "filter_map", "flat_map", "take_while", "skip_while"}
_STAGES = _CLOSURES | {"rev", "enumerate", "skip", "take", "step_by", "flatten", "zip", "chain"} | _NO_STEP
_ENDS = {"collect": 0, "sum": 0, "product": 0, "count": 0, "min": 0, "max": 0, "last": 0, "next": 0, "nth": 1, "any": 1, "all": 1, "find": 1, "position": 1, "find_map": 1, "fold": 2,
         "max_by_key": 1, "min_by_key": 1, "max_by": 1, "min_by": 1, "partition": 1, "unzip": 0}
_STARTS = {"iter", "into_iter", "chars", "bytes", "char_indices", "lines", "keys", "values", "into_values", "into_keys", "split_whitespace", "split", "windows", "chunks", "drain"}


def _closure(e: Any) -> tuple[list, Any] | None:
    told = getattr(e, "closure", None)
    return (told[0], e.args[0]) if told is not None and getattr(e, "args", None) else None


def as_kind(e: Any, ty: N.UIRType) -> Any:
    """The same value where a ``ty`` is wanted: a number that is written down has no type of its own in Rust."""
    if ty.is_int and e.ty.is_int and e.ty.kind != ty.kind:
        sign = isinstance(e, N.Unary) and e.op == "-"
        number = e.operand if sign else e
        if isinstance(number, N.Lit) and isinstance(number.value, int):
            return N.Lit(ty, -number.value if sign else number.value)
        return N.Cast(e, ty)
    if ty.kind == "f64" and isinstance(e, N.Lit) and e.ty.is_int:
        return e
    if isinstance(e, N.ListLit) and ty.kind == "list" and ty.params and (e.ty != ty or not e.items):
        e.items, e.elem_ty, e.ty = [as_kind(i, ty.params[0]) for i in e.items], ty.params[0], ty
    return e


def _taken(e: Any) -> Any:
    """The helpers use ``pop`` only on a list that has an item, and not what it gives."""
    if isinstance(e, N.MethodCall) and e.method == "pop" and not e.args and e.receiver.ty.kind == "list":
        return N.Intrinsic("list_pop", [e.receiver], e.receiver.ty.params[0])
    if isinstance(e, N.MethodCall) and e.method == "remove" and len(e.args) == 1 and e.receiver.ty.kind == "dict":
        return N.Intrinsic("dict_del", [e.receiver, e.args[0]], N.T_VOID)
    return e


def letters_of(mod: N.UIRModule) -> None:
    """``for c in s.chars()`` stays as it is: settle_library makes a loop over the letters of it, once lengths in bytes are told from others."""
    for n in walk([mod.functions, mod.structs, mod.main_body]):
        if isinstance(n, N.ForEach) and isinstance(n.iterable, N.MethodCall) and n.iterable.method == "chars" and n.iterable.receiver.ty.kind == "str":
            n.iterable.of_loop, n.var_ty = True, N.T_LETTER


def _put_all(part: Any) -> bool:
    """Every ``m.insert(k, v);`` in here as ``m[k] = v``. Tells whether there was one."""
    found = False
    for owner in [part, *walk(part)]:
        lists = [owner] if isinstance(owner, list) else [v for v in vars(owner).values() if isinstance(v, list)] if hasattr(owner, "__dict__") else []
        for body in lists:
            for at, s in enumerate(body):
                if isinstance(s, N.ExprStmt) and (made := _put(s)) is not s:
                    body[at], found = made, True
    return found


def _put(e: Any) -> Any:
    """``m.insert(k, v);`` whose old value nobody asks for."""
    call = e.expr if isinstance(e, N.ExprStmt) else None
    if isinstance(call, N.MethodCall) and call.method == "insert" and len(call.args) == 2 and call.receiver.ty.kind == "dict" and _Late.clear(call.receiver.ty):
        key, value = (as_kind(a, t) for a, t in zip(call.args, call.receiver.ty.params, strict=True))
        return N.Assign(N.Index(call.receiver, key, call.receiver.ty.params[1]), value)
    return e


class _Late:
    def __init__(self, mod: N.UIRModule) -> None:
        self.mod = mod
        self.sure = False
        self.count = 0
        self.known: dict[tuple, str] = {}   # what a function was made for, and its name
        self.of_program: list[str] = []
        self.waiting: list[tuple[str, dict]] = []   # Rust to read, and what stands for each hole
        self.why = ""

    # types

    def start(self) -> None:
        self.types = _Maker(self.mod)
        self.closures: dict[str, Any] = {}
        self.holds: list = []
        self.gives: dict[tuple, N.UIRType] = {}   # what each function made of a generic one returns
        self.stubs: dict[str, str] = {}

    def text(self, ty: N.UIRType) -> str:
        """The type as Rust writes it."""
        if ty.kind == "struct" and ty.name.startswith("Option_"):
            return f"Option<{self.text(self.inner(ty))}>"
        if ty.kind == "struct" and ty.name.startswith("Tuple_") and ty.name in self.types.records:
            return "(" + "".join(self.text(f.ty) + ", " for f in self.types.records[ty.name].fields) + ")"
        if ty.kind == "dict" and len(ty.params) == 2:
            kind = "BTree" if ty.name == SORTED else "Hash"
            return f"{kind}Set<{self.text(ty.params[0])}>" if ty.bits == SET else f"{kind}Map<{self.text(ty.params[0])}, {self.text(ty.params[1])}>"
        if ty.kind == "list" and ty.params:
            return f"{'BinaryHeap' if ty.bits == HEAP else 'Vec'}<{self.text(ty.params[0])}>"
        if ty.kind == "struct" and ty.name in self.types.records:
            if ty.name not in self.stubs:
                self.stubs[ty.name] = ""
                self.stubs[ty.name] = f"struct {ty.name} {{ " + ", ".join(f"{f.name}: {self.text(f.ty)}" for f in self.types.records[ty.name].fields) + " }\n"
            return ty.name
        return self.types.text(ty)

    def inner(self, ty: N.UIRType) -> N.UIRType:
        return self.types.records[ty.name].fields[1].ty

    def record(self, name: str, fields: list, copies: bool) -> N.UIRType:
        if name not in self.types.records:
            made = N.UIRStruct(name=name, fields=fields)
            made.copies = copies
            self.mod.structs.append(made)
            self.types.records[name] = made
        return N.t_struct(name)

    def option(self, inner: N.UIRType) -> N.UIRType:
        return self.record(f"Option_{self.types.name(inner)}", [N.UIRField("um_some", N.T_BOOL), N.UIRField("um_value", inner)], self.copies(inner))

    def tuple(self, kinds: list) -> N.UIRType:
        return self.record("Tuple_" + "_".join(map(self.types.name, kinds)), [N.UIRField(f"um_{k}", ty) for k, ty in enumerate(kinds)], all(map(self.copies, kinds)))

    def copies(self, ty: N.UIRType) -> bool:
        return ty.kind not in ("str", "list", "dict", "bytes", "struct", "any") or (ty.kind == "struct" and getattr(self.types.records.get(ty.name), "copies", False))

    @staticmethod
    def clear(ty: N.UIRType | None) -> bool:
        return ty is not None and ty.kind not in ("any", "void", "tuple") and all(p.kind not in ("any", "void") and _Late.clear(p) for p in ty.params)

    def type_of(self, e: Any, names: dict[str, N.UIRType]) -> N.UIRType:
        """The type of what a closure gives, for parameters of these types."""
        from universal_migrator.uir.typecheck import TypeInferencer

        env = {n.name: n.ty for n in walk(e) if isinstance(n, N.Var) and n.ty != N.T_ANY} | names
        holder = [e]
        for _ in range(6):
            TypeInferencer(self.mod)._infer_expr(holder[0], env)
            self.lifted(holder)
            before = repr(holder[0])
            _rewrite(holder, self.settle_value)
            if repr(holder[0]) == before:
                break
        self.got = holder[0]
        return holder[0].ty

    # functions

    def call(self, key: tuple, text: str, args: list, ty: N.UIRType, holes: dict | None = None, name: str = "") -> N.Call:
        """A call of the function that this text is, made once for each key."""
        if key not in self.known or holes is not None:
            self.count += 1
            made = f"{name or '_um_rs_'}{self.count}"
            self.known[key] = made
            self.waiting.append((text.replace("NAME", made), holes or {}))
        return N.Call(self.known[key], args, ty)

    def flush(self) -> None:
        """Read the functions that wait, and put them into the module."""
        from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
        from universal_migrator.uir.frontends.rust_tuples import settle_tuples
        from universal_migrator.uir.typecheck import infer_types

        if not self.waiting and not self.of_program:
            return
        own, self.of_program = self.of_program, []
        for text in own:   # the program's own function, for these types: it goes the way of all the others
            read = parse_rust_to_uir("".join(self.stubs.values()) + text, names=set(self.types.records))
            for s in read.structs:
                if s.name not in self.types.records:
                    self.mod.structs.append(s)
                    self.types.records[s.name] = s
            self.mod.functions[:0] = read.functions
        waiting, self.waiting = self.waiting, []
        made = parse_rust_to_uir("".join(self.stubs.values()) + "".join(t for t, _ in waiting))
        for s in made.structs:
            if s.name in self.types.records:
                have = self.types.records[s.name]
                s.copies = getattr(have, "copies", False)
                have.methods += [m for m in s.methods if m.name not in {x.name for x in have.methods}]
            else:
                self.mod.structs.append(s)
                self.types.records[s.name] = s
        infer_types(made)
        settle_tuples(made)
        letters_of(made)
        infer_types(made)
        holes = {k: v for _, given in waiting for k, v in given.items()}
        for f in made.functions:
            _put_all(f.body)
            _rewrite(f.body, _taken)   # before the holes are filled: the program's own ``pop`` gives an Option
            _rewrite(f.body, lambda e: holes[e.name] if isinstance(e, N.Var) and e.name in holes else e)
        self.mod.functions[:0] = made.functions

    # values without a type of their own

    def want(self, e: Any, ty: N.UIRType) -> Any:
        """This value goes where a ``ty`` is asked for."""
        if e is None or not self.clear(ty) and ty.kind not in ("list", "dict"):
            return e
        if isinstance(e, N.TupleLit) and ty.kind == "struct" and ty.name.startswith("Tuple_") and len(self.types.records[ty.name].fields) == len(e.items):
            return N.NewStruct(ty.name, [self.want(i, f.ty) for i, f in zip(e.items, self.types.records[ty.name].fields, strict=True)])
        if ty.kind == "struct" and ty.name.startswith("Option_"):
            if isinstance(e, N.Call) and e.callee == "Some" and len(e.args) == 1:
                return N.NewStruct(ty.name, [N.Lit(N.T_BOOL, True), as_kind(self.want(e.args[0], self.inner(ty)), self.inner(ty))])
            if isinstance(e, N.Var) and e.name == "None":
                return N.NewStruct(ty.name, [N.Lit(N.T_BOOL, False), self.zero(self.inner(ty))])
        if isinstance(e, N.Call) and e.callee.split("::")[-1] == "Reverse" and len(e.args) == 1 and ty.name.startswith("Reverse_") and ty.name in self.types.records:
            inner = self.types.records[ty.name].fields[0].ty
            return N.NewStruct(ty.name, [as_kind(self.want(e.args[0], inner), inner)])
        if isinstance(e, N.Call) and e.callee.startswith("um_closure_") and self.clear(ty):
            made = next((f for f in self.mod.functions if f.name == e.callee), None)
            if made is not None and made.return_ty == N.T_ANY:
                made.return_ty, e.ty = ty, ty
                self.count += 1
        if isinstance(e, N.MethodCall) and e.method == "collect" and ty.kind == "list" and self.clear(ty) and isinstance(e.receiver, N.MethodCall) and e.receiver.method == "map":
            told = _closure(e.receiver.args[0]) if e.receiver.args else None
            if told is not None and isinstance(told[1], (N.MethodCall, N.Call)):   # .map(|row| row.iter().collect()).collect()
                e.receiver.args[0].args[0] = self.want(told[1], ty.params[0])
        if isinstance(e, N.MethodCall) and e.method in ("unwrap", "expect", "unwrap_or", "unwrap_or_default", "unwrap_or_else") and _parses(e.receiver):
            e.receiver = self.parse_as(e.receiver, ty)
        elif isinstance(e, N.MethodCall) and e.method == "ok" and _parses(e.receiver) and ty.name.startswith("Option_"):
            e.receiver = self.parse_as(e.receiver, self.inner(ty))
        if isinstance(e, N.Ternary):
            e.then_expr, e.else_expr = self.want(e.then_expr, ty), self.want(e.else_expr, ty)
        elif isinstance(e, N.ListLit) and ty.kind == "list" and ty.params and ty.params[0].kind != "any":
            e.items = [self.want(i, ty.params[0]) for i in e.items]
            e = as_kind(e, ty)
        elif isinstance(e, N.DictLit) and ty.kind == "dict" and self.clear(ty):
            e.pairs = [(as_kind(self.want(k, ty.params[0]), ty.params[0]), as_kind(self.want(v, ty.params[1]), ty.params[1])) for k, v in e.pairs]
            e.key_ty, e.val_ty, e.ty = *ty.params, ty
        elif isinstance(e, N.MethodCall):
            e.wanted = ty
            self.want_of_source(e, ty)
        return e

    def parse_as(self, e: N.MethodCall, ty: N.UIRType) -> Any:
        """``text.parse()`` where this type is asked for."""
        from universal_migrator.uir.rust_rules import _make_parse_fn

        if ty.kind not in ("i32", "i64", "u8", "u16", "u32", "u64", "bool", "f64") or ty.bits == N.T_LETTER.bits:
            return e
        _make_parse_fn(self.mod, ty.kind)
        self.types.records.update({s.name: s for s in self.mod.structs if s.name not in self.types.records})
        self.count += 1
        return N.Call(f"_um_rust_parse_{ty.kind}", [e.receiver], N.t_struct(f"Result_{ty.kind}_str"))

    def called(self, e: N.Call) -> Any:
        """``add(1)`` of ``let add = |x| x + k;``"""
        told = self.closures[e.callee]
        names, body = told.closure
        if len(names) != len(e.args) or not all(isinstance(n, str) for n in names) or body is None:
            return None
        kinds = {}
        for k, (n, a) in enumerate(zip(names, e.args, strict=True)):
            asked = getattr(told, "kinds", {}).get(n)
            if asked is not None:
                e.args[k] = a = as_kind(self.want(a, asked), asked)
            if not self.clear(a.ty) or (asked is None and not self.sure and open_tuple(a)):
                return None
            kinds[n] = asked or a.ty
        kinds.pop("_", None)
        gives = self.type_of(deepcopy(body), kinds)
        if not self.clear(gives):
            return None
        caught, made = self.caught(self.got, kinds), self.got
        if told.moves and any(isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var) and n.target.name in caught for n in walk([self.mod.functions, self.mod.structs, self.mod.main_body])):
            raise ValueError(f"{_FAIL}a closure that moves what is changed elsewhere")
        self.count += 1
        hole = f"um_hole_{self.count}"
        head = ", ".join(f"{n}: {self.text(t)}" for n, t in [*((n if n != "_" else f"um_idle{k}", (getattr(told, "kinds", {}).get(n) or a.ty)) for k, (n, a) in enumerate(zip(names, e.args, strict=True))), *caught.items()])
        return self.call(("closure", self.count), f"fn NAME({head}) -> {self.text(gives)} {{ return {hole}; }}\n", [*e.args, *(N.Var(n, t) for n, t in caught.items())], gives, {hole: made})

    def generic(self, e: N.Call) -> Any:
        """A call of ``fn f<T>(..)``: the function is made once for each of the types that it is called with."""
        from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir

        names, text, params, parts, functions = self.mod.generics[e.callee]
        if len(params) != len(e.args):
            raise ValueError(f"{_FAIL}{e.callee} without all its arguments")
        found: dict[str, N.UIRType] = {}

        def fit(asked: N.UIRType, ty: N.UIRType) -> None:
            if asked.kind == "struct" and asked.name in names:
                if found.setdefault(asked.name, ty) != ty:
                    raise ValueError(f"{_FAIL}{e.callee} with a {ty.name or ty.kind} and a {found[asked.name].name or found[asked.name].kind}")
            elif asked.name in parts and ty.name in self.types.records:   # a tuple or an Option
                inner = parts[asked.name]
                have = [f.ty for f in self.types.records[ty.name].fields if f.name != "um_some"]
                for a, t in zip([inner] if isinstance(inner, N.UIRType) else inner, have, strict=True):
                    fit(a, t)
            elif asked.kind == ty.kind:
                for a, t in zip(asked.params, ty.params, strict=False):
                    fit(a, t)

        for p, a in sorted(((p, a) for k, (p, a) in enumerate(zip(params, e.args, strict=True)) if k not in functions), key=lambda pair: _open(pair[1])):   # f(x, 1): 1 is what x is
            if p.ty.name in parts or any(n in str(p.ty) for n in names):
                if _open(a) and p.ty.name in found:
                    continue
                if not self.clear(a.ty) or (not self.sure and (open_tuple(a) or _open(a))):
                    return None
                fit(p.ty, replace(a.ty, name=_WRITTEN.get(a.ty.kind, a.ty.name)) if a.ty.kind not in ("struct", "dict") else a.ty)
        def settled(text: str) -> str:
            for n, t in found.items():
                text = re.sub(rf"(?<![\w\"'.]){n}(?!\w)", lambda _, t=t: self.text(t), text)
            return text

        text, more = settled(text), []
        for k, (takes, gives) in functions.items():
            made = self.as_function(e.args[k], [settled(t) for t in takes], "" if (wanted := gives in names and gives not in found) else settled(gives), wanted)
            if made is None:
                return None
            called, held, of = made
            if wanted:
                found[gives] = of
                text = settled(text)
            own = [f"um_cap{len(more) + i}" for i in range(len(held))]
            text = text.replace(f"UMFN_{params[k].name}(", f"{called}(")
            text = re.sub(rf"(,?) UMARGS_{params[k].name}\b", lambda m, own=own: m[1] + " " + ", ".join(own) if own else "", text)
            more += [(n, held_as) for n, held_as in zip(own, held.items(), strict=True)]
        if set(found) != set(names):
            raise ValueError(f"{_FAIL}a type of {e.callee} that its arguments do not show")
        if more:
            opens = text.index("(")
            text = f"{text[:opens + 1]}{', '.join(f'{n}: {self.text(t)}' for n, (_, t) in more)}, {text[opens + 1:]}"
        key = ("generic", e.callee, *(self.types.name(found[n]) for n in names), text if functions else "")
        if key not in self.known:
            made = parse_rust_to_uir(text, names=set(self.types.records))   # for the type that it returns
            if made.structs:
                self.types.records.update({s.name: s for s in made.structs if s.name not in self.types.records and not self.mod.structs.append(s)})
            self.gives[key] = made.functions[0].return_ty
            text = re.sub(rf"\b{e.callee}\b", "NAME", text)
        kinds = [replace(p.ty, name="") if p.ty.kind == "i64" else p.ty for p in params]
        args = [as_kind(self.want(a, found[k.name]), found[k.name]) if k.kind == "struct" and k.name in names else as_kind(self.want(a, k), k) if k.is_numeric or k.kind == "struct" else a
                for i, (k, a) in enumerate(zip(kinds, e.args, strict=True)) if i not in functions]
        args = [*(N.Var(n, t) for _, (n, t) in more), *args]
        if key not in self.known:
            self.count += 1
            self.known[key] = f"{e.callee}_um_{self.count}"
            self.of_program.append(text.replace("NAME", self.known[key]))
        return N.Call(self.known[key], args, self.gives[key])

    def as_function(self, e: Any, takes: list[str], gives: str, wanted: bool = False) -> tuple[str, dict[str, N.UIRType], N.UIRType] | None:
        """The name of the function that a closure given as an argument becomes, and what it uses from around it."""
        from universal_migrator.uir.frontends.rust_fe import RustFrontend

        while isinstance(e, N.Unary) and e.op == "&":
            e = e.operand
        if isinstance(e, N.Var) and (own := next((f for f in self.mod.functions if f.name == e.name), None)) is not None:
            return e.name, {}, own.return_ty
        told = self.closures.get(e.name) if isinstance(e, N.Var) else e
        if (made := _closure(told)) is None or made[1] is None:
            raise ValueError(f"{_FAIL}a function as an argument that is not a closure or a function of the program")
        names, body = made
        reader = RustFrontend("")
        reader.struct_names |= set(self.types.records)

        def kind(text: str) -> N.UIRType:
            own = RustFrontend(text)
            own.struct_names, own.tuples, own.options, own._impl_name = reader.struct_names, {}, {}, ""
            return own.try_parse_type() or N.T_ANY

        kinds = {n: t for p, text in zip(names, takes, strict=True) for n, t in self.bound(p, kind(text)).items() if n != "_"}
        of = self.type_of(deepcopy(body), kinds)
        if (not self.clear(of) and (gives or wanted)) or (wanted and _open(self.got) and not self.sure):
            return None
        gives = self.text(of) if wanted else gives
        held = self.caught(self.got, kinds)
        if any(isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var) and n.target.name in held for n in walk(self.got)):
            raise ValueError(f"{_FAIL}a closure that changes something outside, as an argument")
        key = ("as function", id(told), *takes)
        if key not in self.known:
            self.count += 1
            hole = f"um_hole_{self.count}"
            params = [f"um_arg{i}" if not isinstance(p, str) or p == "_" else p for i, p in enumerate(names)]
            first = "".join(f"let {_shown(p)} = um_arg{i}; " for i, p in enumerate(names) if not isinstance(p, str))
            head = ", ".join([*(f"{p}: {t}" for p, t in zip(params, takes, strict=True)), *(f"{n}: {self.text(t)}" for n, t in held.items())])
            self.holds.append(told)   # so that its id stays its own
            self.call(key, f"fn NAME({head}) -> {gives} {{ {first}return {hole}; }}\n" if gives else f"fn NAME({head}) {{ {hole}; }}\n", [], N.T_ANY, {hole: self.got})
        return self.known[key], held, of

    def lifted(self, part: Any) -> bool:
        """The types of the functions that closures with statements became: what they are called with, and what they return."""
        found = False
        by_name = {f.name: f for f in self.mod.functions if f.name.startswith("um_closure_")}
        for n in walk(part) if by_name else ():
            if not (isinstance(n, N.Call) and n.callee in by_name):
                continue
            f = by_name[n.callee]
            for k, (p, a) in enumerate(zip(f.params, n.args, strict=True)):
                if p.ty == N.T_ANY and self.clear(a.ty):
                    p.ty, found = a.ty, True
                elif p.ty != N.T_ANY and a.ty.is_int and p.ty.is_int:
                    n.args[k] = as_kind(a, p.ty)
            gives = [r.value.ty for r in walk(f.body) if isinstance(r, N.Return) and r.value is not None]
            if f.return_ty == N.T_ANY and gives and all(self.clear(g) and g == gives[0] for g in gives) and (self.sure or not any(open_tuple(r.value) for r in walk(f.body) if isinstance(r, N.Return) and r.value is not None)):
                f.return_ty, found = gives[0], True
            if n.ty == N.T_ANY and f.return_ty != N.T_ANY:
                n.ty = f.return_ty
        self.count += found
        return found

    def want_of_source(self, e: N.MethodCall, ty: N.UIRType) -> None:
        """The items of a list that is written at the start of a chain are of the type that comes out at its end."""
        item = None
        if e.method == "collect" and self.clear(ty) and ty.kind == "list":
            item = ty.params[0]
        elif e.method == "collect" and self.clear(ty) and ty.kind == "dict":
            item = ty.params[0] if ty.bits == SET else self.tuple(list(ty.params))
        elif e.method in ("sum", "product") and ty.is_numeric:
            item = ty
        at = e.receiver
        while isinstance(at, N.MethodCall) and at.method in _NO_STEP | {"rev", "skip", "take", "step_by", "filter", "take_while", "skip_while"}:
            at = at.receiver
        if item is not None and isinstance(at, N.ListLit):
            self.want(at, N.t_list(item))

    def zero(self, ty: N.UIRType) -> Any:
        """What stands in a None, which nothing reads."""
        if ty.is_int or ty.kind == "f64":
            return N.Lit(ty, 0.0 if ty.kind == "f64" else 0)
        if ty.kind == "bool":
            return N.Lit(ty, False)
        if ty.kind == "str":
            return N.Lit(ty, "")
        if ty.kind == "list":
            made = N.ListLit(ty.params[0], [])
            made.ty = ty
            return made
        if ty.kind == "dict" and self.clear(ty):
            made = N.DictLit(*ty.params, [])
            made.ty = ty
            return made
        if ty.kind == "struct" and ty.name in self.types.records and (ty.name.startswith(("Tuple_", "Option_", "Reverse_")) or getattr(self.types.records[ty.name], "variants", None) is not None):
            return N.NewStruct(ty.name, [self.zero(f.ty) for f in self.types.records[ty.name].fields])
        raise _Unknown(f"None of a {ty.name or ty.kind}")

    def settle_value(self, e: Any) -> Any:
        """``(a, b)`` and ``Some(x)`` once the types of the parts are known, and the other side of a comparison."""
        if isinstance(e, N.TupleLit) and e.items and all(self.clear(i.ty) for i in e.items) and (self.sure or not open_tuple(e)):
            ty = self.tuple([i.ty for i in e.items])
            return N.NewStruct(ty.name, e.items)
        if isinstance(e, N.ListLit) and e.items and not self.clear(e.ty) and self.clear(e.items[0].ty) and all(i.ty == e.items[0].ty for i in e.items):
            e.elem_ty = e.items[0].ty
            e.ty = N.UIRType("list", (e.elem_ty,), bits=e.ty.bits)
        if isinstance(e, N.Call) and e.callee.split("::")[-1] == "Reverse" and len(e.args) == 1 and self.clear(e.args[0].ty) and (self.sure or not open_tuple(e.args[0])):
            inner = e.args[0].ty
            ty = self.record(f"Reverse_{self.types.name(inner)}", [N.UIRField("um_back", inner)], self.copies(inner))
            return N.NewStruct(ty.name, [e.args[0]])
        if isinstance(e, N.Index) and getattr(e, "tuple_part", False) and e.receiver.ty.name.startswith("Reverse_"):
            return N.FieldAccess(e.receiver, "um_back", e.ty)
        if isinstance(e, N.Cast) and e.ty.is_int and e.expr.ty.kind == "struct" and getattr(self.types.records.get(e.expr.ty.name), "variants", None) is not None:
            e.expr = N.FieldAccess(e.expr, self.types.records[e.expr.ty.name].fields[0].name, N.T_I64)   # Colour::Red as i32
        if isinstance(e, N.Intrinsic) and e.name == "list_fill" and self.clear(e.args[1].ty) and e.args[1].ty.kind in ("struct", "list", "dict", "bytes") and (self.sure or not _open(e.args[1])):
            item = e.args[1].ty   # each place has its own
            return self.made(("filled", 2), W.FILLED, {"T": item}, N.t_list(item), [as_kind(e.args[0], _USIZE), e.args[1]])
        if isinstance(e, N.Intrinsic) and e.name == "grid_fill" and self.clear(e.args[2].ty) and (self.sure or not _open(e.args[2])) and (e.args[2].ty.kind not in GRID_KINDS or e.args[2].ty.bits):
            item = e.args[2].ty
            return self.made(("grid", 3), W.GRID, {"T": item}, N.t_list(N.t_list(item)), [as_kind(e.args[0], _USIZE), as_kind(e.args[1], _USIZE), e.args[2]])
        if isinstance(e, N.Call) and e.callee in getattr(self.mod, "generics", ()):
            return self.generic(e) or e
        if isinstance(e, N.Call) and e.callee in self.closures:
            return self.called(e) or e
        if isinstance(e, N.Call) and e.callee == "Some" and len(e.args) == 1 and self.clear(e.args[0].ty):
            ty = self.option(e.args[0].ty)
            return N.NewStruct(ty.name, [N.Lit(N.T_BOOL, True), e.args[0]])
        if isinstance(e, N.Ternary) and e.then_expr.ty != e.else_expr.ty:
            if self.clear(e.then_expr.ty):
                e.else_expr = self.want(e.else_expr, e.then_expr.ty)
            elif self.clear(e.else_expr.ty):
                e.then_expr = self.want(e.then_expr, e.else_expr.ty)
        if isinstance(e, N.Binary) and e.op in ("==", "!=", "<", "<=", ">", ">="):
            if self.clear(e.left.ty):
                e.right = self.want(e.right, e.left.ty)
            elif self.clear(e.right.ty):
                e.left = self.want(e.left, e.right.ty)
        if isinstance(e, N.Binary) and e.op in _OPERATORS and e.left.ty.kind == "struct" and (own := self.types.records.get(e.left.ty.name)) is not None:
            found = next((m for m in own.methods if m.name == _OPERATORS[e.op] and len(m.params) == 2), None)
            if found is not None:
                return N.MethodCall(e.left, found.name, [e.right], found.return_ty)
        if isinstance(e, N.Index) and getattr(e, "tuple_part", False) and e.receiver.ty.kind == "struct" and (
                e.receiver.ty.name.startswith("Tuple_") or getattr(self.types.records.get(e.receiver.ty.name), "in_order", False)):
            return N.FieldAccess(e.receiver, f"um_{e.index.value}", e.ty)
        if isinstance(e, N.MethodCall):
            return self.method(e) or e
        return e

    # methods

    def method(self, e: N.MethodCall) -> Any:
        kind = e.receiver.ty.kind
        if getattr(e, "of_loop", False):
            return e
        if kind == "list" and (e.receiver.ty.bits == HEAP or e.method == "into heap") and self.clear(e.receiver.ty) and (made := self.heap(e)) is not None:
            return made
        if e.method in ("clone", "to_owned", "copied", "cloned", "to_vec") and not e.args and (e.receiver.ty.is_int or kind in ("bool", "f64")):
            return e.receiver
        if e.method in _OF_ANY or e.method == "powi" or (kind == "f64" and (e.method, len(e.args)) in W.FLOAT):
            try:
                return self.any_kind(e)
            except _Unknown as why:
                self.why = str(why)
                return None
        return self.method_of(e)

    def method_of(self, e: N.MethodCall) -> Any:
        kind = e.receiver.ty.kind
        if kind == "str":   # a character that is written there is a text of one character
            e.args = [N.Lit(N.T_STR, chr(a.value)) if isinstance(a, N.Lit) and a.ty.kind == "i64" and a.ty.bits == N.T_LETTER.bits and e.method in _MARKED else a for a in e.args]
            e.args = [N.Intrinsic("chr", [a], N.T_STR) if e.method in _MARKED and a.ty.kind == "i64" and a.ty.bits == N.T_LETTER.bits else a for a in e.args]
        if kind == "dict" and e.receiver.ty.bits == SET and e.method == "contains" and len(e.args) == 1:
            return N.MethodCall(e.receiver, "contains_key", e.args, N.T_BOOL)
        if e.method in ("into", "to_owned", "to_string") and not e.args and kind == "str":
            return e.receiver
        if e.method in ("rotate_left", "rotate_right") and len(e.args) == 1 and e.receiver.ty.is_int:
            return N.Intrinsic("rotl64" if e.method == "rotate_left" else "rotr64", [e.receiver, e.args[0]], N.T_U64)
        if e.method == "value_or_zero" and kind == "dict" and self.clear(e.receiver.ty):
            return self.zero(e.receiver.ty.params[1])
        try:
            if e.method == "in debug" and kind == "dict" and self.clear(e.receiver.ty):
                return self.shown(e.receiver)
            if e.method in ("retain", "retain_mut") and len(e.args) == 1:
                return self.retain(e)
            made = self.chain(e) if e.method in _ENDS or getattr(e, "as_list", False) else None
            return self.plain(e) if made is None and not getattr(e, "as_list", False) and (e.method not in _ENDS or (e.method, len(e.args)) in _PLACES) else made
        except _Unknown as why:
            self.why = str(why)
            return None

    def heap(self, e: N.MethodCall) -> Any:
        """A BinaryHeap is a list in the same order as in Rust, so also those that are equal come out as they do there."""
        ty, of, key = replace(e.receiver.ty, bits=0), e.receiver, (e.method, len(e.args))
        if key == ("into heap", 0):
            made = self.made(key, W.HEAP[key], {"T": ty.params[0]}, ty, [of])
            made.ty = replace(ty, bits=HEAP)
            return made
        if key in W.HEAP:
            return self.made(key, W.HEAP[key], {"T": ty.params[0]}, ty, [of, *e.args])
        if key == ("peek", 0):
            return self.made(("first", 0), _LIST["first", 0], {"T": ty.params[0]}, ty, [of])
        if key == ("into_vec", 0):
            return N.Intrinsic("list_copy", [of], ty)
        if e.method in ("extend", "append", "retain", "drain", "peek_mut", "sort"):
            raise ValueError(f"{_FAIL}{e.method} of a BinaryHeap")
        return None

    def any_kind(self, e: N.MethodCall) -> Any:
        """Methods that are settled by what they are called on; the others go on to the tables."""
        of, ty, method, count = e.receiver, e.receiver.ty, e.method, len(e.args)
        letter = ty.kind == "i64" and ty.bits == N.T_LETTER.bits
        if method == "in format":
            return self.formatted(e) if ty.kind != "any" and (self.sure or not ty.is_int) else None
        if (letter or ty == N.T_U8) and (method, count) in W.LETTER:
            return self.made((method, "of a letter"), W.LETTER[method, count], {"C": ty}, ty, [of, *e.args])
        if letter and method in ("to_uppercase", "to_lowercase") and not count:
            return N.Intrinsic("str_upper" if method == "to_uppercase" else "str_lower", [N.Intrinsic("chr", [of], N.T_STR)], N.T_STR)
        if ty.kind == "str" and method == "collect" and not count and (getattr(e, "wanted", None) or getattr(e, "fish", None)) == N.T_STR:
            return of   # c.to_uppercase().collect::<String>()
        if ty.kind == "f64" and method == "powi" and len(e.args) == 1:
            return self.made((method, 1), W.NUMBER[method, 1], {}, N.T_F64, [of, *e.args])
        if ty.kind == "f64" and (method, count) in W.FLOAT:
            return self.made((method, "of a float"), W.FLOAT[method, count], {}, N.T_BOOL if method.startswith("is_") else N.T_F64, [of, *e.args])
        if ty.is_int and method == "from digit":
            return self.made((method, 1), W.NUMBER[method, 1], {}, ty, [as_kind(of, N.T_U32), *e.args])
        if ty.kind == "bytes" and method in ("to_vec", "clone", "to_owned") and not count:
            return N.Intrinsic("bytes_copy", [of], N.T_BYTES)
        if ty.kind == "str" and method == "into_bytes":
            return N.Intrinsic("str_to_bytes", [of], N.T_BYTES)
        if ty.kind == "dict" and self.clear(ty):
            made = self.of_keys(e)
            if made is not None:
                return made
        if method == "partition_point" and ty.kind in ("list", "bytes") and count and (told := _closure(e.args[0])) is not None and told[1] is not None:
            if not _plain(of):
                raise _Unknown("partition_point of something that is worked out")
            at = N.MethodCall(N.MethodCall(of, "iter", []), "position", [self.closure(told[0], N.Unary("!", told[1], N.T_BOOL))])
            return N.MethodCall(at, "unwrap_or", [N.Cast(N.MethodCall(deepcopy(of), "len", [], N.T_I64), _USIZE)])
        if method == "drain" and count == 1 and ty.kind in ("list", "bytes") and isinstance(part := e.args[0], N.Intrinsic) and part.name == "range_value":
            if not _plain(of):
                raise _Unknown("drain of something that is worked out")
            first, last, closed = part.args
            first = N.Lit(_USIZE, 0) if first.ty == N.T_VOID else first
            stop = N.MethodCall(deepcopy(of), "len", [], N.T_I64) if last.ty == N.T_VOID else last
            return N.MethodCall(of, "drain", [first, N.Binary("+", as_kind(stop, _USIZE), N.Lit(_USIZE, 1), _USIZE) if closed.value else stop])
        return self.method_of(e)

    @staticmethod
    def closure(names: list, body: Any) -> N.Intrinsic:
        made = N.Intrinsic("unparsed:closure", [body], N.T_ANY)
        made.closure = (names, body)
        return made

    def of_keys(self, e: N.MethodCall) -> Any:
        """What maps and sets do by their keys."""
        of, ty, method, only = e.receiver, e.receiver.ty, e.method, e.receiver.ty.bits == SET
        in_order, key = ty.name == SORTED, ty.params[0]
        table = W.SORTED_SET if only else W.SORTED_KEYS
        if in_order and (method, len(e.args)) in table:
            if not _plain(of):
                raise _Unknown(f"{method} of a map that is worked out")
            return self.made((method, 0), table[method, 0].replace("WHOLE", self.text(ty)), {"K": key, **({} if only else {"V": ty.params[1]})}, ty, [self.keys_of(of), deepcopy(of)])
        if in_order and only and method in ("first", "last") and not e.args:
            return N.MethodCall(self.keys_of(of), method, [])
        if method == "range" and in_order and not only and isinstance(part := e.args[0], N.Intrinsic) and part.name == "range_value":
            first, last, closed = part.args
            self.count += 1
            x = f"um_x{self.count}"
            tests = [N.Binary(op, N.Var(x, key), as_kind(end, key), N.T_BOOL) for op, end in ((">=", first), ("<=" if closed.value else "<", last)) if end.ty != N.T_VOID]
            test = N.Lit(N.T_BOOL, True) if not tests else tests[0] if len(tests) == 1 else N.Binary("&&", *tests, N.T_BOOL)
            return N.MethodCall(N.MethodCall(of, "iter", []), "filter", [self.closure([[x, "_"]], test)])
        if not only or len(e.args) != 1 or e.args[0].ty.kind != "dict" or not self.clear(e.args[0].ty):
            return None
        other = e.args[0]
        if not _plain(of) or not _plain(other):
            raise _Unknown(f"{method} of a set that is worked out")

        def test(b: Any, there: bool) -> N.Intrinsic:
            self.count += 1
            x = f"um_x{self.count}"
            has = N.MethodCall(deepcopy(b), "contains_key", [N.Var(x, key)], N.T_BOOL)
            return self.closure([x], has if there else N.Unary("!", has, N.T_BOOL))

        def items(a: Any, *given: Any) -> N.MethodCall:
            start = N.MethodCall(deepcopy(a), "iter", [])
            return N.MethodCall(start, "filter", [test(*given)]) if given else start

        if method in ("intersection", "difference"):
            return items(of, other, method == "intersection")
        if method in ("is_subset", "is_superset"):
            a, b = (of, other) if method == "is_subset" else (other, of)
            return N.MethodCall(items(a), "all", [test(b, True)])
        if method == "is_disjoint":
            return N.MethodCall(items(of), "all", [test(other, False)])
        if method in ("union", "symmetric_difference"):
            left, right = items(of, *((other, False) if method != "union" else ())), items(other, of, False)
            if not in_order:
                return N.MethodCall(left, "chain", [right])
            a, b = self.listed(left), self.listed(right)
            if a is None or b is None:
                return None
            made = self.made(("merged", 0), W.MERGED, {"T": key}, a.ty, [a, b])
            made.ty = a.ty
            return made
        return None

    def formatted(self, e: N.MethodCall) -> Any:
        """``{:>+08.2}`` and its kin, a text."""
        of, ty, (width, many), spec = e.receiver, e.receiver.ty, e.args, e.spec
        letter = ty.kind == "i64" and ty.bits == N.T_LETTER.bits
        number, how, exact = (ty.is_int and not letter) or ty.kind == "f64", spec["how"], None if isinstance(many, N.Lit) and many.value == -1 else many

        def text(key: str, made: str, *given: Any) -> N.Call:
            call = self.made((key, len(given)), made, {}, N.T_STR, list(given))
            call.ty = N.T_STR
            return call

        if how == "?":
            if spec["alt"] or exact is not None:
                raise _Unknown("{:#?}")
            out: Any = N.MethodCall(of, "in debug", [], N.T_STR)
        elif how:
            if not ty.is_int or letter:
                raise _Unknown(f"{{:{how}}} of a {ty.name or ty.kind}")
            narrow = {"i32": N.T_U32, "i64": N.T_U64}.get(ty.kind)
            base, mark = {"x": (16, "0x"), "X": (16, "0x"), "o": (8, "0o"), "b": (2, "0b")}[how]
            bits = N.Cast(of, narrow) if narrow else of
            out = text(f"in base {how}{spec['alt'] or ''}", W.written_in(base, how == "X", mark if spec["alt"] else "").replace("WIDE", "u64"), bits if bits.ty == N.T_U64 else N.Cast(bits, N.T_U64))
        elif ty.kind == "f64" and exact is not None:
            if not isinstance(exact, N.Lit):
                raise _Unknown("a number of digits that is worked out")
            out = N.MethodCall(of, "format to", [N.Lit(N.T_STR, f".{exact.value}f")], N.T_STR)
        elif number or ty.kind == "bool":
            out = N.Cast(of, N.T_STR)
        elif letter or ty.kind == "str":
            out = N.Intrinsic("chr", [of], N.T_STR) if letter else of
            if exact is not None:
                out = text("short", W.SHORT, out, as_kind(exact, _USIZE))
        else:
            raise _Unknown(f"a width for a {ty.name or ty.kind}")
        if spec["sign"] and number:
            out = text("signed", W.SIGNED, out)
        if isinstance(width, N.Lit) and width.value == 0:
            return out
        width = as_kind(width, _USIZE)
        if spec["zero"] and number:
            return text("zeroed", W.ZEROED, out, width, N.Lit(_USIZE, int(bool(spec["alt"] and how))))
        side = {"<": 0, ">": 1, "^": 2}[spec["align"] or (">" if number else "<")]
        return text("padded", W.PADDED, out, width, N.Lit(N.T_STR, spec["fill"] or " "), N.Lit(N.T_I64, side))

    def plain(self, e: N.MethodCall) -> Any:
        ty, args, key = e.receiver.ty, e.args, (e.method, len(e.args))
        given = {}
        if ty.kind == "struct" and ty.name.startswith("Option_") and ty.name in self.types.records:
            return self.of_option(e, self.inner(ty))
        if ty.kind == "struct" and ty.name.startswith("Result_") and ty.name in self.types.records:
            return self.of_result(e)
        if (ty.kind == "list" and ty.params and self.clear(ty)) or ty.kind == "bytes":
            item = ty.params[0] if ty.kind == "list" else N.T_U8
            text = _TEXTS.get(key) if item == N.T_STR else _DEQUE.get(key) or _LIST.get(key)
            text = (W.BYTES.get(key) if ty.kind == "bytes" else None) or text or _LIST.get(key) or W.LIST.get(key)
            if text and "RESULT" in text:
                found = self.record("Result_u64_u64", [N.UIRField("um_ok", N.T_BOOL), N.UIRField("um_value", _USIZE), N.UIRField("um_error", _USIZE)], True)
                text = text.replace("RESULT", self.text(found))
            if text is None or (key[0] == "concat" and item.kind not in ("str", "list")) or (key[0] == "get" and not args[0].ty.is_int):
                return None
            given = {"T": item}
        elif ty.kind == "str":
            text = _STR.get(key) or W.TEXT.get(key)
            if text is None:
                return None
            if args and args[-1].ty != N.T_STR and text.split(")")[0].endswith("p: &str"):
                if not (args[-1].ty.kind == "i64" and args[-1].ty.bits == N.T_LETTER.bits) and not getattr(args[-1], "is_char", False):
                    return None
                args = [*args[:-1], N.Intrinsic("chr", [args[-1]], N.T_STR)]
            if key == ("pop", 0):
                return None
        elif ty.kind == "dict" and self.clear(ty):
            text = _SET.get(key) if ty.bits == SET else _MAP.get(key)
            if text is None:
                return None
            given = {"K": ty.params[0], "V": ty.params[1]}
        else:
            return None
        if "FIND" in text:
            which = "rfind" if "RFIND" in text else "find"
            text = text.replace("RFIND", "FIND").replace("FIND", self.call((which, "str"), _STR[which, 1], [], N.T_ANY).callee)
        return self.made(key, text, given, ty, [e.receiver, *args])

    def keys_of(self, e: Any) -> Any:
        """The keys of a map or a set as a list, in order where the map keeps them so."""
        kind = e.ty.params[0]
        keys = N.Intrinsic("dict_keys", [e], N.t_list(kind))
        if e.ty.name != SORTED:
            return keys
        text = "fn NAME(k: &Vec<T>) -> Vec<T> { let mut v: Vec<T> = k.clone(); v.sort(); return v; }"
        call = self.made(("in order", 0), text, {"T": kind}, keys.ty, [keys], "_um_list_sum_")
        call.ty = keys.ty
        return call

    def shown(self, e: Any) -> Any:
        """``{:?}`` of a map or a set."""
        key, only = e.ty.params[0], e.ty.bits == SET
        if not _plain(e):
            raise _Unknown("a map that is worked out where it is shown")
        pair = "" if only else 'out.push_str(": "); out.push_str(&format!("{:?}", m[&k[i]]));'
        text = ('fn NAME(k: &Vec<K>, m: &WHOLE) -> String { let mut out: String = String::from("{"); let mut i: usize = 0; while i < k.len() { if i > 0 { out.push_str(", "); } '
                f'out.push_str(&format!("{{:?}}", k[i])); {pair} i += 1; }} out.push_str("}}"); return out; }}').replace("WHOLE", self.text(e.ty))
        return self.made(("shown", 0), text, {"K": key}, e.ty, [self.keys_of(e), deepcopy(e)])

    def made(self, key: tuple, text: str, given: dict, ty: N.UIRType, args: list, name: str = "") -> N.Call:
        import re

        for letter, kind in given.items():
            text = re.sub(rf"(?<![\w\"`']){letter}(?![\w\"`'])", lambda _, kind=kind: self.text(kind), text)
        head = text[text.index("(") + 1:text.index(") {") if ") -> " not in text.split("{")[0] else text.index(") -> ")]
        kinds = [p.split(": ", 1)[1].removeprefix("&").removeprefix("mut ") for p in re.split(r", (?=\w+: )", head)] if head else []
        plain = {"usize": _USIZE, "i64": N.T_I64, "i32": N.T_I32, "u8": N.T_U8, "u32": N.T_U32, "u64": N.T_U64, "f64": N.T_F64}
        for k, kind in enumerate(kinds):
            if k and kind in plain:
                args[k] = as_kind(args[k], plain[kind])
            elif k:
                asked = next((t for t in (*given.values(), ty) if self.text(t) == kind), None)
                if asked is not None:
                    args[k] = as_kind(self.want(args[k], asked), asked)
                    if args[k].ty != asked and self.clear(args[k].ty):
                        raise _Unknown(f"{key[0]} with a {args[k].ty.name or args[k].ty.kind}")
        return self.call((*key, *(self.types.name(t) for t in given.values()), self.types.name(ty)), text, args, N.T_ANY, None, name)

    def retain(self, e: N.MethodCall) -> Any:
        ty, told = e.receiver.ty, _closure(e.args[0])
        if not self.clear(ty) or ty.kind not in ("list", "dict") or told is None or len(told[0]) != (2 if ty.kind == "dict" and ty.bits != SET else 1):
            return None
        if ty.kind == "list":
            kinds, params, args = self.bound(told[0][0], ty.params[0]), [f"um_v: &mut {self.text(ty)}"], [e.receiver]
        else:
            kinds = {n: t for p, k in zip(told[0], ty.params, strict=False) for n, t in self.bound(p, k).items()}
            if not isinstance(e.receiver, (N.Var, N.FieldAccess)):
                return None
            params, args = [f"um_s: &Vec<{self.text(ty.params[0])}>", f"um_v: &mut {self.text(ty)}"], [self.keys_of(deepcopy(e.receiver)), e.receiver]
        if self.type_of(told[1], kinds) != N.T_BOOL:
            return None
        body = self.got
        for n, t in self.caught(body, kinds).items():
            self.take(n, t, params, args)
        self.count += 1
        hole = f"um_hole_{self.count}"
        if ty.kind == "list":
            text = (f"fn NAME({', '.join(params)}) {{ let mut um_w: {self.text(ty)} = Vec::new(); let mut um_i: usize = 0; while um_i < um_v.len() {{ let um_x: {self.text(ty.params[0])} = um_v[um_i].clone(); "
                    f"{self.binding(told[0][0], 'um_x', ty.params[0])} if {hole} {{ um_w.push(um_x); }} um_i += 1; }} um_v.clear(); um_i = 0; while um_i < um_w.len() {{ um_v.push(um_w[um_i].clone()); um_i += 1; }} }}\n")
        else:
            value = self.binding(told[0][1], "um_v[&um_k]", ty.params[1]) if len(told[0]) == 2 else ""
            text = (f"fn NAME({', '.join(params)}) {{ let mut um_i: usize = 0; while um_i < um_s.len() {{ let um_k: {self.text(ty.params[0])} = um_s[um_i].clone(); "
                    f"{self.binding(told[0][0], 'um_k', ty.params[0])} {value} if !{hole} {{ um_v.remove(&um_k); }} um_i += 1; }} }}\n")
        return self.call(("retain", self.count), text, args, N.T_VOID, {hole: body}, "_um_list_sum_" if ty.kind == "dict" else "")

    def of_result(self, e: N.MethodCall) -> Any:
        """``unwrap_or``, ``ok`` and so on, of a record of a Result."""
        ty, key = e.receiver.ty, (e.method, len(e.args))
        fields = {f.name: f.ty for f in self.types.records[ty.name].fields}
        good, bad = fields.get("um_value"), fields["um_error"]
        if good is None:
            return None
        if key == ("unwrap_or_default", 0):
            return self.made(("unwrap_or", 1), W.RESULT["unwrap_or", 1].replace("RESULT", self.text(ty)), {"T": good}, ty, [e.receiver, self.zero(good)])
        if key in W.RESULT:
            return self.made(key, W.RESULT[key].replace("RESULT", self.text(ty)), {"T": good, "E": bad}, ty, [e.receiver, *e.args])
        told = _closure(e.args[0]) if key in (("unwrap_or_else", 1), ("map", 1)) else None
        if told is None or told[1] is None or len(told[0]) != 1 or not isinstance(told[0][0], str) or e.method != "unwrap_or_else":
            return None
        kinds = {told[0][0]: bad} if told[0][0] != "_" else {}
        self.type_of(told[1], kinds)
        body = as_kind(self.want(self.got, good), good)
        if body.ty != good:
            return None
        caught = self.caught(body, kinds)
        self.count += 1
        hole = f"um_hole_{self.count}"
        head = [f"r: {self.text(ty)}", *(f"{n}: {self.text(t)}" for n, t in caught.items())]
        return self.call(("closure", self.count), f"fn NAME({', '.join(head)}) -> {self.text(good)} {{ if r.um_ok {{ return r.um_value; }} {self.binding(told[0][0], 'r.um_error', bad)} return {hole}; }}\n",
                         [e.receiver, *(N.Var(n, t) for n, t in caught.items())], N.T_ANY, {hole: body})

    def of_option(self, e: N.MethodCall, inner: N.UIRType) -> Any:
        key = (e.method, len(e.args))
        if e.method in ("clone", "cloned") and not e.args and not self.copies(inner) and inner.kind != "str":   # copies.py goes down to the last list
            return None if e.method == "clone" and e.ty == e.receiver.ty else N.MethodCall(e.receiver, "clone", [], e.receiver.ty)
        if e.method in ("copied", "cloned", "as_ref", "as_deref", "clone") and not e.args:
            return e.receiver
        if e.method in ("as_mut", "as_deref_mut") and not e.args:
            if inner.kind not in ("struct", "list", "dict"):
                raise ValueError(f"{_FAIL}{e.method} of an Option of a {inner.kind}")
            return e.receiver
        if key in W.OPTION:
            if not _place(e.receiver):
                raise ValueError(f"{_FAIL}{e.method} of an Option that is worked out")
            return self.made(key, W.OPTION[key], {"T": inner}, e.receiver.ty, [e.receiver, *e.args])
        if key in _OPTION:
            return self.made(key, _OPTION[key], {"T": inner}, e.receiver.ty, [e.receiver, *e.args])
        if key == ("unwrap_or_default", 0):
            return self.made(("unwrap_or", 1), _OPTION["unwrap_or", 1], {"T": inner}, e.receiver.ty, [e.receiver, self.zero(inner)])
        told = [_closure(a) for a in e.args]
        if not told or told[-1] is None or key[1] > 2:
            return None
        params, body = told[-1]
        if e.method == "unwrap_or_else" and not params:
            kinds, form = {}, "if o.um_some { return o.um_value; } return HOLE;"
        elif len(params) == 1 and key in (("map", 1), ("and_then", 1), ("filter", 1), ("map_or", 2), ("is_some_and", 1)):
            kinds = self.bound(params[0], inner)
            form = {"map": "if !o.um_some { return None; } BIND return Some(HOLE);", "and_then": "if !o.um_some { return None; } BIND return HOLE;",
                    "filter": "if !o.um_some { return o; } BIND if HOLE { return o; } return None;", "map_or": "if !o.um_some { return other; } BIND return HOLE;",
                    "is_some_and": "if !o.um_some { return false; } BIND return HOLE;"}[e.method]
        else:
            return None
        gives = self.type_of(body, kinds)
        body = self.got
        if e.method == "unwrap_or_else":
            body, gives = as_kind(self.want(body, inner), inner), inner
        if e.method == "map_or":
            body, gives = as_kind(self.want(body, e.args[0].ty), e.args[0].ty), e.args[0].ty
        if not self.clear(gives):
            return None
        out = {"map": f"Option<{self.text(gives)}>", "filter": f"Option<{self.text(inner)}>"}.get(e.method, self.text(gives))
        caught = self.caught(body, kinds)
        self.count += 1
        hole = f"um_hole_{self.count}"
        head = [f"o: {self.text(e.receiver.ty)}", *([f"other: {out}"] if e.method == "map_or" else []), *(f"{n}: {self.text(t)}" for n, t in caught.items())]
        text = f"fn NAME({', '.join(head)}) -> {out} {{ {form.replace('BIND', self.binding(params[0], 'o.um_value', inner) if params else '').replace('HOLE', hole)} }}\n"
        return self.call(("closure", self.count), text, [e.receiver, *e.args[:-1], *(N.Var(n, t) for n, t in caught.items())], N.T_ANY, {hole: body})

    # chains of iterators

    def bound(self, param: Any, ty: N.UIRType) -> dict[str, N.UIRType]:
        """The names of a pattern, and their types."""
        if isinstance(param, str):
            return {} if param == "_" else {param: ty}
        record = self.types.records.get(ty.name)
        if record is None or not ty.name.startswith("Tuple_") or len(record.fields) != len(param):
            raise _Unknown("a pattern that is not one of a tuple")
        return {n: t for p, f in zip(param, record.fields, strict=True) for n, t in self.bound(p, f.ty).items()}

    def binding(self, param: Any, at: str, ty: N.UIRType) -> str:
        if isinstance(param, str):
            return "" if param == "_" else f"let {param}: {self.text(ty)} = {at}; "
        fields = self.types.records[ty.name].fields
        return "".join(self.binding(p, f"{at}.{f.name}", f.ty) for p, f in zip(param, fields, strict=True))

    def caught(self, body: Any, own: dict) -> dict[str, N.UIRType]:
        """What a closure uses from around it."""
        shared = {c.name for c in self.mod.constants} | {f.name for f in self.mod.functions} | set(self.types.records)
        out = {}
        for n in walk(body):
            if isinstance(n, N.Var) and n.name not in own and n.name not in shared and n.name not in getattr(self.mod, "enums", ()):
                if not self.clear(n.ty):
                    raise _Unknown(f"a closure that uses {n.name}, whose type is not known")
                out[n.name] = n.ty
        if "self" in out:
            raise _Unknown("a closure that uses self")
        return out

    def source(self, e: Any) -> tuple[list, str, N.UIRType, list] | None:
        """(arguments, the parameters, the type of an item, how an item is reached) of what a chain goes over."""
        if isinstance(e, N.Intrinsic) and e.name == "range_value":
            ends = list(e.args[:2])
            ty = next((a.ty for a in ends if a.ty.is_int and not isinstance(a, N.Lit)), getattr(e, "wanted", None) or ends[0].ty)
            if not all(a.ty.is_int for a in ends):
                return None
            return [as_kind(a, ty) for a in ends], ty, e.args[2].value
        return None

    def as_items(self, e: Any) -> Any:
        """What a chain starts with, as one list. None when its type is not known yet."""
        ty = e.ty
        if isinstance(e, N.MethodCall) and e.method in ("keys", "values", "into_keys", "into_values") and e.receiver.ty.kind == "dict" and self.clear(e.receiver.ty):
            key = e.method.endswith("keys")
            if key:
                return self.keys_of(e.receiver)
            if e.receiver.ty.name == SORTED:
                if not _plain(e.receiver):
                    raise _Unknown("the values of a map that is worked out")
                kinds = e.receiver.ty.params
                text = "fn NAME(k: &Vec<K>, m: &BTreeMap<K, V>) -> Vec<V> { let mut out: Vec<V> = Vec::new(); let mut i: usize = 0; while i < k.len() { out.push(m[&k[i]].clone()); i += 1; } return out; }"
                call = self.made(("values", 0), text, {"K": kinds[0], "V": kinds[1]}, e.receiver.ty, [self.keys_of(e.receiver), deepcopy(e.receiver)])
                call.ty = N.t_list(kinds[1])
                return call
            return N.Intrinsic("dict_values", [e.receiver], N.t_list(e.receiver.ty.params[1]))
        if ty.kind == "bytes":
            return e
        if ty.kind == "list" and self.clear(ty):
            return e
        if ty.kind == "dict" and self.clear(ty) and ty.bits == SET:
            return self.keys_of(e)
        return None

    def chain(self, e: N.MethodCall) -> Any:
        end, stages, at = e, [], e
        if e.method in _ENDS and _ENDS[e.method] != len(e.args):
            return None
        if getattr(e, "as_list", False) and e.method not in _ENDS:
            stages, at = [], e
        else:
            at = e.receiver
        while isinstance(at, N.MethodCall) and at.method in _STAGES and not at.receiver.ty.name.startswith("Option_"):
            stages.insert(0, at)
            at = at.receiver
        if e.method in ("min", "max") and e.args or (at is e.receiver and not isinstance(at, (N.MethodCall, N.Intrinsic)) and e.method in ("last", "find")):
            return None
        ranged = self.source(at)
        params, args, lines, holes, self.stop = [], [], [], {}, False
        pairs = None
        if ranged is not None:
            (first, last), item, closed = ranged
            if getattr(e, "wanted", None) is not None and isinstance(first, N.Lit) and isinstance(last, N.Lit) and not any(s.method not in _NO_STEP | {"rev", "skip", "take", "step_by", "filter"} for s in stages):
                asked = e.wanted.params[0] if e.wanted.kind == "list" and e.wanted.params else e.wanted
                item = asked if asked.is_int else item
                first, last = as_kind(first, item), as_kind(last, item)
            args, params = [first, last], [f"um_a: {self.text(item)}", f"um_b: {self.text(item)}"]
            back = bool(stages) and stages[0].method == "rev"
            stages = stages[1:] if back else stages
            wide = "um_b as i64" + (" + 1" if closed else "")
            lines.append(f"let mut um_i: i64 = 0; let um_n: i64 = {wide} - um_a as i64;")
            get = f"let i0: {self.text(item)} = (" + (f"{wide} - 1 - um_i" if back else "um_a as i64 + um_i") + f") as {self.text(item)};"
        else:
            if at.ty.kind == "dict" and at.ty.bits != SET and self.clear(at.ty):
                pairs, item = at.ty, self.tuple(list(at.ty.params))
                if not _plain(at):
                    raise _Unknown("the pairs of a map that is worked out")
                args, params = [self.keys_of(at), deepcopy(at)], [f"um_s: &Vec<{self.text(at.ty.params[0])}>", f"um_m: &{self.text(at.ty)}"]
            elif (items := self.as_items(at)) is not None:
                item = items.ty.params[0] if items.ty.kind == "list" else N.T_U8
                args, params = [items], [f"um_s: &{self.text(items.ty)}"]
            else:
                return None
            back = bool(stages) and stages[0].method == "rev"
            while stages and stages[0].method in _NO_STEP:
                stages = stages[1:]
                back = bool(stages) and stages[0].method == "rev"
            stages = stages[1:] if back else stages
            lines.append("let mut um_i: i64 = 0; let um_n: i64 = um_s.len() as i64;")
            where = "(um_n - 1 - um_i)" if back else "um_i"
            get = (f"let i0: {self.text(item)} = (um_s[{where} as usize].clone(), um_m[&um_s[{where} as usize]].clone());" if pairs is not None
                   else f"let i0: {self.text(item)} = um_s[{where} as usize].clone();")
        inside, closing, k, plain = [get, "um_i += 1;"], "", 0, True
        for s in stages:
            if s.method in _NO_STEP:
                continue
            k += 1
            now, new, told = f"i{k - 1}", f"i{k}", _closure(s.args[0]) if s.args else None
            plain = plain and s.method in ("map", "filter", "filter_map", "flat_map", "flatten")
            if s.method in _CLOSURES:
                if told is None or len(told[0]) != 1 or told[1] is None:
                    if s.method != "map" or (told := self.named(s.args[0], item)) is None:
                        raise _Unknown(f"{s.method} with a function that is not written there")
                kinds = self.bound(told[0][0], item)
                gives = self.type_of(told[1], kinds)
                body = self.got
                if not self.clear(gives):
                    return None
                for n, t in self.caught(body, kinds).items():
                    self.take(n, t, params, args)
                hole = f"um_hole_{self.count}_{k}"
                self.count += 1
                holes[hole] = body
                inside.append(self.binding(told[0][0], now, item))
                if s.method == "map":
                    inside.append(f"let {new}: {self.text(gives)} = {hole};")
                    item = gives
                elif s.method == "filter":
                    inside.append(f"if !{hole} {{ continue; }} let {new}: {self.text(item)} = {now};")
                elif s.method == "take_while":
                    self.stop = True
                    inside.append(f"if !{hole} {{ um_stop = true; break; }} let {new}: {self.text(item)} = {now};")
                elif s.method == "skip_while":
                    lines.append(f"let mut um_c{k}: bool = true;")
                    inside.append(f"if um_c{k} && {hole} {{ continue; }} um_c{k} = false; let {new}: {self.text(item)} = {now};")
                elif s.method == "filter_map":
                    if not gives.name.startswith("Option_"):
                        raise _Unknown("filter_map without an Option")
                    inside.append(f"let um_o{k}: {self.text(gives)} = {hole}; if !um_o{k}.um_some {{ continue; }} let {new}: {self.text(self.inner(gives))} = um_o{k}.um_value;")
                    item = self.inner(gives)
                else:
                    item = self.nested(gives, hole, k, new, inside)
                    closing += " }"
            elif s.method == "flatten":
                item = self.nested(item, now, k, new, inside)
                closing += " }"
            elif s.method == "enumerate":
                pair = self.tuple([_USIZE, item])
                lines.append(f"let mut um_c{k}: usize = 0;")
                inside.append(f"let {new}: {self.text(pair)} = (um_c{k}, {now}); um_c{k} += 1;")
                item = pair
            elif s.method in ("skip", "take", "step_by"):
                params.append(f"um_k{k}: usize")
                args.append(as_kind(s.args[0], _USIZE))
                lines.append(f"let mut um_c{k}: usize = 0;")
                if s.method == "take":
                    self.stop = True
                    inside.append(f"if um_c{k} >= um_k{k} {{ um_stop = true; break; }} um_c{k} += 1; let {new}: {self.text(item)} = {now};")
                elif s.method == "skip":
                    inside.append(f"if um_c{k} < um_k{k} {{ um_c{k} += 1; continue; }} let {new}: {self.text(item)} = {now};")
                else:
                    lines.append(f"if um_k{k} == 0 {{ panic!(\"assertion failed: step != 0\"); }}")
                    inside.append(f"um_c{k} += 1; if (um_c{k} - 1) % um_k{k} != 0 {{ continue; }} let {new}: {self.text(item)} = {now};")
            elif s.method == "zip":
                other = self.listed(s.args[0])
                if other is None:
                    return None
                self.stop = True
                theirs = other.ty.params[0] if other.ty.kind == "list" else N.T_U8
                params.append(f"um_z{k}: &{self.text(other.ty)}")
                args.append(other)
                pair = self.tuple([item, theirs])
                lines.append(f"let mut um_c{k}: usize = 0;")
                inside.append(f"if um_c{k} >= um_z{k}.len() {{ um_stop = true; break; }} let {new}: {self.text(pair)} = ({now}, um_z{k}[um_c{k}].clone()); um_c{k} += 1;")
                item = pair
            else:   # rev and chain need what came before as a list
                before = deepcopy(s.receiver)
                before.as_list = True
                got = self.listed(before)
                if got is None:
                    return None
                if s.method == "rev":
                    whole = self.made(("reversed", 0), _LIST["reversed", 0], {"T": got.ty.params[0]}, got.ty, [got])
                else:
                    other = self.listed(s.args[0])
                    if other is None:
                        return None
                    whole = self.made(("joined to", 1), _LIST["joined to", 1], {"T": got.ty.params[0]}, got.ty, [got, other])
                whole.ty = got.ty
                rest = deepcopy(e)
                spot, wanted = rest, s
                chain_of = [rest]
                while isinstance(spot, N.MethodCall) and repr(spot) != repr(wanted):
                    spot = spot.receiver
                    chain_of.append(spot)
                if repr(spot) != repr(wanted):
                    return None
                if len(chain_of) == 1:
                    return whole
                chain_of[-2].receiver = whole
                return rest
        return self.finish(end, item, f"i{k}", (lines, inside, closing), (params, args, holes), plain)

    @staticmethod
    def fits(x: str, have: N.UIRType, want: N.UIRType) -> str:
        """Stops when a number does not fit: in Rust it has had the narrow type all along."""
        from universal_migrator.uir.whole_numbers import RANGES

        (low, high), (least, most) = RANGES[have.kind], RANGES[want.kind]
        tests = [f"{x} < {least}"] if low < least else []
        tests += [f"{x} > {most}"] if high > most else []
        return f"if {' || '.join(tests)} {{ panic!(\"attempt to compute with overflow\"); }} " if tests else ""

    def take(self, name: str, ty: N.UIRType, params: list, args: list) -> None:
        if not any(p.startswith(f"{name}: ") for p in params):
            params.append(f"{name}: {self.text(ty)}")
            args.append(N.Var(name, ty))

    def named(self, f: Any, item: N.UIRType) -> tuple | None:
        """``map(String::from)`` and ``map(double)`` as closures."""
        self.count += 1
        x = f"um_x{self.count}"
        if isinstance(f, N.FieldAccess) and isinstance(f.receiver, N.Var):
            owner, name = f.receiver.name, f.field_name
            if (owner, name) in (("String", "from"), ("ToString", "to_string"), ("str", "to_string"), ("str", "to_owned"), ("String", "clone")) and item == N.T_STR:
                return [x], N.Var(x, item)
            if owner in ("String", "str", "ToString", "char") and name in ("len", "trim", "to_uppercase", "to_lowercase", "to_string"):
                return [x], N.MethodCall(N.Var(x, item), name, [])
            if owner == "Some":
                return None
        if isinstance(f, N.Var) and f.name == "Some":
            return [x], N.Call("Some", [N.Var(x, item)])
        if isinstance(f, N.Var) and any(g.name == f.name and len(g.params) == 1 for g in self.mod.functions):
            return [x], N.Call(f.name, [N.Var(x, item)])
        return None

    def of_two(self, f: Any) -> tuple | None:
        """``fold(0.0, f64::max)``"""
        if not (isinstance(f, N.FieldAccess) and isinstance(f.receiver, N.Var) and f.field_name in ("max", "min") and f.receiver.name in ("f64", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "cmp")):
            return None
        self.count += 1
        a, b = f"um_a{self.count}", f"um_b{self.count}"
        return [a, b], N.Intrinsic(f.field_name, [N.Var(a), N.Var(b)], N.T_ANY)

    def nested(self, ty: N.UIRType, what: str, k: int, new: str, inside: list) -> N.UIRType:
        if ty.kind == "struct" and ty.name.startswith("Option_"):
            inner = self.inner(ty)
            inside.append(f"let um_l{k}: {self.text(ty)} = {what}; let mut um_j{k}: usize = 0; while um_j{k} < 1 && um_l{k}.um_some STOP {{ let {new}: {self.text(inner)} = um_l{k}.um_value; um_j{k} += 1;")
            return inner
        if ty.kind not in ("list", "bytes"):
            raise _Unknown(f"flatten of a {ty.name or ty.kind}")
        inner = ty.params[0] if ty.kind == "list" else N.T_U8
        inside.append(f"let um_l{k}: {self.text(ty)} = {what}; let mut um_j{k}: usize = 0; while um_j{k} < um_l{k}.len() STOP {{ let {new}: {self.text(inner)} = um_l{k}[um_j{k}].clone(); um_j{k} += 1;")
        return inner

    def listed(self, e: Any) -> Any:
        """A chain, or what one goes over, as a list."""
        if isinstance(e, N.Intrinsic) and e.name == "range_value":
            e = N.MethodCall(e, "iter", [])
        if isinstance(e, N.MethodCall) and e.method in _STAGES:
            if all(s in _NO_STEP for s in self.methods_of(e)):
                while isinstance(e, N.MethodCall) and e.method in _NO_STEP:
                    e = e.receiver
                if not (isinstance(e, N.Intrinsic) and e.name == "range_value"):
                    return self.as_items(e)
                e = N.MethodCall(e, "iter", [])
            e.as_list = True
            made = self.chain(e)
            return made if made is not None and self.clear(made.ty) else None
        return self.as_items(e)

    @staticmethod
    def methods_of(e: Any) -> list[str]:
        out = []
        while isinstance(e, N.MethodCall) and e.method in _STAGES:
            out.append(e.method)
            e = e.receiver
        return out

    def finish(self, e: N.MethodCall, item: N.UIRType, x: str, body: tuple, given: tuple, any_order: bool) -> Any:
        """The function of a whole chain, by what ends it."""
        (lines, inside, closing), (params, args, holes) = body, given
        T, asked, method = self.text(item), getattr(e, "wanted", None) or getattr(e, "fish", None), "list" if getattr(e, "as_list", False) and e.method not in _ENDS else e.method
        told = _closure(e.args[-1]) if e.args else None
        hole, gives, final = "", None, None
        if method in ("any", "all", "find", "position", "find_map", "partition", "max_by_key", "min_by_key", "max_by", "min_by"):
            if told is None or told[1] is None:
                raise _Unknown(f"{method} with a function that is not written there")
            names, does = told
            if method in ("max_by", "min_by"):
                from universal_migrator.uir.frontends.rust_chains import _compared

                keys = _compared(names, does, one := f"um_one{self.count}")
                if keys is None or len(keys) != 1 or keys[0][1]:
                    raise _Unknown(f"{method} with this comparison")
                names, does, method = [one], keys[0][0], method + "_key"
            kinds = self.bound(names[0], item)
            gives = self.type_of(does, kinds)
            does = self.got
            if not self.clear(gives):
                return None
            for n, t in self.caught(does, kinds).items():
                self.take(n, t, params, args)
            hole = f"um_hole_{self.count}_e"
            self.count += 1
            holes[hole] = does
            inside.append(self.binding(names[0], x, item))
        if method in ("list", "collect"):
            into = asked if method == "collect" else N.t_list(item)
            if into is None or into.kind == "any":
                return None
            if into.kind == "list":
                lines.append(f"let mut out: Vec<{T}> = Vec::new();")
                inside.append(f"out.push({x});")
                final = N.t_list(item)
                if into.params and self.clear(into) and into != final:
                    if not (into.params[0].is_int and item.is_int):
                        raise _Unknown(f"collect of {self.types.name(item)} into {self.types.name(into)}")
                    lines[-1], inside[-1], final = f"let mut out: {self.text(into)} = Vec::new();", self.fits(x, item, into.params[0]) + f"out.push({x} as {self.text(into.params[0])});", into
                final = N.UIRType("list", final.params, bits=into.bits)
                out = self.text(final)
            elif into.kind == "bytes":
                lines.append("let mut out: Vec<u8> = Vec::new();")
                inside.append(f"out.push({x});")
                out, final = "Vec<u8>", N.T_BYTES
            elif into.kind == "str":
                lines.append("let mut out: String = String::new();")
                inside.append(f"out.push({x});" if item.kind == "i64" else f"out.push_str(&{x});")
                out, final = "String", N.T_STR
                if item != N.T_STR and not (item.kind == "i64" and item.bits == N.T_LETTER.bits):
                    raise _Unknown(f"a String of {self.types.name(item)}")
            elif into.kind == "dict" and into.bits == SET:
                final = N.UIRType("dict", (item, N.T_BOOL), name=into.name, bits=SET)
                out = self.text(final)
                lines.append(f"let mut out: {out} = {out.split('<')[0]}::new();")
                inside.append(f"out.insert({x}, true);")
            elif into.kind == "dict" and item.name.startswith("Tuple_") and len(kinds := [f.ty for f in self.types.records[item.name].fields]) == 2:
                final = into if self.clear(into) else N.UIRType("dict", tuple(kinds), name=into.name)
                out = self.text(final)
                lines.append(f"let mut out: {out} = {out.split('<')[0]}::new();")
                casts = [f" as {self.text(w)}" if w.is_int and w.kind != t.kind else "" for t, w in zip(kinds, final.params, strict=True)]
                inside += [self.fits(f"{x}.um_{at}", t, w) for at, (t, w) in enumerate(zip(kinds, final.params, strict=True)) if casts[at]]
                inside.append(f"out.insert({x}.um_0{casts[0]}, {x}.um_1{casts[1]});")
            else:
                raise _Unknown(f"collect into a {into.name or into.kind}")
            after = "return out;"
            any_order = any_order and into.kind == "dict"
        elif method in ("sum", "product"):
            into = asked if asked is not None and asked.is_numeric else item
            if not item.is_numeric:
                raise _Unknown(f"{method} of {self.types.name(item)}")
            out, final = self.text(into), into
            start = "0" if method == "sum" else "1"
            lines.append(f"let mut out: {out} = {start}{'.0' if into.kind == 'f64' else ''};")
            inside.append(self.fits(x, item, into) if into.is_int and into.kind != item.kind else "")
            inside.append(f"out {'+' if method == 'sum' else '*'}= {x}{f' as {out}' if into.kind != item.kind else ''};")
            after, any_order = "return out;", any_order and into.is_int
        elif method == "count":
            out, final, after = "usize", _USIZE, "return out;"
            lines.append("let mut out: usize = 0;")
            inside.append("out += 1;")
        elif method in ("any", "all"):
            out, final, after, self.stop = "bool", N.T_BOOL, f"return {'false' if method == 'any' else 'true'};", self.stop
            inside.append(f"if {'' if method == 'any' else '!'}{hole} {{ return {'true' if method == 'any' else 'false'}; }}")
        elif method in ("find", "next", "find_map"):
            if isinstance(e.receiver, (N.Var, N.FieldAccess)):   # the next call would have to go on from here
                raise ValueError(f"{_FAIL}{method} of an iterator that is kept in a variable")
            kept = self.inner(gives) if method == "find_map" else item
            out, final, after, any_order = f"Option<{self.text(kept)}>", self.option(kept), "return None;", False
            inside.append(f"let um_g: {out} = {hole}; if um_g.um_some {{ return um_g; }}" if method == "find_map" else f"if {hole} {{ return Some({x}); }}" if hole else f"return Some({x});")
        elif method == "position":
            out, final, after, any_order = "Option<usize>", self.option(_USIZE), "return None;", False
            lines.append("let mut um_p: usize = 0;")
            inside.append(f"if {hole} {{ return Some(um_p); }} um_p += 1;")
        elif method == "nth":
            out, final, after, any_order = f"Option<{T}>", self.option(item), "return None;", False
            params.append("um_nth: usize")
            args.append(as_kind(e.args[0], _USIZE))
            lines.append("let mut um_p: usize = 0;")
            inside.append(f"if um_p == um_nth {{ return Some({x}); }} um_p += 1;")
        elif method in ("last", "max", "min", "max_by_key", "min_by_key"):
            out, final, after = f"Option<{T}>", self.option(item), "return out;"
            lines.append(f"let mut out: Option<{T}> = None;")
            by = x
            if method.endswith("_key"):
                any_order = False
                lines.append(f"let mut um_best: Option<{self.text(gives)}> = None;")
                inside.append(f"let um_g: {self.text(gives)} = {hole};" + (" if um_g != um_g { panic!(\"called `Option::unwrap()` on a `None` value\"); }" if gives.kind == "f64" else ""))
                by = "um_g"
            held = "um_best" if by == "um_g" else "out"
            better = {"last": "", "max": f"{by} >= {held}.um_value", "min": f"{by} < {held}.um_value"}[method.split("_")[0]]
            put = f"out = Some({x});" + (f" um_best = Some({by});" if by == "um_g" else "")
            inside.append(f"if !{held}.um_some || {better} {{ {put} }}" if better else put)
            any_order = any_order and method != "last"
        elif method == "fold":
            names, does = _closure(e.args[1]) or self.of_two(e.args[1]) or (None, None)
            if names is not None and isinstance(e.args[0], N.TupleLit) and self.sure and all(self.clear(i.ty) for i in e.args[0].items):
                e.args[0] = N.NewStruct(self.tuple([i.ty for i in e.args[0].items]).name, e.args[0].items)
                e.args[0].ty = N.t_struct(e.args[0].struct_name)
            if names is None or len(names) != 2 or not self.clear(e.args[0].ty):
                raise _Unknown("fold with this function")
            into = asked if asked is not None and asked.is_numeric and e.args[0].ty.is_numeric else e.args[0].ty
            kinds = {**self.bound(names[0], into), **self.bound(names[1], item)}
            gives = self.type_of(does, kinds)
            if into.is_int and gives.is_int and isinstance(e.args[0], N.Lit) and gives.kind != into.kind and asked is None:
                into = gives
                kinds.update(self.bound(names[0], into))
                self.type_of(does, kinds)
            does = as_kind(self.want(self.got, into), into)
            for n, t in self.caught(does, kinds).items():
                self.take(n, t, params, args)
            hole = f"um_hole_{self.count}_e"
            self.count += 1
            holes[hole] = does
            out, final, after, any_order = self.text(into), into, "return out;", False
            params.append(f"um_start: {out}")
            args.append(as_kind(e.args[0], into))
            lines.append(f"let mut out: {out} = um_start;")
            inside.append(self.binding(names[0], "out", into) + self.binding(names[1], x, item) + f"out = {hole};")
        elif method in ("partition", "unzip"):
            if method == "unzip":
                if not item.name.startswith("Tuple_") or len(self.types.records[item.name].fields) != 2:
                    raise _Unknown("unzip of these items")
                kinds = [f.ty for f in self.types.records[item.name].fields]
            else:
                kinds = [item, item]
            final = self.tuple([N.t_list(t) for t in kinds])
            out, after, any_order = self.text(final), "return (um_yes, um_no);", False
            lines.append(f"let mut um_yes: Vec<{self.text(kinds[0])}> = Vec::new(); let mut um_no: Vec<{self.text(kinds[1])}> = Vec::new();")
            inside.append(f"if {hole} {{ um_yes.push({x}); }} else {{ um_no.push({x}); }}" if hole else f"um_yes.push({x}.um_0); um_no.push({x}.um_1);")
        else:
            return None
        loop = " ".join(inside).replace(" STOP", " && !um_stop" if self.stop else "")
        text = (f"fn NAME({', '.join(params)}) -> {out} {{ {' '.join(lines)} {'let mut um_stop: bool = false; ' if self.stop else ''}"
                f"while um_i < um_n{' && !um_stop' if self.stop else ''} {{ {loop}{closing} }} {after} }}\n")
        self.count += 1
        return self.call(("chain", self.count), text, args, final, holes, "_um_list_sum_" if any_order else "")


def _place(e: Any) -> bool:
    """A variable, a field or an item: what a change stays in."""
    while isinstance(e, (N.FieldAccess, N.Index)):
        e = e.receiver
    return isinstance(e, N.Var)


def _shown(names: Any) -> str:
    return names if isinstance(names, str) else f"({', '.join(map(_shown, names))})"


_WRITTEN = dict.fromkeys(("i32", "i64", "u8", "u16", "u32", "u64", "f64", "bool", "str"), "")


def _open(e: Any) -> bool:
    """A number, or a list of numbers, that may still get another type."""
    return isinstance(e, N.Lit) and e.ty.is_int and not e.ty.bits or isinstance(e, N.ListLit) and any(_open(i) for i in e.items)


def _parses(e: Any) -> bool:
    return isinstance(e, N.MethodCall) and e.method == "parse" and not e.args and getattr(e, "fish", None) is None


def _bodies(mod: N.UIRModule) -> list[list]:
    return [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in (*s.methods, *s.static_methods))]


def _find_closures(late: _Late) -> None:
    """``let add = |x| x + 1;``. The variable goes away once nothing uses it."""
    seen: dict[str, int] = {}
    decls = [(body, d) for body in _bodies(late.mod) for d in walk(body) if isinstance(d, N.Decl)]
    for body, d in decls:
        if _closure(d.init) is not None and not d.name.startswith("um_fn_") and sum(o is body and x.name == d.name for o, x in decls) == 1:   # a name of its own
            late.count += 1
            old, d.name = d.name, f"um_fn_{late.count}"
            for n in walk(body):
                if isinstance(n, N.Var) and n.name == old:
                    n.name = d.name
                elif isinstance(n, N.Call) and n.callee == old:
                    n.callee = d.name
        seen[d.name] = seen.get(d.name, 0) + 1
    for body, d in decls:
        if _closure(d.init) is None:
            continue
        nodes = list(walk(body))
        if any(isinstance(n, N.Var) and n.name == d.name or isinstance(n, N.Call) and n.callee == d.name for n in nodes):
            if seen[d.name] == 1:
                late.closures[d.name] = d.init
        else:
            for part in [body, *(b for n in nodes for b in _inner(n) if isinstance(n, N.UIRStmt))]:
                part[:] = [st for st in part if st is not d]


def _texts_that_change(late: _Late) -> bool:
    """``s.pop()`` gives a letter and changes ``s``: here first the one and then the other, where nothing else in the statement uses ``s``."""
    found = False

    def of(st: Any) -> tuple | None:
        spot, held = None, [st.init if isinstance(st, N.Decl) else st.value if isinstance(st, N.Assign) else st.expr if isinstance(st, N.ExprStmt) else st]
        nodes = list(walk(held))
        for n in nodes:
            if isinstance(n, N.MethodCall) and (n.method, len(n.args)) in W.CHANGES and n.receiver.ty.kind == "str" and _plain(n.receiver) and not isinstance(n.receiver, N.Lit):
                if spot is not None:
                    return None
                spot = n
        if spot is None:
            return None
        root = spot.receiver
        while isinstance(root, (N.FieldAccess, N.Index)):
            root = root.receiver
        used = sum(isinstance(n, N.Var) and n.name == root.name for n in nodes)
        return (spot, root) if used == 1 and not (isinstance(st, N.Assign) and any(isinstance(n, N.Var) and n.name == root.name for n in walk(st.target))) else None

    def settle(body: list) -> None:
        nonlocal found
        i = 0
        while i < len(body):
            st = body[i]
            if isinstance(st, (N.Decl, N.Assign, N.ExprStmt, N.Print)) and (told := of(st)) is not None:
                spot, _ = told
                gives, then = W.CHANGES[spot.method, len(spot.args)]
                place = deepcopy(spot.receiver)
                new = N.Lit(N.T_STR, "") if not then else N.MethodCall(deepcopy(place), then, deepcopy(spot.args), N.T_STR)
                after = N.Assign(place, new)
                alone = isinstance(st, N.ExprStmt) and st.expr is spot
                if gives is None and not alone:
                    raise ValueError(f"{_FAIL}{spot.method} of a text inside of something else")
                if spot.args and not all(_plain(a) for a in spot.args) and gives is not None:
                    raise ValueError(f"{_FAIL}{spot.method} of a text at a place that is worked out")
                if alone and (gives is None or spot.method == "pop"):
                    body[i] = after
                else:
                    spot.method = gives
                    body.insert(i + 1, after)
                    i += 1
                found = True
            for part in _inner(st):
                settle(part)
            i += 1

    for body in _bodies(late.mod):
        settle(body)
    return found


def _must_be_there(late: _Late, body: list) -> bool:
    """``*m.get_mut(k).unwrap() = x``: there has to be a k already."""
    found = False
    for i, st in reversed(list(enumerate(body))):
        for part in _inner(st):
            found = _must_be_there(late, part) or found
        place = st.target if isinstance(st, N.Assign) else None
        if isinstance(place, N.Index) and getattr(place, "must", False) and late.clear(place.receiver.ty):
            place.must = False
            if place.receiver.ty.kind == "dict":
                if not _plain(place.receiver) or not _plain(place.index):
                    raise ValueError(f"{_FAIL}get_mut of something that is worked out")
                asked = N.MethodCall(deepcopy(place.receiver), "contains_key", [deepcopy(place.index)], N.T_BOOL)
                body.insert(i, N.If(N.Unary("!", asked, N.T_BOOL), [N.Throw("RuntimeError", N.Lit(N.T_STR, "called `Option::unwrap()` on a `None` value"))], []))
                found = True
    return found


def _changing_pairs(late: _Late, body: list) -> bool:
    """``for (k, v) in m.iter_mut()`` and ``for v in m.values_mut()``: ``v`` is written as the place in the map, or in the list."""
    from universal_migrator.uir.rust_rules import put_place

    found = False
    for i, st in enumerate(body):
        if isinstance(st, N.ForEach):
            of = st.iterable
            values = isinstance(of, N.MethodCall) and of.method == "values_mut" and not of.args
            if values:
                of = of.receiver
            if (values or getattr(st, "changes", False)) and late.clear(of.ty) and of.ty.kind in ("dict", "list"):
                if not _plain(of):
                    raise ValueError(f"{_FAIL}a loop that changes something without a name")
                late.count += 1
                key, found = f"um_key{late.count}", True
                if of.ty.kind == "dict":
                    ty = of.ty
                    if values:
                        put_place(st.body, st.var, N.Index(deepcopy(of), N.Var(key, ty.params[0]), ty.params[1]))
                    else:
                        parts, rest = st.body[:st.pairs], st.body[st.pairs:]
                        for d in parts:
                            put_place(rest, d.name, N.Var(key, ty.params[0]) if isinstance(d.init, N.Var) or getattr(d.init, "method", "") == "getKey" else N.Index(deepcopy(of), N.Var(key, ty.params[0]), ty.params[1]))
                        st.body[:] = rest
                    st.var, st.var_ty, st.iterable, st.over_map, st.changes = key, ty.params[0], late.keys_of(of), False, False
                    st.pairs = None
                else:
                    if not (of.ty.params and of.ty.params[0].name.startswith("Tuple_")):
                        raise ValueError(f"{_FAIL}a loop over pairs that are not in a map")
                    fields = late.types.records[of.ty.params[0].name].fields
                    parts, rest = st.body[:st.pairs], st.body[st.pairs:]
                    for d in parts:
                        at = int(d.init.method == "getValue")
                        put_place(rest, d.name, N.FieldAccess(N.Index(deepcopy(of), N.Var(key, N.T_I64), of.ty.params[0]), f"um_{at}", fields[at].ty))
                    body[i] = N.ForRange(key, N.T_I64, N.Lit(N.T_I64, 0), N.Intrinsic("list_len", [deepcopy(of)], N.T_I64), None, rest)
        for part in _inner(body[i]):
            found = _changing_pairs(late, part) or found
    return found


def _wants(late: _Late) -> None:
    """Tell each value what is asked for where it stands."""
    mod = late.mod
    takes = {f.name: [p.ty for p in f.params] for f in mod.functions}
    for s in mod.structs:
        for m in (*s.methods, *s.static_methods):
            takes.setdefault((s.name, m.name), [p.ty for p in m.params if p.name != "self"])
    for body, gives in [(mod.main_body, None), *((f.body, f.return_ty) for f in mod.functions), *((m.body, m.return_ty) for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        for n in walk(body):
            if isinstance(n, N.Decl) and n.init is not None and n.ty != N.T_ANY:
                n.init = late.want(n.init, n.ty)
            elif isinstance(n, N.Return) and n.value is not None and gives is not None and gives != N.T_ANY:
                n.value = late.want(n.value, gives)
            elif isinstance(n, N.Assign) and n.target.ty != N.T_ANY:
                n.value = late.want(n.value, n.target.ty)
            elif isinstance(n, (N.Call, N.MethodCall)):
                kinds = takes.get(n.callee if isinstance(n, N.Call) else (n.receiver.ty.name, n.method))
                if kinds and len(kinds) == len(n.args):
                    n.args = [late.want(a, t) for a, t in zip(n.args, kinds, strict=True)]
                elif isinstance(n, N.MethodCall) and n.args and n.receiver.ty.kind == "list" and n.receiver.ty.params and n.method in ("push", "push_back", "push_front", "insert", "contains"):
                    n.args[-1] = late.want(n.args[-1], n.receiver.ty.params[0])
                elif isinstance(n, N.MethodCall) and n.args and n.receiver.ty.kind == "dict" and len(n.receiver.ty.params) == 2 and n.method in ("insert", "get_or", "contains_key", "contains", "get", "get_mut", "remove"):
                    n.args = [as_kind(late.want(a, t), t) for a, t in zip(n.args, n.receiver.ty.params, strict=False)]
            elif isinstance(n, N.Index) and n.receiver.ty.kind == "dict" and late.clear(n.receiver.ty):
                n.index = as_kind(late.want(n.index, n.receiver.ty.params[0]), n.receiver.ty.params[0])
            elif isinstance(n, N.NewStruct) and n.struct_name in late.types.records and len(n.args) == len(late.types.records[n.struct_name].fields):
                n.args = [late.want(a, f.ty) for a, f in zip(n.args, late.types.records[n.struct_name].fields, strict=True)]


def own_names(mod: N.UIRModule, target: str) -> None:
    """``c.retries`` and ``c.retries(3)`` are two things in Rust and Java. Elsewhere a method may not have the name of a field."""
    if mod.source_lang != "rust" or target in ("rust", "java", "c"):
        return
    fields = {f.name for s in mod.structs for f in s.fields}
    records = {s.name: s for s in mod.structs}
    clash = {m.name for s in mod.structs for m in (*s.methods, *s.static_methods) if m.name in fields}
    if not clash:
        return
    taken = fields | {m.name for s in mod.structs for m in (*s.methods, *s.static_methods)}
    named = {}
    for name in sorted(clash):
        named[name] = f"{name}_of"
        while named[name] in taken:
            named[name] += "_"
        taken.add(named[name])
    for s in mod.structs:   # all of them, as they may stand in for one another
        for m in (*s.methods, *s.static_methods):
            m.name = named.get(m.name, m.name)
    for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants]):
        if isinstance(n, N.MethodCall) and n.receiver.ty.name in records:
            n.method = named.get(n.method, n.method)
        elif isinstance(n, N.StaticCall) and n.owner in records:
            n.method = named.get(n.method, n.method)


def _signed_counters(mod: N.UIRModule) -> None:
    """A counter without a sign cannot go below zero, and that of ``0..=255u8`` not above its end: both loops would never stop."""
    def wide(e: Any) -> Any:
        if isinstance(e, N.Binary) and e.op == "-" and isinstance(e.right, N.Lit):   # the last one of (0..n).rev()
            return N.Binary("-", N.Cast(e.left, N.T_I64), N.Lit(N.T_I64, e.right.value), N.T_I64)
        return N.Lit(N.T_I64, e.value) if isinstance(e, N.Lit) else N.Cast(e, N.T_I64)

    for n in list(walk([mod.structs, mod.functions, mod.main_body])):
        if not isinstance(n, N.ForRange) or n.var_ty.kind not in ("u8", "u16", "u32", "u64"):
            continue
        down = isinstance(n.step, N.Lit) and n.step.value < 0
        if down or (n.inclusive and n.var_ty.kind in ("u8", "u16")):
            name, kind = n.var, n.var_ty
            n.var, n.var_ty, n.start, n.stop = f"um_at_{name}", N.T_I64, wide(n.start), wide(n.stop)
            n.body.insert(0, N.Decl(name, kind, N.Cast(N.Var(n.var, N.T_I64), kind)))


def _without_marks(mod: N.UIRModule) -> None:
    """The keys of a BTreeMap have been put in order where that shows. What is left has no order that a program can rely on."""
    def plain(ty: N.UIRType) -> N.UIRType:
        params = tuple(map(plain, ty.params))
        return replace(ty, params=params, name="" if ty.kind == "dict" else ty.name) if params != ty.params or (ty.kind == "dict" and ty.name) else ty

    for n in walk([mod.constants, mod.structs, mod.functions, mod.main_body]):
        for name, v in list(vars(n).items()) if hasattr(n, "__dict__") else ():
            if isinstance(v, N.UIRType) and (new := plain(v)) is not v:
                setattr(n, name, new)
    mod.key_order = "unknown"


def _pairs_of_a_list(loop: N.ForEach, fields: list) -> None:
    """``for (a, b) in x`` where x is a list after all, and not a map."""
    def change(e):
        if isinstance(e, N.MethodCall) and e.method in ("getKey", "getValue") and isinstance(e.receiver, N.Var) and e.receiver.name == loop.var:
            at = int(e.method == "getValue")
            return N.FieldAccess(e.receiver, f"um_{at}", fields[at].ty)
        return e

    _rewrite(loop.body, change)
    loop.over_map = False


def _steps_of_its_own(late: _Late, loop: N.ForEach) -> bool:
    """A loop over a record with ``impl Iterator``: ``next`` until it gives None."""
    gives = next(m.return_ty for m in late.types.records[loop.iterable.ty.name].methods if m.name == "next")
    if gives.name not in late.types.records:
        return False
    late.count += 1
    over, step = N.Var(f"um_over{late.count}", loop.iterable.ty), N.Var(f"um_step{late.count}", gives)
    inner = late.inner(gives)
    made = [N.Decl(over.name, over.ty, loop.iterable), N.While(N.Lit(N.T_BOOL, True), [
        N.Decl(step.name, gives, N.MethodCall(over, "next", [], gives)), N.If(N.Unary("!", N.FieldAccess(step, "um_some", N.T_BOOL), N.T_BOOL), [N.Break()], []),
        N.Decl(loop.var, inner, N.FieldAccess(step, "um_value", inner)), *loop.body])]
    for body in _bodies(late.mod):
        for part in [body, *(b for n in walk(body) if isinstance(n, N.UIRStmt) for b in _inner(n))]:
            for i, st in enumerate(part):
                if st is loop:
                    part[i:i + 1] = made
                    return True
    return False


def settle_rust_library(mod: N.UIRModule) -> None:
    """Runs when the types are inferred, again and again: one call that is settled may give the next its types."""
    from universal_migrator.uir.frontends.rust_tuples import settle_tuples
    from universal_migrator.uir.rust_rules import settle_containers_of_rust
    from universal_migrator.uir.typecheck import TypeInferencer, infer_types

    if mod.source_lang != "rust":
        return

    def infer() -> None:   # what has no type yet says so, and is not taken for an i64
        seen = TypeInferencer(mod)
        seen.open = True
        seen.run()

    from universal_migrator.uir.rust_rules import _make_parse_fn

    for kind in sorted({n.callee.removeprefix("_um_rust_parse_") for n in walk([mod.functions, mod.structs, mod.main_body, mod.constants]) if isinstance(n, N.Call) and n.callee.startswith("_um_rust_parse_")}):
        _make_parse_fn(mod, kind)
    empty = {s.name for s in mod.structs if not s.fields and not s.bases or not s.fields and s.name not in getattr(mod, "traits", ())}
    names = {d.name for d in walk([mod.functions, mod.structs, mod.main_body]) if isinstance(d, N.Decl)}
    for part in (mod.functions, mod.structs, mod.main_body):   # a value of ``struct Unit;``
        _rewrite(part, lambda e: N.NewStruct(e.name, []) if isinstance(e, N.Var) and e.name in empty and e.name not in names else e)
    infer()
    late = _Late(mod)
    for _ in range(40):
        late.start()
        late.why = ""
        before = late.count
        _wants(late)
        _find_closures(late)
        changed = [_texts_that_change(late)]
        for body in _bodies(mod):
            changed[0] = _changing_pairs(late, body) or changed[0]
            changed[0] = _must_be_there(late, body) or changed[0]
        late.lifted([mod.functions, mod.structs, mod.main_body])

        def change(e, changed=changed):
            if isinstance(e, N.UIRExpr):
                made = late.settle_value(e)
                changed[0] = changed[0] or made is not e
                return made
            return e

        settle_containers_of_rust(mod)
        if settle_demands(mod):
            infer()
        for n in walk([mod.functions, mod.structs, mod.main_body]):
            if isinstance(n, N.Decl) and n.ty.kind == "tuple" and n.init is not None and n.init.ty.kind == "struct":
                n.ty = n.init.ty
        loops = [n for n in walk([mod.functions, mod.structs, mod.main_body]) if isinstance(n, N.ForEach)]
        letters_of(mod)
        for n in loops:
            of = n.iterable
            if of.ty.kind == "struct" and (st := late.types.records.get(of.ty.name)) is not None and any(m.name == "next" for m in st.methods):
                changed[0] = _steps_of_its_own(late, n) or changed[0]
                continue
            if n.var_ty.kind in ("any", "tuple") and of.ty.kind == "list" and late.clear(of.ty):
                n.var_ty = of.ty.params[0]
            if of.ty.kind == "list" and of.ty.params and of.ty.params[0].name.startswith("Tuple_") and not isinstance(of, N.Intrinsic):
                _pairs_of_a_list(n, late.types.records[of.ty.params[0].name].fields)
            while isinstance(of, N.MethodCall) and of.method in _NO_STEP and not of.args:
                of = of.receiver
            if of.ty.kind == "dict" and (of.ty.bits == SET or of.ty.name == SORTED) and late.clear(of.ty) and (of.ty.bits == SET or n.over_map):
                n.iterable, n.over_map, n.var_ty = late.keys_of(of), False, of.ty.params[0]
            if (isinstance(n.iterable, N.MethodCall) and n.iterable.method in _STAGES and not all(m in _NO_STEP for m in late.methods_of(n.iterable))) or (
                    isinstance(n.iterable, N.Intrinsic) and n.iterable.name == "range_value"):
                n.iterable = N.MethodCall(n.iterable, "iter", []) if isinstance(n.iterable, N.Intrinsic) else n.iterable
                n.iterable.as_list = True
        for part in (mod.structs, mod.functions, mod.main_body):
            changed[0] = _put_all(part) or changed[0]
            _rewrite(part, change)
        late.flush()
        if not changed[0] and late.count == before:
            if late.sure:
                break
            late.sure = True   # nothing says more about the numbers that are left
        infer()
        settle_tuples(mod, last=False)
        infer()
    if any(isinstance(n, N.Decl) and getattr(n.init, "heap", False) and n.ty.bits != HEAP for n in walk([mod.functions, mod.structs, mod.main_body])):
        raise ValueError(f"{_FAIL}a BinaryHeap whose type is not known")
    _without_marks(mod)
    _signed_counters(mod)
    infer_types(mod)
    for n in walk([mod.structs, mod.functions, mod.main_body]):
        if isinstance(n, N.TupleLit):
            raise ValueError(f"{_FAIL}a tuple whose type is not written down")
        if (isinstance(n, N.Call) and n.callee == "Some") or (isinstance(n, N.Var) and n.name == "None"):
            raise ValueError(f"{_FAIL}Some or None whose type is not written down")
    if late.why and any(isinstance(n, N.Intrinsic) and n.name.startswith("unparsed:") for n in walk([mod.structs, mod.functions, mod.main_body])):
        raise ValueError(f"{_FAIL}{late.why}")
