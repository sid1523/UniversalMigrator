"use strict";
/* Python's objects, operators and built-in functions for programs lowered by pylower.py.
 * int is a number, or a BigInt outside the safe range; float is a PyFloat; str is a string; list is an array. */
const $ = exports;
const MAX = Number.MAX_SAFE_INTEGER;
const END = {};
$.END = END;
const nul = () => Object.create(null);
let ids = 1;

class PyType { constructor(name, bases, d) { this.name = name; this.bases = bases; this.d = d; this.meta = null; this.kind = null; this.miss = null; this.flags = nul(); this.subs = []; this.id = ids++; this.mro = linearize(this, bases); for (const b of bases) if (b instanceof PyType) b.subs.push(this); } }
class PyObj { constructor(c) { this.c = c; this.d = nul(); this.v = undefined; this.id = 0; } }
class PyFloat { constructor(v) { this.v = v; } }
class PyTuple { constructor(a, c) { this.a = a; this.c = c || T.tuple; this.d = null; } }
class PyDict { constructor(c) { this.c = c || T.dict; this.m = new Map(); this.chains = null; this.d = null; } }
class PySet { constructor(c) { this.c = c || T.set; this.m = new Map(); this.chains = null; this.d = null; } }
class PyBytes { constructor(a, c) { this.a = a; this.c = c || T.bytes; } }
class PyMeth { constructor(f, self) { this.f = f; this.self = self; } }
class PySlice { constructor(a, b, c) { this.a = a; this.b = b; this.s = c; } }
class PyRange { constructor(a, b, s) { this.a = a; this.b = b; this.s = s; this.n = Math.max(0, Math.ceil((b - a) / s)); } }
class PyIter { constructor(next, name) { this.next = next; this.name = name || "iterator"; } }
class PyMissing { constructor(name) { this.name = name; } }
class PyView { constructor(o, kind) { this.o = o; this.kind = kind; } }
class PyAlias { constructor(origin, args, text) { this.origin = origin; this.args = args; this.text = text; } }
class PyProp { constructor(g, s, d, doc) { this.g = g; this.s = s; this.x = d; this.doc = doc; } }
class PyWrap { constructor(kind, f) { this.kind = kind; this.f = f; } }

/* A generator: `next` gives a value or END. */
class PyGen {
  constructor(g, kind) { this.g = g; this.kind = kind || "generator"; this.done = false; this.started = false; this.value = null; this.busy = false; }
  step(how, v) {
    if (this.done) { if (how === "throw") throw v; return END; }
    if (this.busy) throw $.make("ValueError", "generator already executing");
    this.busy = true;
    try {
      const r = how === "next" ? this.g.next(this.started ? v : undefined) : how === "throw" ? this.g.throw(v) : this.g.return(null);
      this.started = true;
      if (r.done) { this.done = true; this.value = r.value === undefined ? null : r.value; return END; }
      return r.value;
    } catch (e) {
      this.done = true;
      if (e instanceof PyObj && isSub(e.c, T.StopIteration)) throw $.make("RuntimeError", "generator raised StopIteration");
      throw e;
    } finally { this.busy = false; }
  }
  next() { return this.step("next", null); }
}

function linearize(t, bases) {
  const lists = bases.filter((b) => b instanceof PyType).map((b) => b.mro.slice()), out = [t];
  lists.push(bases.filter((b) => b instanceof PyType));
  for (;;) {
    const live = lists.filter((l) => l.length);
    if (!live.length) return out;
    let head = null;
    for (const l of live) { const h = l[0]; if (live.every((o) => o.indexOf(h, 1) < 0)) { head = h; break; } }
    if (!head) throw $.make("TypeError", "Cannot create a consistent method resolution order (MRO) for bases " + bases.map((b) => b.name).join(", "));
    out.push(head);
    for (const l of lists) if (l[0] === head) l.shift();
  }
}

/* ---- types ---- */
const T = nul();
$.b = nul();
const type = (name, ...bases) => { const t = new PyType(name, bases.length ? bases : name === "object" ? [] : [T.object], nul()); T[name] = t; return t; };
type("object");
for (const n of "type NoneType int float complex str list tuple dict set frozenset bytes bytearray range slice function method builtin_function_or_method module property staticmethod classmethod generator coroutine async_generator iterator super ellipsis NotImplementedType GenericAlias dict_keys dict_values dict_items TextIOWrapper cell".split(" ")) type(n);
type("bool", T.int);
const PRIMITIVE = new Set(Object.keys(T).filter((n) => n !== "complex").map((n) => T[n]));
T.type.meta = T.type;
for (const n of "object type int float complex bool str list tuple dict set frozenset bytes bytearray range slice property staticmethod classmethod super".split(" ")) $.b[n] = T[n];
const singleton = (t, name) => { const o = new PyObj(T[t]); o.text = name; return o; };
const NotImplemented = $.b.NotImplemented = singleton("NotImplementedType", "NotImplemented"), Ellipsis_ = $.b.Ellipsis = singleton("ellipsis", "Ellipsis");
$.b.None = null; $.b.True = true; $.b.False = false; $.b.__debug__ = true;
const EXC = { BaseException: "object", Exception: "BaseException", GeneratorExit: "BaseException", KeyboardInterrupt: "BaseException", SystemExit: "BaseException", CancelledError: "BaseException", StopIteration: "Exception", StopAsyncIteration: "Exception", ArithmeticError: "Exception", FloatingPointError: "ArithmeticError", OverflowError: "ArithmeticError", ZeroDivisionError: "ArithmeticError", AssertionError: "Exception", AttributeError: "Exception", BufferError: "Exception", EOFError: "Exception", ImportError: "Exception", ModuleNotFoundError: "ImportError", LookupError: "Exception", IndexError: "LookupError", KeyError: "LookupError", MemoryError: "Exception", NameError: "Exception", UnboundLocalError: "NameError", OSError: "Exception", BlockingIOError: "OSError", ChildProcessError: "OSError", ConnectionError: "OSError", BrokenPipeError: "ConnectionError", ConnectionAbortedError: "ConnectionError", ConnectionRefusedError: "ConnectionError", ConnectionResetError: "ConnectionError", FileExistsError: "OSError", FileNotFoundError: "OSError", InterruptedError: "OSError", IsADirectoryError: "OSError", NotADirectoryError: "OSError", PermissionError: "OSError", ProcessLookupError: "OSError", TimeoutError: "OSError", ReferenceError: "Exception", RuntimeError: "Exception", NotImplementedError: "RuntimeError", RecursionError: "RuntimeError", SyntaxError: "Exception", IndentationError: "SyntaxError", SystemError: "Exception", TypeError: "Exception", ValueError: "Exception", UnicodeError: "ValueError", UnicodeDecodeError: "UnicodeError", UnicodeEncodeError: "UnicodeError", Warning: "Exception", UserWarning: "Warning", DeprecationWarning: "Warning", PendingDeprecationWarning: "Warning", RuntimeWarning: "Warning", SyntaxWarning: "Warning", FutureWarning: "Warning", ImportWarning: "Warning", UnicodeWarning: "Warning", BytesWarning: "Warning", ResourceWarning: "Warning" };
for (const n in EXC) { type(n, T[EXC[n]]); T[n].kind = "exc"; if (n !== "CancelledError") $.b[n] = T[n]; }
$.b.IOError = $.b.EnvironmentError = T.OSError;

function typeOf(v) {
  switch (typeof v) {
    case "number": case "bigint": return T.int;
    case "string": return T.str;
    case "boolean": return T.bool;
    case "function": return v.$b !== undefined ? T.builtin_function_or_method : T.function;
    case "undefined": return T.NoneType;
  }
  if (v === null) return T.NoneType;
  if (v instanceof PyObj || v instanceof PyTuple || v instanceof PyDict || v instanceof PySet || v instanceof PyBytes) return v.c;
  if (Array.isArray(v)) return v.$c || T.list;
  if (v instanceof PyFloat) return T.float;
  if (v instanceof PyType) return v.meta || T.type;
  if (v instanceof PyMeth) return T.method;
  if (v instanceof PyGen) return T[v.kind];
  if (v instanceof PyIter) return T.iterator;
  if (v instanceof PyRange) return T.range;
  if (v instanceof PySlice) return T.slice;
  if (v instanceof PyView) return T["dict_" + v.kind];
  if (v instanceof PyAlias) return T.GenericAlias;
  if (v instanceof PyProp) return T.property;
  if (v instanceof PyWrap) return T[v.kind];
  if (v instanceof PyMissing) trap(v.name);
  if (v.$mod) return T.module;
  throw new Error("a value that is not Python's");
}
$.typeOf = typeOf;
const isSub = (a, b) => a === b || a.mro.indexOf(b) >= 0;
function lookup(t, n) { const l = t.mro; for (let i = 0; i < l.length; i++) { const v = l[i].d[n]; if (v !== undefined) return v; } return undefined; }
const own = (o) => (o instanceof PyObj ? o.d : Array.isArray(o) ? o.$d || (o.$d = nul()) : typeof o === "function" ? o.$d || (o.$d = nul()) : o.d || (o.d = nul()));

function trap(what) { process.stderr.write("umig trap: " + what + " has no counterpart in this program\n"); process.exit(70); }
$.trap = trap;
$.missing = (n) => new PyMissing(n);
$.make = (n, ...a) => call(T[n], a);
const fail = (n, m) => { throw $.make(n, m); };

/* ---- functions ---- */
$.def = (name, spec, f, m, qual) => { f.$n = name; f.$s = spec; f.$m = m; f.$q = qual || name; return f; };
const bi = (name, f) => { f.$b = name; return f; };
/* a method of the program, or of a library class; not one of a built-in type, which the operators know themselves */
const mine = (f) => f !== undefined && f !== null && (f.$b === undefined || f.$k === true);
const method = (t, o) => { for (const n in o) T[t].d[n] = bi(n, o[n]); };
$.kw = (l) => {
  const m = new Map();
  for (const [k, v] of l) {
    if (k === null) for (const [q, x] of pairs(v)) { if (typeof q !== "string") fail("TypeError", "keywords must be strings"); if (m.has(q)) fail("TypeError", `got multiple values for keyword argument '${q}'`); m.set(q, x); }
    else { if (m.has(k)) fail("TypeError", `got multiple values for keyword argument '${k}'`); m.set(k, v); }
  }
  return m;
};
function pairs(o) { if (o instanceof PyDict) return Array.from(o.m.values()); if (o instanceof PyMissing) trap(o.name); return list(callm(o, "keys", [])).map((k) => [k, item(o, k)]); }
const names = (l) => (l.length === 1 ? `'${l[0]}'` : l.length === 2 ? `'${l[0]}' and '${l[1]}'` : l.slice(0, -1).map((x) => `'${x}'`).join(", ") + `, and '${l[l.length - 1]}'`);
function bind(f, a, k) {
  const s = f.$s, p = s.p, n = p.length, out = a.slice(0, n), q = f.$q + "()";
  if (a.length > n && !s.v) { const d = s.d ? s.d.length : 0; fail("TypeError", `${q} takes ${d ? `from ${n - d} to ${n}` : n} positional argument${n === 1 && !d ? "" : "s"} but ${a.length} ${a.length === 1 ? "was" : "were"} given`); }
  let rest = null;
  while (out.length < n) out.push(undefined);
  const only = s.k ? s.k.map(() => undefined) : [];
  if (k) for (const [key, v] of k) {
    let i = p.indexOf(key);
    if (i >= 0 && i >= (s.only || 0)) { if (out[i] !== undefined) fail("TypeError", `${q} got multiple values for argument '${key}'`); out[i] = v; continue; }
    i = s.k ? s.k.indexOf(key) : -1;
    if (i >= 0) { only[i] = v; continue; }
    if (!s.kw) fail("TypeError", `${q} got an unexpected keyword argument '${key}'`);
    (rest || (rest = new PyDict())).m.set(key, [key, v]);
  }
  const d = s.d || [], lost = [];
  for (let i = 0; i < n; i++) if (out[i] === undefined) { const j = i - (n - d.length); if (j >= 0) out[i] = d[j]; else lost.push(p[i]); }
  if (lost.length) fail("TypeError", `${q} missing ${lost.length} required positional argument${lost.length > 1 ? "s" : ""}: ${names(lost)}`);
  for (let i = 0; i < only.length; i++) if (only[i] === undefined) { only[i] = s.kd[i]; if (only[i] === undefined) lost.push(s.k[i]); }
  if (lost.length) fail("TypeError", `${q} missing ${lost.length} required keyword-only argument${lost.length > 1 ? "s" : ""}: ${names(lost)}`);
  for (const v of only) out.push(v);
  if (s.v) out.push(new PyTuple(a.slice(n)));
  if (s.kw) out.push(rest || new PyDict());
  return out;
}
function invoke(f, a, k) {
  const s = f.$s;
  if (k || s.k || s.v || s.kw || a.length !== s.p.length) a = bind(f, a, k);
  const r = f.apply(null, a);
  return s.g === undefined ? r : new PyGen(r, s.g === "g" ? "generator" : s.g === "a" ? "coroutine" : "async_generator");
}
function call(f, a, k) {
  if (typeof f === "function") return f.$b !== undefined ? f(a, k || null) : invoke(f, a, k);
  if (f instanceof PyMeth) return call(f.f, [f.self, ...a], k);
  if (f instanceof PyType) return construct(f, a, k);
  if (f instanceof PyMissing) trap(f.name);
  if (f instanceof PyAlias) return f.origin ? call(f.origin, a, k) : trap("a call of " + f.text);
  if (f instanceof PyWrap) return call(f.f, a, k);
  if (f !== null && f !== undefined) { const c = lookup(typeOf(f), "__call__"); if (c !== undefined) return call(c, [f, ...a], k); if (typeOf(f).miss) trap(typeOf(f).miss); }
  return fail("TypeError", `'${typeOf(f).name}' object is not callable`);
}
$.call = call;
function construct(t, a, k) {
  if (t === T.type && a.length === 1) return typeOf(a[0]);
  if (t.miss) trap(t.miss);
  if (t.meta && t.meta !== T.type) { const c = lookup(t.meta, "__call__"); if (c !== undefined && c !== T.type.d.__call__) return call(c, [t, ...a], k); }
  return instantiate(t, a, k);
}
function instantiate(t, a, k) {
  if (t.flags.enum) return enumOf(t, a[0]);
  if (t.flags.abstract === undefined) t.flags.abstract = abstracts(t);
  if (t.flags.abstract.length) { const l = t.flags.abstract; fail("TypeError", `Can't instantiate abstract class ${t.name} without an implementation for abstract method${l.length > 1 ? "s" : ""} ${l.map((x) => `'${x}'`).join(", ")}`); }
  let n = lookup(t, "__new__"); if (n instanceof PyWrap) n = n.f;
  const o = call(n, [t, ...a], k);
  const init = lookup(t, "__init__");
  if (init !== undefined && init !== T.object.d.__init__ && isSub(typeOf(o), t)) { if (call(init, [o, ...a], k) !== null) fail("TypeError", "__init__() should return None"); } else if (n === T.object.d.__new__ && (a.length || (k && k.size)) && init === T.object.d.__init__) fail("TypeError", `${t.name}() takes no arguments`);
  return o;
}
function abstracts(t) {
  if (!t.flags.abc && !t.mro.some((x) => x.flags.abc)) return [];
  const r = [], seen = nul();
  for (const c of t.mro) for (const n in c.d) if (!seen[n]) { seen[n] = true; let v = c.d[n]; if (v instanceof PyProp) v = v.g; if (v instanceof PyWrap) v = v.f; if (v && typeof v === "function" && v.$abstract) r.push(n); }
  return r.sort();
}

/* ---- attributes ---- */
function bindTo(v, o, t) {
  if (typeof v === "function") return v.$static ? v : new PyMeth(v, o);
  if (v instanceof PyProp) { if (!v.g) fail("AttributeError", "unreadable attribute"); return call(v.g, [o]); }
  if (v instanceof PyWrap) return v.kind === "staticmethod" ? v.f : new PyMeth(v.f, t);
  if (v instanceof PyObj) { const g = lookup(v.c, "__get__"); if (g !== undefined) return call(g, [v, o, t]); }
  return v;
}
let get0 = function (o, n) {
  if (o instanceof PyMissing) return n === "__name__" ? o.name : new PyMissing(o.name + "." + n);
  if (o instanceof PyType) {
    let v = lookup(o, n);
    if (v !== undefined) {
      if (v instanceof PyWrap) return v.kind === "staticmethod" ? v.f : new PyMeth(v.f, o);
      if (v instanceof PyObj && !(o.flags.enum && v.c === o)) { const g = lookup(v.c, "__get__"); if (g !== undefined) return call(g, [v, null, o]); }
      return v;
    }
    switch (n) {
      case "__name__": return o.name; case "__qualname__": return o.qual || o.name; case "__mro__": return tuple(o.mro.slice()); case "__bases__": return tuple(o.bases.slice()); case "__dict__": return nsDict(o.d); case "__module__": return "builtins"; case "__class__": return typeOf(o); case "__doc__": return null; case "__annotations__": return new PyDict();
      case "mro": return bi("mro", () => o.mro.slice()); case "__subclasses__": return bi(n, () => o.subs.slice()); case "__members__": if (o.flags.enum) return dict(o.flags.enum.map((m) => [m.d._name_, m]).concat(o.flags.aliases)); break;
    }
    if (o.meta) { v = lookup(o.meta, n); if (v !== undefined) return bindTo(v, o, o.meta); const g = lookup(o.meta, "__getattr__"); if (g !== undefined) return call(g, [o, n]); }
    const miss = o.mro.find((x) => x.miss); if (miss) return new PyMissing(miss.miss + "." + n);
    return undefined;
  }
  if (o !== null && typeof o === "object" && o.$mod) {
    if (o[n] !== undefined) return o[n];
    if (n === "__dict__") return $.globals(o); if (o.__getattr__) return call(o.__getattr__, [n]);
    return o.$std ? new PyMissing(o.$mod + "." + n) : undefined;
  }
  const t = typeOf(o), v = lookup(t, n);
  if (v instanceof PyProp || (v instanceof PyObj && lookup(v.c, "__set__") !== undefined)) return bindTo(v, o, t);
  const d = o instanceof PyObj ? o.d : typeof o === "function" || Array.isArray(o) ? o.$d : o !== null && typeof o === "object" ? o.d : null;
  if (d) { const x = d[n]; if (x !== undefined) return x; }
  if (v !== undefined) return bindTo(v, o, t);
  switch (n) {
    case "__class__": return t; case "__dict__": if (o instanceof PyObj) return liveDict(o); break; case "__doc__": return typeof o === "function" && o.$s && o.$s.doc !== undefined ? o.$s.doc : null;
    case "__module__": if (typeof o === "function") return o.$m ? o.$m.__name__ : "builtins"; break;
  }
  if (typeof o === "function") {
    if (n === "__name__") return o.$n || o.$b; if (n === "__qualname__") return o.$q || o.$b;
    if (o.$s) { if (n === "__defaults__") return o.$s.d ? tuple(o.$s.d) : null; if (n === "__annotations__") return dict(o.$s.t ? o.$s.t() : []); if (n === "__code__") { const c = new PyObj(T.object); c.d.co_varnames = tuple(o.$s.p.concat(o.$s.k || [])); c.d.co_argcount = o.$s.p.length; c.d.co_name = o.$n; return c; } }
  }
  if (o instanceof PyMeth) { if (n === "__self__") return o.self; if (n === "__func__") return o.f; return get0(o.f, n); }
  if (o instanceof PyGen && n === "__name__") return o.kind;
  if (o instanceof PyProp) { if (n === "fget") return o.g; if (n === "fset") return o.s; }
  if (o instanceof PyWrap && n === "__func__") return o.f;
  if (o instanceof PyAlias) { if (n === "__origin__") return o.origin; if (n === "__args__") return tuple(o.args); return o.origin ? get0(o.origin, n) : undefined; }
  if (o instanceof PySlice) { if (n === "start") return o.a; if (n === "stop") return o.b; if (n === "step") return o.s; }
  if (o instanceof PyRange) { if (n === "start") return o.a; if (n === "stop") return o.b; if (n === "step") return o.s; }
  const g = lookup(t, "__getattr__");
  if (g !== undefined) return call(g, [o, n]);
  if (t.mro.some((x) => x.miss)) return new PyMissing(t.name + "." + n);
  return undefined;
}
function get(o, n) {
  const v = get0(o, n);
  if (v !== undefined) return v;
  if (o instanceof PyType) fail("AttributeError", `type object '${o.name}' has no attribute '${n}'`);
  if (o !== null && typeof o === "object" && o.$mod) fail("AttributeError", `module '${o.$mod}' has no attribute '${n}'`);
  return fail("AttributeError", `'${typeOf(o).name}' object has no attribute '${n}'`);
}
$.get = get;
$.set = (o, n, v) => {
  if (o instanceof PyMissing) trap(o.name);
  if (o instanceof PyType) { if (T[o.name] === o) fail("TypeError", `cannot set '${n}' attribute of immutable type '${o.name}'`); o.d[n] = v; delete o.flags.abstract; return; }
  if (o !== null && typeof o === "object" && o.$mod) { o[n] = v; return; }
  if (typeof o === "function") { if (o.$b !== undefined) fail("AttributeError", `'builtin_function_or_method' object has no attribute '${n}'`); if (n === "__name__") o.$n = v; else if (n === "__qualname__") o.$q = v; else own(o)[n] = v; return; }
  const t = typeOf(o), s = lookup(t, "__setattr__");
  if (s !== undefined) { call(s, [o, n, v]); return; }
  setOwn(o, n, v, t);
};
function setOwn(o, n, v, t) {
  const p = lookup(t, n);
  if (p instanceof PyProp) { if (!p.s) fail("AttributeError", `property '${n}' of '${t.name}' object has no setter`); call(p.s, [o, v]); return; }
  if (p instanceof PyObj) { const s = lookup(p.c, "__set__"); if (s !== undefined) { call(s, [p, o, v]); return; } }
  if (T[t.name] === t && t.kind !== "exc") fail("AttributeError", `'${t.name}' object has no attribute '${n}'`);
  if (t.flags.slots === undefined) t.flags.slots = slotsOf(t);
  if (t.flags.slots && t.flags.slots.indexOf(n) < 0) fail("AttributeError", `'${t.name}' object has no attribute '${n}'`);
  if (n === "__class__") { o.c = v; return; }
  own(o)[n] = v;
}
function slotsOf(t) { let r = []; for (const c of t.mro) { if (T[c.name] === c) { if (c !== T.object) return null; continue; } const s = c.d.__slots__; if (s === undefined) return null; r = r.concat(typeof s === "string" ? [s] : list(s)); } return r.indexOf("__dict__") >= 0 ? null : r; }
$.del = (o, n) => {
  if (o instanceof PyType) { if (o.d[n] === undefined) fail("AttributeError", `type object '${o.name}' has no attribute '${n}'`); delete o.d[n]; return; }
  if (o.$mod) { delete o[n]; return; }
  const t = typeOf(o), s = lookup(t, "__delattr__"); if (s !== undefined) { call(s, [o, n]); return; }
  delOwn(o, n, t);
};
function delOwn(o, n, t) { const p = lookup(t, n); if (p instanceof PyProp) { if (!p.x) fail("AttributeError", `property '${n}' of '${t.name}' object has no deleter`); call(p.x, [o]); return; } const d = own(o); if (d[n] === undefined) fail("AttributeError", `'${t.name}' object has no attribute '${n}'`); delete d[n]; }
function callm(o, n, a, k) {
  if (o !== null && o !== undefined && !(o instanceof PyType) && !(o instanceof PyMissing) && !(typeof o === "object" && o.$mod)) {
    const t = typeOf(o), v = lookup(t, n);
    if (typeof v === "function" && !v.$static) {
      const d = o instanceof PyObj ? o.d : null;
      if (d === null || d[n] === undefined) return v.$b !== undefined ? v([o, ...a], k || null) : invoke(v, [o, ...a], k);
    }
  }
  return call(get(o, n), a, k);
}
$.callm = callm;
const nsDict = (d) => { const r = new PyDict(); for (const n in d) if (d[n] !== undefined && n[0] !== "$") r.m.set(n, [n, d[n]]); return r; };
function liveDict(o) { const r = nsDict(o.d); r.owner = o; return r; }
$.globals = (m) => { const r = nsDict(m); r.owner = { d: m }; return r; };
$.locals = (o) => { const r = new PyDict(); for (const n in o) if (o[n] !== undefined) r.m.set(n, [n, o[n]]); return r; };
$.super_ = (c, self) => { const o = new PyObj(T.super); o.start = c; o.self = self; return o; };
T.super.d.__getattribute__ = null; delete T.super.d.__getattribute__;
const plainGet = get0;
let superGet = function (o, n) {
  const self = o.self, t = self instanceof PyType && isSub(self, o.start) ? self : typeOf(self), l = t.mro;
  for (let i = l.indexOf(o.start) + 1; i < l.length; i++) { const v = l[i].d[n]; if (v !== undefined) { if (n === "__new__") return v instanceof PyWrap ? v.f : v; if (self === t) return v instanceof PyWrap ? (v.kind === "staticmethod" ? v.f : new PyMeth(v.f, t)) : v; return bindTo(v, self, t); } if (l[i].miss) return new PyMissing(l[i].miss + "." + n); }
  if (self instanceof PyType && t === self && self.meta) { const v = lookup(self.meta, n); if (v !== undefined) return new PyMeth(v, self); }
  if (n === "__init_subclass__" || n === "__init__") return bi(n, () => null);
  return fail("AttributeError", `'super' object has no attribute '${n}'`);
}
{ const g = $.get, m = $.callm; $.get = (o, n) => (o instanceof PyObj && o.c === T.super ? superGet(o, n) : g(o, n)); $.callm = (o, n, a, k) => (o instanceof PyObj && o.c === T.super ? call(superGet(o, n), a, k) : m(o, n, a, k)); }

/* ---- names, modules ---- */
$.bound = (v, n) => { if (v === undefined) fail("UnboundLocalError", `cannot access local variable '${n}' where it is not associated with a value`); return v; };
$.global = (m, n) => { const v = m[n]; if (v !== undefined) return v; const b = $.b[n]; if (b !== undefined) return b; if (UNMAPPED.indexOf(n) >= 0) return new PyMissing(n); return fail("NameError", `name '${n}' is not defined`); };
const UNMAPPED = ["eval", "exec", "compile", "breakpoint", "help", "copyright", "credits", "license", "exit", "quit", "__import__", "__builtins__"];
const modules = nul();
$.entry = null;
$.module = (name, exports, pkg) => {
  const m = nul(); m.$mod = name; m.__name__ = name === $.entry ? "__main__" : name; m.__file__ = name.split(".").join("/") + (pkg ? "/__init__.py" : ".py"); m.__doc__ = null; m.__package__ = pkg ? name : name.split(".").slice(0, -1).join("."); m.__spec__ = null;
  if (pkg) m.__path__ = [m.__file__.replace("/__init__.py", "")];
  exports.m = m; modules[name] = m; return m;
};
$.loaded = () => {};
$.import_ = (name, chain, top) => {
  if (chain === null) {
    if (name === "posix" || name === "nt") fail("ImportError", `No module named '${name}'`); // CPython's own modules then use their Python version
    const parts = name.split("."), head = std(parts[0]);
    if (!head) return new PyMissing(top ? parts[0] : name);
    if (top || parts.length === 1) return head;
    let m = head; for (const p of parts.slice(1)) m = get(m, p);
    return m;
  }
  let up = null, first = null;
  for (const [n, load] of chain) {
    let m = modules[n];
    if (load) { load(); m = modules[n]; } else if (!m) { m = $.module(n, {}, true); m.$bare = true; }
    if (up) up[n.split(".").pop()] = m;
    up = m; first = first || m;
  }
  return top ? first : up;
};
$.pick = (m, n, chain) => {
  if (m instanceof PyMissing) return new PyMissing(m.name + "." + n);
  if (m.$mod && m[n] === undefined && chain) { $.import_("", chain, false); }
  const v = get0(m, n);
  if (v === undefined) { if (!m.$std && m.$bare) return new PyMissing(m.$mod + "." + n); fail("ImportError", `cannot import name '${n}' from '${m.$mod}'`); }
  return v;
};
$.star = (x, m) => { if (x instanceof PyMissing) return; const all = x.__all__ !== undefined ? list(x.__all__) : Object.keys(x).filter((n) => n[0] !== "_" && n[0] !== "$"); for (const n of all) m[n] = get(x, n); };
const lazy = nul(), std = (n) => { if (!lazy[n]) return undefined; if (typeof lazy[n] === "function") { const m = nul(); m.$mod = n; m.$std = true; m.__name__ = n; const f = lazy[n]; lazy[n] = m; f(m); } return lazy[n]; };
$.std = lazy;

/* ---- classes ---- */
$.notes = (l) => { const r = new PyDict(); r.lazy = l; for (const [k, , text] of l) { let v; try { v = l.find((x) => x[0] === k)[1](); } catch (e) { v = text; } r.m.set(k, [k, v]); } return r; };
$.class_ = (name, bases, body, m, qual, kw) => {
  let cell = null;
  const ns = nul(); ns.__module__ = m.__name__; ns.__qualname__ = qual;
  let bs = [], meta = kw && kw.get("metaclass");
  if (kw) { kw.delete("metaclass"); }
  for (const b of bases) { if (b instanceof PyAlias) { if (b.origin instanceof PyType && bs.indexOf(b.origin) < 0) bs.push(b.origin); } else if (b instanceof PyMissing) { const t = new PyType(b.name, [T.object], nul()); t.miss = b.name; bs.push(t); } else if (b instanceof PyType) bs.push(b); else if (typeof b === "function" && b.$base) bs.push(b.$base); else fail("TypeError", "bases must be types"); }
  bs = bs.filter((b, i) => !(b === T.object && bs.length > 1) && !(b.flags.generic && bs.some((c, j) => j !== i && isSub(c, b))));
  if (!meta) for (const b of bs) if (b.meta && b.meta !== T.type) { meta = b.meta; break; }
  if (meta instanceof PyMissing) meta = null;
  if (meta && lookup(meta, "__prepare__")) trap("__prepare__ of a metaclass");
  body(ns, (f) => { cell = f; });
  let t;
  if (meta && meta !== T.type && meta !== T.ABCMeta && T[meta.name] !== meta) t = call(meta, [name, tuple(bs), nsDict(ns)], kw);
  else { t = newType(name, bs, ns, kw); if (meta) t.meta = meta; if (meta === T.ABCMeta) t.flags.abc = true; }
  if (cell) cell(t);
  return t;
};
function newType(name, bs, ns, kw) {
  if (!bs.length) bs = [T.object];
  const t = new PyType(name, bs, ns);
  t.qual = ns.__qualname__ || name;
  for (const b of t.mro.slice(1)) { if (b.kind && !t.kind) t.kind = b.kind; if (b.miss && !t.miss) t.miss = b.miss; if (b.flags.abc) t.flags.abc = true; if (b.meta && !t.meta) t.meta = b.meta; }
  for (const n of ["__init_subclass__", "__class_getitem__"]) if (typeof ns[n] === "function") ns[n] = new PyWrap("classmethod", ns[n]);
  if (typeof ns.__new__ === "function") ns.__new__ = new PyWrap("staticmethod", ns.__new__);
  if (ns.__eq__ !== undefined && ns.__hash__ === undefined) ns.__hash__ = null;
  const hooked = t.mro.slice(1).find((b) => b.flags.onClass);
  if (hooked) hooked.flags.onClass(t, ns, kw);
  for (const n in ns) { const v = ns[n]; if (v instanceof PyObj) { const s = lookup(v.c, "__set_name__"); if (s !== undefined) call(s, [v, t, n]); } }
  for (const b of t.mro.slice(1)) { const h = b.d.__init_subclass__; if (h !== undefined) { call(h instanceof PyWrap ? h.f : h, [t], kw); break; } }
  return t;
}

/* ---- numbers ---- */
const float = (v) => new PyFloat(v);
$.float = float;
$.big = (s) => norm(BigInt(s));
const norm = (b) => (b <= 9007199254740991n && b >= -9007199254740991n ? Number(b) : b);
const isInt = (v) => typeof v === "number" || typeof v === "bigint" || typeof v === "boolean";
const raw = (v) => (v instanceof PyObj && v.v !== undefined ? v.v : v);
const isNum = (v) => isInt(v) || v instanceof PyFloat;
const flo = (v) => { v = raw(v); return v instanceof PyFloat ? v.v : typeof v === "bigint" ? big2f(v) : Number(v); };
const big2f = (v) => { const r = Number(v); if (!isFinite(r)) fail("OverflowError", "int too large to convert to float"); return r; };
const index = (v) => { v = raw(v); if (typeof v === "number") return v; if (typeof v === "boolean") return v ? 1 : 0; if (typeof v === "bigint") return v > 0n ? MAX : -MAX; const f = v !== null && lookup(typeOf(v), "__index__"); if (f) return call(f, [v]); return fail("TypeError", `'${typeOf(v).name}' object cannot be interpreted as an integer`); };
const SYMBOL = { add: "+", sub: "-", mul: "*", div: "/", fdiv: "//", mod: "%", pow: "** or pow()", shl: "<<", shr: ">>", bor: "|", bxor: "^", band: "&", matmul: "@" };
/* a to a whole power, rounded as the C library does it; V8 is one bit off for one power in ten */
const splitD = (v) => { const c = 134217729 * v, h = c - (c - v); return [h, v - h]; }, prodD = (a, b) => { const m = a * b, p = splitD(a), q = splitD(b); return [m, p[1] * q[1] - (m - p[0] * q[0] - p[1] * q[0] - p[0] * q[1])]; }, mulD = (p, q) => { const t = prodD(p[0], q[0]), e = t[1] + p[0] * q[1] + p[1] * q[0], s = t[0] + e; return [s, e - (s - t[0])]; };
const powD = (a, n) => { const f = Math.pow(a, n), z = Math.abs(f); if (n === 0 || n === 1 || n !== Math.floor(n) || Math.abs(n) > 1000 || !(z > 1e-290 && z < 1e300)) return f; if (n === 2) return a * a; let e = 0, b = a; while (Math.abs(b) >= 2) { b /= 2; e++; } while (Math.abs(b) < 1) { b *= 2; e--; } let r = [1, 0], x = [b, 0]; for (let k = Math.abs(n); k; ) { if (k % 2) r = mulD(r, x); k = Math.floor(k / 2); if (k) x = mulD(x, x); } let v; if (n > 0) v = r[0] + r[1]; else { const q = 1 / r[0], t = prodD(q, r[0]); v = q + (1 - t[0] - t[1] - q * r[1]) * q; } const t = e * n, h = Math.trunc(t / 2); return v * Math.pow(2, h) * Math.pow(2, t - h); };
const DUNDER = { add: "add", sub: "sub", mul: "mul", div: "truediv", fdiv: "floordiv", mod: "mod", pow: "pow", shl: "lshift", shr: "rshift", bor: "or", bxor: "xor", band: "and", matmul: "matmul" };
const zero = (m) => fail("ZeroDivisionError", m);
function intOp(op, a, b) {
  if (typeof a === "boolean") a = a ? 1 : 0; if (typeof b === "boolean") b = b ? 1 : 0;
  if (typeof a === "number" && typeof b === "number") {
    let r;
    switch (op) {
      case "add": r = a + b; break; case "sub": r = a - b; break; case "mul": r = a * b; break;
      case "div": if (b === 0) zero("division by zero"); return float(a / b);
      case "fdiv": if (b === 0) zero("integer division or modulo by zero"); r = Math.floor(a / b); if (Math.abs(a) > 4503599627370496) break; return r + 0;
      case "mod": if (b === 0) zero("integer modulo by zero"); r = a % b; if (r !== 0 && (r < 0) !== (b < 0)) r += b; return r + 0;
      case "pow": if (b < 0) { if (a === 0) zero("0.0 cannot be raised to a negative power"); return float(powD(a, b)); } r = Math.pow(a, b); break;
      case "band": if (a === (a | 0) && b === (b | 0)) return a & b; r = NaN; break;
      case "bor": if (a === (a | 0) && b === (b | 0)) return a | b; r = NaN; break;
      case "bxor": if (a === (a | 0) && b === (b | 0)) return a ^ b; r = NaN; break;
      case "shl": if (b < 0) fail("ValueError", "negative shift count"); r = b < 1024 ? a * Math.pow(2, b) : NaN; break;
      case "shr": if (b < 0) fail("ValueError", "negative shift count"); return Math.floor(a / Math.pow(2, Math.min(b, 1000))) + 0;
      default: return undefined;
    }
    if (r <= MAX && r >= -MAX && op !== "fdiv") return r + 0;
  }
  const x = BigInt(a), y = BigInt(b);
  switch (op) {
    case "add": return norm(x + y); case "sub": return norm(x - y); case "mul": return norm(x * y);
    case "div": if (y === 0n) zero("division by zero"); return float(bigDiv(x, y));
    case "fdiv": { if (y === 0n) zero("integer division or modulo by zero"); let q = x / y; if (x % y !== 0n && (x < 0n) !== (y < 0n)) q -= 1n; return norm(q); }
    case "mod": { if (y === 0n) zero("integer modulo by zero"); let r = x % y; if (r !== 0n && (r < 0n) !== (y < 0n)) r += y; return norm(r); }
    case "pow": if (y < 0n) return float(Math.pow(Number(x), Number(y))); return norm(x ** y);
    case "shl": if (y < 0n) fail("ValueError", "negative shift count"); return norm(x * 2n ** y);
    case "shr": { if (y < 0n) fail("ValueError", "negative shift count"); const d = 2n ** y; let q = x / d; if (x < 0n && x % d !== 0n) q -= 1n; return norm(q); }
    case "band": case "bor": case "bxor": return norm(bits(op, x, y));
  }
  return undefined;
}
function bits(op, x, y) { // two's complement in pieces of 24 bits
  const M = 16777216n, f = (a, b) => (op === "band" ? a & b : op === "bor" ? a | b : a ^ b), low = (v) => ((v % M) + M) % M;
  let r = 0n, w = 1n;
  while (!((x === 0n || x === -1n) && (y === 0n || y === -1n))) { const a = low(x), b = low(y); r += BigInt(f(Number(a), Number(b))) * w; x = (x - a) / M; y = (y - b) / M; w *= M; }
  return r + BigInt(f(Number(x), Number(y))) * w;
}
function bigDiv(x, y) { const n = Number(x) / Number(y); if (isFinite(n) && isFinite(Number(x)) && isFinite(Number(y))) return n; const q = x / y; const r = Number(q); if (!isFinite(r)) fail("OverflowError", "integer division result too large for a float"); return r + Number(((x % y) * 1000000000000000000n) / y) / 1e18; }
function floatOp(op, a, b) {
  switch (op) {
    case "add": return float(a + b); case "sub": return float(a - b); case "mul": return float(a * b);
    case "div": if (b === 0) zero("float division by zero"); return float(a / b);
    case "fdiv": { if (b === 0) zero("float floor division by zero"); const m = fmod(a, b); return float(Math.round((a - m) / b)); }
    case "mod": if (b === 0) zero("float modulo"); return float(fmod(a, b));
    case "pow": if (a === 0 && b < 0) zero("0.0 cannot be raised to a negative power"); if (a < 0 && b !== Math.floor(b) && isFinite(b)) trap("complex numbers"); { const r = a === 1 || b === 0 ? 1 : Math.abs(a) === 1 && !isFinite(b) ? 1 : powD(a, b); if (!isFinite(r) && isFinite(a) && isFinite(b)) fail("OverflowError", "(34, 'Result too large')"); return float(r); }
  }
  return undefined;
}
const fmod = (a, b) => { if (!isFinite(b) && isFinite(a)) return a === 0 || (a < 0) === (b < 0) ? a : b; const m = a % b; return m === 0 ? (b < 0 ? -0 : 0) : (m < 0) !== (b < 0) ? m + b : m; };
function repeat(s, n) {
  n = Math.max(0, index(n));
  if (typeof s === "string") return s.repeat(n);
  const src = Array.isArray(s) ? s : s.a, out = [];
  for (let i = 0; i < n; i++) for (let j = 0; j < src.length; j++) out.push(src[j]);
  return Array.isArray(s) ? out : s instanceof PyBytes ? new PyBytes(out, s.c) : new PyTuple(out);
}
const isSeq = (v) => typeof v === "string" || Array.isArray(v) || v instanceof PyTuple || v instanceof PyBytes;
function base(op, x, y) { // the types that are built in
  const a = raw(x), b = raw(y);
  if (isNum(a) && isNum(b)) {
    if (typeof a === "boolean" && typeof b === "boolean" && (op === "band" || op === "bor" || op === "bxor")) return op === "band" ? a && b : op === "bor" ? a || b : a !== b;
    return isInt(a) && isInt(b) ? intOp(op, a, b) : floatOp(op, flo(a), flo(b));
  }
  switch (op) {
    case "add":
      if (typeof a === "string" && typeof b === "string") return a + b;
      if (Array.isArray(a) && Array.isArray(b)) return a.concat(b);
      if (a instanceof PyTuple && b instanceof PyTuple) return new PyTuple(a.a.concat(b.a));
      if (a instanceof PyBytes && b instanceof PyBytes) return new PyBytes(a.a.concat(b.a), a.c);
      break;
    case "mul": if (isSeq(a) && isInt(b)) return repeat(a, b); if (isInt(a) && isSeq(b)) return repeat(b, a); break;
    case "mod": if (typeof a === "string") return percent(a, y); if (a instanceof PyBytes) trap("% formatting of bytes"); break;
    case "bor":
      if (a instanceof PyDict && b instanceof PyDict) { const r = copyDict(a); for (const [k, v] of b.m.values()) dictSet(r, k, v); return r; }
      if ((a instanceof PyType || a instanceof PyAlias || a === null) && (b instanceof PyType || b instanceof PyAlias || b === null)) return new PyAlias(null, [a, b].reduce((l, z) => l.concat(z instanceof PyAlias && z.union ? z.args : [z]), []), "Union").asUnion();
      if (a instanceof PyMissing || b instanceof PyMissing) return new PyMissing("a union of types");
    // falls through
    case "band": case "sub": case "bxor": {
      const p = a instanceof PyView ? $.set_(list(a)) : a, q = b instanceof PyView ? $.set_(list(b)) : b;
      if (p instanceof PySet && q instanceof PySet) return setOp(op, p, q);
    }
  }
  return undefined;
}
PyAlias.prototype.asUnion = function () { this.union = true; return this; };
function setOp(op, p, q) {
  const r = new PySet(p.c === T.frozenset ? T.frozenset : T.set);
  if (op !== "band") for (const v of p.m.values()) { if (op === "bor" || !setHas(q, v)) setAdd(r, v); }
  if (op === "band") for (const v of p.m.values()) if (setHas(q, v)) setAdd(r, v);
  if (op === "bor") for (const v of q.m.values()) setAdd(r, v);
  if (op === "bxor") for (const v of q.m.values()) if (!setHas(p, v)) setAdd(r, v);
  return r;
}
function binary(op, a, b, quiet) {
  if (a instanceof PyMissing) trap(a.name); if (b instanceof PyMissing && !(op === "bor")) trap(b.name);
  const user = (x) => !PRIMITIVE.has(typeOf(x));
  if (user(a) || user(b)) {
    const ta = typeOf(a), tb = typeOf(b), n = DUNDER[op], f = lookup(ta, `__${n}__`), g = lookup(tb, `__r${n}__`);
    const early = g !== undefined && ta !== tb && isSub(tb, ta) && lookup(ta, `__r${n}__`) !== g;
    let r;
    if (early) { r = call(g, [b, a]); if (r !== NotImplemented) return r; }
    if (f !== undefined) { r = call(f, [a, b]); if (r !== NotImplemented) return r; }
    if (g !== undefined && !early && ta !== tb) { r = call(g, [b, a]); if (r !== NotImplemented) return r; }
    if (ta.meta || tb.meta) { /* types themselves */ }
  }
  const r = base(op, a, b);
  if (r !== undefined) return r;
  if (a instanceof PyType && a.meta && op === "bor") { const f = lookup(a.meta, "__or__"); if (f) return call(f, [a, b]); }
  if (quiet) return undefined;
  if (op === "add" && isSeq(a) && !(a instanceof PyBytes)) fail("TypeError", typeof a === "string" ? `can only concatenate str (not "${typeOf(b).name}") to str` : `can only concatenate ${typeOf(a).name} (not "${typeOf(b).name}") to ${typeOf(a).name}`);
  if (op === "mul" && (isSeq(a) || isSeq(b))) fail("TypeError", `can't multiply sequence by non-int of type '${typeOf(isSeq(a) ? b : a).name}'`);
  return fail("TypeError", `unsupported operand type(s) for ${SYMBOL[op]}: '${typeOf(a).name}' and '${typeOf(b).name}'`);
}
for (const op in SYMBOL) {
  $[op] = (a, b) => binary(op, a, b);
  $["i" + op] = (a, b) => {
    if (Array.isArray(a) && op === "add" && !a.$c) { const l = Array.isArray(b) ? b.slice() : list(b); for (let i = 0; i < l.length; i++) a.push(l[i]); return a; }
    if (a instanceof PyDict && op === "bor") { for (const [k, v] of pairs(b)) dictSet(a, k, v); return a; }
    if (a instanceof PySet && a.c === T.set && b instanceof PySet) { const r = setOp(op, a, b); a.m = r.m; a.chains = r.chains; return a; }
    if (a instanceof PyBytes && a.c === T.bytearray && op === "add") { a.a.push(...list(b)); return a; }
    if (a instanceof PyObj) { const f = lookup(a.c, `__i${DUNDER[op]}__`); if (f !== undefined) { const r = call(f, [a, b]); if (r !== NotImplemented) return r; } }
    return $[op](a, b);
  };
}
{
  const add = $.add, sub = $.sub, mul = $.mul;
  $.add = (a, b) => { if (typeof a === "number" && typeof b === "number") { const r = a + b; if (r <= MAX && r >= -MAX) return r; } else if (typeof a === "string" && typeof b === "string") return a + b; return add(a, b); };
  $.sub = (a, b) => { if (typeof a === "number" && typeof b === "number") { const r = a - b; if (r <= MAX && r >= -MAX) return r; } return sub(a, b); };
  $.mul = (a, b) => { if (typeof a === "number" && typeof b === "number") { const r = a * b; if (r <= MAX && r >= -MAX) return r + 0; } return mul(a, b); };
}
const unary = (o, n, s) => { const f = o !== null && lookup(typeOf(o), n); if (f) return call(f, [o]); return fail("TypeError", `bad operand type for unary ${s}: '${typeOf(o).name}'`); };
$.neg = (o) => { const v = raw(o); return isInt(v) ? (typeof v === "bigint" ? norm(-v) : 0 - v) : v instanceof PyFloat ? float(-v.v) : unary(o, "__neg__", "-"); };
$.pos = (o) => { const v = raw(o); return isInt(v) ? (typeof v === "boolean" ? Number(v) : v) : v instanceof PyFloat ? v : unary(o, "__pos__", "+"); };
$.inv = (o) => { const v = raw(o); if (o instanceof PyObj && lookup(o.c, "__invert__")) return unary(o, "__invert__", "~"); return isInt(v) ? $.sub(-1, typeof v === "boolean" ? Number(v) : v) : unary(o, "__invert__", "~"); };

/* ---- comparison, truth, hashing ---- */
function truth(v) {
  if (v === true || v === false) return v;
  if (v === null || v === undefined) return false;
  if (typeof v === "number") return v !== 0; if (typeof v === "string") return v.length > 0; if (typeof v === "bigint") return true; if (typeof v === "function") return true;
  if (v instanceof PyMissing) trap(v.name);
  if (v instanceof PyFloat) return v.v !== 0;
  const t = typeOf(v), f = lookup(t, "__bool__"); if (mine(f)) return truth(call(f, [v]));
  if (Array.isArray(v)) return v.length > 0; if (v instanceof PyDict || v instanceof PySet) return v.m.size > 0; if (v instanceof PyTuple || v instanceof PyBytes) return v.a.length > 0;
  if (v instanceof PyRange) return v.n > 0; if (v instanceof PyView) return v.o.m.size > 0; if (v instanceof PyType) return true;
  const n = lookup(t, "__len__"); if (n !== undefined) return truth(call(n, [v]));
  return v instanceof PyObj && v.v !== undefined ? truth(v.v) : true;
}
$.truth = truth;
function eqv(a, b) { return a === b || truth($.eq(a, b)); }
function sameList(x, y) { if (x.length !== y.length) return false; for (let i = 0; i < x.length; i++) if (!eqv(x[i], y[i])) return false; return true; }
function equal(x, y) {
  const a = raw(x), b = raw(y);
  if (isNum(a) && isNum(b)) { if (isInt(a) && isInt(b)) return typeof a === "bigint" || typeof b === "bigint" ? BigInt(a) === BigInt(b) : Number(a) === Number(b); return typeof a === "bigint" ? a == flo0(b) : typeof b === "bigint" ? flo0(a) == b : flo(a) === flo(b); }
  if (typeof a === "string" || typeof b === "string") return a === b;
  if (Array.isArray(a) && Array.isArray(b)) return sameList(a, b);
  if (a instanceof PyTuple && b instanceof PyTuple) return sameList(a.a, b.a);
  if (a instanceof PyBytes && b instanceof PyBytes) return sameList(a.a, b.a);
  if (a instanceof PyDict && b instanceof PyDict) { if (a.m.size !== b.m.size) return false; for (const [k, v] of a.m.values()) { const w = dictGet(b, k); if (w === undefined || !eqv(v, w)) return false; } return true; }
  if ((a instanceof PySet || a instanceof PyView) && (b instanceof PySet || b instanceof PyView)) { const p = a instanceof PyView ? $.set_(list(a)) : a, q = b instanceof PyView ? $.set_(list(b)) : b; if (p.m.size !== q.m.size) return false; for (const v of p.m.values()) if (!setHas(q, v)) return false; return true; }
  if (a instanceof PyRange && b instanceof PyRange) return a.n === b.n && (a.n === 0 || (a.a === b.a && (a.n === 1 || a.s === b.s)));
  if (a instanceof PyMeth && b instanceof PyMeth) return a.f === b.f && a.self === b.self;
  if (a instanceof PySlice && b instanceof PySlice) return eqv(a.a, b.a) && eqv(a.b, b.b) && eqv(a.s, b.s);
  if (a instanceof PyAlias && b instanceof PyAlias) return a.origin === b.origin && a.text === b.text && sameList(a.args, b.args);
  return a === b;
}
const flo0 = (v) => (v instanceof PyFloat ? v.v : Number(v));
$.eq = (a, b) => {
  if (typeof a === "number" && typeof b === "number") return a === b;
  if (typeof a === "string" && typeof b === "string") return a === b;
  if (a instanceof PyMissing) trap(a.name); if (b instanceof PyMissing) trap(b.name);
  if (a instanceof PyObj || b instanceof PyObj || (a && a.c && a.c.d.__eq__) || (b && b.c && b.c.d.__eq__)) {
    const f = a === null ? undefined : lookup(typeOf(a), "__eq__"), g = b === null ? undefined : lookup(typeOf(b), "__eq__");
    if (f !== undefined) { const r = call(f, [a, b]); if (r !== NotImplemented) return r; }
    if (g !== undefined) { const r = call(g, [b, a]); if (r !== NotImplemented) return r; }
  }
  return equal(a, b);
};
$.ne = (a, b) => { if (a instanceof PyObj) { const f = lookup(a.c, "__ne__"); if (f !== undefined) { const r = call(f, [a, b]); if (r !== NotImplemented) return r; } } const r = $.eq(a, b); return !truth(r); };
$.is = (a, b) => a === b || (a instanceof PyMeth && b instanceof PyMeth && false) || (a instanceof PyMissing && b instanceof PyMissing && a.name === b.name);
$.isnt = (a, b) => !$.is(a, b);
function points(s) { return /[\ud800-\udfff]/.test(s) ? Array.from(s) : null; }
function cmpStr(a, b) { if (a === b) return 0; if (points(a) || points(b)) { const x = Array.from(a), y = Array.from(b); for (let i = 0; i < x.length && i < y.length; i++) if (x[i] !== y[i]) return x[i].codePointAt(0) < y[i].codePointAt(0) ? -1 : 1; return x.length < y.length ? -1 : 1; } return a < b ? -1 : 1; }
function order(op, x, y) { // whether x op y, undefined when they have no order
  const a = raw(x), b = raw(y), by = (c) => (op === "lt" ? c < 0 : op === "le" ? c <= 0 : op === "gt" ? c > 0 : c >= 0);
  if (isNum(a) && isNum(b)) { const p = isInt(a) ? (typeof a === "bigint" ? a : Number(a)) : a.v, q = isInt(b) ? (typeof b === "bigint" ? b : Number(b)) : b.v; return op === "lt" ? p < q : op === "le" ? p <= q : op === "gt" ? p > q : p >= q; }
  if (typeof a === "string" && typeof b === "string") return by(cmpStr(a, b));
  const l = Array.isArray(a) && Array.isArray(b) ? [a, b] : (a instanceof PyTuple && b instanceof PyTuple) || (a instanceof PyBytes && b instanceof PyBytes) ? [a.a, b.a] : null;
  if (l) { for (let i = 0; i < l[0].length && i < l[1].length; i++) if (!eqv(l[0][i], l[1][i])) return truth($[op](l[0][i], l[1][i])); return by(l[0].length - l[1].length); }
  const p = a instanceof PyView ? $.set_(list(a)) : a, q = b instanceof PyView ? $.set_(list(b)) : b;
  if (p instanceof PySet && q instanceof PySet) { const sub = (s, t) => { for (const v of s.m.values()) if (!setHas(t, v)) return false; return true; }; return op === "le" ? sub(p, q) : op === "ge" ? sub(q, p) : op === "lt" ? p.m.size < q.m.size && sub(p, q) : q.m.size < p.m.size && sub(q, p); }
  return undefined;
}
const FLIP = { lt: "gt", gt: "lt", le: "ge", ge: "le" }, OPS = { lt: "<", gt: ">", le: "<=", ge: ">=" };
for (const op in FLIP) $[op] = (a, b) => {
  if (typeof a === "number" && typeof b === "number") return op === "lt" ? a < b : op === "le" ? a <= b : op === "gt" ? a > b : a >= b;
  if (a instanceof PyMissing) trap(a.name); if (b instanceof PyMissing) trap(b.name);
  const ta = typeOf(a), tb = typeOf(b);
  if (!PRIMITIVE.has(ta) || !PRIMITIVE.has(tb)) {
    const f = lookup(ta, `__${op}__`), g = lookup(tb, `__${FLIP[op]}__`);
    if (f !== undefined) { const r = call(f, [a, b]); if (r !== NotImplemented) return r; }
    if (g !== undefined) { const r = call(g, [b, a]); if (r !== NotImplemented) return r; }
  }
  const r = order(op, a, b);
  return r !== undefined ? r : fail("TypeError", `'${OPS[op]}' not supported between instances of '${ta.name}' and '${tb.name}'`);
};
$.in_ = (v, o) => {
  if (typeof o === "string") { if (typeof raw(v) !== "string") fail("TypeError", `'in <string>' requires string as left operand, not ${typeOf(v).name}`); return o.indexOf(raw(v)) >= 0; }
  if (o instanceof PyMissing) trap(o.name);
  if (o !== null && o !== undefined && !(o instanceof PyType)) { const f = lookup(typeOf(o), "__contains__"); if (mine(f)) return truth(call(f, [o, v])); }
  if (o instanceof PyDict) return dictGet(o, v) !== undefined; if (o instanceof PySet) return setHas(o, v);
  if (o instanceof PyView && o.kind === "keys") return dictGet(o.o, v) !== undefined;
  if (o instanceof PyRange) { v = raw(v); if (typeof v === "boolean") v = Number(v); if (typeof v === "number") return o.s > 0 ? v >= o.a && v < o.b && (v - o.a) % o.s === 0 : v <= o.a && v > o.b && (o.a - v) % -o.s === 0; }
  if (o instanceof PyBytes && v instanceof PyBytes) return findList(o.a, v.a, 0) >= 0;
  const it = iter(o); for (let x; (x = it.next()) !== END;) if (eqv(x, v)) return true;
  return false;
};
$.nin = (v, o) => !$.in_(v, o);
function hashText(s) { let h = 7; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 2147483647; return h; }
function hash(v) {
  if (typeof v === "number") return v === -1 ? -2 : v; if (typeof v === "string") return hashText(v); if (v === null) return 271828; if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "bigint") return norm(v % 2305843009213693951n);
  if (v instanceof PyFloat) return Number.isInteger(v.v) ? hash(norm(BigInt(v.v))) : hashText("f" + v.v);
  if (v instanceof PyTuple) { const f = lookup(v.c, "__hash__"); if (f) return call(f, [v]); let h = 3; for (const x of v.a) h = (h * 1000003 + Number(BigInt(hash(x)) % 2147483647n)) % 2147483647; return h; }
  if (Array.isArray(v) || v instanceof PyDict || (v instanceof PySet && v.c !== T.frozenset) || (v instanceof PyBytes && v.c === T.bytearray)) { const f = lookup(typeOf(v), "__hash__"); if (f) return call(f, [v]); fail("TypeError", `unhashable type: '${typeOf(v).name}'`); }
  if (v instanceof PySet) { let h = 5; for (const x of v.m.values()) h = (h + Number(BigInt(hash(x)) % 2147483647n)) % 2147483647; return h; }
  if (v instanceof PyBytes) return hashText("b" + v.a.join());
  if (v instanceof PyObj) { const f = lookup(v.c, "__hash__"); if (f === null) fail("TypeError", `unhashable type: '${v.c.name}'`); if (f !== undefined) return call(f, [v]); if (v.v !== undefined) return hash(v.v); }
  return idOf(v);
}
const idBox = new Map();
function idOf(v) { if (v instanceof PyObj || v instanceof PyType) return (v.id || (v.id = ids++)) * 16 + 140000000000000; if (!idBox.has(v)) idBox.set(v, ids++); return idBox.get(v) * 16 + 140000000000000; }
const custom = (k) => k instanceof PyObj ? k.v === undefined && lookup(k.c, "__hash__") !== undefined : false;
function keyOf(k) { // equal keys give the same primitive or object; null for a key with its own __hash__
  if (typeof k === "string" || typeof k === "number") return k;
  if (typeof k === "boolean") return k ? 1 : 0; if (k === null) return null; if (typeof k === "bigint") return "\0b" + k;
  if (k instanceof PyFloat) return Number.isInteger(k.v) ? keyOf(norm(BigInt(k.v))) : k.v !== k.v ? k : "\0f" + k.v;
  if (k instanceof PyTuple) { let r = "\0t"; for (const x of k.a) { const q = custom(x) ? "\0h" + hash(x) : keyOf(x); r += typeof q === "string" ? "s" + q.length + ":" + q : typeof q === "number" ? "n" + q + ";" : q === null ? "N" : "o" + idOf(q) + ";"; } return r; }
  if (k instanceof PyObj) { if (custom(k)) return undefined; if (k.v !== undefined && !k.c.flags.enum) return keyOf(k.v); return k; }
  if (Array.isArray(k) || k instanceof PyDict || k instanceof PySet || k instanceof PyBytes) { const h = hash(k); return k instanceof PyBytes ? "\0y" + k.a.join() : "\0z" + Array.from(k.m.values()).map((x) => String(typeof keyOf(x) === "object" ? idOf(x) : typeof keyOf(x) + keyOf(x))).sort().join("|") + (h ? "" : ""); }
  if (k instanceof PyMeth) return "\0m" + idOf(k.f) + "," + idOf(k.self); if (k instanceof PyMissing) trap(k.name);
  return k;
}
function place(o, k, make) { // the place of k in the map of a dict or set
  const q = keyOf(k); if (q !== undefined) return q;
  const h = hash(k), n = (o.chains && o.chains.get(h)) || 0; let free = -1;
  for (let i = 0; i < n; i++) { const e = o.m.get("\0h" + h + "#" + i); if (e === undefined) { free = i; continue; } if (eqv(o instanceof PyDict ? e[0] : e, k)) return "\0h" + h + "#" + i; }
  if (!make) return "\0"; if (free < 0) { free = n; (o.chains || (o.chains = new Map())).set(h, n + 1); }
  return "\0h" + h + "#" + free;
}
const dictGet = (o, k) => { const e = o.m.get(place(o, k, false)); return e === undefined ? undefined : e[1]; };
const dictSet = (o, k, v) => { const p = place(o, k, true), e = o.m.get(p); if (e) e[1] = v; else o.m.set(p, [k, v]); if (o.owner) o.owner.d[k] = v; };
const dictDel = (o, k) => { const p = place(o, k, false), e = o.m.get(p); if (!e) return undefined; o.m.delete(p); if (o.owner) delete o.owner.d[k]; return e[1]; };
const copyDict = (o) => { const r = new PyDict(); for (const [k, v] of o.m.values()) dictSet(r, k, v); return r; };
const setHas = (o, k) => o.m.has(place(o, k, false)), setAdd = (o, k) => { const p = place(o, k, true); if (!o.m.has(p)) o.m.set(p, k); };
$.dictSet = dictSet; $.setAdd = setAdd;
const dict = (l) => { const r = new PyDict(); for (const [k, v] of l) { if (k === undefined) for (const [a, b] of pairs(v)) dictSet(r, a, b); else dictSet(r, k, v); } return r; };
$.dict = dict;
$.set_ = (l) => { const r = new PySet(); for (const v of l) setAdd(r, v); return r; };
const tuple = (a) => new PyTuple(a);
$.tuple = tuple;
$.bytes = (a) => new PyBytes(a); $.bytesOf = (s) => new PyBytes(Array.from(s, (c) => c.charCodeAt(0)));
$.slice = (a, b, c) => new PySlice(a, b, c);

/* ---- iteration ---- */
const fromArray = (a) => { let i = 0; return new PyIter(() => (i < a.length ? a[i++] : END), "list_iterator"); };
function iter(o) {
  if (Array.isArray(o) && !o.$c) return fromArray(o);
  if (o instanceof PyIter || o instanceof PyGen) return o;
  if (typeof o === "string") return fromArray(points(o) || o.split(""));
  if (o instanceof PyMissing) trap(o.name);
  if (o !== null && o !== undefined) {
    const t = typeOf(o), f = o instanceof PyType ? (o.meta && lookup(o.meta, "__iter__")) : lookup(t, "__iter__");
    if (mine(f)) { const r = call(f, [o]); if (r instanceof PyIter || r instanceof PyGen) return r; return stepper(r); }
    if (Array.isArray(o)) return fromArray(o);
    if (o instanceof PyTuple || o instanceof PyBytes) return fromArray(o.a);
    if (o instanceof PyDict) return view(o, "keys"); if (o instanceof PyView) return view(o.o, o.kind);
    if (o instanceof PySet) { const n = o.m.size, it = o.m.values(); return new PyIter(() => { if (o.m.size !== n) fail("RuntimeError", "Set changed size during iteration"); const r = it.next(); return r.done ? END : r.value; }); }
    if (o instanceof PyRange) { let i = 0; return new PyIter(() => (i < o.n ? o.a + o.s * i++ : END)); }
    if (o instanceof PyType && o.flags.enum) return fromArray(o.flags.enum);
    if (o instanceof PyObj) { if (typeof o.v === "string") return iter(o.v); if (lookup(t, "__getitem__") !== undefined) { let i = 0; return new PyIter(() => { try { return item(o, i++); } catch (e) { if (e instanceof PyObj && isSub(e.c, T.IndexError)) return END; throw e; } }); } }
  }
  return fail("TypeError", `'${typeOf(o).name}' object is not iterable`);
}
function stepper(r) {
  const n = lookup(typeOf(r), "__next__");
  if (n === undefined) { if (typeOf(r).miss) trap(typeOf(r).miss); fail("TypeError", `iter() returned non-iterator of type '${typeOf(r).name}'`); }
  const it = new PyIter(() => { try { return call(n, [r]); } catch (e) { if (e instanceof PyObj && isSub(e.c, T.StopIteration)) { it.value = $.get(e, "value"); return END; } throw e; } });
  it.of = r; return it;
}
function view(o, kind) { const n = o.m.size, it = o.m.values(); return new PyIter(() => { if (o.m.size !== n) fail("RuntimeError", "dictionary changed size during iteration"); const r = it.next(); return r.done ? END : kind === "keys" ? r.value[0] : kind === "values" ? r.value[1] : tuple([r.value[0], r.value[1]]); }); }
function list(o) { if (Array.isArray(o) && !o.$c) return o; if (o instanceof PyTuple && T.tuple === o.c) return o.a; const r = [], it = iter(o); for (let x; (x = it.next()) !== END;) r.push(x); return r; }
$.iter = iter; $.list = list;
$.unpack = (v, n, star) => {
  if (!Array.isArray(v) && !(v instanceof PyTuple)) { try { iter(v); } catch (e) { if (e instanceof PyObj && isSub(e.c, T.TypeError)) fail("TypeError", `cannot unpack non-iterable ${typeOf(v).name} object`); throw e; } }
  const l = list(v);
  if (star < 0) { if (l.length !== n) fail("ValueError", l.length > n ? `too many values to unpack (expected ${n}${Array.isArray(v) || v instanceof PyTuple ? ", got " + l.length : ""})` : `not enough values to unpack (expected ${n}, got ${l.length})`); return l === v ? l.slice() : l; }
  if (l.length < n - 1) fail("ValueError", `not enough values to unpack (expected at least ${n - 1}, got ${l.length})`);
  const tail = n - 1 - star; return [...l.slice(0, star), l.slice(star, l.length - tail), ...l.slice(l.length - tail)];
};
$.gen = (g) => new PyGen(g); $.agen = (g) => new PyGen(g, "async_generator");
$.from = function* (o) {
  const it = iter(o); let how = "next", v = null;
  for (;;) {
    let r;
    if (it instanceof PyGen) { r = it.step(how, v); if (r === END) return it.value; }
    else if (how === "throw") throw v; else if (it.of && v !== null) r = callm(it.of, "send", [v]); else { r = it.next(); if (r === END) return it.value === undefined ? null : it.value; }
    try { v = yield r; how = "next"; if (v === undefined) v = null; } catch (e) { how = "throw"; v = e; }
  }
};
method("generator", {
  __iter__: ([g]) => g, __next__: ([g]) => stop(g.step("next", null), g), send: ([g, v]) => stop(g.step("next", v), g), close: ([g]) => { if (!g.done) { if (!g.started) g.done = true; else { try { const r = g.step("throw", $.make("GeneratorExit")); if (r !== END) fail("RuntimeError", "generator ignored GeneratorExit"); } catch (e) { if (!(e instanceof PyObj && isSub(e.c, T.GeneratorExit))) throw e; } } } return null; },
  throw: ([g, e, v]) => stop(g.step("throw", $.raise(v !== undefined && v !== null ? v : e)), g),
});
for (const n of ["send", "close", "throw"]) T.coroutine.d[n] = T.generator.d[n];
function stop(v, g) { if (v !== END) return v; const e = $.make("StopIteration"); e.d.value = g && g.value !== undefined ? g.value : null; if (e.d.value !== null) e.d.args = tuple([e.d.value]); throw e; }
method("iterator", { __iter__: ([i]) => i, __next__: ([i]) => stop(i.next(), i) });

/* ---- async: a coroutine yields the futures it waits for ---- */
$.item_ = (v) => ({ item: v });
const AWAIT = (o) => { if (o instanceof PyGen && o.kind === "coroutine") return o; if (o instanceof PyObj && isSub(o.c, T.Future)) return o; if (o instanceof PyMissing) trap(o.name); const f = o === null ? undefined : lookup(typeOf(o), "__await__"); if (f !== undefined) return iter(call(f, [o])); if (o instanceof PyGen) return o; return fail("TypeError", `object ${typeOf(o).name} can't be used in 'await' expression`); };
$.await_ = function* (o) {
  o = AWAIT(o);
  if (o instanceof PyObj) { if (!o.done) yield o; if (!o.done) fail("RuntimeError", "await wasn't used with future"); return futureResult(o); }
  return yield* $.from(o);
};
$.aiter = (o) => { if (o instanceof PyGen && o.kind === "async_generator") return o; const f = lookup(typeOf(o), "__aiter__"); if (f === undefined) fail("TypeError", `'async for' requires an object with __aiter__ method, got ${typeOf(o).name}`); const r = call(f, [o]); return r instanceof PyGen ? r : { of: r }; };
$.anext = function* (it) {
  if (it instanceof PyGen) return yield* pull(it, "next", null);
  try { return yield* $.await_(callm(it.of, "__anext__", [])); } catch (e) { if (e instanceof PyObj && isSub(e.c, T.StopAsyncIteration)) return END; throw e; }
};
function* pull(g, how, v) { for (;;) { const r = g.step(how, v); if (r === END) return END; if (r !== null && typeof r === "object" && r.item !== undefined) return r.item; try { v = yield r; how = "next"; } catch (e) { v = e; how = "throw"; } } }
const coro = (g) => new PyGen(g, "coroutine");
method("async_generator", { __aiter__: ([g]) => g, __anext__: ([g]) => coro((function* () { const r = yield* pull(g, "next", null); if (r === END) throw $.make("StopAsyncIteration"); return r; })()), asend: ([g, v]) => coro((function* () { const r = yield* pull(g, "next", v); if (r === END) throw $.make("StopAsyncIteration"); return r; })()), aclose: ([g]) => coro((function* () { if (!g.done && g.started) { try { yield* pull(g, "throw", $.make("GeneratorExit")); } catch (e) { if (!(e instanceof PyObj && isSub(e.c, T.GeneratorExit))) throw e; } } g.done = true; return null; })()) });
type("Future"); type("Task", T.Future);
const loop = { ready: [], timers: [], now: 0, seq: 0, current: null };
const future = (c) => { const f = new PyObj(c || T.Future); f.done = false; f.res = null; f.err = null; f.waits = []; f.cancelled = false; return f; };
const settle = (f, v, e) => { if (f.done) return; f.done = true; f.res = v; f.err = e; const w = f.waits; f.waits = []; for (const x of w) loop.ready.push(() => x(f)); };
const futureResult = (f) => { if (f.err) throw f.err; return f.res; };
function task(o, name) {
  if (o instanceof PyObj && isSub(o.c, T.Future)) return o;
  const g = AWAIT(o), t = future(T.Task); t.name = name || "Task-" + ++loop.seq; t.g = g; t.waiting = null;
  t.step = (how, v) => {
    const keep = loop.current; loop.current = t;
    try {
      if (t.mustCancel) { t.mustCancel = false; how = "throw"; v = $.make("CancelledError"); }
      const r = g.step(how, v);
      if (r === END) settle(t, g.value, null); else if (r === null) loop.ready.push(() => t.step("next", null)); else { t.waiting = r; const go = () => { if (t.waiting !== r) return; t.waiting = null; t.step("next", null); }; if (r.done) loop.ready.push(go); else r.waits.push(go); }
    } catch (e) { if (!(e instanceof PyObj)) throw e; if (isSub(e.c, T.CancelledError)) t.cancelled = true; settle(t, null, e); } finally { loop.current = keep; }
  };
  loop.ready.push(() => t.step("next", null));
  return t;
}
function runUntil(f) {
  while (!f.done) {
    if (loop.ready.length) { const l = loop.ready; loop.ready = []; for (const x of l) x(); continue; }
    if (!loop.timers.length) fail("RuntimeError", "the event loop has nothing left to run");
    loop.timers.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const [at, , go] = loop.timers.shift(), wait = at - performance.now(); if (wait > 0) pause(wait);
    go();
  }
  return futureResult(f);
}
const pause = (ms) => { const end = performance.now() + ms; while (performance.now() < end) { /* wait */ } };
const later = (s, go) => { const t = [performance.now() + Math.max(0, s) * 1000, ++loop.seq, go]; loop.timers.push(t); return t; };
function cancel(f, msg) { if (f.done) return false; if (f.g) { const w = f.waiting; f.waiting = null; if (w && w.g) { f.waiting = w; cancel(w, msg); return true; } if (w) loop.ready.push(() => f.step("throw", $.make("CancelledError"))); else f.mustCancel = true; return true; } f.cancelled = true; settle(f, null, $.make("CancelledError")); return true; }
method("Future", { done: ([f]) => f.done, result: ([f]) => (f.done ? futureResult(f) : fail("RuntimeError", "Result is not set.")), exception: ([f]) => f.err, set_result: ([f, v]) => { settle(f, v, null); return null; }, set_exception: ([f, e]) => { settle(f, null, $.raise(e)); return null; }, cancel: ([f]) => cancel(f), cancelled: ([f]) => f.cancelled, add_done_callback: ([f, g]) => { const go = () => call(g, [f]); if (f.done) loop.ready.push(go); else f.waits.push(go); return null; }, get_name: ([f]) => f.name || "", set_name: ([f, n]) => { f.name = n; return null; } });

/* ---- exceptions ---- */
const handling = [];
$.raise = (e, cause) => {
  if (e instanceof PyMissing) trap(e.name);
  if (e instanceof PyType) e = call(e, []);
  if (!(e instanceof PyObj) || !isSub(e.c, T.BaseException)) { if (e instanceof PyObj && e.c.miss) trap(e.c.miss); return $.make("TypeError", "exceptions must derive from BaseException"); }
  if (cause !== undefined) { e.d.__cause__ = cause instanceof PyType ? call(cause, []) : cause; e.d.__suppress_context__ = true; }
  if (handling.length && handling[handling.length - 1] !== e && !e.d.__context__) e.d.__context__ = handling[handling.length - 1];
  return e;
};
$.caught = (e) => {
  if (!(e instanceof PyObj)) { if (e instanceof RangeError && /call stack/.test(e.message)) e = $.make("RecursionError", "maximum recursion depth exceeded"); else throw e; }
  handling.push(e); return e;
};
$.handled = () => { handling.pop(); };
$.current = () => (handling.length ? handling[handling.length - 1] : $.make("RuntimeError", "No active exception to reraise"));
$.matches = (e, t) => { if (t instanceof PyTuple) return t.a.some((x) => $.matches(e, x)); if (t instanceof PyMissing) return false; if (!(t instanceof PyType)) fail("TypeError", "catching classes that do not inherit from BaseException is not allowed"); return isSub(e.c, t); };
$.exit = (e) => [e.c, e, null];
method("BaseException", {
  __new__: ([t, ...a]) => { const e = new PyObj(t); e.d.args = tuple(a); e.d.__cause__ = null; e.d.__traceback__ = null; if (isSub(t, T.StopIteration)) e.d.value = a.length ? a[0] : null; if (isSub(t, T.SystemExit)) e.d.code = a.length ? a.length === 1 ? a[0] : tuple(a) : null; if (isSub(t, T.OSError) && a.length > 1) { e.d.errno = a[0]; e.d.strerror = a[1]; e.d.filename = a.length > 2 ? a[2] : null; } return e; },
  __init__: ([e, ...a]) => { e.d.args = tuple(a); return null; },
  __str__: ([e]) => { const a = e.d.args.a; if (isSub(e.c, T.OSError) && a.length > 1) return `[Errno ${str(a[0])}] ${str(a[1])}` + (a.length > 2 ? ": " + repr(a[2]) : ""); return a.length === 0 ? "" : a.length === 1 ? (isSub(e.c, T.KeyError) ? repr(a[0]) : str(a[0])) : repr(e.d.args); },
  __repr__: ([e]) => e.c.name + "(" + e.d.args.a.map(repr).join(", ") + ")", with_traceback: ([e]) => e, add_note: ([e, n]) => { (e.d.__notes__ || (e.d.__notes__ = [])).push(n); return null; },
});

/* ---- text ---- */
function floatText(v) {
  if (v !== v) return "nan"; if (!isFinite(v)) return v > 0 ? "inf" : "-inf";
  if (v === 0) return 1 / v < 0 ? "-0.0" : "0.0";
  const [m, x] = Math.abs(v).toExponential().split("e"), d = m.replace(".", ""), e = Number(x), s = v < 0 ? "-" : "";
  if (e >= 16 || e < -4) return s + d[0] + (d.length > 1 ? "." + d.slice(1) : "") + "e" + (e < 0 ? "-" : "+") + (Math.abs(e) < 10 ? "0" : "") + Math.abs(e);
  if (e < 0) return s + "0." + "0".repeat(-e - 1) + d;
  return s + (d.length > e + 1 ? d.slice(0, e + 1) + "." + d.slice(e + 1) : d + "0".repeat(e + 1 - d.length) + ".0");
}
// The characters that Python does not print (str.isprintable, Unicode 15.1.0): distances in base 36 between the places where that changes.
let unprinted = null;
const HIDDEN = "3j y c 1 ju 2 6 4 7 1 1 1 k 1 b1 1 12 2 1e 2 3 1 1j 8 r 4 6 h m 1 5c 1 1c 2 1n 2 2t e 1n 2 1d 2 f 1 s 2 1 1 b 5 v 9 22 1 4h 1 8 2 2 2 m 1 7 1 1 3 4 2 9 2 2 2 4 8 1 4 2 1 5 2 p 2 3 1 6 4 2 2 m 1 7 1 2 1 2 1 2 2 1 1 5 4 2 2 3 3 1 7 4 1 1 7 h a 3 1 9 1 3 1 m 1 7 1 2 1 5 2 a 1 3 1 3 2 1 f 4 2 c 7 7 1 3 1 8 2 2 2 m 1 7 1 2 1 5 2 9 2 2 2 3 7 3 4 2 1 5 2 i a 2 1 6 3 3 1 4 3 2 1 1 1 2 3 2 3 3 3 c 4 5 3 3 1 4 2 1 6 1 e l 5 d 1 3 1 n 1 g 2 9 1 3 1 4 7 2 1 3 2 1 2 4 2 a 7 m 1 3 1 n 1 a 1 5 2 9 1 3 1 4 7 2 6 2 1 4 2 a 1 3 c d 1 3 1 1f 1 3 1 6 4 g 2 q 1 3 1 i 3 o 1 9 1 1 2 7 3 1 4 6 1 1 1 8 6 a 2 3 c 1m 4 t 11 2 1 1 1 5 1 o 1 1 1 n 2 5 1 1 1 7 1 a 2 4 w 20 1 10 4 13 1 10 1 f 1 d 11 5i 1 1 5 1 2 ah 1 4 2 7 1 1 1 4 2 15 1 4 2 x 1 4 2 7 1 1 1 4 2 f 1 1l 1 4 2 1v 2 w 3 q 6 2e 2 6 2 hs 1 s 3 2h 7 m 9 o 9 k c d 1 3 1 2 c 2m 2 a 6 a 6 e 1 b 6 2h 7 17 5 1y a v 1 c 4 c 4 1 3 16 2 5 b 18 4 q 6 b 3 1q 2 1t 1 t 2 b 6 a 6 e 2 v 1d 25 3 1b 1 38 8 1o 3 f 3 1o 7 17 2 b 8 17 5 eu 2 6 2 12 2 6 2 8 1 1 1 1 1 1 1 v 2 1h 1 f 1 e 2 6 1 j 2 3 1 9 h o 8 1b h 2 2 r 1 d 3 x f x f 3w 4 if p b l 1ec 2 w 1 9p 5 19 1 1 5 1 2 1k 7 2 e o 9 7 1 7 1 7 1 7 1 7 1 7 1 7 1 7 1 3i y q 1 2h c 5y q g 1 1r 1 2e 2 2v 5 17 1 2m 1 2c b 1c 1 mlp 3 1j 9 9o k 54 8 5n 5 2 1 1 1 5 o 1n 3 a 6 1k 8 1y 8 c 6 38 b u 3 26 1 b 4 x 1 1j 9 e 2 a 2 2v o s a 6 2 6 2 6 9 7 1 7 1 1o 4 3i 2 a 6 8mc c n 4 1d 6is a6 2 2y 12 7 c 5 5 q 1 5 1 1 1 2 1 2 1 3h g cd 2 1i 7 1 w 16 6 1f 1 j 1 4 4 5 1 3r 4 5a 3 6 2 6 2 6 2 3 3 7 1 7 d 2 2 c 1 q 1 j 1 2 1 f 2 e y 3f 5 3 4 19 3 2g 1 d 3 1 1b 1a 3m t 3 1d f s 4 10 9 u 5 17 5 u 1 11 4 e 16 4e 2 a 6 10 4 10 4 14 8 1g b c 1 f 1 7 1 2 1 b 1 f 1 7 1 2 1v 8n 9 m a 8 o 6 1 16 1 9 1x 6 2 1 1 18 1 2 3 1 2 n 1 20 8 9 1c j 1 2 5 x 3 r 5 1 1s 1k 4 k 2 1e 1 2 5 8 1 3 1 t 2 3 4 a 7 9 7 1s w 13 4 c 9 1i 3 t 2 r 5 q 7 4 c 7 28 21 1j 1f d 1f 7 1a 8 a 86 v 1 16 1 3 2 2 23 17 8 16 m q 12 s k n 9 26 4 10 9 1q 1 5 d p 7 a 6 1h 1 i 8 13 9 2o 1 k b i 1 1b 1q 7 1 1 1 4 1 f 1 b 6 1n 5 a 6 4 1 8 2 2 2 m 1 7 1 2 1 5 1 a 2 2 2 3 2 1 6 1 5 7 2 7 3 5 3v 2k 1 5 u 20 8 a 4m 1i 2 12 y 1x b a 6 d j 1m 6 a 1i r 2 f 4 n 55 1o 2s 2b c 8 2 1 2 8 1 2 1 u 1 2 2 c 9 a 1y 8 2 1a 2 b r 20 8 2b d 21 7 a 6u 9 1 19 1 e a t 3 w 2 m 1 e 21 7 1 2 1 18 3 1 1 2 1 9 8 a 6 6 1 2 1 11 1 2 1 6 7 a 8m p 7 h 1 15 3 s 2e 1 f 1e d pn 2u 33 1 5 b 5g 218 2r d ts g m 33e g7 6nt ft 7 v 1 a 4 29 1 a 6 u 2 6 a 1y a a 1 7 1 l 5 j j4 2j 2t 23 4 1l 7 h 1s 5 b 2 e 4qg 8 ye 16 9 6w7 4 1 7 1 2 1 83 f 1 t 3 2 1 e 4 8 b0 1s4 2z 5 d 3 9 7 a 2 4 3mo 1a 2 n 9 38 1o 6u a 13 2 22 8 34 l 1y 3e k c k c 2f 9 p 3r 2d 1 1z 1 2 2 1 2 2 2 4 1 c 1 1 1 7 1 1t 1 4 2 8 1 7 1 s 1 4 1 5 1 1 3 7 1 9g 2 84 2 ji f 5 1 f uo v 6 6 5x 7 1 h 2 7 1 2 1 5 5 1q x 1 34 19 3 e 2 a 4 2 8w v h 1m 5 1 cw 16 km 7 1 4 1 2 1 f 1 5h 2 g 15 24 4 a 4 2 lt 1w 24 1p 5e 4 1 r 1 2 1 1 2 1 1 a 1 4 1 1 1 1 6 1 4 1 1 1 1 1 1 3 1 2 1 1 2 1 1 1 1 1 1 1 1 1 1 2 1 1 2 4 1 7 1 4 1 4 1 1 1 a 1 h 5 3 1 5 1 h 1g 2 7i 18 4 2s c f 2 f 1 f 1 11 a 4u 1k t d 18 4 9 7 2 e 6 4a rc 4 h 3 d 3 3b 4 2n 6 c 4 1 f c 4 1k 8 a 6 14 8 u 2 2 26 9g c e 2 d 3 9 7 1a 1 7 8 e 4 9 7 9 7 43 1 1j 11 a sm wyo w 37e 6 66 2 4g2 e 5rl f ha 1wi f2 15u 3t7 5 38g f9e8 6o";
const printable = (n) => {
  if (n < 127) return n > 31;
  if (!unprinted) { let at = 0; unprinted = HIDDEN.split(" ").map((d) => (at += parseInt(d, 36))); }
  let lo = 0, hi = unprinted.length; while (lo < hi) { const k = (lo + hi) >> 1; if (unprinted[k] <= n) lo = k + 1; else hi = k; }
  return lo % 2 === 0;
};
function quoteText(s, ascii) {
  const q = s.indexOf("'") >= 0 && s.indexOf('"') < 0 ? '"' : "'"; let r = "";
  for (const c of Array.from(s)) { const n = c.codePointAt(0); r += c === q || c === "\\" ? "\\" + c : c === "\n" ? "\\n" : c === "\r" ? "\\r" : c === "\t" ? "\\t" : (ascii && n > 126) || !printable(n) ? (n > 0xffff ? "\\U" + n.toString(16).padStart(8, "0") : n > 255 ? "\\u" + n.toString(16).padStart(4, "0") : "\\x" + n.toString(16).padStart(2, "0")) : c; }
  return q + r + q;
}
const bytesText = (a) => { let r = ""; const q = a.indexOf(39) >= 0 && a.indexOf(34) < 0 ? '"' : "'"; for (const n of a) r += n === 92 ? "\\\\" : n === 10 ? "\\n" : n === 13 ? "\\r" : n === 9 ? "\\t" : n < 32 || n > 126 ? "\\x" + n.toString(16).padStart(2, "0") : n === q.charCodeAt(0) ? "\\" + q : String.fromCharCode(n); return "b" + q + r + q; };
const inside = [];
const nested = (o, empty, f) => { if (inside.indexOf(o) >= 0) return empty; inside.push(o); try { return f(); } finally { inside.pop(); } };
const typeText = (t) => (t === null ? "None" : t instanceof PyType ? (T[t.name] === t ? t.name : (t.d.__module__ || "builtins") + "." + (t.qual || t.name)) : t === Ellipsis_ ? "..." : t instanceof PyTuple || Array.isArray(t) ? "[" + list(t).map(typeText).join(", ") + "]" : repr(t));
function repr(o) {
  if (typeof o === "string") return quoteText(o); if (typeof o === "number" || typeof o === "bigint") return String(o);
  if (o === null || o === undefined) return "None"; if (o === true) return "True"; if (o === false) return "False";
  if (o instanceof PyFloat) return floatText(o.v); if (o instanceof PyMissing) trap(o.name);
  const t = typeOf(o);
  if (!(o instanceof PyType)) { const f = lookup(t, "__repr__"); if (f !== undefined) { const r = call(f, [o]); if (typeof raw(r) !== "string") fail("TypeError", `__repr__ returned non-string (type ${typeOf(r).name})`); return raw(r); } } else if (o.meta) { const f = lookup(o.meta, "__repr__"); if (f) return call(f, [o]); }
  if (Array.isArray(o)) return nested(o, "[...]", () => "[" + o.map(repr).join(", ") + "]");
  if (o instanceof PyTuple) return nested(o, "(...)", () => "(" + o.a.map(repr).join(", ") + (o.a.length === 1 ? ",)" : ")"));
  if (o instanceof PyDict) return nested(o, "{...}", () => "{" + Array.from(o.m.values()).map(([k, v]) => repr(k) + ": " + repr(v)).join(", ") + "}");
  if (o instanceof PySet) { const b = Array.from(o.m.values()).map(repr).join(", "); return o.c === T.set ? (b ? "{" + b + "}" : "set()") : o.c.name + (b ? "({" + b + "})" : "()"); }
  if (o instanceof PyBytes) return o.c === T.bytearray ? "bytearray(" + bytesText(o.a) + ")" : bytesText(o.a);
  if (o instanceof PyType) return o.flags.enum ? `<enum '${o.name}'>` : `<class '${typeText(o)}'>`;
  if (o instanceof PyRange) return `range(${o.a}, ${o.b}${o.s !== 1 ? ", " + o.s : ""})`; if (o instanceof PySlice) return `slice(${repr(o.a)}, ${repr(o.b)}, ${repr(o.s)})`;
  if (o instanceof PyView) return `dict_${o.kind}([${list(o).map(repr).join(", ")}])`;
  if (o instanceof PyAlias) { if (o.union) return o.args.map(typeText).join(" | "); return o.args.length ? `${o.text}[${o.args.map(typeText).join(", ")}]` : o.text; }
  const at = " at 0x" + idOf(o).toString(16).padStart(16, "0").toUpperCase();
  if (typeof o === "function") return o.$b !== undefined ? `<built-in function ${o.$b}>` : `<function ${o.$q}${at}>`;
  if (o instanceof PyMeth) return `<bound method ${o.f.$q || o.f.$b} of ${repr(o.self)}>`;
  if (o.$mod) return `<module '${o.$mod}'>`; if (o instanceof PyGen) return `<${o.kind} object${at}>`;
  if (o instanceof PyObj) { if (o.text) return o.text; if (o.v !== undefined) return repr(o.v); return `<${typeText(t)} object${at}>`; }
  return `<${t.name} object${at}>`;
}
$.repr = repr;
function str(o) {
  if (typeof o === "string") return o;
  if (o instanceof PyObj || (o !== null && typeof o === "object" && o.c && T[o.c.name] !== o.c)) { const f = lookup(o.c, "__str__"); if (f !== undefined) { const r = call(f, [o]); if (typeof raw(r) !== "string") fail("TypeError", `__str__ returned non-string (type ${typeOf(r).name})`); return raw(r); } if (typeof o.v === "string") return o.v; }
  return repr(o);
}
$.str = str;
const fixed = (v, p) => { // like toFixed, halves to even
  if (Math.abs(v) >= 1e21) { let t = BigInt(v).toString(); return p ? t + "." + "0".repeat(p) : t; }
  let t = v.toFixed(Math.min(p, 100));
  if (p < 60) { const x = Math.abs(v).toFixed(Math.min(100, p + 40)), dot = x.indexOf("."), rest = x.slice(dot + 1 + p); if (/^50*$/.test(rest)) { const cut = p ? x.slice(0, dot + 1 + p) : x.slice(0, dot), last = Number(cut[cut.length - 1]); if (last % 2 === 0) t = (v < 0 ? "-" : "") + cut; } }
  return Object.is(v, -0) || (v < 0 && t[0] !== "-") ? "-" + t.replace("-", "") : t;
};
const expo = (v, p) => v.toExponential(p).replace(/e([+-])(\d)$/, "e$10$2");
function general(v, p, alt) {
  if (p === 0) p = 1; if (v === 0) return (Object.is(v, -0) ? "-0" : "0") + (alt ? "." + "0".repeat(p - 1) : "");
  const e = Number(v.toExponential(p - 1).split("e")[1]); let s;
  if (e < -4 || e >= p) { s = expo(v, p - 1); if (!alt) s = s.replace(/\.?0+e/, "e"); } else { s = fixed(v, Math.max(0, p - 1 - e)); if (!alt && s.indexOf(".") >= 0) s = s.replace(/\.?0+$/, ""); }
  return s;
}
const group = (s, c, n) => { const m = /^(\d+|[0-9a-f]+)(.*)$/.exec(s); let r = "", d = m[1]; while (d.length > n) { r = c + d.slice(-n) + r; d = d.slice(0, -n); } return d + r + m[2]; };
function format(o, spec) {
  if (o instanceof PyMissing) trap(o.name);
  if (o !== null && !(o instanceof PyType)) { const f = lookup(typeOf(o), "__format__"); if (f !== undefined) return call(f, [o, spec]); }
  if (spec === "") return str(o);
  const v = raw(o), m = /^(?:([^{}])?([<>=^]))?([+\- ])?(z)?(#)?(0)?(\d+)?([,_])?(?:\.(\d+))?([a-zA-Z%])?$/.exec(spec), num = isNum(v);
  if (!num && typeof v !== "string") fail("TypeError", `unsupported format string passed to ${typeOf(o).name}.__format__`);
  if (!m) fail("ValueError", `Invalid format specifier '${spec}' for object of type '${typeOf(o).name}'`);
  let [, fill, align, sign, , alt, z, width, sep, prec, ty] = m, s, neg = false, pre = "";
  if (z && !align) { fill = "0"; align = num ? "=" : "<"; }
  if (typeof v === "string") { if (ty && ty !== "s") fail("ValueError", `Unknown format code '${ty}' for object of type 'str'`); if (align === "=") fail("ValueError", "'=' alignment not allowed in string format specifier"); s = prec !== undefined ? cut(v, 0, Number(prec)) : v; } else {
    if (isInt(v) && (!ty || "bcdnoxX".indexOf(ty) >= 0) && !(typeof v === "boolean" && !ty)) {
      const n = BigInt(v); neg = n < 0n; const a = neg ? -n : n;
      if (prec !== undefined) fail("ValueError", "Precision not allowed in integer format specifier");
      if (ty === "c") s = String.fromCodePoint(Number(a)); else { s = a.toString(ty === "b" ? 2 : ty === "o" ? 8 : ty === "x" || ty === "X" ? 16 : 10); if (ty === "X") s = s.toUpperCase(); if (alt && ty && ty !== "d") pre = "0" + ty; if (sep) s = group(s, sep, ty && "boxX".indexOf(ty) >= 0 ? 4 : 3); }
    } else {
      if (ty && "eEfFgGn%".indexOf(ty) < 0) fail("ValueError", `Unknown format code '${ty}' for object of type '${typeOf(o).name}'`);
      let x = flo(v); const p = prec === undefined ? 6 : Number(prec); neg = x < 0 || Object.is(x, -0); if (x !== x) neg = false; x = Math.abs(x);
      if (x !== x || !isFinite(x)) s = (x !== x ? "nan" : "inf") + (ty === "%" ? "%" : ""); else if (!ty) { if (prec === undefined) s = floatText(x); else { s = general(x, p, false); if (/^\d+$/.test(s)) s += p > s.length ? ".0" : ""; const e = Number(x.toExponential(Math.max(0, p - 1)).split("e")[1]); if (e >= p - 1 && s.indexOf("e") < 0 && x !== 0) { s = expo(x, Math.max(0, p - 1)).replace(/\.?0+e/, "e"); if (e < p) s = general(x, p, false); } } } else if (ty === "%") s = fixed(x * 100, p) + "%"; else if (ty === "f" || ty === "F") s = fixed(x, p); else if (ty === "e" || ty === "E") s = expo(x, p); else s = general(x, p, alt);
      if (ty === "E" || ty === "G" || ty === "F") s = s.toUpperCase(); if (sep && isFinite(x)) s = group(s, sep, 3);
    }
    pre = (neg ? "-" : sign === "+" ? "+" : sign === " " ? " " : "") + pre;
    align = align || ">";
  }
  const n = Number(width || 0), size = len(pre + s); fill = fill || " ";
  if (size >= n) return pre + s;
  if (align === "=" && fill === "0" && sep) { while (len(pre + s) < n) { const digits = s.replace(/[,_]/g, ""); s = group("0" + digits, sep, 3); } return pre + s; }
  const gap = n - size; s = align === "=" ? pre + fill.repeat(gap) + s : (pre = pre + s, align === "<" ? pre + fill.repeat(gap) : align === "^" ? fill.repeat(Math.floor(gap / 2)) + pre + fill.repeat(gap - Math.floor(gap / 2)) : fill.repeat(gap) + pre);
  return s;
}
const ascii = (o) => { let r = ""; for (const c of Array.from(repr(o))) { const n = c.codePointAt(0); r += n < 128 ? c : n < 256 ? "\\x" + n.toString(16).padStart(2, "0") : n < 65536 ? "\\u" + n.toString(16).padStart(4, "0") : "\\U" + n.toString(16).padStart(8, "0"); } return r; };
$.fmt = (v, conv, spec) => { if (conv) v = conv === "r" ? repr(v) : conv === "s" ? str(v) : ascii(v); return raw(format(v, spec)); };
function percent(s, arg) {
  const a = arg instanceof PyTuple ? arg.a : [arg]; let i = 0;
  const next = () => { if (i >= a.length) fail("TypeError", "not enough arguments for format string"); return a[i++]; };
  const r = s.replace(/%(?:\(([^)]*)\))?([-+ #0]*)(\*|\d+)?(?:\.(\*|\d+))?[hlL]?([a-zA-Z%])/g, (_, key, flags, width, prec, c) => {
    if (c === "%") return "%";
    if (width === "*") { width = index(next()); if (width < 0) { flags += "-"; width = -width; } } if (prec === "*") prec = index(next());
    const v = key !== undefined ? item(arg, key) : next(), left = flags.indexOf("-") >= 0, z = flags.indexOf("0") >= 0 && !left, sign = flags.indexOf("+") >= 0 ? "+" : flags.indexOf(" ") >= 0 ? " " : "", alt = flags.indexOf("#") >= 0 ? "#" : ""; let t;
    if (c === "s" || c === "r" || c === "a") { t = c === "s" ? str(v) : c === "r" ? repr(v) : ascii(v); if (prec !== undefined) t = t.slice(0, Number(prec)); } else if (c === "c") t = typeof v === "string" ? v : String.fromCodePoint(index(v));
    else { let n = raw(v); if (!isNum(n)) fail("TypeError", `%${c} format: a real number is required, not ${typeOf(v).name}`); if ("diuoxX".indexOf(c) >= 0) { if (n instanceof PyFloat) n = toInt(n); if (typeof n === "boolean") n = Number(n); return format(n, (left ? "<" : z ? "0=" : ">") + sign + alt + (width || "") + (c === "i" || c === "u" ? "d" : c)); } if (typeof n === "boolean") n = Number(n); return format(float(flo(n)), (left ? "<" : z ? "0=" : ">") + sign + alt + (width || "") + "." + (prec === undefined ? 6 : prec) + c); }
    const w = Number(width || 0), g = Math.max(0, w - len(t)); return left ? t + " ".repeat(g) : " ".repeat(g) + t;
  });
  if (i < a.length && !(arg instanceof PyDict) && !(arg instanceof PyObj && i === 0 && lookup(arg.c, "__getitem__")) && arg instanceof PyTuple) fail("TypeError", "not all arguments converted during string formatting");
  return r;
}
function formatText(s, a, k) {
  let auto = 0;
  const field = (f) => { const m = /^([^.[\]]*)(.*)$/.exec(f); let v; if (m[1] === "") v = arg(auto++); else if (/^\d+$/.test(m[1])) v = arg(Number(m[1])); else { v = k instanceof Map ? k.get(m[1]) : dictGet(k, m[1]); if (v === undefined) throw $.make("KeyError", m[1]); } const re = /\.([^.[\]]+)|\[([^\]]*)\]/g; for (let x; (x = re.exec(m[2]));) v = x[1] !== undefined ? $.get(v, x[1]) : item(v, /^\d+$/.test(x[2]) ? Number(x[2]) : x[2]); return v; };
  const arg = (i) => { if (i >= a.length) fail("IndexError", `Replacement index ${i} out of range for positional args tuple`); return a[i]; };
  const go = (t) => {
    let r = "", i = 0;
    while (i < t.length) {
      const c = t[i];
      if (c === "{" && t[i + 1] === "{") { r += "{"; i += 2; continue; } if (c === "}" && t[i + 1] === "}") { r += "}"; i += 2; continue; }
      if (c === "}") fail("ValueError", "Single '}' encountered in format string"); if (c !== "{") { r += c; i++; continue; }
      let d = 1, j = i + 1; while (j < t.length && d) { if (t[j] === "{") d++; else if (t[j] === "}") d--; j++; } if (d) fail("ValueError", "expected '}' before end of string");
      const b = t.slice(i + 1, j - 1), m = /^((?:[^:![\]]|\[[^\]]*\])*)(?:!([rsa]))?(?::([^]*))?$/.exec(b); r += $.fmt(field(m[1]), m[2] || "", m[3] ? go(m[3]) : ""); i = j;
    }
    return r;
  };
  return go(s);
}

/* ---- items ---- */
const range3 = (s, n) => { const st = s.s === null ? 1 : index(s.s); if (st === 0) fail("ValueError", "slice step cannot be zero"); const fix = (v, d) => { if (v === null) return d; v = index(v); if (v < 0) v = Math.max(v + n, st < 0 ? -1 : 0); return Math.min(v, st < 0 ? n - 1 : n); }; return [fix(s.a, st < 0 ? n - 1 : 0), fix(s.b, st < 0 ? -1 : n), st]; };
const pickList = (a, s) => { const [i, j, st] = range3(s, a.length); if (st === 1) return a.slice(i, Math.max(i, j)); const r = []; for (let x = i; st > 0 ? x < j : x > j; x += st) r.push(a[x]); return r; };
const cut = (s, a, b) => { const p = points(s); return p ? p.slice(a, b).join("") : s.slice(a, b); };
const at = (a, i, what) => { i = index(i); if (i < 0) i += a.length; if (i < 0 || i >= a.length) fail("IndexError", what + " index out of range"); return i; };
function len(o) {
  if (typeof o === "string") { const p = points(o); return p ? p.length : o.length; }
  if (o instanceof PyMissing) trap(o.name);
  if (o !== null && !(o instanceof PyType)) { const f = lookup(typeOf(o), "__len__"); if (mine(f)) return call(f, [o]); }
  if (Array.isArray(o)) return o.length; if (o instanceof PyDict || o instanceof PySet) return o.m.size; if (o instanceof PyTuple || o instanceof PyBytes) return o.a.length; if (o instanceof PyRange) return o.n; if (o instanceof PyView) return o.o.m.size; if (o instanceof PyObj && typeof o.v === "string") return len(o.v); if (o instanceof PyType && o.flags.enum) return o.flags.enum.length;
  return fail("TypeError", `object of type '${typeOf(o).name}' has no len()`);
}
function item(o, k) {
  if (Array.isArray(o) && typeof k === "number" && !o.$c) { const v = o[k < 0 ? k + o.length : k]; if (v === undefined) fail("IndexError", "list index out of range"); return v; }
  if (o instanceof PyMissing) return new PyMissing(o.name + "[...]");
  if (o instanceof PyType || o instanceof PyAlias || (typeof o === "function" && o.$alias)) return generic(o, k);
  if (o === null) fail("TypeError", "'NoneType' object is not subscriptable");
  const t = typeOf(o), f = lookup(t, "__getitem__"); if (mine(f)) return call(f, [o, k]);
  return itemOf(o, k, t);
}
function itemOf(o, k, t) {
  if (o instanceof PyDict) { const v = dictGet(o, k); if (v !== undefined) return v; const m = lookup(t, "__missing__"); if (m !== undefined) return call(m, [o, k]); throw $.make("KeyError", k); }
  if (o instanceof PyObj && o.v !== undefined) o = o.v;
  if (k instanceof PySlice) { if (typeof o === "string") { const p = points(o); if (!p) { const [i, j, st] = range3(k, o.length); if (st === 1) return o.slice(i, Math.max(i, j)); } return pickList(p || o.split(""), k).join(""); } if (Array.isArray(o)) return pickList(o, k); if (o instanceof PyTuple) return tuple(pickList(o.a, k)); if (o instanceof PyBytes) return new PyBytes(pickList(o.a, k), o.c); if (o instanceof PyRange) { const [i, j, st] = range3(k, o.n); return new PyRange(o.a + i * o.s, o.a + j * o.s, st * o.s); } }
  const want = (n) => { if (!isInt(raw(k)) && !(k instanceof PyObj && lookup(k.c, "__index__"))) fail("TypeError", `${n} indices must be integers${n === "string" ? "" : " or slices"}, not ${n === "string" ? "'" + typeOf(k).name + "'" : typeOf(k).name}`); };
  if (Array.isArray(o)) { want("list"); return o[at(o, k, "list")]; } if (o instanceof PyTuple) { want("tuple"); return o.a[at(o.a, k, "tuple")]; }
  if (typeof o === "string") { want("string"); const p = points(o) || o; return p[at(p, k, "string")]; } if (o instanceof PyBytes) { want("byte"); return o.a[at(o.a, k, "index")]; }
  if (o instanceof PyRange) { let i = index(k); if (i < 0) i += o.n; if (i < 0 || i >= o.n) fail("IndexError", "range object index out of range"); return o.a + i * o.s; }
  if (t.miss) trap(t.miss);
  return fail("TypeError", `'${t.name}' object is not subscriptable`);
}
$.item = item;
function generic(o, k) {
  if (o instanceof PyType) { if (o.flags.enum) { const m = o.flags.enum.find((x) => x.d._name_ === k) || (o.flags.aliases.find((x) => x[0] === k) || [])[1]; if (!m) throw $.make("KeyError", k); return m; } const g = lookup(o, "__class_getitem__"); if (g !== undefined) return call(g instanceof PyWrap ? g.f : g, [o, k]); if (o.meta) { const f = lookup(o.meta, "__getitem__"); if (f) return call(f, [o, k]); } }
  const args = k instanceof PyTuple ? k.a : [k];
  return new PyAlias(o instanceof PyAlias ? o.origin : o, args, o instanceof PyAlias ? o.text : typeText(o));
}
$.setItem = (o, k, v) => {
  if (o instanceof PyMissing) trap(o.name);
  const t = typeOf(o), f = lookup(t, "__setitem__"); if (mine(f)) { call(f, [o, k, v]); return; }
  setItemOf(o, k, v, t);
};
function setItemOf(o, k, v, t) {
  if (o instanceof PyDict) { dictSet(o, k, v); return; }
  const a = Array.isArray(o) ? o : o instanceof PyBytes && t === T.bytearray ? o.a : null;
  if (!a) fail("TypeError", `'${t.name}' object does not support item assignment`);
  if (k instanceof PySlice) { const l = list(v).slice(), [i, j, st] = range3(k, a.length); if (st === 1) { splice(a, i, Math.max(0, j - i), l); return; } const at_ = []; for (let x = i; st > 0 ? x < j : x > j; x += st) at_.push(x); if (at_.length !== l.length) fail("ValueError", `attempt to assign sequence of size ${l.length} to extended slice of size ${at_.length}`); at_.forEach((x, n) => { a[x] = l[n]; }); return; }
  a[at(a, k, "list assignment")] = v;
}
const splice = (a, i, n, l) => { const tail = a.slice(i + n); a.length = i; for (const x of l) a.push(x); for (const x of tail) a.push(x); };
$.delItem = (o, k) => {
  if (o instanceof PyMissing) trap(o.name);
  const t = typeOf(o), f = lookup(t, "__delitem__"); if (mine(f)) { call(f, [o, k]); return; }
  delItemOf(o, k, t);
};
function delItemOf(o, k, t) {
  if (o instanceof PyDict) { if (dictDel(o, k) === undefined) throw $.make("KeyError", k); return; }
  if (!Array.isArray(o)) fail("TypeError", `'${t.name}' object doesn't support item deletion`);
  if (k instanceof PySlice) { const [i, j, st] = range3(k, o.length), gone = new Set(); for (let x = i; st > 0 ? x < j : x > j; x += st) gone.add(x); const l = o.filter((_, x) => !gone.has(x)); splice(o, 0, o.length, l); return; }
  splice(o, at(o, k, "list assignment"), 1, []);
}

/* ---- pattern matching ---- */
$.matchSeq = (v, n, star) => { if (!(Array.isArray(v) || v instanceof PyTuple || v instanceof PyRange)) return null; const l = list(v); if (star < 0 ? l.length !== n : l.length < n - 1) return null; return star < 0 ? l : $.unpack(v, n, star); };
$.matchMap = (v, keys) => { if (!(v instanceof PyDict)) return null; const r = [], rest = copyDict(v); for (const k of keys) { const x = dictGet(v, k); if (x === undefined) return null; r.push(x); dictDel(rest, k); } r.push(rest); return r; };
$.matchClass = (v, c, n, kws) => { if (!isInstance(v, c)) return null; const r = []; if (n) { if (n === 1 && T[c.name] === c && lookup(c, "__match_args__") === undefined) r.push(v); else { const m = lookup(c, "__match_args__"); const l = m === undefined ? [] : list(m); if (l.length < n) fail("TypeError", `${c.name}() accepts ${l.length} positional sub-patterns (${n} given)`); for (let i = 0; i < n; i++) { const x = get0(v, l[i]); if (x === undefined) return null; r.push(x); } } } for (const k of kws) { const x = get0(v, k); if (x === undefined) return null; r.push(x); } return r; };

/* ---- methods of the built-in types ---- */
const arg = (a, k, i, n, d) => (a.length > i ? a[i] : k && k.has(n) ? k.get(n) : d);
function isInstance(v, t) {
  if (t instanceof PyTuple) return t.a.some((x) => isInstance(v, x)); if (t instanceof PyMissing) return trap(t.name); if (t instanceof PyAlias) return t.union ? t.args.some((x) => (x === null ? v === null : isInstance(v, x))) : isInstance(v, t.origin); if (t === null) return v === null;
  if (!(t instanceof PyType)) fail("TypeError", "isinstance() arg 2 must be a type, a tuple of types, or a union");
  if (v instanceof PyMissing) trap(v.name);
  if (t.meta) { const f = lookup(t.meta, "__instancecheck__"); if (f) return truth(call(f, [t, v])); }
  return subclass(typeOf(v), t);
}
const PROTOCOL = { Callable: ["__call__"], Iterable: ["__iter__"], Iterator: ["__next__"], Hashable: ["__hash__"], Sized: ["__len__"], Container: ["__contains__"] };
function subclass(c, t) {
  if (isSub(c, t)) return true;
  if (t.flags.virtual) { if (t.flags.virtual.some((x) => isSub(c, x))) return true; const p = PROTOCOL[t.name]; if (p) return p.every((n) => { const f = lookup(c, n); return f !== undefined && f !== null; }); }
  if (t.flags.runtime) return t.flags.runtime.every((n) => lookup(c, n) !== undefined);
  return false;
}
const sortList = (l, k) => { // stable, with key and reverse
  const key = k && k.get("key"), rev = k && truth(k.get("reverse") === undefined ? false : k.get("reverse")); let d = l.map((v) => [key ? call(key, [v]) : v, v]);
  if (rev) d.reverse(); d.sort((a, b) => (truth($.lt(a[0], b[0])) ? -1 : truth($.lt(b[0], a[0])) ? 1 : 0)); if (rev) d.reverse(); return d.map((x) => x[1]);
};
const seqIndex = (l, v, a, b) => { const n = l.length; a = a === undefined || a === null ? 0 : index(a); b = b === undefined || b === null ? n : index(b); if (a < 0) a = Math.max(0, a + n); if (b < 0) b += n; for (let i = a; i < Math.min(b, n); i++) if (eqv(l[i], v)) return i; return -1; };
method("object", {
  __new__: ([t]) => { if (t.kind && t.kind !== "exc") { const b = t.mro.find((x) => x.d.__new__ && T[x.name] === x && x !== T.object); if (b) return b.d.__new__([t], null); } return new PyObj(t); }, __init__: () => null,
});
const objectMethods = { __repr__: ([o]) => (o instanceof PyObj ? `<${typeText(o.c)} object at 0x${idOf(o).toString(16).padStart(16, "0").toUpperCase()}>` : repr(o)), __str__: ([o]) => repr(o), __eq__: ([a, b]) => (a === b ? true : a instanceof PyObj && a.v === undefined ? NotImplemented : equal(a, b)), __ne__: ([a, b]) => !eqv(a, b), __hash__: ([o]) => (o instanceof PyObj && o.v === undefined ? idOf(o) : hash(o)), __setattr__: ([o, n, v]) => { setOwn(o, n, v, typeOf(o)); return null; }, __delattr__: ([o, n]) => { delOwn(o, n, typeOf(o)); return null; }, __getattribute__: ([o, n]) => get(o, n), __format__: ([o, s]) => format(raw(o) === o ? str(o) : raw(o), s), __init_subclass__: () => null, __dir__: ([o]) => call($.b.dir, [o]), __sizeof__: () => 56, __reduce__: () => trap("pickling"),
  __len__: ([o]) => (o.m ? o.m.size : raw(o).length), __contains__: ([o, v]) => (o instanceof PyDict ? dictGet(o, v) !== undefined : o instanceof PySet ? setHas(o, v) : list(o).some((x) => eqv(x, v))), __iter__: ([o]) => (Array.isArray(o) ? fromArray(o) : o instanceof PyDict ? view(o, "keys") : o instanceof PyTuple ? fromArray(o.a) : o instanceof PySet ? fromArray(Array.from(o.m.values())) : iter(raw(o))), __getitem__: ([o, k]) => (o instanceof PyType || o instanceof PyAlias ? generic(o, k) : itemOf(o, k, typeOf(o))), __setitem__: ([o, k, v]) => { setItemOf(o, k, v, typeOf(o)); return null; }, __delitem__: ([o, k]) => { delItemOf(o, k, typeOf(o)); return null; }, __bool__: ([o]) => truth(raw(o)), __call__: ([f, ...a], k) => call(f, a, k), __enter__: undefined };
for (const n in objectMethods) if (objectMethods[n]) bi(n, objectMethods[n]);
{ // found on instances of built-in types only when asked for by name
  const on = { __len__: "str list tuple dict set frozenset bytes bytearray range", __contains__: "str list tuple dict set frozenset bytes range", __iter__: "str list tuple dict set frozenset bytes range", __getitem__: "str list tuple dict bytes range", __setitem__: "list dict bytearray", __delitem__: "list dict", __bool__: "int float", __call__: "function method builtin_function_or_method type" };
  const g = plainGet, find = (o, n) => { const f = objectMethods[n]; if (!f) return undefined; if (!on[n]) return f; const t = o instanceof PyType ? o : typeOf(o); return on[n].split(" ").some((x) => isSub(t, T[x])) ? f : undefined; };
  get0 = (o, n) => { const v = g(o, n); if (v !== undefined && !(v instanceof PyMissing && o instanceof PyObj)) return v; if (n[0] !== "_" || (o !== null && typeof o === "object" && (o.$mod || o instanceof PyMissing))) return v; const f = find(o, n); if (f !== undefined) return o instanceof PyType ? f : new PyMeth(f, o); const op = /^__(r?)(\w+)__$/.exec(n); if (op && !(o instanceof PyType)) { for (const x in DUNDER) if (DUNDER[x] === op[2] || (op[1] && DUNDER[x] === op[1] + op[2])) return bi(n, ([b]) => { const r = base(x, o, b); return r === undefined ? NotImplemented : r; }); if (FLIP[op[2]]) return bi(n, ([b]) => { const r = order(op[2], o, b); return r === undefined ? NotImplemented : r; }); if (raw(o) !== o || isNum(o)) { const u = { __neg__: $.neg, __pos__: $.pos, __abs__: (z) => call($.b.abs, [z]), __int__: toInt, __float__: (z) => float(flo(z)), __index__: index, __invert__: $.inv }[n]; if (u) return bi(n, () => u(raw(o))); } } if (o instanceof PyType && op) { for (const x in DUNDER) if (DUNDER[x] === op[2] && T[o.name] === o) return bi(n, ([a, b]) => { const r = base(x, a, b); return r === undefined ? NotImplemented : r; }); if (FLIP[op[2]] && T[o.name] === o) return bi(n, ([a, b]) => { const r = order(op[2], a, b); return r === undefined ? NotImplemented : r; }); } return v; };
  const s = superGet; superGet = (o, n) => { const l = (o.self instanceof PyType && isSub(o.self, o.start) ? o.self : typeOf(o.self)).mro; let hit = false; for (let i = l.indexOf(o.start) + 1; i < l.length; i++) if (l[i].d[n] !== undefined || l[i].miss) hit = true; if (!hit && n[0] === "_") { if (n === "__init__" && !hit) return s(o, n); const f = objectMethods[n]; if (f && !(n === "__init_subclass__")) return new PyMeth(f, o.self); if (!(o.self instanceof PyType)) { const v = get0(raw(o.self) === o.self ? o.self : raw(o.self), n); const op = /^__(r?)(\w+)__$/.exec(n); if (op && v !== undefined && v.$b !== undefined) return v; if (op) for (const x in DUNDER) if (DUNDER[x] === op[2]) return bi(n, ([b]) => { const r = base(x, o.self, b); return r === undefined ? NotImplemented : r; }); } } return s(o, n); };
}
const spaces = " \t\n\r\x0b\x0c\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000";
const strip = (s, c, l, r) => { c = c === undefined || c === null ? spaces : raw(c); let i = 0, j = s.length; if (l) while (i < j && c.indexOf(s[i]) >= 0) i++; if (r) while (j > i && c.indexOf(s[j - 1]) >= 0) j--; return s.slice(i, j); };
function split(s, sep, max) {
  max = max === undefined || index(max) < 0 ? Infinity : index(max); const r = [];
  if (sep === undefined || sep === null) { let i = 0; for (;;) { while (i < s.length && spaces.indexOf(s[i]) >= 0) i++; if (i >= s.length) return r; if (r.length >= max) { r.push(strip(s.slice(i), null, false, true)); return r; } let j = i; while (j < s.length && spaces.indexOf(s[j]) < 0) j++; r.push(s.slice(i, j)); i = j; } }
  if (raw(sep) === "") fail("ValueError", "empty separator"); sep = raw(sep); let i = 0;
  while (r.length < max) { const j = s.indexOf(sep, i); if (j < 0) break; r.push(s.slice(i, j)); i = j + sep.length; } r.push(s.slice(i)); return r;
}
function rsplit(s, sep, max) {
  if (max === undefined || index(max) < 0) return split(s, sep); max = index(max); const r = [];
  if (sep === undefined || sep === null) { let j = s.length; for (;;) { while (j > 0 && spaces.indexOf(s[j - 1]) >= 0) j--; if (j <= 0) return r; if (r.length >= max) { r.unshift(strip(s.slice(0, j), null, true, false)); return r; } let i = j; while (i > 0 && spaces.indexOf(s[i - 1]) < 0) i--; r.unshift(s.slice(i, j)); j = i; } }
  sep = raw(sep); let j = s.length; while (r.length < max) { const i = j - sep.length < 0 ? -1 : s.lastIndexOf(sep, j - sep.length); if (i < 0) break; r.unshift(s.slice(i + sep.length, j)); j = i; } r.unshift(s.slice(0, j)); return r;
}
const lines = (s, keep) => { const r = [], re = /\r\n|[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]/g; let i = 0; for (let m; (m = re.exec(s));) { r.push(s.slice(i, keep ? re.lastIndex : m.index)); i = re.lastIndex; } if (i < s.length) r.push(s.slice(i)); return r; };
const LET = /[A-Za-z\u00aa\u00b5\u00ba\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02c1\u0370-\u0373\u0376-\u037d\u0386-\u03ff\u0400-\u0481\u048a-\u0587\u05d0-\u05ea\u0620-\u064a\u0904-\u0939\u0e01-\u0e30\u1e00-\u1fff\u3041-\u3096\u30a1-\u30fa\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3]/;
const every = (s, f) => { if (!s.length) return false; for (const c of Array.from(s)) if (!f(c)) return false; return true; };
const window_ = (s, a, b) => { const n = s.length, fix = (v, d) => { if (v === undefined || v === null) return d; v = index(v); return v < 0 ? Math.max(0, v + n) : v; }; return [fix(a, 0), Math.min(n, fix(b, n))]; };
const findIn = (s, t, a, b, last) => { t = raw(t); if (typeof t !== "string") fail("TypeError", `must be str, not ${typeOf(t).name}`); const [i, j] = window_(s, a, b); if (i > j) return -1; if (last) { const r = s.slice(i, j).lastIndexOf(t); return r < 0 ? -1 : r + i; } const r = s.slice(0, j).indexOf(t, i); return r; };
const title = (s) => { let up = true, r = ""; for (const c of s) { const l = LET.test(c); r += l ? (up ? c.toUpperCase() : c.toLowerCase()) : c; up = !l; } return r; };
const text = (o) => { const f = nul(); for (const n in o) f[n] = (a, k) => o[n](raw(a[0]), a.slice(1), k); return f; };
const starts = (s, t, a, b, end) => { const [i, j] = window_(s, a, b), l = t instanceof PyTuple ? t.a : [t], w = s.slice(i, Math.max(i, j)); return l.some((x) => { x = raw(x); if (typeof x !== "string") fail("TypeError", `${end ? "endswith" : "startswith"} first arg must be str or a tuple of str, not ${typeOf(x).name}`); return i <= s.length && (end ? w.endsWith(x) : w.startsWith(x)); }); };
const pad = (s, w, c, how) => { const g = index(w) - len(s); if (g <= 0) return s; c = c === undefined ? " " : c; if (how === "l") return s + c.repeat(g); if (how === "r") return c.repeat(g) + s; const left = Math.floor(g / 2) + (g & index(w) & 1); return c.repeat(left) + s + c.repeat(g - left); };
method("str", text({
  upper: (s) => s.toUpperCase(), lower: (s) => s.toLowerCase(), casefold: (s) => s.toLowerCase().replace(/ß/g, "ss"), strip: (s, [c]) => strip(s, c, true, true), lstrip: (s, [c]) => strip(s, c, true, false), rstrip: (s, [c]) => strip(s, c, false, true),
  split: (s, a, k) => split(s, arg(a, k, 0, "sep"), arg(a, k, 1, "maxsplit")), rsplit: (s, a, k) => rsplit(s, arg(a, k, 0, "sep"), arg(a, k, 1, "maxsplit")), splitlines: (s, a, k) => lines(s, truth(arg(a, k, 0, "keepends", false))),
  join: (s, [l]) => { const r = list(l); for (let i = 0; i < r.length; i++) if (typeof raw(r[i]) !== "string") fail("TypeError", `sequence item ${i}: expected str instance, ${typeOf(r[i]).name} found`); return r.map(raw).join(s); },
  replace: (s, a, k) => { const x = raw(a[0]), y = raw(a[1]), n = arg(a, k, 2, "count", -1); if (index(n) < 0) return s.split(x).join(y); if (x === "") { let r = "", c = 0; for (const ch of Array.from(s)) { if (c < n) { r += y; c++; } r += ch; } return c < n ? r + y : r; } const p = split(s, x, n); return p.join(y); },
  startswith: (s, [t, a, b]) => starts(s, t, a, b, false), endswith: (s, [t, a, b]) => starts(s, t, a, b, true),
  find: (s, [t, a, b]) => findIn(s, t, a, b), rfind: (s, [t, a, b]) => findIn(s, t, a, b, true), index: (s, [t, a, b]) => { const r = findIn(s, t, a, b); return r < 0 ? fail("ValueError", "substring not found") : r; }, rindex: (s, [t, a, b]) => { const r = findIn(s, t, a, b, true); return r < 0 ? fail("ValueError", "substring not found") : r; },
  count: (s, [t, a, b]) => { const [i, j] = window_(s, a, b), w = s.slice(i, j); return raw(t) === "" ? w.length + 1 : w.split(raw(t)).length - 1; },
  format: (s, a, k) => formatText(s, a, k || new Map()), format_map: (s, [d]) => formatText(s, [], { get: null, ...{} } && mapOf(d)),
  title: (s) => title(s), capitalize: (s) => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : s), swapcase: (s) => Array.from(s, (c) => (c === c.toUpperCase() ? c.toLowerCase() : c.toUpperCase())).join(""),
  isdigit: (s) => every(s, (c) => /[0-9²³¹\u0660-\u0669\uff10-\uff19]/.test(c)), isdecimal: (s) => every(s, (c) => /[0-9\u0660-\u0669\uff10-\uff19]/.test(c)), isnumeric: (s) => every(s, (c) => /[0-9²³¹¼½¾\u0660-\u0669\uff10-\uff19]/.test(c)), isalpha: (s) => every(s, (c) => LET.test(c)), isalnum: (s) => every(s, (c) => LET.test(c) || /[0-9]/.test(c)), isspace: (s) => every(s, (c) => spaces.indexOf(c) >= 0), isascii: (s) => /^[\0-\x7f]*$/.test(s),
  isupper: (s) => s !== s.toLowerCase() && s === s.toUpperCase(), islower: (s) => s !== s.toUpperCase() && s === s.toLowerCase(), istitle: (s) => LET.test(s) && s === title(s), isidentifier: (s) => every(s, (c) => LET.test(c) || /[0-9_]/.test(c)) && !/^[0-9]/.test(s), isprintable: (s) => Array.from(s).every((c) => printable(c.codePointAt(0))),
  ljust: (s, [w, c]) => pad(s, w, c, "l"), rjust: (s, [w, c]) => pad(s, w, c, "r"), center: (s, [w, c]) => pad(s, w, c, "c"), zfill: (s, [w]) => { const g = index(w) - s.length; return g <= 0 ? s : /^[+-]/.test(s) ? s[0] + "0".repeat(g) + s.slice(1) : "0".repeat(g) + s; },
  partition: (s, [t]) => { const i = s.indexOf(raw(t)); return tuple(i < 0 ? [s, "", ""] : [s.slice(0, i), raw(t), s.slice(i + raw(t).length)]); }, rpartition: (s, [t]) => { const i = s.lastIndexOf(raw(t)); return tuple(i < 0 ? ["", "", s] : [s.slice(0, i), raw(t), s.slice(i + raw(t).length)]); },
  expandtabs: (s, a, k) => { const n = index(arg(a, k, 0, "tabsize", 8)); let r = "", c = 0; for (const ch of s) { if (ch === "\t") { const g = n > 0 ? n - (c % n) : 0; r += " ".repeat(g); c += g; } else { r += ch; c = ch === "\n" || ch === "\r" ? 0 : c + 1; } } return r; },
  removeprefix: (s, [p]) => (s.startsWith(raw(p)) ? s.slice(raw(p).length) : s), removesuffix: (s, [p]) => (raw(p) && s.endsWith(raw(p)) ? s.slice(0, -raw(p).length) : s),
  encode: (s, a, k) => encode(s, arg(a, k, 0, "encoding", "utf-8"), arg(a, k, 1, "errors", "strict")), translate: (s, [t]) => Array.from(s, (c) => { const v = dictGet(t, c.codePointAt(0)); return v === undefined ? c : v === null ? "" : typeof v === "string" ? v : String.fromCodePoint(v); }).join(""),
}));
const mapOf = (d) => ({ get: (n) => item(d, n), __proto__: Map.prototype });
T.str.d.format_map = bi("format_map", ([s, d]) => { const m = new Map(); m.get = (n) => item(d, n); return formatText(raw(s), [], m); });
T.str.d.maketrans = new PyWrap("staticmethod", bi("maketrans", ([x, y, z]) => { const r = new PyDict(); if (y === undefined) { for (const [k, v] of pairs(x)) dictSet(r, typeof k === "string" ? k.codePointAt(0) : k, v); return r; } const p = Array.from(x), q = Array.from(y); p.forEach((c, i) => dictSet(r, c.codePointAt(0), q[i].codePointAt(0))); if (z) for (const c of Array.from(z)) dictSet(r, c.codePointAt(0), null); return r; }));
const codec = (n) => String(raw(n)).toLowerCase().replace(/[-_ ]/g, "");
function encode(s, enc, errors) {
  const e = codec(enc), r = [];
  if (e !== "utf8" && e !== "ascii" && e !== "latin1" && e !== "iso88591") trap("the text encoding " + enc);
  for (const c of Array.from(s)) { const n = c.codePointAt(0); if (e !== "utf8") { if (n > (e === "ascii" ? 127 : 255)) { if (errors === "ignore") continue; if (errors === "replace") { r.push(63); continue; } fail("UnicodeEncodeError", `'${e === "ascii" ? "ascii" : "latin-1"}' codec can't encode character ${quoteText(c, true)} in position ${s.indexOf(c)}: ordinal not in range(${e === "ascii" ? 128 : 256})`); } r.push(n); } else if (n < 128) r.push(n); else if (n < 2048) r.push(192 | (n >> 6), 128 | (n & 63)); else if (n < 65536) r.push(224 | (n >> 12), 128 | ((n >> 6) & 63), 128 | (n & 63)); else r.push(240 | (n >> 18), 128 | ((n >> 12) & 63), 128 | ((n >> 6) & 63), 128 | (n & 63)); }
  return new PyBytes(r);
}
function decode(a, enc, errors) {
  const e = codec(enc); if (e === "latin1" || e === "iso88591") return a.map((n) => String.fromCharCode(n)).join("");
  if (e !== "utf8" && e !== "ascii" && e !== "utf8sig") trap("the text encoding " + enc); let r = "", i = e === "utf8sig" && a[0] === 239 && a[1] === 187 && a[2] === 191 ? 3 : 0;
  while (i < a.length) { const b = a[i], n = b < 128 ? 0 : b >= 194 && b < 224 ? 1 : b >= 224 && b < 240 ? 2 : b >= 240 && b < 245 ? 3 : -1; let c = n === 0 ? b : b & (63 >> n), ok = n >= 0 && i + n < a.length + 0 && (e !== "ascii" || n === 0); for (let j = 1; ok && j <= n; j++) { if ((a[i + j] & 192) !== 128) ok = false; else c = (c << 6) | (a[i + j] & 63); } if (!ok) { if (errors === "ignore") { i++; continue; } if (errors === "replace") { r += "\ufffd"; i++; continue; } fail("UnicodeDecodeError", `'${e === "ascii" ? "ascii" : "utf-8"}' codec can't decode byte 0x${b.toString(16)} in position ${i}: ${e === "ascii" ? "ordinal not in range(128)" : n < 0 ? "invalid start byte" : "invalid continuation byte"}`); } r += String.fromCodePoint(c); i += n + 1; }
  return r;
}
const findList = (a, b, from) => { for (let i = from; i + b.length <= a.length; i++) { let j = 0; while (j < b.length && a[i + j] === b[j]) j++; if (j === b.length) return i; } return -1; };
const latin = (b) => b.a.map((n) => String.fromCharCode(n)).join(""), unlatin = (s, c) => new PyBytes(Array.from(s, (x) => x.charCodeAt(0)), c);
for (const t of ["bytes", "bytearray"]) {
  method(t, { decode: ([b, ...a], k) => decode(b.a, arg(a, k, 0, "encoding", "utf-8"), arg(a, k, 1, "errors", "strict")), hex: ([b, s]) => b.a.map((n) => n.toString(16).padStart(2, "0")).join(s || ""), append: ([b, v]) => { b.a.push(v); return null; }, extend: ([b, v]) => { b.a.push(...list(v)); return null; } });
  for (const n of ["startswith", "endswith", "find", "rfind", "count", "strip", "lstrip", "rstrip", "split", "replace", "join", "upper", "lower", "partition", "index", "ljust", "rjust", "zfill", "splitlines"]) T[t].d[n] = bi(n, ([b, ...a], k) => { const c = (v) => (v instanceof PyBytes ? latin(v) : v instanceof PyTuple ? tuple(v.a.map(c)) : Array.isArray(v) ? v.map(c) : v), u = (v) => (typeof v === "string" ? unlatin(v) : Array.isArray(v) ? v.map(u) : v instanceof PyTuple ? tuple(v.a.map(u)) : v); return u(T.str.d[n]([latin(b), ...(n === "join" ? [list(a[0]).map(c)] : a.map(c))], k)); });
}
T.bytes.d.fromhex = new PyWrap("staticmethod", bi("fromhex", ([s]) => new PyBytes((s.replace(/\s/g, "").match(/../g) || []).map((x) => parseInt(x, 16)))));
method("list", {
  append: ([l, v]) => { l.push(v); return null; }, extend: ([l, v]) => { const x = list(v).slice(); for (let i = 0; i < x.length; i++) l.push(x[i]); return null; }, insert: ([l, i, v]) => { i = index(i); if (i < 0) i = Math.max(0, i + l.length); splice(l, Math.min(i, l.length), 0, [v]); return null; },
  pop: ([l, i]) => { if (!l.length) fail("IndexError", "pop from empty list"); if (i === undefined) return l.pop(); i = at(l, i, "pop"); const v = l[i]; splice(l, i, 1, []); return v; }, remove: ([l, v]) => { const i = seqIndex(l, v); if (i < 0) fail("ValueError", "list.remove(x): x not in list"); splice(l, i, 1, []); return null; },
  clear: ([l]) => { l.length = 0; return null; }, index: ([l, v, a, b]) => { const i = seqIndex(l, v, a, b); return i < 0 ? fail("ValueError", `${repr(v)} is not in list`) : i; }, count: ([l, v]) => l.filter((x) => eqv(x, v)).length, reverse: ([l]) => { l.reverse(); return null; }, copy: ([l]) => l.slice(), sort: ([l], k) => { const r = sortList(l.slice(), k); for (let i = 0; i < r.length; i++) l[i] = r[i]; return null; },
});
method("tuple", { index: ([t, v, a, b]) => { const i = seqIndex(t.a, v, a, b); return i < 0 ? fail("ValueError", "tuple.index(x): x not in tuple") : i; }, count: ([t, v]) => t.a.filter((x) => eqv(x, v)).length });
const update = (d, a, k) => { if (a.length && a[0] !== null) { const o = a[0]; if (o instanceof PyDict || (!(Array.isArray(o)) && o instanceof PyObj && lookup(o.c, "keys"))) for (const [x, y] of pairs(o)) $.setItem(d, x, y); else { const it = iter(o); let n = 0; for (let x; (x = it.next()) !== END; n++) { const p = list(x); if (p.length !== 2) fail("ValueError", `dictionary update sequence element #${n} has length ${p.length}; 2 is required`); $.setItem(d, p[0], p[1]); } } } if (k) for (const [x, y] of k) $.setItem(d, x, y); return null; };
method("dict", {
  get: ([d, k, v]) => { const r = dictGet(d, k); return r === undefined ? (v === undefined ? null : v) : r; }, keys: ([d]) => new PyView(d, "keys"), values: ([d]) => new PyView(d, "values"), items: ([d]) => new PyView(d, "items"),
  pop: ([d, k, v]) => { const r = dictDel(d, k); if (r === undefined) { if (v === undefined) throw $.make("KeyError", k); return v; } return r; }, popitem: ([d], k) => { const l = Array.from(d.m.values()); if (!l.length) throw $.make("KeyError", "popitem(): dictionary is empty"); const e = k && k.get("last") === false ? l[0] : l[l.length - 1]; dictDel(d, e[0]); return tuple([e[0], e[1]]); },
  setdefault: ([d, k, v]) => { const r = dictGet(d, k); if (r !== undefined) return r; dictSet(d, k, v === undefined ? null : v); return v === undefined ? null : v; }, update: ([d, ...a], k) => update(d, a, k), clear: ([d]) => { for (const [k] of Array.from(d.m.values())) dictDel(d, k); return null; }, copy: ([d]) => { const r = copyDict(d); r.c = d.c; if (d.d) r.d = Object.assign(nul(), d.d); return r; },
  __reversed__: ([d]) => fromArray(Array.from(d.m.values()).map((e) => e[0]).reverse()), __or__: ([a, b]) => { const r = base("bor", a, b); return r === undefined ? NotImplemented : r; },
});
delete T.dict.d.__or__;
T.dict.d.fromkeys = new PyWrap("classmethod", bi("fromkeys", ([, l, v]) => dict(list(l).map((k) => [k, v === undefined ? null : v]))));
const toSet = (v) => (v instanceof PySet ? v : $.set_(list(v)));
for (const t of ["set", "frozenset"]) method(t, {
  union: ([s, ...a]) => a.reduce((r, x) => setOp("bor", r, toSet(x)), setOp("bor", s, new PySet())), intersection: ([s, ...a]) => a.reduce((r, x) => setOp("band", r, toSet(x)), s), difference: ([s, ...a]) => a.reduce((r, x) => setOp("sub", r, toSet(x)), setOp("bor", s, new PySet())), symmetric_difference: ([s, x]) => setOp("bxor", s, toSet(x)),
  issubset: ([s, x]) => order("le", s, toSet(x)), issuperset: ([s, x]) => order("ge", s, toSet(x)), isdisjoint: ([s, x]) => setOp("band", s, toSet(x)).m.size === 0, copy: ([s]) => setOp("bor", s, new PySet()),
});
const become = (s, r) => { s.m = r.m; s.chains = r.chains; return null; };
method("set", { add: ([s, v]) => { setAdd(s, v); return null; }, discard: ([s, v]) => { s.m.delete(place(s, v, false)); return null; }, remove: ([s, v]) => { if (!s.m.delete(place(s, v, false))) throw $.make("KeyError", v); return null; }, pop: ([s]) => { if (!s.m.size) throw $.make("KeyError", "pop from an empty set"); const [k, v] = s.m.entries().next().value; s.m.delete(k); return v; }, clear: ([s]) => { s.m.clear(); return null; }, update: ([s, ...a]) => { for (const x of a) for (const v of list(x)) setAdd(s, v); return null; }, intersection_update: ([s, x]) => become(s, setOp("band", s, toSet(x))), difference_update: ([s, x]) => become(s, setOp("sub", s, toSet(x))), symmetric_difference_update: ([s, x]) => become(s, setOp("bxor", s, toSet(x))) });
method("int", { bit_length: ([n]) => { n = BigInt(raw(n)); return n === 0n ? 0 : (n < 0n ? -n : n).toString(2).length; }, bit_count: ([n]) => { n = BigInt(raw(n)); return (n < 0n ? -n : n).toString(2).split("1").length - 1; }, to_bytes: ([n, ...a], k) => { const size = index(arg(a, k, 0, "length", 1)), o = arg(a, k, 1, "byteorder", "big"), r = []; let v = BigInt(raw(n)); if (v < 0n) { if (!(k && truth(k.get("signed") || false))) fail("OverflowError", "can't convert negative int to unsigned"); v += 256n ** BigInt(size); } for (let i = 0; i < size; i++) { r.push(Number(v % 256n)); v /= 256n; } if (v !== 0n) fail("OverflowError", "int too big to convert"); return new PyBytes(o === "big" ? r.reverse() : r); }, conjugate: ([n]) => n, is_integer: () => true, as_integer_ratio: ([n]) => tuple([n, 1]) });
T.int.d.from_bytes = new PyWrap("staticmethod", bi("from_bytes", ([b, ...a], k) => { const o = arg(a, k, 0, "byteorder", "big"), l = list(b).slice(); if (o === "little") l.reverse(); let r = 0n; for (const x of l) r = r * 256n + BigInt(x); if (k && truth(k.get("signed") || false) && l[0] > 127) r -= 256n ** BigInt(l.length); return norm(r); }));
for (const [n, f] of [["real", (v) => v], ["imag", () => 0], ["numerator", (v) => v], ["denominator", () => 1]]) T.int.d[n] = new PyProp(bi(n, ([v]) => f(raw(v))));
method("float", { is_integer: ([f]) => Number.isInteger(f.v), hex: ([f]) => { let v = f.v; if (v !== v) return "nan"; if (Math.abs(v) === Infinity) return v < 0 ? "-inf" : "inf"; const g = v < 0 || Object.is(v, -0) ? "-" : ""; v = Math.abs(v); if (v === 0) return g + "0x0.0p+0"; let e = 0; while (v >= 2) { v /= 2; e++; } while (v < 1 && e > -1022) { v *= 2; e--; } const w = Math.floor(v); return `${g}0x${w}.${((v - w) * 4503599627370496).toString(16).padStart(13, "0")}p${e < 0 ? "" : "+"}${e}`; }, as_integer_ratio: ([f]) => { let d = 1n, v = f.v; while (!Number.isInteger(v)) { v *= 2; d *= 2n; } return tuple([norm(BigInt(v)), norm(d)]); }, conjugate: ([f]) => f });
T.float.d.real = new PyProp(bi("real", ([v]) => v)); T.float.d.imag = new PyProp(bi("imag", () => float(0)));
method("range", { index: ([r, v]) => { if (!$.in_(v, r)) fail("ValueError", `${repr(v)} is not in range`); return (v - r.a) / r.s; }, count: ([r, v]) => ($.in_(v, r) ? 1 : 0) });
method("property", { setter: ([p, f]) => new PyProp(p.g, f, p.x, p.doc), getter: ([p, f]) => new PyProp(f, p.s, p.x, p.doc), deleter: ([p, f]) => new PyProp(p.g, p.s, f, p.doc) });
method("dict_keys", { isdisjoint: ([v, x]) => setOp("band", toSet(v), toSet(x)).m.size === 0, __reversed__: ([v]) => fromArray(list(v).reverse()) });
for (const n of ["dict_values", "dict_items"]) T[n].d.__reversed__ = T.dict_keys.d.__reversed__;
method("slice", { indices: ([s, n]) => tuple(range3(s, index(n))) });
method("type", { __new__: ([, name, bases, ns], k) => { const d = nul(); for (const [x, v] of pairs(ns)) d[x] = v; return newType(name, list(bases).slice(), d, k); }, __init__: () => null, __call__: ([t, ...a], k) => instantiate(t, a, k), mro: ([t]) => t.mro.slice() });
{ const n = T.type.d.__new__; T.type.d.__new__ = bi("__new__", (a, k) => { const t = n(a, k); if (a[0] !== T.type) t.meta = a[0]; return t; }); }

/* ---- how built-in types are made ---- */
const wrapped = (t, own_, v) => { if (t === own_) return v; const o = new PyObj(t); o.v = v; return o; };
function toInt(v) {
  if (v instanceof PyMissing) trap(v.name);
  const r = raw(v); if (typeof r === "boolean") return r ? 1 : 0; if (isInt(r)) return r;
  if (r instanceof PyFloat) { if (r.v !== r.v) fail("ValueError", "cannot convert float NaN to integer"); if (!isFinite(r.v)) fail("OverflowError", "cannot convert float infinity to integer"); const t = Math.trunc(r.v); return Math.abs(t) <= MAX ? t + 0 : norm(BigInt(t)); }
  if (r !== null) for (const n of ["__int__", "__index__", "__trunc__"]) { const f = lookup(typeOf(v), n); if (f) return call(f, [v]); }
  return fail("TypeError", `int() argument must be a string, a bytes-like object or a real number, not '${typeOf(v).name}'`);
}
function parseInt_(s, b) {
  const bad = () => fail("ValueError", `invalid literal for int() with base ${b}: ${repr(s)}`); let t = strip(s, null, true, true).toLowerCase(), neg = false; if (t[0] === "-" || t[0] === "+") { neg = t[0] === "-"; t = t.slice(1); }
  const p = { "0x": 16, "0o": 8, "0b": 2 }[t.slice(0, 2)]; let r = b; if (p && (b === 0 || b === p)) { t = t.slice(2); if (t[0] === "_") t = t.slice(1); r = p; } else if (b === 0) r = 10;
  if (!t || /^_|__|_$/.test(t)) bad(); t = t.replace(/_/g, ""); let v = 0n; const small = t.length < 10; let n = 0;
  for (const c of t) { const d = c >= "0" && c <= "9" ? c.charCodeAt(0) - 48 : c >= "a" && c <= "z" ? c.charCodeAt(0) - 87 : 99; if (d >= r) bad(); if (small) n = n * r + d; else v = v * BigInt(r) + BigInt(d); }
  return small ? (neg ? 0 - n : n) : norm(neg ? -v : v);
}
const maker = (n, f) => { T[n].d.__new__ = bi("__new__", ([t, ...a], k) => f(t, a, k)); };
const kinds = "int float str list tuple dict set frozenset bytes bytearray".split(" "); for (const n of kinds) T[n].kind = n; T.bool.kind = "int";
maker("int", (t, a, k) => { let v = a.length ? a[0] : 0; const b = arg(a, k, 1, "base"); if (v instanceof PyBytes) v = latin(v); return wrapped(t, T.int, typeof raw(v) === "string" ? parseInt_(raw(v), b === undefined ? 10 : index(b)) : toInt(v)); });
maker("bool", (t, a) => (a.length ? truth(a[0]) : false));
maker("float", (t, a) => { let v = a.length ? a[0] : 0, r = raw(v); if (typeof r === "string") { const s = strip(r, null, true, true).toLowerCase().replace(/(\d)_(?=\d)/g, "$1"), m = /^([+-]?)(inf|infinity|nan)$/.exec(s); if (m) r = m[2] === "nan" ? NaN : m[1] === "-" ? -Infinity : Infinity; else { if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/.test(s)) fail("ValueError", `could not convert string to float: ${repr(raw(v))}`); r = Number(s); } } else if (isNum(r)) r = flo(r); else { if (v instanceof PyMissing) trap(v.name); const f = v !== null && (lookup(typeOf(v), "__float__") || lookup(typeOf(v), "__index__")); if (!f) fail("TypeError", `float() argument must be a string or a real number, not '${typeOf(v).name}'`); r = flo(call(f, [v])); } return wrapped(t, T.float, float(r)); });
maker("str", (t, a, k) => { const v = a.length ? a[0] : ""; return wrapped(t, T.str, v instanceof PyBytes && (a.length > 1 || k) ? decode(v.a, arg(a, k, 1, "encoding", "utf-8"), arg(a, k, 2, "errors", "strict")) : str(v)); });
maker("list", (t, a) => { const l = a.length && t === T.list ? list(a[0]).slice() : []; if (t !== T.list) { l.$c = t; if (a.length && lookup(t, "__init__") === T.object.d.__init__) for (const x of list(a[0])) l.push(x); } return l; });
maker("tuple", (t, a) => new PyTuple(a.length ? list(a[0]).slice() : [], t));
maker("dict", (t, a, k) => { const d = new PyDict(t); if (t === T.dict || lookup(t, "__init__") === T.object.d.__init__) update(d, a, k); return d; });
maker("set", (t, a) => { const s = new PySet(t); if (a.length && (t === T.set || lookup(t, "__init__") === T.object.d.__init__)) for (const v of list(a[0])) setAdd(s, v); return s; });
maker("frozenset", (t, a) => { const s = new PySet(t); if (a.length) for (const v of list(a[0])) setAdd(s, v); return s; });
const makeBytes = (t, a, k) => { const v = a.length ? a[0] : []; if (typeof v === "string") { const e = arg(a, k, 1, "encoding"); if (e === undefined) fail("TypeError", "string argument without an encoding"); return new PyBytes(encode(v, e, "strict").a, t); } if (isInt(v)) return new PyBytes(new Array(index(v)).fill(0), t); return new PyBytes(list(v).map((x) => { if (x < 0 || x > 255) fail("ValueError", "bytes must be in range(0, 256)"); return x; }), t); };
maker("bytes", makeBytes); maker("bytearray", makeBytes);
for (const n of ["list", "dict", "set"]) T[n].d.__init__ = bi("__init__", ([o, ...a], k) => { if (typeOf(o) !== T[n]) { if (n === "dict") update(o, a, k); else if (a.length) for (const x of list(a[0])) { if (n === "list") o.push(x); else setAdd(o, x); } } return null; });
T.tuple.d.__init__ = T.str.d.__init__ = T.int.d.__init__ = T.float.d.__init__ = T.frozenset.d.__init__ = T.bytes.d.__init__ = T.bytearray.d.__init__ = bi("__init__", () => null);
maker("range", (t, a) => { const v = a.map(index); if (v.length > 2 && v[2] === 0) fail("ValueError", "range() arg 3 must not be zero"); return v.length === 1 ? new PyRange(0, v[0], 1) : new PyRange(v[0], v[1], v.length > 2 ? v[2] : 1); });
maker("slice", (t, a) => (a.length === 1 ? new PySlice(null, a[0], null) : new PySlice(a[0], a[1], a.length > 2 ? a[2] : null)));
maker("property", (t, a, k) => new PyProp(arg(a, k, 0, "fget", null), arg(a, k, 1, "fset", null), arg(a, k, 2, "fdel", null)));
maker("staticmethod", (t, a) => new PyWrap("staticmethod", a[0])); maker("classmethod", (t, a) => new PyWrap("classmethod", a[0]));
maker("super", (t, a) => (a.length === 2 ? $.super_(a[0], a[1]) : fail("RuntimeError", "super(): no arguments")));
for (const n of ["range", "slice", "property", "staticmethod", "classmethod", "super"]) T[n].d.__init__ = bi("__init__", () => null);

/* ---- built-in functions ---- */
const builtin = (o) => { for (const n in o) $.b[n] = bi(n, o[n]); };
const write = (f, s) => { if (f === null || f === undefined) f = std("sys").stdout; if (f === OUT) process.stdout.write(s); else if (f === ERR) process.stderr.write(s); else callm(f, "write", [s]); };
const best = (a, k, op) => { const l = a.length === 1 ? list(a[0]) : a, key = k && k.get("key"); if (!l.length) { if (k && k.has("default")) return k.get("default"); fail("ValueError", `${op === "lt" ? "min" : "max"}() iterable argument is empty`); } let b = l[0], bk = key ? call(key, [b]) : b; for (let i = 1; i < l.length; i++) { const x = key ? call(key, [l[i]]) : l[i]; if (truth($[op](x, bk))) { b = l[i]; bk = x; } } return b; };
const lazyIter = (f) => new PyIter(f);
const radix = (v, r, p) => { const n = BigInt(index(v) === v ? v : raw(v)); return (n < 0n ? "-" : "") + p + (n < 0n ? -n : n).toString(r); };
function round(v, n) {
  const f = lookup(typeOf(v), "__round__"); if (f) return call(f, n === undefined ? [v] : [v, n]); v = raw(v);
  if (isInt(v)) { if (n === undefined || n === null || index(n) >= 0) return typeof v === "boolean" ? Number(v) : v; const p = 10n ** BigInt(-index(n)), x = BigInt(v); let q = x / p, r = x % p; if (r < 0n) { r += p; q -= 1n; } if (r * 2n > p || (r * 2n === p && q % 2n !== 0n)) q += 1n; return norm(q * p); }
  if (!(v instanceof PyFloat)) fail("TypeError", `type ${typeOf(v).name} doesn't define __round__ method`);
  if (n === undefined || n === null) { if (!isFinite(v.v)) return toInt(v); const l = Math.floor(v.v), d = v.v - l; return toInt(float(d < 0.5 ? l : d > 0.5 ? l + 1 : l % 2 === 0 ? l : l + 1)); }
  n = index(n); if (!isFinite(v.v) || n > 22) return v; if (n < 0) { const p = Math.pow(10, -n); return float(flo(round(float(v.v / p))) * p); } return float(Number(fixed(v.v, n)));
}
let stdin = null; const readIn = () => { if (stdin === null) { let t = ""; try { t = require("fs").readFileSync(0, "utf8"); } catch (e) { t = ""; } stdin = t.replace(/\r\n/g, "\n"); } return stdin; };
const readLine = () => { const s = readIn(), i = s.indexOf("\n"), r = i < 0 ? s : s.slice(0, i + 1); stdin = s.slice(r.length); return r; };
builtin({
  print: (a, k) => { const sep = k && k.get("sep") != null ? k.get("sep") : " ", end = k && k.get("end") != null ? k.get("end") : "\n"; write(k ? k.get("file") : null, a.map(str).join(sep) + end); return null; },
  len: ([o]) => len(o), repr: ([o]) => repr(o), ascii: ([o]) => ascii(o), hash: ([o]) => hash(o), id: ([o]) => idOf(o), callable: ([o]) => typeof o === "function" || o instanceof PyType || o instanceof PyMeth || (o !== null && !(o instanceof PyMissing) && lookup(typeOf(o), "__call__") !== undefined),
  isinstance: ([o, t]) => isInstance(o, t), issubclass: ([c, t]) => { if (!(c instanceof PyType)) fail("TypeError", "issubclass() arg 1 must be a class"); return t instanceof PyTuple ? t.a.some((x) => subclass(c, x)) : subclass(c, t); },
  abs: ([v]) => { const r = raw(v); return isInt(r) ? (truth($.lt(r, 0)) ? $.neg(r) : $.pos(r)) : r instanceof PyFloat ? float(Math.abs(r.v)) : unary(v, "__abs__", "abs"); }, round: ([v, ...a], k) => round(v, arg(a, k, 0, "ndigits")), divmod: ([a, b]) => { const f = a instanceof PyObj && lookup(a.c, "__divmod__"); return f ? call(f, [a, b]) : tuple([$.fdiv(a, b), $.mod(a, b)]); },
  pow: ([a, b, m]) => { if (m === undefined || m === null) return $.pow(a, b); let r = 1n, x = BigInt(a), e = BigInt(b); const n = BigInt(m); x = ((x % n) + n) % n; if (e < 0n) { let p = x, q = n, u = 1n, v = 0n; while (q) { const z = p / q; [p, q] = [q, p - z * q]; [u, v] = [v, u - z * v]; } if (p !== 1n && p !== -1n) fail("ValueError", "base is not invertible for the given modulus"); x = ((u * p % n) + n) % n; e = -e; } while (e > 0n) { if (e % 2n === 1n) r = (r * x) % n; x = (x * x) % n; e /= 2n; } return norm(((r % n) + n) % n); },
  sum: ([l, ...a], k) => { let r = arg(a, k, 0, "start", 0); if (typeof r === "string") fail("TypeError", "sum() can't sum strings [use ''.join(seq) instead]"); const it = iter(l); let c = 0, f = false; for (let x; (x = it.next()) !== END;) { if (x instanceof PyFloat && isNum(r)) { let s = flo(r); f = true; do { const y = x instanceof PyFloat ? x.v : isInt(x) ? flo(x) : null; if (y === null) { r = $.add(float(s + c), x); f = false; c = 0; break; } const t = s + y; if (Math.abs(s) >= Math.abs(y)) c += s - t + y; else c += y - t + s; s = t; } while ((x = it.next()) !== END); if (f) return float(isFinite(c) ? s + c : s); if (x === END) break; } else r = $.add(r, x); } return r; },
  min: (a, k) => best(a, k, "lt"), max: (a, k) => best(a, k, "gt"), sorted: ([l], k) => sortList(list(l).slice(), k), reversed: ([o]) => { const f = o !== null && lookup(typeOf(o), "__reversed__"); if (f) return call(f, [o]); if (o instanceof PyRange) return fromArray(list(o).reverse()); if (Array.isArray(o) || o instanceof PyTuple || typeof o === "string") return fromArray(list(o).slice().reverse()); let i = len(o); return lazyIter(() => (i > 0 ? item(o, --i) : END)); },
  enumerate: ([l, ...a], k) => { const it = iter(l); let i = arg(a, k, 0, "start", 0); return lazyIter(() => { const v = it.next(); if (v === END) return END; const r = tuple([i, v]); i = $.add(i, 1); return r; }); },
  zip: (a, k) => { const its = a.map(iter), strict = k && truth(k.get("strict") || false); return lazyIter(() => { if (!its.length) return END; const r = []; for (let i = 0; i < its.length; i++) { const v = its[i].next(); if (v === END) { if (strict) { if (i > 0) fail("ValueError", `zip() argument ${i + 1} is shorter than argument${i > 1 ? "s 1-" + i : " 1"}`); for (let j = 1; j < its.length; j++) if (its[j].next() !== END) fail("ValueError", `zip() argument ${j + 1} is longer than argument${j > 1 ? "s 1-" + j : " 1"}`); } return END; } r.push(v); } return tuple(r); }); },
  map: ([f, ...a]) => { const its = a.map(iter); return lazyIter(() => { const r = []; for (const it of its) { const v = it.next(); if (v === END) return END; r.push(v); } return call(f, r); }); }, filter: ([f, l]) => { const it = iter(l); return lazyIter(() => { for (let v; (v = it.next()) !== END;) if (truth(f === null ? v : call(f, [v]))) return v; return END; }); },
  iter: ([o, s]) => { if (s !== undefined) return lazyIter(() => { const v = call(o, []); return eqv(v, s) ? END : v; }); const it = iter(o); return it.of || it; }, next: ([i, d]) => { const it = i instanceof PyIter || i instanceof PyGen ? i : i instanceof PyMissing ? trap(i.name) : lookup(typeOf(i), "__next__") ? stepper(i) : fail("TypeError", `'${typeOf(i).name}' object is not an iterator`), v = it.next(); if (v === END) { if (d !== undefined) return d; return stop(END, it); } return v; },
  any: ([l]) => { const it = iter(l); for (let v; (v = it.next()) !== END;) if (truth(v)) return true; return false; }, all: ([l]) => { const it = iter(l); for (let v; (v = it.next()) !== END;) if (!truth(v)) return false; return true; },
  ord: ([s]) => { if (s instanceof PyBytes) return s.a[0]; s = raw(s); const p = Array.from(s); if (p.length !== 1) fail("TypeError", `ord() expected a character, but string of length ${p.length} found`); return s.codePointAt(0); }, chr: ([n]) => { n = index(n); if (n < 0 || n > 0x10ffff) fail("ValueError", "chr() arg not in range(0x110000)"); return String.fromCodePoint(n); }, bin: ([v]) => radix(v, 2, "0b"), oct: ([v]) => radix(v, 8, "0o"), hex: ([v]) => radix(v, 16, "0x"),
  getattr: ([o, n, d]) => { if (d === undefined) return $.get(o, raw(n)); try { const v = $.get(o, raw(n)); return v; } catch (e) { if (e instanceof PyObj && isSub(e.c, T.AttributeError)) return d; throw e; } }, hasattr: ([o, n]) => { try { return $.get(o, raw(n)) !== undefined; } catch (e) { if (e instanceof PyObj && isSub(e.c, T.AttributeError)) return false; throw e; } }, setattr: ([o, n, v]) => { $.set(o, raw(n), v); return null; }, delattr: ([o, n]) => { $.del(o, n); return null; },
  format: ([v, s]) => format(v, s === undefined ? "" : raw(s)), input: ([p]) => { if (p !== undefined) process.stdout.write(str(p)); const l = readLine(); if (l === "") fail("EOFError", "EOF when reading a line"); return l.replace(/\n$/, ""); }, vars: ([o]) => $.get(o, "__dict__"),
  dir: ([o]) => { const s = new Set(); const add = (d) => { for (const n in d) if (n[0] !== "$" && d[n] !== undefined) s.add(n); }; if (o instanceof PyType) o.mro.forEach((c) => add(c.d)); else if (o.$mod) add(o); else { if (o instanceof PyObj) add(o.d); typeOf(o).mro.forEach((c) => add(c.d)); } return Array.from(s).sort(); }, open: (a, k) => openFile(a, k), aiter: ([o]) => $.aiter(o), anext: ([o]) => callm(o, "__anext__", []),
});

/* ---- files ---- */
type("StringIO"); type("BytesIO"); type("File");
const OUT = new PyObj(T.TextIOWrapper), ERR = new PyObj(T.TextIOWrapper), IN = new PyObj(T.TextIOWrapper); OUT.d.encoding = ERR.d.encoding = IN.d.encoding = "utf-8"; OUT.d.name = "<stdout>"; ERR.d.name = "<stderr>";
method("TextIOWrapper", { write: ([f, s]) => { write(f, raw(s)); return len(s); }, writelines: ([f, l]) => { for (const s of list(l)) write(f, s); return null; }, flush: () => null, isatty: () => false, fileno: ([f]) => (f === OUT ? 1 : f === ERR ? 2 : 0), read: () => { const s = readIn(); stdin = ""; return s; }, readline: () => readLine(), readlines: () => { const s = readIn(); stdin = ""; return s.split(/(?<=\n)/).filter((x) => x); }, __iter__: () => lazyIter(() => readLine() || END), reconfigure: () => null, close: () => null });
T.TextIOWrapper.d.readlines = bi("readlines", () => { const r = []; for (let l; (l = readLine());) r.push(l); return r; });
const fileMethods = {
  __init__: ([f, ...a]) => { if (f.buf === undefined) { f.buf = a.length && a[0] !== null ? raw(a[0]) : ""; f.pos = 0; f.closed = false; if (f.buf instanceof PyBytes) f.buf = latin(f.buf); } return null; },
  write: ([f, s]) => { live(f); if (f.mode === "r") fail("OSError", "not writable"); const t = f.bin ? latin(s) : raw(s); if (typeof t !== "string") fail("TypeError", `write() argument must be str, not ${typeOf(s).name}`); f.buf = f.pos === f.buf.length ? f.buf + t : f.buf.slice(0, f.pos).padEnd(f.pos, "\0") + t + f.buf.slice(f.pos + t.length); f.pos += t.length; f.dirty = true; return t.length; }, writelines: ([f, l]) => { for (const s of list(l)) callm(f, "write", [s]); return null; },
  read: ([f, n]) => { live(f); const e = n === undefined || n === null || index(n) < 0 ? f.buf.length : f.pos + index(n), s = f.buf.slice(f.pos, e); f.pos = Math.min(f.buf.length, Math.max(e, f.pos)); return f.bin ? unlatin(s) : s; }, readline: ([f]) => out(f, nextLine(f)), readlines: ([f]) => { const r = []; for (let l; (l = nextLine(f));) r.push(out(f, l)); return r; },
  getvalue: ([f]) => out(f, f.buf), seek: ([f, p, w]) => { f.pos = index(p) + (w === 2 ? f.buf.length : w === 1 ? f.pos : 0); return f.pos; }, tell: ([f]) => f.pos, truncate: ([f, n]) => { f.buf = f.buf.slice(0, n === undefined ? f.pos : index(n)); return f.buf.length; }, flush: ([f]) => { save(f); return null; }, close: ([f]) => { save(f); f.closed = true; return null; }, __enter__: ([f]) => f, __exit__: ([f]) => { save(f); f.closed = true; return null; }, __iter__: ([f]) => lazyIter(() => { const l = nextLine(f); return l ? out(f, l) : END; }), readable: ([f]) => f.mode !== "w", writable: ([f]) => f.mode !== "r", seekable: () => true, isatty: () => false,
};
const out = (f, s) => (f.bin ? unlatin(s) : s), live = (f) => { if (f.closed) fail("ValueError", "I/O operation on closed file."); };
const nextLine = (f) => { live(f); const i = f.buf.indexOf("\n", f.pos), e = i < 0 ? f.buf.length : i + 1, s = f.buf.slice(f.pos, e); f.pos = e; return s; };
const save = (f) => { if (f.path === undefined || !f.dirty) return; f.dirty = false; const b = Buffer.from(f.bin ? f.buf : process.platform === "win32" && f.nl === null ? f.buf.replace(/\n/g, "\r\n") : f.buf, f.bin ? "latin1" : f.enc); require("fs").writeFileSync(f.path, b); };
fileMethods.__iter__.$k = true;
for (const t of ["StringIO", "BytesIO", "File"]) { method(t, fileMethods); T[t].d.closed = new PyProp(bi("closed", ([f]) => f.closed)); }
T.BytesIO.d.__new__ = bi("__new__", ([t]) => { const f = new PyObj(t); f.bin = true; return f; });
function osError(e, p) { const n = { ENOENT: ["FileNotFoundError", 2, "No such file or directory"], EACCES: ["PermissionError", 13, "Permission denied"], EPERM: ["PermissionError", 13, "Permission denied"], EISDIR: ["IsADirectoryError", 21, "Is a directory"], EEXIST: ["FileExistsError", 17, "File exists"], ENOTDIR: ["NotADirectoryError", 20, "Not a directory"] }[e.code] || ["OSError", 5, String(e.message)]; throw call(T[n[0]], [n[1], n[2], p]); }
function openFile(a, k) {
  const p = str(a[0]), mode = arg(a, k, 1, "mode", "r"), enc = codec(arg(a, k, 3, "encoding", "utf-8") || "utf-8"), fs = require("fs"), f = new PyObj(T.File); if (enc !== "utf8" && enc !== "ascii" && enc !== "latin1" && enc !== "utf8sig") trap("the text encoding " + enc);
  f.path = p; f.bin = mode.indexOf("b") >= 0; f.enc = enc === "latin1" ? "latin1" : "utf8"; f.closed = false; f.buf = ""; f.pos = 0; f.nl = arg(a, k, 5, "newline", null); f.mode = mode.indexOf("+") >= 0 ? "+" : mode.indexOf("r") >= 0 ? "r" : "w"; f.d.name = a[0]; f.d.mode = mode;
  try { if (mode.indexOf("x") >= 0 && fs.existsSync(p)) throw call(T.FileExistsError, [17, "File exists", a[0]]); if (/[ra]/.test(mode) && (mode.indexOf("r") >= 0 || fs.existsSync(p))) { f.buf = fs.readFileSync(p).toString(f.bin ? "latin1" : f.enc); if (!f.bin && f.nl === null) f.buf = f.buf.replace(/\r\n?/g, "\n"); if (enc === "utf8sig") f.buf = f.buf.replace(/^\ufeff/, ""); if (mode.indexOf("a") >= 0) f.pos = f.buf.length; } else { f.dirty = true; save(f); } } catch (e) { if (e instanceof PyObj) throw e; osError(e, a[0]); }
  return f;
}

/* ---- enum ---- */
type("ABCMeta", T.type); type("ABC"); T.ABC.meta = T.ABCMeta; T.ABC.flags.abc = true;
T.ABCMeta.d.register = bi("register", ([t, c]) => { for (const b of t.mro) if (b === t || (b.meta === T.ABCMeta && T[b.name] !== b)) (b.flags.virtual || (b.flags.virtual = [])).push(c); return c; });
type("EnumType", T.type); type("Enum"); type("auto"); type("IntEnum", T.int, T.Enum); type("StrEnum", T.str, T.Enum); type("Flag", T.Enum); type("IntFlag", T.int, T.Flag); for (const n of ["Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"]) { T[n].kind = null; T[n].meta = T.EnumType; }
T.EnumType.d.__call__ = bi("__call__", ([t, ...a], k) => (a.length > 1 && !t.flags.enum ? makeEnum(t, a[0], a[1]) : t.flags.enum ? enumOf(t, a[0]) : instantiate(t, a, k)));
function makeEnum(t, name, l) { const ns = nul(); ns.__module__ = "__main__"; ns.__qualname__ = name; l = typeof l === "string" ? split(l.replace(/,/g, " ")) : l instanceof PyDict ? pairs(l).map(tuple) : list(l); l.forEach((x, i) => { if (typeof x === "string") ns[x] = i + 1; else { const p = list(x); ns[p[0]] = p[1]; } }); return newType(name, [t], ns, null); }
T.auto.d.__new__ = bi("__new__", ([t]) => { const o = new PyObj(t); o.d.value = null; return o; });
T.Enum.flags.onClass = (t, ns) => {
  const all = [], flags = isSub(t, T.Flag); t.flags.aliases = []; let last = 0;
  const skip = ns._ignore_ ? (typeof ns._ignore_ === "string" ? split(ns._ignore_) : list(ns._ignore_)) : [];
  for (const n of Object.keys(ns)) {
    let v = ns[n]; if (/^__.*__$/.test(n) || /^_[A-Z]\w*__/.test(n) || skip.indexOf(n) >= 0 || n === "_ignore_" || typeof v === "function" || v instanceof PyProp || v instanceof PyWrap || (v instanceof PyObj && lookup(v.c, "__get__"))) continue;
    if (v instanceof PyType && v.d.__qualname__ && v.d.__qualname__.indexOf(".") >= 0) continue;
    if (v instanceof PyObj && v.c === T.auto) { const g = lookup(t, "_generate_next_value_"); v = g ? call(g instanceof PyWrap ? g.f : g, [n, 1, all.length, all.map((x) => x.d._value_)]) : isSub(t, T.str) ? n.toLowerCase() : flags ? (last ? Math.pow(2, Math.floor(Math.log2(last)) + 1) : 1) : all.reduce((r, x) => (isInt(x.d._value_) && x.d._value_ > r ? x.d._value_ : r), 0) + 1; }
    const mk = lookup(t, "__new__"); let m;
    const f = mk instanceof PyWrap ? mk.f : mk;
    if (f && f.$b === undefined) m = call(f, [t, ...(v instanceof PyTuple ? v.a : [v])]); else { m = new PyObj(t); if (isSub(t, T.int) || isSub(t, T.str) || isSub(t, T.float)) m.v = isSub(t, T.str) ? str(v) : raw(v); }
    if (m.d._value_ === undefined) m.d._value_ = v; if (isInt(m.d._value_)) last = Math.max(last, Number(m.d._value_));
    m.d._name_ = n; const init = lookup(t, "__init__"); if (init && init.$b === undefined) call(init, [m, ...(v instanceof PyTuple ? v.a : [v])]);
    const same = all.find((x) => eqv(x.d._value_, m.d._value_)); if (same) { ns[n] = same; t.flags.aliases.push([n, same]); continue; }
    ns[n] = m; all.push(m);
  }
  if (all.length) t.flags.enum = all;
};
function enumOf(t, v) {
  if (v instanceof PyObj && v.c === t) return v; const m = t.flags.enum.find((x) => eqv(x.d._value_, v)); if (m) return m;
  if (isSub(t, T.Flag) && isInt(v)) { const o = new PyObj(t); o.d._value_ = v; const l = t.flags.enum.filter((x) => x.d._value_ && intOp("band", v, x.d._value_) === x.d._value_); o.d._name_ = l.length ? l.map((x) => x.d._name_).join("|") : null; if (isSub(t, T.int)) o.v = v; return o; }
  const f = lookup(t, "_missing_"); if (f) { const r = call(f instanceof PyWrap ? f.f : f, [t, v]); if (r !== null) return r; } return fail("ValueError", `${repr(v)} is not a valid ${t.qual || t.name}`);
}
T.Enum.d.name = new PyProp(bi("name", ([m]) => m.d._name_)); T.Enum.d.value = new PyProp(bi("value", ([m]) => m.d._value_));
method("Enum", { __repr__: ([m]) => (m.d._name_ === null ? `<${m.c.name}: ${repr(m.d._value_)}>` : `<${m.c.name}.${m.d._name_}: ${repr(m.d._value_)}>`), __str__: ([m]) => (m.d._name_ === null ? `${m.c.name}(${repr(m.d._value_)})` : m.c.name + "." + m.d._name_), __hash__: ([m]) => hashText(String(m.d._name_)), __eq__: ([a, b]) => (a === b ? true : a.v !== undefined ? equal(a, b) : isSub(a.c, T.Flag) && b instanceof PyObj && b.c === a.c ? eqv(a.d._value_, b.d._value_) : NotImplemented), __format__: ([m, s]) => format(m.v !== undefined && isSub(m.c, T.IntEnum) ? m.v : str(m), s) });
for (const n of ["IntEnum", "IntFlag"]) { T[n].d.__str__ = bi("__str__", ([m]) => str(m.d._value_)); T[n].d.__hash__ = bi("__hash__", ([m]) => hash(m.v)); } T.StrEnum.d.__str__ = bi("__str__", ([m]) => m.v); T.StrEnum.d.__hash__ = bi("__hash__", ([m]) => hash(m.v)); T.StrEnum.d.__format__ = bi("__format__", ([m, s]) => format(m.v, s));
{ const v = (x) => (x instanceof PyObj ? x.d._value_ : x); for (const op of ["bor", "band", "bxor"]) T.Flag.d[`__${DUNDER[op]}__`] = bi(op, ([a, b]) => enumOf(a.c, intOp(op, v(a), v(b)))); T.Flag.d.__invert__ = bi("__invert__", ([a]) => enumOf(a.c, a.c.flags.enum.reduce((r, x) => (intOp("band", x.d._value_, a.d._value_) ? r : intOp("bor", r, x.d._value_)), 0))); T.Flag.d.__contains__ = $.def("__contains__", { p: ["a", "b"] }, (a, b) => intOp("band", v(a), v(b)) === v(b), null); T.Flag.d.__bool__ = $.def("__bool__", { p: ["a"] }, (a) => v(a) !== 0, null); T.Flag.d.__iter__ = $.def("__iter__", { p: ["a"] }, (a) => fromArray(a.c.flags.enum.filter((x) => intOp("band", v(a), x.d._value_) === x.d._value_)), null); }

/* ---- the standard library ---- */
const mod = (n, f) => { lazy[n] = f; };
const fn = (m, o) => { for (const n in o) m[n] = bi(n, o[n]); };
const sub = (m, n, f) => { const s = nul(); s.$mod = m.$mod + "." + n; s.$std = true; s.__name__ = s.$mod; m[n] = s; f(s); };
const need = (v) => { const r = raw(v); if (!isNum(r)) { if (v !== null && lookup(typeOf(v), "__float__")) return flo(call(lookup(typeOf(v), "__float__"), [v])); fail("TypeError", `must be real number, not ${typeOf(v).name}`); } return flo(r); };
mod("math", (m) => {
  for (const [n, v] of [["pi", Math.PI], ["e", Math.E], ["tau", 2 * Math.PI], ["inf", Infinity], ["nan", NaN]]) m[n] = float(v);
  const dom = (v, r) => (r !== r && v === v ? fail("ValueError", "math domain error") : float(r));
  for (const n of ["sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "sqrt", "cbrt", "expm1"]) m[n] = bi(n, ([v]) => { v = need(v); return dom(v, Math[n](v)); });
  const log = (v) => { const r = raw(v); if (typeof r === "bigint") { if (r <= 0n) fail("ValueError", "math domain error"); const s = r.toString(); return Math.log(Number("0." + s.slice(0, 17))) + s.length * Math.LN10; } const x = need(v); if (x <= 0) fail("ValueError", "math domain error"); return Math.log(x); };
  const whole = (f, d) => ([v]) => { const r = raw(v); if (isInt(r)) return $.pos(r); if (v instanceof PyObj && lookup(v.c, d)) return callm(v, d, []); return toInt(float(f(need(v)))); };
  const gcd = (a, b) => { a = a < 0n ? -a : a; b = b < 0n ? -b : b; while (b) [a, b] = [b, a % b]; return a; };
  fn(m, { floor: whole(Math.floor, "__floor__"), ceil: whole(Math.ceil, "__ceil__"), trunc: whole(Math.trunc, "__trunc__"), exp: ([v]) => { const r = Math.exp(need(v)); return isFinite(r) || !isFinite(need(v)) ? float(r) : fail("OverflowError", "math range error"); }, log: ([v, b]) => float(b === undefined ? log(v) : log(v) / log(b)), log2: ([v]) => { const x = need(v); return x <= 0 ? fail("ValueError", "math domain error") : float(Math.log2(x)); }, log10: ([v]) => { const x = need(v); return x <= 0 ? fail("ValueError", "math domain error") : float(Math.log10(x)); }, log1p: ([v]) => float(Math.log1p(need(v))), pow: ([a, b]) => float(powD(Number(need(a)), Number(need(b)))), atan2: ([a, b]) => float(Math.atan2(need(a), need(b))), hypot: (a) => float(Math.hypot(...a.map(need))), fabs: ([v]) => float(Math.abs(need(v))), fmod: ([a, b]) => float(need(a) % need(b)), copysign: ([a, b]) => { const s = need(b); return float(Math.abs(need(a)) * (s < 0 || Object.is(s, -0) ? -1 : 1)); }, isnan: ([v]) => { v = need(v); return v !== v; }, isinf: ([v]) => { v = need(v); return v === Infinity || v === -Infinity; }, isfinite: ([v]) => isFinite(need(v)), degrees: ([v]) => float(need(v) * (180 / Math.PI)), radians: ([v]) => float(need(v) * (Math.PI / 180)), modf: ([v]) => { v = need(v); return tuple([float(v % 1), float(Math.trunc(v))]); },
    gcd: (a) => norm(a.reduce((r, x) => gcd(r, BigInt(x)), 0n)), lcm: (a) => norm(a.reduce((r, x) => { x = BigInt(x); return x === 0n || r === 0n ? 0n : (r / gcd(r, x)) * (x < 0n ? -x : x); }, 1n)), factorial: ([n]) => { n = index(n); if (n < 0) fail("ValueError", "factorial() not defined for negative values"); let r = 1n; for (let i = 2; i <= n; i++) r *= BigInt(i); return norm(r); }, comb: ([n, k]) => { n = index(n); k = index(k); if (k > n) return 0; let r = 1n; for (let i = 1; i <= Math.min(k, n - k); i++) r = (r * BigInt(n - i + 1)) / BigInt(i); return norm(r); }, perm: ([n, k]) => { n = index(n); k = k === undefined ? n : index(k); if (k > n) return 0; let r = 1n; for (let i = 0; i < k; i++) r *= BigInt(n - i); return norm(r); }, isqrt: ([n]) => { let v = BigInt(n); if (v < 0n) fail("ValueError", "isqrt() argument must be nonnegative"); if (v < 2n) return norm(v); let x = v, y = (x + 1n) / 2n; while (y < x) { x = y; y = (x + v / x) / 2n; } return norm(x); }, prod: ([l], k) => list(l).reduce((r, x) => $.mul(r, x), k ? k.get("start") || 1 : 1), sumprod: ([p, q]) => { const a = list(p), b = list(q); if (a.length !== b.length) fail("ValueError", "Inputs are not the same length"); if (a.every((x, i) => isInt(x) && isInt(b[i]))) return norm(a.reduce((t, x, i) => t + BigInt(x) * BigInt(b[i]), 0n)); const l = []; for (let i = 0; i < a.length; i++) { if (!(a[i] instanceof PyFloat || isInt(a[i])) || !(b[i] instanceof PyFloat || isInt(b[i]))) return a.reduce((t, x, j) => $.add(t, $.mul(x, b[j])), 0); const x = Number(need(a[i])), y = Number(need(b[i])), m = x * y, sp = (v) => { const c = 134217729 * v, h = c - (c - v); return [h, v - h]; }, [xh, xl] = sp(x), [yh, yl] = sp(y), e = xl * yl - (m - xh * yh - xl * yh - xh * yl); l.push(float(m)); if (isFinite(e)) l.push(float(e)); } return std("math").fsum([l]); }, fsum: ([l]) => { const p = []; let odd = 0; for (const y of list(l)) { let x = Number(need(y)); if (!isFinite(x)) { odd += x; continue; } let i = 0; for (let y2 of p) { if (Math.abs(x) < Math.abs(y2)) { const t = x; x = y2; y2 = t; } const hi = x + y2, lo = y2 - (hi - x); if (lo !== 0) p[i++] = lo; x = hi; } p.length = i; p.push(x); } if (odd !== 0) { if (odd !== odd) fail("ValueError", "-inf + inf in fsum"); return float(odd); } let n = p.length, hi = 0; if (n > 0) { hi = p[--n]; let lo = 0; while (n > 0) { const x = hi, y = p[--n]; hi = x + y; lo = y - (hi - x); if (lo !== 0) break; } if (n > 0 && ((lo < 0 && p[n - 1] < 0) || (lo > 0 && p[n - 1] > 0))) { const y = lo * 2, x = hi + y; if (y === x - hi) hi = x; } } return float(hi); }, dist: ([a, b]) => { const p = list(a), q = list(b); return float(Math.hypot(...p.map((x, i) => need(x) - need(q[i])))); }, isclose: ([a, b], k) => { a = need(a); b = need(b); const r = k && k.has("rel_tol") ? need(k.get("rel_tol")) : 1e-9, z = k && k.has("abs_tol") ? need(k.get("abs_tol")) : 0; return a === b || (isFinite(a) && isFinite(b) && Math.abs(a - b) <= Math.max(r * Math.max(Math.abs(a), Math.abs(b)), z)); } });
});
mod("sys", (m) => {
  m.argv = [$.entry ? $.entry.split(".").join("/") + ".py" : "", ...process.argv.slice(2)]; m.stdout = m.__stdout__ = OUT; m.stderr = m.__stderr__ = ERR; m.stdin = m.__stdin__ = IN; m.hash_info = (() => { const h = obj(klass("sys", "hash_info", {}), {}); Object.assign(h.d, { width: 64, modulus: 2305843009213693951n, inf: 314159, nan: 0, imag: 1000003, algorithm: "siphash13", hash_bits: 64, seed_bits: 128, cutoff: 0 }); return h; })(); m.maxsize = 9223372036854775807n; m.platform = process.platform; m.byteorder = "little"; m.path = [""]; m.modules = dict(Object.keys(modules).map((n) => [n, modules[n]])); m.executable = "python"; m.version = "3.13.0"; m.maxunicode = 1114111; m.float_info = (() => { const h = obj(klass("sys", "float_info", {}), {}); Object.assign(h.d, { max: float(Number.MAX_VALUE), max_exp: 1024, max_10_exp: 308, min: float(2.2250738585072014e-308), min_exp: -1021, min_10_exp: -307, dig: 15, mant_dig: 53, epsilon: float(Number.EPSILON), radix: 2, rounds: 1 }); return h; })(); m.version_info = named("version_info", ["major", "minor", "micro", "releaselevel", "serial"])([3, 13, 0, "final", 0]); const im = new PyObj(T.object); im.d.name = "cpython"; m.implementation = im;
  fn(m, { exit: ([c]) => { throw call(T.SystemExit, c === undefined ? [] : [c]); }, getrecursionlimit: () => 1000, setrecursionlimit: () => null, exc_info: () => { const e = handling[handling.length - 1]; return tuple(e ? [e.c, e, null] : [null, null, null]); }, getsizeof: () => 64, intern: ([s]) => s, getdefaultencoding: () => "utf-8", getfilesystemencoding: () => "utf-8" });
});
const named = (name, fields, defaults, module) => { const t = newType(name, [T.tuple], nul(), null); setupNamed(t, fields, defaults || [], module); return (a) => new PyTuple(a, t); };
function setupNamed(t, fields, defaults) {
  t.d._fields = tuple(fields); t.d.__match_args__ = t.d._fields; t.d._field_defaults = dict(defaults.map((v, i) => [fields[fields.length - defaults.length + i], v]));
  const make = $.def("__new__", { p: ["_cls", ...fields], d: defaults }, (c, ...a) => new PyTuple(a, c), null, t.name + ".__new__"); t.d.__new__ = new PyWrap("staticmethod", make);
  fields.forEach((f, i) => { t.d[f] = new PyProp(bi(f, ([o]) => o.a[i])); });
  const put = (n, f) => { if (t.d[n] === undefined) t.d[n] = bi(n, f); };
  put("__repr__", ([o]) => `${o.c.name}(${fields.map((f, i) => f + "=" + repr(o.a[i])).join(", ")})`); put("_asdict", ([o]) => dict(fields.map((f, i) => [f, o.a[i]]))); put("_replace", ([o], k) => { const a = o.a.slice(); for (const [n, v] of k || []) { const i = fields.indexOf(n); if (i < 0) fail("ValueError", `Got unexpected field names: ['${n}']`); a[i] = v; } return new PyTuple(a, o.c); });
  t.d._make = new PyWrap("classmethod", bi("_make", ([c, l]) => new PyTuple(list(l).slice(), c)));
}
type("defaultdict", T.dict); type("OrderedDict", T.dict); type("Counter", T.dict); type("deque"); T.OrderedDict.kind = T.Counter.kind = T.defaultdict.kind = "dict";
method("defaultdict", { __new__: ([t]) => new PyDict(t), __init__: ([d, f, ...a], k) => { own(d).default_factory = f === undefined ? null : f; return update(d, a, k); }, __missing__: ([d, k]) => { const f = d.d && d.d.default_factory; if (!f) throw $.make("KeyError", k); const v = call(f, []); dictSet(d, k, v); return v; }, __repr__: ([d]) => `defaultdict(${repr(d.d.default_factory)}, ${plainDict(d)})` });
const plainDict = (d) => nested(d, "{...}", () => "{" + Array.from(d.m.values()).map(([k, v]) => repr(k) + ": " + repr(v)).join(", ") + "}");
method("OrderedDict", { move_to_end: ([d, k, ...a], q) => { const v = dictDel(d, k); if (v === undefined) throw $.make("KeyError", k); if (truth(arg(a, q, 0, "last", true))) dictSet(d, k, v); else { const l = Array.from(d.m.values()); d.m = new Map(); dictSet(d, k, v); for (const [x, y] of l) dictSet(d, x, y); } return null; }, __repr__: ([d]) => (d.m.size ? `OrderedDict(${plainDict(d)})` : "OrderedDict()") });
const tally = (d, o, k, sign) => { const inc = (x, n) => { const v = dictGet(d, x); dictSet(d, x, sign > 0 ? $.add(v === undefined ? 0 : v, n) : $.sub(v === undefined ? 0 : v, n)); }; if (o !== undefined && o !== null) { if (o instanceof PyDict) for (const [x, n] of pairs(o)) inc(x, n); else for (const x of list(o)) inc(x, 1); } if (k) for (const [x, n] of k) inc(x, n); return null; };
method("Counter", { __new__: ([t]) => new PyDict(t), __init__: ([d, o], k) => tally(d, o, k, 1), __missing__: () => 0, update: ([d, o], k) => tally(d, o, k, 1), subtract: ([d, o], k) => tally(d, o, k, -1), elements: ([d]) => fromArray(Array.from(d.m.values()).reduce((r, [k, n]) => r.concat(new Array(Math.max(0, n)).fill(k)), [])), total: ([d]) => Array.from(d.m.values()).reduce((r, e) => $.add(r, e[1]), 0), most_common: ([d, n]) => { const l = sortList(Array.from(d.m.values()).map(([k, v]) => tuple([k, v])), new Map([["key", bi("", ([t]) => t.a[1])], ["reverse", true]])); return n === undefined || n === null ? l : l.slice(0, index(n)); }, __repr__: ([d]) => (d.m.size ? `Counter({${T.Counter.d.most_common([d]).map((t) => repr(t.a[0]) + ": " + repr(t.a[1])).join(", ")}})` : "Counter()") });
{ const c = (f) => bi("", ([a, b]) => { const r = new PyDict(T.Counter); for (const [k] of [...Array.from(a.m.values()), ...Array.from(b.m.values())]) { const v = f(dictGet(a, k) || 0, dictGet(b, k) || 0); if (truth($.gt(v, 0))) dictSet(r, k, v); } return r; }); T.Counter.d.__add__ = c($.add); T.Counter.d.__sub__ = c($.sub); T.Counter.d.__and__ = c((x, y) => (truth($.lt(x, y)) ? x : y)); T.Counter.d.__or__ = c((x, y) => (truth($.gt(x, y)) ? x : y)); }
{ const trim = (d, left) => { if (d.max !== null) while (d.q.length > d.max) { if (left) d.q.pop(); else d.q.shift(); } return null; };
  method("deque", { __new__: ([t]) => { const d = new PyObj(t); d.q = []; d.max = null; return d; }, __init__: ([d, ...a], k) => { const m = arg(a, k, 1, "maxlen", null), l = arg(a, k, 0, "iterable"); d.max = m; d.q = l === undefined ? [] : list(l).slice(); return trim(d, false); }, append: ([d, v]) => { d.q.push(v); return trim(d, false); }, appendleft: ([d, v]) => { d.q.unshift(v); return trim(d, true); }, pop: ([d]) => (d.q.length ? d.q.pop() : fail("IndexError", "pop from an empty deque")), popleft: ([d]) => (d.q.length ? d.q.shift() : fail("IndexError", "pop from an empty deque")), extend: ([d, l]) => { for (const v of list(l).slice()) { d.q.push(v); trim(d, false); } return null; }, extendleft: ([d, l]) => { for (const v of list(l).slice()) { d.q.unshift(v); trim(d, true); } return null; }, clear: ([d]) => { d.q = []; return null; }, rotate: ([d, n]) => { n = n === undefined ? 1 : index(n); const s = d.q.length; if (s) { n = ((n % s) + s) % s; d.q = d.q.slice(s - n).concat(d.q.slice(0, s - n)); } return null; }, count: ([d, v]) => d.q.filter((x) => eqv(x, v)).length, remove: ([d, v]) => { const i = seqIndex(d.q, v); if (i < 0) fail("ValueError", "deque.remove(x): x not in deque"); d.q.splice(i, 1); return null; }, index: ([d, v]) => { const i = seqIndex(d.q, v); return i < 0 ? fail("ValueError", `${repr(v)} is not in deque`) : i; }, copy: ([d]) => { const r = T.deque.d.__new__([d.c]); r.q = d.q.slice(); r.max = d.max; return r; }, reverse: ([d]) => { d.q.reverse(); return null; }, __repr__: ([d]) => `deque([${d.q.map(repr).join(", ")}]${d.max !== null ? ", maxlen=" + d.max : ""})`, __reversed__: ([d]) => fromArray(d.q.slice().reverse()) });
  const py = (n, p, f) => { T.deque.d[n] = $.def(n, { p }, f, null); }; py("__len__", ["d"], (d) => d.q.length); py("__iter__", ["d"], (d) => fromArray(d.q)); py("__getitem__", ["d", "i"], (d, i) => d.q[at(d.q, i, "deque")]); py("__setitem__", ["d", "i", "v"], (d, i, v) => { d.q[at(d.q, i, "deque")] = v; return null; }); py("__eq__", ["d", "o"], (d, o) => (o instanceof PyObj && o.q ? sameList(d.q, o.q) : NotImplemented)); T.deque.d.maxlen = new PyProp(bi("maxlen", ([d]) => d.max)); }
const ABCS = "Callable Iterable Iterator Hashable Sized Container Collection Sequence MutableSequence Set MutableSet Mapping MutableMapping Generator Awaitable Coroutine AsyncIterable AsyncIterator AsyncGenerator Reversible KeysView ValuesView ItemsView ByteString Buffer".split(" ");
const abcs = nul(); for (const n of ABCS) { const t = new PyType(n, [T.object], nul()); t.meta = T.ABCMeta; t.flags.abc = true; t.flags.virtual = []; t.flags.generic = true; t.d.__module__ = "collections.abc"; t.qual = n; abcs[n] = t; }
{ const v = (n, l) => { abcs[n].flags.virtual = l.split(" ").map((x) => T[x]); }; v("Callable", "function method builtin_function_or_method type"); v("Iterable", "str list tuple dict set frozenset bytes range generator iterator dict_keys dict_values dict_items deque"); v("Iterator", "generator iterator"); v("Hashable", "str int float tuple frozenset bytes NoneType"); v("Sized", "str list tuple dict set frozenset bytes range"); v("Container", "str list tuple dict set frozenset bytes range"); v("Collection", "str list tuple dict set frozenset bytes range"); v("Sequence", "str list tuple bytes range"); v("MutableSequence", "list deque"); v("Set", "set frozenset dict_keys"); v("MutableSet", "set"); v("Mapping", "dict"); v("MutableMapping", "dict"); v("Generator", "generator"); v("Awaitable", "coroutine Future"); v("Coroutine", "coroutine"); v("AsyncIterable", "async_generator"); v("AsyncIterator", "async_generator"); v("AsyncGenerator", "async_generator"); }
{ const py = (t, n, p, f, x) => { abcs[t].d[n] = $.def(n, Object.assign({ p }, x), f, null); }, has = (o, k) => { try { item(o, k); return true; } catch (e) { if (e instanceof PyObj && isSub(e.c, T.KeyError)) return false; throw e; } };
  for (const t of ["Mapping", "MutableMapping"]) { py(t, "get", ["o", "k", "d"], (o, k, d) => (has(o, k) ? item(o, k) : d), { d: [null] }); py(t, "__contains__", ["o", "k"], has); py(t, "keys", ["o"], (o) => fromArray(list(o))); py(t, "values", ["o"], (o) => fromArray(list(o).map((k) => item(o, k)))); py(t, "items", ["o"], (o) => fromArray(list(o).map((k) => tuple([k, item(o, k)])))); py(t, "__eq__", ["o", "x"], (o, x) => equal(dict(pairs(o)), x instanceof PyDict ? x : dict(pairs(x)))); }
  abcs.MutableMapping.d.update = bi("update", ([o, ...a], k) => update(o, a, k)); py("MutableMapping", "pop", ["o", "k", "d"], (o, k, d) => { if (!has(o, k)) { if (d === NotImplemented) throw $.make("KeyError", k); return d; } const v = item(o, k); $.delItem(o, k); return v; }, { d: [NotImplemented] }); py("MutableMapping", "setdefault", ["o", "k", "d"], (o, k, d) => { if (has(o, k)) return item(o, k); $.setItem(o, k, d); return d; }, { d: [null] }); py("MutableMapping", "clear", ["o"], (o) => { for (const k of list(o).slice()) $.delItem(o, k); return null; });
  for (const t of ["Sequence", "MutableSequence"]) { py(t, "__iter__", ["o"], (o) => { let i = 0; const n = len(o); return lazyIter(() => (i < n ? item(o, i++) : END)); }); py(t, "__contains__", ["o", "v"], (o, v) => list(o).some((x) => eqv(x, v))); py(t, "index", ["o", "v"], (o, v) => { const i = seqIndex(list(o), v); return i < 0 ? fail("ValueError", "") : i; }); py(t, "count", ["o", "v"], (o, v) => list(o).filter((x) => eqv(x, v)).length); } py("MutableSequence", "append", ["o", "v"], (o, v) => callm(o, "insert", [len(o), v])); py("MutableSequence", "extend", ["o", "l"], (o, l) => { for (const v of list(l).slice()) callm(o, "append", [v]); return null; }); py("Iterator", "__iter__", ["o"], (o) => o); }
mod("collections", (m) => {
  for (const n of ["defaultdict", "OrderedDict", "Counter", "deque"]) m[n] = T[n]; T.defaultdict.d.__module__ = "collections";
  fn(m, { namedtuple: (a, k) => { const f = arg(a, k, 1, "field_names"), fields = typeof f === "string" ? split(f.replace(/,/g, " ")) : list(f).slice(), t = newType(a[0], [T.tuple], nul(), null), d = k && k.get("defaults"); t.d.__module__ = "__main__"; setupNamed(t, fields, d ? list(d) : []); return t; } });
  sub(m, "abc", (s) => { for (const n in abcs) s[n] = abcs[n]; });
  { const maps = (o) => get(o, "maps"), keys = (o) => { const d = new PyDictLike(); for (const x of list(maps(o)).slice().reverse()) for (const k of list(x)) d.set(k); return d.keys(); }, one = ([o, k]) => { for (const x of list(maps(o))) if ($.in_(k, x)) return item(x, k); throw call(T.KeyError, [k]); }, first = (o) => list(maps(o))[0]; class PyDictLike { constructor() { this.d = $.dict([]); } set(k) { $.setItem(this.d, k, null); } keys() { return list(this.d); } }
    const abs = (n) => ([o, k, d]) => ($.in_(k, first(o)) ? $.callm(first(o), n, d === undefined ? [k] : [k, d]) : d !== undefined ? d : fail("KeyError", `Key not found in the first mapping: ${repr(k)}`));
    m.ChainMap = klass("collections", "ChainMap", { __init__: ([o, ...a]) => { o.d.maps = a.length ? a : [$.dict([])]; return null; }, __getitem__: one, __contains__: ([o, k]) => list(maps(o)).some((x) => $.in_(k, x)), get: ([o, k, d]) => (list(maps(o)).some((x) => $.in_(k, x)) ? one([o, k]) : d === undefined ? null : d), __len__: ([o]) => keys(o).length, __iter__: ([o]) => fromArray(keys(o)), keys: ([o]) => keys(o), values: ([o]) => keys(o).map((k) => one([o, k])), items: ([o]) => keys(o).map((k) => tuple([k, one([o, k])])), __bool__: ([o]) => list(maps(o)).some((x) => truth(x)), __setitem__: ([o, k, v]) => { $.setItem(first(o), k, v); return null; }, __delitem__: ([o, k]) => { if (!$.in_(k, first(o))) fail("KeyError", `Key not found in the first mapping: ${repr(k)}`); $.callm(first(o), "pop", [k]); return null; }, pop: abs("pop"), new_child: ([o, d]) => call(m.ChainMap, [d === undefined || d === null ? $.dict([]) : d, ...list(maps(o))]), __repr__: ([o]) => `ChainMap(${list(maps(o)).map(repr).join(", ")})` }, { parents: (o) => call(m.ChainMap, list(maps(o)).slice(1)) }); }
});
const ATTR = (o) => { const f = (a, k) => o(a, k); return f; };
mod("operator", (m) => { const two = { add: "add", sub: "sub", mul: "mul", truediv: "div", floordiv: "fdiv", mod: "mod", pow: "pow", lshift: "shl", rshift: "shr", or_: "bor", xor: "bxor", and_: "band", eq: "eq", ne: "ne", lt: "lt", le: "le", gt: "gt", ge: "ge", is_: "is", is_not: "isnt", matmul: "matmul" }; for (const n in two) m[n] = bi(n, ([a, b]) => $[two[n]](a, b)); fn(m, { index: ([a]) => (typeof raw(a) === "bigint" ? raw(a) : index(a)), neg: ([a]) => $.neg(a), pos: ([a]) => $.pos(a), not_: ([a]) => !truth(a), truth: ([a]) => truth(a), contains: ([a, b]) => $.in_(b, a), getitem: ([a, b]) => item(a, b), setitem: ([a, b, c]) => { $.setItem(a, b, c); return null; }, inv: ([a]) => $.inv(a), concat: ([a, b]) => $.add(a, b), itemgetter: (k) => bi("itemgetter", ([o]) => (k.length === 1 ? item(o, k[0]) : tuple(k.map((x) => item(o, x))))), attrgetter: (k) => { const g = (o, n) => split(n, ".").reduce((r, p) => $.get(r, p), o); return bi("attrgetter", ([o]) => (k.length === 1 ? g(o, k[0]) : tuple(k.map((x) => g(o, x))))); }, methodcaller: ([n, ...a], k) => bi("methodcaller", ([o]) => $.callm(o, n, a, k)) }); });
mod("functools", (m) => {
  type("partial"); method("partial", { __new__: ([t, f, ...a], k) => { const p = new PyObj(t); p.d.func = f; p.d.args = tuple(a); p.d.keywords = dict(k ? Array.from(k) : []); return p; }, __init__: () => null }); T.partial.d.__call__ = bi("__call__", ([p, ...a], k) => { const q = new Map(pairs(p.d.keywords)); if (k) for (const [x, v] of k) q.set(x, v); return call(p.d.func, p.d.args.a.concat(a), q.size ? q : null); }); m.partial = T.partial;
  const wraps = (f, w) => { if (typeof w === "function" && w.$b === undefined) { for (const [k, n] of [["$n", "__name__"], ["$q", "__qualname__"]]) { const v = get0(f, n); if (typeof v === "string") w[k] = v; } const d = own(w); const src = typeof f === "function" ? f.$d : null; if (src) for (const n in src) d[n] = src[n]; if (typeof f === "function" && f.$s && f.$s.doc !== undefined) d.__doc__ = f.$s.doc; d.__wrapped__ = f; if (f.$m) w.$m = f.$m; } return w; };
  const cache = (f, max) => { let store = new PyDict(), hits = 0, miss = 0; const info = named("CacheInfo", ["hits", "misses", "maxsize", "currsize"]); const o = new PyObj(cached); o.f = f; o.go = (a, k) => { const key = tuple(k ? [...a, ...Array.from(k).map(([x, y]) => tuple([x, y]))] : a.slice()); const v = dictGet(store, key); if (v !== undefined) { hits++; if (max !== null) { dictDel(store, key); dictSet(store, key, v); } return v; } miss++; const r = call(f, a, k); dictSet(store, key, r); if (max !== null && store.m.size > max) dictDel(store, store.m.values().next().value[0]); return r; }; o.d.cache_clear = bi("cache_clear", () => { store = new PyDict(); hits = miss = 0; return null; }); o.d.cache_info = bi("cache_info", () => info([hits, miss, max, store.m.size])); o.d.__wrapped__ = f; o.d.__name__ = get0(f, "__name__"); o.d.__doc__ = get0(f, "__doc__"); return o; };
  const cached = new PyType("_lru_cache_wrapper", [T.object], nul()); cached.d.__call__ = bi("__call__", ([o, ...a], k) => o.go(a, k)); cached.d.__get__ = bi("__get__", ([o, i]) => (i === null ? o : new PyMeth(o, i)));
  type("cached_property"); method("cached_property", { __new__: ([t, f]) => { const o = new PyObj(t); o.f = f; return o; }, __init__: () => null, __set_name__: ([o, , n]) => { o.n = n; return null; }, __get__: ([o, i]) => { if (i === null) return o; const v = call(o.f, [i]); own(i)[o.n] = v; return v; } }); m.cached_property = T.cached_property;
  fn(m, { reduce: ([f, l, i]) => { const it = iter(l); let r = i; if (r === undefined) { r = it.next(); if (r === END) fail("TypeError", "reduce() of empty iterable with no initial value"); } for (let x; (x = it.next()) !== END;) r = call(f, [r, x]); return r; }, wraps: ([f]) => bi("wraps", ([w]) => wraps(f, w)), update_wrapper: ([w, f]) => wraps(f, w), lru_cache: (a, k) => { const f = a[0]; if (a.length && !isInt(f) && f !== null) return cache(f, 128); const n = arg(a, k, 0, "maxsize", 128); return bi("lru_cache", ([g]) => cache(g, n)); }, cache: ([f]) => cache(f, null),
    total_ordering: ([c]) => { const h = (n) => lookup(c, n), r = (v) => (v === NotImplemented ? v : null), e = (a, b) => eqv(a, b), d = (n, f) => { if (!h(n)) c.d[n] = $.def(n, { p: ["a", "b"] }, f, null); }, o = (n) => h(n); if (o("__lt__")) { const l = o("__lt__"); d("__gt__", (a, b) => { const v = call(l, [a, b]); return r(v) || (!truth(v) && !e(a, b)); }); d("__le__", (a, b) => { const v = call(l, [a, b]); return r(v) || truth(v) || e(a, b); }); d("__ge__", (a, b) => { const v = call(l, [a, b]); return r(v) || !truth(v); }); } else if (o("__gt__")) { const g = o("__gt__"); d("__lt__", (a, b) => { const v = call(g, [a, b]); return r(v) || (!truth(v) && !e(a, b)); }); d("__ge__", (a, b) => truth(call(g, [a, b])) || e(a, b)); d("__le__", (a, b) => !truth(call(g, [a, b]))); } else if (o("__le__")) { const l = o("__le__"); d("__ge__", (a, b) => !truth(call(l, [a, b])) || e(a, b)); d("__lt__", (a, b) => truth(call(l, [a, b])) && !e(a, b)); d("__gt__", (a, b) => !truth(call(l, [a, b]))); } else { const g = o("__ge__"); d("__le__", (a, b) => !truth(call(g, [a, b])) || e(a, b)); d("__gt__", (a, b) => truth(call(g, [a, b])) && !e(a, b)); d("__lt__", (a, b) => !truth(call(g, [a, b]))); } return c; },
    cmp_to_key: ([f]) => { const t = new PyType("K", [T.object], nul()); t.d.__lt__ = $.def("__lt__", { p: ["a", "b"] }, (a, b) => $.lt(call(f, [a.k, b.k]), 0), null); return bi("K", ([v]) => { const o = new PyObj(t); o.k = v; return o; }); } });
});
mod("itertools", (m) => {
  const chain = (l) => { const o = iter(l); let c = null; return lazyIter(() => { for (;;) { if (c === null) { const n = o.next(); if (n === END) return END; c = iter(n); } const v = c.next(); if (v !== END) return v; c = null; } }); };
  const each = (g) => { const it = g; return lazyIter(() => { const r = it.next(); return r.done ? END : r.value; }); };
  m.chain = bi("chain", (a) => chain(a)); own(m.chain).from_iterable = bi("from_iterable", ([l]) => chain(l));
  function* combos(p, r, rep) { const n = p.length, ix = []; const go = function* (from) { if (ix.length === r) { yield tuple(ix.map((i) => p[i])); return; } for (let i = from; i < n; i++) { ix.push(i); yield* go(rep ? i : i + 1); ix.pop(); } }; yield* go(0); }
  function* perms(p, r) { const used = [], cur = []; const go = function* () { if (cur.length === r) { yield tuple(cur.slice()); return; } for (let i = 0; i < p.length; i++) if (!used[i]) { used[i] = true; cur.push(p[i]); yield* go(); cur.pop(); used[i] = false; } }; yield* go(); }
  function* product(ls) { const cur = []; const go = function* (i) { if (i === ls.length) { yield tuple(cur.slice()); return; } for (const v of ls[i]) { cur.push(v); yield* go(i + 1); cur.pop(); } }; yield* go(0); }
  fn(m, { count: (a, k) => { let i = arg(a, k, 0, "start", 0); const s = arg(a, k, 1, "step", 1); return lazyIter(() => { const r = i; i = $.add(i, s); return r; }); }, cycle: ([l]) => { const d = list(l).slice(); let i = 0; return lazyIter(() => (d.length ? d[i++ % d.length] : END)); }, repeat: ([v, ...a], k) => { let n = arg(a, k, 0, "times", Infinity); return lazyIter(() => (n-- > 0 ? v : END)); }, islice: ([l, ...a]) => { const it = iter(l), s = a.length === 1 ? 0 : a[0] === null ? 0 : index(a[0]), e = a.length === 1 ? a[0] : a[1], st = a.length > 2 && a[2] !== null ? index(a[2]) : 1; let i = 0, n = s; const lim = e === null ? Infinity : index(e); return lazyIter(() => { if (n >= lim) return END; for (;;) { const v = it.next(); if (v === END) return END; if (i++ === n) { n += st; return v; } } }); }, product: (a, k) => { let l = a.map((x) => list(x).slice()); const r = k ? index(k.get("repeat")) : 1; let o = []; for (let i = 0; i < r; i++) o = o.concat(l); return each(product(o)); }, permutations: ([l, r]) => { const p = list(l).slice(); return each(perms(p, r === undefined || r === null ? p.length : index(r))); }, combinations: ([l, r]) => each(combos(list(l).slice(), index(r), false)), combinations_with_replacement: ([l, r]) => each(combos(list(l).slice(), index(r), true)), starmap: ([f, l]) => { const it = iter(l); return lazyIter(() => { const v = it.next(); return v === END ? END : call(f, list(v)); }); }, takewhile: ([f, l]) => { const it = iter(l); let d = false; return lazyIter(() => { if (d) return END; const v = it.next(); if (v === END || !truth(call(f, [v]))) { d = true; return END; } return v; }); }, dropwhile: ([f, l]) => { const it = iter(l); let d = true; return lazyIter(() => { for (;;) { const v = it.next(); if (v === END) return END; if (d && truth(call(f, [v]))) continue; d = false; return v; } }); }, filterfalse: ([f, l]) => { const it = iter(l); return lazyIter(() => { for (let v; (v = it.next()) !== END;) if (!truth(f === null ? v : call(f, [v]))) return v; return END; }); }, zip_longest: (a, k) => { const its = a.map(iter), f = k && k.has("fillvalue") ? k.get("fillvalue") : null; return lazyIter(() => { let any = false; const r = its.map((it) => { const v = it.next(); if (v === END) return f; any = true; return v; }); return any ? tuple(r) : END; }); }, accumulate: ([l, ...a], k) => { const it = iter(l), f = arg(a, k, 0, "func", null); let c = k && k.has("initial") ? k.get("initial") : undefined, first = c !== undefined && c !== null; if (c === null) c = undefined; return lazyIter(() => { if (first) { first = false; return c; } const v = it.next(); if (v === END) return END; c = c === undefined ? v : f === null ? $.add(c, v) : call(f, [c, v]); return c; }); }, pairwise: ([l]) => { const it = iter(l); let p = it.next(); return lazyIter(() => { if (p === END) return END; const v = it.next(); if (v === END) return END; const r = tuple([p, v]); p = v; return r; }); }, compress: ([l, s]) => { const d = list(s); return fromArray(list(l).filter((_, i) => i < d.length && truth(d[i]))); }, tee: ([l, n]) => { const it = iter(l), buf = []; const mk = () => { let i = 0; return lazyIter(() => { if (i < buf.length) return buf[i++]; const v = it.next(); if (v === END) return END; buf.push(v); i++; return v; }); }; return tuple(new Array(n === undefined ? 2 : index(n)).fill(0).map(mk)); }, groupby: ([l, ...a], k) => { const it = iter(l), f = arg(a, k, 0, "key", null); let v = it.next(), key = null; if (v !== END) key = f ? call(f, [v]) : v; let cur = null; return lazyIter(() => { if (cur) while (cur() !== END) { /* skip the rest of the group */ } if (v === END) return END; const g = key; cur = () => { if (v === END || !eqv(key, g)) return END; const r = v; v = it.next(); if (v !== END) key = f ? call(f, [v]) : v; return r; }; return tuple([g, lazyIter(cur)]); }); }, batched: ([l, n]) => { const it = iter(l); return lazyIter(() => { const r = []; while (r.length < n) { const v = it.next(); if (v === END) break; r.push(v); } return r.length ? tuple(r) : END; }); } });
});
mod("json", (m) => {
  type("JSONDecodeError", T.ValueError); T.JSONDecodeError.kind = "exc"; m.JSONDecodeError = T.JSONDecodeError; type("JSONEncoder"); m.JSONEncoder = T.JSONEncoder;
  const q = (s, asc) => { let r = '"'; for (let i = 0; i < s.length; i++) { const c = s[i], n = s.charCodeAt(i); r += c === '"' ? '\\"' : c === "\\" ? "\\\\" : c === "\n" ? "\\n" : c === "\r" ? "\\r" : c === "\t" ? "\\t" : c === "\b" ? "\\b" : c === "\f" ? "\\f" : n < 32 || (asc && n > 126) ? "\\u" + n.toString(16).padStart(4, "0") : c; } return r + '"'; };
  const num = (v) => (v !== v ? "NaN" : v === Infinity ? "Infinity" : v === -Infinity ? "-Infinity" : floatText(v));
  const dumps = (o, k) => { const op = (n, d) => (k && k.has(n) && k.get(n) !== null ? k.get(n) : d), asc = truth(op("ensure_ascii", true)), ind = op("indent", null), sp = op("separators", null), sort = truth(op("sort_keys", false)), cls = op("cls", null), def = op("default", cls ? bi("default", ([v]) => callm(call(cls, []), "default", [v])) : null), skip = truth(op("skipkeys", false)), [a, b] = sp ? list(sp) : [ind === null ? ", " : ",", ": "], pad_ = ind === null ? "" : typeof ind === "string" ? ind : " ".repeat(index(ind)), open = [];
    const key = (x) => { const v = raw(x); if (typeof v === "string") return v; if (v === null) return "null"; if (typeof v === "boolean") return v ? "true" : "false"; if (isInt(v)) return String(v); if (v instanceof PyFloat) return num(v.v); if (skip) return undefined; return fail("TypeError", `keys must be str, int, float, bool or None, not ${typeOf(x).name}`); };
    const go = (x, d) => { const v = raw(x); if (typeof v === "string") return q(v, asc); if (v === null) return "null"; if (v === true) return "true"; if (v === false) return "false"; if (isInt(v)) return String(v); if (v instanceof PyFloat) return num(v.v); const nl = ind === null ? "" : "\n" + pad_.repeat(d + 1), end = ind === null ? "" : "\n" + pad_.repeat(d); if (open.indexOf(v) >= 0) fail("ValueError", "Circular reference detected"); open.push(v); let r; if (Array.isArray(v) || v instanceof PyTuple) { const l = list(v); r = l.length ? "[" + nl + l.map((y) => go(y, d + 1)).join(a + nl) + end + "]" : "[]"; } else if (v instanceof PyDict) { let l = pairs(v); if (sort) l = sortList(l.map((e) => tuple(e)), new Map([["key", bi("", ([t]) => t.a[0])]])).map((t) => t.a); const w = l.map(([p, y]) => { const s = key(p); return s === undefined ? undefined : q(s, asc) + b + go(y, d + 1); }).filter((s) => s !== undefined); r = w.length ? "{" + nl + w.join(a + nl) + end + "}" : "{}"; } else if (def) r = go(call(def, [x]), d); else fail("TypeError", `Object of type ${typeOf(x).name} is not JSON serializable`); open.pop(); return r; };
    return go(o, 0); };
  const loads = (s, k) => { if (s instanceof PyBytes) s = decode(s.a, "utf-8", "strict"); s = raw(s); if (typeof s !== "string") fail("TypeError", `the JSON object must be str, bytes or bytearray, not ${typeOf(s).name}`); let i = 0; const hook = k && k.get("object_hook"), ph = k && k.get("object_pairs_hook"); const bad = (t, p) => { const b = s.slice(0, p), l = b.split("\n").length, c = p - b.lastIndexOf("\n"), e = $.make("JSONDecodeError", `${t}: line ${l} column ${c} (char ${p})`); e.d.msg = t; e.d.pos = p; e.d.doc = s; e.d.lineno = l; e.d.colno = c; throw e; }; const ws = () => { while (i < s.length && " \t\n\r".indexOf(s[i]) >= 0) i++; };
    const text_ = () => { const b = i++; let r = ""; for (;;) { if (i >= s.length) bad("Unterminated string starting at", b); const c = s[i++]; if (c === '"') return r; if (c < " ") bad("Invalid control character at", i - 1); if (c !== "\\") { r += c; continue; } const e = s[i++], x = { '"': '"', "\\": "\\", "/": "/", b: "\b", f: "\f", n: "\n", r: "\r", t: "\t" }[e]; if (x) r += x; else if (e === "u" && /^[0-9a-fA-F]{4}$/.test(s.slice(i, i + 4))) { r += String.fromCharCode(parseInt(s.slice(i, i + 4), 16)); i += 4; } else bad(e === "u" ? "Invalid \\uXXXX escape" : "Invalid \\escape", i - (e === "u" ? 1 : 2)); } };
    const val = () => { ws(); const c = s[i]; if (c === '"') return text_(); if (c === "{") { const r = [], b = i; i++; ws(); if (s[i] === "}") i++; else for (;;) { ws(); if (s[i] !== '"') bad(r.length ? "Expecting property name enclosed in double quotes" : "Expecting property name enclosed in double quotes", i); const n = text_(); ws(); if (s[i] !== ":") bad("Expecting ':' delimiter", i); i++; r.push([n, val()]); ws(); if (s[i] === ",") { i++; continue; } if (s[i] === "}") { i++; break; } bad("Expecting ',' delimiter", i); } if (b < 0) return null; if (ph) return call(ph, [r.map((e) => tuple(e))]); const d = dict(r); return hook ? call(hook, [d]) : d; } if (c === "[") { const r = []; i++; ws(); if (s[i] === "]") { i++; return r; } for (;;) { r.push(val()); ws(); if (s[i] === ",") { i++; continue; } if (s[i] === "]") { i++; return r; } bad("Expecting ',' delimiter", i); } } const w = [["true", true], ["false", false], ["null", null], ["NaN", float(NaN)], ["Infinity", float(Infinity)], ["-Infinity", float(-Infinity)]].find((x) => s.startsWith(x[0], i)); if (w) { i += w[0].length; return w[1]; } const m2 = /^-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?/.exec(s.slice(i, i + 400)); if (!m2) bad("Expecting value", i); i += m2[0].length; return m2[2] || m2[3] ? float(Number(m2[0])) : norm(BigInt(m2[0])); };
    const r = val(); ws(); if (i < s.length) bad("Extra data", i); return r; };
  fn(m, { dumps: ([o], k) => dumps(o, k), dump: ([o, f], k) => { callm(f, "write", [dumps(o, k)]); return null; }, loads: ([s], k) => loads(s, k), load: ([f], k) => loads(callm(f, "read", []), k) }); method("JSONEncoder", { default: ([, o]) => fail("TypeError", `Object of type ${typeOf(o).name} is not JSON serializable`), encode: ([e, o]) => dumps(o, new Map([["default", bi("default", ([v]) => callm(e, "default", [v]))]])) });
  sub(m, "decoder", (s) => { s.JSONDecodeError = T.JSONDecodeError; });
});
mod("re", (m) => {
  type("Pattern"); type("Match"); type("error", T.Exception); T.error.kind = "exc"; m.error = m.PatternError = T.error; m.Pattern = T.Pattern; m.Match = T.Match; type("RegexFlag", T.int); const F = { I: 2, IGNORECASE: 2, M: 8, MULTILINE: 8, S: 16, DOTALL: 16, X: 64, VERBOSE: 64, A: 256, ASCII: 256, U: 32, UNICODE: 32, L: 4 }; for (const n in F) m[n] = F[n];
  const store = new Map();
  const comp = (p, flags) => { if (p instanceof PyObj && p.c === T.Pattern) return p; flags = flags === undefined ? 0 : index(flags); const bytes = p instanceof PyBytes, src = bytes ? latin(p) : raw(p); if (typeof src !== "string") fail("TypeError", "first argument must be string or compiled pattern"); const id = flags + (bytes ? "b" : "s") + src; if (store.has(id)) return store.get(id); let s = src, names_ = [], r = "", i = 0, cls = false, groups = 0; const lead = /^\(\?([aiLmsux]+)\)/.exec(s); if (lead) { for (const c of lead[1]) flags |= F[c.toUpperCase()] || 0; s = s.slice(lead[0].length); } const x = flags & 64;
    while (i < s.length) { const c = s[i]; if (c === "\\") { const n = s[i + 1]; if (n === undefined) fail("error", `bad escape (end of pattern) at position ${i}`); if (!cls && n === "A") r += "^(?<![^])".slice(0, 0) + "(?<![^])"; else if (!cls && n === "Z") r += "(?![^])"; else if (n === "a") r += "\\x07"; else if (n === "U") { r += String.fromCodePoint(parseInt(s.slice(i + 2, i + 10), 16)); i += 10; continue; } else if (!cls && n === "s") r += "[\\s\\x1c-\\x1f\\x85]"; else if ("\"'<>/ #-%&,:;=@_`~!\n".indexOf(n) >= 0) r += n === "/" || (cls && n === "-") ? "\\" + n : n; else r += "\\" + n; i += 2; continue; }
      if (cls) { if (c === "]") cls = false; r += c === "[" ? "\\[" : c; i++; continue; } if (c === "[") { cls = true; r += c; i++; if (s[i] === "^") { r += "^"; i++; } if (s[i] === "]") { r += "\\]"; i++; } continue; }
      if (x && /\s/.test(c)) { i++; continue; } if (x && c === "#") { while (i < s.length && s[i] !== "\n") i++; continue; }
      if (c === "(") { if (s[i + 1] === "?") { let q = /^\(\?P<(\w+)>/.exec(s.slice(i, i + 200)); if (q) { groups++; names_.push([q[1], groups]); r += "("; i += q[0].length; continue; } q = /^\(\?P=(\w+)\)/.exec(s.slice(i, i + 200)); if (q) { r += "(?:\\" + names_.find((z) => z[0] === q[1])[1] + ")"; i += q[0].length; continue; } if (s[i + 2] === "#") { i = s.indexOf(")", i) + 1; continue; } if (/^\(\?[aiLmsux-]+[:)]|^\(\?\(|^\(\?>/.test(s.slice(i, i + 20))) trap("a regular expression with inline flags, conditions or atomic groups"); } else groups++; } if (c === "$" && !(flags & 8)) { r += "(?=\\n?(?![^]))"; i++; continue; } if (/[*+?}]/.test(c) && s[i + 1] === "+") trap("a possessive quantifier"); if (c === "{" && !/^\{\d*(,\d*)?\}/.test(s.slice(i, i + 24))) { r += "\\{"; i++; continue; } if (c === "{" && s[i + 1] === ",") { r += "{0,"; i += 2; continue; } if (c === "}" && !/\{\d+(,\d*)?$/.test(r)) { r += "\\}"; i++; continue; } r += c; i++; }
    const o = new PyObj(T.Pattern); let f = "g" + (flags & 2 ? "i" : "") + (flags & 8 ? "m" : "") + (flags & 16 ? "s" : ""); try { o.re = new RegExp(r, f); o.src = r; o.f = f; } catch (e) { fail("error", String(e.message)); } o.full = null; o.bytes = bytes; o.names = names_; o.groups = groups; o.d.pattern = p; o.d.flags = flags | (bytes ? 0 : 32); o.d.groups = groups; o.d.groupindex = dict(names_); store.set(id, o); return o; };
  const at_ = (p, s, i, how) => { let re = p.re; if (how === "full") re = p.full || (p.full = new RegExp("(?:" + p.src + ")(?![^])", p.f)); re.lastIndex = i; let q = re.exec(s); if (q && how && q.index !== i) { const st = how === "full" ? p.stf || (p.stf = new RegExp("(?:" + p.src + ")(?![^])", p.f + "y")) : p.st || (p.st = new RegExp(p.src, p.f + "y")); st.lastIndex = i; q = st.exec(s); } return q; };
  const mk = (p, q, s, src) => { const o = new PyObj(T.Match); o.q = q; o.p = p; o.s = s; o.d.string = src; o.d.re = p; o.d.pos = 0; o.d.endpos = s.length; return o; }; const subj = (p, s) => { if (s instanceof PyBytes) return latin(s); s = raw(s); if (typeof s !== "string") fail("TypeError", `expected string or bytes-like object, got '${typeOf(s).name}'`); return s; };
  const back = (p, v) => (v === undefined ? null : p.bytes ? unlatin(v) : v); const gi = (o, n) => { if (typeof n === "string") { const z = o.p.names.find((y) => y[0] === n); if (!z) fail("IndexError", "no such group"); return z[1]; } n = index(n); if (n < 0 || n > o.p.groups) fail("IndexError", "no such group"); return n; };
  const span = (o, n) => { n = gi(o, n === undefined ? 0 : n); if (n === 0) return [o.q.index, o.q.index + o.q[0].length]; if (o.q[n] === undefined) return [-1, -1]; if (!o.ix) { try { const re = new RegExp(o.p.src, o.p.f + "d"); re.lastIndex = o.q.index; const z = re.exec(o.s); o.ix = z && z.indices; } catch (e) { o.ix = null; } if (!o.ix) trap("the position of a group in a match"); } return o.ix[n]; };
  method("Match", { group: ([o, ...a]) => (a.length === 0 ? back(o.p, o.q[0]) : a.length === 1 ? back(o.p, o.q[gi(o, a[0])]) : tuple(a.map((n) => back(o.p, o.q[gi(o, n)])))), groups: ([o, d]) => { const r = []; for (let i = 1; i <= o.p.groups; i++) r.push(o.q[i] === undefined ? (d === undefined ? null : d) : back(o.p, o.q[i])); return tuple(r); }, groupdict: ([o, d]) => dict(o.p.names.map(([n, i]) => [n, o.q[i] === undefined ? (d === undefined ? null : d) : back(o.p, o.q[i])])), start: ([o, n]) => span(o, n)[0], end: ([o, n]) => span(o, n)[1], span: ([o, n]) => tuple(span(o, n).slice()), expand: ([o, t]) => expand(o, t), __repr__: ([o]) => `<re.Match object; span=(${o.q.index}, ${o.q.index + o.q[0].length}), match=${repr(back(o.p, o.q[0]))}>` }); T.Match.d.__getitem__ = $.def("__getitem__", { p: ["o", "n"] }, (o, n) => back(o.p, o.q[gi(o, n)]), null); T.Match.d.lastindex = new PyProp(bi("lastindex", ([o]) => { for (let i = o.p.groups; i > 0; i--) if (o.q[i] !== undefined) return i; return null; })); T.Match.d.lastgroup = new PyProp(bi("lastgroup", ([o]) => { for (let i = o.p.groups; i > 0; i--) if (o.q[i] !== undefined) { const z = o.p.names.find((y) => y[1] === i); return z ? z[0] : null; } return null; }));
  const expand = (o, t) => (t instanceof PyBytes ? latin(t) : raw(t)).replace(/\\(?:g<(\w+)>|(\d{1,2})|([nrt\\]))/g, (_, n, d, e) => (e ? { n: "\n", r: "\r", t: "\t", "\\": "\\" }[e] : o.q[gi(o, n !== undefined ? (/^\d+$/.test(n) ? Number(n) : n) : Number(d))] || ""));
  function* all(p, s, from) { let i = from || 0; while (i <= s.length) { const q = at_(p, s, i); if (!q) return; yield q; i = q.index + q[0].length; if (!q[0].length) i++; } }
  const P = { search: (p, [s, a]) => { const t = subj(p, s), q = at_(p, t, a ? index(a) : 0); return q ? mk(p, q, t, s) : null; }, match: (p, [s, a]) => { const t = subj(p, s), q = at_(p, t, a ? index(a) : 0, "start"); return q ? mk(p, q, t, s) : null; }, fullmatch: (p, [s]) => { const t = subj(p, s), q = at_(p, t, 0, "full"); return q ? mk(p, q, t, s) : null; }, findall: (p, [s]) => { const t = subj(p, s), r = []; for (const q of all(p, t)) r.push(p.groups === 0 ? back(p, q[0]) : p.groups === 1 ? back(p, q[1] || "") : tuple(q.slice(1, p.groups + 1).map((x) => back(p, x || "")))); return r; }, finditer: (p, [s]) => { const t = subj(p, s), g = all(p, t); return lazyIter(() => { const r = g.next(); return r.done ? END : mk(p, r.value, t, s); }); }, split: (p, [s, ...a], k) => { const t = subj(p, s), max = index(arg(a, k, 0, "maxsplit", 0)), r = []; let i = 0, n = 0; for (const q of all(p, t)) { if (max && n >= max) break; r.push(back(p, t.slice(i, q.index))); for (let j = 1; j <= p.groups; j++) r.push(back(p, q[j])); i = q.index + q[0].length; n++; } r.push(back(p, t.slice(i))); return r; }, subn: (p, [f, s, ...a], k) => { const t = subj(p, s), max = index(arg(a, k, 0, "count", 0)); let i = 0, n = 0, r = ""; for (const q of all(p, t)) { if (max && n >= max) break; const o = mk(p, q, t, s); r += t.slice(i, q.index); const v = typeof raw(f) === "string" || f instanceof PyBytes ? expand(o, f) : call(f, [o]); r += v instanceof PyBytes ? latin(v) : raw(v); i = q.index + q[0].length; n++; } return tuple([back(p, r + t.slice(i)), n]); } }; P.sub = (p, a, k) => P.subn(p, a, k).a[0];
  const cnt = { search: 1, match: 1, fullmatch: 1, findall: 1, finditer: 1, split: 2, sub: 3, subn: 3 }; for (const n in P) { T.Pattern.d[n] = bi(n, ([p, ...a], k) => P[n](p, a, k)); m[n] = bi(n, ([p, ...a], k) => { const f = k && k.has("flags") ? k.get("flags") : a[cnt[n]]; return P[n](comp(p, f), a.slice(0, cnt[n]), k); }); } T.Pattern.d.__repr__ = bi("__repr__", ([p]) => `re.compile(${repr(p.d.pattern)})`);
  fn(m, { compile: ([p, ...a], k) => comp(p, arg(a, k, 0, "flags")), escape: ([s]) => raw(s).replace(/[\s()[\]{}?*+\-|^$\\.&~#]/g, "\\$&"), purge: () => null });
});
mod("os", (m) => {
  const P = require("path"), fs = require("fs"); m.sep = P.sep; m.register_at_fork = bi("register_at_fork", () => null); m.linesep = process.platform === "win32" ? "\r\n" : "\n"; m.name = process.platform === "win32" ? "nt" : "posix"; m.pathsep = P.delimiter; m.curdir = "."; m.pardir = ".."; m.extsep = "."; m.altsep = process.platform === "win32" ? "/" : null; m.error = T.OSError; m.F_OK = 0; m.R_OK = 4; m.W_OK = 2; m.X_OK = 1; m.devnull = process.platform === "win32" ? "nul" : "/dev/null"; const win = process.platform === "win32"; m.environ = dict(Object.keys(process.env).map((k) => [win ? k.toUpperCase() : k, process.env[k]]));
  const env = (n) => { const v = dictGet(m.environ, win ? n.toUpperCase() : n); return v; }; const fp = (p) => str(p);
  fn(m, { getcwd: () => process.cwd(), getenv: ([n, d]) => { const v = env(n); return v === undefined ? (d === undefined ? null : d) : v; }, fspath: ([p]) => (typeof p === "string" ? p : callm(p, "__fspath__", [])), getpid: () => process.pid || trap("the process id"), cpu_count: () => trap("the number of processors") });
  sub(m, "path", (s) => { fn(s, { join: (a) => { let r = fp(a[0]); for (const x of a.slice(1)) { const y = fp(x); if (P.isAbsolute(y)) r = y; else r += (r && !/[\\/]$/.test(r) ? P.sep : "") + y; } return r; }, exists: ([p]) => fs.existsSync(fp(p)), basename: ([p]) => fp(p).split(win ? /[\\/]/ : "/").pop(), dirname: ([p]) => { const t = fp(p), i = win ? Math.max(t.lastIndexOf("/"), t.lastIndexOf("\\")) : t.lastIndexOf("/"); return i < 0 ? "" : t.slice(0, i) || t.slice(0, 1); }, splitext: ([p]) => { const t = fp(p), q = /^(.*[\\/])?(\.*[^\\/]*?)(\.[^.\\/]*)?$/.exec(t), e = q[2] ? q[3] || "" : ""; return tuple([e ? t.slice(0, t.length - e.length) : t, e]); }, split: ([p]) => tuple([s.dirname([p]), s.basename([p])]), abspath: ([p]) => P.resolve(fp(p)), normpath: ([p]) => { const t = P.normalize(fp(p)); return t.length > 1 ? t.replace(/[\\/]$/, "") : t; }, isabs: ([p]) => P.isAbsolute(fp(p)), relpath: ([p, b]) => P.relative(b === undefined ? process.cwd() : fp(b), fp(p)) || "." }); s.sep = P.sep; s.pardir = ".."; s.curdir = "."; s.pathsep = P.delimiter; });
});
mod("time", (m) => { fn(m, { time: () => float(Date.now() / 1000), perf_counter: () => float(performance.now() / 1000), monotonic: () => float(performance.now() / 1000), process_time: () => float(performance.now() / 1000), time_ns: () => norm(BigInt(Date.now()) * 1000000n), perf_counter_ns: () => norm(BigInt(Math.round(performance.now() * 1e6))), sleep: ([s]) => { if ($.threadMain && !$.threadMain()) trap("a thread that sleeps while others run"); pause(need(s) * 1000); return null; } }); });
mod("string", (m) => { m.ascii_lowercase = "abcdefghijklmnopqrstuvwxyz"; m.ascii_uppercase = m.ascii_lowercase.toUpperCase(); m.ascii_letters = m.ascii_lowercase + m.ascii_uppercase; m.digits = "0123456789"; m.hexdigits = "0123456789abcdefABCDEF"; m.octdigits = "01234567"; m.punctuation = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"; m.whitespace = " \t\n\r\x0b\x0c"; m.printable = m.digits + m.ascii_letters + m.punctuation + m.whitespace; m.Template = klass("string", "Template", { __init__: ([o, t]) => { o.d.template = t; return null; }, substitute: ([o, ...a], k) => fill_(o, a[0], k, false), safe_substitute: ([o, ...a], k) => fill_(o, a[0], k, true), get_identifiers: ([o]) => { const r = []; for (const q of o.d.template.matchAll(/\$(?:\$|([_a-z][_a-z0-9]*)|\{([_a-z][_a-z0-9]*)\})/gi)) { const n = q[1] || q[2]; if (n && r.indexOf(n) < 0) r.push(n); } return r; } }); m.Template.d.delimiter = "$"; const fill_ = (o, d, k, safe) => { const t = o.d.template; return t.replace(/\$(?:(\$)|([_a-z][_a-z0-9]*)|\{([_a-z][_a-z0-9]*)\}|)/gi, (all, esc, a, b, at) => { const n = a || b; if (esc) return "$"; if (n) { if (k && k.has(n)) return str(k.get(n)); if (d !== undefined && (!safe || $.in_(n, d))) return str(item(d, n)); if (safe) return all; throw call(T.KeyError, [n]); } if (safe) return all; const l = t.slice(0, at).split("\n"); return fail("ValueError", `Invalid placeholder in string: line ${l.length}, col ${l[l.length - 1].length + 1}`); }); };
  m.capwords = bi("capwords", ([s, p]) => split(s, p).map((w) => T.str.d.capitalize([w])).join(p === undefined || p === null ? " " : p)); });
mod("copy", (m) => {
  const shallow = (o) => { if (o instanceof PyObj) { const f = lookup(o.c, "__copy__"); if (f) return call(f, [o]); if (o.c.flags.enum) return o; const r = new PyObj(o.c); for (const k in o) if (k !== "d" && k !== "id") r[k] = Array.isArray(o[k]) ? o[k].slice() : o[k]; Object.assign(r.d, o.d); return r; } if (Array.isArray(o)) { const r = o.slice(); if (o.$c) r.$c = o.$c; return r; } if (o instanceof PyDict) return T.dict.d.copy([o]); if (o instanceof PySet) return T.set.d.copy([o]); return o; };
  const deep = (o, memo) => { if (o === null || typeof o !== "object" || o instanceof PyFloat || o instanceof PyType || o.$mod) return o; if (memo.has(o)) return memo.get(o); let r; if (Array.isArray(o)) { r = []; if (o.$c) r.$c = o.$c; memo.set(o, r); for (const v of o) r.push(deep(v, memo)); return r; } if (o instanceof PyDict) { r = new PyDict(o.c); memo.set(o, r); if (o.d) r.d = Object.assign(nul(), o.d); for (const [k, v] of o.m.values()) dictSet(r, deep(k, memo), deep(v, memo)); return r; } if (o instanceof PyTuple) return new PyTuple(o.a.map((v) => deep(v, memo)), o.c); if (o instanceof PySet) { r = new PySet(o.c); for (const v of o.m.values()) setAdd(r, deep(v, memo)); return r; } if (o instanceof PyObj) { const f = lookup(o.c, "__deepcopy__"); if (f) return call(f, [o, new PyDict()]); if (o.c.flags.enum || T[o.c.name] === o.c && !o.q) return o; r = new PyObj(o.c); memo.set(o, r); r.v = o.v; if (o.q && Array.isArray(o.q)) { r.q = o.q.map((v) => deep(v, memo)); r.max = o.max; } for (const n in o.d) r.d[n] = deep(o.d[n], memo); return r; } return o; };
  fn(m, { copy: ([o]) => shallow(o), deepcopy: ([o]) => deep(o, new Map()), replace: ([o], k) => call(std("dataclasses").replace, [o], k) });
});
mod("io", (m) => { m.StringIO = T.StringIO; m.BytesIO = T.BytesIO; m.TextIOWrapper = T.TextIOWrapper; m.open = $.b.open; m.SEEK_SET = 0; m.SEEK_CUR = 1; m.SEEK_END = 2; });
mod("abc", (m) => { m.ABC = T.ABC; m.ABCMeta = T.ABCMeta; const mark = ([f]) => { const g = f instanceof PyWrap ? f.f : f instanceof PyProp ? f.g : f; if (typeof g === "function") g.$abstract = true; return f; }; fn(m, { abstractmethod: mark, abstractproperty: ([f]) => { mark([f]); return new PyProp(f, null, null); }, abstractclassmethod: ([f]) => { mark([f]); return new PyWrap("classmethod", f); }, abstractstaticmethod: ([f]) => { mark([f]); return new PyWrap("staticmethod", f); } }); });
const trapless = (c) => { const M = std("sys").modules, g = modules[get(c, "__module__")], mem = get(c, "__members__"); void M; for (const [n, v] of pairs(mem)) if (g) g[n] = v; const nm = (o) => `${String(get(c, "__module__")).split(".").pop()}.${str(get(o, "name"))}`; c.d.__repr__ = bi("__repr__", ([o]) => nm(o)); };
mod("enum", (m) => { m.global_enum = bi("global_enum", ([c]) => { trapless(c); return c; }); for (const n of ["Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "auto"]) m[n] = T[n]; m.EnumMeta = m.EnumType = T.EnumType; fn(m, { unique: ([c]) => { if (c.flags.aliases && c.flags.aliases.length) fail("ValueError", `duplicate values found in ${repr(c)}: ${c.flags.aliases.map(([n, x]) => n + " -> " + x.d._name_).join(", ")}`); return c; }, member: ([v]) => v, nonmember: ([v]) => v }); });
mod("contextlib", (m) => {
  const cm = new PyType("_GeneratorContextManager", [T.object], nul()), d = { __enter__: ([o]) => { const v = o.g.next(); return v === END ? fail("RuntimeError", "generator didn't yield") : v; }, __exit__: ([o, t, e]) => { if (t === null || t === undefined) { if (o.g.next() !== END) fail("RuntimeError", "generator didn't stop"); return false; } try { if (o.g.step("throw", e) !== END) fail("RuntimeError", "generator didn't stop after throw()"); return true; } catch (x) { if (x === e) return false; throw x; } }, __call__: ([o, f]) => $.def("inner", { p: [], v: true, kw: true }, (a, k) => { const c = o.again(); d.__enter__([c]); let r; try { r = call(f, a.a, new Map(pairs(k))); } catch (e) { if (d.__exit__([c, e.c, e]) === true) return null; throw e; } d.__exit__([c, null, null]); return r; }, null) }; for (const n in d) cm.d[n] = bi(n, d[n]);
  const am = new PyType("_AsyncGeneratorContextManager", [T.object], nul()); am.d.__aenter__ = bi("__aenter__", ([o]) => coro((function* () { const v = yield* pull(o.g, "next", null); if (v === END) fail("RuntimeError", "generator didn't yield"); return v; })())); am.d.__aexit__ = bi("__aexit__", ([o, t, e]) => coro((function* () { if (t === null) { yield* pull(o.g, "next", null); return false; } try { yield* pull(o.g, "throw", e); return true; } catch (x) { if (x === e) return false; throw x; } })()));
  const mk = (f, a, k, t) => { const o = new PyObj(t); o.g = call(f, a, k); o.again = () => mk(f, a, k, t); return o; }, deco = (t) => ([f]) => $.def(get0(f, "__name__") || "f", { p: [], v: true, kw: true }, (a, k) => mk(f, a.a, k.m.size ? new Map(pairs(k)) : null, t), f.$m || null);
  fn(m, { contextmanager: deco(cm), asynccontextmanager: deco(am) }); const simple = (n, o) => { const t = type(n); for (const x in o) t.d[x] = bi(x, o[x]); m[n] = t; };
  simple("suppress", { __new__: ([t, ...a]) => { const o = new PyObj(t); o.a = tuple(a); return o; }, __init__: () => null, __enter__: () => null, __exit__: ([o, , e]) => (e === null || e === undefined ? false : $.matches(e, o.a)) }); simple("nullcontext", { __init__: ([o, v]) => { o.val = v === undefined ? null : v; return null; }, __enter__: ([o]) => o.val, __exit__: () => null }); simple("closing", { __init__: ([o, v]) => { o.val = v; return null; }, __enter__: ([o]) => o.val, __exit__: ([o]) => { callm(o.val, "close", []); return null; } }); simple("redirect_stdout", { __init__: ([o, v]) => { o.to = v; return null; }, __enter__: ([o]) => { o.old = std("sys").stdout; std("sys").stdout = o.to; return o.to; }, __exit__: ([o]) => { std("sys").stdout = o.old; return null; } }); m.AbstractContextManager = m.AbstractAsyncContextManager = T.object;
});
mod("dataclasses", (m) => {
  const MISSING = singleton("object", "<dataclasses._MISSING_TYPE object>"); m.MISSING = MISSING; const KW = singleton("object", "KW_ONLY"); m.KW_ONLY = KW; const Fld = type("Field"); m.Field = Fld;
  const field = (k) => { const o = new PyObj(Fld), g = (n, d) => (k && k.has(n) ? k.get(n) : d); Object.assign(o.d, { default: g("default", MISSING), default_factory: g("default_factory", MISSING), init: g("init", true), repr: g("repr", true), compare: g("compare", true), hash: g("hash", null), kw_only: g("kw_only", MISSING), metadata: g("metadata", new PyDict()), name: null, type: null }); return o; };
  const fieldsOf = (c) => { const f = c instanceof PyType ? lookup(c, "__dataclass_fields__") : c === null ? undefined : lookup(typeOf(c), "__dataclass_fields__"); if (f === undefined) fail("TypeError", "must be called with a dataclass type or instance"); return pairs(f).map((e) => e[1]).filter((f2) => !f2.pseudo); };
  const make = (c, k) => { const op = (n, d) => (k && k.has(n) ? truth(k.get(n)) : d), all = new Map(); for (const b of c.mro.slice(1).reverse()) if (b.d.__dataclass_fields__) for (const [n, f] of pairs(b.d.__dataclass_fields__)) all.set(n, f); let kwo = op("kw_only", false); const notes = c.d.__annotations__;
    if (notes) for (const [n, , src] of notes.lazy || []) { const ty = dictGet(notes, n); if (/^(typing\.)?ClassVar\b/.test(src)) continue; if (/(^|\.)KW_ONLY$/.test(src)) { kwo = true; continue; } let f = c.d[n]; if (!(f instanceof PyObj && f.c === Fld)) { const v = f; f = field(null); if (v !== undefined) f.d.default = v; if (Array.isArray(v) || v instanceof PyDict || v instanceof PySet) fail("ValueError", `mutable default ${repr(typeOf(v))} for field ${n} is not allowed: use default_factory`); } f.d.name = n; f.d.type = ty === undefined ? src : ty; if (f.d.kw_only === MISSING) f.d.kw_only = kwo; f.pseudo = /^(dataclasses\.)?InitVar\b/.test(src); if (f.d.default !== MISSING) c.d[n] = f.d.default; else delete c.d[n]; all.delete(n) && 0; all.set(n, f); }
    { const order_ = new Map(); for (const b of c.mro.slice(1).reverse()) if (b.d.__dataclass_fields__) for (const [n] of pairs(b.d.__dataclass_fields__)) if (all.has(n)) order_.set(n, all.get(n)); for (const [n, f] of all) order_.set(n, f); c.d.__dataclass_fields__ = dict(Array.from(order_)); }
    const fl = pairs(c.d.__dataclass_fields__).map((e) => e[1]), real = fl.filter((f) => !f.pseudo), frozen = op("frozen", false), pos = fl.filter((f) => truth(f.d.init) && !truth(f.d.kw_only)), only = fl.filter((f) => truth(f.d.init) && truth(f.d.kw_only)), put = (o, n, v) => { if (frozen) own(o)[n] = v; else $.set(o, n, v); };
    const def = pos.filter((f) => f.d.default !== MISSING || f.d.default_factory !== MISSING); { let seen = false; for (const f of pos) { if (f.d.default !== MISSING || f.d.default_factory !== MISSING) seen = true; else if (seen) fail("TypeError", `non-default argument '${f.d.name}' follows default argument`); } }
    const dv = (f) => (f.d.default !== MISSING ? f.d.default : f.d.default_factory !== MISSING ? f : undefined);
    if (op("init", true) && c.d.__init__ === undefined) c.d.__init__ = $.def("__init__", { p: ["self", ...pos.map((f) => f.d.name)], d: def.map(dv), k: only.map((f) => f.d.name), kd: only.map(dv) }, (self, ...a) => { const extra = []; [...pos, ...only].forEach((f, i) => { let v = a[i]; if (v === f) v = call(f.d.default_factory, []); if (f.pseudo) extra.push(v); else put(self, f.d.name, v); }); for (const f of real) if (!truth(f.d.init) && f.d.default_factory !== MISSING) put(self, f.d.name, call(f.d.default_factory, [])); const p = lookup(typeOf(self), "__post_init__"); if (p) call(p, [self, ...extra]); return null; }, null, c.name + ".__init__");
    const cmp = real.filter((f) => truth(f.d.compare)), key = (o) => tuple(cmp.map((f) => $.get(o, f.d.name))), two = (n, f) => { c.d[n] = $.def(n, { p: ["self", "other"] }, (a, b) => (typeOf(b) !== typeOf(a) ? NotImplemented : f(key(a), key(b))), null, c.name + "." + n); };
    if (op("repr", true) && c.d.__repr__ === undefined) c.d.__repr__ = $.def("__repr__", { p: ["self"] }, (o) => nested(o, "...", () => `${typeOf(o).qual || typeOf(o).name}(${real.filter((f) => truth(f.d.repr)).map((f) => f.d.name + "=" + repr($.get(o, f.d.name))).join(", ")})`), null); if (op("eq", true) && (c.d.__eq__ === undefined)) { two("__eq__", (a, b) => eqv(a, b)); if (frozen || op("unsafe_hash", false)) c.d.__hash__ = $.def("__hash__", { p: ["self"] }, (o) => hash(tuple(real.filter((f) => (f.d.hash === null ? truth(f.d.compare) : truth(f.d.hash))).map((f) => $.get(o, f.d.name)))), null); else if (c.d.__hash__ === undefined || c.d.__hash__ === null) c.d.__hash__ = null; }
    if (op("order", false)) for (const n of ["lt", "le", "gt", "ge"]) two(`__${n}__`, (a, b) => $[n](a, b)); if (frozen) { const no = (w) => $.def("__setattr__", { p: ["self", "n", "v"], d: [null] }, (o, n) => fail2("FrozenInstanceError", `cannot ${w} field '${n}'`), null); c.d.__setattr__ = no("assign to"); c.d.__delattr__ = no("delete"); } if (c.d.__match_args__ === undefined) c.d.__match_args__ = tuple(pos.map((f) => f.d.name)); return c; };
  type("FrozenInstanceError", T.AttributeError); T.FrozenInstanceError.kind = "exc"; m.FrozenInstanceError = T.FrozenInstanceError; const fail2 = (n, t) => { throw $.make(n, t); }; m.InitVar = new PyAlias(null, [], "InitVar"); const as = (o, d) => { if (o instanceof PyObj && lookup(o.c, "__dataclass_fields__")) return d ? dict(fieldsOf(o).map((f) => [f.d.name, as($.get(o, f.d.name), d)])) : tuple(fieldsOf(o).map((f) => as($.get(o, f.d.name), d))); if (Array.isArray(o)) return o.map((x) => as(x, d)); if (o instanceof PyTuple) return new PyTuple(o.a.map((x) => as(x, d)), o.c); if (o instanceof PyDict) return dict(pairs(o).map(([k, v]) => [as(k, d), as(v, d)])); return call(std("copy").deepcopy, [o]); };
  fn(m, { dataclass: ([c], k) => (c === undefined || c === null ? bi("dataclass", ([x]) => make(x, k)) : make(c, k)), field: (a, k) => field(k), fields: ([c]) => tuple(fieldsOf(c)), asdict: ([o]) => as(o, true), astuple: ([o]) => as(o, false), is_dataclass: ([o]) => (o instanceof PyType ? lookup(o, "__dataclass_fields__") : o !== null && lookup(typeOf(o), "__dataclass_fields__")) !== undefined, replace: ([o], k) => { const q = new Map(); for (const f of fieldsOf(o)) if (truth(f.d.init)) q.set(f.d.name, $.get(o, f.d.name)); if (k) for (const [n, v] of k) q.set(n, v); return call(o.c, [], q); } });
});
const TYPING = nul();
mod("typing", (m) => {
  const al = (n, o) => { m[n] = new PyAlias(o || null, [], "typing." + n); }; for (const n of "Any Optional Union ClassVar Final Literal Annotated Concatenate NoReturn Never Self LiteralString Required NotRequired ReadOnly TypeAlias TypeGuard TypeIs Unpack AnyStr".split(" ")) al(n); for (const [n, t] of [["List", "list"], ["Dict", "dict"], ["Set", "set"], ["FrozenSet", "frozenset"], ["Tuple", "tuple"], ["Type", "type"], ["DefaultDict", "defaultdict"], ["OrderedDict", "OrderedDict"], ["Counter", "Counter"], ["Deque", "deque"]]) al(n, T[t]); for (const n in abcs) al(n, abcs[n]); al("AbstractSet", abcs.Set); al("ContextManager"); al("AsyncContextManager"); al("Pattern"); al("Match"); m.Text = T.str; m.TYPE_CHECKING = false;
  const io = (n) => { m[n] = type(n); }; io("IO"); io("TextIO"); io("BinaryIO"); const G = type("Generic"); G.flags.generic = true; G.d.__class_getitem__ = new PyWrap("classmethod", bi("__class_getitem__", ([c, k]) => new PyAlias(c, k instanceof PyTuple ? k.a : [k], c.name))); m.Generic = G; const PR = type("Protocol", G); PR.flags.generic = true; m.Protocol = PR; PR.flags.onClass = null; delete PR.flags.onClass; for (const n of ["SupportsInt", "SupportsFloat", "SupportsAbs", "SupportsIndex", "SupportsBytes", "SupportsRound"]) m[n] = type(n, PR);
  const NT = type("NamedTuple", T.tuple); NT.flags.onClass = (t, ns) => { const l = ns.__annotations__ ? ns.__annotations__.lazy.map((x) => x[0]) : [], d = l.filter((n) => ns[n] !== undefined).map((n) => ns[n]); setupNamed(t, l, d); t.mro = t.mro.filter((x) => x !== NT); }; m.NamedTuple = NT; const TD = type("TypedDict", T.dict); m.TypedDict = TD; TD.flags.onClass = (t) => { t.d.__new__ = bi("__new__", ([, ...a], k) => { const d = new PyDict(); update(d, a, k); return d; }); };
  const TV = type("TypeVar"); TV.d.__new__ = bi("__new__", ([t, n]) => { const o = new PyObj(t); o.d.__name__ = n; o.text = "~" + n; return o; }); TV.d.__init__ = bi("__init__", () => null); TV.d.__or__ = bi("__or__", ([a, b]) => new PyAlias(null, [a, b], "Union").asUnion()); TV.d.__ror__ = TV.d.__or__; TV.d.args = TV.d.kwargs = null; m.TypeVar = m.ParamSpec = m.TypeVarTuple = TV; const same = ([f]) => f;
  fn(m, { cast: ([, v]) => v, overload: same, final: same, no_type_check: same, override: same, runtime_checkable: ([c]) => { c.flags.runtime = c.mro.filter((x) => x !== T.object && x !== PR && x !== G).reduce((r, x) => r.concat(Object.keys(x.d).filter((n) => !/^(__module__|__qualname__|__doc__|__init__|__annotations__|__hash__|__slots__)$/.test(n))), []); return c; }, NewType: ([n]) => bi(n, ([v]) => v), get_type_hints: ([o]) => (o instanceof PyType ? dict(o.mro.slice().reverse().reduce((r, c) => r.concat(c.d.__annotations__ ? pairs(c.d.__annotations__) : []), [])) : get(o, "__annotations__")), get_origin: ([t]) => (t instanceof PyAlias ? t.origin : null), get_args: ([t]) => tuple(t instanceof PyAlias ? t.args : []), assert_never: ([v]) => fail("AssertionError", "Expected code to be unreachable, but got: " + repr(v)), reveal_type: same, dataclass_transform: () => bi("", same) }); Object.assign(TYPING, m);
});
mod("typing_extensions", (m) => { const t = std("typing"); for (const n in t) if (n[0] !== "$") m[n] = t[n]; });
mod("types", (m) => { const N = type("SimpleNamespace"); method("SimpleNamespace", { __init__: ([o], k) => { if (k) for (const [n, v] of k) o.d[n] = v; return null; }, __repr__: ([o]) => `namespace(${Object.keys(o.d).map((n) => n + "=" + repr(o.d[n])).join(", ")})`, __eq__: ([a, b]) => (b instanceof PyObj && b.c === a.c ? eqv(nsDict(a.d), nsDict(b.d)) : NotImplemented) }); m.SimpleNamespace = N; m.FunctionType = m.LambdaType = T.function; m.MethodType = T.method; m.BuiltinFunctionType = T.builtin_function_or_method; m.GeneratorType = T.generator; m.CoroutineType = T.coroutine; m.ModuleType = T.module; m.NoneType = T.NoneType; m.GenericAlias = T.GenericAlias; m.TracebackType = type("traceback"); m.FrameType = type("frame"); T.method.d.__new__ = bi("__new__", ([, f, o]) => new PyMeth(f, o)); T.method.d.__init__ = bi("__init__", () => null); m.MappingProxyType = bi("mappingproxy", ([d]) => d); m.MappingProxyType.$base = T.dict; });
mod("heapq", (m) => { const lt = (a, b) => truth($.lt(a, b)), up = (h, i) => { const v = h[i]; while (i > 0) { const p = (i - 1) >> 1; if (!lt(v, h[p])) break; h[i] = h[p]; i = p; } h[i] = v; }, down = (h, i) => { const n = h.length, s = i, v = h[i]; let c = 2 * i + 1; while (c < n) { if (c + 1 < n && !lt(h[c], h[c + 1])) c++; h[i] = h[c]; i = c; c = 2 * i + 1; } h[i] = v; let j = i; while (j > s) { const p = (j - 1) >> 1; if (!lt(v, h[p])) break; h[j] = h[p]; j = p; } h[j] = v; }, pop = (h) => { if (!h.length) fail("IndexError", "index out of range"); const l = h.pop(); if (!h.length) return l; const r = h[0]; h[0] = l; down(h, 0); return r; }; fn(m, { heappush: ([h, v]) => { h.push(v); up(h, h.length - 1); return null; }, heappop: ([h]) => pop(h), heapify: ([h]) => { for (let i = (h.length >> 1) - 1; i >= 0; i--) down(h, i); return null; }, heappushpop: ([h, v]) => { if (h.length && lt(h[0], v)) { const r = h[0]; h[0] = v; down(h, 0); return r; } return v; }, heapreplace: ([h, v]) => { if (!h.length) fail("IndexError", "index out of range"); const r = h[0]; h[0] = v; down(h, 0); return r; }, nsmallest: ([n, l], k) => sortList(list(l).slice(), k).slice(0, index(n)), nlargest: ([n, l], k) => sortList(list(l).slice(), new Map([...(k || []), ["reverse", true]])).slice(0, index(n)), merge: (a, k) => fromArray(sortList(a.reduce((r, x) => r.concat(list(x)), []), k)) }); });
mod("bisect", (m) => { const go = (right) => ([l, v, ...a], k) => { const key = k && k.get("key"); let lo = index(arg(a, k, 0, "lo", 0)), hi = arg(a, k, 1, "hi", null); hi = hi === null ? len(l) : index(hi); while (lo < hi) { const mid = (lo + hi) >> 1; let x = item(l, mid); if (key) x = call(key, [x]); if (right ? truth($.lt(v, x)) : !truth($.lt(x, v))) hi = mid; else lo = mid + 1; } return lo; }; fn(m, { bisect_left: go(false), bisect_right: go(true), bisect: go(true), insort: ([l, v]) => { splice(l, go(true)([l, v]), 0, [v]); return null; }, insort_right: ([l, v]) => { splice(l, go(true)([l, v]), 0, [v]); return null; }, insort_left: ([l, v]) => { splice(l, go(false)([l, v]), 0, [v]); return null; } }); });
mod("textwrap", (m) => { const wrap = (s, w) => { const r = []; let c = ""; for (let x of split(s)) { while (len(x) > w) { if (c) { const g = w - c.length - 1; if (g > 0) { r.push(c + " " + x.slice(0, g)); x = x.slice(g); } else r.push(c); c = ""; continue; } r.push(x.slice(0, w)); x = x.slice(w); } if (!x) continue; if (!c) c = x; else if (c.length + 1 + x.length <= w) c += " " + x; else { r.push(c); c = x; } } if (c) r.push(c); return r; }; fn(m, { dedent: ([s]) => { const l = s.split("\n"); let g = null; for (const x of l) { if (!x.trim()) continue; const i = /^[ \t]*/.exec(x)[0]; if (g === null) g = i; else { let j = 0; while (j < g.length && j < i.length && g[j] === i[j]) j++; g = g.slice(0, j); } } return l.map((x) => (x.trim() ? x.slice((g || "").length) : "")).join("\n"); }, indent: ([s, p, q]) => lines(s, true).map((x) => ((q ? truth(call(q, [x])) : x.trim()) ? p + x : x)).join(""), wrap: ([s, ...a], k) => { if (k && k.size > (k.has("width") ? 1 : 0)) trap("options of textwrap.wrap"); return wrap(s, index(arg(a, k, 0, "width", 70))); }, fill: ([s, ...a], k) => { if (k && k.size > (k.has("width") ? 1 : 0)) trap("options of textwrap.fill"); return wrap(s, index(arg(a, k, 0, "width", 70))).join("\n"); } }); });
mod("warnings", (m) => { fn(m, { warn: (a, k) => { const w = a[0], c = w instanceof PyObj ? w.c : arg(a, k, 1, "category", T.UserWarning); if (c !== T.DeprecationWarning && c !== T.PendingDeprecationWarning) process.stderr.write(`${c.name}: ${str(w)}\n`); return null; }, filterwarnings: () => null, simplefilter: () => null }); });
mod("traceback", (m) => { fn(m, { format_exc: () => (handling.length ? trace(handling[handling.length - 1]) : "NoneType: None\n"), print_exc: () => { if (handling.length) process.stderr.write(trace(handling[handling.length - 1])); return null; } }); });
mod("threading", (m) => {
  /* A thread runs to its end when it starts: one of the orders that Python allows, as long as nobody holds a lock then. What has to wait for another thread, or orders itself by sleeping, traps. */
  let held = 0, made = 0; const wait_ = (w) => trap("a thread that waits for " + w), out_ = (o) => { if (!o.n) fail("RuntimeError", "release unlocked lock"); o.n--; held--; return null; };
  for (const n of ["Lock", "RLock"]) { const t = type(n), take = (o, a, k) => { if (o.n && n === "Lock") { if (a[0] === false || kwOf(k, "blocking", true) === false) return false; wait_("a lock"); } o.n = (o.n || 0) + 1; held++; return true; }; method(n, { __enter__: ([o]) => take(o, [], null), __exit__: ([o]) => out_(o), acquire: ([o, ...a], k) => take(o, a, k), release: ([o]) => out_(o), locked: ([o]) => !!o.n }); m[n] = t; }
  const locals = []; m.local = klass("_thread", "_local", { __new__: ([t]) => { const o = new PyObj(t); o.tl = new Map(); locals.push(o); return o; } });
  const Th = klass("threading", "Thread", { __init__: ([o, g, target, name, args], k) => { o.target = target !== undefined ? target : kwOf(k, "target", null); o.args = list(args !== undefined ? args : kwOf(k, "args", tuple([]))); o.kw = kwOf(k, "kwargs", null); o.st = 0; o.d.daemon = truth(kwOf(k, "daemon", false)); o.d.name = name !== undefined ? name : kwOf(k, "name", null); if (o.d.name === null) o.d.name = `Thread-${++made}` + (o.target !== null ? ` (${str(get(o.target, "__name__"))})` : ""); return null; }, run: ([o]) => { if (o.target !== null) call(o.target, o.args, o.kw === null ? undefined : new Map(pairs(o.kw))); return null; }, start: ([o]) => { if (o.st === undefined) fail("RuntimeError", "thread.__init__() not called"); if (o.st) fail("RuntimeError", "threads can only be started once"); o.st = 1; go(o, () => call(get(o, "run"), [])); return null; }, join: ([o]) => (o.st ? null : fail("RuntimeError", "cannot join thread before it is started")), is_alive: () => false, setDaemon: ([o, v]) => { o.d.daemon = v; return null; }, getName: ([o]) => o.d.name, setName: ([o, n]) => { o.d.name = n; return null; } }, { ident: () => trap("the number of a thread"), native_id: () => trap("the number of a thread") });
  const main = obj(Th, { st: 1 }); main.d.name = "MainThread"; main.d.daemon = false; let cur = main; m.Thread = Th; $.threadMain = () => cur === main;
  const go = (t, f) => { if (held > 0) trap("a thread started by one that holds a lock"); const was = cur, kept = locals.map((o) => o.d); cur = t; for (const o of locals) o.d = o.tl.get(t) || nul(); try { f(); } catch (e0) { const e = e0 instanceof PyObj ? e0 : $.caught(e0); if (!isSub(e.c, T.SystemExit)) process.stderr.write(`Exception in thread ${t.d.name}:\n` + trace(e)); } finally { cur = was; locals.forEach((o, i) => { o.tl.set(t, o.d); o.d = i < kept.length ? kept[i] : nul(); }); } };
  const Ev = klass("threading", "Event", { __init__: ([o]) => { o.on = false; return null; }, set: ([o]) => { o.on = true; return null; }, clear: ([o]) => { o.on = false; return null; }, is_set: ([o]) => o.on, wait: ([o, t], k) => (o.on ? true : (t === undefined ? kwOf(k, "timeout", null) : t) === null ? wait_("an event") : false) }); m.Event = Ev;
  for (const n of ["Semaphore", "BoundedSemaphore"]) m[n] = klass("threading", n, { __init__: ([o, v]) => { o.v = o.top = v === undefined ? 1 : v; return null; }, acquire: ([o, b], k) => { if (o.v > 0) { o.v--; held++; return true; } return b === false || kwOf(k, "blocking", true) === false ? false : wait_("a semaphore"); }, release: ([o]) => { if (n === "BoundedSemaphore" && o.v >= o.top) fail("ValueError", "Semaphore released too many times"); o.v++; if (held > 0) held--; return null; }, __enter__: ([o]) => call(get(o, "acquire"), []), __exit__: ([o]) => { call(get(o, "release"), []); return null; } });
  m.Condition = klass("threading", "Condition", { __init__: ([o, l]) => { o.l = l === undefined || l === null ? call(m.RLock, []) : l; return null; }, __enter__: ([o]) => call(get(o.l, "__enter__"), []), __exit__: ([o]) => { call(get(o.l, "release"), []); return null; }, acquire: ([o]) => call(get(o.l, "acquire"), []), release: ([o]) => call(get(o.l, "release"), []), notify: () => null, notify_all: () => null, wait: ([, t]) => (t === undefined || t === null ? wait_("a condition") : false), wait_for: ([, p]) => { const v = call(p, []); return truth(v) ? v : wait_("a condition"); } });
  m.Timer = new PyMissing("threading.Timer"); m.Barrier = new PyMissing("threading.Barrier");
  fn(m, { current_thread: () => cur, main_thread: () => main, active_count: () => 1, get_ident: () => trap("the number of a thread"), enumerate: () => [main], _never: ([w]) => wait_(w), _run: ([t, f]) => { go(t, () => call(f, [])); return null; } });
});
mod("_umig", (m) => fn(m, { trap: ([w]) => trap(w) }));
mod("_collections_abc", (m) => { for (const n in abcs) m[n] = abcs[n]; });
mod("_sha2", (m) => { for (const n of ["sha512", "sha384", "sha256"]) m[n] = std("hashlib")[n]; });
mod("contextvars", (m) => {
  const none = new PyObj(T.object); m.Token = klass("contextvars", "Token", {}, { var: (o) => o.v, old_value: (o) => o.old }); m.Token.d.MISSING = none;
  m.ContextVar = klass("contextvars", "ContextVar", { __init__: ([o, n], k) => { o.d.name = n; o.def = kwOf(k, "default", none); o.val = none; return null; }, get: ([o, d]) => (o.val !== none ? o.val : d !== undefined ? d : o.def !== none ? o.def : fail("LookupError", o)), set: ([o, v]) => { const t = obj(m.Token, { v: o, old: o.val }); o.val = v; return t; }, reset: ([o, t]) => { o.val = t.old; return null; } });
});
mod("_random", (m) => {
  /* MT19937, seeded and read as CPython does */
  const init = (o, s) => { const t = new Array(624); t[0] = s >>> 0; for (let i = 1; i < 624; i++) t[i] = (Math.imul(1812433253, t[i - 1] ^ (t[i - 1] >>> 30)) + i) >>> 0; o.t = t; o.i = 624; };
  const next = (o) => { const t = o.t; if (o.i >= 624) { for (let k = 0; k < 624; k++) { const y = (t[k] & 0x80000000) | (t[(k + 1) % 624] & 0x7fffffff); t[k] = (t[(k + 397) % 624] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0)) >>> 0; } o.i = 0; } let y = t[o.i++]; y ^= y >>> 11; y ^= (y << 7) & 0x9d2c5680; y ^= (y << 15) & 0xefc60000; return (y ^ (y >>> 18)) >>> 0; };
  const seed = (o, a) => { let v; if (a === undefined || a === null) v = BigInt(Math.floor(Math.random() * 9007199254740991)) * 9007199254740991n + BigInt(Math.floor(Math.random() * 9007199254740991)); else { a = raw(a); v = isInt(a) || typeof a === "boolean" ? BigInt(a) : trap("this seed of random numbers"); } if (v < 0n) v = -v; const key = []; do { key.push(Number(v % 4294967296n)); v /= 4294967296n; } while (v > 0n); init(o, 19650218); const t = o.t; let i = 1, j = 0; for (let k = Math.max(624, key.length); k; k--) { t[i] = ((t[i] ^ Math.imul(t[i - 1] ^ (t[i - 1] >>> 30), 1664525)) + key[j] + j) >>> 0; i++; j++; if (i >= 624) { t[0] = t[623]; i = 1; } if (j >= key.length) j = 0; } for (let k = 623; k; k--) { t[i] = ((t[i] ^ Math.imul(t[i - 1] ^ (t[i - 1] >>> 30), 1566083941)) - i) >>> 0; i++; if (i >= 624) { t[0] = t[623]; i = 1; } } t[0] = 0x80000000; o.i = 624; return null; };
  m.Random = klass("_random", "Random", { __new__: ([t]) => new PyObj(t), __init__: ([o, a]) => seed(o, a), seed: ([o, a]) => seed(o, a), random: ([o]) => { const a = next(o) >>> 5, b = next(o) >>> 6; return float((a * 67108864 + b) / 9007199254740992); }, getrandbits: ([o, k]) => { if (k < 0) fail("ValueError", "number of bits must be non-negative"); if (k === 0) return 0; if (k <= 32) return next(o) >>> (32 - k); let r = 0n, at = 0n; for (; k > 0; k -= 32) { r |= BigInt(k < 32 ? next(o) >>> (32 - k) : next(o)) << at; at += 32n; } return norm(r); }, getstate: ([o]) => tuple([...o.t, o.i]), setstate: ([o, s]) => { const l = list(s); o.i = l.pop(); o.t = l; return null; } });
});
mod("logging", (m) => {
  const LV = { CRITICAL: 50, ERROR: 40, WARNING: 30, INFO: 20, DEBUG: 10, NOTSET: 0 }; for (const n in LV) m[n] = LV[n]; m.FATAL = 50; m.WARN = 30; const nameOf = (l) => Object.keys(LV).find((n) => LV[n] === l) || "Level " + l; const Lg = type("Logger"); m.Logger = Lg; const all = nul(), mk = (n) => { const o = new PyObj(Lg); o.d.name = n; o.d.level = 0; o.d.handlers = []; o.d.propagate = true; o.d.disabled = false; return o; }, root = mk("root"); root.d.level = 30; root.conf = null; m.root = root;
  const getL = (n) => (n === undefined || n === null || n === "" || n === "root" ? root : all[n] || (all[n] = mk(n))), up = (o) => { if (o === root) return null; const p = o.d.name.split("."); while (p.length > 1) { p.pop(); const q = all[p.join(".")]; if (q) return q; } return root; }, level = (o) => { while (o) { if (o.d.level) return o.d.level; o = up(o); } return 0; };
  const emit = (o, l, a, k) => { if (l < level(o)) return null; const hs = []; { let q = o; while (q) { for (const h of q.d.handlers) hs.push(h); q = truth(q.d.propagate) ? up(q) : null; } } const t = str(a[0]), msg = a.length > 1 ? percent(t, a.length === 2 && a[1] instanceof PyDict ? a[1] : tuple(a.slice(1))) : t; const tb = k && truth(k.get("exc_info") || false) && handling.length ? "\n" + trace(handling[handling.length - 1]).replace(/\n$/, "") : "", rec = obj(T.object, { d: Object.assign(nul(), { levelname: nameOf(l), levelno: l, name: o.d.name, msg: a[0], message: msg, args: tuple(a.slice(1)) }) }); rec.d.getMessage = bi("getMessage", () => msg); const text_ = (f) => { if (f === null) return msg + tb; if (/asctime|[({](filename|lineno|funcName|process|thread|created|msecs|pathname|module)[)}]/.test(f)) trap("a logging format with times or places"); return (/%\(/.test(f) ? percent(f, nsDict(rec.d)) : formatText(f, [], new Map(pairs(nsDict(rec.d))))) + tb; };
    for (const h of hs) { if (l < h.d.level) continue; const line = h.d.formatter ? (h.d.formatter.c === Fm ? text_(h.d.formatter.f) : callm(h.d.formatter, "format", [rec])) : text_(null); if (h.c === SH) write(h.st || ERR, line + "\n"); else if (h.c.d.emit !== undefined || lookup(h.c, "emit")) callm(h, "emit", [rec]); }
    if (!root.basic) { if (!hs.length && l >= 30) write(ERR, msg + tb + "\n"); return null; } write(root.stream || ERR, text_(root.conf || "%(levelname)s:%(name)s:%(message)s") + "\n"); return null; };
  const Hd = klass("logging", "Handler", { __init__: ([h, v]) => { h.d.level = v === undefined ? 0 : toLv(v); h.d.formatter = null; return null; }, setLevel: ([h, v]) => { h.d.level = toLv(v); return null; }, setFormatter: ([h, f]) => { h.d.formatter = f; return null; }, flush: () => null, close: () => null }), SH = klass("logging", "StreamHandler", { __init__: ([h, st]) => { h.d.level = 0; h.d.formatter = null; h.st = st || null; return null; } }, null, [Hd]), Fm = klass("logging", "Formatter", { __init__: ([f, ...a], k) => { f.f = arg(a, k, 0, "fmt", null); return null; } }); m.Handler = Hd; m.StreamHandler = SH; m.Formatter = Fm; m.lastResort = null;
  const lv = { debug: 10, info: 20, warning: 30, warn: 30, error: 40, critical: 50, fatal: 50 }; for (const n in lv) { Lg.d[n] = bi(n, ([o, ...a], k) => emit(o, lv[n], a, k)); m[n] = bi(n, (a, k) => { root.basic = true; return emit(root, lv[n], a, k); }); } const exc = (o, a) => emit(o, 40, a, new Map([["exc_info", true]])); Lg.d.exception = bi("exception", ([o, ...a]) => exc(o, a)); m.exception = bi("exception", (a) => exc(root, a)); const toLv = (v) => (typeof v === "string" ? LV[v] : v);
  method("Logger", { ...Object.fromEntries(Object.keys(Lg.d).map((n) => [n, Lg.d[n]])), log: ([o, l, ...a], k) => emit(o, l, a, k), setLevel: ([o, v]) => { o.d.level = toLv(v); return null; }, getEffectiveLevel: ([o]) => level(o), isEnabledFor: ([o, l]) => l >= level(o), addHandler: ([o, h]) => { if (!(h instanceof PyObj && h.c.name === "NullHandler")) o.d.handlers.push(h); return null; }, removeHandler: ([o, h]) => { o.d.handlers = o.d.handlers.filter((x) => x !== h); return null; }, hasHandlers: ([o]) => o.d.handlers.length > 0 || !!root.basic, getChild: ([o, n]) => getL(o === root ? n : o.d.name + "." + n) }); m.NullHandler = type("NullHandler"); T.NullHandler.d.setLevel = T.NullHandler.d.setFormatter = bi("setLevel", () => null);
  fn(m, { getLogger: ([n]) => getL(n), basicConfig: (a, k) => { if (root.basic && !(k && k.has("force"))) return null; root.basic = true; if (k) { if (k.has("level")) root.d.level = toLv(k.get("level")); if (k.has("format")) root.conf = k.get("format"); if (k.has("stream")) root.stream = k.get("stream"); if (k.has("filename") || k.has("handlers")) trap("logging to files or handlers"); } return null; }, getLevelName: ([l]) => (typeof l === "string" ? LV[l] : nameOf(l)), disable: () => null, captureWarnings: () => null });
});
mod("asyncio", (m) => {
  m.Future = T.Future; m.Task = T.Task; m.CancelledError = T.CancelledError; m.TimeoutError = T.TimeoutError; const F = (g) => { const c = coro(g); return c; }, wait = $.await_, sleep = (s) => { const f = future(); later(s, () => settle(f, null, null)); return f; };
  const gather = (a, k) => { const ex = k && truth(k.get("return_exceptions") || false), out_ = future(), ts = a.map((x) => task(x)); let n = ts.length; if (!n) settle(out_, [], null); const one_ = (t) => { n--; if (t.err && !ex) settle(out_, null, t.err); else if (n === 0) settle(out_, ts.map((x) => x.err || x.res), null); }; for (const t of ts) if (t.done) loop.ready.push(() => one_(t)); else t.waits.push(one_); return out_; };
  const run = ([c]) => { const keep = loop.ready; loop.ready = []; loop.timers = []; try { return runUntil(task(c)); } finally { loop.ready = keep; } }; const lp = new PyObj(type("EventLoop")); method("EventLoop", { run_until_complete: ([, c]) => runUntil(task(c)), create_task: ([, c]) => task(c), create_future: () => future(), time: () => float(performance.now() / 1000), close: () => null, is_running: () => loop.current !== null, call_soon: ([, f, ...a]) => { loop.ready.push(() => call(f, a)); return null; }, call_later: ([, s, f, ...a]) => { later(need(s), () => call(f, a)); return null; }, run_in_executor: ([, , f, ...a]) => { const x = future(); loop.ready.push(() => { try { settle(x, call(f, a), null); } catch (e) { if (!(e instanceof PyObj)) throw e; settle(x, null, e); } }); return x; } });
  fn(m, { run, sleep: ([s, v]) => F((function* () { if (need(s) <= 0) yield null; else yield* wait(sleep(need(s))); return v === undefined ? null : v; })()), gather, create_task: ([c], k) => task(c, k && k.get("name")), ensure_future: ([c]) => task(c), get_event_loop: () => lp, new_event_loop: () => lp, get_running_loop: () => (loop.current ? lp : fail("RuntimeError", "no running event loop")), set_event_loop: () => null, current_task: () => loop.current, iscoroutinefunction: ([f]) => typeof f === "function" && !!f.$s && f.$s.g === "a", iscoroutine: ([o]) => o instanceof PyGen && o.kind === "coroutine", shield: ([c]) => task(c), to_thread: ([f, ...a], k) => F((function* () { yield null; return call(f, a, k); })()),
    wait_for: ([c, ...a], k) => F((function* () { const s = arg(a, k, 0, "timeout"), t = task(c); if (s === null) return yield* wait(t); const g = future(); later(need(s), () => settle(g, "late", null)); t.waits.push(() => settle(g, "done", null)); if (t.done) return futureResult(t); if ((yield* wait(g)) === "late" && !t.done) { cancel(t); try { yield* wait(t); } catch (e) { if (!(e instanceof PyObj && isSub(e.c, T.CancelledError))) throw e; } throw $.make("TimeoutError"); } return futureResult(t); })()), as_completed: ([l]) => { const ts = list(l).map((x) => task(x)), done = [], hung = []; for (const t of ts) t.waits.push((x) => { if (hung.length) settle(hung.shift(), x, null); else done.push(x); }); return fromArray(ts.map(() => F((function* () { let t = done.shift(); if (!t) { const f = future(); hung.push(f); t = yield* wait(f); } return futureResult(t); })()))); } });
  const cls = (n, o) => { const t = type(n); for (const x in o) t.d[x] = bi(x, o[x]); m[n] = t; }, park = (o) => { const f = future(); o.w.push(f); return f; }, wake = (o) => { while (o.w.length) { const f = o.w.shift(); if (!f.done) { settle(f, null, null); return true; } } return false; };
  const sem = (n, init) => cls(n, { __init__: ([o, v]) => { o.w = []; o.n = v === undefined ? init : v; return null; }, acquire: ([o]) => F((function* () { if (o.n > 0 && !o.w.length) { o.n--; return true; } yield* wait(park(o)); return true; })()), release: ([o]) => { if (!wake(o)) o.n++; return null; }, locked: ([o]) => o.n === 0, __aenter__: ([o]) => m[n].d.acquire([o]), __aexit__: ([o]) => F((function* () { m[n].d.release([o]); return null; })()) }); sem("Lock", 1); sem("Semaphore", 1); sem("BoundedSemaphore", 1);
  cls("Event", { __init__: ([o]) => { o.w = []; o.on = false; return null; }, set: ([o]) => { o.on = true; while (wake(o)) { /* all of them */ } return null; }, clear: ([o]) => { o.on = false; return null; }, is_set: ([o]) => o.on, wait: ([o]) => F((function* () { if (!o.on) yield* wait(park(o)); return true; })()) }); type("QueueEmpty", T.Exception).kind = "exc"; type("QueueFull", T.Exception).kind = "exc"; m.QueueEmpty = T.QueueEmpty; m.QueueFull = T.QueueFull;
  cls("Queue", { __init__: ([o, ...a], k) => { o.w = []; o.p = { w: [] }; o.j = { w: [] }; o.items = []; o.open = 0; o.max = index(arg(a, k, 0, "maxsize", 0)); return null; }, put: ([o, v]) => F((function* () { while (o.max > 0 && o.items.length >= o.max) yield* wait(park(o.p)); o.items.push(v); o.open++; wake(o); return null; })()), get: ([o]) => F((function* () { while (!o.items.length) yield* wait(park(o)); const v = o.items.shift(); wake(o.p); return v; })()), put_nowait: ([o, v]) => { if (o.max > 0 && o.items.length >= o.max) throw $.make("QueueFull"); o.items.push(v); o.open++; wake(o); return null; }, get_nowait: ([o]) => { if (!o.items.length) throw $.make("QueueEmpty"); const v = o.items.shift(); wake(o.p); return v; }, qsize: ([o]) => o.items.length, empty: ([o]) => !o.items.length, full: ([o]) => o.max > 0 && o.items.length >= o.max, task_done: ([o]) => { if (--o.open === 0) while (wake(o.j)) { /* all of them */ } return null; }, join: ([o]) => F((function* () { if (o.open > 0) yield* wait(park(o.j)); return null; })()) });
});
mod("__future__", (m) => { m.annotations = null; });

/* ---- more of the standard library: paths, dates, arguments, digests ---- */
const klass = (m, n, methods, props, bases) => { const t = new PyType(n, bases || [T.object], nul()); t.d.__module__ = m; for (const k in methods) { t.d[k] = bi(k, methods[k]); if (typeof methods[k] === "function") methods[k].$k = true; } for (const k in props || {}) t.d[k] = new PyProp(bi(k, ([o]) => props[k](o))); return t; };
const obj = (t, f) => Object.assign(new PyObj(t), f);
const tryFs = (p, f) => { try { return f(require("fs")); } catch (e) { if (e instanceof PyObj || typeof e.code !== "string") throw e; return osError(e, p); } };
const pathText = (p) => { if (typeof raw(p) === "string") return raw(p); const f = p !== null && !(p instanceof PyMissing) && lookup(typeOf(p), "__fspath__"); return f ? call(f, [p]) : p instanceof PyMissing ? trap(p.name) : fail("TypeError", `expected str, bytes or os.PathLike object, not ${typeOf(p).name}`); };
const kwOf = (k, n, d) => (k && k.has(n) ? k.get(n) : d);
const globRe = (g) => { let r = ""; for (let i = 0; i < g.length; i++) { const c = g[i]; if (c === "*") r += "[^]*"; else if (c === "?") r += "[^]"; else if (c === "[" && g.indexOf("]", i + 2) > 0) { const j = g.indexOf("]", i + 2); let s = g.slice(i + 1, j); if (s[0] === "!") s = "^" + s.slice(1); r += "[" + s.replace(/\\/g, "\\\\") + "]"; i = j; } else r += c.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&"); } return new RegExp("^(?:" + r + ")$", process.platform === "win32" ? "i" : ""); };
const walkGlob = (root, parts) => { // the paths under root that match, in the order of their names
  const fs = require("fs"), P = require("path"), out_ = [], isDir = (p) => fs.existsSync(p) && fs.statSync(p).isDirectory(), kids = (p) => (isDir(p) ? fs.readdirSync(p).slice().sort() : []);
  const go = (at_, i) => { if (i === parts.length) { if (out_.indexOf(at_) < 0) out_.push(at_); return; } const p = parts[i]; if (p === "**") { go(at_, i + 1); for (const n of kids(at_)) { const q = P.join(at_, n); if (isDir(q)) go(q, i); } return; } if (!/[*?[]/.test(p)) { const q = P.join(at_, p); if (fs.existsSync(q)) go(q, i + 1); return; } const re = globRe(p); for (const n of kids(at_)) if (re.test(n)) go(P.join(at_, n), i + 1); };
  go(root, 0); return out_;
};
mod("fnmatch", (m) => fn(m, { fnmatch: ([n, p]) => globRe(p).test(n), fnmatchcase: ([n, p]) => new RegExp(globRe(p).source).test(n), filter: ([l, p]) => { const r = globRe(p); return list(l).filter((x) => r.test(x)); } }));
mod("glob", (m) => { const go = ([p]) => { p = pathText(p); const q = p.split(/[\\/]/), abs = require("path").isAbsolute(p), root = abs ? q.shift() + require("path").sep : ""; return walkGlob(root || ".", q); }; fn(m, { glob: go, iglob: (a) => fromArray(go(a)) }); });
mod("pathlib", (m) => {
  const build = (m, win) => {
  const P = () => (win ? require("path").win32 : require("path").posix), sep = win ? "\\" : "/";
  const clean = (s) => { if (win) s = s.replace(/\//g, "\\"); const root = win ? /^([A-Za-z]:)?\\?/.exec(s)[0] : /^\/?/.exec(s)[0], body = s.slice(root.length).split(sep).filter((x) => x && x !== "."); return (root + body.join(sep)) || "."; };
  const mk = (t, s) => obj(t, { p: clean(s) }), parts = (o) => { const r = win ? /^([A-Za-z]:)?\\?/.exec(o.p)[0] : /^\/?/.exec(o.p)[0], b = o.p === "." ? [] : o.p.slice(r.length).split(sep).filter((x) => x); return [r, b]; };
  const join = (t, l) => { let s = ""; for (const x of l) { const y = pathText(x); s = P().isAbsolute(y) || !s ? (y || s) : s + sep + y; } return mk(t, s); }, name = (o) => { const b = parts(o)[1]; return b.length ? b[b.length - 1] : ""; }, suffix = (n) => { const i = n.lastIndexOf("."); return i > 0 && i < n.length - 1 ? n.slice(i) : ""; }, up = (o) => { const [r, b] = parts(o); return b.length ? mk(o.c, r + b.slice(0, -1).join(sep)) : o; }, stat = (o) => { const fs = require("fs"); return fs.existsSync(o.p) ? fs.statSync(o.p) : null; }, other = (f) => ([a, b]) => (b instanceof PyObj && typeof b.p === "string" ? f(a.p, b.p) : NotImplemented);
  const opened = (o, mode, k, f) => { const q = new Map(k || []), h = openFile([o.p, mode], q); const r = f(h); fileMethods.close([h]); return r; };
  const t = klass("pathlib", win ? "WindowsPath" : "PosixPath", {
    __new__: ([c, ...a]) => join(c, a), __init__: () => null, __str__: ([o]) => o.p, __fspath__: ([o]) => o.p, __repr__: ([o]) => `${o.c.name}(${repr(o.p.replace(/\\/g, "/"))})`, __hash__: ([o]) => hashText(win ? o.p.toLowerCase() : o.p), __eq__: other((a, b) => (win ? a.toLowerCase() === b.toLowerCase() : a === b)), __lt__: other((a, b) => a < b), __truediv__: ([a, b]) => join(a.c, [a, b]), __rtruediv__: ([a, b]) => join(a.c, [b, a]), joinpath: ([a, ...b]) => join(a.c, [a, ...b]),
    exists: ([o]) => stat(o) !== null, is_file: ([o]) => { const s = stat(o); return s !== null && s.isFile(); }, is_dir: ([o]) => { const s = stat(o); return s !== null && s.isDirectory(); }, is_absolute: ([o]) => P().isAbsolute(o.p), absolute: ([o]) => mk(o.c, P().resolve(o.p)), resolve: ([o]) => mk(o.c, P().resolve(o.p)), as_posix: ([o]) => o.p.replace(/\\/g, "/"), expanduser: ([o]) => mk(o.c, o.p[0] === "~" ? home() + o.p.slice(1) : o.p),
    with_suffix: ([o, s]) => { const n = name(o), x = suffix(n); return join(o.c, [up(o), n.slice(0, n.length - x.length) + s]); }, with_name: ([o, n]) => join(o.c, [up(o), n]), with_stem: ([o, n]) => join(o.c, [up(o), n + suffix(name(o))]), relative_to: ([o, b]) => { const q = join(o.c, [b]); if (q.p === ".") return o; if (o.p === q.p) return mk(o.c, "."); const pre = q.p.endsWith(sep) ? q.p : q.p + sep; return o.p.startsWith(pre) ? mk(o.c, o.p.slice(pre.length)) : fail("ValueError", `${repr(o.p)} is not in the subpath of ${repr(q.p)}`); }, is_relative_to: ([o, b]) => { const q = join(o.c, [b]); return o.p === q.p || o.p.startsWith(q.p + sep); }, match: ([o, g]) => globRe(g.indexOf("/") < 0 ? g : g.replace(/\//g, sep)).test(g.indexOf("/") < 0 ? name(o) : o.p),
    read_text: ([o, ...a], k) => opened(o, "r", k || (a.length ? [["encoding", a[0]]] : null), (h) => fileMethods.read([h])), read_bytes: ([o]) => opened(o, "rb", null, (h) => fileMethods.read([h])), write_text: ([o, s, ...a], k) => opened(o, "w", k || (a.length ? [["encoding", a[0]]] : null), (h) => fileMethods.write([h, s])), write_bytes: ([o, s]) => opened(o, "wb", null, (h) => fileMethods.write([h, s])), open: ([o, ...a], k) => openFile([o.p, ...a], k),
    mkdir: ([o], k) => { if (stat(o)) { if (truth(kwOf(k, "exist_ok", false))) return null; throw call(T.FileExistsError, [17, "File exists", o.p]); } tryFs(o.p, (fs) => fs.mkdirSync(o.p, { recursive: truth(kwOf(k, "parents", false)) })); return null; }, unlink: ([o], k) => { if (!stat(o) && truth(kwOf(k, "missing_ok", false))) return null; tryFs(o.p, (fs) => fs.unlinkSync(o.p)); return null; }, rmdir: ([o]) => { tryFs(o.p, (fs) => fs.rmdirSync(o.p)); return null; }, touch: ([o]) => { tryFs(o.p, (fs) => fs.closeSync(fs.openSync(o.p, "a"))); return null; }, rename: ([o, b]) => { tryFs(o.p, (fs) => fs.renameSync(o.p, pathText(b))); return join(o.c, [b]); }, stat: ([o]) => statOf(o.p), iterdir: ([o]) => fromArray(tryFs(o.p, (fs) => fs.readdirSync(o.p)).map((n) => join(o.c, [o, n]))), glob: ([o, g]) => fromArray(walkGlob(o.p, g.split("/")).map((p) => mk(o.c, p))), rglob: ([o, g]) => fromArray(walkGlob(o.p, ["**", ...g.split("/")]).map((p) => mk(o.c, p))),
  }, { name, stem: (o) => { const n = name(o); return n.slice(0, n.length - suffix(n).length); }, suffix: (o) => suffix(name(o)), suffixes: (o) => { const n = name(o).replace(/^\.+/, "").split("."); return n.slice(1).map((x) => "." + x); }, parent: up, parents: (o) => { const r = []; for (let q = o; ;) { const n = up(q); if (n.p === q.p) break; r.push(n); q = n; if (q.p === ".") break; } return tuple(r); }, parts: (o) => { const [r, b] = parts(o); return tuple(r ? [r, ...b] : b); }, anchor: (o) => parts(o)[0], drive: (o) => (win ? (/^[A-Za-z]:/.exec(o.p) || [""])[0] : "") });
  t.d.cwd = new PyWrap("classmethod", bi("cwd", ([c]) => mk(c, process.cwd()))); t.d.home = new PyWrap("classmethod", bi("home", ([c]) => mk(c, home()))); m.Path = t;
  return t; };
  const here = process.platform === "win32", t = build(m, here); m.PurePath = t; m[here ? "WindowsPath" : "PosixPath"] = m[here ? "PureWindowsPath" : "PurePosixPath"] = t;
  { const u = build(nul(), !here); for (const n of ["exists", "is_file", "is_dir", "stat", "iterdir", "glob", "rglob", "read_text", "write_text", "read_bytes", "write_bytes", "open", "mkdir", "unlink", "rmdir", "rename", "touch", "resolve", "absolute", "expanduser", "cwd", "home"]) delete u.d[n]; u.name = u.qual = here ? "PurePosixPath" : "PureWindowsPath"; m[u.name] = u; }
});
const home = () => process.env[process.platform === "win32" ? "USERPROFILE" : "HOME"] || trap("the home directory");
const statOf = (p) => { const s = tryFs(p, (fs) => fs.statSync(p)); return obj(T.object, { d: Object.assign(nul(), { st_size: s.size, st_mtime: float(s.mtimeMs / 1000), st_atime: float(s.atimeMs / 1000), st_ctime: float(s.ctimeMs / 1000), st_mode: s.mode }) }); };
{ const old = lazy.os; mod("os", (m) => { old(m); const P = () => require("path"), isDir = (p) => { const fs = require("fs"); return fs.existsSync(p) && fs.statSync(p).isDirectory(); }, act = (f) => ([p, ...a], k) => { p = pathText(p); tryFs(p, (fs) => f(fs, p, a, k)); return null; };
  fn(m, { fspath: ([p]) => pathText(p), listdir: ([p]) => { const q = p === undefined ? "." : pathText(p); return tryFs(q, (fs) => fs.readdirSync(q)); }, mkdir: act((fs, p) => fs.mkdirSync(p)), makedirs: ([p, ...a], k) => { p = pathText(p); if (isDir(p) && truth(kwOf(k, "exist_ok", a.length > 1 ? a[1] : false))) return null; if (require("fs").existsSync(p)) throw call(T.FileExistsError, [17, "File exists", p]); tryFs(p, (fs) => fs.mkdirSync(p, { recursive: true })); return null; }, remove: act((fs, p) => fs.unlinkSync(p)), unlink: act((fs, p) => fs.unlinkSync(p)), rmdir: act((fs, p) => fs.rmdirSync(p)), rename: act((fs, p, [q]) => fs.renameSync(p, pathText(q))), replace: act((fs, p, [q]) => fs.renameSync(p, pathText(q))), chdir: ([p]) => { process.chdir(pathText(p)); return null; }, stat: ([p]) => statOf(pathText(p)), walk: ([p]) => { const go = (d) => { const l = require("fs").existsSync(d) ? require("fs").readdirSync(d) : [], ds = l.filter((n) => isDir(P().join(d, n))), fs_ = l.filter((n) => !isDir(P().join(d, n))); let r = [tuple([d, ds, fs_])]; for (const n of ds) r = r.concat(go(m.path.join([d, n]))); return r; }; return fromArray(go(pathText(p))); }, urandom: ([n]) => new PyBytes(new Array(n).fill(0).map(() => Math.floor(Math.random() * 256))) });
  const s = m.path, wrapA = (n) => { const f = s[n]; s[n] = bi(n, (a) => f(a.map(pathText))); }; for (const n of ["join", "exists", "basename", "dirname", "splitext", "split", "abspath", "normpath", "isabs", "relpath"]) wrapA(n); m.PathLike = T.object;
  fn(s, { isfile: ([p]) => { p = pathText(p); const fs = require("fs"); return fs.existsSync(p) && fs.statSync(p).isFile(); }, isdir: ([p]) => isDir(pathText(p)), getsize: ([p]) => statOf(pathText(p)).d.st_size, getmtime: ([p]) => statOf(pathText(p)).d.st_mtime, expanduser: ([p]) => { p = pathText(p); return p[0] === "~" && (p.length === 1 || /[\\/]/.test(p[1])) ? home() + p.slice(1) : p; }, realpath: ([p]) => P().resolve(pathText(p)), expandvars: ([p]) => p.replace(/\$(?:\{(\w+)\}|(\w+))/g, (z, a, b) => { const v = process.env[a || b]; return v === undefined ? z : v; }), commonprefix: ([l]) => { l = list(l); if (!l.length) return ""; let r = l[0]; for (const x of l) while (!x.startsWith(r)) r = r.slice(0, -1); return r; } }); }); }
mod("os.path", (m) => { const p = std("os").path; for (const n in p) if (n[0] !== "$") m[n] = p[n]; });
mod("datetime", (m) => {
  const D = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334], leap = (y) => (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0, dim = (y, q) => [31, leap(y) ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][q - 1], ord = (y, q, d) => { const p = y - 1; return p * 365 + Math.floor(p / 4) - Math.floor(p / 100) + Math.floor(p / 400) + D[q - 1] + (q > 2 && leap(y) ? 1 : 0) + d; };
  const ymd = (n) => { let y = Math.max(1, Math.floor(n / 365.2425)); while (ord(y + 1, 1, 1) <= n) y++; while (ord(y, 1, 1) > n) y--; let q = 1; while (q < 12 && ord(y, q + 1, 1) <= n) q++; return [y, q, n - ord(y, q, 1) + 1]; }, two = (v) => String(v).padStart(2, "0"), DAY = 86400000000;
  const MON = "January February March April May June July August September October November December".split(" "), WD = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(" "), rangeD = (y, q, d) => { if (y < 1 || y > 9999) fail("ValueError", `year ${y} is out of range`); if (q < 1 || q > 12) fail("ValueError", "month must be in 1..12"); if (d < 1 || d > dim(y, q)) fail("ValueError", "day is out of range for month"); };
  const td = (days, us) => { const r = Math.floor(us / DAY); return obj(TD, { days: days + r, us: us - r * DAY }); }, isTd = (o) => o instanceof PyObj && isSub(o.c, TD), secs = (o) => o.days * 86400 + o.us / 1e6, hms = (u, always) => { const s = Math.floor(u / 1e6), f = u % 1e6; return two(Math.floor(s / 3600)) + ":" + two(Math.floor(s / 60) % 60) + ":" + two(s % 60) + (f || always ? "." + String(f).padStart(6, "0") : ""); };
  const cmp = (is, key) => { const r = {}; for (const [n, f] of [["__lt__", (c) => c < 0], ["__le__", (c) => c <= 0], ["__gt__", (c) => c > 0], ["__ge__", (c) => c >= 0], ["__eq__", (c) => c === 0]]) r[n] = ([a, b]) => { if (!is(b) || !is(a)) return NotImplemented; const p = key(a), q = key(b); if (p.length !== q.length) return n === "__eq__" ? false : fail("TypeError", "can't compare offset-naive and offset-aware datetimes"); return f(p[0] - q[0] || p[1] - q[1]); }; r.__hash__ = ([a]) => hashText("d" + key(a).join()); return r; };
  const scaled = (o, f) => { const total = o.days * f, whole = Math.floor(total); return td(whole, Math.round((total - whole) * DAY + o.us * f)); };
  const TD = klass("datetime", "timedelta", { __new__: ([t, ...a], k) => { const g = (i, n) => { const v = arg(a, k, i, n, 0); return flo(v); }; const days = g(0, "days") + g(6, "weeks") * 7, w = Math.floor(days); return Object.assign(td(w, Math.round((days - w) * DAY + g(1, "seconds") * 1e6 + g(2, "microseconds") + g(3, "milliseconds") * 1e3 + g(4, "minutes") * 6e7 + g(5, "hours") * 3.6e9)), { c: t }); }, __init__: () => null, total_seconds: ([o]) => float(secs(o)), __add__: ([a, b]) => (isTd(b) ? td(a.days + b.days, a.us + b.us) : NotImplemented), __radd__: () => NotImplemented, __sub__: ([a, b]) => (isTd(b) ? td(a.days - b.days, a.us - b.us) : NotImplemented), __neg__: ([a]) => td(-a.days, -a.us), __abs__: ([a]) => (a.days < 0 ? td(-a.days, -a.us) : a), __mul__: ([a, b]) => scaled(a, flo(b)), __rmul__: ([a, b]) => scaled(a, flo(b)), __truediv__: ([a, b]) => (isTd(b) ? float(secs(a) / secs(b)) : scaled(a, 1 / flo(b))), __floordiv__: ([a, b]) => (isTd(b) ? Math.floor(secs(a) / secs(b)) : scaled(a, 1 / flo(b))), __bool__: ([a]) => a.days !== 0 || a.us !== 0, __str__: ([o]) => (o.days ? `${o.days} day${Math.abs(o.days) === 1 ? "" : "s"}, ` : "") + hms(o.us).replace(/^0/, ""), __repr__: ([o]) => { const s = Math.floor(o.us / 1e6), l = []; if (o.days) l.push("days=" + o.days); if (s) l.push("seconds=" + s); if (o.us % 1e6) l.push("microseconds=" + (o.us % 1e6)); return `datetime.timedelta(${l.join(", ") || "0"})`; }, ...cmp(isTd, (o) => [o.days, o.us]) }, { days: (o) => o.days, seconds: (o) => Math.floor(o.us / 1e6), microseconds: (o) => o.us % 1e6 }); TD.d.__bool__ = $.def("__bool__", { p: ["a"] }, (a) => a.days !== 0 || a.us !== 0, null);
  const TZI = klass("datetime", "tzinfo", {}), TZ = klass("datetime", "timezone", { __new__: ([t, o, n]) => obj(t, { off: o, nm: n }), __init__: () => null, utcoffset: ([o]) => o.off, tzname: ([o]) => zone(o), __str__: ([o]) => zone(o), __repr__: ([o]) => (o === UTC ? "datetime.timezone.utc" : `datetime.timezone(${repr(o.off)})`), __eq__: ([a, b]) => b instanceof PyObj && isTd(b.off) && secs(a.off) === secs(b.off), __hash__: ([o]) => hash(float(secs(o.off))) }, null, [TZI]), offText = (s, c) => { const g = s < 0 ? "-" : "+", v = Math.abs(s); return g + two(Math.floor(v / 3600)) + c + two(Math.floor(v / 60) % 60); }, zone = (o) => (o.nm !== undefined ? o.nm : secs(o.off) === 0 ? "UTC" : "UTC" + offText(secs(o.off), ":")), UTC = obj(TZ, { off: td(0, 0) }); TZ.d.utc = UTC;
  const off = (o) => (o.tz ? callm(o.tz, "utcoffset", [o]) : null), isD = (o) => o instanceof PyObj && isSub(o.c, DT0), isDT = (o) => o instanceof PyObj && isSub(o.c, DT), keyDT = (o) => { const z = off(o); if (!z) return [o.n, o.us]; let n = o.n - z.days, u = o.us - z.us; if (u < 0) { n--; u += DAY; } return [n, u, 0]; };
  const fmt = (o, f) => { const [y, q, d] = ymd(o.n), u = o.us || 0, s = Math.floor(u / 1e6), h = Math.floor(s / 3600), w = (o.n + 6) % 7, z = isDT(o) ? off(o) : null, jan = ord(y, 1, 1), j = o.n - jan + 1; return f.replace(/%([a-zA-Z%])/g, (all, c) => { switch (c) { case "Y": return String(y).padStart(4, "0"); case "m": return two(q); case "d": return two(d); case "H": return two(h); case "I": return two(h % 12 || 12); case "M": return two(Math.floor(s / 60) % 60); case "S": return two(s % 60); case "f": return String(u % 1e6).padStart(6, "0"); case "y": return two(y % 100); case "j": return String(j).padStart(3, "0"); case "a": return WD[w].slice(0, 3); case "A": return WD[w]; case "b": case "h": return MON[q - 1].slice(0, 3); case "B": return MON[q - 1]; case "p": return h < 12 ? "AM" : "PM"; case "w": return String((w + 1) % 7); case "u": return String(w + 1); case "z": return z ? offText(secs(z), "") : ""; case "Z": return o.tz ? callm(o.tz, "tzname", [o]) : ""; case "%": return "%"; case "F": return fmt(o, "%Y-%m-%d"); case "T": return fmt(o, "%H:%M:%S"); case "D": return fmt(o, "%m/%d/%y"); case "c": return `${WD[w].slice(0, 3)} ${MON[q - 1].slice(0, 3)} ${String(d).padStart(2, " ")} ${fmt(o, "%H:%M:%S %Y")}`; case "x": return fmt(o, "%m/%d/%y"); case "X": return fmt(o, "%H:%M:%S"); default: return trap("the date format %" + c); } }); }; $.strftime = (n, us, f) => fmt({ n, us }, f);
  const dateRepl = (o, a, k) => { const [y, q, d] = ymd(o.n), v = [arg(a, k, 0, "year", y), arg(a, k, 1, "month", q), arg(a, k, 2, "day", d)]; rangeD(...v); return ord(...v); }, dprops = { year: (o) => ymd(o.n)[0], month: (o) => ymd(o.n)[1], day: (o) => ymd(o.n)[2] }, iso = (o) => fmt(o, "%Y-%m-%d"), today = () => { const d = new Date(); return ord(d.getFullYear(), d.getMonth() + 1, d.getDate()); };
  const DT0 = klass("datetime", "date", { __new__: ([t, ...a], k) => { const v = [arg(a, k, 0, "year"), arg(a, k, 1, "month"), arg(a, k, 2, "day")].map(index); rangeD(...v); return obj(t, { n: ord(...v) }); }, __init__: () => null, weekday: ([o]) => (o.n + 6) % 7, isoweekday: ([o]) => ((o.n + 6) % 7) + 1, isoformat: ([o]) => iso(o), __str__: ([o]) => iso(o), strftime: ([o, f]) => fmt(o, f), __format__: ([o, f]) => (f ? fmt(o, f) : str(o)), toordinal: ([o]) => o.n, replace: ([o, ...a], k) => obj(o.c, { n: dateRepl(o, a, k) }), __repr__: ([o]) => `datetime.date(${ymd(o.n).join(", ")})`, __add__: ([a, b]) => (isTd(b) ? obj(a.c, { n: a.n + b.days }) : NotImplemented), __radd__: ([a, b]) => (isTd(b) ? obj(a.c, { n: a.n + b.days }) : NotImplemented), __sub__: ([a, b]) => (isTd(b) ? obj(a.c, { n: a.n - b.days }) : isD(b) ? td(a.n - b.n, 0) : NotImplemented), isocalendar: ([o]) => { const w = (o.n + 6) % 7, th = o.n - w + 3, y = ymd(th)[0]; return tuple([y, Math.floor((th - ord(y, 1, 1)) / 7) + 1, w + 1]); }, ...cmp((o) => isD(o) && !isDT(o), (o) => [o.n, 0]) }, dprops);
  const cm_ = (t, n, f) => { t.d[n] = new PyWrap("classmethod", bi(n, f)); }; cm_(DT0, "today", ([c]) => obj(c, { n: today() })); cm_(DT0, "fromordinal", ([c, n]) => obj(c, { n })); cm_(DT0, "fromisoformat", ([c, s]) => { const q = /^(\d{4})-(\d\d)-(\d\d)$/.exec(s); if (!q) fail("ValueError", `Invalid isoformat string: ${repr(s)}`); return call(c, q.slice(1, 4).map(Number)); });
  const isoT = (o, s) => { const z = off(o); return iso(o) + s + hms(o.us) + (z ? offText(secs(z), ":") : ""); }, mv = (o, days, us) => { const t = td(o.n + days, o.us + us); return obj(o.c, { n: t.days, us: t.us, tz: o.tz }); }, clock = (h, i, s, u) => { if (h < 0 || h > 23) fail("ValueError", "hour must be in 0..23"); if (i < 0 || i > 59) fail("ValueError", "minute must be in 0..59"); if (s < 0 || s > 59) fail("ValueError", "second must be in 0..59"); return ((h * 60 + i) * 60 + s) * 1e6 + u; };
  const fields = (o) => { const s = Math.floor(o.us / 1e6); return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60, o.us % 1e6]; }, tprops = { hour: (o) => fields(o)[0], minute: (o) => fields(o)[1], second: (o) => fields(o)[2], microsecond: (o) => fields(o)[3], tzinfo: (o) => o.tz || null }, EPOCH = 719163, stamp = (o) => { if (!o.tz) { const [y, q, d] = ymd(o.n), [h, i, s, u] = fields(o); return new Date(y, q - 1, d, h, i, s).getTime() / 1000 + u / 1e6; } const [n, u] = keyDT(o); return (n - EPOCH) * 86400 + u / 1e6; }, fromMs = (c, us, tz) => { const z = tz ? callm(tz, "utcoffset", [null]) : null, t = td(EPOCH + (z ? z.days : 0), us + (z ? z.us : 0)); return obj(c, { n: t.days, us: t.us, tz: tz || null }); }, local = (c, ms, extra) => { const d = new Date(ms); return obj(c, { n: ord(d.getFullYear(), d.getMonth() + 1, d.getDate()), us: clock(d.getHours(), d.getMinutes(), d.getSeconds(), d.getMilliseconds() * 1000 + extra), tz: null }); };
  const DT = klass("datetime", "datetime", { __new__: ([t, ...a], k) => { const v = ["year", "month", "day"].map((n, i) => index(arg(a, k, i, n))); rangeD(...v); return obj(t, { n: ord(...v), us: clock(...["hour", "minute", "second", "microsecond"].map((n, i) => index(arg(a, k, i + 3, n, 0)))), tz: arg(a, k, 7, "tzinfo", null) }); }, isoformat: ([o, ...a], k) => { const sp = kwOf(k, "timespec", "auto"), s = arg(a, k, 0, "sep", "T"); if (sp === "auto") return isoT(o, s); const cutTo = { seconds: "%H:%M:%S", minutes: "%H:%M", hours: "%H" }[sp], z = off(o); return iso(o) + s + (cutTo ? fmt(o, cutTo) : sp === "milliseconds" ? hms(o.us, true).slice(0, -3) : hms(o.us, true)) + (z ? offText(secs(z), ":") : ""); }, __str__: ([o]) => isoT(o, " "), date: ([o]) => obj(DT0, { n: o.n }), time: ([o]) => obj(TM, { us: o.us, tz: null }), timestamp: ([o]) => float(stamp(o)), replace: ([o, ...a], k) => { const f = fields(o); return obj(o.c, { n: dateRepl(o, a, k), us: clock(...["hour", "minute", "second", "microsecond"].map((n, i) => arg(a, k, i + 3, n, f[i]))), tz: arg(a, k, 7, "tzinfo", o.tz) }); }, astimezone: ([o, z]) => (z === undefined || z === null ? trap("the local time zone") : fromMs(o.c, Math.round((stamp(o) - 0) * 1e6), z)), utcoffset: ([o]) => off(o), tzname: ([o]) => (o.tz ? callm(o.tz, "tzname", [o]) : null), __repr__: ([o]) => { const f = fields(o), l = [...ymd(o.n), f[0], f[1]]; if (f[2] || f[3]) l.push(f[2]); if (f[3]) l.push(f[3]); return `datetime.datetime(${l.join(", ")}${o.tz ? ", tzinfo=" + repr(o.tz) : ""})`; }, timetuple: ([o]) => trap("datetime.timetuple"), __add__: ([a, b]) => (isTd(b) ? mv(a, b.days, b.us) : NotImplemented), __radd__: ([a, b]) => (isTd(b) ? mv(a, b.days, b.us) : NotImplemented), __sub__: ([a, b]) => { if (isTd(b)) return mv(a, -b.days, -b.us); if (!isDT(b)) return NotImplemented; const p = keyDT(a), q = keyDT(b); if (p.length !== q.length) fail("TypeError", "can't subtract offset-naive and offset-aware datetimes"); return td(p[0] - q[0], p[1] - q[1]); }, ...cmp(isDT, keyDT) }, tprops, [DT0]);
  cm_(DT, "now", ([c, ...a], k) => { const z = arg(a, k, 0, "tz", null), ms = Date.now(); return z === null ? local(c, ms, 0) : fromMs(c, ms * 1000, z); }); cm_(DT, "today", ([c]) => local(c, Date.now(), 0)); cm_(DT, "utcnow", ([c]) => fromMs(c, Date.now() * 1000, null)); cm_(DT, "fromtimestamp", ([c, s, ...a], k) => { const z = arg(a, k, 0, "tz", null), v = Math.round(flo(s) * 1e6); return z === null ? local(c, Math.floor(v / 1000), v - Math.floor(v / 1000) * 1000) : fromMs(c, v, z); }); cm_(DT, "utcfromtimestamp", ([c, s]) => fromMs(c, Math.round(flo(s) * 1e6), null)); cm_(DT, "combine", ([c, d, t]) => obj(c, { n: d.n, us: t.us, tz: t.tz || null })); DT.d.min = obj(DT, { n: 1, us: 0, tz: null }); DT.d.max = obj(DT, { n: 3652059, us: DAY - 1, tz: null });
  const zoneOf = (s) => { if (s === "Z") return UTC; const q = /^([+-])(\d\d):?(\d\d)$/.exec(s), v = (Number(q[2]) * 3600 + Number(q[3]) * 60) * (q[1] === "-" ? -1 : 1); return v === 0 ? UTC : obj(TZ, { off: td(0, v * 1e6) }); }; cm_(DT, "fromisoformat", ([c, s]) => { const q = /^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:[.,](\d{1,6})\d*)?)?(Z|[+-]\d\d:?\d\d)?)?$/.exec(s); if (!q) fail("ValueError", `Invalid isoformat string: ${repr(s)}`); return call(c, [...q.slice(1, 7).map((x) => Number(x || 0)), Number((q[7] || "0").padEnd(6, "0")), q[8] ? zoneOf(q[8]) : null]); });
  cm_(DT, "strptime", ([c, s, f]) => { const v = { Y: 1900, m: 1, d: 1, H: 0, M: 0, S: 0, f: "0" }, ks = [], R = { Y: "\\d{4}", m: "\\d{1,2}", d: "\\d{1,2}", H: "\\d{1,2}", I: "\\d{1,2}", M: "\\d{1,2}", S: "\\d{1,2}", f: "\\d{1,6}", y: "\\d\\d", j: "\\d{1,3}", b: "[A-Za-z]{3}", B: "[A-Za-z]+", a: "[A-Za-z]{3}", A: "[A-Za-z]+", p: "[AaPp][Mm]", z: "Z|[+-]\\d\\d:?\\d\\d" }; f = f.replace("%T", "%H:%M:%S").replace("%F", "%Y-%m-%d"); let r = ""; for (let i = 0; i < f.length; i++) { if (f[i] === "%") { const q = f[++i]; if (q === "%") { r += "%"; continue; } if (!R[q] || q === "j") trap("the date format %" + q); ks.push(q); r += "(" + R[q] + ")"; } else r += /\s/.test(f[i]) ? "\\s+" : f[i].replace(/[\\^$.*+?()[\]{}|]/g, "\\$&"); } const g = new RegExp("^" + r + "$", "i").exec(s); if (!g) fail("ValueError", `time data ${repr(s)} does not match format ${repr(f)}`); ks.forEach((q, i) => { v[q] = g[i + 1]; }); const mi = (l, x) => l.findIndex((n) => n.toLowerCase().startsWith(x.toLowerCase())) + 1; if (v.b) v.m = mi(MON, v.b); if (v.B) v.m = mi(MON, v.B); if (v.y) v.Y = Number(v.y) + (Number(v.y) < 69 ? 2000 : 1900); if (v.I) v.H = (Number(v.I) % 12) + (/p/i.test(v.p || "") ? 12 : 0); return call(c, [Number(v.Y), Number(v.m), Number(v.d), Number(v.H), Number(v.M), Number(v.S), Number(v.f.padEnd(6, "0")), v.z ? zoneOf(v.z.toUpperCase()) : null]); });
  const TM = klass("datetime", "time", { __new__: ([t, ...a], k) => obj(t, { us: clock(...["hour", "minute", "second", "microsecond"].map((n, i) => arg(a, k, i, n, 0))), tz: arg(a, k, 4, "tzinfo", null) }), __init__: () => null, isoformat: ([o]) => hms(o.us), __str__: ([o]) => hms(o.us), strftime: ([o, f]) => fmt({ n: 693596, us: o.us }, f), __repr__: ([o]) => { const f = fields(o), l = [f[0], f[1]]; if (f[2] || f[3]) l.push(f[2]); if (f[3]) l.push(f[3]); return `datetime.time(${l.join(", ")})`; }, ...cmp((o) => o instanceof PyObj && o.c === TM, (o) => [0, o.us]) }, tprops);
  m.date = DT0; m.datetime = DT; m.time = TM; m.timedelta = TD; m.timezone = TZ; m.tzinfo = TZI; m.UTC = UTC; m.MINYEAR = 1; m.MAXYEAR = 9999;
});
{ const old = lazy.time; mod("time", (m) => { old(m); const st = ["tm_year", "tm_mon", "tm_mday", "tm_hour", "tm_min", "tm_sec", "tm_wday", "tm_yday", "tm_isdst"], mk = named("time.struct_time", st), of = (d, u) => { const g = (n) => (u ? d["getUTC" + n]() : d["get" + n]()), y = g("FullYear"); return mk([y, g("Month") + 1, g("Date"), g("Hours"), g("Minutes"), g("Seconds"), (g("Day") + 6) % 7, Math.round((Date.UTC(y, g("Month"), g("Date")) - Date.UTC(y, 0, 1)) / 86400000) + 1, 0]); }, at_ = (s) => new Date(s === undefined || s === null ? Date.now() : flo(s) * 1000); fn(m, { gmtime: ([s]) => of(at_(s), true), localtime: ([s]) => of(at_(s), false), strftime: ([f, t]) => { std("datetime"); const a = (t === undefined ? of(at_(), false) : t).a; return $.strftime(callm(call(lazy.datetime.date, [a[0], a[1], a[2]]), "toordinal", []), ((a[3] * 60 + a[4]) * 60 + a[5]) * 1e6, f); }, mktime: ([t]) => float(new Date(t.a[0], t.a[1] - 1, t.a[2], t.a[3], t.a[4], t.a[5]).getTime() / 1000) }); }); }
mod("argparse", (m) => {
  const NS = klass("argparse", "Namespace", { __init__: ([o], k) => { if (k) for (const [n, v] of k) o.d[n] = v; return null; }, __repr__: ([o]) => `Namespace(${Object.keys(o.d).map((n) => n + "=" + repr(o.d[n])).join(", ")})`, __contains__: ([o, n]) => o.d[n] !== undefined, __eq__: ([a, b]) => b instanceof PyObj && b.c === NS && eqv(nsDict(a.d), nsDict(b.d)) }), AE = klass("argparse", "ArgumentError", {}, null, [T.Exception]), AT = klass("argparse", "ArgumentTypeError", {}, null, [T.Exception]); AE.kind = AT.kind = "exc"; const SUP = "==SUPPRESS==";
  const err = (p, t) => { process.stderr.write(`${p.prog}: error: ${t}\n`); throw call(T.SystemExit, [2]); }, label = (a) => (a.flags.length ? a.flags.join("/") : a.meta || a.dest);
  const add = (p, a, k) => { const flags = a.filter((x) => x[0] === "-"), g = (n, d) => kwOf(k, n, d), act = g("action", "store"), o = { flags, act, nargs: g("nargs", null), type: g("type", null), choices: g("choices", null), req: truth(g("required", false)), konst: g("const", null), meta: g("metavar", null), def: g("default", undefined), dest: g("dest", null) }; if (typeof act !== "string") trap("a custom argparse action"); if (o.dest === null) { const l = flags.find((x) => x.startsWith("--")) || flags[0]; o.dest = flags.length ? l.replace(/^-+/, "").replace(/-/g, "_") : a[0]; } if (o.def === undefined) o.def = act === "store_true" ? false : act === "store_false" ? true : null; p.root.args.push(o); (p.own || (p.own = [])).push(o); return obj(T.object, { d: Object.assign(nul(), { dest: o.dest, default: o.def }) }); };
  const conv = (p, a, v) => { let r = v; if (a.type !== null) { try { r = call(a.type, [v]); } catch (e) { if (!(e instanceof PyObj)) throw e; if (isSub(e.c, AT)) err(p, `argument ${label(a)}: ${str(e)}`); if (!isSub(e.c, T.ValueError) && !isSub(e.c, T.TypeError)) throw e; err(p, `argument ${label(a)}: invalid ${str(get0(a.type, "__name__") || a.type)} value: ${repr(v)}`); } } if (a.choices !== null && !$.in_(r, a.choices)) err(p, `argument ${label(a)}: invalid choice: ${repr(r)} (choose from ${list(a.choices).map(typeof r === "string" ? str : repr).join(", ")})`); return r; };
  const parse = (p, argv, known, ns) => {
    ns = ns || new PyObj(NS); for (const a of p.args) if (a.def !== SUP && ns.d[a.dest] === undefined) ns.d[a.dest] = a.def; for (const n in p.defaults) if (ns.d[n] === undefined || p.args.some((a) => a.dest === n)) ns.d[n] = p.defaults[n]; const pos = p.args.filter((a) => !a.flags.length), extra = [], seen = new Set(), rest = []; let i = 0, raw_ = false; const opts = p.args.filter((a) => a.flags.length), isOpt = (s) => !raw_ && s.length > 1 && s[0] === "-" && !(/^-\d+(\.\d*)?$/.test(s) && !opts.some((o) => o.flags.some((f) => /^-\d/.test(f)))) && s.indexOf(" ") < 0;
    const sub_ = p.subs && p.args.find((a) => a.sub), need_ = (a, l) => (a.nargs === null || a.nargs === "?" ? l[0] : l), set = (a, l) => { seen.add(a); if (a.act === "append" || a.act === "extend") { const v = a.nargs === null ? [conv(p, a, l[0])] : l.map((x) => conv(p, a, x)); const old = ns.d[a.dest]; ns.d[a.dest] = (old === null || old === undefined ? [] : list(old).slice()).concat(a.act === "extend" || a.nargs === null ? v : [v]); return; } ns.d[a.dest] = a.nargs === "?" && !l.length ? a.konst : a.nargs === null || a.nargs === "?" ? conv(p, a, need_(a, l)) : l.map((x) => conv(p, a, x)); };
    const flush = () => { const min = (a) => (a.nargs === null || a.nargs === "+" || a.sub ? 1 : typeof a.nargs === "number" ? a.nargs : 0); while (pos.length) { const a = pos[0], later_ = pos.slice(1).reduce((s, x) => s + min(x), 0); if (a.sub) return; const have = rest.length - later_; if (have < min(a)) return; let n = a.nargs === null ? 1 : a.nargs === "?" ? Math.min(1, have) : typeof a.nargs === "number" ? a.nargs : have; pos.shift(); const l = rest.splice(0, n); if (!l.length && a.nargs !== "+") { if (a.nargs === "*" && ns.d[a.dest] === null) ns.d[a.dest] = []; seen.add(a); continue; } set(a, l); } };
    for (; i < argv.length; i++) { const s = argv[i]; if (s === "--" && !raw_) { raw_ = true; continue; } if (!isOpt(s)) { rest.push(s); if (sub_ && pos[0] === sub_ && rest.length) { const c = rest.shift(), q = p.subs[c]; if (!q) err(p, `argument ${sub_.dest === SUP ? "command" : sub_.meta || sub_.dest}: invalid choice: ${repr(c)} (choose from ${Object.keys(p.subs).join(", ")})`); if (sub_.dest !== SUP) ns.d[sub_.dest] = c; seen.add(sub_); pos.shift(); parse(q, argv.slice(i + 1), known, ns); i = argv.length; break; } if (pos.length && pos[0].nargs === null) flush(); continue; }
      let name = s, val; if (s.startsWith("--") && s.indexOf("=") > 0) { name = s.slice(0, s.indexOf("=")); val = s.slice(s.indexOf("=") + 1); } let a = opts.find((o) => o.flags.indexOf(name) >= 0); if (!a && s.startsWith("--")) { const c = opts.filter((o) => o.flags.some((f) => f.startsWith(name))); if (c.length === 1) a = c[0]; else if (c.length > 1) err(p, `ambiguous option: ${name} could match ${c.map((o) => o.flags.find((f) => f.startsWith(name))).join(", ")}`); } if (!a && s.length > 2 && s[1] !== "-") { a = opts.find((o) => o.flags.indexOf(s.slice(0, 2)) >= 0); if (a) { if (/^(store|append)$/.test(a.act)) val = s.slice(2).replace(/^=/, ""); else argv = [...argv.slice(0, i + 1), "-" + s.slice(2), ...argv.slice(i + 1)]; } } if (!a && (name === "-h" || name === "--help")) trap("the help text of argparse"); if (!a) { extra.push(s); continue; }
      seen.add(a); if (a.act === "store_true" || a.act === "store_false") ns.d[a.dest] = a.act === "store_true"; else if (a.act === "store_const") ns.d[a.dest] = a.konst; else if (a.act === "count") ns.d[a.dest] = (ns.d[a.dest] || 0) + 1; else if (a.act === "version") trap("argparse's version text"); else if (!/^(store|append|extend)$/.test(a.act)) trap("the argparse action " + a.act); else { const l = []; if (val !== undefined) l.push(val); else { const max = a.nargs === null || a.nargs === "?" ? 1 : typeof a.nargs === "number" ? a.nargs : Infinity; while (l.length < max && i + 1 < argv.length && !isOpt(argv[i + 1]) && argv[i + 1] !== "--") l.push(argv[++i]); if ((a.nargs === null || a.nargs === "+") && !l.length) err(p, `argument ${label(a)}: expected ${a.nargs === null ? "one argument" : "at least one argument"}`); if (typeof a.nargs === "number" && l.length < a.nargs) err(p, `argument ${label(a)}: expected ${a.nargs} argument${a.nargs === 1 ? "" : "s"}`); } set(a, l); } }
    flush(); for (const x of rest) extra.push(x); const lost = p.args.filter((a) => !seen.has(a) && (a.flags.length ? a.req : a.sub ? a.req : pos.indexOf(a) >= 0 && a.nargs !== "?" && a.nargs !== "*")); if (lost.length) err(p, "the following arguments are required: " + lost.map(label).join(", ")); for (const g of p.groups) { const on = g.own ? g.own.filter((a) => seen.has(a)) : []; if (on.length > 1) err(p, `argument ${label(on[1])}: not allowed with argument ${label(on[0])}`); if (g.req && !on.length) err(p, `one of the arguments ${(g.own || []).map((a) => a.flags.join("/") || a.dest).join(" ")} is required`); } for (const a of p.args) if (!seen.has(a) && typeof ns.d[a.dest] === "string" && ns.d[a.dest] === a.def && a.type !== null) ns.d[a.dest] = conv(p, a, a.def); if (extra.length && !known) err(p, "unrecognized arguments: " + extra.join(" ")); return known ? tuple([ns, extra]) : ns;
  };
  const args_ = (l) => (l === undefined || l === null ? process.argv.slice(2) : list(l).slice()), base_ = { add_argument: ([p, ...a], k) => add(p, a, k), add_argument_group: ([p]) => obj(GR, { root: p.root }), add_mutually_exclusive_group: ([p], k) => { const g = obj(GR, { root: p.root, req: truth(kwOf(k, "required", false)) }); p.root.groups.push(g); return g; }, set_defaults: ([p], k) => { for (const [n, v] of k || []) p.root.defaults[n] = v; return null; } }, GR = klass("argparse", "_ArgumentGroup", base_);
  const PA = klass("argparse", "ArgumentParser", { ...base_, __init__: ([p, ...a], k) => { p.root = p; p.args = []; p.groups = []; p.defaults = nul(); p.subs = null; const g = arg(a, k, 0, "prog", null); p.prog = g !== null ? g : str(std("sys").argv[0]).split(/[\\/]/).pop(); for (const q of list(kwOf(k, "parents", []))) p.args = p.args.concat(q.args); p.d.description = kwOf(k, "description", null); p.d.prog = p.prog; return null; }, parse_args: ([p, ...a], k) => parse(p, args_(arg(a, k, 0, "args")), false, arg(a, k, 1, "namespace", null)), parse_known_args: ([p, ...a], k) => parse(p, args_(arg(a, k, 0, "args")), true, arg(a, k, 1, "namespace", null)), error: ([p, t]) => err(p, t), exit: ([, c, t]) => { if (t) process.stderr.write(t); throw call(T.SystemExit, [c === undefined ? 0 : c]); }, print_help: () => trap("the help text of argparse"), print_usage: () => trap("the help text of argparse"), format_help: () => trap("the help text of argparse"), get_default: ([p, n]) => { const x = p.args.find((q) => q.dest === n); return x ? x.def : null; }, add_subparsers: ([p], k) => { p.subs = nul(); const dest = kwOf(k, "dest", null); p.args.push({ sub: true, flags: [], act: "", nargs: null, dest: dest === null ? SUP : dest, def: dest === null ? SUP : null, req: truth(kwOf(k, "required", false)), meta: kwOf(k, "metavar", null), type: null, choices: null }); return obj(SP, { p }); } }), SP = klass("argparse", "_SubParsersAction", { add_parser: ([s, n], k) => { const q = call(PA, [], new Map([["prog", s.p.prog + " " + n]])); s.p.subs[n] = q; for (const x of list(kwOf(k, "aliases", []))) s.p.subs[x] = q; return q; } });
  m.ArgumentParser = PA; m.Namespace = NS; m.ArgumentError = AE; m.ArgumentTypeError = AT; m.SUPPRESS = SUP; m.REMAINDER = "..."; m.OPTIONAL = "?"; m.ZERO_OR_MORE = "*"; m.ONE_OR_MORE = "+"; for (const n of ["HelpFormatter", "RawTextHelpFormatter", "RawDescriptionHelpFormatter", "ArgumentDefaultsHelpFormatter", "MetavarTypeHelpFormatter", "Action"]) m[n] = klass("argparse", n, {});
});
mod("hashlib", (m) => {
  const rl = (x, n) => (x << n) | (x >>> (32 - n)), pad_ = (a, big) => { const r = a.slice(), n = a.length * 8; r.push(128); while (r.length % 64 !== 56) r.push(0); const hi = Math.floor(n / 4294967296), lo = n >>> 0, w = (v) => [v >>> 24, (v >>> 16) & 255, (v >>> 8) & 255, v & 255]; return r.concat(big ? [...w(hi), ...w(lo)] : [...w(lo).reverse(), ...w(hi).reverse()]); }, frac = (x) => ((x - Math.floor(x)) * 4294967296) >>> 0, primes = []; for (let n = 2; primes.length < 64; n++) if (primes.every((p) => n % p)) primes.push(n);
  const K2 = primes.map((p) => frac(Math.cbrt(p))), H2 = primes.slice(0, 8).map((p) => frac(Math.sqrt(p))), be = (h) => h.reduce((r, v) => r.concat([v >>> 24, (v >>> 16) & 255, (v >>> 8) & 255, v & 255]), []), KM = []; for (let i = 0; i < 64; i++) KM.push(Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296) >>> 0);
  const F = { sha256: (a) => { const d = pad_(a, true), h = H2.slice(), w = []; for (let o = 0; o < d.length; o += 64) { for (let i = 0; i < 64; i++) { if (i < 16) w[i] = (d[o + i * 4] << 24) | (d[o + i * 4 + 1] << 16) | (d[o + i * 4 + 2] << 8) | d[o + i * 4 + 3]; else { const x = w[i - 15], y = w[i - 2]; w[i] = (w[i - 16] + (rl(x, 25) ^ rl(x, 14) ^ (x >>> 3)) + w[i - 7] + (rl(y, 15) ^ rl(y, 13) ^ (y >>> 10))) | 0; } } let [p, q, r, s, t, u, v, z] = h; for (let i = 0; i < 64; i++) { const x = (z + (rl(t, 26) ^ rl(t, 21) ^ rl(t, 7)) + ((t & u) ^ (~t & v)) + K2[i] + w[i]) | 0, y = ((rl(p, 30) ^ rl(p, 19) ^ rl(p, 10)) + ((p & q) ^ (p & r) ^ (q & r))) | 0; z = v; v = u; u = t; t = (s + x) | 0; s = r; r = q; q = p; p = (x + y) | 0; } [p, q, r, s, t, u, v, z].forEach((x, i) => { h[i] = (h[i] + x) | 0; }); } return be(h); },
    sha1: (a) => { const d = pad_(a, true), h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0], w = []; for (let o = 0; o < d.length; o += 64) { for (let i = 0; i < 80; i++) w[i] = i < 16 ? (d[o + i * 4] << 24) | (d[o + i * 4 + 1] << 16) | (d[o + i * 4 + 2] << 8) | d[o + i * 4 + 3] : rl(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1); let [p, q, r, s, t] = h; for (let i = 0; i < 80; i++) { const x = (rl(p, 5) + (i < 20 ? (q & r) | (~q & s) : i < 40 || i > 59 ? q ^ r ^ s : (q & r) | (q & s) | (r & s)) + t + [0x5a827999, 0x6ed9eba1, 0x8f1bbcdc, 0xca62c1d6][Math.floor(i / 20)] + w[i]) | 0; t = s; s = r; r = rl(q, 30); q = p; p = x; } [p, q, r, s, t].forEach((x, i) => { h[i] = (h[i] + x) | 0; }); } return be(h); },
    md5: (a) => { const d = pad_(a, false), h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476], S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21]; for (let o = 0; o < d.length; o += 64) { const w = []; for (let i = 0; i < 16; i++) w[i] = d[o + i * 4] | (d[o + i * 4 + 1] << 8) | (d[o + i * 4 + 2] << 16) | (d[o + i * 4 + 3] << 24); let [p, q, r, s] = h; for (let i = 0; i < 64; i++) { let f, g; if (i < 16) { f = (q & r) | (~q & s); g = i; } else if (i < 32) { f = (s & q) | (~s & r); g = (5 * i + 1) % 16; } else if (i < 48) { f = q ^ r ^ s; g = (3 * i + 5) % 16; } else { f = r ^ (q | ~s); g = (7 * i) % 16; } f = (f + p + KM[i] + w[g]) | 0; p = s; s = r; r = q; q = (q + rl(f, S[Math.floor(i / 16) * 4 + (i % 4)])) | 0; } [p, q, r, s].forEach((x, i) => { h[i] = (h[i] + x) | 0; }); } return h.reduce((r, v) => r.concat([v & 255, (v >>> 8) & 255, (v >>> 16) & 255, v >>> 24]), []); } };
  { const P = []; for (let n = 2; P.length < 80; n++) if (P.every((p) => n % p)) P.push(n); const M = 18446744073709551615n, root = (p, k) => { const n = BigInt(p) << BigInt(64 * k); let lo = 0n, hi = 1n << 69n; while (lo < hi) { const x = (lo + hi + 1n) / 2n; if (x ** BigInt(k) <= n) lo = x; else hi = x - 1n; } return lo & M; }, rr = (x, n) => ((x >> BigInt(n)) | (x << BigInt(64 - n))) & M; let K = null;
    const big = (start, size) => (a) => { K = K || P.map((p) => root(p, 3)); const d = a.slice(), bits = BigInt(a.length) * 8n; d.push(128); while (d.length % 128 !== 112) d.push(0); for (let i = 15; i >= 0; i--) d.push(Number((bits >> BigInt(8 * i)) & 255n)); let h = start(); for (let o = 0; o < d.length; o += 128) { const w = []; for (let i = 0; i < 80; i++) { if (i < 16) { let v = 0n; for (let j = 0; j < 8; j++) v = (v << 8n) | BigInt(d[o + 8 * i + j]); w.push(v); } else { const x = w[i - 15], y = w[i - 2]; w.push((w[i - 16] + (rr(x, 1) ^ rr(x, 8) ^ (x >> 7n)) + w[i - 7] + (rr(y, 19) ^ rr(y, 61) ^ (y >> 6n))) & M); } } let [p, q, r, s, t, u, v, z] = h; for (let i = 0; i < 80; i++) { const x = z + (rr(t, 14) ^ rr(t, 18) ^ rr(t, 41)) + ((t & u) ^ ((M ^ t) & v)) + K[i] + w[i], y = (rr(p, 28) ^ rr(p, 34) ^ rr(p, 39)) + ((p & q) ^ (p & r) ^ (q & r)); z = v; v = u; u = t; t = (s + x) & M; s = r; r = q; q = p; p = (x + y) & M; } h = [p, q, r, s, t, u, v, z].map((x, i) => (x + h[i]) & M); } const e = []; for (const x of h) for (let i = 7; i >= 0; i--) e.push(Number((x >> BigInt(8 * i)) & 255n)); return e.slice(0, size); };
    F.sha512 = big(() => P.slice(0, 8).map((p) => root(p, 2)), 64); F.sha384 = big(() => P.slice(8, 16).map((p) => root(p, 2)), 48); }
  $.digest = F;
  const H = klass("_hashlib", "HASH", { update: ([o, b]) => { o.b = o.b.concat(list(b)); return null; }, digest: ([o]) => new PyBytes(F[o.k](o.b)), hexdigest: ([o]) => T.bytes.d.hex([new PyBytes(F[o.k](o.b))]), copy: ([o]) => obj(H, { b: o.b, k: o.k }) }, { name: (o) => o.k, digest_size: (o) => F[o.k]([]).length, block_size: (o) => (o.k === "sha512" || o.k === "sha384" ? 128 : 64) }), mk = (n, b) => { if (b !== undefined && !(b instanceof PyBytes)) fail("TypeError", "Strings must be encoded before hashing"); return obj(H, { b: b === undefined ? [] : b.a.slice(), k: n }); }; for (const n in F) m[n] = bi(n, ([b]) => mk(n, b)); m.new = bi("new", ([n, b]) => (F[n] ? mk(n, b) : trap("hashlib." + n)));
});
mod("hmac", (m) => { std("hashlib"); fn(m, { new: ([k, b, h]) => { const f = $.digest[typeof h === "string" ? h : h && h.$b]; if (!f) trap("hmac with this digest"); let q = k.a.slice(); const z = f([]).length > 32 ? 128 : 64; if (q.length > z) q = f(q); while (q.length < z) q.push(0); const r = f(q.map((x) => x ^ 92).concat(f(q.map((x) => x ^ 54).concat(b.a)))); return obj(klass("hmac", "HMAC", { digest: () => new PyBytes(r), hexdigest: () => T.bytes.d.hex([new PyBytes(r)]) }), {}); }, compare_digest: ([a, b]) => eqv(a, b) }); });
mod("base64", (m) => { const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", enc = (b, x) => { const t = A + x, l = list(b); let r = ""; for (let i = 0; i < l.length; i += 3) { const n = (l[i] << 16) | ((l[i + 1] || 0) << 8) | (l[i + 2] || 0); r += t[n >> 18] + t[(n >> 12) & 63] + (i + 1 < l.length ? t[(n >> 6) & 63] : "=") + (i + 2 < l.length ? t[n & 63] : "="); } return unlatin(r); }, dec = (s, x) => { s = s instanceof PyBytes ? latin(s) : raw(s); const t = A + x; s = s.split("").filter((c) => t.indexOf(c) >= 0 || c === "=").join(""); if (s.length % 4) throw call(T.ValueError, ["Incorrect padding"]); const r = []; let v = 0, n = 0; for (const c of s) { if (c === "=") break; v = ((v << 6) | t.indexOf(c)) & 0xffffff; n += 6; if (n >= 8) { n -= 8; r.push((v >> n) & 255); } } return new PyBytes(r); }; fn(m, { b64encode: ([b]) => enc(b, "+/"), b64decode: ([b]) => dec(b, "+/"), standard_b64encode: ([b]) => enc(b, "+/"), standard_b64decode: ([b]) => dec(b, "+/"), urlsafe_b64encode: ([b]) => enc(b, "-_"), urlsafe_b64decode: ([b]) => dec(b, "-_"), b16encode: ([b]) => unlatin(T.bytes.d.hex([b]).toUpperCase()) }); });
mod("urllib", (m) => { sub(m, "parse", (s) => {
  const SAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~", q = (v, safe) => (v instanceof PyBytes ? v : encode(str(v), "utf-8", "strict")).a.map((n) => { const c = String.fromCharCode(n); return SAFE.indexOf(c) >= 0 || safe.indexOf(c) >= 0 ? c : "%" + n.toString(16).toUpperCase().padStart(2, "0"); }).join(""), qp = (v, safe) => q(v, (safe || "") + " ").replace(/ /g, "+"), uq = (t) => t.replace(/(?:%[0-9a-fA-F]{2})+/g, (x) => decode(x.slice(1).split("%").map((h) => parseInt(h, 16)), "utf-8", "replace"));
  const net = { hostname: (o) => { const h = o.a[1].split("@").pop(), g = /^\[([^\]]*)\]/.exec(h), v = g ? g[1] : h.split(":")[0]; return v ? v.toLowerCase() : null; }, port: (o) => { const g = /:(\d+)$/.exec(o.a[1]); return g ? Number(g[1]) : null; }, username: (o) => (o.a[1].indexOf("@") >= 0 ? o.a[1].split("@")[0].split(":")[0] : null), password: (o) => { const u = o.a[1].split("@"); return u.length > 1 && u[0].indexOf(":") >= 0 ? u[0].slice(u[0].indexOf(":") + 1) : null; } }, mkT = (n, f) => { const c = named(n, f), z = c([]).c; for (const x in net) z.d[x] = new PyProp(bi(x, ([o]) => net[x](o))); z.d.geturl = bi("geturl", ([o]) => un(o.a)); return c; }, PR = mkT("ParseResult", ["scheme", "netloc", "path", "params", "query", "fragment"]), SR = mkT("SplitResult", ["scheme", "netloc", "path", "query", "fragment"]);
  const cutU = (u, sch) => { let scheme = sch || "", net_ = "", query = "", frag = ""; u = str(u); const g = /^([A-Za-z][A-Za-z0-9+.-]*):/.exec(u); if (g) { scheme = g[1].toLowerCase(); u = u.slice(g[0].length); } if (u.startsWith("//")) { const e = u.slice(2).search(/[/?#]/); net_ = e < 0 ? u.slice(2) : u.slice(2, e + 2); u = e < 0 ? "" : u.slice(e + 2); } let i = u.indexOf("#"); if (i >= 0) { frag = u.slice(i + 1); u = u.slice(0, i); } i = u.indexOf("?"); if (i >= 0) { query = u.slice(i + 1); u = u.slice(0, i); } return [scheme, net_, u, query, frag]; }, un = (l) => { l = list(l); if (l.length === 6) l = [l[0], l[1], l[2] + (l[3] ? ";" + l[3] : ""), l[4], l[5]]; let u = l[2]; if (l[1] || u.startsWith("//")) u = "//" + l[1] + (u && u[0] !== "/" ? "/" : "") + u; if (l[0]) u = l[0] + ":" + u; if (l[3]) u += "?" + l[3]; if (l[4]) u += "#" + l[4]; return u; };
  const qsl = (t, blank) => str(t).split("&").filter((x) => x).map((x) => { const i = x.indexOf("="), v = i < 0 ? "" : x.slice(i + 1); return [uq((i < 0 ? x : x.slice(0, i)).replace(/\+/g, " ")), uq(v.replace(/\+/g, " "))]; }).filter((e) => blank || e[1]);
  fn(s, { quote: ([v, ...a], k) => q(v, arg(a, k, 0, "safe", "/")), quote_plus: ([v, ...a], k) => qp(v, arg(a, k, 0, "safe", "")), unquote: ([v]) => uq(v), unquote_plus: ([v]) => uq(v.replace(/\+/g, " ")), urlencode: ([o, ...a], k) => { const many = truth(arg(a, k, 0, "doseq", false)), r = []; for (const e of o instanceof PyDict ? pairs(o) : list(o).map(list)) { if (many && (Array.isArray(e[1]) || e[1] instanceof PyTuple)) for (const v of list(e[1])) r.push(qp(e[0]) + "=" + qp(v)); else r.push(qp(e[0]) + "=" + qp(e[1])); } return r.join("&"); }, urlparse: ([u, z]) => { const [a, b, p, c, d] = cutU(u, z), i = p.indexOf(";", p.lastIndexOf("/") + 1); return PR([a, b, i < 0 ? p : p.slice(0, i), i < 0 ? "" : p.slice(i + 1), c, d]); }, urlsplit: ([u, z]) => SR(cutU(u, z)), urlunparse: ([l]) => un(l), urlunsplit: ([l]) => un(l), parse_qsl: ([t, ...a], k) => qsl(t, truth(arg(a, k, 0, "keep_blank_values", false))).map((e) => tuple(e)), parse_qs: ([t, ...a], k) => { const d = new PyDict(); for (const [n, v] of qsl(t, truth(arg(a, k, 0, "keep_blank_values", false)))) { const l = dictGet(d, n); if (l) l.push(v); else dictSet(d, n, [v]); } return d; },
    urljoin: ([b, u]) => { if (!b) return u; if (!u) return b; const x = cutU(b), y = cutU(u, x[0]); if (y[0] !== x[0]) return u; if (y[1]) return un(y); if (!y[2]) return un([x[0], x[1], x[2], y[3] || x[3], y[4]]); let p = y[2][0] === "/" ? y[2] : x[2].slice(0, x[2].lastIndexOf("/") + 1) + y[2]; if (p[0] !== "/" && x[1]) p = "/" + p; const o = [], z = p.split("/"); z.forEach((w, i) => { if (w === "..") { if (o.length > 1) o.pop(); if (i === z.length - 1) o.push(""); } else if (w === ".") { if (i === z.length - 1) o.push(""); } else o.push(w); }); return un([x[0], x[1], o.join("/"), y[3], y[4]]); } }); }); sub(m, "error", (s) => { s.URLError = klass("urllib.error", "URLError", { __init__: ([e, r]) => { e.d.reason = r; e.d.args = tuple([r]); return null; }, __str__: ([e]) => `<urlopen error ${str(e.d.reason)}>` }, null, [T.OSError]); s.URLError.kind = "exc"; s.HTTPError = klass("urllib.error", "HTTPError", {}, null, [s.URLError]); s.HTTPError.kind = "exc"; }); });
mod("uuid", (m) => { const U = klass("uuid", "UUID", { __new__: ([t, s], k) => { const h = (s !== undefined ? s : kwOf(k, "hex", "")).replace(/urn:|uuid:|[{}-]/g, "").toLowerCase(); if (!/^[0-9a-f]{32}$/.test(h)) fail("ValueError", "badly formed hexadecimal UUID string"); return obj(t, { h }); }, __init__: () => null, __str__: ([o]) => o.h.replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-"), __repr__: ([o]) => `UUID('${str(o)}')`, __eq__: ([a, b]) => (b instanceof PyObj && b.c === U ? a.h === b.h : NotImplemented), __hash__: ([o]) => hashText(o.h) }, { hex: (o) => o.h, int: (o) => norm(BigInt("0x" + o.h)), bytes: (o) => new PyBytes(o.h.match(/../g).map((x) => parseInt(x, 16))), urn: (o) => "urn:uuid:" + str(o), version: (o) => parseInt(o.h[12], 16) }); m.UUID = U; const ns = (n) => obj(U, { h: `6ba7b81${n}9dad11d180b400c04fd430c8` }), by = (F, v) => ([n, t]) => { std("hashlib"); const d = $.digest[F]([...n.h.match(/../g).map((x) => parseInt(x, 16)), ...(t instanceof PyBytes ? t.a : T.str.d.encode([t]).a)]).slice(0, 16); d[6] = (d[6] & 15) | (v << 4); d[8] = (d[8] & 63) | 128; return obj(U, { h: d.map((x) => x.toString(16).padStart(2, "0")).join("") }); }; m.NAMESPACE_DNS = ns(0); m.NAMESPACE_URL = ns(1); m.NAMESPACE_OID = ns(2); m.NAMESPACE_X500 = ns(4); fn(m, { uuid3: by("md5", 3), uuid5: by("sha1", 5), uuid4: () => { let h = ""; for (let i = 0; i < 32; i++) h += i === 12 ? "4" : (i === 16 ? 8 + Math.floor(Math.random() * 4) : Math.floor(Math.random() * 16)).toString(16); return obj(U, { h }); } }); });
mod("secrets", (m) => fn(m, { randbelow: ([n]) => { if (n <= 0) fail("ValueError", "Upper bound must be positive."); return Math.floor(Math.random() * Number(n)); }, choice: ([l]) => { const d = list(l); if (!d.length) fail("IndexError", "Cannot choose from an empty sequence"); return d[Math.floor(Math.random() * d.length)]; }, token_bytes: ([n]) => new PyBytes(Array.from({ length: n === undefined || n === null ? 32 : n }, () => Math.floor(Math.random() * 256))), token_urlsafe: ([n]) => { const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"; let r = ""; for (let i = 0; i < Math.ceil((n === undefined || n === null ? 32 : n) * 4 / 3); i++) r += A[Math.floor(Math.random() * 64)]; return r; }, compare_digest: ([a, b]) => $.eq(a, b), token_hex: ([n]) => { let h = ""; for (let i = 0; i < 2 * (n === undefined || n === null ? 32 : n); i++) h += Math.floor(Math.random() * 16).toString(16); return h; } }));
mod("inspect", (m) => { fn(m, { isfunction: ([f]) => typeof f === "function" && f.$b === undefined, isclass: ([c]) => c instanceof PyType, ismethod: ([f]) => f instanceof PyMeth, isbuiltin: ([f]) => typeof f === "function" && f.$b !== undefined, iscoroutinefunction: ([f]) => { if (f instanceof PyMeth) f = f.f; return typeof f === "function" && !!f.$s && f.$s.g === "a"; }, isawaitable: ([o]) => o instanceof PyGen && o.kind === "coroutine", iscoroutine: ([o]) => o instanceof PyGen && o.kind === "coroutine", isgeneratorfunction: ([f]) => typeof f === "function" && !!f.$s && f.$s.g === "g", isgenerator: ([o]) => o instanceof PyGen && o.kind === "generator", getdoc: ([o]) => get0(o, "__doc__") || null, isabstract: ([c]) => c instanceof PyType && abstracts(c).length > 0 }); });
mod("platform", (m) => fn(m, { system: () => ({ win32: "Windows", linux: "Linux", darwin: "Darwin" }[process.platform] || trap("this platform")), python_version: () => "3.13.0", python_implementation: () => "CPython" }));
mod("csv", (m) => { const row = (l, q) => l.map((v) => { const s = v === null ? "" : str(v); return /["\r\n]/.test(s) || s.indexOf(q) >= 0 || (l.length === 1 && s === "") ? '"' + s.replace(/"/g, '""') + '"' : s; }).join(q); const opt = (k) => { if (k) for (const [n, v] of k) if (n !== "delimiter" && !(n === "lineterminator") && n !== "fieldnames" && !(n === "quotechar" && v === '"') && !(n === "dialect" && v === "excel")) trap("the csv option " + n); return [kwOf(k, "delimiter", ","), kwOf(k, "lineterminator", "\r\n")]; };
  const read = (it, q) => { const src = iter(it); return lazyIter(() => { let s = src.next(); if (s === END) return END; const r = []; let c = "", i = 0, quoted = false, any = false; for (;;) { if (i >= s.length) { if (quoted) { const n = src.next(); if (n !== END) { s = n; i = 0; continue; } } break; } const x = s[i]; if (quoted) { if (x === '"') { if (s[i + 1] === '"') { c += '"'; i++; } else quoted = false; } else c += x; } else if (x === '"' && c === "") { quoted = true; any = true; } else if (x === q) { r.push(c); c = ""; any = true; } else if (x === "\n" || x === "\r") break; else { c += x; any = true; } i++; } if (any) r.push(c); return r; }); };
  const W = klass("_csv", "writer", { writerow: ([w, l]) => callm(w.f, "write", [row(list(l), w.q) + w.t]), writerows: ([w, l]) => { for (const x of list(l)) callm(w.f, "write", [row(list(x), w.q) + w.t]); return null; } }), DW = klass("csv", "DictWriter", { __init__: ([w, f, ...a], k) => { const [q, t] = opt(k); w.w = obj(W, { f, q, t }); w.n = w.d.fieldnames = list(arg(a, k, 0, "fieldnames")); return null; }, writeheader: ([w]) => callm(w.w, "writerow", [w.n]), writerow: ([w, d]) => { for (const [k] of pairs(d)) if (seqIndex(w.n, k) < 0) fail("ValueError", "dict contains fields not in fieldnames: " + repr(k)); return callm(w.w, "writerow", [w.n.map((n) => { const v = dictGet(d, n); return v === undefined ? "" : v; })]); }, writerows: ([w, l]) => { for (const d of list(l)) callm(w, "writerow", [d]); return null; } });
  const DR = klass("csv", "DictReader", { __init__: ([r, f, ...a], k) => { r.it = read(f, opt(k)[0]); const n = arg(a, k, 0, "fieldnames", null); r.n = n === null ? null : list(n); return null; }, __next__: ([r]) => { heads(r); let l; do { l = r.it.next(); if (l === END) return stop(END, null); } while (!l.length); if (l.length > r.n.length) trap("a csv row longer than its header"); return dict(r.n.map((n, i) => [n, i < l.length ? l[i] : null])); } }, { fieldnames: (r) => heads(r) }), heads = (r) => { if (r.n === null) { const l = r.it.next(); r.n = l === END ? [] : l; } return r.n; }; DR.d.__iter__ = $.def("__iter__", { p: ["r"] }, (r) => r, null);
  m.DictReader = DR; m.DictWriter = DW; fn(m, { reader: ([f], k) => read(f, opt(k)[0]), writer: ([f], k) => { const [q, t] = opt(k); return obj(W, { f, q, t }); } }); m.QUOTE_MINIMAL = 0; m.QUOTE_ALL = 1; });
mod("struct", (m) => {
  const E = klass("struct", "error", {}, null, [T.Exception]); E.kind = "exc"; m.error = E; const bad = (t) => { throw call(E, [t]); }, SZ = { x: 1, c: 1, b: 1, B: 1, "?": 1, h: 2, H: 2, i: 4, I: 4, l: 4, L: 4, q: 8, Q: 8, e: 2, f: 4, d: 8, s: 1, p: 1 };
  const plan = (f) => { f = f instanceof PyBytes ? latin(f) : f; const o = /^[@=<>!]/.test(f) ? f[0] : "@", l = []; let at_ = 0; const re = /(\d*)([a-zA-Z?])/g, body = f.replace(/^[@=<>!]/, "").replace(/\s/g, ""); if (!/^(\d*[a-zA-Z?])*$/.test(body)) bad("bad char in struct format"); for (let q; (q = re.exec(body));) { const c = q[2], n = q[1] === "" ? 1 : Number(q[1]), z = SZ[c]; if (!z || c === "e" || c === "p") trap("the struct format " + c); if (o === "@" && c !== "s") while (at_ % z) { l.push(["x", 1]); at_++; } if (c === "s") l.push([c, n]); else for (let i = 0; i < n; i++) l.push([c, z]); at_ += n * z; } return [o === ">" || o === "!", l, at_]; };
  const fl = (v, z) => { if (v !== v) return z === 4 ? 0x7fc00000n : 0x7ff8000000000000n; const mb = z === 4 ? 23 : 52, bias = z === 4 ? 127 : 1023, s = v < 0 || Object.is(v, -0) ? 1n : 0n; v = Math.abs(v); let e = 0, q = 0; if (!isFinite(v)) e = 2 * bias + 1; else if (v > 0) { let x = Math.floor(Math.log2(v)); if (Math.pow(2, x) > v) x--; if (v / Math.pow(2, x) >= 2) x++; x = Math.max(x, 1 - bias); q = v / Math.pow(2, x) * Math.pow(2, mb); const w = Math.floor(q), r = q - w; q = r > 0.5 || (r === 0.5 && w % 2) ? w + 1 : w; e = x + bias; if (q < Math.pow(2, mb)) e = 0; else { if (q >= Math.pow(2, mb + 1)) { q /= 2; e++; } if (e > 2 * bias) { if (z === 4) fail("OverflowError", "float too large to pack with f format"); } q -= Math.pow(2, mb); } } const S = 2n ** BigInt(mb); return (s * BigInt(2 * bias + 2) + BigInt(e)) * S + BigInt(q); }, uf = (n, z) => { const mb = z === 4 ? 23 : 52, bias = z === 4 ? 127 : 1023, S = 2n ** BigInt(mb), q = Number(n % S), t = n / S, e = Number(t % BigInt(2 * bias + 2)), s = t / BigInt(2 * bias + 2) ? -1 : 1; if (e === 2 * bias + 1) return q ? NaN : s * Infinity; return e ? s * (1 + q / Math.pow(2, mb)) * Math.pow(2, e - bias) : s * q * Math.pow(2, 1 - bias - mb); };
  const pack = (f, a) => { const [big, l] = plan(f), r = []; let i = 0; for (const [c, z] of l) { if (c === "x") { r.push(0); continue; } if (i >= a.length) bad(`pack expected ${l.filter((x) => x[0] !== "x").length} items for packing (got ${a.length})`); const v = a[i++]; if (c === "s") { for (let j = 0; j < z; j++) r.push(j < v.a.length ? v.a[j] : 0); continue; } if (c === "c") { r.push(v.a[0]); continue; } let n; if (c === "f" || c === "d") n = fl(flo(v), z); else if (c === "?") n = truth(v) ? 1n : 0n; else { if (!isInt(raw(v))) bad("required argument is not an integer"); n = BigInt(raw(v)); const sg = c === c.toLowerCase(), h = 2n ** BigInt(z * 8), lo = sg ? -h / 2n : 0n, hi = sg ? h / 2n : h; if (n < lo || n >= hi) bad(`'${c}' format requires ${lo} <= number <= ${hi - 1n}`); if (n < 0n) n += h; } const b = []; for (let j = 0; j < z; j++) { b.push(Number(n % 256n)); n /= 256n; } if (big) b.reverse(); for (const x of b) r.push(x); } if (i < a.length) bad(`pack expected ${i} items for packing (got ${a.length})`); return new PyBytes(r); };
  const unpack = (f, b, from, exact) => { const [big, l, size] = plan(f), d = list(b); if (exact ? d.length !== size : d.length - from < size) bad(exact ? `unpack requires a buffer of ${size} bytes` : `unpack_from requires a buffer of at least ${size + from} bytes for unpacking ${size} bytes at offset ${from} (actual buffer size is ${d.length})`); const r = []; let i = from; for (const [c, z] of l) { const p = d.slice(i, i + z); i += z; if (c === "x") continue; if (c === "s" || c === "c") { r.push(new PyBytes(p)); continue; } if (!big) p.reverse(); let n = 0n; for (const x of p) n = n * 256n + BigInt(x); if (c === "f" || c === "d") r.push(float(uf(n, z))); else if (c === "?") r.push(n !== 0n); else { if (c === c.toLowerCase() && p[0] > 127) n -= 2n ** BigInt(z * 8); r.push(norm(n)); } } return tuple(r); };
  const API = { pack: ([f, ...a]) => pack(f, a), unpack: ([f, b]) => unpack(f, b, 0, true), unpack_from: ([f, b, ...a], k) => unpack(f, b, arg(a, k, 0, "offset", 0), false), calcsize: ([f]) => plan(f)[2], iter_unpack: ([f, b]) => { const z = plan(f)[2], d = list(b), r = []; for (let i = 0; i < d.length; i += z) r.push(unpack(f, new PyBytes(d.slice(i, i + z)), 0, true)); return fromArray(r); } }; fn(m, API);
  m.Struct = klass("struct", "Struct", { __init__: ([o, f]) => { o.d.format = f; return null; }, pack: ([o, ...a]) => pack(o.d.format, a), unpack: ([o, b]) => unpack(o.d.format, b, 0, true), unpack_from: ([o, b, ...a], k) => unpack(o.d.format, b, arg(a, k, 0, "offset", 0), false) }, { size: (o) => plan(o.d.format)[2] });
});
mod("binascii", (m) => { m.Error = T.ValueError; fn(m, { hexlify: ([b]) => T.str.d.encode([T.bytes.d.hex([b])]), b2a_hex: ([b]) => T.str.d.encode([T.bytes.d.hex([b])]), unhexlify: ([s]) => get(T.bytes, "fromhex")([s instanceof PyBytes ? latin(s) : s]), crc32: () => trap("binascii.crc32") }); });
/* ---- start ---- */
function trace(e) { let r = ""; const c = e.d.__cause__ || (!e.d.__suppress_context__ && e.d.__context__); if (c) r += trace(c) + (e.d.__cause__ ? "\nThe above exception was the direct cause of the following exception:\n\n" : "\nDuring handling of the above exception, another exception occurred:\n\n"); const t = str(e), n = T[e.c.name] === e.c && $.b[e.c.name] ? e.c.name : typeText(e.c); return r + "Traceback (most recent call last):\n" + n + (t ? ": " + t : "") + "\n"; }
$.main = (name, load) => {
  $.entry = name;
  try { load(); } catch (e0) {
    let e = e0; if (!(e instanceof PyObj)) { try { e = $.caught(e); } catch (x) { throw x; } }
    if (isSub(e.c, T.SystemExit)) { const c = e.d.code; if (c === null) process.exit(0); if (isInt(c)) process.exit(Number(c) & 255); process.stderr.write(str(c) + "\n"); process.exit(1); }
    process.stderr.write(trace(e)); process.exit(1);
  }
};
{ const Z = T.complex, mk = (re, im) => obj(Z, { re, im }), part = (v) => { const x = raw(v); return x instanceof PyObj && isSub(x.c, Z) ? x : isInt(x) || typeof x === "boolean" ? mk(Number(x), 0) : x instanceof PyFloat ? mk(x.v, 0) : null; }, two = (f) => [([a, b]) => { b = part(b); return b === null ? NotImplemented : f(a, b); }, ([a, b]) => { b = part(b); return b === null ? NotImplemented : f(b, a); }], show = (v) => { const t = repr(float(v)); return t.endsWith(".0") ? t.slice(0, -2) : t; };
  const div = (a, b) => { if (b.re === 0 && b.im === 0) fail("ZeroDivisionError", "division by zero"); if (Math.abs(b.re) >= Math.abs(b.im)) { const r = b.im / b.re, d = b.re + b.im * r; return mk((a.re + a.im * r) / d, (a.im - a.re * r) / d); } const r = b.re / b.im, d = b.re * r + b.im; return mk((a.re * r + a.im) / d, (a.im * r - a.re) / d); }, mul = (a, b) => mk(a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re);
  const M = { __new__: ([, a, b]) => { if (typeof a === "string") trap("complex numbers read from text"); const x = a === undefined ? mk(0, 0) : part(a), y = b === undefined ? null : part(b); if (x === null || (b !== undefined && y === null)) fail("TypeError", "complex() argument must be a string or a number"); return y === null ? x : mk(x.re - y.im, x.im + y.re); }, __init__: () => null, __neg__: ([a]) => mk(-a.re, -a.im), __pos__: ([a]) => a, __abs__: ([a]) => float(Math.hypot(a.re, a.im)), __bool__: ([a]) => a.re !== 0 || a.im !== 0, __eq__: ([a, b]) => { b = part(b); return b === null ? NotImplemented : a.re === b.re && a.im === b.im; }, __hash__: ([a]) => (a.im === 0 ? $.b.hash([float(a.re)]) : trap("the hash of a complex number")), conjugate: ([a]) => mk(a.re, -a.im), __pow__: ([a, n]) => { if (!isInt(n) || Math.abs(n) > 100) trap("this power of a complex number"); let r = mk(1, 0), x = a, k = Math.abs(n); while (k) { if (k & 1) r = mul(r, x); k >>= 1; if (k) x = mul(x, x); } return n < 0 ? div(mk(1, 0), r) : r; }, __repr__: ([a]) => { const g = a.im < 0 || Object.is(a.im, -0) ? "-" : "+", t = show(Math.abs(a.im)) + "j"; return a.re === 0 && !Object.is(a.re, -0) ? (g === "-" ? "-" : "") + t : `(${show(a.re)}${g}${t})`; }, __format__: ([a, f]) => (f === "" ? str(a) : trap("a formatted complex number")) };
  [["add", (a, b) => mk(a.re + b.re, a.im + b.im)], ["sub", (a, b) => mk(a.re - b.re, a.im - b.im)], ["mul", mul], ["truediv", div]].forEach(([n, f]) => { [M[`__${n}__`], M[`__r${n}__`]] = two(f); }); for (const k in M) { Z.d[k] = bi(k, M[k]); M[k].$k = true; } M.__str__ = M.__repr__; Z.d.__str__ = Z.d.__repr__; Z.d.real = new PyProp(bi("real", ([a]) => float(a.re))); Z.d.imag = new PyProp(bi("imag", ([a]) => float(a.im))); $.b.complex = Z; $.cx = (im) => mk(0, im); }
{ const V = klass("builtins", "memoryview", { __new__: ([t, b]) => { if (b instanceof PyObj && b.c === t) return obj(t, { b: b.b, at: b.at, n: b.n }); if (!(b instanceof PyBytes)) fail("TypeError", `memoryview: a bytes-like object is required, not '${typeOf(b).name}'`); return obj(t, { b, at: 0, n: b.a.length }); }, __init__: () => null, __len__: ([o]) => o.n, __getitem__: ([o, i]) => { if (isInt(i)) { if (i < 0) i += o.n; if (i < 0 || i >= o.n) fail("IndexError", "index out of bounds on dimension 1"); return o.b.a[o.at + i]; } const [a, b, s] = list(T.slice.d.indices([i, o.n])); if (s !== 1) trap("a memoryview with a step"); return obj(V, { b: o.b, at: o.at + a, n: Math.max(0, b - a) }); }, __setitem__: ([o, i, v]) => { if (typeOf(o.b) !== T.bytearray) fail("TypeError", "cannot modify read-only memory"); if (isInt(i)) { if (i < 0) i += o.n; if (i < 0 || i >= o.n) fail("IndexError", "index out of bounds on dimension 1"); o.b.a[o.at + i] = v; return null; } const [a, b, s] = list(T.slice.d.indices([i, o.n])), l = bytesOf(v); if (s !== 1) trap("a memoryview with a step"); if (l.length !== Math.max(0, b - a)) fail("ValueError", "memoryview assignment: lvalue and rvalue have different structures"); l.forEach((x, k) => { o.b.a[o.at + a + k] = x; }); return null; }, __iter__: ([o]) => fromArray(o.b.a.slice(o.at, o.at + o.n)), __eq__: ([o, x]) => { if (!(x instanceof PyBytes) && !(x instanceof PyObj && x.c === V)) return NotImplemented; const a = bytesOf(o), b = bytesOf(x); return a.length === b.length && a.every((y, i) => y === b[i]); }, tobytes: ([o]) => new PyBytes(bytesOf(o)), tolist: ([o]) => bytesOf(o), hex: ([o]) => T.bytes.d.hex([new PyBytes(bytesOf(o))]), release: () => null, __enter__: ([o]) => o, __exit__: () => null }, { nbytes: (o) => o.n, itemsize: () => 1, format: () => "B", readonly: (o) => typeOf(o.b) !== T.bytearray, obj: (o) => o.b, ndim: () => 1, shape: (o) => tuple([o.n]) }); const bytesOf = (o) => (o instanceof PyBytes ? o.a.slice() : o instanceof PyObj && o.c === V ? o.b.a.slice(o.at, o.at + o.n) : list(o)); $.b.memoryview = V; }
$.names = Object.keys($.b);
