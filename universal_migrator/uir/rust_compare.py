"""What Rust derives for tuples, lists, options and records: ``==``, ``<``, ``sort()``, ``contains(..)`` and ``{:?}``.

No two targets agree on these. ``==`` of two lists asks whether they are the same list in JavaScript, Java and C#, and no target orders
records. So each type that needs it gets small functions of its own, written in Rust from the shape of the type, and every target
translates those. A type whose rules are not known here (a float shown with ``{:?}``, an enum with data, a map) is refused.
"""
from __future__ import annotations

from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk

_FAIL = "source uses constructs this engine does not model: "
_ORDERS = {"<": ("less", False), "<=": ("less", True), ">": ("more", False), ">=": ("more", True)}

# Rust escapes what cannot be seen. Above ASCII that takes the tables of Unicode, so only blocks without such characters are let through.
_SHOWN_LETTER = '''
fn _um_show_code(c: i64, mark: i64) -> String {
    if c == mark { if mark == 34 { return "\\\\\\"".to_string(); } return "\\\\'".to_string(); }
    if c == 92 { return "\\\\\\\\".to_string(); }
    if c == 10 { return "\\\\n".to_string(); }
    if c == 13 { return "\\\\r".to_string(); }
    if c == 9 { return "\\\\t".to_string(); }
    if c == 0 { return "\\\\0".to_string(); }
    return "".to_string();
}
fn _um_show_plain(c: i64) -> bool {
    return (c >= 32 && c < 127) || (c > 160 && c < 768 && c != 173) || (c >= 1040 && c < 1104) || (c >= 12353 && c < 12439) || (c >= 12449 && c < 12539) || (c >= 19968 && c < 40957) || (c >= 128512 && c < 128592);
}
'''
_SHOWN_TEXT = '''
fn _um_show_text(text: &str) -> String {
    let mut out: String = String::new();
    out.push_str("\\"");
    for c in text.chars() {
        let code: i64 = c as i64;
        let told: String = _um_show_code(code, 34);
        if told.len() > 0 { out.push_str(&told); }
        else {
            if !_um_show_plain(code) { panic!("a character that Rust may escape in {{:?}}"); }
            out.push(c);
        }
    }
    out.push_str("\\"");
    return out;
}
'''
_SHOWN_CHAR = '''
fn _um_show_char(c: char) -> String {
    let code: i64 = c as i64;
    let told: String = _um_show_code(code, 39);
    if told.len() > 0 { return "'".to_string() + &told + "'"; }
    if !_um_show_plain(code) { panic!("a character that Rust may escape in {{:?}}"); }
    return "'".to_string() + &c.to_string() + "'";
}
'''


_SHOWN_FLOAT = '''
fn _um_show_float(x: f64, debug: bool) -> String {
    let s: String = um_py_float(x);
    if s == "nan" { return "NaN".to_string(); }
    if s == "inf" || s == "-inf" { return s; }
    let mut minus: bool = false;
    let mut few: bool = false;
    let mut after: bool = false;
    let mut dotted: bool = false;
    let mut digits: String = String::new();
    let mut count: i64 = 0;
    let mut point: i64 = -1;
    let mut power: i64 = 0;
    for c in s.chars() {
        let k: i64 = c as i64;
        if k == 45 { if after { few = true; } else { minus = true; } }
        else if k == 46 { point = count; dotted = true; }
        else if k == 101 { after = true; }
        else if k >= 48 && k <= 57 {
            if after { power = power * 10 + (k - 48); }
            else if count == 0 && k == 48 { if dotted { point -= 1; } }
            else { digits.push(c); count += 1; }
        }
    }
    let whole: bool = _um_float_point(&s) < 0;
    if whole { point = count; }
    if few { point -= power; } else { point += power; }
    let mut kept: i64 = 0;
    let mut at: i64 = 0;
    for c in digits.chars() { at += 1; if c as i64 != 48 { kept = at; } }
    let mut size: f64 = x;
    if minus { size = -x; }
    if point < kept && size > 1099511627776.0 && size < 4503599627370496.0 {
        let all: i64 = size as i64;
        let part: f64 = all as f64;
        let mut rest: f64 = size - part;
        at = point;
        while at < kept { rest = rest * 10.0; at += 1; }
        let below: i64 = rest as i64;
        let under: f64 = below as f64;
        if rest - under == 0.5 && below % 2 == 0 { digits = _um_float_up(&digits, kept); }
    }
    let mut out: String = String::new();
    if minus { out.push_str("-"); }
    if kept == 0 { out.push_str("0"); if debug { out.push_str(".0"); } return out; }
    let odd: bool = debug && (point > 16 || point < -3);
    at = 0;
    if odd {
        for c in digits.chars() { if at < kept { if at == 1 { out.push_str("."); } out.push(c); } at += 1; }
        out.push_str("e");
        out.push_str(&(point - 1).to_string());
        return out;
    }
    if point <= 0 {
        out.push_str("0.");
        while point < 0 { out.push_str("0"); point += 1; }
        point = -1;
    }
    for c in digits.chars() { if at < kept { if at == point { out.push_str("."); } out.push(c); } at += 1; }
    at = kept;
    while at < point { out.push_str("0"); at += 1; }
    if debug && point >= kept { out.push_str(".0"); }
    return out;
}
fn _um_float_up(digits: &str, kept: i64) -> String {
    let mut out: String = String::new();
    let mut at: i64 = 0;
    for c in digits.chars() {
        at += 1;
        if at == kept { let next: i64 = c as i64 - 48 + 1; out.push_str(&next.to_string()); } else { out.push(c); }
    }
    return out;
}
fn _um_float_point(s: &str) -> i64 {
    let mut at: i64 = 0;
    let mut found: i64 = -1;
    for c in s.chars() { if c as i64 == 46 { found = at; } at += 1; }
    return found;
}
'''


class _Unknown(Exception):
    pass


def _letter(ty: N.UIRType) -> bool:
    return ty.kind == "i64" and ty.bits == N.T_LETTER.bits


class _Maker:
    def __init__(self, mod: N.UIRModule) -> None:
        self.records = {s.name: s for s in mod.structs}
        self.made: dict[str, str] = {}
        self.stubs: dict[str, str] = {}

    def name(self, ty: N.UIRType) -> str:
        return "char" if _letter(ty) else ty.name if ty.kind == "struct" else "_".join([ty.kind, *(self.name(p) for p in ty.params)])

    def text(self, ty: N.UIRType) -> str:
        """The type as Rust writes it."""
        if _letter(ty):
            return "char"
        if ty.kind == "str":
            return "String"
        if ty.kind == "bytes":
            return "Vec<u8>"
        if ty.kind == "list" and ty.params:
            return f"Vec<{self.text(ty.params[0])}>"
        if ty.kind == "struct" and ty.name in self.records:
            if ty.name not in self.stubs:
                self.stubs[ty.name] = ""
                self.stubs[ty.name] = f"struct {ty.name} {{ " + ", ".join(f"{f.name}: {self.text(f.ty)}" for f in self.records[ty.name].fields) + " }\n"
            return ty.name
        if ty.is_int or ty.kind in ("bool", "f64"):
            return ty.kind
        if ty.kind == "dict" and len(ty.params) == 2:
            return f"HashMap<{self.text(ty.params[0])}, {self.text(ty.params[1])}>"
        raise _Unknown(f"a {ty.kind}")

    def fields(self, ty: N.UIRType, trait: str) -> list:
        """The fields, in order, of a tuple, or of a record that derives this."""
        record = self.records.get(ty.name)
        if record is None or not (ty.name.startswith(("Tuple_", "Reverse_")) or trait in getattr(record, "derives", ())):
            raise _Unknown(f"{ty.name}, which does not derive {trait}")
        return record.fields

    def at(self, ty: N.UIRType, path: str) -> N.UIRType:
        """The type of a field of a field."""
        for name in path.split(".")[1:]:
            ty = next((f.ty for f in self.records[ty.name].fields if f.name == name), None) if ty.name in self.records else None
            if ty is None:
                raise _Unknown(f"the field {name} of a cmp")
        return ty

    def put(self, name: str, make) -> str:
        if name not in self.made:
            self.made[name] = ""
            self.made[name] = make()
        return name

    def option(self, ty: N.UIRType) -> N.UIRType | None:
        return self.records[ty.name].fields[1].ty if ty.kind == "struct" and ty.name.startswith("Option_") and ty.name in self.records else None

    def of_each(self, ty: N.UIRType, trait: str, asked: Any) -> str:
        """What is asked of the parts of an enum, for the variant that it is."""
        kinds, tag, out = {f.name: f.ty for f in self.fields(ty, trait)}, self.records[ty.name].fields[0].name, ""
        for variant, number, parts, _ in self.records[ty.name].variants:
            if parts:
                out += f"    if a.{tag} == {number} {{\n" + "".join(asked(kinds[f"{variant}_{p}"], f"{variant}_{p}") for p in parts) + "    }\n"
        return out

    def same(self, ty: N.UIRType, a: str, b: str) -> str:
        if ty.is_int or ty.kind in ("bool", "f64", "str"):
            return f"{a} == {b}"
        name = "_um_same_" + self.name(ty)

        def make() -> str:
            head = f"fn {name}(a: &{self.text(ty)}, b: &{self.text(ty)}) -> bool {{\n"
            if (inner := self.option(ty)) is not None:
                return head + f"    if a.um_some != b.um_some {{ return false; }}\n    if !a.um_some {{ return true; }}\n    return {self.same(inner, 'a.um_value', 'b.um_value')};\n}}\n"
            if ty.kind in ("list", "bytes"):
                item = ty.params[0] if ty.kind == "list" else N.T_U8
                return head + ("    if a.len() != b.len() { return false; }\n    let mut i: usize = 0;\n    while i < a.len() {\n"
                               f"        if !({self.same(item, 'a[i]', 'b[i]')}) {{ return false; }}\n        i += 1;\n    }}\n    return true;\n}}\n")
            if getattr(self.records.get(ty.name), "variants", None) is not None:
                asked = self.of_each(ty, "PartialEq", lambda k, x: f"        if !({self.same(k, f'a.{x}', f'b.{x}')}) {{ return false; }}\n")
                return head + f"    if a.{self.records[ty.name].fields[0].name} != b.{self.records[ty.name].fields[0].name} {{ return false; }}\n{asked}    return true;\n}}\n"
            return head + "".join(f"    if !({self.same(f.ty, f'a.{f.name}', f'b.{f.name}')}) {{ return false; }}\n" for f in self.fields(ty, "PartialEq")) + "    return true;\n}\n"

        return f"{self.put(name, make)}({a}, {b})"

    def order(self, ty: N.UIRType, a: str, b: str, way: str = "less", same: str = "false") -> str:
        """Whether a comes before b (``less``) or after it (``more``); of two that are equal, ``same``."""
        if ty.kind == "bool":
            return f"(!{a} && {b})" if way == "less" else f"({a} && !{b})"
        if ty.is_int or ty.kind in ("f64", "str"):
            return f"{a} {'<' if way == 'less' else '>'} {b}"
        name = f"_um_{way}_" + self.name(ty)

        def make() -> str:
            head = f"fn {name}(a: &{self.text(ty)}, b: &{self.text(ty)}, same: bool) -> bool {{\n"
            if (inner := self.option(ty)) is not None:
                return head + (f"    if a.um_some != b.um_some {{ return {'b' if way == 'less' else 'a'}.um_some; }}\n    if !a.um_some {{ return same; }}\n"
                               f"    if {self.order(inner, 'a.um_value', 'b.um_value', way)} {{ return true; }}\n    if !({self.same(inner, 'a.um_value', 'b.um_value')}) {{ return false; }}\n    return same;\n}}\n")
            if ty.kind in ("list", "bytes"):
                item = ty.params[0] if ty.kind == "list" else N.T_U8
                return head + ("    let mut i: usize = 0;\n    while i < a.len() && i < b.len() {\n"
                               f"        if {self.order(item, 'a[i]', 'b[i]', way)} {{ return true; }}\n        if !({self.same(item, 'a[i]', 'b[i]')}) {{ return false; }}\n        i += 1;\n    }}\n"
                               f"    if a.len() != b.len() {{ return a.len() {'<' if way == 'less' else '>'} b.len(); }}\n    return same;\n}}\n")
            if (own := getattr(self.records.get(ty.name), "ordered", None)) is not None:   # impl Ord
                keys = [(self.at(ty, path), path, ("more" if way == "less" else "less") if down else way) for path, down in own]
            elif ty.name.startswith("Reverse_"):
                keys = [(f.ty, "." + f.name, "more" if way == "less" else "less") for f in self.fields(ty, "PartialOrd")]
            else:
                keys = []
            if keys:
                lost = "".join(f"    if a{p} != a{p} || b{p} != b{p} {{ panic!(\"called `Option::unwrap()` on a `None` value\"); }}\n" for k, p, _ in keys if k.kind == "f64")
                return head + lost + "".join(f"    if {self.order(k, f'a{p}', f'b{p}', to)} {{ return true; }}\n    if !({self.same(k, f'a{p}', f'b{p}')}) {{ return false; }}\n" for k, p, to in keys) + "    return same;\n}\n"
            if getattr(self.records.get(ty.name), "variants", None) is not None:
                tag = self.records[ty.name].fields[0].name
                asked = self.of_each(ty, "PartialOrd", lambda k, x: f"        if {self.order(k, f'a.{x}', f'b.{x}', way)} {{ return true; }}\n        if !({self.same(k, f'a.{x}', f'b.{x}')}) {{ return false; }}\n")
                return head + f"    if a.{tag} != b.{tag} {{ return a.{tag} {'<' if way == 'less' else '>'} b.{tag}; }}\n{asked}    return same;\n}}\n"
            return head + "".join(f"    if {self.order(f.ty, f'a.{f.name}', f'b.{f.name}', way)} {{ return true; }}\n    if !({self.same(f.ty, f'a.{f.name}', f'b.{f.name}')}) {{ return false; }}\n"
                                  for f in self.fields(ty, "PartialOrd")) + "    return same;\n}\n"

        return f"{self.put(name, make)}({a}, {b}, {same})"

    def sort(self, item: N.UIRType) -> str:
        """A stable merge sort of a list in its place."""
        name = "_um_sort_" + self.name(item)

        def make() -> str:
            if item.kind == "struct" and not item.name.startswith(("Tuple_", "Option_", "Reverse_")) and getattr(self.records.get(item.name), "ordered", None) is None:
                self.fields(item, "Ord")
            kind = self.text(item)
            return (f"fn {name}(v: &mut Vec<{kind}>) {{\n    let n: i64 = v.len() as i64;\n    let mut a: Vec<{kind}> = Vec::new();\n    let mut i: i64 = 0;\n"
                    "    while i < n { a.push(v[i as usize].clone()); i += 1; }\n    let mut width: i64 = 1;\n    while width < n {\n"
                    f"        let mut b: Vec<{kind}> = Vec::new();\n        let mut lo: i64 = 0;\n        while lo < n {{\n"
                    "            let mut mid: i64 = lo + width;\n            if mid > n { mid = n; }\n            let mut hi: i64 = lo + width * 2;\n            if hi > n { hi = n; }\n"
                    "            let mut l: i64 = lo;\n            let mut r: i64 = mid;\n            while l < mid || r < hi {\n                let mut right: bool = l >= mid;\n"
                    f"                if l < mid && r < hi {{ right = {self.order(item, 'a[r as usize]', 'a[l as usize]')}; }}\n"
                    "                if right { b.push(a[r as usize].clone()); r += 1; } else { b.push(a[l as usize].clone()); l += 1; }\n"
                    "            }\n            lo = hi;\n        }\n        a = b;\n        width = width * 2;\n    }\n"
                    "    i = 0;\n    while i < n { v[i as usize] = a[i as usize].clone(); i += 1; }\n}\n")

        return self.put(name, make)

    def has(self, item: N.UIRType) -> str:
        name = "_um_has_" + self.name(item)
        return self.put(name, lambda: (f"fn {name}(v: &Vec<{self.text(item)}>, x: &{self.text(item)}) -> bool {{\n    let mut i: usize = 0;\n    while i < v.len() {{\n"
                                       f"        if {self.same(item, 'v[i]', 'x')} {{ return true; }}\n        i += 1;\n    }}\n    return false;\n}}\n"))

    def show(self, ty: N.UIRType, a: str) -> str:
        """``{:?}``, a String."""
        if _letter(ty) or ty.kind == "str":
            self.put("_um_show_0", lambda: _SHOWN_LETTER)
            called = "_um_show_char" if _letter(ty) else "_um_show_text"
            return f"{self.put(called, lambda: _SHOWN_CHAR if _letter(ty) else _SHOWN_TEXT)}({'' if _letter(ty) else '&'}{a})"
        if ty.is_int or ty.kind == "bool":
            return f"{a}.to_string()"
        if ty.kind == "f64":
            self.put("_um_show_float", lambda: _SHOWN_FLOAT)
            return f"_um_show_float({a}, true)"
        name = "_um_show_" + self.name(ty)

        def put(text: str) -> str:
            return f'    out.push_str("{text}");\n'

        def make() -> str:
            head = f"fn {name}(a: &{self.text(ty)}) -> String {{\n    let mut out: String = String::new();\n"
            if (inner := self.option(ty)) is not None:
                return head + f'    if !a.um_some {{ return "None".to_string(); }}\n{put("Some(")}    out.push_str(&{self.show(inner, "a.um_value")});\n{put(")")}    return out;\n}}\n'
            if ty.kind in ("list", "bytes"):
                item = ty.params[0] if ty.kind == "list" else N.T_U8
                return head + (f"{put('[')}    let mut i: usize = 0;\n    while i < a.len() {{\n        if i > 0 {{ out.push_str(\", \"); }}\n        out.push_str(&{self.show(item, 'a[i]')});\n"
                               f"        i += 1;\n    }}\n{put(']')}    return out;\n}}\n")
            if ty.name.startswith("Result_") and (record := self.records.get(ty.name)) is not None:
                kinds = {f.name: f.ty for f in record.fields}
                good = f"        out.push_str(&{self.show(kinds['um_value'], 'a.um_value')});\n" if "um_value" in kinds else put("()")
                return head + (f"    if a.um_ok {{\n{put('Ok(')}{good}{put(')')}        return out;\n    }}\n{put('Err(')}"
                               f"    out.push_str(&{self.show(kinds['um_error'], 'a.um_error')});\n{put(')')}    return out;\n}}\n")
            if (record := self.records.get(ty.name)) is not None and getattr(record, "variants", None) is not None:
                self.fields(ty, "Debug")
                kinds, steps = {f.name: f.ty for f in record.fields}, ""
                for variant, tag, parts, close in record.variants:
                    steps += f"    if a.{record.fields[0].name} == {tag} {{\n" + put(variant + {"": "", ")": "(", "}": " {"}[close])
                    for k, p in enumerate(parts):
                        before = (", " if k else "") if close == ")" else ("," if k else "") + f" {p}: "
                        steps += (put(before) if before else "") + f"        out.push_str(&{self.show(kinds[f'{variant}_{p}'], f'a.{variant}_{p}')});\n"
                    steps += (put({")": ")", "}": " }"}[close]) if close else "") + "        return out;\n    }\n"
                return head + steps + "    return out;\n}\n"
            if ty.kind == "dict" and len(ty.params) == 2:
                key, value = ty.params
                pair = "" if ty.bits == -9 else f'{put(": ")}        out.push_str(&{self.show(value, "a[&k]")});\n'
                return head + (f"{put('{')}    let um_keys: Vec<{self.text(key)}> = um_keys_of(a);\n    let mut i: usize = 0;\n    while i < um_keys.len() {{\n        let k: {self.text(key)} = um_keys[i].clone();\n"
                               f"        if i > 0 {{ out.push_str(\", \"); }}\n        out.push_str(&{self.show(key, 'k')});\n{pair}        i += 1;\n    }}\n{put('}')}    return out;\n}}\n")
            fields = self.fields(ty, "Debug")
            record = self.records[ty.name]
            if ty.name.startswith("Reverse_"):
                parts, first, last = [("", fields[0])], "Reverse(", ")"
            elif getattr(record, "in_order", False):   # struct Metres(f64);
                parts = [("" if k == 0 else ", ", f) for k, f in enumerate(fields)]
                first, last = record.told[0] + "(", ")"
            elif ty.name.startswith("Tuple_"):
                parts = [("" if k == 0 else ", ", f) for k, f in enumerate(fields)]
                first, last = "(", ",)" if len(fields) == 1 else ")"
            else:
                parts = [((" " if k == 0 else ", ") + f"{told}: ", f) for k, (told, f) in enumerate(zip(record.told[1], fields, strict=True))]
                first, last = record.told[0] + (" {" if fields else ""), " }" if fields else ""
            return head + put(first) + "".join(put(before) * bool(before) + f"    out.push_str(&{self.show(f.ty, f'a.{f.name}')});\n" for before, f in parts) + put(last) * bool(last) + "    return out;\n}\n"

        return f"{self.put(name, make)}(&{a})"


    def positions(self, kinds: list[N.UIRType], ways: str) -> str:
        """The positions of the items in the order of their keys, the first list first. ``d`` turns a key round. Equal ones stay as they are."""
        name = "_um_order_" + "_".join(map(self.name, kinds)) + "_" + ways

        def make() -> str:
            params = ", ".join(f"k{i}: &Vec<{self.text(k)}>" for i, k in enumerate(kinds))
            steps = "".join(f"    if {self.order(k, f'k{i}[y as usize]', f'k{i}[x as usize]', 'less' if way == 'u' else 'more')} {{ return true; }}\n"
                            f"    if !({self.same(k, f'k{i}[y as usize]', f'k{i}[x as usize]')}) {{ return false; }}\n" for i, (k, way) in enumerate(zip(kinds, ways, strict=True)))
            given = ", ".join(f"k{i}" for i in range(len(kinds)))
            sure = "".join(f"    i = 0;\n    while i < n && n > 1 {{ if k{i}[i as usize] != k{i}[i as usize] {{ panic!(\"called `Option::unwrap()` on a `None` value\"); }} i += 1; }}\n"
                           for i, k in enumerate(kinds) if k.kind == "f64")
            return (f"fn {name}_before({params}, y: i64, x: i64) -> bool {{\n{steps}    return false;\n}}\nfn {name}({params}) -> Vec<i64> {{\n"
                    f"    let n: i64 = k0.len() as i64;\n    let mut a: Vec<i64> = Vec::new();\n    let mut i: i64 = 0;\n{sure}    i = 0;\n    while i < n {{ a.push(i); i += 1; }}\n"
                    "    let mut width: i64 = 1;\n    while width < n {\n        let mut b: Vec<i64> = Vec::new();\n        let mut lo: i64 = 0;\n        while lo < n {\n"
                    "            let mut mid: i64 = lo + width;\n            if mid > n { mid = n; }\n            let mut hi: i64 = lo + width * 2;\n            if hi > n { hi = n; }\n"
                    "            let mut l: i64 = lo;\n            let mut r: i64 = mid;\n            while l < mid || r < hi {\n                let mut right: bool = l >= mid;\n"
                    f"                if l < mid && r < hi {{ right = {name}_before({given}, a[r as usize], a[l as usize]); }}\n"
                    "                if right { b.push(a[r as usize]); r += 1; } else { b.push(a[l as usize]); l += 1; }\n"
                    "            }\n            lo = hi;\n        }\n        a = b;\n        width = width * 2;\n    }\n    return a;\n}\n")

        return self.put(name, make)


def _called(text: str) -> str:
    return text.split("(", 1)[0]


def _as_written(e, ty: N.UIRType) -> None:
    """``v == vec![1, 2]``: the numbers of the literal are of the type of the other side."""
    if isinstance(e, N.ListLit) and ty.kind == "list" and ty.params:
        e.ty, e.elem_ty = ty, ty.params[0]
        for k, i in enumerate(e.items):
            if isinstance(i, N.Lit) and i.ty.is_int and ty.params[0].is_int:
                e.items[k] = N.Lit(ty.params[0], i.value)
            else:
                _as_written(i, ty.params[0])


_PARSE_ERRORS = {   # what Display writes, and what {:?} does
    "cannot parse integer from empty string": "ParseIntError { kind: Empty }", "invalid digit found in string": "ParseIntError { kind: InvalidDigit }",
    "number too large to fit in target type": "ParseIntError { kind: PosOverflow }", "number too small to fit in target type": "ParseIntError { kind: NegOverflow }",
    "invalid float literal": "ParseFloatError { kind: Invalid }", "cannot parse float from empty string": "ParseFloatError { kind: Empty }",
    "provided string was not `true` or `false`": "ParseBoolError",
}
_SHOWN_ERROR = "fn _um_show_parse_error(t: &str) -> String {\n" + "".join(f'    if t == "{a}" {{ return "{b}".to_string(); }}\n' for a, b in _PARSE_ERRORS.items()) + "    return t.to_string();\n}\n"


def _errors_of_parse(mod: N.UIRModule, maker: Any) -> None:
    """``{:?}`` of what ``parse`` gives when it fails: the record keeps only the message, which Rust shows in another way."""
    told = getattr(mod, "failing", {})
    if not told and not any(isinstance(n, N.Call) and n.callee.startswith("_um_rust_parse_") for n in walk([mod.functions, mod.structs, mod.main_body])):
        return
    for body in [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        inits: dict[str, list] = {}
        for n in walk(body):
            if isinstance(n, (N.Decl, N.Assign)) and isinstance(getattr(n, "target", n), (N.Decl, N.Var)):
                value = n.init if isinstance(n, N.Decl) else n.value
                inits.setdefault(getattr(n, "target", n).name, []).append(value)

        def result(e: Any, inits: dict = inits) -> str:
            """Whose error this Result has: ``parse``, ``any``, ``own``, or ``?`` where nothing says it."""
            if isinstance(e, (N.Call, N.MethodCall, N.StaticCall)):
                name = e.callee if isinstance(e, N.Call) else e.method
                return "parse" if name.startswith("_um_rust_parse_") else told.get(name, "own")
            if isinstance(e, N.NewStruct):
                return "own"
            found = {result(i) for i in inits.get(e.name, ()) if i is not None and not isinstance(i, N.Lit)} if isinstance(e, N.Var) else set()
            return found.pop() if len(found) == 1 else "?"

        def error(e: Any, inits: dict = inits, result: Any = result) -> str:
            if isinstance(e, N.FieldAccess) and e.field_name == "um_error" and e.ty.kind == "str":
                return result(e.receiver)
            found = {error(i) for i in inits.get(e.name, ()) if i is not None} if isinstance(e, N.Var) else set()
            return "own" if found <= {"own"} else found.pop() if len(found) == 1 else "?"

        def change(e: Any, result: Any = result, error: Any = error) -> Any:
            if not (isinstance(e, N.MethodCall) and e.method == "in debug" and not e.args):
                return e
            of, whole = e.receiver, e.receiver.ty.name.startswith("Result_") and e.receiver.ty.name.endswith("_str")
            whose = result(of) if whole else error(of) if of.ty.kind == "str" else "own"
            if whose == "own":
                return e
            if whose != "parse":
                raise ValueError(f"{_FAIL}{{:?}} of an error whose kind is not known")
            maker.put("_um_show_parse_error", lambda: _SHOWN_ERROR)
            if not whole:
                return N.Call("_um_show_parse_error", [of], N.T_STR)
            name, value = f"_um_show_parsed_{of.ty.name}", next(f.ty for f in maker.records[of.ty.name].fields if f.name == "um_value")
            maker.put(name, lambda: (f'fn {name}(a: &{maker.text(of.ty)}) -> String {{\n    if a.um_ok {{ return "Ok(".to_string() + &{maker.show(value, "a.um_value")} + ")"; }}\n'
                                     '    return "Err(".to_string() + &_um_show_parse_error(&a.um_error) + ")";\n}\n'))
            return N.Call(name, [of], N.T_STR)

        _rewrite(body, change)


def settle_compared(mod: N.UIRModule) -> None:
    """Comparisons, sorts, searches and ``{:?}`` of what is not a number or a text, as calls of functions of their own."""
    if mod.source_lang != "rust":
        return
    from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
    from universal_migrator.uir.library import item_type
    from universal_migrator.uir.typecheck import infer_types

    maker = _Maker(mod)
    deep = {"struct", "list", "bytes", "dict", "set"}
    _errors_of_parse(mod, maker)

    def change(e):
        try:
            if isinstance(e, N.Binary) and e.op in ("==", "!=", *_ORDERS) and deep & {e.left.ty.kind, e.right.ty.kind}:
                if isinstance(e.right, N.ListLit):
                    _as_written(e.right, e.left.ty)
                elif isinstance(e.left, N.ListLit):
                    _as_written(e.left, e.right.ty)
                ty = e.left.ty
                if ty != e.right.ty:
                    raise _Unknown(f"operator {e.op} of a {ty.name or ty.kind} and a {e.right.ty.name or e.right.ty.kind}")
                if e.op in _ORDERS:
                    way, same = _ORDERS[e.op]
                    return N.Call(_called(maker.order(ty, "a", "b", way)), [e.left, e.right, N.Lit(N.T_BOOL, same)], N.T_BOOL)
                asked = N.Call(_called(maker.same(ty, "a", "b")), [e.left, e.right], N.T_BOOL)
                return asked if e.op == "==" else N.Unary("!", asked, N.T_BOOL)
            if isinstance(e, N.Call) and e.callee.startswith("_um_rust_order"):
                kinds = [item_type(a.ty) for a in e.args]
                return N.Call(maker.positions(kinds, e.callee[len("_um_rust_order_"):] or "u" * len(kinds)), e.args, N.t_list(N.T_I64))
            if not isinstance(e, N.MethodCall):
                return e
            ty = e.receiver.ty
            if e.method in ("sort", "sort_unstable") and not e.args and ty.kind == "list" and item_type(ty).kind in deep | {"bool"}:
                return N.Call(maker.sort(item_type(ty)), [e.receiver], N.T_VOID)
            if e.method == "contains" and len(e.args) == 1 and ty.kind == "list" and item_type(ty).kind in deep:
                item = item_type(ty)
                _as_written(e.args[0], item)
                if e.args[0].ty != item:
                    raise _Unknown(f"a search for a {e.args[0].ty.name or e.args[0].ty.kind} among {item.name or item.kind}")
                return N.Call(maker.has(item), [e.receiver, e.args[0]], N.T_BOOL)
            if e.method == "in debug" and not e.args and ty.kind == "f64":
                maker.put("_um_show_float", lambda: _SHOWN_FLOAT)
                return N.Call("_um_show_float", [e.receiver, N.Lit(N.T_BOOL, True)], N.T_STR)
            if e.method == "in debug" and not e.args and ty != N.T_ANY and not (ty.is_int and not _letter(ty)) and ty.kind != "bool":
                plain = maker.option(ty) or (item_type(ty) if ty.kind == "list" else None)
                if maker.option(ty) and not any(m.name == "um_debug" for m in maker.records[ty.name].methods):
                    plain = None
                if plain is not None and (ty.kind == "struct" or isinstance(e.receiver, (N.Var, N.FieldAccess))) and (plain.is_int and not _letter(plain) or plain.kind == "bool" and ty.kind == "struct"):
                    return e
                return N.Call(_called(maker.show(ty, "a")), [e.receiver], N.T_STR)
        except _Unknown as why:
            what = e.op if isinstance(e, N.Binary) else "sort by a key" if isinstance(e, N.Call) else "{:?}" if e.method == "in debug" else e.method
            raise ValueError(f"{_FAIL}{what} of {why}") from None
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
    if any(isinstance(n, N.UIRExpr) and n.ty == N.T_F64 for n in walk([mod.functions, mod.structs, mod.main_body])):
        maker.put("_um_show_float", lambda: _SHOWN_FLOAT)   # spell_values uses it, or takes it out
    if not maker.made:
        return
    made = parse_rust_to_uir("".join(maker.stubs[k] for k in sorted(maker.stubs)) + "".join(maker.made[k] for k in sorted(maker.made)))
    for s in made.structs:
        s.copies = getattr(maker.records.get(s.name), "copies", False)
    infer_types(made)

    def known(e):
        if isinstance(e, N.Call) and e.callee == "um_py_float":
            return N.Intrinsic("str_from_py_float", e.args, N.T_STR)
        if isinstance(e, N.Call) and e.callee == "um_keys_of":
            return N.Intrinsic("dict_keys", e.args, N.t_list(e.args[0].ty.params[0]))
        return e

    _rewrite(made.functions, known)
    mod.functions[:0] = made.functions
    infer_types(mod)

