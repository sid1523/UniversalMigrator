"""Families of classes and typed errors, written with what every target has: records, functions and conditions.

A frontend leaves what it read on the class (``bases``) and on its methods (``abstract``, ``virtual``, ``override``), a call of the
class above as ``super``, and a handler as a condition ``error_is(kind, name)``. This runs before the types are inferred.

* The classes of one family become one record that knows which class it is. A method that several of them define picks its code by that.
* An error is thrown with the name of its class. A handler compares names; which names it takes is known from the program and
  from the table below. An error that the target raised itself has no name. Where a handler for a library's error might or might not
  take it, or reads its message, the program stops, since the source language could have done something else.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import fields
from typing import Any

from universal_migrator.uir import nodes as N

_FAIL = "source uses constructs this engine does not model: "
_PY = {"ValueError": "Exception", "TypeError": "Exception", "RuntimeError": "Exception", "NotImplementedError": "RuntimeError", "ArithmeticError": "Exception",
       "ZeroDivisionError": "ArithmeticError", "OverflowError": "ArithmeticError", "LookupError": "Exception", "IndexError": "LookupError",
       "KeyError": "LookupError", "OSError": "Exception", "AssertionError": "Exception"}
_JAVA = {"Exception": "Throwable", "RuntimeException": "Exception", "IllegalArgumentException": "RuntimeException", "NumberFormatException": "IllegalArgumentException",
         "IllegalStateException": "RuntimeException", "ArithmeticException": "RuntimeException", "IndexOutOfBoundsException": "RuntimeException",
         "ArrayIndexOutOfBoundsException": "IndexOutOfBoundsException", "StringIndexOutOfBoundsException": "IndexOutOfBoundsException", "NullPointerException": "RuntimeException",
         "UnsupportedOperationException": "RuntimeException", "ClassCastException": "RuntimeException", "NoSuchElementException": "RuntimeException", "IOException": "Exception"}
_CS = {"SystemException": "Exception", "ApplicationException": "Exception", "InvalidOperationException": "SystemException", "ArgumentException": "SystemException",
       "NotSupportedException": "SystemException", "NotImplementedException": "SystemException", "FormatException": "SystemException", "ArithmeticException": "SystemException",
       "DivideByZeroException": "ArithmeticException", "OverflowException": "ArithmeticException", "IndexOutOfRangeException": "SystemException",
       "KeyNotFoundException": "SystemException", "InvalidCastException": "SystemException", "NullReferenceException": "SystemException",
       "ArgumentNullException": "ArgumentException", "ArgumentOutOfRangeException": "ArgumentException"}
_CPP = {"runtime_error": "exception", "logic_error": "exception", "range_error": "runtime_error", "overflow_error": "runtime_error", "underflow_error": "runtime_error",
        "invalid_argument": "logic_error", "domain_error": "logic_error", "length_error": "logic_error", "out_of_range": "logic_error"}
_JS = dict.fromkeys(("RangeError", "TypeError", "SyntaxError", "ReferenceError", "EvalError", "URIError"), "Error")
ERRORS = {"python": _PY, "java": _JAVA, "csharp": _CS, "cpp": _CPP, "javascript": _JS, "typescript": _JS}
# These take whatever a program of that language can raise by itself.
BROAD = {"python": {"Exception"}, "java": {"Throwable", "Exception", "RuntimeException"}, "csharp": {"Exception", "SystemException"}, "cpp": {"exception"},
         "javascript": {"Error"}, "typescript": {"Error"}}
# What they say is not only the text they were given.
_OTHER_TEXT = {"csharp": {"ArgumentNullException", "ArgumentOutOfRangeException"}, "python": {"KeyError", "OSError"}}
_MESSAGE = {"java": ("getMessage",), "cpp": ("what",), "csharp": ("Message",), "javascript": ("message",), "typescript": ("message",)}
# Above a class, these ask for nothing that is translated.
_HARMLESS = frozenset({"Object", "object", "Serializable", "Cloneable", "ICloneable", "Comparable", "IComparable", "IEquatable"})


POINTER = 1   # the ``bits`` of a class that std::unique_ptr or std::shared_ptr holds, until the classes are settled


def is_error(lang: str, name: str) -> bool:
    return name in ERRORS.get(lang, ()) or name in BROAD.get(lang, ())


def handled(kind: str, names: list[str]) -> N.UIRExpr:
    """The condition of one handler, for a frontend."""
    return N.Intrinsic("error_is", [N.Var(kind, N.T_STR), *(N.Lit(N.T_STR, n) for n in names)], N.T_BOOL)


def caught(body: list, clauses: list, final: list, number: int) -> N.TryCatch:
    """``clauses`` are (names, variable or None, statements)."""
    kind, text = f"_um_kind_{number}", f"_um_text_{number}"
    if len(clauses) == 1 and clauses[0][1]:
        text = clauses[0][1]
    chain: list = [N.Throw("rethrow", N.Lit(N.T_STR, ""))]
    for names, var, stmts in reversed(clauses):
        own = [N.Decl(var, N.T_STR, N.Var(text, N.T_STR)), *stmts] if var and var != text else list(stmts)
        chain = [N.If(handled(kind, names), own, chain)]
    return N.TryCatch(body, text, f"um:{kind}", chain, final)


def _walk(node):
    from universal_migrator.uir.closed import walk
    return walk(node)


def _bodies(mod: N.UIRModule) -> list[list]:
    return [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in (*s.methods, *s.static_methods))]


def _message_only(lang: str, body: list, name: str) -> bool:
    """Turn every use of a caught error into its message, and say whether something else was done with it. True if the message is read."""
    from universal_migrator.uir.closed import _rewrite

    words, fine, reads = _MESSAGE.get(lang, ()), set(), False

    def of(e) -> bool:
        return isinstance(e, N.Var) and e.name == name

    def read(e) -> bool:
        if lang in ("java", "cpp"):
            return isinstance(e, N.MethodCall) and e.method in words and not e.args and of(e.receiver)
        return isinstance(e, N.FieldAccess) and e.field_name in words and of(e.receiver)

    for node in _walk(body):
        if read(node):
            fine.add(id(node.receiver))
        elif lang == "python" and isinstance(node, N.Print):
            fine.update(id(a) for a in node.args if of(a))
        elif lang == "python" and isinstance(node, N.Cast) and node.target_ty == N.T_STR and of(node.expr):
            fine.add(id(node.expr))
        elif isinstance(node, N.Decl) and isinstance(node.init, N.Var) and "_um_text_" in node.init.name:
            fine.add(id(node.init))
    for node in _walk(body):
        if of(node):
            reads = True
            if id(node) not in fine:
                raise ValueError(f"{_FAIL}the caught error {name} used for something else than its message")
            node.ty = N.T_STR
    _rewrite(body, lambda e: e.receiver if read(e) else e.expr if isinstance(e, N.Cast) and e.target_ty == N.T_STR and of(e.expr) else e)
    return reads


def _leaves(body: list, loops: bool = False) -> bool:
    """Whether a statement goes out of ``body`` other than by an error."""
    for st in body:
        if isinstance(st, N.Return) or (not loops and isinstance(st, (N.Break, N.Continue))):
            return True
        inner = loops or isinstance(st, (N.While, N.ForRange, N.ForEach, N.Switch))
        for f in fields(st):
            part = getattr(st, f.name)
            if isinstance(part, list) and part and isinstance(part[0], N.UIRStmt) and _leaves(part, inner):
                return True
            if isinstance(st, N.Switch) and isinstance(part, list) and any(_leaves(getattr(c, "body", []), inner) for c in part):
                return True
    return False


def _finally(t: N.TryCatch) -> None:
    """What ``finally`` holds also runs when an error goes on to the caller. The part after a normal end is written by lir_uir."""
    if not t.finally_body:
        return
    if _leaves(t.try_body) or _leaves(t.catch_body) or _leaves(t.finally_body):
        raise ValueError(f"{_FAIL}finally around a return, break or continue")
    kind = t.catch_type[3:]
    if not (len(t.catch_body) == 1 and isinstance(t.catch_body[0], N.Throw)):
        t.try_body = [N.TryCatch(t.try_body, t.catch_var, t.catch_type, t.catch_body, [])]
        t.inner = t.try_body[0]
    t.catch_var, t.catch_type = f"{t.catch_var}_all", f"um:{kind}_all"
    t.catch_body = [*deepcopy(t.finally_body), N.Throw("rethrow", N.Lit(N.T_STR, ""))]


def _stop(why: str) -> list:
    return [N.Print([N.Lit(N.T_STR, why)], stderr=True), N.ExprStmt(N.Intrinsic("cli_exit", [N.Lit(N.T_I64, 70)], N.T_VOID))]


def _own_errors(mod: N.UIRModule) -> dict[str, str]:
    """The program's own error classes, each with the class above it. They only hand their message on."""
    lang, known, own = mod.source_lang, {s.name: s for s in mod.structs}, {}
    grown = True
    while grown:
        grown = False
        for s in mod.structs:
            above = next((b for b in s.bases if is_error(lang, b) or b in own), None)
            if above and s.name not in own:
                own[s.name], grown = above, True
    for name, above in own.items():
        s = known[name]
        if lang in ("javascript", "typescript"):   # this.name = "X" shows only when nothing catches it
            for m in s.methods:
                m.body = [b for b in m.body if not (isinstance(b, N.Assign) and isinstance(b.target, N.FieldAccess) and b.target.field_name == "name" and isinstance(b.value, N.Lit))]
            s.fields = [f for f in s.fields if f.name != "name" or (f.default is not None and not isinstance(f.default, N.Lit))]
        if s.fields or s.static_methods or len(s.bases) > 1 or any(not m.is_ctor for m in s.methods) or len(s.methods) > 1:
            raise ValueError(f"{_FAIL}{name}: an error with more than a message")
        for m in s.methods:
            call = m.body[0].expr if len(m.body) == 1 and isinstance(m.body[0], N.ExprStmt) else None
            if not (len(m.params) == 1 and m.params[0].default is None and isinstance(call, N.Call) and call.callee == "super" and len(call.args) == 1
                    and isinstance(call.args[0], N.Var) and call.args[0].name == m.params[0].name):
                raise ValueError(f"{_FAIL}{name}: an error whose constructor does more than hand its message on")
        if not s.methods and lang in ("java", "csharp", "cpp"):
            s.silent = True   # it can only be made without a message
    return own


def settle_errors(mod: N.UIRModule, target: str) -> None:
    lang = mod.source_lang
    if lang not in ERRORS:
        return
    own = _own_errors(mod)
    above = {**ERRORS[lang], **own}
    if any(n in ERRORS[lang] or n in BROAD[lang] for n in own):
        raise ValueError(f"{_FAIL}an error class with the name of one of the language")
    silent = {s.name for s in mod.structs if getattr(s, "silent", False)}
    mod.structs[:] = [s for s in mod.structs if s.name not in own]

    def line(name: str) -> list[str]:
        out = [name]
        while out[-1] in above:
            out.append(above[out[-1]])
        return out

    def known(name: str) -> bool:
        return name in above or name in BROAD[lang]

    nodes = [n for body in _bodies(mod) for n in _walk(body)]
    tries = [n for n in nodes if isinstance(n, N.TryCatch)]
    new = [t for t in tries if (t.catch_type or "").startswith("um:")]
    if (lang == "python" and target not in ("python", "cpp")) or new:   # one way for the whole program
        for i, t in enumerate(tries):
            if t not in new and (t.catch_type or t.catch_var):
                made = caught(t.try_body, [([t.catch_type or "Exception"], t.catch_var, t.catch_body)], t.finally_body, 1000 + i)
                t.catch_var, t.catch_type, t.catch_body = made.catch_var, made.catch_type, made.catch_body
                new.append(t)
    for t in new:
        _finally(t)
    throws = [n for n in nodes if isinstance(n, N.Throw)]
    thrown = {t.exc_type for t in throws}
    if lang == "python" and target == "java":
        dict_names = {
            p.name for f in mod.functions for p in f.params if p.ty.kind == "dict"
        } | {
            d.name for d in nodes if isinstance(d, N.Decl) and d.ty.kind == "dict"
        }
        list_names = {
            p.name for f in mod.functions for p in f.params if p.ty.kind == "list"
        } | {
            d.name for d in nodes if isinstance(d, N.Decl) and (d.ty.kind == "list" or isinstance(d.init, N.ListLit))
        } | {
            a.target.name for a in nodes if isinstance(a, N.Assign) and isinstance(a.target, N.Var) and isinstance(a.value, N.ListLit)
        }
        if any((isinstance(n, N.Index) and (n.receiver.ty.kind == "dict" or (isinstance(n.receiver, N.Var) and n.receiver.name in dict_names)))
               or (isinstance(n, N.Intrinsic) and n.name == "dict_get") for n in nodes):
            thrown.add("KeyError")
        if any((isinstance(n, N.Index) and (n.receiver.ty.kind == "list" or (isinstance(n.receiver, N.Var) and n.receiver.name in list_names)))
               or (isinstance(n, N.Intrinsic) and n.name in ("list_get", "list_pop")) for n in nodes):
            thrown.add("IndexError")
        if any(isinstance(n, N.Intrinsic) and n.name in ("str_to_int", "str_to_int_base", "str_to_float") for n in nodes):
            thrown.add("ValueError")
        if any((isinstance(n, N.Binary) and n.op in ("//", "%"))
               or (isinstance(n, N.Intrinsic) and n.name in ("fdiv", "fmod_py")) for n in nodes):
            thrown.add("ZeroDivisionError")
            thrown.add("OverflowError")
    if not new and lang == "python":
        if not tries or not thrown & own.keys():
            return
        raise ValueError(f"{_FAIL}an error of the program's own next to a handler that may or may not take it")
    for t in throws:
        name = t.exc_type
        if name == "rethrow" or (lang == "cpp" and name == "Exception"):
            continue
        if name in mod_struct_names(mod) or not known(name):
            raise ValueError(f"{_FAIL}an error of the type {name}")
        if name in silent and not (isinstance(t.message, N.Lit) and t.message.value is None):
            raise ValueError(f"{_FAIL}{name}: an error whose constructor does more than hand its message on")
        t.exc_type = f"um:{name}"
    speechless = {t.exc_type[3:] for t in throws if isinstance(t.message, N.Lit) and t.message.value is None} | (_OTHER_TEXT.get(lang, set()) & thrown)
    for t in throws:
        if isinstance(t.message, N.Lit) and t.message.value is None:
            t.message = N.Lit(N.T_STR, "")
    for t in [getattr(t, "inner", t) for t in new]:
        kind = t.catch_type[3:]

        def settle(chain: list, earlier: set[str], *, t=t, kind=kind) -> list:
            test = chain[0]
            if not (isinstance(test, N.If) and isinstance(test.cond, N.Intrinsic) and test.cond.name == "error_is"):
                return chain
            names = [a.value for a in test.cond.args[1:]]
            if bad := next((n for n in names if not known(n)), None):
                raise ValueError(f"{_FAIL}a handler for {bad}")
            takes = {n for n in thrown if known(n) and set(line(n)) & set(names)}
            broad = bool(set(names) & BROAD[lang])
            body = list(test.then_body)
            given = body[0].init if body and isinstance(body[0], N.Decl) else None
            name = body[0].name if isinstance(given, N.Var) and "_um_text_" in given.name else None if "_um_text_" in t.catch_var else t.catch_var
            reads = _message_only(lang, body, name) if name else False
            if reads and (silently := sorted((takes - earlier) & speechless)):
                raise ValueError(f"{_FAIL}the message of a {silently[0]} that was given none, or that adds to it")
            nameless = N.Binary("==", N.Var(kind, N.T_STR), N.Lit(N.T_STR, ""), N.T_BOOL)
            if broad:
                if reads or lang in ("javascript", "typescript"):   # there, few mistakes raise an error
                    body[:0] = [N.If(nameless, _stop("an error of the target language, whose message would differ"), [])]
                return body if set(names) & {"Throwable", "Exception", "exception", "Error"} else [N.If(_among(kind, takes | {""}), body, settle(test.else_body, earlier | takes))]
            rest = settle(test.else_body, earlier | takes)
            if any(n not in own for n in names):
                rest = [N.If(nameless, _stop("an error of the target language, which this handler may or may not take"), rest)]
            return [N.If(_among(kind, takes), body, rest)] if takes else rest

        t.catch_body = settle(t.catch_body, set())


def mod_struct_names(mod: N.UIRModule) -> set[str]:
    return {s.name for s in mod.structs}


def _among(kind: str, names: set[str]) -> N.UIRExpr:
    tests = [N.Binary("==", N.Var(kind, N.T_STR), N.Lit(N.T_STR, n), N.T_BOOL) for n in sorted(names)]
    made = tests[0]
    for test in tests[1:]:
        made = N.Binary("||", made, test, N.T_BOOL)
    return made


def _retype(node: Any, names: dict[str, str]) -> None:
    """Give every mention of a class of the family the name of its record."""
    def ty(t: N.UIRType) -> N.UIRType:
        if t.kind == "struct" and (t.name in names or t.bits == POINTER):
            return N.t_struct(names.get(t.name, t.name))
        return N.UIRType(t.kind, tuple(ty(p) for p in t.params), t.name) if t.params else t

    for item in _walk(node):
        for f in fields(item):
            value = getattr(item, f.name)
            if isinstance(value, N.UIRType):
                setattr(item, f.name, ty(value))


def _families(mod: N.UIRModule) -> list[list[N.UIRStruct]]:
    known = {s.name: s for s in mod.structs}
    group = {n: n for n in known}

    def root(n: str) -> str:
        while group[n] != n:
            n = group[n]
        return n

    for s in mod.structs:
        for b in s.bases:
            if b in known:
                group[root(s.name)] = root(b)
            elif b not in _HARMLESS:
                raise ValueError(f"{_FAIL}{s.name} is built on {b}, which is not part of the program")
    found: dict[str, list] = {}
    for s in mod.structs:
        found.setdefault(root(s.name), []).append(s)
    return [f for f in found.values() if len(f) > 1]


def settle_classes(mod: N.UIRModule, target: str) -> None:
    """One record for each family of classes."""
    lang = mod.source_lang
    if lang == "python" and not any(s.flat for s in mod.structs) and target in ("python", "cpp", "java", "csharp"):
        for s in mod.structs:   # and run the constructor of the class above by themselves
            for m in s.methods:
                m.body = [b for b in m.body if not (isinstance(b, N.ExprStmt) and isinstance(b.expr, N.Call) and b.expr.callee == "super")]
        return
    settle_getters(mod)
    families = _families(mod)
    for family in families:
        _merge(mod, family, lang)
    if lang == "cpp":
        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            _retype(part, {})
    for s in mod.structs:
        for m in s.methods:
            if m.abstract:
                m.body = [N.Throw("RuntimeError", N.Lit(N.T_STR, f"{m.name} has no code"))]
    mod.structs[:] = [s for s in mod.structs if not s.interface]
    if lang == "rust":   # its methods name the object among their parameters
        for s in mod.structs:
            for m in s.methods:
                if families and not any(p.name == "self" for p in m.params):
                    m.params.insert(0, N.UIRParam("self", N.t_struct(s.name)))
                    for n in _walk(m.body):
                        if isinstance(n, N.Var) and n.name == "this":
                            n.name = "self"


def settle_getters(mod: N.UIRModule) -> None:
    """Reading a property calls its method. That is decided by the name, so the name may mean nothing else in the program."""
    from universal_migrator.uir.closed import _locals, _rewrite

    found = {m.name: m for s in mod.structs for m in s.methods if m.getter}
    for name in list(found):
        stored = [f for s in mod.structs for f in s.fields if f.name == name]
        if stored and all(m.abstract for s in mod.structs for m in s.methods if m.name == name):
            for s in mod.structs:   # every class keeps it as a field
                s.methods = [m for m in s.methods if m.name != name]
            del found[name]
        elif stored or any(m.name == name and not m.getter for s in mod.structs for m in s.methods):
            raise ValueError(f"{_FAIL}{name}, which is a property in one class and something else in another")
    if not found:
        return
    known = {s.name: s for s in mod.structs}

    def inside(s: N.UIRStruct) -> set[str]:
        out, todo, seen = set(), [s.name], set()
        while todo:
            n = todo.pop()
            if n in known and n not in seen:
                seen.add(n)
                out |= {m.name for m in known[n].methods if m.getter}
                todo += known[n].bases
        return out

    def field(e):
        if isinstance(e, N.FieldAccess) and e.field_name in found:
            return N.MethodCall(e.receiver, e.field_name, [], found[e.field_name].return_ty)
        return e

    for node in _walk([mod.structs, mod.functions, mod.main_body]):
        if isinstance(node, (N.Assign, N.AugAssign)) and isinstance(node.target, (N.FieldAccess, N.Var)) and getattr(node.target, "field_name", getattr(node.target, "name", None)) in found:
            raise ValueError(f"{_FAIL}a property that is set")
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, field)
    if mod.source_lang == "csharp":
        for s in mod.structs:
            mine = inside(s)
            for m in s.methods:
                here = mine - _locals(m, m.body)
                _rewrite(m.body, lambda e, s=s, here=here: N.MethodCall(N.Var("this", N.t_struct(s.name)), e.name, [], found[e.name].return_ty)
                         if isinstance(e, N.Var) and e.name in here else e)


def _merge(mod: N.UIRModule, family: list[N.UIRStruct], lang: str) -> None:
    from universal_migrator.uir.closed import _rewrite

    known = {s.name: s for s in family}
    me = "self" if lang == "python" else "this"

    def above(name: str) -> list[str]:
        """The class and those above it, nearest first; classes before interfaces."""
        out, todo = [], [name]
        while todo:
            n = todo.pop(0)
            if n in known and n not in out:
                out.append(n)
                todo += known[n].bases
        return out

    if any(s.is_value for s in family):
        raise ValueError(f"{_FAIL}a struct that is copied, in a family of classes")
    for s in family:   # above() needs the class that is built on first
        s.bases.sort(key=lambda b: b in known and known[b].interface)
    top = next(s for s in family if not any(b in known for b in s.bases)).name
    taken = {m.name for s in mod.structs for m in (*s.methods, *s.static_methods, *s.fields)} | {f.name for f in mod.functions} | {s.name for s in mod.structs} | {n.name for b in _bodies(mod) for n in _walk(b) if isinstance(n, (N.Var, N.Decl))}
    this = N.Var(me, N.t_struct(top))
    counts = Counter(m.name for s in family for m in s.methods if not m.is_ctor)
    for s in family:
        if any(n > 1 for n in Counter(m.name for m in s.methods).values()):
            raise ValueError(f"{_FAIL}{s.name}: two methods or constructors with one name in a class that others are built on")
        chain = above(s.name)[1:]
        for m in s.methods:
            higher = [h for c in chain for h in known[c].methods if h.name == m.name and not h.is_ctor]
            if m.is_ctor or not higher:
                continue
            if lang == "csharp" and not m.override and not all(h.abstract and known[c].interface for c in chain for h in known[c].methods if h.name == m.name):
                raise ValueError(f"{_FAIL}{s.name}.{m.name} hides a method of the class above")
            if lang == "cpp" and not any(h.virtual for h in higher):
                raise ValueError(f"{_FAIL}{s.name}.{m.name} hides a method of the class above")
            if any(len(h.params) != len(m.params) or any(a.ty != b.ty for a, b in zip(h.params, m.params)) for h in higher) and lang not in ("python", "javascript"):
                raise ValueError(f"{_FAIL}{s.name}.{m.name} overrides a method that has other parameters")
        mine = {f.name for f in s.fields}
        if lang not in ("python", "javascript", "typescript") and (twice := mine & {f.name for c in chain for f in known[c].fields}):
            raise ValueError(f"{_FAIL}{s.name} has a second {min(twice)}, next to the one of the class above")
        if both := {f.name for x in family for f in x.fields} & counts.keys():
            raise ValueError(f"{_FAIL}{min(both)} is a field in one class and a method in another of the same family")
    types: dict[str, N.UIRType] = {}
    for s in family:
        for f in s.fields:
            if types.setdefault(f.name, f.ty) != f.ty:
                if N.T_ANY not in (types[f.name], f.ty):
                    raise ValueError(f"{_FAIL}{f.name} has two types in one family of classes")
                types[f.name] = f.ty if types[f.name] == N.T_ANY else types[f.name]
    if lang == "cpp":
        values = {s.name for s in family if any(s.name in above(o.name)[1:] for o in family) and not any(m.abstract for m in s.methods)}
        for item in _walk([mod.structs, mod.functions, mod.main_body]):
            ty = item.return_ty if isinstance(item, N.UIRFunc) else getattr(item, "ty", None) if isinstance(item, (N.Decl, N.UIRField)) or (isinstance(item, N.UIRParam) and not item.is_ref) else None
            while ty is not None and ty.params:
                ty = ty.params[-1]
            begun = getattr(item, "init", None)
            if isinstance(begun, N.NewStruct) and ty is not None and begun.struct_name == ty.name:
                continue
            if ty is not None and ty.kind == "struct" and ty.name in values and ty.bits != POINTER:
                raise ValueError(f"{_FAIL}a {ty.name} held by value, which cuts off what the classes built on it add")

    def code(name: str, method: str) -> str | None:
        """The class whose code runs when ``method`` is called on a ``name``."""
        return next((c for c in above(name) for m in known[c].methods if m.name == method and not m.is_ctor and not m.abstract), None)

    runs = {(s.name, m): code(s.name, m) for s in family for m in counts}   # before the methods get their new names
    lacks = {s.name for s in family if any(m.abstract and not runs[s.name, m.name] for c in above(s.name) for m in known[c].methods)}
    many = {m for m, n in counts.items() if n > 1 or any(x.abstract for s in family for x in s.methods if x.name == m)}

    def named(owner: str, method: str) -> str:
        name = f"{owner}_{method}"
        while name in taken:
            name += "_"
        return name

    def maker(name: str) -> N.UIRFunc | None:
        return next((m for m in known[name].methods if m.is_ctor), None)

    gives = {(s.name, m.name): any(isinstance(n, N.Return) and n.value is not None for n in _walk(m.body)) for s in family for m in s.methods}
    shapes = {m.name: m for s in reversed(family) for m in s.methods if not m.is_ctor}
    methods: list[N.UIRFunc] = []
    made: list[N.UIRFunc] = []
    for s in family:
        chain = above(s.name)[1:]
        parent = next((c for c in chain if not known[c].interface), None)

        def upward(e, chain=chain, s=s):
            if isinstance(e, N.MethodCall) and isinstance(e.receiver, N.Var) and e.receiver.name == "super":
                at = next((o for c in chain if (o := runs.get((c, e.method)))), None)
                if at is None:
                    raise ValueError(f"{_FAIL}{s.name} calls {e.method} of the class above, which has none")
                return N.MethodCall(N.Var(me, this.ty), named(at, e.method) if e.method in many else e.method, e.args, e.ty)
            return e

        for m in [*s.methods, *s.static_methods]:
            _rewrite(m.body, upward)
        for m in s.methods:
            if not m.is_ctor and not m.abstract:
                methods.append(m)
                if m.name in many:
                    m.name = named(s.name, m.name)
        own = maker(s.name)
        starts = [N.Assign(N.FieldAccess(N.Var(me, this.ty), f.name, f.ty), f.default) for f in s.fields if f.default is not None]
        calls = [n for n in _walk(own.body) if isinstance(n, N.Call) and n.callee == "super"] if own else []
        first = own.body[0] if own and own.body else None
        up = first.expr if isinstance(first, N.ExprStmt) and calls and first.expr is calls[0] else None
        if len(calls) != (up is not None):
            raise ValueError(f"{_FAIL}{s.name}: a constructor of the class above that is not called first")
        body = list(own.body[1:] if up else own.body) if own else []
        params = list(own.params) if own else []
        if parent:
            passes = own is None and lang in ("python", "javascript", "typescript")
            holder = next((c for c in above(parent) if maker(c)), None) if lang in ("python", "javascript", "typescript") else parent
            needs = maker(holder).params if holder and maker(holder) else []
            if passes:
                params = [N.UIRParam(p.name, p.ty, p.default, p.is_ref) for p in needs]
            args = up.args if up else [N.Var(p.name, p.ty) for p in params] if passes else []
            if len(args) != len(needs):
                raise ValueError(f"{_FAIL}{s.name}: the constructor of the class above called with {len(args)} values for {len(needs)}")
            if up or lang != "python" or own is None:
                call = [N.ExprStmt(N.MethodCall(N.Var(me, this.ty), named(parent, "init"), args, N.T_VOID))]
                body = [*starts, *call, *body] if lang == "csharp" else [*call, *starts, *body]
            else:
                body = [*starts, *body]
        else:
            body = [*starts, *body]
        if lang in ("cpp", "csharp", "java") and any(isinstance(n, N.Call) and n.callee in many for n in _walk(body)):
            raise ValueError(f"{_FAIL}{s.name}: a constructor that calls a method which another class overrides")
        if s.interface:
            continue
        methods.append(N.UIRFunc(named(s.name, "init"), params, N.T_VOID, body, making=True))
        if s.name in lacks:
            continue   # nothing can be made from it
        built = N.Var("made", this.ty)
        made.append(N.UIRFunc(f"new_{s.name}", [N.UIRParam(p.name, p.ty, p.default, p.is_ref) for p in params], this.ty, [
            N.Decl("made", this.ty, N.NewStruct(top, [N.Lit(N.T_I64, family.index(s) + 1)])),
            N.ExprStmt(N.MethodCall(built, named(s.name, "init"), [N.Var(p.name, p.ty) for p in params], N.T_VOID)),
            N.Return(N.Var("made", this.ty))]))
        if any(p.name == "made" for p in params) or made[-1].name in taken:
            raise ValueError(f"{_FAIL}the names made and new_{s.name} in one program")
    for name in sorted(many):
        ways: dict[str, list[int]] = {}
        for i, s in enumerate(family):
            if not s.interface and (at := runs[s.name, name]):
                ways.setdefault(at, []).append(i + 1)
        shape = shapes[name]
        body = []
        for at, kinds in ways.items():
            call = N.MethodCall(N.Var(me, this.ty), named(at, name), [N.Var(p.name, p.ty) for p in shape.params], shape.return_ty)
            test = None
            for k in kinds:
                one = N.Binary("==", N.FieldAccess(N.Var(me, this.ty), "class_number", N.T_I64), N.Lit(N.T_I64, k), N.T_BOOL)
                test = one if test is None else N.Binary("||", test, one, N.T_BOOL)
            nothing = shape.return_ty == N.T_VOID or (lang == "javascript" and shape.return_ty == N.T_ANY and not gives[at, name])
            ends = shape.return_ty == N.T_VOID or (nothing and not any(gives[c, name] for c in ways))
            body.append(N.If(test, [N.ExprStmt(call), *([N.Return(None)] if ends else [])] if nothing else [N.Return(call)], []))
        body.append(N.Throw("RuntimeError", N.Lit(N.T_STR, f"no code for {name}")))
        methods.append(N.UIRFunc(name, [N.UIRParam(p.name, p.ty, p.default, p.is_ref) for p in shape.params], shape.return_ty, body))
    number = N.UIRParam("class_number", N.T_I64)
    begin = N.UIRFunc(top, [number], N.T_VOID, [N.Assign(N.FieldAccess(N.Var(me, this.ty), "class_number", N.T_I64), N.Var("class_number", N.T_I64))], is_ctor=True)
    if lang == "python":
        begin.name = "__init__"
    statics: list[N.UIRFunc] = []
    static_map: dict[tuple[str, str], str] = {}
    static_counts = Counter(m.name for s in family for m in s.static_methods)
    for s in family:
        for m in s.static_methods:
            if static_counts[m.name] > 1:
                old_name = m.name
                m.name = named(s.name, m.name)
                static_map[(s.name, old_name)] = m.name
            statics.append(m)
    constants = [c for s in family for c in s.constants]
    if any(n > 1 for n in Counter([*(m.name for m in statics), *(c.name for c in constants)]).values()):
        raise ValueError(f"{_FAIL}a static member that two classes of one family have")
    if "class_number" in types:
        raise ValueError(f"{_FAIL}a field with the name class_number")
    record = N.UIRStruct(top, [N.UIRField("class_number", N.T_I64), *(N.UIRField(n, t) for n, t in types.items())], [begin, *methods], statics, constants)
    mod.structs[:] = [record if s is known[top] else s for s in mod.structs if s is known[top] or s.name not in known]
    mod.functions += made

    def build(e):
        if isinstance(e, N.NewStruct) and e.struct_name in known and not (e.struct_name == top and any(f.body and e is getattr(f.body[0], "init", None) for f in made)):
            if e.named_args or not any(f.name == f"new_{e.struct_name}" for f in made):
                raise ValueError(f"{_FAIL}a {e.struct_name} made in this way")
            return N.Call(f"new_{e.struct_name}", e.args, this.ty)
        if isinstance(e, N.StaticCall) and e.owner in known:
            e.method = static_map.get((e.owner, e.method), e.method)
            e.owner = top
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, build)
        _retype(part, dict.fromkeys(known, top))


__all__ = ["caught", "handled", "is_error", "settle_classes", "settle_errors"]
