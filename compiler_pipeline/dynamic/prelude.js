"use strict";
// The JavaScript standard library in ES5. It is compiled with the program; only `__n.*` is written per target.
var G = __n.global();
function hidden(o, k, v) { __n.define(o, k, v, 5); }
function methods(o, table) { for (var k in table) __n.define(o, k, table[k], 5); }
function getter(o, k, f) { __n.defineAcc(o, k, f, undefined, 4); }
function isObj(v) { return __n.isObj(v); }
function fail(type, message) { throw new type(message); }
function toInt(v) { v = +v; if (v !== v) return 0; return v < 0 ? -__n.math(0, -v) : __n.math(0, v); }
function rel(v, len, dflt) { if (v === undefined) return dflt; v = toInt(v); if (v < 0) { v += len; return v < 0 ? 0 : v; } return v > len ? len : v; }
function text(v) { if (typeof v === "symbol") fail(TypeError, "Cannot convert a Symbol value to a string"); return "" + (isObj(v) ? __n.prim(v, "string") : v); }
function callable(f, what) { if (typeof f !== "function") fail(TypeError, (what || show(f)) + " is not a function"); return f; }
function show(v) { return typeof v === "string" ? '"' + v + '"' : typeof v === "function" ? "function" : isObj(v) ? "#<" + ctorName(v) + ">" : String(v); }
function ctorName(v) { var c = v.constructor; return typeof c === "function" && c.name ? c.name : "Object"; }
function lenOf(o) { var n = toInt(o.length); return n < 0 ? 0 : n; }

/* ---- Object and Function ---- */
var ObjProto = __n.objectProto(), FnProto = __n.functionProto();
function Object(v) {
  if (v === undefined || v === null) return __n.objNew(ObjProto);
  return __n.box(v);
}
Object.prototype = ObjProto; __n.define(Object, "prototype", ObjProto, 0);
hidden(ObjProto, "constructor", Object);
function Function() { fail(EvalError, "code cannot be made from text at run time"); }
__n.define(Function, "prototype", FnProto, 0);
hidden(FnProto, "constructor", Function);
function key(k) { return __n.propKey(k); }
function toDesc(d) {
  if (!isObj(d)) fail(TypeError, "Property description must be an object: " + show(d));
  return d;
}
function defineProp(o, k, d) {
  if (!isObj(o)) fail(TypeError, "Object.defineProperty called on non-object");
  toDesc(d); k = key(k);
  if (__n.isProxy(o)) { proxyHook("defineProperty", o, k, d); return o; }
  var old = __n.getOwn(o, k), acc = "get" in d || "set" in d;
  if (acc && ("value" in d || "writable" in d)) fail(TypeError, "Invalid property descriptor. Cannot both specify accessors and a value or writable attribute");
  if (acc) { if (d.get !== undefined) callable(d.get, "Getter: " + show(d.get)); if (d.set !== undefined) callable(d.set, "Setter: " + show(d.set)); }
  if (old === undefined && !__n.ext(o)) fail(TypeError, "Cannot define property " + String(k) + ", object is not extensible");
  if (old !== undefined && !old[3]) {
    var same = !d.configurable && (!("enumerable" in d) || !!d.enumerable === old[2]) && acc === (old.length === 6 && (acc || !("value" in d || "writable" in d)));
    if (same && acc) same = (!("get" in d) || d.get === old[4]) && (!("set" in d) || d.set === old[5]);
    if (same && !acc && !old[1]) same = !d.writable && (!("value" in d) || is(d.value, old[0]));
    if (!same) fail(TypeError, "Cannot redefine property: " + String(k));
  }
  var e = "enumerable" in d ? !!d.enumerable : old !== undefined && old[2], c = "configurable" in d ? !!d.configurable : old !== undefined && old[3];
  var flags = (e ? 2 : 0) | (c ? 4 : 0);
  if (acc || (old !== undefined && old.length === 6 && !("value" in d) && !("writable" in d))) {
    __n.defineAcc(o, k, "get" in d ? d.get : old && old[4], "set" in d ? d.set : old && old[5], flags);
  } else {
    var w = "writable" in d ? !!d.writable : old !== undefined && old.length === 4 && old[1];
    __n.define(o, k, "value" in d ? d.value : old && old.length === 4 ? old[0] : undefined, flags | (w ? 1 : 0));
  }
  return o;
}
function getDesc(o, k) {
  if (__n.isProxy(o)) return proxyHook("getOwnPropertyDescriptor", o, key(k));
  var d = __n.getOwn(isObj(o) ? o : __n.box(o), key(k));
  if (d === undefined) return undefined;
  if (d.length === 6) return { get: d[4], set: d[5], enumerable: d[2], configurable: d[3] };
  return { value: d[0], writable: d[1], enumerable: d[2], configurable: d[3] };
}
function ownKeys(o, mode) {
  if (o === undefined || o === null) fail(TypeError, "Cannot convert undefined or null to object");
  if (!isObj(o)) o = __n.box(o);
  if (__n.isProxy(o)) {
    var all = proxyHook("ownKeys", o), r = [];
    for (var i = 0; i < all.length; i++) {
      if ((typeof all[i] === "symbol") !== (mode === 2)) continue;
      if (mode === 0) { var d = getDesc(o, all[i]); if (!d || !d.enumerable) continue; }
      r[r.length] = all[i];
    }
    return r;
  }
  return __n.keys(o, mode);
}
function is(a, b) { if (a === b) return a !== 0 || 1 / a === 1 / b; return a !== a && b !== b; }
function same0(a, b) { return a === b || (a !== a && b !== b); }
function lock(o, frozen) {
  if (!isObj(o)) return o;
  __n.noExt(o);
  var ks = __n.keys(o, 1).concat(__n.keys(o, 2));
  for (var i = 0; i < ks.length; i++) {
    var d = __n.getOwn(o, ks[i]);
    if (d.length === 6) __n.defineAcc(o, ks[i], d[4], d[5], d[2] ? 2 : 0);
    else __n.define(o, ks[i], d[0], (d[2] ? 2 : 0) | (!frozen && d[1] ? 1 : 0));
  }
  return o;
}
function locked(o, frozen) {
  if (!isObj(o)) return true;
  if (__n.ext(o)) return false;
  var ks = __n.keys(o, 1);
  for (var i = 0; i < ks.length; i++) { var d = __n.getOwn(o, ks[i]); if (d[3] || (frozen && d.length === 4 && d[1])) return false; }
  return true;
}
methods(Object, {
  keys: function keys(o) { return ownKeys(o, 0); },
  values: function values(o) { var k = ownKeys(o, 0), r = []; for (var i = 0; i < k.length; i++) r[i] = o[k[i]]; return r; },
  entries: function entries(o) { var k = ownKeys(o, 0), r = []; for (var i = 0; i < k.length; i++) r[i] = [k[i], o[k[i]]]; return r; },
  fromEntries: function fromEntries(it) { var r = {}; each(it, function (e) { __n.define(r, key(e[0]), e[1], 7); }); return r; },
  assign: function assign(t) {
    if (t === undefined || t === null) fail(TypeError, "Cannot convert undefined or null to object");
    t = Object(t);
    for (var i = 1; i < arguments.length; i++) {
      var s = arguments[i];
      if (s === undefined || s === null) continue;
      var k = ownKeys(s, 0), j;
      for (j = 0; j < k.length; j++) t[k[j]] = s[k[j]];
      k = ownKeys(s, 2);
      for (j = 0; j < k.length; j++) { var d = getDesc(s, k[j]); if (d && d.enumerable) t[k[j]] = s[k[j]]; }
    }
    return t;
  },
  create: function create(p, props) {
    if (p !== null && !isObj(p)) fail(TypeError, "Object prototype may only be an Object or null: " + show(p));
    var o = __n.objNew(p);
    return props === undefined ? o : Object.defineProperties(o, props);
  },
  getPrototypeOf: function getPrototypeOf(o) { if (__n.isProxy(o)) return proxyHook("getPrototypeOf", o); return __n.proto(isObj(o) ? o : __n.box(o)); },
  setPrototypeOf: function setPrototypeOf(o, p) { if (p !== null && !isObj(p)) fail(TypeError, "Object prototype may only be an Object or null: " + show(p)); if (isObj(o)) __n.setProto(o, p); return o; },
  defineProperty: defineProp,
  defineProperties: function defineProperties(o, ps) { var k = ownKeys(ps, 0).concat(ownKeys(ps, 2)); for (var i = 0; i < k.length; i++) defineProp(o, k[i], ps[k[i]]); return o; },
  getOwnPropertyNames: function getOwnPropertyNames(o) { return ownKeys(o, 1); },
  getOwnPropertySymbols: function getOwnPropertySymbols(o) { return ownKeys(o, 2); },
  getOwnPropertyDescriptor: getDesc,
  getOwnPropertyDescriptors: function getOwnPropertyDescriptors(o) { var r = {}, k = ownKeys(o, 1).concat(ownKeys(o, 2)); for (var i = 0; i < k.length; i++) r[k[i]] = getDesc(o, k[i]); return r; },
  freeze: function freeze(o) { return lock(o, true); },
  seal: function seal(o) { return lock(o, false); },
  preventExtensions: function preventExtensions(o) { if (isObj(o)) __n.noExt(o); return o; },
  isFrozen: function isFrozen(o) { return locked(o, true); },
  isSealed: function isSealed(o) { return locked(o, false); },
  isExtensible: function isExtensible(o) { return isObj(o) && __n.ext(o); },
  is: is,
  hasOwn: function hasOwn(o, k) { return has(o, k); },
  groupBy: function groupBy(it, f) { var r = __n.objNew(null), i = 0; each(it, function (v) { var k = key(f(v, i++)); if (k in r) r[k].push(v); else r[k] = [v]; }); return r; }
});
function has(o, k) { if (o === undefined || o === null) fail(TypeError, "Cannot convert undefined or null to object"); if (__n.isProxy(o)) return getDesc(o, k) !== undefined; return __n.getOwn(isObj(o) ? o : __n.box(o), key(k)) !== undefined; }
methods(ObjProto, {
  hasOwnProperty: function hasOwnProperty(k) { return has(this, k); },
  isPrototypeOf: function isPrototypeOf(o) { if (!isObj(o)) return false; while ((o = __n.proto(o)) !== null) if (o === this) return true; return false; },
  propertyIsEnumerable: function propertyIsEnumerable(k) { var d = getDesc(this, k); return d !== undefined && d.enumerable; },
  toString: function toString() {
    if (this === undefined) return "[object Undefined]";
    if (this === null) return "[object Null]";
    var t = this[Symbol.toStringTag];
    if (typeof t === "string") return "[object " + t + "]";
    var c = __n.cls(__n.box(this));
    return "[object " + (c === "Array" || c === "Function" || c === "Error" || c === "Boolean" || c === "Number" || c === "String" || c === "Date" || c === "RegExp" || c === "Arguments" ? c : "Object") + "]";
  },
  toLocaleString: function toLocaleString() { return this.toString(); },
  valueOf: function valueOf() { return Object(this); },
  __defineGetter__: function (k, f) { defineProp(this, k, { get: f, enumerable: true, configurable: true }); },
  __defineSetter__: function (k, f) { defineProp(this, k, { set: f, enumerable: true, configurable: true }); }
});
__n.defineAcc(ObjProto, "__proto__", function () { return Object.getPrototypeOf(this); }, function (p) { if (p === null || isObj(p)) Object.setPrototypeOf(this, p); }, 4);
methods(FnProto, {
  call: function call(self) { return __n.apply(this, self, __n.slice(arguments, 1, arguments.length)); },
  apply: function apply(self, args) { return __n.apply(this, self, args === undefined || args === null ? [] : listOf(args)); },
  bind: function bind(self) {
    var target = callable(this, "Bind"), first = __n.slice(arguments, 1, arguments.length);
    var bound = function () {
      var args = first.concat(__n.slice(arguments, 0, arguments.length));
      if (isObj(this) && this instanceof bound) return __n.construct(target, args, target);
      return __n.apply(target, self, args);
    };
    if (target.prototype !== undefined) bound.prototype = target.prototype;
    __n.define(bound, "name", "bound " + target.name, 4);
    var n = target.length - first.length;
    __n.define(bound, "length", n < 0 ? 0 : n, 4);
    return bound;
  },
  toString: function toString() { return this.__text !== undefined ? this.__text : "function " + this.name + "() { [native code] }"; }
});
function listOf(a) {
  if (!isObj(a)) fail(TypeError, "CreateListFromArrayLike called on non-object");
  if (__n.isArr(a)) return a;
  var r = [], n = lenOf(a);
  for (var i = 0; i < n; i++) r[i] = a[i];
  return r;
}

/* ---- Symbol ---- */
function Symbol(d) {
  if (isObj(this) && this instanceof Symbol) fail(TypeError, "Symbol is not a constructor");
  return __n.sym(d === undefined ? undefined : text(d));
}
(function (names) { for (var i = 0; i < names.length; i++) { var s = __n.sym("Symbol." + names[i]); __n.define(Symbol, names[i], s, 0); __n.intrinsic("@" + names[i], s); } })
  (["iterator", "asyncIterator", "hasInstance", "toPrimitive", "toStringTag", "species", "isConcatSpreadable", "unscopables", "match", "matchAll", "replace", "search", "split", "dispose", "asyncDispose"]);
var ITER = Symbol.iterator, TAG = Symbol.toStringTag;
var registry = __n.map();
methods(Symbol, {
  "for": function (k) { k = text(k); var s = __n.mapGet(registry, k); if (s === undefined) { s = __n.sym(k); __n.mapSet(registry, k, s); } return s; },
  keyFor: function keyFor(s) { for (var i = 0; i < __n.mapEnd(registry); i++) if (__n.mapVal(registry, i) === s) return __n.mapKey(registry, i); return undefined; }
});
function symOf(v) { return typeof v === "symbol" ? v : __n.slot(v); }
methods(Symbol.prototype, { toString: function toString() { var d = __n.symDesc(symOf(this)); return "Symbol(" + (d === undefined ? "" : d) + ")"; }, valueOf: function valueOf() { return symOf(this); } });
getter(Symbol.prototype, "description", function () { return __n.symDesc(symOf(this)); });
__n.define(Symbol.prototype, TAG, "Symbol", 4);
function tag(C, name) { __n.define(C.prototype, TAG, name, 4); }
function method(C, sym, f) { __n.define(C.prototype, sym, f, 5); }

/* ---- Errors ---- */
function initError(self, C, args) {
  // Called as a function on an object that already is an error, it fills that object: this is how a subclass calls it.
  var e = isObj(self) && self instanceof C ? self : __n.objNew(C.prototype);
  __n.setCls(e, "Error");
  if (args[0] !== undefined) hidden(e, "message", text(args[0]));
  if (isObj(args[1]) && "cause" in args[1]) hidden(e, "cause", args[1].cause);
  hidden(e, "stack", undefined);
  __n.defineAcc(e, "stack", function () { return (this.message ? (this.name || "Error") + ": " + this.message : "" + (this.name || "Error")) + "\n    at <anonymous>"; }, function (v) { hidden(this, "stack", v); }, 4);
  return e;
}
function Error(m, o) { return initError(this, Error, arguments); }
hidden(Error.prototype, "name", "Error"); hidden(Error.prototype, "message", "");
hidden(Error.prototype, "toString", function toString() { var n = this.name === undefined ? "Error" : text(this.name), m = this.message === undefined ? "" : text(this.message); return !n ? m : !m ? n : n + ": " + m; });
hidden(Error, "captureStackTrace", function captureStackTrace(o) {});
hidden(Error, "stackTraceLimit", 10);
function derive(C, name) { C.prototype = __n.objNew(Error.prototype); hidden(C.prototype, "constructor", C); hidden(C.prototype, "name", name); hidden(C.prototype, "message", ""); __n.setProto(C, Error); __n.define(C, "name", name, 4); }
function TypeError(m) { return initError(this, TypeError, arguments); } derive(TypeError, "TypeError");
function RangeError(m) { return initError(this, RangeError, arguments); } derive(RangeError, "RangeError");
function SyntaxError(m) { return initError(this, SyntaxError, arguments); } derive(SyntaxError, "SyntaxError");
function ReferenceError(m) { return initError(this, ReferenceError, arguments); } derive(ReferenceError, "ReferenceError");
function EvalError(m) { return initError(this, EvalError, arguments); } derive(EvalError, "EvalError");
function URIError(m) { return initError(this, URIError, arguments); } derive(URIError, "URIError");
function AggregateError(errors, m, o) { var e = initError(this, AggregateError, [m, o]); hidden(e, "errors", arrayFrom(errors)); return e; } derive(AggregateError, "AggregateError");
__n.intrinsic("error", function (type, message) { return type === "TypeError" ? new TypeError(message) : type === "RangeError" ? new RangeError(message) : type === "ReferenceError" ? new ReferenceError(message) : type === "SyntaxError" ? new SyntaxError(message) : new Error(message); });

/* ---- Iteration ---- */
function getIter(v) {
  var f = v === undefined || v === null ? undefined : v[ITER];
  if (typeof f !== "function") fail(TypeError, (isObj(v) ? "object" : typeof v === "string" ? show(v) : v === undefined || v === null ? "" + v : typeof v + " " + String(v)) + " is not iterable" + (isObj(v) ? " (cannot read property Symbol(Symbol.iterator))" : ""));
  return __n.apply(f, v, []);
}
function each(v, f) {
  if (__n.isArr(v) && v[ITER] === arrayValues) { for (var i = 0; i < v.length; i++) f(v[i]); return; }
  var it = getIter(v), r;
  while (!(r = it.next()).done) {
    try { f(r.value); } catch (e) { if (typeof it["return"] === "function") it["return"](); throw e; }
  }
}
var IterProto = {};
__n.define(IterProto, ITER, function () { return this; }, 5);
function Iterator() {}
__n.define(Iterator, "prototype", IterProto, 0);
hidden(IterProto, "constructor", Iterator);
function iterKind(name, next) { var p = __n.objNew(IterProto); hidden(p, "next", function () { return next(__n.slot(this)); }); __n.define(p, TAG, name, 4); return p; }
function newIter(proto, state) { var o = __n.objNew(proto); __n.setSlot(o, state); return o; }
methods(IterProto, {
  toArray: function toArray() { var r = []; each(this, function (v) { r.push(v); }); return r; },
  forEach: function forEach(f) { var i = 0; each(this, function (v) { f(v, i++); }); },
  map: function map(f) { return lazy(this, function (v, i) { return [f(v, i)]; }); },
  filter: function filter(f) { return lazy(this, function (v, i) { return f(v, i) ? [v] : undefined; }); },
  take: function take(n) { var s = this, i = 0; return newIter(LazyIter, function () { return i++ < n ? s.next() : { value: undefined, done: true }; }); },
  drop: function drop(n) { return lazy(this, function (v, i) { return i >= n ? [v] : undefined; }); },
  reduce: function reduce(f, a) { var none = arguments.length < 2, i = 0; each(this, function (v) { if (none) { a = v; none = false; } else a = f(a, v, i); i++; }); return a; },
  some: function some(f) { var r; while (!(r = this.next()).done) if (f(r.value)) return true; return false; },
  every: function every(f) { var r; while (!(r = this.next()).done) if (!f(r.value)) return false; return true; },
  find: function find(f) { var r; while (!(r = this.next()).done) if (f(r.value)) return r.value; return undefined; }
});
var LazyIter = iterKind("Iterator Helper", function (f) { return f(); });
function lazy(src, f) { var i = 0; return newIter(LazyIter, function () { for (;;) { var r = src.next(); if (r.done) return { value: undefined, done: true }; var v = f(r.value, i++); if (v) return { value: v[0], done: false }; } }); }
hidden(Iterator, "from", function from(v) { var it = getIter(v); return it instanceof Iterator ? it : lazy(it, function (x) { return [x]; }); });

/* ---- Array ---- */
function Array(n) {
  var r = [];
  if (arguments.length === 1 && typeof n === "number") { if (n < 0 || n !== toInt(n) || n > 4294967295) fail(RangeError, "Invalid array length"); r.length = n; }
  else for (var i = 0; i < arguments.length; i++) r[i] = arguments[i];
  // A subclass calls the constructor on an object of its own class: the array takes over its prototype.
  if (isObj(this) && this instanceof Array && !__n.isArr(this)) __n.setProto(r, __n.proto(this));
  return r;
}
var ArrProto = __n.arrayProto();
__n.define(Array, "prototype", ArrProto, 0);
hidden(ArrProto, "constructor", Array);
function arrayFrom(v, f, self) {
  if (v === undefined || v === null) fail(TypeError, (v === null ? "object null" : "undefined") + " is not iterable (cannot read property Symbol(Symbol.iterator))");
  var r = [], i = 0;
  if (f !== undefined) callable(f);
  if (v[ITER] !== undefined && v[ITER] !== null) each(v, function (x) { r[i] = f ? __n.apply(f, self, [x, i]) : x; i++; });
  else { var n = lenOf(v); for (; i < n; i++) r[i] = f ? __n.apply(f, self, [v[i], i]) : v[i]; }
  return r;
}
methods(Array, {
  isArray: function isArray(v) { return __n.isArr(v) || (__n.isProxy(v) && __n.isArr(__n.slot(v)[0])); },
  from: arrayFrom,
  of: function of() { return __n.slice(arguments, 0, arguments.length); }
});
function getSelf() { return this; }
__n.defineAcc(Array, Symbol.species, getSelf, undefined, 4);
var ArrIter = iterKind("Array Iterator", function (s) {
  if (s.a === undefined) return { value: undefined, done: true };
  if (s.i >= s.a.length) { s.a = undefined; return { value: undefined, done: true }; }
  var i = s.i++;
  return { value: s.k === 0 ? s.a[i] : s.k === 1 ? i : [i, s.a[i]], done: false };
});
var arrayValues = function values() { return newIter(ArrIter, { a: this, i: 0, k: 0 }); };
function flatInto(r, a, depth) { for (var i = 0; i < a.length; i++) { if (!(i in a)) continue; if (depth > 0 && Array.isArray(a[i])) flatInto(r, a[i], depth - 1); else r.push(a[i]); } return r; }
function sorted(a, cmp) {
  if (cmp !== undefined) callable(cmp, "The comparison function must be either a function or undefined"); // a stable merge sort
  var n = a.length, un = 0, src = [], i;
  for (i = 0; i < n; i++) if (i in a) { if (a[i] === undefined) un++; else src.push(a[i]); }
  if (cmp === undefined) {
    var allText = true;
    for (i = 0; i < src.length; i++) if (typeof src[i] !== "string") { allText = false; break; }
    if (allText) cmp = function (x, y) { return x < y ? -1 : x > y ? 1 : 0; };
    else cmp = function (x, y) { x = text(x); y = text(y); return x < y ? -1 : x > y ? 1 : 0; };
  }
  var m = src.length, w = 6, lo, j;
  for (lo = 0; lo < m; lo += w) for (i = lo + 1; i < m && i < lo + w; i++) { var v = src[i]; for (j = i - 1; j >= lo && cmp(src[j], v) > 0; j--) src[j + 1] = src[j]; src[j + 1] = v; }
  for (; w < m; w *= 2) {
    var dst = [];
    for (lo = 0; lo < m; lo += 2 * w) {
      var mid = lo + w < m ? lo + w : m, hi = lo + 2 * w < m ? lo + 2 * w : m, p = lo, q = mid;
      while (p < mid && q < hi) dst.push(cmp(src[p], src[q]) <= 0 ? src[p++] : src[q++]);
      while (p < mid) dst.push(src[p++]);
      while (q < hi) dst.push(src[q++]);
    }
    src = dst;
  }
  for (i = 0; i < un; i++) src.push(undefined);
  return src;
}
function joined(a, sep) { var parts = [], n = lenOf(a); for (var i = 0; i < n; i++) { var v = a[i]; parts[i] = v === undefined || v === null ? "" : typeof v === "string" ? v : text(v); } return __n.join(parts, sep); }
var joining = [];
methods(ArrProto, {
  push: function push() { var n = lenOf(this); for (var i = 0; i < arguments.length; i++) this[n + i] = arguments[i]; if (!__n.isArr(this)) this.length = n + arguments.length; return n + arguments.length; },
  pop: function pop() { var n = lenOf(this); if (!n) { this.length = 0; return undefined; } var v = this[n - 1]; delete this[n - 1]; this.length = n - 1; return v; },
  shift: function shift() { if (__n.isArr(this)) return __n.splice(this, 0, 1, [])[0]; var n = lenOf(this); if (!n) return undefined; var v = this[0]; for (var i = 1; i < n; i++) this[i - 1] = this[i]; delete this[n - 1]; this.length = n - 1; return v; },
  unshift: function unshift() { __n.splice(this, 0, 0, __n.slice(arguments, 0, arguments.length)); return this.length; },
  slice: function slice(a, b) { var s = __n.isArr(this) ? this : listOf(Object(this)), n = s.length; a = rel(a, n, 0); b = rel(b, n, n); return __n.slice(s, a, b); },
  splice: function splice(a, d) { var n = this.length; a = rel(a, n, 0); d = arguments.length === 0 ? 0 : arguments.length === 1 ? n - a : Math.min(Math.max(toInt(d), 0), n - a); return __n.splice(this, a, d, __n.slice(arguments, 2, arguments.length)); },
  concat: function concat() {
    var r = __n.isArr(this) ? __n.slice(this, 0, this.length) : [this];
    for (var i = 0; i < arguments.length; i++) {
      var v = arguments[i], sp = isObj(v) ? v[Symbol.isConcatSpreadable] : false;
      if (sp === undefined ? Array.isArray(v) : sp) { var n = v.length, at = r.length; for (var j = 0; j < n; j++) if (j in v) r[at + j] = v[j]; if (r.length < at + n) r.length = at + n; } else r.push(v);
    }
    return r;
  },
  join: function join(sep) {
    for (var i = 0; i < joining.length; i++) if (joining[i] === this) return "";
    joining.push(this);
    try { return joined(this, sep === undefined ? "," : text(sep)); } finally { joining.pop(); }
  },
  reverse: function reverse() { for (var i = 0, j = this.length - 1; i < j; i++, j--) { var t = this[i]; this[i] = this[j]; this[j] = t; } return this; },
  indexOf: function indexOf(v, from) { var n = lenOf(this); for (var i = rel(from, n, 0); i < n; i++) if (this[i] === v && (v !== undefined || i in this)) return i; return -1; },
  lastIndexOf: function lastIndexOf(v, from) { var n = lenOf(this), i = arguments.length > 1 ? toInt(from) : n - 1; if (i < 0) i += n; if (i > n - 1) i = n - 1; for (; i >= 0; i--) if (this[i] === v) return i; return -1; },
  includes: function includes(v, from) { var n = lenOf(this); for (var i = rel(from, n, 0); i < n; i++) if (same0(this[i], v)) return true; return false; },
  forEach: function forEach(f, self) { callable(f); var n = lenOf(this); for (var i = 0; i < n; i++) if (i in this) __n.apply(f, self, [this[i], i, this]); },
  map: function map(f, self) { callable(f); var n = lenOf(this), r = []; for (var i = 0; i < n; i++) if (i in this) r[i] = __n.apply(f, self, [this[i], i, this]); r.length = n; return r; },
  filter: function filter(f, self) { callable(f); var n = lenOf(this), r = []; for (var i = 0; i < n; i++) if (i in this) { var v = this[i]; if (__n.apply(f, self, [v, i, this])) r.push(v); } return r; },
  some: function some(f, self) { callable(f); var n = lenOf(this); for (var i = 0; i < n; i++) if (i in this && __n.apply(f, self, [this[i], i, this])) return true; return false; },
  every: function every(f, self) { callable(f); var n = lenOf(this); for (var i = 0; i < n; i++) if (i in this && !__n.apply(f, self, [this[i], i, this])) return false; return true; },
  find: function find(f, self) { callable(f); for (var i = 0; i < lenOf(this); i++) { var v = this[i]; if (__n.apply(f, self, [v, i, this])) return v; } return undefined; },
  findIndex: function findIndex(f, self) { callable(f); for (var i = 0; i < lenOf(this); i++) if (__n.apply(f, self, [this[i], i, this])) return i; return -1; },
  findLast: function findLast(f, self) { callable(f); for (var i = lenOf(this) - 1; i >= 0; i--) { var v = this[i]; if (__n.apply(f, self, [v, i, this])) return v; } return undefined; },
  findLastIndex: function findLastIndex(f, self) { callable(f); for (var i = lenOf(this) - 1; i >= 0; i--) if (__n.apply(f, self, [this[i], i, this])) return i; return -1; },
  reduce: function reduce(f, a) { callable(f); var n = lenOf(this), i = 0; if (arguments.length < 2) { while (i < n && !(i in this)) i++; if (i >= n) fail(TypeError, "Reduce of empty array with no initial value"); a = this[i++]; } for (; i < n; i++) if (i in this) a = f(a, this[i], i, this); return a; },
  reduceRight: function reduceRight(f, a) { callable(f); var i = lenOf(this) - 1; if (arguments.length < 2) { while (i >= 0 && !(i in this)) i--; if (i < 0) fail(TypeError, "Reduce of empty array with no initial value"); a = this[i--]; } for (; i >= 0; i--) if (i in this) a = f(a, this[i], i, this); return a; },
  sort: function sort(cmp) { var n = this.length, r = sorted(this, cmp), i; for (i = 0; i < r.length; i++) this[i] = r[i]; for (; i < n; i++) delete this[i]; return this; },
  fill: function fill(v, a, b) { var n = lenOf(this); a = rel(a, n, 0); b = rel(b, n, n); for (; a < b; a++) this[a] = v; return this; },
  flat: function flat(d) { return flatInto([], this, d === undefined ? 1 : toInt(d)); },
  flatMap: function flatMap(f, self) { return flatInto([], this.map(f, self), 1); },
  at: function at(i) { i = toInt(i); return this[i < 0 ? i + this.length : i]; },
  keys: function keys() { return newIter(ArrIter, { a: this, i: 0, k: 1 }); },
  entries: function entries() { return newIter(ArrIter, { a: this, i: 0, k: 2 }); },
  values: arrayValues,
  copyWithin: function copyWithin(t, a, b) { var n = this.length, s = this.slice(a, b); t = rel(t, n, 0); for (var i = 0; i < s.length && t + i < n; i++) this[t + i] = s[i]; return this; },
  toReversed: function toReversed() { return arrayFrom(this).reverse(); },
  toSorted: function toSorted(c) { return sorted(arrayFrom(this), c); },
  toSpliced: function toSpliced() { var r = arrayFrom(this); r.splice.apply(r, arguments); return r; },
  "with": function (i, v) { var r = arrayFrom(this); i = toInt(i); if (i < 0) i += r.length; if (i < 0 || i >= r.length) fail(RangeError, "Invalid index : " + i); r[i] = v; return r; },
  toString: function toString() { return typeof this.join === "function" ? this.join() : ObjProto.toString.call(this); },
  toLocaleString: function toLocaleString() { return this.map(function (v) { return v === undefined || v === null ? "" : v.toLocaleString(); }).join(","); }
});
__n.define(ArrProto, ITER, arrayValues, 5);
__n.intrinsic("argumentsIterator", arrayValues);

/* ---- String ---- */
function String(v) {
  var s = arguments.length === 0 ? "" : typeof v === "symbol" ? Symbol.prototype.toString.call(v) : text(v);
  if (isObj(this) && this instanceof String) { var o = __n.box(s); __n.setProto(o, __n.proto(this)); return o; }
  return s;
}
__n.intrinsic("string", String.prototype); __n.setCls(String.prototype, "String"); __n.setSlot(String.prototype, "");
function str(self) { if (self === undefined || self === null) fail(TypeError, "String.prototype method called on null or undefined"); return typeof self === "string" ? self : text(self); }
function isSpace(c) { return c === 32 || (c >= 9 && c <= 13) || c === 160 || c === 0xfeff || c === 0x1680 || (c >= 0x2000 && c <= 0x200a) || c === 0x2028 || c === 0x2029 || c === 0x202f || c === 0x205f || c === 0x3000; }
function trim(s, l, r) { var a = 0, b = s.length; if (l) while (a < b && isSpace(__n.code(s, a))) a++; if (r) while (b > a && isSpace(__n.code(s, b - 1))) b--; return __n.sub(s, a, b); }
function repeat(s, n) { var r = ""; while (n > 0) { if (n & 1) r += s; n = __n.math(0, n / 2); if (n) s += s; } return r; }
function pad(s, n, f, left) { n = toInt(n); f = f === undefined ? " " : text(f); if (n <= s.length || !f) return s; var k = n - s.length, p = __n.sub(repeat(f, __n.math(1, k / f.length)), 0, k); return left ? p + s : s + p; }
function codePoint(s, i) { var c = __n.code(s, i); if (c >= 0xd800 && c < 0xdc00 && i + 1 < s.length) { var d = __n.code(s, i + 1); if (d >= 0xdc00 && d < 0xe000) return (c - 0xd800) * 1024 + d - 0xdc00 + 65536; } return c; }
function viaSymbol(p, sym, s, extra) { var f = p === undefined || p === null || typeof p === "string" ? undefined : p[sym]; return f; }
function expand(t, s, pos, m, groups) { // $1, $& and the like in a replacement
  if (__n.index(t, "$", 0) < 0) return t;
  var r = "", i = 0;
  while (i < t.length) {
    var c = t.charAt(i), d = t.charAt(i + 1);
    if (c !== "$" || d === "") { r += c; i++; continue; }
    if (d === "$") { r += "$"; i += 2; } else if (d === "&") { r += m[0]; i += 2; } else if (d === "`") { r += __n.sub(s, 0, pos); i += 2; } else if (d === "'") { r += __n.sub(s, pos + m[0].length, s.length); i += 2; }
    else if (d >= "0" && d <= "9") {
      var e = t.charAt(i + 2), two = e >= "0" && e <= "9" ? +(d + e) : 0;
      if (two > 0 && two < m.length) { r += m[two] === undefined ? "" : m[two]; i += 3; } else if (+d > 0 && +d < m.length) { r += m[+d] === undefined ? "" : m[+d]; i += 2; } else { r += "$"; i++; }
    } else if (d === "<" && groups !== undefined) { var end = __n.index(t, ">", i); if (end < 0) { r += "$"; i++; } else { var g = groups[__n.sub(t, i + 2, end)]; r += g === undefined ? "" : text(g); i = end + 1; } }
    else { r += "$"; i++; }
  }
  return r;
}
function replaceText(s, p, by, all) {
  p = text(p); var fn = typeof by === "function"; if (!fn) by = text(by);
  var r = [], at = 0, i = __n.index(s, p, 0);
  while (i >= 0) { r.push(__n.sub(s, at, i), fn ? text(by(p, i, s)) : expand(by, s, i, [p])); at = i + p.length; if (!all) break; if (p === "" && i >= s.length) break; i = __n.index(s, p, p === "" ? i + 1 : at); }
  r.push(__n.sub(s, at, s.length));
  return __n.join(r, "");
}
methods(String, {
  fromCharCode: function fromCharCode() { return __n.fromCodes(__n.slice(arguments, 0, arguments.length)); },
  fromCodePoint: function fromCodePoint() { var r = []; for (var i = 0; i < arguments.length; i++) { var c = +arguments[i]; if (!(c >= 0 && c <= 0x10ffff) || c !== toInt(c)) fail(RangeError, "Invalid code point " + arguments[i]); if (c > 65535) { c -= 65536; r.push(0xd800 + (c >> 10), 0xdc00 + (c & 1023)); } else r.push(c); } return __n.fromCodes(r); },
  raw: function raw(t) { var s = t.raw, r = ""; for (var i = 0; i < s.length; i++) { r += s[i]; if (i + 1 < s.length && i + 1 < arguments.length) r += text(arguments[i + 1]); } return r; }
});
var StrIter = iterKind("String Iterator", function (s) { if (s.i >= s.s.length) return { value: undefined, done: true }; var n = codePoint(s.s, s.i) > 65535 ? 2 : 1; s.i += n; return { value: __n.sub(s.s, s.i - n, s.i), done: false }; });
function noRegex(p, what) { if (isObj(p) && __n.cls(p) === "RegExp") fail(TypeError, "First argument to String.prototype." + what + " must not be a regular expression"); return text(p); }
methods(String.prototype, {
  toString: function toString() { return typeof this === "string" ? this : __n.slot(this); },
  valueOf: function valueOf() { return typeof this === "string" ? this : __n.slot(this); },
  charAt: function charAt(i) { var s = str(this); i = toInt(i); return i < 0 || i >= s.length ? "" : __n.sub(s, i, i + 1); },
  charCodeAt: function charCodeAt(i) { var s = str(this); i = toInt(i); return i < 0 || i >= s.length ? NaN : __n.code(s, i); },
  codePointAt: function codePointAt(i) { var s = str(this); i = toInt(i); return i < 0 || i >= s.length ? undefined : codePoint(s, i); },
  at: function at(i) { var s = str(this); i = toInt(i); if (i < 0) i += s.length; return i < 0 || i >= s.length ? undefined : __n.sub(s, i, i + 1); },
  indexOf: function indexOf(t, i) { var s = str(this); i = toInt(i); return __n.index(s, text(t), i < 0 ? 0 : i > s.length ? s.length : i); },
  lastIndexOf: function lastIndexOf(t, i) { var s = str(this); t = text(t); i = +i; i = i !== i ? s.length : toInt(i); if (i < 0) i = 0; if (i > s.length - t.length) i = s.length - t.length; for (; i >= 0; i--) if (__n.sub(s, i, i + t.length) === t) return i; return -1; },
  includes: function includes(t, i) { var s = str(this); t = noRegex(t, "includes"); i = toInt(i); return __n.index(s, t, i < 0 ? 0 : i > s.length ? s.length : i) >= 0; },
  startsWith: function startsWith(t, i) { var s = str(this); t = noRegex(t, "startsWith"); i = rel(i, s.length, 0); return __n.sub(s, i, Math.min(s.length, i + t.length)) === t; },
  endsWith: function endsWith(t, e) { var s = str(this); t = noRegex(t, "endsWith"); e = rel(e, s.length, s.length); return e >= t.length && __n.sub(s, e - t.length, e) === t; },
  slice: function slice(a, b) { var s = str(this), n = s.length; a = rel(a, n, 0); b = rel(b, n, n); return a < b ? __n.sub(s, a, b) : ""; },
  substring: function substring(a, b) { var s = str(this), n = s.length; a = toInt(a); b = b === undefined ? n : toInt(b); a = a < 0 ? 0 : a > n ? n : a; b = b < 0 ? 0 : b > n ? n : b; return a < b ? __n.sub(s, a, b) : __n.sub(s, b, a); },
  substr: function substr(a, k) { var s = str(this), n = s.length; a = rel(a, n, 0); k = k === undefined ? n - a : toInt(k); if (k > n - a) k = n - a; return k > 0 ? __n.sub(s, a, a + k) : ""; },
  toLowerCase: function toLowerCase() { return __n.lower(str(this)); }, toUpperCase: function toUpperCase() { return __n.upper(str(this)); },
  toLocaleLowerCase: function toLocaleLowerCase() { return __n.lower(str(this)); }, toLocaleUpperCase: function toLocaleUpperCase() { return __n.upper(str(this)); },
  trim: function () { return trim(str(this), true, true); }, trimStart: function trimStart() { return trim(str(this), true, false); }, trimEnd: function trimEnd() { return trim(str(this), false, true); },
  trimLeft: function trimLeft() { return trim(str(this), true, false); }, trimRight: function trimRight() { return trim(str(this), false, true); },
  repeat: function (n) { n = toInt(n); if (n < 0 || n === Infinity) fail(RangeError, "Invalid count value: " + n); return repeat(str(this), n); },
  padStart: function padStart(n, f) { return pad(str(this), n, f, true); }, padEnd: function padEnd(n, f) { return pad(str(this), n, f, false); },
  concat: function concat() { var s = str(this); for (var i = 0; i < arguments.length; i++) s += text(arguments[i]); return s; },
  normalize: function normalize(f) { return __n.norm(str(this), f === undefined ? "NFC" : text(f)); },
  localeCompare: function localeCompare(o) { return collate(str(this), text(o)); },
  split: function split(p, limit) {
    var f = viaSymbol(p, Symbol.split);
    if (f !== undefined) return __n.apply(f, p, [this, limit]);
    var s = str(this), r = [], n = limit === undefined ? 4294967295 : limit >>> 0, i;
    if (p === undefined) return n ? [s] : [];
    p = text(p);
    if (p === "") { for (i = 0; i < s.length && i < n; i++) r[i] = __n.sub(s, i, i + 1); return r; }
    var at = 0;
    while (r.length < n) { i = __n.index(s, p, at); if (i < 0) { r.push(__n.sub(s, at, s.length)); break; } r.push(__n.sub(s, at, i)); at = i + p.length; }
    return r;
  },
  replace: function replace(p, by) { var f = viaSymbol(p, Symbol.replace); if (f !== undefined) return __n.apply(f, p, [str(this), by]); return replaceText(str(this), p, by, false); },
  replaceAll: function replaceAll(p, by) { var f = viaSymbol(p, Symbol.replace); if (f !== undefined) { if (__n.cls(p) === "RegExp" && p.flags.indexOf("g") < 0) fail(TypeError, "replaceAll must be called with a global RegExp"); return __n.apply(f, p, [str(this), by]); } return replaceText(str(this), p, by, true); },
  match: function match(p) { var f = viaSymbol(p, Symbol.match); if (f !== undefined) return __n.apply(f, p, [str(this)]); return new RegExp(p === undefined ? "" : p)[Symbol.match](str(this)); },
  matchAll: function matchAll(p) { var f = viaSymbol(p, Symbol.matchAll); if (f !== undefined) { if (p.flags.indexOf("g") < 0) fail(TypeError, "String.prototype.matchAll called with a non-global RegExp argument"); return __n.apply(f, p, [str(this)]); } return new RegExp(p, "g")[Symbol.matchAll](str(this)); },
  search: function search(p) { var r = isObj(p) && __n.cls(p) === "RegExp" ? p : new RegExp(p), m = matchAt(__n.slot(r), str(this), 0, false); return m === null ? -1 : m[0]; },
  isWellFormed: function isWellFormed() { return true; },
  anchor: function anchor(n) { return '<a name="' + n + '">' + this + "</a>"; }
});
__n.define(String.prototype, ITER, function () { return newIter(StrIter, { s: str(this), i: 0 }); }, 5);
function collate(a, b) { // letters before case, as the root collation orders plain Latin text
  if (a === b) return 0;
  var x = __n.lower(a), y = __n.lower(b), n = Math.min(x.length, y.length);
  for (var i = 0; i < n; i++) { var p = weight(__n.code(x, i)), q = weight(__n.code(y, i)); if (p !== q) return p < q ? -1 : 1; }
  if (x.length !== y.length) return x.length < y.length ? -1 : 1;
  for (i = 0; i < n; i++) if (a.charAt(i) !== b.charAt(i)) return a.charAt(i) === x.charAt(i) ? -1 : 1;
  return 0;
}
var PUNCT = "_-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$";
function weight(c) { if (c > 127) __n.trap("localeCompare of text that is not ASCII"); if (c <= 32) return c; var i = PUNCT.indexOf(__n.fromCodes([c])); return i >= 0 ? 40 + i : c >= 48 && c <= 57 ? 100 + c : 200 + c; }

/* ---- Number, Boolean, BigInt, Math ---- */
function Number(v) { var n = arguments.length ? (typeof v === "bigint" ? __n.bigNum(v) : +v) : 0; if (isObj(this) && this instanceof Number) { var o = __n.box(n); __n.setProto(o, __n.proto(this)); return o; } return n; }
__n.intrinsic("number", Number.prototype); __n.setCls(Number.prototype, "Number"); __n.setSlot(Number.prototype, 0);
function Boolean(v) { v = !!v; if (isObj(this) && this instanceof Boolean) return __n.box(v); return v; }
__n.intrinsic("boolean", Boolean.prototype); __n.setCls(Boolean.prototype, "Boolean"); __n.setSlot(Boolean.prototype, false);
function BigInt(v) { return __n.bigFrom(isObj(v) ? __n.prim(v, "number") : v); }
__n.intrinsic("bigint", BigInt.prototype);
methods(BigInt.prototype, { toString: function toString(r) { return __n.bigStr(typeof this === "bigint" ? this : __n.slot(this), r === undefined ? 10 : r); }, valueOf: function valueOf() { return typeof this === "bigint" ? this : __n.slot(this); }, toLocaleString: function toLocaleString() { return grouped(__n.bigStr(this, 10)); } });
methods(BigInt, { asUintN: function asUintN(n, v) { var m = BigInt(1), i; for (i = 0; i < n; i++) m = m * BigInt(2); v = v % m; return v < BigInt(0) ? v + m : v; }, asIntN: function asIntN(n, v) { var m = BigInt(1), i; for (i = 0; i < n; i++) m = m * BigInt(2); v = BigInt.asUintN(n, v); return v * BigInt(2) >= m ? v - m : v; } });
tag(BigInt, "BigInt");
__n.intrinsic("symbol", Symbol.prototype);
function numOf(v) { if (typeof v === "number") return v; if (isObj(v) && __n.cls(v) === "Number") return __n.slot(v); fail(TypeError, "Number.prototype.valueOf requires that 'this' be a Number"); }
// Rounds a plain decimal text half up to d places.
function roundText(s, d) {
  var dot = s.indexOf("."), a = dot < 0 ? s : s.slice(0, dot), b = dot < 0 ? "" : s.slice(dot + 1);
  while (b.length <= d) b += "0";
  var up = __n.code(b, d) >= 53, digits = a + b.slice(0, d);
  if (up) { var i = digits.length - 1, tail = ""; while (i >= 0 && digits.charAt(i) === "9") { tail += "0"; i--; } digits = i < 0 ? "1" + tail : digits.slice(0, i) + __n.fromCodes([__n.code(digits, i) + 1]) + tail; }
  return d ? digits.slice(0, digits.length - d) + "." + digits.slice(digits.length - d) : digits;
}
function toFixed(d) {
  var x = numOf(this); d = toInt(d);
  if (d < 0 || d > 100) fail(RangeError, "toFixed() digits argument must be between 0 and 100");
  if (x !== x || Math.abs(x) >= 1e21) return "" + x;
  var s = roundText(__n.exact(Math.abs(x)), d);
  return x < 0 ? "-" + s : s;
}
// The digits of |x| rounded to p places and the exponent of the first one.
function sci(x, p) {
  var s = __n.exact(x), dot = s.indexOf("."), all = s.slice(0, dot) + s.slice(dot + 1), first = 0;
  while (first < all.length && all.charAt(first) === "0") first++;
  var e = dot - 1 - first;
  if (first + p >= all.length || e < -40) { // too small for the plain text: x is m / 2^k, so its digits are those of m * 5^k
    var m = x, k = 0; while (m !== __n.math(0, m)) { m *= 2; k++; }
    var big = __n.bigFrom(m), five = __n.bigFrom(5), left = k; while (left > 0) { if (left & 1) big = big * five; five = five * five; left >>= 1; }
    all = __n.bigStr(big, 10); first = 0; e = all.length - 1 - k; all += repeat("0", p + 1);
  }
  var r = roundText(all.slice(first, first + p) + "." + all.slice(first + p), 0);
  if (r.length > p) { r = r.slice(0, p); e++; }
  return [r, e];
}
function expText(d, e) { return d.charAt(0) + (d.length > 1 ? "." + d.slice(1) : "") + "e" + (e < 0 ? "-" : "+") + Math.abs(e); }
function radix(x, r) {
  if (r < 2 || r > 36) fail(RangeError, "toString() radix must be between 2 and 36");
  if (x !== x) return "NaN"; if (x === Infinity) return "Infinity"; if (x === -Infinity) return "-Infinity";
  var neg = x < 0, D = "0123456789abcdefghijklmnopqrstuvwxyz"; if (neg) x = -x;
  var i = __n.math(0, x), f = x - i, s = "";
  if (i === 0) s = "0"; while (i >= 9007199254740992 * r) { i /= r; s = "0" + s; } while (i > 0) { var m = i % r; s = D.charAt(__n.math(0, m)) + s; i = (i - m) / r; }
  if (f > 0) { // as few digits as tell the number apart from its neighbours
    var delta = Math.max(0.5 * (nextUp(x) - x), 5e-324), out = [];
    do { f *= r; delta *= r; var dg = __n.math(0, f); out.push(dg); f -= dg; if (f > 0.5 || (f === 0.5 && (dg & 1))) { if (f + delta > 1) { for (var j = out.length - 1; ; j--) { if (j < 0) { s = radix(__n.math(0, x) + 1, r); break; } if (out[j] + 1 < r) { out[j]++; break; } out.pop(); } break; } } } while (f >= delta);
    if (out.length) { s += "."; for (var k = 0; k < out.length; k++) s += D.charAt(out[k]); }
  }
  return neg ? "-" + s : s;
}
function nextUp(x) { var e = 1; if (x >= 1) { while (e * 2 <= x) e *= 2; } else while (e > x) e /= 2; return x + e * 2.220446049250313e-16; }
function grouped(s) { var neg = s.charAt(0) === "-"; if (neg) s = s.slice(1); var dot = s.indexOf("."), a = dot < 0 ? s : s.slice(0, dot), r = ""; while (a.length > 3) { r = "," + a.slice(a.length - 3) + r; a = a.slice(0, a.length - 3); } return (neg ? "-" : "") + a + r + (dot < 0 ? "" : s.slice(dot)); }
methods(Number.prototype, {
  toString: function toString(r) { var x = numOf(this); r = r === undefined ? 10 : toInt(r); return r === 10 ? "" + x : radix(x, r); },
  valueOf: function valueOf() { return numOf(this); },
  toFixed: toFixed,
  toPrecision: function toPrecision(p) {
    var x = numOf(this); if (p === undefined || x !== x || x === Infinity || x === -Infinity) return "" + x;
    p = toInt(p); if (p < 1 || p > 100) fail(RangeError, "toPrecision() argument must be between 1 and 100");
    var neg = x < 0 ? "-" : ""; x = Math.abs(x);
    if (x === 0) return neg + (p > 1 ? "0." + repeat("0", p - 1) : "0");
    var a = sci(x, p), d = a[0], e = a[1];
    if (e < -6 || e >= p) return neg + expText(d, e);
    if (e === p - 1) return neg + d;
    return neg + (e >= 0 ? d.slice(0, e + 1) + "." + d.slice(e + 1) : "0." + repeat("0", -e - 1) + d);
  },
  toExponential: function toExponential(f) {
    var x = numOf(this); if (x !== x || x === Infinity || x === -Infinity) return "" + x;
    var neg = x < 0 ? "-" : ""; x = Math.abs(x);
    if (x === 0) return neg + "0" + (f ? "." + repeat("0", f) : "") + "e+0";
    if (f === undefined) { // the digits that the number is printed with
      var s = "" + x, k = s.indexOf("e"), e = k < 0 ? 0 : +s.slice(k + 1), m = k < 0 ? s : s.slice(0, k), dot = m.indexOf("."), d = dot < 0 ? m : m.slice(0, dot) + m.slice(dot + 1);
      e += (dot < 0 ? m.length : dot) - 1;
      while (d.charAt(0) === "0") { d = d.slice(1); e--; }
      while (d.length > 1 && d.charAt(d.length - 1) === "0") d = d.slice(0, d.length - 1);
      return neg + expText(d, e);
    }
    var a = sci(x, toInt(f) + 1); return neg + expText(a[0], a[1]);
  },
  toLocaleString: function toLocaleString(l, o) {
    var x = numOf(this), lo = 0, hi = 3; if (o !== undefined) { for (var k in o) if (k !== "minimumFractionDigits" && k !== "maximumFractionDigits") __n.trap("Number.toLocaleString option " + k); if (o.minimumFractionDigits !== undefined) { lo = o.minimumFractionDigits; hi = Math.max(3, lo); } if (o.maximumFractionDigits !== undefined) hi = o.maximumFractionDigits; }
    if (l !== undefined && l !== "en-US" && l !== "en") __n.trap("Number.toLocaleString for " + text(l));
    if (x !== x) return "NaN"; if (Math.abs(x) === Infinity) return x < 0 ? "-∞" : "∞";
    var s = roundText(__n.exact(Math.abs(x)), hi), dot = s.indexOf("."); if (dot >= 0) { var end = s.length; while (end > dot + 1 + lo && s.charAt(end - 1) === "0") end--; if (end === dot + 1) end = dot; s = s.slice(0, end); }
    return (x < 0 && +s !== 0 ? "-" : "") + grouped(s);
  }
});
methods(Boolean.prototype, { toString: function toString() { return "" + (isObj(this) ? __n.slot(this) : this); }, valueOf: function valueOf() { return isObj(this) ? __n.slot(this) : this; } });
function parseFloat(v) {
  var s = trim(text(v), true, false), i = 0, n = s.length, d = 0;
  if (s.charAt(0) === "+" || s.charAt(0) === "-") i = 1;
  if (__n.sub(s, i, Math.min(n, i + 8)) === "Infinity") return s.charAt(0) === "-" ? -Infinity : Infinity;
  while (i < n && isDigit(__n.code(s, i))) { i++; d++; }
  if (s.charAt(i) === "." ) { var save = i++, q = 0; while (i < n && isDigit(__n.code(s, i))) { i++; q++; } if (!q && !d) i = save; d += q; }
  if (!d) return NaN;
  if (s.charAt(i) === "e" || s.charAt(i) === "E") { var j = i + 1; if (s.charAt(j) === "+" || s.charAt(j) === "-") j++; if (j < n && isDigit(__n.code(s, j))) { while (j < n && isDigit(__n.code(s, j))) j++; i = j; } }
  return +__n.sub(s, 0, i);
}
function isDigit(c) { return c >= 48 && c <= 57; }
function digitOf(c) { return c >= 48 && c <= 57 ? c - 48 : c >= 97 && c <= 122 ? c - 87 : c >= 65 && c <= 90 ? c - 55 : 99; }
function parseInt(v, r) {
  var s = trim(text(v), true, true), i = 0, neg = false; r = r === undefined ? 0 : r | 0;
  if (s.charAt(0) === "+" || s.charAt(0) === "-") { neg = s.charAt(0) === "-"; i = 1; }
  if ((r === 0 || r === 16) && s.charAt(i) === "0" && (s.charAt(i + 1) === "x" || s.charAt(i + 1) === "X")) { i += 2; r = 16; }
  if (r === 0) r = 10; if (r < 2 || r > 36) return NaN;
  var a = i, x = 0; while (i < s.length && digitOf(__n.code(s, i)) < r) { x = x * r + digitOf(__n.code(s, i)); i++; }
  if (i === a) return NaN;
  if (r === 10 && i - a > 15) x = +__n.sub(s, a, i);
  return neg ? -x : x;
}
function finite(v) { return typeof v === "number" && v === v && v !== Infinity && v !== -Infinity; }
methods(Number, {
  isInteger: function isInteger(v) { return finite(v) && toInt(v) === v; }, isSafeInteger: function isSafeInteger(v) { return finite(v) && toInt(v) === v && Math.abs(v) <= 9007199254740991; },
  isFinite: finite, isNaN: function isNaN(v) { return typeof v === "number" && v !== v; }, parseFloat: parseFloat, parseInt: parseInt
});
(function (c) { for (var k in c) __n.define(Number, k, c[k], 0); })({ MAX_SAFE_INTEGER: 9007199254740991, MIN_SAFE_INTEGER: -9007199254740991, MAX_VALUE: 1.7976931348623157e308, MIN_VALUE: 5e-324, EPSILON: 2.220446049250313e-16, POSITIVE_INFINITY: Infinity, NEGATIVE_INFINITY: -Infinity, NaN: NaN });
var Math = {};
(function (names) { for (var i = 0; i < names.length; i++) (function (i) { var f = function (x) { return __n.math(i, +x); }; __n.define(f, "name", names[i], 4); hidden(Math, names[i], f); })(i); })
  (["floor", "ceil", "sqrt", "cbrt", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "exp", "expm1", "log", "log2", "log10", "log1p", "fround"]);
methods(Math, {
  abs: function abs(x) { x = +x; return x < 0 || (x === 0 && 1 / x < 0) ? -x : x; }, trunc: function trunc(x) { x = +x; return x < 0 ? Math.ceil(x) : Math.floor(x); }, sign: function sign(x) { x = +x; return x > 0 ? 1 : x < 0 ? -1 : x; },
  round: function round(x) { x = +x; if (x !== x || Math.abs(x) >= 4503599627370496) return x; if (x < 0 && x >= -0.5) return -0; var f = Math.floor(x); return x - f >= 0.5 ? f + 1 : f; },
  max: function max() { var r = -Infinity; for (var i = 0; i < arguments.length; i++) { var x = +arguments[i]; if (x !== x) r = NaN; else if (x > r || (x === 0 && r === 0 && 1 / r < 0)) r = x; } return r; },
  min: function min() { var r = Infinity; for (var i = 0; i < arguments.length; i++) { var x = +arguments[i]; if (x !== x) r = NaN; else if (x < r || (x === 0 && r === 0 && 1 / x < 0)) r = x; } return r; },
  pow: function pow(a, b) { if (typeof a === "bigint" && typeof b === "bigint") return a ** b; return __n.pow(+a, +b); }, atan2: function atan2(a, b) { return __n.atan2(+a, +b); }, random: function random() { return __n.random(); },
  hypot: function hypot() { var m = 0, s = 0, i; for (i = 0; i < arguments.length; i++) { var x = Math.abs(+arguments[i]); if (x === Infinity) return Infinity; if (x !== x) m = NaN; else if (x > m) m = x; } if (m === 0 || m !== m) return m; var c = 0; for (i = 0; i < arguments.length; i++) { var y = arguments[i] / m, t = y * y - c, z = s + t; c = z - s - t; s = z; } return Math.sqrt(s) * m; },
  imul: function imul(a, b) { a |= 0; b |= 0; return (((a >>> 16) * b << 16) + (a & 65535) * b) | 0; },
  clz32: function clz32(x) { x = x >>> 0; var n = 32; while (x) { x >>>= 1; n--; } return n; }
});
(function (c) { for (var k in c) __n.define(Math, k, c[k], 0); })({ PI: 3.141592653589793, E: 2.718281828459045, LN2: 0.6931471805599453, LN10: 2.302585092994046, LOG2E: 1.4426950408889634, LOG10E: 0.4342944819032518, SQRT2: 1.4142135623730951, SQRT1_2: 0.7071067811865476 });
__n.define(Math, TAG, "Math", 4);
