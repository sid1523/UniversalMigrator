"use strict";
/* Printers from the statement tree of lower.cjs to C, C++, Java, C#, Rust and Python. */
const { fold } = require("./lower.cjs");

const BOOL_OPS = new Set(["lt", "le", "gt", "ge", "eq", "ne", "seq", "sne", "not", "instanceOf", "hasProp", "nullish", "isUndef", "del"]);
// Operations that cannot throw, so that the flat backends need no check behind them.
const CALM = new Set(["seq", "sne", "not", "nullish", "isUndef", "obj", "arr", "fn", "cget", "typeof", "push", "put", "defGet", "defSet", "arguments", "callee", "missing", "forNext", "globalOr"]);

const WORDS = {
  java: "abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while true false null var record yield sealed permits Object String Js Double Boolean Math System",
  csharp: "abstract as base bool break byte case catch char checked class const continue decimal default delegate do double else enum event explicit extern false finally fixed float for foreach goto if implicit in int interface internal is lock long namespace new null object operator out override params private protected public readonly ref return sbyte sealed short sizeof stackalloc static string struct switch this throw true try typeof uint ulong unchecked unsafe ushort using virtual void volatile while var dynamic await async record Js Object String Math System value when where yield",
  c: "auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool true false NULL asm class delete explicit export friend mutable namespace new operator private protected public template this throw try catch typename using virtual wchar_t char8_t char16_t char32_t and or not xor bitand bitor compl and_eq or_eq xor_eq not_eq constexpr decltype noexcept nullptr static_assert thread_local alignas alignof const_cast static_cast dynamic_cast reinterpret_cast typeid main errno stdin stdout stderr assert concept requires co_await co_return co_yield near far small interface unix linux isnan isinf signbit isfinite INFINITY NAN EOF signal environ timezone daylight tzname min max index y0 y1 j0 j1 yn jn Val Fn",
  rust: "as break const continue crate else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while async await dyn abstract become box do final macro override priv typeof unsized virtual yield try union gen js Val Rc None Some Ok Err Vec String Box",
  python: "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case type js print self range len str int float list dict object set",
};
const RESERVED = Object.fromEntries(Object.entries(WORDS).map(([k, v]) => [k, new Set(v.split(" "))]));
RESERVED.cpp = RESERVED.c;

function ident(name, lang) {
  let s = "";
  for (const ch of name) s += /[A-Za-z0-9_]/.test(ch) ? ch : ch === "$" ? "S_" : "u" + ch.codePointAt(0).toString(16) + "_";
  if (!s || /^[0-9]/.test(s) || s.startsWith("_") || s === "u") s = "v" + s;
  return RESERVED[lang].has(s) ? s + "_" : s;
}

const hex4 = (c) => c.toString(16).padStart(4, "0");
function quote(s) { // Java, C#
  let r = '"';
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c === 34) r += '\\"'; else if (c === 92) r += "\\\\"; else if (c === 10) r += "\\n"; else if (c === 13) r += "\\r"; else if (c === 9) r += "\\t";
    else if (c < 32 || c > 126) r += "\\u" + hex4(c); else r += s[i];
  }
  return r + '"';
}
function pyQuote(s) { return quote(s); }

class Names {
  constructor(lang) { this.lang = lang; this.used = new Set(); this.map = new Map(); }
  of(key, wanted) {
    let r = this.map.get(key);
    if (r) return r;
    const base = ident(wanted, this.lang);
    r = base;
    for (let i = 2; this.used.has(this.norm(r)); i++) r = base + "_" + i;
    this.used.add(this.norm(r)); this.map.set(key, r);
    return r;
  }
  norm(s) { return s; }
}

class Printer {
  constructor(lang) { this.lang = lang; this.ind = 0; this.out = []; }
  w(s) { this.out.push("    ".repeat(this.ind) + s); }
  ref(v) { return this.names.of(v, v.name); }
  begin(f) { this.names = new Names(this.lang); this.f = f; this.ctx = []; }
}

/* ---------- languages with exceptions and evaluation from left to right ---------- */
class Nested extends Printer {
  e(x) {
    switch (x.k) {
      case "undef": return this.UNDEF;
      case "null": return this.NULL;
      case "bool": return x.v ? this.TRUE : this.FALSE;
      case "num": return this.num(x.v);
      case "str": return this.str(x.v);
      case "hole": return this.R + "HOLE";
      case "self": return "_self";
      case "loc": return this.ref(x.v);
      case "tmp": return "_t" + x.n;
      case "cell": return this.ref(x.v);
      case "op": return this.op(x);
    }
    throw new Error(x.k);
  }
  op(x) {
    if (x.op === "cget") return this.cell(this.ref(x.a[0].v));
    if (x.op === "fn") return this.closure(x);
    if (x.op === "arguments") return `${this.R}arguments(_a)`;
    if (x.op === "callee") return "_fn";
    if (x.op === "not") return this.boolExpr(x);
    return `${this.R}${this.opName(x.op)}(${x.a.map((a) => this.e(a)).join(", ")})`;
  }
  opName(n) { return n; }
  boolExpr(x) { return this.cond(x); }
  cond(x) {
    if (x.k === "upto") return this.upto(x);
    if (x.k === "bool") return x.v ? this.R + "T" : `${this.NOT}${this.R}T`;
    if (x.k === "op" && x.op === "not") return `${this.NOT}${this.atom(this.cond(x.a[0]))}`;
    if (x.k === "op" && BOOL_OPS.has(x.op)) return this.e(x);
    return `${this.R}truthy(${this.e(x)})`;
  }
  atom(s) { return s; }
}

class Braces extends Nested {
  constructor(lang) { super(lang); this.R = "Js."; this.TRUE = "true"; this.FALSE = "false"; this.NOT = "!"; }
  atom(s) { return s.startsWith("!") ? s : s; }
  str(s) {
    if (s.length > 16000) { const parts = []; for (let i = 0; i < s.length; i += 16000) parts.push(quote(s.slice(i, i + 16000))); return `Js.cat(${parts.join(", ")})`; }
    return quote(s);
  }
  num(v) {
    if (Number.isNaN(v)) return this.NAN;
    if (v === Infinity) return this.INF;
    if (v === -Infinity) return "-" + this.INF;
    if (Object.is(v, -0)) return "-0.0";
    let s = String(v);
    return /[.e]/.test(s) ? (s.includes("e") && !s.includes(".") ? s.replace("e", ".0e") : s).replace("e+", "e") : s + ".0";
  }
  cell(n) { return n + "[0]"; }
  upto(x) { return `Js.upto(_t${x.t.n}, ${x.i})`; }
  fnBody(f, name) {
    this.begin(f);
    for (const n of ["_t", "_fn", "_self", "_a"]) this.names.used.add(n);
    const O = this.O;
    this.w(`${this.VIS} ${O} ${name}(Js.Fn _fn, ${O} _self, ${O}[] _a) {`);
    this.ind++;
    if (f.sloppyThis) this.w("_self = Js.sloppy(_self);");
    f.env.forEach((v, i) => this.w(`${O}[] ${this.ref(v)} = _fn.env[${i}];`));
    f.params.forEach((v, i) => this.w(v.cell ? `${O}[] ${this.ref(v)} = {Js.arg(_a, ${i})};` : `${O} ${this.ref(v)} = Js.arg(_a, ${i});`));
    for (const v of f.locals) this.w(v.cell ? `${O}[] ${this.ref(v)} = {${this.UNDEF}};` : `${O} ${this.ref(v)} = ${this.UNDEF};`);
    this.list(fold(f.body));
    const last = f.body[f.body.length - 1];
    this.w(`return ${this.UNDEF};`);
    this.ind--;
    this.w("}");
  }
  list(l) { for (const s of l) this.s(s); }
  s(s) {
    const O = this.O;
    switch (s.s) {
      case "let": return this.w(`${O} _t${s.t.n} = ${this.e(s.e)};`);
      case "var": return this.w(`${O} _t${s.t.n} = ${this.UNDEF};`);
      case "tset": return this.w(`_t${s.t.n} = ${this.e(s.e)};`);
      case "set": return this.w(`${this.ref(s.v)} = ${this.e(s.e)};`);
      case "cset": return this.w(`${this.cell(this.ref(s.v))} = ${this.e(s.e)};`);
      case "declare": return this.w(s.v.cell ? `${O}[] ${this.ref(s.v)} = {${this.e(s.e)}};` : `${O} ${this.ref(s.v)} = ${this.e(s.e)};`);
      case "do": if (s.e.k === "op" && s.e.op !== "cget" && s.e.op !== "callee" && s.e.op !== "not") this.w(this.e(s.e) + ";"); else if (s.e.op === "not") this.w(`Js.drop(${this.e(s.e)});`); return;
      case "if": {
        if (!s.a.length && s.b.length) { this.w(`if (!${this.atom(this.cond(s.c))}) {`); this.ind++; this.list(s.b); this.ind--; return this.w("}"); }
        this.w(`if (${this.cond(s.c)}) {`); this.ind++; this.list(s.a); this.ind--;
        if (s.b.length) { this.w("} else {"); this.ind++; this.list(s.b); this.ind--; }
        return this.w("}");
      }
      case "break": return this.jump(s.id);
      case "ret": return this.w(`if (Js.T) return ${this.e(s.e)};`);
      case "throw": return this.w(`if (Js.T) throw Js.raise(${this.e(s.e)});`);
      case "loop": return this.labelled(s.id, "while (Js.T) {", s.body);
      case "block": return this.labelled(s.id, "{", s.body);
      case "try": {
        this.w("try {"); this.ind++; this.list(s.body); this.ind--;
        if (s.handler) {
          this.w(`} catch (${this.EXC} _x${s.id}) {`); this.ind++;
          this.w(`${O} _t${s.caught.n} = Js.caught(_x${s.id});`);
          this.list(s.handler); this.ind--;
        }
        if (s.fin) { this.w("} finally {"); this.ind++; this.list(s.fin); this.ind--; }
        return this.w("}");
      }
    }
    throw new Error(s.s);
  }
}

class Java extends Braces {
  constructor() { super("java"); this.O = "Object"; this.UNDEF = "Js.UNDEF"; this.NULL = "Js.NULL"; this.VIS = "static"; this.EXC = "Throwable"; this.NAN = "Double.NaN"; this.INF = "Double.POSITIVE_INFINITY"; }
  labelled(id, open, body) { this.w(`b${id}: ${open}`); this.ind++; this.list(body); this.ind--; this.w("}"); }
  jump(id) { this.w(`if (Js.T) break b${id};`); }
  closure(x) { return `Js.fn(${this.cls}::${this.fnName(x.fn)}, ${quote(x.fn.name)}, ${x.fn.length}${x.cells.map((v) => ", " + this.ref(v)).join("")})`; }
  file(mod, prelude) {
    this.w(`/** ${mod.title} */`);
    this.w(`final class ${this.cls} {`); this.ind++;
    mod.functions.forEach((f, i) => { if (i) this.w(""); this.fnBody(f, this.fnName(f)); });
    this.ind--; this.w("}");
  }
}
/** Whether statements return, or break from something around them. */
function jumpsOut(list, inside) {
  return list.some((s) => {
    if (s.s === "ret") return true;
    if (s.s === "break") return !inside.has(s.id);
    if (s.s === "if") return jumpsOut(s.a, inside) || jumpsOut(s.b, inside);
    if (s.s === "loop" || s.s === "block") return jumpsOut(s.body, new Set([...inside, s.id]));
    if (s.s === "try") return jumpsOut(s.body, inside) || jumpsOut(s.handler || [], inside) || jumpsOut(s.fin || [], inside);
    return false;
  });
}

class CSharp extends Braces {
  constructor() { super("csharp"); this.O = "object"; this.UNDEF = "Js.UNDEF"; this.NULL = "Js.NULL"; this.VIS = "internal static"; this.EXC = "System.Exception"; this.NAN = "double.NaN"; this.INF = "double.PositiveInfinity"; }
  labelled(id, open, body) {
    this.open = [...(this.open || []), id];
    this.w(open); this.ind++; this.list(body); this.ind--; this.w("}"); this.w(`b${id}: ;`);
    this.open.pop();
  }
  /** Whether a jump to `id` (null for a return) leaves the body of a `try` that `leaving` prints. */
  leaves(id) {
    const t = this.leave;
    if (!t || (id !== null && this.open.indexOf(id) >= t.depth)) return false;
    let n = t.jumps.indexOf(id);
    if (n < 0) n = t.jumps.push(id) - 1;
    this.w(`if (Js.T) { _j${t.id} = ${n + 1}; goto f${t.id}; }`);
    return true;
  }
  jump(id) { if (!this.leaves(id)) this.w(`if (Js.T) goto b${id};`); }
  /** C# lets nothing jump out of `finally`: catch, run its statements in place, and go on with what was interrupted. */
  leaving(s) {
    const id = s.id, before = this.leave, t = { id, depth: (this.open || []).length, jumps: [] };
    this.w(`System.Exception _e${id} = null; int _j${id} = 0; object _r${id} = null;`);
    this.w("try {"); this.ind++;
    this.leave = t;
    if (s.handler) super.s({ ...s, fin: null }); else this.list(s.body);
    this.leave = before;
    this.ind--; this.w(`} catch (System.Exception _y${id}) { _e${id} = _y${id}; }`);
    this.w(`f${id}: ;`);
    this.w("{"); this.ind++; this.list(s.fin); this.ind--; this.w("}");
    this.w(`if (_e${id} != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(_e${id}).Throw();`);
    t.jumps.forEach((to, i) => {
      this.w(`if (_j${id} == ${i + 1}) {`); this.ind++;
      if (to !== null) this.jump(to); else if (this.leave) { this.w(`_r${this.leave.id} = _r${id};`); this.leaves(null); } else this.w(`return _r${id};`);
      this.ind--; this.w("}");
    });
  }
  opName(n) { return n === "new" ? "make" : n === "typeof" ? "@typeof" : n; }
  closure(x) { return `Js.fn(${this.cls}.${this.fnName(x.fn)}, ${quote(x.fn.name)}, ${x.fn.length}${x.cells.map((v) => ", " + this.ref(v)).join("")})`; }
  s(s) {
    if (s.s === "ret" && this.leave) { this.w(`_r${this.leave.id} = ${this.e(s.e)};`); this.leaves(null); return; }
    if (s.s === "try" && s.fin && jumpsOut(s.fin, new Set())) return this.leaving(s);
    return super.s(s);
  }
  file(mod) {
    this.w("#pragma warning disable");
    this.w(`/// <summary>${mod.title.replace(/[<&]/g, "")}</summary>`);
    this.w(`internal static class ${this.cls} {`); this.ind++;
    mod.functions.forEach((f, i) => { if (i) this.w(""); this.fnBody(f, this.fnName(f)); });
    this.ind--; this.w("}");
  }
}
Java.prototype.opName = (n) => (n === "new" ? "make" : n);


class Python extends Nested {
  constructor() { super("python"); this.R = "js."; this.UNDEF = "None"; this.NULL = "js.NULL"; this.TRUE = "True"; this.FALSE = "False"; this.NOT = "not "; }
  str(s) { return pyQuote(s); }
  num(v) { return Number.isNaN(v) ? "js.NAN" : v === Infinity ? "js.INF" : v === -Infinity ? "-js.INF" : Object.is(v, -0) ? "-0.0" : (/[.e]/.test(String(v)) ? String(v) : String(v) + ".0"); }
  cell(n) { return n + "[0]"; }
  upto(x) { return `_t${x.t.n} <= ${x.i}`; }
  opName(n) { return n === "new" ? "make" : n === "del" ? "del_" : n === "str" ? "str_" : n === "global" ? "global_" : n; }
  boolExpr(x) { return "(" + this.cond(x) + ")"; }
  closure(x) { return `js.fn(${this.fnName(x.fn)}, ${pyQuote(x.fn.name)}, ${x.fn.length}${x.cells.map((v) => ", " + this.ref(v)).join("")})`; }
  cond(x) { const r = super.cond(x); return r; }
  file(mod) {
    this.w(`"""${mod.title.replace(/\\/g, "/")}"""`);
    this.w("import js_runtime as js");
    for (const f of mod.functions) { this.w(""); this.w(""); this.fnBody(f, this.fnName(f)); }
  }
  fnBody(f, name) {
    this.begin(f);
    for (const n of ["_fn", "_self", "_a", "load"]) this.names.used.add(n);
    this.w(`def ${name}(_fn, _self, _a):`); this.ind++;
    this.stack = [];
    if (f.sloppyThis) this.w("_self = js.sloppy(_self)");
    if (f.env.length) this.w(`${f.env.map((v) => this.ref(v)).join(", ")}${f.env.length === 1 ? "," : ""} = _fn.env`);
    f.params.forEach((v, i) => this.w(v.cell ? `${this.ref(v)} = [js.arg(_a, ${i})]` : `${this.ref(v)} = js.arg(_a, ${i})`));
    for (const v of f.locals) this.w(v.cell ? `${this.ref(v)} = [None]` : `${this.ref(v)} = None`);
    this.w("_j = 0");
    this.list(fold(f.body));
    this.ind--;
  }
  list(l) { if (!l.length) this.w("pass"); for (const s of l) this.s(s); }
  s(s) {
    switch (s.s) {
      case "let": case "tset": return this.w(`_t${s.t.n} = ${this.e(s.e)}`);
      case "var": return this.w(`_t${s.t.n} = None`);
      case "set": return this.w(`${this.ref(s.v)} = ${this.e(s.e)}`);
      case "cset": return this.w(`${this.ref(s.v)}[0] = ${this.e(s.e)}`);
      case "declare": return this.w(s.v.cell ? `${this.ref(s.v)} = [${this.e(s.e)}]` : `${this.ref(s.v)} = ${this.e(s.e)}`);
      case "do": return this.w(s.e.k === "op" ? this.e(s.e) : "pass");
      case "if": {
        if (!s.a.length && s.b.length) { this.w(`if not ${this.cond(s.c)}:`); this.ind++; this.list(s.b); this.ind--; return; }
        this.w(`if ${this.cond(s.c)}:`); this.ind++; this.list(s.a); this.ind--;
        if (s.b.length) { this.w("else:"); this.ind++; this.list(s.b); this.ind--; }
        return;
      }
      case "ret": return this.w(`return ${this.e(s.e)}`);
      case "throw": return this.w(`raise js.raise_(${this.e(s.e)})`);
      case "break": {
        const top = this.stack[this.stack.length - 1];
        if (top.id !== s.id) { this.w(`_j = ${s.id}`); for (const t of this.stack) if (t.depth > this.stack.find((q) => q.id === s.id).depth) t.through = true; }
        return this.w("break");
      }
      case "loop": case "block": {
        const t = { id: s.id, depth: this.stack.length, through: false };
        this.stack.push(t);
        this.w("while True:"); this.ind++; this.list(s.body); if (s.s === "block") this.w("break"); this.ind--;
        this.stack.pop();
        if (t.through) {
          const outer = this.stack[this.stack.length - 1];
          // A jump to a block further out passes through here.
          this.w("if _j:"); this.ind++; this.w(`if _j == ${outer.id}:`); this.ind++; this.w("_j = 0"); this.ind--; this.w("break"); this.ind--;
        }
        return;
      }
      case "try": {
        this.w("try:"); this.ind++; this.list(s.body); this.ind--;
        if (s.handler) { this.w(`except Exception as _x${s.id}:`); this.ind++; this.w(`_t${s.caught.n} = js.caught(_x${s.id})`); this.list(s.handler); this.ind--; }
        if (s.fin) { this.w("finally:"); this.ind++; this.list(s.fin); this.ind--; }
        return;
      }
    }
    throw new Error(s.s);
  }
}

/* ---------- languages where every step is a statement and an error is a value ---------- */
class Flat extends Printer {
  throwLabel() { for (let i = this.ctx.length - 1; i >= 0; i--) if (this.ctx[i].type === "h") return this.ctx[i].label; return null; }
  list(l) { for (const s of l) this.s(s); }
  leave(kind, id) { // the finally block that a jump has to run first
    for (let i = this.ctx.length - 1; i >= 0; i--) {
      const c = this.ctx[i];
      if (c.type === "f") return c;
      if (kind === "break" && c.type === "b" && c.id === id) return null;
    }
    return null;
  }
}

class C extends Flat {
  constructor(lang) { super(lang); this.pool = new Map(); }
  lit(s) {
    let i = this.pool.get(s);
    if (i === undefined) { i = this.pool.size; this.pool.set(s, i); }
    return `STR(${i})`;
  }
  num(v) {
    if (Number.isNaN(v)) return "js_num(NAN)";
    if (v === Infinity) return "js_num(INFINITY)";
    if (v === -Infinity) return "js_num(-INFINITY)";
    const s = Object.is(v, -0) ? "-0.0" : String(v);
    return `js_num(${/[.e]/.test(s) ? s : s + ".0"})`;
  }
  e(x) {
    switch (x.k) {
      case "undef": return "JS_UNDEF";
      case "null": return "JS_NULL";
      case "hole": return "JS_HOLE";
      case "bool": return x.v ? "JS_TRUE" : "JS_FALSE";
      case "num": return this.num(x.v);
      case "str": return this.lit(x.v);
      case "self": return "_self";
      case "loc": return this.ref(x.v);
      case "tmp": return "_s" + x.slot;
      case "op": if (x.op === "cget") return "*" + this.ref(x.a[0].v);
    }
    throw new Error("operand " + x.k + " " + x.op);
  }
  // Prints the evaluation of x into dst ("" to drop the value).
  put(dst, x) {
    const to = dst ? dst + " = " : "(void)";
    if (x.k !== "op" || x.op === "cget") { if (dst) this.w(`${dst} = ${this.e(x)};`); return; }
    const args = x.a.map((a) => this.e(a));
    const many = (head, list) => {
      if (!list.length) return this.w(`${to}${head}0, NULL);`);
      this.w(`{ Val _v[] = {${list.join(", ")}}; ${to}${head}${list.length}, _v); }`);
    };
    switch (x.op) {
      case "fn": {
        const cells = x.cells.map((v) => this.ref(v));
        const head = `js_fn(${this.fnName(x.fn)}, ${this.lit(x.fn.name)}, ${x.fn.length}, `;
        if (!cells.length) this.w(`${to}${head}0, NULL);`);
        else this.w(`{ Val *_c[] = {${cells.join(", ")}}; ${to}${head}${cells.length}, _c); }`);
        break;
      }
      case "arguments": this.w(`${to}js_arguments(_n, _a);`); break;
      case "callee": this.w(`${to}js_obj_val((Obj *)_fn);`); break;
      case "arr": many("js_arr(", args); break;
      case "call": many(`js_call(${args[0]}, ${args[1]}, `, args.slice(2)); break;
      case "callm": many(`js_callm(${args[0]}, ${args[1]}, `, args.slice(2)); break;
      case "new": many(`js_new(${args[0]}, `, args.slice(1)); break;
      default: this.w(`${to}js_${x.op === "num" || x.op === "str" ? x.op + "_" : x.op}(${args.join(", ")});`);
    }
    if (!CALM.has(x.op)) this.check();
  }
  check() { this.w(`if (js_failed) goto ${this.throwLabel() || this.useEnd()};`); }
  useEnd() { this.endUsed = true; return "Lend"; }
  cond(x) { return x.k === "upto" ? `_s${x.t.slot}.u.n <= ${x.i}` : `js_truthy(${this.e(x)})`; }
  fnBody(f, name) {
    this.begin(f); this.endUsed = false;
    for (const n of ["_fn", "_self", "_a", "_n", "_v", "_c"]) this.names.used.add(n);
    for (const n of this.globalNames) this.names.used.add(n);
    this.w(`static Val ${name}(Fn *_fn, Val _self, int _n, Val *_a) {`); this.ind++;
    const at = this.out.length;
    if (f.sloppyThis) this.w("_self = js_sloppy(_self);");
    this.tries = [];
    const names = this.names;
    f.env.forEach((v) => this.ref(v)); f.params.forEach((v) => this.ref(v)); f.locals.forEach((v) => this.ref(v));
    this.catchVars = [];
    this.list(f.body);
    const decl = [];
    const pad = "    ".repeat(this.ind);
    f.env.forEach((v, i) => decl.push(`${pad}Val *${this.ref(v)} = _fn->env[${i}];`));
    f.params.forEach((v, i) => decl.push(v.cell ? `${pad}Val *${this.ref(v)} = js_cell(js_arg(_n, _a, ${i}));` : `${pad}Val ${this.ref(v)} = js_arg(_n, _a, ${i});`));
    for (const v of f.locals) decl.push(v.cell ? `${pad}Val *${this.ref(v)} = js_cell(JS_UNDEF);` : `${pad}Val ${this.ref(v)} = JS_UNDEF;`);
    for (const v of this.catchVars) decl.push(v.cell ? `${pad}Val *${this.ref(v)} = NULL;` : `${pad}Val ${this.ref(v)} = JS_UNDEF;`);
    for (let i = 0; i < f.slots; i += 12) decl.push(`${pad}Val ${Array.from({ length: Math.min(12, f.slots - i) }, (_, j) => `_s${i + j} = JS_UNDEF`).join(", ")};`);
    for (const t of this.tries) decl.push(`${pad}int _c${t} = 0; Val _v${t} = JS_UNDEF;`);
    this.out.splice(at, 0, ...decl);
    if (this.endUsed) this.w("Lend:");
    this.w("return JS_UNDEF;");
    this.ind--; this.w("}");
  }
  ret(e) {
    const f = this.leave("ret");
    if (!f) return this.w(`return ${e};`);
    this.w(`_c${f.id} = 1; _v${f.id} = ${e}; goto F${f.id};`);
  }
  brk(id) {
    const f = this.leave("break", id);
    if (!f) return this.w(`goto B${id};`);
    f.jumps.add(id);
    this.w(`_c${f.id} = ${10 + id}; goto F${f.id};`);
  }
  s(s) {
    switch (s.s) {
      case "let": case "tset": return this.put(this.e(s.t), s.e);
      case "var": return;
      case "set": return this.put(this.ref(s.v), s.e);
      case "cset": return this.put("*" + this.ref(s.v), s.e);
      case "declare": this.catchVars.push(s.v); return this.w(s.v.cell ? `${this.ref(s.v)} = js_cell(${this.e(s.e)});` : `${this.ref(s.v)} = ${this.e(s.e)};`);
      case "do": return this.put("", s.e);
      case "if": {
        let c = s.c;
        if (c.k === "op") { const t = `js_truthy(js_${c.op}(${c.a.map((a) => this.e(a)).join(", ")}))`; return this.branch(t, s); }
        return this.branch(this.cond(c), s);
      }
      case "break": return this.brk(s.id);
      case "ret": return this.ret(this.e(s.e));
      case "throw": this.w(`js_throw(${this.e(s.e)});`); return this.w(`goto ${this.throwLabel() || this.useEnd()};`);
      case "loop": case "block": {
        this.ctx.push({ type: "b", id: s.id });
        this.w(s.s === "loop" ? "for (;;) {" : "{"); this.ind++; this.list(s.body); this.ind--; this.w("}");
        this.ctx.pop();
        return this.w(`B${s.id}: ;`);
      }
      case "try": {
        const id = s.id;
        const fin = s.fin ? { type: "f", id, jumps: new Set() } : null;
        if (fin) { this.tries.push(id); this.w(`_c${id} = 0;`); this.ctx.push(fin, { type: "h", label: "G" + id }); }
        if (s.handler) {
          this.ctx.push({ type: "h", label: "H" + id });
          this.w("{"); this.ind++; this.list(s.body); this.ind--; this.w("}");
          this.ctx.pop();
          this.w(`goto D${id};`);
          this.w(`H${id}: ;`);
          this.w(`${this.e(s.caught)} = js_take();`);
          this.w("{"); this.ind++; this.list(s.handler); this.ind--; this.w("}");
          this.w(`D${id}: ;`);
        } else this.list(s.body);
        if (fin) {
          this.ctx.pop(); this.ctx.pop();
          this.w(`goto F${id};`);
          this.w(`G${id}: ; _c${id} = 2; _v${id} = js_take();`);
          this.w(`F${id}: ;`);
          this.w("{"); this.ind++; this.list(s.fin); this.ind--; this.w("}");
          this.w(`if (_c${id} == 2) { js_throw(_v${id}); goto ${this.throwLabel() || this.useEnd()}; }`);
          this.w(`if (_c${id} == 1) {`); this.ind++; this.ret(`_v${id}`); this.ind--; this.w("}");
          for (const j of fin.jumps) { this.w(`if (_c${id} == ${10 + j}) {`); this.ind++; this.brk(j); this.ind--; this.w("}"); }
        }
        return;
      }
    }
    throw new Error(s.s);
  }
  branch(c, s) {
    if (!s.a.length && s.b.length) { this.w(`if (!${c}) {`); this.ind++; this.list(s.b); this.ind--; return this.w("}"); }
    this.w(`if (${c}) {`); this.ind++; this.list(s.a); this.ind--;
    if (s.b.length) { this.w("} else {"); this.ind++; this.list(s.b); this.ind--; }
    this.w("}");
  }
  file(mod) {
    const head = [`/* ${mod.title.replace(/\*\//g, "")} */`, '#include "js_runtime.h"', ""];
    this.globalNames = mod.functions.map((f) => this.fnName(f));
    mod.functions.forEach((f) => { this.w(""); this.fnBody(f, this.fnName(f)); });
    const lits = [];
    for (const [s, i] of this.pool) {
      let safe = true;
      for (let j = 0; j < s.length; j++) { const c = s.charCodeAt(j); if (c >= 0xd800 && c < 0xe000) safe = false; }
      const units = (t) => { let r = ""; for (let j = 0; j < t.length; j++) { const c = t.charCodeAt(j); r += c === 34 ? '\\"' : c === 92 ? "\\\\" : c === 10 ? "\\n" : c === 63 ? "\\?" : c < 32 || c === 127 ? "\\" + c.toString(8).padStart(3, "0") : c > 126 ? (c < 160 ? "\\" + c.toString(8).padStart(3, "0") : "\\u" + hex4(c)) : t[j]; } return r; };
      let body;
      if (safe) { const parts = []; for (let j = 0; j < s.length || j === 0; j += 2000) parts.push(`u"${units(s.slice(j, j + 2000))}"`); body = parts.join("\n    "); }
      if (safe) lits.push(`static const char16_t js_u${i}[] = ${body};`);
      else lits.push(`static const char16_t js_u${i}[] = {${Array.from({ length: s.length }, (_, j) => "0x" + hex4(s.charCodeAt(j))).join(", ")}, 0};`);
    }
    lits.push(`static Str js_lits[] = {${[...this.pool].map(([s, i]) => `{${s.length}, 0, js_u${i}}`).join(", ")}};`, "#define STR(i) js_str(&js_lits[i])", "");
    if (!this.pool.size) lits.splice(0, lits.length);
    const protos = mod.functions.map((f) => `static Val ${this.fnName(f)}(Fn *_fn, Val _self, int _n, Val *_a);`);
    this.out = [...head, ...lits, ...protos, ...this.out, "", `Val js_module_${this.cls}(void) { return js_fn(${this.fnName(mod.functions[0])}, js_ascii("${this.cls}"), 0, 0, NULL); }`];
  }
}

class Rust extends Flat {
  constructor() { super("rust"); this.pool = new Map(); }
  lit(s) { let i = this.pool.get(s); if (i === undefined) { i = this.pool.size; this.pool.set(s, i); } return `lit(${i})`; }
  num(v) {
    if (Number.isNaN(v)) return "Val::Num(f64::NAN)";
    if (v === Infinity) return "Val::Num(f64::INFINITY)";
    if (v === -Infinity) return "Val::Num(f64::NEG_INFINITY)";
    const s = Object.is(v, -0) ? "-0.0" : String(v).replace("e+", "e");
    return `Val::Num(${/[.e]/.test(s) ? s : s + ".0"})`;
  }
  // An owned value.
  e(x) {
    switch (x.k) {
      case "undef": return "Val::Undef";
      case "null": return "Val::Null";
      case "hole": return "Val::Hole";
      case "bool": return `Val::Bool(${x.v})`;
      case "num": return this.num(x.v);
      case "str": return this.lit(x.v);
      case "self": return "_self.clone()";
      case "loc": return this.ref(x.v) + ".clone()";
      case "tmp": return `_t${x.n}.clone()`;
      case "op": return this.op(x);
    }
    throw new Error("operand " + x.k);
  }
  r(x) { return x.k === "loc" ? "&" + this.ref(x.v) : x.k === "tmp" ? "&_t" + x.n : x.k === "self" ? "_self" : "&" + this.e(x); }
  op(x) {
    const vals = (l) => "&[" + l.map((a) => this.e(a)).join(", ") + "]";
    let t;
    switch (x.op) {
      case "cget": return `${this.ref(x.a[0].v)}.borrow().clone()`;
      case "fn": return `js::func(${this.fnName(x.fn)}, ${this.lit(x.fn.name)}, ${x.fn.length}, vec![${x.cells.map((v) => this.ref(v) + ".clone()").join(", ")}])`;
      case "arguments": return "js::arguments(_a)";
      case "callee": return "js::callee(_fn)";
      case "arr": t = `js::arr(${vals(x.a)})`; break;
      case "call": t = `js::call(${this.r(x.a[0])}, ${this.r(x.a[1])}, ${vals(x.a.slice(2))})`; break;
      case "callm": t = `js::callm(${this.r(x.a[0])}, ${this.r(x.a[1])}, ${vals(x.a.slice(2))})`; break;
      case "new": t = `js::construct(${this.r(x.a[0])}, ${vals(x.a.slice(1))})`; break;
      case "typeof": t = `js::type_of(${this.r(x.a[0])})`; break;
      default: t = `js::${({ mod: "rem", neg: "neg_", define: "define_" }[x.op] || x.op).replace(/[A-Z]/g, (c) => "_" + c.toLowerCase())}(${x.a.map((a) => this.r(a)).join(", ")})`;
    }
    if (CALM.has(x.op)) return t;
    const l = this.throwLabel();
    return l ? `tr!(${l}, ${t})` : t + "?";
  }
  fnBody(f, name) {
    this.begin(f);
    for (const n of ["_fn", "_self", "_a", "lit"]) this.names.used.add(n);
    for (const n of this.globalNames) this.names.used.add(n);
    this.w(`fn ${name}(_fn: &js::Fun, _self: &Val, _a: &[Val]) -> Result<Val, Val> {`); this.ind++;
    if (f.sloppyThis) this.w("let _self = &js::sloppy(_self);");
    f.env.forEach((v, i) => this.w(`let ${this.ref(v)} = _fn.env[${i}].clone();`));
    f.params.forEach((v, i) => this.w(v.cell ? `let ${this.ref(v)} = js::cell(js::arg(_a, ${i}));` : `let mut ${this.ref(v)} = js::arg(_a, ${i});`));
    for (const v of f.locals) this.w(v.cell ? `let ${this.ref(v)} = js::cell(Val::Undef);` : `let mut ${this.ref(v)} = Val::Undef;`);
    this.list(f.body);
    this.w("Ok(Val::Undef)");
    this.ind--; this.w("}");
  }
  ret(e) {
    const f = this.leave("ret");
    if (!f) return this.w(`return Ok(${e});`);
    this.w(`_c${f.id} = 1; _v${f.id} = ${e}; break 'f${f.id};`);
  }
  brk(id) {
    const f = this.leave("break", id);
    if (!f) return this.w(`break 'b${id};`);
    f.jumps.add(id);
    this.w(`_c${f.id} = ${10 + id}; break 'f${f.id};`);
  }
  raise(e) { const l = this.throwLabel(); this.w(l ? `break ${l} ${e};` : `return Err(${e});`); }
  s(s) {
    switch (s.s) {
      case "let": return this.w(`let _t${s.t.n} = ${this.e(s.e)};`);
      case "var": return this.w(`let mut _t${s.t.n} = Val::Undef;`);
      case "tset": return this.w(`_t${s.t.n} = ${this.e(s.e)};`);
      case "set": return this.w(`${this.ref(s.v)} = ${this.e(s.e)};`);
      case "cset": return this.w(`js::cset(&${this.ref(s.v)}, ${this.e(s.e)});`);
      case "declare": return this.w(s.v.cell ? `let ${this.ref(s.v)} = js::cell(${this.e(s.e)});` : `let mut ${this.ref(s.v)} = ${this.e(s.e)};`);
      case "do": if (s.e.k === "op" && s.e.op !== "cget") this.w(this.e(s.e) + ";"); return;
      case "if": {
        const c = s.c.k === "upto" ? `js::upto(&_t${s.c.t.n}, ${s.c.i})` : `js::truthy(${this.r(s.c)})`;
        return C.prototype.branch.call(this, c, s);
      }
      case "break": return this.brk(s.id);
      case "ret": return this.ret(this.e(s.e));
      case "throw": return this.raise(this.e(s.e));
      case "loop": case "block": {
        this.ctx.push({ type: "b", id: s.id });
        this.w(`'b${s.id}: ${s.s === "loop" ? "loop " : ""}{`); this.ind++; this.list(s.body); this.ind--; this.w("}");
        this.ctx.pop();
        return;
      }
      case "try": {
        const id = s.id;
        const fin = s.fin ? { type: "f", id, jumps: new Set() } : null;
        if (fin) {
          this.w(`let mut _c${id} = 0; let mut _v${id} = Val::Undef;`);
          this.w(`'f${id}: {`); this.ind++;
          this.w(`_v${id} = 'g${id}: {`); this.ind++;
          this.ctx.push(fin, { type: "h", label: "'g" + id });
        }
        if (s.handler) {
          this.w(`'d${id}: {`); this.ind++;
          this.w(`let _t${s.caught.n}: Val = 'h${id}: {`); this.ind++;
          this.ctx.push({ type: "h", label: "'h" + id });
          this.list(s.body);
          this.ctx.pop();
          this.w(`break 'd${id};`); this.ind--; this.w("};");
          this.list(s.handler);
          this.ind--; this.w("}");
        } else this.list(s.body);
        if (fin) {
          this.ctx.pop(); this.ctx.pop();
          this.w(`break 'f${id};`); this.ind--; this.w("};");
          this.w(`_c${id} = 2;`); this.ind--; this.w("}");
          this.w("{"); this.ind++; this.list(s.fin); this.ind--; this.w("}");
          this.w(`if _c${id} == 2 {`); this.ind++; this.raise(`_v${id}`); this.ind--; this.w("}");
          this.w(`if _c${id} == 1 {`); this.ind++; this.ret(`_v${id}`); this.ind--; this.w("}");
          for (const j of fin.jumps) { this.w(`if _c${id} == ${10 + j} {`); this.ind++; this.brk(j); this.ind--; this.w("}"); }
        }
        return;
      }
    }
    throw new Error(s.s);
  }
  file(mod) {
    this.globalNames = mod.functions.map((f) => this.fnName(f));
    mod.functions.forEach((f) => { this.w(""); this.fnBody(f, this.fnName(f)); });
    const parts = [];
    for (const s of this.pool.keys()) {
      let safe = true, r = '"';
      for (const ch of s) {
        const c = ch.codePointAt(0);
        if (c >= 0xd800 && c < 0xe000) safe = false;
        r += c === 34 ? '\\"' : c === 92 ? "\\\\" : c === 10 ? "\\n" : c < 32 || c > 126 ? `\\u{${c.toString(16)}}` : ch;
      }
      parts.push(safe ? `    js::Lit::Utf8(${r}"),` : `    js::Lit::Units(&[${Array.from({ length: s.length }, (_, j) => s.charCodeAt(j)).join(", ")}]),`);
    }
    this.out = [
      `//! ${mod.title}`, "use crate::js::{self, Val};", "",
      `static LITS: [js::Lit; ${this.pool.size}] = [`, ...parts, "];",
      "thread_local!(static POOL: Vec<Val> = js::pool(&LITS));",
      "fn lit(i: usize) -> Val {", "    POOL.with(|p| p[i].clone())", "}",
      ...this.out, "", "pub fn module() -> Val {", `    js::func(${this.fnName(mod.functions[0])}, js::text(""), 0, vec![])`, "}"];
  }
}

const PRINTERS = { java: Java, csharp: CSharp, python: Python, c: C, cpp: C, rust: Rust };
/** The text of one module in `lang`. */
function print(lang, mod) {
  const p = new PRINTERS[lang](lang);
  p.cls = mod.cls;
  const names = new Names(lang);
  for (const w of ["main", "load", mod.cls, "STR", "lit", "module", "js_lits", "Lend", "js"]) names.used.add(w);
  const known = new Map();
  p.fnName = (f) => { let n = known.get(f); if (!n) { n = f.id === 0 ? "load" : names.of(f, f.hint || "fn_" + f.id); if (lang !== "java" && lang !== "csharp" && f.id !== 0) n = "f_" + n; known.set(f, n); } return n; };
  mod.functions.forEach((f) => p.fnName(f));
  p.file(mod);
  return p.out.join("\n") + "\n";
}

module.exports = { print, ident, quote };
