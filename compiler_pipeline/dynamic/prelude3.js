
/* ---- Date ---- */
var DAY = 86400000, WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function days(y, m) { y += Math.floor(m / 12); m = ((m % 12) + 12) % 12; var a = m < 2 ? y - 1 : y, era = Math.floor(a / 400), yoe = a - era * 400, mp = (m + 10) % 12, doy = Math.floor((153 * mp + 2) / 5); return era * 146097 + yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy - 719468; }
function makeTime(f) { for (var i = 0; i < 7; i++) { f[i] = +f[i]; if (!finite(f[i])) return NaN; f[i] = toInt(f[i]); } return (days(f[0], f[1]) + f[2] - 1) * DAY + f[3] * 3600000 + f[4] * 60000 + f[5] * 1000 + f[6]; }
function fields(t) { var d = Math.floor(t / DAY), ms = t - d * DAY, z = d + 719468, era = Math.floor(z / 146097), doe = z - era * 146097, yoe = Math.floor((doe - Math.floor(doe / 1460) + Math.floor(doe / 36524) - Math.floor(doe / 146096)) / 365), doy = doe - (365 * yoe + Math.floor(yoe / 4) - Math.floor(yoe / 100)), mp = Math.floor((5 * doy + 2) / 153), m = mp < 10 ? mp + 2 : mp - 10; return [yoe + era * 400 + (m < 2 ? 1 : 0), m, doy - Math.floor((153 * mp + 2) / 5) + 1, Math.floor(ms / 3600000), Math.floor(ms / 60000) % 60, Math.floor(ms / 1000) % 60, ms % 1000, ((d + 4) % 7 + 7) % 7]; }
function offset(t) { return t !== t ? 0 : __n.tz(t); }
function toUtc(l) { var o = offset(l - offset(l) * 60000); return l - o * 60000; }
function clip(t) { return !(Math.abs(t) <= 8.64e15) ? NaN : toInt(t) + 0; }
function parseDate(s) {
  var m = /^([+-]\d{6}|\d{4})(?:-(\d\d)(?:-(\d\d))?)?(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:[.,](\d{1,9}))?)?)?\s*(Z|[+-]\d\d:?\d\d)?$/.exec(s), t;
  if (m) {
    if (+m[2] > 12 || +m[3] > 31 || +m[4] > 24 || +m[5] > 59 || +m[6] > 59) return NaN;
    t = makeTime([m[1], (m[2] || 1) - 1, m[3] || 1, m[4] || 0, m[5] || 0, m[6] || 0, m[7] ? +(m[7] + "00").slice(0, 3) : 0]);
    if (m[8] && m[8] !== "Z") return t - (m[8].charAt(0) === "-" ? -1 : 1) * (+m[8].slice(1, 3) * 60 + +m[8].slice(-2)) * 60000;
    return m[8] || (!m[4] && s.length <= 10) ? t : toUtc(t);
  }
  m = /^(?:[A-Za-z]{3,9},?\s+)?(?:([A-Za-z]{3,9})\.?\s+(\d{1,2})|(\d{1,2})\s+([A-Za-z]{3,9})),?\s+(\d{4})(?:,?\s+(\d{1,2}):(\d\d)(?::(\d\d))?\s*(AM|PM)?)?\s*(GMT|UTC|Z)?([+-]\d{4})?(?:\s*\(.*\))?$/i.exec(s);
  if (m) {
    var k = MN.indexOf((m[1] || m[4]).charAt(0).toUpperCase() + (m[1] || m[4]).slice(1, 3).toLowerCase()); if (k < 0) return NaN;
    var h = +(m[6] || 0); if (m[9]) h = h % 12 + (/pm/i.test(m[9]) ? 12 : 0);
    t = makeTime([m[5], k, m[2] || m[3], h, m[7] || 0, m[8] || 0, 0]);
    if (m[11]) return t - (m[11].charAt(0) === "-" ? -1 : 1) * (+m[11].slice(1, 3) * 60 + +m[11].slice(3)) * 60000;
    return m[10] ? t : toUtc(t);
  }
  m = /^(\d{1,4})[\/-](\d{1,2})[\/-](\d{1,4})(?:\s+(\d{1,2}):(\d\d)(?::(\d\d))?)?$/.exec(s);
  if (m) return toUtc(m[1].length === 4 ? makeTime([m[1], m[2] - 1, m[3], m[4] || 0, m[5] || 0, m[6] || 0, 0]) : makeTime([+m[3] < 50 ? +m[3] + 2000 : +m[3] < 100 ? +m[3] + 1900 : m[3], m[1] - 1, m[2], m[4] || 0, m[5] || 0, m[6] || 0, 0]));
  return NaN;
}
function two(n) { return n < 10 ? "0" + n : "" + n; }
function Date(y, mo, d, h, mi, s, ms) {
  if (!(isObj(this) && this instanceof Date)) return new Date().toString();
  var t, n = arguments.length;
  if (n === 0) t = __n.now();
  else if (n === 1) { if (isObj(y) && __n.cls(y) === "Date") t = __n.slot(y); else { var v = isObj(y) ? __n.prim(y, "default") : y; t = typeof v === "string" ? parseDate(v) : +v; } }
  else { y = +y; t = toUtc(makeTime([y >= 0 && y <= 99 ? 1900 + y : y, mo, d === undefined ? 1 : d, h === undefined ? 0 : h, mi === undefined ? 0 : mi, s === undefined ? 0 : s, ms === undefined ? 0 : ms])); }
  __n.setCls(this, "Date"); __n.setSlot(this, clip(t));
}
methods(Date, { now: function now() { return __n.now(); }, parse: function parse(s) { return clip(parseDate(text(s))); }, UTC: function UTC(y, mo, d, h, mi, s, ms) { y = +y; return clip(makeTime([y >= 0 && y <= 99 ? 1900 + y : y, mo === undefined ? 0 : mo, d === undefined ? 1 : d, h || 0, mi || 0, s || 0, ms || 0])); } });
function timeOf(d) { var t = isObj(d) && __n.cls(d) === "Date" ? __n.slot(d) : undefined; if (t === undefined) fail(TypeError, "this is not a Date object."); return t; }
(function () {
  var parts = ["FullYear", "Month", "Date", "Hours", "Minutes", "Seconds", "Milliseconds", "Day"];
  for (var i = 0; i < 8; i++) (function (i) {
    var n = parts[i];
    hidden(Date.prototype, "get" + n, function () { var t = timeOf(this); return t !== t ? NaN : fields(t + offset(t) * 60000)[i]; });
    hidden(Date.prototype, "getUTC" + n, function () { var t = timeOf(this); return t !== t ? NaN : fields(t)[i]; });
    if (i === 7) return;
    function setter(utc) { return function () { var t = timeOf(this); if (t !== t) { if (i) return NaN; t = 0; } var f = fields(utc ? t : t + offset(t) * 60000); for (var j = 0; j < arguments.length && i + j < 7; j++) f[i + j] = arguments[j]; t = makeTime(f); __n.setSlot(this, clip(utc ? t : toUtc(t))); return __n.slot(this); }; }
    hidden(Date.prototype, "set" + n, setter(false)); hidden(Date.prototype, "setUTC" + n, setter(true));
  })(i);
})();
function dateText(f) { return WD[f[7]] + " " + MN[f[1]] + " " + two(f[2]) + " " + pad("" + f[0], 4, "0", true); }
function localFields(d) { var t = timeOf(d); return t !== t ? null : fields(t + offset(t) * 60000); }
function clock12(f) { return (f[3] % 12 || 12) + ":" + two(f[4]) + ":" + two(f[5]) + " " + (f[3] < 12 ? "AM" : "PM"); }
function plainLocale(l, o, what) { if ((l !== undefined && l !== "en-US" && l !== "en") || o !== undefined) __n.trap("Date." + what + " with a locale or options"); }
methods(Date.prototype, {
  getTime: function getTime() { return timeOf(this); }, valueOf: function valueOf() { return timeOf(this); }, setTime: function setTime(t) { __n.setSlot(this, clip(+t)); return __n.slot(this); }, getYear: function getYear() { return this.getFullYear() - 1900; },
  getTimezoneOffset: function getTimezoneOffset() { return 0 - offset(timeOf(this)); },
  toISOString: function toISOString() { var t = timeOf(this); if (t !== t) fail(RangeError, "Invalid time value"); var f = fields(t), y = f[0]; return (y < 0 || y > 9999 ? (y < 0 ? "-" : "+") + pad("" + Math.abs(y), 6, "0", true) : pad("" + y, 4, "0", true)) + "-" + two(f[1] + 1) + "-" + two(f[2]) + "T" + two(f[3]) + ":" + two(f[4]) + ":" + two(f[5]) + "." + pad("" + f[6], 3, "0", true) + "Z"; },
  toJSON: function toJSON() { var t = timeOf(this); return t !== t ? null : this.toISOString(); },
  toString: function toString() { var f = localFields(this); if (!f) return "Invalid Date"; return dateText(f) + " " + this.toTimeString(); },
  toDateString: function toDateString() { var f = localFields(this); return f ? dateText(f) : "Invalid Date"; },
  toTimeString: function toTimeString() { var f = localFields(this); if (!f) return "Invalid Date"; var o = offset(timeOf(this)), a = Math.abs(o); return two(f[3]) + ":" + two(f[4]) + ":" + two(f[5]) + " GMT" + (o < 0 ? "-" : "+") + two(Math.floor(a / 60)) + two(a % 60) + " (" + __n.tzName(timeOf(this)) + ")"; },
  toUTCString: function toUTCString() { var t = timeOf(this); if (t !== t) return "Invalid Date"; var f = fields(t); return WD[f[7]] + ", " + two(f[2]) + " " + MN[f[1]] + " " + pad("" + f[0], 4, "0", true) + " " + two(f[3]) + ":" + two(f[4]) + ":" + two(f[5]) + " GMT"; },
  toLocaleDateString: function toLocaleDateString(l, o) { plainLocale(l, o, "toLocaleDateString"); var f = localFields(this); return f ? f[1] + 1 + "/" + f[2] + "/" + f[0] : "Invalid Date"; },
  toLocaleTimeString: function toLocaleTimeString(l, o) { plainLocale(l, o, "toLocaleTimeString"); var f = localFields(this); return f ? clock12(f) : "Invalid Date"; },
  toLocaleString: function toLocaleString(l, o) { plainLocale(l, o, "toLocaleString"); var f = localFields(this); return f ? f[1] + 1 + "/" + f[2] + "/" + f[0] + ", " + clock12(f) : "Invalid Date"; }
});
hidden(Date.prototype, "toGMTString", Date.prototype.toUTCString);
method(Date, Symbol.toPrimitive, function (h) { return h === "number" ? this.valueOf() : this.toString(); });

/* ---- Reflect and Proxy ---- */
function proxyHook(name, o, a, b, c) {
  var s = __n.slot(o), target = s[0], h = s[1];
  if (h === null) fail(TypeError, "Cannot perform '" + name + "' on a proxy that has been revoked");
  var f = h[name];
  if (f !== undefined && f !== null) {
    if (name === "ownKeys") return __n.apply(f, h, [target]);
    return __n.apply(f, h, name === "get" ? [target, a, b] : name === "set" ? [target, a, b, c] : name === "apply" || name === "construct" || name === "defineProperty" ? [target, a, b] : [target, a]);
  }
  return Reflect[name](target, a, b, c);
}
__n.intrinsic("proxy", proxyHook);
var Reflect = {};
methods(Reflect, {
  get: function (o, k, r) { return __n.getWith(o, key(k), r === undefined ? o : r); }, set: function (o, k, v, r) { return __n.setWith(o, key(k), v, r === undefined ? o : r); }, has: function (o, k) { return k in o; }, deleteProperty: function deleteProperty(o, k) { return __n.del(o, key(k)); },
  ownKeys: function (o) { return ownKeys(o, 1).concat(ownKeys(o, 2)); }, getPrototypeOf: Object.getPrototypeOf, setPrototypeOf: function (o, p) { Object.setPrototypeOf(o, p); return true; },
  getOwnPropertyDescriptor: getDesc, defineProperty: function (o, k, d) { try { defineProp(o, k, d); return true; } catch (e) { return false; } }, isExtensible: Object.isExtensible, preventExtensions: function (o) { Object.preventExtensions(o); return true; },
  apply: function (f, self, args) { return __n.apply(f, self, listOf(args)); }, construct: function (f, args, nt) { return __n.construct(f, listOf(args), nt === undefined ? f : nt); }
});
__n.define(Reflect, TAG, "Reflect", 4);
function Proxy(t, h) { if (!isObj(t) || !isObj(h)) fail(TypeError, "Cannot create proxy with a non-object as target or handler"); return __n.proxy([t, h], typeof t === "function"); }
hidden(Proxy, "revocable", function (t, h) { var p = new Proxy(t, h); return { proxy: p, revoke: function () { __n.slot(p)[1] = null; } }; });

/* ---- Typed arrays: each one owns its numbers; a shared buffer is refused ---- */
function utf8(s) { var r = []; for (var i = 0; i < s.length; i++) { var c = codePoint(s, i); if (c > 65535) i++; else if (c >= 0xd800 && c < 0xe000) c = 0xfffd; if (c < 128) r.push(c); else if (c < 2048) r.push(192 | c >> 6, 128 | c & 63); else if (c < 65536) r.push(224 | c >> 12, 128 | c >> 6 & 63, 128 | c & 63); else r.push(240 | c >> 18, 128 | c >> 12 & 63, 128 | c >> 6 & 63, 128 | c & 63); } return r; }
function fromUtf8(b) {
  var r = [], i = 0, n = b.length;
  while (i < n) {
    var c = b[i++], more = c < 128 ? 0 : c >= 0xc2 && c < 0xe0 ? 1 : c >= 0xe0 && c < 0xf0 ? 2 : c >= 0xf0 && c < 0xf5 ? 3 : -1;
    if (more < 0) { r.push(0xfffd); continue; }
    var k = more === 0 ? c : more === 1 ? c & 31 : more === 2 ? c & 15 : c & 7, ok = true;
    for (var j = 0; j < more; j++) { var d = i < n ? b[i] : -1; if ((d & 0xc0) !== 0x80 || d < 0 || (j === 0 && ((c === 0xe0 && d < 0xa0) || (c === 0xed && d > 0x9f) || (c === 0xf0 && d < 0x90) || (c === 0xf4 && d > 0x8f)))) { ok = false; break; } k = k << 6 | d & 63; i++; }
    if (!ok) r.push(0xfffd); else if (k > 65535) { k -= 65536; r.push(0xd800 + (k >> 10), 0xdc00 + (k & 1023)); } else r.push(k);
  }
  return __n.fromCodes(r);
}
var TypedProto = __n.objNew(ObjProto);
(function () { var names = ["at", "every", "fill", "find", "findIndex", "findLast", "findLastIndex", "forEach", "includes", "indexOf", "join", "lastIndexOf", "reduce", "reduceRight", "reverse", "some", "keys", "entries", "values", "copyWithin", "toString"]; for (var i = 0; i < names.length; i++) hidden(TypedProto, names[i], ArrProto[names[i]]); })();
__n.define(TypedProto, ITER, arrayValues, 5);
methods(TypedProto, {
  map: function (f, self) { var r = new this.constructor(this.length); for (var i = 0; i < this.length; i++) r[i] = __n.apply(f, self, [this[i], i, this]); return r; },
  filter: function (f, self) { return new this.constructor(ArrProto.filter.call(this, f, self)); }, slice: function (a, b) { return new this.constructor(plain(this).slice(a, b)); },
  subarray: function subarray(a, b) { __n.trap("subarray, which shares its memory"); }, sort: function (c) { var r = sorted(plain(this), c || function (x, y) { return x - y; }); for (var i = 0; i < r.length; i++) this[i] = r[i]; return this; },
  set: function (a, at) { at = at === undefined ? 0 : toInt(at); a = plain(a); if (at < 0 || at + a.length > this.length) fail(RangeError, "offset is out of bounds"); for (var i = 0; i < a.length; i++) this[at + i] = a[i]; }
});
getter(TypedProto, "byteLength", function () { return this.length * this.BYTES_PER_ELEMENT; }); getter(TypedProto, "byteOffset", function () { return 0; });
getter(TypedProto, "buffer", function () { return new ArrayBuffer(this); });
function plain(a) { var r = [], n = lenOf(a); for (var i = 0; i < n; i++) r[i] = a[i]; return r; }
function ArrayBuffer(n) { __n.setCls(this, "ArrayBuffer"); __n.setSlot(this, typeof n === "number" ? { n: n, a: null } : { n: n.byteLength, a: n }); }
getter(ArrayBuffer.prototype, "byteLength", function () { return __n.slot(this).n; }); tag(ArrayBuffer, "ArrayBuffer");
hidden(ArrayBuffer, "isView", function isView(v) { return isObj(v) && __n.elt(v) > 0; });
var Typed = [null];
(function (names, sizes) {
  for (var i = 0; i < names.length; i++) (function (kind, name, size) {
    var C = function (v, at, n) {
      if (!isObj(this)) fail(TypeError, "Constructor " + name + " requires 'new'");
      var src = [], len = 0;
      if (isObj(v) && __n.cls(v) === "ArrayBuffer") { var b = __n.slot(v); if (b.a !== null) { if (b.a.BYTES_PER_ELEMENT !== size || at || n !== undefined) __n.trap("a second view of an ArrayBuffer"); src = b.a; len = src.length; } else { if (at) __n.trap("a view into the middle of an ArrayBuffer"); len = n === undefined ? b.n / size : n; } }
      else if (isObj(v)) { src = v[ITER] ? arrayFrom(v) : plain(v); len = src.length; }
      else { len = v === undefined ? 0 : toInt(v); if (len < 0) fail(RangeError, "Invalid typed array length: " + v); }
      var r = __n.typed(kind, len); __n.setProto(r, __n.proto(this));
      for (var j = 0; j < src.length; j++) r[j] = src[j];
      if (isObj(v) && __n.cls(v) === "ArrayBuffer" && __n.slot(v).a === null) __n.slot(v).a = r;
      return r;
    };
    __n.define(C, "name", name, 4);
    C.prototype = __n.objNew(TypedProto); hidden(C.prototype, "constructor", C); __n.define(C.prototype, "BYTES_PER_ELEMENT", size, 0); __n.define(C, "BYTES_PER_ELEMENT", size, 0); __n.define(C.prototype, TAG, name, 4);
    methods(C, { from: function (v, f) { return new C(arrayFrom(v, f)); }, of: function () { return new C(__n.slice(arguments, 0, arguments.length)); } });
    Typed.push(C); hidden(G, name, C);
  })(i + 1, names[i], sizes[i]);
})(["Uint8Array", "Int8Array", "Uint8ClampedArray", "Int16Array", "Uint16Array", "Int32Array", "Uint32Array", "Float32Array", "Float64Array"], [1, 1, 1, 2, 2, 4, 4, 4, 8]);
var B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
function toB64(b, url) { var r = ""; for (var i = 0; i < b.length; i += 3) { var x = b[i] << 16 | (b[i + 1] || 0) << 8 | (b[i + 2] || 0); r += B64.charAt(x >> 18) + B64.charAt(x >> 12 & 63) + (i + 1 < b.length ? B64.charAt(x >> 6 & 63) : "=") + (i + 2 < b.length ? B64.charAt(x & 63) : "="); } return url ? r.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") : r; }
function fromB64(s, strict) { var r = [], x = 0, bits = 0; for (var i = 0; i < s.length; i++) { var c = s.charAt(i); if (c === "=") break; var k = B64.indexOf(c === "-" && !strict ? "+" : c === "_" && !strict ? "/" : c); if (k < 0) { if (strict && !isSpace(__n.code(c, 0))) { var e = new Error("The string to be decoded is not correctly encoded."); e.name = "InvalidCharacterError"; throw e; } continue; } x = (x << 6 | k) & 0xffffff; bits += 6; if (bits >= 8) { bits -= 8; r.push(x >> bits & 255); } } return r; }
function btoa(s) { s = text(s); var b = []; for (var i = 0; i < s.length; i++) { var c = __n.code(s, i); if (c > 255) { var e = new Error("Invalid character"); e.name = "InvalidCharacterError"; throw e; } b.push(c); } return toB64(b); }
function atob(s) { return __n.fromCodes(fromB64(text(s), true)); }
function TextEncoder() {} methods(TextEncoder.prototype, { encode: function encode(s) { return new Typed[1](utf8(s === undefined ? "" : text(s))); } }); getter(TextEncoder.prototype, "encoding", function () { return "utf-8"; });
function TextDecoder(l) { l = l === undefined ? "utf-8" : text(l).toLowerCase(); if (l !== "utf-8" && l !== "utf8") __n.trap("TextDecoder for " + l); } methods(TextDecoder.prototype, { decode: function decode(b) { if (b === undefined) return ""; if (__n.cls(b) === "ArrayBuffer") b = __n.slot(b).a || []; return fromUtf8(b).replace(/^\ufeff/, ""); } }); getter(TextDecoder.prototype, "encoding", function () { return "utf-8"; });
function Buffer() { __n.trap("Buffer constructor"); }
Buffer.prototype = __n.objNew(Typed[1].prototype); hidden(Buffer.prototype, "constructor", Buffer);
function buffer(bytes) { var r = __n.typed(1, bytes.length); __n.setProto(r, Buffer.prototype); for (var i = 0; i < bytes.length; i++) r[i] = bytes[i]; return r; }
function encodeText(s, e) {
  e = e === undefined ? "utf8" : text(e).toLowerCase(); var r = [], i;
  if (e === "utf8" || e === "utf-8") return utf8(s); if (e === "base64" || e === "base64url") return fromB64(s, false);
  if (e === "hex") { for (i = 0; i + 1 < s.length; i += 2) { var k = digitOf(__n.code(s, i)) * 16 + digitOf(__n.code(s, i + 1)); if (k > 255) break; r.push(k); } return r; }
  if (e === "latin1" || e === "binary" || e === "ascii") { for (i = 0; i < s.length; i++) r.push(__n.code(s, i) & 255); return r; }
  return __n.trap("Buffer encoding " + e);
}
methods(Buffer, {
  from: function from(v, e) { if (typeof v === "string") return buffer(encodeText(v, e)); if (isObj(v) && __n.cls(v) === "ArrayBuffer") return buffer(__n.slot(v).a || []); if (!isObj(v)) fail(TypeError, 'The first argument must be of type string or an instance of Buffer, ArrayBuffer, or Array or an Array-like Object. Received ' + show(v)); return buffer(v.type === "Buffer" && v.data ? v.data : v); },
  alloc: function alloc(n, f) { var r = buffer([]); r = __n.typed(1, n); __n.setProto(r, Buffer.prototype); if (f !== undefined) r.fill(typeof f === "string" ? __n.code(f, 0) : f); return r; }, allocUnsafe: function allocUnsafe(n) { return Buffer.alloc(n); },
  isBuffer: function isBuffer(v) { return v instanceof Buffer; }, byteLength: function byteLength(s, e) { return typeof s === "string" ? encodeText(s, e).length : s.byteLength; },
  concat: function concat(l) { var r = []; for (var i = 0; i < l.length; i++) for (var j = 0; j < l[i].length; j++) r.push(l[i][j]); return buffer(r); }, isEncoding: function isEncoding(e) { return ["utf8", "utf-8", "hex", "base64", "base64url", "latin1", "binary", "ascii"].indexOf(text(e).toLowerCase()) >= 0; }
});
methods(Buffer.prototype, {
  toString: function toString(e, a, b) { var s = a === undefined && b === undefined ? this : plain(this).slice(a, b), i, r; e = e === undefined ? "utf8" : text(e).toLowerCase(); if (e === "utf8" || e === "utf-8") return fromUtf8(s); if (e === "base64") return toB64(s); if (e === "base64url") return toB64(s, true); r = []; if (e === "hex") { for (i = 0; i < s.length; i++) r.push((s[i] < 16 ? "0" : "") + radix(s[i], 16)); return r.join(""); } if (e === "latin1" || e === "binary") return __n.fromCodes(plain(s)); if (e === "ascii") { for (i = 0; i < s.length; i++) r.push(s[i] & 127); return __n.fromCodes(r); } return __n.trap("Buffer encoding " + e); },
  toJSON: function toJSON() { return { type: "Buffer", data: plain(this) }; }, equals: function equals(o) { if (this.length !== o.length) return false; for (var i = 0; i < o.length; i++) if (this[i] !== o[i]) return false; return true; },
  write: function write(s, at, n, e) { if (typeof at === "string") { e = at; at = 0; } var b = encodeText(s, e); at = at || 0; for (var i = 0; i < b.length && at + i < this.length; i++) this[at + i] = b[i]; return i; }, readUInt8: function (i) { return this[i || 0]; }, writeUInt8: function (v, i) { this[i || 0] = v; return (i || 0) + 1; },
  readUInt16BE: function (i) { i = i || 0; return this[i] << 8 | this[i + 1]; }, readUInt16LE: function (i) { i = i || 0; return this[i] | this[i + 1] << 8; }, readUInt32BE: function (i) { i = i || 0; return this[i] * 16777216 + (this[i + 1] << 16 | this[i + 2] << 8 | this[i + 3]); }, readUInt32LE: function (i) { i = i || 0; return this[i + 3] * 16777216 + (this[i + 2] << 16 | this[i + 1] << 8 | this[i]); }, readInt32BE: function (i) { return this.readUInt32BE(i) | 0; }, readInt32LE: function (i) { return this.readUInt32LE(i) | 0; },
  writeUInt16BE: function (v, i) { i = i || 0; this[i] = v >> 8; this[i + 1] = v; return i + 2; }, writeUInt16LE: function (v, i) { i = i || 0; this[i] = v; this[i + 1] = v >> 8; return i + 2; }, writeUInt32BE: function (v, i) { i = i || 0; this[i] = v >>> 24; this[i + 1] = v >> 16; this[i + 2] = v >> 8; this[i + 3] = v; return i + 4; }, writeUInt32LE: function (v, i) { i = i || 0; this[i] = v; this[i + 1] = v >> 8; this[i + 2] = v >> 16; this[i + 3] = v >>> 24; return i + 4; },
  copy: function copy(t, at, a, b) { var s = plain(this).slice(a, b); at = at || 0; for (var i = 0; i < s.length && at + i < t.length; i++) t[at + i] = s[i]; return i; }
});

/* ---- URI functions ---- */
var KEEP = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'()";
function encodeUri(s, keep) { s = text(s); var r = []; for (var i = 0; i < s.length; i++) { var c = s.charAt(i), k = codePoint(s, i); if (keep.indexOf(c) >= 0) { r.push(c); continue; } if (k >= 0xd800 && k < 0xe000) fail(URIError, "URI malformed"); if (k > 65535) { c += s.charAt(++i); } var b = utf8(c); for (var j = 0; j < b.length; j++) r.push("%" + (b[j] < 16 ? "0" : "") + radix(b[j], 16).toUpperCase()); } return r.join(""); }
function decodeUri(s, keep) { s = text(s); var r = "", i = 0; while (i < s.length) { if (s.charAt(i) !== "%") { r += s.charAt(i++); continue; } var b = [], at = i, need = 1; do { var h = s.slice(i + 1, i + 3), k = /^[0-9a-fA-F]{2}$/.test(h) ? parseInt(h, 16) : -1; if (k < 0) fail(URIError, "URI malformed"); b.push(k); if (b.length === 1) need = k < 128 ? 1 : k >= 0xf0 ? 4 : k >= 0xe0 ? 3 : 2; i += 3; } while (b.length < need && s.charAt(i) === "%"); var t = fromUtf8(b); if (b.length < need || t.indexOf("\ufffd") >= 0) fail(URIError, "URI malformed"); r += keep.indexOf(t) >= 0 ? s.slice(at, i) : t; } return r; }
function encodeURIComponent(s) { return encodeUri(s, KEEP); } function encodeURI(s) { return encodeUri(s, KEEP + ";/?:@&=+$,#"); }
function decodeURIComponent(s) { return decodeUri(s, ""); } function decodeURI(s) { return decodeUri(s, ";/?:@&=+$,#"); }
function escape(s) { s = text(s); var r = ""; for (var i = 0; i < s.length; i++) { var c = __n.code(s, i); r += /[A-Za-z0-9@*_+\-./]/.test(s.charAt(i)) ? s.charAt(i) : c < 256 ? "%" + pad(radix(c, 16).toUpperCase(), 2, "0", true) : "%u" + pad(radix(c, 16).toUpperCase(), 4, "0", true); } return r; }
function unescape(s) { return text(s).replace(/%u([0-9a-fA-F]{4})|%([0-9a-fA-F]{2})/g, function (m, a, b) { return __n.fromCodes([parseInt(a || b, 16)]); }); }

/* ---- console, with the layout of util.inspect ---- */
function quoteJs(s) { var q = s.indexOf("'") < 0 ? "'" : s.indexOf('"') < 0 ? '"' : s.indexOf("`") < 0 && s.indexOf("${") < 0 ? "`" : "'", r = q; for (var i = 0; i < s.length; i++) { var c = s.charAt(i), k = __n.code(s, i); r += c === q ? "\\" + c : c === "\\" ? "\\\\" : c === "\n" ? "\\n" : c === "\r" ? "\\r" : c === "\t" ? "\\t" : c === "\b" ? "\\b" : c === "\f" ? "\\f" : c === "\v" ? "\\v" : k < 32 || k === 127 ? "\\x" + pad(radix(k, 16).toUpperCase(), 2, "0", true) : c; } return r + q; }
function keyText(k) { return typeof k === "symbol" ? "[" + Symbol.prototype.toString.call(k) + "]" : /^[a-zA-Z_][a-zA-Z_0-9]*$/.test(k) ? k : quoteJs(k); }
function inspect(v, o, dflt) {
  o = o || {}; var max = o.depth === undefined ? 2 : o.depth === null ? Infinity : o.depth, width = o.breakLength === undefined ? 80 : o.breakLength, compact = o.compact === undefined ? 3 : o.compact, seen = [], circular = [];
  function prim(v, top) { if (typeof v === "string") { return quoteJs(v); } if (typeof v === "number") return v === 0 && 1 / v < 0 ? "-0" : "" + v; if (typeof v === "bigint") return v.toString() + "n"; if (typeof v === "symbol") return Symbol.prototype.toString.call(v); return "" + v; }
  function go(v, depth, ind, typed) {
    if (!isObj(v)) { if (typeof v === "string" && v.length > 16 && v.length > width - ind - 10 && v.indexOf("\n") >= 0 && depth > 0) { var ls = v.split("\n"), rs = []; for (var q = 0; q < ls.length; q++) if (q < ls.length - 1 || ls[q] !== "") rs.push(quoteJs(ls[q] + (q < ls.length - 1 ? "\n" : ""))); return rs.join(" +\n" + repeat(" ", ind + 2)); } return prim(v); }
    if (__n.isProxy(v)) return go(__n.slot(v)[0], depth, ind);
    var custom = v[Symbol["for"]("nodejs.util.inspect.custom")];
    if (typeof custom === "function") { var r0 = __n.apply(custom, v, [max - depth, o, inspect]); return typeof r0 === "string" ? r0 : go(r0, depth, ind); }
    if (seen.indexOf(v) >= 0) { if (circular.indexOf(v) < 0) circular.push(v); return "[Circular *" + (circular.indexOf(v) + 1) + "]"; }
    var c = __n.cls(v), arr = __n.isArr(v), elt = arr ? __n.elt(v) : 0, ks = __n.keys(v, 0), syms = __n.keys(v, 2), i, out = [], name = protoName(v), tagv = v[TAG], prefix = "", braces = ["{", "}"], list = false;
    if (typeof tagv !== "string" || tagv === "" || tagv === name) tagv = "";
    for (i = 0; i < syms.length; i++) if (__n.getOwn(v, syms[i])[2]) ks.push(syms[i]);
    if (arr) { ks = ks.filter(function (k) { return typeof k === "symbol" || !/^(0|[1-9][0-9]*)$/.test(k) || +k >= v.length; }); braces = ["[", "]"]; list = true; prefix = elt || name !== "Array" ? (name || "[Array: null prototype]") + "(" + v.length + ") " : ""; if (v instanceof Buffer) { var hx = []; for (i = 0; i < v.length && i < 50; i++) hx.push((v[i] < 16 ? "0" : "") + radix(v[i], 16)); return "<Buffer" + (hx.length ? " " : "") + hx.join(" ") + (v.length > 50 ? " ... " + (v.length - 50) + " more byte" + (v.length > 51 ? "s" : "") : "") + ">"; } }
    else if (c === "Arguments") { braces = ["[", "]"]; list = true; prefix = "[Arguments] "; ks = []; }
    else if (typeof v === "function") { var isC = false, fn = v.name; var base = "[" + (name === "Function" || !name ? "Function" : name) + (fn ? ": " + fn : " (anonymous)") + "]"; var sup = __n.proto(v); if (!ks.length) return base; prefix = base + " "; }
    else if (c === "Map" || c === "Set") prefix = (name || "[" + c + ": null prototype]") + "(" + v.size + ") ";
    else if (c === "RegExp") { if (!ks.length) return RegExp.prototype.toString.call(v); prefix = RegExp.prototype.toString.call(v) + " "; }
    else if (c === "Date") { var dt = __n.slot(v); dt = dt !== dt ? "Invalid Date" : Date.prototype.toISOString.call(v); if (!ks.length) return dt; prefix = dt + " "; }
    else if (c === "Error") { var st = "" + v.stack; ks = ks.filter(function (k) { return k !== "stack" && k !== "message"; }); if (__n.getOwn(v, "cause") !== undefined && ks.indexOf("cause") < 0) ks.push("cause"); if (__n.getOwn(v, "errors") !== undefined && ks.indexOf("errors") < 0) ks.push("errors"); if (st === "") st = "[" + Error.prototype.toString.call(v) + "]"; if (depth || true) st = st.split("\n").join("\n" + repeat(" ", ind)); if (!ks.length) return st; prefix = st + " "; }
    else if (c === "Promise") prefix = "Promise ";
    else if (c === "WeakMap" || c === "WeakSet") return c + " { <items unknown> }";
    else if (c === "Number" || c === "String" || c === "Boolean") { var bx = "[" + c + ": " + prim(__n.slot(v)) + "]"; if (c === "String") ks = ks.filter(function (k) { return typeof k === "symbol" || !/^\d+$/.test(k); }); if (!ks.length) return bx; prefix = bx + " "; }
    else { prefix = name === null ? "[Object: null prototype] " : name === "Object" ? "" : name + " "; if (tagv) prefix = (name === null ? "[Object: null prototype]" : name) + " [" + tagv + "] "; if (tagv && (/Iterator/).test(tagv)) prefix = "Object [" + tagv + "] "; }
    if (depth > max) return "[" + (arr ? "Array" : name === null ? "Object: null prototype" : name + (tagv ? " [" + tagv + "]" : "")) + "]";
    seen.push(v); cur = depth;
    if (list) { var holes = 0, shown = 0; for (i = 0; i < v.length; i++) { if (!(i in v)) { holes++; continue; } if (holes) { out.push("<" + holes + " empty item" + (holes > 1 ? "s" : "") + ">"); holes = 0; shown++; } if (shown >= 100) break; out.push(go(v[i], depth + 1, ind + 2)); shown++; } if (holes) out.push("<" + holes + " empty item" + (holes > 1 ? "s" : "") + ">"); else if (i < v.length) out.push("... " + (v.length - i) + " more item" + (v.length - i > 1 ? "s" : "")); }
    var items = out.length;
    if (c === "Map") { v.forEach(function (x, k) { out.push(go(k, depth + 1, ind + 2) + " => " + go(x, depth + 1, ind + 2)); }); } else if (c === "Set") Set.prototype.forEach.call(v, function (x) { out.push(go(x, depth + 1, ind + 2)); });
    else if (c === "Promise") { var ps = __n.slot(v); out.push(ps.s === 0 ? "<pending>" : (ps.s === 2 ? "<rejected> " : "") + go(ps.v, depth + 1, ind + 2)); }
    for (i = 0; i < ks.length; i++) {
      var d = __n.getOwn(v, ks[i]), kt = keyText(ks[i]); if (d === undefined) continue; if (!d[2]) kt = "[" + kt + "]";
      if (d.length === 6) out.push(kt + ": " + (d[4] ? d[5] ? "[Getter/Setter]" : "[Getter]" : "[Setter]")); else { var diff = compact === 3 ? 2 : 2; out.push(kt + ": " + go(d[0], depth + 1, ind + diff)); }
    }
    seen.pop();
    var ci = circular.indexOf(v); if (ci >= 0) prefix = "<ref *" + (ci + 1) + "> " + prefix;
    if (!out.length) return prefix + braces[0] + braces[1];
    var entries = out.length;
    if (list && entries > 6 && compact >= 1) out = grid(out, v, items < v.length || ks.length ? out.length - ks.length : out.length, width);
    // Up to `compact` innermost levels go on one line when they fit.
    if (cur - depth < compact && entries === out.length) { var start = out.length + ind + braces[0].length + prefix.length + 10, total = out.length + start; for (i = 0; i < out.length && total <= width; i++) total += out[i].length; if (total <= width && out.join("").indexOf("\n") < 0) { return prefix + braces[0] + " " + out.join(", ") + " " + braces[1]; } }
    return prefix + braces[0] + "\n" + repeat(" ", ind + 2) + out.join(",\n" + repeat(" ", ind + 2)) + "\n" + repeat(" ", ind) + braces[1];
  }
  var cur = 0;
  return go(v, 0, 0);
}
function grid(out, v, n, width) { // numbers and short texts in columns
  var total = 0, longest = 0, i = 0, extra = v.length > 100 && out.length > 100 ? 1 : 0; n = out.length - extra; var lens = [];
  for (; i < n; i++) { lens[i] = out[i].length; total += lens[i] + 2; if (longest < lens[i]) longest = lens[i]; }
  var actual = longest + 2;
  if (actual * 3 + 0 < width && (total / actual > 5 || longest <= 6)) {
    var bias = Math.sqrt(actual - total / out.length), biased = Math.max(actual - 3 - bias, 1), cols = Math.min(Math.round(Math.sqrt(2.5 * biased * n) / biased), Math.floor((width - 0) / actual), 12, 15);
    if (cols <= 1) return out;
    var r = [], w = [], j; for (i = 0; i < cols; i++) { var ln = 0; for (j = i; j < n; j += cols) if (lens[j] > ln) ln = lens[j]; w.push(ln + 2); }
    var left = v !== undefined && every(v, n);
    for (i = 0; i < n; i += cols) { var mx = Math.min(i + cols, n), s = ""; for (j = i; j < mx - 1; j++) s += left ? pad(out[j] + ", ", w[j - i], " ", true) : pad(out[j] + ", ", w[j - i], " ", false); s += left ? pad(out[j], w[j - i] - 2, " ", true) : out[j]; r.push(s); }
    if (extra) r.push(out[n]);
    return r;
  }
  return out;
}
function every(v, n) { for (var i = 0; i < v.length && i < n; i++) if (typeof v[i] !== "number" && typeof v[i] !== "bigint") return false; return true; }
function protoName(v) { var p = v; while (p !== null) { var d = __n.getOwn(p, "constructor"); if (d !== undefined && typeof d[0] === "function" && d[0].name !== "") return d[0].name; p = __n.proto(p); } return null; }
function format(args) {
  var r = "", i = 0;
  if (typeof args[0] === "string") {
    var f = args[0]; i = 1;
    if (args.length > 1 && f.indexOf("%") >= 0) {
      var at = 0, out = "";
      for (var j = 0; j < f.length - 1; j++) {
        if (f.charAt(j) !== "%") continue;
        var c = f.charAt(j + 1), t;
        if (c === "%") { out += f.slice(at, j) + "%"; at = j + 2; j++; continue; }
        if (i >= args.length || "sdifjoOc".indexOf(c) < 0) continue;
        var a = args[i++];
        if (c === "s") t = typeof a === "string" ? a : typeof a === "bigint" ? a + "n" : isObj(a) ? (__n.cls(a) === "Error" || typeof a.toString === "function" && a.toString !== ObjProto.toString && a.toString !== ArrProto.toString && typeof a !== "function" ? text(a) : inspect(a, { depth: 0, compact: 3 })) : inspect(a); else if (c === "d") t = isObj(a) ? "NaN" : typeof a === "bigint" ? a + "n" : inspect(+a); else if (c === "i") t = isObj(a) ? "NaN" : inspect(parseInt(a)); else if (c === "f") t = inspect(parseFloat(a)); else if (c === "j") t = JSON.stringify(a); else if (c === "c") t = ""; else t = inspect(a, c === "o" ? { depth: 4 } : {});
        out += f.slice(at, j) + t; at = j + 2; j++;
      }
      f = out + f.slice(at);
    }
    r = f; if (i < args.length) r += " ";
  }
  for (; i < args.length; i++) r += (typeof args[i] === "string" ? args[i] : inspect(args[i])) + (i + 1 < args.length ? " " : "");
  return r;
}
var indent = "", counts = {}, starts = {};
function say(fd, args) { var s = format(args); if (indent) s = indent + s.split("\n").join("\n" + indent); __n.write(fd, s + "\n"); }
var console = {};
(function (t) { for (var k in t) console[k] = t[k]; })({
  log: function log() { say(1, arguments); }, info: function info() { say(1, arguments); }, debug: function debug() { say(1, arguments); }, warn: function warn() { say(2, arguments); }, error: function error() { say(2, arguments); }, trace: function trace() { say(2, ["Trace: " + format(arguments)]); },
  dir: function dir(v, o) { say(1, [inspect(v, o)]); }, group: function group() { if (arguments.length) say(1, arguments); indent += "  "; }, groupCollapsed: function () { if (arguments.length) say(1, arguments); indent += "  "; }, groupEnd: function groupEnd() { indent = indent.slice(2); },
  assert: function assert(c) { if (!c) { var a = __n.slice(arguments, 1, arguments.length); if (typeof a[0] === "string") a[0] = "Assertion failed: " + a[0]; else a.unshift(a.length ? "Assertion failed:" : "Assertion failed"); say(2, a); } },
  count: function count(l) { l = l === undefined ? "default" : text(l); counts[l] = (counts[l] || 0) + 1; say(1, [l + ": " + counts[l]]); }, countReset: function countReset(l) { counts[l === undefined ? "default" : l] = 0; },
  time: function time(l) { starts[l === undefined ? "default" : l] = __n.perf(); }, timeEnd: function timeEnd(l) { l = l === undefined ? "default" : l; say(1, [l + ": " + (__n.perf() - starts[l]).toFixed(3) + "ms"]); }, timeLog: function timeLog(l) { l = l === undefined ? "default" : l; say(1, [l + ": " + (__n.perf() - starts[l]).toFixed(3) + "ms"]); },
  table: function table(v) { __n.trap("console.table"); }, clear: function clear() {}
});

/* ---- process and the modules of Node.js that need nothing else ---- */
function EventEmitter() { this._events = this._events || {}; }
function on(self, n, f, first) { callable(f, "The \"listener\" argument"); var e = self._events || (self._events = {}); if (e.newListener !== undefined && n !== "newListener") self.emit("newListener", n, f.listener || f); var l = e[n]; e[n] = l === undefined ? [f] : first ? [f].concat(l) : l.concat([f]); return self; }
function onceWrap(self, n, f) { var w = function () { self.removeListener(n, w); return __n.apply(f, self, __n.slice(arguments, 0, arguments.length)); }; w.listener = f; return w; }
methods(EventEmitter.prototype, {
  on: function (n, f) { return on(this, n, f, false); }, addListener: function (n, f) { return on(this, n, f, false); }, prependListener: function (n, f) { return on(this, n, f, true); }, once: function (n, f) { callable(f); return this.on(n, onceWrap(this, n, f)); }, prependOnceListener: function (n, f) { return on(this, n, onceWrap(this, n, f), true); },
  removeListener: function (n, f) { var l = this._events && this._events[n]; if (l === undefined) return this; for (var i = l.length - 1; i >= 0; i--) if (l[i] === f || l[i].listener === f) { l = l.slice(0, i).concat(l.slice(i + 1)); if (l.length) this._events[n] = l; else delete this._events[n]; if (this._events.removeListener !== undefined) this.emit("removeListener", n, f); break; } return this; },
  off: function (n, f) { return this.removeListener(n, f); }, removeAllListeners: function (n) { if (n === undefined) this._events = {}; else if (this._events) delete this._events[n]; return this; },
  emit: function (n) { var l = this._events && this._events[n], a = __n.slice(arguments, 1, arguments.length); if (l === undefined) { if (n === "error") { if (a[0] instanceof Error) throw a[0]; var e = new Error("Unhandled error. (" + inspect(a[0]) + ")"); e.context = a[0]; throw e; } return false; } for (var i = 0; i < l.length; i++) __n.apply(l[i], this, a); return true; },
  listeners: function (n) { return ((this._events && this._events[n]) || []).map(function (f) { return f.listener || f; }); }, rawListeners: function (n) { return ((this._events && this._events[n]) || []).slice(); }, listenerCount: function (n) { return ((this._events && this._events[n]) || []).length; }, eventNames: function () { return this._events ? Reflect.ownKeys(this._events) : []; }, setMaxListeners: function (n) { this._maxListeners = n; return this; }, getMaxListeners: function () { return this._maxListeners === undefined ? 10 : this._maxListeners; }
});
hidden(EventEmitter, "EventEmitter", EventEmitter); hidden(EventEmitter, "defaultMaxListeners", 10); hidden(EventEmitter, "once", function (em, n) { return new Promise(function (r, j) { em.once(n, function () { r(__n.slice(arguments, 0, arguments.length)); }); if (n !== "error") em.once("error", j); }); });
var process = __n.objNew(__n.objNew(EventEmitter.prototype)); __n.define(process, TAG, "process", 4);
process.env = __n.env(); process.argv = __n.args(); process.execArgv = []; process.execPath = process.argv[0]; process.platform = __n.platform(); process.pid = 1; process.arch = "x64"; process.version = "v22.0.0"; process.versions = { node: "22.0.0" }; process.exitCode = undefined; process.title = "node";
process.cwd = function cwd() { return __n.cwd(); }; process.exit = function exit(c) { if (c !== undefined) process.exitCode = c; finish(); }; process.nextTick = function nextTick(f) { var a = __n.slice(arguments, 1, arguments.length); micro.push(function () { __n.apply(f, undefined, a); }); };
process.hrtime = function hrtime(p) { var t = __n.perf(), s = Math.floor(t / 1000), n = Math.floor((t % 1000) * 1e6); if (p) { s -= p[0]; n -= p[1]; if (n < 0) { s--; n += 1e9; } } return [s, n]; }; process.hrtime.bigint = function () { return BigInt(Math.floor(__n.perf() * 1e6)); }; process.uptime = function uptime() { return __n.perf() / 1000; }; process.memoryUsage = function () { return __n.trap("process.memoryUsage"); }; process.emitWarning = function (w) { say(2, ["(node) Warning: " + (w && w.message || w)]); }; process.umask = function () { return 18; };
function outStream(fd) { var s = new EventEmitter(); s.fd = fd; s.isTTY = false; s.writable = true; s.write = function write(t, e, cb) { __n.write(fd, typeof t === "string" ? t : fromUtf8(t)); if (typeof e === "function") e(); else if (cb) cb(); return true; }; s.end = function end(t) { if (t !== undefined) s.write(t); }; return s; }
process.stdout = outStream(1); process.stderr = outStream(2);
function finish() { var c = process.exitCode === undefined ? 0 : +process.exitCode; if (!finish.done) { finish.done = true; process.emit("exit", c); c = process.exitCode === undefined ? 0 : +process.exitCode; } __n.exit(c); }
function normal(p, abs, win) { var out = [], a = p.split(win ? /[\\\/]/ : "/"); for (var i = 0; i < a.length; i++) { if (a[i] === "" || a[i] === ".") continue; if (a[i] === "..") { if (out.length && out[out.length - 1] !== "..") out.pop(); else if (!abs) out.push(".."); } else out.push(a[i]); } return out; }
function makePath(win) {
  var P = { sep: win ? "\\" : "/", delimiter: win ? ";" : ":" }, S = P.sep;
  function root(p) { if (win) { var m = /^([a-zA-Z]:)?([\\\/])?/.exec(p); return (m[1] || "") + (m[2] ? S : ""); } return p.charAt(0) === "/" ? "/" : ""; }
  function str1(p) { if (typeof p !== "string") { var e = new TypeError('The "path" argument must be of type string. Received ' + (p === undefined || p === null ? p : inspect(p))); e.code = "ERR_INVALID_ARG_TYPE"; throw e; } return p; }
  function cut(p) { var i = p.length; while (i > 0 && (p.charAt(i - 1) === "/" || (win && p.charAt(i - 1) === "\\"))) i--; return p.slice(0, i); }
  function slash(p) { return Math.max(p.lastIndexOf("/"), win ? p.lastIndexOf("\\") : -1); }
  P.isAbsolute = function (p) { str1(p); return win ? /^([a-zA-Z]:)?[\\\/]/.test(p) : p.charAt(0) === "/"; };
  P.normalize = function (p) { str1(p); if (p === "") return "."; var r = root(p), t = normal(p.slice(r.length), P.isAbsolute(p), win).join(S); if (t && /[\\\/]$/.test(p) && (win || p.charAt(p.length - 1) === "/")) t += S; return r + t || (/\/$/.test(p) ? "./" : "."); };
  P.join = function () { var a = []; for (var i = 0; i < arguments.length; i++) if (str1(arguments[i]) !== "") a.push(arguments[i]); return a.length ? P.normalize(a.join(S)) : "."; };
  P.resolve = function () { var r = ""; for (var i = arguments.length - 1; i >= -1 && !P.isAbsolute(r); i--) { var p = i >= 0 ? str1(arguments[i]) : __n.cwd(); if (p === "") continue; r = r === "" ? p : p + S + r; } var q = root(r), t = normal(r.slice(q.length), true, win).join(S); return q + t; };
  P.dirname = function (p) { str1(p); var r = root(p), t = cut(p); if (t.length < r.length) return r || "."; var i = slash(t); if (i < 0) return r && r.length ? r : "."; return i < r.length ? r : cut(t.slice(0, i)) || S; };
  P.basename = function (p, e) { str1(p); p = cut(p); p = p.slice(slash(p) + 1); if (e !== undefined && p !== e && p.length > e.length && p.slice(-e.length) === e) p = p.slice(0, -e.length); return p; };
  P.extname = function (p) { p = P.basename(p); var i = p.lastIndexOf("."); return i <= 0 || /^\.+$/.test(p) && p.length < 3 ? "" : p.slice(i); };
  P.relative = function (a, b) { a = P.resolve(a); b = P.resolve(b); var x = a.split(S).filter(Boolean), y = b.split(S).filter(Boolean), i = 0; while (i < x.length && i < y.length && (win ? x[i].toLowerCase() === y[i].toLowerCase() : x[i] === y[i])) i++; if (win && i === 0) return b; var r = []; for (var j = i; j < x.length; j++) r.push(".."); return r.concat(y.slice(i)).join(S); };
  P.parse = function (p) { var r = root(p), b = P.basename(p), e = P.extname(b), d = P.dirname(p); return { root: r, dir: d === "." && p.charAt(0) !== "." ? "" : d, base: b, ext: e, name: e ? b.slice(0, -e.length) : b }; };
  P.format = function (o) { var d = o.dir || o.root, b = o.base || (o.name || "") + (o.ext || ""); return d ? (d === o.root ? d + b : d + S + b) : b; }; P.toNamespacedPath = function (p) { return p; };
  return P;
}
var posix = makePath(false), win32 = makePath(true), pathModule = process.platform === "win32" ? win32 : posix;
posix.posix = win32.posix = posix; posix.win32 = win32.win32 = win32;
function noEntry(p, call) { var e = new Error("ENOENT: no such file or directory, " + call + " '" + p + "'"); e.errno = process.platform === "win32" ? -4058 : -2; e.code = "ENOENT"; e.syscall = call; e.path = p; return e; }
var fsModule = missingRest("fs", {
  readFileSync: function readFileSync(p, o) { var b = __n.read(p === 0 ? "" : text(p)); if (b === undefined) throw noEntry(p, "open"); var e = typeof o === "string" ? o : o && o.encoding; return e ? buffer(b).toString(e) : buffer(b); },
  writeFileSync: function writeFileSync(p, d) { if (!__n.save(text(p), typeof d === "string" ? utf8(d) : plain(d))) throw noEntry(p, "open"); }, existsSync: function existsSync(p) { return typeof p === "string" && __n.exists(p); }
});
function missingRest(name, o) { var hooks = { get: function (t, k) { return k in t || typeof k === "symbol" || k === "then" ? t[k] : k === "default" ? undefined : k === "__esModule" ? undefined : __n.missing(name + "." + k); } }; return __n.proxy([o, hooks], false); }
function deepEqual(a, b, strict, seen) {
  if (strict ? is(a, b) : a == b || (a !== a && b !== b)) return true;
  if (!isObj(a) || !isObj(b)) return false;
  if (strict && __n.proto(a) !== __n.proto(b)) return false;
  var c = __n.cls(a); if (c !== __n.cls(b) || __n.isArr(a) !== __n.isArr(b) || typeof a === "function") return false;
  for (var i = 0; i < seen.length; i++) if (seen[i][0] === a && seen[i][1] === b) return true;
  seen = seen.concat([[a, b]]);
  if (c === "Date" || c === "Number" || c === "String" || c === "Boolean") { if (!is(__n.slot(a), __n.slot(b))) return false; } else if (c === "RegExp") { if (text(a) !== text(b)) return false; } else if (c === "Error") { if (a.message !== b.message || a.name !== b.name) return false; }
  else if (c === "Map") { if (a.size !== b.size) return false; var ok = true; a.forEach(function (v, k) { if (!b.has(k) || !deepEqual(v, b.get(k), strict, seen)) { if (!isObj(k)) ok = false; else { var hit = false; b.forEach(function (w, q) { if (deepEqual(k, q, strict, seen) && deepEqual(v, w, strict, seen)) hit = true; }); if (!hit) ok = false; } } }); if (!ok) return false; }
  else if (c === "Set") { if (a.size !== b.size) return false; var all = true; a.forEach(function (v) { if (!b.has(v)) { var hit = false; if (isObj(v)) b.forEach(function (w) { if (deepEqual(v, w, strict, seen)) hit = true; }); if (!hit) all = false; } }); if (!all) return false; }
  if (__n.isArr(a) && a.length !== b.length) return false;
  var x = ownKeys(a, 0), y = ownKeys(b, 0); if (x.length !== y.length) return false;
  for (i = 0; i < x.length; i++) if (!has(b, x[i]) || !deepEqual(a[x[i]], b[x[i]], strict, seen)) return false;
  return true;
}
function AssertionError(o) { var e = initError(this, AssertionError, [o.message]); e.generatedMessage = !!o.generated; e.code = "ERR_ASSERTION"; e.actual = o.actual; e.expected = o.expected; e.operator = o.operator; return e; } derive(AssertionError, "AssertionError");
function claim(ok, m, a, b, opName, words) { if (ok) return; if (m instanceof Error) throw m; throw new AssertionError({ message: m === undefined ? words : m, generated: m === undefined, actual: a, expected: b, operator: opName }); }
function assert(v, m) { claim(v, m, v, true, "==", "The expression evaluated to a falsy value"); }
function matches(e, w) { if (w === undefined || typeof w === "string") return true; if (typeof w === "function") { if (w.prototype !== undefined && e instanceof w) return true; if (Error.isPrototypeOf(w) || w === Error) return false; return w(e) === true; } if (__n.cls(w) === "RegExp") return w.test(text(e)); var k = ownKeys(w, 0); for (var i = 0; i < k.length; i++) { var x = w[k[i]]; if (isObj(x) && __n.cls(x) === "RegExp" && typeof e[k[i]] === "string" ? !x.test(e[k[i]]) : !deepEqual(e[k[i]], x, true, [])) return false; } return true; }
(function (t) { for (var k in t) assert[k] = t[k]; })({
  ok: function (v, m) { claim(v, m, v, true, "==", "The expression evaluated to a falsy value"); }, equal: function (a, b, m) { claim(a == b || (a !== a && b !== b), m, a, b, "==", inspect(a) + " == " + inspect(b)); }, notEqual: function (a, b, m) { claim(a != b, m, a, b, "!=", inspect(a) + " != " + inspect(b)); },
  strictEqual: function (a, b, m) { claim(is(a, b), m, a, b, "strictEqual", "Expected values to be strictly equal:\n\n" + inspect(a) + " !== " + inspect(b) + "\n"); }, notStrictEqual: function (a, b, m) { claim(!is(a, b), m, a, b, "notStrictEqual", 'Expected "actual" to be strictly unequal to: ' + inspect(b)); },
  deepEqual: function (a, b, m) { claim(deepEqual(a, b, false, []), m, a, b, "deepEqual", "Expected values to be loosely deep-equal:\n\n" + inspect(a) + "\n\nshould loosely deep-equal\n\n" + inspect(b)); }, deepStrictEqual: function (a, b, m) { claim(deepEqual(a, b, true, []), m, a, b, "deepStrictEqual", "Expected values to be strictly deep-equal"); },
  notDeepEqual: function (a, b, m) { claim(!deepEqual(a, b, false, []), m, a, b, "notDeepEqual", "Expected not deep-equal"); }, notDeepStrictEqual: function (a, b, m) { claim(!deepEqual(a, b, true, []), m, a, b, "notDeepStrictEqual", 'Expected "actual" not to be strictly deep-equal to: ' + inspect(b)); },
  fail: function (m) { claim(false, m, undefined, undefined, "fail", "Failed"); }, match: function (s, r, m) { claim(r.test(s), m, s, r, "match", "The input did not match the regular expression " + text(r)); }, doesNotMatch: function (s, r, m) { claim(!r.test(s), m, s, r, "doesNotMatch", "The input was expected to not match the regular expression " + text(r)); }, ifError: function (e) { if (e !== null && e !== undefined) throw e; },
  "throws": function (f, w, m) { var hit = false, e; try { f(); } catch (x) { hit = true; e = x; } claim(hit, typeof w === "string" ? w : m, undefined, w, "throws", "Missing expected exception."); if (!matches(e, w)) throw e; }, doesNotThrow: function (f) { f(); },
  rejects: function (p, w, m) { return Promise.resolve(typeof p === "function" ? p() : p).then(function () { claim(false, m, undefined, w, "rejects", "Missing expected rejection."); }, function (e) { if (!matches(e, w)) throw e; }); }, doesNotReject: function (p) { return Promise.resolve(typeof p === "function" ? p() : p); }, AssertionError: AssertionError
});
assert.strict = assert;
var types = {}; (function (l) { for (var i = 0; i < l.length; i++) (function (n) { types["is" + n] = function (v) { return isObj(v) && __n.cls(v) === n; }; })(l[i]); })(["Date", "RegExp", "Map", "Set", "WeakMap", "WeakSet", "Promise", "ArrayBuffer"]); types.isNativeError = function (v) { return isObj(v) && __n.cls(v) === "Error"; }; types.isProxy = function (v) { return isObj(v) && __n.isProxy(v); }; types.isTypedArray = function (v) { return isObj(v) && __n.elt(v) > 0; }; types.isUint8Array = function (v) { return isObj(v) && __n.elt(v) === 1; };
var utilModule = missingRest("util", {
  inspect: inspect, format: function () { return format(arguments); }, types: types, isDeepStrictEqual: function (a, b) { return deepEqual(a, b, true, []); }, inherits: function (C, S) { hidden(C, "super_", S); Object.setPrototypeOf(C.prototype, S.prototype); }, TextEncoder: TextEncoder, TextDecoder: TextDecoder,
  promisify: function (f) { callable(f); return function () { var self = this, a = __n.slice(arguments, 0, arguments.length); return new Promise(function (r, j) { a.push(function (e, v) { if (e) j(e); else r(v); }); __n.apply(f, self, a); }); }; }, callbackify: function (f) { return function () { var a = __n.slice(arguments, 0, arguments.length), cb = a.pop(); f.apply(this, a).then(function (v) { cb(null, v); }, cb); }; }, deprecate: function (f) { return f; },
  isArray: Array.isArray, stripVTControlCharacters: function (s) { return s.replace(/\u001b\[[0-9;]*[A-Za-z]/g, ""); }, debuglog: function () { return function () {}; }
});
hidden(inspect, "custom", Symbol["for"]("nodejs.util.inspect.custom")); hidden(inspect, "defaultOptions", {});
var osModule = missingRest("os", { EOL: process.platform === "win32" ? "\r\n" : "\n", platform: function () { return process.platform; }, homedir: function () { return process.env.HOME || process.env.USERPROFILE; }, tmpdir: function () { return process.env.TMPDIR || process.env.TEMP || "/tmp"; } });
var queryModule = { escape: encodeURIComponent, unescape: decodeURIComponent, stringify: function (o, s, e) { return ownKeys(o, 0).map(function (k) { var v = o[k], q = encodeURIComponent(k) + (e || "="); return Array.isArray(v) ? v.map(function (x) { return q + encodeURIComponent(x); }).join(s || "&") : q + (isObj(v) || v === undefined || v === null ? "" : encodeURIComponent(v)); }).join(s || "&"); }, parse: function (t, s, e) { var r = __n.objNew(null); if (!t) return r; t.split(s || "&").forEach(function (p) { if (!p) return; var i = p.indexOf(e || "="), k = i < 0 ? p : p.slice(0, i), v = i < 0 ? "" : p.slice(i + 1); k = decodeURIComponent(k.replace(/\+/g, " ")); v = decodeURIComponent(v.replace(/\+/g, " ")); if (k in r) r[k] = [].concat(r[k], v); else r[k] = v; }); return r; } };
var timersModule = { setTimeout: setTimeout, setInterval: setInterval, setImmediate: setImmediate, clearTimeout: clearTimer, clearInterval: clearTimer, clearImmediate: clearTimer };
var performance = { now: function now() { return __n.perf(); }, mark: function () {}, measure: function () {}, timeOrigin: 0 };
var builtin = { path: pathModule, "path/posix": posix, "path/win32": win32, util: utilModule, "util/types": types, events: EventEmitter, assert: assert, "assert/strict": assert, fs: fsModule, os: osModule, querystring: queryModule, timers: timersModule, process: process, buffer: { Buffer: Buffer }, console: console, perf_hooks: { performance: performance }, "timers/promises": { setTimeout: function (ms, v) { return new Promise(function (r) { setTimeout(function () { r(v); }, ms); }); } } };
function structuredClone(v) {
  var seen = __n.map();
  function go(v) { if (!isObj(v)) { if (typeof v === "symbol") cannot(v); return v; } var r = __n.mapGet(seen, v); if (r !== undefined) return r; var c = __n.cls(v); if (typeof v === "function") cannot(v); if (c === "Date") r = new Date(__n.slot(v)); else if (c === "RegExp") r = new RegExp(v.source, v.flags); else if (c === "Map") { r = new Map(); __n.mapSet(seen, v, r); v.forEach(function (x, k) { r.set(go(k), go(x)); }); return r; } else if (c === "Set") { r = new Set(); __n.mapSet(seen, v, r); v.forEach(function (x) { r.add(go(x)); }); return r; } else if (c === "Error") { r = new (G[v.name] || Error)(v.message); return r; } else if (__n.elt(v) > 0) return new Typed[__n.elt(v)](v); else r = Array.isArray(v) ? [] : {}; __n.mapSet(seen, v, r); var k = ownKeys(v, 0); for (var i = 0; i < k.length; i++) r[k[i]] = go(v[k[i]]); return r; }
  function cannot(v) { var e = new Error((typeof v === "symbol" ? String(v) : "function") + " could not be cloned."); e.name = "DataCloneError"; throw e; }
  return go(v);
}
(function (t) { for (var k in t) hidden(G, k, t[k]); })({
  globalThis: G, global: G, Object: Object, Function: Function, Array: Array, String: String, Number: Number, Boolean: Boolean, Symbol: Symbol, BigInt: BigInt, Math: Math, JSON: JSON, RegExp: RegExp, Date: Date, Map: Map, Set: Set, WeakMap: WeakMap, WeakSet: WeakSet, WeakRef: WeakRef, FinalizationRegistry: FinalizationRegistry, Promise: Promise, Reflect: Reflect, Proxy: Proxy, Iterator: Iterator,
  Error: Error, TypeError: TypeError, RangeError: RangeError, SyntaxError: SyntaxError, ReferenceError: ReferenceError, EvalError: EvalError, URIError: URIError, AggregateError: AggregateError, ArrayBuffer: ArrayBuffer, Buffer: Buffer, TextEncoder: TextEncoder, TextDecoder: TextDecoder, btoa: btoa, atob: atob, structuredClone: structuredClone, performance: performance,
  parseInt: parseInt, parseFloat: parseFloat, isNaN: function isNaN(v) { v = +v; return v !== v; }, isFinite: function isFinite(v) { return finite(+v); }, encodeURIComponent: encodeURIComponent, encodeURI: encodeURI, decodeURIComponent: decodeURIComponent, decodeURI: decodeURI, escape: escape, unescape: unescape,
  setTimeout: setTimeout, setInterval: setInterval, setImmediate: setImmediate, clearTimeout: clearTimer, clearInterval: clearTimer, clearImmediate: clearTimer, queueMicrotask: queueMicrotask, console: console, process: process,
  "undefined": undefined, NaN: NaN, Infinity: Infinity, "eval": function (s) { if (typeof s !== "string") return s; return __n.trap("eval"); }
});

/* ---- Modules ---- */
var table = {}, loaded = {};
function load(id) {
  if (has(loaded, id)) return loaded[id].exports;
  if (has(builtin, id)) return builtin[id];
  if (!has(table, id)) return __n.missing(id);
  var m = loaded[id] = { exports: {}, id: id, filename: id, loaded: false, children: [], paths: [] }, dir = posix.dirname(id);
  var need = function require(spec) { spec = text(spec); if (spec.charAt(0) === ".") { var p = posix.normalize(dir + "/" + spec), tries = [p, p + ".js", p + ".ts", p + ".json", p + "/index.js", p + "/index.ts"]; for (var i = 0; i < tries.length; i++) if (has(table, tries[i])) return load(tries[i]); var e = new Error("Cannot find module '" + spec + "'"); e.code = "MODULE_NOT_FOUND"; throw e; } return load(spec.replace(/^node:/, "")); };
  need.main = load.main; need.resolve = function (s) { return s; }; need.cache = {};
  if (load.main === undefined) { load.main = m; need.main = m; }
  try { __n.apply(table[id], m.exports, [m.exports, need, m, id, dir]); } catch (e) { delete loaded[id]; throw e; }
  m.loaded = true;
  return m.exports;
}
__n.intrinsic("require", load);
__n.intrinsic("defineModule", function (id, f) { table[id] = f; });
__n.intrinsic("main", function (id) {
  function report(e) { __n.write(2, "Uncaught " + (isObj(e) && __n.cls(e) === "Error" ? e.stack : inspect(e)) + "\n"); process.exitCode = 1; }
  try { load(id); runLoop(); process.emit("beforeExit", 0); runLoop(); } catch (e) { if (process.listenerCount("uncaughtException")) { process.emit("uncaughtException", e); } else report(e); }
  finish();
});
